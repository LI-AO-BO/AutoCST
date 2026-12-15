"""Passive single-frequency voltage sampling added to the original load reference planes."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .reterminate import LoadedResponse, reterminate


@dataclass(frozen=True)
class CapacitivePickup:
    """A series coupling capacitor followed by a positive-real input. exp(+jwt), SI throughout.

    C=0 disconnects the branch. The receiver voltage is measured across the input impedance.
    A separate high-impedance monitor of the original terminal is not part of this branch.
    """
    frequency_hz: float
    coupling_f: float
    input_ohm: complex

    def __post_init__(self):
        for value in (self.frequency_hz, self.coupling_f):
            if isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, float, np.integer, np.floating)):
                raise ValueError("Expected a scalar real frequency and capacitance")
        if (not math.isfinite(self.frequency_hz) or self.frequency_hz <= 0
                or not math.isfinite(self.coupling_f) or self.coupling_f < 0):
            raise ValueError("Use finite positive Hz and finite nonnegative F")
        if isinstance(self.input_ohm, (bool, np.bool_)) or not isinstance(self.input_ohm, (int, float, complex, np.number)):
            raise ValueError("Use one complex impedance in ohms")
        z = complex(self.input_ohm)
        if not (z.real > 0 and math.isfinite(abs(z))):
            raise ValueError("The receiver input must have finite impedance and strictly positive resistance")
        if self.coupling_f:
            w_c = math.tau*float(self.frequency_hz)*float(self.coupling_f)
            if not 0 < w_c < math.inf or not math.isfinite(1/w_c):
                raise ValueError("Unrepresentable coupling reactance")
            if (not math.isfinite(abs(self.transfer)) or abs(self.transfer) == 0
                    or not math.isfinite(abs(self.admittance_s)) or self.admittance_s.real <= 0):
                raise ValueError("Unrepresentable pickup admittance or gain")

    @property
    def admittance_s(self) -> complex:
        if not self.coupling_f:
            return 0j
        return 1/(complex(self.input_ohm) - 1j/(math.tau*float(self.frequency_hz)*float(self.coupling_f)))

    @property
    def transfer(self) -> complex:
        """Ratio of the receiver phasor to the already loaded terminal phasor."""
        return self.admittance_s*complex(self.input_ohm)

    def recover(self, receiver_v):
        """De-embed an ideal input voltage. Does not remove circuit loading or estimate noise."""
        if not self.coupling_f:
            raise ValueError("No observation through a disconnected capacitor")
        with np.errstate(over="raise", invalid="raise", divide="raise"):
            out = np.asarray(receiver_v, dtype=complex)/self.transfer
        if not np.all(np.isfinite(out)):
            raise ValueError("Invalid observation")
        return out


@dataclass(frozen=True)
class PickupResponse:
    loaded: LoadedResponse
    receiver_voltage: np.ndarray
    receiver_w: np.ndarray


def with_pickups(s, z_ref_ohm, y_s, pickups, *, frequency_hz):
    """One branch per independent terminal. RMS V and real W for each unit external incident column.

    Scale voltages by sqrt(P_incident_W), powers by P_incident_W. The caller supplies a complete
    S matrix at frequency_hz. Use a separate closure for each distinct switch configuration.
    """
    taps = tuple(pickups)
    y = np.asarray(y_s, dtype=complex)
    if (not taps or y.shape != (len(taps),) or np.any(y.real < 0) or not np.all(np.isfinite(y))
            or not all(isinstance(t, CapacitivePickup) and t.frequency_hz == frequency_hz for t in taps)):
        raise ValueError("Provide one same-frequency pickup per passive shunt")
    branch = np.array([t.admittance_s for t in taps])
    result = reterminate(s, z_ref_ohm, y+branch)
    with np.errstate(over="raise", invalid="raise"):
        voltage = result.load_voltage*np.array([t.transfer for t in taps])[:, None]
        power = abs(result.load_voltage)**2*branch.real[:, None]
    if not np.all(np.isfinite(voltage)) or not np.all(np.isfinite(power)):
        raise ValueError("Nonfinite pickup response")
    return PickupResponse(result, voltage, power)
