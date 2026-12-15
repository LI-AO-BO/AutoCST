"""Independent full solves and limiting cases for one-at-a-time finite replacements."""
import unittest

import numpy as np

from autocst.reterminate import reterminate
from autocst.sensitivity import shunt_jacobian
from autocst.shunt_steps import independent_shunt_steps


class TestShuntSteps(unittest.TestCase):
    # Coupled test fixture with unequal reference impedances.
    s = np.array([[.11, .15j, .3, .14], [.15j, .2, .05j, .31j],
                  [.3, .05j, .22, -.19j], [.14, .31j, -.19j, .16]], complex)
    z = np.array([48., 49., 55., 80.])
    y = np.array([.03+.004j, .011-.03j])
    new = np.array([.005j, .03+.011j])

    def test_known_through(self):
        r = independent_shunt_steps([[0, 1], [1, 0]], [50, 75], [1/75], [0], condition_limit=1)
        np.testing.assert_allclose(r.external_s, 0, atol=1e-15)
        np.testing.assert_allclose(r.voltage_ratio, [2.])
        np.testing.assert_allclose(r.delta_s, [[[1.]]])
        np.testing.assert_allclose(r.condition_bound, [1.])

    def test_fresh_solve_and_voltage_scaling(self):
        nonreciprocal = self.s.copy()
        nonreciprocal[0, 2] += .09j
        nonreciprocal[2, 3] = .09
        for s in (self.s, nonreciprocal):
            before = reterminate(s, self.z, self.y)
            ans = independent_shunt_steps(s, self.z, self.y, self.new)
            self.assertEqual(ans.delta_s.shape, (2, 2, 2))
            for k in range(len(self.y)):
                y = self.y.copy()
                y[k] = self.new[k]
                after = reterminate(s, self.z, y)
                np.testing.assert_allclose(ans.external_s+ans.delta_s[:, :, k], after.external_s, atol=1e-14)
                np.testing.assert_allclose(ans.voltage_ratio[k]*before.load_voltage[k], after.load_voltage[k], atol=1e-14)
                g = (1-self.z[2:]*y)/(1+self.z[2:]*y)
                a = np.eye(2)-g[:, None]*s[2:, 2:]
                self.assertLessEqual(np.linalg.cond(a, p=np.inf).real, ans.condition_bound[k]+1e-13)

    def test_reciprocal_mixed_state_identity(self):
        v = reterminate(self.s, self.z, self.y).load_voltage
        ans = independent_shunt_steps(self.s, self.z, self.y, self.new)
        for k, dy in enumerate(self.new-self.y):
            expected = -.5*dy*ans.voltage_ratio[k]*np.outer(v[k], v[k])
            np.testing.assert_allclose(expected, ans.delta_s[:, :, k], atol=1e-14)

    def test_separate_changes_do_not_add_in_general(self):
        ans = independent_shunt_steps(self.s, self.z, self.y, self.new)
        simultaneous = reterminate(self.s, self.z, self.new).external_s
        self.assertGreater(np.linalg.norm(ans.external_s+ans.delta_s.sum(axis=2)-simultaneous), 1e-4)

    def test_zero_and_no_illumination(self):
        r = independent_shunt_steps(self.s, self.z, self.y, self.y)
        np.testing.assert_allclose(r.delta_s, 0)
        np.testing.assert_allclose(r.voltage_ratio, 1.)
        dark = independent_shunt_steps(np.zeros((2, 2)), [50, 50], [0], [.02])
        np.testing.assert_allclose(dark.delta_s, 0)
        np.testing.assert_allclose(dark.voltage_ratio, .5)

    def test_small_step_limit(self):
        a = np.array([1.e-17j, -1.e-17j])
        y = self.new + a
        ans = independent_shunt_steps(self.s, self.z, self.new, y)
        exact = shunt_jacobian(self.s, self.z, self.new, np.diag(y-self.new))
        np.testing.assert_allclose(ans.delta_s, exact, rtol=2e-13, atol=0.)

    def test_reject_invalid_or_singular_changes(self):
        for replacement in ([], [0], [[0, 0]], [0, -.01], [0, np.inf], [np.nan, 0]):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                independent_shunt_steps(self.s, self.z, self.y, replacement)
        for limit in (.5, np.inf, np.nan):
            with self.assertRaises(ValueError):
                independent_shunt_steps(self.s, self.z, self.y, self.new, condition_limit=limit)
        # Original shunt matched. Removing it makes the isolated load closure singular.
        for value in (0, 1e-15):
            with self.assertRaises(ValueError):
                independent_shunt_steps(np.eye(2), [50, 50], [.02], [value])


if __name__ == "__main__":
    unittest.main()
