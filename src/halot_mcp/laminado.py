"""STL -> .sl1 (PrusaSlicer CLI) -> .cxdlpv4 (UVtoolsCmd) para la Creality Halot-R6, y revisión de seguridad."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

# --- Máquina (verificado contra un .cxdlpv4 de fábrica de la R6: v4, modelo R004) ---
R6 = {
    "modelo": "R004",
    "res_x": 1620,
    "res_y": 2560,
    "ancho_mm": 82.62,
    "alto_mm": 130.56,
    "z_max_mm": 160.0,
}

# Parámetros de impresión por defecto = los del archivo de fábrica de la R6.
DEFECTO = {
    "altura_capa": 0.05,
    "exposicion": 3.0,
    "exposicion_base": 40.0,
    "capas_base": 2,
    "elevacion_mm": 5.0,
    "velocidad_elevacion": 120.0,
    "velocidad_retraccion": 120.0,
    "espera_luz_apagada": 4.0,
}

PERFIL_R6 = """\
printer_technology = SLA
sla_archive_format = SL1
bed_shape = 0x0,{ancho}x0,{ancho}x{alto},0x{alto}
display_width = {ancho}
display_height = {alto}
display_pixels_x = {px}
display_pixels_y = {py}
display_orientation = {orientacion}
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
layer_height = {capa}
initial_layer_height = {capa}
exposure_time = {exp}
initial_exposure_time = {exp_base}
faded_layers = {capas_base}
printer_model = {modelo}
supports_enable = {soportes}
support_tree_type = default
support_object_elevation = {elevacion}
pad_enable = {pad}
pad_around_object = {pad_alrededor}
hollowing_enable = {hueco}
hollowing_min_thickness = {pared_hueco}
printer_notes = PRINTER_VENDOR_CREALITY\\nPRINTER_MODEL_HALOT-R6\\nFILEFORMAT_CXDLPV4\\n\\nSTART_CUSTOM_VALUES\\n{custom}\\nEND_CUSTOM_VALUES
"""


def _bin(nombre: str, *alternativas: str) -> str:
    for n in (nombre, *alternativas):
        if os.path.sep in n and Path(n).expanduser().exists():
            return str(Path(n).expanduser())
        p = shutil.which(n)
        if p:
            return p
    raise FileNotFoundError(f"No encuentro {nombre}. Revisa la instalación (ver README).")


def prusaslicer() -> str:
    return _bin(os.environ.get("HALOT_PRUSASLICER", "prusa-slicer"), "PrusaSlicer", "prusa-slicer-console")


def uvtools() -> str:
    return _bin(os.environ.get("HALOT_UVTOOLSCMD", "UVtoolsCmd"), "~/.local/opt/uvtools/UVtoolsCmd", "uvtoolscmd")


def _run(cmd: list[str], timeout: int = 1800) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    salida = (r.stdout or "") + (r.stderr or "")
    if r.returncode != 0:
        raise RuntimeError(f"Falló: {' '.join(cmd[:2])} …\n{salida[-2000:]}")
    return salida


def laminar_sl1(
    stls: list[str],
    salida_sl1: str,
    altura_capa: float = DEFECTO["altura_capa"],
    exposicion: float = DEFECTO["exposicion"],
    exposicion_base: float = DEFECTO["exposicion_base"],
    soportes: bool = True,
    elevacion: float = 5.0,
    pad: bool = True,
    hueco: bool = False,
    pared_hueco: float = 2.0,
    rotar_x: float = 0.0,
    rotar_y: float = 0.0,
    ordenar: bool = True,
    espejo_x: int = 1,
    espejo_y: int = 0,
    orientacion: str = "landscape",
    capas_base: int = DEFECTO["capas_base"],
) -> str:
    custom = {
        "MachineName": R6["modelo"],
        "BottomLayerCount": capas_base,
        "TransitionLayerCount": 0,
        "BottomLiftHeight": DEFECTO["elevacion_mm"],
        "LiftHeight": DEFECTO["elevacion_mm"],
        "BottomLiftSpeed": DEFECTO["velocidad_elevacion"],
        "LiftSpeed": DEFECTO["velocidad_elevacion"],
        "RetractSpeed": DEFECTO["velocidad_retraccion"],
        "BottomLightOffDelay": DEFECTO["espera_luz_apagada"],
        "LightOffDelay": DEFECTO["espera_luz_apagada"],
        "BottomLightPWM": 255,
        "LightPWM": 255,
    }
    perfil = PERFIL_R6.format(
        ancho=R6["ancho_mm"], alto=R6["alto_mm"], px=R6["res_x"], py=R6["res_y"], zmax=R6["z_max_mm"],
        mirror_x=espejo_x, mirror_y=espejo_y, orientacion=orientacion, capas_base=capas_base, modelo=R6["modelo"],
        custom="\\n".join(f"{k}_{v:g}" if isinstance(v, (int, float)) else f"{k}_{v}" for k, v in custom.items()), capa=altura_capa, exp=exposicion, exp_base=exposicion_base,
        soportes=int(soportes), elevacion=elevacion if soportes else 0, pad=int(pad),
        pad_alrededor=int(pad and not soportes), hueco=int(hueco), pared_hueco=pared_hueco,
    )
    with tempfile.NamedTemporaryFile("w", suffix=".ini", delete=False) as f:
        f.write(perfil)
        ini = f.name
    try:
        cmd = [prusaslicer(), "--export-sla", "--load", ini, "--output", str(Path(salida_sl1).expanduser())]
        if rotar_x:
            cmd += ["--rotate-x", str(rotar_x)]
        if rotar_y:
            cmd += ["--rotate-y", str(rotar_y)]
        if not ordenar:
            cmd += ["--dont-arrange"]
        cmd += [str(Path(s).expanduser()) for s in stls]
        _run(cmd)
    finally:
        os.unlink(ini)
    return str(Path(salida_sl1).expanduser())


def propiedades(archivo: str) -> dict[str, str]:
    out = _run([uvtools(), "--no-progress", "print-properties", str(Path(archivo).expanduser())])
    props = {}
    for linea in out.splitlines():
        m = re.match(r"^([A-Za-z0-9_]+): (.*)$", linea.strip())
        if m and "," not in m.group(1):
            props.setdefault(m.group(1), m.group(2))
    return props


def _parchar_sl1(sl1: str, capas_base: int) -> str:
    """PrusaSlicer CLI ignora faded_layers y no escribe el id de impresora; UVtools toma de ahí
    BottomLayerCount (numFade) y MachineName (printer_settings_id). Se corrigen en el zip."""
    tmp = sl1 + ".fix.sl1"
    with zipfile.ZipFile(sl1) as zi, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zo:
        for it in zi.infolist():
            data = zi.read(it.filename)
            if it.filename == "config.ini":
                t = re.sub(r"(?m)^numFade = .*$", f"numFade = {capas_base}", data.decode())
                t = re.sub(r"(?m)^printerModel = .*$", f"printerModel = {R6['modelo']}", t)
                data = t.encode()
            elif it.filename == "prusaslicer.ini":
                t = data.decode()
                t = re.sub(r"(?m)^printer_settings_id = .*$", f"printer_settings_id = {R6['modelo']}", t)
                if "printer_settings_id" not in t:
                    t += f"\nprinter_settings_id = {R6['modelo']}\n"
                data = t.encode()
            zo.writestr(it, data)
    return tmp


def convertir_cxdlpv4(sl1: str, salida: str, capas_base: int = DEFECTO["capas_base"]) -> str:
    """Convierte .sl1 -> .cxdlpv4. Lift/velocidades/esperas viajan en printer_notes (START_CUSTOM_VALUES);
    capas base y modelo se parchan en el .sl1 (UVtoolsCmd set-properties no puede reescribir estos formatos)."""
    salida = str(Path(salida).expanduser())
    fijo = _parchar_sl1(str(Path(sl1).expanduser()), capas_base)
    try:
        _run([uvtools(), "--no-progress", "convert", fijo, "cxdlpv4", salida])
    finally:
        os.unlink(fijo)
    return salida


def revisar(archivo: str, referencia: str | None = None) -> dict:
    """Chequeos de seguridad. 'ok' False = NO imprimir."""
    p = propiedades(archivo)
    errores: list[str] = []
    avisos: list[str] = []

    def num(k: str) -> float:
        try:
            return float(p.get(k, "nan").replace(",", "."))
        except ValueError:
            return float("nan")

    if not archivo.lower().endswith(".cxdlpv4"):
        errores.append("La R6 lee .cxdlpv4; este archivo no lo es.")
    if p.get("Version") != "4":
        errores.append(f"Versión de formato {p.get('Version')} (la R6 usa 4).")
    if p.get("MachineName") != R6["modelo"]:
        errores.append(f"Modelo '{p.get('MachineName')}' (la R6 es {R6['modelo']}).")
    if (num("ResolutionX"), num("ResolutionY")) != (R6["res_x"], R6["res_y"]):
        errores.append(f"Resolución {p.get('ResolutionX')}x{p.get('ResolutionY')} (la R6 es 1620x2560).")
    capa, n, alto = num("LayerHeight"), num("LayerCount"), num("PrintHeight")
    if not capa > 0:
        errores.append("Altura de capa ≤ 0: riesgo de choque de plataforma (UVtools issue #1095).")
    if not n > 0:
        errores.append("Sin capas.")
    if not (0 < alto <= R6["z_max_mm"]):
        errores.append(f"Altura de impresión {alto} mm fuera de 0–{R6['z_max_mm']} mm.")
    if capa > 0 and n > 0 and abs(alto - capa * n) > capa * 2:
        errores.append(f"Altura total {alto} mm no calza con {int(n)} capas × {capa} mm: capas con Z irregular.")
    for k in ("LiftHeight", "BottomLiftHeight"):
        if not num(k) > 0:
            errores.append(f"{k} = {p.get(k)} (debe ser > 0).")
    exp, expb = num("ExposureTime"), num("BottomExposureTime")
    if not (0.5 <= exp <= 20):
        avisos.append(f"Exposición {exp} s fuera de lo habitual (1–6 s).")
    if not (5 <= expb <= 120):
        avisos.append(f"Exposición base {expb} s fuera de lo habitual (20–60 s).")

    # Problemas de geometría (islas, ventosas, etc.)
    try:
        issues = _run([uvtools(), "--no-progress", "print-issues", str(Path(archivo).expanduser())], timeout=3600)
        conteo: dict[str, int] = {}
        for l in issues.splitlines():
            m = re.match(r"^\s*([A-Za-z]+), \d", l)
            if m:
                conteo[m.group(1)] = conteo.get(m.group(1), 0) + 1
        explicacion = {
            "Island": "zonas sin soporte que se pueden despegar",
            "Overhang": "voladizos",
            "ResinTrap": "resina atrapada (pieza hueca sin drenaje)",
            "SuctionCup": "efecto ventosa (cavidad cerrada contra el FEP)",
            "TouchingBound": "toca el borde de la pantalla",
            "PrintHeight": "supera la altura máxima",
            "EmptyLayer": "capa vacía",
        }
        resumen = {k: f"{v} ({explicacion.get(k, '')})" for k, v in sorted(conteo.items())}
        if conteo.get("Island") or conteo.get("TouchingBound") or conteo.get("PrintHeight"):
            avisos.append("Revisa 'problemas_geometria': hay islas o límites de cama.")
    except RuntimeError as e:
        resumen = {"error": f"No pude correr print-issues: {e}"}

    if referencia:
        ref = propiedades(referencia)
        for k in ("Version", "MachineName", "ResolutionX", "ResolutionY", "DisplayWidth", "DisplayHeight", "MachineZ"):
            if ref.get(k) != p.get(k):
                errores.append(f"{k}: {p.get(k)} ≠ referencia {ref.get(k)}")

    return {
        "ok": not errores,
        "errores": errores,
        "avisos": avisos,
        "parametros": {k: p.get(k) for k in ("LayerHeight", "LayerCount", "PrintHeight", "ExposureTime", "BottomExposureTime", "BottomLayerCount", "LiftHeight", "LiftSpeed", "PrintTime", "MaterialMilliliters")},
        "problemas_geometria": resumen,
    }
