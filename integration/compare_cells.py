"""Screen a load-induced response against independent local mesh changes in four saved cells."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from autocst.research_models import METASURFACE_FIELDS
from autocst.research_service import ResearchService
from integration.check_split_cell import audit


def observation(root: Path, run_id: str, frequency: float):
    report = audit(root, run_id, frequency)
    job = ResearchService(root).store.run(run_id)["job"]
    geometry = {k: v for k, v in job["parameters"].items() if k in METASURFACE_FIELDS}
    if report["terminal"] is None or "gap_mesh_divisions" not in geometry:
        raise ValueError("Use a split cell with one monitored load and a local mesh box")
    return {"run_id": run_id, "project_sha256": report["project_sha256"],
            "divisions": geometry.pop("gap_mesh_divisions"), "geometry": geometry,
            "frequency_ghz": report["frequency_ghz"], "stimulated_w": report["stimulated_w"],
            "co": report["co_surface"], "admittance_s": report["terminal"]["y_spec_s"],
            "source_checks_passed": report["passed"]}


def _score(planes, required_ratio):
    # Use the smaller of the two effects and the larger of the two absolute
    # state shifts. A paired difference alone can hide a common phase shift.
    effects = [abs(b-a) for a, b in planes]
    shifts = [abs(b-a) for a, b in zip(*planes)]
    floor = max(shifts)
    ratio = min(effects)/floor if floor else None
    return {"effects": effects, "mesh_shifts": shifts, "ratio": ratio,
            "status": ("unresolved_floor" if ratio is None else
                       "above_threshold" if ratio > required_ratio else "below_or_equal")}


def compare(coarse, fine, required_ratio):
    if (type(required_ratio) not in (int, float) or not math.isfinite(required_ratio)
            or required_ratio <= 0 or len(coarse) != 2 or len(fine) != 2):
        raise ValueError("Require two states per mesh and a finite positive ratio threshold")
    rows = [*coarse, *fine]
    if len({row["run_id"] for row in rows}) != 4:
        raise ValueError("Supply four independent run IDs")
    for key in ("geometry", "frequency_ghz", "stimulated_w"):
        if any(r[key] != rows[0][key] for r in rows):
            raise ValueError(f"Unmatched {key}")
    levels = []
    for pair in (coarse, fine):
        if pair[0]["divisions"] != pair[1]["divisions"]:
            raise ValueError("Mesh settings changed inside a load pair")
        if pair[0]["admittance_s"] == pair[1]["admittance_s"]:
            raise ValueError("Identical load states have no controlled perturbation")
        levels.append(pair[0]["divisions"])
    if levels[0] >= levels[1]:
        raise ValueError("The second mesh must request a smaller maximum edge")
    if any(a["admittance_s"] != b["admittance_s"] for a, b in zip(coarse, fine)):
        raise ValueError("Load states changed or were reversed between meshes")
    planes = [[complex(*r["co"]) for r in pair] for pair in (coarse, fine)]
    if not all(math.isfinite(abs(v)) for pair in planes for v in pair):
        raise ValueError("Nonfinite reflection")
    checks = all(r["source_checks_passed"] is True for r in rows)
    out = {"source_checks_passed": checks, "required_ratio": required_ratio, "divisions": levels,
           "frequency_ghz": rows[0]["frequency_ghz"], "observations": rows,
           "scope": "Two meshes only. Check repeat, air, modes, power balance and local fields separately."}
    for name, values in (("complex_reflection", planes),
                         ("co_power_fraction", [[abs(v)**2 for v in p] for p in planes])):
        score = _score(values, required_ratio)
        score["eligible"] = checks and score["status"] == "above_threshold"
        out[name] = score
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for level in ("coarse", "fine"):
        parser.add_argument("--"+level, nargs=4, required=True, metavar=("ROOT_A", "RUN_A", "ROOT_B", "RUN_B"))
    parser.add_argument("--required-ratio", type=float, required=True)
    parser.add_argument("--frequency-ghz", type=float, required=True)
    args = parser.parse_args()

    def load_pair(entry):
        return [observation(Path(entry[k]), entry[k+1], args.frequency_ghz) for k in (0,2)]

    result = compare(load_pair(args.coarse), load_pair(args.fine), args.required_ratio)
    print(json.dumps(result, indent=2, allow_nan=False))
    # A resolving power-only contrast cannot release a complex-phase experiment.
    raise SystemExit(0 if result["complex_reflection"]["eligible"] else 2)
