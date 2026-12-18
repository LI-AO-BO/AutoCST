# [Project Name] AutoCST
# [File Name] field_storage.py
# [Author] Codex
# [Last Updated] 2026-12-18
# [Purpose/Description] Verify exact closed-project field or mesh files and optionally request transparent NTFS compression.
"""Read-only by default. The simulation coordinator owns closure and the trusted archive."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys

from .review_audit import _node, _root


_MESH_SUPPORT = frozenset(("3do.slim", "Mesh_Input.Entities2Mesh.tet", "sat.tet", "tetquality.tet"))
_PATTERN = re.compile(
    r"(?:farfield \(#0000\)_[1-9][0-9]{0,2}\(1\)\.feh|TotalFarfield_[1-9][0-9]{0,2}\.fme)"
)


def _plain(base, key, *, mesh_only=False, mesh_support=False, pattern_results=False):
    if not isinstance(key, str) or not key:
        raise ValueError("Expected an exact relative filename")
    parts = key.split("/")
    if pattern_results and (len(parts) < 3 or parts[-2] != "Result" or not _PATTERN.fullmatch(parts[-1])):
        raise ValueError("Expected a named radiation pattern in project/Result")
    # Only the exact CST label in the last component may contain parentheses and a hash sign.
    for name in (parts[:-1] if pattern_results else parts):
        if (not re.fullmatch(r"[A-Za-z0-9_. -]+", name)
                or name.rstrip(". ") != name
                or re.fullmatch(r"(?i)(con|nul|aux|prn|com[0-9]|lpt[0-9])", name.split(".")[0].strip())):
            raise ValueError("Invalid path component")
    if mesh_only:
        if len(parts) < 3 or parts[-2:] != ["Result", "3d.slim"]:
            raise ValueError("A mesh-only manifest requires project/Result/3d.slim")
    elif mesh_support:
        if len(parts) < 3 or parts[-2] != "Result" or parts[-1] not in _MESH_SUPPORT:
            raise ValueError("Expected an explicitly supported companion in project/Result")
    elif not pattern_results and parts[-1] != "FieldSetFile.fsf" and not re.fullmatch(r".+\.ffs", parts[-1]):
        raise ValueError("Only concrete far fields and field sets can be selected")
    p = base
    for part in parts:
        p = p / part
        meta = _node(p)
    if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or not meta.st_size
            or getattr(meta, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_ENCRYPTED):
        raise ValueError("Expected a nonempty single-link regular file")
    return p, meta


def _verify(stream, expected, digest):
    def check():
        actual = os.fstat(stream.fileno())
        if (not os.path.samestat(expected, actual) or actual.st_size != expected.st_size
                or actual.st_nlink != 1):
            raise ValueError("Unexpected file identity or size")
    check()
    stream.seek(0)
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    check()
    if h.hexdigest() != digest:
        raise ValueError("File content differs from its recorded SHA-256")


@contextmanager
def _exclusive(path):
    # No sharing, no file creation, and no following the final component through a link.
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt

    lib = c.WinDLL("kernel32", use_last_error=True)
    create = lib.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    handle = create(str(path), 0xC0000000, 0, None, 3, 0x00200000, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fs = c.create_unicode_buffer(64)
        volume = lib.GetVolumeInformationByHandleW
        volume.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, w.LPDWORD, w.LPDWORD, w.LPDWORD, w.LPWSTR, w.DWORD]
        volume.restype = w.BOOL
        if not volume(handle, None, 0, None, None, None, fs, len(fs)):
            raise c.WinError(c.get_last_error())
        if fs.value != "NTFS":
            raise ValueError("Expected a local NTFS file")
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
    except BaseException:
        lib.CloseHandle(w.HANDLE(handle))
        raise
    # The file descriptor now owns the Windows handle. Never reopen by name to set compression.
    with os.fdopen(fd, "r+b", buffering=0) as stream:
        def compress():
            control = lib.DeviceIoControl
            control.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPDWORD, w.LPVOID]
            control.restype = w.BOOL
            mode = w.USHORT(1)  # COMPRESSION_FORMAT_DEFAULT
            count = w.DWORD()
            if not control(handle, 0x9C040, c.byref(mode), c.sizeof(mode), None, 0, c.byref(count), None):
                raise c.WinError(c.get_last_error())
        yield stream, compress


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate manifest field")
    return obj


def verify(root, manifest, *, apply_sha256=None, mesh_only=False, mesh_support=False, pattern_results=False):
    """Yield verified files. An interrupted batch can be inspected or resumed with the same digest."""
    base = _root(root)
    raw = Path(manifest).read_bytes()
    stamp = hashlib.sha256(raw).hexdigest()
    plan = json.loads(raw, object_pairs_hook=_unique)
    modes = dict(mesh_only=mesh_only, mesh_support=mesh_support, pattern_results=pattern_results)
    if any(not isinstance(enabled, bool) for enabled in modes.values()):
        raise TypeError("Scope flags must be boolean")
    if sum(modes.values()) > 1:
        raise ValueError("Use a separate manifest for each file group")
    expected = "closed_mesh_verified" if mesh_only else "closed_verified"
    if mesh_support:
        expected = "closed_mesh_support_verified"
    if pattern_results:
        expected = "closed_pattern_verified"
    if (not isinstance(plan, dict) or set(plan) != {"state", "files"}
            or plan["state"] != expected or not isinstance(plan["files"], dict)
            or not plan["files"]):
        raise ValueError(f"Expected a nonempty {expected} manifest")
    apply = apply_sha256 is not None
    if apply and apply_sha256 != stamp:
        raise ValueError("Review the current manifest before applying")
    if apply and (sys.platform != "win32" or not re.fullmatch("[A-Za-z]:", base.drive)):
        raise ValueError("Compression requires a local Windows drive")
    if apply:
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(str(base.anchor)) != 3:
            raise ValueError("Expected a fixed local drive")
    selected = {}
    identities = set()
    # Validate the entire list before the first change, and recheck the exact handle before each operation.
    for name, digest in plan["files"].items():
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("Expected a lowercase SHA-256")
        p, meta = _plain(base, name, **modes)
        identity = meta.st_dev, meta.st_ino
        if identity in identities:
            raise ValueError("Repeated file identity")
        identities.add(identity)
        with p.open("rb") as source:
            _verify(source, meta, digest)
        selected[name] = (p, meta, digest)
    for name, (path, before, digest) in selected.items():
        state = "verified"
        if apply:
            _, current = _plain(base, name, **modes)
            if not os.path.samestat(before, current):
                raise ValueError("File replaced since review")
            with _exclusive(path) as (stream, compress):
                _verify(stream, before, digest)
                state = "already_compressed"
                if not current.st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED:
                    compress()
                    state = "compressed"
                _verify(stream, before, digest)
            _, after = _plain(base, name, **modes)
            if not os.path.samestat(before, after) or not after.st_file_attributes & stat.FILE_ATTRIBUTE_COMPRESSED:
                raise OSError("Compression status could not be verified")
        yield dict(file=name, size=before.st_size, sha256=digest, state=state, manifest_sha256=stamp)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--apply-sha256", help="Opt in using the exact reviewed manifest digest")
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--mesh-only", action="store_true",
                       help="Require a separate closed_mesh_verified manifest for archived Result/3d.slim files")
    group.add_argument("--mesh-support", action="store_true",
                       help="Use a separate closed_mesh_support_verified manifest for named mesh companions")
    group.add_argument("--pattern-results", action="store_true",
                       help="Use a separate closed_pattern_verified manifest for named radiation patterns")
    args = cli.parse_args()
    for record in verify(args.root, args.manifest, apply_sha256=args.apply_sha256,
                         mesh_only=args.mesh_only, mesh_support=args.mesh_support,
                         pattern_results=args.pattern_results):
        print(json.dumps(record), flush=True)


if __name__ == "__main__":
    main()
