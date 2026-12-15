"""Auditable CST 2025 research templates and JSON-only job normalization."""
from __future__ import annotations

import cmath
import math
from pathlib import Path
import re

from .models import C0, WAVEGUIDE_DEFAULTS, waveguide_history, waveguide_parameters
from .lumped import lumped_metadata, normalize_lumped_elements, referenced_parameters, render_lumped_history

METASURFACE_DEFAULTS = {
    "period_mm": 15.0, "patch_mm": 10.0, "substrate_height_mm": 1.6,
    "epsilon_r": 2.2, "metal_thickness_mm": 0.035, "air_height_mm": 10.0,
    "fmin_ghz": 9.5, "fmax_ghz": 10.5, "frequency_samples": 21,
    "mesh_steps_per_wavelength": 10,
}
SPLIT_FIELDS = {"split_gap_mm", "patch_y_mm", "polarization_deg", "floquet_modes", "gap_mesh_divisions",
                "bridge_width_mm", "center_field_monitors",
                "min_adaptation_passes", "max_adaptation_passes", "deembed_in_post"}
METASURFACE_FIELDS = set(METASURFACE_DEFAULTS) | {"mesh_cells_per_box"} | SPLIT_FIELDS


def _numbers(parameters: dict) -> dict:
    if not isinstance(parameters, dict):
        raise ValueError("parameters must be an object")
    result = {}
    for key, value in parameters.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", key):
            raise ValueError(f"Invalid CST parameter name: {key!r}")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be numeric, not executable text")
        try:
            number = float(value)
        except (OverflowError, ValueError) as exc:
            raise ValueError(f"{key} must be finite") from exc
        if not math.isfinite(number):
            raise ValueError(f"{key} must be finite")
        result[key] = number
    return result


