# halot-r6-mcp

**Slice resin prints for the Creality Halot-R6 on Linux, and split big models into interlocking parts, by asking Claude (or any MCP client).**

Creality's own slicer, HALOT BOX, only exists for Windows and macOS. This project does the same job on Linux with open-source tools and exposes it as an [MCP](https://modelcontextprotocol.io) server, so you can say things like:

> "Split this figure into 4 parts as big as possible, with pegs, and slice them for the Halot."

and get `.cxdlpv4` files ready to copy to the printer's USB stick.

> ⚠️ **Experimental.** The `.cxdlpv4` output was compared layer by layer against a file made by HALOT BOX, and it matches. Still, **watch your first print with a hand on the STOP button.** See [Safety](#safety).

---

## What it does

| Tool | What it does |
|---|---|
| `stl_info` | Size, triangle count, holes in the mesh, and whether it fits the R6 build volume. |
| `repair` | Closes holes and fixes broken meshes (common in downloaded models). Required before cutting. |
| `plan_cuts` | Finds where to cut a model into N parts so it can be printed **as large as possible**, with every part fitting the printer. |
| `split` | Scales the model and makes all the planned cuts, adding **joints** (pegs or dowels) so the parts line up and hold together. Each part is rotated to fit the bed. |
| `cut_once` | A single manual cut at a position you choose, with joints. |
| `slice` | STL → `.cxdlpv4`: auto supports, layers, and the R6 machine settings. |
| `check` | Safety check of a sliced file before printing. Blocks dangerous files. |
| `properties` | Shows the settings stored in any sliced file. |

### How it works

```
STL ─repair─▶ closed mesh ─plan_cuts/split─▶ parts with joints ─PrusaSlicer─▶ .sl1 ─UVtools─▶ .cxdlpv4 ─check─▶ USB stick
```

- **[manifold3d](https://github.com/elalish/manifold)**: fast, robust solid geometry for cuts and joints.
- **[MeshFix](https://github.com/pyvista/pymeshfix)**: closes holes in broken meshes.
- **[PrusaSlicer](https://github.com/prusa3d/PrusaSlicer)**, headless command line: auto supports and slicing to `.sl1`.
- **[UVtools](https://github.com/sn4k3/UVtools)**, command line: converts `.sl1` to `.cxdlpv4` (header v4, machine `R004`) and detects issues.

### Joints

- **peg**: a tapered peg sticks out of one part and fits a hole in the other.
- **dowel**: holes in both parts plus a separate pin you print. This is stronger in resin.

Each cut gets one joint per "island" of the cut surface (for example one per leg). A joint is skipped where it would break through a thin wall. The default clearance is 0.1 mm per side; use 0.15 mm if your parts come out too tight.

---

## Install (Linux)

### 1. External programs

**PrusaSlicer** (Arch Linux; use your distro's package manager or Flatpak elsewhere):
```bash
sudo pacman -S prusa-slicer
```

**UVtools**, portable version with no system install:
```bash
mkdir -p ~/.local/opt/uvtools && cd ~/.local/opt/uvtools
curl -LO https://github.com/sn4k3/UVtools/releases/download/v7.2.0/UVtools_linux-x64_v7.2.0.zip
unzip UVtools_linux-x64_v7.2.0.zip && chmod +x UVtoolsCmd
```

### 2. This project

Requires [uv](https://docs.astral.sh/uv/):
```bash
git clone https://github.com/raulduha/halot-r6-mcp.git
cd halot-r6-mcp
uv sync
```

### 3. Connect it to Claude Code

```bash
claude mcp add halot-r6 --scope user \
  -e HALOT_UVTOOLSCMD=$HOME/.local/opt/uvtools/UVtoolsCmd \
  -e HALOT_REFERENCE=/path/to/your/factory-sample.cxdlpv4 \
  -- $PWD/.venv/bin/halot-mcp
```

For Claude Desktop or any other MCP client, the server command is `.venv/bin/halot-mcp` (stdio).

### Environment variables

| Variable | Purpose | Required? |
|---|---|---|
| `HALOT_UVTOOLSCMD` | Path to `UVtoolsCmd` | Only if it is not on `PATH` or in `~/.local/opt/uvtools` |
| `HALOT_PRUSASLICER` | Path to `prusa-slicer` | Only if it is not on `PATH` |
| `HALOT_REFERENCE` | A `.cxdlpv4` **from your own R6**, such as the sample file on the USB stick it shipped with. `check` compares format, model and resolution against it. | No, but recommended |

> Creality's sample files are **not** included in this repo; they belong to Creality. Use the one from your own USB stick.

---

## Usage

With the server connected, just ask in plain language:

- "Does `figure.stl` fit the Halot?"
- "Repair it and split it into 4 parts as big as possible, with dowels."
- "Cut it in half at Z = 60 mm with 4 mm pegs."
- "Slice `part_a.stl` with 2.5 s exposure."

### Default print settings

These come from the R6 factory sample file. **Tune the exposure for your resin**; every resin is different.

| Setting | Value |
|---|---|
| Layer height | 0.05 mm |
| Exposure / bottom exposure | 3 s / 40 s |
| Bottom layers | 2 |
| Lift | 5 mm at 120 mm/min |
| Light-off delay | 4 s |

---

## Safety

- **`check` blocks dangerous files.** It rejects a layer height ≤ 0 (on an R6 that made the build plate crash: [UVtools #1095](https://github.com/sn4k3/UVtools/issues/1095)), irregular layer heights, a machine model other than `R004`, a resolution other than 1620×2560, and a lift of 0. If it says `"ok": false`, **do not print**.
- **Watch the first print.** The format is undocumented. The output matches HALOT BOX layer by layer, but you are the last safety check.
- **Hollow parts**: `hollow=true` hollows the part but does **not** add drain holes. Without them, resin gets trapped and suction cups form.
- No warranty of any kind (see [LICENSE](LICENSE)).

### Test piece

`examples/make_test_piece.py` builds a 20 × 20 mm block cut in two, with a peg and a raised **"F"** on top. One print checks:

1. **Mirroring**: with the block assembled and standing, the F must read correctly.
2. **Joint fit**: the peg should go in snugly without forcing.
3. **Exposure**: details neither burnt nor missing.

```bash
uv run python examples/make_test_piece.py   # writes examples/test_F.cxdlpv4
```

---

## Technical notes (for porting to other printers)

- **PrusaSlicer profile for the R6**: `display_orientation = landscape` and `display_mirror_x = 1`, with 1620×2560 px over 82.62×130.56 mm. `portrait` produces rotated layers; the comparison against HALOT BOX caught it. Overlap with HALOT BOX is 83–99 % per layer, and the differences are 1–2 px of edge rasterisation.
- **UVtools 7.2 CLI quirks**: `set-properties` cannot save `.cxdlpv4` or `.sl1` files ("partial decoded"). Instead:
  - Lift, speeds and delays travel in `printer_notes` between `START_CUSTOM_VALUES` and `END_CUSTOM_VALUES`, which UVtools reads when converting.
  - Bottom layers (`numFade`) and the machine model (`printer_settings_id = R004`) are patched inside the `.sl1` zip before conversion, because the PrusaSlicer CLI ignores `faded_layers`.
- **Cut planning**: a guillotine search over axis-aligned cuts on a sampled point cloud, maximising the smallest per-part scale factor that still fits the bed. It allows for 7 mm of support height and keeps a 2 % safety margin.
- Tested with PrusaSlicer 2.9.6, UVtools 7.2.0, and an R6 factory file with header v4 / `R004`.

### Layout

```
src/halot_mcp/
├── server.py    # MCP tools
├── cut.py       # cuts, joints, cut planning (manifold3d)
├── slicing.py   # PrusaSlicer → UVtools → .cxdlpv4, safety check
└── mesh.py      # STL I/O and repair
examples/
└── make_test_piece.py
```

## License

MIT. PrusaSlicer and UVtools (AGPL) are run as external programs and are not bundled.

Not affiliated with Creality, Prusa Research or UVtools. "Halot" is a trademark of Creality.
