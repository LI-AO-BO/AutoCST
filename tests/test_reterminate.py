"""Analytic checks for a passive closure, coupled load orientation, and coherent field addition."""
from dataclasses import replace
import unittest

import numpy as np

from autocst.farfield import Pattern
from autocst.reterminate import combine_fields, field_error, reterminate


class TestClosure(unittest.TestCase):
    def test_through(self):
        for y in (0., 1/50, 1j/50, 1/100-1j/70):
            loaded = reterminate([[0, 1], [1, 0]], [50, 50], [y])
            g = (1-50*y)/(1+50*y)
            self.assertAlmostEqual(loaded.external_s[0, 0], g)
            np.testing.assert_allclose(loaded.incident[:, 0], [1, g])
            self.assertAlmostEqual(loaded.load_voltage[0, 0], np.sqrt(50)*(1+g))
            self.assertAlmostEqual(abs(g)**2+abs(loaded.load_voltage[0, 0])**2*y.real, 1.)

    def test_distinct_references_and_mutual_loading(self):
        s = np.array([[.11, .15j, .3, .14], [.15j, .2, .05j, .31j],
                      [.3, .05j, .22, -.19j], [.14, .31j, -.19j, .16]])
        z = np.array([48, 49, 55, 80])
        y = np.array([.03+.004j, .011-.03j])
        a = reterminate(s, z, y)
        self.assertLess(a.residual, 1e-12)
        b = s @ a.incident
        np.testing.assert_allclose(a.external_s, b[:2])
        np.testing.assert_allclose(a.external_s.T, a.external_s)
        np.testing.assert_allclose(np.sqrt(z[2:, None])*(a.incident[2:]+b[2:]), a.load_voltage)
        np.testing.assert_allclose((b[2:]-a.incident[2:])/np.sqrt(z[2:, None]), y[:, None]*a.load_voltage)

    def test_invalid_closures(self):
        for args in ((np.eye(2), [50, 50], [0]), ([1], [50], [.1]),
                     (np.eye(3), [50, -1, 50], [1]), (np.eye(2), [50, 50+1j], [1]),
                     (np.eye(2), [50, 50], [-1]), (np.eye(2), [50, 50], [.1, .2]),
                     (np.eye(2), [50, 50], [float("nan")])):
            with self.subTest(args=args), self.assertRaises(ValueError):
                reterminate(*args)

    def test_coherent_sum_and_integrated_error(self):
        a = Pattern("a", (0, 0, 0), 1e9, .4, .45, .5, np.arange(0., 361, 90), np.arange(0., 181, 30),
                    np.ones((5, 7, 2), dtype=complex))
        b = replace(a, incident_w=2., field=a.field*2j)
        v = np.sqrt(.5)
        self.assertAlmostEqual(field_error(combine_fields([a, b], [v, 1j*v]), a), 1.)
        self.assertAlmostEqual(field_error(combine_fields([a, b], [v/2, -1j*v/2]), a), 0.)
        with self.assertRaises(ValueError):
            combine_fields([a, replace(b, position_m=(1., 0., 0.))], [1, 1])
        with self.assertRaises(ValueError):
            combine_fields([a, b], [1])
        with self.assertRaises(ValueError):
            field_error(np.zeros((5, 7)), a)


if __name__ == "__main__":
    unittest.main()
