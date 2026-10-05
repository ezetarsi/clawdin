"""Cuentas sobre las piezas: masas, centro de masa del conjunto, polígono de apoyo
del dock (las patitas), vuelco, empujón y deslizamiento, fuerza de los imanes y la
que hace falta para sacar el puck, paredes y voladizos. Las usan los tests,
generar.py y el README.
"""

from __future__ import annotations

import functools
import math

import numpy as np
from manifold3d import Manifold

import parametros as P
import piezas
from geometria import a_malla, cilindro_eje

G = 9.81
GOMA_DENSIDAD = 1.1      # g/cm³, para el peso de las patitas
MU0 = 4e-7 * math.pi


def centroide(solido: Manifold) -> np.ndarray:
    """Centro de volumen de una malla cerrada (suma de tetraedros al origen)."""
    v, f = a_malla(solido)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    return ((a + b + c) / 4.0 * vol[:, None]).sum(axis=0) / vol.sum()


def masas(con_lastre: bool = True) -> list[tuple[str, float, np.ndarray]]:
    """(nombre, gramos, centro) de cada cosa del conjunto armado, en el marco del dock
    (con el dock del estilo de ahora, P.ESTILO)."""
    return list(_masas(con_lastre, P.ESTILO))


@functools.cache
def _masas(con_lastre: bool, estilo: str) -> tuple:
    # ``estilo`` no se usa adentro: está para que el caché guarde una cuenta por estilo.
    out = []
    for nombre, (solido, _, material) in piezas.conjunto().items():
        if material == "pla":
            llenado = P.PLA_LLENADO_EFECTIVO if nombre == "dock_cuerpo" else P.PLA_LLENADO_FINO
            gramos = solido.volume() / 1000 * P.PLA_DENSIDAD * llenado
        elif material == "goma":
            gramos = solido.volume() / 1000 * GOMA_DENSIDAD
        else:
            gramos = {
                "puck": P.MASA_CARCASA_PLACA,
                "bateria": P.MASA_BATERIA,
                "parlante": P.MASA_PARLANTE,
                "iman": P.MASA_IMAN * len(P.IMANES),
                "pogo": P.MASA_POGO * len(P.POGOS),
            }[material]
        out.append((nombre, gramos, centroide(solido)))
    if con_lastre:
        # Lo acordado o lo que entra, lo que sea menos, en el centro de las
        # cavidades (más arriba que lo real: peor caso).
        out.append(("lastre", lastre_g(), centroide(piezas.lastre_cavidades())))
    return tuple(out)


def lastre_g() -> float:
    return min(P.LASTRE_MIN_G, piezas.lastre_gramos())


PARTES_DEL_PUCK = ("puck_domo", "carcasa_b", "bateria", "parlante", "imanes_puck", "pogos_hembra")


def masa_puck() -> tuple[float, np.ndarray]:
    """Gramos y centro de masa del puck armado, en el marco del puck (a, b, c)."""
    ms = [(g, c) for n, g, c in masas(False) if n in PARTES_DEL_PUCK]
    total = sum(g for g, _ in ms)
    cm = sum(g * c for g, c in ms) / total
    return total, piezas.marco().a_puck(cm)[0]


def centro_de_masa(con_lastre: bool = True) -> tuple[float, np.ndarray]:
    ms = masas(con_lastre)
    total = sum(g for _, g, _ in ms)
    return total, sum(g * c for _, g, c in ms) / total


