"""Lectura/escritura de STL (binario y ASCII) y conversión a manifold3d."""
from __future__ import annotations

import struct
from pathlib import Path

import manifold3d as m3d
import numpy as np


def leer_stl(path: str | Path) -> np.ndarray:
    """Devuelve un arreglo (n_triangulos, 3, 3) float64."""
    data = Path(path).read_bytes()
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if 84 + n * 50 == len(data):
            rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]), count=n, offset=84)
            return rec["v"].astype(np.float64)
    # ASCII
    verts = [list(map(float, line.split()[1:4])) for line in data.decode("ascii", "ignore").splitlines() if line.strip().startswith("vertex")]
    if not verts or len(verts) % 3:
        raise ValueError(f"No pude leer el STL: {path}")
    return np.asarray(verts, dtype=np.float64).reshape(-1, 3, 3)


def escribir_stl(path: str | Path, tris: np.ndarray) -> None:
    tris = np.asarray(tris, dtype=np.float32)
    n = len(tris)
    rec = np.zeros(n, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["v"] = tris
    nrm = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    largo = np.linalg.norm(nrm, axis=1, keepdims=True)
    rec["n"] = np.divide(nrm, largo, out=np.zeros_like(nrm), where=largo > 0)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"halot-mcp".ljust(80, b" "))
        f.write(struct.pack("<I", n))
        f.write(rec.tobytes())


def a_manifold(tris: np.ndarray) -> m3d.Manifold:
    pts = tris.reshape(-1, 3)
    # Soldar vértices duplicados (STL no comparte vértices)
    clave = np.round(pts / 1e-5).astype(np.int64)
    unicos, inv = np.unique(clave, axis=0, return_inverse=True)
    verts = np.zeros((len(unicos), 3), dtype=np.float64)
    verts[inv.ravel()] = pts
    caras = inv.reshape(-1, 3).astype(np.uint32)
    caras = caras[(caras[:, 0] != caras[:, 1]) & (caras[:, 1] != caras[:, 2]) & (caras[:, 0] != caras[:, 2])]
    mesh = m3d.Mesh(vert_properties=verts.astype(np.float32), tri_verts=caras)
    mesh.merge()
    man = m3d.Manifold(mesh)
    if man.status() != m3d.Error.NoError:
        raise ValueError(f"La malla no es cerrada/manifold ({man.status()}). Repárala primero (p. ej. en Blender: 3D Print Toolbox → Make Manifold).")
    return man


def de_manifold(man: m3d.Manifold) -> np.ndarray:
    mesh = man.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    return v[t]
