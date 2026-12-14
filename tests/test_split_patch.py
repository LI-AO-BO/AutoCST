"""Template stability, bridge attachment and experiment contracts."""
import hashlib
import cmath
import math
import json
from pathlib import Path
import unittest

from autocst.models import C0
from autocst.research_models import (metasurface_metadata, metasurface_parameters,
                                      normalize_research_job, render_history, surface_reflection)
from autocst.research_service import ResearchService


class SplitPatchTests(unittest.TestCase):
    def setUp(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        self.spec = json.loads((examples / "split-patch-experiment.json").read_text(encoding="utf-8"))
        self.job = json.loads((examples / "split-patch-job.json").read_text(encoding="utf-8"))

    def test_legacy_square_history_is_byte_identical(self):
        history = render_history({"kind": "metasurface"})
        self.assertEqual(hashlib.sha256(history.encode()).hexdigest(),
                         "286b48d1c66eaf033b61b4d15477a90d3ccc0f1cc494b004c765acac8d75f9e4")

    def test_two_patches_and_one_bridge_bound_to_the_contract(self):
        normalized = normalize_research_job(self.job)
        ResearchService.validate_contract({"spec": self.spec}, normalized)
        text = render_history(self.job)
        self.assertIn('.Xrange "-patch_mm/2", "-split_gap_mm/2"', text)
        self.assertIn('.Xrange "split_gap_mm/2", "patch_mm/2"', text)
        self.assertEqual(text.count('.Yrange "-patch_y_mm/2", "patch_y_mm/2"'), 2)
        self.assertNotIn('.Name "patch"', text)
        self.assertIn('SetPolarizationIndependentOfScanAnglePhi 0, True', text)
        self.assertEqual(text.count("With LumpedElement"), 1)
        self.assertNotIn("DiscretePort", text)
        self.assertEqual(text, render_history(normalized))

    def test_open_control_has_no_external_element(self):
        p = {"split_gap_mm": 0.4, "polarization_deg": 90, "floquet_modes": 30}
        text = render_history({"kind": "metasurface", "parameters": p})
        self.assertNotIn("With LumpedElement", text)
        self.assertIn("SetPolarizationIndependentOfScanAnglePhi 90, True", text)
        self.assertIn('.SetNumberOfModesConsidered "30"', text)
        self.assertIn('.SetDialogMaxOrderX "2"', text)
        self.assertEqual(metasurface_metadata(p)["floquet_modes_considered"], 30)

    def test_bad_gap_geometry_or_polarization_rejected(self):
        for extra in ({"split_gap_mm": 0}, {"split_gap_mm": 10}, {"patch_y_mm": 15},
                      {"polarization_deg": 45}, {"floquet_modes": 17}, {"deembed_in_post": 2},
                      {"min_adaptation_passes": 9}, {"max_adaptation_passes": 17}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                metasurface_parameters({"split_gap_mm": 0.4, **extra})
        with self.assertRaises(ValueError):
            metasurface_parameters({"polarization_deg": 90})

    def test_deembedding_is_applied_to_propagating_modes_only_once(self):
        p = {"split_gap_mm": .4, "deembed_in_post": 1,
             "min_adaptation_passes": 7, "max_adaptation_passes": 12}
        text = render_history({"kind": "metasurface", "parameters": p})
        self.assertIn('.SetDistanceToReferencePlane "0"', text)
        self.assertIn('.MinPasses "7"', text)
        self.assertIn('.MaxPasses "12"', text)
        self.assertEqual(metasurface_metadata(p)["native_reference_offset_mm"], 0)
        freqs = [8., 10., 12.]
        reflected = [0.3j, 0.4+0.2j, -0.8j]
        at_port = [v * cmath.exp(-4j * math.pi * f * 1e9 * .012 / C0) for f, v in zip(freqs, reflected)]
        for x, y in zip(surface_reflection(freqs, at_port, 12), reflected):
            self.assertAlmostEqual(x, y)

    def test_reverse_or_off_center_endpoints_rejected(self):
        bridge = self.job["lumped_elements"][0]
        for p in (bridge["point2_mm"], [0.2, 0, 1.2], [0.2, 0.1, 1.2175]):
            bad = {**bridge, "point1_mm": p}
            with self.assertRaises(ValueError):
                normalize_research_job({**self.job, "lumped_elements": [bad]})
        with self.assertRaisesRegex(ValueError, "single centered"):
            normalize_research_job({**self.job, "lumped_elements": [bridge, {**bridge, "name": "extra"}]})

    def test_local_mesh_box_is_air_and_only_a_request(self):
        p = {"split_gap_mm": 0.4, "gap_mesh_divisions": 10}
        text = render_history({"kind": "metasurface", "parameters": p})
        self.assertIn('.Material "Vacuum"', text)
        self.assertIn('Solid.SetMeshStepwidthTet "metasurface:feed_mesh_air"', text)
        self.assertAlmostEqual(metasurface_metadata(p)["requested_gap_max_edge_mm"], 0.04)
        with self.assertRaises(ValueError):
            metasurface_parameters({**p, "gap_mesh_divisions": 2.1})

    def test_optional_frequency_field_monitors_preserve_default(self):
        self.assertNotIn("With Monitor", render_history(self.job))
        self.job["parameters"]["center_field_monitors"] = 1
        history = render_history(self.job)
        self.assertEqual(history.count("With Monitor"), 2)
        self.assertEqual(history.count('.Frequency "(fmin_ghz+fmax_ghz)/2"'), 2)
        for key in ("Efield", "Hfield"):
            self.assertIn(f'.FieldType "{key}"', history)
        parameters = {"split_gap_mm": .4, "center_field_monitors": 1}
        self.assertEqual(metasurface_metadata(parameters)["requested_field_monitors"]["frequency_ghz"], 10)
        with self.assertRaises(ValueError):
            metasurface_parameters({**parameters, "center_field_monitors": 2})

    def test_face_requires_declared_width_and_verified_terminals(self):
        self.job["parameters"]["bridge_width_mm"] = .5
        request = normalize_research_job(self.job)
        with self.assertRaisesRegex(ValueError, "bridge_width_mm"):
            ResearchService.validate_contract({"spec": self.spec}, request)
        self.spec["model"]["fixed_parameters"]["bridge_width_mm"] = .5
        ResearchService.validate_contract({"spec": self.spec}, request)
        text = render_history(self.job)
        self.assertEqual(text.count("With LumpedFaceElement"), 1)
        self.assertEqual(text.count("Pick.ClearAllPicks"), 2)
        self.assertNotIn(".SetRadius", text)
        edges = [list(map(float, line[13:].split(","))) for line in text.splitlines()
                 if line.startswith("Pick.AddEdge ")]
        self.assertEqual(len(edges), 2)
        for edge, x in zip(edges, (.2, -.2)):
            self.assertEqual(len(edge), 6)
            for got, expected in zip(edge, [x, -.25, 1.2175, x, .25, 1.2175]):
                self.assertAlmostEqual(got, expected)
        self.assertIn('.SetP1 "True"', text)
        self.assertIn('.SetP2 "True"', text)
        self.assertIn('If Not LumpedElement.GetProperties("Bridge"', text)
        self.assertIn('LumpedElement.GetCoordinates("Bridge"', text)
        self.assertEqual(render_history(request), text)
        info = metasurface_metadata({"split_gap_mm": .4, "bridge_width_mm": .5})
        self.assertEqual(info["requested_bridge_width_mm"], .5)
        self.assertFalse(info["bridge_width_measured"])

    def test_declared_square_cannot_become_a_split_patch(self):
        job = normalize_research_job({"kind": "metasurface", "parameters": {"split_gap_mm": .4}})
        with self.assertRaisesRegex(ValueError, "split_gap_mm"):
            ResearchService.validate_contract({"spec": {"model": {"kind": "metasurface"}}}, job)

    def test_missing_load_or_unsupported_width(self):
        for width in (0, -1, 7.1, float("nan"), True):
            with self.subTest(width=width), self.assertRaises(ValueError):
                normalize_research_job({**self.job, "parameters": {**self.job["parameters"],
                                                                   "bridge_width_mm": width}})
        with self.assertRaisesRegex(ValueError, "one split-cell load"):
            normalize_research_job({"kind": "metasurface",
                                    "parameters": {"split_gap_mm": .4, "bridge_width_mm": .5}})
