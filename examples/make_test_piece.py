"""Build the test piece: a 20x20 mm block cut in two with a peg and a raised "F" on top.

Usage: uv run python examples/make_test_piece.py
Checks in one print: mirroring (the F must read correctly), joint fit and exposure.
"""
from pathlib import Path

import manifold3d as m

from halot_mcp import cut, mesh, slicing

HERE = Path(__file__).parent

block = m.Manifold.cube((20, 20, 16))
letter_f = (
    m.Manifold.cube((3, 14, 1.2)).translate((5, 3, 16))
    + m.Manifold.cube((9, 3, 1.2)).translate((5, 14, 16))
    + m.Manifold.cube((6, 3, 1.2)).translate((5, 9, 16))
)
top, bottom, info = cut.cut_one(block + letter_f, "z", 8, joint="peg", diameter=4, length=6, clearance=0.1)
print(info)
parts = [HERE / "test_F_top.stl", HERE / "test_F_bottom.stl"]
mesh.write_stl(parts[0], mesh.from_manifold(top))
mesh.write_stl(parts[1], mesh.from_manifold(bottom))

sl1 = slicing.slice_sl1([str(p) for p in parts], str(HERE / "test_F.sl1"))
out = slicing.convert_cxdlpv4(sl1, str(HERE / "test_F.cxdlpv4"))
print(slicing.check(out))
print(f"Done: {out}")
