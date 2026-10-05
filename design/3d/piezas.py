"""Las piezas de Clawdin, por código.

Imprimibles:
    domo()            domo trasero del puck (se atornilla a la carcasa -B)
    dock_cuerpo()     Clawd en vóxeles: cuerpo, cuna, pinzas, patas, placa de apoyo
    dock_base()       base del dock: placa de 90 x 70 que cierra por abajo lastre y cables
    prueba_anillo()   anillo con el diámetro de la cuna: ¿entra la -B con 0,3 de juego?
    prueba_postes()   disco con los 3 tornillos, el header, las fichas y los micrófonos
    prueba_cuna()     rebanada de 8 mm de la cuna y las pinzas, a la altura del USB-C
    prueba_imanes_pogo()  alojamientos de imanes (Ø4,0 / 4,2 / 4,4), pogos e inserto

Referencias (no se imprimen; sirven para el conjunto, los renders y los tests):
    carcasa_b(), bateria(), parlante(), imanes_puck(), imanes_dock(),
    pogos_hembra(), pogos_macho(), ojos_pantalla()

Todo se calcula una vez (``functools.cache``): las funciones devuelven siempre el
mismo sólido.
"""

from __future__ import annotations

import functools
import math

import numpy as np
from manifold3d import Manifold

import parametros as P
from geometria import (SEGMENTOS, MarcoPuck, caja, casco, cilindro, esquinas, prisma_xz,
                       revolucion, union)

R = P.CARCASA_DIAMETRO / 2
R_ENCASTRE = R + P.HOLGURA_ENCASTRE          # radio de la cuna y las pinzas
A_PINZA = R_ENCASTRE * math.cos(math.radians(P.PINZA_ABRAZO))   # cara interna de las pinzas
B_MUESCA = R_ENCASTRE * math.sin(math.radians(P.PINZA_MUESCA))
C_FRENTE = P.PUCK_ESPESOR - P.FRENTE_LIBRE
GRANDE = 400.0


@functools.cache
def marco() -> MarcoPuck:
    return MarcoPuck()


# ---------------------------------------------------------------------------
# Domo del puck (coordenadas del puck: x = a, y = b, z = c; se imprime así,
# con la cara trasera en la cama)
# ---------------------------------------------------------------------------

def profundidad_avellanado() -> float:
    """Hasta dónde baja el alojamiento de la cabeza del M2 x 12, desde la cara trasera.

    Debajo de la cabeza queda el "piso" de la columna; el tornillo lo cruza,
    cruza la tapa de la -B (CARCASA_TAPA_A_POSTE) y muerde TORNILLO_ENGANCHE del poste.
    """
    piso = P.TORNILLO_DOMO - P.CARCASA_TAPA_A_POSTE - P.TORNILLO_ENGANCHE
    return P.DOMO_ALTO - piso


def radio_columna() -> float:
    return P.AVELLANADO_M2 / 2 + P.COLUMNA_PARED


def _exterior_domo() -> Manifold:
    h, ch = P.DOMO_ALTO, P.DOMO_CHAFLAN
    return revolucion([(0, 0), (R - ch, 0), (R, ch), (R, h), (0, h)])


def _refuerzo_hacia_la_pared(a: float, b: float, radio: float, c0: float, c1: float) -> Manifold:
    """Cilindro en (a, b) estirado en dirección radial hasta la pared del domo."""
    d = math.hypot(a, b)
    ua, ub = a / d, b / d
    adentro = cilindro(radio, c0, c1, a, b)
    afuera = cilindro(radio, c0, c1, a + ua * 6, b + ub * 6)
    return Manifold.batch_hull([adentro, afuera])


