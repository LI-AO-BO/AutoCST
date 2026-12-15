"""Single-frequency circuit check on a three-port CST Design Studio Touchstone block.

The network is sampled at one point only. Identical endpoint rows provide a
computational interval for the native task, never additional physical data.
"""
from __future__ import annotations

import math
from pathlib import PureWindowsPath

import numpy as np


def _positive(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0 or isinstance(value, (bool, np.bool_)):
        raise ValueError("Use a finite positive circuit value")
    return number


def _grid(frequency_ghz):
    f = _positive(frequency_ghz)
    lo, hi = f*(1.-1e-4), f*(1.+1e-4)
    if not (0 < lo < f < hi and math.isfinite(hi)):
        raise ValueError("Unrepresentable Design Studio frequency interval")
    return lo, f, hi


def snapshot_s3p(s, frequency_ghz):
    """Write RI rows in Touchstone three-port order, reference 50 ohms."""
    s = np.asarray(s, dtype=complex)
    if (s.shape != (3, 3) or not np.all(np.isfinite(s))
            or np.linalg.svd(s, compute_uv=False)[0] > 1.+1e-8):
        raise ValueError("Need a finite passive three-port with common real 50 ohm references")
    lines = ["! One frozen S matrix. Side rows are numerical padding, not frequency data.",
             "# GHz S RI R 50"]
    for f in _grid(frequency_ghz):
        for j, row in enumerate(s):
            prefix = f"{f:.17g}  " if j == 0 else "    "
            lines.append(prefix+"  ".join(f"{v.real:.17g} {v.imag:.17g}" for v in row))
    return "\n".join(lines)+"\n"


def _block(name, kind, x, y, path=None):
    code = f'With Block\n .Reset\n .Type "{kind}"\n .Name "{name}"\n'
    if path:
        code += f' .SetFile "{path}"\n'
    return code+f' .Position {x}, {y}\n .Create\nEnd With\n'


def _task(name, kind, lo, hi, excitation):
    return f'''Sub Main()
With SimulationTask
 .Reset
 .Type "{kind}"
 .Name "{name}"
 .Create
 .SetProperty "maximum frequency range", "False"
 .SetLocalUnit "Frequency", "GHz"
 .SetSweepData {lo:.17g}, {hi:.17g}, 3
 .SetProperty "parallelization", "None"
{excitation}
 .SetConstPortImpedance "2", "50", "0"
 .ValidateSetup
 .Update
End With
End Sub
'''


def circuit_macros(path, frequency_ghz, *, series_ohm, series_nh, series_pf, parallel_ohm, parallel_pf):
    """Render, but do not execute, three macros for a NEW, empty DS project.

    Connect external ports 1 and 2. Port 3 feeds a series RLC arm in parallel
    with an R and a C. The two native tasks use separate source conventions.
    """
    file = PureWindowsPath(path)
    if (not file.is_absolute() or len(file.drive) != 2 or not file.drive[0].isalpha()
            or file.suffix.lower() != ".s3p" or ".." in file.parts
            or any(ord(c) < 32 or c in '"<>|?*:' for c in str(file)[2:])):
        raise ValueError("Use an absolute local Windows .s3p path without macro delimiters")
    lo, _, hi = _grid(frequency_ghz)
    values = (series_ohm, series_nh, series_pf, parallel_ohm, parallel_pf)
    code = """Sub Main()
With Units
 .SetUnit "Frequency", "GHz"
 .SetUnit "Resistance", "Ohm"
 .SetUnit "Inductance", "nH"
 .SetUnit "Capacitance", "pF"
End With
"""
    code += _block("RF", "Touchstone", 50000, 50000, file)
    for j, y in enumerate((49900, 50100), 1):
        code += f'With ExternalPort\n .Reset\n .Name "{j}"\n .Position 49500, {y}\n .Create\nEnd With\n'
    nodes = [("RJ", "Resistor", 50800, 49600), ("LJ", "Inductor", 51100, 49600),
             ("CJ", "Capacitor", 51400, 49600), ("RT", "Resistor", 51100, 50000),
             ("CT", "Capacitor", 51100, 50400)]
    props = {"Resistor": "Resistance", "Inductor": "Inductance", "Capacitor": "Capacitance"}
    for (name, kind, x, y), value in zip(nodes, values, strict=True):
        code += _block(name, "CircuitBasic\\"+kind, x, y)
        code += (f'With Block\n .Reset\n .Name "{name}"\n'
                 f' .SetDoubleProperty "{props[kind]}", "{_positive(value):.17g}"\nEnd With\n')
    code += _block("Earth", "Ground", 51800, 50600)
    for net in [[("1", 0), ("RF", 0)], [("2", 0), ("RF", 1)],
                [("RF", 2), ("RJ", 0), ("RT", 0), ("CT", 0)],
                [("RJ", 1), ("LJ", 0)], [("LJ", 1), ("CJ", 0)],
                [("CJ", 1), ("RT", 1), ("CT", 1), ("Earth", 0)]]:
        pins = ", ".join(f'Array("{"EXTERNALPORT" if n.isdigit() else "BLOCK"}", "{n}", {p})' for n, p in net)
        code += f'With Net\n .Reset\n .AddComponentPorts "", Array({pins}), False\n .Apply\nEnd With\n'
    for name in ("RJ", "RT", "CT"):
        code += (f'With CircuitProbe\n .Reset\n .Name "At{name}"\n'
                 f' .SetBlockPin "B", "{name}", "1", True\n .Create\nEnd With\n')
    code += "End Sub\n"
    wave = _task("Wave", "S-Parameters", lo, hi, ''' .SetProperty "broadband sweep", "False"
 .SetConstPortImpedance "1", "50", "0"''')
    branch = _task("Branch", "AC", lo, hi, ''' .SetComplexPortExcitation "1", "1", "0"
 .SetPortSourceType "1", "Voltage"
 .SetPortSourceType "2", "None"''')
    return {"setup": code, "wave": wave, "branch": branch}


def read_circuit(module, frequency_ghz, *, run_id=0):
    """Read only the center of a closed schematic's results, enforcing units and a common native run."""
    grid = _grid(frequency_ghz)
    if type(run_id) is not int or run_id < 0:
        raise ValueError("Expected a nonnegative integer run identifier")

    def sample(path, unit):
        path = "Tasks\\"+path
        if run_id not in module.get_run_ids(path):
            raise ValueError(f"Missing {path} for run {run_id}")
        c = module.get_result_item(path, run_id=run_id)
        if c.treepath != path or c.run_id != run_id or c.xlabel != "Frequency / GHz" or c.ylabel != unit:
            raise ValueError(f"Unexpected identity or units for {path}")
        x, y = np.array(c.get_xdata(), dtype=float), np.array(c.get_ydata(), dtype=complex)
        if (x.shape != (3,) or y.shape != (3,) or not np.all(np.isfinite(y))
                or not np.allclose(x, grid, rtol=1e-12, atol=0)):
            raise ValueError(f"Invalid frequency data for {path}")
        return y[1]

    z = [sample(f"Wave\\Port Impedances\\Z{i}", "Impedance / Ohm") for i in (1, 2)]
    if not np.allclose(z, 50., rtol=1e-10, atol=0):
        raise ValueError("Unexpected external reference impedance")
    s = np.array([[sample(f"Wave\\S-Parameters\\S{i},{j}", "") for j in (1, 2)] for i in (1, 2)])
    pins = ("Port1", "Port2", "AtRJ", "AtRT", "AtCT")
    v = {n: sample("Branch\\FD Voltages\\"+n, "Voltage / V") for n in pins}
    i = {n: sample("Branch\\FD Currents\\"+n, "Current / A") for n in pins}
    # The AC task drives port 1 with a voltage. Convert its actual V and inward current to
    # the same incident wave basis as the separate matched S-parameter task.
    incident = (v["Port1"]+50*i["Port1"])/(2*np.sqrt(50.))
    if abs(incident) < 1e-15 or not np.isfinite(incident):
        raise ValueError("Vanishing or invalid AC excitation")
    reflected = (v["Port1"]-50*i["Port1"])/(2*np.sqrt(50.))
    received = (v["Port2"]-50*i["Port2"])/(2*np.sqrt(50.))
    if (abs(v["Port1"]-1) > 1e-5 or abs(v["Port2"]+50*i["Port2"]) > 1e-6
            or not np.allclose(np.array([reflected, received])/incident, s[:, 0], rtol=1e-6, atol=1e-7)):
        raise ValueError("AC source, termination or power-wave reference disagrees with S data")
    if any(abs(v[n]-v["AtRJ"]) > 1e-9 for n in ("AtRT", "AtCT")):
        raise ValueError("The three branch pins must share the same node")
    return {"frequency_ghz": grid[1], "run_id": run_id, "s": s, "ac_voltage": v, "ac_current": i,
            "incident": incident, "gap_v_per_sqrt_w": v["AtRJ"]/incident,
            "i_per_sqrt_w": np.array([i[n]/incident for n in pins[2:]])}
