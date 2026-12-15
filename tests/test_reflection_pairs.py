import csv
import hashlib
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np

from autocst.reflection_pairs import contrast, compare_states, native_pairs


class ContrastTest(unittest.TestCase):
    def test_wrap_amplitude_and_conservation(self):
        a = np.exp(1j*np.deg2rad([179, 30, 45, 120]))
        b = np.exp(1j*np.deg2rad([-179, 210, 45, 10])) * [1., .4, 1., 0.]
        d = contrast(a, b)
        np.testing.assert_allclose(d["separation_deg"][:3], [2., 180., 0.], atol=1e-12)
        self.assertIsNone(d["separation_deg"][-1])
        np.testing.assert_allclose(d["modulation_squared"][1:], [.49, 0., .25])
        np.testing.assert_allclose(np.add(d["common_squared"], d["modulation_squared"]),
                                   (abs(a)**2+abs(b)**2)/2)

    def test_reference_phase_and_order_do_not_change_metric(self):
        a, b = np.array([1j, 1]), np.array([.2j, .9j])
        rot = np.exp(1j*np.array([2., -1.]))
        for name in ("separation_deg", "modulation_squared", "common_squared"):
            np.testing.assert_allclose(contrast(a, b)[name], contrast(rot*b, rot*a)[name], atol=1e-12)

    def test_bad_input(self):
        for a, b in [([], []), ([1], [1, 2]), ([math.inf], [1]), ([[1]], [[1]]), (1, 2)]:
            with self.assertRaises(ValueError):
                contrast(a, b)
        for x, c, p in [({1: [1]}, 0, .5), ({True: [1], 2: [1]}, 0, .5),
                        ({1: [1], 2: [1]}, -1, .5), ({1: [1], 2: [1]}, 0, 0.)]:
            with self.assertRaises(ValueError):
                compare_states(x, center_index=c, min_co_power=p)

    def test_favors_worst_case_before_center_and_keeps_rejects(self):
        rows = compare_states({3.: [1j, 1j], 1.: [1, 1], 2.: [1, -1], 4.: [-.8, -.8]},
                              center_index=1, min_co_power=.9)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[0]["caps_pf"], [1., 3.])
        self.assertEqual(rows[2]["center"], 1.)
        self.assertFalse(rows[3]["eligible"])
        self.assertGreater(rows[3]["worst"], rows[0]["worst"])


class SavedSweepTest(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.points = [{"capacitance_pf": c, "native_run_id": uid, "samples": 2,
                        "adaptive_threshold_met": uid != 17} for c, uid in ((.4, 8), (.2, 3), (.7, 17))]
        self.rows = [[p["native_run_id"], p["capacitance_pf"], f, z, 0.]
                     for p, z in zip(reversed(self.points), (-1., 1., -1.)) for f in (8., 9.)]
        self.report = {"last_solver_info": {"state": "SUCCESS"}, "terminal_and_power_checks": True,
                       "points": self.points}

    def save(self):
        path = self.root / "points.csv"
        with path.open("w", newline="") as out:
            table = csv.writer(out)
            table.writerow(["native_id", "capacitance_pf", "frequency_ghz", "co_re", "co_im"])
            table.writerows(self.rows)
        self.report["points_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        (self.root / "report.json").write_text(json.dumps(self.report), encoding="utf8")

    def score(self, center=8.):
        return native_pairs(self.root, center_ghz=center, min_co_power=.8)

    def test_noncontiguous_ids_and_rejected_case(self):
        self.save()
        result = self.score()
        self.assertEqual(result["rejected"][0]["id"], 17)
        self.assertEqual(result["pairs"][0]["caps_pf"], [.2, .4])
        self.assertEqual(result["pairs"][0]["worst"], 1.)
        with self.assertRaises(ValueError):
            self.score(8.5)
        (self.root / "points.csv").write_text("", encoding="utf8")
        with self.assertRaises(ValueError):
            self.score()

    def test_power_and_per_run_failures(self):
        self.report["terminal_and_power_checks"] = False
        self.save()
        with self.assertRaises(ValueError):
            self.score()
        self.report["terminal_and_power_checks"] = True
        self.points[0]["adaptive_threshold_met"] = None
        self.save()
        with self.assertRaises(ValueError):
            self.score()

    def test_changed_axis_id_or_capacitance(self):
        for i, val in enumerate((0, .37, 8.1, float("nan"))):
            old = self.rows[0][i]
            self.rows[0][i] = val
            self.save()
            with self.assertRaises(ValueError):
                self.score()
            self.rows[0][i] = old
