"""Las piezas de Clawdin, por código.

Imprimibles:
    domo()            domo trasero del puck (se atornilla a la carcasa -B)
    dock_cuerpo()     Clawd en vóxeles: cuerpo, cuna, pinzas, patas, placa de apoyo
    dock_base()       base del dock: placa de 90 x 70 que cierra por abajo lastre y cables
    prueba_anillo()   anillo con el diámetro de la cuna: ¿entran la -B y el domo con 0,3 de juego?
    prueba_postes()   disco con los 3 tornillos, el header, las fichas y los micrófonos
    prueba_pinzas()   rebanada horizontal del dock a la altura del USB-C, parada como el dock
    prueba_placa()    trozo del dock con la cuna, la ranura de la chaveta, dos imanes y los pogos
    prueba_imanes_pogo()  alojamientos de imanes (Ø4,0 / 4,2 / 4,4), pogos, inserto y M2

Referencias (no se imprimen; sirven para el conjunto, los renders y los tests):
    carcasa_b(), bateria(), parlante(), imanes_puck(), imanes_dock(),
    pogos_hembra(), pogos_macho(), fichas(), patitas(), ojos_pantalla()

Todo se calcula una vez (``functools.cache``): las funciones devuelven siempre el
mismo sólido. Las del dock dependen del estilo (``P.ESTILO``, ver ``con_estilo``)
y guardan uno por estilo.
"""

from __future__ import annotations

import contextlib
import functools
import math

import numpy as np
from manifold3d import Manifold

import parametros as P
from geometria import (SEGMENTOS, MarcoPuck, caja, casco, cilindro, esquinas, prisma_xz,
                       prisma_yz, revolucion, union)

R = P.CARCASA_DIAMETRO / 2
R_DOMO = R - P.DOMO_ACHIQUE
R_ENCASTRE = R + P.HOLGURA_ENCASTRE          # radio de la cuna y las pinzas
A_PINZA = R_ENCASTRE * math.cos(math.radians(P.PINZA_ABRAZO))   # cara interna de las pinzas
B_MUESCA = R_ENCASTRE * math.sin(math.radians(P.PINZA_MUESCA))
C_FRENTE = P.PUCK_ESPESOR - P.FRENTE_LIBRE
GRANDE = 400.0


@functools.cache
def marco() -> MarcoPuck:
    return MarcoPuck()


def por_estilo(funcion):
    """Como ``functools.cache``, pero guarda un resultado por estilo (``P.ESTILO``):
    lo que depende de cómo se ve el dock se calcula una vez por variante."""
    guardado: dict = {}

    @functools.wraps(funcion)
    def envoltura(*args):
        clave = (P.ESTILO, *args)
        if clave not in guardado:
            guardado[clave] = funcion(*args)
        return guardado[clave]
    return envoltura


@contextlib.contextmanager
def con_estilo(estilo: str):
    """Todo lo que se calcule adentro usa ese estilo del dock; después vuelve al de antes."""
    if estilo not in P.ESTILOS:
        raise ValueError(f"estilo '{estilo}': tiene que ser uno de {P.ESTILOS}")
    anterior = P.ESTILO
    P.ESTILO = estilo
    try:
        yield
    finally:
        P.ESTILO = anterior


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
    exterior = revolucion([(0, 0), (R_DOMO - ch, 0), (R_DOMO, ch), (R_DOMO, h), (0, h)])
    # Alrededor de cada tornillo la pared baja vertical hasta la cama: el chaflán
    # cortaría el alojamiento de la cabeza. El radio deja PARED_MIN medida en
    # perpendicular al chaflán donde éste arranca.
    entero = revolucion([(0, 0), (R_DOMO, 0), (R_DOMO, ch), (0, ch)])
    radio = P.AVELLANADO_M2 / 2 + P.PARED_MIN / math.cos(math.radians(45)) + 0.4
    rellenos = union([cilindro(radio, 0, ch, a, b) for a, b in P.POSTES]) ^ entero
    return union([exterior, rellenos, chaveta()])


def chaveta() -> Manifold:
    """El diente de las 6 (marco del puck): entra en la ranura de la cuna. Abajo
    (hacia la cama) tiene una rampa a 45°, sin voladizo."""
    ancho, asoma, _ = P.CHAVETA
    h, ch = P.DOMO_ALTO, P.DOMO_CHAFLAN
    r0, r1 = R_DOMO - 1.0, R + asoma
    perfil = [(r0, ch), (r1, ch + (r1 - r0)), (r1, h), (r0, h)]      # (radio, c)
    return casco([(a, -r, c) for a in (-ancho / 2, ancho / 2) for r, c in perfil])


