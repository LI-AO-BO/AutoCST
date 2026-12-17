"""Only fakes and temporary workspaces. No CST required."""
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from autocst.paired_projects import Sample, Worker, overlap_seconds, sample_pair, start_pair


def point(t, cpu1=1., cpu2=1.):
    return Sample(t, 42, "900", ("p", "q"), (True, True),
                  (Worker(1, 2., cpu1), Worker(3, 4., cpu2)))


class Overlap(unittest.TestCase):
    def test_both_workers_need_to_advance(self):
        self.assertEqual(overlap_seconds([point(0), point(2, 4, 4), point(4, 6, 4)]), 2.)
        self.assertEqual(overlap_seconds([point(0), point(20, 4, 4)]), 0.)
        self.assertEqual(overlap_seconds([point(0), replace(point(2, 4, 4), running=(False, True))]), 0.)

    def test_worker_identity(self):
        p = point(2, 3, 4)
        a, b = p.workers
        for workers in [(a,), (a, replace(b, created=4.5)), (b, a, Worker(9, 10., 50.))]:
            self.assertEqual(overlap_seconds([point(0), replace(p, workers=workers)]), 0.)
        self.assertEqual(overlap_seconds([point(0), replace(p, workers=(b, a))]), 2.)
        for bad in [replace(p, workers=(a, a)), replace(p, creation="901"),
                    replace(p, tick=0), replace(p, paths=("different", "q"))]:
            with self.assertRaises(ValueError):
                overlap_seconds([point(0), bad])


class Pair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        verifier = patch("autocst.paired_projects.matches_process", return_value=True)
        self.identity = verifier.start()
        self.addCleanup(verifier.stop)
        self.projects = []
        self.de = SimpleNamespace(pid=lambda: 42, is_connected=lambda: True,
                                  list_open_projects=lambda: list(self.projects))
        self.root = Path(tmp.name)
        self.a = self.create("a")
        self.b = self.create("b")

    def create(self, name):
        root = self.root / name
        root.mkdir()
        path = root / "project.cst"
        path.write_bytes(name.encode())
        self.projects.append(str(path))
        for rec in ["prepare_completed", "results_reset"]:
            (root / (rec + ".json")).write_text("{}", encoding="utf-8")
        model = SimpleNamespace(is_solver_running=Mock(return_value=False))
        project = SimpleNamespace(filename=lambda: str(path), model3d=model)
        return SimpleNamespace(de=self.de, run_dir=root, project_path=path, project=project,
                               binding=dict(cst_pid=42, cst_creation_time="900", project_path=str(path)),
                               job=dict(solve=True), start=Mock())

    def test_idle_and_bound(self):
        start_pair(self.a, self.b)
        self.a.start.assert_called_once_with()
        self.b.start.assert_called_once_with()
        s = sample_pair(self.a, self.b, workers=lambda pid: ())
        self.assertEqual(s.record()["pid"], 42)
        self.assertEqual(s.running, (False, False))

    def test_partial_start_is_not_retried(self):
        self.b.start.side_effect = RuntimeError("uncertain API outcome")
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.b)
        self.a.start.assert_called_once_with()
        self.b.start.assert_called_once_with()

    def test_reject_ambiguous_start(self):
        for path in ["start_intent.json", "start_requested.json", "solver_saved.json"]:
            p = self.b.run_dir / path
            p.touch()
            with self.assertRaises(RuntimeError):
                start_pair(self.a, self.b)
            p.unlink()
        self.b.project.model3d.is_solver_running.return_value = True
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.b)
        self.a.start.assert_not_called()
        self.b.start.assert_not_called()

    def test_wrong_identity_or_extra_tab(self):
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.a)
        self.b.binding["cst_creation_time"] = "902"
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.b)
        self.b.binding["cst_creation_time"] = "900"
        self.create("foreign")
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.b)
        self.a.start.assert_not_called()
        self.b.start.assert_not_called()

    def test_pid_reuse_mid_submission(self):
        self.identity.side_effect = [True, True, True, True, False]
        with self.assertRaises(RuntimeError):
            start_pair(self.a, self.b)
        self.a.start.assert_called_once_with()
        self.b.start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
