"""Named sessions only hold an explicit process identity. No GUI is launched here."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autocst import session
from autocst.__main__ import main

RECEIPT = {"connected": True, "cst_pid": 67, "cst_creation_time": "123456789000000001",
           "open_project_count": 1, "quiet_mode": False, "empty_session": False}


class LocalSessionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.file = self.root / ".autocst" / "session-bench.json"

    @patch("autocst.session.inspect_session", return_value=RECEIPT)
    def test_cli_reprobes_without_promoting_a_busy_session(self, inspect):
        for args in (["67", "--remember", "Bench"], ["--resume", "bench"]):
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(main(["--root", str(self.root), "research", "session", *args]), 0)
            self.assertEqual(json.loads(stream.getvalue()), RECEIPT)
        inspect.assert_called_with(67, RECEIPT["cst_creation_time"])
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")),
                         {"cst_pid": 67, "cst_creation_time": RECEIPT["cst_creation_time"]})
        self.assertEqual(list(self.file.parent.iterdir()), [self.file])

    @patch("autocst.session.inspect_session", return_value=RECEIPT)
    def test_idempotent_binding_cannot_silently_select_another_process(self, inspect):
        for _ in range(2):
            session.local_session(self.root, 67, remember="bench")
        data = self.file.read_bytes()
        inspect.return_value = dict(RECEIPT, cst_creation_time="123456789000000002")
        with self.assertRaises(FileExistsError):
            session.local_session(self.root, 67, remember="bench")
        self.assertEqual(self.file.read_bytes(), data)
        inspect.side_effect = RuntimeError("reused")
        with self.assertRaisesRegex(RuntimeError, "reused"):
            session.local_session(self.root, resume="bench")
        inspect.assert_called_with(67, RECEIPT["cst_creation_time"])

    @patch("autocst.session.inspect_session")
    def test_no_fallback_on_invalid_missing_or_incomplete_record(self, inspect):
        for name in ("../other", r"a\b", ".", "x:ads", "x" * 49, ""):
            with self.assertRaises(ValueError):
                session.local_session(self.root, 67, remember=name)
        with self.assertRaises(FileNotFoundError):
            session.local_session(self.root, resume="bench")
        self.file.parent.mkdir()
        for bad in ({}, {"cst_pid": True, "cst_creation_time": "123"},
                    {"cst_pid": 67, "cst_creation_time": 123456789000000001},
                    {"cst_pid": 67, "cst_creation_time": "no"}):
            self.file.write_text(json.dumps(bad), encoding="utf-8")
            with self.assertRaises(ValueError):
                session.local_session(self.root, resume="bench")
        inspect.assert_not_called()

    @patch("autocst.session.inspect_session", side_effect=RuntimeError("busy"))
    def test_failed_probe_leaves_no_binding(self, inspect):
        with self.assertRaisesRegex(RuntimeError, "busy"):
            session.local_session(self.root, 67, remember="bench")
        self.assertFalse(self.file.exists())

    @patch("autocst.session.inspect_session")
    def test_no_ambiguous_inputs(self, inspect):
        for args in [{}, dict(pid=67, resume="bench"), dict(pid=67, preflight=True),
                     dict(preflight=True, remember="bench"), dict(resume="bench", creation_time="42")]:
            with self.assertRaises(ValueError):
                session.local_session(self.root, **args)
        inspect.assert_not_called()

    @patch("autocst.session.inspect_session")
    def test_preflight_is_read_only_and_does_not_return_paths(self, inspect):
        with patch("autocst.config.find_cst", return_value=None):
            self.assertFalse(session.local_session(self.root, preflight=True)["installed"])
        exe = self.root / "AMD64" / "CST DESIGN ENVIRONMENT_AMD64.exe"
        exe.parent.mkdir()
        exe.touch()
        result = dict(executable=str(exe), source="reg", administrator_required=True, checked=True,
                      worker_elevated=False, blocked=True)
        with patch("autocst.config.find_cst", return_value=self.root), \
                patch("autocst.cst_backend.launch_permission_diagnostic", return_value=result):
            report = session.local_session(self.root, preflight=True)
        self.assertTrue(report["installed"] and report["blocked"] and report["checked"])
        self.assertFalse(report["solver_checked"] or report["license_checked"])
        self.assertNotIn(str(exe), str(report))
        self.assertNotIn("source", report)
        self.assertFalse(self.file.parent.exists())
        inspect.assert_not_called()
