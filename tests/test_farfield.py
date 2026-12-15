"""FFS syntax, complex sampling and source identity tests. Uses no CST installation."""
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from autocst.farfield import read_ffs, check_powers, Z0_OHM
from integration.view_link import extract


def fixture():
    # Isotropic intensity with two quadrature components, independent of direction.
    header = [
        "// CST Farfield Source File", " // Version:", "3.0", "// Data Type", "Farfield",
        "// #Frequencies", "1", "// Position", ".1 0 -.5", "0 0 1", "1 0 0",
        str(4*math.pi/Z0_OHM), ".4", ".5", "1e9", "5 181", "// >> Phi, Theta, fields",
    ]
    return "\n".join(header+[f"{p} {t} 0 -1 1 0" for p in range(0, 361, 90) for t in range(181)])


class TestFarfield(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.path = Path(self.d.name)/"port.ffs"

    def parse(self, text):
        self.path.write_text(text, encoding="ascii")
        return read_ffs(self.path)

    def test_power_and_complex_grid(self):
        p = self.parse(fixture())
        self.assertEqual(p.position_m, (.1, 0., -.5))
        self.assertEqual(p.field.shape, (5, 181, 2))
        np.testing.assert_equal(p.field[4, 180], [-1j, 1])
        a = p.audit()
        self.assertLess(a["relative_integral_error"], .00003)
        self.assertAlmostEqual(a["sample_max_directivity_dbi"], 0.)
        self.assertAlmostEqual(a["sample_max_realized_gain_dbi"], 10*math.log10(p.radiated_w/.5))
        p.require_same_grid(p)

    def test_lossless_exterior(self):
        p = self.parse(fixture())
        for eps, mu, scale in [(4., 1., 2.), (1., 4., .5), (2.5, 2.5, 1.)]:
            with self.subTest(eps=eps, mu=mu):
                a = p.audit(epsilon_r=eps, mu_r=mu)
                self.assertAlmostEqual(a["wave_impedance_ohm"], Z0_OHM/scale)
                self.assertAlmostEqual(a["integrated_w"], p.audit()["integrated_w"]*scale)
        for x in (False, 0, -1, "2", 1-.1j, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                p.audit(epsilon_r=x)
            with self.assertRaises(ValueError):
                p.intensity(mu_r=x)

    def test_change_of_reference_frame(self):
        p = self.parse(fixture())
        for before, after in ((".1 0 -.5", ".2 0 -.5"), ("1e9", "2e9")):
            with self.assertRaises(ValueError):
                p.require_same_grid(self.parse(fixture().replace(before, after)))

    def test_bad_input(self):
        for before, after in [("3.0", "4.0"), ("Farfield\n", "Nearfield\n"), ("5 181", "5 180"),
                              ("0 0 1\n1 0 0", "0 0 -1\n1 0 0"), ("0 179 0 -1", "0 178 0 -1"),
                              ("360 180 0 -1", "360 180 0 1"), ("90 23 0 -1", "90 23 nan -1"),
                              ("1e9", "0"), (".1 0 -.5", "nan 0 -.5"), ("0 12 0 -1", "0 12 -1")]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                self.parse(fixture().replace(before, after, 1))

    def test_wrong_column_or_frequency(self):
        p = self.parse(fixture())
        power = {"Power Stimulated": [.5, 0], "Power Radiated": [p.radiated_w, 0], "Power Accepted": [.4, 0]}
        check_powers(p, power, 1.)
        with self.assertRaises(ValueError):
            check_powers(p, power, 1.2)
        for key in power:
            with self.subTest(key=key), self.assertRaises(ValueError):
                check_powers(p, {**power, key: [.12, 0]}, 1.)

    def test_export_must_honor_requested_grid(self):
        class Model:
            def __init__(self):
                self.FarfieldPlot = self

            def SelectTreeItem(self, path):
                return path == "a"

            def ASCIIExportAsSource(self, path):
                Path(path).write_text(fixture(), encoding="ascii")

            def __getattr__(self, name):
                return lambda *args: None

        with self.assertRaisesRegex(RuntimeError, "sampling"):
            extract(Model(), "a", self.path, 3)
        with self.assertRaisesRegex(RuntimeError, "select"):
            extract(Model(), "b", self.path, 3)


if __name__ == "__main__":
    unittest.main()
