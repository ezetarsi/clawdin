"""Las piezas impresas: mallas cerradas, cama, base plana, holguras, paredes,
imanes, cómo sale el puck, sensor, USB-C, estabilidad, voladizos, que nada se
pise en el conjunto armado y que los STL y 3MF del repo sean los que salen del
código.

Lo que depende del dock corre con cada estilo (el de hoy y las variantes A, B y
C, ver el fixture ``estilo`` de conftest.py): ninguna puede romper lo mecánico.

Necesita manifold3d y numpy (design/3d/requirements.txt). Sin ellos, se saltea.
"""

from __future__ import annotations

import itertools
import math
import re
import zipfile

import pytest

FALTA = ("faltan los paquetes del CAD (manifold3d, numpy): creá el venv con "
         "'python -m venv design/3d/.venv' y "
         "'design/3d/.venv/Scripts/python -m pip install -r design/3d/requirements.txt'")
np = pytest.importorskip("numpy", reason=FALTA)
pytest.importorskip("manifold3d", reason=FALTA)

import analisis as A  # noqa: E402
import generar  # noqa: E402
import parametros as P  # noqa: E402
import piezas  # noqa: E402
from geometria import a_malla, caja, cilindro, cono, union  # noqa: E402

IMPRIMIBLES = list(piezas.IMPRIMIBLES)
GRANDE = piezas.GRANDE
MAX_BYTES = 2 * 1024 * 1024
# Las piezas que salen del cuerpo del dock cambian con el estilo; las demás, no.
DEL_DOCK = ("dock_cuerpo", "prueba_pinzas", "prueba_placa")
CASOS = [(e, n) for n in IMPRIMIBLES for e in (P.ESTILOS if n in DEL_DOCK else (P.ESTILO,))]
POR_ESTILO = {"argnames": "estilo,nombre", "argvalues": CASOS, "indirect": ["estilo"]}


def pieza(nombre):
    return piezas.IMPRIMIBLES[nombre][0]()


# ---------------------------------------------------------------------------
# Mallas
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(**POR_ESTILO)
def test_malla_cerrada_manifold_y_de_una_pieza(estilo, nombre):
    solido = pieza(nombre)
    assert solido.status().name == "NoError"
    assert solido.volume() > 100.0
    assert len(solido.decompose()) == 1, "quedaron pedazos sueltos"
    _, caras = a_malla(solido)
    # Cada arista dirigida aparece una sola vez y su opuesta también: cerrada,
    # orientada y sin aristas compartidas por más de dos caras.
    aristas = np.concatenate([caras[:, [0, 1]], caras[:, [1, 2]], caras[:, [2, 0]]])
    unicas, cuantas = np.unique(aristas, axis=0, return_counts=True)
    assert cuantas.max() == 1
    opuestas = {tuple(e) for e in unicas}
    assert all((b, a) in opuestas for a, b in unicas)


def _soldada(solido):
    """Caras con los vértices soldados por posición en float32, como lee el STL un slicer."""
    v, f = a_malla(solido)
    _, ids = np.unique(v.astype(np.float32), axis=0, return_inverse=True)
    return ids.reshape(-1)[f]


def _aristas_raras(f) -> int:
    aristas = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    _, cuantas = np.unique(aristas, axis=0, return_counts=True)
    return int((cuantas != 2).sum())


@pytest.mark.parametrize("estilo,nombre", [(e, n) for e, n in CASOS if n in DEL_DOCK], indirect=["estilo"])
def test_malla_soldada_sin_laminas(estilo, nombre):
    """Las piezas del dock, como las lee un slicer (el STL en float32, con los
    vértices soldados por posición): sin triángulos degenerados y sin más aristas
    raras (de más o menos de dos triángulos) que el dock de hoy, que tiene dos
    junto al imán de la izquierda. Una lámina de espesor cero (como la que dejaba
    un hueco al ras del costado del cuerpo) rompe las dos cosas, aunque manifold3d
    la vea cerrada con vértices duplicados."""
    f = _soldada(pieza(nombre))
    degenerados = (f[:, 0] == f[:, 1]) | (f[:, 1] == f[:, 2]) | (f[:, 0] == f[:, 2])
    assert not degenerados.any(), f"{degenerados.sum()} triángulos degenerados"
    with piezas.con_estilo("actual"):
        hoy = _aristas_raras(_soldada(pieza(nombre)))
    assert _aristas_raras(f) <= hoy


@pytest.mark.parametrize(**POR_ESTILO)
def test_entra_en_la_cama_y_apoya_en_z_0(estilo, nombre):
    x0, y0, z0, x1, y1, z1 = pieza(nombre).bounding_box()
    assert all(d <= c for d, c in zip((x1 - x0, y1 - y0, z1 - z0), P.CAMA))
    assert abs(z0) < 1e-6, f"{nombre}: lo más bajo está en z = {z0}"


@pytest.mark.parametrize(**POR_ESTILO)
def test_primera_capa_grande(estilo, nombre):
    """Base plana: lo que toca la cama es una buena parte de la sombra de la pieza
    (el cuerpo del dock tiene abajo los bolsillos abiertos: ver el test siguiente)."""
    solido = pieza(nombre)
    assert A.area_apoyada(solido) >= 0.4 * solido.project().area()