def metasurface_parameters(parameters: dict | None = None) -> dict:
    supplied = _numbers({} if parameters is None else parameters)
    unknown = set(supplied) - METASURFACE_FIELDS
    if unknown:
        raise ValueError(f"Unsupported metasurface parameters: {sorted(unknown)}")
    p = {**METASURFACE_DEFAULTS, **supplied}
    if SPLIT_FIELDS.intersection(supplied):
        if "split_gap_mm" not in supplied or not 0 < p["split_gap_mm"] < p["patch_mm"]:
            raise ValueError("Split geometry requires 0 < split_gap_mm < patch_mm")
        p.setdefault("patch_y_mm", p["patch_mm"])
        if not 0.01 * p["period_mm"] <= p["patch_y_mm"] <= 0.98 * p["period_mm"]:
            raise ValueError("patch_y_mm must fit inside the period")
        p.setdefault("polarization_deg", 0)
        if p["polarization_deg"] not in (0, 90):
            raise ValueError("Use 0 or 90 degrees relative to the Floquet port u-axis")
        p.setdefault("floquet_modes", 18)
        if p["floquet_modes"] not in (18, 30):
            raise ValueError("Use 18 or 30 Floquet modes in the split template")
        p["floquet_modes"] = int(p["floquet_modes"])
        p["polarization_deg"] = int(p["polarization_deg"])
        passes = p.get("max_adaptation_passes", 8)
        if passes != int(passes) or not 3 <= passes <= 16:
            raise ValueError("max_adaptation_passes must be an integer from 3 to 16")
        if "max_adaptation_passes" in p:
            p["max_adaptation_passes"] = int(passes)
        if "min_adaptation_passes" in p:
            minimum = p["min_adaptation_passes"]
            if minimum != int(minimum) or not 3 <= minimum <= passes:
                raise ValueError("min_adaptation_passes must be an integer from 3 to the pass limit")
            p["min_adaptation_passes"] = int(minimum)
        if "deembed_in_post" in p:
            if p["deembed_in_post"] not in (0, 1):
                raise ValueError("deembed_in_post must be the integer 0 or 1")
            p["deembed_in_post"] = int(p["deembed_in_post"])
        if "gap_mesh_divisions" in p:
            div = p["gap_mesh_divisions"]
            if div != int(div) or not 2 <= div <= 20 or p["split_gap_mm"] > p["patch_y_mm"]:
                raise ValueError("Use 2..20 gap divisions and a mesh box within the facing edges")
            p["gap_mesh_divisions"] = int(div)
        if "bridge_width_mm" in p and not 0 < p["bridge_width_mm"] <= p["patch_y_mm"]:
            raise ValueError("A finite-width bridge must fit within both facing metal edges")
        if "center_field_monitors" in p:
            if p["center_field_monitors"] not in (0, 1):
                raise ValueError("center_field_monitors must be the integer 0 or 1")
            p["center_field_monitors"] = int(p["center_field_monitors"])
    if not 2 <= p["period_mm"] <= 100:
        raise ValueError("period_mm must lie in [2,100]")
    if not 0.01 * p["period_mm"] <= p["patch_mm"] <= 0.98 * p["period_mm"]:
        raise ValueError("patch_mm must lie within [0.01,0.98] times period_mm")
    if not 0.1 <= p["substrate_height_mm"] <= 0.5 * p["period_mm"]:
        raise ValueError("substrate_height_mm must lie in [0.1,period_mm/2]")
    if not 1 <= p["epsilon_r"] <= 30:
        raise ValueError("epsilon_r must lie in [1,30]")
    if not 0.005 <= p["metal_thickness_mm"] <= 0.25 * p["substrate_height_mm"]:
        raise ValueError("metal_thickness_mm must be positive and thin relative to the substrate")
    if not 0.25 * p["period_mm"] <= p["air_height_mm"] <= 2 * p["period_mm"]:
        raise ValueError("air_height_mm must lie within [0.25,2] times period_mm")
    diffraction_cutoff = C0 / (p["period_mm"] * 1e-3) / 1e9
    if not 0 < p["fmin_ghz"] < p["fmax_ghz"] <= min(100, 0.95 * diffraction_cutoff):
        raise ValueError("Band must be below the first air-side diffraction order at normal incidence")
    count = p["frequency_samples"]
    if count != int(count) or not 3 <= count <= 201 or int(count) % 2 == 0:
        raise ValueError("frequency_samples must be an odd integer in [3,201] so the center adaptation point is included")
    p["frequency_samples"] = int(count)
    mesh = p["mesh_steps_per_wavelength"]
    if mesh != int(mesh) or not 8 <= mesh <= 40:
        raise ValueError("mesh_steps_per_wavelength must be an integer in [8,40]")
    p["mesh_steps_per_wavelength"] = int(mesh)
    if "mesh_cells_per_box" in p:
        box = p["mesh_cells_per_box"]
        if box != int(box) or not 8 <= box <= 40:
            raise ValueError("mesh_cells_per_box must be an integer in [8,40]")
        p["mesh_cells_per_box"] = int(box)
    return p