@functools.cache
def domo() -> Manifold:
    h, f, t = P.DOMO_ALTO, P.DOMO_FONDO, P.DOMO_PARED
    exterior = _exterior_domo()
    r_in = R - t
    # Chaflán interior paralelo al de afuera, a "t" de distancia.
    r1 = (R - P.DOMO_CHAFLAN) + f - t * math.sqrt(2)
    interior = revolucion([(0, f), (r1, f), (r_in, f + (r_in - r1)), (r_in, h + 1), (0, h + 1)])
    cuerpo = exterior - interior

    refuerzos = [_refuerzo_hacia_la_pared(a, b, radio_columna(), 0, h) for a, b in P.POSTES]
    if P.MIC_CONDUCTOS:
        refuerzos += [_refuerzo_hacia_la_pared(a, b, P.MIC_TORRE, 0, h) for a, b in P.MICROFONOS]
    cuerpo = cuerpo + (union(refuerzos) ^ exterior)

    agujeros = []
    cb = profundidad_avellanado()
    for a, b in P.POSTES:
        agujeros.append(cilindro(P.AGUJERO_M2 / 2, -1, h + 1, a, b))
        agujeros.append(cilindro(P.AVELLANADO_M2 / 2, -1, cb, a, b))
    d, prof = P.IMAN_ALOJAMIENTO
    for a, b in P.IMANES:
        agujeros.append(cilindro(d / 2, -1, prof, a, b))
    largo, ancho, _ = P.POGO_HEMBRA
    hol = P.POGO_HOLGURA
    for a, b in P.POGOS:
        agujeros.append(caja(a - largo / 2 - hol, a + largo / 2 + hol, b - ancho / 2 - hol,
                             b + ancho / 2 + hol, -1, f + 0.5))
    agujeros += rejilla()
    if P.MIC_CONDUCTOS:
        ancho_c, prof_c = P.MIC_CONDUCTO
        for a, b in P.MICROFONOS:
            angulo = math.degrees(math.atan2(b, a))
            canal = caja(0, 12, -ancho_c / 2, ancho_c / 2, h - prof_c, h + 1).rotate([0, 0, angulo])
            agujeros.append(canal.translate([a, b, 0]))
            agujeros.append(cilindro(1.3, h - prof_c, h + 1, a, b))
    return cuerpo - union(agujeros)