def test_el_cuerpo_no_vuela_fuera_de_la_base(estilo):
    """La primera capa del cuerpo cae entera sobre la base, también en las esquinas
    pixeladas (una variante ancha no puede quedar volando sobre ellas)."""
    t = P.BASE[2]
    capa = piezas.dock_cuerpo() ^ caja(-GRANDE, GRANDE, -GRANDE, GRANDE, t, t + 0.2)
    base = caja(-P.BASE[0] / 2, P.BASE[0] / 2, 0, P.BASE[1], t - 1, t + 1) - union(piezas._esquinas_base(t - 2, t + 2))
    assert (capa - base).volume() < 0.01


def test_la_base_apoya_entera_y_el_cuerpo_asienta_sobre_ella(estilo):
    ancho, fondo, alto = P.BASE
    base = ancho * fondo - 4 * P.PIXEL ** 2
    apoyo = A.area_apoyada(piezas.dock_base())
    assert apoyo >= 0.97 * base, f"apoya {apoyo:.0f} de {base:.0f} mm²"
    cuerpo = piezas.dock_cuerpo()
    assert cuerpo.bounding_box()[2] == pytest.approx(alto)
    assert A.area_apoyada(cuerpo, alto) >= 0.4 * cuerpo.project().area()


# ---------------------------------------------------------------------------
# Holguras y encastres
# ---------------------------------------------------------------------------

def _puck_en_dock():
    return piezas.marco().llevar(piezas.carcasa_b())


@pytest.mark.parametrize("zona", ["pinza izquierda", "pinza derecha", "cuna"])
def test_holgura_puck_pinzas_y_cuna(estilo, zona):
    region = {
        "pinza izquierda": caja(-50, -20, -10, 80, 0, 80),
        "pinza derecha": caja(20, 50, -10, 80, 0, 80),
        "cuna": caja(-P.CUNA_ANCHO, P.CUNA_ANCHO, -10, 40, 0, 30),
    }[zona]
    parte = piezas.dock_cuerpo() ^ region
    assert not parte.is_empty()
    gap = parte.min_gap(_puck_en_dock(), 3.0)
    # 0,3 radial; el polígono de 192 lados del cilindro come unas centésimas.
    assert 0.28 <= gap <= 0.35, f"{zona}: {gap:.3f} mm"


def test_pinzas_no_apoyan_en_botones_usb_ni_ranura(estilo):
    dock = piezas.dock_cuerpo()
    m = piezas.marco()
    assert dock.min_gap(m.llevar(piezas.botones()), 3.0) >= 0.5
    c_usb = P.PUCK_ESPESOR - P.USB_DESDE_FRENTE
    r = piezas.R
    for lado in (-1, 1):   # USB-C a las 9, ranura TF a las 3
        zona = m.caja(*sorted((lado * r, lado * (r + 1.4))), -P.USB_ANCHO / 2, P.USB_ANCHO / 2, c_usb - 3, c_usb + 3)
        assert A.vacio_en(dock, zona) < 1e-6


def _sondas_iman(c_cara: float, hacia: int, prof: float):
    """Sondas para un alojamiento que abre en c_cara y entra ``prof`` en dirección ``hacia``."""
    r = P.IMAN_ALOJAMIENTO[0] / 2
    adentro = sorted((c_cara, c_cara + hacia * (prof - 0.02)))
    pared = sorted((c_cara + hacia * 0.2, c_cara + hacia * (prof - 0.1)))
    fondo = sorted((c_cara + hacia * (prof + 0.02), c_cara + hacia * (prof + 0.5)))
    return r, adentro, pared, fondo


@pytest.mark.parametrize("estilo,lado", [(P.ESTILO, "puck")] + [(e, "dock") for e in P.ESTILOS],
                         indirect=["estilo"])
def test_alojamientos_de_imanes_de_4_2_x_2_1(estilo, lado):
    """En el domo, 4,2 x 2,1 abierto hacia adentro (piel hacia la espalda); en el
    dock, 4,2 de diámetro y 2,1 para el imán más IMAN_DOCK_HUNDIDO desde la cara."""
    m = piezas.marco()
    prof = P.IMAN_ALOJAMIENTO[1]
    if lado == "puck":
        solido, llevar = piezas.domo(), (lambda s: s)
        r, adentro, pared, fondo = _sondas_iman(P.DOMO_FONDO, -1, prof)
    else:
        solido, llevar = piezas.dock_cuerpo(), m.llevar
        r, adentro, pared, fondo = _sondas_iman(0.0, -1, prof + P.IMAN_DOCK_HUNDIDO)
    for a, b in P.IMANES:
        libre = llevar(cilindro(r - 0.02, *adentro, a, b))
        assert A.vacio_en(solido, libre) < 1e-6, f"el imán en {(a, b)} no entra"
        anillo = llevar(cilindro(r + 0.4, *pared, a, b) - cilindro(r + 0.05, pared[0] - 1, pared[1] + 1, a, b))
        assert A.vacio_en(solido, anillo) >= 0.99 * anillo.volume(), f"alojamiento {(a, b)} más ancho que 4,2"
        tope = llevar(cilindro(r - 0.3, *fondo, a, b))
        assert A.vacio_en(solido, tope) >= 0.99 * tope.volume(), f"alojamiento {(a, b)} más hondo de la cuenta"