def normalize_research_job(job: dict) -> dict:
    if not isinstance(job, dict):
        raise ValueError("A research job must be an object")
    normalized = dict(job)
    kind = job.get("kind")
    if kind not in {"metasurface", "waveguide", "history", "existing_project"}:
        raise ValueError("Unsupported research kind")
    parameters = job.get("parameters", {})
    elements = job.get("lumped_elements", [])
    references = referenced_parameters(elements)
    if not isinstance(parameters, dict):
        raise ValueError("parameters must be an object")
    geometry_names = (METASURFACE_FIELDS if kind == "metasurface"
                      else set(WAVEGUIDE_DEFAULTS) if kind == "waveguide" else set(parameters))
    extra = _numbers({key: value for key, value in parameters.items() if key not in geometry_names})
    if set(extra) - references:
        raise ValueError(f"Unsupported parameters not referenced by lumped elements: {sorted(set(extra) - references)}")
    base = {key: value for key, value in parameters.items() if key in geometry_names}
    if kind == "metasurface":
        parameters = {**metasurface_parameters(base), **extra}
        if "bridge_width_mm" in parameters and (not isinstance(elements, list) or len(elements) != 1):
            raise ValueError("bridge_width_mm requires exactly one split-cell load")
    elif kind == "waveguide":
        parameters = {**waveguide_parameters(base), **extra}
    else:
        parameters = _numbers(parameters)
    if "lumped_elements" in job:
        normalized["lumped_elements"] = normalize_lumped_elements(elements, parameters)
        if kind != "history" and any("face_width_y_mm" in item for item in elements):
            raise ValueError("Per-element face widths require a reviewed history job")
        loading = lumped_metadata(normalized["lumped_elements"], parameters)
        if kind == "metasurface":
            half = parameters["period_mm"] / 2
            # Air spacing is added above CST's automatic structure bbox.
            # Loads must not move that bbox and invalidate phase deembedding.
            bounds = [(-half, half), (-half, half),
                      (-parameters["metal_thickness_mm"], parameters["substrate_height_mm"] +
                       parameters["metal_thickness_mm"])]
        elif kind == "waveguide":
            bounds = [(0, parameters[key]) for key in ("a_mm", "b_mm", "length_mm")]
        else:
            bounds = None
        if bounds:
            for element in loading["elements"]:
                for point in (element["point1_mm"], element["point2_mm"]):
                    if any(not low <= value <= high for value, (low, high) in zip(point, bounds)):
                        raise ValueError("Lumped endpoints must stay inside the template's physical domain")
        if kind == "metasurface" and "split_gap_mm" in parameters:
            gap = parameters["split_gap_mm"]
            z = parameters["substrate_height_mm"] + parameters["metal_thickness_mm"] / 2
            if len(loading["elements"]) > 1:
                raise ValueError("The split template supports a single centered bridge")
            for element in loading["elements"]:
                for point, x in (("point1_mm", gap / 2), ("point2_mm", -gap / 2)):
                    if any(abs(a - b) > 1e-9 for a, b in zip(element[point], [x, 0, z])):
                        raise ValueError("Bridge must join the right and left inner faces at mid-thickness")
    pid = job.get("cst_pid")
    if pid is not None and (isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0):
        raise ValueError("cst_pid must be an explicit positive integer")
    timeout = job.get("timeout_seconds", 3600)
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 10 <= timeout <= 7 * 24 * 3600:
        raise ValueError("timeout_seconds must be an integer between 10 and 604800")
    solve = job.get("solve", True)
    if not isinstance(solve, bool):
        raise ValueError("solve must be boolean")
    preview = job.get("preview_seconds", 0)
    if type(preview) is not int or not 0 <= preview <= 60 or (preview and not solve):
        raise ValueError("preview_seconds must be an integer from 0 to 60 and requires a solve")
    history = job.get("history_text", "")
    if not isinstance(history, str) or len(history.encode("utf-8")) > 2_000_000 or "\0" in history:
        raise ValueError("history_text must be at most 2 MB of text without NUL characters")
    base_history = job.get("base_history_text", history)
    if not isinstance(base_history, str) or len(base_history.encode("utf-8")) > 2_000_000 or "\0" in base_history:
        raise ValueError("base_history_text must be at most 2 MB of text without NUL characters")
    if "execution_history_frozen" in job and not isinstance(job["execution_history_frozen"], bool):
        raise ValueError("execution_history_frozen must be boolean")
    if kind == "history" and not history.strip():
        raise ValueError("history jobs require explicit frozen history_text")
    source = job.get("source_project")
    if kind == "existing_project" and (not isinstance(source, str) or not source.lower().endswith(".cst")):
        raise ValueError("existing_project requires source_project ending in .cst")
    queries = job.get("result_queries", [])
    if not isinstance(queries, list) or len(queries) > 100:
        raise ValueError("result_queries must be a list of at most 100 exact tree paths")
    normalized_queries = []
    for query in queries:
        if isinstance(query, str):
            query = {"treepath": query}
        if not isinstance(query, dict):
            raise ValueError("Each result query must be an object or exact tree path")
        treepath = query.get("treepath")
        run_id = query.get("run_id", 0)
        if not isinstance(treepath, str) or not treepath or "\0" in treepath or len(treepath) > 1024:
            raise ValueError("Invalid result tree path")
        if isinstance(run_id, bool) or not isinstance(run_id, int) or run_id < 0:
            raise ValueError("run_id must be a nonnegative integer")
        normalized_queries.append({**query, "treepath": treepath, "run_id": run_id})
    normalized.update(kind=kind, parameters=parameters, cst_pid=pid,
                      timeout_seconds=timeout, solve=solve, history_text=history,
                      source_project=source, result_queries=normalized_queries)
    return normalized


