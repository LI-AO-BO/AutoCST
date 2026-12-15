"""Residuals of a specified physical mirror symmetry in complex measurements."""
from __future__ import annotations

from dataclasses import replace
import math

import numpy as np

from .farfield import Pattern
from .field_pair import field_pair


def _parity(value):
    if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer)) or value not in (1, -1):
        raise ValueError("The reflected excitation must have a specified sign of +1 or -1")
    return int(value)


def terminal_mirror_residual(voltage_v, partner, orientation, *, source_sign):
    """Return ||(v - Mv)/2|| / ||v|| for a known terminal reflection.

    partner[j] is the zero-based measured partner of physical terminal j.
    orientation[j] is +1 if the reflected voltage arrow agrees with that
    partner's arrow, -1 otherwise. source_sign describes the reflected
    impressed source, before correcting the terminal arrows. The result is
    a voltage norm ratio, not dissipated power. Use only measured entries.
    """
    sign = _parity(source_sign)
    v = np.asarray(voltage_v, complex)
    p, s = np.asarray(partner), np.asarray(orientation)
    if (v.ndim != 1 or not v.size or p.shape != v.shape or s.shape != v.shape
            or p.dtype.kind not in "iu" or s.dtype.kind not in "iu"
            or not np.isfinite(v).all() or (p < 0).any() or (p >= v.size).any()):
        raise ValueError("Expected finite phasors, valid partner indices and integer signs")
    if (not np.array_equal(p[p], np.arange(v.size))
            or not np.isin(s, [-1, 1]).all() or not np.array_equal(s[p], s)):
        raise ValueError("Partner and arrow mapping is not an involution")
    # Rescale both sides identically to avoid overflow when squaring.
    scale = max(np.max(abs(v.real)), np.max(abs(v.imag)))
    if scale == 0:
        raise ValueError("Zero voltage norm")
    x = v.real/scale+1j*(v.imag/scale)
    reflected = sign*s.astype(float)*x[p]
    return float(np.linalg.norm(x-reflected)/(2*np.linalg.norm(x)))


def field_mirror_residual(pattern: Pattern, *, normal, source_sign):
    """Return a solid-angle-weighted field norm ratio for x=0 or y=0.

    The phase origin must lie on the mirror plane. For a vertical mirror
    the theta vector follows the reflected point, while phi reverses.
    A polar-vector source normal to the mirror has source_sign=-1.
    The same field normalization and incident phase are used on both sides.
    This ratio is independent of the common real exterior wave impedance.
    """
    sign = _parity(source_sign)
    if normal not in ("x", "y"):
        raise ValueError("Expected x or y as the normal of the reflection plane")
    if len(pattern.position_m) != 3 or abs(pattern.position_m[int(normal == "y")]) > 1e-12:
        raise ValueError("Use a phase origin in the specified mirror plane")
    n = len(pattern.phi_deg)-1
    if (n < 2 or (normal == "x" and n % 2) or
            not np.allclose(pattern.phi_deg, np.linspace(0., 360., n+1), rtol=0., atol=1e-7) or
            pattern.field.shape != (n+1, len(pattern.theta_deg), 2)):
        raise ValueError("Reflection must map the complex grid onto itself")
    index = ((n//2 if normal == "x" else 0)-np.arange(n+1)) % n
    image = replace(pattern, sha256="", field=pattern.field[index]*np.array([sign, -sign]))
    pair = field_pair(pattern, image, phase_first_deg=0., phase_second_deg=0.)
    if pair.difference_share is None:
        raise ValueError("Zero far-field norm")
    return math.sqrt(pair.difference_share)
