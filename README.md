# halot-r6-mcp

> **English summary:** MCP server that lets Claude (or any MCP client) cut STL models into interlocking parts and slice them for the **Creality Halot-R6** resin printer **on Linux**, where Creality's HALOT BOX slicer doesn't exist. It uses PrusaSlicer (supports + slicing) and UVtools (conversion to `.cxdlpv4`). The output was compared layer by layer against a file made by HALOT BOX. Experimental: read the safety notes before printing.

---

## ¿Qué es esto?

La **Creality Halot-R6** es una impresora 3D de resina. Para imprimir, necesita que el modelo 3D (`.stl`) se transforme en un archivo de capas en su formato propio, **`.cxdlpv4`**. El programa oficial que hace eso, **HALOT BOX**, solo existe para Windows y Mac.

Este proyecto hace ese trabajo **en Linux, con herramientas libres**, y lo expone como un **servidor MCP**. Así puedes pedirle a Claude cosas como:

> "Corta este STL en dos con pasadores y lamínalo para la Halot."

y recibir un `.cxdlpv4` listo para copiar al pendrive.

### Qué hace

| Herramienta | Qué hace |
|---|---|
| `info_stl` | Mide el modelo y dice si cabe en la cama de la R6 (82,6 × 130,6 × 160 mm). |
| `cortar` | Corta un STL en dos con un plano y le agrega **encajes**: tarugos (macho/hembra) o pasadores sueltos, con holgura pensada para resina. Pone un encaje por cada isla del corte (por ejemplo, uno en cada pierna de una figura). |
| `laminar` | STL → `.cxdlpv4`: soportes automáticos, capas y parámetros de máquina de la R6. |
| `revisar` | Chequea el archivo **antes de imprimir** y bloquea los peligrosos (ver *Seguridad*). |
| `propiedades` | Muestra los parámetros de cualquier archivo laminado. |

### Cómo funciona

```
STL ──cortar──▶ piezas con encajes ──PrusaSlicer──▶ .sl1 ──UVtools──▶ .cxdlpv4 ──revisar──▶ pendrive
```

