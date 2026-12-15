# [Project Name] AutoCST
# [File Name] library_stack.py
# [Author] Codex
# [Last Updated] 2026-12-15
# [Purpose/Description] Import a strict high-frequency PCB profile from CST library records.
"""Read the installed material cards as data. Never execute text from a material file."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re

from .config import find_cst

PROFILE = "rt5880-cu-air"
BOARD = "Rogers RT-duroid 5880 (lossy)"
COPPER = "Copper (annealed)"
AIR = "Air"


def _card(path: Path, name: str) -> dict:
    raw = path.read_bytes()
    data = raw.decode("latin-1").split("[Definition]", 1)[-1].split("\n[", 1)[0]
    active = re.split(r'(?im)^\s*\.FrqType\s+"all"\s*$', data)
    if len(active) != 2:
        raise ValueError(f"Missing or ambiguous full-frequency material definition for {name}")
    section = active[1].split(".Create")[0]
    def field(key):
        values = re.findall(r'(?im)^\s*\.' + key + r'\s+"([^"\n]+)"\s*$', section)
        if len(values) != 1:
            raise ValueError(f"Unexpected {name} {key} field")
        return values[0]
    expected = {BOARD: (2.2, 0., .0009), COPPER: (None, 5.8e7, None), AIR: (1.00059, 0., 0.)}
    eps, sigma, tan = expected[name]
    kind = "Lossy metal" if name == COPPER else "Normal"
    if field("Type") != kind or float(field("Mu")) != 1. or float(field("Kappa")) != sigma:
        raise ValueError(f"Unexpected type, permeability or conductivity for {name}")
    if eps is not None and (float(field("Epsilon")) != eps or float(field("TanD")) != tan):
        raise ValueError(f"Unexpected dielectric constants for {name}")
    if name == BOARD and (field("TanDModel") != "ConstTanD" or field("TanDGiven") != "True"
                          or float(field("TanDFreq")) != 10
                          or not re.search(r'\.SetMaterialUnit\s+"GHz",\s*"mm"', section)):
        raise ValueError("Expected the 10 GHz constant loss-tangent model")
    if name == AIR and field("TanDGiven") != "False":
        raise ValueError("Unexpected Air loss model")
    return {"name": name, "type": kind, "mu_r": 1., "epsilon_r": eps,
            "conductivity_s_m": sigma, "tan_delta": tan,
            "loss_reference_ghz": 10. if name == BOARD else None,
            "file_sha256": hashlib.sha256(raw).hexdigest()}


def read_stack(profile=PROFILE, *, library: Path | None = None) -> dict:
    if profile != PROFILE:
        raise ValueError("Choose the supported library profile")
    if library is None:
        root = find_cst()
        if not root:
            raise FileNotFoundError("CST material library not found")
        library = root / "Library" / "Materials"
    return {k: _card(library / (name + ".mtd"), name)
            for k, name in (("board", BOARD), ("copper", COPPER), ("air", AIR))}


def material_history(stack: dict) -> str:
    """Use just the validated EM constants. Thermal, mechanical and roughness data are excluded."""
    result = ""
    colors = {"copper": "0.84 0.38 0.13", "board": "0.94 0.82 0.76", "air": "0.68 0.72 1"}
    for key, name in (("board", BOARD), ("copper", COPPER), ("air", AIR)):
        card = stack[key]
        if card["name"] != name:
            raise ValueError("Unexpected library material")
        kind = "Lossy metal" if key == "copper" else "Normal"
        if card["type"] != kind or card["mu_r"] != 1:
            raise ValueError("Invalid material class")
        em = [f'    .Kappa "{float(card["conductivity_s_m"]):.15g}"']
        if key != "copper":
            em += [f'    .Epsilon "{float(card["epsilon_r"]):.15g}"',
                   f'    .TanD "{float(card["tan_delta"]):.15g}"']
        if key == "board":
            em += ['    .TanDFreq "10"', '    .TanDGiven "True"', '    .TanDModel "ConstTanD"']
        color = ", ".join(f'"{x}"' for x in colors[key].split())
        result += "\n".join(["With Material", "    .Reset", f'    .Name "{name}"',
                             '    .FrqType "all"', f'    .Type "{kind}"',
                             '    .SetMaterialUnit "GHz", "mm"', '    .Mu "1"', *em,
                             f"    .Colour {color}", "    .Create", "End With", ""])
    return result


def attest_materials(solids: dict[str, str]) -> str:
    """CST must confirm the assignment after solid creation, before solving."""
    lines = []
    for item, material in solids.items():
        if not re.fullmatch(r"[A-Za-z]\w*:[A-Za-z]\w*", item) or material not in (BOARD, COPPER, AIR):
            raise ValueError("Invalid material assignment")
        lines += [f'If Solid.GetMaterialNameForShape("{item}") <> "{material}" Then',
                  f'    Err.Raise 513, "AutoCST", "Wrong material on {item}"', 'End If']
    return "\n".join(lines) + "\n"


def apply_to_cell(body: str, p: dict, stack: dict) -> str:
    """Upgrade the standard split template while preserving the frequency, load and geometry."""
    if "split_gap_mm" not in p or not p.get("deembed_in_post"):
        raise ValueError("A split cell with explicit postprocessing is required")
    if not math.isclose(p["epsilon_r"], stack["board"]["epsilon_r"], rel_tol=1e-12):
        raise ValueError("Template and library permittivities differ")
    if p["fmax_ghz"] * 1e9 * p["period_mm"] * 1e-3 * math.sqrt(stack["air"]["epsilon_r"]) >= 299792458:
        raise ValueError("Higher order diffraction invalidates two-mode accounting")
    start = body.index("With Material\n")
    end = body.index('Component.New "metasurface"')
    result = body[:start] + material_history(stack) + body[end:]
    if result.count('.Epsilon "1"') != 1 or result.count('.Material "PEC"') != 3:
        raise ValueError("Unexpected cell background or conductor count")
    result = result.replace('.Epsilon "1"', f'.Epsilon "{stack["air"]["epsilon_r"]}"')
    result = result.replace('.Material "PEC"', f'.Material "{COPPER}"')
    result = result.replace('.Material "AutoCST_Lossless_Substrate"', f'.Material "{BOARD}"')
    result = result.replace('.Material "Vacuum"', f'.Material "{AIR}"')
    solids = {"metasurface:" + k: COPPER for k in ("left", "right", "ground")}
    solids["metasurface:substrate"] = BOARD
    if "gap_mesh_divisions" in p:
        solids["metasurface:feed_mesh_air"] = AIR
    return result + attest_materials(solids)
