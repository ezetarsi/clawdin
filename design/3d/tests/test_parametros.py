"""Los parámetros: cada medida dice de dónde sale, y las que hay que medir están en
la lista "Probar con la placa" del README; los dibujos de los estilos del dock son
Clawd (A, el sprite tal cual). No necesita paquetes extra."""

from __future__ import annotations

import math
import re

import pytest

import parametros as P
from conftest import CARPETA

ESTADOS = {"confirmada", "MEDIR", "diseño"}


def constantes() -> list[str]:
    return [nombre for nombre in vars(P) if nombre.isupper() and not nombre.startswith("_") and nombre != "FUENTES"]


def test_cada_medida_tiene_estado_y_fuente():
    faltan = [n for n in constantes() if n not in P.FUENTES]
    assert not faltan, f"sin estado en FUENTES: {faltan}"
    sobran = [n for n in P.FUENTES if n not in constantes()]
    assert not sobran, f"FUENTES nombra constantes que no existen: {sobran}"
    for nombre, (estado, fuente) in P.FUENTES.items():
        assert estado in ESTADOS, f"{nombre}: estado '{estado}'"
        if estado == "confirmada":
            assert fuente, f"{nombre}: confirmada, ¿según qué?"


def test_las_medidas_de_waveshare_citan_el_dibujo():
    for nombre in ("PLACA_DIAMETRO", "CARCASA_DIAMETRO", "CARCASA_ESPESOR", "POSTES", "HEADER_B"):
        assert "[W2]" in P.FUENTES[nombre][1], nombre
    assert P.CARCASA_DIAMETRO == 51.0 and P.CARCASA_ESPESOR == 12.1 and P.PLACA_DIAMETRO == 46.0
    assert P.HEADER_PINES[-3:] == ("3V3", "GND", "VBUS")   # el par que no hay que correr


def test_espesores_acordados():
    assert math.isclose(P.DOMO_ALTO, 15.9, abs_tol=0.05)
    assert math.isclose(P.PUCK_ESPESOR, 28.0, abs_tol=0.05)
    assert P.INCLINACION == 30.0
    assert P.BASE[:2] == (90.0, 70.0)
    assert P.IMAN_ALOJAMIENTO == (4.2, 2.1) and P.HOLGURA_ENCASTRE == 0.3


def test_tornillo_del_domo_muerde_el_poste_sin_tocar_la_placa():
    piso = P.TORNILLO_DOMO - P.CARCASA_TAPA_A_POSTE - P.TORNILLO_ENGANCHE
    assert piso > P.TORNILLO_CABEZA[1] + 2.0      # la columna aguanta el ajuste
    assert P.TORNILLO_ENGANCHE <= P.POSTE_ALTO - 0.5


def test_pinzas_y_cuna_lejos_de_botones_y_micros():
    # Las pinzas abrazan ±PINZA_ABRAZO alrededor de las 3 y las 9.
    for angulo in (P.BOTON_PWR_ANGULO, P.BOTON_BOOT_ANGULO):
        assert abs(angulo) - P.PINZA_ABRAZO >= 8.0, angulo
    # La cuna toca entre a = ±CUNA_ANCHO: hasta asin(CUNA/R) desde las 6.
    cuna = math.degrees(math.asin(P.CUNA_ANCHO / (P.CARCASA_DIAMETRO / 2 + P.HOLGURA_ENCASTRE)))
    for a, b in P.MICROFONOS:
        desde_las_6 = abs(math.degrees(math.atan2(a, -b)))
        assert desde_las_6 - cuna >= 8.0, (a, b)
        desde_las_9 = abs(180.0 - abs(math.degrees(math.atan2(b, a))))
        assert desde_las_9 - P.PINZA_ABRAZO >= 8.0, (a, b)
    # El rebaje frente al USB-C es más ancho que el conector.
    r = P.CARCASA_DIAMETRO / 2 + P.HOLGURA_ENCASTRE
    assert 2 * r * math.sin(math.radians(P.PINZA_MUESCA)) >= P.USB_ANCHO + 1.0


def test_el_readme_lista_lo_que_hay_que_medir():
    readme = (CARPETA / "README.md").read_text(encoding="utf-8")
    faltan = [n for n, (estado, _) in P.FUENTES.items() if estado == "MEDIR" and f"`{n}`" not in readme]
    assert not faltan, f"el README no dice que hay que medir: {faltan}"


# ---------------------------------------------------------------------------
# Estilos del dock: los dibujos de CLAWD_ESTILOS
# ---------------------------------------------------------------------------

def sprite_clawd() -> list[str]:
    """El sprite CLAWD de studio/js/pixel.js (16 x 10): '#' cuerpo, 'e' ojo, '.' nada."""
    from conftest import REPO
    texto = (REPO / "studio" / "js" / "pixel.js").read_text(encoding="utf-8")
    bloque = re.search(r"export const CLAWD = \[(.*?)\];", texto, re.S).group(1)
    return re.findall(r"'([.#e]+)'", bloque)


def test_estilos():
    assert P.ESTILO in P.ESTILOS and "actual" in P.ESTILOS
    assert set(P.CLAWD_ESTILOS) == set(P.ESTILOS) - {"actual"}
    for estilo, datos in P.CLAWD_ESTILOS.items():
        filas = datos["dibujo"]
        assert len({len(f) for f in filas}) == 1, estilo
        assert set("".join(filas)) <= set(".#lPh"), estilo
        assert datos["pixel"] > 0 and datos["pinza_hondo"] >= 1, estilo


def test_la_variante_a_es_el_sprite_clawd():
    """A es el sprite tal cual: los ojos los pone la pantalla y los huecos son sombra."""
    sprite = [f.replace("e", "#") for f in sprite_clawd()]
    assert len(sprite) == 10 and all(len(f) == 16 for f in sprite)
    dibujo = ["".join("#" if ch in "#lP" else "." for ch in f) for f in P.CLAWD_ESTILOS["A"]["dibujo"]]
    assert dibujo == sprite


@pytest.mark.parametrize("estilo", sorted(P.CLAWD_ESTILOS))
def test_dibujo_simetrico(estilo):
    for fila in P.CLAWD_ESTILOS[estilo]["dibujo"]:
        assert fila == fila[::-1], fila


@pytest.mark.parametrize("estilo", sorted(P.CLAWD_ESTILOS))
def test_cuatro_patitas_finas_en_dos_pares_y_pinzas_a_los_costados(estilo):
    """Lo que hace que se lea como Clawd: cuatro patitas de un píxel en dos pares, con
    el hueco del medio más ancho que el de cada par, y pinzas que asoman del cuerpo
    a los dos costados."""
    filas = P.CLAWD_ESTILOS[estilo]["dibujo"]
    patas = [f for f in filas if "l" in f]
    assert patas and all(f == patas[0] for f in patas)
    cols = [i for i, ch in enumerate(patas[0]) if ch == "l"]
    assert len(cols) == 4
    par, medio = cols[1] - cols[0], cols[2] - cols[1]
    assert par >= 2 and medio > par and cols[3] - cols[2] == par
    cuerpo = [i for f in filas for i, ch in enumerate(f) if ch == "#"]
    pinzas = [i for f in filas for i, ch in enumerate(f) if ch == "P"]
    assert min(pinzas) < min(cuerpo) and max(pinzas) > max(cuerpo)
