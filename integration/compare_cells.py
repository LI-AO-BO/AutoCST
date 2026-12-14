"""Screen a load-induced response against independent local mesh changes in four saved cells."""
from __future__ import annotations

import argparse
import cmath
import json
import math
from pathlib import Path

from autocst.models import C0
from autocst.research_models import METASURFACE_FIELDS
from autocst.research_service import ResearchService
from integration.check_split_cell import audit


def observation(root: Path, run_id: str, frequency: float):
    report = audit(root, run_id, frequency)
    job = ResearchService(root).store.run(run_id)["job"]
    geometry = {k: v for k, v in job["parameters"].items() if k in METASURFACE_FIELDS}
    if report["terminal"] is None or "gap_mesh_divisions" not in geometry:
        raise ValueError("Use a split cell with one monitored load and a local mesh box")
    reference = {}
    if report["native_plane"] == "port":
        # Align a one-way field with the incident wave at the surface. The
        # reflection already received its two-way translation in the audit.
        lift = cmath.exp(2j*math.pi*report["frequency_ghz"]*1e6*geometry["air_height_mm"]/C0)
        for key in ("v_native_v", "i_native_a"):
            z = complex(*report["terminal"][key])*lift
            reference[key.replace("_native_", "_surface_")] = [z.real, z.imag]
    return {"run_id": run_id, "project_sha256": report["project_sha256"],
            "divisions": geometry.pop("gap_mesh_divisions"), "geometry": geometry,
            "frequency_ghz": report["frequency_ghz"], "stimulated_w": report["stimulated_w"],
            "co": report["co_surface"], "admittance_s": report["terminal"]["y_spec_s"],
            "source_checks_passed": report["passed"], **reference}


def _score(planes, required_ratio, control_shifts):
    # Use the smaller of the two effects and the larger of the two absolute
    # state shifts. A paired difference alone can hide a common phase shift.
    effects = [abs(b-a) for a, b in planes]
    shifts = [abs(b-a) for a, b in zip(*planes)]
    mesh = max(shifts)
    floor = max([mesh, *control_shifts.values()])
    ratio = min(effects)/floor if floor else None
    return {"effects": effects, "mesh_shifts": shifts, "ratio": ratio,
            "control_shifts": control_shifts, "mesh_only_ratio": min(effects)/mesh if mesh else None,
            "status": ("unresolved_floor" if ratio is None else
                       "above_threshold" if ratio > required_ratio else "below_or_equal")}


def _controls(coarse, repeat, air, modes):
    pairs = []
    if repeat is not None:
        if len(repeat) != 2:
            raise ValueError("Repeat both coarse load states in the original order")
        pairs.extend([("repeat_a", coarse[0], repeat[0], None), ("repeat_b", coarse[1], repeat[1], None)])
    if air is not None:
        pairs.append(("air_a", coarse[0], air, "air_height_mm"))
    if modes is not None:
        pairs.append(("modes_a", coarse[0], modes, "floquet_modes"))
    for label, base, other, varied in pairs:
        for key in ("admittance_s", "frequency_ghz", "stimulated_w", "divisions"):
            if base[key] != other[key]:
                raise ValueError(f"Unmatched control {label}: {key}")
        x, y = dict(base["geometry"]), dict(other["geometry"])
        if varied is not None:
            if varied not in x or varied not in y or y.pop(varied) <= x.pop(varied):
                raise ValueError(f"Control {label} must increase {varied}")
        if x != y:
            raise ValueError(f"Unmatched control {label}: geometry")
    return [(label, base, other) for label, base, other, _ in pairs]


def _change(a, b):
    u, v = complex(*a["co"]), complex(*b["co"])
    delta = {"complex_reflection": abs(v-u), "co_power_fraction": abs(abs(v)**2-abs(u)**2),
             "phase_deg": abs(math.degrees(cmath.phase(v/u))) if min(abs(u), abs(v)) > .1 else None}
    for key in ("v_surface_v", "i_surface_a"):
        delta[key+"_relative_change"] = None
        if key in a and key in b:
            x, y = complex(*a[key]), complex(*b[key])
            if not all(math.isfinite(abs(t)) for t in (x,y)):
                raise ValueError("Nonfinite terminal phasor")
            if abs(x) > 1e-12:
                delta[key+"_relative_change"] = abs(y/x-1)
    return delta


def compare(coarse, fine, required_ratio, *, repeat=None, air=None, modes=None):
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
    controls = _controls(coarse, repeat, air, modes)
    rows.extend(other for _, _, other in controls)
    if len({r["run_id"] for r in rows}) != len(rows):
        raise ValueError("All control runs must be independent")
    planes = [[complex(*r["co"]) for r in pair] for pair in (coarse, fine)]
    if not all(math.isfinite(abs(complex(*r["co"]))) for r in rows):
        raise ValueError("Nonfinite reflection")
    checks = all(r["source_checks_passed"] is True for r in rows)
    out = {"source_checks_passed": checks, "required_ratio": required_ratio, "divisions": levels,
           "frequency_ghz": rows[0]["frequency_ghz"], "observations": rows,
           "control_ids": {name: other["run_id"] for name, _, other in controls},
           "changes": {"mesh_a": _change(coarse[0], fine[0]), "mesh_b": _change(coarse[1], fine[1]),
                       **{name:_change(a,b) for name,a,b in controls}},
           "scope": "Resolution against supplied controls only. Review phase and local fields separately."}
    for name, values in (("complex_reflection", planes),
                         ("co_power_fraction", [[abs(v)**2 for v in p] for p in planes])):
        shifts = {k: out["changes"][k][name] for k, _, _ in controls}
        score = _score(values, required_ratio, shifts)
        score["eligible"] = checks and score["status"] == "above_threshold"
        out[name] = score
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for level in ("coarse", "fine", "repeat"):
        parser.add_argument("--"+level, nargs=4, required=level!="repeat",
                            metavar=("ROOT_A", "RUN_A", "ROOT_B", "RUN_B"))
    for name in ("air", "modes"):
        parser.add_argument("--"+name, nargs=2, metavar=("ROOT_A", "RUN_A"))
    parser.add_argument("--required-ratio", type=float, required=True)
    parser.add_argument("--frequency-ghz", type=float, required=True)
    args = parser.parse_args()

    def load_pair(entry):
        return [observation(Path(entry[k]), entry[k+1], args.frequency_ghz) for k in (0,2)]

    def single(entry):
        return observation(Path(entry[0]), entry[1], args.frequency_ghz) if entry else None

    result = compare(load_pair(args.coarse), load_pair(args.fine), args.required_ratio,
                     repeat=load_pair(args.repeat) if args.repeat else None,
                     air=single(args.air), modes=single(args.modes))
    print(json.dumps(result, indent=2, allow_nan=False))
    # A resolving power-only contrast cannot release a complex-phase experiment.
    raise SystemExit(0 if result["complex_reflection"]["eligible"] else 2)
