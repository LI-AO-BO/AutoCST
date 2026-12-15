"""Power in a fixed spherical cap, using both polarizations of one native FFS grid."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import math

import numpy as np

from .farfield import Pattern


@dataclass(frozen=True)
class SectorPower:
    incident_w: float
    cap_w: float
    incident_fraction: float
    center_rule_w: float
    sphere_w: float
    radiation_error: float
    solid_angle_sr: float
    area_error_sr: float
    seam_intensity_relative: float


@lru_cache(maxsize=1)
def _quadrature():
    return np.polynomial.legendre.leggauss(64)


def _azimuth_width(delta, half_bin, angle):
    """Overlap with the wrapped interval [-angle, angle] for 0 <= delta <= pi."""
    high, low = delta+half_bin, delta-half_bin
    direct = np.maximum(0., np.minimum(high, angle)-np.maximum(low, -angle))
    wrapped = np.maximum(0., high-(2*math.pi-angle))
    return direct+wrapped


def _areas(theta, phi, axis, azimuth, radius):
    """Solid angles of native bins and their intersection with the cap, without a seam copy."""
    half = math.pi/(2*(len(theta)-1))
    width = 2*math.pi/len(phi)
    low, high = np.maximum(0., theta-half), np.minimum(math.pi, theta+half)
    bins = (np.cos(low)-np.cos(high))*width
    if radius == math.pi:
        whole = np.broadcast_to(bins, (len(phi),len(theta)))
        return bins, whole, whole
    # Use the antipodal complement for caps larger than one hemisphere.
    reverse = radius > math.pi/2
    if reverse:
        axis, azimuth, radius = math.pi-axis, azimuth+math.pi, math.pi-radius
    delta = abs((phi-azimuth+math.pi) % (2*math.pi)-math.pi)
    weights = np.zeros((len(phi),len(theta)))
    nodes, coeff = _quadrature()
    # A latitude is either fully included, fully excluded, or inside this partial band.
    start = abs(axis-radius)
    end = min(axis+radius, 2*math.pi-axis-radius)
    for j,(a,b) in enumerate(zip(low,high)):
        if axis < radius and a < start:
            weights[:,j] += width*(math.cos(a)-math.cos(min(b,start)))
        if axis+radius > math.pi and b > end:
            weights[:,j] += width*(math.cos(max(a,end))-math.cos(b))
        left,right = max(a,start),min(b,end)
        if right <= left+1e-14 or axis == 0 or axis == math.pi:
            continue
        # Integrate azimuthal overlap in cos(theta). Change only the geometry of
        # the integration weights. No field value is fitted at the cap boundary.
        u,v = math.cos(right),math.cos(left)
        if u >= v:
            continue
        mu = ((u+v)+(v-u)*nodes[:,None])*.5
        denominator = math.sin(axis)*np.sqrt(np.maximum(np.finfo(float).tiny,1.-mu*mu))
        cos_alpha = (math.cos(radius)-math.cos(axis)*mu)/denominator
        alpha = np.arccos(np.clip(cos_alpha,-1.,1.))
        arc = _azimuth_width(delta[None,:],width/2,alpha)
        weights[:,j] += .5*(v-u)*np.einsum("i,ij->j",coeff,arc)
    if reverse:
        weights = bins-weights
    if np.min(weights)<-1e-12 or np.max(weights-bins)>1e-12:
        raise ValueError("Numerical error in clipped solid angles")
    projected = (math.cos(axis)*np.cos(theta)[None,:]
                 + math.sin(axis)*np.cos(delta)[:,None]*np.sin(theta)[None,:])
    d = projected-math.cos(radius)
    centers = np.where(d>1e-12,1.,np.where(d< -1e-12,0.,.5))
    if reverse:
        centers = 1.-centers
    return bins, np.clip(weights, 0., bins), centers*bins


def sector_power(pattern: Pattern, theta_deg, phi_deg, half_angle_deg, *, epsilon_r=1., mu_r=1.):
    """Integrate a cap centered on the requested direction, independent of the peak.

    Supply a native, equally spaced, complete CST sphere with peak E at 1 m and
    positive incident/radiated powers. Azimuth includes the 0 and 360 degree seam.
    The closure sample is checked but counted once. Bin intensity is held constant.
    Compare different native steps, header radiation and center-rule integration.
    The area error only tests the angular weights, never the underlying fields.
    """
    values = (theta_deg,phi_deg,half_angle_deg,pattern.incident_w,pattern.radiated_w)
    if (any(type(x) not in (int,float) or not math.isfinite(x) for x in values)
            or not 0 <= theta_deg <= 180 or not 0 <= phi_deg <= 360
            or not 0 < half_angle_deg <= 180 or min(pattern.incident_w,pattern.radiated_w)<=0):
        raise ValueError("Invalid direction, cone half-angle or reference powers")
    phi,theta = np.asarray(pattern.phi_deg),np.asarray(pattern.theta_deg)
    for axis,limit in ((phi,360.),(theta,180.)):
        if (axis.ndim!=1 or axis.size<3 or not np.isrealobj(axis)
                or not np.allclose(axis,np.linspace(0.,limit,axis.size),atol=1e-7,rtol=0)):
            raise ValueError("Need equally spaced full-sphere axes in degrees including the seam")
    if pattern.field.shape!=(phi.size,theta.size,2) or not np.all(np.isfinite(pattern.field)):
        raise ValueError("Need both finite field components at each sample")
    t,p,r = map(math.radians,(theta_deg,phi_deg,half_angle_deg))
    try:
        with np.errstate(over="raise",invalid="raise",divide="raise"):
            intensity = pattern.intensity(epsilon_r=epsilon_r,mu_r=mu_r)
            peak = float(np.max(intensity))
            if not 0 < peak < math.inf:
                raise ValueError("No usable far-field intensity")
            seam = float(np.max(abs(intensity[0]-intensity[-1]))/peak)
            # Use the exact registered grid after checking its stored coordinates.
            bins,area,centers = _areas(np.linspace(0.,math.pi,theta.size),
                                       np.linspace(0.,2*math.pi,phi.size)[:-1],t,p,r)
            field = intensity[:-1]
            sphere = float(np.sum(bins*field))
            cap = float(np.sum(area*field))
            by_center = float(np.sum(centers*field))
            omega = 4*math.pi*math.sin(r/2)**2
            area_error = abs(float(area.sum())-omega)
            fraction = cap/pattern.incident_w
            error = abs(sphere/pattern.radiated_w-1.)
    except (OverflowError, FloatingPointError) as exc:
        raise ValueError("Sector calculation outside numerical range") from exc
    if (not all(math.isfinite(q) for q in (sphere,cap,by_center,area_error,fraction,error,seam))
            or sphere<=0 or cap < -sphere*1e-12 or cap > sphere*(1.+1e-12)):
        raise ValueError("Invalid integrated power")
    return SectorPower(pattern.incident_w,cap,fraction,by_center,sphere,error,omega,area_error,seam)
