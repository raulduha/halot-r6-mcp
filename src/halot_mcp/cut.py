"""Cut models with axis-aligned planes, add interlocking joints, and plan cuts for the largest printable scale."""
from __future__ import annotations

from pathlib import Path

import manifold3d as m3d
import numpy as np

from .mesh import from_manifold, read_stl, to_manifold, write_stl
from .slicing import R6

AXES = {"x": 0, "y": 1, "z": 2}
# Cyclic permutations (proper rotations) that bring the chosen axis to Z.
_P = {
    "z": np.eye(3),
    "x": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], dtype=float),
    "y": np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], dtype=float),
}
SUPPORT_ALLOWANCE_MM = 7.0  # support elevation (5 mm) + pad
BED = np.array(sorted([R6["width_mm"], R6["depth_mm"], R6["z_max_mm"] - SUPPORT_ALLOWANCE_MM]))


def _mat(r: np.ndarray) -> list[list[float]]:
    return np.hstack([r, np.zeros((3, 1))]).tolist()


# ---------------------------------------------------------------- joint placement

def _inside(pts: np.ndarray, polys: list[np.ndarray]) -> np.ndarray:
    """Even-odd point in polygon (handles holes)."""
    res = np.zeros(len(pts), dtype=bool)
    x, y = pts[:, 0:1], pts[:, 1:2]
    for poly in polys:
        a = np.asarray(poly)
        b = np.roll(a, -1, axis=0)
        ax, ay, bx, by = a[:, 0], a[:, 1], b[:, 0], b[:, 1]
        dy = np.where(by - ay == 0, 1e-12, by - ay)
        crosses = ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / dy + ax)
        res ^= (crosses.sum(axis=1) % 2).astype(bool)
    return res


def _edge_distance(pts: np.ndarray, polys: list[np.ndarray]) -> np.ndarray:
    d = np.full(len(pts), np.inf)
    for poly in polys:
        a = np.asarray(poly)
        b = np.roll(a, -1, axis=0)
        ab = b - a
        l2 = np.maximum((ab**2).sum(1), 1e-12)
        for i in range(0, len(pts), 2000):  # chunks keep memory low on big sections
            p = pts[i : i + 2000]
            t = np.clip(((p[:, None, :] - a[None]) * ab[None]).sum(2) / l2, 0, 1)
            proj = a[None] + t[..., None] * ab[None]
            d[i : i + 2000] = np.minimum(d[i : i + 2000], np.sqrt(((p[:, None, :] - proj) ** 2).sum(2)).min(1))
    return d


def _candidates(section: m3d.CrossSection, margin: float) -> list[np.ndarray]:
    """Per island of the section: candidate joint centres sorted from most to least clearance."""
    out = []
    for island in section.decompose():
        inner = island.offset(-margin)
        if inner.is_empty() or inner.area() < 1e-6:
            out.append(np.empty((0, 2)))
            continue
        polys = [np.asarray(p) for p in inner.to_polygons()]
        (x0, y0), (x1, y1) = np.asarray(inner.bounds()).reshape(2, 2)
        step = max(0.25, max(x1 - x0, y1 - y0) / 50)
        gx, gy = np.meshgrid(np.arange(x0, x1 + step, step), np.arange(y0, y1 + step, step))
        cand = np.column_stack([gx.ravel(), gy.ravel()])
        cand = cand[_inside(cand, polys)]
        if len(cand) == 0:
            out.append(cand)
            continue
        clearance = _edge_distance(cand, [np.asarray(p) for p in island.to_polygons()])
        out.append(cand[np.argsort(-clearance)])
    return out


def _enclosed(body: m3d.Manifold, probe: m3d.Manifold) -> bool:
    """True if probe lies (almost) completely inside body, i.e. a hole there won't break through."""
    v = probe.volume()
    return v > 0 and (probe - body).volume() < 0.02 * v


