"""Compare two-state reflection contrasts on a shared, sampled Floquet grid. No CST launch."""
from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path

import numpy as np


def contrast(first, second):
    """Return per-sample observables with a fixed polarization, power normalization and plane.

    The two code signs contribute (r0 + r1)/2 plus or minus (r0 - r1)/2.
    A zero phasor has no angle. The squared code coefficient still exists in that case.
    """
    a, b = (np.asarray(v, dtype=complex) for v in (first, second))
    if a.ndim != 1 or not a.size or b.shape != a.shape or not np.isfinite([a, b]).all():
        raise ValueError("Require two finite complex vectors on the same nonempty axis")
    with np.errstate(over="raise", invalid="raise"):
        pa, pb = abs(a)**2, abs(b)**2
        delta = abs(a-b)**2/4
        common = abs(a+b)**2/4
        # The argument of a times conjugate(b) always follows the shorter circular arc.
        angle = abs(np.angle(a*np.conj(b), deg=True))
    if not np.isfinite([pa, pb, delta, common, angle]).all():
        raise ValueError("Non-finite reflection contrast")
    return {"co_power_first": pa.tolist(), "co_power_second": pb.tolist(),
            "separation_deg": [float(t) if valid else None for t, valid in zip(angle, (pa > 0) & (pb > 0))],
            "common_squared": common.tolist(), "modulation_squared": delta.tolist()}


def compare_states(states, *, min_co_power, center_index):
    """Rank unique pairs from {positive capacitance: co-polar trace}, with deterministic ties."""
    if (not isinstance(states, dict) or len(states) < 2 or
            any(type(k) not in (int, float) or not math.isfinite(k) or k <= 0 for k in states)):
        raise ValueError("Require at least two distinct positive capacitor values")
    if type(min_co_power) not in (int, float) or not 0 < min_co_power <= 1:
        raise ValueError("The lower power bound must be in (0,1]")
    rows = []
    for first, second in itertools.combinations(sorted(states), 2):
        d = contrast(states[first], states[second])
        score = d["modulation_squared"]
        if type(center_index) is not int or not 0 <= center_index < len(score):
            raise ValueError("Choose a sampled center index")
        floor = min(min(d["co_power_first"]), min(d["co_power_second"]))
        rows.append(dict(caps_pf=[first, second], min_co_power=floor, eligible=floor >= min_co_power,
                         worst=min(score), center=score[center_index], **d))
    return sorted(rows, key=lambda d: (not d["eligible"], -d["worst"], -d["center"], d["caps_pf"]))


def _vectors(directory):
    """Check correspondence to one saved native_sweep report, never pool IDs from other sweeps."""
    report = json.loads((directory / "report.json").read_text(encoding="utf8"))
    path = directory / "points.csv"
    if hashlib.sha256(path.read_bytes()).hexdigest() != report["points_sha256"]:
        raise ValueError("Changed native CSV")
    if (report["last_solver_info"]["state"] != "SUCCESS" or report["terminal_and_power_checks"] is not True):
        raise ValueError("CST solve or terminal/power check failed")
    rows = {}
    with path.open(encoding="utf8", newline="") as stream:
        for row in csv.DictReader(stream):
            uid = int(row["native_id"])
            if uid <= 0:
                raise ValueError("Select strictly positive parametric run IDs")
            rows.setdefault(uid, []).append(row)
    axis, values, rejected, seen = None, {}, [], set()
    for point in report["points"]:
        uid, c = point["native_run_id"], point["capacitance_pf"]
        if (type(uid) is not int or uid not in rows or c in seen or
                type(c) not in (int, float) or not math.isfinite(c) or c <= 0):
            raise ValueError("Invalid run ID, repeated state or missing parameter")
        seen.add(c)
        data = rows.pop(uid)
        if len(data) != point["samples"] or any(float(r["capacitance_pf"]) != c for r in data):
            raise ValueError("Native sample or parameter mismatch")
        f = [float(r["frequency_ghz"]) for r in data]
        if (not f or any(not math.isfinite(x) or x <= 0 for x in f)
                or any(x >= y for x, y in zip(f, f[1:])) or (axis is not None and f != axis)):
            raise ValueError("States need a common, strictly increasing frequency grid")
        axis = f
        v = [complex(float(r["co_re"]), float(r["co_im"])) for r in data]
        if not np.isfinite(v).all():
            raise ValueError("Non-finite reflection")
        if point["adaptive_threshold_met"] is not True:
            rejected.append({"id": uid, "capacitance_pf": c, "reason": "adaptive threshold unconfirmed"})
        else:
            values[c] = v
    if rows or len(values) < 2:
        raise ValueError("Unexpected native ID or fewer than two converged states")
    return axis, values, rejected, report["points_sha256"]


def native_pairs(directory, *, min_co_power, center_ghz):
    """Screen one lossless, single-polarization native capacitor sweep, without interpolation."""
    axis, values, rejected, digest = _vectors(Path(directory))
    if type(center_ghz) not in (int, float) or not math.isfinite(center_ghz) or center_ghz <= 0:
        raise ValueError("Use a positive sampled center frequency in GHz")
    indices = [j for j, f in enumerate(axis) if abs(center_ghz-f) <= 1e-6]
    if len(indices) != 1:
        raise ValueError("Center frequency must identify one sample to within 1 kHz")
    return {"frequency_ghz": axis, "center_index": indices[0], "points_sha256": digest,
            "rejected": rejected, "minimum_required_co_power": min_co_power,
            "pairs": compare_states(values, min_co_power=min_co_power, center_index=indices[0])}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--min-co-power", type=float, required=True)
    p.add_argument("--center-ghz", type=float, required=True)
    args = p.parse_args()
    result = native_pairs(args.directory, min_co_power=args.min_co_power, center_ghz=args.center_ghz)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result["pairs"][0]["eligible"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
