"""Cortar un STL por un plano alineado a un eje y agregar encajes (tarugos o pasadores)."""
from __future__ import annotations

from pathlib import Path

import manifold3d as m3d
import numpy as np

from .stl import a_manifold, de_manifold, escribir_stl, leer_stl

# Permutaciones cíclicas (rotaciones propias) que llevan el eje elegido a Z.
_P = {
    "z": np.eye(3),
    "x": np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]], dtype=float),  # (x,y,z)->(y,z,x)
    "y": np.array([[0, 0, 1], [1, 0, 0], [0, 1, 0]], dtype=float),  # (x,y,z)->(z,x,y)
}


def _mat(r: np.ndarray) -> list[list[float]]:
    return np.hstack([r, np.zeros((3, 1))]).tolist()


def _dentro(pts: np.ndarray, poligonos: list[np.ndarray]) -> np.ndarray:
    """Punto en polígono par-impar (respeta agujeros)."""
    res = np.zeros(len(pts), dtype=bool)
    x, y = pts[:, 0:1], pts[:, 1:2]
    for poly in poligonos:
        a = np.asarray(poly)
        b = np.roll(a, -1, axis=0)
        ax, ay, bx, by = a[:, 0], a[:, 1], b[:, 0], b[:, 1]
        cruza = ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / np.where(by - ay == 0, 1e-12, by - ay) + ax)
        res ^= (cruza.sum(axis=1) % 2).astype(bool)
    return res


def _dist_borde(pts: np.ndarray, poligonos: list[np.ndarray]) -> np.ndarray:
    d = np.full(len(pts), np.inf)
    for poly in poligonos:
        a = np.asarray(poly)
        b = np.roll(a, -1, axis=0)
        ab = b - a
        l2 = np.maximum((ab ** 2).sum(1), 1e-12)
        t = np.clip(((pts[:, None, :] - a[None]) * ab[None]).sum(2) / l2, 0, 1)
        proy = a[None] + t[..., None] * ab[None]
        d = np.minimum(d, np.sqrt(((pts[:, None, :] - proy) ** 2).sum(2)).min(1))
    return d


def _elegir_puntos(seccion: m3d.CrossSection, margen: float, n_por_isla: int) -> tuple[list[np.ndarray], int]:
    """Elige centros de encaje dentro de cada isla de la sección, alejados del borde."""
    puntos: list[np.ndarray] = []
    omitidas = 0
    for isla in seccion.decompose():
        interior = isla.offset(-margen)
        if interior.is_empty() or interior.area() < 1e-6:
            omitidas += 1
            continue
        polys = [np.asarray(p) for p in interior.to_polygons()]
        (x0, y0), (x1, y1) = np.asarray(interior.bounds()).reshape(2, 2)
        paso = max(0.25, max(x1 - x0, y1 - y0) / 60)
        gx, gy = np.meshgrid(np.arange(x0, x1 + paso, paso), np.arange(y0, y1 + paso, paso))
        cand = np.column_stack([gx.ravel(), gy.ravel()])
        cand = cand[_dentro(cand, polys)]
        if len(cand) == 0:
            omitidas += 1
            continue
        holgura_borde = _dist_borde(cand, [np.asarray(p) for p in isla.to_polygons()])
        elegidos = [cand[np.argmax(holgura_borde)]]
        while len(elegidos) < n_por_isla:
            dmin = np.min([np.linalg.norm(cand - e, axis=1) for e in elegidos], axis=0)
            i = int(np.argmax(dmin))
            if dmin[i] < 2 * margen:  # no caben más sin chocar
                break
            elegidos.append(cand[i])
        puntos.extend(elegidos)
    return puntos, omitidas


