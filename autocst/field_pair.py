"""Coherent comparison of two CST far fields, keeping the interference term."""
from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np

from .beam_sector import _areas, sector_power
from .farfield import Pattern, wave_impedance


@dataclass(frozen=True)
class PairPower:
    """Fractions of incident power, except the share within the selected region."""

    first: float
    second: float
    half_sum: float
    half_difference: float
    cross: float
    difference_share: float | None
    closure_error: float


def port_waves(peak_voltage_v, peak_current_a, reference_ohm):
    """Incident and reflected RMS power waves in sqrt(W) at a single real reference.

    Current must point into the structure. S and the two terminal samples
    must use the same reference plane. Use an external excitation port, not
    a voltage across an internal load.
    """
    if (type(reference_ohm) not in (int,float) or not 0 < reference_ohm < math.inf
            or any(isinstance(q,bool) or not isinstance(q,(int,float,complex,np.number))
                   or not np.isfinite(q) for q in (peak_voltage_v,peak_current_a))):
        raise ValueError("Need finite peak phasors and a positive real reference")
    v, i = complex(peak_voltage_v),complex(peak_current_a)
    z = math.sqrt(reference_ohm)
    a,b = ((v/z+s*z*i)/(2*math.sqrt(2.)) for s in (1,-1))
    if not np.isfinite([a,b]).all():
        raise ValueError("Power waves outside numerical range")
    return a,b


def field_pair(first: Pattern, second: Pattern, *, phase_first_deg, phase_second_deg,
               theta_deg=0., phi_deg=0., half_angle_deg=180., epsilon_r=1., mu_r=1.):
    """Integrate the half sum and half difference of aligned complex fields.

    Use a fixed source port, polarity and phase origin with peak E at 1 m.
    Specify both incident wave phases in degrees. Each field is divided by
    the actual complex incident wave in sqrt(W). Both transverse components
    are kept. The default region is the full sphere. An optional cap is
    centered on (theta_deg, phi_deg) with partial solid-angle weights.

    Changing state can also affect feed current and edge scattering. The
    half sum cannot by itself isolate radiation from any physical component.
    """
    first.require_same_grid(second)
    if (any(type(x) not in (float, int) or not math.isfinite(x) for x in
            (phase_first_deg,phase_second_deg,first.frequency_hz)) or first.frequency_hz <= 0 or
            len(first.position_m)!=3 or not np.isfinite(first.position_m).all()):
        raise ValueError("Invalid incident phases, frequency or phase origin")
    p = []
    for row in (first,second):
        p.append(sector_power(row, theta_deg,phi_deg,half_angle_deg,
                              epsilon_r=epsilon_r,mu_r=mu_r).incident_fraction)
        if not np.allclose(row.field[0],row.field[-1],rtol=1e-6,atol=1e-8):
            raise ValueError("Inconsistent complex seam")
    angles = tuple(map(math.radians,(theta_deg,phi_deg,half_angle_deg)))
    _,area,_ = _areas(np.linspace(0.,math.pi,len(first.theta_deg)),
                      np.linspace(0.,2*math.pi,len(first.phi_deg))[:-1],*angles)
    scale = area/(2*wave_impedance(epsilon_r,mu_r))

    def aligned(pattern, phase):
        return pattern.field[:-1] * (np.exp(-1j*math.radians(phase%360))/math.sqrt(pattern.incident_w))

    def inner(a,b):
        return float(np.sum(scale*np.sum((a.conj()*b).real,axis=-1)))

    try:
        with np.errstate(over="raise",invalid="raise",divide="raise"):
            a = aligned(first,phase_first_deg)
            b = aligned(second,phase_second_deg)
            c,d = (a+b)*.5, (a-b)*.5
            common,change,cross = inner(c,c),inner(d,d),2*inner(c,d)
            total = common+change
            residual = max(abs(p[0]-(total+cross)),abs(p[1]-(total-cross)))
            share = change/total if total else None
    except (FloatingPointError,OverflowError) as exc:
        raise ValueError("Pair outside numerical range") from exc
    if (not all(math.isfinite(q) for q in (*p,common,change,cross,total,residual)) or
            min(common,change)<0 or residual > 1e-10*max(1.,*p)):
        raise ValueError("Failed power identity for the selected region")
    return PairPower(p[0],p[1],common,change,cross,share,residual)
