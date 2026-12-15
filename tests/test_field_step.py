"""Synthetic controls for background bias, reversal and paired action scoring."""
import math
import unittest

import numpy as np

from autocst.field_step import field_step, gain_choice


class TestStep(unittest.TestCase):
    def test_fixed_background_bias_cancels_only_in_increment(self):
        a = np.array([[1, 1j], [2, 3]], complex)
        x = np.array([[1j, .5], [1, -4j]], complex)
        b = a+8
        r = field_step(a, a+x, b, b+x, weights=[1, 2])
        self.assertGreater(r.reference_relative_error, .5)
        self.assertGreater(r.final_relative_error, .5)
        self.assertEqual(r.change_relative_error, 0.)
        self.assertAlmostEqual(r.in_phase_cosine, 1.)
        self.assertAlmostEqual(r.change_norm_ratio, 1.)

    def test_small_final_error_can_mask_reverse_response(self):
        v = np.full((3, 2), 100., complex)
        r = field_step(v, v+1j, v, v-1j, weights=[1, 2, 3])
        self.assertLess(r.final_relative_error, .021)
        self.assertAlmostEqual(r.change_relative_error, 2.)
        self.assertAlmostEqual(r.in_phase_cosine, -1.)

    def test_weighted_two_components_and_zero_area(self):
        v = np.zeros((3, 2))
        pred = np.array([[0., 1j], [2., 0.], [40j, 2.]])
        actual = np.array([[1., 0.], [1j, 0.], [1., 0.]])
        r = field_step(v, pred, v, actual, weights=np.array([1., 4., 0.]))
        self.assertAlmostEqual(r.change_relative_error, math.sqrt(22/5))
        self.assertAlmostEqual(r.change_norm_ratio, math.sqrt(17/5))
        self.assertAlmostEqual(r.in_phase_cosine, 0.)
        self.assertIsNone(r.reference_relative_error)
        self.assertEqual(r, field_step(v, pred, v, actual, weights=[4, 16, 0]))

    def test_missing_increment_and_scale(self):
        v = np.array([[1.e-240+2.e-240j]])
        r = field_step(v, v, v, 2*v, weights=[1.])
        self.assertAlmostEqual(r.change_relative_error, 1.)
        self.assertEqual(r.change_norm_ratio, 0.)
        self.assertIsNone(r.in_phase_cosine)
        q = field_step(v, 2*v, v, v, weights=[1.])
        self.assertIsNone(q.change_relative_error)
        self.assertIsNone(q.change_norm_ratio)

    def test_bad_weights_and_shapes(self):
        v = np.eye(2)
        for w in ([1], [0, 0], [[1, 1]], [1j, 1], [-1, 1], [1, math.inf], [1, math.nan]):
            with self.assertRaises(ValueError):
                field_step(v, v, v, v, weights=w)
        for x in (v[0], np.eye(3), [[True, True]]*2, np.full((2, 2), math.nan),
                  np.full((2, 2), 1.e308)):
            with self.assertRaises(ValueError):
                field_step(v, x, v, v, weights=[1, 1])

    def test_reversal_hurts_and_correct_hold_avoids_cost(self):
        r = gain_choice(-4., -2., 5., 4.5)
        self.assertTrue(r.take_step)
        self.assertFalse(r.checked_take_step)
        self.assertEqual(r.change_error_db, 2.5)
        self.assertEqual(r.realized_change_db, -.5)
        self.assertEqual(r.regret_db, .5)
        q = gain_choice(0., 0., 5., 4.5)
        self.assertFalse(q.take_step)
        self.assertEqual(q.regret_db, 0.)

    def test_tie_and_invalid_choices(self):
        q = gain_choice(0., .1, 0., .02, tie_db=.1)
        self.assertFalse(q.take_step)
        self.assertFalse(q.checked_take_step)
        self.assertEqual(q.regret_db, .02)
        for bad in (True, 1j, math.inf, math.nan, "1", 10**500):
            with self.assertRaises(ValueError):
                gain_choice(1., bad, 0., 1.)
        for bad in (-.5, True, math.nan):
            with self.assertRaises(ValueError):
                gain_choice(0., 0., 0., 1., tie_db=bad)
        with self.assertRaises(ValueError):
            gain_choice(1.e308, -1.e308, 0., 0.)