def cut_one(
    model: m3d.Manifold,
    axis: str,
    position: float,
    joint: str = "peg",
    diameter: float = 4.0,
    length: float = 8.0,
    clearance: float = 0.1,
    min_wall: float = 1.5,
    joints_per_island: int = 1,
) -> tuple[m3d.Manifold, m3d.Manifold, dict]:
    """Split model at axis=position. Returns (high side, low side, info)."""
    axis = axis.lower()
    if axis not in _P:
        raise ValueError("axis must be x, y or z")
    if joint not in ("peg", "dowel", "none"):
        raise ValueError("joint must be 'peg', 'dowel' or 'none'")
    P = _P[axis]
    rot = model.transform(_mat(P))
    hi, lo = rot.split_by_plane((0, 0, 1), position)
    info: dict = {"axis": axis, "position_mm": round(float(position), 3), "joint": joint, "joints": 0, "islands_without_joint": 0}
    r = diameter / 2
    half = length / 2
    p = position
    dowels = 0
    if joint != "none":
        section = rot.slice(p)
        wall = min_wall
        for cands in _candidates(section, r + clearance + min_wall):
            placed: list[np.ndarray] = []
            for c in cands:
                if len(placed) >= max(1, joints_per_island):
                    break
                if any(np.linalg.norm(c - q) < 2 * (r + clearance + wall) for q in placed):
                    continue
                x, y = c
                # The probe is the hole plus a wall around it; it must sit inside the part receiving the hole.
                probe_lo = m3d.Manifold.cylinder(half + clearance + wall, r + clearance + wall).translate((x, y, p - half - clearance - wall))
                probe_hi = m3d.Manifold.cylinder(half + clearance + wall, r + clearance + wall).translate((x, y, p))
                if not _enclosed(lo, probe_lo) or (joint == "dowel" and not _enclosed(hi, probe_hi)):
                    continue
                hole_lo = m3d.Manifold.cylinder(half + clearance, r + clearance).translate((x, y, p - half - clearance))
                if joint == "peg":
                    peg = m3d.Manifold.cylinder(half, r, max(r - 0.3, 0.1)).mirror((0, 0, 1)).translate((x, y, p))
                    peg = peg + m3d.Manifold.cylinder(0.2, r).translate((x, y, p - 0.01))
                    hi = hi + peg
                else:
                    hi = hi - m3d.Manifold.cylinder(half + clearance, r + clearance).translate((x, y, p))
                    dowels += 1
                lo = lo - hole_lo
                placed.append(c)
            if placed:
                info["joints"] += len(placed)
            else:
                info["islands_without_joint"] += 1
    if info["islands_without_joint"]:
        info["note"] = "Some cut islands were too small or too thin for a joint; glue those by alignment."
    inv = _mat(P.T)
    info["dowels_to_print"] = dowels
    return hi.transform(inv), lo.transform(inv), info


def dowel_pin(diameter: float, length: float) -> m3d.Manifold:
    r = diameter / 2
    ch = min(0.4, r / 3)
    return (
        m3d.Manifold.cylinder(ch, r - ch, r)
        + m3d.Manifold.cylinder(length - 2 * ch, r).translate((0, 0, ch))
        + m3d.Manifold.cylinder(ch, r, r - ch).translate((0, 0, length - ch))
    )


# ---------------------------------------------------------------- planning

def _fit_scale(q: np.ndarray) -> float:
    if len(q) == 0:
        return np.inf
    d = np.sort(q.max(0) - q.min(0))
    return float(np.min(BED / np.maximum(d, 1e-6)))


def _positions(q: np.ndarray, axis: int, step: float, margin: float) -> np.ndarray:
    lo, hi = q[:, axis].min(), q[:, axis].max()
    return np.arange(lo + margin, hi - margin, step)


def _best(q: np.ndarray, k: int, step: float, margin: float, memo: dict, key: tuple) -> tuple[float, list]:
    """Best guillotine split of point cloud q into k pieces. Returns (scale, cuts)."""
    if k == 1:
        return _fit_scale(q), []
    if (key, k) in memo:
        return memo[(key, k)]
    best: tuple[float, list] = (0.0, [])
    for axis in range(3):
        for pos in _positions(q, axis, step, margin):
            m = q[:, axis] >= pos
            hi, lo = q[m], q[~m]
            for k_hi in range(1, k):
                s_hi, c_hi = _best(hi, k_hi, step, margin, memo, key + (axis, round(pos, 2), "a"))
                if s_hi <= best[0]:
                    continue
                s_lo, c_lo = _best(lo, k - k_hi, step, margin, memo, key + (axis, round(pos, 2), "b"))
                s = min(s_hi, s_lo)
                if s > best[0]:
                    best = (s, [{"axis": "xyz"[axis], "position": round(float(pos), 2), "pieces_high": k_hi, "pieces_low": k - k_hi, "high": c_hi, "low": c_lo}])
    memo[(key, k)] = best
    return best


