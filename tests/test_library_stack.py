# [Project Name] AutoCST
# [File Name] test_library_stack.py
# [Author] Codex
# [Last Updated] 2026-12-15
# [Purpose/Description] Exercise the lossy PCB recipe and power audit without starting CST.
from __future__ import annotations

import cmath
import csv
import json
import math
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from autocst.library_stack import read_stack, BOARD, COPPER, AIR, PROFILE
from autocst.native_sweep import plan, analyze


def make_cards(folder):
    # Deliberately minimal invented fixtures, with unrelated entries that must not execute.
    for name, body in (
        (BOARD, '.Type "Normal"\n.Epsilon "2.2"\n.Kappa "0"\n.TanD "9e-4"\n'
                '.TanDGiven "True"\n.TanDModel "ConstTanD"\n.TanDFreq "10"\n'),
        (AIR, '.Type "Normal"\n.Epsilon "1.00059"\n.Kappa "0"\n.TanD "0"\n.TanDGiven "False"\n'),
        (COPPER, '.Type "Lossy metal"\n.Kappa "58000000"\n'),
    ):
        raw = ('[Definition]\n.FrqType "static"\n.Type "Normal"\n.Kappa "10"\n'
               '.FrqType "all"\n.SetMaterialUnit "GHz", "mm"\n.Mu "1"\n' +
               body + '.Unexpected "untrusted_text"\n.Create\n[Type]\n')
        (folder/(name+".mtd")).write_text(raw,encoding="ascii")


class Stored:
    def __init__(self, recipe, *, wrong=False, negative=False):
        self.params = recipe["job"]["parameters"]
        self.wrong, self.negative = wrong, negative

    def get_tree_items(self):
        return []

    def get_run_ids(self, path, skip_nonparametric=False):
        return [17, 4]

    def get_parameter_combination(self, rid):
        return dict(self.params, load_pf=.2 if rid == 4 else .3)

    def get_result_item(self, path, run_id):
        f = [9.5 + k/10 for k in range(11)]
        c = self.get_parameter_combination(run_id)["load_pf"]
        z = [1/(2j * math.pi * freq * c * 1e-3) for freq in f]
        if "Power" in path:
            powers = {"Power Stimulated": .5, "Power Accepted": .03,
                      "Power Outgoing all Ports": .47, "Loss in Metals": .02,
                      "Loss in Lumped Elements": 0, "Loss in Dielectrics": .01,
                      "Metal loss in "+COPPER: .002 if self.wrong else .02,
                      "Volume loss in "+BOARD: -.01 if self.negative else .01}
            data, unit = [powers[path.split("\\")[-1]]] * len(z), "W"
        elif "Voltages" in path:
            data, unit = z, "Voltage / V"
        elif "Currents" in path:
            data, unit = [1.] * len(z), "Current / A"
        elif "Impedances" in path:
            data, unit = z, "Impedance / Ohm"
        else:
            data, unit = [math.sqrt(.94) if "SZmax(1)" in path else 0.] * len(z), ""
        return SimpleNamespace(treepath=path, run_id=run_id, xlabel="Frequency / GHz",
                               ylabel=unit, get_xdata=lambda:f, get_ydata=lambda:data)


class LibraryStackTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.out = Path(td.name)
        make_cards(self.out)
        self.stack = read_stack(library=self.out)
        examples = Path(__file__).resolve().parents[1] / "examples"
        self.spec = json.loads((examples/"split-patch-experiment.json").read_text(encoding="utf8"))
        self.job = json.loads((examples/"split-patch-job.json").read_text(encoding="utf8"))
        self.job["library_stack"] = PROFILE
        for d in (self.job["parameters"], self.spec["model"]["fixed_parameters"]):
            d.update(deembed_in_post=1, bridge_width_mm=.4, gap_mesh_divisions=8)

    def recipe(self):
        with patch("autocst.native_sweep.read_stack", return_value=self.stack):
            return plan(self.spec,self.job,"load_pf",[.2,.3])

    def test_static_set_and_card_text_are_excluded(self):
        text = self.recipe()["history"]
        self.assertNotIn("untrusted_text",text)
        self.assertNotIn('Material "PEC"',text)
        self.assertNotIn('"Vacuum"',text)
        self.assertEqual(text.count('.Material "'+COPPER+'"'),3)
        self.assertEqual(text.count("Solid.GetMaterialNameForShape"),5)
        self.assertEqual(text.count('.Epsilon "1.00059"'),2)
        self.assertIn('.TanD "0.0009"',text)
        self.assertIn('.Kappa "58000000"',text)
        self.assertTrue(all(len(card["file_sha256"]) == 64 for card in self.stack.values()))

    def test_bad_profile_and_loss_free_board(self):
        with self.assertRaises(ValueError):
            read_stack("../other",library=self.out)
        card = self.out/(BOARD+".mtd")
        card.write_text(card.read_text().replace("9e-4", "0"))
        with self.assertRaises(ValueError):
            read_stack(library=self.out)

    def test_contract_must_match(self):
        for d in (self.job["parameters"], self.spec["model"]["fixed_parameters"]):
            d["epsilon_r"] = 2.4
        with self.assertRaises(ValueError):
            self.recipe()

    def test_reflected_and_absorbed_power_and_air_reference(self):
        rec = self.recipe()
        report = analyze(Stored(rec),rec,self.out)
        self.assertTrue(report["terminal_and_power_checks"])
        self.assertLess(report["points"][0]["max_power_error"],1e-13)
        with (self.out/"points.csv").open() as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows),22)
        self.assertAlmostEqual(float(rows[0]["p_copper_w"]),.02)
        z = complex(float(rows[0]["co_re"]),float(rows[0]["co_im"]))
        ref = math.sqrt(.94)*cmath.exp(4j*math.pi*9.5e9*.012*math.sqrt(1.00059)/299792458)
        self.assertLess(abs(z-ref),1e-12)

    def test_inconsistent_partitions_fail(self):
        rec = self.recipe()
        self.assertFalse(analyze(Stored(rec,wrong=True),rec,self.out)["terminal_and_power_checks"])

    def test_negative_passive_power_is_rejected(self):
        rec = self.recipe()
        with self.assertRaises(ValueError):
            analyze(Stored(rec,negative=True),rec,self.out)


if __name__ == "__main__":
    unittest.main()
