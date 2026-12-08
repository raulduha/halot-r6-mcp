"""Genera la pieza de prueba: bloque 20x20 mm cortado en dos con tarugo y una "F" en relieve.

Uso: uv run python pruebas/generar_prueba.py
"""
from pathlib import Path

import manifold3d as m

from halot_mcp import laminado
from halot_mcp.corte import cortar
from halot_mcp.stl import de_manifold, escribir_stl

AQUI = Path(__file__).parent

base = m.Manifold.cube((20, 20, 16))
# "F" en relieve sobre la cara de arriba: con la pieza armada y apoyada debe leerse derecha.
F = (
    m.Manifold.cube((3, 14, 1.2)).translate((5, 3, 16))
    + m.Manifold.cube((9, 3, 1.2)).translate((5, 14, 16))
    + m.Manifold.cube((6, 3, 1.2)).translate((5, 9, 16))
)
escribir_stl(AQUI / "prueba_F.stl", de_manifold(base + F))

print(cortar(str(AQUI / "prueba_F.stl"), eje="z", posicion=8, encaje="tarugo", diametro=4, largo=6, holgura=0.1, salida=str(AQUI / "prueba_F")))

sl1 = laminado.laminar_sl1([str(AQUI / "prueba_F_A.stl"), str(AQUI / "prueba_F_B.stl")], str(AQUI / "prueba_F.sl1"))
salida = laminado.convertir_cxdlpv4(sl1, str(AQUI / "prueba_F.cxdlpv4"))
print(laminado.revisar(salida))
print(f"Listo: {salida}")