def _parameter_history(parameters: dict) -> str:
    return "\n".join(f'StoreParameter "{key}", "{value:.12g}"' for key, value in parameters.items())


def metasurface_history(parameters: dict | None = None) -> str:
    p = metasurface_parameters(parameters)
    script = _parameter_history(p) + '''
ChangeSolverType "HF Frequency Domain"
With Units
    .Geometry "mm"
    .Frequency "GHz"
    .Time "ns"
End With
With Background
    .Reset
    .Type "normal"
    .Epsilon "1"
    .Mu "1"
    .XminSpace "0"
    .XmaxSpace "0"
    .YminSpace "0"
    .YmaxSpace "0"
    .ZminSpace "0"
    .ZmaxSpace "air_height_mm"
End With
With Material
    .Reset
    .Name "AutoCST_Lossless_Substrate"
    .Type "Normal"
    .Epsilon "epsilon_r"
    .Mu "1"
    .Sigma "0"
    .TanD "0"
    .Create
End With
Component.New "metasurface"
'''
    split = "split_gap_mm" in p
    xy = ("-period_mm/2", "period_mm/2", "period_mm")
    top = ("substrate_height_mm", "substrate_height_mm+metal_thickness_mm")
    bricks = [("ground", "PEC", *xy, "-metal_thickness_mm", "0"),
              ("substrate", "AutoCST_Lossless_Substrate", *xy, "0", "substrate_height_mm")]
    if split:
        bricks += [("left", "PEC", "-patch_mm/2", "-split_gap_mm/2", "patch_y_mm", *top),
                   ("right", "PEC", "split_gap_mm/2", "patch_mm/2", "patch_y_mm", *top)]
        if "gap_mesh_divisions" in p:
            # Only the feed region. This small volume has the same material as the background.
            bricks.append(("feed_mesh_air", "Vacuum", "-split_gap_mm/2", "split_gap_mm/2", "split_gap_mm", *top))
    else:
        bricks.append(("patch", "PEC", "-patch_mm/2", "patch_mm/2", "patch_mm", *top))
    for name, material, xmin, xmax, width, z0, z1 in bricks:
        script += f'''With Brick
    .Reset
    .Name "{name}"
    .Component "metasurface"
    .Material "{material}"
    .Xrange "{xmin}", "{xmax}"
    .Yrange "-{width}/2", "{width}/2"
    .Zrange "{z0}", "{z1}"
    .Create
End With
'''
    if "gap_mesh_divisions" in p:
        edge_mm = p["split_gap_mm"] / p["gap_mesh_divisions"]
        script += f'Solid.SetMeshStepwidthTet "metasurface:feed_mesh_air", {edge_mm:.17g}\n'
    modes = p.get("floquet_modes", 18)
    order = 1 if modes == 18 else 2
    polarization = (f'    .SetPolarizationIndependentOfScanAnglePhi {p["polarization_deg"]}, True\n'
                    if split else "")
    script += f'''With Boundary
    .Xmin "unit cell"
    .Xmax "unit cell"
    .Ymin "unit cell"
    .Ymax "unit cell"
    .Zmin "electric"
    .Zmax "open"
    .Xsymmetry "none"
    .Ysymmetry "none"
    .Zsymmetry "none"
    .UnitCellFitToBoundingBox "True"
    .UnitCellAngle "90"
    .SetPeriodicBoundaryAngles "0", "0"
End With
With FloquetPort
    .Reset
    .Port "Zmax"
    .SetDialogFrequency "(fmin_ghz+fmax_ghz)/2"
    .SetDialogTheta "0"
    .SetDialogPhi "0"
{polarization}    .SetDialogMaxOrderX "{order}"
    .SetDialogMaxOrderYPrime "{order}"
    .SetSortCode "+beta/pw"
    .SetCustomizedListFlag "False"
    .SetNumberOfModesConsidered "{modes}"
    .SetDistanceToReferencePlane "{'0' if p.get('deembed_in_post') else '-air_height_mm'}"
End With
Dim autoCST_TE As Long
Dim autoCST_TM As Long
With FloquetPort
    .Port "Zmax"
    .GetModeNumberByName autoCST_TE, "TE(0,0)"
    .GetModeNumberByName autoCST_TM, "TM(0,0)"
End With
If autoCST_TE <> 1 Or autoCST_TM <> 2 Then
    Err.Raise 513, "AutoCST", "Unexpected Floquet fundamental-mode ordering"
End If
Solver.FrequencyRange "fmin_ghz", "fmax_ghz"
With Mesh
    .StepsPerWavelengthTet "{p['mesh_steps_per_wavelength']}"
End With
With MeshAdaption3D
    .SetType "HighFrequencyTet"
    .MinPasses "{p.get('min_adaptation_passes', 3)}"
    .MaxPasses "{p.get('max_adaptation_passes', 8)}"
    .MaxDeltaS "0.02"
    .NumberOfDeltaSChecks "1"
    .EnableInnerSParameterAdaptation "True"
End With
With FDSolver
    .SetMethod "Tetrahedral", "Discrete samples only"
    .OrderTet "Second"
    .AccuracyTet "1e-6"
    .MeshAdaptionTet "True"
    .ResetSampleIntervals "all"
    .AddSampleInterval "(fmin_ghz+fmax_ghz)/2", "(fmin_ghz+fmax_ghz)/2", "1", "Single", "True"
    .AddSampleInterval "fmin_ghz", "fmax_ghz", "{p['frequency_samples']}", "Equidistant", "False"
    .Stimulation "List", "List"
    .ResetExcitationList
    .AddToExcitationList "Zmax", "TE(0,0)"
    .AutoNormImpedance "False"
    .UseDistributedComputing "False"
    .UseParallelization "True"
    .MaxCPUs "4"
End With
If FDSolver.GetStimulationPort <> "List" Or FDSolver.GetStimulationMode <> "List" Then
    Err.Raise 513, "AutoCST", "Unexpected frequency-domain excitation selection"
End If
'''
    if "mesh_cells_per_box" in p:
        box = p["mesh_cells_per_box"]
        # CST 2025's current tetrahedral mesher uses MeshSettings. Keep the
        # legacy wavelength setting separate; geometric density is explicit.
        settings = f'''With MeshSettings
    .SetMeshType "Tet"
    .Set "Version", 1%
    .Set "CellsPerWavelengthPolicy", "automatic"
    .Set "StepsPerBoxNear", "{box}"
    .Set "StepsPerBoxFar", "{box}"
    .Set "ModelBoxDescrNear", "maxedge"
    .Set "ModelBoxDescrFar", "maxedge"
    If CStr(.Get("StepsPerBoxNear")) <> "{box}" Or CStr(.Get("StepsPerBoxFar")) <> "{box}" Then
        Err.Raise 513, "AutoCST", "Unexpected geometric tetrahedral mesh settings"
    End If
End With
'''
        script = script.replace("With MeshAdaption3D\n", settings + "With MeshAdaption3D\n", 1)
    if p.get("center_field_monitors"):
        # The CST 2025 H-field monitor also records surface current. Export/plot
        # availability has to be checked on the actual result tree after solving.
        for field in ("Efield", "Hfield"):
            script += f'''With Monitor
    .Reset
    .Name "AutoCST_{field}_center"
    .Domain "Frequency"
    .FieldType "{field}"
    .Frequency "(fmin_ghz+fmax_ghz)/2"
    .Create
End With
'''
    return script


