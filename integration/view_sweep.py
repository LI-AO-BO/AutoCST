"""Reopen a trusted AutoCST sweep copy and select native results by capacitance, without solving."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import shutil
import uuid

from autocst.native_sweep import analyze
from autocst.process_identity import matches_process
from autocst.research_backend import _load_cst
from autocst.research_service import sha256
from autocst.service import write_json
from integration.view_cell import _ordinary, _size, select


def _read(path):
    _ordinary(path)
    return json.loads(path.read_text(encoding="utf8"))


def resolve_points(report, values):
    """Use the recorded run number of each selected point, never its position in the table."""
    points = report["points"]
    ids = [row["native_run_id"] for row in points]
    if (not values or len(ids) != len(set(ids))
            or any(type(i) is not int or i <= 0 for i in ids)):
        raise ValueError("Specify points with distinct positive native IDs")
    selected = []
    for v in values:
        if type(v) not in (int, float) or not 0 < v < math.inf:
            raise ValueError("Expected a positive capacitance in pF")
        match = [p for p in points if math.isclose(p["capacitance_pf"], v, rel_tol=1e-10)]
        if len(match) != 1 or match[0] in selected:
            raise ValueError("Missing, ambiguous or repeated capacitance")
        selected.append(match[0])
    return selected


def copy_sweep(source, out, report):
    project, store = source/"sweep.cst", source/"sweep"
    _ordinary(source)
    _ordinary(project)
    if out.resolve().is_relative_to(source.resolve()) or not store.is_dir():
        raise ValueError("Expected separate output and complete source project")
    if report["sweep_id"] != source.name or sha256(project) != report["project_sha256"]:
        raise ValueError("Different native sweep or project")
    _ordinary(source/"points.csv")
    if sha256(source/"points.csv") != report["points_sha256"]:
        raise ValueError("Changed sweep table")
    size = project.stat().st_size + _size(store)
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out.parent).free < size + 1024**3:
        raise RuntimeError("Require space for results and a 1 GiB reserve")
    out.mkdir(exist_ok=False)
    target = out/project.name
    shutil.copy2(project, target)
    shutil.copytree(store, out/store.name)
    if sha256(target) != report["project_sha256"] or sha256(project) != report["project_sha256"]:
        raise RuntimeError("Changed source or copy")
    return target


def verify_copy(results, target, source, report):
    # A checksum of the .cst file alone does not verify the sibling result database.
    directory = target.parent/"verified"
    directory.mkdir(exist_ok=False)
    project = results.ProjectFile(str(target), allow_interactive=False)
    data = analyze(project.get_3d(), _read(source/"recipe.json"), directory)
    if (any(report[k] != v for k, v in data.items())
            or (directory/"points.csv").read_bytes() != (source/"points.csv").read_bytes()):
        raise ValueError("The copied native results differ from the original report")
    return _read(directory/"native_ids.json")["paths"]["co"][0]


def show(root: Path, sweep_id: str, values, *, pid, creation_time, view="phase", keep_open=False):
    if not re.fullmatch(r"[0-9a-f]{12}", sweep_id) or view not in ("phase", "magnitude", "geometry"):
        raise ValueError("Expected a native sweep id and supported view")
    root = root.resolve()
    source = root/".autocst"/"native_sweeps"/sweep_id
    output = root/".autocst"/"sweep_reviews"/uuid.uuid4().hex[:12]
    if not source.resolve().is_relative_to(root) or not output.resolve().is_relative_to(root):
        raise ValueError("Review must stay under the selected root")
    _ordinary(source)
    report = _read(source/"report.json")
    selected = resolve_points(report, values)
    ref = {"cst_pid": pid, "cst_creation_time": creation_time}
    if not matches_process(ref):
        raise RuntimeError("CST process identity changed")
    _, interface, results = _load_cst()
    de = interface.DesignEnvironment.connect(pid)

    def empty():
        if not (matches_process(ref) and de.is_connected() and de.pid() == pid and not de.list_open_projects()):
            raise RuntimeError("Use a dedicated idle and empty window")

    empty()
    target = copy_sweep(source, output, report)
    trace = verify_copy(results, target, source, report)
    ids = [row["native_run_id"] for row in selected]
    info = dict(sweep_id=sweep_id, review_id=output.name, project_sha256=report["project_sha256"],
                copy=str(target), trace=trace, points=selected, view=view, keep_open=keep_open)
    write_json(output/"intent.json", info)
    empty()
    project = de.open_project(str(target))

    def owned():
        return (matches_process(ref) and de.is_connected() and de.pid() == pid
                and Path(project.filename()).resolve() == target
                and not project.model3d.is_solver_running(timeout=None))

    done = False
    try:
        if not owned():
            raise RuntimeError("Cannot verify review copy")
        project.activate()
        m = project.model3d
        select(m, "Components")
        m.Plot.RestoreView("Perspective")
        m.Plot.ZoomToStructure()
        m.Plot.Update()
        m.Plot.ExportImage(str(output/"geometry.png"), 1500, 1050)
        info["geometry_sha256"] = sha256(output/"geometry.png")
        if view != "geometry":
            select(m, trace)
            m.ResultNavigatorRequest("set selection", " ".join(map(str, ids)))
            if not m.Plot1D.PlotView(view):
                raise RuntimeError("Unavailable plot view")
            actual = [int(v) for v in m.ResultNavigatorRequest("get selection", "").split()]
            if sorted(actual) != sorted(ids):
                raise RuntimeError("Result Navigator selection changed")
            info["selected_ids"] = actual
            m.Plot1D.ExportImage(str(output/"plot.png"), 1500, 950)
            info["plot_sha256"] = sha256(output/"plot.png")
        if (not owned() or Path(de.active_project().filename()).resolve() != target or
                sha256(source/"sweep.cst") != report["project_sha256"]):
            raise RuntimeError("Project identity changed")
        done = True
    finally:
        if (not keep_open or not done) and owned():
            project.close()
    if not keep_open:
        empty()
    write_json(output/"review.json", info)
    return info


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("sweep_id")
    p.add_argument("values", type=float, nargs="+", help="Capacitances in pF already present in the sweep")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--pid", type=int, required=True)
    p.add_argument("--creation-time", required=True)
    p.add_argument("--view", choices=["phase", "magnitude", "geometry"], default="phase")
    p.add_argument("--keep-open", action="store_true")
    print(json.dumps(show(**vars(p.parse_args())), indent=2, allow_nan=False))
