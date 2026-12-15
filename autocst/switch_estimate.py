"""Prospective binary-load S increments from two calibrated terminal voltage tables."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SwitchEstimate:
    """K by E by E estimates of Delta S relative to the all-zero configuration."""

    tangent: np.ndarray
    two_state: np.ndarray


def switch_estimate(y_zero_s, y_one_s, v_zero, v_one, states):
    """Predict increments before solving any mixed binary state.

    Use the same reciprocal linear embedding, frequency, real port impedances,
    terminal order and polarities in both calibrations. y_zero_s and y_one_s
    are L passive shunt admittances (S). v_zero and v_one are L by E complex
    RMS voltages per incident power-wave amplitude (V/sqrt(W)) measured with
    ALL switches in the indicated state. states is a K by L array of bits.

    tangent uses the initial voltages twice. two_state uses the all-one voltage
    on each changed branch as a proxy for its unknown mixed-state voltage. This
    last estimate is exact at the two calibration states for ideal inputs. It
    can fail for a mixture because interacting branches redistribute current.
    Neither result is a new solver observation or a guaranteed passive S.
    """
    y, z, u, v = (np.asarray(a, dtype=complex) for a in (y_zero_s, y_one_s, v_zero, v_one))
    bits = np.asarray(states)
    if (y.ndim != 1 or not y.size or z.shape != y.shape or u.ndim != 2 or
            u.shape[0] != y.size or u.shape[1] == 0 or v.shape != u.shape):
        raise ValueError("Expected L admittances and L by E normalized voltages")
    if (bits.ndim != 2 or not bits.shape[0] or bits.shape[1] != y.size or
            bits.dtype.kind not in "biuf" or not np.all((bits == 0) | (bits == 1))):
        raise ValueError("Expected a nonempty K by L table of binary states")
    if (any(not np.isfinite(a).all() for a in (y, z, u, v)) or
            (y.real < 0).any() or (z.real < 0).any()):
        raise ValueError("Expected finite data and passive admittances")
    # Contract on the load index. No conjugation or L-by-L diagonal matrix.
    # Work scales as O(K L E^2). Row streaming avoids a K by L by E temporary.
    try:
        with np.errstate(over="raise", invalid="raise"):
            left = 0.5*(y-z)[:, None]*u
            first = np.empty((bits.shape[0], u.shape[1], u.shape[1]), dtype=complex)
            calibrated = np.empty_like(first)
            for i, row in enumerate(bits):
                terms = (row[:, None]*left).T
                first[i] = terms @ u
                calibrated[i] = terms @ v
    except FloatingPointError as exc:
        raise ValueError("Outside numerical range") from exc
    if not np.isfinite(first).all() or not np.isfinite(calibrated).all():
        raise ValueError("Nonfinite increment")
    return SwitchEstimate(first, calibrated)
