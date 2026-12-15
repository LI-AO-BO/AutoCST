"""Read the single-frequency, full-sphere FFS 3.0 files from a CST 2025 far-field source export."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import math
from pathlib import Path

import numpy as np

# Vacuum default, peak E at 1 m. RMS exports require a different normalization.
Z0_OHM = 376.730313668


def wave_impedance(epsilon_r=1., mu_r=1.):
    """Real positive wave impedance for a homogeneous isotropic lossless exterior."""
    for value in (epsilon_r, mu_r):
        if type(value) not in (int, float) or not 0 < value < math.inf:
            raise ValueError("Supply positive, finite, real relative permittivity and permeability")
    ohm = Z0_OHM * math.sqrt(mu_r) / math.sqrt(epsilon_r)
    if not 0 < ohm < math.inf:
        raise ValueError("Unrepresentable wave impedance")
    return ohm


@dataclass(frozen=True)
class Pattern:
    sha256: str
    position_m: tuple[float, ...]
    frequency_hz: float
    radiated_w: float
    accepted_w: float
    incident_w: float
    phi_deg: np.ndarray
    theta_deg: np.ndarray
    field: np.ndarray  # [phi, theta, (E_theta, E_phi)] complex peak amplitudes

    def intensity(self, *, epsilon_r=1., mu_r=1.):
        return np.sum(abs(self.field)**2, axis=2)/(2*wave_impedance(epsilon_r, mu_r))

    def audit(self, *, epsilon_r=1., mu_r=1.):
        """Integrate intensity in W/sr on the native grid. No interpolation or peak refinement."""
        phi, theta = np.deg2rad(self.phi_deg), np.deg2rad(self.theta_deg)
        intensity = self.intensity(epsilon_r=epsilon_r, mu_r=mu_r)
        trap = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
        integrated = float(trap(trap(intensity*np.sin(theta), theta, axis=1), phi))
        im, it = np.unravel_index(np.argmax(intensity), intensity.shape)
        peak = float(intensity[im, it])
        if not np.isfinite(peak) or not np.isfinite(integrated) or min(peak, integrated) <= 0:
            raise ValueError("Invalid sampled intensity or sphere integral")
        return {
            "sha256": self.sha256, "frequency_hz": self.frequency_hz, "position_m": list(self.position_m),
            "phi_count": len(phi), "theta_count": len(theta), "radiated_w": self.radiated_w,
            "accepted_w": self.accepted_w, "incident_w": self.incident_w,
            "wave_impedance_ohm": wave_impedance(epsilon_r, mu_r),
            "integrated_w": integrated, "relative_integral_error": abs(integrated/self.radiated_w-1),
            "sample_max_phi_deg": float(self.phi_deg[im]), "sample_max_theta_deg": float(self.theta_deg[it]),
            "sample_max_directivity_dbi": 10*math.log10(4*math.pi*peak/self.radiated_w),
            "sample_max_realized_gain_dbi": 10*math.log10(4*math.pi*peak/self.incident_w),
        }

    def require_same_grid(self, other):
        if (self.frequency_hz != other.frequency_hz or self.position_m != other.position_m
                or not np.array_equal(self.phi_deg, other.phi_deg)
                or not np.array_equal(self.theta_deg, other.theta_deg)):
            raise ValueError("Unequal reference origins, frequencies or spherical grids")


def read_ffs(path):
    """Strict subset. Require the native angle order, both seam samples and global x/z axes."""
    path = Path(path)
    if path.stat().st_size > 128*1024**2:
        raise ValueError("Export exceeds parser size limit")
    raw = path.read_bytes()
    text = raw.decode("ascii").splitlines()
    if not text or text[0].strip() != "// CST Farfield Source File":
        raise ValueError("Missing FFS signature")
    data = [s.strip() for s in text[1:] if s.strip() and not s.strip().startswith("//")]
    if data[:3] != ["3.0", "Farfield", "1"] or len(data) < 11:
        raise ValueError("Expected single-frequency Farfield FFS 3.0")
    pos, z, x = (tuple(map(float, line.split())) for line in data[3:6])
    if len(pos) != 3 or not np.all(np.isfinite(pos)) or z != (0., 0., 1.) or x != (1., 0., 0.):
        raise ValueError("Only a finite origin and global axes are supported")
    radiated, accepted, incident, freq = map(float, data[6:10])
    if not all(0 < v < math.inf for v in (radiated, accepted, incident, freq)):
        raise ValueError("Require positive power records and frequency")
    n, k = map(int, data[10].split())
    if n < 3 or k < 3 or n*k != len(data)-11:
        raise ValueError("Incomplete field grid")
    table = np.loadtxt(data[11:], dtype=float, comments=None)
    if table.shape != (n*k, 6) or not np.isfinite(table).all():
        raise ValueError("Expect finite phi, theta and two complex field components")
    columns = table.reshape(n, k, 6)
    phi, theta = columns[:, 0, 0], columns[0, :, 1]
    if (not np.all(columns[:, :, 0] == phi[:, None]) or not np.all(columns[:, :, 1] == theta[None, :])
            or not np.all(np.diff(phi) > 0) or not np.all(np.diff(theta) > 0)
            or (phi[0], phi[-1], theta[0], theta[-1]) != (0., 360., 0., 180.)):
        raise ValueError("Expected increasing native phi-major samples covering the full sphere")
    field = columns[:, :, 2::2]+1j*columns[:, :, 3::2]
    if not np.allclose(field[0], field[-1], rtol=1e-6, atol=1e-8):
        raise ValueError("Complex fields disagree on the 0/360 seam")
    return Pattern(hashlib.sha256(raw).hexdigest(), pos, freq, radiated, accepted, incident, phi, theta, field)


def check_powers(pattern, power_w, frequency_ghz, *, relative_tolerance=.00001):
    """Match the source metadata with an independently read active 1D power column."""
    if not math.isclose(pattern.frequency_hz, frequency_ghz*1e9, rel_tol=1e-7):
        raise ValueError("Mismatched monitor frequency")
    for key, value in [("Power Stimulated", pattern.incident_w), ("Power Accepted", pattern.accepted_w),
                       ("Power Radiated", pattern.radiated_w)]:
        re, im = power_w[key]
        if im != 0 or not math.isclose(value, re, rel_tol=relative_tolerance):
            raise ValueError("Far field disagrees with " + key)
