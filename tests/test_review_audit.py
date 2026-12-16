"""Synthetic review receipts, no CST installation needed."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest

from autocst.review_audit import audit_review


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReviewTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name).resolve()
        self.src, self.view = root/("a"*32), root/("b"*12)
        (self.src/"project/Result").mkdir(parents=True)
        (self.src/"project.cst").write_bytes(b"project")
        (self.src/"project/Result/3d.slim").write_bytes(b"mesh")
        (self.src/"project/data.bin").write_bytes(b"data")
        shutil.copytree(self.src, self.view)
        self.meta = dict(run_id=self.src.name, review_id=self.view.name,
                         project_sha256=sha(b"project"), mesh_sha256=sha(b"mesh"),
                         columns=[2], sources=[1, 2], monitor="Test", step_deg=1)
        (self.view/"review_input.json").write_text(json.dumps(self.meta))
        self.meta.update(farfields={"2": {"sha256": sha(b"export")}}, kept_open=False)
        self.write_receipt()
        (self.view/"port-2.ffs").write_bytes(b"export")

    def write_receipt(self):
        (self.view/"review.json").write_text(json.dumps(self.meta))

    def scan(self, **options):
        return audit_review(self.src, self.view, **options)

    def test_preserves_unique_data_and_inputs(self):
        (self.view/"project/own.txt").write_bytes(b"unique")
        (self.view/"project/data.bin").write_bytes(b"diff")
        result = {r.relative: r.status for r in self.scan()}
        self.assertEqual(result, {"project.cst": "duplicate", "project/Result/3d.slim": "duplicate",
                                  "project/data.bin": "changed", "project/own.txt": "additional"})
        self.assertEqual((self.src/"project/data.bin").read_bytes(), b"data")
        self.assertEqual((self.view/"project/data.bin").read_bytes(), b"diff")

    def test_verify_absent_duplicate_against_source(self):
        manifest = {q.relative: q.sha256 for q in self.scan()}
        (self.view/"project.cst").unlink()
        with self.assertRaises(ValueError):
            self.scan()
        r = {q.relative: q for q in self.scan(expected=manifest)}
        self.assertEqual(r["project.cst"].status, "source_only")
        self.assertEqual(r["project.cst"].size, 7)
        (self.src/"project/data.bin").write_bytes(b"else")
        with self.assertRaises(ValueError):
            self.scan(expected=manifest)

    def test_review_receipt_fields_must_match(self):
        for change in (dict(kept_open=True), dict(kept_open=0), dict(columns=[1]),
                       dict(step_deg=3), dict(farfields={}), dict(run_id="c"*32)):
            with self.subTest(change=change):
                self.meta = {**self.meta, **change}
                self.write_receipt()
                with self.assertRaises(ValueError):
                    self.scan()
                self.meta = json.loads((self.view/"review_input.json").read_text())
                self.meta.update(kept_open=False, farfields={"2": {"sha256": sha(b"export")}})

    def test_unique_ffs_is_protected(self):
        (self.view/"port-2.ffs").write_bytes(b"edit")
        with self.assertRaisesRegex(ValueError, "Export"):
            self.scan()

    def test_overlapping_projects_and_noncanonical_members(self):
        manifest = {q.relative: q.sha256 for q in self.scan()}
        with self.assertRaises(ValueError):
            audit_review(self.src, self.src/"project")
        for key in ("x", "../project.cst", "project/../x", "project//data.bin",
                    "project/data.bin:ads", "project/data.bin.", "project\\data.bin"):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    self.scan(expected={**manifest, key: sha(b"")})

    def test_hard_links_do_not_count_as_duplicates(self):
        file = self.view/"project/data.bin"
        file.unlink()
        try:
            os.link(self.src/"project/data.bin", file)
        except OSError as exc:
            self.skipTest(str(exc))
        self.assertEqual({r.relative: r.status for r in self.scan()}["project/data.bin"], "linked")

    def test_bad_mesh_rejected_even_with_valid_project(self):
        (self.view/"project/Result/3d.slim").write_bytes(b"wrong mesh")
        with self.assertRaisesRegex(ValueError, "mesh"):
            self.scan()


if __name__ == "__main__":
    unittest.main()