def cortar(
    stl: str,
    eje: str = "z",
    posicion: float | None = None,
    fraccion: float = 0.5,
    encaje: str = "tarugo",
    diametro: float = 4.0,
    largo: float = 8.0,
    holgura: float = 0.1,
    pared_min: float = 1.5,
    encajes_por_isla: int = 1,
    salida: str | None = None,
) -> dict:
    eje = eje.lower()
    if eje not in _P:
        raise ValueError("eje debe ser x, y o z")
    if encaje not in ("tarugo", "pasador", "ninguno"):
        raise ValueError("encaje debe ser 'tarugo', 'pasador' o 'ninguno'")
    ruta = Path(stl).expanduser()
    modelo = a_manifold(leer_stl(ruta))

    P = _P[eje]
    rot = modelo.transform(_mat(P))  # eje elegido -> Z
    (_, _, z0), (_, _, z1) = np.asarray(rot.bounding_box()).reshape(2, 3)
    p = float(posicion) if posicion is not None else z0 + (z1 - z0) * fraccion
    if not (z0 < p < z1):
        raise ValueError(f"La posición {p:.2f} mm queda fuera del modelo en {eje} ({z0:.2f} a {z1:.2f}).")

    arriba, abajo = rot.split_by_plane((0, 0, 1), p)
    r = diametro / 2
    info: dict = {"eje": eje, "posicion_mm": round(p, 3), "encaje": encaje}
    extras: list[m3d.Manifold] = []

    if encaje != "ninguno":
        seccion = rot.slice(p)
        puntos, omitidas = _elegir_puntos(seccion, r + holgura + pared_min, max(1, encajes_por_isla))
        if not puntos:
            raise ValueError(
                f"No cabe ningún encaje de Ø{diametro} mm con {pared_min} mm de pared. Prueba un diámetro menor, otra posición, o encaje='ninguno'."
            )
        info["encajes"] = len(puntos)
        info["islas_sin_encaje"] = omitidas
        mitad = largo / 2
        for x, y in puntos:
            hueco = m3d.Manifold.cylinder(mitad + holgura, r + holgura).translate((x, y, p - mitad - holgura))
            if encaje == "tarugo":
                # Tarugo macho pegado a la pieza de arriba, hueco en la de abajo.
                macho = m3d.Manifold.cylinder(mitad, r, max(r - 0.3, 0.1)).mirror((0, 0, 1)).translate((x, y, p))
                macho = macho + m3d.Manifold.cylinder(0.2, r).translate((x, y, p - 0.01))
                arriba = arriba + macho
                abajo = abajo - hueco
            else:  # pasador: agujeros en ambas y pieza suelta
                hueco_arriba = m3d.Manifold.cylinder(mitad + holgura, r + holgura).translate((x, y, p))
                arriba = arriba - hueco_arriba
                abajo = abajo - hueco
        if encaje == "pasador":
            ch = min(0.4, r / 3)
            pas = (
                m3d.Manifold.cylinder(ch, r - ch, r)
                + m3d.Manifold.cylinder(largo - 2 * ch, r).translate((0, 0, ch))
                + m3d.Manifold.cylinder(ch, r, r - ch).translate((0, 0, largo - ch))
            )
            extras = [pas] * len(puntos)

    inv = _mat(P.T)
    base = Path(salida).expanduser() if salida else ruta.with_suffix("")
    base.parent.mkdir(parents=True, exist_ok=True)
    archivos = []
    for nombre, pieza in (("A", arriba.transform(inv)), ("B", abajo.transform(inv))):
        f = Path(f"{base}_{nombre}.stl")
        escribir_stl(f, de_manifold(pieza))
        archivos.append(str(f))
    if extras:
        f = Path(f"{base}_pasador_x{len(extras)}.stl")
        escribir_stl(f, de_manifold(extras[0]))
        archivos.append(str(f))
        info["nota"] = f"Imprime {len(extras)} pasadores (el STL trae uno)."
    info["archivos"] = archivos
    info["volumen_ml"] = {"A": round(arriba.volume() / 1000, 2), "B": round(abajo.volume() / 1000, 2)}
    return info
