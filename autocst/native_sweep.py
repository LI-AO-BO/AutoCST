"""Bounded CST ParameterSweep for one monitored ideal capacitor in a split cell.

This explicit local CLI is separate from single-run solver receipts. Only a
validated template and numeric samples are used to generate the native macro.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import time
import uuid

from .library_stack import apply_to_cell, read_stack
from .lumped import lumped_metadata, render_lumped_history
from .process_identity import matches_process
from .research_backend import _load_cst
from .research_models import (METASURFACE_FIELDS, metasurface_history, normalize_research_job,
                              surface_reflection)
from .research_service import ResearchService, sha256
from .research_store import normalize_spec
from .service import submission_lock, utc_now, write_json


def plan(spec: dict, job: dict, parameter: str, points: list[float]) -> dict:
    spec = normalize_spec(spec)
    if not 2 <= len(points) <= min(8, spec["budgets"]["max_runs"]):
        raise ValueError("A native sweep needs 2..8 points within the experiment budget")
    if (any(type(v) not in (float, int) or not math.isfinite(v) or v <= 0 for v in points)
            or len({format(v, ".15g") for v in points}) != len(points)):
        raise ValueError("Sweep points must be finite, positive and distinct")
    if parameter not in spec["parameter_bounds"] or parameter in METASURFACE_FIELDS:
        raise ValueError("Select a dedicated load parameter with declared bounds")
    if job.get("kind") != "metasurface" or "split_gap_mm" not in job.get("parameters", {}):
        raise ValueError("Native capacitance sweep requires the split cell template")
    if set(job) - {"kind", "parameters", "lumped_elements", "solve", "preview_seconds", "library_stack",
                   "timeout_seconds", "cst_pid", "cst_creation_time"}:
        raise ValueError("Only structured split-template inputs are supported by the native sweep")
    if not job.get("solve", True):
        raise ValueError("Use plan-only mode for reviewing a native sweep")
    loads = job.get("lumped_elements", [])
    if len(loads) != 1 or loads[0].get("capacitance_pf") != parameter:
        raise ValueError("Require a single lumped capacitor bound directly to the swept parameter")
    limit = job.get("timeout_seconds", spec["budgets"]["max_run_solver_seconds"])
    total = limit * len(points)
    if total > spec["budgets"]["max_total_solver_seconds"]:
        raise ValueError("Requested point allowances would exceed the total solver budget")
    jobs = []
    for value in points:
        request = dict(job, parameters={**job["parameters"], parameter: value}, timeout_seconds=limit)
        request.pop("library_stack", None)  # profile is checked and bound to this native operation only
        item = normalize_research_job(request)
        ResearchService.validate_contract({"spec": spec}, item)
        load = lumped_metadata(item["lumped_elements"], item["parameters"])["elements"][0]
        if not load["monitor"] or load["resistance_ohm"] or load["inductance_nh"]:
            raise ValueError("The native sweep requires a monitored ideal capacitor without R or L")
        jobs.append(item)
    p = jobs[0]["parameters"]
    if len({k.casefold() for k in p}) != len(p) or parameter.casefold() in {k.casefold() for k in METASURFACE_FIELDS}:
        raise ValueError("CST parameter names must be case-insensitively distinct")
    geometry = {key: value for key, value in p.items() if key in METASURFACE_FIELDS}
    script = metasurface_history(geometry)
    # Parameters are defined once from Python. A StoreParameter statement in
    # history would overwrite the current sweep value when the model rebuilds.
    geometry_body = script[script.index("ChangeSolverType "):]
    materials = {}
    if "library_stack" in job:
        stack = read_stack(job["library_stack"])
        geometry_body = apply_to_cell(geometry_body, geometry, stack)
        materials = {"library_stack": stack}
    history = geometry_body + render_lumped_history(jobs[0]["lumped_elements"], p, sweep_capacitance=parameter,
                                                    face_width_mm=p.get("bridge_width_mm"))
    samples = ";".join(format(v, ".15g") for v in points)
    macro = f'''Sub Main()
With ParameterSweep
    .SetSimulationType "Frequency"
    .UseDistributedComputing False
    .AddSequence "AutoCST"
    .AddParameter_ArbitraryPoints "AutoCST", "{parameter}", "{samples}"
    .Start
End With
End Sub
'''
    return {**materials, "spec": spec, "job": jobs[0], "requested_job": job, "parameter": parameter, "points_pf": points,
            "history": history, "macro": macro, "call_timeout_seconds": total,
            "scope": "One CST-native batch. Timeout applies to the macro call, not individual points."}


def _curve(module, path, native_id, ylabel):
    if native_id not in module.get_run_ids(path):
        raise ValueError(f"Missing {path} for native run {native_id}")
    item = module.get_result_item(path, run_id=native_id)
    if (item.treepath != path or item.run_id != native_id or item.xlabel != "Frequency / GHz"
            or item.ylabel != ylabel):
        raise ValueError(f"Unexpected identity or units for {path}")
    x, y = list(map(float, item.get_xdata())), list(map(complex, item.get_ydata()))
    if (not x or len(x) != len(y) or any(not math.isfinite(f) or f <= 0 for f in x)
            or any(b <= a for a, b in zip(x, x[1:]))
            or any(not math.isfinite(abs(z)) for z in y)):
        raise ValueError(f"Invalid frequency series for {path}")
    return x, y


def adaptive_check(module, native_id: int, parameters: dict) -> dict:
    """A final SUCCESS or a single last log cannot certify every point of a sweep."""
    suffix = r"\S-Parameters\Delta\All S-Parameters"
    paths = [p for p in module.get_tree_items()
             if p.startswith("1D Results\\Adaptive Meshing\\") and p.endswith(suffix)]
    missing = {"adaptive_threshold_met": None, "last_delta_s": None, "passes": None}
    if len(paths) != 1 or native_id not in module.get_run_ids(paths[0]):
        return missing
    item = module.get_result_item(paths[0], run_id=native_id)
    if item.run_id != native_id or item.treepath != paths[0] or item.xlabel != "Pass":
        return missing
    x, y = item.get_xdata(), item.get_ydata()
    if len(x) == 0 or len(x) != len(y) or not math.isfinite(float(x[-1])) or int(x[-1]) != x[-1]:
        return missing
    delta, passes = abs(complex(y[-1])), int(x[-1])
    if not math.isfinite(delta):
        return missing
    return {"adaptive_threshold_met": (parameters.get("min_adaptation_passes", 3)
                                      <= passes <= parameters.get("max_adaptation_passes", 8)
                                      and delta <= 0.02),
            "last_delta_s": delta, "passes": passes}


def analyze(module, recipe: dict, out: Path) -> dict:
    job = recipe["job"]
    p = job["parameters"]
    name = job["lumped_elements"][0]["name"]
    paths = {
        "co": (r"1D Results\S-Parameters\SZmax(1),Zmax(1)", ""),
        "cross": (r"1D Results\S-Parameters\SZmax(2),Zmax(1)", ""),
        "v": (rf"1D Results\Lumped Elements\Voltages\{name} [Zmax(1)]", "Voltage / V"),
        "i": (rf"1D Results\Lumped Elements\Currents\{name} [Zmax(1)]", "Current / A"),
        "z": (rf"1D Results\Lumped Elements\Impedances\{name} [Zmax(1)]", "Impedance / Ohm"),
        "stim": (r"1D Results\Power\Excitation [Zmax(1)]\Power Stimulated", "W"),
    }
    stack = recipe.get("library_stack")
    powers = {}
    if stack:
        powers = {"metal": "Loss in Metals", "dielectric": "Loss in Dielectrics",
                  "lumped": "Loss in Lumped Elements", "outgoing": "Power Outgoing all Ports",
                  "accepted": "Power Accepted",
                  "copper": "Loss per Material\\Metal loss in " + stack["copper"]["name"],
                  "board": "Loss per Material\\Volume loss in " + stack["board"]["name"]}
        prefix = "1D Results\\Power\\Excitation [Zmax(1)]\\"
        paths.update({k: (prefix + title, "W") for k, title in powers.items()})
    available = list(module.get_run_ids(paths["co"][0], skip_nonparametric=True))
    write_json(out / "native_ids.json", {"ids": available, "paths": paths, "tree": list(module.get_tree_items())})
    points, seen, rows, summaries = recipe["points_pf"], set(), [], []
    for native_id in available:
        combo = {k.casefold(): v for k, v in module.get_parameter_combination(native_id).items()}
        value = float(combo[recipe["parameter"].casefold()])
        for key, expected in p.items():
            if key != recipe["parameter"] and (key.casefold() not in combo or not math.isclose(
                    float(combo[key.casefold()]), expected, rel_tol=1e-10, abs_tol=1e-14)):
                raise ValueError(f"Fixed parameter {key} missing or changed at native run {native_id}")
        match = [q for q in points if math.isclose(q, value, rel_tol=1e-10, abs_tol=0)]
        if len(match) != 1 or match[0] in seen:
            raise ValueError(f"Ambiguous or duplicate capacitance at native run {native_id}")
        seen.add(match[0])
        traces = {}
        grid = None
        for key, (path, label) in paths.items():
            x, y = _curve(module, path, native_id, label)
            if grid is None:
                grid = x
            if len(x) != len(grid) or max(abs(a-b) for a, b in zip(x, grid)) > 1e-6:
                raise ValueError("Native axes differ by more than 1 kHz")
            traces[key] = y
        if (len(grid) != p["frequency_samples"] or abs(grid[0]-p["fmin_ghz"]) > 1e-6
                or abs(grid[-1]-p["fmax_ghz"]) > 1e-6):
            raise ValueError("Requested native frequency grid was not returned")
        if p.get("deembed_in_post"):
            for k in ("co", "cross"):
                eps = recipe.get("library_stack", {}).get("air", {}).get("epsilon_r", 1.)
                traces[k] = surface_reflection(grid, traces[k], p["air_height_mm"] * math.sqrt(eps))
        z_error, vi_error, balance = [], [], []
        for idx, f in enumerate(grid):
            v, i, z = (traces[k][idx] for k in ("v", "i", "z"))
            co, cross, stim = (traces[k][idx] for k in ("co", "cross", "stim"))
            ideal = 1 / (2j * math.pi * f * 1e9 * value * 1e-12)
            if abs(i) < 1e-12 or stim.real <= 0 or abs(stim.imag) > 1e-10:
                raise ValueError("Unreadable gap current or source power")
            z_error.append(abs((z-ideal)/ideal))
            vi_error.append(abs((v/i-ideal)/ideal))
            fraction = abs(co)**2 + abs(cross)**2
            extra = []
            if stack:
                if any(abs(traces[k][idx].imag) > 1e-10 for k in powers):
                    raise ValueError("Power curves must be real")
                w = {k: traces[k][idx].real for k in powers}
                if min(w.values()) < -1e-9 * stim.real:
                    raise ValueError("Negative native power in a passive cell")
                # Per-material traces are independent checks, not additional sinks.
                lost = w["metal"] + w["dielectric"] + w["lumped"]
                errors = [abs(fraction + lost / stim.real - 1),
                          abs(fraction - w["outgoing"] / stim.real),
                          abs(w["accepted"] - lost) / stim.real,
                          abs(w["metal"] - w["copper"]) / stim.real,
                          abs(w["dielectric"] - w["board"]) / stim.real,
                          abs(w["lumped"]) / stim.real]
                balance.append(max(errors))
                extra = [*w.values(), max(errors)]
            else:
                balance.append(abs(fraction - 1))
            rows.append([native_id, value, f, co.real, co.imag, cross.real, cross.imag,
                         v.real, v.imag, i.real, i.imag, z.real, z.imag, stim.real, *extra])
        summaries.append({"native_run_id": native_id, "capacitance_pf": value, "samples": len(grid),
                          "max_z_relative_error": max(z_error), "max_vi_relative_error": max(vi_error),
                          "max_power_error": max(balance), **adaptive_check(module, native_id, p)})
    if seen != set(points):
        raise ValueError("Missing native sweep points. Do not substitute run ID zero or infer results by order.")
    with (out / "points.csv").open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        header = ("native_id,capacitance_pf,frequency_ghz,co_re,co_im,cross_re,cross_im,"
                  "v_native_re,v_native_im,i_native_re,i_native_im,z_re,z_im,p_stim_w").split(",")
        if stack:
            header += [f"p_{k}_w" for k in powers] + ["max_balance_error"]
        writer.writerow(header)
        writer.writerows(rows)
    return {"points": summaries, "points_sha256": sha256(out / "points.csv"),
            "all_adaptive_thresholds_met": all(s["adaptive_threshold_met"] is True for s in summaries),
            "terminal_and_power_checks": all(s["max_z_relative_error"] <= 1e-4
                                             and s["max_vi_relative_error"] <= 1e-4
                                             and s["max_power_error"] <= 0.01 for s in summaries),
            "scope": ("CST native run IDs, V/I, both propagating modes and dissipative power partitions. "
                      "No independent mesh or hardware validation." if stack else
                      "CST native run IDs, V/I and two reflected propagating modes. No mesh or hardware validation.")}


def _check_projects(de, keep_open: Path | None, sweep: Path | None = None):
    """Leave a named idle project untouched. Reject new, unsaved or unrelated windows."""
    expected = set()
    if keep_open is not None:
        if keep_open.suffix.lower() != ".cst" or not keep_open.is_file():
            raise ValueError("Name one existing .cst file to keep open")
        expected.add(keep_open.resolve())
    if sweep is not None:
        expected.add(sweep.resolve())
    projects = de.list_open_projects()
    if len(projects) != len(expected) or {Path(s).resolve() for s in projects} != expected:
        raise RuntimeError("Unexpected open project list in the selected session")
    if keep_open is not None:
        saved = de.get_open_project(str(keep_open.resolve()))
        if Path(saved.filename()).resolve() != keep_open.resolve() or saved.model3d.is_solver_running(timeout=None):
            raise RuntimeError("The project to keep open is unavailable or solving")
    if sweep is not None:
        active = de.active_project()
        if active is None or Path(active.filename()).resolve() != sweep.resolve():
            raise RuntimeError("The sweep project is no longer active")


def execute(root: Path, recipe: dict, pid: int, creation_time: str, *, keep_open: Path | None = None) -> dict:
    if recipe != plan(recipe["spec"], recipe["requested_job"], recipe["parameter"], recipe["points_pf"]):
        raise ValueError("The reviewed native sweep recipe has changed")
    service = ResearchService(root)
    if service.inspect_session(pid, creation_time)["open_project_count"] != int(keep_open is not None):
        raise RuntimeError("Use a dedicated empty session or identify the only idle project with --keep-open")
    with submission_lock(service.state / "runner.lock"):
        if service.store.active_runs() or any(r["state"] == "queued" for r in service.store.runs()):
            raise RuntimeError("Primary research queue is busy")
        out = service.state / "native_sweeps" / uuid.uuid4().hex[:12]
        out.mkdir(parents=True, exist_ok=False)
        print(f"Sweep {out.name}", flush=True)
        binding = {"cst_pid": pid, "cst_creation_time": creation_time, "created_utc": utc_now(),
                   "project_path": str(out / "sweep.cst")}
        write_json(out / "binding.json", binding)
        write_json(out / "recipe.json", recipe)
        (out / "model.vba").write_bytes(recipe["history"].encode())
        (out / "sweep.vba").write_bytes(recipe["macro"].encode())
        project = None
        try:
            _, interface, results = _load_cst()
            de = interface.DesignEnvironment.connect(pid)
            if not matches_process(binding) or de.pid() != pid:
                raise RuntimeError("CST identity changed before setup")
            _check_projects(de, keep_open)
            project = de.new_mws()
            project.save(binding["project_path"], include_results=False, allow_overwrite=False)
            m = project.model3d
            for name, value in recipe["job"]["parameters"].items():
                m.StoreDoubleParameter(name, float(value))
            m.add_to_history("AutoCST native capacitor scan", recipe["history"], timeout=None)
            if m.get_active_solver_name() != "HF Frequency Domain":
                raise RuntimeError("Unexpected active solver")
            project.activate()
            m.SelectTreeItem("Components")
            m.Plot.ZoomToStructure()
            m.Plot.Update()
            project.save(include_results=False)
            time.sleep(recipe["job"].get("preview_seconds", 0))
            if (not matches_process(binding) or not de.is_connected() or
                    Path(project.filename()).resolve() != Path(binding["project_path"]) or
                    m.is_solver_running(timeout=None)):
                raise RuntimeError("Session changed before native start")
            _check_projects(de, keep_open, Path(binding["project_path"]))
            with (out / "start_intent.json").open("x", encoding="utf-8") as stream:
                json.dump({"utc": utc_now(), "model_sha256": sha256(out / "model.vba"),
                           "macro_sha256": sha256(out / "sweep.vba")}, stream)
            start = time.monotonic()
            project.schematic.execute_vba_code(recipe["macro"], timeout=recipe["call_timeout_seconds"])
            elapsed = time.monotonic() - start
            if m.is_solver_running(timeout=None):
                raise RuntimeError("Native sweep returned before the solver stopped. Inspect the live project.")
            solver = m.get_solver_run_info(timeout=None)
            write_json(out / "native_return.json", {"utc": utc_now(), "elapsed_s": elapsed, "solver": solver})
            write_json(out / "messages.json", project.get_messages())
            project.save(include_results=True)
            project.close()
            project = None
            path = Path(binding["project_path"])
            archive = results.ProjectFile(str(path), allow_interactive=False)
            report = analyze(archive.get_3d(), recipe, out)
            report.update(sweep_id=out.name, native_call_seconds=elapsed, project_sha256=sha256(path),
                          last_solver_info=solver)
            write_json(out / "report.json", report)
            return report
        except Exception as exc:
            # Never close a possibly live sweep or infer success from one saved point.
            write_json(out / "attention.json", {"utc": utc_now(), "reason": str(exc),
                       "project_may_be_open": project is not None, "automatic_retry": False})
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("job", type=Path)
    parser.add_argument("--parameter", required=True)
    parser.add_argument("--points-pf", type=float, nargs="+", required=True)
    parser.add_argument("--execute", action="store_true", help="Start one new sweep. Default is plan-only.")
    parser.add_argument("--pid", type=int)
    parser.add_argument("--creation-time")
    parser.add_argument("--keep-open", type=Path, help="Exact path to the only idle project to leave open")
    args = parser.parse_args()
    recipe = plan(json.loads(args.spec.read_text(encoding="utf-8-sig")),
                  json.loads(args.job.read_text(encoding="utf-8-sig")), args.parameter, args.points_pf)
    if not args.execute:
        print(json.dumps(recipe, ensure_ascii=True, indent=2, allow_nan=False))
        return 0
    if not args.pid or not args.creation_time:
        parser.error("Execution requires --pid and --creation-time")
    report = execute(Path(__file__).resolve().parents[1], recipe, args.pid, args.creation_time,
                     keep_open=args.keep_open)
    print(json.dumps(report, indent=2, allow_nan=False))
    if not report["terminal_and_power_checks"] or report["last_solver_info"].get("state") != "SUCCESS":
        return 1
    return 0 if report["all_adaptive_thresholds_met"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
