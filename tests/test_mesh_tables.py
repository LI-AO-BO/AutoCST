"""Read only generated, in-memory tetrahedral fixtures in temporary directories."""
from pathlib import Path
import struct
import tempfile
import unittest

import numpy as np

from autocst.mesh_tables import read_mesh_tables


HEADER = b"""SLIM
format binary_little_endian 1.4:0
element node 4
property float64 x
property float64 y
property float64 z
property int32 uid
element edge 1
property uint32 node_index0
property uint32 node_index1
property int32 uid
element triangle 4
property uint32 node_index0
property uint32 node_index1
property uint32 node_index2
property int32 uid
element tetrahedron 1
property uint32 node_index0
property uint32 node_index1
property uint32 node_index2
property uint32 node_index3
property int32 uid
curvature 0
end
"""
GEX = """<MetaGeometryFile><Components>
<Shape name="Body" material="Foam"><MeshGroup2D>
<Pos list="20 30"/><Neg list="10 20"/><DS list=""/></MeshGroup2D>
<MeshGroup3D list="40"/></Shape>
<Shape name="Probe" material="Face"><MeshGroup2D><DS list="10"/></MeshGroup2D></Shape>
<Shape name="Cut"><MeshGroup2D><Pos list="20 50"/></MeshGroup2D></Shape>
</Components></MetaGeometryFile>"""


def make(points, last=(0, 1, 2, 3), edge=(0, 1)):
    corners = b"".join(struct.pack("<dddi", *p, i+1) for i, p in enumerate(points))
    edges = struct.pack("<IIi", *edge, 5)
    faces = b"".join(struct.pack("<IIIi", *t) for t in
                     [(0, 2, 1, 10), (0, 1, 3, 20), (0, 3, 2, 10), (1, 2, 3, 30)])
    return corners+edges+faces+struct.pack("<IIIIi", *last, 40)


class TablesTest(unittest.TestCase):
    def setUp(self):
        self.xyz = np.vstack([np.zeros((1, 3)), np.eye(3)])
        self.records = make(self.xyz)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, raw, gex=GEX):
        a = Path(self.tmp.name)/"test.slim"
        b = a.with_suffix(".gex")
        a.write_bytes(raw)
        b.write_text(gex, encoding="utf8")
        return read_mesh_tables(a, b)

    def test_shapes_and_shared_interfaces(self):
        m = self.load(HEADER+self.records+b"trailing data")
        self.assertEqual(m.counts, {"node": 4, "edge": 1, "triangle": 4, "tetrahedron": 1})
        self.assertEqual(m.shapes["Body"].material, "Foam")
        self.assertEqual(m.corners("Body").shape, (4, 3, 3))
        np.testing.assert_array_equal(m.corners("Body", volume=True)[0], self.xyz)
        np.testing.assert_array_equal(m.corners("Probe"), self.xyz[[[0, 2, 1], [0, 3, 2]]])
        self.assertEqual(m.missing_groups("Cut"), (50,))
        with self.assertRaises(ValueError):
            m.corners("Cut")
        self.assertEqual(m.corners("Cut", allow_partial=True).shape, (1, 3, 3))
        with self.assertRaises(ValueError):
            m.corners("Probe", volume=True, allow_partial=True)
        with self.assertRaises(KeyError):
            m.corners("Unknown")

    def test_wrong_or_truncated_schema(self):
        for bad in [HEADER.replace(b"float64", b"float32"),
                    HEADER.replace(b"element node 4", b"element node 40000000"),
                    HEADER.replace(b"end\n", b"property float64 extra\nend\n"),
                    HEADER.replace(b"curvature 0", b"property uint8 extra\ncurvature 0"),
                    HEADER.replace(b"1.4:0", b"1.5:0"), HEADER[:35], b"SLIM\nend\n"]:
            with self.assertRaises(ValueError):
                self.load(bad+self.records)
        with self.assertRaises(ValueError):
            self.load(HEADER+self.records[:-1])

    def test_coordinates_indices_and_ambiguity(self):
        for records in (make(np.full_like(self.xyz, np.inf)), make(self.xyz, edge=(0, 4)),
                        make(self.xyz, last=(0, 1, 2, 2))):
            with self.assertRaises(ValueError):
                self.load(HEADER+records)
        for gex in ("<Other/>", "<MetaGeometryFile/>", GEX.replace("Cut", "Probe")):
            with self.assertRaises(ValueError):
                self.load(HEADER+self.records, gex)


if __name__ == "__main__":
    unittest.main()