def plan(stl: str, pieces: int = 4, sample: int = 40000, step: float | None = None) -> dict:
    """Find axis-aligned cuts into `pieces` parts that allow the largest uniform scale on the R6."""
    if not 1 <= pieces <= 5:
        raise ValueError("pieces must be between 1 and 5")
    pts = read_stl(stl).reshape(-1, 3)
    rng = np.random.default_rng(0)
    q = pts[rng.choice(len(pts), min(len(pts), sample), replace=False)]
    size = q.max(0) - q.min(0)
    step = step or max(2.0, float(size.max()) / 30)
    margin = max(5.0, float(size.min()) * 0.08)
    scale, tree = _best(q, pieces, step, margin, {}, ())
    scale = round(scale * 0.98, 3)  # 2 % safety: sampled points can miss extremes
    return {
        "pieces": pieces,
        "max_scale": scale,
        "original_size_mm": np.round(pts.max(0) - pts.min(0), 1).tolist(),
        "final_size_mm": np.round((pts.max(0) - pts.min(0)) * scale, 1).tolist(),
        "cut_tree": tree[0] if tree else None,
        "note": "Positions are in the ORIGINAL (unscaled) model coordinates. Pass cut_tree and scale to 'split'.",
    }


# ---------------------------------------------------------------- execution

def best_orientation(tris: np.ndarray) -> tuple[np.ndarray, bool]:
    """Rotate by axis permutation so the part fits the R6 (long side along the 130 mm axis or Z)."""
    pts = tris.reshape(-1, 3)
    d = pts.max(0) - pts.min(0)
    bed = np.array([R6["width_mm"], R6["depth_mm"], R6["z_max_mm"] - SUPPORT_ALLOWANCE_MM])
    best = None
    for perm in ([0, 1, 2], [1, 0, 2], [0, 2, 1], [2, 0, 1], [1, 2, 0], [2, 1, 0]):
        slack = (bed - d[perm]).min()
        # prefer the lowest height that still fits (shorter print)
        cand = (slack >= 0, -d[perm][2], slack)
        if best is None or cand > best[0]:
            best = (cand, perm)
    perm = best[1]
    out = tris[:, :, perm].copy()
    if np.linalg.det(np.eye(3)[perm]) < 0:  # odd permutation = mirror; negate one axis to make it a rotation
        out[:, :, 0] *= -1
    return out, bool(best[0][0])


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
    """Scale the model and apply a cut tree (from 'plan'), adding joints at every cut."""
    src = Path(stl).expanduser()
    model = to_manifold(read_stl(src)).scale((scale, scale, scale))
    base = Path(output).expanduser() if output else src.with_suffix("")
    base.parent.mkdir(parents=True, exist_ok=True)
    report: list[dict] = []
    files: list[dict] = []
    total_dowels = 0

    def rec(part: m3d.Manifold, tree: dict | None, name: str):
        nonlocal total_dowels
        if not tree:
            tris, fits = best_orientation(from_manifold(part))
            f = Path(f"{base}_part_{name}.stl")
            write_stl(f, tris)
            pts = tris.reshape(-1, 3)
            files.append({"file": str(f), "size_mm": np.round(pts.max(0) - pts.min(0), 1).tolist(), "fits_r6": fits, "volume_ml": round(part.volume() / 1000, 1)})
            return
        hi, lo, info = cut_one(part, tree["axis"], tree["position"] * scale, joint, diameter, length, clearance, min_wall, joints_per_island)
        info["cut"] = name
        total_dowels += info.pop("dowels_to_print")
        report.append(info)
        rec(hi, tree["high"][0] if tree.get("high") else None, name + "a")
        rec(lo, tree["low"][0] if tree.get("low") else None, name + "b")

    rec(model, cut_tree, "")
    out = {"scale": scale, "parts": files, "cuts": report}
    if total_dowels:
        f = Path(f"{base}_dowel_x{total_dowels}.stl")
        write_stl(f, from_manifold(dowel_pin(diameter, length)))
        out["dowel_file"] = str(f)
        out["note"] = f"Print {total_dowels} dowels (the STL contains one)."
    return out
