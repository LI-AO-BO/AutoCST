"""Regression tests for multimode log safety, single-mode probes and mesh comparisons."""
import hashlib
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from autocst.fixtures import coax_job, discrete_port, fd_samples, s_queries
from autocst.port_audit import mesh_record, sample
from autocst.research_backend import _parse_solver_log
from autocst.research_models import normalize_research_job, render_history


class ProbeTests(unittest.TestCase):
    def test_coax_quarter_wave(self):
        job = coax_job(sources=[2])
        self.assertEqual(job["result_queries"], [r"1D Results\S-Parameters\S1,2", r"1D Results\S-Parameters\S2,2"])
        script = render_history(job)
        self.assertIn('.Zrange "-3.747405725", "3.747405725"',script)
        self.assertIn('.AddToExcitationList "2", "1"',script)
        self.assertNotIn('.AddToExcitationList "1"',script)
        self.assertNotIn('With Lumped',script)

    def test_coax_bare_face_and_load_are_exclusive(self):
        job = coax_job(gap_mm=.1, width_y_mm=.3)
        self.assertEqual(len(job["result_queries"]),9)
        hist = render_history(job)
        self.assertIn('With DiscreteFacePort',hist)
        self.assertNotIn('With LumpedFaceElement',hist)
        loaded = coax_job(gap_mm=.1, width_y_mm=.3, cap_pf=.25)
        self.assertEqual(len(loaded["result_queries"]),4)
        hist = render_history(loaded)
        self.assertIn('With LumpedFaceElement',hist)
        self.assertNotIn('With DiscreteFacePort',hist)
        self.assertIn('LumpedElement.GetCoordinates',hist)

    def test_reject_unsafe_geometry(self):
        for kw in ({"cap_pf":.2},{"gap_mm":.1,"width_y_mm":1.},{"center_ghz":float("nan")},
                   {"gap_mm":-1},{"solve":1},{"pin_mm":"0"},{"gap_mm":.1,"cap_pf":True}):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                coax_job(**kw)
        for a,b,w in (([0,0,0],[0,0,0],None),([0,1,0],[0,2,0],.1),([0,1,0],[1,1,float("nan")],None),
                      ([1,1,0],[0,1,0],False)):
            with self.assertRaises(ValueError):
                discrete_port(1,a,b,width_y_mm=w)

    def test_mesh_hash_checks_payload_not_only_count(self):
        head = (b"SLIM\nformat binary_little_endian 1.4:0 \nelement node 4\nelement edge 0\n"
                b"element triangle 0\nelement tetrahedron 1\nend\n")
        with TemporaryDirectory() as td:
            f = Path(td)/"3d.slim"
            f.write_bytes(head+b"\0"*132)
            a = mesh_record(f)
            self.assertEqual(a["sha256"],hashlib.sha256(f.read_bytes()).hexdigest())
            f.write_bytes(head+b"\0"*131+b"\1")
            b = mesh_record(f)
            self.assertEqual(a["tetrahedron"],b["tetrahedron"])
            self.assertNotEqual(a["sha256"],b["sha256"])
            for value in (head,head[:60]+b"\0"*200,b"bad header",head.replace(b"1.4:0",b"1.4:1")+b"\0"*132):
                f.write_bytes(value)
                with self.assertRaises(ValueError):
                    mesh_record(f)

    def test_face_contacts_have_individual_widths(self):
        job = coax_job(gap_mm=.1,width_y_mm=.3,cap_pf=.1)
        load = job["lumped_elements"][0]
        job["lumped_elements"].append(dict(load,name="Other",point1_mm=[1,0,0],point2_mm=[2,0,0],
                                            face_width_y_mm=.5))
        job["lumped_elements"].append({"name":"Line","point1_mm":[0,0,1],"point2_mm":[0,1,1],
                                      "resistance_ohm":50})
        h = render_history(job)
        self.assertEqual(h.count("With LumpedFaceElement"),2)
        self.assertEqual(h.count("With LumpedElement\n"),1)
        self.assertEqual(h.count("Pick.ClearAllPicks"),4)
        self.assertIn("Pick.AddEdge 1, -0.25, 0, 1, 0.25, 0",h)
        for v in (0, -1, math.inf, True, "0.1"):
            load["face_width_y_mm"]=v
            with self.assertRaises(ValueError):
                normalize_research_job(job)
        load["face_width_y_mm"]=.1
        load["point1_mm"]=[0,2,0]
        with self.assertRaises(ValueError):
            render_history(job)

    def test_sample_needs_an_exact_unique_frequency(self):
        c = dict(native_run_id=0,xlabel="Frequency / GHz",offset=0,sample_count=1,x=[10],real=[2],imag=[-1])
        self.assertEqual(sample(c,10),[2,-1])
        for opts in ({"x":[10.01]},{"xlabel":"MHz"},{"sample_count":2,"x":[10,10]},
                     {"native_run_id":1},{"offset":2}):
            with self.assertRaises(ValueError):
                sample(dict(c,**opts),10)

    def test_log_does_not_drop_discrete_ports(self):
        text = "Stimulation port : 1\nMode number : 1\nStimulation port : 3\nAccuracy : 1e-9\n"
        evidence = _parse_solver_log(text)
        self.assertEqual(evidence["observed_sources"],[{"port":"1","mode":1},{"port":"3","mode":None}])
        self.assertEqual(evidence["source_records"],2)
        self.assertFalse(_parse_solver_log("Stimulation port : Zmax\nMode number : 1\n" + text)["only_zmax_mode_1"])
        self.assertFalse(_parse_solver_log("Stimulation port : Zmax\nAccuracy : 1e-9")["only_zmax_mode_1"])

    def test_one_sample_source_and_budget_limits(self):
        h = fd_samples(10, sources=[1], center_only=True)
        self.assertNotIn('Equidistant',h)
        self.assertIn('"1", "Single", "False"',h)
        for kw in ({"cpus":0},{"adapt":-1},{"sources":[1,1]},{"sources":[True]},{"sources":[]},
                   {"sources":[0]},{"accuracy":"1e-3"},{"center_only":1}):
            with self.assertRaises(ValueError):
                fd_samples(10,**kw)
        for count,cols in ((2,[3]),(2,[1,1]),(2,[False]),(11,None)):
            with self.assertRaises(ValueError):
                s_queries(count,cols)
