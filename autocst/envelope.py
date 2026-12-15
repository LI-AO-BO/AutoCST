"""Conservative perturbation estimates for independent shunts on a fixed power-wave network."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .reterminate import LoadedResponse, reterminate


@dataclass(frozen=True)
class LoadEnvelope:
    nominal: LoadedResponse
    feedback: np.ndarray
    max_row_sum: float
    voltage_abs: np.ndarray
    external_change_abs: np.ndarray


def load_envelope(s, z_ref_ohm, y_s, radius_s, *, condition_limit=1e10):
    """Enclose simultaneous changes |delta Y_l| <= radius_s[l] at every shunt.

    External excitation columns have unit incident amplitude in sqrt(W). voltage_abs
    bounds absolute RMS voltage per sqrt(W), external_change_abs bounds changes in
    complex S relative to the nominal termination. No reciprocity assumption. Requires
    the nonnegative load feedback matrix to have maximum row sum strictly below 1.
    Failure of this sufficient test means the estimate is inconclusive. Numerical
    results use floating point and do not include errors in the supplied network.
    """
    base = reterminate(s, z_ref_ohm, y_s, condition_limit=condition_limit)
    n = len(base.external_s)
    y = np.asarray(y_s, dtype=complex)
    z = np.asarray(z_ref_ohm, dtype=complex).real[n:]
    s = np.asarray(s, dtype=complex)
    r = np.asarray(radius_s, dtype=complex)
    if r.shape != y.shape or not np.all(np.isfinite(r)) or np.any(r.imag != 0) or np.any(r.real < 0):
        raise ValueError("Provide one real, finite, nonnegative admittance radius per load")
    r = r.real
    with np.errstate(over="raise", divide="raise", invalid="raise"):
        ident = np.eye(len(y))
        g = (1-z*y)/(1+z*y)
        # Extra shunt current flows into the terminated network. With matched external
        # ports its incident load waves solve (I - Gamma S_LL) a = sqrt(z)/(1+zY) i.
        a = ident - g[:, None]*s[n:, n:]
        if np.linalg.cond(a) > condition_limit:
            raise ValueError("Ill-conditioned current response")
        inj = np.linalg.solve(a, np.diag(np.sqrt(z)/(1+z*y)))
        impedance = np.sqrt(z)[:, None]*((ident+s[n:, n:]) @ inj)
        feedback = abs(impedance)*r
        rho = float(feedback.sum(axis=1).max())
        if not np.isfinite(rho) or rho >= 1:
            raise ValueError("Inconclusive load enclosure: row sum must be below one")
        system = ident-feedback
        if (1+rho)/(1-rho) > condition_limit or np.linalg.cond(system) > condition_limit:
            raise ValueError("Insufficient numerical margin in load enclosure")
        # |V| <= |V0| + feedback @ |V|. A nonnegative inverse gives a bound per port.
        v0 = abs(base.load_voltage)
        u = np.linalg.solve(system, v0)
        if rho > 0:
            gap = np.maximum(v0+feedback @ u-u, 0).max(axis=0)
            scale = np.abs(u).max(axis=0)
            u += (gap + 64*np.finfo(float).eps*scale)/(1-rho)
        swing = abs(s[:n, n:] @ inj) @ (r[:, None]*u)
    if (not np.all(np.isfinite(u)) or not np.all(np.isfinite(swing))
            or np.any(u < v0+feedback @ u)):
        raise ValueError("Invalid numerical load enclosure")
    return LoadEnvelope(base, feedback, rho, u, swing)
