"""Analytic Cartesian dipoles and signed terminal permutations."""
from dataclasses import replace
import math
import unittest

import numpy as np

from autocst.farfield import Pattern
from autocst.mirror_check import field_mirror_residual, terminal_mirror_residual


def dipole(x=1., y=0.):
    phi, theta = np.linspace(0., 360., 73), np.linspace(0., 180., 37)
    p, t = np.radians(phi[:, None]), np.radians(theta[None, :])
    f = np.empty((len(phi), len(theta), 2), complex)
    f[..., 0] = np.cos(t)*(x*np.cos(p)+y*np.sin(p))
    f[..., 1] = -x*np.sin(p)+y*np.cos(p)
    return Pattern("synthetic", (0., 0., .1), 2e9, 1., 1., 1., phi, theta, f)


class MirrorTests(unittest.TestCase):
    def test_signs_and_orientation(self):
        f = terminal_mirror_residual
        self.assertEqual(f([1j, 1j], [1, 0], [-1, -1], source_sign=-1), 0.)
        self.assertEqual(f([1j, 1j], [1, 0], [1, 1], source_sign=-1), 1.)
        self.assertAlmostEqual(f([1, 1j, 1], [0, 2, 1], [1, 1, 1], source_sign=1), 1/math.sqrt(3.))
        expected = 1/math.sqrt(2.)
        for scale in (1.e-300, 1., 1.e300):
            self.assertAlmostEqual(f([scale, 0], [1, 0], [1, 1], source_sign=1), expected)

    def test_cartesian_source_components(self):
        f = field_mirror_residual
        for normal, sign in (("x", -1), ("y", 1)):
            self.assertLess(f(dipole(), normal=normal, source_sign=sign), 1.e-12)
            self.assertLess(f(dipole(0, 1j), normal=normal, source_sign=-sign), 1.e-12)
            self.assertAlmostEqual(f(dipole(), normal=normal, source_sign=-sign), 1.)
            self.assertAlmostEqual(f(dipole(3, 4j), normal=normal, source_sign=sign), .8)
            self.assertAlmostEqual(f(dipole(3, 4j), normal=normal, source_sign=-sign), .6)

    def test_missing_or_inconsistent_samples(self):
        for v, p, s in [([1.], [1], [1]), ([0], [0], [1]), ([np.inf], [0], [1]), ([1], [-1], [1]),
                        ([1, 2], [1, 0], [-1, 1]), ([1, 2], [0, 0], [1, 1]), ([1], [0.], [1]),
                        ([1], [0], [True]), ([1], [0], [0]), ([1], [0], []),
                        ([1, 2, 3], [1, 2, 0], [1, 1, 1])]:
            with self.assertRaises(ValueError):
                terminal_mirror_residual(v, p, s, source_sign=1)
        a = dipole()
        for p in [replace(a, position_m=(.1, 0., .1)), replace(a, phi_deg=a.phi_deg+1),
                  replace(a, phi_deg=np.linspace(0., 360., 72), field=a.field[:-1]),
                  replace(a, field=a.field*0), replace(a, field=a.field[:, :, :1])]:
            with self.assertRaises(ValueError):
                field_mirror_residual(p, normal="x", source_sign=-1)
        for sign in (0, True, 2, "-1"):
            with self.assertRaises(ValueError):
                field_mirror_residual(a, normal="y", source_sign=sign)
        with self.assertRaises(ValueError):
            field_mirror_residual(a, normal="z", source_sign=1)


if __name__ == "__main__":
    unittest.main()
