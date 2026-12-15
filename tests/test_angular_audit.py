"""Analytic angular power and sampling controls for CST full-sphere exports."""
from dataclasses import replace
import math
import unittest

import numpy as np

from autocst.angular_audit import compare_samples, integrate_samples
from autocst.farfield import Pattern, Z0_OHM


def example(step=3):
    # Angular intensity of a z-directed infinitesimal dipole: 3 sin²(theta) / (8 pi), total 1 W.
    phi = np.arange(0., 360.1, step)
    theta = np.arange(0., 180.1, step)
    value = np.zeros((len(phi), len(theta), 2), dtype=complex)
    value[:, :, 0] = 1j*math.sqrt(3*Z0_OHM/(4*math.pi))*np.sin(np.deg2rad(theta))[None, :]
    return Pattern("fixture", (0., 0., 0.), 1e9, 1., 1., 1., phi, theta, value)


class TestAngularAudit(unittest.TestCase):
    def test_dipole_energy_and_exact_overlap(self):
        report = compare_samples(example(3), example(1))
        self.assertLess(abs(report["fine"]["simpson_w"]-1), 1e-7)
        self.assertLess(report["common_grid_relative_field_error"], 1e-13)
        self.assertEqual(report["phi_theta_strides"], [3, 3])

    def test_header_disagreement_is_not_renormalized(self):
        a = replace(example(), radiated_w=.8)
        b = replace(example(1), radiated_w=.8)
        out = compare_samples(a, b)
        self.assertAlmostEqual(out["fine"]["simpson_minus_header_rel"], .25, places=6)
        self.assertLess(out["simpson_change_over_header"], 2e-5)

    def test_same_power_but_reversed_phase(self):
        fine = example(1)
        report = compare_samples(example(3), replace(fine, field=-fine.field))
        self.assertAlmostEqual(report["common_grid_relative_field_error"], 2.)

    def test_non_nested_or_changed_reference(self):
        fine = example(1)
        for wrong in (example(3), example(2), replace(fine, position_m=(.01, 0., 0.)),
                      replace(fine, frequency_hz=1.1e9), replace(fine, incident_w=1.25),
                      replace(fine, radiated_w=.99)):
            with self.assertRaises(ValueError):
                compare_samples(example(3), wrong)

    def test_missing_seam_or_odd_intervals(self):
        b = example()
        for wrong in (replace(b, theta_deg=b.theta_deg[1:]), replace(b, phi_deg=np.sqrt(b.phi_deg)),
                      replace(b, field=b.field[:, :, :1]), replace(b, radiated_w=0)):
            with self.assertRaises(ValueError):
                integrate_samples(wrong)
        b.field[0, :, :] *= 1j
        with self.assertRaises(ValueError):
            integrate_samples(b)
