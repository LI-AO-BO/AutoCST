"""Offline, single-frequency power and terminal checks for a grounded split cell."""
from __future__ import annotations

import argparse
import cmath
import json
import math
from pathlib import Path
import re

from autocst.lumped import lumped_metadata
from autocst.models import C0
from autocst.research_service import ResearchService, sha256
from autocst.saved_results import SavedResults


def _parts(value):
    return [value.real, value.imag]


def check(curves, parameters: dict, load: dict | None, frequency_ghz: float) -> dict:
    """Read exact 1D results. No interpolation and no universal convergence assertion."""
    f = frequency_ghz
    if (type(f) not in (int, float) or not math.isfinite(f) or f <= 0 or
            not parameters["fmin_ghz"] <= f <= parameters["fmax_ghz"] or
            f * 1e9 >= C0 / (parameters["period_mm"] * 1e-3)):
        raise ValueError("Choose an in-band frequency below the first diffraction order")
    base = "1D Results\\"
    power = base + "Power\\Excitation [Zmax(1)]\\"
    paths = {
        "co": (base + r"S-Parameters\SZmax(1),Zmax(1)", ""),
        "cross": (base + r"S-Parameters\SZmax(2),Zmax(1)", ""),
        "stim": (power + "Power Stimulated", "W"),
    }
    if load is not None:
        if not load["monitor"] or load["type"] != "rlcparallel" or load["inductance_nh"] != 0:
            raise ValueError("Require a monitored parallel R, C or RC load with zero inductance")
        name = load["name"]
        paths.update({
            "v": (base + rf"Lumped Elements\Voltages\{name} [Zmax(1)]", "Voltage / V"),
            "i": (base + rf"Lumped Elements\Currents\{name} [Zmax(1)]", "Current / A"),
            "z": (base + rf"Lumped Elements\Impedances\{name} [Zmax(1)]", "Impedance / Ohm"),
            "loss": (power + rf"Loss per Lumped Element\Loss in element {name}", "W"),
        })
    readings, hashes = {}, {}
    for key, (path, units) in paths.items():
        row = curves.curve(path, native_run_id=0, limit=2048)
        x = row["x"]
        if (row["xlabel"] != "Frequency / GHz" or row["ylabel"] != units or
                len(x) != row["sample_count"] or any(a >= b for a, b in zip(x, x[1:]))):
            raise ValueError(f"Unexpected units or frequency grid for {key}")
        # CST can store frequency as float32. Require a unique sample within 1 kHz.
        indices = [i for i, v in enumerate(x) if abs(v - f) <= 1e-6]
        if len(indices) != 1:
            raise ValueError(f"Missing or ambiguous frequency for {key}")
        idx = indices[0]
        readings[key] = complex(row["real"][idx], row["imag"][idx])
        hashes[key] = row["curve_sha256"]
    stim, loss = readings["stim"], readings.get("loss", 0j)
    if abs(stim.imag) > 1e-12 or abs(loss.imag) > 1e-12 or stim.real <= 0 or loss.real < -1e-12:
        raise ValueError("Expected real positive stimulation and nonnegative load loss")
    co, cross = readings["co"], readings["cross"]
    phase = 2 * math.pi * f * 1e9 / C0 * parameters["air_height_mm"] * 1e-3
    post = bool(parameters.get("deembed_in_post"))
    lift = cmath.exp(2j * phase) if post else 1
    reflected = abs(co)**2 + abs(cross)**2
    errors = {"balance_fraction": abs(1 - reflected - loss.real / stim.real)}
    limits = {"balance_fraction": .01}
    terminal = None
    if load is not None:
        v, i, z = (readings[k] for k in ("v", "i", "z"))
        r, c = load["resistance_ohm"], load["capacitance_pf"]
        # In the CST parallel-element template zero omits that branch.
        y = (1/r if r > 0 else 0) + 2j * math.pi * f * 1e-3 * c
        if min(abs(v), abs(i), abs(y)) <= 1e-12 or r < 0 or c < 0:
            raise ValueError("Ill-conditioned terminal or unsupported load")
        peak_w = .5 * (v * i.conjugate()).real
        errors.update(vi_relative=abs(v / i * y - 1), z_relative=abs(z * y - 1),
                      loss_w=abs(peak_w - loss.real))
        limits.update(vi_relative=1e-4, z_relative=1e-4, loss_w=1e-6)
        terminal = {"v_native_v": _parts(v), "i_native_a": _parts(i), "z_native_ohm": _parts(z),
                    "y_spec_s": _parts(y), "loss_from_peak_w": peak_w}
    modes = sorted({int(match[1]) for path in curves.paths if (
        match := re.fullmatch(r"1D Results\\S-Parameters\\SZmax\((\d+)\),Zmax\(1\)", path))})
    expected = list(range(1, parameters.get("floquet_modes", 18) + 1))
    return {"frequency_ghz": f, "stimulated_w": stim.real, "reflected_fraction": reflected,
            "load_loss_w": loss.real, "co_native": _parts(co), "cross_native": _parts(cross),
            "co_surface": _parts(co * lift), "cross_surface": _parts(cross * lift),
            "native_plane": "port" if post else "surface", "terminal": terminal,
            "output_mode_indices": modes, "observed_all_requested_modes": modes == expected,
            "errors": errors, "regression_limits": limits, "curve_sha256": hashes,
            "terminal_and_balance_passed": all(errors[k] <= limits[k] for k in limits)}


def audit(root: Path, run_id: str, frequency_ghz: float) -> dict:
    if not (root / ".autocst" / "research.sqlite3").is_file():
        raise ValueError("Use a store root containing this saved AutoCST run")
    store = ResearchService(root).store
    run = store.run(run_id)
    job = run["job"]
    if (run["state"] != "completed" or job.get("kind") != "metasurface"
            or "split_gap_mm" not in job["parameters"]):
        raise ValueError("Use a completed split-patch template solve")
    curves = SavedResults(store, run_id)
    directory = Path(run["run_directory"])
    evidence = json.loads((directory / "solver_evidence.json").read_text(encoding="utf-8"))
    if (not evidence["only_zmax_mode_1"] or not evidence["calculation_finished_successfully"]
            or evidence["sha256"] != sha256(directory / "solver.log")):
        raise ValueError("Unconfirmed single-source log or log checksum")
    elements = lumped_metadata(job.get("lumped_elements", []), job["parameters"])["elements"]
    if len(elements) > 1:
        raise ValueError("At most one load is supported")
    report = check(curves, job["parameters"], elements[0] if elements else None, frequency_ghz)
    adaptive = evidence.get("adaptive_accuracy_limit_reached") is True
    return {**curves.identity, **report, "internal_adaptation_passed": adaptive,
            "passed": adaptive and report["terminal_and_balance_passed"] and report["observed_all_requested_modes"],
            "scope": "Single-frequency regression only. Check mesh, modal truncation and reference planes separately."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    parser.add_argument("--frequency-ghz", type=float, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    result = audit(args.root, args.run_id, args.frequency_ghz)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["passed"] else 2)