def ranura_chaveta() -> Manifold:
    """La ranura de la cuna (marco del puck), abierta hacia el puck y hacia adelante:
    el puck entra o sale desde arriba, volcándolo o tirando de frente."""
    ancho, asoma, juego = P.CHAVETA
    return caja(-ancho / 2 - juego, ancho / 2 + juego, -(R + asoma + juego), -R + 1.0, 0.0, GRANDE)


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
    r_in = R_DOMO - t
    # Chaflán interior paralelo al de afuera, a "t" de distancia.
    r1 = (R_DOMO - P.DOMO_CHAFLAN) + f - t * math.sqrt(2)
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
    # Imanes: el alojamiento abre hacia adentro y deja piel hacia la espalda. Se
    # pegan desde adentro y la atracción del dock los aprieta contra la piel (no
    # los puede arrancar); además se imprime sin puentes.
    d, prof = P.IMAN_ALOJAMIENTO
    for a, b in P.IMANES:
        agujeros.append(cilindro(d / 2, f - prof, f + 1, a, b))
    # Pogos hembra: pasantes, con un chaflán en la boca (la que toca la cama).
    largo, ancho, _ = P.POGO_HEMBRA
    hol, e = P.POGO_HOLGURA, P.POGO_BOCA
    for a, b in P.POGOS:
        a0, a1, b0, b1 = a - largo / 2 - hol, a + largo / 2 + hol, b - ancho / 2 - hol, b + ancho / 2 + hol
        agujeros.append(caja(a0, a1, b0, b1, -1, f + 0.5))
        agujeros.append(casco(np.vstack([esquinas(a0 - e, a1 + e, b0 - e, b1 + e, -1, 0),
                                         esquinas(a0, a1, b0, b1, e, e)])))
    agujeros.append(marca_vbus(-1, P.MARCA_VBUS[1]))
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


def contacto_vbus() -> tuple[float, float]:
    """Dónde va el pin VBUS (marco del puck): par de abajo, a la izquierda mirando de frente."""
    a, b = min(P.POGOS, key=lambda p: p[1])
    return a - P.HEADER_PASO / 2, b


def marca_vbus(c0: float, c1: float) -> Manifold:
    """Un píxel hundido al costado del pogo, del lado del contacto VBUS."""
    a, b = contacto_vbus()
    lado = P.MARCA_VBUS[0]
    borde = a + P.HEADER_PASO / 2 - P.POGO_HEMBRA[0] / 2 - P.POGO_HOLGURA - P.POGO_BOCA
    x = borde - 1.2 - lado / 2
    return caja(x - lado / 2, x + lado / 2, b - lado / 2, b + lado / 2, c0, c1)


# ---------------------------------------------------------------------------
# Dock
# ---------------------------------------------------------------------------

def envolvente_puck(holgura: float = P.HOLGURA_ENCASTRE, abierta: bool = True) -> Manifold:
    """El puck más la holgura, abierto hacia adelante. ``abierta``: además barrido
    hacia arriba (+b), así arriba del diámetro horizontal las pinzas son paredes
    rectas y el puck sale volcándolo o deslizándolo, no sólo tirando de frente."""
    cil = cilindro(R + holgura, 0, GRANDE, segmentos=2 * SEGMENTOS)
    if abierta:
        cil = Manifold.batch_hull([cil, cil.translate([0, GRANDE, 0])])
    return marco().llevar(cil)


def _pilar(lado: int) -> Manifold:
    """La parte de adentro de una pinza, la que abraza el puck: de la cara interna
    (A_PINZA) al costado del cuerpo, bajando hasta la base."""
    m = marco()
    x0, x1 = sorted((lado * A_PINZA, lado * P.CUERPO_ANCHO / 2))
    adentro = m.a_dock(esquinas(x0, x1, P.PINZA_ABAJO, P.PINZA_ARRIBA, P.PINZA_ATRAS, C_FRENTE))
    sombra = adentro.copy()
    sombra[:, 2] = 0.0
    return casco(np.vstack([adentro, sombra]))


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

    pilar = _pilar(lado)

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
    for esquina in _esquinas_base(-1, alto + 1):      # esquinas "pixeladas"
        base -= esquina
    return base


def _esquinas_base(z0: float, z1: float) -> list[Manifold]:
    ancho, fondo, _ = P.BASE
    px = P.PIXEL
    return [caja(sx * ancho / 2 - sx * px, sx * ancho / 2 + sx, y0, y0 + px + 1, z0, z1)
            for sx in (-1, 1) for y0 in (-1, fondo - px)]


