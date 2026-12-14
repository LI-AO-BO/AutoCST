"""No CST launch. Verify binding, per-point identity and numerical failure modes."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from autocst.native_sweep import _check_projects, analyze, plan
from autocst.research_models import render_history


class Archive:
    """Native IDs are deliberately non-contiguous and unrelated to request order."""
    def __init__(self):
        self.cap = {8: 0.3, 3: 0.2}
        self.freeze = False

    def get_tree_items(self):
        return []

    def get_run_ids(self, path, skip_nonparametric=False):
        return list(self.cap) if skip_nonparametric else [0, *self.cap]

    def get_parameter_combination(self, native_id):
        return {**self.parameters, "load_pf": self.cap[native_id]}

    def get_result_item(self, treepath, run_id):
        x = [9.5 + i / 10 for i in range(11)]
        cap = .2 if self.freeze else self.cap[run_id]
        z = [1/(2j * 3.141592653589793 * f * cap * 1e-3) for f in x]
        if "Voltages" in treepath:
            data, unit = z, "Voltage / V"
        elif "Currents" in treepath:
            data, unit = [1] * len(x), "Current / A"
        elif "Impedances" in treepath:
            data, unit = z, "Impedance / Ohm"
        elif "Power Stimulated" in treepath:
            data, unit = [0.5] * len(x), "W"
        else:
            data, unit = [1 if "SZmax(1)" in treepath else 0] * len(x), ""
        return SimpleNamespace(treepath=treepath, run_id=run_id, xlabel="Frequency / GHz", ylabel=unit,
                               get_xdata=lambda: x, get_ydata=lambda: data)


class NativeSweepTests(unittest.TestCase):
    def setUp(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        self.spec = json.loads((examples / "split-patch-experiment.json").read_text(encoding="utf-8"))
        self.job = json.loads((examples / "split-patch-job.json").read_text(encoding="utf-8"))
        self.recipe = plan(self.spec, self.job, "load_pf", [.2, .3])
        Archive.parameters = self.recipe["job"]["parameters"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_capacitance_is_rebuilt_from_native_parameter(self):
        self.assertIn('.SetC "load_pf*1e-12"', self.recipe["history"])
        self.assertIn('RestoreDoubleParameter("load_pf")', self.recipe["history"])
        self.assertNotIn("StoreParameter", self.recipe["history"])
        self.assertIn('"0.2;0.3"', self.recipe["macro"])
        self.assertNotIn(".Start", self.recipe["history"])
        self.assertNotIn('.SetC "load_pf*1e-12"', render_history(self.job))

    def test_keep_only_one_exact_idle_project_and_check_active_sweep(self):
        keep = self.folder / "owned.cst"
        keep.touch()
        sweep = self.folder / "sweep.cst"
        busy = False
        project = SimpleNamespace(filename=lambda: str(keep),
                                  model3d=SimpleNamespace(is_solver_running=lambda timeout: busy))
        active = SimpleNamespace(filename=lambda: str(sweep))
        paths = []
        de = SimpleNamespace(list_open_projects=lambda: paths, get_open_project=lambda name: project,
                             active_project=lambda: active)
        _check_projects(de, None)
        with self.assertRaises(ValueError):
            _check_projects(de, self.folder / "missing.cst")
        paths.append(str(keep))
        with self.assertRaises(RuntimeError):
            _check_projects(de, None)
        _check_projects(de, keep)
        busy = True
        with self.assertRaises(RuntimeError):
            _check_projects(de, keep)
        busy = False
        paths.append(str(sweep))
        _check_projects(de, keep, sweep)
        active = project
        with self.assertRaises(RuntimeError):
            _check_projects(de, keep, sweep)
        paths.append(str(self.folder / "unrelated.cst"))
        with self.assertRaises(RuntimeError):
            _check_projects(de, keep, sweep)

    def test_reject_unbounded_or_ambiguous_points(self):
        for points in [[.2], [.2, .2], [.2, .7], [.2, float("nan")], [.2, True], [.1, .2, .3, .4, .5]]:
            with self.assertRaises(ValueError):
                plan(self.spec, self.job, "load_pf", points)
        for key in ("history_text", "source_project", "execution_history_frozen"):
            with self.assertRaises(ValueError):
                plan(self.spec, {**self.job, key: "x"}, "load_pf", [.2, .3])
        job = copy.deepcopy(self.job)
        job["lumped_elements"][0]["capacitance_pf"] = "load_pf*1.2"
        with self.assertRaises(ValueError):
            plan(self.spec, job, "load_pf", [.2, .3])

    def test_face_sweep_rebuilds_the_same_edges_and_variable_capacitance(self):
        self.job["parameters"]["bridge_width_mm"] = .5
        self.spec["model"]["fixed_parameters"]["bridge_width_mm"] = .5
        history = plan(self.spec, self.job, "load_pf", [.2, .3])["history"]
        self.assertIn("With LumpedFaceElement", history)
        self.assertEqual(history.count("Pick.AddEdge "), 2)
        self.assertIn('.SetC "load_pf*1e-12"', history)
        self.assertIn('RestoreDoubleParameter("load_pf")', history)
        self.assertNotIn("StoreParameter", history)

    def test_order_is_not_used_to_label_native_ids(self):
        result = analyze(Archive(), self.recipe, self.folder)
        self.assertTrue(result["terminal_and_power_checks"])
        self.assertEqual(result["points"][0]["capacitance_pf"], .3)
        self.assertFalse(result["all_adaptive_thresholds_met"])
        self.assertIsNone(result["points"][0]["adaptive_threshold_met"])

    def test_one_good_point_cannot_hide_the_other_point(self):
        class WithMesh(Archive):
            def get_tree_items(self):
                return [r"1D Results\Adaptive Meshing\f=10\S-Parameters\Delta\All S-Parameters"]

            def get_result_item(self, treepath, run_id):
                if "Adaptive Meshing" in treepath:
                    return SimpleNamespace(run_id=run_id, treepath=treepath, xlabel="Pass",
                                           get_xdata=lambda: [2, 3],
                                           get_ydata=lambda: [0.2, 0.005 if run_id == 3 else .09])
                return super().get_result_item(treepath, run_id)
        result = analyze(WithMesh(), self.recipe, self.folder)
        self.assertFalse(result["all_adaptive_thresholds_met"])
        self.assertEqual([s["adaptive_threshold_met"] for s in result["points"]], [False, True])

    def test_frozen_numeric_capacitor_would_be_detected(self):
        fake = Archive()
        fake.freeze = True
        self.assertFalse(analyze(fake, self.recipe, self.folder)["terminal_and_power_checks"])

    def test_unexpected_second_parameter_change_fails(self):
        fake = Archive()
        fake.parameters = {**fake.parameters, "split_gap_mm": 1}
        with self.assertRaisesRegex(ValueError, "Fixed parameter"):
            analyze(fake, self.recipe, self.folder)

    def test_missing_id_cannot_be_filled_from_run_zero(self):
        fake = Archive()
        fake.cap.pop(8)
        with self.assertRaisesRegex(ValueError, "Missing"):
            analyze(fake, self.recipe, self.folder)
