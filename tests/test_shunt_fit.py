import unittest

import numpy as np

from autocst.shunt_fit import fit_shunt


class SingleShuntTests(unittest.TestCase):
    def setUp(self):
        self.c = np.array([1.1, 1.4, 2., 2.1, 2.8, 3.])

    def network(self, c):
        # A general two-port with a purely reactive termination at port two.
        y = 2j*np.pi*np.array([4., 7., 9.])*c[:, None]*1e-3
        g = (1-50*y)/(1+50*y)
        return .06j + (.7+.02j)*g*.61/(1-(.24-.06j)*g)

    def test_direct_network_and_original_order(self):
        idx = [3, 1, 0, 5, 4, 2]
        fit = fit_shunt(self.c[idx], self.network(self.c)[idx])
        sample = np.linspace(1.1, 3., 23)
        np.testing.assert_allclose(fit.predict(sample), self.network(sample), atol=1e-12, rtol=0)
        self.assertLess(fit.leave_one_out_error.max(), 1e-12)
        self.assertLess(fit.fit_error.max(), 1e-12)
        self.assertEqual(fit.condition.shape, (3,))
        self.assertTrue((fit.min_denominator > 0).all())
        with self.assertRaises(ValueError):
            fit.coefficients[0, 0] = 0.
        for x in ([1.09], [3.1], [], [1j]):
            with self.assertRaises(ValueError):
                fit.predict(x)

    def test_held_out_perturbation_is_measured_in_complex_units(self):
        y = self.network(self.c)
        y[3, 1] += .012j
        fit = fit_shunt(self.c, y)
        self.assertAlmostEqual(fit.leave_one_out_error[3, 1], .012)
        self.assertLess(fit.leave_one_out_error[:, 0].max(), 1e-12)

    def test_rejects_pole_between_states(self):
        for epsilon in (0., 1e-8):
            y = 1/(self.c-1.61+1j*epsilon)
            with self.assertRaisesRegex(ValueError, "pole"):
                fit_shunt(self.c, y[:, None])

    def test_rank_axes_and_values(self):
        y = self.network(self.c)
        for x, bad in [(self.c[:3], y[:3]), (self.c, y.T), (self.c, y[:, 0]), (self.c, y[:, :0]),
                       ([1.]*6, y), (self.c, y*0+1j), ([0., *self.c[1:]], y), (self.c, y*np.nan)]:
            with self.assertRaises(ValueError):
                fit_shunt(x, bad)
        with self.assertRaises(ValueError):
            fit_shunt(self.c, y, min_denominator=0.)
