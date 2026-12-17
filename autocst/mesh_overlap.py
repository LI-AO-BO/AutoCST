# [Project Name] AutoCST
# [File Name] mesh_overlap.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Compare saved local triangle or tetrahedron corners without a solver or a shared node order.
"""Geometric overlap of two local meshes in a common Cartesian frame."""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from math import dist, floor, isfinite

import numpy as np


@dataclass(frozen=True)
class MeshOverlap:
    """Counts are geometric. Coincident interfaces must be inspected separately."""

    source_elements: int
    target_elements: int
    shared_elements: int
    source_vertices: int
    target_vertices: int
    shared_vertices: int
    max_matched_distance: float | None

    @property
    def identical(self) -> bool:
        return self.source_elements == self.shared_elements == self.target_elements


def _cells(corners):
    data = np.asarray(corners)
    if (data.ndim != 3 or data.shape[1:] not in ((3, 3), (4, 3)) or not len(data)
            or data.dtype.kind not in 'iuf' or not np.isfinite(data).all()):
        raise ValueError("Expected finite real triangle or tetrahedron corners (N, 3|4, 3)")
    data = np.asarray(data, dtype=float)
    points, ids = np.unique(data.reshape(-1, 3), axis=0, return_inverse=True)
    elements = np.sort(ids.reshape(data.shape[:2]), axis=1)
    if (np.diff(elements, axis=1) == 0).any():
        raise ValueError("Repeated corner in an element")
    if len(np.unique(elements, axis=0)) != len(elements):
        raise ValueError("Duplicate elements in one shape")
    return points.tolist(), elements


def mesh_overlap(source, target, *, tolerance: float) -> MeshOverlap:
    """Count elements with the same unordered vertices to an absolute Euclidean tolerance.

    Use the same length unit as the coordinates. Transform into a common frame
    first. This tests linear corner geometry only, without curvature, materials,
    orientation, solver basis coefficients or field accuracy.
    """
    if (isinstance(tolerance, (bool, np.bool_)) or not isinstance(tolerance, (int, float, np.integer, np.floating))
            or not isfinite(float(tolerance)) or float(tolerance) <= 0):
        raise ValueError("Use a positive finite numeric tolerance")
    tol = float(tolerance)
    left, first = _cells(source)
    right, second = _cells(target)
    if first.shape[1] != second.shape[1]:
        raise ValueError("Use the same element dimension on both sides")

    # A bin is twice the match radius. Search its neighbors as well so
    # nearly coincident points on opposite sides of a bin wall still match.
    bins = {}
    offsets = tuple(product((-1, 0, 1), repeat=3))
    points = left + right
    partner = np.full(len(points), -1, dtype=np.int64)
    largest = None
    count = 0
    for idx, point in enumerate(points):
        if max(map(abs, point)) / tol > 2**48:
            raise ValueError("Tolerance too small for the absolute coordinates")
        a, b, c = (floor((v / tol) * 0.5) for v in point)
        for dx, dy, dz in offsets:
            for prev in bins.get((a + dx, b + dy, c + dz), ()):
                gap = dist(point, points[prev])
                if gap > tol:
                    continue
                if (idx < len(left)) == (prev < len(left)):
                    raise ValueError("Distinct vertices of the same mesh within tolerance")
                if partner[idx] != -1 or partner[prev] != -1:
                    raise ValueError("Ambiguous cross-mesh vertex correspondence")
                partner[idx], partner[prev] = prev, idx
                count += 1
                largest = gap if largest is None else max(largest, gap)
        bins.setdefault((a, b, c), []).append(idx)

    # All target coordinates now have source IDs or -1. An element can
    # coincide only when every corner is present with the same connectivity.
    mapped = np.sort(partner[len(left):][second], axis=1)
    reference = set(map(tuple, first.tolist()))
    common = sum(tuple(row) in reference for row in mapped.tolist())
    return MeshOverlap(len(first), len(second), common, len(left), len(right), count, largest)
