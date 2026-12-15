"""Check switch-subset forecasts by independent solves, including a fixed shunt and a direct path."""
import itertools
import unittest

import numpy as np

from autocst.single_switch import single_change_plan, predict_switches


class SingleSwitchTests(unittest.TestCase):
    def setUp(self):
        self.initial = np.array([.01+.2j, .02+.1j, 0., .05j, .03+.01j])
        self.other = self.initial + np.array([1j, 0., .2-.1j, .3j, -.7j])
        self.source = np.array([1+.4j, .9j, .2, -.7j, .8])
        loc = np.arange(5)
        interaction = 1./(1.+abs(loc[:, None]-loc))
        self.network = np.eye(5)+(1+.6j)*interaction
        self.y = single_change_plan(self.initial, self.other)
        self.v = np.array([self.solve(row) for row in self.y])

    def solve(self, y):
        return np.linalg.solve(self.network+np.diag(y), self.source)

    @staticmethod
    def observe(v):
        return np.array([[1.+v[1], .3j-2j*v[3]], [v.sum(), v[4]+.1j*v[2]]])

    def test_plan_and_all_subsets(self):
        np.testing.assert_array_equal(self.y[0], self.initial)
        np.testing.assert_array_equal(np.nonzero(self.y[1:] != self.initial)[1], [0, 2, 3, 4])
        fields = np.array([self.observe(v) for v in self.v])
        for mask in itertools.product((False, True), repeat=4):
            active = np.flatnonzero(mask)
            sites = np.array([0, 2, 3, 4])[active]
            target = self.initial.copy()
            target[sites] = self.other[sites]
            fit = predict_switches(self.y, self.v, target)
            self.assertEqual(fit.sites, tuple(sites))
            self.assertEqual(fit.rows, (0,)+tuple(active+1))
            self.assertAlmostEqual(fit.coupled.weights.sum(), 1.)
            truth = self.solve(target)
            np.testing.assert_allclose(fit.coupled.voltage_v, truth, atol=1e-12)
            np.testing.assert_allclose(fit.coupled.residual_a, 0., atol=1e-12)
            np.testing.assert_allclose(fit.coupled.combine(fields), self.observe(truth), atol=1e-12)
            np.testing.assert_allclose(fit.independent(fields),
                                       fields[0]+(fields[1+active]-fields[0]).sum(axis=0), atol=1e-12)
            self.assertTrue(all(w == 0 for i, w in enumerate(fit.coupled.weights) if i not in fit.rows))
        self.assertGreater(np.linalg.norm(fit.independent(fields)-self.observe(truth)), .001)
        self.assertGreater(abs(truth[1]-self.v[0, 1]), .001)

    def test_arbitrary_row_order_and_reference(self):
        target = np.where([1, 0, 1, 0, 1], self.other, self.initial)
        perm = [0, 4, 2, 1, 3]
        original = predict_switches(self.y, self.v, target)
        changed = predict_switches(self.y[perm], self.v[perm]*2j, target)
        self.assertEqual(changed.rows, (0, 3, 2, 1))
        np.testing.assert_allclose(changed.coupled.weights, original.coupled.weights[perm])
        np.testing.assert_allclose(changed.coupled.voltage_v, self.solve(target)*2j)
        np.testing.assert_array_equal(changed.independent_weights, original.independent_weights[perm])

    def test_inconsistent_identity_or_state_is_rejected(self):
        y, v, t = self.y, self.v, self.other
        for a, b in [([], []), (t, t), (t, [1.]), (t, -t), (t, t*np.nan), ([t], [t])]:
            with self.assertRaises(ValueError):
                single_change_plan(a, b)
        multiple = y.copy()
        multiple[1, 1] += .2j
        wrong = t.copy()
        wrong[1] = .1j
        for a, b, c in [(y[1:], v[1:], t), (y[[0, 1, 1]], v[:3], t), (multiple, v, t), (y, v, wrong),
                        (y[:-1], v[:-1], t), (y, v, t+.0001j), (y, v, t[:2]), (y, v, -t),
                        (y, v[:, :1], t), (y, 0*v, t), (y, v*np.nan, t), (-y, v, t),
                        (y, v, [t]), (y, v, t*np.nan), (y[0], v, t), (y[:1], v[:1], t)]:
            with self.assertRaises(ValueError):
                predict_switches(a, b, c)
        for rcond in [True, 0., 1., -1., None, np.nan]:
            with self.assertRaises(ValueError):
                predict_switches(y, v, self.initial, rcond=rcond)
        result = predict_switches(y, v, t)
        for obs in [v[:-1], v*np.nan, .3]:
            with self.assertRaises(ValueError):
                result.independent(obs)


if __name__ == "__main__":
    unittest.main()