def test_los_imanes_del_puck_y_del_dock_quedan_enfrentados():
    m = piezas.marco()
    puck = piezas.conjunto()["imanes_puck"][0]
    dock = piezas.conjunto()["imanes_dock"][0]
    for a, b in P.IMANES:
        p, q = m.a_dock([[a, b, 1.0], [a, b, -1.0]])
        assert A.vacio_en(puck, cilindro(0.5, p[2] - 0.1, p[2] + 0.1, p[0], p[1])) > 0
        assert A.vacio_en(dock, cilindro(0.5, q[2] - 0.1, q[2] + 0.1, q[0], q[1])) > 0
    esperada = (P.DOMO_FONDO - P.IMAN_ALOJAMIENTO[1]) + P.IMAN_DOCK_HUNDIDO + (P.IMAN_ALOJAMIENTO[1] - P.IMAN[1])
    assert A.separacion_imanes() == pytest.approx(esperada)
    assert puck.min_gap(dock, 3.0) == pytest.approx(esperada, abs=0.01)
    # El imán del puck queda detrás de la piel: la atracción lo aprieta contra el domo.
    assert P.DOMO_FONDO - P.IMAN_ALOJAMIENTO[1] >= 0.6


def test_modelo_de_fuerza_de_los_imanes():
    """El modelo de cargas da lo que se mide en imanes Ø4 x 2 casi pegados (~3 N en
    N35) y nunca más que el límite de dos caras infinitas, Br² / 2μ0 por el área."""
    n35, n52 = P.IMAN_BR
    assert 2.8 <= A.fuerza_iman_par(0.2, n35) <= 3.5
    area = math.pi * (P.IMAN[0] / 2000) ** 2
    for g in (0.2, 1.0, 2.1, 4.0):
        assert A.fuerza_iman_par(g, n52) < n52 ** 2 / (2 * A.MU0) * area
    assert A.fuerza_iman_par(1.0, n35) > A.fuerza_iman_par(2.0, n35) > A.fuerza_iman_par(4.0, n35) > 0
    assert A.fuerza_iman_par(2.0, n52) / A.fuerza_iman_par(2.0, n35) == pytest.approx((n52 / n35) ** 2)


def test_los_imanes_sujetan_y_el_puck_se_saca_sin_tirones():
    """Presupuesto de fuerzas: con los imanes más flojos (N35) y sin contar los imanes
    propios de los pogos, el puck queda apretado contra los resortes; con los más
    fuertes (N52) y contando los de los pogos, se saca volcándolo con FUERZA_SACAR_MAX
    o menos (sosteniendo el dock: con una mano sola el dock patina antes)."""
    assert A.sujecion_n(P.IMAN_BR[0]) >= 4 * P.POGO_RESORTE_N * 1.25
    assert A.fuerza_para_sacar_n(P.IMAN_BR[1]) <= P.FUERZA_SACAR_MAX
    # Pegados (0,2 mm) costaba más del triple: la separación es lo que lo arregla.
    assert A.fuerza_iman_par(0.2, P.IMAN_BR[1]) > 3 * A.fuerza_iman_par(A.separacion_imanes(), P.IMAN_BR[1])


def test_el_puck_no_pivota_sobre_el_borde_de_la_placa(estilo):
    """Momentos alrededor del borde de arriba de donde apoya el puck (la placa o, si
    sigue más arriba, el puck): con N35 y sin los imanes de los pogos, los imanes
    y el peso le ganan a los resortes de los pogos, que empujan la parte de abajo.

    En las variantes la placa sigue detrás de todo el puck: el pivote es su borde
    de arriba y un toque ahí no lo despega. En el dock de hoy la placa termina en
    b = 19: le gana a los resortes por poco (está en "Probar con la placa")."""
    mom = A.momentos_placa(P.IMAN_BR[0])
    assert mom["retienen"] > mom["despegan"], mom
    if estilo != "actual":
        assert mom["pivote"] >= piezas.R - 0.01, mom
        assert mom["retienen"] >= 1.1 * mom["despegan"] and mom["toque"] >= 1.5, mom


def test_se_llega_al_puck_con_los_dedos(estilo):
    """Arriba de las pinzas, la yema de un dedo (Ø14) llega al canto de la -B
    hasta ±45° de las 12 (para volcarlo o deslizarlo) y un dedo (Ø10) llega al
    botón PWR, sin tocar el dock (ALIVIO_DEDOS en las variantes)."""
    m = piezas.marco()
    dock = piezas.dock_cuerpo()
    r = piezas.R_ENCASTRE
    c_yema = P.PUCK_ESPESOR - P.ALIVIO_DEDOS[1] + 0.5
    for angulo in (45.0, 67.5, 90.0, 112.5, 135.0):
        t = math.radians(angulo)
        yema = m.llevar(cilindro(7.0, c_yema, 120.0, (r + 7.0) * math.cos(t), (r + 7.0) * math.sin(t)))
        assert A.vacio_en(dock, yema) < 1e-3, f"la yema no llega al canto a {angulo}°"
    t = math.radians(P.BOTON_PWR_ANGULO)
    c_pwr = P.DOMO_ALTO + 6.0 - 1.6            # el botón (piezas.botones), de su borde de atrás
    dedo = m.llevar(cilindro(5.0, c_pwr, 120.0, (r + 5.0) * math.cos(t), (r + 5.0) * math.sin(t)))
    assert A.vacio_en(dock, dedo) < 1e-3, "no se llega al botón PWR"


def _puck_entero():
    return union([piezas.domo(), piezas.carcasa_b()])


