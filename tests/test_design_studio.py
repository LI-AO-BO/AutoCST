"""Offline checks on the Design Studio snapshot, macros and result adapter."""
from types import SimpleNamespace
import unittest

import numpy as np

from autocst.design_studio import snapshot_s3p, circuit_macros, read_circuit


class CircuitResult:
    def __init__(self):
        self.data = {}
        for i in (1, 2):
            self.add(f"Wave\\Port Impedances\\Z{i}", "Impedance / Ohm", 50.)
            for j in (1, 2):
                value = {(1, 1): .25, (2, 1): .4, (1, 2): .2j, (2, 2): 0}[i, j]
                self.add(f"Wave\\S-Parameters\\S{i},{j}", "", value)
        for name, v, i in (("Port1", 1., .012), ("Port2", .32, -.0064),
                           ("AtRJ", .2, .001j), ("AtRT", .2, .002), ("AtCT", .2, .002j)):
            self.add("Branch\\FD Currents\\"+name, "Current / A", i)
            self.add("Branch\\FD Voltages\\"+name, "Voltage / V", v)

    def add(self, path, unit, value):
        key = "Tasks\\"+path
        self.data[key] = SimpleNamespace(treepath=key, run_id=0, xlabel="Frequency / GHz", ylabel=unit,
                                         get_xdata=lambda: [2.9997, 3., 3.0003], get_ydata=lambda: [0., value, .11])

    def get_run_ids(self, path):
        return [0] if path in self.data else []

    def get_result_item(self, path, *, run_id):
        return self.data[path]


class TestCircuit(unittest.TestCase):
    path = r"C:\workspace\test.s3p"
    params = dict(series_ohm=70, series_nh=1, series_pf=.3, parallel_ohm=1000, parallel_pf=.1)

    def test_order_and_fixed_frequency(self):
        s = np.array([[0, .1j, .2], [.27, .2j, -.1j], [.5, .2, 0]])
        text = snapshot_s3p(s, 3.)
        self.assertIn("padding", text)
        values = np.fromstring(" ".join(text.splitlines()[2:]), sep=" ").reshape(3, 19)
        np.testing.assert_allclose(values[:, 0], [2.9997, 3., 3.0003])
        for data in values[:, 1:]:
            np.testing.assert_allclose((data[::2]+1j*data[1::2]).reshape(3, 3), s)

    def test_invalid_networks(self):
        for s in (np.eye(2), np.eye(3)*1.1, np.full((3, 3), np.nan)):
            with self.assertRaises(ValueError):
                snapshot_s3p(s, 3)
        for f in (0, -1, np.inf, np.nan, True):
            with self.assertRaises(ValueError):
                snapshot_s3p(np.eye(3), f)

    def test_macros_and_shared_node(self):
        code = circuit_macros(self.path, 3., **self.params)
        self.assertEqual(list(code), ["setup", "wave", "branch"])
        self.assertEqual(code["setup"].count("With CircuitProbe"), 3)
        self.assertIn('Array("BLOCK", "RF", 2), Array("BLOCK", "RJ", 0), Array("BLOCK", "RT", 0), '
                      'Array("BLOCK", "CT", 0)', code["setup"])
        self.assertNotIn(".Update", code["setup"])
        for key in ("wave", "branch"):
            self.assertEqual(code[key].count(".Update"), 1)
            self.assertIn('.SetConstPortImpedance "2", "50", "0"', code[key])

    def test_only_positive_values_and_local_paths(self):
        for filename in ("x.s3p", r"D:\rate.s2p", r"Z:\a\..\b.s3p", r"\\server\share\file.s3p",
                         'C:\\f"ail.s3p', "D:\\a\nb.s3p"):
            with self.assertRaises(ValueError):
                circuit_macros(filename, 3., **self.params)
        for key in self.params:
            for value in (np.nan, 0, -1, np.inf, True, '"'):
                with self.assertRaises(ValueError):
                    circuit_macros(self.path, 3., **{**self.params, key: value})

    def test_power_wave_normalization_and_center_only(self):
        result = read_circuit(CircuitResult(), 3.)
        a = .8/np.sqrt(50)
        self.assertAlmostEqual(result["incident"], a)
        self.assertAlmostEqual(result["gap_v_per_sqrt_w"], .2/a)
        self.assertAlmostEqual(result["s"][0, 1], .2j)
        np.testing.assert_allclose(result["i_per_sqrt_w"], np.array([.001j, .002, .002j])/a)

    def test_wrong_run_axis_and_units_rejected(self):
        with self.assertRaises(ValueError):
            read_circuit(CircuitResult(), 3., run_id=1)
        for k, v in (("run_id", 1), ("treepath", "wrong"), ("xlabel", "Hz"), ("ylabel", "mV"),
                     ("get_xdata", lambda: [1., 2., 3.]), ("get_ydata", lambda: [0, np.nan, 0])):
            mod = CircuitResult()
            setattr(mod.data[r"Tasks\Branch\FD Voltages\AtCT"], k, v)
            with self.assertRaises(ValueError):
                read_circuit(mod, 3.)

    def test_source_and_probe_consistency(self):
        for key in ("Branch\\FD Voltages\\AtCT", "Wave\\Port Impedances\\Z1",
                    "Branch\\FD Voltages\\Port1", "Branch\\FD Currents\\Port2",
                    "Wave\\S-Parameters\\S2,1"):
            mod = CircuitResult()
            mod.data["Tasks\\"+key].get_ydata = lambda: [0, .91, 0]
            with self.assertRaises(ValueError):
                read_circuit(mod, 3.)


if __name__ == "__main__":
    unittest.main()
