# [Project Name] AutoCST
# [File Name] test_mesh_overlap.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Check geometric matching against synthetic permutations, mirror pairs, changed diagonals and malformed inputs.
import unittest

import numpy as np

from autocst.mesh_overlap import mesh_overlap


SQUARE = np.array([[0., 0., 0.], [1., 0., 0.], [1., 1., 0.], [0., 1., 0.]])
FACES = SQUARE[[[0, 1, 2], [0, 2, 3]]]


class MeshOverlapTests(unittest.TestCase):
    def test_order_and_connectivity(self):
        identical = mesh_overlap(FACES, FACES[::-1, ::-1], tolerance=1e-7)
        self.assertTrue(identical.identical)
        self.assertEqual(identical.shared_elements, 2)
        self.assertEqual(identical.max_matched_distance, 0)
        swap = SQUARE[[[0, 1, 3], [1, 2, 3]]]
        changed = mesh_overlap(FACES, swap, tolerance=1e-7)
        self.assertFalse(changed.identical)
        self.assertEqual((changed.shared_vertices, changed.shared_elements), (4, 0))
        part = mesh_overlap(FACES, FACES[:1], tolerance=1e-7)
        self.assertEqual(part.shared_elements, 1)
        self.assertFalse(part.identical)

    def test_tetrahedron_mirror(self):
        tet = np.array([[[0., 2., 0.], [1., 2., 0.], [0., 3., 0.], [0., 2., 1.]]])
        other = tet[:, [3, 1, 2, 0]] * [1, -1, 1]
        self.assertIsNone(mesh_overlap(tet, other, tolerance=1e-7).max_matched_distance)
        self.assertTrue(mesh_overlap(tet, other * [1, -1, 1], tolerance=1e-7).identical)

    def test_bin_boundary_and_euclidean_distance(self):
        a = FACES - [1e-8, 0, 0]
        b = FACES + [2e-8, 0, 0]
        result = mesh_overlap(a, b, tolerance=4e-8)
        self.assertTrue(result.identical)
        self.assertAlmostEqual(result.max_matched_distance, 3e-8, places=14)
        self.assertEqual(mesh_overlap(a, b + [0, 3.1e-8, 0], tolerance=4e-8).shared_vertices, 0)

    def test_ambiguous_correspondence(self):
        tri = np.array([[[-.75, 0, 0], [.75, 0, 0], [0, 10, 0.]]])
        other = np.array([[[0., 0, 0], [3, 0, 0], [0, 10, 0.]]])
        for a, b in ((tri, other), (other, tri), (tri * .5, other)):
            with self.assertRaises(ValueError):
                mesh_overlap(a, b, tolerance=1.)

    def test_bad_geometry_or_scale(self):
        for v in (np.nan, np.inf, 0., -2., True, '0.2', 1e-30):
            with self.assertRaises(ValueError):
                mesh_overlap(FACES, FACES, tolerance=v)
        for arr in (FACES[:0], FACES[0], np.zeros((1, 3, 3)), FACES.astype(complex),
                    np.full_like(FACES, np.nan), np.repeat(FACES, 2, axis=0), SQUARE[None, :]):
            with self.assertRaises(ValueError):
                mesh_overlap(arr, FACES, tolerance=1e-7)


if __name__ == "__main__":
    unittest.main()
