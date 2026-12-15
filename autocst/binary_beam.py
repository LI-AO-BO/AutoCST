"""Maximize a single scalar target field over independent two-state aperture elements."""
from __future__ import annotations

import cmath
import math


def _complex(value):
    if isinstance(value, (bool, str, bytes)):
        raise ValueError("Use finite real or complex fields")
    try:
        z = complex(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("Use finite real or complex fields") from exc
    if not cmath.isfinite(z):
        raise ValueError("Use finite real or complex fields")
    return z


def _sum(terms):
    return complex(math.fsum(x.real for x in terms), math.fsum(x.imag for x in terms))


def choose_binary(pairs, *, direct=0j):
    """Choose one complex contribution from each (low, high) pair.

    All phasors must share a direction, polarization, amplitude reference and origin.
    The returned field is a coherent *model* prediction. Coupling that changes with the
    bit pattern violates the independent-contribution assumption. Include any known
    invariant field in direct. Ties prefer the lexicographically lowest tested code.
    """
    direct = _complex(direct)
    options = [(_complex(a), _complex(b)) for a, b in pairs]
    if not options:
        raise ValueError("At least one pair is required")
    delta = [_complex(b-a) for a, b in options]
    # A projected contribution changes preferred state at two normals to its difference.
    # A fixed projection direction separates all decisions. A farthest point must
    # maximize the projection along its own direction. Degenerate edges need only
    # their endpoints. Scan all open arcs, using O(n²) work and O(n) memory.
    angles = sorted({(cmath.phase(z) + q*math.pi/2) % math.tau
                     for z in delta if z != 0 for q in (-1, 1)})
    best_code = (0,) * len(options)
    best = _sum([direct] + [a for a, b in options])
    if angles:
        for left, right in zip(angles, angles[1:] + [angles[0]+math.tau]):
            reference = cmath.exp(-.5j*(left+right))
            code = tuple(int((z*reference).real > 0) for z in delta)
            total = _sum([direct] + [ab[j] for j, ab in zip(code, options)])
            if abs(total) > abs(best) or (abs(total) == abs(best) and code < best_code):
                best_code, best = code, total
    return best_code, best
