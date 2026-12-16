"""Read-only inventory of closed integration.view_link export copies."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat


@dataclass(frozen=True)
class ReviewFile:
    relative: str
    status: str
    sha256: str
    size: int


def _node(p):
    s = p.lstat()
    if (stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) &
            stat.FILE_ATTRIBUTE_REPARSE_POINT or
            not (stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode))):
        raise ValueError("Expected plain files and directories")
    return s


def _root(path):
    p = Path(path).absolute()
    if ".." in p.parts:
        raise ValueError("Use direct, non-overlapping paths")
    for q in (*reversed(p.parents), p):
        _node(q)
    if not p.is_dir():
        raise ValueError("Expected an existing directory")
    return p


def _digest(path):
    before = _node(path)
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(524288), b""):
            h.update(block)
    s = _node(path)
    if (s.st_size, s.st_mtime_ns, s.st_ino) != (before.st_size, before.st_mtime_ns, before.st_ino):
        raise ValueError("File changed while hashing")
    return h.hexdigest()


def _project_file(root, key):
    if (not isinstance(key, str) or "\\" in key or ":" in key or
            (key != "project.cst" and not key.startswith("project/")) or
            any(v in ("", ".", "..") or v.rstrip(". ") != v for v in key.split("/"))):
        raise ValueError("Expected a relative project member in POSIX form")
    p = root
    for piece in key.split("/"):
        p /= piece
        try:
            _node(p)
        except FileNotFoundError:
            return None
    if not p.is_file():
        raise ValueError("Expected a project file")
    return p


def _entries(root, folder):
    _node(folder)
    for p in sorted(folder.iterdir()):
        if stat.S_ISDIR(_node(p).st_mode):
            yield from _entries(root, p)
        else:
            yield p.relative_to(root).as_posix()


def audit_review(source_dir, review_dir, *, expected=None):
    """Inspect one tetrahedral run and one closed far-field review.

    Without expected, read all copy members. For later verification pass
    {relative: sha256} for previously verified duplicates, including the
    project and mesh. Then 'source_only' means the original still matches
    and the copy member is absent. Keep changed, additional and hard-linked
    files separate. No CST session is queried. Verify current use separately.
    """
    source, view = _root(source_dir), _root(review_dir)
    if source.is_relative_to(view) or view.is_relative_to(source) or os.path.samefile(source, view):
        raise ValueError("Source and review must be independent")
    for name in ("review.json", "review_input.json"):
        _node(view/name)
    receipt, before = (json.loads((view/k).read_text(encoding="utf8"))
                       for k in ("review.json", "review_input.json"))
    keys = ("run_id", "review_id", "project_sha256", "mesh_sha256",
            "columns", "sources", "step_deg", "monitor")
    if (receipt["kept_open"] is not False or receipt["run_id"] != source.name or
            receipt["review_id"] != view.name or not re.fullmatch("[a-f0-9]{12}", view.name)
            or not re.fullmatch("[a-f0-9]{32}", source.name)
            or any(receipt[k] != before[k] for k in keys)):
        raise ValueError("Expected the completed receipt of a closed review of this run")
    columns = receipt["columns"]
    fields = receipt["farfields"]
    if (not columns or any(type(j) is not int or j < 1 for j in columns)
            or len(columns) != len(set(columns)) or not set(columns) <= set(receipt["sources"])
            or set(fields) != set(map(str, columns))):
        raise ValueError("Invalid exported columns")
    for j, row in fields.items():
        if _digest(view/("port-"+j+".ffs")) != row["sha256"]:
            raise ValueError("Export changed")
    anchors = {"project.cst": receipt["project_sha256"],
               "project/Result/3d.slim": receipt["mesh_sha256"]}
    if expected is not None:
        if any(expected.get(k) != h for k, h in anchors.items()):
            raise ValueError("Include the original project and mesh digests")
        members = list(expected)
    else:
        members = ["project.cst", *_entries(view, view/"project")]
        if not set(anchors) <= set(members):
            raise ValueError("Incomplete review copy")
    if len({os.path.normcase(k) for k in members}) != len(members):
        raise ValueError("Repeated member")
    result = []
    for key in members:
        original = _project_file(source, key)
        copy = _project_file(view, key)
        if original is None and (key in anchors or expected is not None):
            raise ValueError("Missing source")
        if copy is None and expected is None:
            raise ValueError("Missing copy member")
        h = _digest(original) if original else None
        if ((key in anchors and h != anchors[key]) or
                (expected is not None and h != expected[key])):
            raise ValueError("Original bytes disagree with the recorded digest")
        current = _digest(copy) if copy else None
        if not copy:
            status = "source_only"
        elif not original:
            status = "additional"
        elif os.path.samefile(original, copy) or copy.stat().st_nlink != 1:
            status = "linked"
        elif h != current:
            status = "changed"
        else:
            status = "duplicate"
        if key in anchors and status not in ("duplicate", "source_only"):
            raise ValueError("Unmatched or shared project or mesh")
        result.append(ReviewFile(key, status, current or h, (copy or original).stat().st_size))
    return tuple(result)