def _esquinas_de_atras() -> Manifold:
    """Las esquinas de atrás que le faltan a la base, de abajo hasta arriba: el
    cuerpo de una variante ancha no queda volando sobre ellas."""
    return union([e for e in _esquinas_base(-GRANDE, GRANDE) if e.bounding_box()[1] > 0])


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
        out.append(m.llevar(cilindro(d / 2, -(prof + P.IMAN_DOCK_HUNDIDO), 1, a, b)))
    bolsillos, cables = pogo_y_cables_dock()
    out += [m.llevar(s) for s in bolsillos] + [m.llevar(cables)]
    out.append(m.llevar(marca_vbus(-P.MARCA_VBUS[1], 1)))
    out.append(m.llevar(ranura_chaveta()))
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

    # VL53L0X: el módulo parado detrás de la pared del frente, inclinado
    # VL53_INCLINACION hacia atrás (mira para arriba). El bolsillo es el módulo
    # estirado hasta la cama: sin voladizos salvo el techo.
    modulo = vl53_marco()
    ancho_vl, alto_vl, _ = P.VL53_PLACA
    caja_mod = esquinas(-ancho_vl / 2 - 0.4, ancho_vl / 2 + 0.4, 0, alto_vl + 0.4, 0, _vl53_fondo())
    pts = caja_mod @ modulo[:, :3].T + modulo[:, 3]
    sombra = pts.copy()
    sombra[:, 2] = t - 0.1
    vl53 = casco(np.vstack([pts, sombra]))
    ventana = ventana_vl53()

    ancho_u, fondo_u, pcb_u = P.USBC_PLACA
    y_usb1 = usb_frente_y()
    y_usb0 = y_usb1 - fondo_u - 0.4
    usb = caja(-ancho_u / 2 - 0.4, ancho_u / 2 + 0.4, y_usb0, y_usb1, t - 0.1, t + pcb_u + P.USBC_BOCA[1] + 1.0)
    zb = usb_boca_z()
    bx, bz = P.USBC_BOCA
    boca = caja(-bx / 2 - 0.4, bx / 2 + 0.4, y_usb1 - 0.5, fondo + 1, zb - bz / 2 - 0.4, zb + bz / 2 + 0.4)
    # Rebaje para el sobremoldeado del cable: llega a USBC_SOBREMOLDEADO_HASTA del
    # frente del receptáculo, así el enchufe entra entero.
    sx, sz = P.USBC_SOBREMOLDEADO
    sobre = caja(-sx / 2 - 0.4, sx / 2 + 0.4, y_usb1 + P.USBC_SOBREMOLDEADO_HASTA, fondo + 1,
                 t - 0.1, zb + sz / 2 + 0.5)

    cx, cz = P.CANAL
    canal = caja(-cx / 2, cx / 2, vl53.bounding_box()[4] - 0.5, y_usb0 + 0.5, t - 0.1, t + cz)

    _, cables = pogo_y_cables_dock()
    pts = m.a_dock(esquinas(*_limites(cables)))
    pozo = casco(np.vstack([pts, esquinas(-cx / 2, cx / 2, pts[:, 1].min(), pts[:, 1].max(), t - 0.1, t + cz)]))

    lastre = lastre_cavidades()
    insertos = union([cilindro(P.INSERTO[0] / 2, t - 0.1, t + profundidad_inserto(), x, y) for x, y in P.BASE_TORNILLOS])
    return {"vl53": vl53, "ventana": ventana, "usb": usb, "boca": boca, "sobremoldeado": sobre,
            "canal": canal, "pozo": pozo, "lastre": lastre, "insertos": insertos}


def _vl53_fondo() -> float:
    """Lo que ocupa el módulo de adelante para atrás: componentes, PCB y 3 mm de cables."""
    return P.VL53_COMPONENTES + P.VL53_PLACA[2] + 3.0


def sensor_atras(estilo: str | None = None) -> float:
    """Cuánto más atrás que en el dock de hoy va el VL53L0X (mm): un píxel en los
    estilos con "sensor_atras", así el medio entre las patas puede ser hueco."""
    estilo = P.ESTILO if estilo is None else estilo
    datos = P.CLAWD_ESTILOS.get(estilo, {})
    return float(datos["pixel"]) if datos.get("sensor_atras") else 0.0


def vl53_marco() -> np.ndarray:
    """Matriz 3x4 del módulo VL53L0X en el dock. Ejes del módulo: x a lo ancho, s
    hacia arriba sobre el PCB, q hacia atrás desde el frente de los componentes.
    Su esquina de abajo y adelante está contra la pared del frente; la de abajo y
    atrás, 0,2 arriba de la base. Depende del estilo (``sensor_atras``)."""
    th = math.radians(P.VL53_INCLINACION)
    arriba = np.array([0.0, math.sin(th), math.cos(th)])
    atras = np.array([0.0, math.cos(th), -math.sin(th)])
    frente = P.PATA[1] + P.PARED_FRENTE + sensor_atras()
    origen = np.array([0.0, frente, P.BASE[2] + 0.2 + _vl53_fondo() * math.sin(th)])
    return np.column_stack([[1.0, 0.0, 0.0], arriba, atras, origen])


def vl53_sensor() -> tuple[np.ndarray, np.ndarray]:
    """(posición, dirección en que mira) del sensor, en el dock."""
    m = vl53_marco()
    q = P.VL53_COMPONENTES - 1.0          # el chip (1 mm) sobre la cara del PCB
    pos = m[:, 3] + P.VL53_SENSOR_ALTURA * m[:, 1] + q * m[:, 2]
    return pos, -m[:, 2]


def ventana_vl53() -> Manifold:
    """Ventana cuadrada (un píxel) que se abre con el cono del sensor más 1,5°."""
    pos, d = vl53_sensor()
    m = vl53_marco()
    ex, es = m[:, 0], m[:, 1]
    # Con el sensor un píxel atrás, adelante está el hueco del medio: 10 mm le
    # alcanzan al cono y no muerde tanto el techo del hueco (sería un voladizo).
    largo = 10.0 if sensor_atras() else 20.0
    abre = math.tan(math.radians(P.VL53_CONO / 2 + 1.5))
    pts = []
    for dist, lado in ((0.0, P.VENTANA_VL53), (largo, P.VENTANA_VL53 + 2 * largo * abre)):
        for sx in (-1, 1):
            for sy in (-1, 1):
                pts.append(pos + dist * d + (sx * ex + sy * es) * lado / 2)
    return casco(pts)


def usb_frente_y() -> float:
    """y del frente del receptáculo (y de la plaquita) del USB-C del dock."""
    return P.BASE[1] - P.PARED_ATRAS


def usb_boca_z() -> float:
    return P.BASE[2] + P.USBC_PLACA[2] + P.USBC_BOCA_ALTURA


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


