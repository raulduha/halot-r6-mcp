"""STL reading/writing (binary and ASCII), repair, and conversion to manifold3d."""
from __future__ import annotations

import struct
from pathlib import Path

import manifold3d as m3d
import numpy as np

_REC = np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")])


def read_stl(path: str | Path) -> np.ndarray:
    """Return an (n_triangles, 3, 3) float64 array."""
    data = Path(path).expanduser().read_bytes()
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if 84 + n * 50 == len(data):
            return np.frombuffer(data, dtype=_REC, count=n, offset=84)["v"].astype(np.float64)
    verts = [list(map(float, line.split()[1:4])) for line in data.decode("ascii", "ignore").splitlines() if line.strip().startswith("vertex")]
    if not verts or len(verts) % 3:
        raise ValueError(f"Could not read STL: {path}")
    return np.asarray(verts, dtype=np.float64).reshape(-1, 3, 3)


def write_stl(path: str | Path, tris: np.ndarray) -> None:
    tris = np.asarray(tris, dtype=np.float32)
    rec = np.zeros(len(tris), dtype=_REC)
    rec["v"] = tris
    nrm = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(nrm, axis=1, keepdims=True)
    rec["n"] = np.divide(nrm, length, out=np.zeros_like(nrm), where=length > 0)
    path = Path(path).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"halot-r6-mcp".ljust(80, b" "))
        f.write(struct.pack("<I", len(tris)))
        f.write(rec.tobytes())


def indexed(tris: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Weld duplicate vertices (STL does not share them). Returns (vertices, faces)."""
    pts = tris.reshape(-1, 3)
    key = np.round(pts / 1e-5).astype(np.int64)
    uniq, inv = np.unique(key, axis=0, return_inverse=True)
    verts = np.zeros((len(uniq), 3), dtype=np.float64)
    verts[inv.ravel()] = pts
    faces = inv.reshape(-1, 3)
    faces = faces[(faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])]
    return verts, faces


def open_edges(faces: np.ndarray) -> int:
    e = np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1)
    _, c = np.unique(e, axis=0, return_counts=True)
    return int((c != 2).sum())


def components(v: np.ndarray, f: np.ndarray) -> list[np.ndarray]:
    """Split faces into connected components (shells). Returns a list of face-index arrays."""
    import scipy.sparse as sp
    from scipy.sparse.csgraph import connected_components

    e = np.concatenate([f[:, [0, 1]], f[:, [1, 2]]])
    g = sp.coo_matrix((np.ones(len(e), dtype=np.int8), (e[:, 0], e[:, 1])), shape=(len(v), len(v)))
    _, labels = connected_components(g, directed=False)
    fl = labels[f[:, 0]]
    order = np.argsort(fl, kind="stable")
    cuts = np.flatnonzero(np.diff(fl[order])) + 1
    return np.split(order, cuts)


def _manifold(v: np.ndarray, f: np.ndarray) -> m3d.Manifold:
    mesh = m3d.Mesh(vert_properties=np.asarray(v, dtype=np.float32), tri_verts=np.asarray(f, dtype=np.uint32))
    mesh.merge()
    return m3d.Manifold(mesh)


def repair(tris: np.ndarray, min_triangles: int = 20) -> tuple[np.ndarray, dict]:
    """Make a printable closed solid from a messy mesh.

    Many downloaded figures are dozens of overlapping shells, each with holes where it tucks into another.
    Repairing the whole mesh at once with MeshFix keeps only one shell, so each shell is closed separately
    (MeshFix) and then all shells are merged with a boolean union (manifold3d).
    """
    import pymeshfix

    v, f = indexed(tris)
    shells = components(v, f)
    solids: list[m3d.Manifold] = []
    stats = {"shells": len(shells), "already_closed": 0, "repaired": 0, "dropped": 0}
    for idx in shells:
        if len(idx) < min_triangles:
            stats["dropped"] += 1
            continue
        sf = f[idx]
        used, local = np.unique(sf, return_inverse=True)
        sv, sf = v[used], local.reshape(-1, 3)
        man = _manifold(sv, sf)
        if man.status() != m3d.Error.NoError:
            mf = pymeshfix.MeshFix(sv, sf)
            mf.repair(joincomp=False, remove_smallest_components=False)
            man = _manifold(mf.points, mf.faces)
            if man.status() != m3d.Error.NoError or man.is_empty():
                stats["dropped"] += 1
                continue
            stats["repaired"] += 1
        else:
            stats["already_closed"] += 1
        solids.append(man)
    if not solids:
        raise ValueError("Nothing could be repaired.")
    merged = m3d.Manifold.batch_boolean(solids, m3d.OpType.Add)
    stats["triangles"] = int(merged.num_tri())
    stats["volume_ml"] = round(merged.volume() / 1000, 1)
    return from_manifold(merged), stats


def to_manifold(tris: np.ndarray) -> m3d.Manifold:
    v, f = indexed(tris)
    mesh = m3d.Mesh(vert_properties=v.astype(np.float32), tri_verts=f.astype(np.uint32))
    mesh.merge()
    man = m3d.Manifold(mesh)
    if man.status() != m3d.Error.NoError:
        raise ValueError(
            f"The mesh is not closed/manifold ({man.status()}, {open_edges(f)} open edges). Run the 'repair' tool first."
        )
    return man


def from_manifold(man: m3d.Manifold) -> np.ndarray:
    mesh = man.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    return v[np.asarray(mesh.tri_verts)]
