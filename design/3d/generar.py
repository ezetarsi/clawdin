"""Genera los STL, el 3MF y las previsualizaciones PNG de Clawdin.

    design/3d/.venv/Scripts/python.exe design/3d/generar.py          # todo
    design/3d/.venv/Scripts/python.exe design/3d/generar.py --sin-png

Salidas: design/3d/stl/*.stl, dos 3MF (stl/clawdin_pruebas.3mf con las piezas de
prueba y stl/clawdin_piezas.3mf con las finales, cada uno acomodado en una cama de
220 x 220) y design/3d/png/*.png, todo con el estilo de P.ESTILO. Además, el cuerpo
del dock de cada variante en stl/variantes/dock_cuerpo_<letra>.stl, su lámina en
png/variante_<letra>.png y las tres juntas, con el dock de hoy, en
png/variantes.png.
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
VARIANTES = STL / "variantes"


def variantes() -> list[str]:
    """Las variantes estéticas del dock (todos los estilos menos el de hoy)."""
    return [e for e in P.ESTILOS if e != "actual"]


def ruta_variante(estilo: str) -> Path:
    return VARIANTES / f"dock_cuerpo_{estilo}.stl"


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


TRESMF = {"clawdin_pruebas.3mf": piezas.PRUEBAS, "clawdin_piezas.3mf": piezas.FINALES}
SEPARACION = 8.0


def acomodar(partes: dict) -> dict[str, tuple[float, float]]:
    """Acomoda las piezas en filas dentro de la cama (de la más honda a la menos):
    nombre -> (x, y) de la esquina de abajo a la izquierda de su caja."""
    ancho, fondo, _ = P.CAMA
    cajas = {n: s.bounding_box() for n, s in partes.items()}
    orden = sorted(partes, key=lambda n: -(cajas[n][4] - cajas[n][1]))
    out, x, y, fila = {}, SEPARACION, SEPARACION, 0.0
    for nombre in orden:
        x0, y0, _, x1, y1, _ = cajas[nombre]
        w, h = x1 - x0, y1 - y0
        if x + w > ancho - SEPARACION and x > SEPARACION:
            x, y, fila = SEPARACION, y + fila + SEPARACION, 0.0
        if y + h > fondo - SEPARACION:
            raise ValueError(f"{nombre} no entra en la cama de {ancho:.0f} x {fondo:.0f}")
        out[nombre] = (x, y)
        x += w + SEPARACION
        fila = max(fila, h)
    return out


COLORES_3MF = {piezas.CORAL: "PLA coral", piezas.GRAFITO: "PLA grafito"}


def guardar_3mf(partes: dict, ruta: Path) -> None:
    """Un 3MF con las piezas acomodadas en una cama de 220 x 220, cada una con su
    color: coral, salvo la base de las variantes (grafito, P.BASE_GRAFITO)."""
    colores = {n: piezas.color_base() if n == "dock_base" else piezas.CORAL for n in partes}
    materiales = list(dict.fromkeys(colores.values()))
    bases = "".join(f'<base name="{COLORES_3MF[c]}" displaycolor="#%02X%02X%02XFF"/>' % c for c in materiales)
    lugar = acomodar(partes)
    objetos, items = [], []
    for i, (nombre, solido) in enumerate(partes.items(), start=2):
        v, f = a_malla(solido)
        x0, y0, z0, _, _, _ = solido.bounding_box()
        verts = "".join(f'<vertex x="{a:.4f}" y="{b:.4f}" z="{c:.4f}"/>' for a, b, c in v)
        tris = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in f)
        objetos.append(f'<object id="{i}" name="{nombre}" type="model" pid="1" '
                       f'pindex="{materiales.index(colores[nombre])}">'
                       f'<mesh><vertices>{verts}</vertices><triangles>{tris}</triangles></mesh></object>')
        x, y = lugar[nombre]
        items.append(f'<item objectid="{i}" transform="1 0 0 0 1 0 0 0 1 {x - x0:.3f} {y - y0:.3f} {-z0:.3f}"/>')
    modelo = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="es-AR" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
        '<metadata name="Title">Clawdin: piezas impresas</metadata>'
        f'<resources><basematerials id="1">{bases}</basematerials>'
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


def _armado(cara: str = "ojos") -> list:
    """El conjunto armado (con el estilo de ahora) y la cara en la pantalla:
    "ojos" (FloatingEyes, la de siempre: fondo negro y ojos naranjas) o "naranja"
    (OrangeBody: la pantalla coral y los ojos oscuros, como el sprite)."""
    m = piezas.marco()
    armado = [_obj(s, c) for s, c, _ in piezas.conjunto().values()]
    if cara == "naranja":
        fondo, ojos = piezas.cara_naranja()
        armado += [_obj(m.llevar(fondo), piezas.CORAL), _obj(m.llevar(ojos), piezas.OSCURO)]
    else:
        armado.append(_obj(m.llevar(piezas.ojos_pantalla()), piezas.CORAL))
    return armado


def renders() -> dict[str, "Image"]:
    import render as R

    armado = _armado()
    dock = [_obj(piezas.dock_cuerpo(), piezas.CORAL)]
    out = {}
    out["conjunto"] = R.mosaico([
        R.render(armado, -32, 18, titulo="Clawdin en su dock"),
        R.render(armado, 0, 30, titulo="como lo ves vos: de frente, desde 30° arriba"),
        R.render(armado, 90, 4, titulo="de costado: pantalla a 30° de la vertical"),
        R.render(armado, 145, 25, titulo="de atrás: entrada del USB-C"),
    ])
    out["dock"] = R.mosaico([
        R.render(dock, -32, 28, titulo="dock: cuna con la ranura de la chaveta, pinzas, imanes, pogos"),
        R.render(dock, -35, 12, titulo="pinza derecha (rebaje frente a la ranura TF)"),
        R.render(dock, 0, -89.9, titulo="de abajo, sin la base", rotulos=_rotulos_de_abajo()),
        R.render([_obj(piezas.dock_base(), piezas.CORAL)], -20, 55,
                 titulo="base (M2 x 6 desde abajo; patitas de goma en las esquinas)"),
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
    adentro = domo + [_obj(piezas.parlante(), (0x44, 0x44, 0x48)), _obj(piezas.bateria(), (0x9A, 0xA6, 0xB2)),
                      _obj(piezas.fichas(), (0x2E, 0x6F, 0xB0))]
    h = P.DOMO_ALTO
    out["puck"] = R.mosaico([
        R.render(domo, -25, -55, titulo="domo, espalda: pogos, marca de VBUS, rejilla, chaveta (los imanes, por dentro)"),
        R.render(adentro, 0, 89.9, titulo="por dentro, de frente: parlante a lo ancho, batería girada",
                 rotulos=[((-1.25, 0.75, h), "batería, girada 21°"), ((0, P.HEADER_B, h), "tira de 8"),
                          (P.CONECTOR_BAT + (h,), "BAT"), (P.CONECTOR_SPK + (h,), "SPK")]),
        R.render(despiece, -20, 12, titulo="despiece, de abajo arriba: imanes y pogos, domo, parlante, batería, -B"),
        R.render([_obj(piezas.domo(), (0xE8, 0x8F, 0x70)), _obj(piezas.carcasa_b(), (0x22, 0x22, 0x24)),
                  _obj(piezas.ojos_pantalla(), piezas.CORAL)], -25, 35, titulo="puck armado (28 mm de espesor)"),
    ])
    pruebas = []
    for nombre, az, el in (("prueba_imanes_pogo", -20, 50), ("prueba_anillo", -20, 55), ("prueba_postes", 0, 60),
                           ("prueba_pinzas", -25, 35), ("prueba_placa", -40, 30)):
        pruebas.append(R.render([_obj(piezas.IMPRIMIBLES[nombre][0](), piezas.CORAL)], az, el, titulo=nombre))
    out["pruebas"] = R.mosaico(pruebas)
    return out


def renders_variantes() -> dict[str, "Image"]:
    """Una lámina por variante (grande, como la ves vos; chicas, con la cara naranja,
    de 3/4 y de costado) y png/variantes.png: las tres y el dock de hoy, de frente,
    con la misma escala. Tres filas: con la cara de siempre, con la cara naranja
    (OrangeBody) y con la cara naranja sin las líneas de las aristas (más parecido
    a cómo se ve impresa: de un solo color, las aristas casi no se ven)."""
    import render as R

    estilos = variantes() + ["actual"]
    armados, naranjas = {}, {}
    for estilo in estilos:
        with piezas.con_estilo(estilo):
            armados[estilo] = _armado()
            naranjas[estilo] = _armado("naranja")
    encuadre = R.limites([o for a in armados.values() for o in a], 0, 30)
    out = {}
    for estilo in variantes():
        nombre = P.CLAWD_ESTILOS[estilo]["nombre"]
        armado = armados[estilo]
        grande = R.render(armado, 0, 30, ancho=1000, alto=900,
                          titulo=f"{estilo}: {nombre}. Como lo ves vos: de frente, desde 30° arriba")
        chicas = [R.render(naranjas[estilo], 0, 30, ancho=600, alto=300, titulo="con la cara naranja"),
                  R.render(armado, -32, 18, ancho=600, alto=300, titulo="de 3/4"),
                  R.render(armado, 90, 4, ancho=600, alto=300, titulo="de costado")]
        out[f"variante_{estilo}"] = R.lamina(grande, chicas)
    filas = (("cara de siempre", armados, True), ("cara naranja", naranjas, True),
             ("cara naranja, sin aristas", naranjas, False))
    paneles = []
    for texto, cuales, quiebres in filas:
        for estilo in estilos:
            letra, nombre = (estilo, P.CLAWD_ESTILOS[estilo]["nombre"]) if estilo != "actual" else ("hoy", "el de hoy")
            sangria = " " * (8 + 4 * len(letra))         # el título, a la derecha de la letra
            panel = R.render(cuales[estilo], 0, 30, ancho=560, alto=540, encuadre=encuadre, quiebres=quiebres,
                             titulo=f"{sangria}{nombre} · {texto}")
            paneles.append(R.letra(panel, letra, 44))
    out["variantes"] = R.mosaico(paneles, len(estilos))
    return out


def _rotulos_de_abajo() -> list:
    """Qué es cada bolsillo en la vista de abajo del dock (los números del armado)."""
    pos, _ = piezas.vl53_sensor()
    out = [((0, pos[1] + 2, 0), "1 VL53L0X"), ((0, 31, 0), "2 canal"), ((0, 61, 0), "3 USB-C"),
           ((-20, 51, 0), "4 lastre"), ((20, 51, 0), "4 lastre"), ((0, 43, 0), "5 pozo")]
    out += [((x, y + (5.0 if y < 35 else 4.0), 0), "6") for x, y in P.BASE_TORNILLOS]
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
    for archivo, nombres in TRESMF.items():
        guardar_3mf({n: partes[n] for n in nombres}, STL / archivo)
        print(f"stl/{archivo}  {(STL / archivo).stat().st_size / 1024:.0f} KB")
    VARIANTES.mkdir(exist_ok=True)
    for estilo in variantes():
        with piezas.con_estilo(estilo):
            solido = piezas.dock_cuerpo_para_imprimir()
        ruta = ruta_variante(estilo)
        guardar_stl(solido, ruta, f"dock_cuerpo {estilo}")
        print(f"{ruta.relative_to(AQUI).as_posix()}  {solido.num_tri():6d} triángulos  "
              f"{solido.volume() / 1000:6.1f} cm³  {ruta.stat().st_size / 1024:6.0f} KB")

    if not args.sin_png:
        PNG.mkdir(exist_ok=True)
        for nombre, imagen in {**renders(), **renders_variantes()}.items():
            ruta = PNG / f"{nombre}.png"
            imagen.save(ruta, optimize=True)
            print(f"{ruta.relative_to(AQUI)}  {ruta.stat().st_size / 1024:.0f} KB")

    print()
    for linea in resumen():
        print(linea)
    print()
    for linea in resumen_variantes():
        print(linea)
    print(f"Listo en {time.monotonic() - inicio:.0f} s.")
    return 0


def resumen() -> list[str]:
    """Las cuentas que cita el README."""
    a = analisis
    est, sin = a.estabilidad(True), a.estabilidad(False)
    con_e, sin_e = a.empuje(True), a.empuje(False)
    n35, n52 = P.IMAN_BR
    sep = a.separacion_imanes()
    arr = a.arrastre_n()
    gramos = {n: g for n, g, _ in a.masas(False)}
    return [
        f"Lastre: caben {piezas.lastre_gramos():.0f} g de balines de acero (llenado {P.LASTRE_LLENADO:.0%}); "
        f"se cuentan {a.lastre_g():.0f} g.",
        f"Piezas: cuerpo {gramos['dock_cuerpo']:.0f} g, base {gramos['dock_base']:.0f} g, "
        f"domo {gramos['puck_domo']:.0f} g; puck armado {a.masa_puck()[0]:.0f} g.",
        f"Conjunto: {est['gramos']:.0f} g, centro de masa en {np.round(est['centro'], 1)} mm; "
        f"margen al borde del apoyo {est['margen_mm']:.1f} mm, vuelco a {est['vuelco_grados']:.0f}°.",
        f"Sin lastre: {sin['gramos']:.0f} g, vuelco a {sin['vuelco_grados']:.0f}°.",
        f"Empujón en el borde de arriba de la pantalla: vuelca con {con_e['vuelco']:.2f} N y patina con "
        f"{con_e['deslizamiento']:.2f} N (sin lastre: {sin_e['vuelco']:.2f} y {sin_e['deslizamiento']:.2f}).",
        f"Imanes a {sep:.1f} mm: {a.fuerza_iman_par(sep, n35):.2f} N por par (N35) y "
        f"{a.fuerza_iman_par(sep, n52):.2f} N (N52); a 0,2 mm serían "
        f"{a.fuerza_iman_par(0.2, n35):.1f} y {a.fuerza_iman_par(0.2, n52):.1f} N.",
        f"Sujeción (N35, sin los imanes de los pogos): {a.sujecion_n(n35):.2f} N contra "
        f"{4 * P.POGO_RESORTE_N:.1f} N de los resortes.",
        f"Para sacarlo volcándolo: {a.fuerza_para_sacar_n(n35):.1f} N (N35) a {a.fuerza_para_sacar_n(n52):.1f} N "
        f"(N52), contando {P.POGO_IMAN_N:.1f} N por par de pogos.",
        f"Con una sola mano el dock patina con {arr['deslizamiento']:.2f} N y se vuelca para adelante con "
        f"{arr['vuelco']:.2f} N: hay que sostenerlo.",
    ]


def resumen_variantes() -> list[str]:
    """Lo que cambia de una variante a otra (para la tabla del README)."""
    out = []
    for estilo in P.ESTILOS:
        with piezas.con_estilo(estilo):
            m = piezas.marco()
            cuerpo = piezas.dock_cuerpo()
            x0, y0, z0, x1, y1, z1 = cuerpo.bounding_box()
            gramos = {n: g for n, g, _ in analisis.masas(False)}["dock_cuerpo"]
            est, emp = analisis.estabilidad(True), analisis.empuje(True)
            alto = analisis.lo_mas_alto()
            perp = analisis.empuje_en(alto, -m.w)
            costado = analisis.empuje_en(alto, [1.0, 0.0, 0.0])
            mom = analisis.momentos_placa()
            out.append(f"Estilo {estilo}: cuerpo de {x1 - x0:.0f} x {y1 - y0:.0f} x {z1 - z0:.0f} mm, "
                       f"{gramos:.0f} g; conjunto {est['gramos']:.0f} g, margen {est['margen_mm']:.1f} mm, "
                       f"vuelca a {est['vuelco_grados']:.0f}°, empujón en la pantalla: vuelca con "
                       f"{emp['vuelco']:.2f} N y patina con {emp['deslizamiento']:.2f} N; en lo más alto "
                       f"(z = {alto[2]:.0f}): {perp['vuelco']:.2f} N de frente y {costado['vuelco']:.2f} N "
                       f"de costado. Placa hasta b = {mom['pivote']:.1f}: retienen {mom['retienen']:.1f} "
                       f"contra {mom['despegan']:.1f} N·mm, toque {mom['toque']:.2f} N.")
    return out


if __name__ == "__main__":
    raise SystemExit(main())
