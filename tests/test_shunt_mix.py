"""Check projection against independent loaded solves on a coupled complex network."""
import unittest

import numpy as np

from autocst.shunt_mix import mix_shunts


class MixTests(unittest.TestCase):
    def setUp(self):
        self.network = np.array([[4+.3j, -1+.4j, .12j],
                                 [-1+.4j, 3+.5j, -.6],
                                 [.12j, -.6, 2+2j]])
        self.source = np.array([1.+.8j, .2j, -.7])
        self.rows = .02+1j*np.vstack([np.zeros(3), np.eye(3)])
        self.voltages = np.array([self.solve(q) for q in self.rows])
        self.target = np.array([.1+1.j, .03-1.5j, .3-.2j])

    def solve(self, y):
        return np.linalg.solve(self.network+np.diag(y), self.source)

    def test_complete_basis(self):
        result = mix_shunts(self.rows, self.voltages, self.target)
        truth = self.solve(self.target)
        np.testing.assert_allclose(result.residual_a, 0., atol=1.e-12)
        np.testing.assert_allclose(result.weights.sum(), 1., atol=1.e-14)
        np.testing.assert_allclose(result.voltage_v, truth, atol=1.e-12)
        self.assertGreater(np.linalg.norm(result.weights.imag), 1.e-3)
        self.assertGreaterEqual(result.condition, 1.)
        # A fixed additive direct field and both polarizations must survive.
        def outputs(v):
            return np.array([[v[0]+v[1]*1j, .2j-v[1]], [v.sum(), 1.-.3j*v[2]]])
        fields = np.array([outputs(v) for v in self.voltages])
        np.testing.assert_allclose(result.combine(fields), outputs(truth), atol=1.e-12)
        np.testing.assert_allclose(result.combine(fields[:, 0, 0]), outputs(truth)[0, 0])
        self.assertGreater(np.linalg.norm(result.weights.conj() @ self.voltages-truth), .01)

    def test_projection_has_a_measurable_defect(self):
        y, v = self.rows[:3], self.voltages[:3]
        fit = mix_shunts(y, v, self.target)
        eq = self.network+np.diag(self.target)
        np.testing.assert_allclose(eq @ fit.voltage_v+fit.residual_a, self.source, atol=1.e-12)
        defects = (y-self.target)*v
        np.testing.assert_allclose((defects[1:]-defects[0]).conj() @ fit.residual_a, 0., atol=1.e-12)
        self.assertGreater(np.linalg.norm(fit.residual_a), 1.e-3)
        self.assertLess(np.linalg.norm(fit.residual_a), min(np.linalg.norm(defects, axis=1)))
        self.assertGreater(np.linalg.norm(fit.voltage_v-self.solve(self.target)), 1.e-3)
        perm = [2, 0, 1]
        alt = mix_shunts(y[perm], v[perm], self.target)
        np.testing.assert_allclose(fit.weights[perm], alt.weights, atol=1.e-12)

    def test_recovery_at_a_reference_and_phase_linearity(self):
        for i, row in enumerate(self.rows):
            fit = mix_shunts(self.rows, self.voltages, row)
            np.testing.assert_allclose(fit.weights, np.eye(4)[i], atol=1.e-12)
        a = mix_shunts(self.rows, self.voltages, self.target)
        b = mix_shunts(self.rows, self.voltages*(1.+2j), self.target)
        np.testing.assert_allclose(a.weights, b.weights, atol=1.e-12)
        np.testing.assert_allclose((1.+2j)*a.voltage_v, b.voltage_v, atol=1.e-12)

    def test_shape_passivity_and_dependence(self):
        y, v, q = self.rows, self.voltages, self.target
        for a, b, c in [(y, v[:, :1], q), (y[0], v, q), (y, v, [q]), (y, v, q[:1]),
                        (y[:1], v[:1], q), (y, v, -q), (-y, v, q),
                        (y, v*np.nan, q), (y, v, [np.inf, 0, 0]),
                        (y[[0, 0]], v[[0, 0]], q), (y, v*0, q),
                        (np.vstack((y, y)), np.vstack((v, v)), q)]:
            with self.assertRaises(ValueError):
                mix_shunts(a, b, c)
        for x in [True, 0, 1, -1., "i", np.nan, np.inf]:
            with self.assertRaises(ValueError):
                mix_shunts(y, v, q, rcond=x)
        fit = mix_shunts(y, v, q)
        for z in [1., [], v[:2], [np.inf]*len(v), [np.nan]*len(v)]:
            with self.assertRaises(ValueError):
                fit.combine(z)
