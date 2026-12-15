"""Analytic, finite-difference, and reciprocal cases for external response derivatives."""
import unittest

import numpy as np

from autocst.reterminate import reterminate
from autocst.sensitivity import shunt_jacobian


class TestSensitivity(unittest.TestCase):
    s = np.array([[.11, .15j, .3, .14], [.15j, .2, .05j, .31j],
                  [.3, .05j, .22, -.19j], [.14, .31j, -.19j, .16]], complex)
    z = np.array([48., 49., 55., 80.])
    y = np.array([.03+.004j, .011-.03j])
    dy = np.array([[.01, .05j, .003j], [.04j, -.011, 0.]])

    def test_known_reflection_and_zero(self):
        y = .003-.014j
        d = np.array([[.01, .005j, 0.]])
        jac = shunt_jacobian([[0, 1], [1, 0]], [50, 75], [y], d)
        self.assertEqual(jac.shape, (1, 1, 3))
        np.testing.assert_allclose(jac[0], -150*d/(1+75*y)**2, atol=1e-14)

    def test_coupled_and_nonreciprocal_finite_differences(self):
        asymmetric = self.s.copy()
        asymmetric[0, 2] -= .15j
        asymmetric[3, 2] = .1
        for s in (self.s, asymmetric):
            jac = shunt_jacobian(s, self.z, self.y, self.dy)
            self.assertEqual(jac.shape, (2, 2, 3))
            for k, vector in enumerate(self.dy.T):
                h = 1e-5
                plus = reterminate(s, self.z, self.y+h*vector)
                minus = reterminate(s, self.z, self.y-h*vector)
                fd = (plus.external_s-minus.external_s)/(2*h)
                np.testing.assert_allclose(jac[:, :, k], fd, rtol=3e-9, atol=4e-11)

    def test_reciprocal_voltage_identity(self):
        # Real references, RMS volts for 1 sqrt(W) incident columns.
        v = reterminate(self.s, self.z, self.y).load_voltage
        jac = shunt_jacobian(self.s, self.z, self.y, self.dy)
        for k, d in enumerate(self.dy.T):
            expected = -.5*v.T @ np.diag(d) @ v
            np.testing.assert_allclose(jac[:, :, k], expected, atol=1e-14)
            self.assertGreater(np.linalg.norm(jac[:, :, k]+.5*v.conj().T @ np.diag(d) @ v), 1e-4)

    def test_complex_target_chain_rule(self):
        a, t = np.array([1, .35j]), np.array([-.1+.2j, .3])
        y = self.y
        h = 1e-5

        def residual(u):
            return reterminate(self.s, self.z, y+u).external_s @ a-t

        jac = shunt_jacobian(self.s, self.z, y, self.dy)
        grad = np.einsum("i,ijk,j->k", residual(0).conj(), jac, a).real
        for k, d in enumerate(self.dy.T):
            fd = (np.linalg.norm(residual(h*d))**2-np.linalg.norm(residual(-h*d))**2)/(4*h)
            self.assertAlmostEqual(grad[k], fd, places=9)

    def test_invalid_slopes_and_ill_conditioned_closure(self):
        for d in ([], [.02, .01], [[.01]], [[], []], [[np.nan], [.1]], [[.2], [np.inf]], [[[1]], [[2]]]):
            with self.subTest(d=d), self.assertRaises(ValueError):
                shunt_jacobian(self.s, self.z, self.y, d)
        with self.assertRaises(ValueError):
            shunt_jacobian(self.s, self.z, self.y, self.dy, condition_limit=1.)
        with self.assertRaises(ValueError):
            shunt_jacobian(np.eye(2), [50, 50], [0], [[1.]])


if __name__ == "__main__":
    unittest.main()
