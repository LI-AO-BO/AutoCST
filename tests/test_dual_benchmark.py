"""The two-lane benchmark must not silently substitute a different reference."""
import json
from pathlib import Path
import tempfile
import unittest

from integration.dual_benchmark import compare, replay_input


class DualBenchmarkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = {"kind": "metasurface", "solve": True, "timeout_seconds": 60,
                    "cst_pid": 10, "cst_creation_time": "retired", "history_text": "frozen",
                    "parameters": {"z_last": 1, "a_first": 2}}
        (self.root / "preparation.json").write_text(json.dumps({"job": self.job}))
        self.source = {"run_directory": str(self.root), "state": "completed",
                       "job": json.loads(json.dumps(self.job, sort_keys=True))}

    def test_replay_restores_order_and_selects_new_identity(self):
        job = replay_input(self.source, 20, "active")
        self.assertEqual(list(job["parameters"]), ["z_last", "a_first"])
        self.assertNotIn("history_text", job)
        self.assertEqual((job["cst_pid"], job["cst_creation_time"]), (20, "active"))

    def test_index_preparation_disagreement_stops_replay(self):
        self.source["job"]["parameters"]["a_first"] = 3
        with self.assertRaisesRegex(ValueError, "disagrees"):
            replay_input(self.source, 20, "active")

    def test_complex_and_grid_comparison_includes_cross_polarization(self):
        a, b = self.root / "a", self.root / "b"
        header = "frequency_ghz,s11_real,s11_imag,cross_real,cross_imag\n"
        for folder in (a, b):
            folder.mkdir()
            (folder / "history.vba").write_bytes(b"fixture")
            (folder / "solver_evidence.json").write_text('{"final_mesh_cells":123}')
            (folder / "reflection.csv").write_text(header + "10,1,0,0,0\n")
        (b / "reflection.csv").write_text(header + "10,1,0,0,0.03\n")
        self.assertAlmostEqual(compare(a, b)["max_complex_delta"], 0.03)
        (b / "reflection.csv").write_text(header + "11,1,0,0,0\n")
        with self.assertRaisesRegex(ValueError, "grids"):
            compare(a, b)
