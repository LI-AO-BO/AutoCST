"""Optional two-tab submission and overlap evidence for prepared ResearchSession objects.

No solver or CST import occurs at import time. The caller owns scheduling,
resource checks, finish/cancel, and the two independent result validations.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from pathlib import Path
import time

from .process_identity import matches_process


@dataclass(frozen=True)
class Worker:
    pid: int
    created: float
    cpu_seconds: float


@dataclass(frozen=True)
class Sample:
    tick: float
    pid: int
    creation: str
    paths: tuple[str, str]
    running: tuple[bool, bool]
    workers: tuple[Worker, ...]

    def record(self) -> dict:
        """For a private run receipt. Project paths may contain local user names."""
        return asdict(self)


def _bound(pair):
    """Require exactly the two prepared projects in a dedicated environment."""
    if len(pair) != 2:
        raise ValueError("Expected two independent prepared projects")
    owner = None
    paths = []
    for s in pair:
        b = s.binding
        if not b or not s.job.get("solve") or s.project is None or not s.de.is_connected():
            raise RuntimeError("Missing live solver project")
        identity = (b["cst_pid"], str(b["cst_creation_time"]))
        if not matches_process(b) or s.de.pid() != identity[0] or (owner and identity != owner):
            raise RuntimeError("CST instance changed or projects use different instances")
        owner = identity
        path = Path(b["project_path"]).resolve(strict=True)
        if (path != s.project_path.resolve(strict=True) or path != Path(s.project.filename()).resolve(strict=True)
                or path.parent != s.run_dir.resolve(strict=True)):
            raise RuntimeError("Project identity mismatch")
        paths.append(path)
    if paths[0].parent == paths[1].parent or paths[0].samefile(paths[1]):
        raise RuntimeError("Separate model files and result directories are required")
    opened = [Path(p).resolve(strict=True) for p in pair[0].de.list_open_projects()]
    if len(opened) != 2 or set(opened) != set(paths):
        raise RuntimeError("Unexpected tabs in the dedicated CST environment")
    return owner, tuple(map(str, paths))


def start_pair(left, right) -> None:
    """Submit both without waiting on the first. No retries or implicit cancellation.

    Use a dedicated, externally managed CST environment. A partial failure is
    deliberately raised: inspect both independent start receipts before recovery.
    """
    pair = (left, right)
    initial = _bound(pair)
    for s in pair:
        if (not (s.run_dir / "prepare_completed.json").is_file()
                or not (s.run_dir / "results_reset.json").is_file()
                or any((s.run_dir / f).exists() for f in
                       ("start_requested.json", "start_intent.json", "start_returned.json", "solver_saved.json"))
                or s.project.model3d.is_solver_running(timeout=15)):
            raise RuntimeError("Both projects must be freshly prepared and idle")
    for s in pair:
        if _bound(pair) != initial or s.project.model3d.is_solver_running(timeout=15):
            raise RuntimeError("Pair changed during submission; check both receipts")
        # ResearchSession.start writes its exclusive per-project marker before
        # invoking Model3D.start_solver. Never call run_solver in this loop.
        s.start()


def fd_workers(pid: int) -> tuple[Worker, ...]:
    """Collect frequency-domain tetrahedral workers below one CST PID (optional psutil)."""
    import psutil

    workers = []
    for process in psutil.Process(pid).children(recursive=True):
        try:
            if process.name().lower().startswith("solver_hf_tet"):
                cpu = process.cpu_times()
                workers.append(Worker(process.pid, process.create_time(), cpu.user + cpu.system))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return tuple(workers)


def inspect_start(session, *, workers=fd_workers) -> dict:
    """Observe one ambiguous submission without changing either solver or project.

    The worker list covers the entire frontend, not necessarily this tab.
    A past message can remain in the history after an unrelated message.
    Do not infer completion, license availability or permission to resubmit.
    """
    b = session.binding
    if not b or session.project is None or not session.de.is_connected():
        raise RuntimeError("No bound CST project")
    pid = b["cst_pid"]
    path = session.project_path.resolve(strict=True)

    def verify():
        if (not matches_process(b) or session.de.pid() != pid
                or path != Path(b["project_path"]).resolve(strict=True)
                or path != Path(session.project.filename()).resolve(strict=True)
                or path.parent != session.run_dir.resolve(strict=True)
                or path not in {Path(q).resolve(strict=True) for q in session.de.list_open_projects()}):
            raise RuntimeError("CST session or project changed during observation")

    verify()
    model = session.project.model3d
    running = bool(model.is_solver_running(timeout=15))
    info = model.get_solver_run_info(timeout=15)
    state = info.get("state")
    if state not in ("RUNNING", "SUCCESS", "ABORTED", "FAILED", "PAUSED", "ERROR", "IDLE"):
        state = "UNKNOWN"
    messages = session.project.get_messages()
    notices = ["waiting for frontend license" in str(m.get("text", "")).lower() for m in messages]
    observed = tuple(workers(pid))
    log = path.with_suffix("") / "Result" / "Model.log"
    try:
        size = log.stat().st_size
    except FileNotFoundError:
        size = None
    verify()
    return dict(tick=time.monotonic(), running=running, state=state, messages=len(notices),
                frontend_notice_seen=any(notices), last_message_is_wait=bool(notices and notices[-1]),
                model_log_bytes=size, frontend_workers=[asdict(w) for w in observed])


def sample_pair(left, right, *, workers=fd_workers) -> Sample:
    """Read only. Keep both projects open until measurements are complete."""
    pair = (left, right)
    (pid, created), paths = _bound(pair)
    flags = tuple(bool(s.project.model3d.is_solver_running(timeout=15)) for s in pair)
    observed = tuple(workers(pid))
    return Sample(time.monotonic(), pid, created, paths, flags, observed)


def overlap_seconds(samples, *, min_cpu_seconds: float = .1, max_interval: float = 5.) -> float:
    """Sum well-sampled intervals with two distinct busy workers and both tabs running.

    This is evidence of concurrent work, not a speedup estimate. Exclude
    ambiguous descendants, PID reuse, gaps and startup/teardown intervals.
    """
    if not (math.isfinite(max_interval) and max_interval > 0 and
            math.isfinite(min_cpu_seconds) and min_cpu_seconds >= 0):
        raise ValueError("Expected finite, nonnegative CPU threshold and positive time bound")
    total = 0.
    prior = None
    for sample in samples:
        if (not math.isfinite(sample.tick) or len(set(sample.paths)) != 2 or len(sample.paths) != 2
                or len(sample.running) != 2 or len({w.pid for w in sample.workers}) != len(sample.workers)
                or any(not math.isfinite(w.cpu_seconds) or w.cpu_seconds < 0 or
                       not math.isfinite(w.created) for w in sample.workers)):
            raise ValueError("Invalid pair observation")
        if prior is not None:
            seconds = sample.tick - prior.tick
            if (seconds <= 0 or sample.pid != prior.pid or sample.creation != prior.creation
                    or sample.paths != prior.paths):
                raise ValueError("Clock or pair identity changed")
            if (seconds <= max_interval and all(prior.running) and all(sample.running)
                    and len(prior.workers) == len(sample.workers) == 2):
                old = {(w.pid, w.created): w.cpu_seconds for w in prior.workers}
                if all(w.cpu_seconds - old.get((w.pid, w.created), math.inf) > min_cpu_seconds
                       for w in sample.workers):
                    total += seconds
        prior = sample
    return total
