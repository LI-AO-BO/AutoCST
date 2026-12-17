# [Project Name] AutoCST
# [File Name] field_envelope.py
# [Author] Codex
# [Last Updated] 2026-12-17
# [Purpose/Description] Bound complex far fields over a set of coupled reflection loads.
"""Offline angular bounds on a fixed network, independent of the load controller."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from autocst.reterminate import reterminate


@dataclass(frozen=True)
class FieldEnvelope:
    """Bounds use the same units as the phase-referenced input columns."""

    nominal_field: np.ndarray
    nominal_incident: np.ndarray
    load_wave_change_abs: np.ndarray
    field_change_abs: np.ndarray
    amplitude_lower: np.ndarray
    amplitude_upper: np.ndarray
    max_row_sum: float


def field_envelope(s, z_ref_ohm, y_s, gamma_radius, field_columns, *, drive=0, condition_limit=1e10):
    """Enclose the norm of a coherent two-polarization field for a unit incident wave.

    External ports precede independent shunts. One external port is excited, the
    others matched. For each load supply a proven bound on |Gamma - Gamma0|,
    where Gamma0 is the reflection at y_s. Source fields have shape (..., 2, N)
    in the same order as S, normalized per unit incident power-wave amplitude.
    All columns share frequency, observation grid, phase origin and port planes.
    Fixed S and fields may include direct radiation. Reciprocity is unnecessary.

    This sufficient test can be inconclusive. It uses floating-point arithmetic
    and does not account for errors in the input S matrix or the field columns.
    """
    network = reterminate(s, z_ref_ohm, y_s, condition_limit=condition_limit)
    n = len(network.external_s)
    if (isinstance(drive, (bool, np.bool_)) or not isinstance(drive, (int, np.integer))
            or not 0 <= drive < n):
        raise ValueError("Choose a zero-based external drive port")
    s = np.asarray(s, dtype=complex)
    z = np.asarray(z_ref_ohm, dtype=complex).real[n:]
    y = np.asarray(y_s, dtype=complex)
    r = np.asarray(gamma_radius, dtype=complex)
    if r.shape != y.shape or not np.isfinite(r).all() or np.any(r.imag != 0) or np.any(r.real < 0):
        raise ValueError("One finite, real, nonnegative reflection radius per load is required")
    columns = np.asarray(field_columns, dtype=complex)
    if (columns.shape[-2:] != (2, len(s)) or not columns.size
            or not np.all(np.isfinite(columns))):
        raise ValueError("Expected finite complex field columns of shape (..., 2, N)")

    a0 = network.incident[:, drive]
    with np.errstate(over="raise", invalid="raise", divide="raise"):
        identity = np.eye(len(y))
        gamma = (1-z*y)/(1+z*y)
        block = s[n:, n:]
        system = identity - gamma[:, None]*block
        if np.linalg.cond(system) > condition_limit:
            raise ValueError("Ill-conditioned nominal load feedback")
        # (I - Gamma0 S_LL) da = dGamma (b0 + S_LL da).
        # Taking absolute values after the first solve preserves nominal coupling.
        sensitivity = abs(np.linalg.solve(system, identity))*r.real
        feedback = sensitivity @ abs(block)
        rho = float(feedback.sum(axis=1).max())
        if not np.isfinite(rho) or rho >= 1 or (1+rho)/(1-rho) > condition_limit:
            raise ValueError("Inconclusive reflection enclosure: insufficient contraction margin")
        rhs = sensitivity @ abs(s[n:] @ a0)
        wave = np.linalg.solve(identity-feedback, rhs)
        # Correct a possible roundoff deficit in the nonnegative majorant.
        deficit = max(0., float(np.max(rhs+feedback @ wave-wave)))
        if deficit:
            wave += deficit/(1-rho)
        wave = np.maximum(wave, 0.)
        nominal = columns @ a0
        change = abs(columns[..., n:]) @ wave
        amplitude = np.linalg.norm(nominal, axis=-1)
        radius = np.linalg.norm(change, axis=-1)
        low, high = np.maximum(0., amplitude-radius), amplitude+radius
    if not all(np.isfinite(x).all() for x in (wave, nominal, change, low, high)):
        raise ValueError("Nonfinite field envelope")
    return FieldEnvelope(nominal, a0, wave, change, low, high, rho)
