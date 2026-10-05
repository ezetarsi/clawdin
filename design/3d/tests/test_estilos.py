"""Las variantes estéticas del dock (A, B y C): mirando como lo ves vos, la silueta
es el dibujo de CLAWD_ESTILOS; el lastre sigue encerrado; y los STL de cada
variante están al día. Lo mecánico de cada estilo lo verifica test_cad.py (fixture
``estilo``) y los dibujos en sí, test_parametros.py.

Necesita manifold3d y numpy (design/3d/requirements.txt). Sin ellos, se saltea.
"""

from __future__ import annotations

import math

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
from geometria import caja, cilindro, union  # noqa: E402

VARIANTES = generar.variantes()
GRANDE = piezas.GRANDE


def test_las_variantes_son_a_b_y_c():
    assert VARIANTES == ["A", "B", "C"]
    assert P.ESTILO in P.ESTILOS


def test_con_estilo_cambia_y_vuelve():
    antes = P.ESTILO
    otro = next(e for e in P.ESTILOS if e != antes)      # anda con cualquier ESTILO elegido
    with piezas.con_estilo(otro):
        assert P.ESTILO == otro
        dock = piezas.dock_cuerpo()
    assert P.ESTILO == antes
    assert piezas.dock_cuerpo().volume() != pytest.approx(dock.volume())
    with pytest.raises(ValueError):
        with piezas.con_estilo("Z"):
            pass


def _dibujo_de_prueba(monkeypatch, nombre, cambios, **datos):
    """Un estilo nuevo, copia de A con algunas filas (o datos) cambiadas."""
    dibujo = list(P.CLAWD_ESTILOS["A"]["dibujo"])
    for fila, texto in cambios.items():
        dibujo[fila] = texto
    monkeypatch.setitem(P.CLAWD_ESTILOS, nombre, {**P.CLAWD_ESTILOS["A"], "dibujo": tuple(dibujo), **datos})


def test_un_hueco_no_puede_tocar_el_sensor_si_no_va_atras(monkeypatch):
    _dibujo_de_prueba(monkeypatch, "Z1", {}, sensor_atras=False)    # el medio de A, con el sensor adelante
    with pytest.raises(ValueError, match="sensor"):
        piezas.huecos("Z1")


def test_un_hueco_no_puede_caer_sobre_un_inserto(monkeypatch):
    _dibujo_de_prueba(monkeypatch, "Z3", {8: "..hl.h....h.lh..", 9: "..hl.h....h.lh.."})
    with pytest.raises(ValueError, match="inserto"):
        piezas.huecos("Z3")


def test_con_el_sensor_atras_la_pared_sigue_y_el_cono_sale(monkeypatch):
    """Corrido un píxel, el VL53L0X conserva su pared de adelante (PARED_FRENTE,
    test_paredes_del_dock) y su cono sale por el hueco del medio
    (test_el_vl53l0x_ve_por_arriba_de_la_mesa); acá, que se corre lo que dice."""
    for estilo in VARIANTES:
        with piezas.con_estilo(estilo):
            y = piezas.vl53_marco()[1, 3]
        assert y == pytest.approx(P.PATA[1] + P.PARED_FRENTE + P.CLAWD_ESTILOS[estilo]["pixel"])
    with piezas.con_estilo("actual"):
        assert piezas.vl53_marco()[1, 3] == pytest.approx(P.PATA[1] + P.PARED_FRENTE)


def test_una_pinza_en_el_aire_es_un_error(monkeypatch):
    _dibujo_de_prueba(monkeypatch, "Z2", {1: "P.############.P"})     # sin nada abajo ni al lado
    with pytest.raises(ValueError, match="en el aire"):
        piezas.clawd("Z2")


def _en_la_vista(estilo):
    """(a, b, letra) del centro de cada píxel del dibujo, en el plano de la pantalla."""
    lado, filas, arriba = piezas.grilla(estilo)
    columnas = len(filas[0])
    for i, fila in enumerate(filas):
        for col, letra in enumerate(fila):
            yield (col + 0.5 - columnas / 2) * lado, arriba - (i + 0.5) * lado, letra, i, col


