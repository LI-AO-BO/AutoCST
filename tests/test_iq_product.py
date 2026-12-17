# [Project Name] AutoCST
# [File Name] test_iq_product.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Test interval endpoints, interior extrema and independent direct gridding of an IQ product.
import itertools
import unittest

import numpy as np

from autocst.iq_product import iq_product_interval


def interval(a, b, w=1, x=0., y=0., h=0.):
    return iq_product_interval(a, b, w, first_axis=x, second_axis=y, phase_rad=h)


class ProductTests(unittest.TestCase):
    def test_no_hidden_conjugation(self):
        np.testing.assert_allclose(interval(1j, 3j), [-3, -3])
        np.testing.assert_allclose(interval(1+1j, 3-1j, 2j), [-4, -4])
        np.testing.assert_allclose(interval(0, 0, x=2, y=3), [-12, 12])

    def test_interior_and_wrap(self):
        np.testing.assert_allclose(interval(1, np.exp(.1j), h=.2), [np.cos(.3), 1])
        np.testing.assert_allclose(interval(-1, np.exp(-.1j), h=.2), [-1, -np.cos(.3)])
        np.testing.assert_allclose(interval(2j, 4, h=20), [-8, 8])
        np.testing.assert_allclose(interval(1, 0, 2-3j, y=.5, h=1), [-2.5, 2.5])

    def test_axes_are_added_after_rotation(self):
        a, b, w = .4+.8j, -1+.1j, .6-.7j
        lim = interval(a, b, w, .07, .3, 1.1)
        phases = np.exp(1j*np.linspace(-1.1, 1.1, 12001))
        samples = [((a+complex(i,q)*.07)*(b*phases+complex(j,r)*.3)*w).real
                   for i,q,j,r in itertools.product((-1,1),repeat=4)]
        self.assertLessEqual(lim[0], np.min(samples)+1e-14)
        self.assertGreaterEqual(lim[1], np.max(samples)-1e-14)
        np.testing.assert_allclose(lim, [np.min(samples),np.max(samples)], rtol=0, atol=1e-8)

    def test_broadcast_and_degenerate(self):
        a = np.array([[2+1j], [0]])
        b = np.array([1j, 0, 1])
        lo, hi = interval(a,b,h=[0,1,np.pi])
        self.assertEqual(lo.shape, (2,3))
        np.testing.assert_allclose(lo,[[-1,0,-np.sqrt(5)],[0,0,0]])
        np.testing.assert_allclose(hi,[[-1,0,np.sqrt(5)],[0,0,0]])
        np.testing.assert_allclose(interval(a,b,w=0,x=3,y=4,h=1), 0)

    def test_inputs(self):
        for bad in (np.nan,np.inf,True,[],['2'],None):
            with self.assertRaises(ValueError):
                interval(bad, 1)
        for bad in (-.1, 1j, np.nan, np.inf, False):
            for key in ('x','y','h'):
                with self.assertRaises(ValueError):
                    interval(2,3,**{key:bad})
        with self.assertRaises(ValueError):
            interval([1,2],[1,2,3])
        with self.assertRaises((FloatingPointError, ValueError)):
            interval(1e300,1e300)
