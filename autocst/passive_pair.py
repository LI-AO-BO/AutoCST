"""Necessary two-state reflection conditions for one scalar load in fixed passive surroundings."""
from __future__ import annotations

import math


def phase_screen(y0_s, y1_s, *, min_power, min_separation_deg):
    """Screen co-polar power fractions and a shortest phase separation at one frequency.

    The states must differ only in their single terminal admittance (siemens).
    Both include any permanent parallel branches at the same reference plane.
    The response is a single normalized reflection coefficient for the same incident
    mode. Model assumptions and the meaning of an inconclusive result are in
    docs/PASSIVE_PAIR.md. Decimal comparisons near the boundary need separate review.
    """
    if (not math.isfinite(min_power) or not 0 < min_power <= 1 or
            not math.isfinite(min_separation_deg) or not 0 < min_separation_deg <= 180):
        raise ValueError("Use power in (0, 1] and phase separation in (0, 180] degrees")
    a, b = complex(y0_s), complex(y1_s)
    if not all(math.isfinite(v.real) and math.isfinite(v.imag) and v.real >= 0 for v in (a, b)):
        raise ValueError("Admittances must be finite and passive")
    dy = abs(b-a)
    g = math.sqrt(a.real)*math.sqrt(b.real)
    sine = math.sin(math.radians(min_separation_deg)/2)
    needed = 2*math.sqrt(min_power)*sine
    if not math.isfinite(dy) or not math.isfinite(g) or needed <= 0:
        raise ValueError("Numerical range exceeded")
    g_limit = (dy/needed)*(.5*(1-min_power))
    if not math.isfinite(g_limit):
        raise ValueError("Numerical range exceeded")
    if dy == 0:
        distance = angle = power = 0.
        status = "identical"
    elif g == 0:
        # The dissipative bound is vacuous when either state is lossless.
        distance, angle, power, status = 2., 180., 1., "lossless_endpoint"
    else:
        ratio = .5*(dy/g)
        if ratio == 0 or not math.isfinite(ratio):
            raise ValueError("Numerical range exceeded")
        distance = min(2., ratio*(1-min_power))
        angle = math.degrees(2*math.asin(min(1., distance/(2*math.sqrt(min_power)))))
        power = (ratio/(math.hypot(ratio, sine)+sine))**2
        if math.isclose(distance, needed, rel_tol=1e-12, abs_tol=0.):
            status = "boundary"
        else:
            status = "excluded" if distance < needed else "not_excluded"
    return {"status": status, "delta_y_s": dy, "geometric_conductance_s": g,
            "conductance_ceiling_s": g_limit, "required_chord": needed,
            "chord_ceiling_at_power": distance, "phase_ceiling_at_power_deg": angle,
            "power_ceiling_at_phase": power}
