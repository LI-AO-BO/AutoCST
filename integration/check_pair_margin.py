"""Check whether two assumed complex error disks can change a reflection decision."""
from __future__ import annotations

import argparse
import cmath
import json
import math


def pair_margin(r0, r1, radius0, radius1, *, min_co_power, min_separation_deg):
    """Outer bounds, conditional on the specified absolute complex errors and passivity.

    These radii are supplied assumptions, never inferred from the calibration residual.
    Both phasors must have the same reference plane, mode and normalization. See
    docs/SHUNT_CALIBRATION.md. A borderline case needs a separate full-wave check.
    """
    if not 0 < min_co_power <= 1 or not 0 <= min_separation_deg <= 180:
        raise ValueError("Power must be in (0,1] and angle in [0,180] degrees")
    a, b = complex(r0), complex(r1)
    power = []
    angles = []
    for z, e in ((a, radius0), (b, radius1)):
        if not cmath.isfinite(z) or not math.isfinite(e) or e < 0:
            raise ValueError("Use finite phasors with finite nonnegative radii")
        try:
            amplitude = abs(z)
        except OverflowError as exc:
            raise ValueError("Magnitude outside the numerical range") from exc
        if amplitude-e > 1:
            raise ValueError("Error disk and passive unit disk do not intersect")
        power.append([max(0., amplitude-e)**2, min(1., amplitude+e)**2])
        # A disk containing the origin does not define a stable phase.
        angles.append(math.degrees(math.asin(e/amplitude)) if e < amplitude else None)
    if None in angles:
        separation = [0., 180.]
    else:
        d = abs(math.degrees(math.remainder(cmath.phase(a)-cmath.phase(b), 2*math.pi)))
        separation = [max(0., d-sum(angles)), min(180., d+sum(angles))]
    try:
        distance, budget = abs(a-b), radius0+radius1
    except OverflowError as exc:
        raise ValueError("Distance outside the numerical range") from exc
    if not math.isfinite(distance) or not math.isfinite(budget):
        raise ValueError("Distance or error budget outside the numerical range")
    modulation = [(max(0., distance-budget)*.5)**2, (min(2., distance+budget)*.5)**2]
    lower, upper = (min(p[k] for p in power) for k in (0, 1))
    if upper < min_co_power or separation[1] < min_separation_deg:
        status = "conditional_fail"
    elif lower >= min_co_power and separation[0] >= min_separation_deg:
        status = "conditional_pass"
    else:
        status = "recheck"
    return dict(status=status, power=power, min_power=[lower, upper], separation_deg=separation,
                modulation_squared=modulation, phase_defined=all(v is not None for v in angles))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for i in range(2):
        parser.add_argument(f"--r{i}", type=complex, required=True, help="Complex reflection using j")
        parser.add_argument(f"--radius{i}", type=float, required=True)
    parser.add_argument("--min-co-power", type=float, required=True)
    parser.add_argument("--min-separation-deg", type=float, required=True)
    params = vars(parser.parse_args())
    try:
        report = pair_margin(**params)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
