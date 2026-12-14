"""Bounded, read-only probe for a specifically selected local CST process."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from .process_identity import get_process_identity


def _inspect(pid: int, creation_time: str) -> dict:
    from .research_backend import _load_cst

    before = get_process_identity(pid)
    if not before["alive"] or before["creation_time"] != creation_time:
        raise RuntimeError("CST process exited or PID changed before connection")
    _, interface, results = _load_cst()
    de = interface.DesignEnvironment.connect(pid)
    if not de.is_connected() or de.pid() != pid:
        raise RuntimeError("The connected design environment does not match the requested PID")
    count = len(de.list_open_projects())
    report = {
        "cst_pid": pid, "cst_creation_time": creation_time, "connected": True,
        "results_version": results.get_version_info().get("_cst_results", {}).get("Version"),
        "open_project_count": count, "empty_session": count == 0,
        "quiet_mode": bool(de.in_quiet_mode()),
        "solver_checked": False, "license_checked": False,
    }
    # Do not enumerate paths in the response, switch quiet mode, save, or call de.close().
    if get_process_identity(pid) != before:
        raise RuntimeError("CST process identity changed during connection")
    return report


def inspect_session(pid: int, expected_creation_time: str | None = None, *, timeout: int = 25) -> dict:
    """Bound native calls in a child. A timeout stops only that short-lived Python probe."""
    identity = get_process_identity(pid)
    created = identity["creation_time"]
    if not identity["alive"] or not created:
        raise RuntimeError("Selected PID is unavailable. Check CST startup and Windows session access.")
    if expected_creation_time is not None and created != expected_creation_time:
        raise RuntimeError("Selected PID was reused. Select the intended CST instance again.")
    try:
        child = subprocess.run(
            [sys.executable, "-m", "autocst.session", str(pid), created],
            cwd=Path(__file__).resolve().parent.parent, stdin=subprocess.DEVNULL,
            capture_output=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("CST probe timed out. Check startup or dialogs. CST was left running.") from exc
    try:
        # Native components can write diagnostics to stdout even after Python exits.
        lines = [line[8:] for line in child.stdout.splitlines() if line.startswith(b"AUTOCST ")]
        if len(lines) != 1:
            raise ValueError("Missing or ambiguous probe receipt")
        report = json.loads(lines[0])
    except ValueError as exc:
        raise RuntimeError(f"CST probe returned no valid receipt (exit {child.returncode})") from exc
    if child.returncode or not report.get("connected"):
        raise RuntimeError(report.get("error", "Could not connect to CST"))
    if (report["cst_pid"] != pid or report["cst_creation_time"] != created or
            get_process_identity(pid) != identity):
        raise RuntimeError("Probe receipt and live process identity disagree")
    return report


if __name__ == "__main__":
    try:
        print("AUTOCST " + json.dumps(_inspect(int(sys.argv[1]), sys.argv[2])))
    except Exception as error:
        print("AUTOCST " + json.dumps({"error": f"{type(error).__name__}: {error}"}))
        raise SystemExit(1)
