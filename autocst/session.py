"""Bounded CST probes, with optional local storage of an explicit process identity."""
from __future__ import annotations

import json
import re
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


def startup_status() -> dict:
    """Check for elevation flags without starting an application or returning local paths."""
    from .config import find_cst
    from .cst_backend import launch_permission_diagnostic

    root = find_cst()
    installed = root is not None and (root / "AMD64" / "CST DESIGN ENVIRONMENT_AMD64.exe").is_file()
    check = launch_permission_diagnostic(root) if installed else {}
    return {"installed": installed, "checked": check.get("checked", False),
            "administrator_required": check.get("administrator_required"),
            "worker_elevated": check.get("worker_elevated"), "blocked": check.get("blocked"),
            "license_checked": False, "solver_checked": False}


def _binding(root: Path, name: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", name):
        raise ValueError("Session names must be 1-48 ASCII letters, digits, hyphens or underscores, starting alphanumeric")
    folder = Path(root).resolve() / ".autocst"
    path = folder / ("session-" + name.lower() + ".json")
    if folder.resolve() != folder or path.is_symlink() or path.resolve() != path:
        raise ValueError("Expected a local session file inside .autocst")
    return path


def _read_binding(path: Path) -> tuple[int, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or set(data) != {"cst_pid", "cst_creation_time"} or
            type(data["cst_pid"]) is not int or not 0 < data["cst_pid"] < 2**31 or
            not isinstance(data["cst_creation_time"], str) or
            not re.fullmatch(r"[0-9]{1,20}", data["cst_creation_time"])):
        raise ValueError("Invalid saved CST identity")
    return data["cst_pid"], data["cst_creation_time"]


def local_session(root: Path, pid: int | None = None, creation_time: str | None = None, *,
                  remember: str | None = None, resume: str | None = None, preflight: bool = False) -> dict:
    """Reuse only an explicitly selected identity. Never start a replacement on failure."""
    if sum((pid is not None, resume is not None, preflight)) != 1:
        raise ValueError("Select one PID, --resume, or --preflight")
    if pid is None and (creation_time is not None or remember is not None):
        raise ValueError("--creation-time and --remember require an explicit PID")
    if preflight:
        return startup_status()
    if resume is not None:
        pid, creation_time = _read_binding(_binding(root, resume))
    dst = _binding(root, remember) if remember is not None else None
    report = inspect_session(pid, creation_time)
    if dst is not None:
        pair = (report["cst_pid"], report["cst_creation_time"])
        dst.parent.mkdir(exist_ok=True)
        try:
            with dst.open("x", encoding="utf-8") as f:
                json.dump({"cst_pid": pair[0], "cst_creation_time": pair[1]}, f)
        except FileExistsError:
            if _read_binding(dst) != pair:
                raise FileExistsError("Session name already bound. Use a fresh name for a new process.") from None
    # An occupied session is useful to recognize, but this probe never makes it available for writing.
    return report


if __name__ == "__main__":
    try:
        print("AUTOCST " + json.dumps(_inspect(int(sys.argv[1]), sys.argv[2])))
    except Exception as error:
        print("AUTOCST " + json.dumps({"error": f"{type(error).__name__}: {error}"}))
        raise SystemExit(1)
