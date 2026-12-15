"""Foreground solver guard tests with synthetic native API objects."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from autocst.guarded_run import _abort_bound, reason, solve_new


OK = dict(available_gib=10., disk_gib=20., commit_gib=8., cpu_pct=50.)
LIMITS = dict(timeout_s=99, ram_gib=3., disk_gib=4., commit_gib=2.)


class TestGuard(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.out = Path(d.name)
        path = self.out/"project.cst"
        path.write_bytes(b"new project")
        self.binding = dict(project_path=str(path), cst_pid=1234, cst_creation_time="5678")
        self.de = MagicMock()
        self.de.pid.return_value = 1234
        self.p = self.de.active_project.return_value
        self.p.filename.return_value = str(path)
        self.m = self.p.model3d
        self.m.is_solver_running.return_value = False
        self.m.get_tree_items.return_value = ["Components"]
        self.m.get_solver_run_info.return_value = {"state":"SUCCESS"}
        for key, value in [("matches_process",True), ("resources",OK), ("time.sleep",None)]:
            rep = patch("autocst.guarded_run."+key, return_value=value)
            setattr(self, key, rep.start())
            self.addCleanup(rep.stop)

    def solve(self):
        return solve_new(self.de, self.p, self.binding, **LIMITS)

    def test_completion_requires_a_new_tree(self):
        self.m.is_solver_running.side_effect = [False, False, False, True, False]
        self.m.get_tree_items.side_effect = [[], [], ["1D Results\\S-Parameters\\S1,1"]]
        result = self.solve()
        self.assertTrue(result["seen_running"])
        self.m.start_solver.assert_called_once()
        self.m.abort_solver.assert_not_called()
        self.p.close.assert_not_called()
        self.assertTrue((self.out/"solver_return.json").is_file())
        self.m.is_solver_running.side_effect = self.m.get_tree_items.side_effect = None
        with self.assertRaises(FileExistsError):
            self.solve()
        self.m.start_solver.assert_called_once()

    def test_blocking_with_fresh_curves(self):
        fit = [r"1D Results\Materials\Impedance\Fit"]
        self.m.get_tree_items.side_effect = [fit, fit+[r"1D Results\S-Parameters\S1,1"]]
        result = solve_new(self.de, self.p, self.binding, method="run_solver", **LIMITS)
        self.assertTrue(result["completed_native_wait"])
        self.assertIsNone(result["seen_running"])
        self.m.run_solver.assert_called_once_with(timeout=None)
        self.m.start_solver.assert_not_called()
        self.assertEqual(len((self.out/"resources.csv").read_text().splitlines()), 3)
        self.assertEqual(json.loads((self.out/"start_intent.json").read_text())["native_call"], "run_solver")
        self.m.get_tree_items.side_effect = None
        with self.assertRaises(FileExistsError):
            self.solve()
        self.m.start_solver.assert_not_called()

    def test_blocking_rejects_incomplete_result(self):
        self.m.get_tree_items.side_effect = [[], [r"1D Results\Materials\Impedance\Fit"]]
        with self.assertRaisesRegex(RuntimeError, "No successful"):
            solve_new(self.de, self.p, self.binding, method="run_solver", **LIMITS)
        self.assertFalse((self.out/"solver_return.json").exists())

    def test_blocking_rechecks_final_headroom(self):
        self.resources.side_effect = [OK, {**OK, "commit_gib":1.}]
        with self.assertRaisesRegex(RuntimeError, "commit_gib"):
            solve_new(self.de, self.p, self.binding, method="run_solver", **LIMITS)
        self.m.abort_solver.assert_not_called()
        self.assertTrue(json.loads((self.out/"limit.json").read_text())["after_call"])

    def test_fixed_fd_start(self):
        with self.assertRaises(ValueError):
            solve_new(self.de, self.p, self.binding, method="other", **LIMITS)
        with self.assertRaisesRegex(RuntimeError, "frequency domain"):
            solve_new(self.de, self.p, self.binding, method="FDSolver.Start", **LIMITS)
        self.m.get_active_solver_name.return_value = "HF Frequency Domain"
        self.m.get_tree_items.side_effect = [[],[r"1D Results\S-Parameters\S1,1"]]
        solve_new(self.de, self.p, self.binding, method="FDSolver.Start", **LIMITS)
        macro = (self.out/"solve.vba").read_text()
        self.assertEqual(macro.count("FDSolver.Start"),1)
        self.p.schematic.execute_vba_code.assert_called_once_with(macro, timeout=None)
        self.m.run_solver.assert_not_called()
        self.m.start_solver.assert_not_called()

    @patch("autocst.research_backend._load_cst")
    def test_monitor_rebinds_only_its_own_project(self, load):
        api = MagicMock()
        load.return_value = None, api, None
        api.DesignEnvironment.connect.return_value = self.de
        self.de.get_open_project.return_value = self.p
        self.m.is_solver_running.side_effect = [True, False]
        answer = _abort_bound(self.binding,threading.Event())
        self.assertEqual(answer, {"requested":True, "still_running":False})
        api.DesignEnvironment.connect.assert_called_once_with(1234)
        self.de.get_open_project.assert_called_once_with(str(Path(self.binding["project_path"]).resolve()))
        self.m.abort_solver.assert_called_once_with(timeout=30)
        self.m.abort_solver.reset_mock()
        self.p.filename.return_value = str(self.out/"other.cst")
        with self.assertRaisesRegex(RuntimeError, "identify bound CST project"):
            _abort_bound(self.binding,threading.Event())
        self.m.abort_solver.assert_not_called()

    @patch("autocst.guarded_run._abort_bound")
    def test_real_watcher_aborts_during_blocking_wait(self, abort):
        ack = threading.Event()
        def release(binding, finished):
            self.assertFalse(finished.is_set())
            self.assertEqual(binding, self.binding)
            ack.set()
            return dict(requested=True,still_running=True)
        abort.side_effect = release
        self.resources.side_effect = [OK,{**OK,"commit_gib":1.9},OK]
        self.m.run_solver.side_effect = lambda timeout: self.assertTrue(ack.wait(5.))
        with self.assertRaisesRegex(RuntimeError,"commit_gib"):
            solve_new(self.de, self.p, self.binding, method="run_solver", **LIMITS)
        abort.assert_called_once()
        self.assertTrue(json.loads((self.out/"limit_return.json").read_text())["requested"])
        self.assertFalse((self.out/"solver_return.json").exists())
        self.m.start_solver.assert_not_called()

    @patch("autocst.research_backend._load_cst")
    def test_no_request_when_wait_ends_during_reconnect(self, load):
        api = MagicMock()
        load.return_value = None, api, None
        api.DesignEnvironment.connect.return_value = self.de
        self.de.get_open_project.return_value = self.p
        finished = threading.Event()
        def end_wait(timeout):
            finished.set()
            return True
        self.m.is_solver_running.side_effect = end_wait
        answer = _abort_bound(self.binding,finished)
        self.assertFalse(answer["requested"])
        self.m.abort_solver.assert_not_called()

    def test_stale_success(self):
        self.m.is_solver_running.side_effect = [False, False, True, False]
        with self.assertRaisesRegex(RuntimeError,"No successful"):
            self.solve()
        self.assertTrue((self.out/"solver_incomplete.json").is_file())
        self.assertFalse((self.out/"solver_return.json").exists())

    def test_mesh_material_fits_do_not_block_a_fresh_solve(self):
        fit = [r"1D Results\Materials", r"1D Results\Materials\Metal\Surface Impedance\Fit"]
        solved = r"1D Results\S-Parameters\S1,1"
        self.m.get_tree_items.side_effect = [fit, fit, fit+[solved]]
        self.m.is_solver_running.side_effect = [False, False, False, True, False]
        result = self.solve()
        self.assertEqual(result["first_new_path"], solved)
        self.assertEqual(result["new_path_count"], 1)
        self.assertEqual(json.loads((self.out/"start_intent.json").read_text())["material_paths"], fit)

    def test_material_or_top_folder_alone_cannot_complete(self):
        fit = [r"1D Results\Materials\Substrate\Dispersive\Fit"]
        self.m.get_tree_items.side_effect = [fit, fit+[r"1D Results\S-Parameters"]]
        self.m.is_solver_running.side_effect = [False, False, True, False]
        with self.assertRaisesRegex(RuntimeError,"No successful"):
            self.solve()
        self.assertFalse((self.out/"solver_return.json").exists())

    def test_strict_material_branch_and_prior_curves(self):
        for bad in (r"1D Results\MaterialsOld\Power", r"1D Results\S-Parameters\S1,1"):
            self.m.get_tree_items.return_value = [r"1D Results\Materials\Copper\Fit",bad]
            with self.assertRaisesRegex(RuntimeError,"new idle"):
                self.solve()
        self.m.start_solver.assert_not_called()

    def test_no_start_with_old_curves_or_low_memory(self):
        self.m.get_tree_items.return_value = ["1D Results\\Power"]
        with self.assertRaisesRegex(RuntimeError,"new idle"):
            self.solve()
        self.m.get_tree_items.return_value = []
        self.resources.return_value = {**OK, "available_gib":2.9}
        with self.assertRaisesRegex(RuntimeError,"Initial resource"):
            self.solve()
        self.m.start_solver.assert_not_called()

    def test_orderly_abort(self):
        self.m.is_solver_running.side_effect = [False, False, True, True, False]
        self.resources.side_effect = [OK, {**OK,"commit_gib":1.}]
        with self.assertRaisesRegex(RuntimeError,"commit_gib"):
            self.solve()
        self.m.abort_solver.assert_called_once()
        self.p.close.assert_not_called()
        self.assertTrue(json.loads((self.out/"limit_return.json").read_text())["requested"])

    def test_do_not_abort_if_identity_is_lost(self):
        self.m.is_solver_running.side_effect = [False, False, True]
        self.resources.side_effect = [OK, {**OK,"disk_gib":3.5}]
        self.matches_process.side_effect = [True, True, True, False]
        with self.assertRaisesRegex(RuntimeError,"identify"):
            self.solve()
        self.m.abort_solver.assert_not_called()

    def test_no_start_on_wrong_pid_or_active_path(self):
        self.de.pid.return_value = 2345
        with self.assertRaises(RuntimeError):
            self.solve()
        self.de.pid.return_value = 1234
        self.de.active_project.return_value = MagicMock()
        self.de.active_project.return_value.filename.return_value = str(self.out/"different.cst")
        with self.assertRaises(RuntimeError):
            self.solve()
        self.m.start_solver.assert_not_called()

    def test_edges(self):
        self.assertIsNone(reason(OK,1,**LIMITS))
        self.assertEqual(reason(OK,99,**LIMITS),"timeout_s")
        for metric,value in [("available_gib",3),("disk_gib",4),("commit_gib",2)]:
            self.assertEqual(reason({**OK,metric:value},1,**LIMITS),metric)
        for bad in (0, -1, True, float("inf"),float("nan")):
            with self.assertRaises(ValueError):
                reason(OK,1,**{**LIMITS,"ram_gib":bad})


if __name__ == "__main__":
    unittest.main()