@por_estilo
def dock_cuerpo() -> Manifold:
    """El cuerpo del dock en su lugar del conjunto (apoyado sobre la base, z = BASE[2]).

    Primero el volumen de afuera, que depende del estilo; después se cava lo
    mecánico, igual en todos: el lugar del puck, la placa de apoyo y lo de abajo."""
    m = marco()
    ancho, fondo, t = P.BASE
    sobre_placa = m.caja(-GRANDE, GRANDE, -GRANDE, GRANDE, 0, GRANDE)
    cuerpo = caja(-P.CUERPO_ANCHO / 2, P.CUERPO_ANCHO / 2, 0, fondo, 0, P.CUERPO_ALTO) - sobre_placa
    cuna = caja(-A_PINZA, A_PINZA, P.PATA[1], fondo, 0, m.origen[2])
    if P.ESTILO == "actual":
        positivo = union([cuerpo, cuna, _pinza(1), _pinza(-1)])
        patas = _patas()
    else:
        # Las variantes conservan el bloque de atrás, la cuna y la parte de adentro
        # de las pinzas (la que abraza el puck); el dibujo pone todo lo demás. Un
        # estilo puede bajar el bloque de atrás hasta b = "espalda_b" (para que no
        # asome detrás de la pantalla): tiene que seguir tapando el lastre.
        tope = P.CLAWD_ESTILOS[P.ESTILO].get("espalda_b")
        if tope is not None:
            cuerpo = cuerpo ^ m.caja(-GRANDE, GRANDE, -GRANDE, tope, -GRANDE, GRANDE)
        positivo = union([cuerpo, cuna, _pilar(1), _pilar(-1), clawd(P.ESTILO)]) - _esquinas_de_atras()
        patas = []

    alivio = envolvente_puck(P.HOLGURA_ENCASTRE + P.ALIVIO, abierta=False) ^ union(
        [caja(P.CUNA_ANCHO, A_PINZA, -GRANDE, GRANDE, -GRANDE, GRANDE),
         caja(-A_PINZA, -P.CUNA_ANCHO, -GRANDE, GRANDE, -GRANDE, GRANDE)])
    delante = m.caja(-GRANDE, GRANDE, -GRANDE, GRANDE, C_FRENTE, GRANDE)
    debajo = caja(-GRANDE, GRANDE, -GRANDE, GRANDE, -GRANDE, t)
    cortes = [envolvente_puck(), alivio, delante, debajo, _recorte_usb(1), _recorte_usb(-1)] + _placa_de_apoyo()
    if P.ESTILO != "actual":
        cortes.append(alivio_dedos(P.ESTILO))
    dock = positivo - union(cortes + list(huecos(P.ESTILO)))

    dock = union([dock] + patas)
    return dock - union(list(_abajo().values()))


# ---------------------------------------------------------------------------
# Estilos: Clawd en píxeles, dibujado en el plano de la pantalla
# ---------------------------------------------------------------------------
# Mirando de frente y desde 30° arriba (la vista "como lo ves vos") se mira
# perpendicular a la pantalla: lo que se ve son las coordenadas (a, b) del marco
# del puck. Por eso cada variante se dibuja ahí, píxel por píxel, y el frente de
# todo queda en el plano C_FRENTE (el corte "delante" de dock_cuerpo).

LETRAS = set(".#lPh")
APOYAN = "#Pl"      # lo que sostiene a una pinza que tiene encima
SOLAPE = 0.01


def b_pie() -> float:
    """b donde el frente (c = C_FRENTE) baja hasta la pared del sensor (y = PATA[1]):
    el borde de abajo del cuerpo. Debajo, entre las patas, queda esa pared."""
    m = marco()
    y = P.PATA[1]
    # c = (y - oy) w_y + (z - oz) w_z = C_FRENTE  ->  z
    z = m.origen[2] + (C_FRENTE - (y - m.origen[1]) * m.w[1]) / m.w[2]
    return float(m.a_puck([0.0, y, z])[0][1])


def grilla(estilo: str) -> tuple[float, list[str], float]:
    """(lado del píxel, filas del dibujo, b del borde de arriba de la fila 0).

    Si el estilo no dice ``arriba``, la última fila con cuerpo termina en b_pie()."""
    datos = P.CLAWD_ESTILOS[estilo]
    filas = list(datos["dibujo"])
    if len({len(f) for f in filas}) != 1:
        raise ValueError(f"estilo {estilo}: las filas del dibujo tienen que tener el mismo largo")
    raras = set("".join(filas)) - LETRAS
    if raras:
        raise ValueError(f"estilo {estilo}: letras desconocidas en el dibujo: {sorted(raras)}")
    lado = datos["pixel"]
    if "arriba" in datos:
        return lado, filas, datos["arriba"]
    abajo = max(i for i, f in enumerate(filas) if "#" in f)
    return lado, filas, b_pie() + (abajo + 1) * lado


def _a_de(lado: float, columnas: int, col: int) -> float:
    """a del borde izquierdo de la columna ``col`` (el dibujo va centrado en a = 0)."""
    return (col - columnas / 2) * lado


