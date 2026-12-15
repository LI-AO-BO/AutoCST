"""Foreground scheduling of trusted, reviewed Python jobs on separate local CST instances.

This module is intentionally not exposed as an MCP tool. A digest binds an exact script,
but does not make a script supplied by another party safe. Use trusted local code only.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import threading
import time

from .paired import snapshot
from .research_models import normalize_research_job, render_history
from .research_service import ResearchService
from .research_store import normalize_spec
from .service import submission_lock, utc_now


def _save(path, data):
    with path.open("x", encoding="utf8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, allow_nan=False, indent=2)


def _digest(script):
    return hashlib.sha256(script.encode("utf8")).hexdigest()


def _check_request(r, cpus):
    label = r["label"]
    if not isinstance(label, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", label) or (
            label in {"con","prn","aux","nul"} or re.fullmatch(r"(?:com|lpt)\d", label)):
        raise ValueError("Invalid lane label")
    j = r["job"]
    allowed = {"parameters", "lumped_elements", "kind", "cst_pid", "cst_creation_time", "history_text",
               "timeout_seconds", "solve", "preview_seconds", "result_queries"}
    if set(j)-allowed or j.get("kind")!="history" or not j.get("solve", True) or not j.get("result_queries"):
        raise ValueError("Use a frozen local history solve with explicit result paths")
    job = normalize_research_job(j)
    created = job.get("cst_creation_time")
    if not job["cst_pid"] or not isinstance(created,str) or not re.fullmatch("[1-9][0-9]*",created):
        raise ValueError("Pin each CST process including its creation time")
    if not isinstance(r.get("reason"),str) or not r["reason"].strip():
        raise ValueError("Record the reason for the run")
    spec = normalize_spec(r["spec"])
    if not isinstance(spec["objective"], dict):
        raise ValueError("The group objective must be an object")
    ResearchService.validate_contract({"spec":spec}, job)
    if job["timeout_seconds"]>600 or spec["budgets"]["max_runs"]!=1:
        raise ValueError("One run per lane, maximum 600 solver seconds")
    script = render_history(job)
    if _digest(script)!=r["history_sha256"]:
        raise ValueError("The exact reviewed history changed")
    # These checks detect accidental configuration drift in locally generated histories.
    # They are not a sandbox for arbitrary VBA.
    if (re.findall(r'(?im)^\s*\.MaxCPUs\s+"(\d+)"\s*$',script)!=[str(cpus)]
            or '.UseDistributedComputing "False"' not in script
            or 'ChangeSolverType "HF Frequency Domain"' not in script):
        raise ValueError("Each local frequency-domain history must specify the selected CPU count")
    return job["cst_pid"]


def capacity(count, cpus, per_job_gib, reserve_gib, free_gib, logical_cpus, disk_gib):
    """A preflight estimate based on measured jobs. The OS cannot guarantee future headroom."""
    if not all(type(i) is int and i>0 for i in (count,cpus,logical_cpus)) or count>6 or count*cpus>logical_cpus:
        raise ValueError("Use 1 to 6 jobs within the CPU budget")
    if not all(type(x) in (float,int) and math.isfinite(x) and x>0
               for x in (per_job_gib,reserve_gib,free_gib,disk_gib)):
        raise ValueError("Use finite memory and disk estimates in GiB")
    if reserve_gib<2 or per_job_gib<.5:
        raise ValueError("Reserve at least 2 GiB and allow at least 0.5 GiB per job")
    if free_gib<reserve_gib+count*per_job_gib or disk_gib<max(5,2*count):
        raise RuntimeError("Insufficient headroom. Split this group before starting it.")
    return {"logical_cpus":logical_cpus,"cpus_per_job":cpus,"estimated_gib_each":per_job_gib,
            "reserve_gib":reserve_gib,"available_gib":free_gib,"free_disk_gib":disk_gib}


def _watch(event, output, psutil):
    with (output/"resources.csv").open("x",encoding="ascii",newline="") as f:
        w=csv.writer(f)
        w.writerow(["utc","cpu_pct","available_gib","free_gib"])
        psutil.cpu_percent()
        while not event.wait(2):
            w.writerow([utc_now(),psutil.cpu_percent(),round(psutil.virtual_memory().available/2**30,3),
                        round(shutil.disk_usage(output).free/2**30,3)])
            f.flush()


def dispatch(root, output, requests, *, cpus, per_job_gib, reserve_gib=3., note=None):
    """Execute a single group. A used output path is never reopened, overwritten or retried."""
    import psutil
    root = Path(root).resolve(strict=True)
    output = Path(output).absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError("A launch or attempt already exists. Inspect its receipts.")
    if not output.parent.is_dir():
        raise FileNotFoundError(output.parent)
    requests = json.loads(json.dumps(requests,allow_nan=False))
    n = len(requests)

    def inspect_capacity():
        return capacity(n,cpus,per_job_gib,reserve_gib,psutil.virtual_memory().available/2**30,
                        psutil.cpu_count(),shutil.disk_usage(output.parent).free/2**30)

    budget = inspect_capacity()
    labels = [r["label"] for r in requests]
    pids = [_check_request(r,cpus) for r in requests]
    if len(set(labels))!=n or len(set(pids))!=n:
        raise ValueError("Supply unique labels and dedicated instances")
    manifest = {"utc":utc_now(),"labels":labels,"cpus":cpus,"model_only":False,
                "inputs":[r["spec"]["objective"].get("input",{}) for r in requests],
                "history_sha256":[r["history_sha256"] for r in requests],"budget":budget,"note":note}
    json.dumps(manifest,allow_nan=False)
    output.mkdir()
    _save(output/"intent.json",manifest)
    start = time.monotonic()
    stop = threading.Event()
    watch = threading.Thread(target=_watch,args=(stop,output,psutil),daemon=True)
    watch.start()

    def prepare(r):
        d = output/r["label"]
        snapshot(root,d)
        api = ResearchService(d)
        j = r["job"]
        session = api.inspect_session(j["cst_pid"],j["cst_creation_time"])
        if not session["empty_session"]:
            raise RuntimeError("A selected session is in use. No new run was submitted.")
        exp = api.create_experiment(r["spec"])
        prepared = api.prepare_job(exp["experiment_id"],j,{"reason":r["reason"]})
        if prepared["history_sha256"]!=r["history_sha256"]:
            raise RuntimeError("Reviewed history differs after preparation")
        return api,prepared,session

    def execute(pair):
        api,uid,label = pair
        t = time.monotonic()
        end = api.run_one(uid)
        summary = {"label":label,"run":uid,"state":end["state"],"phase":end["phase"],"utc":utc_now(),
                   "elapsed_s":round(time.monotonic()-t,3),"solver_s":end["details"].get("solver_elapsed_seconds")}
        _save(output/label/"end.json",summary)
        return summary

    try:
        with ExitStack() as stack:
            locks = root/".autocst"/"lane_locks"
            locks.mkdir(exist_ok=True,parents=True)
            for pid in sorted(pids):
                stack.enter_context(submission_lock(locks/f"{pid}.lock"))
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=n))
            staged = list(pool.map(prepare,requests))
            if any(x[1]["code_hashes"]!=staged[0][1]["code_hashes"] for x in staged):
                raise RuntimeError("Workers differ. Inspect the staged copies.")
            inspect_capacity()
            jobs = []
            for r,(api,prepared,session) in zip(requests,staged):
                uid = api.submit_job(prepared["prepared_id"],"once")["run_id"]
                label = r["label"]
                jobs.append((api,uid,label))
                _save(output/label/"binding.json",{"label":label,"session":session,"run":uid,
                      "input":r["spec"]["objective"].get("input",{}),"history_sha256":r["history_sha256"],"utc":utc_now()})
            _save(output/"submitted.json",{"utc":utc_now(),"runs":{label:uid for _,uid,label in jobs}})
            rows = list(pool.map(execute,jobs))
    except Exception as exc:
        _save(output/"interrupted.json", {"utc":utc_now(), "operation":"dispatch", "error":type(exc).__name__,
                                          "inspect_submitted_and_lane_receipts":True})
        raise
    finally:
        stop.set()
        watch.join()
    report = {"utc":utc_now(),"elapsed_s":round(time.monotonic()-start,3),"cases":rows,
              "all_completed":all(x["state"]=="completed" for x in rows)}
    _save(output/"outcome.json",report)
    return report
