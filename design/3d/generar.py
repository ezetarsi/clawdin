"""Genera los STL, el 3MF y las previsualizaciones PNG de Clawdin.

    design/3d/.venv/Scripts/python.exe design/3d/generar.py          # todo
    design/3d/.venv/Scripts/python.exe design/3d/generar.py --sin-png

Salidas: design/3d/stl/*.stl, design/3d/stl/clawdin_piezas.3mf, design/3d/png/*.png.
Después de cambiar un parámetro, volvé a correrlo: un test compara los STL del
repo con lo que sale del código.
"""

from __future__ import annotations

import argparse
import struct
import sys
import time
import zipfile
from pathlib import Path

import numpy as np

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))

import analisis  # noqa: E402
import parametros as P  # noqa: E402
import piezas  # noqa: E402
from geometria import a_malla  # noqa: E402

STL = AQUI / "stl"
PNG = AQUI / "png"


def guardar_stl(solido, ruta: Path, nombre: str) -> None:
    """STL binario, sin fecha ni nada que cambie entre corridas."""
    v, f = a_malla(solido)
    tri = v[f].astype(np.float32)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    largo = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, largo, out=np.zeros_like(n), where=largo > 0).astype(np.float32)
    registro = np.zeros(len(f), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    registro["n"], registro["v"] = n, tri
    cabecera = f"Clawdin {nombre} - design/3d/generar.py".encode("ascii")[:80].ljust(80, b" ")
    ruta.write_bytes(cabecera + struct.pack("<I", len(f)) + registro.tobytes())


def leer_stl(ruta: Path) -> np.ndarray:
    """Triángulos (N, 3, 3) de un STL binario."""
    datos = ruta.read_bytes()
    (cuantos,) = struct.unpack_from("<I", datos, 80)
    registro = np.frombuffer(datos, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")],
                             count=cuantos, offset=84)
    return registro["v"].astype(float)


def guardar_3mf(partes: dict, ruta: Path) -> None:
    """Un 3MF con todas las piezas imprimibles, en coral, separadas en la cama."""
    color = "#%02X%02X%02XFF" % piezas.CORAL
    objetos, items = [], []
    x = 0.0
    for i, (nombre, solido) in enumerate(partes.items(), start=2):
        v, f = a_malla(solido)
        x0, y0, z0, x1, y1, _ = solido.bounding_box()
        verts = "".join(f'<vertex x="{a:.4f}" y="{b:.4f}" z="{c:.4f}"/>' for a, b, c in v)
        tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f)
        objetos.append(f'<object id="{i}" name="{nombre}" type="model" pid="1" pindex="0">'
                       f'<mesh><vertices>{verts}</vertices><triangles>{tris}</triangles></mesh></object>')
        # En fila, sin superponerse (el slicer las reacomoda).
        items.append(f'<item objectid="{i}" transform="1 0 0 0 1 0 0 0 1 {x - x0:.3f} {-y0:.3f} {-z0:.3f}"/>')
        x += (x1 - x0) + 5.0
    modelo = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="es-AR" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        '<metadata name="Title">Clawdin: piezas impresas</metadata>'
        f'<resources><basematerials id="1"><base name="PLA coral" displaycolor="{color}"/></basematerials>'
        f'{"".join(objetos)}</resources><build>{"".join(items)}</build></model>'
    )
    tipos = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
             '</Types>')
    rels = ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
            'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
    with zipfile.ZipFile(ruta, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, texto in (("[Content_Types].xml", tipos), ("_rels/.rels", rels), ("3D/3dmodel.model", modelo)):
            info = zipfile.ZipInfo(nombre, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, texto)


# ---------------------------------------------------------------------------
# Previsualizaciones
# ---------------------------------------------------------------------------

def _obj(solido, color):
    v, f = a_malla(solido)
    return v, f, color


def renders() -> dict[str, "Image"]:
    import render as R

    m = piezas.marco()
    conj = piezas.conjunto()
    armado = [_obj(s, c) for s, c, _ in conj.values()]
    armado.append(_obj(m.llevar(piezas.ojos_pantalla()), piezas.CORAL))
    dock = [_obj(piezas.dock_cuerpo(), piezas.CORAL)]
    out = {}
    out["conjunto"] = R.mosaico([
        R.render(armado, -32, 18, titulo="Clawdin en su dock"),
        R.render(armado, 0, 8, titulo="de frente"),
        R.render(armado, 90, 4, titulo="de costado: pantalla a 30° de la vertical"),
        R.render(armado, 145, 25, titulo="de atrás: entrada del USB-C"),
    ])
    out["dock"] = R.mosaico([
        R.render(dock, -32, 28, titulo="dock: cuna, pinzas, imanes, pogos y salida del parlante"),
        R.render(dock, 35, 12, titulo="pinza derecha (rebaje frente a la ranura TF)"),
        R.render(dock, 0, -89.9, titulo="de abajo, sin la base: VL53L0X, canal, lastre, USB-C, insertos"),
        R.render([_obj(piezas.dock_base(), piezas.CORAL)], -20, 55, titulo="base (M2 x 6 desde abajo a los insertos)"),
    ])
    # El puck despiezado, en su marco (c para arriba).
    capas = [
        (piezas.domo(), (0xE8, 0x8F, 0x70), 0.0),
        (piezas.pogos_hembra(), (0xC9, 0xA2, 0x27), -14.0),
        (piezas.imanes_puck(), (0xB8, 0xB8, 0xC0), -14.0),
        (piezas.parlante(), (0x44, 0x44, 0x48), 18.0),
        (piezas.bateria(), (0x9A, 0xA6, 0xB2), 32.0),
        (piezas.carcasa_b(), (0x22, 0x22, 0x24), 46.0),
    ]
    despiece = [_obj(s.translate([0, 0, dz]), c) for s, c, dz in capas]
    domo = [_obj(piezas.domo(), (0xE8, 0x8F, 0x70))]
    out["puck"] = R.mosaico([
        R.render(domo, -25, -55, titulo="domo, cara trasera: imanes, pogos, rejilla"),
        R.render(domo, 20, 55, titulo="domo por dentro: columnas M2 y conductos de micrófono"),
        R.render(despiece, -20, 12, titulo="despiece: domo, parlante, batería, carcasa -B"),
        R.render([_obj(piezas.domo(), (0xE8, 0x8F, 0x70)), _obj(piezas.carcasa_b(), (0x22, 0x22, 0x24)),
                  _obj(piezas.ojos_pantalla(), piezas.CORAL)], 70, 10, titulo="puck armado (28 mm)"),
    ])
    pruebas = []
    for nombre, az, el in (("prueba_anillo", -20, 55), ("prueba_postes", 0, 60),
                           ("prueba_cuna", -15, 50), ("prueba_imanes_pogo", -20, 50)):
        pruebas.append(R.render([_obj(piezas.IMPRIMIBLES[nombre][0](), piezas.CORAL)], az, el, titulo=nombre))
    out["pruebas"] = R.mosaico(pruebas)
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sin-png", action="store_true", help="no generar las previsualizaciones")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    inicio = time.monotonic()
    STL.mkdir(exist_ok=True)
    partes = {nombre: f() for nombre, (f, _) in piezas.IMPRIMIBLES.items()}
    for nombre, solido in partes.items():
        ruta = STL / f"{nombre}.stl"
        guardar_stl(solido, ruta, nombre)
        print(f"{ruta.relative_to(AQUI)}  {solido.num_tri():6d} triángulos  {solido.volume() / 1000:6.1f} cm³  "
              f"{ruta.stat().st_size / 1024:6.0f} KB")
    guardar_3mf(partes, STL / "clawdin_piezas.3mf")
    print(f"stl/clawdin_piezas.3mf  {(STL / 'clawdin_piezas.3mf').stat().st_size / 1024:.0f} KB")

    if not args.sin_png:
        PNG.mkdir(exist_ok=True)
        for nombre, imagen in renders().items():
            ruta = PNG / f"{nombre}.png"
            imagen.save(ruta, optimize=True)
            print(f"{ruta.relative_to(AQUI)}  {ruta.stat().st_size / 1024:.0f} KB")

    est = analisis.estabilidad(True)
    sin = analisis.estabilidad(False)
    print()
    print(f"Lastre: caben {piezas.lastre_gramos():.0f} g de acero (llenado {P.LASTRE_LLENADO:.0%}); "
          f"se cuentan {P.LASTRE_MIN_G:.0f} g.")
    print(f"Conjunto: {est['gramos']:.0f} g, centro de masa en {np.round(est['centro'], 1)} mm; "
          f"margen al borde del apoyo {est['margen_mm']:.1f} mm, vuelco a {est['vuelco_grados']:.0f}°.")
    print(f"Sin lastre: {sin['gramos']:.0f} g, vuelco a {sin['vuelco_grados']:.0f}°.")
    print(f"Empujón en el borde de arriba de la pantalla que aguanta sin volcar: "
          f"{analisis.empuje_maximo_n(True):.2f} N con lastre, {analisis.empuje_maximo_n(False):.2f} N sin.")
    print(f"Listo en {time.monotonic() - inicio:.0f} s.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
