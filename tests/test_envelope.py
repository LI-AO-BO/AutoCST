"""Enclosures versus analytic and directly reterminated passive networks."""
import itertools
import unittest

import numpy as np

from autocst.envelope import load_envelope
from autocst.reterminate import reterminate


class TestEnvelope(unittest.TestCase):
    # Unequal real references, two coupled shunts, independent incident columns.
    z = [40., 50., 60., 75.]
    s = np.array([[.12, .2j, .21, .1j], [.2j, .1, .02j, .28],
                  [.21, .02j, .17j, -.11], [.1j, .28, -.11, .12j]])
    y = np.array([.015+.01j, .01-.02j])

    def test_zero_radius(self):
        a = load_envelope(self.s, self.z, self.y, [0, 0])
        np.testing.assert_array_equal(a.voltage_abs, abs(a.nominal.load_voltage))
        np.testing.assert_array_equal(a.external_change_abs, np.zeros((2, 2)))
        self.assertEqual(a.max_row_sum, 0.)

    def test_exact_scalar_limit(self):
        s = [[0., 1.], [1., 0.]]
        y, radius = .02, .005
        a = load_envelope(s, [50, 50], [y], [radius])
        expected = reterminate(s, [50, 50], [y-radius])
        self.assertAlmostEqual(a.max_row_sum, .125)
        np.testing.assert_allclose(a.voltage_abs, abs(expected.load_voltage), rtol=1e-13)
        np.testing.assert_allclose(a.external_change_abs, abs(expected.external_s-a.nominal.external_s), rtol=1e-13)

    def test_arbitrary_coupled_changes(self):
        radius = np.array([.008, .004])
        nonreciprocal = self.s.copy()
        nonreciprocal[0, 3] = .09
        nonreciprocal[3, 2] = .17j
        for s in (self.s, nonreciprocal):
            a = load_envelope(s, self.z, self.y, radius)
            self.assertTrue(np.all(a.voltage_abs >= abs(a.nominal.load_voltage)+a.feedback @ a.voltage_abs))
            for direction in itertools.product([0., 1., -1., 1j, -1j, .6+.8j], repeat=2):
                net = reterminate(s, self.z, self.y+radius*direction)
                self.assertTrue(np.all(abs(net.load_voltage) <= a.voltage_abs))
                self.assertTrue(np.all(abs(net.external_s-a.nominal.external_s) <= a.external_change_abs))

    def test_invalid_data_and_inconclusive_radius(self):
        for radius in ([], [.01], [-.01, 0], [.01, .001j], [[0], [0]], [np.nan, 0], [0, np.inf]):
            with self.subTest(radius=radius), self.assertRaises(ValueError):
                load_envelope(self.s, self.z, self.y, radius)
        with self.assertRaisesRegex(ValueError, "Inconclusive"):
            load_envelope([[0, 1], [1, 0]], [50, 50], [0.], [.02])
        with self.assertRaisesRegex(ValueError, "margin"):
            load_envelope([[0, 1], [1, 0]], [50, 50], [0.], [.019], condition_limit=10)


if __name__ == "__main__":
    unittest.main()
