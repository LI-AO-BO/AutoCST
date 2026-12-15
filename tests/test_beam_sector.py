"""Analytic spherical caps at polar, seam and non-grid directions."""
from dataclasses import replace
import math
import unittest

import numpy as np

from autocst.farfield import Pattern, wave_impedance
from autocst.beam_sector import sector_power


def pattern(step=3, az=3, eps=1., beam=None):
    theta = np.linspace(0.,180.,180//step+1)
    phi = np.linspace(0.,360.,360//az+1)
    p,t = np.deg2rad(phi)[:,None],np.deg2rad(theta)[None,:]
    strength = np.full((len(phi),len(theta)),.4/(4*math.pi))
    if beam is not None:
        a,b = map(math.radians,beam)
        proj = math.cos(a)*np.cos(t)+math.sin(a)*np.sin(t)*np.cos(p-b)
        strength *= 7*((1.+proj)/2)**6
    x = np.sqrt(wave_impedance(eps)*strength)
    field = np.stack([1j*x,x],axis=-1)
    return Pattern("analytic",(0.,0.,0.),1.e9,.4,.45,.5,phi,theta,field)


class TestSector(unittest.TestCase):
    def test_uniform_partial_bins_azimuth_wrap_and_poles(self):
        p = pattern(3,5)
        for a,b,r in [(0,0,15),(180,360,21),(45.22,.05,14.83),(90,359.5,90),
                      (20,354,40),(170,90,55),(80.1,320,175),(14,33,1.1),
                      (80,202,180),(0,350,170),(180,210,170),(90,222,8)]:
            q = sector_power(p,a,b,r)
            portion = .5*(1.-math.cos(math.radians(r)))
            self.assertLess(q.area_error_sr,1e-6)
            self.assertAlmostEqual(q.cap_w,.4*portion,delta=1e-7)
            self.assertAlmostEqual(q.incident_fraction,.8*portion,delta=2e-7)
            self.assertAlmostEqual(q.sphere_w,.4,places=12)
            self.assertAlmostEqual(q.radiation_error,0.,places=12)
            self.assertEqual(q.seam_intensity_relative,0.)
            if r==180:
                self.assertAlmostEqual(q.center_rule_w,q.sphere_w)
        self.assertGreater(abs(sector_power(p,15,0,15).center_rule_w-sector_power(p,15,0,15).cap_w),1e-6)

    def test_off_axis_lobe_in_lossless_medium(self):
        a,b,r = 29.52,358.8,15
        expected = .8*(1.-((1+math.cos(math.radians(r)))/2)**7)
        for step in (1,3):
            p = pattern(step,step,eps=1.8,beam=(a,b))
            q = sector_power(p,a,b,r,epsilon_r=1.8)
            self.assertAlmostEqual(q.incident_fraction,expected,delta=1e-4)
            self.assertAlmostEqual(q.cap_w,sector_power(p,a,b,r).cap_w*math.sqrt(1.8))
            self.assertLess(q.radiation_error,1.e-3)
            mir = sector_power(p,180-a,(b+180)%360,180-r,epsilon_r=1.8)
            self.assertAlmostEqual(q.cap_w+mir.cap_w,q.sphere_w,places=11)
            self.assertAlmostEqual(q.center_rule_w+mir.center_rule_w,q.sphere_w,places=11)
            self.assertAlmostEqual(sector_power(p,a,360,r).cap_w,sector_power(p,a,0,r).cap_w,places=11)

    def test_unmatched_seam_and_inconsistent_header_are_reported(self):
        p = pattern()
        p.field[-1] *= 2
        q = sector_power(replace(p,radiated_w=.2),50,90,45)
        self.assertAlmostEqual(q.seam_intensity_relative,.75)
        self.assertAlmostEqual(q.radiation_error,1.)
        self.assertAlmostEqual(q.sphere_w,.4)

    def test_invalid_sector_and_measurements(self):
        p = pattern()
        for args in [(-1,0,15),(181,1,1),(10,-1,4),(30,361,20),(20,30,0),(0,0,200),
                     (0,np.nan,15),(0,True,1)]:
            with self.assertRaises(ValueError):
                sector_power(p,*args)
        for f in (replace(p,field=p.field[1:]),replace(p,theta_deg=p.theta_deg[::-1]),
                  replace(p,field=np.zeros_like(p.field)),replace(p,field=np.full_like(p.field,np.inf)),
                  replace(p,incident_w=0),replace(p,radiated_w=np.nan)):
            with self.assertRaises(ValueError):
                sector_power(f,0,0,30)
