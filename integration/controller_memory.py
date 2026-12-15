"""Measure the Python controller in two fresh child processes without starting CST."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

KEY = "OPENBLAS_NUM_THREADS"


def probe():
    import psutil
    p = psutil.Process()

    def sample():
        mem = p.memory_info()
        return {"threads": p.num_threads(), "rss_bytes": mem.rss,
                "private_bytes": getattr(mem, "private", None)}

    before = sample()
    import numpy as np
    imported = sample()
    v = np.arange(64, dtype=float)
    solved = np.linalg.solve(np.eye(v.size), v)
    after = sample()
    if not np.array_equal(solved, v):
        raise RuntimeError("Unexpected solution for the identity system")
    return {"numpy": np.__version__, "before": before, "imported": imported, "after": after}


def compare():
    """Pass the thread hint to one child only. Never write to the caller's environment."""
    results = {}
    for mode in ("inherited", "single"):
        env = os.environ.copy()
        if mode == "single":
            env[KEY] = "1"
        raw = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--probe"],
                             env=env, capture_output=True, check=True, timeout=90)
        # Avoid echoing environment strings or paths from the worker.
        results[mode] = json.loads(raw.stdout)
    values = [r["after"]["private_bytes"] for r in results.values()]
    diff = None if None in values else (values[0]-values[1])/2**20
    return {"inherited_hint_present": KEY in os.environ, **results, "private_delta_mib": diff}


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--probe"]):
        raise SystemExit("Run without arguments to compare the two controllers")
    print(json.dumps(probe() if sys.argv[1:] else compare(), indent=2, allow_nan=False))
