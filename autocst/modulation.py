"""Stable coherent differences for a passive one-port termination on a fixed multiport."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class ModulatedResponse:
    difference: np.ndarray
    single_scatter: np.ndarray
    derivative: np.ndarray | None
    min_denominator: float


def modulation(s, first, second, ds_du=None, *, min_denominator=1e-9):
    """Compare two fixed reflection coefficients applied at the last port.

    The other ports are in incident-column order with positive real reference
    impedances. Returns the first loaded external scattering matrix minus the
    second, factored to avoid subtracting a shared large background. The optional
    complex Jacobian ds_du[i,j,k] differentiates s with respect to real controls,
    including feedback through the terminal's own reflection. No reciprocity is
    assumed. The terminal states and power-wave reference planes must be fixed.
    """
    s = np.asarray(s, dtype=complex)
    g = np.asarray([first, second], dtype=complex)
    if s.ndim != 2 or len(s) < 2 or s.shape[0] != s.shape[1] or not np.all(np.isfinite(s)):
        raise ValueError("Use a finite square matrix with the switched port last and at least one other port")
    if g.shape != (2,) or not np.all(np.isfinite(g)) or np.any(abs(g) > 1):
        raise ValueError("Use two passive scalar reflection coefficients")
    if not math.isfinite(min_denominator) or min_denominator <= 0:
        raise ValueError("Use a finite positive denominator floor")
    derivative = None
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        den = 1-g*s[-1, -1]
        margin = float(np.min(abs(den)))
        if margin < min_denominator:
            raise ValueError("A terminated response is singular or too close to a pole")
        # Difference of g / (1-g*s_tt) at the two states.
        delta = g[0]-g[1]
        scale = delta/den[0]/den[1]
        forward = s[-1, :-1]
        back = s[:-1, -1]
        path = np.outer(back, forward)
        single = delta*path
        full = scale*path
        if ds_du is not None:
            d = np.asarray(ds_du, dtype=complex)
            if d.ndim != 3 or d.shape[:2] != s.shape or d.shape[2] < 1 or not np.all(np.isfinite(d)):
                raise ValueError("Expected a finite port by port by control Jacobian")
            dpath = (d[:-1, -1, None, :]*forward[None, :, None]
                     + back[:, None, None]*d[None, -1, :-1, :])
            derivative = scale*dpath + full[:, :, None]*(g/den).sum()*d[-1, -1, :]
    if not (np.all(np.isfinite(full)) and np.all(np.isfinite(single))
            and (derivative is None or np.all(np.isfinite(derivative)))):
        raise ValueError("Nonfinite modulation response")
    return ModulatedResponse(full, single, derivative, margin)
