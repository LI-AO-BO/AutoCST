# [Project Name] AutoCST
# [File Name] iq_product.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Check a real complex-field product over bounded receiver offsets and relative phase.
"""Independent per-point envelopes. Does not start a solver or select an action."""
from __future__ import annotations

from itertools import product

import numpy as np


def _number(x, *, bound=False):
    a = np.asarray(x)
    if a.dtype.kind not in ('iuf' if bound else 'iufc') or not a.size:
        raise ValueError("Expected nonempty numeric inputs and real uncertainty bounds")
    v = np.asarray(a, dtype=float if bound else complex)
    if not np.isfinite(v).all() or (bound and (v < 0).any()):
        raise ValueError("Require finite inputs and nonnegative finite bounds")
    return v


def iq_product_interval(first, second, weight, *, first_axis, second_axis, phase_rad):
    """Extrema of Re[weight (first + e) (second exp(i phi) + d)].

    Independent real and imaginary parts of e and d lie in symmetric intervals
    with half-widths first_axis and second_axis, respectively. Add these errors
    in the receiver frame AFTER rotating second by an unknown phi in
    [-phase_rad, phase_rad]. No automatic conjugation. Parameters broadcast.
    Each bound has the units of its corresponding input. Output units are
    those of the product. The result is per sample, in floating point.
    It does not imply that all samples can reach their extrema together.

    For each fixed phase the real product is affine in each of four real error
    coordinates separately. Its extrema occur at vertices. For every vertex
    the phase term is a sinusoid, whose extrema lie at an endpoint or at a
    stationary point on the arc. Runtime is O(N), workspace O(N).
    """
    a, b, w = (_number(x) for x in (first, second, weight))
    da, db, arc = (_number(x, bound=True) for x in (first_axis, second_axis, phase_rad))
    a, b, w, da, db, arc = np.broadcast_arrays(a, b, w, da, db, arc)
    if not a.size:
        raise ValueError("No samples")
    low, high = np.full(a.shape, np.inf), np.full(a.shape, -np.inf)
    arc = np.minimum(arc, np.pi)
    rot = np.exp(1j*arc)
    with np.errstate(over='raise', invalid='raise'):
        for i, q in product((-1, 1), repeat=2):
            y = (a + da*complex(i, q))*w
            term = y*b
            left, right = (term*rot.conj()).real, (term*rot).real
            bottom = np.where(abs(np.angle(-term)) <= arc, -abs(term), np.minimum(left, right))
            top = np.where(abs(np.angle(term)) <= arc, abs(term), np.maximum(left, right))
            # The two remaining errors only translate the sinusoid. Their
            # support along Re[y*d] is the L1 norm times the box half-width.
            offset = (abs(y.real)+abs(y.imag))*db
            low = np.minimum(low, bottom-offset)
            high = np.maximum(high, top+offset)
    if not (np.isfinite(low).all() and np.isfinite(high).all()):
        raise ValueError("Nonfinite interval, check scaling")
    return low, high
