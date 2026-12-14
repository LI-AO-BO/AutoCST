"""Peak phasor, power, mode and frequency conventions for the offline cell check."""
import cmath
import math
import unittest

from autocst.models import C0
from integration.check_split_cell import check


class Archive:
    paths = [rf"1D Results\S-Parameters\SZmax({i}),Zmax(1)" for i in range(1, 19)]

    def __init__(self):
        self.omega_c = 2 * math.pi * 10 * 1e-3 * .25
        self.y = .01 + 1j * self.omega_c
        self.loss = .005
        self.co = math.sqrt(.98)
        self.cross = .1j
        self.f = [9., 10., 11.]
        self.unit = "W"
        self.stim = .5

    def curve(self, path, native_run_id, limit):
        if path == self.paths[0]:
            value, unit = self.co, ""
        elif path == self.paths[1]:
            value, unit = self.cross, ""
        elif path.endswith("Power Stimulated"):
            value, unit = self.stim, self.unit
        elif "Loss in element" in path:
            value, unit = self.loss, "W"
        elif "Voltages" in path:
            value, unit = 1j, "Voltage / V"
        elif "Currents" in path:
            value, unit = self.y * 1j, "Current / A"
        elif "Impedances" in path:
            value, unit = 1 / self.y, "Impedance / Ohm"
        else:
            raise AssertionError(path)
        return dict(x=self.f, real=[value.real]*3, imag=[value.imag]*3,
                    sample_count=3, curve_sha256="test", xlabel="Frequency / GHz", ylabel=unit)


class SplitCellBalanceTests(unittest.TestCase):
    def setUp(self):
        self.archive = Archive()
        self.p = {"period_mm": 14., "air_height_mm": 12., "deembed_in_post": 1, "fmin_ghz": 9., "fmax_ghz": 11.}
        self.rc = {"name": "Bridge", "monitor": True, "type": "rlcparallel", "resistance_ohm": 100.,
                   "capacitance_pf": .25, "inductance_nh": 0.}

    def test_includes_cross_power_and_one_phase_translation(self):
        report = check(self.archive, self.p, self.rc, 10)
        self.assertTrue(report["terminal_and_balance_passed"])
        self.assertTrue(report["observed_all_requested_modes"])
        self.assertAlmostEqual(report["reflected_fraction"], .99)
        self.assertAlmostEqual(report["terminal"]["loss_from_peak_w"], .005)
        expected = self.archive.co * cmath.exp(4j * math.pi * 10e9 * .012 / C0)
        self.assertAlmostEqual(complex(*report["co_surface"]), expected)
        self.p["deembed_in_post"] = 0
        self.assertEqual(complex(*check(self.archive, self.p, self.rc, 10)["co_surface"]), self.archive.co)

    def test_inconsistent_power_or_admittance_is_reported(self):
        for attr, value in (("co", .7), ("loss", .01), ("y", .01 + .2j)):
            with self.subTest(attr=attr):
                fake = Archive()
                setattr(fake, attr, value)
                self.assertFalse(check(fake, self.p, self.rc, 10)["terminal_and_balance_passed"])

    def test_excludes_ambiguous_grids_units_and_singular_power(self):
        for attr, value in (("f", [9, 9.9, 11]), ("f", [10, 10.0000001, 11]), ("unit", "mW"),
                            ("stim", 0), ("stim", .5j)):
            with self.subTest(attr=attr), self.assertRaises(ValueError):
                fake = Archive()
                setattr(fake, attr, value)
                check(fake, self.p, self.rc, 10)

    def test_lossless_control_and_incomplete_mode_list_are_distinct(self):
        self.archive.co = math.sqrt(.99)
        self.archive.paths = self.archive.paths[:-1]
        report = check(self.archive, self.p, None, 10)
        self.assertIsNone(report["terminal"])
        self.assertTrue(report["terminal_and_balance_passed"])
        self.assertFalse(report["observed_all_requested_modes"])
        self.archive.y, self.archive.loss = 1j*self.archive.omega_c, 0
        report = check(self.archive, self.p, {**self.rc, "resistance_ohm": 0}, 10)
        self.assertTrue(report["terminal_and_balance_passed"])
