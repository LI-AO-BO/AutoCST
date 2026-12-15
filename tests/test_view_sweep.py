"""Exercise selection, evidence preservation and project ownership without a CST installation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from autocst.research_service import sha256
from integration import view_sweep as view


class TestViewSweep(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.id = "a0c301d925ef"
        self.folder = self.root/".autocst"/"native_sweeps"/self.id
        self.folder.mkdir(parents=True)
        (self.folder/"sweep.cst").write_bytes(b"project")
        (self.folder/"sweep"/"Result").mkdir(parents=True)
        (self.folder/"sweep"/"Result"/"saved").write_bytes(b"results")
        (self.folder/"points.csv").write_bytes(b"a,b\r\n")
        self.points = [{"native_run_id": k, "capacitance_pf": v} for k, v in [(17, .6), (4, .1)]]
        self.report = {"points": self.points, "sweep_id": self.id, "points_sha256": sha256(self.folder/"points.csv"),
                       "project_sha256": sha256(self.folder/"sweep.cst")}
        (self.folder/"report.json").write_text(json.dumps(self.report), encoding="utf8")

    def test_selection_is_by_parameter_value(self):
        self.assertEqual([p["native_run_id"] for p in view.resolve_points(self.report, [.1, .6])], [4, 17])
        for bad in ([], [.1, .1], [0], [True], [.55], [float("nan")]):
            with self.assertRaises(ValueError):
                view.resolve_points(self.report, bad)
        for point in ({"native_run_id": 4, "capacitance_pf": .2},
                      {"native_run_id": 5, "capacitance_pf": .1}):
            with self.assertRaises(ValueError):
                view.resolve_points({"points": self.points+[point]}, [.1])

    def test_copy_preserves_project_and_result_store(self):
        out = self.root/"copy"
        path = view.copy_sweep(self.folder, out, self.report)
        self.assertEqual(path.name, "sweep.cst")
        self.assertEqual((out/"sweep"/"Result"/"saved").read_bytes(), b"results")
        (out/"sweep"/"Result"/"saved").write_bytes(b"local edit")
        self.assertEqual((self.folder/"sweep"/"Result"/"saved").read_bytes(), b"results")
        with self.assertRaises(FileExistsError):
            view.copy_sweep(self.folder, out, self.report)
        with self.assertRaises(ValueError):
            view.copy_sweep(self.folder, self.folder/"nested", self.report)

    def test_changed_project_or_csv(self):
        for k in ("project_sha256", "points_sha256", "sweep_id"):
            with self.subTest(k=k), self.assertRaises(ValueError):
                view.copy_sweep(self.folder, self.root/k, {**self.report, k: "different"})

    def test_reopened_native_data_must_agree(self):
        out = self.root/"review"
        target = view.copy_sweep(self.folder, out, self.report)
        (self.folder/"recipe.json").write_text("{}", encoding="utf8")
        with patch.object(view, "analyze", return_value={"points": []}), self.assertRaises(ValueError):
            view.verify_copy(MagicMock(), target, self.folder, self.report)

    def environment(self, reply):
        de = MagicMock()
        de.pid.return_value = 123
        de.list_open_projects.return_value = []
        project = MagicMock()
        def opened(path):
            project.filename.return_value = path
            return project
        de.open_project.side_effect = opened
        de.active_project.return_value = project
        model = project.model3d
        model.is_solver_running.return_value = False
        model.ResultNavigatorRequest.side_effect = ["", reply]
        def png(path, *_):
            Path(path).write_bytes(b"snapshot")
        model.Plot.ExportImage.side_effect = png
        model.Plot1D.ExportImage.side_effect = png
        interface = MagicMock()
        interface.DesignEnvironment.connect.return_value = de
        for mock in (patch.object(view, "_load_cst", return_value=(None, interface, None)),
                     patch.object(view, "matches_process", return_value=True),
                     patch.object(view, "verify_copy", return_value="verified native leaf")):
            mock.start()
            self.addCleanup(mock.stop)
        return de, project

    def test_native_selection_checked_before_retaining(self):
        _, project = self.environment("17 4")
        info = view.show(self.root, self.id, [.1, .6], pid=123, creation_time="1", keep_open=True)
        self.assertEqual(info["selected_ids"], [17, 4])
        project.model3d.ResultNavigatorRequest.assert_any_call("set selection", "4 17")
        project.close.assert_not_called()
        project.save.assert_not_called()
        self.assertNotEqual(Path(info["copy"]), self.folder/"sweep.cst")

    def test_wrong_selection_closes_only_review_copy(self):
        _, project = self.environment("0 4")
        with self.assertRaises(RuntimeError):
            view.show(self.root, self.id, [.1, .6], pid=123, creation_time="1", keep_open=True)
        project.close.assert_called_once()
        project.model3d.Plot1D.ExportImage.assert_not_called()

    def test_busy_window_or_invalid_identifier_is_not_touched(self):
        de, project = self.environment("")
        de.list_open_projects.return_value = ["user project"]
        with self.assertRaises(RuntimeError):
            view.show(self.root, self.id, [.1], pid=123, creation_time="1")
        with self.assertRaises(ValueError):
            view.show(self.root, "../escape", [.1], pid=123, creation_time="1")
        de.open_project.assert_not_called()
        project.close.assert_not_called()
