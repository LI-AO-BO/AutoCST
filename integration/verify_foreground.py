"""Real, opt-in square-patch acceptance via stdio MCP and a single foreground runner.

Run as a module from the repository root. No runner task or CST launch is performed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import subprocess
import sys

from .verify_research_simulation import Receipts, call, connection


async def verify(pid: int, creation_time: str):
    root = Path(__file__).resolve().parents[1]
    receipts = Receipts(root)
    print(f"Local verification: {receipts.directory.name}", flush=True)
    spec = json.loads((root / "examples/metasurface-experiment.json").read_text(encoding="utf-8"))
    spec["budgets"].update(max_runs=1, max_total_solver_seconds=600, max_run_solver_seconds=600)
    spec["authorization"] = {"role": "Single fixed benchmark. No optimization."}
    parameters = dict(spec["model"]["fixed_parameters"], patch_mm=10.0, mesh_steps_per_wavelength=10)
    job = {"kind": "metasurface", "parameters": parameters, "cst_pid": pid,
           "cst_creation_time": creation_time, "timeout_seconds": 600, "solve": True}
    async with connection(root, receipts, "before") as client:
        session = await call(client, "cst_inspect_session", {"cst_pid": pid, "creation_time": creation_time})
        if not session["empty_session"] or (await call(client, "cst_runner_status", {})).get("alive"):
            raise RuntimeError("Use an empty dedicated CST with no resident runner")
        job["preview_seconds"] = 10
        receipts.save("session.json", session)
        experiment = await call(client, "cst_create_experiment", {"spec": spec})
        prepared = await call(client, "cst_prepare_simulation", {
            "experiment_id": experiment["experiment_id"], "job": job,
            "decision": {"reason": "Test the fixed square template and reconnect to the saved complex result."}})
        receipts.save("prepared.json", prepared)
        request = {"prepared_id": prepared["prepared_id"], "idempotency_key": "foreground-square-1"}
        run = await call(client, "cst_submit_prepared", request)
        replay = await call(client, "cst_submit_prepared", request)
        run_id = run["run_id"]
        if replay["run_id"] != run_id:
            raise RuntimeError("Submission replay changed the run ID")
        receipts.save("submitted.json", {"run_id": run_id, "same_receipt": True})
        print(f"AutoCST run {run_id}", flush=True)
        # The runner is a sibling of the server. Closing the client does not own its lifetime.
        with (receipts.directory / "run.json").open("xb") as out:
            worker = subprocess.Popen([sys.executable, "-m", "autocst", "--root", str(root),
                                       "research", "run-one", run_id], cwd=root, stdout=out)
    receipts.event({"event": "client_closed", "runner_still_active": worker.poll() is None})
    if await asyncio.to_thread(worker.wait) != 0:
        raise RuntimeError("Runner failed. Inspect the recorded run ID before considering further action.")
    async with connection(root, receipts, "after") as client:
        result = await call(client, "cst_research_run_results", {"run_id": run_id})
        receipts.save("result.json", result)
        if result["status"]["state"] != "completed" or not result["result"]["solver_success"]:
            raise RuntimeError(f"Check the original run {run_id}: {result['status']['state']}")
        path = r"1D Results\S-Parameters\SZmax(1),Zmax(1)"
        tree = await call(client, "cst_result_tree", {"run_id": run_id, "contains": "S-Parameters"})
        if path not in {row["treepath"] for row in tree["items"]}:
            raise RuntimeError("Expected fundamental co-polar path is absent")
        curve = await call(client, "cst_read_curve", {"run_id": run_id, "treepath": path})
        receipts.save("curve.json", curve)
        if not curve["matches_original_export"] or curve["sample_count"] != parameters["frequency_samples"]:
            raise RuntimeError("Saved result does not match the original export")
        return {"run_id": run_id, "samples": curve["sample_count"], "curve_verified": True,
                "numerical_check": result["result"]["numerical_validity"]["passed"],
                "target_status": result["analysis"]["target_status"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pid", required=True, type=int)
    parser.add_argument("--creation-time", required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(verify(args.pid, args.creation_time)), indent=2))
