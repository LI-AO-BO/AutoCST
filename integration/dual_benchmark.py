"""Opt-in benchmark: replay two small, previously solved template jobs on distinct local CST sessions.

Each lane has a snapshot of the implementation and its own queue, event names,
project and result store. Only the two specified jobs can be run by this client.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from autocst.research_service import ResearchService
from autocst.service import submission_lock, write_json


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def seconds(timestamp):
    return datetime.fromisoformat(timestamp).timestamp()


def compare(original: Path, replica: Path):
    def rows(directory):
        with (directory / "reflection.csv").open(encoding="utf-8", newline="") as stream:
            return [(float(row["frequency_ghz"]), complex(float(row["s11_real"]), float(row["s11_imag"])),
                     complex(float(row["cross_real"]), float(row["cross_imag"]))) for row in csv.DictReader(stream)]
    left, right = rows(original), rows(replica)
    if not left or [r[0] for r in left] != [r[0] for r in right]:
        raise ValueError("Frequency grids do not match")
    delta = max(abs(a[k] - b[k]) for a, b in zip(left, right) for k in (1, 2))
    return {"samples": len(left), "max_complex_delta": delta,
            "identical_history": digest(original / "history.vba") == digest(replica / "history.vba"),
            "same_final_cells": read(original / "solver_evidence.json")["final_mesh_cells"]
                                == read(replica / "solver_evidence.json")["final_mesh_cells"]}


def replay_input(source, pid, created):
    # The SQLite index sorts object keys. Recover the original parameter order
    # from preparation so the regenerated history must still match byte for byte.
    run = read(Path(source["run_directory"]) / "preparation.json")["job"]
    if run != source["job"]:
        raise ValueError("Original preparation disagrees with the indexed job")
    if source["state"] != "completed" or run["kind"] != "metasurface" or not run.get("solve"):
        raise ValueError("Replay requires a completed metasurface template solve")
    if run["timeout_seconds"] > 600:
        raise ValueError("The two-session benchmark accepts at most 600 seconds per job")
    fields = ("kind", "parameters", "lumped_elements", "solve", "timeout_seconds", "preview_seconds", "result_queries")
    job = {key: run[key] for key in fields if key in run}
    job.update(cst_pid=pid, cst_creation_time=created)
    return job


def stage(root, folder, source, pid, created):
    library = folder / "autocst"
    library.mkdir(parents=True, exist_ok=False)
    for path in (root / "autocst").glob("*.py"):
        shutil.copyfile(path, library / path.name)
    local = ResearchService(folder)
    job = replay_input(source, pid, created)
    spec = dict(source["spec"], budgets={"max_runs": 1, "max_run_solver_seconds": job["timeout_seconds"],
                                        "max_total_solver_seconds": job["timeout_seconds"]})
    experiment = local.create_experiment(spec)
    prepared = local.prepare_job(experiment["experiment_id"], job,
                                 {"reason": "Independent dual-session timing replay", "source": source["run_id"]})
    original = Path(source["run_directory"])
    # Compare each serialization with its peer. The runner's local history
    # file uses Windows newlines, while the API transfers LF-only UTF-8 bytes.
    if not (prepared["history_sha256"] == read(original / "binding.json")["history_sha256"]
            == read(original / "preparation.json")["history_sha256"]
            == hashlib.sha256(source["job"]["history_text"].encode()).hexdigest()):
        raise ValueError("Template changed since the serial run. Establish a fresh reference.")
    return local, prepared


def benchmark(root, selections):
    import psutil
    if len(selections) != 2 or selections[0][1] == selections[1][1]:
        raise ValueError("Supply two different CST PIDs")
    service = ResearchService(root)
    logical = psutil.cpu_count()
    available_gib = psutil.virtual_memory().available / 2**30
    if logical < 8 or available_gib < 8:
        raise RuntimeError("Insufficient headroom for this two-by-four-CPU trial")
    sources = [service.store.run(run_id) for run_id, _, _ in selections]
    for source, (_, pid, created) in zip(sources, selections):
        replay_input(source, pid, created)
        service.inspect_session(pid, created)
        reference = read(Path(source["run_directory"]) / "result.json")
        if not reference["solver_success"] or not reference["numerical_validity"]["passed"]:
            raise ValueError("Require serial solver and internal numerical checks before replay")
    with submission_lock(service.state / "runner.lock"):
        if service.store.active_runs() or any(r["state"] == "queued" for r in service.store.runs()):
            raise RuntimeError("Wait until the primary queue is empty")
        out = service.state / "dual" / uuid.uuid4().hex[:10]
        print("Trial", out.name, flush=True)
        plans = [stage(root, out / name, source, pid, stamp)
                 for name, source, (_, pid, stamp) in zip(("a", "b"), sources, selections)]
        records = [api.submit_job(p["prepared_id"], "dual-replay") for api, p in plans]
        write_json(out / "trial.json", {"sources": [s["run_id"] for s in sources],
                                        "lanes": [r["run_id"] for r in records],
                                        "logical_cpus": logical, "available_gib": available_gib})
        samples = []
        stop = threading.Event()
        def sample():
            psutil.cpu_percent()
            while not stop.wait(1):
                samples.append([time.monotonic() - start, psutil.cpu_percent(),
                                psutil.virtual_memory().available / 2**30])
        workers = []
        start = time.monotonic()
        thread = threading.Thread(target=sample, daemon=True)
        thread.start()
        try:
            for (api, _), record in zip(plans, records):
                with (api.root / "receipt.log").open("xb") as stream:
                    workers.append(subprocess.Popen(
                        [sys.executable, "-m", "autocst", "--root", str(api.root), "research", "run-one", record["run_id"]],
                        cwd=api.root, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONPATH=str(api.root))))
        finally:
            codes = [worker.wait() for worker in workers]
            elapsed = time.monotonic() - start
            stop.set()
            thread.join()
            write_json(out / "resource_samples.json", {"columns": ["seconds", "cpu_percent", "available_gib"],
                                                        "rows": samples, "exit_codes": codes})
        metrics, spans = [], []
        for (api, _), record, source in zip(plans, records, sources):
            run = api.store.run(record["run_id"])
            if run["state"] != "completed":
                raise RuntimeError(f"Lane {api.root.name} ended in {run['state']}. Inspect trial records.")
            new = Path(run["run_directory"])
            item = compare(Path(source["run_directory"]), new)
            item["internal_check_passed"] = read(new / "result.json")["numerical_validity"]["passed"]
            metrics.append(item)
            spans.append([seconds(read(new / f"solver_{phase}.json")["utc"]) for phase in ("waiting", "completed")])
        overlap = max(0, min(s[1] for s in spans) - max(s[0] for s in spans))
        serial = sum(seconds(s["updated_utc"]) - seconds(s["created_utc"]) for s in sources)
        finished = [api.store.run(rec["run_id"]) for (api, _), rec in zip(plans, records)]
        interval = max(seconds(r["updated_utc"]) for r in finished) - min(seconds(r["created_utc"]) for r in records)
        report = {"serial_sum_queue_to_final_s": serial, "dual_queue_to_final_s": interval,
                  "dual_worker_wall_s": elapsed, "queue_to_final_speedup": serial / interval,
                  "native_call_overlap_s": overlap, "lanes": metrics, "resource_samples": len(samples),
                  "mean_system_cpu_pct": sum(r[1] for r in samples)/len(samples) if samples else None,
                  "max_system_cpu_pct": max((r[1] for r in samples), default=None),
                  "min_available_gib": min((r[2] for r in samples), default=None),
                  "repeatable_overlap": not any(codes) and overlap > 0 and all(
                      r["internal_check_passed"] and r["identical_history"] and r["same_final_cells"]
                      and r["max_complex_delta"] <= 1e-5 for r in metrics)}
        write_json(out / "comparison.json", report)
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", action="append", nargs=3, metavar=("RUN_ID", "PID", "CREATION_TIME"), required=True)
    args = parser.parse_args()
    report = benchmark(Path(__file__).resolve().parents[1],
                       [(run_id, int(pid), created) for run_id, pid, created in args.lane])
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["repeatable_overlap"] else 1)
