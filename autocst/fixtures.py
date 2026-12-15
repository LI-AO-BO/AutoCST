"""Small CST 2025 frequency-domain fixtures. All distances are in mm, frequencies in GHz."""
from __future__ import annotations

import math

from .models import C0


def _positive(x):
    if isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) or x <= 0:
        raise ValueError("Expected a finite positive number")
    return float(x)


def _index(x, upper=128):
    if type(x) is not int or not 1 <= x <= upper:
        raise ValueError(f"Expected an integer in [1, {upper}]")
    return x


def discrete_port(number, start, end, *, width_y_mm=None, monitor=True):
    """50 ohm S port with a directed edge, or a face between two edges parallel to y."""
    _index(number)
    for p in (start, end):
        if not isinstance(p, (list, tuple)) or len(p) != 3 or not all(
                type(v) in (int, float) and math.isfinite(v) for v in p):
            raise ValueError("Specify three finite coordinates per endpoint")
    if math.dist(start, end) <= 1e-12 or type(monitor) is not bool:
        raise ValueError("Invalid port geometry or monitor flag")
    pick, restore, tag, picked, options = "", "", "DiscretePort", "False", '    .Radius "0"'
    if width_y_mm is not None:
        width = _positive(width_y_mm)
        if start[1] != end[1]:
            raise ValueError("Face ports require a gap in the xz plane")
        tag, picked, restore = "DiscreteFacePort", "True", "Pick.ClearAllPicks\n"
        pick, options = restore, '    .CenterEdge "True"'
        for x, y, z in (start, end):
            edges = (x, y-width/2, z, x, y+width/2, z)
            if not all(map(math.isfinite, edges)) or edges[1] >= edges[4]:
                raise ValueError("Invalid face port width")
            pick += "Pick.AddEdge " + ", ".join(f"{v:.17g}" for v in edges) + "\n"

    def point(p):
        return ", ".join(f'"{v:.17g}"' for v in p)

    return f'''{pick}With {tag}
    .Reset
    .PortNumber "{number}"
    .Type "SParameter"
    .Impedance "50"
    .SetP1 "{picked}", {point(start)}
    .SetP2 "{picked}", {point(end)}
    .InvertDirection "False"
    .LocalCoordinates "False"
    .Monitor "{monitor}"
{options}
    .Create
End With
{restore}'''


def fd_samples(center_ghz, *, sources=None, cpus=4, adapt=0, accuracy="1e-8", center_only=False):
    """One mode per port. A single sample, or three samples at 99%, 100% and 101% of center."""
    f = _positive(center_ghz)
    _index(cpus, 64)
    if type(adapt) is not int or not 0 <= adapt <= 15 or accuracy not in ("1e-6", "1e-8", "1e-10"):
        raise ValueError("Invalid mesh passes or accuracy")
    if type(center_only) is not bool:
        raise ValueError("center_only must be a boolean")
    interval = (f'    .AddSampleInterval "{f:.12g}", "{f:.12g}", "1", "Single", "False"'
                if center_only else
                f'    .AddSampleInterval "{.99*f:.12g}", "{1.01*f:.12g}", "3", "Equidistant", "False"')
    if sources is None:
        selection = '    .Stimulation "All", "All"'
    else:
        if not isinstance(sources, (list, tuple)) or not sources or len(sources) != len(set(sources)):
            raise ValueError("Supply distinct source numbers")
        selection = '    .Stimulation "List", "List"\n    .ResetExcitationList'
        for port in sources:
            selection += f'\n    .AddToExcitationList "{_index(port)}", "1"'
    refinement = ""
    if adapt:
        refinement = f'''With MeshAdaption3D
    .SetType "HighFrequencyTet"
    .MinPasses "{adapt}"
    .MaxPasses "{adapt+2}"
    .MaxDeltaS "0.001"
    .NumberOfDeltaSChecks "1"
    .EnableInnerSParameterAdaptation "True"
End With
'''
    return f'''Solver.FrequencyRange "{.99*f:.12g}", "{1.01*f:.12g}"
{refinement}With FDSolver
    .SetMethod "Tetrahedral", "Discrete samples only"
    .OrderTet "Second"
    .AccuracyTet "{accuracy}"
    .MeshAdaptionTet "{bool(adapt)}"
    .ResetSampleIntervals "all"
    .AddSampleInterval "{f:.12g}", "{f:.12g}", "1", "Single", "True"
{interval}
{selection}
    .AutoNormImpedance "False"
    .UseDistributedComputing "False"
    .UseParallelization "True"
    .MaxCPUs "{cpus}"
End With
'''


