"""Linear postprocessing of a complete scattering matrix and its phase-referenced source patterns."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class LoadedResponse:
    external_s: np.ndarray
    incident: np.ndarray
    load_voltage: np.ndarray
    condition: float
    residual: float


def reterminate(s, z_ref_ohm, y_s, *, condition_limit=1e10):
    """External ports first, then independent shunts. Columns are unit incident sqrt(W) on external ports.

    Uses real positive reference impedances and passive admittances. At a load, a is the wave
    returning into the bare network, b the wave leaving that network. V is RMS. The original
    port planes, electromagnetic geometry and radiation environment must stay fixed.
    """
    s = np.asarray(s, dtype=complex)
    z = np.asarray(z_ref_ohm, dtype=complex)
    y = np.asarray(y_s, dtype=complex)
    if (s.ndim != 2 or s.shape[0] != s.shape[1] or z.shape != (len(s),) or y.ndim != 1
            or not 0 < len(y) < len(s)):
        raise ValueError("Expected square S, one reference per port and at least one external and one load port")
    if (not all(np.all(np.isfinite(t)) for t in (s, z, y)) or not np.all(z.imag == 0)
            or np.any(z.real <= 0) or np.any(y.real < 0)
            or not math.isfinite(condition_limit) or condition_limit < 1):
        raise ValueError("Use finite data, positive real impedances, passive shunts and a condition limit >= 1")
    n = len(s)-len(y)
    z = z.real[n:]
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        g = (1-y*z)/(1+y*z)
        a = np.eye(len(g))-s[n:, n:]*g
        condition = float(np.linalg.cond(a))
        if not math.isfinite(condition) or condition > condition_limit:
            raise ValueError("Terminal closure is singular or ill-conditioned")
        rhs = s[n:, :n]
        b = np.linalg.solve(a, rhs)
        incident = np.vstack([np.eye(n), g[:, None]*b])
        v = (np.sqrt(z)*(1+g))[:, None]*b
        h = s[:n] @ incident
        residual = float(np.linalg.norm(a @ b-rhs)/max(np.linalg.norm(rhs), 1e-15))
        if not all(np.all(np.isfinite(t)) for t in (incident, v, h, residual)):
            raise ValueError("Nonfinite closure")
    return LoadedResponse(h, incident, v, condition, residual)


def combine_fields(patterns, incident):
    """Return peak complex E at 1 m for the provided incident power waves in sqrt(W).

    Each source export represents a single incident column (all other ports matched).
    Files must be in S-port order with the same field and wave phase references and no rescaling.
    """
    incident = np.asarray(incident, dtype=complex)
    if not patterns or incident.shape != (len(patterns),) or not np.all(np.isfinite(incident)):
        raise ValueError("One finite wave coefficient is required per source file")
    total = np.zeros_like(patterns[0].field, dtype=complex)
    for p, a in zip(patterns, incident, strict=True):
        patterns[0].require_same_grid(p)
        if not math.isfinite(p.incident_w) or p.incident_w <= 0:
            raise ValueError("Missing incident power")
        total += p.field*(a/math.sqrt(p.incident_w))
    if not np.all(np.isfinite(total)):
        raise ValueError("Nonfinite field")
    return total


def field_error(predicted, reference):
    """Solid-angle-weighted relative L2 error over both polarizations and the native full sphere."""
    predicted = np.asarray(predicted)
    if predicted.shape != reference.field.shape or not np.all(np.isfinite(predicted)):
        raise ValueError("Expected two complex components at each reference grid point")
    theta, phi = np.deg2rad(reference.theta_deg), np.deg2rad(reference.phi_deg)
    trap = np.trapezoid if hasattr(np, "trapezoid") else np.trapz

    def energy(x):
        q = np.sum(abs(x)**2, axis=2)*np.sin(theta)
        return float(trap(trap(q, theta, axis=1), phi))
    num, den = energy(predicted-reference.field), energy(reference.field)
    if not (math.isfinite(num) and math.isfinite(den) and den > 0):
        raise ValueError("Invalid angular energy")
    return math.sqrt(num/den)
