"""Synthetic angular samples only. No simulator, data service or project file required."""
import base64
from dataclasses import replace
import json
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from autocst.farfield import Pattern, Z0_OHM
from autocst.sphere_view import compare, render, NULL_GAIN


def source():
    # Deliberately nonuniform axes. Peak in the rear, second local peak in front.
    theta = np.array([0., 15., 65., 90., 135., 145., 180.])
    phi = np.array([0., 35., 145., 250., 300., 360.])
    field = np.zeros((len(phi), len(theta), 2), dtype=complex)
    field[1, 5] = [1., -1j]
    field[3, 2] = [0., 1.]
    field[0, 3] = [.25, 0.]
    field[-1] = field[0]
    field *= math.sqrt(Z0_OHM / (2*math.pi))
    return Pattern("test", (0., 0., 0.), 2e9, .4, .8, 1., phi, theta, field)


def samples(item):
    return np.frombuffer(base64.b64decode(item["centidbi"]), dtype="<i2").reshape(5, 7)


class View(unittest.TestCase):
    def test_seam_axes_two_components_and_each_incident_power(self):
        a = source()
        b = replace(a, incident_w=2.)
        d = compare(a, b, target=(65., 250.), exclusion_deg=20.)
        self.assertEqual(d["theta"], a.theta_deg.tolist())
        self.assertEqual(d["phi"], a.phi_deg[:-1].tolist())
        x, y = d["patterns"]
        self.assertEqual(samples(x)[1, 5], 301)
        self.assertEqual(samples(x)[3, 2], 0)
        self.assertEqual(samples(y)[1, 5], 0)
        self.assertEqual(samples(y)[3, 2], -301)
        self.assertEqual(samples(x)[0, 0], NULL_GAIN)
        self.assertAlmostEqual(x["directions"]["main"]["gain_dbi"], 10*math.log10(2.))
        self.assertEqual(x["directions"]["main"]["theta_deg"], 145.)
        self.assertEqual(y["directions"]["targets"][0]["phi_deg"], 250.)
        self.assertAlmostEqual(x["directions"]["competitor"]["gain"], 1.)
        json.dumps(d, allow_nan=False)

    def test_exterior_limits_zero_and_display_range(self):
        a = source()
        d = compare(a, a, target=(0, 0), epsilon_r=4., exclusion_deg=0., limits=(-2., 1.))
        self.assertEqual(samples(d["patterns"][0])[1, 5], 602)
        self.assertIsNone(d["patterns"][0]["directions"]["targets"][0]["gain_dbi"])
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=10., limits=(2., 1.))
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=10., limits=(-np.inf, 5.))
        a.field[2, 3, 0] = 1.e-20
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=10.)

    def test_ties_and_pole_convention(self):
        a = source()
        a.field[:, 0, 0] = 50.
        a.field[:, -1, 0] = 50.
        a.field[3, 0, 0] *= .999999
        x = compare(a, a, exclusion_deg=30.)["patterns"][0]
        self.assertEqual(x["directions"]["maximum_sample_count"], 2)
        self.assertEqual(len(set(samples(x)[:, 0])), 1)
        self.assertEqual(x["directions"]["margin_db"], 0.)

    def test_coordinate_frequency_grid_and_seam_conflicts(self):
        a = source()
        for b in [replace(a, frequency_hz=3e9), replace(a, position_m=(0., 0., .2)),
                  replace(a, theta_deg=a.theta_deg+.1), replace(a, phi_deg=a.phi_deg+.1)]:
            with self.assertRaises(ValueError):
                compare(a, b, exclusion_deg=5.)
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=5., target=(70., 250.))
        a.theta_deg[3] = 95.
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=5.)
        a.theta_deg[3] = 90.
        a.field[-1, 3] *= 2
        with self.assertRaises(ValueError):
            compare(a, a, exclusion_deg=5.)

    def test_standalone_file_and_exclusive_output(self):
        text = "\n".join(["// CST Farfield Source File", "3.0", "Farfield", "1", "0 0 0", "0 0 1",
                          "1 0 0", ".2", ".4", ".5", "1e9", "5 5"] +
                         [f"{p} {t} 0 1 -1 0" for p in range(0, 361, 90) for t in range(0, 181, 45)])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private-source.ffs"
            path.write_text(text, encoding="ascii")
            out = path.with_suffix(".html")
            render(path, path, out, exclusion_deg=25.)
            html = out.read_text(encoding="utf8")
            self.assertNotIn("private-source", html)
            self.assertNotIn("@@SAMPLES@@", html)
            self.assertNotIn("script src=", html)
            parsed = json.loads(html.split('id="payload">')[1].split("</script>")[0])
            self.assertEqual(len(parsed["patterns"]), 2)
            with self.assertRaises(FileExistsError):
                render(path, path, out, exclusion_deg=25.)
            with self.assertRaises(ValueError):
                render(path, path, path, exclusion_deg=25.)
            self.assertEqual(path.read_text(encoding="ascii"), text)