def _casco_2d(puntos: np.ndarray) -> np.ndarray:
    """Envolvente convexa (cadena monótona), antihoraria."""
    pts = sorted(set(map(tuple, np.round(puntos, 6))))
    if len(pts) < 3:
        return np.array(pts)

    def giro(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    abajo, arriba = [], []
    for p in pts:
        while len(abajo) >= 2 and giro(abajo[-2], abajo[-1], p) <= 0:
            abajo.pop()
        abajo.append(p)
    for p in reversed(pts):
        while len(arriba) >= 2 and giro(arriba[-2], arriba[-1], p) <= 0:
            arriba.pop()
        arriba.append(p)
    return np.array(abajo[:-1] + arriba[:-1])


Z_MESA = -P.PATITA[1]     # el dock apoya en las patitas de goma


def poligono_apoyo() -> np.ndarray:
    """Lo que toca la mesa: la envolvente de las cuatro patitas."""
    v, _ = a_malla(piezas.patitas())
    return _casco_2d(v[np.abs(v[:, 2] - Z_MESA) < 1e-6][:, :2])


def estabilidad(con_lastre: bool = True) -> dict:
    """Margen del centro de masa hasta el borde del apoyo y ángulo de vuelco mínimo."""
    total, cm = centro_de_masa(con_lastre)
    poli = poligono_apoyo()
    margenes = []
    for i in range(len(poli)):
        a, b = poli[i], poli[(i + 1) % len(poli)]
        borde = b - a
        normal_adentro = np.array([-borde[1], borde[0]]) / np.linalg.norm(borde)
        margenes.append(float(np.dot(cm[:2] - a, normal_adentro)))
    margen = min(margenes)
    return {
        "gramos": total,
        "centro": cm,
        "margen_mm": margen,
        "vuelco_grados": math.degrees(math.atan2(margen, cm[2] - Z_MESA)),
        "apoyo": poli,
    }


def espesor_en(solido: Manifold, p0, p1, radio: float = 0.3) -> bool:
    """¿El segmento p0-p1 (un palito de ``radio``) está entero dentro del sólido?"""
    palito = cilindro_eje(p0, p1, radio, 12)
    return (solido ^ palito).volume() >= 0.995 * palito.volume()


def vacio_en(solido: Manifold, sonda: Manifold) -> float:
    """Volumen del sólido que cae dentro de la sonda (0 = el lugar está libre)."""
    return (solido ^ sonda).volume()


def area_apoyada(solido: Manifold, z: float = 0.0) -> float:
    """Área de las caras que miran para abajo en el plano z (la primera capa)."""
    v, f = a_malla(solido)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    abajo = (n[:, 2] < 0) & (np.abs(a[:, 2] - z) < 1e-6) & (np.abs(b[:, 2] - z) < 1e-6) & (np.abs(c[:, 2] - z) < 1e-6)
    return float(np.linalg.norm(n[abajo], axis=1).sum() / 2)


# ---------------------------------------------------------------------------
# Empujones y tirones
# ---------------------------------------------------------------------------

def _borde_de_arriba_de_la_pantalla() -> np.ndarray:
    return piezas.marco().a_dock([0.0, piezas.R, P.PUCK_ESPESOR])[0]


def empuje(con_lastre: bool = True) -> dict:
    """El empujón más grande (en newtons, perpendicular a la pantalla, en su borde de
    arriba: un toque o un deslizamiento del dedo) antes de que el dock se vuelque
    hacia atrás o patine sobre las patitas.

    Vuelco: momentos alrededor del borde trasero del apoyo; el peso y la parte
    vertical del empujón lo sostienen, la parte horizontal lo vuelca.
    Deslizamiento: la parte horizontal contra el roce de las patitas, que crece
    con la parte vertical del empujón.
    """
    gramos, cm = centro_de_masa(con_lastre)
    peso = gramos / 1000 * G
    y_borde = poligono_apoyo()[:, 1].max()
    m = piezas.marco()
    punto = _borde_de_arriba_de_la_pantalla()
    hacia_atras, hacia_abajo = -m.w[1], m.w[2]      # el empujón va en -w (hacia atrás y abajo)
    sostiene = peso * (y_borde - cm[1])
    por_newton = hacia_atras * (punto[2] - Z_MESA) - hacia_abajo * (y_borde - punto[1])
    mu = P.PATITA_MU
    return {"vuelco": sostiene / por_newton,
            "deslizamiento": mu * peso / (hacia_atras - mu * hacia_abajo)}


def empuje_maximo_n(con_lastre: bool = True) -> float:
    return min(empuje(con_lastre).values())


def empuje_en(punto, direccion, con_lastre: bool = True) -> dict:
    """Como ``empuje``, pero en cualquier punto y dirección (en el marco del dock):
    el empujón (N) que vuelca el dock sobre algún borde del apoyo y el que lo hace
    patinar.

    Vuelco: para cada borde del polígono de apoyo, el momento del empujón contra
    el del peso, alrededor de ese borde (con la parte vertical del empujón, que
    ayuda o no). Deslizamiento: la parte horizontal contra el roce de las
    patitas, que crece si el empujón va para abajo."""
    gramos, cm = centro_de_masa(con_lastre)
    peso = gramos / 1000 * G
    p = np.asarray(punto, float)
    d = np.asarray(direccion, float)
    d = d / np.linalg.norm(d)
    poli = poligono_apoyo()
    vuelco = math.inf
    for i in range(len(poli)):
        a, b = poli[i], poli[(i + 1) % len(poli)]
        e0 = np.array([a[0], a[1], Z_MESA])
        borde = np.array([b[0] - a[0], b[1] - a[1], 0.0])
        afuera = np.array([borde[1], -borde[0], 0.0]) / np.linalg.norm(borde)   # el polígono es antihorario
        eje = np.cross([0.0, 0.0, 1.0], afuera)          # girar así lleva lo de arriba hacia afuera
        por_newton = eje @ np.cross(p - e0, d)
        sostiene = -(eje @ np.cross(cm - e0, [0.0, 0.0, -peso]))
        if por_newton > 1e-9:
            vuelco = min(vuelco, sostiene / por_newton)
    horizontal = math.hypot(d[0], d[1])
    roce = horizontal + P.PATITA_MU * d[2]
    return {"vuelco": vuelco, "deslizamiento": P.PATITA_MU * peso / roce if roce > 1e-9 else math.inf}


def lo_mas_alto() -> np.ndarray:
    """El punto más alto del cuerpo del dock (donde un roce o un empujón más lo vuelca)."""
    v, _ = a_malla(piezas.dock_cuerpo())
    return v[v[:, 2].argmax()]


# ---------------------------------------------------------------------------
# El puck sobre la placa: momentos
# ---------------------------------------------------------------------------

def placa_hasta_b(a: float = 8.0) -> float:
    """Hasta qué b (marco del puck) sigue la placa de apoyo detrás del puck, en a =
    ±``a`` (afuera de la canaleta del parlante). Es el borde sobre el que el puck
    pivotaría si los resortes de los pogos despegaran su parte de abajo."""
    m = piezas.marco()
    dock = piezas.dock_cuerpo()
    tope = math.inf
    for lado in (-1, 1):
        tira = m.caja(lado * a - 0.5, lado * a + 0.5, 0.0, 3 * piezas.R, -0.6, -0.1)
        trozos = (dock ^ tira).decompose()
        desde_0 = [t for t in trozos if m.a_puck(a_malla(t)[0])[:, 1].min() < 0.01]
        if not desde_0:
            return 0.0
        tope = min(tope, float(max(m.a_puck(a_malla(t)[0])[:, 1].max() for t in desde_0)))
    return tope


def momentos_placa(br: float = P.IMAN_BR[0]) -> dict:
    """Momentos (N·mm) alrededor del borde de arriba de donde apoya el puck: el de
    la placa (``placa_hasta_b``) o, si la placa sigue más arriba, el del puck.

    Retienen: los imanes (sin los de los pogos: peor caso) y la parte del peso
    que aprieta el puck contra la placa. Despegan: los resortes de los pogos, que
    empujan la parte de abajo. ``toque``: el empujón (N) perpendicular a la
    pantalla en su borde de arriba que, sumado a los resortes, lo haría pivotar
    (infinito si el borde de arriba es el apoyo)."""
    pivote = min(placa_hasta_b(), piezas.R)
    iman = fuerza_iman_par(separacion_imanes(), br)
    retienen = sum(iman * (pivote - b) for _, b in P.IMANES)
    gramos, cm = masa_puck()
    retienen += gramos / 1000 * G * math.sin(math.radians(P.INCLINACION)) * (pivote - cm[1])
    despegan = sum(2 * P.POGO_RESORTE_N * (pivote - b) for _, b in P.POGOS)
    brazo = piezas.R - pivote
    toque = (retienen - despegan) / brazo if brazo > 0.01 else math.inf
    return {"pivote": pivote, "retienen": retienen, "despegan": despegan, "toque": toque}


def arrastre_n() -> dict:
    """Tirando del borde de arriba del puck hacia uno (+w) con una sola mano: con
    qué fuerza el dock (con el puck adentro y el lastre) patina o se vuelca para
    adelante."""
    gramos, cm = centro_de_masa(True)
    peso = gramos / 1000 * G
    m = piezas.marco()
    adelante, arriba = -m.w[1], m.w[2]
    punto = _borde_de_arriba_de_la_pantalla()
    y_frente = poligono_apoyo()[:, 1].min()
    mu = P.PATITA_MU
    return {"deslizamiento": mu * peso / (adelante + mu * arriba),
            "vuelco": peso * (cm[1] - y_frente) / (arriba * (punto[1] - y_frente) + adelante * (punto[2] - Z_MESA))}


# ---------------------------------------------------------------------------
# Imanes: cuánto agarran y cuánto cuesta sacar el puck
# ---------------------------------------------------------------------------

@functools.lru_cache(maxsize=None)
def _discos(d: float, r: float, n: int = 48) -> float:
    """(1/4π) ∫∫ d / (|ρ1 - ρ2|² + d²)^(3/2) dA1 dA2 para dos discos coaxiales de
    radio r a distancia d (en metros): la fuerza entre dos caras con carga
    superficial unitaria, sin μ0. Cuadratura de Gauss en polares."""
    x, w = np.polynomial.legendre.leggauss(n)
    rr, wr = (x + 1) / 2 * r, w / 2 * r
    th = np.linspace(0, 2 * np.pi, 2 * n, endpoint=False)
    r1, t1 = np.meshgrid(rr, th, indexing="ij")
    w1 = np.outer(wr * rr, np.full(th.size, 2 * np.pi / th.size)).ravel()
    p = np.stack([r1 * np.cos(t1), r1 * np.sin(t1)], -1).reshape(-1, 2)
    total = 0.0
    for ri, wi in zip(rr, wr):     # por simetría, el punto del otro disco sobre el eje x
        d2 = (p[:, 0] - ri) ** 2 + p[:, 1] ** 2
        total += wi * ri * 2 * np.pi * float((w1 * d / (d2 + d * d) ** 1.5).sum())
    return total / (4 * np.pi)


def fuerza_iman_par(separacion_mm: float, br: float) -> float:
    """Atracción (N) entre dos imanes IMAN coaxiales enfrentados a ``separacion_mm``.

    Modelo de cargas superficiales: cada imán es un cilindro magnetizado parejo
    (M = Br / μ0), o sea dos discos con cargas ±M; se suman las cuatro parejas de
    caras. Vale de ~0,2 mm para arriba (a 0,2 mm, N35: ~3,1 N).
    """
    diametro, alto = P.IMAN
    r, largo, g = diametro / 2000, alto / 1000, separacion_mm / 1000
    k = br ** 2 / MU0
    return k * (_discos(g, r) - 2 * _discos(largo + g, r) + _discos(2 * largo + g, r))


def separacion_imanes() -> float:
    """Entre la cara del imán del puck y la del dock, con el puck apoyado."""
    puck, dock = piezas.c_imanes()
    return puck - dock


def fuerza_imanes_n(br: float) -> float:
    return len(P.IMANES) * fuerza_iman_par(separacion_imanes(), br)


def sujecion_n(br: float = P.IMAN_BR[0]) -> float:
    """Lo que aprieta el puck contra la placa (sin contar los imanes propios de los
    pogos): los imanes más la parte del peso del puck que cae sobre la placa."""
    gramos, _ = masa_puck()
    return fuerza_imanes_n(br) + gramos / 1000 * G * math.sin(math.radians(P.INCLINACION))


def fuerza_para_sacar_n(br: float = P.IMAN_BR[1], con_pogos: bool = True) -> float:
    """Tirando del borde de arriba del puck hacia uno (+c), cuánta fuerza hace falta
    para volcarlo sobre el borde de adelante de la cuna y despegarlo.

    Momentos alrededor de ese borde (a lo ancho, en b = -R_ENCASTRE y c = el frente
    de la cuna): los imanes (y los de los pogos) y el peso lo retienen; los
    resortes de los pogos ayudan, pero no se cuentan (peor caso).
    """
    b0, c0 = -piezas.R_ENCASTRE, piezas.C_FRENTE
    momento = sum(fuerza_iman_par(separacion_imanes(), br) * (b - b0) for _, b in P.IMANES)
    if con_pogos:
        momento += sum(P.POGO_IMAN_N * (b - b0) for _, b in P.POGOS)
    gramos, cm = masa_puck()
    peso = gramos / 1000 * G
    m = piezas.marco()
    # Peso en b y en c, y su momento (positivo = el giro que lleva +b hacia +c).
    fb, fc = -peso * m.v[2], -peso * m.w[2]
    momento -= (cm[1] - b0) * fc - (cm[2] - c0) * fb
    return momento / (piezas.R - b0)


# ---------------------------------------------------------------------------
# Voladizos
# ---------------------------------------------------------------------------

def grupos_voladizo(solido: Manifold, angulo: float = 46.0) -> list[tuple[float, np.ndarray]]:
    """Caras que miran para abajo a más de ``angulo`` grados de la vertical, fuera de
    la cama, agrupadas por vecindad: [(área mm², centro), ...], de mayor a menor."""
    v, f = a_malla(solido)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    largo = np.linalg.norm(n, axis=1)
    area = largo / 2
    nz = n[:, 2] / np.maximum(largo, 1e-12)
    en_la_cama = np.minimum(np.minimum(a[:, 2], b[:, 2]), c[:, 2]) < 0.01
    sel = np.nonzero((nz < -math.sin(math.radians(angulo))) & ~en_la_cama & (area > 1e-9))[0]
    padre: dict[int, int] = {}

    def raiz(x: int) -> int:
        while padre.setdefault(x, x) != x:
            padre[x] = padre[padre[x]]
            x = padre[x]
        return x

    for t in sel:                   # unión de conjuntos por vértices compartidos
        r0 = raiz(int(f[t, 0]))
        for k in (1, 2):
            rk = raiz(int(f[t, k]))
            if rk != r0:
                padre[rk] = r0
    grupos: dict[int, list[int]] = {}
    for t in sel:
        grupos.setdefault(raiz(int(f[t, 0])), []).append(int(t))
    out = []
    for ts in grupos.values():
        idx = np.array(ts)
        w = area[idx]
        centro = ((a[idx] + b[idx] + c[idx]) / 3 * w[:, None]).sum(axis=0) / w.sum()
        out.append((float(w.sum()), centro))
    return sorted(out, key=lambda g: -g[0])
