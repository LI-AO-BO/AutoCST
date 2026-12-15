"""Read fixed corner tables from a saved SLIM mesh and resolve named GEX surfaces.

Only the explicitly recognized binary schema is supported. Corner vertices
do not include curved-element corrections. Coordinates retain model units.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import xml.etree.ElementTree as ET

import numpy as np


def _layout(width):
    return np.dtype([("index", "<u4", (width,)), ("uid", "<i4")])


_SECTIONS = (
    ("node", np.dtype([("point", "<f8", (3,)), ("uid", "<i4")]),
     [f"property float64 {axis}" for axis in "xyz"]),
    ("edge", _layout(2), [f"property uint32 node_index{i}" for i in range(2)]),
    ("triangle", _layout(3), [f"property uint32 node_index{i}" for i in range(3)]),
    ("tetrahedron", _layout(4), [f"property uint32 node_index{i}" for i in range(4)]),
)


def _header(stream):
    lines = []
    while stream.tell() < 65536:
        line = stream.readline(1024)
        if not line or not line.endswith(b"\n"):
            raise ValueError("Incomplete or oversized SLIM header line")
        words = line.decode("ascii").strip()
        if words == "end":
            break
        lines.append(words)
    else:
        raise ValueError("Oversized SLIM header")
    if lines[:2] != ["SLIM", "format binary_little_endian 1.4:0"]:
        raise ValueError("Unsupported SLIM format")
    offset = 2
    sizes = {}
    for name, _, properties in _SECTIONS:
        first = lines[offset] if offset < len(lines) else ""
        match = re.fullmatch(rf"element {name} ([0-9]+)", first)
        if match is None:
            raise ValueError(f"Expected {name} section")
        sizes[name] = int(match[1])
        columns = properties+["property int32 uid"]
        if lines[offset+1:offset+1+len(columns)] != columns:
            raise ValueError(f"Unsupported {name} columns")
        offset += 1+len(columns)
    if offset < len(lines) and lines[offset].startswith("property "):
        raise ValueError("Unrecognized tetrahedron column")
    if not lines or not re.fullmatch(r"curvature [0-9]+", lines[-1]):
        raise ValueError("Missing SLIM curvature declaration at the end of the header")
    if not all(sizes[k] > 0 for k in ("node", "triangle", "tetrahedron")):
        raise ValueError("Empty tetrahedral volume or surface")
    return sizes


def _groups(path):
    root = ET.parse(path).getroot()
    if root.tag != "MetaGeometryFile":
        raise ValueError("Unrecognized geometry table")
    groups = {}
    for obj in root.findall("./Components/Shape"):
        name = obj.get("name")
        if not name or name in groups:
            raise ValueError("Missing or repeated shape name")
        def uids(tag):
            element = obj.find(tag)
            if element is None:
                return ()
            return tuple(int(x) for x in element.attrib["list"].split())
        faces = set()
        for group in ("Pos", "Neg", "DS"):
            faces.update(uids("MeshGroup2D/"+group))
        groups[name] = Shape(obj.get("material", ""), tuple(sorted(faces)), uids("MeshGroup3D"))
    if not groups:
        raise ValueError("No named shapes")
    return groups


@dataclass(frozen=True)
class Shape:
    material: str
    surfaces: tuple[int, ...]
    volumes: tuple[int, ...]


def _indices(table):
    order = np.argsort(table["uid"], kind="stable")
    labels = table["uid"][order]
    cuts = np.flatnonzero(labels[1:] != labels[:-1])+1
    return {int(labels[start]): order[start:end]
            for start, end in zip(np.r_[0, cuts], np.r_[cuts, len(labels)])}


@dataclass(frozen=True)
class MeshTables:
    points: np.ndarray
    counts: dict[str, int]
    shapes: dict[str, Shape]
    triangles: np.ndarray
    tetrahedra: np.ndarray
    _faces: dict[int, np.ndarray]
    _bodies: dict[int, np.ndarray]

    def missing_groups(self, name, *, volume=False):
        """IDs declared in the named group but absent from this element table."""
        shape = self.shapes[name]
        groups, index = (shape.volumes, self._bodies) if volume else (shape.surfaces, self._faces)
        return tuple(uid for uid in groups if uid not in index)

    def corners(self, name, *, volume=False, allow_partial=False):
        """Return (count, 3 or 4, 3) coordinates for a named surface or volume.

        Metal volumes may have surface triangles only. Shared interfaces
        can be associated with multiple shapes; never add the surfaces of
        adjacent parts to infer a total area. A symmetry cut can remove a
        face. Inspect missing_groups before explicitly requesting only the
        remaining faces. An entirely absent group always raises an error.
        """
        shape = self.shapes[name]
        if volume:
            groups, index, table = shape.volumes, self._bodies, self.tetrahedra
        else:
            groups, index, table = shape.surfaces, self._faces, self.triangles
        available = [index[uid] for uid in sorted(set(groups)) if uid in index]
        if not available or (not allow_partial and self.missing_groups(name, volume=volume)):
            raise ValueError("Missing named mesh group for "+name)
        selected = np.concatenate(available)
        return self.points[table["index"][selected]]


def read_mesh_tables(mesh_path, geometry_path):
    """Load the first four SLIM sections and named groups from a local GEX file.

    Pass matching files from one saved result. Check their provenance and
    hashes separately. Additional curvature tables after the corner data
    are intentionally unused. This reader does not certify solver success.
    """
    path = Path(mesh_path)
    with path.open("rb") as stream:
        counts = _header(stream)
        needed = sum(counts[n]*dt.itemsize for n, dt, _ in _SECTIONS)
        if path.stat().st_size-stream.tell() < needed:
            raise ValueError("Truncated mesh tables")
        tables = {}
        for name, dtype, _ in _SECTIONS:
            table = np.fromfile(stream, dtype=dtype, count=counts[name])
            if len(table) != counts[name]:
                raise ValueError("Incomplete "+name+" table")
            if name != "node" and table.size:
                if table["index"].max() >= counts["node"]:
                    raise ValueError("Node index outside the recorded grid")
                if np.any(np.diff(np.sort(table["index"], axis=1), axis=1) == 0):
                    raise ValueError("Repeated corner index on "+name)
            tables[name] = table
    xyz = tables["node"]["point"]
    if not np.isfinite(xyz).all():
        raise ValueError("Nonfinite mesh coordinates")
    faces, cells = tables["triangle"], tables["tetrahedron"]
    return MeshTables(xyz, counts, _groups(geometry_path), faces, cells, _indices(faces), _indices(cells))
