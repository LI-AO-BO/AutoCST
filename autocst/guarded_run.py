"""One foreground CST solve with a memory, disk and wall-time guard on its own new project."""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
from pathlib import Path
import shutil
import sys
import time

from .process_identity import matches_process


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _put(path, **data):
    with path.open("x", encoding="utf-8") as f:
        json.dump({"utc": _utc(), **data}, f, allow_nan=False, indent=2)


def resources(directory):
    """Available RAM, storage and Windows commit headroom, not current pagefile occupancy."""
    import psutil
    commit = None
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD)] + [
                (name, ctypes.c_ulonglong) for name in
                ("total", "available", "total_commit", "available_commit",
                 "total_virtual", "available_virtual", "extended")]

        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        query = ctypes.WinDLL("kernel32", use_last_error=True).GlobalMemoryStatusEx
        query.argtypes = [ctypes.POINTER(MemoryStatus)]
        query.restype = wintypes.BOOL
        if not query(ctypes.byref(status)):
            raise OSError(ctypes.get_last_error(), "Windows memory status unavailable")
        commit = status.available_commit/2**30
    return dict(available_gib=psutil.virtual_memory().available/2**30,
                disk_gib=shutil.disk_usage(directory).free/2**30,
                commit_gib=commit, cpu_pct=psutil.cpu_percent())


def reason(sample, elapsed_s, *, timeout_s, ram_gib, disk_gib, commit_gib):
    values = [elapsed_s, timeout_s, ram_gib, disk_gib, commit_gib]
    if (any(type(x) not in (float, int) or not math.isfinite(x) for x in values)
            or elapsed_s < 0 or min(values[1:]) <= 0):
        raise ValueError("Expected nonnegative elapsed time and finite positive limits")
    for name, limit in (("available_gib", ram_gib), ("commit_gib", commit_gib), ("disk_gib", disk_gib)):
        value = sample[name]
        if name == "commit_gib" and value is None and sys.platform != "win32":
            continue
        if type(value) not in (float, int) or not math.isfinite(value) or value < 0:
            raise ValueError("Invalid host reading: "+name)
        if value <= limit:
            return name
    if elapsed_s >= timeout_s:
        return "timeout_s"
    return None


def solve_new(de, project, binding, *, timeout_s, ram_gib=3., disk_gib=4., commit_gib=2.):
    """Start exactly once on a fresh, explicitly bound project. Never close an application.

    This is for a new prepared local project.cst only, outside queued ResearchService
    jobs. Its parent must be unique to this attempt. No remote/cluster solves. Polling
    can lag allocations or an unresponsive native API. It cannot guarantee a hard limit.
    """
    limits = dict(timeout_s=timeout_s, ram_gib=ram_gib, disk_gib=disk_gib, commit_gib=commit_gib)
    path = Path(binding["project_path"]).resolve(strict=True)
    out = path.parent
    if path.name != "project.cst" or not path.is_file():
        raise ValueError("Supply the new per-attempt project.cst")
    m = project.model3d

    def owned():
        if (not matches_process(binding) or not de.is_connected() or de.pid() != binding["cst_pid"]
                or Path(project.filename()).resolve() != path):
            raise RuntimeError("Cannot identify the bound project and CST process")

    owned()
    # CST can still report SUCCESS for another project in the same GUI. Verify
    # a transition from no result curves to a populated 1D tree on this project.
    if (Path(de.active_project().filename()).resolve() != path or m.is_solver_running(timeout=None)
            or any(str(x).startswith("1D Results\\") for x in m.get_tree_items())):
        raise RuntimeError("Expected a new idle project without results")
    sample = resources(out)
    stop = reason(sample, 0., **limits)
    if stop:
        raise RuntimeError("Initial resource limit reached: "+stop)
    _put(out/"start_intent.json", binding=binding, limits=limits, initial=sample,
         before=m.get_solver_run_info(timeout=None))
    start = time.monotonic()
    with (out/"resources.csv").open("x", newline="", encoding="ascii") as log:
        writer = csv.writer(log)
        writer.writerow(["utc", "elapsed_s", "available_gib", "commit_gib", "disk_gib", "cpu_pct", "running"])
        owned()
        if m.is_solver_running(timeout=None):
            raise RuntimeError("Solver already running before start")
        m.start_solver(timeout=None)
        _put(out/"start_returned.json", started=True)
        seen = False
        while True:
            owned()
            running = bool(m.is_solver_running(timeout=None))
            sample = resources(out)
            elapsed = time.monotonic()-start
            writer.writerow([_utc(), elapsed, sample["available_gib"], sample["commit_gib"],
                             sample["disk_gib"], sample["cpu_pct"], running])
            log.flush()
            if not running:
                state = m.get_solver_run_info(timeout=None)
                if (state.get("state") == "SUCCESS"
                        and any(str(x).startswith("1D Results\\") for x in m.get_tree_items())):
                    receipt = dict(elapsed_s=elapsed, solver=state, seen_running=seen)
                    _put(out/"solver_return.json", **receipt)
                    return receipt
                if seen or elapsed >= min(30., timeout_s) or state.get("state") in ("FAILED", "ABORTED", "ERROR"):
                    _put(out/"solver_incomplete.json", elapsed_s=elapsed, solver=state, seen_running=seen)
                    raise RuntimeError("No successful native completion. Inspect the saved state.")
            else:
                seen = True
                stop = reason(sample, elapsed, **limits)
                if stop:
                    _put(out/"limit.json", reason=stop, elapsed_s=elapsed, sample=sample)
                    owned()
                    requested = bool(m.is_solver_running(timeout=None))
                    if requested:
                        m.abort_solver(timeout=None)
                    _put(out/"limit_return.json", requested=requested,
                         still_running=bool(m.is_solver_running(timeout=None)))
                    raise RuntimeError("Solver resource guard: "+stop+". Inspect project before any new attempt.")
            time.sleep(1.)
