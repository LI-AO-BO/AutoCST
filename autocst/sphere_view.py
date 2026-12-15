"""Compare two CST FFS files in one offline HTML view of total realized gain."""
from __future__ import annotations

import argparse
import base64
import json
import math
from pathlib import Path

import numpy as np

from .beam_peaks import analyze
from .farfield import Pattern, read_ffs

NULL_GAIN = -32768
TEMPLATE = Path(__file__).with_suffix(".html")


def _plane(p: Pattern, *, exclusion_deg, target, medium):
    aims = [] if target is None else [target]
    found = analyze(p, exclusion_deg=exclusion_deg, targets=aims, **medium)
    audit = p.audit(**medium)
    gain = p.intensity(**medium)[:-1] * (4*math.pi / p.incident_w)
    # Use the same convention at the duplicated pole directions as beam_peaks.
    for j in (0, -1):
        gain[:, j] = gain[:, j].max()
    if not math.isclose(float(gain.max()), found["main"]["gain"], rel_tol=1.e-10, abs_tol=0.):
        raise ValueError("The displayed and measured peaks disagree")
    # Transfer a display copy in hundredths of a dB. All metrics use the original samples.
    grid = np.full(gain.shape, NULL_GAIN, dtype="<i2")
    positive = gain > 0
    cdb = np.rint(1000*np.log10(gain[positive]))
    if cdb.min() <= NULL_GAIN or cdb.max() > 32767:
        raise ValueError("Realized gain is out of the display range")
    grid[positive] = cdb
    return {"directions": found, "audit": audit,
            "centidbi": base64.b64encode(grid.tobytes(order="C")).decode("ascii")}


def compare(first: Pattern, second: Pattern, *, exclusion_deg, target=None,
            epsilon_r=1., mu_r=1., limits=(-25., 15.)):
    """Require equal reference, frequency and axes. Normalize by each incident power in watts."""
    first.require_same_grid(second)
    lo, hi = limits
    if not (math.isfinite(lo) and math.isfinite(hi) and -327.67 <= lo < hi <= 327.67):
        raise ValueError("Use two ordered finite colour limits between -327.67 and 327.67 dBi")
    if not np.any(first.theta_deg == 90.):
        raise ValueError("A native equator sample is needed to separate the two hemispheres")
    medium = {"epsilon_r": epsilon_r, "mu_r": mu_r}
    planes = [_plane(p, exclusion_deg=exclusion_deg, target=target, medium=medium)
              for p in (first, second)]
    return {"theta": first.theta_deg.tolist(), "phi": first.phi_deg[:-1].tolist(),
            "patterns": planes, "limits": [lo, hi], "null": NULL_GAIN, **medium}


def render(first, second, output, **parameters):
    """Write a new local reader containing gain and metadata only. Never overwrite an existing path."""
    out = Path(output)
    if out.suffix.lower() != ".html":
        raise ValueError("Choose a new .html output file")
    records = compare(read_ffs(first), read_ffs(second), **parameters)
    data = json.dumps(records, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    template = TEMPLATE.read_text(encoding="utf8")
    if template.count("@@SAMPLES@@") != 1:
        raise ValueError("Unexpected sphere viewer template")
    page = template.replace("@@SAMPLES@@", data.replace("<", "\\u003c"))
    with out.open("xb") as stream:
        stream.write(page.encode("utf8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first")
    parser.add_argument("second")
    parser.add_argument("output")
    parser.add_argument("--target", type=float, nargs=2, metavar=("THETA", "PHI"))
    parser.add_argument("--exclusion-deg", type=float, required=True)
    parser.add_argument("--epsilon-r", type=float, default=1.)
    parser.add_argument("--mu-r", type=float, default=1.)
    parser.add_argument("--limits", type=float, nargs=2, default=(-25., 15.), metavar=("LOW_DB", "HIGH_DB"))
    render(**vars(parser.parse_args()))
