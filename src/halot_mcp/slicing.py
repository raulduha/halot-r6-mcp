"""STL -> .sl1 (PrusaSlicer CLI) -> .cxdlpv4 (UVtoolsCmd) for the Creality Halot-R6, plus safety checks."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

# --- Machine (verified against a factory .cxdlpv4 from a Halot-R6: header v4, model R004) ---
R6 = {
    "model": "R004",
    "res_x": 1620,
    "res_y": 2560,
    "width_mm": 82.62,
    "depth_mm": 130.56,
    "z_max_mm": 160.0,
}

# Default print parameters = the ones in the R6 factory sample file.
DEFAULTS = {
    "layer_height": 0.05,
    "exposure": 3.0,
    "bottom_exposure": 40.0,
    "bottom_layers": 2,
    "lift_mm": 5.0,
    "lift_speed": 120.0,
    "retract_speed": 120.0,
    "light_off_delay": 4.0,
}

# landscape + mirror_x=1 was validated layer by layer against a HALOT BOX output
# (portrait comes out rotated).
R6_PROFILE = """\
printer_technology = SLA
sla_archive_format = SL1
bed_shape = 0x0,{width}x0,{width}x{depth},0x{depth}
display_width = {width}
display_height = {depth}
display_pixels_x = {px}
display_pixels_y = {py}
display_orientation = {orientation}
display_mirror_x = {mirror_x}
display_mirror_y = {mirror_y}
max_print_height = {zmax}
elefant_foot_compensation = 0.2
elefant_foot_min_width = 0.2
min_exposure_time = 0.5
max_exposure_time = 120
min_initial_exposure_time = 0.5
max_initial_exposure_time = 300
gamma_correction = 1
printer_correction = 1,1,1
layer_height = {layer}
initial_layer_height = {layer}
exposure_time = {exp}
initial_exposure_time = {bottom_exp}
faded_layers = {bottom_layers}
printer_model = {model}
supports_enable = {supports}
support_tree_type = default
support_object_elevation = {elevation}
pad_enable = {pad}
pad_around_object = {pad_around}
hollowing_enable = {hollow}
hollowing_min_thickness = {hollow_wall}
printer_notes = PRINTER_VENDOR_CREALITY\\nPRINTER_MODEL_HALOT-R6\\nFILEFORMAT_CXDLPV4\\n\\nSTART_CUSTOM_VALUES\\n{custom}\\nEND_CUSTOM_VALUES
"""


def _find(name: str, *alternatives: str) -> str:
    for n in (name, *alternatives):
        if os.path.sep in n and Path(n).expanduser().exists():
            return str(Path(n).expanduser())
        p = shutil.which(n)
        if p:
            return p
    raise FileNotFoundError(f"Could not find {name}. Check the installation steps in the README.")


def prusaslicer() -> str:
    return _find(os.environ.get("HALOT_PRUSASLICER", "prusa-slicer"), "PrusaSlicer", "prusa-slicer-console")


def uvtools() -> str:
    return _find(os.environ.get("HALOT_UVTOOLSCMD", "UVtoolsCmd"), "~/.local/opt/uvtools/UVtoolsCmd", "uvtoolscmd")


def _run(cmd: list[str], timeout: int = 1800) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        raise RuntimeError(f"Failed: {' '.join(cmd[:2])} …\n{out[-2000:]}")
    return out


def slice_sl1(
    stls: list[str],
    output_sl1: str,
    layer_height: float = DEFAULTS["layer_height"],
    exposure: float = DEFAULTS["exposure"],
    bottom_exposure: float = DEFAULTS["bottom_exposure"],
    supports: bool = True,
    elevation: float = 5.0,
    pad: bool = True,
    hollow: bool = False,
    hollow_wall: float = 2.0,
    rotate_x: float = 0.0,
    rotate_y: float = 0.0,
    arrange: bool = True,
    mirror_x: int = 1,
    mirror_y: int = 0,
    orientation: str = "landscape",
    bottom_layers: int = DEFAULTS["bottom_layers"],
) -> str:
    """Slice STLs to a Prusa .sl1 archive using the R6 geometry."""
    custom = {
        "MachineName": R6["model"],
        "BottomLayerCount": bottom_layers,
        "TransitionLayerCount": 0,
        "BottomLiftHeight": DEFAULTS["lift_mm"],
        "LiftHeight": DEFAULTS["lift_mm"],
        "BottomLiftSpeed": DEFAULTS["lift_speed"],
        "LiftSpeed": DEFAULTS["lift_speed"],
        "RetractSpeed": DEFAULTS["retract_speed"],
        "BottomLightOffDelay": DEFAULTS["light_off_delay"],
        "LightOffDelay": DEFAULTS["light_off_delay"],
        "BottomLightPWM": 255,
        "LightPWM": 255,
    }
    profile = R6_PROFILE.format(
        width=R6["width_mm"], depth=R6["depth_mm"], px=R6["res_x"], py=R6["res_y"], zmax=R6["z_max_mm"],
        mirror_x=mirror_x, mirror_y=mirror_y, orientation=orientation, bottom_layers=bottom_layers, model=R6["model"],
        custom="\\n".join(f"{k}_{v:g}" if isinstance(v, (int, float)) else f"{k}_{v}" for k, v in custom.items()),
        layer=layer_height, exp=exposure, bottom_exp=bottom_exposure,
        supports=int(supports), elevation=elevation if supports else 0, pad=int(pad),
        pad_around=int(pad and not supports), hollow=int(hollow), hollow_wall=hollow_wall,
    )
    with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
        f.write(profile)
        ini = f.name
    try:
        cmd = [prusaslicer(), "--export-sla", "--load", ini, "--output", str(Path(output_sl1).expanduser())]
        if rotate_x:
            cmd += ["--rotate-x", str(rotate_x)]
        if rotate_y:
            cmd += ["--rotate-y", str(rotate_y)]
        if not arrange:
            cmd += ["--dont-arrange"]
        cmd += [str(Path(s).expanduser()) for s in stls]
        _run(cmd)
    finally:
        os.unlink(ini)
    return str(Path(output_sl1).expanduser())


def properties(path: str) -> dict[str, str]:
    out = _run([uvtools(), "--no-progress", "print-properties", str(Path(path).expanduser())])
    props = {}
    for line in out.splitlines():
        m = re.match(r"^([A-Za-z0-9_]+): (.*)$", line.strip())
        if m and "," not in m.group(1):
            props.setdefault(m.group(1), m.group(2))
    return props


def _patch_sl1(sl1: str, bottom_layers: int) -> str:
    """The PrusaSlicer CLI ignores faded_layers and leaves the printer id empty; UVtools reads
    BottomLayerCount (numFade) and MachineName (printer_settings_id) from there. Patch them in the zip."""
    tmp = sl1 + ".fix.sl1"
    with zipfile.ZipFile(sl1) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for it in zi.infolist():
            data = zi.read(it.filename)
            if it.filename == "config.ini":
                t = re.sub(r"(?m)^numFade = .*$", f"numFade = {bottom_layers}", data.decode())
                t = re.sub(r"(?m)^printerModel = .*$", f"printerModel = {R6['model']}", t)
                data = t.encode()
            elif it.filename == "prusaslicer.ini":
                t = data.decode()
                t = re.sub(r"(?m)^printer_settings_id = .*$", f"printer_settings_id = {R6['model']}", t)
                if "printer_settings_id" not in t:
                    t += f"\nprinter_settings_id = {R6['model']}\n"
                data = t.encode()
            zo.writestr(it, data)
    return tmp


def convert_cxdlpv4(sl1: str, output: str, bottom_layers: int = DEFAULTS["bottom_layers"]) -> str:
    """Convert .sl1 -> .cxdlpv4. Lift/speeds/delays travel in printer_notes (START_CUSTOM_VALUES);
    bottom layers and model are patched into the .sl1 (UVtoolsCmd set-properties cannot re-encode these formats)."""
    output = str(Path(output).expanduser())
    fixed = _patch_sl1(str(Path(sl1).expanduser()), bottom_layers)
    try:
        _run([uvtools(), "--no-progress", "convert", fixed, "cxdlpv4", output])
    finally:
        os.unlink(fixed)
    return output


ISSUE_HELP = {
    "Island": "unsupported areas that may detach",
    "Overhang": "overhangs",
    "ResinTrap": "trapped resin (hollow part without drain holes)",
    "SuctionCup": "suction cup (cavity closed against the FEP)",
    "TouchingBound": "touches the edge of the screen",
    "PrintHeight": "taller than the build volume",
    "EmptyLayer": "empty layer",
}


def check(path: str, reference: str | None = None) -> dict:
    """Safety checks. ok=False means DO NOT PRINT."""
    p = properties(path)
    errors: list[str] = []
    warnings: list[str] = []

    def num(k: str) -> float:
        try:
            return float(p.get(k, "nan").replace(",", "."))
        except ValueError:
            return float("nan")

    if not path.lower().endswith(".cxdlpv4"):
        errors.append("The R6 reads .cxdlpv4; this file is not one.")
    if p.get("Version") != "4":
        errors.append(f"File format version {p.get('Version')} (the R6 uses 4).")
    if p.get("MachineName") != R6["model"]:
        errors.append(f"Machine model '{p.get('MachineName')}' (the R6 is {R6['model']}).")
    if (num("ResolutionX"), num("ResolutionY")) != (R6["res_x"], R6["res_y"]):
        errors.append(f"Resolution {p.get('ResolutionX')}x{p.get('ResolutionY')} (the R6 is 1620x2560).")
    layer, n, height = num("LayerHeight"), num("LayerCount"), num("PrintHeight")
    if not layer > 0:
        errors.append("Layer height ≤ 0: risk of a build plate crash (UVtools issue #1095).")
    if not n > 0:
        errors.append("No layers.")
    if not (0 < height <= R6["z_max_mm"]):
        errors.append(f"Print height {height} mm outside 0–{R6['z_max_mm']} mm.")
    if layer > 0 and n > 0 and abs(height - layer * n) > layer * 2:
        errors.append(f"Total height {height} mm does not match {int(n)} layers × {layer} mm: irregular Z.")
    for k in ("LiftHeight", "BottomLiftHeight"):
        if not num(k) > 0:
            errors.append(f"{k} = {p.get(k)} (must be > 0).")
    exp, bexp = num("ExposureTime"), num("BottomExposureTime")
    if not (0.5 <= exp <= 20):
        warnings.append(f"Exposure {exp} s is unusual (typically 1–6 s).")
    if not (5 <= bexp <= 120):
        warnings.append(f"Bottom exposure {bexp} s is unusual (typically 20–60 s).")

    try:
        issues = _run([uvtools(), "--no-progress", "print-issues", str(Path(path).expanduser())], timeout=3600)
        counts: dict[str, int] = {}
        for line in issues.splitlines():
            m = re.match(r"^\s*([A-Za-z]+), \d", line)
            if m:
                counts[m.group(1)] = counts.get(m.group(1), 0) + 1
        summary = {k: f"{v} ({ISSUE_HELP.get(k, '')})" for k, v in sorted(counts.items())}
        if counts.get("TouchingBound") or counts.get("PrintHeight"):
            warnings.append("The model touches the build volume limits: see 'geometry_issues'.")
    except RuntimeError as e:
        summary = {"error": f"Could not run print-issues: {e}"}

    if reference:
        ref = properties(reference)
        for k in ("Version", "MachineName", "ResolutionX", "ResolutionY", "DisplayWidth", "DisplayHeight", "MachineZ"):
            if ref.get(k) != p.get(k):
                errors.append(f"{k}: {p.get(k)} ≠ reference {ref.get(k)}")

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "parameters": {k: p.get(k) for k in ("LayerHeight", "LayerCount", "PrintHeight", "ExposureTime", "BottomExposureTime", "BottomLayerCount", "LiftHeight", "LiftSpeed", "PrintTime", "MaterialMilliliters")},
        "geometry_issues": summary,
        "note": "UVtools reports many small islands even on factory files; they are informational.",
    }