def _columna(x0: float, x1: float, y0: float, b_arriba: float) -> Manifold:
    """Todo lo que queda debajo de b = b_arriba entre x0 y x1, desde y0 hasta el
    fondo de la base y hasta la mesa: un píxel (o una pila) del cuerpo o una pata."""
    m = marco()
    return caja(x0, x1, y0, P.BASE[1], 0, GRANDE) ^ m.caja(-GRANDE, GRANDE, -GRANDE, b_arriba, -GRANDE, GRANDE)


def _brazo(a0: float, a1: float, b0: float, b1: float, hondo: float, abajo: int) -> Manifold:
    """Un tramo de pinza o brazo, de ``hondo`` mm detrás del frente. ``abajo``: 0 si
    apoya en otro píxel; si no, el lado donde está lo que lo sostiene (+1 hacia +a,
    -1 hacia -a): ahí lleva un chaflán a 45° que baja desde el borde de afuera
    hasta ese lado (sin voladizos). El chaflán va CHAFLAN_RETIRO detrás del frente
    de la pinza y un bisel a 45° (en b y c) lo une con el borde de abajo: de
    frente, una línea de sombra separa la pinza de lo que la sostiene."""
    m = marco()
    c0, c1 = C_FRENTE - hondo, C_FRENTE + 1.0
    pinza = casco(m.a_dock(esquinas(a0, a1, b0, b1, c0, c1)))
    if not abajo:
        return pinza
    r = P.CHAFLAN_RETIRO
    cr = C_FRENTE - r
    # esquinas() recorre a, después b, después c: las de b mínimo son 0, 1, 4 y 5.
    pts = m.a_dock(esquinas(a0, a1, b0, b0 + SOLAPE, c0, cr))
    chaflan = pts[[0, 1, 4, 5]].copy()
    chaflan[:, 0] = a1 if abajo > 0 else a0
    chaflan[:, 2] -= a1 - a0
    # El bisel: de la arista de abajo y adelante de la pinza hasta el frente del
    # chaflán, CHAFLAN_RETIRO más abajo (en b) y más atrás (en c).
    bisel = [(a, b, c) for a in (a0, a1)
             for b, c in ((b0 + SOLAPE, C_FRENTE), (b0 + SOLAPE, cr - SOLAPE), (b0 - r, cr - SOLAPE))]
    return union([pinza, casco(np.vstack([pts, chaflan])), casco(m.a_dock(bisel))])


@functools.cache
def clawd(estilo: str) -> Manifold:
    """El volumen de afuera del dock para un estilo (ver CLAWD_ESTILOS)."""
    lado, filas, arriba = grilla(estilo)
    hondo = P.CLAWD_ESTILOS[estilo]["pinza_hondo"] * lado
    columnas = len(filas[0])
    partes = []

    # Cuerpo y patas: cada columna, desde su píxel más alto hasta la mesa.
    for col in range(columnas):
        x0, x1 = _a_de(lado, columnas, col), _a_de(lado, columnas, col + 1)
        for letra, y0 in (("#", P.PATA[1]), ("l", 0.0)):
            filas_letra = [i for i, f in enumerate(filas) if f[col] == letra]
            if filas_letra:
                partes.append(_columna(x0, x1, y0, arriba - min(filas_letra) * lado))
    # Pinzas: de a tramos horizontales de píxeles con lo mismo abajo. Un tramo sin
    # nada abajo se apoya con un chaflán en el vecino de su fila que sí apoya (si
    # tiene dos, en el de más adentro); una pinza en el aire es un error del dibujo.
    for i, fila in enumerate(filas):
        b1 = arriba - i * lado
        debajo = filas[i + 1] if i + 1 < len(filas) else "." * columnas
        col = 0
        while col < columnas:
            if fila[col] != "P":
                col += 1
                continue
            apoyado = debajo[col] in APOYAN
            fin = col
            while fin + 1 < columnas and fila[fin + 1] == "P" and (debajo[fin + 1] in APOYAN) == apoyado:
                fin += 1
            a0, a1 = _a_de(lado, columnas, col), _a_de(lado, columnas, fin + 1)
            abajo = 0
            if not apoyado:
                izquierda = col > 0 and fila[col - 1] in APOYAN
                derecha = fin + 1 < columnas and fila[fin + 1] in APOYAN
                if not (izquierda or derecha):
                    raise ValueError(f"estilo {estilo}: la pinza de la fila {i}, columnas {col}-{fin}, "
                                     "queda en el aire (sin nada abajo ni al lado)")
                if izquierda and derecha:
                    abajo = 1 if a0 + a1 < 0 else -1
                else:
                    abajo = 1 if derecha else -1
            # 0,01 de más a los costados y abajo: se solapa con los vecinos en lugar de
            # tocarlos cara contra cara (si no, el redondeo deja rendijas internas).
            partes.append(_brazo(a0 - SOLAPE, a1 + SOLAPE, b1 - lado - SOLAPE, b1, hondo, abajo))
            col = fin + 1
    return union(partes)


def _zonas_sin_hueco() -> list[tuple[float, float]]:
    """Franjas de |x| del frente de abajo que un hueco no puede tocar: el bolsillo
    del VL53L0X con su pared y los insertos de adelante con PARED_MIN alrededor."""
    zonas = [(0.0, P.VL53_PLACA[0] / 2 + 0.4 + P.PARED_MIN)]
    r = P.INSERTO[0] / 2 + P.PARED_MIN
    zonas += [(abs(x) - r, abs(x) + r) for x, y in P.BASE_TORNILLOS if y < P.BASE[1] / 2]
    return zonas


