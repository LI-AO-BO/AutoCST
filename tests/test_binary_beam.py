"""Compare the projection algorithm with independent exhaustive binary searches."""
from itertools import product
import random
import unittest

from autocst.binary_beam import choose_binary


class TestBinaryBeam(unittest.TestCase):
    def verify(self, options, direct=0j):
        bits, field = choose_binary(options, direct=direct)
        self.assertTrue(set(bits) <= {0, 1})
        self.assertEqual(len(bits), len(options))
        expected = max(abs(direct + sum(selected)) for selected in product(*options))
        self.assertAlmostEqual(abs(field), expected, places=11)
        self.assertAlmostEqual(field, direct + sum(p[b] for p, b in zip(options, bits)), places=11)
        return bits

    def test_brute_force(self):
        rng = random.Random(917)
        def sample():
            return complex(rng.uniform(-2, 2), rng.uniform(-2, 2))
        for n in range(1, 10):
            for _ in range(5):
                pairs = [(sample(), sample()) for _ in range(n)]
                self.verify(pairs)
                self.verify(pairs, sample())

    def test_ties_and_constant_terms(self):
        self.assertEqual(self.verify([(0, 0), (1j, 1j), (2, 2)]), (0, 0, 0))
        self.assertEqual(self.verify([(1, -1)] * 8), (0,) * 8)
        self.assertEqual(self.verify([(1, -1)] * 8, -3j-1), (1,) * 8)
        self.verify([(-1, 1), (1j, -1j), (-2j, 2j), (1j, 0), (1, 0), (0, 0)])
        self.verify([(1j, 1j-1.e-14), (.5+1j, 1.8-2j), (0, 2)])

    def test_reject_invalid(self):
        for pairs in ([], [(0, False)], [(0, 1, 2)], [(0, "1j")],
                      [(0, float("nan"))], [(0, complex(0, float("inf")))]):
            with self.assertRaises(ValueError):
                choose_binary(pairs)
        with self.assertRaises(ValueError):
            choose_binary([(0, 1)], direct=None)


if __name__ == "__main__":
    unittest.main()
