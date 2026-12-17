# [Project Name] AutoCST
# [File Name] test_field_envelope.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Compare generic field bounds with independent coupled wave solves.
import itertools
import unittest

import numpy as np

from autocst.field_envelope import field_envelope


class FieldEnvelopeTests(unittest.TestCase):
    def test_scalar_extrema_with_direct_path(self):
        # Perfect through. At the matched point a real reflection of either sign
        # attains the two amplitude bounds exactly.
        s = [[0, 1], [1, 0]]
        f = [[2, 1], [0, 0]]
        result = field_envelope(s, [25, 50], [.02], [.5], f)
        self.assertEqual(result.max_row_sum, 0)
        self.assertAlmostEqual(result.amplitude_lower, 1.5)
        self.assertAlmostEqual(result.amplitude_upper, 2.5)
        zero = field_envelope(s, [25, 50], [.02], [0], f)
        self.assertEqual(zero.amplitude_lower, zero.amplitude_upper)
        self.assertEqual(zero.amplitude_upper, 2)
        self.assertEqual(field_envelope(s, [25, 50], [.02], [.5],
                                       [[0, 1], [0, 0]]).amplitude_lower, 0)

    def test_independent_wave_solve(self):
        # Synthetic, not reciprocal. Two external ports and two unequal shunts.
        s = np.array([[.03, .15j, .16, -.1j], [.04j, .07, .15j, .17],
                      [.18j, .12, .08, .3j], [.06, -.2j, .21, .13j]])
        z = np.array([25., 60., 75., 40.])
        y = np.array([.012+.002j, .022-.006j])
        g0 = (1-z[2:]*y)/(1+z[2:]*y)
        radius = np.array([.17, .11])
        # Unequal polarizations and more than one angular coordinate.
        f = np.exp(1j*np.arange(48)).reshape(2, 3, 2, 4)
        for drive in (0, 1):
            enc = field_envelope(s, z, y, radius, f, drive=drive)
            self.assertEqual(enc.amplitude_lower.shape, (2, 3))
            self.assertTrue(0 < enc.max_row_sum < 1)
            for pair in itertools.product([0., .5, 1., -1., 1j, -.6+.8j], repeat=2):
                g = g0+radius*pair
                src = np.eye(4, dtype=complex)[:, drive]
                # Solve directly for outgoing loads, including their interactions.
                b = np.linalg.solve(np.eye(2)-s[2:, 2:]*g, s[2:, drive])
                src[2:] = g*b
                field = f @ src
                m = np.linalg.norm(field, axis=-1)
                self.assertTrue(np.all(abs(src[2:]-enc.nominal_incident[2:])
                                       <= enc.load_wave_change_abs+1e-14))
                self.assertTrue(np.all(abs(field-enc.nominal_field) <= enc.field_change_abs+1e-14))
                self.assertTrue(np.all(m >= enc.amplitude_lower-1e-14))
                self.assertTrue(np.all(m <= enc.amplitude_upper+1e-14))

    def test_invalid_or_inconclusive(self):
        s = [[0, .1], [.1, .5]]
        args = (s, [50, 50], [.02])
        f = [[.2, .5], [.3, .8]]
        for radius in ([2], [-.1], [.1j], [np.nan], [.2, .3], [.1, np.inf]):
            with self.assertRaises(ValueError):
                field_envelope(*args, radius, f)
        for port in (True, np.bool_(False), 1, -1, .3):
            with self.assertRaises(ValueError):
                field_envelope(*args, [.1], f, drive=port)
        for field in ([[0, 1]], [0, 1], [[np.inf, 0], [0, 1]], np.empty((0, 2, 2))):
            with self.assertRaises(ValueError):
                field_envelope(*args, [.1], field)
        with self.assertRaisesRegex(ValueError, "contraction"):
            field_envelope(*args, [1.99999999999], f)


if __name__ == "__main__":
    unittest.main()
