"""Las piezas impresas: mallas cerradas, cama, base plana, holguras, paredes,
estabilidad, que nada se pise en el conjunto armado y que los STL del repo sean
los que salen del código.

Necesita manifold3d y numpy (design/3d/requirements.txt). Sin ellos, se saltea.
"""

from __future__ import annotations

import itertools
import math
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
from geometria import a_malla, caja, cilindro  # noqa: E402

IMPRIMIBLES = list(piezas.IMPRIMIBLES)
MAX_BYTES = 2 * 1024 * 1024


def pieza(nombre):
    return piezas.IMPRIMIBLES[nombre][0]()


# ---------------------------------------------------------------------------
# Mallas
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("nombre", IMPRIMIBLES)
def test_malla_cerrada_manifold_y_de_una_pieza(nombre):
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


@pytest.mark.parametrize("nombre", IMPRIMIBLES)
def test_entra_en_la_cama_y_apoya_en_z_0(nombre):
    x0, y0, z0, x1, y1, z1 = pieza(nombre).bounding_box()
    assert all(d <= c for d, c in zip((x1 - x0, y1 - y0, z1 - z0), P.CAMA))
    assert abs(z0) < 1e-6, f"{nombre}: lo más bajo está en z = {z0}"


@pytest.mark.parametrize("nombre", IMPRIMIBLES)
def test_primera_capa_grande(nombre):
    """Base plana: lo que toca la cama es una buena parte de la sombra de la pieza
    (el cuerpo del dock tiene abajo los bolsillos abiertos: ver el test siguiente)."""
    solido = pieza(nombre)
    assert A.area_apoyada(solido) >= 0.4 * solido.project().area()


def test_la_base_apoya_entera_y_el_cuerpo_asienta_sobre_ella():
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
def test_holgura_puck_pinzas_y_cuna(zona):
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


def test_pinzas_no_apoyan_en_botones_usb_ni_ranura():
    dock = piezas.dock_cuerpo()
    m = piezas.marco()
    assert dock.min_gap(m.llevar(piezas.botones()), 3.0) >= 0.5
    c_usb = P.PUCK_ESPESOR - P.USB_DESDE_FRENTE
    r = piezas.R
    for lado in (-1, 1):   # USB-C a las 9, ranura TF a las 3
        zona = m.caja(*sorted((lado * r, lado * (r + 1.4))), -P.USB_ANCHO / 2, P.USB_ANCHO / 2, c_usb - 3, c_usb + 3)
        assert A.vacio_en(dock, zona) < 1e-6


def _sondas_iman(c_cara: float, hacia: int):
    """Sondas para un alojamiento que abre en c_cara y entra en dirección ``hacia``."""
    d, prof = P.IMAN_ALOJAMIENTO
    r = d / 2
    adentro = sorted((c_cara, c_cara + hacia * (prof - 0.02)))
    pared = sorted((c_cara + hacia * 0.2, c_cara + hacia * (prof - 0.1)))
    fondo = sorted((c_cara + hacia * (prof + 0.02), c_cara + hacia * (prof + 0.5)))
    return r, adentro, pared, fondo


@pytest.mark.parametrize("lado", ["puck", "dock"])
def test_alojamientos_de_imanes_de_4_2_x_2_1(lado):
    m = piezas.marco()
    solido = piezas.domo() if lado == "puck" else piezas.dock_cuerpo()
    llevar = (lambda s: s) if lado == "puck" else m.llevar
    r, adentro, pared, fondo = _sondas_iman(0.0, 1 if lado == "puck" else -1)
    for a, b in P.IMANES:
        libre = llevar(cilindro(r - 0.02, *adentro, a, b))
        assert A.vacio_en(solido, libre) < 1e-6, f"el imán en {(a, b)} no entra"
        anillo = llevar(cilindro(r + 0.4, *pared, a, b) - cilindro(r + 0.05, pared[0] - 1, pared[1] + 1, a, b))
        assert A.vacio_en(solido, anillo) >= 0.99 * anillo.volume(), f"alojamiento {(a, b)} más ancho que 4,2"
        tope = llevar(cilindro(r - 0.3, *fondo, a, b))
        assert A.vacio_en(solido, tope) >= 0.99 * tope.volume(), f"alojamiento {(a, b)} más hondo que 2,1"


def test_los_imanes_del_puck_y_del_dock_quedan_enfrentados():
    m = piezas.marco()
    puck = piezas.conjunto()["imanes_puck"][0]
    dock = piezas.conjunto()["imanes_dock"][0]
    for a, b in P.IMANES:
        p, q = m.a_dock([[a, b, 1.0], [a, b, -1.0]])
        assert A.vacio_en(puck, cilindro(0.5, p[2] - 0.1, p[2] + 0.1, p[0], p[1])) > 0
        assert A.vacio_en(dock, cilindro(0.5, q[2] - 0.1, q[2] + 0.1, q[0], q[1])) > 0
    assert puck.min_gap(dock, 1.0) == pytest.approx(2 * (P.IMAN_ALOJAMIENTO[1] - P.IMAN[1]), abs=0.01)


