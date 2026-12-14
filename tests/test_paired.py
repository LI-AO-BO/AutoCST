"""No CST required. Exercise both private stores and the durable pair key."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autocst.paired import check_capacity, execute_pair, prep_request, status, validate_pair
from autocst.research_service import ResearchService


class PairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "autocst").mkdir()
        (self.root / "autocst" / "worker.py").write_text("# frozen source\n")
        self.spec = {"objective": {"kind": "pair_check"}, "model": {"kind": "metasurface"},
                     "budgets": {"max_runs": 1, "max_run_solver_seconds": 120, "max_total_solver_seconds": 120}}
        self.job = {"kind": "metasurface"}
        self.requests = [prep_request(self.spec, self.job, pid, str(pid * 100), {"reason": "independent check"})
                         for pid in (1, 2)]

    def test_input_boundary_before_staging(self):
        for args in [[], self.requests[:1], self.requests * 2, self.requests[:1] * 2]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                validate_pair(args)
        for pid, created, reason, extra in (
                (0, "100", "run", {}), (1, "a", "run", {}), (1, "100", " ", {}),
                (1, "100", "run", {"history_text": "MsgBox"}),
                (1, "100", "run", {"solve": False}), (1, "100", "run", {"kind": "history"}),
                (1, "100", "run", {"cst_creation_time": "999", "cst_pid": 1}),
                (1, "100", "run", {"timeout_seconds": 601})):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                prep_request(self.spec, {**self.job, **extra}, pid, created, {"reason": reason})
        bad = copy.deepcopy(self.requests)
        bad[1]["job"]["timeout_seconds"] = 121
        with self.assertRaisesRegex(ValueError, "budget"):
            execute_pair(self.root, bad, "early")
        self.assertFalse((self.root / ".autocst").exists())

    def test_capacity_does_not_depend_on_instantaneous_cpu_load(self):
        for cpus, free in ((None, 15), (4, 9), (8, 7), (8, 8)):
            fake = SimpleNamespace(cpu_count=lambda: cpus,
                                   virtual_memory=lambda: SimpleNamespace(available=free * 2**30))
            with patch.dict(sys.modules, {"psutil": fake}):
                if cpus == free:
                    self.assertEqual(check_capacity()["available_gib"], 8)
                else:
                    with self.assertRaises(RuntimeError):
                        check_capacity()

    def test_serial_fallback_is_explicit_and_does_not_relax_dual_gate(self):
        for cpus, free, workers in ((8, 5, 1), (4, 12, 1), (8, 8, 2), (16, 4, 0), (3, 10, 0)):
            fake = SimpleNamespace(cpu_count=lambda: cpus,
                                   virtual_memory=lambda: SimpleNamespace(available=free * 2**30))
            with self.subTest(cpus=cpus, free=free), patch.dict(sys.modules, {"psutil": fake}):
                if workers < 2:
                    with self.assertRaises(RuntimeError):
                        check_capacity()
                if workers:
                    self.assertEqual(check_capacity(True)["lane_workers"], workers)
                else:
                    with self.assertRaisesRegex(RuntimeError, "Serial"):
                        check_capacity(True)

    @patch("autocst.paired.check_capacity", return_value={"lane_workers": 1})
    @patch.object(ResearchService, "inspect_session")
    @patch("autocst.research_service.get_process_identity",
           side_effect=lambda pid: {"pid": pid, "alive": True, "creation_time": str(pid * 100)})
    def test_serial_runs_in_order_and_replay_never_launches(self, identity, probe, capacity):
        seen = []
        def run(api, rid):
            seen.append(api.root.name)
            api.store.update_run(rid, "completed", "completed")
        with patch.object(ResearchService, "run_one", run), patch("autocst.paired.ThreadPoolExecutor") as pool:
            first = execute_pair(self.root, self.requests, "serial", allow_serial=True)
            self.assertEqual(execute_pair(self.root, self.requests, "serial"), first)
        pool.assert_not_called()
        self.assertEqual(seen, ["a", "b"])
        self.assertEqual(first["lane_workers"], 1)
        self.assertEqual(capacity.call_count, 3)

    @patch("autocst.paired.check_capacity", return_value={})
    @patch.object(ResearchService, "inspect_session", side_effect=[{}, RuntimeError("unavailable")])
    def test_second_probe_fails_before_submission(self, probe, capacity):
        with patch.object(ResearchService, "submit_job") as submit, self.assertRaisesRegex(RuntimeError, "unavailable"):
            execute_pair(self.root, self.requests, "probe")
        submit.assert_not_called()
        self.assertEqual(probe.call_count, 2)
        self.assertFalse((self.root / ".autocst" / "paired").exists())

    @patch("autocst.paired.check_capacity", return_value={})
    @patch.object(ResearchService, "inspect_session")
    @patch("autocst.research_service.get_process_identity",
           side_effect=lambda pid: {"pid": pid, "alive": True, "creation_time": str(pid * 100)})
    def test_independent_workers_receipts_and_non_restarting_replay(self, identity, probe, capacity):
        barrier = threading.Barrier(2, timeout=10)

        def worker(api, rid):
            barrier.wait()
            path = Path(api.store.run(rid)["run_directory"]) / "numerical_check.json"
            path.write_text(json.dumps({"passed": api.root.name == "a"}))
            api.store.update_run(rid, "completed", "analysis_completed", {"solver_elapsed_seconds": 2})

        with patch.object(ResearchService, "run_one", worker):
            report = execute_pair(self.root, self.requests, "paired")
        trial = Path(report["directory"])
        self.assertEqual([r["numerical_check"] for r in report["lanes"]], [True, False])
        self.assertEqual(len({r["run_id"] for r in report["lanes"]}), 2)
        self.assertTrue((trial / "outcome.json").is_file())
        self.assertEqual(ResearchService(self.root).store.runs(), [])
        for lane in ("a", "b"):
            self.assertEqual(len(ResearchService(trial / lane).store.runs()), 1)
            self.assertTrue((trial / lane / "autocst" / "worker.py").is_file())
        with patch.object(ResearchService, "run_one") as submit:
            self.assertEqual(execute_pair(self.root, self.requests, "paired"), report)
            self.requests[1]["job"]["parameters"] = {"patch_mm": 8}
            with self.assertRaisesRegex(ValueError, "already used"):
                execute_pair(self.root, self.requests, "paired")
            submit.assert_not_called()
        self.assertEqual(probe.call_count, 2)
        capacity.assert_called_once()

    def test_missing_or_partial_pair_is_not_recreated(self):
        for receipt in (None, {"runs": []}, {"runs": ["same", "same"]}, {"runs": ["one", "two"]}):
            if receipt is not None:
                (self.root / "pair.json").write_text(json.dumps(receipt))
            with self.subTest(receipt=receipt), self.assertRaises(RuntimeError):
                status(self.root)
        self.assertFalse((self.root / "a").exists())
