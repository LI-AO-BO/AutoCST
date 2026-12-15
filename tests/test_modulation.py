"""Coherent differences checked by separate terminations and independent controls."""
import unittest

import numpy as np

from autocst.modulation import modulation
from autocst.reterminate import reterminate
from autocst.sensitivity import shunt_jacobian


class TestModulation(unittest.TestCase):
    s = np.array([[.26, .05j, .1, .07j], [.1, .22, .05j, .23j],
                  [.12, .1j, .24, -.09j], [.07j, .19j, -.05j, .11]], complex)
    z = np.array([52., 50., 55., 80.])
    y = np.array([.018+.003j])
    dy = np.array([[.02, .003j]])
    g = (.56-.1j, -.1+.34j)

    def difference(self, y):
        def response(g):
            yt = (1-g)/self.z[-2]/(1+g)
            return reterminate(self.s, self.z, np.r_[yt, y]).external_s
        return response(self.g[0])-response(self.g[1])

    def test_distinct_complex_loads_on_a_nonreciprocal_network(self):
        h = reterminate(self.s, self.z, self.y).external_s
        jac = shunt_jacobian(self.s, self.z, self.y, self.dy)
        result = modulation(h, *self.g, jac)
        np.testing.assert_allclose(result.difference, self.difference(self.y), atol=1e-15)
        self.assertEqual(result.derivative.shape, (2, 2, 2))
        for k, d in enumerate(self.dy.T):
            u = 1e-4
            fd = (self.difference(self.y+u*d)-self.difference(self.y-u*d))/(2*u)
            np.testing.assert_allclose(result.derivative[:, :, k], fd, rtol=1e-7, atol=1e-12)
        self.assertGreater(np.linalg.norm(result.difference-result.single_scatter), 1e-4)

    def test_same_port_symmetric_pair(self):
        x, r = .14+.02j, .21j
        d = np.zeros((2, 2, 1), complex)
        d[-1, -1] = .03
        result = modulation([[.5, x], [x, r]], .5, -.5, d)
        np.testing.assert_allclose(result.difference, x*x/(1-.25*r*r))
        np.testing.assert_allclose(result.derivative, .5*r*x*x*.03/(1-.25*r*r)**2)
        np.testing.assert_allclose(result.single_scatter, x*x)

    def test_tiny_difference_with_large_shared_background(self):
        x = 1e-11
        result = modulation([[.7, x], [x, 0.]], 1., -1.)
        self.assertAlmostEqual(result.difference.item()/(x*x), 2.)
        self.assertEqual((.7+x*x)-(.7-x*x), 0.)
        self.assertIsNone(result.derivative)
        self.assertEqual(result.min_denominator, 1.)

    def test_swapping_identical_and_no_reflection(self):
        a = modulation(self.s, *self.g)
        b = modulation(self.s, *self.g[::-1])
        np.testing.assert_allclose(a.difference, -b.difference)
        n = modulation(self.s, .5, .5, self.s[:, :, None])
        np.testing.assert_array_equal(n.difference, 0.)
        np.testing.assert_array_equal(n.derivative, 0.)
        response = modulation([[0, 1], [1, 0]], -1, 1)
        np.testing.assert_allclose(response.difference, -2.)

    def test_fail_closed(self):
        for s in ([], [[0]], [[0, 1]], [[np.inf, 0], [0, .1]], np.eye(2), np.eye(2)*(1-1e-10)):
            with self.subTest(s=s), self.assertRaises(ValueError):
                modulation(s, 1, 0)
        for g in (np.nan, 1.0001, -.2+1j, np.inf):
            with self.assertRaises(ValueError):
                modulation(self.s, g, .34)
        for d in ([], self.s, self.s[:1, :, None], np.zeros((4, 4, 0)), np.full((4, 4, 2), np.nan)):
            with self.assertRaises(ValueError):
                modulation(self.s, .3j, -.3j, d)
        for floor in (0., -1., np.nan, np.inf):
            with self.assertRaises(ValueError):
                modulation(self.s, .3, -.2, min_denominator=floor)


if __name__ == "__main__":
    unittest.main()
