"""Open a separate review copy and inspect modes in an explicitly selected, idle CST session."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import stat
import uuid

from autocst.field_checks import check_mode, read_surface
from autocst.process_identity import matches_process
from autocst.research_backend import _load_cst
from autocst.research_service import ResearchService, sha256
from autocst.service import write_json
from integration.check_split_cell import audit


def _ordinary(path: Path):
    flags = getattr(path.lstat(), "st_file_attributes", 0)
    if path.is_symlink() or flags & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Do not copy linked files or directories")


def _size(folder: Path):
    _ordinary(folder)
    size = 0
    for path in folder.iterdir():
        _ordinary(path)
        if path.is_dir():
            size += _size(path)
        elif path.is_file():
            size += path.stat().st_size
        else:
            raise ValueError("Unexpected project entry")
    return size


def make_copy(source: Path, output: Path, expected: str) -> Path:
    """Copy the .cst and sibling directory together. A scalar .cst hash does not cover the result database."""
    project = source / "project.cst"
    _ordinary(project)
    if sha256(project) != expected:
        raise ValueError("Changed source project")
    size = project.stat().st_size + _size(source / "project")
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Choose a separate review directory")
    output.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(output.parent).free < size + 1024**3:
        raise RuntimeError("Insufficient space for the review copy and 1 GiB reserve")
    output.mkdir(exist_ok=False)
    target = output / "project.cst"
    shutil.copy2(project, target)
    shutil.copytree(source / "project", output / "project")
    if sha256(target) != expected or sha256(project) != expected:
        raise RuntimeError("Project identity changed during copy")
    return target


def children(model, parent: str, maximum: int = 128):
    """Use native tree identities rather than guessed, localized leaf labels."""
    node = model.ResultTree.GetFirstChildName(parent)
    paths = []
    while node:
        if not node.startswith(parent+"\\") or node in paths or len(paths) == maximum:
            raise RuntimeError("Unexpected native result tree")
        paths.append(node)
        node = model.ResultTree.GetNextItemName(node)
    return paths


def select(model, path: str):
    if not model.SelectTreeItem(path):
        raise RuntimeError(f"Cannot select {path}")


def export_ports(model, directory: Path, parameters: dict, incident_w: float):
    """Use peak E/H phasors. Mode 2 is a normalized basis field, not a second excitation."""
    parent = r"2D/3D Results\Port Modes\Zmax\In"
    paths = children(model, parent)
    reports = []
    for index in (1, 2):
        files = []
        for field in ("e", "h"):
            node = parent + f"\\{field}{index}"
            if node not in paths:
                raise ValueError(f"Missing incoming mode {node}")
            file = directory / f"in_{field}{index}.txt"
            if file.exists():
                raise FileExistsError(file)
            select(model, node)
            export = model.ASCIIExport
            export.Reset()
            export.FileName(str(file))
            export.Mode("FixedNumber")
            export.Step(9)
            export.Execute()
            files.append(file)
        z = sum(parameters[k] for k in ("substrate_height_mm", "metal_thickness_mm", "air_height_mm"))
        result = check_mode(*files, period_mm=parameters["period_mm"], z_mm=z, incident_w=incident_w)
        reports.append({"mode": index, "files": {f.name: sha256(f) for f in files}, **result})
    axes = {row["dominant_e_axis"] for row in reports}
    return {"modes": reports, "passed": axes == {"x", "y"} and all(row["passed"] for row in reports),
            "excitation": "Only mode 1 was driven. Mode 2 is a port basis check."}


def monitor_path(tree: dict, view: str) -> str:
    keyword = {"current": "Surface Current", "electric": "E-Field", "magnetic": "H-Field"}[view]
    matches = [node for folder, entries in tree.items() if folder.rsplit("\\", 1)[-1].casefold() == keyword.casefold()
               for node in entries]
    if len(matches) != 1:
        raise ValueError(f"Expected one {view} monitor. Inspect the saved review.json.")
    return matches[0]


def export_current(model, tree: dict, directory: Path) -> dict:
    path = monitor_path(tree, "current")
    select(model, path)
    file = directory / "surface_current.txt"
    if file.exists():
        raise FileExistsError(file)
    export = model.ASCIIExport
    export.Reset()
    export.FileName(str(file))
    export.Mode("FixedNumber")
    export.Step(61)
    export.Execute()
    rows = read_surface(file)
    return {"path": path, "filename": file.name, "sha256": sha256(file), "samples": len(rows),
            "scope": "CST face samples on multiple surfaces. Do not substitute a surface average for terminal I."}


def review(root: Path, run_id: str, *, pid: int, creation_time: str, view="geometry", ports=False,
           export_surface=False):
    if not (root / ".autocst" / "research.sqlite3").is_file():
        raise ValueError("Use a store root containing this saved AutoCST run")
    store = ResearchService(root).store
    run = store.run(run_id)
    params = run["job"]["parameters"]
    f = (params["fmin_ghz"] + params["fmax_ghz"]) / 2
    validated = audit(root, run_id, f)
    binding = {"cst_pid": pid, "cst_creation_time": creation_time}
    if not matches_process(binding):
        raise RuntimeError("Selected CST session changed")
    _, interface, _ = _load_cst()
    de = interface.DesignEnvironment.connect(pid)
    if de.pid() != pid or not de.is_connected() or not matches_process(binding):
        raise RuntimeError("Session does not match the requested CST process")
    original = set(de.list_open_projects())
    for filename in original:
        if de.get_open_project(filename).model3d.is_solver_running(timeout=None):
            raise RuntimeError("A project is solving. Leave that session alone.")
    out = Path(__file__).resolve().parents[1] / ".autocst" / "view" / uuid.uuid4().hex[:12]
    target = make_copy(store.runs_dir/run_id, out, validated["project_sha256"])
    if (set(de.list_open_projects()) != original or not matches_process(binding)
            or any(de.get_open_project(name).model3d.is_solver_running(timeout=None) for name in original)):
        raise RuntimeError("Session changed before opening the review copy")
    entry = {"run_id": run_id, "review_id": out.name, "project_sha256": validated["project_sha256"],
             "source_internal_checks": validated["passed"], "requested_view": view}
    write_json(out/"review_input.json", entry)
    project = de.open_project(str(target))
    if Path(project.filename()).resolve() != target or project.model3d.is_solver_running(timeout=None):
        raise RuntimeError("Unexpected active project")
    project.activate()
    m = project.model3d
    field_tree = {folder: children(m, folder) for folder in children(m, "2D/3D Results")}
    report = {**entry, "field_tree": field_tree}
    write_json(out/"review.json", report)
    if ports:
        report["incoming"] = export_ports(m, out, params, validated["stimulated_w"])
    if export_surface:
        report["surface_current"] = export_current(m, field_tree, out)
    write_json(out/"review.json", report)
    if view == "geometry":
        select(m, "Components")
        m.Plot.ZoomToStructure()
        m.Plot.Update()
    elif view == "mode":
        select(m, r"2D/3D Results\Port Modes\Zmax\In\e1")
    elif view in ("current", "electric", "magnetic"):
        select(m, monitor_path(field_tree, view))
    else:
        raise ValueError("Unsupported review type")
    if Path(de.active_project().filename()).resolve() != target or not original.issubset(de.list_open_projects()):
        raise RuntimeError("Unexpected session change during review")
    write_json(out/"displayed.json", {"view": view})
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--creation-time", required=True)
    parser.add_argument("--view", choices=("geometry", "mode", "current", "electric", "magnetic"), default="geometry")
    parser.add_argument("--ports", action="store_true")
    parser.add_argument("--export-current", action="store_true", help="Save native complex surface-current face data")
    args = parser.parse_args()
    result = review(args.root, args.run_id, pid=args.pid, creation_time=args.creation_time,
                    view=args.view, ports=args.ports, export_surface=args.export_current)
    print(json.dumps(result, allow_nan=False, indent=2))
    raise SystemExit(2 if args.ports and not result["incoming"]["passed"] else 0)
