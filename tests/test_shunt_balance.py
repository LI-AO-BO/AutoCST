"""Independent coupled-network and analytic controls for two-loaded-state reciprocity."""
import math
import unittest

import numpy as np

from autocst.reterminate import reterminate
from autocst.sensitivity import shunt_jacobian
from autocst.shunt_balance import shunt_balance


def line(y, z=50.):
    r = (1-z*y)/(1+z*y)
    return [[r]], [[math.sqrt(z)*(1+r)]]


class TestShuntBalance(unittest.TestCase):
    def test_complex_line_and_shifted_reference(self):
        y, z = .02+.01j, .045-.039j
        a, u = line(y)
        b, v = line(z)
        for phase in (1, 1j, np.exp(1.7j)):
            s, t = np.asarray(a)*phase**2, np.asarray(b)*phase**2
            x, w = np.asarray(u)*phase, np.asarray(v)*phase
            q = shunt_balance(s, t, [y], [z], x, w)
            self.assertLess(q.max_error, 1e-14)
            np.testing.assert_allclose(q.observed, t-s)
            np.testing.assert_allclose(q.sum_abs, abs(t-s))
            self.assertGreater(abs(q.tangent-q.observed).item(), .1)
            self.assertGreater(shunt_balance(s, t, [y], [z], x, -w).max_error, .1)
            self.assertLess(shunt_balance(s, t, [y], [z], -x, -w).max_error, 1e-14)

    def test_two_external_ports_simultaneous_coupling(self):
        s = np.array([[.1, .2j, .32-.05j, .13j, .1], [.2j, .03, .25j, -.19, .08],
                      [.32-.05j, .25j, -.15, .14j, .02], [.13j, -.19, .14j, .1, .23j],
                      [.1, .08, .02, .23j, .15]])
        self.assertLess(np.linalg.norm(s, 2), 1.)
        z = [24., 80., 33., 48., 67.]
        y0 = np.array([.005j, .009-.013j, 0.])
        y1 = np.array([.023j, .02+.003j, .005])
        a = reterminate(s, z, y0)
        b = reterminate(s, z, y1)
        q = shunt_balance(a.external_s, b.external_s, y0, y1, a.load_voltage, b.load_voltage)
        self.assertLess(q.max_error, 1e-14)
        self.assertLess(q.max_reciprocity_defect, 1e-14)
        np.testing.assert_allclose(q.tangent, shunt_jacobian(s, z, y0, (y1-y0)[:, None])[:, :, 0])
        np.testing.assert_allclose(q.exchange, q.exchange.T)
        self.assertTrue(np.all(q.sum_abs+1e-14 >= abs(q.exchange)))
        wrong = shunt_balance(a.external_s, b.external_s, y0, y1,
                              a.load_voltage.conj(), b.load_voltage)
        self.assertGreater(wrong.max_error, .005)
        reverse = shunt_balance(b.external_s, a.external_s, y1, y0, b.load_voltage, a.load_voltage)
        np.testing.assert_allclose(reverse.exchange, -q.exchange)
        wrong_s = b.external_s.copy()
        wrong_s[1, 0] += .04
        wrong = shunt_balance(a.external_s, wrong_s, y0, y1, a.load_voltage, b.load_voltage)
        self.assertAlmostEqual(wrong.max_reciprocity_defect, .04)
        self.assertAlmostEqual(wrong.max_error, .04)

    def test_null_and_cancellation(self):
        q = shunt_balance([[0]], [[0]], [0, .02, 0], [.02, 0, .02], [[2], [2], [0]], [[2], [2], [0]])
        self.assertEqual(q.max_error, 0.)
        self.assertAlmostEqual(q.sum_abs.item(), .08)
        no = shunt_balance([[1]], [[1]], [0], [0], [[0]], [[0]])
        self.assertEqual(no.sum_abs.item(), 0.)

    def test_reject_invalid_data_and_overflow(self):
        for pair in (
            (0, [[1]], [0], [0], [[0]], [[0]]),
            ([], [], [0], [0], [[0]], [[0]]),
            ([[0, 1]], [[0, 1]], [0], [0], [[1]], [[1]]),
            ([[1]], [[0]], [0], [0], [1], [[0]]),
            ([[1]], [[0]], [], [], [[]], [[]]),
            ([[1]], [[0]], [0], [0, .02], [[0]], [[0]]),
            ([[1]], [[0]], [0], [-.1], [[0]], [[0]]),
            ([[1]], [[0]], [0], [.02], [[np.nan]], [[0]]),
            ([[1]], [[np.inf]], [0], [.02], [[1]], [[0]]),
            ([[1]], [[0]], [0], [1e308], [[1e308]], [[0]]),
        ):
            with self.assertRaises(ValueError):
                shunt_balance(*pair)


if __name__ == "__main__":
    unittest.main()
