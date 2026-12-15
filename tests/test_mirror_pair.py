"""Unrelated synthetic dipoles and reordered complex measurements."""
from dataclasses import replace
import math
import unittest

import numpy as np

from autocst.farfield import Pattern
from autocst.mirror_check import field_mirror_residual, terminal_mirror_residual
from autocst.mirror_pair import compare_reflected_pair


def dipole(x, y, incident=1.):
    phi, theta = np.linspace(0., 360., 49), np.linspace(0., 180., 25)
    az, el = np.radians(phi[:, None]), np.radians(theta[None, :])
    f = np.empty((len(phi), len(theta), 2), complex)
    f[..., 0] = np.cos(el)*(x*np.cos(az)+y*np.sin(az))
    f[..., 1] = -x*np.sin(az)+y*np.cos(az)
    return Pattern("synthetic", (0., 0., .2), 3.e9, .2, .3, incident, phi, theta, f)


def pair(**updates):
    args = dict(first=dipole(2., 1j), second=dipole(2., -1j),
                voltage_first_v=[1., 3j], voltage_second_v=[3j, 1.],
                partner=[1, 0], orientation=[1, 1], normal="y", source_sign=1,
                phase_first_deg=0., phase_second_deg=0.)
    return compare_reflected_pair(**{**args, **updates})


class PairedMirrors(unittest.TestCase):
    def test_different_incident_amplitudes_and_phases(self):
        for normal, sign in (("x", -1), ("y", 1)):
            q = pair(normal=normal, source_sign=sign, second=dipole(4j, 2., 4.),
                     voltage_first_v=[2j, -3., 1.], voltage_second_v=sign*2j*np.array([-3., -1., -2j]),
                     partner=[2, 0, 1], orientation=[-1, 1, -1], phase_second_deg=90.)
            self.assertEqual(q.terminals, 3)
            self.assertLess(max(q.field_residual, q.voltage_residual), 1.e-12)

    def test_polarity_and_phase_are_not_fitted(self):
        for options, expected in ((dict(source_sign=-1), 1.),
                                  (dict(phase_first_deg=90.), math.sqrt(.5))):
            q = pair(**options)
            self.assertAlmostEqual(q.field_residual, expected)
            self.assertAlmostEqual(q.voltage_residual, expected)
        q = pair(orientation=[-1, 1])
        self.assertAlmostEqual(q.voltage_residual, 1/math.sqrt(10))
        self.assertLess(q.field_residual, 1.e-12)

    def test_one_state_agrees_with_self_mirror(self):
        f = dipole(2., 1j)
        q = pair(second=f, voltage_second_v=[1., 3j])
        self.assertAlmostEqual(q.field_residual, field_mirror_residual(f, normal="y", source_sign=1))
        self.assertAlmostEqual(q.voltage_residual, terminal_mirror_residual(
            [1., 3j], [1, 0], [1, 1], source_sign=1))
        self.assertAlmostEqual(q.field_residual, 1/math.sqrt(5))

    def test_symmetric_norm_and_large_scales(self):
        for scale in (1.e-310, 1., 1.e300):
            q = pair(voltage_first_v=[scale, 0.], voltage_second_v=[0., 2.*scale],
                     second=dipole(4., -2j))
            self.assertAlmostEqual(q.voltage_residual, 1/math.sqrt(10))
            self.assertAlmostEqual(q.field_residual, 1/math.sqrt(10))

    def test_reject_inconsistent_or_missing_channels(self):
        f = dipole(2., 1j)
        g = replace(f, position_m=(0., .5, .2))
        broken = f.field.copy()
        broken[-1] *= -1
        for values in (dict(partner=[1, 1]), dict(partner=[0., 1.]), dict(orientation=[1, 2]),
                       dict(orientation=[True, True]), dict(voltage_first_v=[1.]),
                       dict(voltage_second_v=[np.inf, 1.]), dict(normal="z"), dict(source_sign=True),
                       dict(voltage_first_v=[0., 0.], voltage_second_v=[0., 0.]),
                       dict(phase_second_deg=np.nan), dict(first=g, second=g), dict(first=g),
                       dict(second=replace(f, frequency_hz=1.e9)),
                       dict(second=replace(f, field=f.field[..., :1])),
                       dict(second=replace(f, field=broken)), dict(second=dipole(0., 0.)),
                       dict(second=replace(f, incident_w=0.))):
            with self.subTest(keys=tuple(values.keys())):
                with self.assertRaises(ValueError):
                    pair(**values)


if __name__ == "__main__":
    unittest.main()
