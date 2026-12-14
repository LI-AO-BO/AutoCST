"""Saved result provenance, complex data and analysis checks without a CST installation."""
import hashlib
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch

from autocst.saved_results import SavedResults, _curve_digest
from autocst.service import write_json
from integration.check_loaded_guide import check


class SavedResultsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Mock(runs_dir=Path(tmp.name).resolve())
        self.folder = self.store.runs_dir / "run1"
        self.folder.mkdir()
        self.store.run.return_value = {"state": "completed", "run_directory": str(self.folder)}
        self.project = self.folder / "project.cst"
        self.project.write_bytes(b"fixture")
        self.saved = {"project_path": str(self.project), "solver_success": True,
                      "solver_info": {"state": "SUCCESS"}, "fresh_run_confirmed": True,
                      "project_sha256": hashlib.sha256(b"fixture").hexdigest()}
        write_json(self.folder / "solver_saved.json", self.saved)
        write_json(self.folder / "project_closed.json", {"project_path": str(self.project)})
        self.path = r"1D Results\S-Parameters\S1,1"
        self.library = Mock()
        self.module = self.library.ProjectFile.return_value.get_3d.return_value
        self.module.get_tree_items.return_value = [self.path, "Power"]
        self.module.get_run_ids.return_value = [0, 2]
        self.item = SimpleNamespace(run_id=2, treepath=self.path, title="S", xlabel="GHz", ylabel="",
                                    get_xdata=lambda: [8, 9, 10], get_ydata=lambda: [1, 1j, -1j])
        self.module.get_result_item.return_value = self.item
        factory = patch("autocst.research_backend._load_cst", return_value=(None, None, self.library))
        self.load = factory.start()
        self.addCleanup(factory.stop)

    def test_exact_id_and_units_paginated_separately(self):
        results = SavedResults(self.store, "run1")
        self.library.ProjectFile.assert_called_once_with(str(self.project), allow_interactive=False)
        self.assertEqual(results.tree("s-PARAMETERS")["items"][0]["native_run_ids"], [0, 2])
        curve = results.curve(self.path, 2, offset=1, limit=1)
        self.assertEqual((curve["x"], curve["real"], curve["imag"]), ([9], [0], [1]))
        self.assertIsNone(curve["matches_original_export"])
        self.assertEqual(curve["sample_count"], 3)
        self.assertEqual(curve["curve_sha256"], results.curve(self.path, 2)["curve_sha256"])
        with self.assertRaises(ValueError):
            results.curve("S1,1", 2)
        with self.assertRaises(ValueError):
            results.curve(self.path, 1)
        with self.assertRaises(ValueError):
            results.tree(offset=-1)
        with self.assertRaises(ValueError):
            results.curve(self.path, 2, limit=2049)

    def test_wrong_identity_and_nonfinite_values_fail(self):
        results = SavedResults(self.store, "run1")
        with self.assertRaisesRegex(RuntimeError, "identity"):
            results.curve(self.path, 0)
        self.item.get_ydata = lambda: [0, 1, float("nan")]
        with self.assertRaisesRegex(RuntimeError, "non-finite"):
            results.curve(self.path, 2)

    def test_refuse_incomplete_or_changed_projects_before_loading_cst(self):
        self.store.run.return_value["state"] = "solving"
        with self.assertRaises(ValueError):
            SavedResults(self.store, "run1")
        self.store.run.return_value["state"] = "needs_attention"
        write_json(self.folder / "solver_saved.json", {**self.saved, "fresh_run_confirmed": False})
        with self.assertRaisesRegex(RuntimeError, "fresh"):
            SavedResults(self.store, "run1")
        write_json(self.folder / "solver_saved.json", self.saved)
        self.project.write_bytes(b"alteration")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            SavedResults(self.store, "run1")
        self.load.assert_not_called()

    def test_existing_export_must_match_in_values_and_units(self):
        row = {"treepath": self.path, "run_id": 2, "xlabel": "GHz", "ylabel": "",
               "sha256": _curve_digest([8., 9., 10.], [1+0j, 1j, -1j])}
        write_json(self.folder / "result_metadata.json", [row])
        results = SavedResults(self.store, "run1")
        self.assertTrue(results.curve(self.path, 2)["matches_original_export"])
        self.item.xlabel = "ns"
        with self.assertRaisesRegex(RuntimeError, "units"):
            results.curve(self.path, 2)
        self.item.xlabel = "GHz"
        self.item.get_ydata = lambda: [1, 1j, 1j]
        with self.assertRaisesRegex(RuntimeError, "disagree"):
            results.curve(self.path, 2)

    def test_a_time_trace_cannot_substitute_for_a_frequency_monitor(self):
        curves = Mock()
        curves.curve.return_value = {"x": [0, 1], "xlabel": "Time / ns", "ylabel": "Current / A"}
        with self.assertRaisesRegex(ValueError, "axis"):
            check(curves, "RC", 50, 0.2)