@pytest.mark.parametrize("variante", VARIANTES)
def test_de_frente_se_ve_el_dibujo(variante):
    """Como lo ves vos (perpendicular a la pantalla), cada píxel del dibujo es un
    rayo: los de cuerpo, pinza y pata pegan en Clawd; los vacíos, en nada.

    No se miran los vacíos que tapa la pantalla (la cara), los que caen sobre la
    base (que se ve abajo, como el piso) ni los dos de abajo de una pinza (ahí se
    ve, en sombra, el chaflán que la sostiene). Los huecos 'h' de entre las patas
    los mira test_las_patitas_quedan_sueltas."""
    m = piezas.marco()
    with piezas.con_estilo(variante):
        _, filas, _ = piezas.grilla(variante)
        todo = union([s for s, _, _ in piezas.conjunto().values()])
        b_base = m.a_puck([0.0, P.BASE[1], P.BASE[2]])[0][1]       # el borde de atrás de la base
        errores = []
        for a, b, letra, i, col in _en_la_vista(variante):
            rayo = m.llevar(cilindro(0.3, -150.0, 150.0, a, b))
            pega = (todo ^ rayo).volume() > 1e-3
            if letra in "#Pl":
                if not pega:
                    errores.append(f"({i}, {col}) '{letra}' no se ve")
                continue
            tapa_la_cara = math.hypot(a, b) < piezas.R_ENCASTRE + P.ALIVIO + 1.0
            sobre_la_base = abs(a) <= P.BASE[0] / 2 + P.PATITA[0] and b <= b_base + 1.0
            bajo_pinza = any(filas[k][col] == "P" for k in range(max(0, i - 2), i))
            if pega and not (tapa_la_cara or sobre_la_base or bajo_pinza):
                errores.append(f"({i}, {col}) '{letra}' tendría que estar vacío")
    assert not errores, errores


def test_la_variante_a_es_tan_ancha_como_el_sprite():
    """El cuerpo de A mide 12 x 8 píxeles y las pinzas llevan el ancho a 16, como
    el sprite: más ancho que alto (de frente), como Clawd."""
    with piezas.con_estilo("A"):
        lado, _, arriba = piezas.grilla("A")
        x0, _, _, x1, _, _ = piezas.dock_cuerpo().bounding_box()
    assert x1 - x0 == pytest.approx(16 * lado, abs=0.05)
    assert arriba - piezas.b_pie() == pytest.approx(8 * lado)
    assert arriba >= piezas.R + 2.0            # la pantalla entra entera en el cuerpo


def _profundidad(todo, m, a, b):
    """Cuánto detrás del frente (C_FRENTE) pega el rayo de la vista "como lo ves vos"."""
    pega = todo ^ m.llevar(cilindro(0.3, -150.0, 150.0, a, b))
    if pega.is_empty():
        return math.inf
    return piezas.C_FRENTE - float(m.a_puck(pega.to_mesh().vert_properties[:, :3])[:, 2].max())


@pytest.mark.parametrize("variante", VARIANTES)
def test_las_patitas_quedan_sueltas(variante):
    """En las filas de las patas, cada hueco 'h' (al costado, entre las de un par y
    el del medio, frente al sensor) se ve por lo menos 3 mm más atrás que las
    patas: de frente son cuatro patitas finas, no un zócalo con ranuras."""
    m = piezas.marco()
    with piezas.con_estilo(variante):
        todo = union([s for s, _, _ in piezas.conjunto().values()])
        filas = {}
        for a, b, letra, i, _ in _en_la_vista(variante):
            if letra in "lh" and "l" in P.CLAWD_ESTILOS[variante]["dibujo"][i]:
                filas.setdefault(i, []).append((letra, _profundidad(todo, m, a, b)))
    for i, medidas in filas.items():
        patas = max(p for letra, p in medidas if letra == "l")
        huecos = min(p for letra, p in medidas if letra == "h")
        assert huecos >= patas + 3.0, (i, medidas)


