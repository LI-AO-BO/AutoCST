"""Reuse complex measurements from fixed-source experiments with different shunts."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class ShuntMix:
    """Affine weights, mixed voltages and residuals in physical terminal order."""

    weights: np.ndarray
    voltage_v: np.ndarray
    residual_a: np.ndarray
    condition: float

    def combine(self, observables):
        """Combine linear phasors sharing calibration order and source amplitude/phase."""
        data = np.asarray(observables, dtype=complex)
        if data.ndim < 1 or data.shape[0] != self.weights.size or not np.isfinite(data).all():
            raise ValueError("Expected one finite phasor table per calibration")
        with np.errstate(over="ignore", invalid="ignore"):
            out = np.tensordot(self.weights, data, axes=(0, 0))
        if not np.isfinite(out).all():
            raise ValueError("Nonfinite combined observable")
        return out


def mix_shunts(admittance_s, voltage_v, target_s, *, rcond=1.e-9):
    """Fit one new set of passive shunts using K calibrated states, 2 <= K <= L+1.

    Inputs are K by L admittances in siemens and complex voltages in V, and
    an L-vector of new admittances. All observations need an identical linear
    embedding, geometry, frequency, terminal coordinates, sign conventions and
    fixed incident excitation. Each terminal has one parallel admittance.

    Each calibration solves the same interior equations. Weights summing to
    one preserve the excitation and any fixed direct signal. The remaining
    defect in the target boundary condition is the weighted sum of
    (Y_cal - Y_target) * V_cal, in A. Minimize its Euclidean norm over complex
    weights. Mixing is linear without conjugating phasors. The least-squares
    objective uses squared magnitudes. A small residual alone provides no
    output-error guarantee; a resonance can amplify even a small defect.

    Cost O(L (K-1)^2) for the fit. No square L-port operator is constructed.
    """
    y, v, q = (np.asarray(x, dtype=complex) for x in (admittance_s, voltage_v, target_s))
    if y.ndim != 2 or y.shape != v.shape or q.shape != (y.shape[1],):
        raise ValueError("Expected K by L calibration rows and an L-vector target")
    k, n = y.shape
    if not 2 <= k <= n+1:
        raise ValueError("Expected between 2 and L+1 rows")
    if any(not np.isfinite(a).all() for a in (y, v, q)) or (y.real < 0).any() or (q.real < 0).any():
        raise ValueError("Expected finite values and passive shunts")
    if type(rcond) not in (float, int) or not math.isfinite(rcond) or not 0. < rcond < 1.:
        raise ValueError("Expected a relative cutoff strictly between 0 and 1")
    try:
        with np.errstate(over="raise", invalid="raise"):
            defects = (y-q)*v
            design = (defects[1:]-defects[0]).T
            params, _, rank, singular = np.linalg.lstsq(design, -defects[0], rcond=rcond)
            if rank != k-1:
                raise ValueError("Insufficient independent calibration responses at this target")
            w = np.r_[1-params.sum(), params]
            voltage = w @ v
            residual = w @ defects
            condition = float(singular[0]/singular[-1])
    except (FloatingPointError, np.linalg.LinAlgError) as exc:
        raise ValueError("Failed to resolve calibration weights") from exc
    if (not all(np.isfinite(a).all() for a in (w, voltage, residual)) or
            not math.isfinite(condition) or abs(w.sum()-1) > 1.e-8):
        raise ValueError("Invalid weights or phasors")
    return ShuntMix(w, voltage, residual, condition)
