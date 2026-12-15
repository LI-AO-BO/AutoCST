"""Inspect directional realized gains and separated sampled peaks on a complete CST far-field sphere."""
from __future__ import annotations

import argparse
import json
import math

import numpy as np

from .farfield import Pattern, read_ffs, wave_impedance


def _angle(t1, p1, t2, p2):
    """Angular separation in degrees. Theta is measured from the positive z axis."""
    a, b, d = map(math.radians, (t1, t2, p2-p1))
    x = math.cos(a)*math.sin(b)*math.cos(d) - math.sin(a)*math.cos(b)
    y = math.sin(b)*math.sin(d)
    z = math.cos(a)*math.cos(b) + math.sin(a)*math.sin(b)*math.cos(d)
    return math.degrees(math.atan2(math.hypot(x, y), z))


def _neighbors(i, j, n, last):
    # There is only one vertex at each pole. It touches every azimuth on the adjacent ring.
    if j in (0, last):
        for k in range(n):
            yield k, 1 if j == 0 else last-1
        return
    for t in range(j-1, j+2):
        if t in (0, last):
            yield 0, t
        else:
            for k in ((i-1) % n, i, (i+1) % n):
                if (k, t) != (i, j):
                    yield k, t


def _maxima(g):
    """Find connected constant regions with all outside neighbors lower. Ignore zero intensity."""
    n, k = g.shape
    possible = g > 0
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            if di or dj:
                possible[:, 1:-1] &= g[:, 1:-1] >= np.roll(g[:, 1+dj:k-1+dj], di, axis=0)
    for pole, ring in ((0, 1), (k-1, k-2)):
        possible[:, pole] = False
        possible[0, pole] = g[0, pole] > 0 and g[0, pole] >= max(g[:, ring])

    # A flat shoulder can contain points whose immediate neighbors are all equal.
    # Follow exact ties beyond the provisional mask to reject such a shoulder.
    seen = np.zeros_like(possible)
    maxima = []
    for i, j in zip(*np.nonzero(possible)):
        if seen[i, j]:
            continue
        stack = [(int(i), int(j))]
        seen[i, j] = True
        level = g[i, j]
        region = []
        is_peak = True
        while stack:
            point = stack.pop()
            region.append(point)
            for neighbor in _neighbors(*point, n, k-1):
                if g[neighbor] > level:
                    is_peak = False
                if g[neighbor] == level and not seen[neighbor]:
                    seen[neighbor] = True
                    stack.append(neighbor)
        if is_peak:
            maxima.append((float(level), min(region), len(region)))
    return sorted(maxima, key=lambda row: (-row[0], row[1]))


def _sample(axis, angle):
    match = np.flatnonzero(np.isclose(axis, angle, rtol=0, atol=1e-8))
    if len(match) != 1:
        raise ValueError("Target must be a unique direction on the native angular grid")
    return int(match[0])


def analyze(pattern: Pattern, *, exclusion_deg, targets=(), field=None, incident_w=None,
            epsilon_r=1., mu_r=1.):
    """Return linear and dBi realized gain at (theta, phi) samples, strongest peak and competitor.

    For a synthesized pattern supply BOTH the total complex peak field at 1 m and incident
    power. In that case the Pattern provides the grid only. Supply the lossless exterior's
    relative constants explicitly for non-vacuum backgrounds. No fitting or rescaling.
    """
    if not 0 <= exclusion_deg < 180:
        raise ValueError("Expected a finite separation in [0, 180) degrees")
    if (field is None) != (incident_w is None):
        raise ValueError("Supply synthesized field and incident power together")
    native = field is None
    E = np.asarray(pattern.field if native else field, dtype=complex)
    power = float(pattern.incident_w if native else incident_w)
    phi, theta = np.asarray(pattern.phi_deg, dtype=float), np.asarray(pattern.theta_deg, dtype=float)
    if not 0 < pattern.frequency_hz < math.inf:
        raise ValueError("Invalid frequency")
    if (phi.ndim != 1 or theta.ndim != 1 or len(phi) < 4 or len(theta) < 3
            or (phi[0], phi[-1], theta[0], theta[-1]) != (0, 360, 0, 180)
            or not np.all(np.diff(phi) > 0) or not np.all(np.diff(theta) > 0)):
        raise ValueError("Expected increasing full-sphere angles with both azimuth endpoints")
    if (not 0 < power < math.inf or E.shape != (len(phi), len(theta), 2)
            or not np.isfinite(E).all() or not np.allclose(E[0], E[-1], rtol=1e-6, atol=1e-8)):
        raise ValueError("Check incident power, complex polarizations and azimuth seam")
    impedance = wave_impedance(epsilon_r, mu_r)
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        gain = np.sum(abs(E)**2, axis=2)*(2*math.pi/impedance/power)
    if not np.isfinite(gain).all() or np.max(gain) <= 0:
        raise ValueError("No finite positive realized gain")
    closure = float(np.max(abs(gain[0]-gain[-1]))/np.max(gain))
    polar = float(np.max(np.ptp(gain[:, (0, -1)], axis=0))/np.max(gain))
    if max(closure, polar) > 1e-5:
        raise ValueError("Gain disagrees at repeated physical directions")
    g = gain[:-1]
    # Spherical field components rotate around the poles. Reconcile total intensity only.
    for col in (0, -1):
        g[:, col] = np.max(g[:, col])
    peaks = _maxima(g)
    level, (a, b), _ = peaks[0]

    def row(i, j):
        t, p = float(theta[j]), float(phi[i])
        value = float(g[i, j])
        return {"theta_deg": t, "phi_deg": p, "gain": value,
                "gain_dbi": 10*math.log10(value) if value > 0 else None,
                "offset_from_peak_deg": _angle(theta[b], phi[a], t, p)}

    def describe(peak):
        return {**row(*peak[1]), "tied_samples": peak[2]}

    aim = []
    for t, p in targets:
        if not (0 <= t <= 180 and 0 <= p <= 360):
            raise ValueError("Invalid theta or phi")
        j = _sample(theta, t)
        i = 0 if j in (0, len(theta)-1) or p == 360 else _sample(phi[:-1], p)
        aim.append(row(i, j))
    main = describe(peaks[0])
    next_peak = next((v for v in map(describe, peaks[1:])
                      if v["offset_from_peak_deg"] > exclusion_deg+1e-9), None)
    tied = sum(size for h, _, size in peaks if h == level)
    return {"source": "native" if native else "synthesized", "incident_w": power,
            "wave_impedance_ohm": impedance,
            "frequency_hz": float(pattern.frequency_hz), "exclusion_deg": float(exclusion_deg),
            "seam_rel": closure, "pole_rel": polar, "targets": aim, "main": main,
            "unique_sample_maximum": tied == 1, "maximum_sample_count": tied,
            "local_maximum_regions": len(peaks), "competitor": next_peak,
            "margin_db": None if next_peak is None else main["gain_dbi"]-next_peak["gain_dbi"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ffs")
    parser.add_argument("--target", type=float, action="append", nargs=2, metavar=("THETA", "PHI"))
    parser.add_argument("--exclusion-deg", type=float, required=True)
    parser.add_argument("--epsilon-r", type=float, default=1.)
    parser.add_argument("--mu-r", type=float, default=1.)
    args = parser.parse_args()
    pattern = read_ffs(args.ffs)
    medium = dict(epsilon_r=args.epsilon_r, mu_r=args.mu_r)
    print(json.dumps({"power": pattern.audit(**medium),
                      "directions": analyze(pattern, exclusion_deg=args.exclusion_deg, targets=args.target or [],
                                            **medium)},
                     indent=2, allow_nan=False))
