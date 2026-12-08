"""Local MCP server to prepare resin prints for the Creality Halot-R6.

Typical flow: stl_info -> (repair) -> plan_cuts -> split -> slice -> check -> copy to USB stick.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer

from . import cut, mesh, slicing

mcp = MCPServer("halot-r6")
REFERENCE = os.environ.get("HALOT_REFERENCE")  # factory .cxdlpv4 from your own R6 (optional)


def _clean(o):
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o


@mcp.tool()
def stl_info(stl: str) -> dict:
    """Size (mm), triangle count, open edges, and whether it fits the Halot-R6 (82.6 x 130.6 x ~153 mm usable with supports)."""
    t = mesh.read_stl(stl)
    pts = t.reshape(-1, 3)
    size = pts.max(0) - pts.min(0)
    _, faces = mesh.indexed(t)
    return _clean({
        "triangles": len(t),
        "min_mm": pts.min(0).round(2).tolist(),
        "max_mm": pts.max(0).round(2).tolist(),
        "size_mm": size.round(2).tolist(),
        "open_edges": mesh.open_edges(faces),
        "fits_r6": bool(all(a <= b for a, b in zip(sorted(size), cut.BED))),
        "max_scale_single_piece": round(float(np.min(cut.BED / np.sort(size))), 3),
        "hint": "open_edges > 0 means the mesh has holes: run 'repair' before cutting.",
    })


@mcp.tool()
def repair(stl: str, output: str | None = None) -> dict:
    """Turn a messy mesh into one closed solid: closes each shell separately (MeshFix) and merges them (boolean union).
    Needed before cutting most downloaded models. Can take several minutes on multi-million-triangle models. Writes <name>_repaired.stl."""
    src = Path(stl).expanduser()
    tris, stats = mesh.repair(mesh.read_stl(src))
    out = Path(output).expanduser() if output else src.with_name(src.stem + "_repaired.stl")
    mesh.write_stl(out, tris)
    stats["file"] = str(out)
    stats["hint"] = "Shells dropped are ones MeshFix could not close; compare a render before cutting."
    return stats


@mcp.tool()
def plan_cuts(stl: str, pieces: int = 4) -> dict:
    """Find axis-aligned cuts into N pieces (1-5) that allow the LARGEST uniform scale where every piece fits the R6.

    Returns max_scale, final size and a cut_tree to pass to 'split'. Positions are in original model coordinates.
    """
    return _clean(cut.plan(stl, pieces))


@mcp.tool()
def split(
    stl: str,
    cut_tree: dict,
    scale: float = 1.0,
    joint: str = "peg",
    diameter: float = 4.0,
    length: float = 8.0,
    clearance: float = 0.1,
    min_wall: float = 1.5,
    output: str | None = None,
    joints_per_island: int = 2,
) -> dict:
    """Scale the model and apply every cut in cut_tree (from 'plan_cuts'), adding joints at each cut.

    joint: 'peg' (male on one side, hole on the other), 'dowel' (holes on both sides + separate dowel STL; stronger in resin) or 'none'.
    clearance: per side, mm (resin: 0.1-0.15). Up to joints_per_island joints (2 stops parts from twisting) per island of each cut section; joints that would break
    through a thin wall are skipped. Each part is rotated to fit the R6 bed. The mesh must be closed (see 'repair').
    """
    return _clean(cut.split(stl, cut_tree, scale, joint, diameter, length, clearance, min_wall, output, joints_per_island))


@mcp.tool()
def cut_once(
    stl: str,
    axis: str = "z",
    position: float | None = None,
    fraction: float = 0.5,
    joint: str = "peg",
    diameter: float = 4.0,
    length: float = 8.0,
    clearance: float = 0.1,
    min_wall: float = 1.5,
    joints_per_island: int = 1,
    output: str | None = None,
) -> dict:
    """Single cut perpendicular to axis (x|y|z) at position (mm) or fraction (0-1) of the extent, with joints.
    Writes <output>_A.stl (high side), <output>_B.stl (low side) and a dowel STL if needed."""
    src = Path(stl).expanduser()
    model = mesh.to_manifold(mesh.read_stl(src))
    lo_b, hi_b = np.asarray(model.bounding_box()).reshape(2, 3)
    ax = cut.AXES[axis.lower()]
    pos = float(position) if position is not None else lo_b[ax] + (hi_b[ax] - lo_b[ax]) * fraction
    hi, lo, info = cut.cut_one(model, axis, pos, joint, diameter, length, clearance, min_wall, joints_per_island)
    base = Path(output).expanduser() if output else src.with_suffix("")
    files = []
    for name, part in (("A", hi), ("B", lo)):
        f = Path(f"{base}_{name}.stl")
        mesh.write_stl(f, mesh.from_manifold(part))
        files.append(str(f))
    n = info.pop("dowels_to_print")
    if n:
        f = Path(f"{base}_dowel_x{n}.stl")
        mesh.write_stl(f, mesh.from_manifold(cut.dowel_pin(diameter, length)))
        files.append(str(f))
        info["note"] = f"Print {n} dowels (the STL contains one)."
    info["files"] = files
    return _clean(info)


@mcp.tool()
def slice(
    stls: list[str],
    output: str,
    layer_height: float = 0.05,
    exposure: float = 3.0,
    bottom_exposure: float = 40.0,
    bottom_layers: int = 2,
    supports: bool = True,
    elevation: float = 5.0,
    hollow: bool = False,
    hollow_wall: float = 2.0,
    rotate_x: float = 0.0,
    rotate_y: float = 0.0,
    arrange: bool = True,
) -> dict:
    """Slice one or more STLs for the Halot-R6 and write a .cxdlpv4 ready for the USB stick (after the built-in check).

    PrusaSlicer (auto supports, pad) -> .sl1 -> UVtools -> .cxdlpv4 with the R6 machine parameters.
    Defaults = R6 factory sample (3 s / 40 s bottom, 2 bottom layers, 0.05 mm). Tune exposure for your resin.
    hollow=True does NOT add drain holes: avoid it on large parts unless you add them.
    arrange=False keeps the XY position of the STLs on the bed.
    """
    output = str(Path(output).expanduser())
    if not output.lower().endswith(".cxdlpv4"):
        output += ".cxdlpv4"
    with tempfile.TemporaryDirectory() as d:
        sl1 = slicing.slice_sl1(
            stls, f"{d}/tmp.sl1", layer_height, exposure, bottom_exposure, supports, elevation,
            True, hollow, hollow_wall, rotate_x, rotate_y, arrange, bottom_layers=bottom_layers,
        )
        slicing.convert_cxdlpv4(sl1, output, bottom_layers)
    result = slicing.check(output, REFERENCE)
    result["file"] = output
    if result["ok"]:
        result["next_step"] = "Copy the .cxdlpv4 to the USB stick. First time: watch the print with a hand on STOP."
    return _clean(result)


@mcp.tool()
def check(path: str, reference: str | None = None) -> dict:
    """Safety check of a .cxdlpv4 before printing: format v4, model R004, resolution, layer height > 0, consistent Z,
    lift > 0, sane exposures, and geometry issues (islands, suction cups...). ok=False means DO NOT PRINT.
    reference: factory .cxdlpv4 from your R6 to compare machine parameters (or env HALOT_REFERENCE)."""
    return _clean(slicing.check(path, reference or REFERENCE))


@mcp.tool()
def properties(path: str) -> dict:
    """Show the properties of a sliced file (.cxdlpv4, .sl1, ...) as read by UVtools."""
    return slicing.properties(path)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
