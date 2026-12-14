"""Paired log viewer regression. No CST session or browser required."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from integration.watch_pairs import parse_progress, render, snapshot, watch


class WatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.key = "0"*16
        self.group = self.root/".autocst"/"paired"/self.key
        self.group.mkdir(parents=True)
        self.ids = ["a"*32, "b"*32]
        self.run = self.group/"a"/".autocst"/"research_runs"/self.ids[0]
        self.run.mkdir(parents=True)
        self.header = self.group/"pair.json"
        self.header.write_text(json.dumps({"runs":self.ids,"labels":["<b>","private trace"]}))

    def test_incomplete_records_do_not_release_a_lane(self):
        (self.run/"prepared.json").write_text('{"utc":"ok"}')
        (self.run/"start_intent.json").write_text('{"utc":')
        (self.run/"job.json").write_text('{"parameters":{"gap_mesh_divisions":8}}')
        (self.group/"intent.json").write_text('{"lane_workers":1}')
        item=snapshot(self.root,self.key)
        self.assertEqual(item["workers"],1)
        self.assertFalse(item["done"])
        self.assertEqual(item["members"][0]["grid"],"8")
        self.assertEqual(item["members"][0]["level"],"pending")
        self.assertEqual(item["members"][1]["level"],"waiting")
        content=render([item],True)
        self.assertIn('http-equiv="refresh"',content)
        self.assertNotIn("private trace",content)
        self.assertNotIn("<b>",content)

    def test_only_structured_values_reach_html(self):
        lines=("Adaptive mesh refinement pass 2\nNumber of mesh cells : 411\n"
               "Adaptive mesh refinement pass 4\nNumber of mesh cells\t: 804\n"
               "<script>alert(1234)</script>\nCalculation 6 of 9 (Frequency: 2 GHz)")
        self.assertEqual(parse_progress(lines),{"pass":"4","cells":"804","sample":"6 of 9"})
        logs=self.run/"project"/"Result"
        logs.mkdir(parents=True)
        (logs/"Model.log").write_text(lines)
        (self.run/"start_intent.json").write_text('{"utc":"now"}')
        item=snapshot(self.root,self.key)
        rendered=render([item],False)
        self.assertIn("804",rendered)
        self.assertNotIn("<script>",rendered)
        self.assertNotIn("refresh",rendered)

    @patch("integration.watch_pairs.time.sleep")
    def test_terminal_snapshot_stops_with_a_failed_numerical_check(self,sleep):
        rows=[{"run_id":rid,"lane":lane,"state":"completed","numerical_check":i==0}
              for i,(lane,rid) in enumerate(zip("ab",self.ids))]
        (self.group/"outcome.json").write_text(json.dumps({"pair_id":self.key,"lanes":rows}))
        with patch("builtins.print"):
            result=watch(self.root,[self.key],30)
        sleep.assert_not_called()
        self.assertTrue(result[0]["done"])
        self.assertEqual([m["level"] for m in result[0]["members"]],["ok","attention"])
        page,=(self.root/".autocst"/"pair_views").rglob("index.html")
        self.assertNotIn("refresh",page.read_text(encoding="utf-8"))

    def test_reject_swapped_results_and_non_ids(self):
        (self.group/"outcome.json").write_text(json.dumps({"pair_id":self.key,
                  "lanes":[{"run_id":rid,"lane":key} for rid,key in zip(self.ids[::-1],"ab")]}))
        with self.assertRaises(ValueError):
            snapshot(self.root,self.key)
        for key in ("..","", "../"+"a"*13):
            with self.assertRaises(ValueError):
                snapshot(self.root,key)
        for keys,seconds in (([self.key,self.key],2),([],1),([self.key],-1)):
            with self.assertRaises(ValueError):
                watch(self.root,keys,seconds)
        self.header.write_text(json.dumps({"runs":["../foo",self.ids[1]]}))
        with self.assertRaises(ValueError):
            snapshot(self.root,self.key)

    def test_missing_pair_does_not_create_a_job(self):
        missing="b"*16
        item=snapshot(self.root,missing)
        self.assertFalse(item["done"])
        self.assertFalse((self.group.parent/missing).exists())