def rejilla() -> list[Manifold]:
    """Agujeros cuadrados (como píxeles) frente a la boca del parlante."""
    ax, by = P.PARLANTE_CENTRO
    zx, zy = P.REJILLA_ZONA
    paso, lado = P.REJILLA_PASO, P.REJILLA_AGUJERO
    nx, ny = int(zx // paso) + 1, int(zy // paso) + 1
    out = []
    for i in range(nx):
        for j in range(ny):
            cx = ax + (i - (nx - 1) / 2) * paso
            cy = by + (j - (ny - 1) / 2) * paso
            out.append(caja(cx - lado / 2, cx + lado / 2, cy - lado / 2, cy + lado / 2, -1, P.DOMO_FONDO + 1))
    return out


# ---------------------------------------------------------------------------
# Dock
# ---------------------------------------------------------------------------

def envolvente_puck(holgura: float = P.HOLGURA_ENCASTRE) -> Manifold:
    """El puck más la holgura, abierto hacia adelante (por donde entra)."""
    return marco().llevar(cilindro(R + holgura, 0, GRANDE, segmentos=2 * SEGMENTOS))


def _pinza(lado: int) -> Manifold:
    """Una pinza: el brazo del sprite que llega al borde de los 16 píxeles y sube al
    costado del puck. La parte de adentro baja hasta la base; la de afuera (lo que
    asoma del cuerpo) tiene abajo un chaflán de ~45° (sin voladizos)."""
    m = marco()
    x_cuerpo = P.CUERPO_ANCHO / 2
    x_borde = P.BASE[0] / 2 - 1.0
    c0, c1 = P.PINZA_ATRAS, C_FRENTE

    def en_x(a0, a1):
        return sorted((lado * a0, lado * a1))

    adentro = m.a_dock(esquinas(*en_x(A_PINZA, x_cuerpo), P.PINZA_ABAJO, P.PINZA_ARRIBA, c0, c1))
    sombra = adentro.copy()
    sombra[:, 2] = 0.0
    pilar = casco(np.vstack([adentro, sombra]))

    # esquinas() recorre x, después b, después c: las de b mínimo son 0, 1, 4 y 5.
    afuera = m.a_dock(esquinas(*en_x(x_cuerpo - 0.01, x_borde), P.PINZA_BRAZO, P.PINZA_ARRIBA, c0, c1))
    chaflan = afuera[[0, 1, 4, 5]].copy()
    chaflan[:, 0] = lado * x_cuerpo
    chaflan[:, 2] -= x_borde - x_cuerpo
    brazo = casco(np.vstack([afuera, chaflan]))

    # La "V" de arriba separa el dedo de adentro (el que abraza) del de afuera.
    centro = (A_PINZA + x_borde) / 2 + 1.0
    ancho_v, hondo_v = P.PINZA_V
    v_pts = []
    for c in (c0 - 1, c1 + 1):
        v_pts += [(lado * centro, P.PINZA_ARRIBA - hondo_v, c),
                  (lado * (centro - ancho_v / 2), P.PINZA_ARRIBA + 1, c),
                  (lado * (centro + ancho_v / 2), P.PINZA_ARRIBA + 1, c)]
    return (pilar + brazo) - casco(m.a_dock(v_pts))


def _recorte_usb(lado: int) -> Manifold:
    """Rebaje en la cara interna de la pinza frente al USB-C (y frente a la ranura TF,
    del otro lado): la pinza no apoya sobre el conector."""
    c_usb = P.PUCK_ESPESOR - P.USB_DESDE_FRENTE
    a0, a1 = sorted((lado * (A_PINZA - 1.0), lado * (R_ENCASTRE + P.PINZA_REBAJE)))
    return marco().caja(a0, a1, -B_MUESCA, B_MUESCA, c_usb - 7.0, GRANDE)


def _base() -> Manifold:
    ancho, fondo, alto = P.BASE
    base = caja(-ancho / 2, ancho / 2, 0, fondo, 0, alto)
    px = P.PIXEL
    for sx in (-1, 1):            # esquinas "pixeladas"
        for y0 in (-1, fondo - px):
            x0 = sx * ancho / 2
            base -= caja(x0 - sx * px, x0 + sx, y0, y0 + px + 1, -1, alto + 1)
    return base


def _patas() -> list[Manifold]:
    ancho, adelante, alto = P.PATA
    return [caja(x - ancho / 2, x + ancho / 2, 0, adelante + 12, P.BASE[2], alto) for x in P.PATAS_X]


def pogo_y_cables_dock() -> tuple[list[Manifold], Manifold]:
    """Alojamientos de los pogo macho y la cavidad de cables detrás (marco del puck)."""
    largo, ancho, alto = P.POGO_MACHO
    hol = P.POGO_HOLGURA
    bolsillos = [caja(a - largo / 2 - hol, a + largo / 2 + hol, b - ancho / 2 - hol, b + ancho / 2 + hol,
                      -alto, 1) for a, b in P.POGOS]
    bs = [b for _, b in P.POGOS]
    cables = caja(-3.5, 3.5, min(bs) - ancho / 2 - hol, max(bs) + ancho / 2 + hol, -12.0, -alto + 0.01)
    return bolsillos, cables


def _placa_de_apoyo() -> list[Manifold]:
    """Lo que se cava en la placa donde se apoya el domo (marco del puck)."""
    m = marco()
    out = []
    d, prof = P.IMAN_ALOJAMIENTO
    for a, b in P.IMANES:
        out.append(m.llevar(cilindro(d / 2, -prof, 1, a, b)))
    bolsillos, cables = pogo_y_cables_dock()
    out += [m.llevar(s) for s in bolsillos] + [m.llevar(cables)]
    # Rebaje bajo la rejilla y canaleta hacia arriba: el parlante suena aunque el
    # domo esté apoyado.
    ax, by = P.PARLANTE_CENTRO
    zx, zy = P.REJILLA_ZONA
    hueco = P.SONIDO_HUECO
    out.append(m.caja(ax - zx / 2 - 1, ax + zx / 2 + 1, by - zy / 2 - 1, by + zy / 2 + 1, -hueco, 1))
    out.append(m.caja(ax - P.SONIDO_CANAL / 2, ax + P.SONIDO_CANAL / 2, by, 80, -hueco, 1))
    return out


def _abajo() -> dict[str, Manifold]:
    """Todo lo que se cava desde abajo del cuerpo (abierto a la cama; lo cierra la
    base): VL53L0X, canal, pozo de cables hasta los pogos, lastre, USB-C e insertos."""
    m = marco()
    t = P.BASE[2]
    fondo = P.BASE[1]

    frente = P.PATA[1] + P.PARED_FRENTE
    ancho_vl, alto_vl, pcb = P.VL53_PLACA
    fondo_vl = pcb + P.VL53_COMPONENTES + 3.0          # 3 mm atrás para los cables soldados
    vl53 = caja(-ancho_vl / 2 - 0.4, ancho_vl / 2 + 0.4, frente, frente + fondo_vl,
                t - 0.1, t + 0.2 + alto_vl + 0.4)
    zc = t + 0.2 + P.VL53_SENSOR_ALTURA
    vx, vz = P.VENTANA_VL53
    ventana = caja(-vx / 2, vx / 2, -1, frente + 0.1, zc - vz / 2, zc + vz / 2)

    ancho_u, fondo_u, pcb_u = P.USBC_PLACA
    y_usb1 = fondo - P.PARED_ATRAS
    y_usb0 = y_usb1 - fondo_u - 0.4
    usb = caja(-ancho_u / 2 - 0.4, ancho_u / 2 + 0.4, y_usb0, y_usb1, t - 0.1, t + pcb_u + P.USBC_BOCA[1] + 1.0)
    zb = t + pcb_u + P.USBC_BOCA_ALTURA
    bx, bz = P.USBC_BOCA
    boca = caja(-bx / 2 - 0.4, bx / 2 + 0.4, y_usb1 - 0.5, fondo + 1, zb - bz / 2 - 0.4, zb + bz / 2 + 0.4)

    cx, cz = P.CANAL
    canal = caja(-cx / 2, cx / 2, frente + fondo_vl - 0.5, y_usb0 + 0.5, t - 0.1, t + cz)

    _, cables = pogo_y_cables_dock()
    pts = m.a_dock(esquinas(*_limites(cables)))
    pozo = casco(np.vstack([pts, esquinas(-cx / 2, cx / 2, pts[:, 1].min(), pts[:, 1].max(), t - 0.1, t + cz)]))

    lastre = lastre_cavidades()
    insertos = union([cilindro(P.INSERTO[0] / 2, t - 0.1, t + profundidad_inserto(), x, y) for x, y in P.BASE_TORNILLOS])
    return {"vl53": vl53, "ventana": ventana, "usb": usb, "boca": boca,
            "canal": canal, "pozo": pozo, "lastre": lastre, "insertos": insertos}


def _limites(solido: Manifold):
    x0, y0, z0, x1, y1, z1 = solido.bounding_box()
    return x0, x1, y0, y1, z0, z1


def profundidad_inserto() -> float:
    """El agujero del inserto, con lugar abajo para la punta del M2 x 6."""
    asoma = P.TORNILLO_BASE - (P.BASE[2] - P.TORNILLO_CABEZA[1] - 0.1)
    return max(P.INSERTO[1], asoma + 1.0)


@functools.cache
def lastre_cavidades() -> Manifold:
    """Dos cavidades a los costados del canal, con techo a 45° (sin soportes) y
    recortadas por detrás de la placa de apoyo."""
    t = P.BASE[2]
    x0, x1 = P.LASTRE_X
    alto = P.LASTRE_ALTO
    pico = alto + (x1 - x0) / 2
    perfil = [(x0, t - 0.1), (x1, t - 0.1), (x1, alto), ((x0 + x1) / 2, pico), (x0, alto)]
    lados = [prisma_xz(perfil, *P.LASTRE_Y), prisma_xz([(-x, z) for x, z in perfil], *P.LASTRE_Y)]
    recorte = marco().caja(-GRANDE, GRANDE, -GRANDE, GRANDE, -P.PLACA_ESPESOR, GRANDE)
    return union(lados) - recorte


def lastre_gramos() -> float:
    return lastre_cavidades().volume() / 1000 * P.LASTRE_DENSIDAD * P.LASTRE_LLENADO


@functools.cache
def dock_cuerpo() -> Manifold:
    """El cuerpo del dock en su lugar del conjunto (apoyado sobre la base, z = BASE[2])."""
    m = marco()
    ancho, fondo, t = P.BASE
    sobre_placa = m.caja(-GRANDE, GRANDE, -GRANDE, GRANDE, 0, GRANDE)
    cuerpo = caja(-P.CUERPO_ANCHO / 2, P.CUERPO_ANCHO / 2, 0, fondo, 0, P.CUERPO_ALTO) - sobre_placa
    cuna = caja(-A_PINZA, A_PINZA, P.PATA[1], fondo, 0, m.origen[2])
    positivo = union([cuerpo, cuna, _pinza(1), _pinza(-1)])

    alivio = envolvente_puck(P.HOLGURA_ENCASTRE + P.ALIVIO) ^ union(
        [caja(P.CUNA_ANCHO, A_PINZA, -GRANDE, GRANDE, -GRANDE, GRANDE),
         caja(-A_PINZA, -P.CUNA_ANCHO, -GRANDE, GRANDE, -GRANDE, GRANDE)])
    delante = m.caja(-GRANDE, GRANDE, -GRANDE, GRANDE, C_FRENTE, GRANDE)
    debajo = caja(-GRANDE, GRANDE, -GRANDE, GRANDE, -GRANDE, t)
    cortes = [envolvente_puck(), alivio, delante, debajo, _recorte_usb(1), _recorte_usb(-1)] + _placa_de_apoyo()
    dock = positivo - union(cortes)

    dock = union([dock] + _patas())
    return dock - union(list(_abajo().values()))


def dock_cuerpo_para_imprimir() -> Manifold:
    return dock_cuerpo().translate([0, 0, -P.BASE[2]])


@functools.cache
def dock_base() -> Manifold:
    base = _base()
    for x, y in P.BASE_TORNILLOS:
        base -= cilindro(P.AGUJERO_M2 / 2, -1, P.BASE[2] + 1, x, y)
        base -= cilindro(P.AVELLANADO_M2 / 2, -1, P.TORNILLO_CABEZA[1] + 0.1, x, y)
    return base


# ---------------------------------------------------------------------------
# Piezas de prueba
# ---------------------------------------------------------------------------

@functools.cache
def prueba_anillo() -> Manifold:
    alto = 6.0
    anillo = cilindro(R_ENCASTRE + 2.0, 0, alto, segmentos=2 * SEGMENTOS) - \
        cilindro(R_ENCASTRE, -1, alto + 1, segmentos=2 * SEGMENTOS)
    # Una pestaña para sacarlo con la uña.
    return anillo + caja(R_ENCASTRE + 1.0, R_ENCASTRE + 6.0, -3, 3, 0, 1.2)


@functools.cache
def prueba_postes() -> Manifold:
    """Disco con la cara del borde del domo: apoyado en la tapa de la -B, los tornillos
    tienen que caer en los postes, y las ventanas sobre el header, las fichas y los
    micrófonos."""
    esp = 2.4
    disco = cilindro(R, 0, esp, segmentos=2 * SEGMENTOS)
    huecos = [cilindro(P.AGUJERO_M2 / 2, -1, esp + 1, a, b) for a, b in P.POSTES]
    medio = len(P.HEADER_PINES) * P.HEADER_PASO / 2
    huecos.append(caja(-medio - 0.6, medio + 0.6, P.HEADER_B - 1.9, P.HEADER_B + 1.9, -1, esp + 1))
    for a, b in (P.CONECTOR_BAT, P.CONECTOR_SPK):
        huecos.append(caja(a - 3.5, a + 3.5, b - 2.5, b + 2.5, -1, esp + 1))
    huecos += [cilindro(1.3, -1, esp + 1, a, b) for a, b in P.MICROFONOS]
    # Muesca arriba (b+) para orientarlo.
    huecos.append(casco([(-2.5, R + 0.1, -1), (2.5, R + 0.1, -1), (0, R - 3.5, -1),
                         (-2.5, R + 0.1, esp + 1), (2.5, R + 0.1, esp + 1), (0, R - 3.5, esp + 1)]))
    return disco - union(huecos)


@functools.cache
def prueba_cuna() -> Manifold:
    """Rebanada del dock de c = DOMO_ALTO a c = DOMO_ALTO + 8 (la parte de la -B, con
    el USB-C), llevada al marco del puck: se imprime acostada sobre la cara del corte."""
    m = marco()
    c0, c1 = P.DOMO_ALTO, P.DOMO_ALTO + 8.0
    trozo = dock_cuerpo() ^ m.llevar(cilindro(R + 13.0, c0, c1, segmentos=2 * SEGMENTOS))
    inversa = np.column_stack([np.vstack([m.u, m.v, m.w]), -np.vstack([m.u, m.v, m.w]) @ m.origen])
    trozo = trozo.transform(inversa).translate([0, 0, -c0])
    # Un marco abajo une la cuna con las dos pinzas.
    aro = (cilindro(R + 13.0, 0, 2.0, segmentos=2 * SEGMENTOS) - cilindro(R + 6.0, -1, 3, segmentos=2 * SEGMENTOS)) \
        ^ caja(-GRANDE, GRANDE, -GRANDE, 4.0, -1, 3)
    # Se queda con la pieza grande (el corte deja astillas sueltas de la base).
    return max((trozo + aro).decompose(), key=lambda s: s.volume())


@functools.cache
def prueba_imanes_pogo() -> Manifold:
    bloque = caja(0, 52, 0, 26, 0, 6.0)
    huecos = []
    prof = P.IMAN_ALOJAMIENTO[1]
    for i, d in enumerate((4.0, P.IMAN_ALOJAMIENTO[0], 4.4)):
        x = 7 + i * 8
        huecos.append(cilindro(d / 2, 6.0 - prof, 7, x, 20))
        for k in range(i + 1):    # 1, 2 y 3 marquitas: 4,0 / 4,2 / 4,4
            huecos.append(caja(x - 2.6 + k * 2.0, x - 1.6 + k * 2.0, 25.2, 27, 5.4, 7))
    hol = P.POGO_HOLGURA
    for (largo, ancho, alto), y in ((P.POGO_MACHO, 5.0), (P.POGO_HEMBRA, 12.5)):
        huecos.append(caja(4, 4 + largo + 2 * hol, y - ancho / 2 - hol, y + ancho / 2 + hol, 6.0 - alto, 7))
    huecos.append(cilindro(P.INSERTO[0] / 2, 6.0 - P.INSERTO[1], 7, 34, 6))
    huecos.append(cilindro(P.AGUJERO_M2 / 2, -1, 7, 44, 6))
    huecos.append(cilindro(P.AVELLANADO_M2 / 2, 6.0 - P.TORNILLO_CABEZA[1] - 0.1, 7, 44, 6))
    return bloque - union(huecos)


# ---------------------------------------------------------------------------
# Referencias (marco del puck)
# ---------------------------------------------------------------------------

@functools.cache
def botones() -> Manifold:
    """Los botones PWR y BOOT de la -B: asoman 0,8 del costado, a mitad de la -B (MEDIR)."""
    out = []
    for ang in (P.BOTON_PWR_ANGULO, P.BOTON_BOOT_ANGULO):
        t = math.radians(ang)
        radial = np.array([math.cos(t), math.sin(t), 0.0])
        tangente = np.array([-radial[1], radial[0], 0.0])
        mat = np.column_stack([tangente, np.cross(radial, tangente), radial,
                               (R - 0.5) * radial + np.array([0, 0, P.DOMO_ALTO + 6.0])])
        out.append(cilindro(1.6, 0, 1.3, segmentos=24).transform(mat))
    return union(out)


@functools.cache
def carcasa_b() -> Manifold:
    h = P.DOMO_ALTO
    cuerpo = cilindro(R, h, h + P.CARCASA_CUERPO_ESPESOR, segmentos=2 * SEGMENTOS)
    frente = cilindro(P.VIDRIO_DIAMETRO / 2, h + P.CARCASA_CUERPO_ESPESOR, h + P.CARCASA_ESPESOR,
                      segmentos=2 * SEGMENTOS)
    return union([cuerpo, frente, botones()])


@functools.cache
def ojos_pantalla() -> Manifold:
    """Los ojos de Clawdin dibujados en la pantalla (sólo para los renders)."""
    c = P.PUCK_ESPESOR
    return caja(-11, -5, -6, 8, c, c + 0.05) + caja(5, 11, -6, 8, c, c + 0.05)


def _c_parlante() -> tuple[float, float]:
    return P.DOMO_FONDO, P.DOMO_FONDO + P.PARLANTE[2]


def _c_bateria(espesor: float = P.BATERIA[2]) -> tuple[float, float]:
    c0 = P.DOMO_FONDO + P.PARLANTE[2] + 0.3
    return c0, c0 + espesor


@functools.cache
def parlante() -> Manifold:
    ancho, alto, _ = P.PARLANTE
    a, b = P.PARLANTE_CENTRO
    return caja(a - ancho / 2, a + ancho / 2, b - alto / 2, b + alto / 2, *_c_parlante())


@functools.cache
def bateria(espesor: float = P.BATERIA[2]) -> Manifold:
    ancho, alto, _ = P.BATERIA
    a, b = P.BATERIA_CENTRO
    c0, c1 = _c_bateria(espesor)
    return caja(-ancho / 2, ancho / 2, -alto / 2, alto / 2, c0, c1).rotate([0, 0, P.BATERIA_GIRO]).translate([a, b, 0])


@functools.cache
def imanes_puck() -> Manifold:
    d, alto = P.IMAN
    prof = P.IMAN_ALOJAMIENTO[1]
    return union([cilindro(d / 2, prof - alto, prof, a, b) for a, b in P.IMANES])


@functools.cache
def imanes_dock() -> Manifold:
    """En el marco del puck (lado del dock: c negativo)."""
    d, alto = P.IMAN
    prof = P.IMAN_ALOJAMIENTO[1]
    return union([cilindro(d / 2, -prof, -prof + alto, a, b) for a, b in P.IMANES])


@functools.cache
def pogos_hembra() -> Manifold:
    largo, ancho, alto = P.POGO_HEMBRA
    return union([caja(a - largo / 2, a + largo / 2, b - ancho / 2, b + ancho / 2, 0, alto) for a, b in P.POGOS])


@functools.cache
def pogos_macho() -> Manifold:
    """El cuerpo plástico, a ras de la placa; los resortes (POGO_RECORRIDO) no se dibujan."""
    largo, ancho, alto = P.POGO_MACHO
    return union([caja(a - largo / 2, a + largo / 2, b - ancho / 2, b + ancho / 2, -alto, 0) for a, b in P.POGOS])


# ---------------------------------------------------------------------------
# Catálogo
# ---------------------------------------------------------------------------

CORAL = (0xD9, 0x77, 0x57)

IMPRIMIBLES = {
    # nombre: (función, cómo se imprime)
    "puck_domo": (domo, "cara trasera en la cama (la de los imanes)"),
    "dock_cuerpo": (dock_cuerpo_para_imprimir, "parado, con lo de abajo (lastre, canal) en la cama"),
    "dock_base": (dock_base, "acostada; los avellanados para abajo"),
    "prueba_anillo": (prueba_anillo, "acostado"),
    "prueba_postes": (prueba_postes, "acostado"),
    "prueba_cuna": (prueba_cuna, "cara del corte en la cama"),
    "prueba_imanes_pogo": (prueba_imanes_pogo, "acostada, alojamientos para arriba"),
}


def conjunto() -> dict[str, tuple[Manifold, tuple[int, int, int], str]]:
    """El puck armado y apoyado en el dock, en coordenadas del dock.

    nombre -> (sólido, color, material). Material: "pla", "puck" (carcasa y placa),
    "bateria", "parlante", "iman", "pogo".
    """
    m = marco()
    return {
        "dock_cuerpo": (dock_cuerpo(), CORAL, "pla"),
        "dock_base": (dock_base(), CORAL, "pla"),
        "puck_domo": (m.llevar(domo()), (0xE8, 0x8F, 0x70), "pla"),
        "carcasa_b": (m.llevar(carcasa_b()), (0x22, 0x22, 0x24), "puck"),
        "bateria": (m.llevar(bateria()), (0x9A, 0xA6, 0xB2), "bateria"),
        "parlante": (m.llevar(parlante()), (0x44, 0x44, 0x48), "parlante"),
        "imanes_puck": (m.llevar(imanes_puck()), (0xB8, 0xB8, 0xC0), "iman"),
        "imanes_dock": (m.llevar(imanes_dock()), (0xB8, 0xB8, 0xC0), "iman"),
        "pogos_hembra": (m.llevar(pogos_hembra()), (0xC9, 0xA2, 0x27), "pogo"),
        "pogos_macho": (m.llevar(pogos_macho()), (0xC9, 0xA2, 0x27), "pogo"),
    }