def _volcado(solido, grados):
    """Gira el puck (marco del puck) sobre el borde de adelante de la cuna, con la
    parte de arriba yendo hacia el usuario."""
    t = math.radians(grados)
    co, si = math.cos(t), math.sin(t)
    b0, c0 = -piezas.R_ENCASTRE, piezas.C_FRENTE
    mat = np.array([[1, 0, 0, 0],
                    [0, co, -si, b0 - b0 * co + c0 * si],
                    [0, si, co, c0 - b0 * si - c0 * co]], float)
    return solido.transform(mat)


@pytest.mark.parametrize("movimiento", ["volcar 3°", "volcar 10°", "volcar 30°", "volcar 60°",
                                        "subir 2 mm", "subir 15 mm", "subir 60 mm",
                                        "tirar de frente 5 mm", "tirar de frente 40 mm"])
def test_el_puck_sale_volcandolo_deslizandolo_o_tirando(estilo, movimiento):
    """El puck no queda encerrado: sale volcándolo hacia adelante sobre el borde de
    la cuna, deslizándolo para arriba o tirando de frente, sin tocar el dock."""
    m = piezas.marco()
    puck = _puck_entero()
    verbo, cuanto = movimiento.split(" ")[0], float(re.search(r"[0-9.]+", movimiento).group())
    if verbo == "volcar":
        movido = _volcado(puck, cuanto)
    elif verbo == "subir":
        movido = puck.translate([0, cuanto, 0])
    else:
        movido = puck.translate([0, 0, cuanto])
    assert A.vacio_en(piezas.dock_cuerpo(), m.llevar(movido)) < 1e-3


def test_la_chaveta_traba_el_giro(estilo):
    """Girado 2° sobre su eje el puck choca: sólo apoya derecho (pogos alineados)."""
    m = piezas.marco()
    for grados in (-2.0, 2.0):
        girado = m.llevar(piezas.domo().rotate([0, 0, grados]))
        assert A.vacio_en(piezas.dock_cuerpo(), girado) > 1.0
    # Y el diente está a las 6, del lado de la cuna.
    x0, y0, _, x1, y1, _ = piezas.chaveta().bounding_box()
    assert y1 < -piezas.R_DOMO + 1.01 and abs(x0 + x1) < 1e-6 and y0 <= -(piezas.R + P.CHAVETA[1]) + 1e-6


def test_marca_de_vbus_en_el_puck_y_en_el_dock(estilo):
    a, b = piezas.contacto_vbus()
    assert a < 0 and b == min(bb for _, bb in P.POGOS)   # par de abajo, a la izquierda de frente
    m = piezas.marco()
    marca = piezas.marca_vbus(0.0, P.MARCA_VBUS[1] - 0.05)
    assert A.vacio_en(piezas.domo(), marca) < 1e-6
    marca_dock = m.llevar(piezas.marca_vbus(-P.MARCA_VBUS[1] + 0.05, 0.0))
    assert A.vacio_en(piezas.dock_cuerpo(), marca_dock) < 1e-6
    x0, _, _, x1, _, _ = marca.bounding_box()
    assert x1 < a      # del lado del contacto VBUS


def test_bateria_y_parlante_entran_en_el_domo():
    domo = piezas.domo()
    assert domo.min_gap(piezas.bateria(), 2.0) >= P.BATERIA_HOLGURA - 0.01
    assert A.vacio_en(domo, piezas.bateria(P.BATERIA_ALT_ESPESOR)) < 1e-6   # la 403030 también
    assert A.vacio_en(domo, piezas.parlante()) < 1e-6
    # Arriba de la batería queda el hueco para fichas y cables.
    assert P.DOMO_ALTO - piezas._c_bateria()[1] >= P.DOMO_HUECO_CABLES


def test_la_bateria_no_pisa_las_fichas_ni_la_tira():
    """Las fichas MX1.25 enchufadas y la tira de 8 con sus cables (FICHAS_ASOMAN,
    TIRA_ASOMA, a medir) bajan desde la tapa de la -B: la batería tiene que quedar
    abajo, con su holgura. Si lo medido no entra, este test falla."""
    fichas = piezas.fichas()
    for bateria in (piezas.bateria(), piezas.bateria(P.BATERIA_ALT_ESPESOR)):
        assert A.vacio_en(fichas, bateria) < 1e-6
        assert fichas.min_gap(bateria, 2.0) >= P.BATERIA_HOLGURA - 0.01
    assert A.vacio_en(fichas, piezas.parlante()) < 1e-6
    assert A.vacio_en(fichas, piezas.domo()) < 1e-6


def test_columnas_del_tornillo():
    domo = piezas.domo()
    cb = piezas.profundidad_avellanado()
    for a, b in P.POSTES:
        # Lugar para la cabeza (y un destornillador) hasta el piso de la columna...
        assert A.vacio_en(domo, cilindro(P.TORNILLO_CABEZA[0] / 2, -0.5, cb - 0.05, a, b)) < 1e-6
        # ...y el piso está.
        assert A.vacio_en(domo, cilindro(1.9, cb + 0.05, cb + 1.0, a, b) - cilindro(P.AGUJERO_M2 / 2 + 0.05, cb, cb + 2, a, b)) > 0
        # Pared de la columna: COLUMNA_PARED alrededor del alojamiento (hacia el centro).
        d = math.hypot(a, b)
        ua, ub = -a / d, -b / d
        r0 = P.AVELLANADO_M2 / 2 + 0.05
        p0 = (a + ua * r0, b + ub * r0, cb / 2)
        p1 = (a + ua * (r0 + P.COLUMNA_PARED - 0.1), b + ub * (r0 + P.COLUMNA_PARED - 0.1), cb / 2)
        assert A.espesor_en(domo, p0, p1, 0.2)