def s_queries(ports, sources=None):
    """CST result paths in column order, for single-mode numbered ports."""
    numbers = range(1, _index(ports)+1)
    cols = numbers if sources is None else sources
    if not cols or len(cols) != len(set(cols)) or any(type(p) is not int or p not in numbers for p in cols):
        raise ValueError("Invalid excitation list")
    queries = [rf"1D Results\S-Parameters\S{i},{j}" for j in cols for i in numbers]
    if len(queries) > 100:
        raise ValueError("Choose fewer columns to fit the result query budget")
    return queries


def coax_job(*, center_ghz=10., pin_mm=.5, gap_mm=0., cap_pf=None, width_y_mm=None,
             edge_mm=.18, cpus=4, sources=None, adapt=0, solve=True):
    """Vacuum, nominally 50 ohm, quarter-wave TEM reference. Optional center gap or capacitor."""
    f, r, edge = map(_positive, (center_ghz, pin_mm, edge_mm))
    length = C0 * 1e-6 / (4*f)
    # Z = eta0/(2*pi) log(b/a), using eta0 ~= 120*pi times the vacuum velocity ratio.
    outer = r * math.exp(50 / (C0*2e-7))
    if type(gap_mm) not in (int, float) or not 0 <= gap_mm < length/4:
        raise ValueError("Invalid gap")
    if (cap_pf is not None or width_y_mm is not None) and not gap_mm:
        raise ValueError("A terminal requires a nonzero gap")
    if width_y_mm is not None and _positive(width_y_mm) >= 2*r:
        raise ValueError("The terminal must fit the pin face")
    if type(solve) is not bool:
        raise ValueError("solve must be boolean")
    half, dz = (length + gap_mm)/2, gap_mm/2
    script = '''ChangeSolverType "HF Frequency Domain"
With Units
    .Geometry "mm"
    .Frequency "GHz"
    .Time "ns"
End With
With Background
    .Reset
    .Type "pec"
End With
Component.New "fixture"
'''

    def air(name, inner_mm, outer_mm, z1, z2, size):
        return f'''With Cylinder
    .Reset
    .Name "{name}"
    .Component "fixture"
    .Material "Vacuum"
    .Axis "z"
    .OuterRadius "{outer_mm:.14g}"
    .InnerRadius "{inner_mm:.14g}"
    .Xcenter "0"
    .Ycenter "0"
    .Zrange "{z1:.14g}", "{z2:.14g}"
    .Segments "0"
    .Create
End With
Solid.SetMeshStepwidthTet "fixture:{name}", {size:.14g}
'''

    script += air("bore", r, outer, -half, half, edge)
    if gap_mm:
        script += air("gap", 0, r, -dz, dz, min(edge, gap_mm/2))
    script += 'With Boundary\n' + ''.join(f'    .{a}{b} "electric"\n'
                                        for a in "XYZ" for b in ("min", "max")) + 'End With\n'
    for port, side in ((1, "zmin"), (2, "zmax")):
        script += f'''With Port
    .Reset
    .PortNumber "{port}"
    .NumberOfModes "1"
    .ReferencePlaneDistance "0"
    .Coordinates "Full"
    .Orientation "{side}"
    .PortOnBound "True"
    .Create
End With
'''
    loads, n = [], 2
    if gap_mm:
        p1, p2 = [0., 0., -dz], [0., 0., dz]
        if cap_pf is None:
            n = 3
            script += discrete_port(n, p1, p2, width_y_mm=width_y_mm)
        else:
            loads.append({"name": "SeriesCap", "type": "rlcserial", "capacitance_pf": _positive(cap_pf),
                          "point1_mm": p1, "point2_mm": p2, "monitor": True})
            if width_y_mm is not None:
                loads[0]["face_width_y_mm"] = width_y_mm
    script += fd_samples(f, sources=sources, cpus=cpus, adapt=adapt)
    return {"kind": "history", "parameters": {}, "history_text": script, "lumped_elements": loads,
            "result_queries": s_queries(n, sources), "solve": solve, "preview_seconds": 5 if solve else 0,
            "timeout_seconds": 600}
