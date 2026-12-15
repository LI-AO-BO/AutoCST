"""Check steering order and the benefit of switching relative to a single fixed code."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .beam_peaks import _angle


@dataclass(frozen=True)
class CommandGains:
    """Indices are zero based, means are linear. No actuation or overhead model."""

    assigned_mean: float
    fixed_means: tuple[float, ...]
    best_fixed: tuple[int, ...]
    best_control: tuple[int, ...]
    per_target_best: tuple[tuple[int, ...], ...]
    upper_mean: float
    over_fixed_db: float | None
    over_control_db: float | None
    below_upper_db: float | None
    failed_rows: tuple[int, ...]
    same_mesh: bool

    @property
    def checked(self):
        return self.same_mesh and not self.failed_rows


def _numbers(data):
    a = np.asarray(data)
    if a.dtype.kind not in "fiu" or not np.isfinite(a).all():
        raise ValueError("Expected finite real numbers")
    with np.errstate(over="ignore"):
        x = a.astype(float, copy=False)
    if not np.isfinite(x).all():
        raise ValueError("Numbers outside working precision")
    return x


def _flags(data, n):
    a = np.asarray(data)
    if a.shape != (n,) or a.dtype.kind != "b":
        raise ValueError("Expected one Boolean per observation")
    return a


def command_gains(linear, assigned, controls, *, numerical, mesh_ids, tie=1.e-12):
    """Compare equal-weight mean gains, retaining every observation.

    Rows are codes and columns are target directions. 'assigned' lists the
    preselected row per target, 'controls' a nonempty row subset. Supply a
    numerical-check flag and a verified mesh identifier per row. A different
    grid or a failed row makes the entire comparison diagnostic. Caller checks
    feed, frequency, power denominator, geometry and target correspondence.
    """
    g = _numbers(linear)
    if g.ndim != 2 or 0 in g.shape or g.min() < 0:
        raise ValueError("Expected a nonempty code by target table of linear gains")
    m, n = g.shape

    def indices(seq):
        v = np.asarray(seq)
        if (v.ndim != 1 or not v.size or v.dtype.kind not in "iu" or
                min(v) < 0 or max(v) >= m or any(isinstance(q, (bool, np.bool_)) for q in seq)):
            raise ValueError("Invalid row indices")
        return tuple(int(i) for i in v)

    picked, baseline = indices(assigned), indices(controls)
    if len(picked) != n or len(set(baseline)) != len(baseline):
        raise ValueError("Expected one row per target and distinct control indices")
    flags = _flags(numerical, m)
    if (not isinstance(mesh_ids, (list, tuple, np.ndarray)) or np.ndim(mesh_ids) != 1
            or len(mesh_ids) != m or
            any(not isinstance(k, str) or not k.strip() for k in mesh_ids)):
        raise ValueError("Expected one verified mesh identifier per code")
    if type(tie) not in (int, float) or not 0 <= tie < math.inf:
        raise ValueError("Expected a finite nonnegative absolute tie width")

    def tied(values, rows):
        peak = max(values[i] for i in rows)
        return tuple(i for i in rows if peak-values[i] <= tie)

    def ratio(x, y):
        return 10*(math.log10(x)-math.log10(y)) if min(x, y) > 0 else None

    def mean(xs):
        # Avoid overflow of a column sum even for finite, high dynamic range fixtures.
        values = [float(x) for x in xs]
        scale = max(values)
        return scale*(math.fsum(x/scale for x in values)/n) if scale else 0.

    chosen = mean(g[i, j] for j, i in enumerate(picked))
    fixed = tuple(mean(row) for row in g)
    best = max(fixed)
    simple = max(fixed[i] for i in baseline)
    upper = mean(g.max(axis=0))
    return CommandGains(chosen, fixed, tied(fixed, range(m)), tied(fixed, baseline),
                        tuple(tied(row, range(m)) for row in g.T), upper,
                        ratio(chosen, best), ratio(chosen, simple), ratio(upper, chosen),
                        tuple(int(i) for i in np.flatnonzero(~flags)), len(set(mesh_ids)) == 1)


@dataclass(frozen=True)
class PeakOrder:
    """Projection angles and 3D separations in degrees, in original command order."""

    projected_deg: tuple[float | None, ...]
    errors_deg: tuple[float, ...]
    spacing_deg: tuple[float, ...]
    nearest_targets: tuple[tuple[int, ...], ...]
    all_front: bool
    all_unique: bool
    ordered: bool


def peak_order(commands_deg, peaks_deg, *, azimuth_deg, unique):
    """Project global peaks onto a vertical scan plane measured from +z.

    Supply strictly increasing signed front-hemisphere commands and their
    actual global (theta, phi) pairs. Positive commands tilt toward the stated
    azimuth. Keep projection order separate from pointing and power checks.
    """
    targets, peaks = _numbers(commands_deg), _numbers(peaks_deg)
    if (targets.ndim != 1 or targets.size < 2 or np.max(np.abs(targets)) >= 90
            or (np.diff(targets) <= 0).any() or peaks.shape != (targets.size, 2)
            or peaks[:, 0].min() < 0 or peaks[:, 0].max() > 180
            or type(azimuth_deg) not in (int, float) or not -math.inf < azimuth_deg < math.inf):
        raise ValueError("Expected ordered front commands, polar peaks and a finite azimuth")
    unique = _flags(unique, targets.size)
    az = azimuth_deg % 360
    front = bool((peaks[:, 0] < 90).all())
    directions = [(abs(t), az if t >= 0 else az+180.) for t in targets]
    peak_list = [(float(t), float(p % 360)) for t, p in peaks]
    proj, error, nearest = [], [], []
    for j, (t, p) in enumerate(peak_list):
        z = math.cos(math.radians(t))
        u = math.sin(math.radians(t))*math.cos(math.radians(p-az))
        proj.append(math.degrees(math.atan2(u, z)) if math.hypot(u, z) > 1.e-14 else None)
        dist = [_angle(t, p, *v) for v in directions]
        error.append(dist[j])
        low = min(dist)
        nearest.append(tuple(i for i, d in enumerate(dist) if d-low <= 1.e-8))
    space = tuple(_angle(*a, *b) for a, b in zip(peak_list, peak_list[1:]))
    unambiguous = bool(unique.all())
    ordered = front and unambiguous and None not in proj and all(
        x < y-1.e-9 for x, y in zip(proj, proj[1:]))
    return PeakOrder(tuple(proj), tuple(error), space, tuple(nearest), front, unambiguous, ordered)
