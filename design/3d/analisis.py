"""Cuentas sobre las piezas: masas, centro de masa del conjunto, polígono de apoyo
del dock, ángulo de vuelco, paredes y la lista de "lo que tiene que cumplir" que
usan los tests y el README.
"""

from __future__ import annotations

import math

import numpy as np
from manifold3d import Manifold

import parametros as P
import piezas
from geometria import a_malla, cilindro_eje


def centroide(solido: Manifold) -> np.ndarray:
    """Centro de volumen de una malla cerrada (suma de tetraedros al origen)."""
    v, f = a_malla(solido)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    vol = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
    return ((a + b + c) / 4.0 * vol[:, None]).sum(axis=0) / vol.sum()


def masas(con_lastre: bool = True) -> list[tuple[str, float, np.ndarray]]:
    """(nombre, gramos, centro) de cada cosa del conjunto armado, en el marco del dock."""
    out = []
    for nombre, (solido, _, material) in piezas.conjunto().items():
        if material == "pla":
            llenado = P.PLA_LLENADO_EFECTIVO if nombre == "dock_cuerpo" else P.PLA_LLENADO_FINO
            gramos = solido.volume() / 1000 * P.PLA_DENSIDAD * llenado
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
        # El mínimo acordado, en el centro de las cavidades (arriba de lo real: peor caso).
        out.append(("lastre", P.LASTRE_MIN_G, centroide(piezas.lastre_cavidades())))
    return out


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


def poligono_apoyo() -> np.ndarray:
    """Lo que toca la mesa: los vértices de la base del dock en z = 0."""
    v, _ = a_malla(piezas.dock_base())
    return _casco_2d(v[np.abs(v[:, 2]) < 1e-6][:, :2])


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
        "vuelco_grados": math.degrees(math.atan2(margen, cm[2])),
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


def empuje_maximo_n(con_lastre: bool = True) -> float:
    """El empujón más grande (en newtons, perpendicular a la pantalla, en el borde de
    arriba) que aguanta sin volcarse hacia atrás: un toque o un deslizamiento del dedo.

    Momentos alrededor del borde trasero del apoyo (y máximo, z = 0): el peso y la
    parte vertical del empujón lo sostienen; la parte horizontal lo vuelca.
    """
    gramos, cm = centro_de_masa(con_lastre)
    peso = gramos / 1000 * 9.81
    y_borde = poligono_apoyo()[:, 1].max()
    m = piezas.marco()
    punto = m.a_dock([0.0, piezas.R, P.PUCK_ESPESOR])[0]
    hacia_atras, hacia_abajo = -m.w[1], m.w[2]      # el empujón va en -w (hacia atrás y abajo)
    sostiene = peso * (y_borde - cm[1])
    por_newton = hacia_atras * punto[2] - hacia_abajo * (y_borde - punto[1])
    return sostiene / por_newton