def render_history(job: dict) -> str:
    normalized = normalize_research_job(job)
    parameters = normalized["parameters"]
    if normalized["kind"] == "metasurface":
        geometry = {key: value for key, value in parameters.items() if key in METASURFACE_FIELDS}
        extra = {key: value for key, value in parameters.items() if key not in geometry}
        script = _parameter_history(extra) + "\n" + metasurface_history(geometry) if extra else metasurface_history(geometry)
    elif normalized["kind"] == "waveguide":
        geometry = {key: value for key, value in parameters.items() if key in WAVEGUIDE_DEFAULTS}
        extra = {key: value for key, value in parameters.items() if key not in geometry}
        script = _parameter_history(extra) + "\n" + waveguide_history(geometry) if extra else waveguide_history(geometry)
    else:
        script = _parameter_history(parameters) + "\n" + normalized.get("base_history_text", normalized["history_text"]) + "\n"
    width = parameters.get("bridge_width_mm") if normalized["kind"] == "metasurface" else None
    return script + render_lumped_history(normalized.get("lumped_elements", []), parameters, face_width_mm=width)


def surface_reflection(frequency_ghz: list, reflection: list, air_height_mm: float) -> list:
    """Round trip in vacuum for the two propagating, normal-incidence modes, exp(+jwt)."""
    if len(frequency_ghz) != len(reflection):
        raise ValueError("Reflection and frequency grids differ")
    return [v * cmath.exp(4j * math.pi * f * 1e9 * air_height_mm * 1e-3 / C0)
            for f, v in zip(frequency_ghz, reflection)]