# ---------------------------------------------------------------------------
# Paredes
# ---------------------------------------------------------------------------

def _palito(p0, direccion, largo=P.PARED_MIN):
    p0 = np.asarray(p0, float)
    d = np.asarray(direccion, float)
    d /= np.linalg.norm(d)
    return p0 + 0.05 * d, p0 + (largo - 0.05) * d


def paredes_domo():
    r = piezas.R_DOMO
    out = []
    for ang in (0, 30, 60, 120, 180, 270):
        t = math.radians(ang)
        out.append((f"costado {ang}°", _palito((r * math.cos(t), r * math.sin(t), 10.0),
                                              (-math.cos(t), -math.sin(t), 0))))
    for a, b in ((0, -2), (8, 12), (-9, 13), (10, -12), (-10, -12)):
        out.append((f"fondo {(a, b)}", _palito((a, b, 0.0), (0, 0, 1))))
    ch = P.DOMO_CHAFLAN / 2
    out.append(("chaflán", _palito((r - P.DOMO_CHAFLAN + ch, 0, ch), (-1, 0, 1))))
    # Alrededor del alojamiento de cada cabeza, en las primeras capas: el chaflán
    # no lo puede cortar (ahí la pared baja vertical).
    ra = P.AVELLANADO_M2 / 2 + 0.05
    for a, b in P.POSTES:
        d = math.hypot(a, b)
        ua, ub = a / d, b / d
        for c in (0.3, 1.5, 3.0):
            out.append((f"cabeza {(a, b)} c={c}", _palito((a + ua * ra, b + ub * ra, c), (ua, ub, 0))))
        for ang in (-60, 60):     # y en diagonal hacia el chaflán
            t = math.atan2(ub, ua) + math.radians(ang)
            out.append((f"cabeza {(a, b)} a {ang}°",
                        _palito((a + math.cos(t) * ra, b + math.sin(t) * ra, 1.0), (math.cos(t), math.sin(t), 0))))
    return out


def _arriba_del_vl53():
    mod = piezas.vl53_marco()
    return mod[:, 3] + (P.VL53_PLACA[1] + 0.4) * mod[:, 1] + piezas._vl53_fondo() * mod[:, 2]


def paredes_dock():
    m = piezas.marco()
    w = -m.w   # de la cara de apoyo hacia adentro del dock
    out = []
    for a, b in P.IMANES:
        fondo = -(P.IMAN_ALOJAMIENTO[1] + P.IMAN_DOCK_HUNDIDO)
        out.append((f"placa detrás del imán {(a, b)}", _palito(m.a_dock([a, b, fondo])[0], w)))
    ax, by = P.PARLANTE_CENTRO
    out.append(("placa detrás del rebaje del parlante", _palito(m.a_dock([ax, by, -P.SONIDO_HUECO])[0], w)))
    out.append(("placa", _palito(m.a_dock([8, 15, 0])[0], w)))
    b_medio = (P.POGOS[0][1] + P.POGOS[1][1]) / 2
    alto_hueco = P.POGO_MACHO[1] + 2 * P.POGO_HOLGURA
    entre = abs(P.POGOS[0][1] - P.POGOS[1][1]) - alto_hueco
    out.append(("entre los pogos", (m.a_dock([3, b_medio - entre / 2 + 0.05, -2])[0],
                                    m.a_dock([3, b_medio + entre / 2 - 0.05, -2])[0])))
    # Las del VL53L0X se calculan con el estilo del test: en las variantes que lo
    # corren un píxel para atrás ("sensor_atras"), la pared va con él.
    out.append(("frente del VL53L0X", lambda: _palito((8, piezas.vl53_marco()[1, 3] - P.PARED_FRENTE, 8), (0, 1, 0))))
    out.append(("atrás, al lado del rebaje del USB-C", _palito((8.0, P.BASE[1], 5), (0, -1, 0))))
    out.append(("atrás, arriba del USB-C", _palito((0, P.BASE[1], 12), (0, -1, 0))))
    # Arriba del bolsillo del VL53L0X (inclinado), hasta la cuna.
    out.append(("arriba del VL53L0X", lambda: _palito(_arriba_del_vl53() + [8, 0, 0.05], (0, 0, 1))))
    x0, x1 = P.LASTRE_X
    out.append(("lastre - canal", _palito((x0, 50, 8), (-1, 0, 0))))
    out.append(("lastre - USB-C", _palito((x0, 58, 5), (-1, 0, 0))))
    out.append(("lastre - costado", _palito((x1, 50, 10), (1, 0, 0))))
    out.append(("lastre - atrás", _palito((20, P.LASTRE_Y[1], 10), (0, 1, 0))))
    return out


@pytest.mark.parametrize("donde,palito", paredes_domo(), ids=[n for n, _ in paredes_domo()])
def test_paredes_del_domo(donde, palito):
    assert A.espesor_en(piezas.domo(), *palito), f"{donde}: menos de {P.PARED_MIN} mm"