def _tramos(cols: list[int]) -> list[tuple[int, int]]:
    """Columnas seguidas, juntas: [(primera, última), ...]."""
    out: list[list[int]] = []
    for c in sorted(cols):
        if out and c == out[-1][1] + 1:
            out[-1][1] = c
        else:
            out.append([c, c])
    return [(a, b) for a, b in out]


def _sin_insertos(x0: float, x1: float) -> list[tuple[float, float]]:
    """Lo que queda del intervalo [x0, x1] fuera de las zonas de los insertos de
    adelante (de los dos lados)."""
    intervalos = [(x0, x1)]
    for d0, d1 in _zonas_sin_hueco()[1:]:
        for z0, z1 in ((-d1, -d0), (d0, d1)):
            nuevos = []
            for i0, i1 in intervalos:
                if i0 < z1 and i1 > z0:
                    nuevos += [(p0, p1) for p0, p1 in ((i0, z0), (z1, i1)) if p1 - p0 > 1e-6]
                else:
                    nuevos.append((i0, i1))
            intervalos = nuevos
    return intervalos


@functools.cache
def huecos(estilo: str) -> tuple[Manifold, ...]:
    """Los huecos 'h' del dibujo: debajo del cuerpo, entre o al lado de las patas, la
    pared retrocede un píxel con un chaflán a 45° arriba (se lee como la sombra del
    cuerpo, y las patas quedan sueltas). Se cavan con lo mecánico.

    Frente al VL53L0X sólo si el estilo lo corre un píxel para atrás
    (``sensor_atras``): ahí la pared del sensor sigue teniendo PARED_FRENTE. Junto
    a un inserto de adelante el hueco se recorta y deja PARED_MIN alrededor; si
    no queda ni medio píxel, es un error del dibujo. Donde el hueco da al costado
    de afuera (al lado no hay cuerpo ni pata), se pasa SOLAPE: si su cara
    coincidiera con la del cuerpo, quedaría una lámina de espesor cero."""
    if estilo == "actual":
        return ()
    lado, filas, _ = grilla(estilo)
    columnas = len(filas[0])
    y0 = P.PATA[1]
    z0 = float(marco().a_dock([0.0, b_pie(), C_FRENTE])[0][2])     # borde de abajo del frente
    # El chaflán pasa SOLAPE más arriba del borde de abajo del frente: si pasara
    # justo por esa arista, quedarían triángulos degenerados.
    z0 += SOLAPE
    perfil = [(y0 - 1.0, -1.0), (y0 + lado, -1.0), (y0 + lado, z0 - lado), (y0, z0), (y0 - 1.0, z0 + 1.0)]
    sensor = _zonas_sin_hueco()[0][1]
    puede_sensor = sensor_atras(estilo) >= lado
    filas_h = [f for f in filas if "h" in f]
    out = []
    for c0, c1 in _tramos([c for c in range(columnas) if any(f[c] == "h" for f in filas_h)]):
        x0, x1 = _a_de(lado, columnas, c0), _a_de(lado, columnas, c1 + 1)
        cerca = 0.0 if x0 < 0 < x1 else min(abs(x0), abs(x1))
        if cerca < sensor and not puede_sensor:
            raise ValueError(f"estilo {estilo}: el hueco de las columnas {c0}-{c1} toca el sensor")
        intervalos = _sin_insertos(x0, x1)
        if sum(p1 - p0 for p0, p1 in intervalos) < (x1 - x0) / 2:
            raise ValueError(f"estilo {estilo}: el hueco de las columnas {c0}-{c1} cae sobre un inserto")
        for p0, p1 in intervalos:
            # Ninguna cara del hueco cae justo sobre otra: al costado de afuera se pasa
            # SOLAPE y junto a una pata (o al cuerpo) se queda SOLAPE antes.
            if p0 == x0:
                p0 += SOLAPE if c0 > 0 and any(f[c0 - 1] in "#l" for f in filas_h) else -SOLAPE
            if p1 == x1:
                p1 -= SOLAPE if c1 < columnas - 1 and any(f[c1 + 1] in "#l" for f in filas_h) else -SOLAPE
            out.append(prisma_yz(perfil, p0, p1))
    return tuple(out)


@functools.cache
def alivio_dedos(estilo: str) -> Manifold:
    """Arriba de las pinzas, alrededor del puck: ALIVIO_DEDOS de luz sobre el borde
    de la -B, desde ALIVIO_DEDOS[1] detrás de la pantalla hacia adelante. Entra la
    yema para volcarlo o deslizarlo y se llega al botón PWR. No pasa del ancho del
    cuerpo ('#') menos PARED_MIN: los costados y las pinzas quedan."""
    lado, filas, _ = grilla(estilo)
    columnas = len(filas[0])
    cols = [c for f in filas for c, ch in enumerate(f) if ch == "#"]
    ancho = min(-_a_de(lado, columnas, min(cols)), _a_de(lado, columnas, max(cols) + 1)) - P.PARED_MIN
    luz, hondo = P.ALIVIO_DEDOS
    c0 = P.PUCK_ESPESOR - hondo
    disco = cilindro(R + luz, c0, GRANDE, segmentos=2 * SEGMENTOS)
    return marco().llevar(disco ^ caja(-ancho, ancho, P.PINZA_ARRIBA, GRANDE, c0 - 1, GRANDE + 1))


