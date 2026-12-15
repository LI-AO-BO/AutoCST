"""Offline audit of independently excited single-mode CST 2025 frequency-domain columns."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import re

from .saved_results import SavedResults


def file_sha256(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def mesh_record(path):
    """Compare complete native files, including curved geometry. Equal element counts are insufficient."""
    with Path(path).open("rb") as f:
        header = f.read(65536).partition(b"\nend\n")
        if not header[1] or not header[0].startswith(b"SLIM\nformat binary_little_endian 1.4:0 "):
            raise ValueError("Unrecognized 3D SLIM header")
        text = header[0].decode("ascii")
        counts = {}
        minimum_bytes = 0
        for key, stride in (("node", 28), ("edge", 12), ("triangle", 16), ("tetrahedron", 20)):
            matches = re.findall(rf"^element {key} (\d+)$", text, re.M)
            if len(matches) != 1:
                raise ValueError(f"Missing or duplicate {key} count")
            counts[key] = int(matches[0])
            minimum_bytes += counts[key]*stride
        size = f.seek(0, 2)
        if not counts["node"] or not counts["tetrahedron"] or size < len(header[0])+len(header[1])+minimum_bytes:
            raise ValueError("Invalid or truncated mesh")
        f.seek(0)
        return {"bytes": size, "sha256": hashlib.file_digest(f, "sha256").hexdigest(), **counts}


def sample(curve, frequency_ghz):
    """No nearest-point substitution. A duplicate frequency is ambiguous even if the values agree."""
    if type(frequency_ghz) not in (float, int) or frequency_ghz <= 0 or not math.isfinite(frequency_ghz):
        raise ValueError("Supply a finite positive frequency in GHz")
    if (curve["native_run_id"] != 0 or curve["xlabel"] != "Frequency / GHz"
            or curve["offset"] != 0 or curve["sample_count"] != len(curve["x"])):
        raise ValueError("Expected a complete active frequency curve in GHz")
    indexes = [i for i, f in enumerate(curve["x"]) if math.isclose(f, frequency_ghz, rel_tol=0, abs_tol=1e-10)]
    if len(indexes) != 1:
        raise ValueError("Need exactly one saved sample at the requested frequency")
    i = indexes[0]
    return [curve["real"][i], curve["imag"][i]]


def read_ports(store, run_id, *, ports, sources, frequency_ghz, monitors=()):
    """Reopen a closed project without changing CST, check the log and collect exact complex samples."""
    from .fixtures import s_queries
    from .research_backend import _parse_solver_log

    required = s_queries(ports, sources)
    if not sources:
        raise ValueError("An explicit list of excited columns is required")
    if (not isinstance(monitors, (tuple, list)) or
            any(not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]{0,63}", name)
                for name in monitors) or len(monitors) != len(set(monitors))):
        raise ValueError("Provide a list of unique monitored element names")
    result = SavedResults(store, run_id)
    directory = store.runs_dir/run_id
    solver = json.loads((directory / "solver_evidence.json").read_text(encoding="utf-8"))
    log = directory / "solver.log"
    if file_sha256(log) != solver["sha256"]:
        raise RuntimeError("Solver log differs from receipt")
    raw = log.read_text(encoding="utf-8", errors="replace")
    observed = _parse_solver_log(raw)
    job = json.loads((directory / "research_job.json").read_text(encoding="utf-8"))
    history = job["history_text"]
    prepared = json.loads((directory / "preparation.json").read_text(encoding="utf-8"))
    if hashlib.sha256(history.encode()).hexdigest() != prepared["history_sha256"]:
        raise RuntimeError("History differs from the preparation receipt")
    discrete = set(re.findall(r'With Discrete(?:Face)?Port\s+\.Reset\s+\.PortNumber "(\d+)"', history))
    expected = [{"port": str(j), "mode": None if str(j) in discrete else 1} for j in sorted(sources, key=str)]
    # A one-point solve can omit the sweep's "Calculation finished successfully."
    # SavedResults already requires a separate native SUCCESS and a fresh closed project.
    finished = observed["calculation_finished_successfully"] or (
        "Calculation 1 of 1 (Frequency:" in raw and "Postprocessing finished." in raw
        and "Total Solver Time" in raw)
    if observed["observed_sources"] != expected:
        raise RuntimeError(f"Expected actual excitations {expected}, observed {observed['observed_sources']}")
    if not finished:
        raise RuntimeError("Missing final calculation or single-sample postprocessing log")
    mesh = mesh_record(directory / "project" / "Result" / "3d.slim")
    if mesh["tetrahedron"] != observed["final_mesh_cells"]:
        raise RuntimeError("Saved mesh and final solver log disagree")
    curves = {}

    def read(path, unit):
        c = result.curve(path, limit=2048)
        if c["ylabel"] != unit:
            raise ValueError(f"Unexpected unit for {path}: {c['ylabel']!r}")
        v = sample(c, frequency_ghz)
        curves[path] = {"sha256": c["curve_sha256"], "unit": unit, "original_export": c["matches_original_export"]}
        return v

    matrix = {path.rsplit("\\", 1)[1]: read(path, "") for path in required}
    refs = {}
    for i in range(1, ports+1):
        path = rf"1D Results\Reference Impedance\ZRef {i}(1)"
        refs[str(i)] = read(path, "Impedance / Ohm")
    power, loads = {}, {}
    for j in sources:
        stem = rf"1D Results\Power\Excitation [{j}]"
        power[str(j)] = {}
        for item in ("Power Stimulated", "Power Accepted", "Power Outgoing all Ports", "Loss in Lumped Elements",
                     "Power Radiated", "Power Absorbed"):
            path = stem + "\\" + item
            if path in result.paths or item == "Power Stimulated":
                power[str(j)][item] = read(path, "W")
        for name in monitors:
            loads.setdefault(name, {})[str(j)] = {
                var: read(rf"1D Results\Lumped Elements\{group}\{name} [{j}]", unit)
                for var, group, unit in (("voltage_v", "Voltages", "Voltage / V"),
                                         ("current_a", "Currents", "Current / A"))}
    return {**result.identity, "frequency_ghz": frequency_ghz, "source_ports": list(sources),
            "observed_sources": observed["observed_sources"], "history_sha256": prepared["history_sha256"],
            "log_sha256": solver["sha256"], "source_records": observed["source_records"], "mesh": mesh,
            "s": matrix, "z_ref_ohm": refs, "power_w": power, "loads": loads, "curves": curves}
