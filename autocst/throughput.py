"""Offline cost report for a completed local lanes batch, including retained preparation failures."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re


def _time(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("Timestamps require a time zone")
    return t.timestamp()


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def occupancy(intervals):
    """Histogram in seconds. Endpoints are half-open and gaps between calls count as zero active."""
    events = {}
    for start, end in intervals:
        if not (math.isfinite(start) and math.isfinite(end) and end > start):
            raise ValueError("Invalid duration")
        events[start] = events.get(start, 0)+1
        events[end] = events.get(end, 0)-1
    active = 0
    previous = None
    histogram = {}
    for t, change in sorted(events.items()):
        if previous is not None:
            histogram[active] = histogram.get(active, 0.)+(t-previous)
        active += change
        previous = t
    return {"maximum": max(histogram, default=0),
            "parallel_s": round(sum(v for n, v in histogram.items() if n >= 2), 3),
            "active_s": round(sum(v for n, v in histogram.items() if n >= 1), 3),
            "seconds_by_active": {str(k): round(v, 3) for k, v in sorted(histogram.items())}}


def logged_span(text):
    """The logged interval includes setup and postprocessing. Neither endpoint measures CPU time."""
    matches = re.findall(r"Solver started at:\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})", text)
    ends = re.findall(r"(?m)^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\s+Postprocessing finished\.", text)
    if len(matches) != 1 or len(ends) != 1:
        return None
    start = _time(matches[0])
    end = _time(ends[0]+matches[0][-5:])
    return (start, end) if end > start else None


def summarize(output):
    root = Path(output).resolve(strict=True)
    intent, submitted, outcome = [_read(root/f"{name}.json") for name in ("intent", "submitted", "outcome")]
    labels = intent["labels"]
    if (not 1 <= len(labels) <= 6 or len(labels) != len(set(labels)) or set(submitted["runs"]) != set(labels)
            or [row["label"] for row in outcome["cases"]] != labels
            or len(set(submitted["runs"].values())) != len(labels) or len(intent["history_sha256"]) != len(labels)):
        raise ValueError("Inconsistent group labels or run identifiers")
    start, end = _time(intent["utc"]), _time(outcome["utc"])
    wall = float(outcome["elapsed_s"])
    if not math.isfinite(wall) or wall <= 0 or end <= start:
        raise ValueError("Invalid batch interval")
    calls, logged, rows = [], [], []
    for row, label, digest in zip(outcome["cases"], labels, intent["history_sha256"], strict=True):
        uid = submitted["runs"][label]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", label) or not re.fullmatch(r"[a-f0-9]{32}", uid):
            raise ValueError("Invalid batch paths")
        case = root/label
        bind = _read(case/"binding.json")
        archive = case/".autocst"/"research_runs"/uid
        if (row != _read(case/"end.json") or bind["run"] != uid or row["run"] != uid
                or bind["history_sha256"] != digest or not start <= _time(row["utc"]) <= end):
            raise ValueError("Inconsistent per-case completion or binding")
        native, span = None, None
        if row["state"] == "completed":
            a, b = [_read(archive/f"start_{part}.json") for part in ("intent", "returned")]
            if (a.get("operation") != "solve_wait" or not a.get("binding_id") or a["binding_id"] != b.get("binding_id")
                    or b.get("started") is not True or b.get("completed_native_wait") is not True):
                raise ValueError("Missing native-wait identity")
            native = (_time(a["utc"]), _time(b["utc"]))
            if not start <= native[0] < native[1] <= end:
                raise ValueError("Unexpected native call times")
            calls.append(native)
            log = archive/"solver.log"
            if _digest(log) != _read(archive/"solver_evidence.json")["sha256"]:
                raise ValueError("Solver log changed")
            span = logged_span(log.read_text(encoding="utf-8", errors="replace"))
            if span is not None:
                if not (native[0]-1 <= span[0] < span[1] <= native[1]+1):
                    raise ValueError("Logged activity outside the native call")
                logged.append(span)
        rows.append({"label": label, "run": uid, "state": row["state"], "phase": row["phase"],
                     "native_s": round(native[1]-native[0], 3) if native else None,
                     "log_span_s": round(span[1]-span[0], 3) if span else None})
    if outcome["all_completed"] != (len(calls) == len(rows)):
        raise ValueError("Unexpected completion flag")
    samples = []
    with (root/"resources.csv").open(encoding="ascii", newline="") as f:
        for r in csv.DictReader(f):
            t = _time(r["utc"])
            cpu, memory = float(r["cpu_pct"]), float(r["available_gib"])
            if (not start <= t <= end+2 or (samples and t <= samples[-1][0])
                    or not 0 <= cpu <= 100 or not 0 <= memory < math.inf):
                raise ValueError("Invalid machine-load sample")
            samples.append((t, cpu, memory))
    peaks = {"samples": len(samples)}
    if samples:
        peaks.update(cpu_sample_peak_pct=max(r[1] for r in samples),
                     cpu_sample_mean_pct=round(sum(r[1] for r in samples)/len(samples), 3),
                     min_available_gib=min(r[2] for r in samples))
    return {"total": len(rows), "completed": len(calls), "elapsed_s": wall,
            "completed_per_hour": round(3600*len(calls)/wall, 3), "cpus_per_job": intent["cpus"],
            "native_wait": occupancy(calls), "log_span": occupancy(logged) if len(logged) == len(calls) else None,
            "logged_cases": len(logged), "machine": peaks, "cases": rows,
            "files": {f: _digest(root/f) for f in ("intent.json", "submitted.json", "outcome.json", "resources.csv")}}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    print(json.dumps(summarize(p.parse_args().directory), allow_nan=False, indent=2))