@pytest.mark.parametrize("donde,palito", paredes_dock(), ids=[n for n, _ in paredes_dock()])
def test_paredes_del_dock(estilo, donde, palito):
    if callable(palito):
        palito = palito()
    assert A.espesor_en(piezas.dock_cuerpo(), *palito), f"{donde}: menos de {P.PARED_MIN} mm"


def test_tornillos_de_la_base_no_tocan_fondo(estilo):
    dock = piezas.dock_cuerpo()
    t = P.BASE[2]
    asoma = P.TORNILLO_BASE - (t - P.TORNILLO_CABEZA[1] - 0.1)   # lo que entra en el cuerpo
    for x, y in P.BASE_TORNILLOS:
        assert A.vacio_en(dock, cilindro(P.INSERTO[0] / 2 - 0.02, t, t + asoma + 0.5, x, y)) < 1e-6
        # Alrededor del inserto hay material (no se abre a una cavidad).
        anillo = cilindro(P.INSERTO[0] / 2 + 1.2, t + 0.1, t + P.INSERTO[1], x, y) -             cilindro(P.INSERTO[0] / 2 + 0.05, t, t + 10, x, y)
        assert A.vacio_en(dock, anillo) >= 0.99 * anillo.volume(), (x, y)


def test_base():
    assert P.BASE[2] >= P.PARED_MIN
    assert A.espesor_en(piezas.dock_base(), (0, 40, 0.05), (0, 40, P.BASE[2] - 0.05))


# ---------------------------------------------------------------------------
# Estabilidad y lastre
# ---------------------------------------------------------------------------

def test_entra_el_lastre():
    assert piezas.lastre_gramos() >= P.LASTRE_MIN_G
    # Las cuentas de estabilidad usan lo que entra, si es menos de lo acordado.
    assert A.lastre_g() == min(P.LASTRE_MIN_G, piezas.lastre_gramos())


@pytest.mark.parametrize("con_lastre", [True, False], ids=["con lastre", "sin lastre"])
def test_centro_de_masa_dentro_de_la_base(estilo, con_lastre):
    e = A.estabilidad(con_lastre)
    assert e["margen_mm"] >= 10.0, e
    assert e["vuelco_grados"] >= 20.0, e


def test_aguanta_un_toque_en_la_pantalla(estilo):
    # Un toque firme o un deslizamiento: ~1,5 N en el borde de arriba, sin volcarse
    # ni patinar sobre las patitas.
    e = A.empuje(True)
    assert e["vuelco"] >= 1.5 and e["deslizamiento"] >= 1.5, e
    # Y el lastre es lo que lo hace posible.
    assert A.empuje_maximo_n(True) > A.empuje_maximo_n(False) + 0.3


def test_empujon_en_lo_mas_alto(estilo):
    """Un empujón en el punto más alto del cuerpo (la punta de una pinza o el borde
    de arriba): perpendicular a la pantalla y de costado. Las variantes son más
    altas que el dock de hoy y, salvo A, más livianas: no llegan a los 1,5 N del
    toque en la pantalla. Lo que piden estos números está en la tabla del README
    (B, la más alta y liviana, es la que manda)."""
    m = piezas.marco()
    punto = A.lo_mas_alto()
    perpendicular = A.empuje_en(punto, -m.w)
    assert perpendicular["vuelco"] >= 1.4 and perpendicular["deslizamiento"] >= 1.5, perpendicular
    for lado in (-1.0, 1.0):
        assert A.empuje_en(punto, [lado, 0.0, 0.0])["vuelco"] >= 1.3


def test_empuje_en_es_el_empujon_de_la_pantalla(estilo):
    m = piezas.marco()
    general = A.empuje_en(A._borde_de_arriba_de_la_pantalla(), -m.w)
    for clave, valor in A.empuje(True).items():
        assert general[clave] == pytest.approx(valor)


def test_apoya_en_las_patitas():
    """Las patitas están debajo de la base, lejos de las cabezas de los tornillos,
    y el apoyo es casi toda la base."""
    base = piezas.dock_base()
    d, _ = P.PATITA
    for x, y in P.PATITAS:
        sombra = cilindro(d / 2, 0, 0.5, x, y)
        assert A.vacio_en(base, sombra) == pytest.approx(sombra.volume(), rel=1e-3), (x, y)
        for tx, ty in P.BASE_TORNILLOS:
            assert math.hypot(x - tx, y - ty) >= d / 2 + P.AVELLANADO_M2 / 2 + 0.5
    poli = A.poligono_apoyo()
    assert np.ptp(poli[:, 0]) >= 0.85 * P.BASE[0] and np.ptp(poli[:, 1]) >= 0.95 * P.BASE[1]


def test_puck_inclinado_y_apoyado_en_la_placa(estilo):
    m = piezas.marco()
    assert math.degrees(math.acos(m.w @ np.array([0.0, -1.0, 0.0]))) == pytest.approx(P.INCLINACION)
    domo = m.llevar(piezas.domo())
    assert piezas.dock_cuerpo().min_gap(domo, 1.0) < 0.01     # apoyado, sin luz
    assert A.vacio_en(piezas.dock_cuerpo(), domo) < 1e-3


# ---------------------------------------------------------------------------
# Conjunto armado
# ---------------------------------------------------------------------------

# Encastres que se pisan a propósito (nombre, nombre): volumen permitido. Ninguno:
# imanes y pogos van en alojamientos con holgura, y los resortes de los pogos
# (POGO_RECORRIDO) no se dibujan.
ENCASTRES: dict[tuple[str, str], float] = {}


