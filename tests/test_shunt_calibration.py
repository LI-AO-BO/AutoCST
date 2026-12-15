"""Two-anchor checks against direct lines and independent passive two-port terminations."""
import cmath
import math
import unittest

from autocst.shunt_calibration import TerminalSample, predict_shunt


def estimate(first, second, y, **kwargs):
    return predict_shunt(first, second, y, max_anchor_error=1e-10, power_tolerance=1e-10, **kwargs)


def line(y, delay=0., z=50.):
    g = (1-z*y)/(1+z*y)
    phase = cmath.exp(-1j*delay)
    return TerminalSample(y, math.sqrt(z)*(1+g)*phase, g*phase**2)


def terminated(y, s11, s12, s22, z=37.):
    # Power wave into load with a matched external source, amplitude one.
    g = (1-z*y)/(1+z*y)
    wave = s12/(1-s22*g)
    return TerminalSample(y, math.sqrt(z)*(1+g)*wave, s11+s12*g*wave)


class TestShuntCalibration(unittest.TestCase):
    def check_result(self, actual, expected):
        self.assertTrue(actual.usable, actual.issues)
        self.assertAlmostEqual(abs(expected.reflection-actual.reflection), 0., places=12)
        self.assertAlmostEqual(abs(expected.v_rms_per_sqrt_w-actual.v_rms_per_sqrt_w), 0., places=11)
        self.assertAlmostEqual(abs(expected.reflection)**2, actual.reflection_power)
        self.assertAlmostEqual(expected.y_s.real*abs(expected.v_rms_per_sqrt_w)**2, actual.shunt_loss_fraction)
        self.assertGreaterEqual(actual.voltage_condition, 1.-1e-14)

    def test_direct_line_delay_matched_and_outside(self):
        for phase in (0., .81, -1.26):
            a, b = line(.005j, phase), line(-.025j, phase)
            for y in (0., .005j, -.025j, .02, .015-.09j, .05j):
                result = estimate(a, b, y)
                self.check_result(result, line(y, phase))
                self.assertAlmostEqual(result.reflection_power+result.shunt_loss_fraction, 1.)
                self.check_result(estimate(b, a, y), line(y, phase))

    def test_lossy_reciprocal_embedding(self):
        for i in range(16):
            ph = cmath.exp(.43j*i)
            s = (.11j*ph, .55/ph, .14*ph-.04j)
            a, b = terminated(.004-.011j, *s), terminated(.019+.006j, *s)
            for y in (0j, .03j, .3, .07-.04j):
                result = estimate(a, b, y)
                self.check_result(result, terminated(y, *s))
                self.assertLess(result.reflection_power+result.shunt_loss_fraction, 1.)

    def test_second_reflection_is_a_check(self):
        a, b = line(.01), line(.02)
        wrong = TerminalSample(b.y_s, b.v_rms_per_sqrt_w, .25j)
        q = estimate(a, wrong, .03)
        self.assertFalse(q.usable)
        self.assertAlmostEqual(q.anchor_error, .25)
        self.assertEqual(q.issues, ("anchor_identity", "anchor_power"))
        self.assertAlmostEqual(abs(q.reflection-line(.03).reflection), 0.)

    def test_reference_and_voltage_polarity(self):
        a, b = line(.004j, .6), line(.022j, .6)
        rev = lambda x: TerminalSample(x.y_s, -x.v_rms_per_sqrt_w, x.reflection)
        self.assertIn("anchor_identity", estimate(a, rev(b), a.y_s).issues)
        self.check_result(estimate(rev(a), rev(b), .008), rev(line(.008, .6)))
        def mixed(x):
            return TerminalSample(x.y_s, x.v_rms_per_sqrt_w, x.reflection*cmath.exp(1.2j))
        self.assertIn("anchor_identity", estimate(mixed(a), mixed(b), .008).issues)

    def test_bad_energy_is_left_visible(self):
        a, b = TerminalSample(0., 2., .96), TerminalSample(.5j, 2., .96-1j)
        q = estimate(a, b, .75j)
        self.assertGreater(q.reflection_power, 1.)
        self.assertEqual(q.issues, ("anchor_power", "predicted_power"))

    def test_null_and_cancellation(self):
        a, b = TerminalSample(0., 1., 0.), TerminalSample(.01j, -1., .005j)
        for y in (.005j, .005000000001j):
            with self.assertRaises(ValueError):
                estimate(a, b, y)
        with self.assertRaises(ValueError):
            TerminalSample(.02, 0., 0.)
        with self.assertRaises(ValueError):
            estimate(a, a, .03)

    def test_non_finite_active_and_limits(self):
        a, b = line(.005j), line(.03)
        for bad in (-.01, float("inf"), float("nan"), complex(1, math.inf)):
            with self.assertRaises(ValueError):
                estimate(a, b, bad)
            with self.assertRaises(ValueError):
                TerminalSample(bad, 1., 0.)
        for bad in (-1, math.inf, math.nan):
            with self.assertRaises(ValueError):
                predict_shunt(a, b, 0., max_anchor_error=bad, power_tolerance=0.)
            with self.assertRaises(ValueError):
                predict_shunt(a, b, 0., max_anchor_error=0., power_tolerance=bad)
            with self.assertRaises(ValueError):
                estimate(a, b, 0., condition_limit=bad)
        with self.assertRaises(ValueError):
            TerminalSample(.015, math.inf, .1)
        with self.assertRaises(ValueError):
            TerminalSample(.015, 1., math.nan)
