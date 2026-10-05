"""Ayudas de geometría sobre manifold3d: cajas, cilindros, el marco del puck y la
conversión a mallas de numpy.

manifold3d garantiza sólidos cerrados y "manifold" después de cada operación
booleana: lo que sale de acá se puede exportar a STL sin reparar.
"""

from __future__ import annotations

import math

import numpy as np
from manifold3d import CrossSection, Manifold

import parametros as P

SEGMENTOS = 96          # círculos grandes (domo, puck, cuna)
SEGMENTOS_CHICOS = 32   # agujeros, imanes, columnas


def caja(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> Manifold:
    lo = np.array([min(x0, x1), min(y0, y1), min(z0, z1)])
    hi = np.array([max(x0, x1), max(y0, y1), max(z0, z1)])
    return Manifold.cube(hi - lo).translate(lo)


def cilindro(r: float, z0: float, z1: float, x: float = 0.0, y: float = 0.0,
             segmentos: int = SEGMENTOS_CHICOS) -> Manifold:
    return Manifold.cylinder(z1 - z0, r, r, segmentos).translate([x, y, z0])


def cilindro_eje(p0, p1, r: float, segmentos: int = SEGMENTOS_CHICOS) -> Manifold:
    """Cilindro entre dos puntos cualesquiera."""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    eje = p1 - p0
    largo = float(np.linalg.norm(eje))
    z = eje / largo
    x, y = _base_ortonormal(z)
    m = np.column_stack([x, y, z, p0])
    return Manifold.cylinder(largo, r, r, segmentos).transform(m)


def _base_ortonormal(z: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    x = np.cross([0.0, 0.0, 1.0], z) if abs(z[2]) < 0.99 else np.array([1.0, 0.0, 0.0])
    x /= np.linalg.norm(x)
    return x, np.cross(z, x)


def cono(apice, direccion, semiangulo: float, largo: float, segmentos: int = 48) -> Manifold:
    """Cono macizo con la punta en ``apice``, abierto ``semiangulo`` grados hacia
    ``direccion`` y de ``largo`` mm (el campo de visión de un sensor)."""
    apice, d = np.asarray(apice, float), np.asarray(direccion, float)
    d = d / np.linalg.norm(d)
    x, y = _base_ortonormal(-d)
    # manifold3d pide el radio de abajo positivo: la base va en la punta lejana y
    # el cilindro sube (hacia -d) hasta cerrarse en el ápice.
    m = np.column_stack([x, y, -d, apice + largo * d])
    radio = largo * math.tan(math.radians(semiangulo))
    return Manifold.cylinder(largo, radio, 0.0, segmentos).transform(m)


def _antihorario(poligono) -> np.ndarray:
    """CrossSection (regla Positive) sólo llena los contornos antihorarios."""
    pts = np.array(poligono, float)
    x, y = pts[:, 0], pts[:, 1]
    area = 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
    return pts if area > 0 else pts[::-1].copy()


def revolucion(perfil: list[tuple[float, float]], segmentos: int = SEGMENTOS) -> Manifold:
    """Sólido de revolución alrededor de z; ``perfil`` son puntos (r, z)."""
    return Manifold.revolve(CrossSection([_antihorario(perfil)]), segmentos)


def prisma_xz(poligono: list[tuple[float, float]], y0: float, y1: float) -> Manifold:
    """Extruye un polígono del plano x-z a lo largo de y, de y0 a y1."""
    # extrude va en z con el dibujo en (x, y); después se cambian y y z (espejo:
    # manifold3d da vuelta las caras solo).
    solido = Manifold.extrude(CrossSection([_antihorario(poligono)]), y1 - y0)
    giro = np.array([[1, 0, 0, 0], [0, 0, 1, y0], [0, 1, 0, 0]], float)  # (x, y, z) -> (x, z, y)
    return solido.transform(giro)


def prisma_yz(poligono: list[tuple[float, float]], x0: float, x1: float) -> Manifold:
    """Extruye un polígono del plano y-z a lo largo de x, de x0 a x1."""
    # extrude va en z con el dibujo en (x, y): (x, y, z) -> (z + x0, x, y) es una
    # rotación, así que las caras quedan bien orientadas.
    solido = Manifold.extrude(CrossSection([_antihorario(poligono)]), x1 - x0)
    giro = np.array([[0, 0, 1, x0], [1, 0, 0, 0], [0, 1, 0, 0]], float)
    return solido.transform(giro)


def casco(puntos) -> Manifold:
    return Manifold.hull_points(np.asarray(puntos, float))


def union(partes) -> Manifold:
    partes = [p for p in partes if p is not None]
    return Manifold.batch_boolean(partes, _union_op()) if len(partes) > 1 else partes[0]


def _union_op():
    from manifold3d import OpType
    return OpType.Add


def esquinas(x0, x1, y0, y1, z0, z1) -> np.ndarray:
    return np.array([[x, y, z] for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)], float)


# ---------------------------------------------------------------------------
# Marco del puck dentro del dock
# ---------------------------------------------------------------------------

R_PUCK = P.CARCASA_DIAMETRO / 2


class MarcoPuck:
    """Lleva coordenadas del puck (a, b, c) a las del dock (x, y, z).

    El puck está reclinado ``INCLINACION`` grados desde la vertical: la pantalla
    mira al usuario y un poco para arriba. ``origen`` es el centro de la cara
    trasera del domo, apoyada en la placa del dock.
    """

    def __init__(self, inclinacion: float = P.INCLINACION):
        t = math.radians(inclinacion)
        self.u = np.array([1.0, 0.0, 0.0])                    # a
        self.v = np.array([0.0, math.sin(t), math.cos(t)])   # b (arriba en la pantalla)
        self.w = np.array([0.0, -math.cos(t), math.sin(t)])  # c (hacia la pantalla)
        e = P.PUCK_ESPESOR
        by = P.PUCK_FRENTE_Y + R_PUCK * math.sin(t) + e * math.cos(t)
        bz = P.PUCK_BAJO_Z + R_PUCK * math.cos(t) - P.DOMO_CHAFLAN * math.sin(t)
        self.origen = np.array([0.0, by, bz])

    @property
    def matriz(self) -> np.ndarray:
        """Matriz 3x4 para ``Manifold.transform``."""
        return np.column_stack([self.u, self.v, self.w, self.origen])

    def a_dock(self, abc) -> np.ndarray:
        abc = np.atleast_2d(np.asarray(abc, float))
        return abc @ np.vstack([self.u, self.v, self.w]) + self.origen

    def a_puck(self, xyz) -> np.ndarray:
        xyz = np.atleast_2d(np.asarray(xyz, float)) - self.origen
        return xyz @ np.column_stack([self.u, self.v, self.w])

    def llevar(self, solido: Manifold) -> Manifold:
        return solido.transform(self.matriz)

    def caja(self, a0, a1, b0, b1, c0, c1) -> Manifold:
        return self.llevar(caja(a0, a1, b0, b1, c0, c1))


# ---------------------------------------------------------------------------
# Mallas
# ---------------------------------------------------------------------------

def a_malla(solido: Manifold):
    """(vértices Nx3, caras Mx3) de numpy."""
    mesh = solido.to_mesh()
    return np.asarray(mesh.vert_properties, float)[:, :3], np.asarray(mesh.tri_verts, np.int64)