def test_el_conjunto_no_se_pisa(estilo):
    conj = piezas.conjunto()
    choques = []
    for (n1, (s1, _, _)), (n2, (s2, _, _)) in itertools.combinations(conj.items(), 2):
        vol = (s1 ^ s2).volume()
        if vol > ENCASTRES.get((n1, n2), 1e-3):
            choques.append(f"{n1} con {n2}: {vol:.3f} mm³")
    assert not choques, choques


def test_el_vl53l0x_ve_por_arriba_de_la_mesa(estilo):
    """El cono del sensor (25°) sale por la ventana sin tocar el dock, el puck ni la
    base, y su borde de abajo sube: no ve la mesa."""
    pos, d = piezas.vl53_sensor()
    elevacion = math.degrees(math.asin(d[2]))
    assert elevacion == pytest.approx(P.VL53_INCLINACION)
    assert elevacion - P.VL53_CONO / 2 >= 5.0
    vista = cono(pos, d, P.VL53_CONO / 2, 400.0)
    choques = {n: (s ^ vista).volume() for n, (s, _, _) in piezas.conjunto().items()}
    assert all(v < 1e-3 for v in choques.values()), choques


def test_entra_entero_el_enchufe_usb_c(estilo):
    """Un sobremoldeado de cable del tamaño máximo de la norma llega hasta
    USBC_SOBREMOLDEADO_HASTA del frente del receptáculo sin tocar el cuerpo ni la base."""
    sx, sz = P.USBC_SOBREMOLDEADO
    zb = piezas.usb_boca_z()
    y0 = piezas.usb_frente_y() + P.USBC_SOBREMOLDEADO_HASTA + 0.01
    enchufe = caja(-sx / 2, sx / 2, y0, P.BASE[1] + 30, zb - sz / 2, zb + sz / 2)
    assert A.vacio_en(piezas.dock_cuerpo(), enchufe) < 1e-6
    assert A.vacio_en(piezas.dock_base(), enchufe) < 1e-6


def test_nada_del_dock_delante_de_la_pantalla(estilo):
    m = piezas.marco()
    delante = m.caja(-piezas.R, piezas.R, -piezas.R, piezas.R, P.PUCK_ESPESOR - P.FRENTE_LIBRE, 200)
    assert A.vacio_en(piezas.dock_cuerpo(), delante) < 1e-6


# ---------------------------------------------------------------------------
# Archivos del repo
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("nombre", IMPRIMIBLES)
def test_stl_del_repo_en_sync_con_el_codigo(nombre):
    ruta = generar.STL / f"{nombre}.stl"
    assert ruta.is_file(), f"falta {ruta.name}: corré design/3d/generar.py"
    tri = generar.leer_stl(ruta)
    solido = pieza(nombre)
    # Volumen y caja, no la cantidad de triángulos: manifold3d puede triangular
    # distinto según el orden en que se calcularon las piezas.
    volumen = float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)
    assert volumen == pytest.approx(solido.volume(), rel=1e-4), f"{ruta.name} viejo: corré design/3d/generar.py"
    lo, hi = tri.reshape(-1, 3).min(axis=0), tri.reshape(-1, 3).max(axis=0)
    bb = solido.bounding_box()
    assert np.allclose(lo, bb[:3], atol=1e-3) and np.allclose(hi, bb[3:], atol=1e-3)


def test_dos_3mf_acomodados_en_la_cama():
    """Uno con las piezas de prueba y otro con las finales; en cada uno, todas las
    piezas adentro de la cama de 220 x 220 y sin pisarse."""
    vistas = []
    for archivo, nombres in generar.TRESMF.items():
        with zipfile.ZipFile(generar.STL / archivo) as z:
            modelo = z.read("3D/3dmodel.model").decode("utf-8")
        nombres_en_el_archivo = re.findall(r'<object id="(\d+)" name="([a-z_]+)"', modelo)
        assert sorted(n for _, n in nombres_en_el_archivo) == sorted(nombres), archivo
        ids = dict(nombres_en_el_archivo)
        cajas = []
        for oid, tx, ty, tz in re.findall(r'<item objectid="(\d+)" transform="1 0 0 0 1 0 0 0 1 '
                                          r'([-\d.]+) ([-\d.]+) ([-\d.]+)"/>', modelo):
            x0, y0, z0, x1, y1, z1 = pieza(ids[oid]).bounding_box()
            t = (float(tx), float(ty), float(tz))
            cajas.append((x0 + t[0], y0 + t[1], x1 + t[0], y1 + t[1]))
            assert abs(z0 + t[2]) < 1e-3
        assert len(cajas) == len(nombres)
        for x0, y0, x1, y1 in cajas:
            assert 0 <= x0 and 0 <= y0 and x1 <= P.CAMA[0] and y1 <= P.CAMA[1], (archivo, x0, y0, x1, y1)
        for (a0, b0, a1, b1), (c0, d0, c1, d1) in itertools.combinations(cajas, 2):
            assert a1 <= c0 or c1 <= a0 or b1 <= d0 or d1 <= b0, archivo
        vistas += nombres
    assert sorted(vistas) == sorted(IMPRIMIBLES)


