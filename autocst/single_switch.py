"""Plan one-change calibrations and predict simultaneous changes on the same support."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .shunt_mix import ShuntMix, mix_shunts


def _finite_passive(values):
    if not np.isfinite(values).all() or (values.real < 0).any():
        raise ValueError("Expected finite, passive shunt admittances in siemens")


def single_change_plan(initial_s, alternate_s):
    """Return rows [reference, one change per distinct position in ascending order].

    Equal entries are fixed shunts. Specify the actual physical terminal order
    on both inputs. Compare the generated settings against native readbacks.
    """
    a, b = (np.asarray(x, dtype=complex) for x in (initial_s, alternate_s))
    if a.ndim != 1 or not a.size or a.shape != b.shape:
        raise ValueError("Expected two equally sized nonempty admittance vectors")
    _finite_passive(a)
    _finite_passive(b)
    sites = np.flatnonzero(a != b)
    if not sites.size:
        raise ValueError("No changes requested")
    rows = np.tile(a, (len(sites)+1, 1))
    rows[1+np.arange(len(sites)), sites] = b[sites]
    return rows


@dataclass(frozen=True)
class SwitchPrediction:
    """Zero-based terminal and row numbers. Both fits retain the full physical order."""

    sites: tuple[int, ...]
    rows: tuple[int, ...]
    coupled: ShuntMix
    independent_weights: np.ndarray

    def independent(self, observables):
        """Add each single difference to the reference without an interaction term."""
        x = np.asarray(observables, dtype=complex)
        w = self.independent_weights
        if x.ndim < 1 or x.shape[0] != w.size or not np.isfinite(x).all():
            raise ValueError("Expected finite complex observations for all rows")
        with np.errstate(over="ignore", invalid="ignore"):
            out = np.tensordot(w, x, axes=(0, 0))
        if not np.isfinite(out).all():
            raise ValueError("Nonfinite independent estimate")
        return out


def predict_switches(admittance_s, voltage_v, target_s, *, rcond=1.e-9):
    """Predict a subset of calibrated changes, with no partial target fits.

    Row 0 is the reference. Each other row changes exactly one unique shunt.
    Target entries must equal the reference or the corresponding alternate.
    Use the declared admittance values after independently verifying units,
    readbacks, phase, terminal identities, mesh and linear embedding.

    For p selected changes restrict the fit to those p columns and p+1 rows,
    then reconstruct *all* terminal voltages. No full network inversion.
    Unused calibration rows get exactly zero weight. The estimate relies on
    independent responses and a uniquely solvable common linear system.
    """
    y, v, q = (np.asarray(x, dtype=complex) for x in (admittance_s, voltage_v, target_s))
    if (y.ndim != 2 or len(y) < 2 or not y.shape[1] or y.shape != v.shape
            or q.shape != (y.shape[1],) or not np.isfinite(v).all()):
        raise ValueError("Expected two finite K by L tables and an L-vector target")
    _finite_passive(y)
    _finite_passive(q)
    if type(rcond) not in (float, int) or not math.isfinite(rcond) or not 0 < rcond < 1:
        raise ValueError("Invalid relative rank cutoff")
    flags = y[1:] != y[0]
    if (flags.sum(axis=1) != 1).any() or (flags.sum(axis=0) > 1).any():
        raise ValueError("Each row after the first must change one different shunt")
    mapping = {int(site): row for row, site in enumerate(np.nonzero(flags)[1], 1)}
    sites = tuple(int(j) for j in np.flatnonzero(q != y[0]))
    if any(j not in mapping or q[j] != y[mapping[j], j] for j in sites):
        raise ValueError("Target requests an uncalibrated shunt or state")
    rows = (0,) + tuple(mapping[j] for j in sites)
    w = np.zeros(len(y), complex)
    simple = np.zeros(len(y), complex)
    w[0] = 1.
    simple[0] = 1-len(sites)
    cond = 1.
    if sites:
        active = np.ix_(rows, sites)
        fit = mix_shunts(y[active], v[active], q[list(sites)], rcond=rcond)
        w[list(rows)] = fit.weights
        simple[list(rows[1:])] = 1.
        cond = fit.condition
    with np.errstate(over="ignore", invalid="ignore"):
        voltage = w @ v
        residual = w[list(rows)] @ ((y[list(rows)]-q)*v[list(rows)])
    if not np.isfinite(voltage).all() or not np.isfinite(residual).all():
        raise ValueError("Nonfinite combined terminals")
    return SwitchPrediction(sites, rows, ShuntMix(w, voltage, residual, cond), simple)
