"""Portable session checks. The real CST adapter is replaced by a test double."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from autocst import session
from autocst.research_service import ResearchService

IDENTITY = {"pid": 42, "alive": True, "creation_time": "123456789000000000"}
RECEIPT = {"connected": True, "cst_pid": 42, "cst_creation_time": IDENTITY["creation_time"]}


class SessionTests(unittest.TestCase):
    @patch("autocst.session.get_process_identity", return_value=IDENTITY)
    @patch("autocst.research_backend._load_cst")
    def test_inspection_does_not_expose_or_touch_projects(self, load, identity):
        interface, results = Mock(), Mock()
        load.return_value = (None, interface, results)
        de = interface.DesignEnvironment.connect.return_value
        de.pid.return_value = 42
        de.is_connected.return_value = True
        de.list_open_projects.return_value = ["private.cst"]
        results.get_version_info.return_value = {}
        report = session._inspect(42, IDENTITY["creation_time"])
        self.assertEqual(report["open_project_count"], 1)
        self.assertFalse(report["empty_session"])
        self.assertNotIn("private", json.dumps(report))
        interface.DesignEnvironment.connect.assert_called_once_with(42)
        for method in (de.close, de.set_quiet_mode, de.get_open_project, de.new_mws):
            method.assert_not_called()

    @patch("autocst.session.get_process_identity", return_value=IDENTITY)
    @patch("autocst.session.subprocess.run")
    def test_native_diagnostics_do_not_corrupt_receipt(self, child, identity):
        payload = b"AUTOCST " + json.dumps(RECEIPT).encode() + b"\n"
        child.return_value = Mock(stdout=b"native\n" + payload + b"diagnostic\n", returncode=0)
        self.assertEqual(session.inspect_session(42), RECEIPT)
        child.return_value.stdout = payload + payload
        with self.assertRaisesRegex(RuntimeError, "no valid receipt"):
            session.inspect_session(42)

    @patch("autocst.session.get_process_identity", return_value=IDENTITY)
    @patch("autocst.session.subprocess.run")
    def test_timeout_or_stale_pid_cannot_select_another_process(self, child, identity):
        with self.assertRaisesRegex(RuntimeError, "reused"):
            session.inspect_session(42, "old")
        child.assert_not_called()
        child.side_effect = subprocess.TimeoutExpired("probe", 1)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            session.inspect_session(42, timeout=1)
        child.assert_called_once()
        self.assertEqual(child.call_args.kwargs["timeout"], 1)

    @patch("autocst.research_service.get_process_identity", return_value=IDENTITY)
    def test_preparation_rejects_reused_pid_before_writing_input(self, identity):
        with tempfile.TemporaryDirectory() as tmp:
            service = ResearchService(Path(tmp))
            experiment = service.create_experiment({"objective": "check dispersion"})
            with self.assertRaisesRegex(ValueError, "creation time"):
                service.prepare_job(experiment["experiment_id"], {
                    "kind": "waveguide", "cst_pid": 42, "cst_creation_time": "old",
                })
            self.assertFalse((service.state / "prepared").exists())
