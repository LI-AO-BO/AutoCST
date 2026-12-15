"""Known dividers and terminations, including a sign error if an input phasor is mistaken for a terminal."""
import math
import unittest

import numpy as np

from autocst.pickup import CapacitivePickup, with_pickups
from autocst.reterminate import reterminate


class TestPickup(unittest.TestCase):
    f = 2e9
    through = [[0, 1], [1, 0]]

    def test_divider_both_quadratures_and_energy(self):
        # Choose |Xc|=40 ohm. A positive receiver reactance reduces the total series reactance.
        z = 30+10j
        tap = CapacitivePickup(self.f, 1/(2*math.pi*self.f*40), z)
        self.assertAlmostEqual(tap.admittance_s, 1/(30-30j))
        self.assertAlmostEqual(tap.transfer, z/(30-30j))
        y = 1/100+1j/210
        a = with_pickups(self.through, [50, 50], [y], [tap], frequency_hz=self.f)
        # Solve the port and divider by Kirchhoff current balance from a matched source.
        m = [[1/50+y+1j/40, -1j/40], [-1j/40, 1/z+1j/40]]
        v, obs = np.linalg.solve(m, [2/math.sqrt(50), 0])
        self.assertAlmostEqual(a.loaded.load_voltage[0, 0], v)
        self.assertAlmostEqual(a.receiver_voltage[0, 0], obs)
        self.assertAlmostEqual(a.receiver_w[0, 0], abs(obs)**2*(1/z).real)
        self.assertAlmostEqual(abs(a.loaded.external_s[0, 0])**2+abs(v)**2*y.real+a.receiver_w[0, 0], 1.)
        np.testing.assert_allclose(tap.recover(a.receiver_voltage), a.loaded.load_voltage)

    def test_disconnected_has_no_reading_or_loading(self):
        tap = CapacitivePickup(self.f, 0, 75)
        a = with_pickups(self.through, [50, 50], [.02], [tap], frequency_hz=self.f)
        self.assertEqual(a.receiver_w.item(), 0)
        self.assertEqual(a.receiver_voltage.item(), 0)
        self.assertEqual(a.loaded.external_s.item(), 0)
        with self.assertRaises(ValueError):
            tap.recover(0)

    def test_mutual_feedback_and_distinct_inputs(self):
        s = np.array([[.1, .03, .3j, .1], [.03, -.11, .2, .31j],
                      [.3j, .2, -.15, .3j], [.1, .31j, .3j, .13]])
        z = [45, 49, 54, 63]
        y = [.02-.01j, .01j]
        taps = [CapacitivePickup(self.f, c, r) for c, r in [(1e-12, 65), (0, 50)]]
        a = with_pickups(s, z, y, taps, frequency_hz=self.f)
        direct = reterminate(s, z, [y[0]+taps[0].admittance_s, y[1]])
        np.testing.assert_allclose(a.loaded.external_s, direct.external_s)
        self.assertTrue(np.all(a.receiver_w[1] == 0))
        self.assertTrue(np.all(a.receiver_w[0] > 0))
        ref = reterminate(s, z, y)
        self.assertGreater(np.linalg.norm(a.loaded.load_voltage[1]-ref.load_voltage[1]), 1e-4)

    def test_calibration_removes_rotation_but_not_loading(self):
        t = CapacitivePickup(self.f, 25e-15, 50.)
        a = with_pickups(self.through, [50, 50], [.02], [t], frequency_hz=self.f)
        self.assertLess((a.receiver_voltage.item()**2).real, 0)
        v = t.recover(a.receiver_voltage).item()
        self.assertGreater((v**2).real, 0)
        self.assertGreater(abs(v-math.sqrt(50)), 1e-4)
        with self.assertRaises(ValueError):
            t.recover([np.nan])

    def test_invalid_parameters_and_references(self):
        for f,c,z in [(0, .01, 50), (math.inf, 0, 45), (True, .1, 55), (1., -.1, 30),
                      (1., math.nan, 55), (1., .1, -.5j), (1., .1, -1), (1., .1, 1+math.inf*1j)]:
            with self.subTest(f=f,c=c,z=z), self.assertRaises(ValueError):
                CapacitivePickup(f, c, z)
        t = CapacitivePickup(self.f, 1e-12, 50)
        for taps, y, f in [([], [.01], self.f), ([t], [-1e-9], self.f), ([t], [.01], self.f+1),
                           ([t, t], [.01], self.f), ([t], [np.nan], self.f)]:
            with self.assertRaises(ValueError):
                with_pickups(self.through, [50, 50], y, taps, frequency_hz=f)


if __name__ == "__main__":
    unittest.main()
