"""Two explicit, independent template solves on two CST sessions and isolated stores."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import time

from .research_models import normalize_research_job
from .research_service import ResearchService
from .research_store import normalize_spec
from .service import submission_lock, utc_now, write_json


def prep_request(spec: dict, job: dict, pid: int, creation_time: str, decision: dict) -> dict:
    """Limit the pair to reviewed, four-CPU frequency-domain template jobs."""
    allowed = {"parameters", "lumped_elements", "kind", "cst_pid", "cst_creation_time",
               "timeout_seconds", "solve", "preview_seconds", "result_queries"}
    if job.get("kind") != "metasurface" or not job.get("solve", True) or set(job) - allowed:
        raise ValueError("Pair mode accepts structured metasurface solves only")
    if type(pid) is not int or pid <= 0:
        raise ValueError("Supply a positive CST PID")
    if not isinstance(creation_time, str) or not creation_time.isascii() or not creation_time.isdigit():
        raise ValueError("A pinned session creation time string is required")
    if job.get("cst_creation_time") and (job["cst_creation_time"] != creation_time or job.get("cst_pid") != pid):
        raise ValueError("Job identity conflicts with selected session")
    if (not isinstance(decision, dict) or not isinstance(decision.get("reason"), str)
            or not decision["reason"].strip()):
        raise ValueError("Record a reason for running the two jobs")
    spec = normalize_spec(spec)
    request = dict(job, cst_pid=pid, cst_creation_time=creation_time)
    request.setdefault("timeout_seconds", spec["budgets"]["max_run_solver_seconds"])
    normalized = normalize_research_job(request)
    if normalized["timeout_seconds"] > 600:
        raise ValueError("Pair mode supports short jobs up to 600 seconds each")
    ResearchService.validate_contract({"spec": spec}, normalized)
    return {"spec": spec, "job": request, "decision": decision}


def snapshot(root: Path, directory: Path):
    """Pin the worker implementation alongside the two independent run directories."""
    folder = directory / "autocst"
    folder.mkdir(parents=True, exist_ok=False)
    for file in (root / "autocst").glob("*.py"):
        shutil.copyfile(file, folder / file.name)


def check_capacity(allow_serial=False):
    try:
        import psutil
    except ImportError as exc:
        raise RuntimeError("Install psutil in the active environment before using pair mode") from exc
    logical, available = psutil.cpu_count(), psutil.virtual_memory().available / 2**30
    if logical and logical >= 8 and available >= 8:
        workers = 2
    elif allow_serial and logical and logical >= 4 and available >= 5:
        workers = 1
    elif allow_serial:
        raise RuntimeError("Serial fallback requires 4 logical CPUs and 5 GiB free before launch")
    else:
        raise RuntimeError("Pair mode requires 8 logical CPUs and 8 GiB free before launch")
    return {"logical_cpus": logical, "available_gib": available, "lane_workers": workers}


def validate_pair(requests):
    if len(requests) != 2:
        raise ValueError("Provide exactly two lanes")
    clean = [prep_request(row["spec"], row["job"], row["job"]["cst_pid"],
                          row["job"]["cst_creation_time"], row["decision"]) for row in requests]
    if clean[0]["job"]["cst_pid"] == clean[1]["job"]["cst_pid"]:
        raise ValueError("The two CST PIDs must differ")
    return clean


def status(trial: Path) -> dict:
    receipt = trial / "pair.json"
    if not receipt.is_file():
        raise RuntimeError(f"Interrupted staging in {trial.name}. Inspect lane stores before resubmission.")
    manifest = json.loads(receipt.read_text(encoding="utf-8"))
    runs = manifest.get("runs")
    if (not isinstance(runs, list) or len(runs) != 2 or not all(isinstance(x, str) for x in runs)
            or runs[0] == runs[1]):
        raise RuntimeError("Invalid pair receipt. Inspect both lane stores.")
    rows = []
    for name, run_id in zip(("a", "b"), runs):
        if not (trial / name / ".autocst" / "research.sqlite3").is_file():
            raise RuntimeError(f"Missing lane {name} database. Inspect the existing pair.")
        run = ResearchService(trial / name).store.run(run_id)
        directory = Path(run["run_directory"])
        if directory.resolve() != (trial / name / ".autocst" / "research_runs" / run_id).resolve():
            raise RuntimeError(f"Lane {name} references another workspace")
        check = directory / "numerical_check.json"
        rows.append({"lane": name, "run_id": run_id, "state": run["state"], "phase": run["phase"],
                     "solver_seconds": run["details"].get("solver_elapsed_seconds"),
                     "numerical_check": json.loads(check.read_text(encoding="utf-8")).get("passed")
                                        if check.exists() else None})
    return {"pair_id": trial.name, "lanes": rows, "directory": str(trial),
            "lane_workers": manifest.get("lane_workers", 2)}


def execute_pair(root: Path, requests: list[dict], key: str, *, allow_serial=False) -> dict:
    """Submit just two new experiments. A repeated key only reads the existing records."""
    requests = validate_pair(requests)
    if not isinstance(key, str) or not key.strip() or len(key) > 128:
        raise ValueError("Supply an explicit nonempty pair key up to 128 characters")
    service = ResearchService(root)
    trial = service.state / "paired" / hashlib.sha256(key.encode()).hexdigest()[:16]
    signature = hashlib.sha256(json.dumps(requests, sort_keys=True, allow_nan=False).encode()).hexdigest()

    def replay():
        saved = trial / "intent.json"
        if not saved.exists() or json.loads(saved.read_text(encoding="utf-8"))["request_sha256"] != signature:
            raise ValueError("Pair key already used for different inputs or interrupted staging")
        return status(trial)

    if trial.exists():
        return replay()
    with submission_lock(service.state / "runner.lock"):
        if trial.exists():
            return replay()
        if service.store.active_runs() or any(r["state"] == "queued" for r in service.store.runs()):
            raise RuntimeError("Primary queue is busy")
        capacity = check_capacity(allow_serial)
        workers = capacity.get("lane_workers", 2)
        for request in requests:
            job = request["job"]
            service.inspect_session(job["cst_pid"], job["cst_creation_time"])
        trial.mkdir(parents=True, exist_ok=False)
        write_json(trial / "intent.json", {"created": utc_now(), "request_sha256": signature, **capacity})
        prepared = []
        for name, request in zip(("a", "b"), requests):
            folder = trial / name
            snapshot(service.root, folder)
            api = ResearchService(folder)
            exp = api.create_experiment(request["spec"])
            job = api.prepare_job(exp["experiment_id"], request["job"], request["decision"])
            prepared.append((api, job))
        if prepared[0][1]["code_hashes"] != prepared[1][1]["code_hashes"]:
            raise RuntimeError("Lane implementations differ. Neither lane was submitted.")
        records = [api.submit_job(item["prepared_id"], "paired-single") for api, item in prepared]
        write_json(trial / "pair.json", {"created": utc_now(), "runs": [r["run_id"] for r in records],
                   "lane_workers": workers,
                   "labels": [r["spec"].get("name", lane) for r, lane in zip(records, ("a", "b"))]})
        start = time.monotonic()
        # Each runner owns a different PID, lock, SQLite store and native event namespace.
        if workers == 1:
            for (api, _), record in zip(prepared, records):
                # Recheck between jobs, since another program can consume available memory.
                check_capacity(allow_serial=True)
                api.run_one(record["run_id"])
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                tasks = [pool.submit(api.run_one, record["run_id"]) for (api, _), record in zip(prepared, records)]
                for task in tasks:
                    task.result()
        report = status(trial)
        write_json(trial / "outcome.json", {**report, "worker_wall_seconds": time.monotonic() - start})
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", action="append", nargs=4, required=True, metavar=("SPEC", "JOB", "PID", "CREATED"))
    parser.add_argument("--reason", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--allow-serial", action="store_true",
                        help="Allow sequential solves if there is only capacity for one worker")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    requests = []
    for spec, job, pid, created in args.lane:
        requests.append(prep_request(json.loads(Path(spec).read_text(encoding="utf-8-sig")),
                                     json.loads(Path(job).read_text(encoding="utf-8-sig")), int(pid), created,
                                     {"reason": args.reason}))
    if not args.execute:
        print(json.dumps(validate_pair(requests), allow_nan=False, indent=2))
        return 0
    report = execute_pair(Path(__file__).resolve().parents[1], requests, args.key, allow_serial=args.allow_serial)
    print(json.dumps(report, allow_nan=False, indent=2))
    return 0 if all(row["state"] == "completed" and row["numerical_check"] for row in report["lanes"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
