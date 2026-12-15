"""Diagnose a sphere-power mismatch without rescaling, fitting a peak or running a solver."""
from __future__ import annotations

import argparse
import json
import math

import numpy as np

from .farfield import Pattern, read_ffs
from .reterminate import field_error


def _weights(grid, limit):
    a = np.asarray(grid, dtype=float)
    if (a.ndim != 1 or len(a) < 3 or len(a) % 2 != 1
            or not np.allclose(a, np.linspace(0., limit, len(a)), rtol=0, atol=1e-8)):
        raise ValueError("Simpson integration requires a uniform full grid with an even number of intervals")
    w = np.ones(len(a))
    w[1:-1:2] = 4.
    w[2:-1:2] = 2.
    return w*(math.radians(limit)/(3*(len(a)-1)))


def integrate_samples(p: Pattern):
    """Cross-check the native trapezoid integral with tensor-product composite Simpson weights."""
    phi = _weights(p.phi_deg, 360.)
    theta = _weights(p.theta_deg, 180.)*np.sin(np.deg2rad(p.theta_deg))
    if p.field.shape != (len(phi), len(theta), 2) or not np.isfinite(p.field).all():
        raise ValueError("Expected finite theta and phi fields at every sample")
    if not np.allclose(p.field[0], p.field[-1], rtol=1e-6, atol=1e-8):
        raise ValueError("Inconsistent azimuth seam")
    if not math.isfinite(p.radiated_w) or p.radiated_w <= 0:
        raise ValueError("Missing radiated-power reference")
    value = float(phi @ p.intensity() @ theta)
    trap = p.audit()["integrated_w"]
    if not math.isfinite(value) or value <= 0:
        raise ValueError("Nonpositive or nonfinite integrated power")
    return {"sha256": p.sha256, "samples": [len(phi), len(theta)],
            "radiated_w": p.radiated_w, "trapezoid_w": trap, "simpson_w": value,
            "trap_minus_header_rel": trap/p.radiated_w-1, "simpson_minus_header_rel": value/p.radiated_w-1,
            "rules_diff_over_header": abs(value-trap)/p.radiated_w}


def compare_samples(coarse: Pattern, fine: Pattern):
    """Require nested scans with matched source metadata. Verify the run and source separately.

    Both exports must use peak fields at 1 m in vacuum. The reference stays the native radiated
    power in the header, even when it disagrees with both angular integrals.
    """
    if (coarse.position_m != fine.position_m or coarse.frequency_hz != fine.frequency_hz
            or not math.isfinite(coarse.frequency_hz) or coarse.frequency_hz <= 0
            or not np.isfinite(coarse.position_m).all()):
        raise ValueError("Different origin or frequency")
    for key in ("radiated_w", "accepted_w", "incident_w"):
        a, b = getattr(coarse, key), getattr(fine, key)
        if not (0 < a < math.inf and 0 < b < math.inf and math.isclose(a, b, rel_tol=1e-7)):
            raise ValueError("Different power references")
    left, right = integrate_samples(coarse), integrate_samples(fine)
    strides = []
    for old, new in ((coarse.phi_deg, fine.phi_deg), (coarse.theta_deg, fine.theta_deg)):
        step, remainder = divmod(len(new)-1, len(old)-1)
        if step < 1 or remainder or not np.allclose(old, new[::step], rtol=0., atol=1e-8):
            raise ValueError("Grids are not nested")
        strides.append(step)
    if strides == [1, 1]:
        raise ValueError("A finer grid is required")
    shared = fine.field[::strides[0], ::strides[1]]
    return {"coarse": left, "fine": right, "phi_theta_strides": strides,
            "common_grid_relative_field_error": field_error(shared, coarse),
            "simpson_change_over_header": abs(left["simpson_w"]-right["simpson_w"])/coarse.radiated_w}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("coarse")
    parser.add_argument("fine")
    args = parser.parse_args()
    print(json.dumps(compare_samples(read_ffs(args.coarse), read_ffs(args.fine)), indent=2, allow_nan=False))
