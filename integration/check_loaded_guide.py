"""Recheck a saved, single parallel RC waveguide run using only native 1D data."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from autocst.lumped import lumped_metadata
from autocst.research_service import ResearchService
from autocst.saved_results import SavedResults


def check(curves: SavedResults, name: str, resistance_ohm: float, capacitance_pf: float) -> dict:
    """Peak-phasor and two-port energy checks for this single-mode vacuum guide only."""
    if resistance_ohm <= 0 or capacitance_pf <= 0:
        raise ValueError("Require a positive parallel R and C")
    root = "1D Results\\"
    power = root + "Power\\Excitation [1]\\"
    signals = {
        "i": (root + f"Lumped Elements\\Currents\\{name} [1]", "Current / A"),
        "v": (root + f"Lumped Elements\\Voltages\\{name} [1]", "Voltage / V"),
        "z": (root + f"Lumped Elements\\Impedances\\{name} [1]", "Impedance / Ohm"),
        "p": (power + f"Loss per Lumped Element\\Loss in element {name}", "W"),
        "stim": (power + "Power Stimulated", "W"),
        "r": (root + "S-Parameters\\S1,1", ""),
        "t": (root + "S-Parameters\\S2,1", ""),
    }
    f, values, hashes = None, {}, {}
    for key, (path, units) in signals.items():
        row = curves.curve(path, limit=2048)
        x = np.array(row["x"])
        if row["xlabel"] != "Frequency / GHz" or row["ylabel"] != units:
            raise ValueError(f"Unexpected axis or units for {key}")
        if len(x) != row["sample_count"] or len(x) < 2 or np.any(np.diff(x) <= 0):
            raise ValueError("Require complete increasing frequency grids")
        if f is None:
            f = x
        # S-parameter frequencies can be float32. Do not interpolate misaligned grids.
        if x.shape != f.shape or not np.allclose(x, f, rtol=0, atol=1e-6):
            raise ValueError("Frequency grids differ by more than 1 kHz")
        values[key] = np.array(row["real"]) + 1j * np.array(row["imag"])
        hashes[key] = row["curve_sha256"]
    i, v, z, p, stim, s11, s21 = (values[k] for k in ("i", "v", "z", "p", "stim", "r", "t"))
    if np.any(np.abs(i) < 1e-12) or np.any(stim.real <= 0) or np.any(p.real < 0):
        raise ValueError("Power normalization or V/I is ill-conditioned")
    if np.any(np.abs(stim.imag) > 1e-12) or np.any(np.abs(p.imag) > 1e-12):
        raise ValueError("Expected real stimulated and dissipated power")
    ideal = 1 / (1 / resistance_ohm + 2j * np.pi * f * 1e9 * capacitance_pf * 1e-12)
    def peak(a):
        return float(np.max(np.abs(a)))
    errors = {
        "vi_vs_native_z_ohm": peak(v / i - z),
        "vi_vs_parallel_rc_relative": peak((v / i - ideal) / ideal),
        "peak_phasor_loss_w": peak(0.5 * (v * i.conj()).real - p.real),
        "two_port_balance_fraction": peak(1 - np.abs(s11)**2 - np.abs(s21)**2 - p.real / stim.real),
    }
    # Engineering regression limits selected after a benchmark. No convergence claim.
    limits = {"vi_vs_native_z_ohm": 1e-6, "vi_vs_parallel_rc_relative": 0.01,
              "peak_phasor_loss_w": 1e-6, "two_port_balance_fraction": 0.01}
    return {"passed": all(value <= limits[key] for key, value in errors.items()),
            "sample_count": len(f), "stimulated_w": [float(stim.real.min()), float(stim.real.max())],
            "max_errors": errors, "regression_limits": limits, "curve_sha256": hashes}


def audit(root: Path, run_id: str) -> dict:
    store = ResearchService(root).store
    job = store.run(run_id)["job"]
    elements = lumped_metadata(job.get("lumped_elements", []), job["parameters"])["elements"]
    if job["kind"] != "waveguide" or len(elements) != 1 or elements[0]["type"] != "rlcparallel":
        raise ValueError("Use a single parallel RC waveguide run")
    load = elements[0]
    if not load["monitor"] or load["inductance_nh"] != 0:
        raise ValueError("Require enabled monitors and zero inductance")
    curves = SavedResults(store, run_id)
    return {**curves.identity, **check(curves, load["name"], load["resistance_ohm"], load["capacitance_pf"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args = parser.parse_args()
    result = audit(Path(__file__).resolve().parents[1], args.run_id)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["passed"] else 1)
