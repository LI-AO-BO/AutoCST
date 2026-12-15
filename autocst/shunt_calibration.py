"""Estimate reflection and terminal voltage from two reciprocal one-shunt states."""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass


def _admittance(value):
    y = complex(value)
    if not cmath.isfinite(y) or y.real < 0:
        raise ValueError("Expected a finite passive shunt in siemens")
    return y


def _fractions(r, v, y):
    # Unknown modes and losses can take the remaining power. Never rescale the result.
    try:
        reflected = abs(r)**2
        loss = y.real*abs(v)**2
        total = reflected+loss
    except OverflowError as exc:
        raise ValueError("Power outside the numerical range") from exc
    if not math.isfinite(total):
        raise ValueError("Non-finite power")
    return reflected, loss, total


@dataclass(frozen=True)
class TerminalSample:
    """One power-normalized complex sample at the incident mode's reference plane."""

    y_s: complex
    v_rms_per_sqrt_w: complex
    reflection: complex

    def __post_init__(self):
        y = _admittance(self.y_s)
        v, r = complex(self.v_rms_per_sqrt_w), complex(self.reflection)
        if not cmath.isfinite(v) or not cmath.isfinite(r) or v == 0:
            raise ValueError("Finite phasors and a nonzero voltage at each calibration state are required")
        _fractions(r, v, y)
        object.__setattr__(self, "y_s", y)
        object.__setattr__(self, "v_rms_per_sqrt_w", v)
        object.__setattr__(self, "reflection", r)


@dataclass(frozen=True)
class TerminalPrediction:
    reflection: complex
    v_rms_per_sqrt_w: complex
    reflection_power: float
    shunt_loss_fraction: float
    voltage_condition: float
    anchor_error: float
    anchor_power_max: float
    issues: tuple[str, ...]

    @property
    def usable(self):
        return not self.issues


def predict_shunt(first: TerminalSample, second: TerminalSample, y_s, *,
                  max_anchor_error, power_tolerance, condition_limit=1e6):
    """Change one passive shunt, keeping geometry, excitation, frequency and other loads fixed.

    Input voltage is RMS divided by the complex incident power-wave amplitude.
    Use both voltages and reflections at the SAME phase reference. Do not conjugate
    the voltage product. The second reflection checks consistency and is not fitted.
    Inspect 'usable' and 'issues' before using any returned prediction. Singular or
    ill-conditioned voltage estimates are rejected. See docs/SHUNT_CALIBRATION.md.
    """
    if (not math.isfinite(max_anchor_error) or max_anchor_error < 0 or
            not math.isfinite(power_tolerance) or power_tolerance < 0 or
            not math.isfinite(condition_limit) or condition_limit < 1):
        raise ValueError("Use finite nonnegative tolerances and a condition limit >= 1")
    y = _admittance(y_s)
    dy = second.y_s-first.y_s
    if not cmath.isfinite(dy) or dy == 0:
        raise ValueError("Use two distinct shunts with a finite difference")
    a, b = first.v_rms_per_sqrt_w, second.v_rms_per_sqrt_w
    base = first.reflection
    # 1/V is affine in Y. This condition number bounds first-order relative
    # error due to the two voltage inputs at fixed, exactly known admittances.
    w = (y-first.y_s)/dy
    left, right = (second.y_s-y)/dy, w*(a/b)
    denom = left+right
    if not cmath.isfinite(denom) or denom == 0:
        raise ValueError("Singular terminal interpolation")
    try:
        condition = (abs(left)+abs(right))/abs(denom)
    except OverflowError as exc:
        raise ValueError("Voltage condition outside the numerical range") from exc
    if not math.isfinite(condition) or condition > condition_limit:
        raise ValueError("Ill-conditioned terminal interpolation")
    v = a/denom
    r = base-.5*a*v*(y-first.y_s)
    residual = second.reflection-base+.5*a*b*dy
    if not all(cmath.isfinite(z) for z in (v, r, residual)) or not v:
        raise ValueError("Terminal estimate outside the numerical range")
    try:
        error = abs(residual)
    except OverflowError as exc:
        raise ValueError("Identity error outside the numerical range") from exc
    powers = [_fractions(t.reflection, t.v_rms_per_sqrt_w, t.y_s)[2] for t in (first, second)]
    reflected, loss, total = _fractions(r, v, y)
    issues = []
    if error > max_anchor_error:
        issues.append("anchor_identity")
    if max(powers) > 1+power_tolerance:
        issues.append("anchor_power")
    if total > 1+power_tolerance:
        issues.append("predicted_power")
    return TerminalPrediction(r, v, reflected, loss, condition, error, max(powers), tuple(issues))