def test_b_saluda_y_c_tiene_pinzas_de_cangrejo():
    """B: los brazos suben separados del cuerpo y las pinzas, abiertas, llegan a la
    altura de la cabeza (más arriba que la pantalla). C: las pinzas abiertas
    ('P.P' sobre 'PPP') quedan a los costados de la cara, en su mitad de arriba."""
    lado, filas, arriba = piezas.grilla("B")
    assert filas[0].count("P") == 4 and arriba > piezas.R
    junto_al_cuerpo = [i for i, f in enumerate(filas) if "#" in f and f[f.index("#") - 1] == "P"]
    assert len(junto_al_cuerpo) == 1          # el brazo y la pinza, sueltos; sólo el codo toca el cuerpo
    lado, filas, arriba = piezas.grilla("C")
    abiertas = [i for i, f in enumerate(filas) if f.startswith("P.P")]
    assert abiertas and filas[abiertas[0] + 1].startswith("PPP")
    b_dedos = arriba - (abiertas[0] + 0.5) * lado
    assert 0.0 < b_dedos < piezas.R


@pytest.mark.parametrize("hacia", ["costado", "atrás", "arriba", "techo", "placa", "adelante"])
def test_el_lastre_queda_encerrado(estilo, hacia):
    """Alrededor de las cavidades del lastre queda PARED_MIN de cuerpo (abajo las
    cierra la base): ningún estilo las abre ni las deja con una pared finita."""
    m = piezas.marco()
    s = math.sqrt(0.5)
    direcciones = {
        "costado": [(1, 0, 0), (-1, 0, 0)],
        "atrás": [(0, 1, 0)],
        "arriba": [(0, 0, 1)],
        "techo": [(s, 0, s), (-s, 0, s)],
        "placa": [tuple(m.w)],
        "adelante": [(0, -1, 0)],
    }[hacia]
    cavidad = piezas.lastre_cavidades()
    dock = piezas.dock_cuerpo()
    base = caja(-GRANDE, GRANDE, -GRANDE, GRANDE, -GRANDE, P.BASE[2] + 0.01)
    d = P.PARED_MIN - 0.05
    for dx, dy, dz in direcciones:
        capa = cavidad.translate([dx * d, dy * d, dz * d]) - cavidad - base
        falta = (capa - dock).volume()
        assert falta < 0.5, f"{estilo}, hacia {(dx, dy, dz)}: faltan {falta:.1f} mm³ de pared"


@pytest.mark.parametrize("variante", VARIANTES)
def test_stl_de_las_variantes_en_sync_con_el_codigo(variante):
    ruta = generar.ruta_variante(variante)
    assert ruta.is_file(), f"falta {ruta.name}: corré design/3d/generar.py"
    tri = generar.leer_stl(ruta)
    with piezas.con_estilo(variante):
        solido = piezas.dock_cuerpo_para_imprimir()
    volumen = float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum() / 6)
    assert volumen == pytest.approx(solido.volume(), rel=1e-4), f"{ruta.name} viejo: corré design/3d/generar.py"
    lo, hi = tri.reshape(-1, 3).min(axis=0), tri.reshape(-1, 3).max(axis=0)
    bb = solido.bounding_box()
    assert np.allclose(lo, bb[:3], atol=1e-3) and np.allclose(hi, bb[3:], atol=1e-3)


def test_archivos_de_las_variantes():
    stl = {p.name for p in generar.VARIANTES.glob("*")}
    assert stl == {generar.ruta_variante(v).name for v in VARIANTES}, "sobran o faltan STL en stl/variantes"
    png = {p.stem for p in generar.PNG.glob("variante*.png")}
    assert png == {"variantes"} | {f"variante_{v}" for v in VARIANTES}
    for ruta in list(generar.VARIANTES.glob("*")) + list(generar.PNG.glob("variante*.png")):
        assert ruta.stat().st_size <= 2 * 1024 * 1024, ruta.name


@pytest.mark.parametrize("variante", VARIANTES)
def test_las_variantes_son_mas_estables_que_el_dock_de_hoy(variante):
    """Pesan más que el de hoy y casi todo ese peso va adelante del borde de atrás
    del apoyo: aguantan un empujón igual o más fuerte."""
    with piezas.con_estilo("actual"):
        hoy = A.empuje_maximo_n(True)
    with piezas.con_estilo(variante):
        assert A.empuje_maximo_n(True) >= hoy - 0.01
