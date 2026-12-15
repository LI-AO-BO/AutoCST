"""Separate the change caused by a control from its background across two solves."""
from __future__ import annotations

from dataclasses import dataclass
import math
import numbers

import numpy as np


@dataclass(frozen=True)
class StepAgreement:
    """All ratios use the check data as reference. Undefined ratios are None."""

    reference_relative_error: float | None
    final_relative_error: float | None
    change_relative_error: float | None
    change_norm_ratio: float | None
    in_phase_cosine: float | None


def field_step(before, estimate, check_before, check_after, *, weights) -> StepAgreement:
    """Compare two complex increments on matching rows, without fitting a phase.

    Each array has shape (samples, components). Use the same units, components,
    physical positions, source and incident phase on both sides. For angular
    samples use solid-angle weights and omit a duplicated seam exactly once.
    Zero-weight samples do not contribute. The caller verifies solver identity,
    geometry, matching control states and power checks independently.
    """
    arrays = [np.asarray(q) for q in (before, estimate, check_before, check_after)]
    shape = arrays[0].shape
    if (len(shape) != 2 or 0 in shape or
            any(a.shape != shape or a.dtype.kind not in "uifc" or not np.isfinite(a).all()
                for a in arrays)):
        raise ValueError("Expected four finite matrices of identical shape")
    w = np.asarray(weights)
    if (w.shape != (shape[0],) or w.dtype.kind not in "uif" or not np.isfinite(w).all()
            or np.min(w) < 0 or np.max(w) <= 0):
        raise ValueError("Expected a finite nonnegative weight per row with positive sum")

    def ratio(x, y):
        return x/y if y else None

    try:
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            a, b, c, d = (q.astype(np.complex128, copy=False) for q in arrays)
            w = w.astype(np.float64, copy=False)
            scale = (np.sqrt(w)/math.sqrt(float(w.max())))[:, None]

            def norm(v):
                # Normalize each vector before squaring, including small changes.
                x = np.abs(v*scale)
                m = float(x.max())
                value = m*math.sqrt(float(np.sum((x/m)**2))) if m else 0.
                if not math.isfinite(value):
                    raise ValueError("Norm outside numerical range")
                return value

            x, y = b-a, d-c
            nx, ny = norm(x), norm(y)
            cosine = None
            if nx and ny:
                cosine = float(np.vdot((scale*x)/nx, (scale*y)/ny).real)
                if not abs(cosine) <= 1+1.e-12:
                    raise ValueError("Inconsistent weighted inner product")
                cosine = min(1., max(-1., cosine))
            values = (ratio(norm(a-c), norm(c)), ratio(norm(b-d), norm(d)),
                      ratio(norm(x-y), ny), ratio(nx, ny), cosine)
    except (OverflowError, FloatingPointError) as exc:
        raise ValueError("Step comparison outside numerical range") from exc
    if any(v is not None and not math.isfinite(v) for v in values):
        raise ValueError("Step comparison outside numerical range")
    return StepAgreement(*values)


@dataclass(frozen=True)
class GainChoice:
    """A binary target-gain decision, distinct from any beam or power acceptance."""

    predicted_change_db: float
    checked_change_db: float
    change_error_db: float
    take_step: bool
    checked_take_step: bool
    realized_change_db: float
    regret_db: float


def gain_choice(before_dbi, estimate_dbi, check_before_dbi, check_after_dbi, *, tie_db=0.) -> GainChoice:
    """Choose the larger target realized gain. Stay at the reference on ties.

    The two baselines may differ. Changes are log ratios within each pair.
    Regret uses the better unrounded check result, even inside the tie band.
    """
    values = before_dbi, estimate_dbi, check_before_dbi, check_after_dbi, tie_db
    if (any(not isinstance(v, numbers.Real) or isinstance(v, bool) for v in values)
            or tie_db < 0):
        raise ValueError("Expected finite real dBi and a nonnegative tie width in dB")
    try:
        a, b, c, d, eps = map(float, values)
    except OverflowError as exc:
        raise ValueError("Gains outside numerical range") from exc
    est, actual = b-a, d-c
    if not all(math.isfinite(v) for v in (est, actual, est-actual, eps)):
        raise ValueError("Gains outside numerical range")
    take = est > eps
    realized = actual if take else 0.
    return GainChoice(est, actual, abs(est-actual), take, actual > eps, realized,
                      max(0., actual)-realized)
