"""Synthetic full-sphere FFS grids. No commercial solver or example project required."""
from dataclasses import replace
import json
import math
import unittest

import numpy as np

from autocst.beam_peaks import analyze
from autocst.farfield import Pattern, Z0_OHM


def pattern(points=(), background=0.):
    # Entries specify theta, phi, and the linear realized gain at 1 W incident.
    g = np.full((12, 7), background, dtype=float)
    for t, p, gain in points:
        if t in (0, 180):
            g[:, t//30] = gain
        else:
            g[p//30, t//30] = gain
    field = np.zeros((13, 7, 2), complex)
    field[:-1, :, 0] = 1j*np.sqrt(g*Z0_OHM/(2*math.pi))
    field[-1] = field[0]
    return Pattern("fixture", (0., 0., 0.), 1e9, .6, .8, 1.,
                   np.arange(0, 361, 30), np.arange(0, 181, 30), field)


class BeamPeaks(unittest.TestCase):
    def test_realized_gain_not_directivity(self):
        p = pattern([(60, 0, 4.), (120, 210, 2.)])
        r = analyze(p, exclusion_deg=20, targets=[(60, 360), (90, 90)])
        self.assertAlmostEqual(r["main"]["gain_dbi"], 10*math.log10(4.))
        self.assertEqual(r["targets"][0]["phi_deg"], 0.)
        self.assertIsNone(r["targets"][1]["gain_dbi"])
        self.assertEqual(r["targets"][1]["gain"], 0.)
        self.assertAlmostEqual(r["margin_db"], 10*math.log10(2.))
        self.assertEqual(r["local_maximum_regions"], 2)
        json.dumps(r, allow_nan=False)

    def test_medium_scales_only_gain(self):
        p = pattern([(60, 0, 4.), (120, 210, 2.)])
        r = analyze(p, exclusion_deg=20, targets=[(60, 0)], epsilon_r=4.)
        self.assertAlmostEqual(r["wave_impedance_ohm"], Z0_OHM/2)
        self.assertAlmostEqual(r["main"]["gain"], 8.)
        self.assertAlmostEqual(r["targets"][0]["gain"], 8.)
        self.assertAlmostEqual(r["margin_db"], 10*math.log10(2.))
        with self.assertRaises(ValueError):
            analyze(p, exclusion_deg=20, mu_r=-1)

    def test_seam_is_cyclic(self):
        p = pattern([(90, 0, 2.), (90, 330, 1.9), (90, 180, 1.4)])
        r = analyze(p, exclusion_deg=0)
        self.assertEqual(r["competitor"]["phi_deg"], 180.)
        self.assertEqual(r["local_maximum_regions"], 2)

    def test_poles_are_single_vertices(self):
        p = pattern([(0, 0, 3.), (30, 180, 2.8), (180, 0, 1.)])
        # Basis changes while the intensity stays fixed.
        p.field[5, 0, :] = p.field[5, 0, ::-1].copy()
        r = analyze(p, exclusion_deg=15, targets=[(0, 14)])
        self.assertTrue(r["unique_sample_maximum"])
        self.assertEqual(r["main"]["theta_deg"], 0.)
        self.assertEqual(r["competitor"]["theta_deg"], 180.)
        self.assertAlmostEqual(r["competitor"]["offset_from_peak_deg"], 180.)
        p.field[3, -1] *= 2
        with self.assertRaises(ValueError):
            analyze(p, exclusion_deg=15)

    def test_exclusion_uses_spherical_distance_and_is_strict(self):
        p = pattern([(30, 0, 3.), (30, 180, 2.), (150, 30, 1.)])
        self.assertAlmostEqual(analyze(p, exclusion_deg=59)["competitor"]["offset_from_peak_deg"], 60.)
        self.assertEqual(analyze(p, exclusion_deg=60)["competitor"]["theta_deg"], 150.)

    def test_connected_plateau_and_flat_shoulder(self):
        p = pattern([(90, 0, 3.), (90, 330, 3.), (90, 30, 2.),
                     (90, 60, 2.), (90, 90, 2.), (90, 180, 1.)])
        r = analyze(p, exclusion_deg=20)
        self.assertEqual(r["main"]["tied_samples"], 2)
        self.assertFalse(r["unique_sample_maximum"])
        self.assertEqual(r["local_maximum_regions"], 2)
        self.assertEqual(r["competitor"]["phi_deg"], 180.)

    def test_ties_and_flat_sphere(self):
        r = analyze(pattern([(60, 0, 2.), (120, 180, 2.)]), exclusion_deg=50.)
        self.assertFalse(r["unique_sample_maximum"])
        self.assertEqual(r["margin_db"], 0.)
        u = analyze(pattern(background=1.), exclusion_deg=30)
        self.assertEqual(u["maximum_sample_count"], 12*5+2)
        self.assertIsNone(u["competitor"])
        self.assertIsNone(u["margin_db"])

    def test_synthesis_requires_its_own_incident_power(self):
        p = pattern([(60, 0, 1.)])
        for options in ({"field": p.field}, {"incident_w": 1.}):
            with self.assertRaises(ValueError):
                analyze(p, exclusion_deg=15, **options)
        rotated = p.field[:, :, ::-1]
        r = analyze(p, exclusion_deg=15, field=rotated*2, incident_w=4.)
        self.assertAlmostEqual(r["main"]["gain"], 1.)
        self.assertEqual(r["source"], "synthesized")
        self.assertIsNone(r["margin_db"])

    def test_reject_bad_values_and_off_grid_angles(self):
        p = pattern([(90, 0, 1.)])
        for bad in (pattern(), replace(p, incident_w=0.), replace(p, field=p.field[:-1]),
                    replace(p, theta_deg=p.theta_deg[::-1]), replace(p, frequency_hz=float("nan"))):
            with self.assertRaises(ValueError):
                analyze(bad, exclusion_deg=10)
        for a in (-1., 180., float("nan")):
            with self.assertRaises(ValueError):
                analyze(p, exclusion_deg=a)
        for t in ((1., 0.), (-30., 0.), (90., 45.), (30., 390.)):
            with self.assertRaises(ValueError):
                analyze(p, exclusion_deg=10, targets=[t])
        p.field[-1, 3] *= -1
        with self.assertRaises(ValueError):
            analyze(p, exclusion_deg=10)
