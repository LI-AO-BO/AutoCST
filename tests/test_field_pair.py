"""Known powers, source-phase alignment and invalid inputs on synthetic complex grids."""
from dataclasses import replace
import math
import unittest

import numpy as np

from autocst.farfield import Pattern, wave_impedance
from autocst.field_pair import field_pair, port_waves


def constant(a=1.,b=0.,pin=1.):
    phi,theta = np.linspace(0,360,73),np.linspace(0,180,37)
    f = np.empty((len(phi),len(theta),2),dtype=complex)
    f[:] = np.array([a,b])*math.sqrt(2*wave_impedance()/(4*math.pi))
    return Pattern("fixture",(0.,0.,0.),1e9,abs(a)**2+abs(b)**2,1.,pin,phi,theta,f)


class TestPair(unittest.TestCase):
    def test_signed_input_current_and_real_reference(self):
        a,b = .7+.4j,.23-.11j
        for z in (50.,75.):
            v,i = (a+b)*math.sqrt(2*z),(a-b)*math.sqrt(2/z)
            u,w = port_waves(v,i,z)
            self.assertAlmostEqual(u,a)
            self.assertAlmostEqual(w,b)
            self.assertAlmostEqual(abs(u)**2-abs(w)**2,.5*(v*i.conjugate()).real)
            self.assertAlmostEqual(port_waves(v,-i,z)[0],b)
        for z in (-1.,0.,1j,float("nan"),True):
            with self.assertRaises(ValueError):
                port_waves(1.,0.,z)
        with self.assertRaises(ValueError):
            port_waves(float("nan"),0j,50.)

    def compare(self,a,b,**kwargs):
        return field_pair(a,b,phase_first_deg=0,phase_second_deg=0,**kwargs)

    def test_common_reversed_and_interference(self):
        p = constant()
        same = self.compare(p,p)
        self.assertEqual(same.difference_share,0.)
        self.assertAlmostEqual(same.half_sum,1.)
        opposite = self.compare(p,constant(-1.))
        self.assertEqual(opposite.difference_share,1.)
        self.assertAlmostEqual(opposite.half_difference,1.)
        a = self.compare(p,constant(.5))
        b = self.compare(constant(.5),p)
        self.assertAlmostEqual(a.first,1.)
        self.assertAlmostEqual(a.second,.25)
        self.assertAlmostEqual(a.half_sum,.75**2)
        self.assertAlmostEqual(a.half_difference,.25**2)
        self.assertAlmostEqual(a.cross,.375)
        self.assertAlmostEqual(a.difference_share,.1)
        self.assertAlmostEqual(a.cross,-b.cross)
        self.assertLess(a.closure_error,1e-14)

    def test_polarizations_and_source_normalization(self):
        s = self.compare(constant(),constant(0.,1j))
        self.assertAlmostEqual(s.difference_share,.5)
        q = field_pair(constant(),constant(-2j,pin=4.),phase_first_deg=0,phase_second_deg=-90.)
        self.assertAlmostEqual(q.half_sum,1.)
        self.assertLess(q.difference_share,1e-28)

    def test_arbitrary_cap_and_empty_region(self):
        q=self.compare(constant(),constant(1j),theta_deg=67.23,phi_deg=359.3,half_angle_deg=41.)
        self.assertAlmostEqual(q.half_sum+q.half_difference,(1.-math.cos(math.radians(41.)))/2,places=7)
        self.assertAlmostEqual(q.difference_share,.5)
        a=constant()
        a.field[:,:6]=0.
        z=self.compare(a,a,half_angle_deg=5.)
        self.assertIsNone(z.difference_share)

    def test_incompatible_samples_and_inputs(self):
        p=constant(1.,1j)
        for other in [replace(p,position_m=(1.,0.,0.)),replace(p,frequency_hz=1.),
                      replace(p,incident_w=0.),replace(p,theta_deg=p.theta_deg+.01)]:
            with self.assertRaises(ValueError):
                self.compare(p,other)
        bad=constant()
        bad.field[-1]*=-1
        with self.assertRaisesRegex(ValueError,"seam"):
            self.compare(p,bad)
        with self.assertRaises(ValueError):
            field_pair(p,p,phase_first_deg=0.,phase_second_deg=float("nan"))
        with self.assertRaises(ValueError):
            self.compare(p,p,half_angle_deg=-1)

if __name__=="__main__":
    unittest.main()