def test_archivos_livianos():
    archivos = list(generar.STL.glob("*.stl")) + list(generar.STL.glob("*.3mf")) + list(generar.PNG.glob("*.png"))
    # Ningún archivo viejo (de una pieza que ya no existe) quedó en la carpeta.
    assert {p.stem for p in generar.STL.glob("*.stl")} == set(IMPRIMIBLES)
    assert {p.name for p in generar.STL.glob("*.3mf")} == set(generar.TRESMF)
    assert {p.stem for p in generar.PNG.glob("*.png")} >= {"conjunto", "dock", "puck", "pruebas"}
    grandes = [p.name for p in archivos if p.stat().st_size > MAX_BYTES]
    assert not grandes, f"más de 2 MB: {grandes}"


# ---------------------------------------------------------------------------
# Imprimible sin soportes
# ---------------------------------------------------------------------------

# Caras que miran para abajo a más de 46° de la vertical, fuera de la cama,
# agrupadas por vecindad. Cada grupo esperado tiene nombre, centro aproximado (en
# la pieza como se imprime) y área máxima; cualquier otro grupo de más de
# VOLADIZO_SUELTO mm² es un voladizo nuevo y hace fallar el test.
VOLADIZO_SUELTO = 3.0
_X = (-1, 1)
VOLADIZOS = {
    "puck_domo": [("piso de la columna de un M2", (a, b, 8.5), 12) for a, b in P.POSTES]
    + [("techo de la marca de VBUS", (-8.6, -15.6, 0.4), 3)],
    "dock_base": [("piso del alojamiento de una cabeza", (x, y, 1.4), 12) for x, y in P.BASE_TORNILLOS],
    "dock_cuerpo": [
        ("techo del bolsillo del USB-C (puente de 15)", (0, 60.5, 6.0), 240),
        ("techo del VL53L0X (puente de 26, inclinado)", (0, 14.7, 11.9), 215),
        ("techo del canal (puente de 6)", (0, 28.6, 6.0), 150),
        ("bolsillos de los pogos y cavidad de cables (a 60°)", (0, 45.6, 22.6), 130),
        ("pozo de cables", (0, 39.7, 17.7), 75),
        ("ventana del VL53L0X", (0, 7.7, 11.6), 42),
        ("rebaje del sobremoldeado USB-C", (0, 69.0, 7.1), 32),
        ("boca del USB-C", (0, 67.8, 5.4), 7),
    ]
    + [("techo del rebaje del USB-C / ranura TF", (s * 26.5, 28.9, 45.0), 24) for s in _X]
    + [("alojamiento de imán", (s * 12, 43.5, 25.7), 10) for s in _X]
    + [("alojamiento de imán", (s * 17.5, 49.5, 36.1), 10) for s in _X]
    + [("canaleta del parlante", (s * 5.5, 49.4, 38.0), 6) for s in _X]
    + [("fondo de un inserto", (x, y, 5.4), 10) for x, y in P.BASE_TORNILLOS],
    "prueba_pinzas": [("techo del rebaje del USB-C / ranura TF", (s * 26.5, 30.0, 13.4), 19) for s in _X]
    + [("alojamiento de imán", (s * 17.5, 49.5, 5.1), 10) for s in _X]
    + [("canaleta del parlante", (s * 5.5, 49.4, 7.0), 6) for s in _X],
    "prueba_placa": [("bolsillos de los pogos y cavidad de cables (a 60°)", (0, 44.2, 12.4), 100),
                     ("pozo de cables", (0, 39.7, 6.7), 75)]
    + [("alojamiento de imán", (s * 12, 43.5, 14.7), 10) for s in _X],
}

# Los que agrega cada variante (además de los de arriba; se buscan primero). En
# las tres, el VL53L0X va un píxel más atrás ("sensor_atras"): su techo, la
# ventana y el techo del canal se corren, y en prueba_placa entra la punta del
# techo del sensor.


def _sensor_atras(y_techo: float, y_ventana: float, y_canal: float, techo: int, canal: int) -> dict:
    return {
        "dock_cuerpo": [("techo del VL53L0X (puente de 26, inclinado)", (0, y_techo, 11.9), techo),
                        ("ventana del VL53L0X", (0, y_ventana, 12.6), 65),
                        ("techo del canal (puente de 6)", (0, y_canal, 6.0), canal)],
        "prueba_placa": [("punta del techo del VL53L0X", (0, 19.5, 1.8), 40)],
    }


VOLADIZOS_ESTILO: dict[str, dict[str, list]] = {
    "A": _sensor_atras(21.8, 13.5, 32.3, 175, 90),
    "B": _sensor_atras(20.2, 11.7, 31.4, 195, 100),
    "C": _sensor_atras(21.8, 13.5, 32.3, 175, 90),
}


@pytest.mark.parametrize(**POR_ESTILO)
def test_sin_voladizos_nuevos(estilo, nombre):
    esperados = VOLADIZOS_ESTILO.get(estilo, {}).get(nombre, []) + VOLADIZOS.get(nombre, [])
    problemas = []
    for area, centro in A.grupos_voladizo(pieza(nombre)):
        cerca = [(n, tope) for n, c, tope in esperados if np.linalg.norm(centro - np.asarray(c, float)) <= 3.0]
        if not cerca:
            if area > VOLADIZO_SUELTO:
                problemas.append(f"voladizo nuevo de {area:.0f} mm² en {np.round(centro, 1)}")
        elif area > cerca[0][1]:
            problemas.append(f"{cerca[0][0]}: {area:.0f} mm² (máximo {cerca[0][1]})")
    assert not problemas, problemas
