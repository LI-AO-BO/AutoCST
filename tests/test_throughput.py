"""Use synthetic records to test the offline local-lane report without solver or license access."""
from pathlib import Path
import hashlib
import json
import tempfile
import unittest

from autocst.throughput import occupancy, logged_span, summarize

LOG = """2025-01-01 16:00:01   Solver started at: 2025-01-01 16:00:01 +0800
2025-01-01 16:00:05   Postprocessing finished.
"""


def time(t):
    return f"2025-01-01T08:00:{t:02d}+00:00"


def write(directory, name, data):
    (directory/(name+".json")).write_text(json.dumps(data), encoding="utf-8")


class TestCost(unittest.TestCase):
    def test_overlaps_and_gaps(self):
        intervals = [(0, 9), (0, 3), (3, 8), (4, 10), (6, 7), (11, 13)]
        result = occupancy(intervals)
        self.assertEqual(result["seconds_by_active"], {"0": 1., "1": 3., "2": 5., "3": 3., "4": 1.})
        self.assertEqual(result["maximum"], 4)
        self.assertEqual(result["parallel_s"], 9.)
        self.assertEqual(result["active_s"], 12.)
        self.assertEqual(occupancy([])["maximum"], 0)
        with self.assertRaises(ValueError):
            occupancy([(2, 1)])

    def test_ambiguous_logs(self):
        self.assertIsNone(logged_span(LOG+LOG))
        self.assertIsNone(logged_span("finished"))
        a, b = logged_span(LOG)
        self.assertEqual(b-a, 4.)
        self.assertEqual(a, logged_span(LOG.replace("16:", "08:").replace("+0800", "+0000"))[0])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        labels = ["source", "failed"]
        ids = ["a"*32, "b"*32]
        write(self.root, "intent", {"labels": labels, "history_sha256": ["c"*64]*2, "utc": time(0), "cpus": 2})
        write(self.root, "submitted", {"runs": dict(zip(labels, ids))})
        cases = []
        for i, label in enumerate(labels):
            case = self.root/label
            case.mkdir()
            write(case, "binding", {"run": ids[i], "history_sha256": "c"*64})
            row = {"run": ids[i], "state": "failed" if i else "completed", "label": label, "phase": "test", "utc": time(7)}
            cases.append(row)
            write(case, "end", row)
        write(self.root, "outcome", {"all_completed": False, "cases": cases, "elapsed_s": 8, "utc": time(8)})
        archive = self.root/labels[0]/".autocst"/"research_runs"/ids[0]
        archive.mkdir(parents=True)
        self.archive = archive
        write(archive, "start_intent", {"operation": "solve_wait", "binding_id": "test", "utc": time(1)})
        write(archive, "start_returned", {"started": True, "completed_native_wait": True,
                                          "binding_id": "test", "utc": time(6)})
        (archive/"solver.log").write_bytes(LOG.encode())
        write(archive, "solver_evidence", {"sha256": hashlib.sha256(LOG.encode()).hexdigest()})
        (self.root/"resources.csv").write_text(
            f"utc,cpu_pct,available_gib\n{time(2)},50,6\n{time(4)},100,4\n", encoding="ascii")

    def test_keeps_failed_receipts(self):
        result = summarize(self.root)
        self.assertEqual(result["completed"], 1)
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["native_wait"]["active_s"], 5)
        self.assertEqual(result["log_span"]["active_s"], 4)
        self.assertEqual(result["completed_per_hour"], 450.)
        self.assertEqual(result["machine"]["cpu_sample_mean_pct"], 75)
        self.assertEqual(result["machine"]["min_available_gib"], 4)

    def test_tampering(self):
        (self.archive/"solver.log").write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "log changed"):
            summarize(self.root)

    def test_inconsistent_binding(self):
        write(self.root/"source", "binding", {"run": "b"*32})
        with self.assertRaisesRegex(ValueError, "binding"):
            summarize(self.root)
