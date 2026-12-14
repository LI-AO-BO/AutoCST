"""The response test separates amplitude, complex-phase drift and data validity."""
import cmath
import copy
import unittest
from pathlib import Path
from unittest.mock import patch

from autocst.models import C0
from integration.compare_cells import compare, observation


def example():
    def row(idx, z):
        return {"run_id": str(idx), "geometry": {"period_mm": 14}, "frequency_ghz": 10.,
                "stimulated_w": .5, "divisions": 6 if idx < 2 else 12,
                "admittance_s": [.01, .02*(idx % 2)], "co": [z.real, z.imag],
                "source_checks_passed": True}
    phase = cmath.exp(.02j)
    return [row(0, .9), row(1, .85)], [row(2, .901*phase), row(3, .849*phase)]


class ComparisonTests(unittest.TestCase):
    @staticmethod
    def controls():
        a,b = example()
        for item in a+b:
            item["geometry"].update(air_height_mm=12, floquet_modes=8)
        repeat = [dict(copy.deepcopy(x),run_id="r"+x["run_id"]) for x in a]
        air = dict(copy.deepcopy(a[0]),run_id="air")
        air["geometry"]["air_height_mm"] = 18
        modes = dict(copy.deepcopy(a[0]),run_id="modes")
        modes["geometry"]["floquet_modes"] = 12
        return a,b,dict(repeat=repeat, air=air, modes=modes)

    def test_supplied_controls_can_reject_a_mesh_only_pass(self):
        for name in ("air", "modes", "repeat"):
            a,b,extra=self.controls()
            row = extra[name][1] if name=="repeat" else extra[name]
            row["co"] = [.71,0]
            result=compare(a,b,2,**extra)
            self.assertEqual(len(result["control_ids"]),4)
            for key in ("complex_reflection","co_power_fraction"):
                self.assertGreater(result[key]["mesh_only_ratio"],2)
                self.assertFalse(result[key]["eligible"])
                self.assertLess(result[key]["ratio"],1)

    def test_reject_wrong_control_identity_or_second_change(self):
        for key,value in (("divisions",4), ("frequency_ghz",8), ("stimulated_w",2),
                          ("admittance_s",[.002,0]),("co",[0,float("nan")]),("run_id","2")):
            a,b,e=self.controls()
            e["modes"][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(a,b,1,**e)
        for key,value in (("air_height_mm",10),("air_height_mm",12),("period_mm",18)):
            a,b,e=self.controls()
            e["air"]["geometry"][key]=value
            with self.subTest(key=key), self.assertRaises(ValueError):
                compare(a,b,1,**e)
        a,b,e=self.controls()
        with self.assertRaises(ValueError):
            compare(a,b,1,repeat=e["repeat"][::-1])
        with self.assertRaises(ValueError):
            compare(a,b,1,repeat=e["repeat"][:1])

    def test_relative_phasor_and_wrapped_angle_across_cut(self):
        a,b,e=self.controls()
        a[0].update(co=[-.8,.01],v_surface_v=[0,2])
        e["air"].update(co=[-.8,-.01],v_surface_v=[.02,2])
        change=compare(a,b,2,**e)["changes"]["air_a"]
        self.assertLess(change["phase_deg"],2)
        self.assertAlmostEqual(change["v_surface_v_relative_change"],.01)
        self.assertIsNone(change["i_surface_a_relative_change"])
        e["air"].update(co=[.01,0])
        self.assertIsNone(compare(a,b,2,**e)["changes"]["air_a"]["phase_deg"])

    def test_failed_repeat_blocks_both_outputs(self):
        a,b,e=self.controls()
        e["repeat"][1]["source_checks_passed"]=False
        result=compare(a,b,1,repeat=e["repeat"])
        self.assertFalse(result["source_checks_passed"])
        self.assertFalse(result["complex_reflection"]["eligible"])
        self.assertFalse(result["co_power_fraction"]["eligible"])

    @patch("integration.compare_cells.ResearchService")
    @patch("integration.compare_cells.audit")
    def test_translate_terminal_only_once_for_quarter_wavelength(self, audit, service):
        p={"gap_mesh_divisions":7,"air_height_mm":C0/4e7}
        service.return_value.store.run.return_value={"job":{"parameters":p}}
        audit.return_value=dict(native_plane="port",project_sha256="x",co_surface=[.5,.1],
            terminal={"v_native_v":[1,0],"i_native_a":[0,2],"y_spec_s":[0,2]},
            frequency_ghz=10.,stimulated_w=1.,passed=True)
        row=observation(Path("."),"a",10.)
        self.assertAlmostEqual(complex(*row["v_surface_v"]),1j)
        self.assertAlmostEqual(complex(*row["i_surface_a"]),-2)
        self.assertEqual(row["co"],[.5,.1])
        audit.return_value["native_plane"]="surface"
        self.assertNotIn("v_surface_v",observation(Path("."),"a",10.))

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
