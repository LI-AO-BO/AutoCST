"""Analytic passive networks, including a counterexample with coupled loads."""
import unittest

import numpy as np

from autocst.reterminate import reterminate
from autocst.shunt_balance import shunt_balance
from autocst.switch_estimate import switch_estimate


class TestSwitchEstimate(unittest.TestCase):
    y = np.array([.01j, .002])
    z = np.array([.03j, .024+.002j])
    ref = [50., 60., 43., 75.]
    bits = np.array([[0,0], [1,1], [1,0], [0,1]])

    def solve(self, coupling):
        s = np.array([[.02, .03j, .33j, .14],
                      [.03j, .05, .17, -.2j],
                      [.33j, .17, .12, coupling],
                      [.14, -.2j, coupling, -.04j]])
        self.assertLess(np.linalg.norm(s,2),1)
        runs = [reterminate(s, self.ref, np.where(b, self.z, self.y)) for b in self.bits]
        u, v = runs[0].load_voltage, runs[1].load_voltage
        observed = np.stack([q.external_s-runs[0].external_s for q in runs])
        result = switch_estimate(self.y, self.z, u, v, self.bits)
        self.assertEqual(result.tangent.shape, (4,2,2))
        np.testing.assert_allclose(result.two_state[:2], observed[:2], atol=1e-14)
        for i,b in enumerate(self.bits):
            cross = shunt_balance(runs[0].external_s, runs[i].external_s, self.y,
                                  np.where(b,self.z,self.y), u, runs[i].load_voltage)
            np.testing.assert_allclose(result.tangent[i], cross.tangent, atol=1e-14)
            np.testing.assert_allclose(cross.exchange, observed[i], atol=1e-14)
        return observed,result,u,v

    def test_noninteracting_loads(self):
        actual,q,_,_ = self.solve(0.)
        np.testing.assert_allclose(q.two_state,actual,atol=1e-14)
        self.assertGreater(np.max(abs(q.tangent-actual)),.01)

    def test_interaction_is_not_calibrated(self):
        actual,q,u,v = self.solve(.22j)
        self.assertGreater(np.max(abs(q.two_state[2:]-actual[2:])),.001)
        self.assertGreater(np.max(abs(q.two_state[2]-q.two_state[2].T)),1e-5)
        sign = np.array([[-1],[1]])
        z = switch_estimate(self.y,self.z,sign*u,sign*v,self.bits.astype(bool))
        np.testing.assert_allclose(z.two_state,q.two_state)
        np.testing.assert_allclose(z.tangent,q.tangent)

    def test_single_shunt_and_literal_transpose(self):
        a,b = np.array([[1j]]),np.array([[1.+1j]])
        q = switch_estimate([0],[.25],a,b,[[1]])
        self.assertEqual(q.tangent.item(),.125)
        self.assertEqual(q.two_state.item(),.125-.125j)
        s = switch_estimate([0],[0],a,b,[[1]])
        self.assertEqual(s.two_state.item(),0.)

    def test_reject_ambiguous_states_and_unusable_data(self):
        u = np.eye(2)
        for states in ([0,1], [[0]], np.empty((0,2)), [[0,.01]], [[-1,1]], [["0","1"]], [[0,1j]]):
            with self.assertRaises(ValueError):
                switch_estimate(self.y,self.z,u,u,states)
        for v in (u[:,0],u[:,0:1],np.ones((2,3)),u*np.nan):
            with self.assertRaises(ValueError):
                switch_estimate(self.y,self.z,u,v,[[0,1]])
        for y in ([0,-.01],[0,np.nan],[0,np.inf],[0]):
            with self.assertRaises(ValueError):
                switch_estimate(y,self.z,u,u,[[0,1]])
        with self.assertRaises(ValueError):
            switch_estimate([0],[1e306],[[1e306]],[[0]],[[1]])


if __name__=="__main__":
    unittest.main()
