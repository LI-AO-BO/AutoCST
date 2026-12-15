"""Pure synthetic beam tables. No CST or local projects are needed."""
import math
import unittest

import numpy as np

from autocst.beam_table import command_gains, peak_order


def score(g, assignment=(0, 1), controls=(2,), flags=(True, True, True), ids=("g",)*3, **kw):
    return command_gains(g, assignment, controls, numerical=flags, mesh_ids=ids, **kw)


class TestCommandTables(unittest.TestCase):
    def test_means_precede_logs(self):
        q = score([[9, 1], [1, 9], [6, 6]])
        self.assertTrue(q.checked)
        self.assertAlmostEqual(q.over_fixed_db, 10*math.log10(1.5))
        self.assertEqual(q.best_fixed, (2,))
        self.assertEqual(q.best_control, (2,))
        self.assertEqual(q.per_target_best, ((0,), (1,)))
        self.assertEqual(q.below_upper_db, 0.)

    def test_uniform_choice_beats_poor_assignment(self):
        q = score([[9, 1], [1, 9], [6, 6]], assignment=[1, 0])
        self.assertLess(q.over_fixed_db, 0.)
        self.assertEqual(q.assigned_mean, 1.)
        self.assertAlmostEqual(q.below_upper_db, 10*math.log10(9))

    def test_tie_and_diagnostic_keep_all_rows(self):
        t = [[6, 6], [10, 2], [6, 6]]
        q = score(t, flags=[True, False, True], controls=[1, 2])
        self.assertEqual(q.best_fixed, (0, 1, 2))
        self.assertEqual(q.best_control, (1, 2))
        self.assertEqual(q.failed_rows, (1,))
        self.assertFalse(q.checked)
        self.assertEqual(q.upper_mean, 8.)
        r = score(t, ids=["m", "m", "n"])
        self.assertFalse(r.checked)
        self.assertFalse(r.same_mesh)
        self.assertEqual(q.per_target_best, r.per_target_best)

    def test_nonpositive_db_denominator_and_large_values(self):
        self.assertIsNone(score(np.zeros((3, 2))).over_control_db)
        self.assertEqual(score(np.full((3, 2), 1.e308)).upper_mean, 1.e308)
        self.assertEqual(score(np.full((3, 2), 1.e-230)).fixed_means[0], 1.e-230)

    def test_invalid_and_mismatched_table(self):
        for bad in ([], [[1, 1], [0, 2], [1, -1]], [[math.nan, 1]]*3,
                    [1, 2, 3], [[1j, 1]]*3, [[True, False]]*3):
            with self.assertRaises(ValueError):
                score(bad)
        for kw in [dict(assignment=[True, 1]), dict(assignment=[1, 3]),
                   dict(assignment=[1]), dict(controls=[0, 0]), dict(controls=[0.]),
                   dict(controls=[]), dict(ids=["a", "a", " "]), dict(ids="abc"), dict(ids=None),
                   dict(flags=[1, 1, 1]), dict(tie=-.5), dict(tie=math.nan)]:
            with self.assertRaises(ValueError):
                score(np.ones((3, 2)), **kw)

    def test_order_does_not_require_target_coincidence(self):
        p = peak_order([-20, 0, 20], [[18, 270], [0, 1], [16, 90]],
                       azimuth_deg=90, unique=[True]*3)
        self.assertTrue(p.ordered)
        np.testing.assert_allclose(p.projected_deg, [-18, 0, 16], atol=1.e-12)
        np.testing.assert_allclose(p.errors_deg, [2, 0, 4], atol=1.e-12)
        np.testing.assert_allclose(p.spacing_deg, [18, 16], atol=1.e-12)

    def test_close_but_out_of_order_and_nearest_ties(self):
        p = peak_order([-20, 0, 20], [[10, 180], [6, 0], [5, 0]],
                       azimuth_deg=0, unique=[True]*3)
        self.assertFalse(p.ordered)
        self.assertEqual(p.nearest_targets, ((0, 1), (1,), (1,)))
        self.assertAlmostEqual(p.spacing_deg[-1], 1.)
        self.assertLessEqual(max(p.errors_deg), 15.000001)

    def test_back_and_tied_modes_and_undefined_projection(self):
        p = peak_order([-40, 40], [[150, 180], [90, 90]], azimuth_deg=0, unique=[True]*2)
        self.assertFalse(p.all_front)
        self.assertFalse(p.ordered)
        self.assertIsNone(p.projected_deg[1])
        q = peak_order([-20, 0], [[20, 180], [0, 120]], azimuth_deg=0, unique=[False, True])
        self.assertFalse(q.all_unique)
        self.assertFalse(q.ordered)

    def test_invalid_directions(self):
        for cmd, peaks in [([1, -2], [[0, 0], [1, 2]]), ([1, 2], [[0, 0]]),
                           ([1, 2], [[0, 0], [190, 0]]), ([0, 0], [[0, 0], [1, 0]])]:
            with self.assertRaises(ValueError):
                peak_order(cmd, peaks, azimuth_deg=0, unique=[True, True])