def test_bateria_y_parlante_entran_en_el_domo():
    domo = piezas.domo()
    assert domo.min_gap(piezas.bateria(), 2.0) >= P.BATERIA_HOLGURA - 0.01
    assert A.vacio_en(domo, piezas.bateria(P.BATERIA_ALT_ESPESOR)) < 1e-6   # la 403030 también
    assert A.vacio_en(domo, piezas.parlante()) < 1e-6
    # Arriba de la batería queda el hueco para fichas y cables.
    assert P.DOMO_ALTO - piezas._c_bateria()[1] >= P.DOMO_HUECO_CABLES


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
    r = piezas.R
    out = []
    for ang in (0, 30, 60, 120, 180, 270):
        t = math.radians(ang)
        out.append((f"costado {ang}°", _palito((r * math.cos(t), r * math.sin(t), 10.0),
                                              (-math.cos(t), -math.sin(t), 0))))
    for a, b in ((0, -2), (8, 12), (-9, 13), (10, -12), (-10, -12)):
        out.append((f"fondo {(a, b)}", _palito((a, b, 0.0), (0, 0, 1))))
    ch = P.DOMO_CHAFLAN / 2
    out.append(("chaflán", _palito((r - P.DOMO_CHAFLAN + ch, 0, ch), (-1, 0, 1))))
    return out


def paredes_dock():
    m = piezas.marco()
    w = -m.w   # de la cara de apoyo hacia adentro del dock
    out = []
    for a, b in P.IMANES:
        out.append((f"placa detrás del imán {(a, b)}", _palito(m.a_dock([a, b, -P.IMAN_ALOJAMIENTO[1]])[0], w)))
    ax, by = P.PARLANTE_CENTRO
    out.append(("placa detrás del rebaje del parlante", _palito(m.a_dock([ax, by, -P.SONIDO_HUECO])[0], w)))
    out.append(("placa", _palito(m.a_dock([8, 15, 0])[0], w)))
    b_medio = (P.POGOS[0][1] + P.POGOS[1][1]) / 2
    alto_hueco = P.POGO_MACHO[1] + 2 * P.POGO_HOLGURA
    entre = abs(P.POGOS[0][1] - P.POGOS[1][1]) - alto_hueco
    out.append(("entre los pogos", (m.a_dock([3, b_medio - entre / 2 + 0.05, -2])[0],
                                    m.a_dock([3, b_medio + entre / 2 - 0.05, -2])[0])))
    y_frente = P.PATA[1]
    out.append(("frente del VL53L0X", _palito((8, y_frente, 8), (0, 1, 0))))
    out.append(("atrás, al lado del USB-C", _palito((6.5, P.BASE[1], 5), (0, -1, 0))))
    out.append(("atrás, arriba del USB-C", _palito((0, P.BASE[1], 10), (0, -1, 0))))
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
def test_paredes_del_dock(donde, palito):
    assert A.espesor_en(piezas.dock_cuerpo(), *palito), f"{donde}: menos de {P.PARED_MIN} mm"


def test_tornillos_de_la_base_no_tocan_fondo():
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


@pytest.mark.parametrize("con_lastre", [True, False], ids=["con lastre", "sin lastre"])
def test_centro_de_masa_dentro_de_la_base(con_lastre):
    e = A.estabilidad(con_lastre)
    assert e["margen_mm"] >= 10.0, e
    assert e["vuelco_grados"] >= 20.0, e


def test_aguanta_un_toque_en_la_pantalla():
    # Un toque firme o un deslizamiento: ~1,5 N en el borde de arriba.
    assert A.empuje_maximo_n(True) >= 1.5
    # Y el lastre es lo que lo hace posible.
    assert A.empuje_maximo_n(True) > A.empuje_maximo_n(False) + 0.3


def test_puck_inclinado_y_apoyado_en_la_placa():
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


def test_el_conjunto_no_se_pisa():
    conj = piezas.conjunto()
    choques = []
    for (n1, (s1, _, _)), (n2, (s2, _, _)) in itertools.combinations(conj.items(), 2):
        vol = (s1 ^ s2).volume()
        if vol > ENCASTRES.get((n1, n2), 1e-3):
            choques.append(f"{n1} con {n2}: {vol:.3f} mm³")
    assert not choques, choques


def test_nada_del_dock_delante_de_la_pantalla():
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


def test_3mf_con_todas_las_piezas():
    ruta = generar.STL / "clawdin_piezas.3mf"
    with zipfile.ZipFile(ruta) as z:
        modelo = z.read("3D/3dmodel.model").decode("utf-8")
    for nombre in IMPRIMIBLES:
        assert f'name="{nombre}"' in modelo


def test_archivos_livianos():
    archivos = list(generar.STL.glob("*.stl")) + list(generar.STL.glob("*.3mf")) + list(generar.PNG.glob("*.png"))
    assert {p.stem for p in generar.PNG.glob("*.png")} >= {"conjunto", "dock", "puck", "pruebas"}
    grandes = [p.name for p in archivos if p.stat().st_size > MAX_BYTES]
    assert not grandes, f"más de 2 MB: {grandes}"


# ---------------------------------------------------------------------------
# Imprimible sin soportes
# ---------------------------------------------------------------------------

# Caras que miran para abajo con más de 46° desde la vertical, fuera de la cama:
# sólo puentes cortos (alojamientos de imanes y pogos, techo del VL53L0X y del
# USB-C, ventana, avellanados). Un techo grande (como un rebaje para una tapa)
# necesitaría soportes y rompe este límite.
VOLADIZO_MAX_MM2 = {"puck_domo": 120.0, "dock_cuerpo": 1000.0, "dock_base": 60.0}


@pytest.mark.parametrize("nombre", IMPRIMIBLES)
def test_sin_voladizos_grandes(nombre):
    v, f = a_malla(pieza(nombre))
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    area = np.linalg.norm(n, axis=1) / 2
    nz = n[:, 2] / np.maximum(np.linalg.norm(n, axis=1), 1e-12)
    en_la_cama = np.minimum(np.minimum(a[:, 2], b[:, 2]), c[:, 2]) < 0.01
    voladizo = float(area[(nz < -math.sin(math.radians(46))) & ~en_la_cama].sum())
    assert voladizo <= VOLADIZO_MAX_MM2.get(nombre, 1.0), f"{voladizo:.0f} mm² de voladizo"