def dock_cuerpo_para_imprimir() -> Manifold:
    return dock_cuerpo().translate([0, 0, -P.BASE[2]])


@functools.cache
def dock_base() -> Manifold:
    base = _base()
    for x, y in P.BASE_TORNILLOS:
        base -= cilindro(P.AGUJERO_M2 / 2, -1, P.BASE[2] + 1, x, y)
        base -= cilindro(P.AVELLANADO_M2 / 2, -1, P.TORNILLO_CABEZA[1] + 0.1, x, y)
    # Debajo del enchufe USB-C la base baja un poco: el sobremoldeado no la toca.
    sx, _ = P.USBC_SOBREMOLDEADO
    base -= caja(-sx / 2 - 0.4, sx / 2 + 0.4, usb_frente_y() + P.USBC_SOBREMOLDEADO_HASTA, P.BASE[1] + 1,
                 P.BASE[2] - P.BASE_REBAJE_USB, P.BASE[2] + 1)
    return base


# ---------------------------------------------------------------------------
# Piezas de prueba
# ---------------------------------------------------------------------------

@functools.cache
def prueba_anillo() -> Manifold:
    alto = 6.0
    anillo = cilindro(R_ENCASTRE + 2.0, 0, alto, segmentos=2 * SEGMENTOS) - \
        cilindro(R_ENCASTRE, -1, alto + 1, segmentos=2 * SEGMENTOS)
    # La ranura de la chaveta (para probar también el domo), con el anillo más
    # grueso alrededor.
    ancho, asoma, juego = P.CHAVETA
    r_ranura = R + asoma + juego
    refuerzo = caja(-ancho / 2 - juego - 2.0, ancho / 2 + juego + 2.0, -(r_ranura + 2.0), -R_ENCASTRE, 0, alto)
    ranura = caja(-ancho / 2 - juego, ancho / 2 + juego, -r_ranura, -R + 1.0, -1, alto + 1)
    # Una pestaña para sacarlo con la uña.
    return (anillo + refuerzo + caja(R_ENCASTRE + 1.0, R_ENCASTRE + 6.0, -3, 3, 0, 1.2)) - ranura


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


def _trozo_del_dock(x0, x1, y0, y1, z0, z1) -> Manifold:
    """Un trozo del cuerpo del dock tal como se imprime (parado), apoyado en z = 0.
    Se queda con la pieza más grande (el corte puede dejar astillas sueltas)."""
    trozo = (dock_cuerpo() ^ caja(x0, x1, y0, y1, z0, z1)).translate([0, 0, -z0])
    return max(trozo.decompose(), key=lambda s: s.volume())


PRUEBA_PINZAS = (-37.0, 37.0, -GRANDE, 52.0, 34.0, 50.0)
PRUEBA_PLACA = (-17.0, 17.0, 16.0, 48.0, 14.0, 31.0)


@por_estilo
def prueba_pinzas() -> Manifold:
    """Rebanada horizontal del dock a la altura del USB-C: las dos pinzas con sus
    rebajes y la placa con los imanes de arriba, impresa parada como el dock (el
    escalonado de las capas es el mismo que en la pieza de verdad)."""
    return _trozo_del_dock(*PRUEBA_PINZAS)


@por_estilo
def prueba_placa() -> Manifold:
    """El trozo del dock con la cuna y la ranura de la chaveta, los imanes de abajo,
    los bolsillos de los pogos y la marca de VBUS, en la orientación del dock."""
    return _trozo_del_dock(*PRUEBA_PLACA)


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
    hol, e = P.POGO_HOLGURA, P.POGO_BOCA
    largo, ancho, alto = P.POGO_MACHO
    huecos.append(caja(4, 4 + largo + 2 * hol, 5.0 - ancho / 2 - hol, 5.0 + ancho / 2 + hol, 6.0 - alto, 7))
    # La hembra como en el domo: pasante, con el chaflán en la boca de la cama.
    largo, ancho, _ = P.POGO_HEMBRA
    x0, x1, y0, y1 = 4, 4 + largo + 2 * hol, 12.5 - ancho / 2 - hol, 12.5 + ancho / 2 + hol
    huecos.append(caja(x0, x1, y0, y1, -1, 7))
    huecos.append(casco(np.vstack([esquinas(x0 - e, x1 + e, y0 - e, y1 + e, -1, 0), esquinas(x0, x1, y0, y1, e, e)])))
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
    """Los ojos de Clawdin en la pantalla (sólo para los renders), como los dibuja
    el firmware: grilla de 24 x 24 sobre el área activa, ojos de 2 x 4 celdas
    centrados en (8, 10) y (16, 10) (firmware/face/src/clawdin_face.cpp, eyes())."""
    c = P.PUCK_ESPESOR
    cel = P.AREA_ACTIVA_DIAMETRO / 24
    ojos = []
    for gx in (8, 16):
        a, b = (gx - 12) * cel, (12 - 10) * cel
        ojos.append(caja(a - cel, a + cel, b - 2 * cel, b + 2 * cel, c, c + 0.05))
    return union(ojos)


