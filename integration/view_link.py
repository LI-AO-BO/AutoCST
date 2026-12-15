"""Export complex far fields on a disposable copy in an explicitly selected empty CST window."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import uuid

from autocst.farfield import read_ffs, check_powers
from autocst.port_audit import read_ports, file_sha256
from autocst.process_identity import matches_process
from autocst.research_backend import _load_cst
from autocst.research_service import ResearchService
from autocst.service import write_json
from integration.view_cell import make_copy, children, select


def extract(model, path, target, step):
    """Native source exports retain phase, both polarizations and the phase origin."""
    select(model, path)
    ff = model.FarfieldPlot
    ff.Reset()
    ff.Plottype("3d")
    ff.Step(step)
    ff.SetScaleLinear(True)
    ff.Distance(1.)
    ff.SetPlotMode("efield")
    ff.Plot()
    ff.ASCIIExportAsSource(str(target))
    p = read_ffs(target)
    if (len(p.phi_deg) != 360//step+1 or len(p.theta_deg) != 180//step+1
            or any(not math.isclose(float(v), step*i, abs_tol=1e-7)
                   for grid in (p.phi_deg, p.theta_deg) for i, v in enumerate(grid))):
        raise RuntimeError("Unexpected native sampling")
    return p


def review(root: Path, run_id: str, *, pid: int, creation_time: str, ports: int, sources: list[int],
           frequency_ghz: float, monitor: str, columns=None, step=3, geometry=False, keep_open=False):
    """Review only one explicit local run. The source project stays closed."""
    if not (root/".autocst"/"research.sqlite3").is_file():
        raise ValueError("Use an existing AutoCST store")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", monitor):
        raise ValueError("Supply the single-frequency monitor name only")
    if type(step) is not int or step not in (1, 2, 3, 4, 5, 6, 9, 10):
        raise ValueError("Choose a supported integer angular step")
    selection = sources if columns is None else columns
    if (not selection or len(set(selection)) != len(selection)
            or any(type(j) is not int or j not in sources for j in selection)):
        raise ValueError("Use distinct excited columns only")
    store = ResearchService(root).store
    validated = read_ports(store, run_id, ports=ports, sources=sources, frequency_ghz=frequency_ghz)
    ref = {"cst_pid": pid, "cst_creation_time": creation_time}
    if not matches_process(ref):
        raise RuntimeError("Selected CST process changed")
    _, interface, _ = _load_cst()
    de = interface.DesignEnvironment.connect(pid)

    def empty():
        if not (de.is_connected() and de.pid() == pid and matches_process(ref) and not de.list_open_projects()):
            raise RuntimeError("Need a dedicated, empty CST window with unchanged identity")

    empty()
    directory = store.runs_dir/run_id
    output = Path(__file__).resolve().parents[1]/".autocst"/"link"/uuid.uuid4().hex[:12]
    digest = validated["project_sha256"]
    target = make_copy(directory, output, digest)
    report = {"run_id": run_id, "review_id": output.name, "project_sha256": digest,
              "mesh_sha256": validated["mesh"]["sha256"], "step_deg": step,
              "sources": sources, "columns": selection, "monitor": monitor, "farfields": {}}
    write_json(output/"review_input.json", report)
    empty()
    project = de.open_project(str(target))
    done = False

    def owned():
        return (matches_process(ref) and Path(project.filename()).resolve() == target
                and not project.model3d.is_solver_running(timeout=None))

    try:
        if not owned():
            raise RuntimeError("Unexpected open project")
        project.activate()
        m = project.model3d
        if geometry:
            select(m, "Components")
            m.Plot.RestoreView("Perspective")
            m.Plot.ZoomToStructure()
            m.Plot.Update()
            png = output/"geometry.png"
            m.Plot.ExportImage(str(png), 1500, 1050)
            report["geometry_sha256"] = file_sha256(png)
        tree = children(m, "Farfields")
        write_json(output/"tree.json", tree)
        first = None
        for j in selection:
            path = f"Farfields\\{monitor} [{j}]"
            if path not in tree or not owned():
                raise RuntimeError("Unexpected monitor or project identity")
            p = extract(m, path, output/f"port-{j}.ffs", step)
            check_powers(p, validated["power_w"][str(j)], frequency_ghz)
            if first is not None:
                first.require_same_grid(p)
            else:
                first = p
            report["farfields"][str(j)] = {"treepath": path, **p.audit()}
            write_json(output/"partial.json", report)
        if not owned() or file_sha256(directory/"project.cst") != digest:
            raise RuntimeError("Source or copy identity changed")
        if keep_open and geometry:
            select(m, "Components")
            m.Plot.Update()
        done = True
    finally:
        if (not keep_open or not done) and owned():
            project.close()
    if not keep_open:
        empty()
    elif Path(de.active_project().filename()).resolve() != target:
        raise RuntimeError("Review copy no longer active")
    report["kept_open"] = keep_open
    write_json(output/"review.json", report)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run_id")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--pid", type=int, required=True)
    p.add_argument("--creation-time", required=True)
    p.add_argument("--ports", type=int, required=True)
    p.add_argument("--sources", type=int, nargs="+", required=True)
    p.add_argument("--columns", type=int, nargs="+")
    p.add_argument("--frequency-ghz", type=float, required=True)
    p.add_argument("--monitor", required=True)
    p.add_argument("--step", type=int, default=3)
    p.add_argument("--geometry", action="store_true")
    p.add_argument("--keep-open", action="store_true")
    args = p.parse_args()
    args.root = args.root.resolve()
    print(json.dumps(review(**vars(args)), allow_nan=False, indent=2))
