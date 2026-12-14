"""Review-copy isolation and Cartesian peak-field power checks. No GUI required."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from autocst.field_checks import check_mode, read_surface, read_vectors
from autocst.research_service import sha256
from integration.view_cell import children, make_copy, monitor_path


class ViewChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.ef = self.root / "e1.txt"
        self.hf = self.root / "h1.txt"
        self.nodes = [(x, y) for x in (-5, -2, 5) for y in (-5, 0, 5)]

    def write(self, file, unit, vector, missing=False):
        header = "x [mm] y [mm] z [mm] " + " ".join(f"{a}{p} [{unit}]" for a in "xyz" for p in ("Re", "Im"))
        data = "\n".join(f"{x} {y} 15 {vector}" for x, y in (self.nodes[:-1] if missing else self.nodes))
        file.write_text(f"{header}\n------\n{data}\n")

    def result(self):
        return check_mode(self.ef, self.hf, period_mm=10, z_mm=15, incident_w=.5)

    def test_conjugate_h_and_negative_z_normal_on_nonuniform_grid(self):
        self.write(self.ef, "V/m", "0 2000 0 0 0 0")
        self.write(self.hf, "A/m", "0 0 0 -5 0 0")
        report = self.result()
        self.assertEqual(report["dominant_e_axis"], "x")
        self.assertAlmostEqual(report["inward_w"], .5)
        self.assertTrue(report["passed"])
        self.write(self.hf, "A/m", "0 0 0 5 0 0")
        self.assertFalse(self.result()["passed"])

    def test_units_grid_domain_and_missing_samples(self):
        self.write(self.ef, "V/m", "2000 0 0 0 0 0")
        self.write(self.hf, "A/m", "0 0 -5 0 0 0", missing=True)
        with self.assertRaisesRegex(ValueError, "grids"):
            self.result()
        with self.assertRaisesRegex(ValueError, "units"):
            read_vectors(self.ef, "A/m")
        self.write(self.hf, "A/m", "0 0 -5 0 0 0")
        with self.assertRaisesRegex(ValueError, "plane"):
            check_mode(self.ef, self.hf, period_mm=12, z_mm=15, incident_w=.5)
        with self.ef.open("a") as stream:
            stream.write("5 5 15 1 0 0 0 0 0\n")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.result()

    def test_no_copy_into_source_or_existing_destination(self):
        source = self.root / "input"
        sidecar = source / "project"
        sidecar.mkdir(parents=True)
        (sidecar/"data").write_text("sample")
        original = source / "project.cst"
        original.write_text("fixture")
        output = self.root / "views" / "new"
        with self.assertRaisesRegex(ValueError, "Changed"):
            make_copy(source, output, "unverified")
        with self.assertRaisesRegex(ValueError, "separate"):
            make_copy(source, sidecar / "bad", sha256(original))
        target = make_copy(source, output, sha256(original))
        self.assertEqual(sha256(target), sha256(original))
        self.assertEqual((output/"project"/"data").read_text(), "sample")
        with self.assertRaises(FileExistsError):
            make_copy(source, output, sha256(original))

    def test_stop_on_cyclic_tree(self):
        model = SimpleNamespace(ResultTree=SimpleNamespace(GetFirstChildName=lambda s: s+"\\a",
                                                          GetNextItemName=lambda s: s))
        with self.assertRaisesRegex(RuntimeError, "tree"):
            children(model, "field")

    def test_surface_data_are_not_a_regular_grid(self):
        folder = r"2D/3D Results\Surface Current"
        node = folder + r"\center"
        self.assertEqual(monitor_path({folder: [node]}, "current"), node)
        for paths in ([], [node, node + "2"]):
            with self.assertRaisesRegex(ValueError, "Expected one"):
                monitor_path({folder: paths}, "current")
        text = ("x [mm] y [mm] z [mm] KxRe [A/m] KxIm [A/m] KyRe [A/m] KyIm [A/m] "
                "KzRe [A/m] KzIm [A/m] Area [mm^2]\n------\n")
        self.ef.write_text(text + "1 2 3 4 5 6 7 8 9 10\n")
        self.assertEqual(read_surface(self.ef)[0][-1], 10)
        self.ef.write_text(text + "1 2 3 4 5 6 7 8 9 0\n")
        with self.assertRaisesRegex(ValueError, "positive"):
            read_surface(self.ef)
