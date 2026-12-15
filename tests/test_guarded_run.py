"""Foreground solver guard tests with synthetic native API objects."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from autocst.guarded_run import reason, solve_new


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

    def test_stale_success(self):
        self.m.is_solver_running.side_effect = [False, False, True, False]
        with self.assertRaisesRegex(RuntimeError,"No successful"):
            self.solve()
        self.assertTrue((self.out/"solver_incomplete.json").is_file())
        self.assertFalse((self.out/"solver_return.json").exists())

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
