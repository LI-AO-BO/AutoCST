"""Reciprocal finite-change check from two loaded solves on the same linear structure."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class ShuntBalance:
    """Complex external changes and componentwise sums of absolute load contributions."""

    observed: np.ndarray
    exchange: np.ndarray
    tangent: np.ndarray
    sum_abs: np.ndarray
    max_error: float
    max_reciprocity_defect: float


def shunt_balance(s0, s1, y0_s, y1_s, v0, v1):
    """Check simultaneous load changes without a bare network or a fitted parameter.

    For each state supply a square external S, L passive shunt admittances (S) and
    L-by-E RMS terminal voltages divided by the incident power-wave amplitudes.
    E external ports have positive real reference impedances. Align port identities,
    reference planes, polarities, units and phases FIRST. Both states use the same
    structure, frequency and linear reciprocal embedding. Changing the admittances
    may redistribute the fields through arbitrary mutual coupling.

    exchange uses BOTH states, so it only checks consistency. tangent uses only
    the initial voltages and is a local approximation for finite changes. The
    ordinary transpose in both products is essential. No relative error is
    inferred at a null. See docs/SHUNT_DERIVATIVES.md for the derivation.
    """
    a, b, y, z, u, v = (np.asarray(q, dtype=complex) for q in (s0, s1, y0_s, y1_s, v0, v1))
    if (a.ndim != 2 or a.shape[0] == 0 or a.shape[0] != a.shape[1] or a.shape != b.shape
            or y.ndim != 1 or not y.size or y.shape != z.shape
            or u.shape != (y.size, a.shape[0]) or v.shape != u.shape):
        raise ValueError("Expected matching ExE external S, L admittances and LxE terminal voltages")
    if (any(not np.all(np.isfinite(q)) for q in (a, b, y, z, u, v))
            or np.any(y.real < 0) or np.any(z.real < 0)):
        raise ValueError("Use finite observations and passive shunts")
    try:
        with np.errstate(over="raise", invalid="raise"):
            observed = b-a
            # Form products through the load axis, avoiding an L-by-L diagonal matrix.
            left = u.T*((y-z)*0.5)
            exchange = left @ v
            tangent = left @ u
            scale = abs(left) @ abs(v)
            error = np.max(abs(exchange-observed))
            defect = max(np.max(abs(q-q.T)) for q in (a, b))
    except FloatingPointError as exc:
        raise ValueError("Balance outside numerical range") from exc
    if any(not np.all(np.isfinite(q)) for q in (observed, exchange, tangent, scale, error, defect)):
        raise ValueError("Nonfinite balance")
    return ShuntBalance(observed, exchange, tangent, scale, float(error), float(defect))
