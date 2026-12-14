"""The response test separates amplitude, complex-phase drift and data validity."""
import cmath
import unittest

from integration.compare_cells import compare


def example():
    def row(idx, z):
        return {"run_id": str(idx), "geometry": {"period_mm": 14}, "frequency_ghz": 10.,
                "stimulated_w": .5, "divisions": 6 if idx < 2 else 12,
                "admittance_s": [.01, .02*(idx % 2)], "co": [z.real, z.imag],
                "source_checks_passed": True}
    phase = cmath.exp(.02j)
    return [row(0, .9), row(1, .85)], [row(2, .901*phase), row(3, .849*phase)]


class ComparisonTests(unittest.TestCase):
    def test_power_alone_can_be_resolved(self):
        report = compare(*example(), 6)
        self.assertFalse(report["complex_reflection"]["eligible"])
        self.assertTrue(report["co_power_fraction"]["eligible"])
        self.assertAlmostEqual(report["complex_reflection"]["effects"][0], .05)
        self.assertAlmostEqual(report["complex_reflection"]["effects"][1], .052)

    def test_failed_source_cannot_promote_either_observable(self):
        a, b = example()
        a[0]["source_checks_passed"] = False
        report = compare(a, b, 1)
        self.assertFalse(report["complex_reflection"]["eligible"])
        self.assertFalse(report["co_power_fraction"]["eligible"])

    def test_zero_estimated_floor_is_inconclusive(self):
        a, b = example()
        for u,v in zip(a,b):
            v["co"] = u["co"]
        report = compare(a, b, 6)
        self.assertIsNone(report["complex_reflection"]["ratio"])
        self.assertEqual(report["co_power_fraction"]["status"], "unresolved_floor")

    def test_reject_changes_other_than_grid_and_intended_load(self):
        for key, value in (("geometry", {}), ("frequency_ghz", 8), ("stimulated_w", 1),
                           ("divisions", 7), ("run_id", "1"), ("admittance_s", [0, .03])):
            a,b=example()
            b[0][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(a,b,6)
        a,b=example()
        with self.assertRaisesRegex(ValueError, "reversed"):
            compare(a,b[::-1],6)
        for x in (0, -1, float("nan"), True):
            with self.assertRaises(ValueError):
                compare(a,b,x)
