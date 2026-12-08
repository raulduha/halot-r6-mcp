"""MCP local para preparar STL de resina para la Creality Halot-R6.

Flujo: info_stl -> cortar (encajes) -> laminar (STL -> .cxdlpv4) -> revisar -> copiar al pendrive.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np
from mcp.server.mcpserver import MCPServer

from . import corte, laminado
from .stl import leer_stl

mcp = MCPServer("halot-r6")
REFERENCIA = os.environ.get("HALOT_REFERENCIA")  # .cxdlpv4 de fábrica de tu propia R6 (opcional)


def _limpio(o):
    if isinstance(o, dict):
        return {k: _limpio(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_limpio(v) for v in o]
    if isinstance(o, np.generic):
        return o.item()
    return o


@mcp.tool()
def info_stl(stl: str) -> dict:
    """Tamaño (mm), triángulos y si cabe en la cama de la Halot-R6 (82.6 x 130.6 x 160 mm) en alguna orientación de ejes."""
    t = leer_stl(Path(stl).expanduser())
    pts = t.reshape(-1, 3)
    lo, hi = pts.min(0), pts.max(0)
    tam = hi - lo
    cama = sorted([laminado.R6["ancho_mm"], laminado.R6["alto_mm"], laminado.R6["z_max_mm"]])
    return _limpio({
        "triangulos": len(t),
        "min_mm": lo.round(2).tolist(),
        "max_mm": hi.round(2).tolist(),
        "tamano_mm": tam.round(2).tolist(),
        "cabe_en_la_r6": bool(all(a <= b for a, b in zip(sorted(tam), cama))),
        "nota": "Con soportes suma ~5 mm de alto. Si no cabe, usa 'cortar'.",
    })


@mcp.tool()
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
    """Corta el STL con un plano perpendicular a 'eje' (x|y|z), en 'posicion' (mm absolutos) o en 'fraccion' (0-1) del largo.

    encaje: 'tarugo' (macho en la pieza A, hueco en B), 'pasador' (agujeros en ambas + STL de pasador suelto, más resistente en resina) o 'ninguno'.
    holgura: radial por lado en mm (resina: 0.1-0.15). Pone un encaje por cada isla de la sección (p. ej. cada pierna), alejado del borde al menos pared_min.
    Genera <salida>_A.stl, <salida>_B.stl (y <salida>_pasador_xN.stl).
    """
    return _limpio(corte.cortar(stl, eje, posicion, fraccion, encaje, diametro, largo, holgura, pared_min, encajes_por_isla, salida))


@mcp.tool()
def laminar(
    stls: list[str],
    salida: str,
    altura_capa: float = 0.05,
    exposicion: float = 3.0,
    exposicion_base: float = 40.0,
    capas_base: int = 2,
    soportes: bool = True,
    elevacion: float = 5.0,
    hueco: bool = False,
    pared_hueco: float = 2.0,
    rotar_x: float = 0.0,
    rotar_y: float = 0.0,
    ordenar: bool = True,
) -> dict:
    """Lamina uno o más STL para la Halot-R6 y genera un .cxdlpv4 listo para el pendrive (después de 'revisar').

    Usa PrusaSlicer (soportes automáticos, pad) -> .sl1 -> UVtools -> .cxdlpv4 con los parámetros de máquina de la R6.
    Defaults = archivo de fábrica de la R6 (3 s / 40 s base, 2 capas base, 0.05 mm). Ajusta exposición a tu resina.
    hueco=True vacía la pieza pero NO agrega agujeros de drenaje: evítalo en piezas grandes o agrega los agujeros antes.
    ordenar=False respeta la posición XY de los STL en la cama.
    """
    salida = str(Path(salida).expanduser())
    if not salida.lower().endswith(".cxdlpv4"):
        salida += ".cxdlpv4"
    with tempfile.TemporaryDirectory() as d:
        sl1 = laminado.laminar_sl1(
            stls, f"{d}/tmp.sl1", altura_capa, exposicion, exposicion_base, soportes, elevacion,
            True, hueco, pared_hueco, rotar_x, rotar_y, ordenar, capas_base=capas_base,
        )
        laminado.convertir_cxdlpv4(sl1, salida, capas_base)
    resultado = laminado.revisar(salida, REFERENCIA)
    resultado["archivo"] = salida
    if resultado["ok"]:
        resultado["siguiente_paso"] = "Copia el .cxdlpv4 al pendrive. Primera vez: imprime mirando, con la mano en STOP."
    return _limpio(resultado)


@mcp.tool()
def revisar(archivo: str, referencia: str | None = None) -> dict:
    """Revisa un .cxdlpv4 antes de imprimir: formato v4, modelo R004, resolución, altura de capa > 0, Z coherente, elevación > 0,
    exposiciones razonables y problemas de geometría (islas, ventosas…). 'ok': False = NO imprimir.
    referencia: .cxdlpv4 de fábrica de tu R6 para comparar parámetros de máquina (o variable HALOT_REFERENCIA)."""
    return _limpio(laminado.revisar(archivo, referencia or REFERENCIA))


@mcp.tool()
def propiedades(archivo: str) -> dict:
    """Muestra las propiedades de un archivo laminado (.cxdlpv4, .sl1, etc.) leídas con UVtools."""
    return laminado.propiedades(archivo)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
