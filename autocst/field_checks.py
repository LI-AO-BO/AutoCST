"""CST ASCII export checks for the incoming, normally incident Floquet modes."""
from __future__ import annotations

import math
from pathlib import Path
import re


def read_vectors(path: Path, unit: str) -> dict:
    """Read a real/imaginary Cartesian vector grid in mm, rejecting incompatible exports."""
    with path.open(encoding="utf-8-sig") as stream:
        header = re.findall(r"(\w+)\s*\[([^]]+)\]", next(stream, ""))
        expected = [(axis, "mm") for axis in "xyz"] + [(axis+part, unit) for axis in "xyz" for part in ("Re", "Im")]
        if header != expected or set(next(stream, "").strip()) != {"-"}:
            raise ValueError("Unexpected vector components, coordinates or field units")
        nodes = {}
        for line in stream:
            if not line.strip():
                continue
            row = [float(t) for t in line.split()]
            if len(row) != 9 or not all(math.isfinite(q) for q in row):
                raise ValueError("Require finite 3D complex vector samples")
            key = tuple(row[:3])
            if key in nodes:
                raise ValueError("Duplicate field sample")
            nodes[key] = tuple(complex(row[k], row[k+1]) for k in (3, 5, 7))
    if not nodes:
        raise ValueError("Missing field samples")
    return nodes


def read_surface(path: Path) -> list:
    """Read face samples with area weights, preserving the complex Cartesian components."""
    with path.open(encoding="utf-8-sig") as stream:
        header = re.findall(r"(\w+)\s*\[([^]]+)\]", next(stream, ""))
        expected = [(a, "mm") for a in "xyz"]
        expected += [("K"+a+p, "A/m") for a in "xyz" for p in ("Re", "Im")]
        if header != [*expected, ("Area", "mm^2")] or set(next(stream, "").strip()) != {"-"}:
            raise ValueError("Expected complex surface current in A/m with areas in mm^2")
        rows = []
        for line in stream:
            if not line.strip():
                continue
            values = [float(t) for t in line.split()]
            if len(values) != 10 or not all(math.isfinite(v) for v in values) or values[9] <= 0:
                raise ValueError("Require finite field values and positive face areas")
            rows.append(values)
    if not rows:
        raise ValueError("No surface-current samples")
    return rows


def _weights(coords):
    # Endpoint-inclusive, possibly nonuniform trapezoidal rule. Coordinates are mm.
    return {v: .5e-3 * (coords[min(i+1, len(coords)-1)] - coords[max(i-1, 0)])
            for i, v in enumerate(coords)}


def check_mode(electric: Path, magnetic: Path, *, period_mm: float, z_mm: float, incident_w: float) -> dict:
    """Incoming power at Zmax points in -z. Keep both vector phasors and their signs."""
    e = read_vectors(electric, "V/m")
    h = read_vectors(magnetic, "A/m")
    if e.keys() != h.keys():
        raise ValueError("Electric and magnetic sample grids differ")
    x, y, z = (sorted({p[i] for p in e}) for i in range(3))
    if (len(z) != 1 or abs(z[0] - z_mm) > 1e-5 or len(e) != len(x)*len(y)
            or any(len(axis) < 2 or abs(axis[0]+period_mm/2) > 1e-5 or
                   abs(axis[-1]-period_mm/2) > 1e-5 for axis in (x, y))):
        raise ValueError("Expected one full rectangular Zmax port plane with both boundaries")
    if not all(math.isfinite(v) and v > 0 for v in (incident_w, period_mm, z_mm)):
        raise ValueError("Require positive incident power and geometry")
    wx, wy = _weights(x), _weights(y)
    mean_e, mean_h = [0j]*3, [0j]*3
    incident = 0.
    for key in e:
        area = wx[key[0]] * wy[key[1]]
        ex, ey, _ = e[key]
        hx, hy, _ = h[key]
        incident -= .5 * (ex*hy.conjugate() - ey*hx.conjugate()).real * area
        for i in range(3):
            mean_e[i] += e[key][i] * area / (period_mm*1e-3)**2
            mean_h[i] += h[key][i] * area / (period_mm*1e-3)**2
    largest = max(range(3), key=lambda i: abs(mean_e[i]))
    amplitude = abs(mean_e[largest])
    if amplitude <= 1e-12:
        raise ValueError("No identifiable plane wave at normal incidence")
    impurity = max(abs(mean_e[i]) for i in range(3) if i != largest) / amplitude
    variation = max(abs(v[i]-mean_e[i]) for v in e.values() for i in range(3)) / amplitude
    error = abs(incident / incident_w - 1)
    return {"grid_xy": [len(x), len(y)], "plane_z_mm": z[0], "dominant_e_axis": "xyz"[largest],
            "mean_e_v_per_m": [[v.real, v.imag] for v in mean_e],
            "mean_h_a_per_m": [[v.real, v.imag] for v in mean_h],
            "inward_w": incident, "reference_w": incident_w, "relative_power_error": error,
            "e_nondominant_ratio": impurity, "e_variation_ratio": variation,
            "passed": error < 1e-3 and largest != 2 and impurity < 1e-3 and variation < 1e-3}
