"""Compare two full-wave solutions related by a vertical reflection."""
from __future__ import annotations

from dataclasses import dataclass, replace
import math

import numpy as np

from .farfield import Pattern
from .field_pair import field_pair
from .mirror_check import _parity


@dataclass(frozen=True)
class ReflectedPair:
    """Dimensionless half-difference norms relative to the RMS of the two norms."""

    field_residual: float
    voltage_residual: float
    terminals: int


def compare_reflected_pair(first: Pattern, second: Pattern, voltage_first_v, voltage_second_v,
                           partner, orientation, *, normal, source_sign,
                           phase_first_deg, phase_second_deg):
    """Test a pair of mirror-related states, without fitting a phase or amplitude.

    Use a common frequency, phase origin on the mirror, real exterior
    impedance and power reference. Each run's voltages and fields must
    share its incident wave. Supply measured incident phases in degrees.
    Incident powers in the patterns are in W. The field ratio is independent
    of the common exterior impedance.

    partner[j] is the zero-based index in the second data set corresponding
    to terminal j of the first. orientation[j] is +1 for aligned reflected
    voltage arrows and -1 for opposed arrows. The two acquisition orders may
    differ, so a bijection suffices. Check the physical coordinates, source
    polarity, loads and boundary conditions independently before calling.
    """
    sign = _parity(source_sign)
    first.require_same_grid(second)
    if (normal not in ("x", "y") or len(first.position_m) != 3 or
            abs(first.position_m[int(normal == "y")]) > 1.e-12):
        raise ValueError("Expected a vertical mirror through the common phase origin")
    n = len(first.phi_deg)-1
    shape = (n+1, len(first.theta_deg), 2)
    if (n < 2 or (normal == "x" and n % 2) or first.field.shape != shape or
            second.field.shape != shape or
            not np.allclose(first.phi_deg, np.linspace(0., 360., n+1), rtol=0., atol=1.e-7) or
            not np.allclose(second.field[0], second.field[-1], rtol=1.e-6, atol=1.e-8)):
        raise ValueError("The reflected grid must cover both polarizations and close at 360 degrees")
    a, b = np.asarray(voltage_first_v, complex), np.asarray(voltage_second_v, complex)
    p, s = np.asarray(partner), np.asarray(orientation)
    if (a.ndim != 1 or a.size == 0 or a.shape != b.shape or not np.isfinite([a, b]).all()
            or p.shape != a.shape or p.dtype.kind not in "iu" or s.dtype.kind not in "iu"
            or s.shape != a.shape or not np.array_equal(np.sort(p), np.arange(len(a)))
            or not np.isin(s, [-1, 1]).all()):
        raise ValueError("Use finite terminal vectors and a signed one-to-one correspondence")

    # The azimuthal unit vector reverses under a vertical reflection.
    index = ((n//2 if normal == "x" else 0)-np.arange(n+1)) % n
    image = replace(second, sha256="", field=second.field[index]*np.array([sign, -sign]))
    q = field_pair(first, image, phase_first_deg=phase_first_deg,
                   phase_second_deg=phase_second_deg)
    if q.difference_share is None or min(q.first, q.second) <= 0:
        raise ValueError("Both fields must be nonzero")

    def align(v, watts, deg):
        return v*np.exp(-1j*math.radians(deg % 360))/math.sqrt(watts)

    scale = max(np.max(abs(x)) for x in (a.real, a.imag, b.real, b.imag))
    if not scale:
        raise ValueError("Zero joint terminal norm")
    # A common scale cancels in the ratio. Real division also handles
    # subnormal phasors without forming the reciprocal of their maximum.
    x = align(a.real/scale+1j*(a.imag/scale), first.incident_w, phase_first_deg)
    y = align(b.real/scale+1j*(b.imag/scale), second.incident_w, phase_second_deg)
    scale = max(np.max(abs(x)), np.max(abs(y)))
    x, y = x/scale, sign*s.astype(float)*y[p]/scale
    den = math.hypot(np.linalg.norm(x), np.linalg.norm(y))*math.sqrt(2.)
    v = float(np.linalg.norm(x-y)/den)
    return ReflectedPair(math.sqrt(q.difference_share), v, len(a))