@functools.cache
def cara_naranja() -> tuple[Manifold, Manifold]:
    """(fondo, ojos) del estilo de cara OrangeBody del firmware (sólo para los
    renders): la pantalla entera coral (#D97757) y los ojos oscuros (#141413),
    como el sprite (firmware/face/src/clawdin_face.cpp, kPalettes[1])."""
    c = P.PUCK_ESPESOR
    fondo = cilindro(P.AREA_ACTIVA_DIAMETRO / 2, c, c + 0.03, segmentos=2 * SEGMENTOS)
    return fondo, ojos_pantalla().translate([0, 0, 0.03])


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


def c_imanes() -> tuple[float, float]:
    """c de la cara de afuera del imán del puck y del imán del dock (cada uno pegado
    al fondo de su alojamiento)."""
    puck = P.DOMO_FONDO - P.IMAN_ALOJAMIENTO[1]
    dock = -(P.IMAN_ALOJAMIENTO[1] + P.IMAN_DOCK_HUNDIDO) + P.IMAN[1]
    return puck, dock


@functools.cache
def imanes_puck() -> Manifold:
    d, alto = P.IMAN
    c0 = c_imanes()[0]
    return union([cilindro(d / 2, c0, c0 + alto, a, b) for a, b in P.IMANES])


@functools.cache
def imanes_dock() -> Manifold:
    """En el marco del puck (lado del dock: c negativo)."""
    d, alto = P.IMAN
    c1 = c_imanes()[1]
    return union([cilindro(d / 2, c1 - alto, c1, a, b) for a, b in P.IMANES])


@functools.cache
def fichas() -> Manifold:
    """Lo que ocupan sobre la tapa de la -B las fichas MX1.25 enchufadas y la tira
    de 8 pines con sus cables (marco del puck): la batería no los puede pisar."""
    h = P.DOMO_ALTO
    fa, fb = P.FICHA
    out = [caja(a - fa / 2, a + fa / 2, b - fb / 2, b + fb / 2, h - P.FICHAS_ASOMAN, h)
           for a, b in (P.CONECTOR_BAT, P.CONECTOR_SPK)]
    medio = len(P.HEADER_PINES) * P.HEADER_PASO / 2 + 0.5
    out.append(caja(-medio, medio, P.HEADER_B - 1.8, P.HEADER_B + 1.8, h - P.TIRA_ASOMA, h))
    return union(out)


@functools.cache
def patitas() -> Manifold:
    """Las patitas de goma, debajo de la base (z negativo, en el marco del dock)."""
    d, alto = P.PATITA
    return union([cilindro(d / 2, -alto, 0, x, y) for x, y in P.PATITAS])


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
GRAFITO = (0x3A, 0x38, 0x36)
OSCURO = (0x14, 0x14, 0x13)      # los rasgos de la cara naranja


def color_base() -> tuple[int, int, int]:
    """La base va coral en el dock de hoy y grafito en las variantes (BASE_GRAFITO)."""
    return GRAFITO if P.BASE_GRAFITO and P.ESTILO != "actual" else CORAL

IMPRIMIBLES = {
    # nombre: (función, cómo se imprime)
    "puck_domo": (domo, "cara trasera en la cama (la de los imanes)"),
    "dock_cuerpo": (dock_cuerpo_para_imprimir, "parado, con lo de abajo (lastre, canal) en la cama"),
    "dock_base": (dock_base, "acostada; los alojamientos de las cabezas para abajo"),
    "prueba_anillo": (prueba_anillo, "acostado"),
    "prueba_postes": (prueba_postes, "acostado"),
    "prueba_pinzas": (prueba_pinzas, "parada como el dock, cara del corte de abajo en la cama"),
    "prueba_placa": (prueba_placa, "parada como el dock, cara del corte de abajo en la cama"),
    "prueba_imanes_pogo": (prueba_imanes_pogo, "acostada, alojamientos para arriba (como en el domo)"),
}
PRUEBAS = [n for n in IMPRIMIBLES if n.startswith("prueba_")]
FINALES = [n for n in IMPRIMIBLES if n not in PRUEBAS]


def conjunto() -> dict[str, tuple[Manifold, tuple[int, int, int], str]]:
    """El puck armado y apoyado en el dock, en coordenadas del dock.

    nombre -> (sólido, color, material). Material: "pla", "puck" (carcasa y placa),
    "bateria", "parlante", "iman", "pogo", "goma".
    """
    m = marco()
    return {
        "dock_cuerpo": (dock_cuerpo(), CORAL, "pla"),
        "dock_base": (dock_base(), color_base(), "pla"),
        "puck_domo": (m.llevar(domo()), (0xE8, 0x8F, 0x70), "pla"),
        "carcasa_b": (m.llevar(carcasa_b()), (0x22, 0x22, 0x24), "puck"),
        "bateria": (m.llevar(bateria()), (0x9A, 0xA6, 0xB2), "bateria"),
        "parlante": (m.llevar(parlante()), (0x44, 0x44, 0x48), "parlante"),
        "imanes_puck": (m.llevar(imanes_puck()), (0xB8, 0xB8, 0xC0), "iman"),
        "imanes_dock": (m.llevar(imanes_dock()), (0xB8, 0xB8, 0xC0), "iman"),
        "pogos_hembra": (m.llevar(pogos_hembra()), (0xC9, 0xA2, 0x27), "pogo"),
        "pogos_macho": (m.llevar(pogos_macho()), (0xC9, 0xA2, 0x27), "pogo"),
        "patitas": (patitas(), (0x33, 0x33, 0x33), "goma"),
    }
