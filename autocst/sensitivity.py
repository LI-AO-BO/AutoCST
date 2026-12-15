"""First derivatives for a fixed linear multiport with independently terminated shunt ports."""
from __future__ import annotations

import numpy as np

from .reterminate import reterminate


def shunt_jacobian(s, z_ref_ohm, y_s, dy_du, *, condition_limit=1e10):
    """Differentiate external scattering with respect to real controls.

    dy_du[l, k] is the complex slope of shunt l in siemens per unit of control k.
    Returns dS_ext[i, j, k], with incident port j, observed port i. The external
    ports precede all shunts. One control can change multiple shunts. This expression
    includes all mutual loading and assumes fixed reference planes, impedance, bare S,
    and power-wave convention. It does not assume a reciprocal bare network.
    """
    net = reterminate(s, z_ref_ohm, y_s, condition_limit=condition_limit)
    s = np.asarray(s, dtype=complex)
    n = len(net.external_s)
    z = np.asarray(z_ref_ohm, dtype=complex).real[n:]
    y = np.asarray(y_s, dtype=complex)
    slopes = np.asarray(dy_du, dtype=complex)
    if (slopes.ndim != 2 or slopes.shape[0] != len(y) or slopes.shape[1] == 0
            or not np.all(np.isfinite(slopes))):
        raise ValueError("Expected finite load-by-control slopes, at least one real control")

    with np.errstate(over="raise", invalid="raise", divide="raise"):
        gamma = (1-z*y)/(1+z*y)
        dg = (-2*z/(1+z*y)**2)[:, None]*slopes
        outgoing = s[n:] @ net.incident
        # da_L = dGamma b_L + Gamma S_LL da_L. Apply S_EL to this solve from the left.
        # This is an algebraic transpose, including for nonreciprocal networks.
        a = np.eye(len(y)) - gamma[:, None]*s[n:, n:]
        if np.linalg.cond(a) > condition_limit:
            raise ValueError("Differentiated closure is ill-conditioned")
        left = np.linalg.solve(a.T, s[:n, n:].T).T
        result = np.einsum("il,lj,lk->ijk", left, outgoing, dg)
    if not np.all(np.isfinite(result)):
        raise ValueError("Nonfinite external derivative")
    return result
