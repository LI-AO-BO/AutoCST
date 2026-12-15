"""Cover conditioning, phase wrapping and direct perturbations of passive phasors."""
import cmath
import math
import unittest

from integration.check_pair_margin import pair_margin


def screen(a, b, e0, e1):
    return pair_margin(a, b, e0, e1, min_co_power=.81, min_separation_deg=150.)


class TestMargin(unittest.TestCase):
    def test_exact(self):
        x = screen(1., -1., 0., 0.)
        self.assertEqual(x["status"], "conditional_pass")
        self.assertEqual(x["min_power"], [1., 1.])
        self.assertEqual(x["modulation_squared"], [1., 1.])
        self.assertEqual(x["separation_deg"], [180., 180.])

    def test_power_and_separation_uncertainty(self):
        self.assertEqual(screen(.9, -.94, .04, .01)["status"], "recheck")
        self.assertEqual(screen(.8, -.94, .04, .01)["status"], "conditional_fail")
        self.assertEqual(screen(.99, -.99, .04, .01)["status"], "conditional_pass")
        self.assertEqual(screen(.99, .99*cmath.exp(1j*math.radians(149)), .03, .02)["status"], "recheck")

    def test_no_phase_at_zero(self):
        r = screen(.01, .8, .01, .01)
        self.assertFalse(r["phase_defined"])
        self.assertEqual(r["separation_deg"], [0., 180.])
        self.assertEqual(r["status"], "conditional_fail")
        self.assertEqual(screen(0., 1., 1., 0.)["status"], "recheck")

    def test_wrapped_and_swapped(self):
        a = cmath.rect(.95, math.radians(178))
        b = cmath.rect(.92, math.radians(-177))
        self.assertAlmostEqual(screen(a, b, 0., 0.)["separation_deg"][0], 5.)
        x, y = screen(a, b, .01, .02), screen(b, a, .02, .01)
        self.assertEqual(x.pop("power"), y.pop("power")[::-1])
        self.assertEqual(x, y)

    def test_independent_disks(self):
        for alpha in (-3.12, 0., 1.52, 3.12):
            a, b = cmath.rect(.89, alpha), cmath.rect(.82, -2.92)
            limits = screen(a, b, .066, .12)
            for j in range(16):
                for k in range(16):
                    x = a+cmath.rect(.066, j*math.pi/8)
                    y = b+cmath.rect(.12, k*math.pi/8)
                    for value, name in [(min(abs(x), abs(y))**2, "min_power"),
                                         (abs(math.degrees(cmath.phase(x/y))), "separation_deg"),
                                         (abs(x-y)**2/4, "modulation_squared")]:
                        low, high = limits[name]
                        self.assertLessEqual(low-1e-12, value)
                        self.assertLessEqual(value, high+1e-12)

    def test_invalid_inputs(self):
        for a, e in ((1.1, .05), (math.nan, 0.), (.5, math.inf), (.7, -.1)):
            with self.assertRaises(ValueError):
                screen(a, .8, e, .02)
        for p, d in ((0., 20.), (1.01, 0.), (.5, math.nan), (.5, 181.)):
            with self.assertRaises(ValueError):
                pair_margin(.9, .9, 0., 0., min_co_power=p, min_separation_deg=d)
