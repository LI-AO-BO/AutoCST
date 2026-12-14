"""Read exact CST 1D results from an AutoCST run, without a design environment."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from pathlib import Path


def _page(offset: int, limit: int, maximum: int) -> slice:
    if type(offset) is not int or type(limit) is not int or offset < 0 or not 1 <= limit <= maximum:
        raise ValueError(f"Require integer offset >= 0 and 1 <= limit <= {maximum}")
    return slice(offset, offset + limit)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _curve_digest(x, y) -> str:
    # Use the original CSV serialization even for newly requested native curves.
    digest = hashlib.sha256()
    row = io.StringIO(newline="")
    writer = csv.writer(row)
    writer.writerow(["x", "real", "imag"])
    for f, value in zip(x, y):
        writer.writerow([f, value.real, value.imag])
        if row.tell() > 65536:
            digest.update(row.getvalue().encode())
            row.seek(0)
            row.truncate(0)
    digest.update(row.getvalue().encode())
    return digest.hexdigest()


class SavedResults:
    def __init__(self, store, run_id: str):
        run = store.run(run_id)
        if run["state"] not in {"completed", "needs_attention"}:
            raise ValueError("Read only a completed run or a closed project awaiting export recovery")
        directory = Path(run["run_directory"]).resolve()
        if directory != store.runs_dir.resolve() / run_id or directory.parent != store.runs_dir.resolve():
            raise ValueError("Run directory is outside the local research store")
        project = directory / "project.cst"
        saved = _read(directory / "solver_saved.json")
        closed = _read(directory / "project_closed.json")
        if (not saved.get("solver_success") or not saved.get("fresh_run_confirmed") or
                saved.get("solver_info", {}).get("state") != "SUCCESS"):
            raise RuntimeError("A fresh successful solve was not established")
        if (project.resolve() != project or Path(saved["project_path"]).resolve() != project or
                Path(closed["project_path"]).resolve() != project):
            raise RuntimeError("Saved and closed receipts must refer to this run's project")
        if _hash(project) != saved["project_sha256"]:
            raise RuntimeError("The saved project changed after the solver receipt")
        self.identity = {"run_id": run_id, "state": run["state"], "project_sha256": saved["project_sha256"]}
        self.metadata = _read(directory / "result_metadata.json") if (directory / "result_metadata.json").is_file() else []
        from .research_backend import _load_cst
        _, _, results = _load_cst()
        self.project = results.ProjectFile(str(project), allow_interactive=False)
        self.module = self.project.get_3d()
        self.paths = tuple(self.module.get_tree_items())

    def tree(self, contains: str = "", offset: int = 0, limit: int = 40) -> dict:
        page = _page(offset, limit, 100)
        if not isinstance(contains, str) or len(contains) > 1024:
            raise ValueError("Expected a literal result-tree filter")
        matches = [path for path in self.paths if contains.casefold() in path.casefold()]
        items = []
        for path in matches[page]:
            ids = list(self.module.get_run_ids(path))
            items.append({"treepath": path, "native_run_count": len(ids), "native_run_ids": ids[:100]})
        return {**self.identity, "matching_count": len(matches), "offset": offset, "items": items}

    def curve(self, treepath: str, native_run_id: int = 0, offset: int = 0, limit: int = 128) -> dict:
        page = _page(offset, limit, 2048)
        if not isinstance(treepath, str) or treepath not in self.paths:
            raise ValueError("Use an exact path returned by result-tree")
        if type(native_run_id) is not int or native_run_id < 0 or native_run_id not in self.module.get_run_ids(treepath):
            raise ValueError("Requested native run ID is unavailable for this path")
        item = self.module.get_result_item(treepath, run_id=native_run_id)
        if item.run_id != native_run_id or item.treepath != treepath:
            raise RuntimeError("CST returned a different result identity")
        x = list(map(float, item.get_xdata()))
        y = list(map(complex, item.get_ydata()))
        if not x or len(x) != len(y) or not all(math.isfinite(f) for f in x) or not all(
                math.isfinite(v.real) and math.isfinite(v.imag) for v in y):
            raise RuntimeError("Empty, non-finite or mismatched native data")
        digest = _curve_digest(x, y)
        prior = [row for row in self.metadata if row["treepath"] == treepath and row["run_id"] == native_run_id]
        if any(row["sha256"] != digest or row["xlabel"] != item.xlabel or row["ylabel"] != item.ylabel
               for row in prior):
            raise RuntimeError("Native values or units disagree with the original curve receipt")
        return {**self.identity, "treepath": treepath, "native_run_id": native_run_id,
                "title": item.title, "xlabel": item.xlabel, "ylabel": item.ylabel,
                "sample_count": len(x), "offset": offset, "curve_sha256": digest,
                "matches_original_export": True if prior else None, "x": x[page],
                "real": [v.real for v in y[page]], "imag": [v.imag for v in y[page]]}
