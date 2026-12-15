"""Resource and trust boundaries for the local Python lane helper."""
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from autocst.fixtures import coax_job
from autocst.lanes import capacity, dispatch, _check_request
from autocst.research_models import render_history


def example(label="empty", pid=1):
    job=coax_job(sources=[1])
    job.update(cst_pid=pid,cst_creation_time="555555")
    return {"label":label,"reason":"Test a local job","job":job,
            "history_sha256":hashlib.sha256(render_history(job).encode()).hexdigest(),
            "spec":{"objective":{"kind":"probe"},"model":{"kind":"history"},"budgets":{
                "max_runs":1, "max_run_solver_seconds":600, "max_total_solver_seconds":600}}}


class LaneTests(unittest.TestCase):
    def test_does_not_accept_review_drift(self):
        r=example()
        self.assertEqual(_check_request(r,4),1)
        for label in ("..","bad/file","x\\z","aux","com1","NUL","a"*49):
            with self.assertRaises(ValueError):
                _check_request(dict(r,label=label),4)
        with self.assertRaises(ValueError):
            _check_request(r,3)
        with self.assertRaises(ValueError):
            _check_request(dict(r,history_sha256=""),4)
        for override in ({"history_path":"other"},{"solve":False},{"cst_creation_time":123},{"result_queries":[]}):
            with self.assertRaises(ValueError):
                _check_request(dict(r,job=dict(r["job"],**override)),4)

    def test_capacity_rejects_oversubscription(self):
        self.assertEqual(capacity(6,4,1,3,11,24,64)["cpus_per_job"],4)
        for tests in ((6,5,1,3,11,24,64),(7,1,1,3,11,24,64),(6,4,2,3,11,24,64),
                      (6,4,1,3,11,24,6),(True,4,1,3,11,24,64),(6,4,1,3,float("nan"),24,64)):
            with self.assertRaises((ValueError, RuntimeError)):
                capacity(*tests)

    @patch("autocst.lanes.capacity",return_value={"ok":True})
    def test_directory_and_pid_reuse(self,_):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with self.assertRaises(FileExistsError):
                dispatch(root,root,[example()],cpus=4,per_job_gib=1)
            with self.assertRaises(ValueError):
                dispatch(root,root/"run",[example("a"),example("b")],cpus=4,per_job_gib=1)
            self.assertFalse((root/"run").exists())

    @patch("autocst.lanes.capacity",return_value={"ok":True})
    @patch("autocst.lanes.ResearchService")
    def test_nothing_submitted_when_session_is_busy(self,api,_):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            api.return_value.inspect_session.return_value={"empty_session":False}
            with self.assertRaisesRegex(RuntimeError,"in use"):
                dispatch(root,root/"run",[example()],cpus=4,per_job_gib=1)
            self.assertTrue((root/"run"/"intent.json").is_file())
            self.assertTrue((root/"run"/"interrupted.json").is_file())
            api.return_value.submit_job.assert_not_called()
            api.return_value.run_one.assert_not_called()

    @patch("autocst.lanes.capacity",return_value={"ok":True})
    @patch("autocst.lanes.ResearchService")
    def test_successful_lane_writes_separate_receipts(self,api,_):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            r=example()
            worker=api.return_value
            worker.inspect_session.return_value={"empty_session":True}
            worker.prepare_job.return_value={"prepared_id":"p","code_hashes":{},
                                             "history_sha256":r["history_sha256"]}
            worker.submit_job.return_value={"run_id":"id"}
            worker.run_one.return_value={"state":"completed","phase":"exported","details":{}}
            outcome=dispatch(root,root/"run",[r],cpus=4,per_job_gib=1)
            self.assertTrue(outcome["all_completed"])
            for name in ("submitted.json","empty/binding.json","empty/end.json","outcome.json","resources.csv"):
                self.assertTrue((root/"run"/name).is_file())
            with self.assertRaises(FileExistsError):
                dispatch(root,root/"run",[r],cpus=4,per_job_gib=1)
            worker.run_one.assert_called_once_with("id")
