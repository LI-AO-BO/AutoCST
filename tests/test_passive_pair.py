"""Physical equality cases, loading, symmetry and invalid inputs for a two-state screen."""
import cmath
import math
import unittest

from autocst.passive_pair import phase_screen


def screen(x, y, p=.25, deg=180.):
    return phase_screen(x, y, min_power=p, min_separation_deg=deg)


class TestPassivePair(unittest.TestCase):
    def test_matched_real_part_equality(self):
        # Unit-impedance through: the reflection coefficients are +j/2 and -j/2.
        left, right = .6-.8j, .6+.8j
        r = screen(left, right)
        self.assertEqual(r["status"], "boundary")
        self.assertAlmostEqual(r["power_ceiling_at_phase"], .25)
        self.assertAlmostEqual(r["conductance_ceiling_s"], .6)
        self.assertAlmostEqual(r["chord_ceiling_at_power"], 1.)
        self.assertEqual(screen(left, right, p=.2501)["status"], "excluded")
        self.assertEqual(screen(left, right, p=.2499)["status"], "not_excluded")

    def test_equal_power_nonopposite(self):
        for z in (1., 27., 73.):
            y = .01+.02j
            g = (1-z*y)/(1+z*y)
            deg = math.degrees(abs(cmath.phase(g/g.conjugate())))
            r = screen(y, y.conjugate(), abs(g)**2, deg)
            self.assertEqual(r["status"], "boundary")
            self.assertAlmostEqual(r["phase_ceiling_at_power_deg"], deg)
            self.assertAlmostEqual(r["power_ceiling_at_phase"], abs(g)**2)

    def test_loading_and_order(self):
        a, b = .001+.02j, .003-.007j
        self.assertEqual(screen(a, b), screen(b, a))
        before = screen(a, b)["power_ceiling_at_phase"]
        self.assertLess(screen(a+.01, b+.01)["power_ceiling_at_phase"], before)
        self.assertAlmostEqual(screen(a+.01j, b+.01j)["power_ceiling_at_phase"], before)
        self.assertEqual(screen(a, b, p=1)["status"], "excluded")

    def test_lossless_and_identical(self):
        self.assertEqual(screen(0, 0)["status"], "identical")
        self.assertEqual(screen(.001, .001)["power_ceiling_at_phase"], 0.)
        for y in (1j, .001):
            self.assertEqual(screen(0, y)["status"], "lossless_endpoint")
            self.assertEqual(screen(0, y)["phase_ceiling_at_power_deg"], 180.)

    def test_unequal_passive_terminations(self):
        for z in (1., 40., 100.):
            left, right = .001+.04j, .002+.01j
            a, b = [(1-z*y)/(1+z*y) for y in (left, right)]
            p = min(abs(a)**2, abs(b)**2)
            deg = math.degrees(abs(cmath.phase(a/b)))
            r = screen(left, right, p, deg)
            self.assertGreaterEqual(r["power_ceiling_at_phase"]+1e-13, p)
            self.assertGreaterEqual(r["phase_ceiling_at_power_deg"]+1e-10, deg)

    def test_input_domains_and_scale(self):
        for v in (-1, -.5j-.01, math.nan, complex(0, math.inf)):
            with self.assertRaises(ValueError):
                screen(v, .1)
        for p, d in [(0, 1), (-1, 2), (1.001, 10), (.1, 181), (1., 0), (.5, math.nan)]:
            with self.assertRaises(ValueError):
                screen(.5, 1., p, d)
        for factor in (1e-160, 1e160):
            self.assertAlmostEqual(screen(.1*factor, .3*factor)["power_ceiling_at_phase"],
                                   screen(.1, .3)["power_ceiling_at_phase"])


if __name__ == "__main__":
    unittest.main()
