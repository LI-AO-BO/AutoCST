"""Interpolate a single variable shunt in a fixed linear network, one frequency at a time."""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np


def _capacitances(values):
    u = np.asarray(values)
    if u.dtype.kind not in "iuf" or u.ndim != 1 or not len(u):
        raise ValueError("Use a nonempty vector of real shunt capacitances in pF")
    x = u.astype(float)
    if not np.isfinite(x).all() or np.any(x <= 0):
        raise ValueError("Use finite positive capacitances")
    return x


@dataclass(frozen=True)
class ShuntFit:
    """Rational interpolation over the observed range. Rows are states, columns are frequencies."""
    limits_pf: tuple[float, float]
    coefficients: np.ndarray
    fit_error: np.ndarray
    leave_one_out_error: np.ndarray
    min_denominator: np.ndarray
    condition: np.ndarray

    def predict(self, capacitance_pf):
        x = _capacitances(capacitance_pf)
        lo, hi = self.limits_pf
        if np.any(x < lo) or np.any(x > hi):
            raise ValueError("Outside the calibration interval")
        return _evaluate((x-lo)/(hi-lo)*2-1, self.coefficients)


def _evaluate(x, coefficients):
    a, b, d = coefficients
    with np.errstate(invalid="raise", divide="raise", over="raise"):
        return (a + x[:, None]*b)/(1 + x[:, None]*d)


def _solve(x, y, floor):
    coefficients, distance, condition = [], [], []
    for trace in y.T:
        # At fixed frequency an affine shunt gives a fractional-linear external response.
        design = np.column_stack([np.ones_like(x), x, -x*trace])
        fit, _, rank, singular = np.linalg.lstsq(design, trace, rcond=None)
        if rank != 3 or not np.isfinite(fit).all():
            raise ValueError("The measured states cannot identify a single-shunt response")
        d = fit[2]
        # Exact denominator minimum for all real x in [-1,1], including between samples.
        nearest = np.clip(-d.real/abs(d)**2, -1, 1) if d else 0.
        margin = abs(1+d*nearest)
        if margin < floor:
            raise ValueError("The fitted shunt has a pole or a small denominator in the interval")
        coefficients.append(fit)
        distance.append(margin)
        condition.append(singular[0]/singular[-1])
    return np.array(coefficients).T, np.array(distance), np.array(condition)


def fit_shunt(capacitance_pf, response, *, min_denominator=1e-6):
    """Fit a complex response without phase unwrapping or a frequency interpolation.

    Give at least four distinct states and a shared frequency grid. Only one shunt
    may change. Report absolute complex residuals, including withheld endpoints.
    Algebraic least squares does not enforce passivity, certify a mesh, or estimate
    the errors between the observed points. Never replace native checks by the fit.
    """
    x = _capacitances(capacitance_pf)
    y = np.asarray(response, dtype=complex)
    if len(x) < 4 or len(set(x)) != len(x):
        raise ValueError("Require at least four distinct states for a held-out check")
    if y.ndim != 2 or y.shape[0] != len(x) or not y.shape[1] or not np.isfinite(y).all():
        raise ValueError("Use a finite complex array of states by frequencies")
    if not math.isfinite(min_denominator) or not 0 < min_denominator <= 1:
        raise ValueError("Set a positive denominator floor no greater than one")
    lo, hi = float(x.min()), float(x.max())
    scaled = (x-lo)/(hi-lo)*2-1
    fit, margin, condition = _solve(scaled, y, min_denominator)
    train = abs(_evaluate(scaled, fit)-y)
    loo = np.empty_like(train)
    for i in range(len(x)):
        use = np.arange(len(x)) != i
        held, _, _ = _solve(scaled[use], y[use], min_denominator)
        loo[i] = abs(_evaluate(scaled[i:i+1], held)[0]-y[i])
    for v in (fit, train, loo, margin, condition):
        if not np.isfinite(v).all():
            raise ValueError("Nonfinite fit")
        v.setflags(write=False)
    return ShuntFit((lo, hi), fit, train, loo, margin, condition)
