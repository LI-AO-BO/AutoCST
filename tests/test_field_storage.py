# [Project Name] AutoCST
# [File Name] test_field_storage.py
# [Author] Codex
# [Last Updated] 2026-12-18
# [Purpose/Description] Check manifest scope, immutable bytes, busy files and no-change defaults.
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

from autocst import field_storage as store


class TestFieldStorage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.name = "closed board/Result/FieldSetFile.fsf"
        self.data = self.root / self.name
        self.data.parent.mkdir(parents=True)
        self.raw = b"one deterministic field record\n" * 4800
        self.data.write_bytes(self.raw)
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.plan = self.root / "release.json"
        self.create({self.name: self.digest})

    def create(self, files, state="closed_verified"):
        self.plan.write_text(json.dumps(dict(state=state, files=files)), encoding="utf8")
        self.stamp = hashlib.sha256(self.plan.read_bytes()).hexdigest()

    def records(self, apply=False):
        return list(store.verify(self.root, self.plan, apply_sha256=self.stamp if apply else None))

    def test_read_only(self):
        trace = self.root / "a.ffs"
        trace.write_bytes(self.raw)
        self.create({self.name: self.digest, trace.name: self.digest})
        before = [p.stat() for p in (trace, self.data)]
        result = self.records()
        self.assertEqual(len(result), 2)
        self.assertTrue(all(r["state"] == "verified" and r["manifest_sha256"] == self.stamp for r in result))
        for p, s in zip((trace, self.data), before):
            self.assertEqual(p.read_bytes(), self.raw)
            self.assertEqual(p.stat().st_mtime_ns, s.st_mtime_ns)
            self.assertEqual(getattr(p.stat(), "st_file_attributes", 0), getattr(s, "st_file_attributes", 0))

    def test_no_broadening(self):
        for item in ("../a.ffs", "/a.ffs", "x/../a.ffs", "x//y.ffs", "project.cst",
                     "FieldSetFile.fsf:stream", "NUL.ffs", "H:/x.ffs", "a*.ffs", "a?.ffs",
                     "foo\\x.ffs", "./a.ffs", "x.ffs ", "x /a.ffs", "x.txt", "COM1.ffs"):
            with self.subTest(item=item), self.assertRaises(ValueError):
                self.create({item: self.digest})
                self.records()
        self.create({}, "active")
        with self.assertRaises(ValueError):
            self.records()
        self.plan.write_text('{"state":"active","state":"closed_verified","files":{}}')
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.records()

    def test_mesh_requires_its_own_mode_and_manifest(self):
        name = "closed board/Result/3d.slim"
        mesh = self.root / name
        mesh.write_bytes(self.raw)
        self.create({name: self.digest})
        with self.assertRaises(ValueError):
            self.records()
        with self.assertRaises(ValueError):
            list(store.verify(self.root, self.plan, mesh_only=True))
        self.create({name: self.digest}, state="closed_mesh_verified")
        with self.assertRaises(ValueError):
            self.records()
        with self.assertRaises(TypeError):
            list(store.verify(self.root, self.plan, mesh_only="false"))
        measured = list(store.verify(self.root, self.plan, mesh_only=True))
        self.assertEqual([r["file"] for r in measured], [name])
        self.assertEqual(measured[0]["state"], "verified")
        self.assertEqual(mesh.read_bytes(), self.raw)

    def test_mesh_does_not_expand_to_related_files(self):
        for other in ("3d.slim", "Result/3d.slim", "board/Temp/3d.slim", "board/Result/3do.slim",
                      "board/Result/3d.slim:stream", "board/Result/3d.slim.bak", self.name, "x.ffs"):
            with self.subTest(other=other), self.assertRaises(ValueError):
                self.create({other: self.digest}, state="closed_mesh_verified")
                list(store.verify(self.root, self.plan, mesh_only=True))

    def test_support_is_separate_from_mesh_and_field(self):
        expected = ["3do.slim", "Mesh_Input.Entities2Mesh.tet", "sat.tet", "tetquality.tet"]
        files = {}
        for name in expected:
            p = self.data.parent / name
            p.write_bytes(self.raw)
            files[p.relative_to(self.root).as_posix()] = self.digest
        self.create(files, state="closed_mesh_support_verified")
        records = list(store.verify(self.root, self.plan, mesh_support=True))
        self.assertEqual([r["file"] for r in records], list(files))
        self.assertEqual({r["state"] for r in records}, {"verified"})
        for options in ({}, {"mesh_only": True}, {"mesh_only": True, "mesh_support": True}):
            with self.assertRaises(ValueError):
                list(store.verify(self.root, self.plan, **options))
        with self.assertRaises(TypeError):
            list(store.verify(self.root, self.plan, mesh_support=1))
        self.create(files, state="closed_mesh_verified")
        with self.assertRaises(ValueError):
            list(store.verify(self.root, self.plan, mesh_support=True))

    def test_support_does_not_select_other_outputs(self):
        for key in ("3do.slim", "Result/sat.tet", "case/work/sat.tet", "case/Result/3d.slim",
                    "case/Result/3do.slim:stream", "case/Result/a.tet", "case/Result/sat.tet.bak",
                    "case/Result/Model.db", self.name, "case/project.cst"):
            self.create({key: self.digest}, state="closed_mesh_support_verified")
            with self.subTest(name=key), self.assertRaises(ValueError):
                list(store.verify(self.root, self.plan, mesh_support=True))

    def test_pattern_results_require_explicit_choice(self):
        files = {}
        for name in ("farfield (#0000)_1(1).feh", "TotalFarfield_37.fme"):
            p = self.data.parent / name
            p.write_bytes(self.raw)
            files[p.relative_to(self.root).as_posix()] = self.digest
        self.create(files, "closed_pattern_verified")
        records = list(store.verify(self.root, self.plan, pattern_results=True))
        self.assertEqual(list(files), [r["file"] for r in records])
        self.assertEqual({r["state"] for r in records}, {"verified"})
        for opts in ({}, {"mesh_only": True}, {"mesh_support": True},
                     {"mesh_support": True, "pattern_results": True}):
            with self.assertRaises(ValueError):
                list(store.verify(self.root, self.plan, **opts))
        with self.assertRaises(TypeError):
            list(store.verify(self.root, self.plan, pattern_results=1))
        self.create(files)
        with self.assertRaises(ValueError):
            list(store.verify(self.root, self.plan, pattern_results=True))
        with self.assertRaises(ValueError):
            self.records()

    def test_pattern_labels_are_never_globs_or_directory_exceptions(self):
        label = "farfield (#0000)_1(1).feh"
        for key in (label, "Result/" + label, "(case)/Result/" + label, "a/Temp/" + label,
                    "case/Result/farfield (#0000)_*(1).feh", "case/Result/farfield (#0000)_1(2).feh",
                    "case/Result/farfield (#0001)_1(1).feh", "case/Result/TotalFarfield_0.fme",
                    "case/Result/TotalFarfield_１.fme", "case/Result/TotalFarfield_1.fme:stream",
                    "case/Result/" + label + ".bak", "case/Result/Mesh_Input.Entities2Mesh.tet",
                    "case/Result/Storage.sdb", "case/Result/Model.db", self.name):
            self.create({key: self.digest}, "closed_pattern_verified")
            with self.subTest(key=key), self.assertRaises(ValueError):
                list(store.verify(self.root, self.plan, pattern_results=True))

    def test_wrong_digest_and_changed_plan(self):
        self.plan.write_bytes(self.plan.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "current manifest"):
            self.records(True)
        self.data.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.records()

    def test_reparse_entry_is_rejected_without_opening(self):
        # Exercise the Windows attribute even on hosts without link creation privileges.
        from types import SimpleNamespace
        from unittest.mock import patch

        fake = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        with patch.object(Path, "lstat", return_value=fake), self.assertRaises(ValueError):
            store._plain(self.root, self.name)

    def test_keeps_entire_group_untouched_on_invalid_digest(self):
        other = self.root / "late.ffs"
        other.write_bytes(self.raw)
        self.create({self.name: self.digest, other.name: "0" * 64})
        before = getattr(self.data.stat(), "st_file_attributes", 0)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.records(sys.platform == "win32")
        self.assertEqual(getattr(self.data.stat(), "st_file_attributes", 0), before)
        self.assertEqual(self.data.read_bytes(), self.raw)

    def test_hardlink_refused(self):
        try:
            os.link(self.data, self.root / "clone.ffs")
        except OSError:
            self.skipTest("No hard links on test volume")
        with self.assertRaises(ValueError):
            self.records()

    def test_symlink_refused(self):
        link = self.root / "pointer.ffs"
        try:
            link.symlink_to(self.data)
        except OSError:
            self.skipTest("No symbolic links on test volume")
        self.create({link.name: self.digest})
        with self.assertRaises(ValueError):
            self.records()

    @unittest.skipUnless(sys.platform == "win32", "Windows NTFS only")
    def test_locked_then_verified(self):
        import ctypes
        volume = ctypes.windll.kernel32
        if volume.GetDriveTypeW(str(self.root.anchor)) != 3:
            self.skipTest("Not a local fixed drive")
        fs = ctypes.create_unicode_buffer(64)
        if not volume.GetVolumeInformationW(str(self.root.anchor), None, 0, None, None, None, fs, 64):
            raise ctypes.WinError()
        if fs.value != "NTFS":
            self.skipTest("Not NTFS")
        self.create({self.name: self.digest, "other.cst": self.digest})
        with self.assertRaisesRegex(ValueError, "concrete"):
            self.records(True)
        self.create({self.name: self.digest})
        with self.data.open("rb"), self.assertRaises(OSError):
            self.records(True)
        self.assertIn(self.records(True)[0]["state"], ("compressed", "already_compressed"))
        self.assertTrue(self.data.stat().st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED)
        self.assertEqual(self.records(True)[0]["state"], "already_compressed")
        self.assertEqual(self.data.read_bytes(), self.raw)
        name = "closed board/Result/3d.slim"
        mesh = self.root / name
        mesh.write_bytes(self.raw)
        self.create({name: self.digest}, state="closed_mesh_verified")
        with mesh.open("rb"), self.assertRaises(OSError):
            list(store.verify(self.root, self.plan, mesh_only=True, apply_sha256=self.stamp))
        record = list(store.verify(self.root, self.plan, mesh_only=True, apply_sha256=self.stamp))
        self.assertIn(record[0]["state"], ("compressed", "already_compressed"))
        self.assertTrue(mesh.stat().st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED)
        self.assertEqual(mesh.read_bytes(), self.raw)


if __name__ == "__main__":
    unittest.main()