- **[manifold3d](https://github.com/elalish/manifold)**: cortes y encajes (geometría sólida, rápida y liviana).
- **[PrusaSlicer](https://github.com/prusa3d/PrusaSlicer)**, por línea de comandos y sin abrir ventanas: soportes automáticos y laminado a `.sl1`.
- **[UVtools](https://github.com/sn4k3/UVtools)**, por línea de comandos: convierte `.sl1` a `.cxdlpv4` (formato v4, modelo `R004`) y detecta problemas.

---

## Instalación (Linux)

### 1. Programas externos

**PrusaSlicer** (Arch Linux):
```bash
sudo pacman -S prusa-slicer
```
En otras distros, instálalo desde su gestor de paquetes o Flatpak.

**UVtools** (versión portable, sin instalar nada en el sistema):
```bash
mkdir -p ~/.local/opt/uvtools && cd ~/.local/opt/uvtools
curl -LO https://github.com/sn4k3/UVtools/releases/download/v7.2.0/UVtools_linux-x64_v7.2.0.zip
unzip UVtools_linux-x64_v7.2.0.zip && chmod +x UVtoolsCmd
```

### 2. Este proyecto

Necesitas [uv](https://docs.astral.sh/uv/):
```bash
git clone https://github.com/raulduha/halot-r6-mcp.git
cd halot-r6-mcp
uv sync
```

### 3. Conectarlo a Claude Code

```bash
claude mcp add halot-r6 --scope user \
  -e HALOT_UVTOOLSCMD=$HOME/.local/opt/uvtools/UVtoolsCmd \
  -e HALOT_REFERENCIA=/ruta/a/un/archivo/de/fabrica.cxdlpv4 \
  -- $PWD/.venv/bin/halot-mcp
```

Para Claude Desktop u otro cliente MCP, el comando del servidor es `.venv/bin/halot-mcp` (stdio).

### Variables de entorno

| Variable | Para qué | ¿Obligatoria? |
|---|---|---|
| `HALOT_UVTOOLSCMD` | Ruta a `UVtoolsCmd` si no está en el `PATH` | Si no está en el `PATH` ni en `~/.local/opt/uvtools` |
| `HALOT_PRUSASLICER` | Ruta a `prusa-slicer` si no está en el `PATH` | No |
| `HALOT_REFERENCIA` | Un `.cxdlpv4` **de tu propia R6** (por ejemplo, el de muestra que viene en su pendrive). `revisar` compara contra él el formato, el modelo y la resolución. | No, pero se recomienda |

> Los archivos de muestra de Creality **no** vienen en este repo (son de Creality). Usa el de tu propio pendrive.

---

## Uso

Con el MCP conectado, pídeselo a Claude en lenguaje normal:

- "¿Cabe `figura.stl` en la Halot?"
- "Córtalo a la mitad en Z con tarugos de 4 mm."
- "Córtalo por las piernas con pasadores y lamina las dos piezas."
- "Lamina `pieza.stl` con exposición de 2,5 s."

### Parámetros por defecto

Son los del archivo de muestra de fábrica de la R6. **Ajusta la exposición a tu resina**: cada resina es distinta.

| Parámetro | Valor |
|---|---|
| Altura de capa | 0,05 mm |
| Exposición / exposición base | 3 s / 40 s |
| Capas base | 2 |
| Elevación | 5 mm a 120 mm/min |
| Espera con la luz apagada | 4 s |
| Holgura de los encajes | 0,1 mm por lado (sube a 0,15 si quedan apretados) |

---

## Seguridad: léelo antes de imprimir

- **Es experimental.** El formato `.cxdlpv4` no tiene documentación oficial. Los archivos se compararon capa por capa contra uno de HALOT BOX: la orientación, el espejo y la escala coinciden, y las diferencias son de 1–2 px en los bordes. Aun así, **la primera impresión hazla mirando, con la mano en el botón de parada**.
- **`revisar` bloquea los archivos peligrosos**: altura de capa ≤ 0 (en una R6 eso hizo chocar la plataforma: [UVtools #1095](https://github.com/sn4k3/UVtools/issues/1095)), alturas de capa irregulares, modelo distinto de `R004`, resolución distinta de 1620×2560 o elevación en 0. Si dice `"ok": false`, **no imprimas**.
- **Piezas huecas**: `hueco=true` vacía la pieza pero **no agrega agujeros de drenaje**. Sin drenaje queda resina atrapada y hay efecto ventosa. Úsalo solo si agregas los agujeros.
- Sin garantía de ningún tipo (ver [LICENSE](LICENSE)).

### Pieza de prueba

`pruebas/generar_prueba.py` crea un bloque de 20 × 20 mm cortado en dos, con un tarugo y una **"F" en relieve** arriba. Sirve para comprobar de una vez:

1. **Espejo**: con el bloque armado y apoyado, la F tiene que leerse derecha.
2. **Encaje**: el tarugo debe entrar firme pero sin forzar.
3. **Exposición**: detalles sin quemar ni faltantes.

```bash
uv run python pruebas/generar_prueba.py   # genera pruebas/prueba_F.cxdlpv4
```

---

## Detalles técnicos (para quien quiera adaptarlo)

- **Perfil de la R6 para PrusaSlicer**: `display_orientation = landscape` y `display_mirror_x = 1`, con 1620×2560 px sobre 82,62×130,56 mm. Con `portrait` las capas salen rotadas; lo detectó la comparación contra HALOT BOX.
- **UVtools 7.2, por línea de comandos**: `set-properties` no puede guardar `.cxdlpv4` ni `.sl1` ("partial decoded"). Por eso:
  - La elevación, las velocidades y las esperas viajan en `printer_notes`, entre `START_CUSTOM_VALUES` y `END_CUSTOM_VALUES`, que UVtools lee al convertir.
  - Las capas base (`numFade`) y el modelo (`printer_settings_id` = `R004`) se corrigen dentro del zip `.sl1` antes de convertir, porque PrusaSlicer ignora `faded_layers` por línea de comandos.
- Probado con: PrusaSlicer 2.9.6, UVtools 7.2.0, archivo de fábrica de la R6 con cabecera v4 / `R004`.

### Estructura

```
src/halot_mcp/
├── server.py     # herramientas MCP
├── corte.py      # cortes y encajes (manifold3d)
├── laminado.py   # PrusaSlicer → UVtools → .cxdlpv4, y revisión de seguridad
└── stl.py        # lectura y escritura de STL
pruebas/
└── generar_prueba.py
```

## Licencia

MIT. PrusaSlicer y UVtools (AGPL) se usan como programas externos y no vienen incluidos.

No tiene relación con Creality, Prusa Research ni UVtools. "Halot" es marca de Creality.