def metasurface_metadata(parameters: dict) -> dict:
    p = metasurface_parameters(parameters)
    split = "split_gap_mm" in p
    patch = "split rectangular PEC patch" if split else "square PEC patch"
    incidence = (f"normal, Zmax mode 1, requested polarization {p['polarization_deg']} deg from port u"
                 if split else "normal, Zmax TE(0,0)")
    return {"topology": f"{patch} / lossless dielectric / continuous PEC ground",
            "parameters": p, "incidence": incidence,
            "periodic_boundaries": ["x", "y"], "floquet_modes_considered": p.get("floquet_modes", 18),
            "excitation_assertions": {"mode_1_name": "TE(0,0)", "mode_2_name": "TM(0,0)",
                                      "solver_selection": "List/List", "list_item_readback": False,
                                      "postsolve_required_evidence": "solver log only Zmax mode 1"},
            "propagating_reflection_modes": ["TE(0,0)", "TM(0,0)"],
            "phase_reference_plane_z_mm": p["substrate_height_mm"] + p["metal_thickness_mm"],
            "phase_deembedding_mm": -p["air_height_mm"],
            "requested_bridge_width_mm": p.get("bridge_width_mm"),
            "bridge_width_measured": False,
            "requested_field_monitors": ({"frequency_ghz": (p["fmin_ghz"] + p["fmax_ghz"]) / 2,
                                          "types": ["Efield", "Hfield"]}
                                         if p.get("center_field_monitors") else None),
            "requested_gap_max_edge_mm": (p["split_gap_mm"] / p["gap_mesh_divisions"]
                                           if "gap_mesh_divisions" in p else None),
            "native_reference_offset_mm": 0.0 if p.get("deembed_in_post") else -p["air_height_mm"],
            "deembedding_stage": "propagating_modes_in_post" if p.get("deembed_in_post") else "native",
            "mesh_adaptation": {"enabled": True,
                                "frequency_ghz": (p["fmin_ghz"] + p["fmax_ghz"]) / 2,
                                "minimum_passes": p.get("min_adaptation_passes", 3),
                                "maximum_passes": p.get("max_adaptation_passes", 8),
                                "max_complex_delta_s": 0.02, "consecutive_checks": 1},
            "numerical_scope": "single adaptive-mesh run; convergence achievement requires solver evidence; no independent mesh, Floquet-mode-count or reference-plane convergence claim",
            "physical_measurements": False}
