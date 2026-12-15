"""Independent, finite load changes on a fixed linear multiport at one frequency."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .reterminate import reterminate


@dataclass(frozen=True)
class ShuntSteps:
    external_s: np.ndarray
    delta_s: np.ndarray
    voltage_ratio: np.ndarray
    condition_bound: np.ndarray


def independent_shunt_steps(s, z_ref_ohm, y_s, proposed_s, *, condition_limit=1e10):
    """Replace each shunt separately and return all changes, with the original state as reference.

    External ports come first. Each entry of proposed_s is the new admittance in siemens
    for that load alone. delta_s[i,j,k] refers to output i, excitation j and changed load k.
    voltage_ratio[k] maps the old terminal voltage at k to its new value. This factor is
    defined even if an excitation puts a null at that load. Real positive reference
    impedances and fixed linear geometry are required. Reciprocity is not required.
    """
    if not math.isfinite(condition_limit) or condition_limit < 1:
        raise ValueError("Expected a finite condition limit >= 1")
    net = reterminate(s, z_ref_ohm, y_s, condition_limit=condition_limit)
    s = np.asarray(s, dtype=complex)
    y = np.asarray(y_s, dtype=complex)
    new = np.asarray(proposed_s, dtype=complex)
    if new.shape != y.shape or not np.all(np.isfinite(new)) or np.any(new.real < 0):
        raise ValueError("One finite passive replacement admittance per original shunt is required")
    n = len(net.external_s)
    z = np.asarray(z_ref_ohm, dtype=complex).real[n:]
    block = s[n:, n:]
    eye = np.eye(len(y))
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        g = (1-z*y)/(1+z*y)
        next_g = (1-z*new)/(1+z*new)
        # This form also retains changes too small to resolve by subtracting two similar reflections.
        change = (2*z/(1+z*y))*((y-new)/(1+z*new))
        a = eye - g[:, None]*block
        x = np.linalg.solve(a, eye)
        r = block @ x
        feedback = change*np.diag(r)
        denom = 1-feedback
        if np.any(abs(denom) < (1+abs(feedback))/condition_limit):
            raise ValueError("A replacement is too close to a singular closure")
        scale = change/denom
        # Replacing row k of A updates its inverse by a scaled outer product
        # X[:,k] R[k,:]. Bound the infinity condition without refactoring every case.
        base_norm = np.linalg.norm(a, ord=np.inf)
        changed_rows = np.sum(abs(eye-next_g[:, None]*block), axis=1)
        extra = np.max(abs(x), axis=0)*abs(scale)*np.sum(abs(r), axis=1)
        bound = np.maximum(base_norm, changed_rows)*(np.linalg.norm(x, ord=np.inf)+extra)
        if np.any(bound > condition_limit) or not np.all(np.isfinite(bound)):
            raise ValueError("Cannot establish a well-conditioned replacement")
        forward = s[n:] @ net.incident
        delta = np.einsum("ik,k,kj->ijk", s[:n, n:] @ x, scale, forward)
        ratio = ((1+z*y)/(1+z*new))/denom
    if not all(np.all(np.isfinite(data)) for data in (ratio, delta)):
        raise ValueError("Nonfinite replacement response")
    return ShuntSteps(net.external_s, delta, ratio, bound)
