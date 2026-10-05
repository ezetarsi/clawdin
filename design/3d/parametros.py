"""Todas las medidas de las piezas impresas de Clawdin, en milímetros y grados.

Cada constante en MAYÚSCULAS tiene su entrada en ``FUENTES`` con el estado:

- ``confirmada``: sale de un dibujo o una hoja de datos (dice cuál).
- ``MEDIR``: estimada; MEDIR cuando llegue la placa (o el componente) y corregir acá.
- ``diseño``: la elegimos nosotros (holguras, espesores, ubicaciones).

Un test (``tests/test_cad.py``) verifica que ninguna constante quede sin estado.

Marcos de referencia
--------------------
Puck (el aparato armado: carcasa -B de Waveshare + domo trasero impreso):

    a  hacia la derecha mirando la pantalla de frente
    b  hacia arriba mirando la pantalla de frente (el header queda abajo)
    c  desde la cara trasera del domo (c = 0) hacia la pantalla (c = PUCK_ESPESOR)

  Las posiciones de la placa están en coordenadas "de frente" (a, b). Los dibujos
  de Waveshare muestran la placa de atrás: x_de_atrás = -a, y_de_atrás = b.

Dock (el cangrejo de escritorio): x a la derecha del usuario, y hacia atrás
(alejándose del usuario), z para arriba; el origen es el centro del borde
delantero de la base, apoyada en la mesa (z = 0).

Fuentes de Waveshare (consultadas el 5 de octubre de 2026):
  [W1] https://www.waveshare.com/wiki/ESP32-S3-Touch-AMOLED-1.75 (interfaces)
  [W2] https://docs.waveshare.com/ESP32-S3-Touch-AMOLED-1.75 , dibujos
       "ESP32-S3-Touch-AMOLED-1.75-details-size" (placa sola) y
       "...-details-size2" (con la carcasa -B), cotas en mm.
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# Placa y carcasa -B (Waveshare)
# ---------------------------------------------------------------------------
PLACA_DIAMETRO = 46.0            # PCB
CARCASA_DIAMETRO = 51.0          # carcasa -B, diámetro exterior
CARCASA_ESPESOR = 12.1           # carcasa -B, del vidrio a la tapa trasera
CARCASA_CUERPO_ESPESOR = 11.7    # carcasa -B sin el escalón del frente
VIDRIO_DIAMETRO = 48.96          # vidrio del panel AMOLED
AREA_ACTIVA_DIAMETRO = 43.76     # zona que se ve encendida

# Los tres postes M2 (tuercas SMD M2, alto 3,5) soldados atrás de la placa; la
# tapa trasera de la -B se atornilla ahí. Coordenadas de frente (a, b).
POSTES = ((0.0, 20.5), (-13.75, -14.7), (13.75, -14.7))
POSTE_ROSCA = 2.0                # M2
POSTE_ALTO = 3.5                 # "M2.00-H3.5" en el dibujo
# Desde la cara exterior de la tapa trasera de la -B hasta la punta del poste:
# lo que el tornillo atraviesa antes de morder la rosca.
CARCASA_TAPA_A_POSTE = 1.6

# Header hembra de 8 pines, paso 2,54, centrado en a = 0 y a 18,70 mm abajo del
# centro. De atrás, de izquierda a derecha: IO18 IO17 IO16 RXD TXD 3V3 GND VBUS.
# Abajo hay pads sueltos: SDA SCL EX0 EX1 EX2 (el bus I2C principal).
HEADER_B = -18.7
HEADER_PASO = 2.54
HEADER_PINES = ("IO18", "IO17", "IO16", "RXD", "TXD", "3V3", "GND", "VBUS")

# USB-C: en el borde, sobre la línea del centro; de frente queda a la izquierda
# (9 en punto). Ancho del receptáculo: 8,94 (estándar USB-C).
USB_ANGULO = 180.0
USB_ANCHO = 8.94
# Distancia del frente de la -B al centro del USB-C (a lo largo de c).
USB_DESDE_FRENTE = 7.0

# Micrófonos MEMS (puerto arriba, del lado de atrás de la placa): medidos sobre
# el dibujo [W2] (±0,5 mm). De frente quedan a las ~10 y ~8 en punto.
MICROFONOS = ((-18.2, 10.4), (-17.1, -12.6))
# Los conectores MX1.25 de batería y parlante, que asoman por la tapa de la -B.
CONECTOR_BAT = (-6.4, 14.3)
CONECTOR_SPK = (5.8, 14.3)
# Lo que ocupan, enchufados y con los cables doblados, por arriba de la tapa de
# la -B (hacia el domo): las fichas MX1.25 y la tira de 8 pines del header con
# los cables soldados. La batería no los puede pisar (tests/test_cad.py).
FICHA = (7.0, 5.0)               # huella de la ficha enchufada con su cable (a, b)
FICHAS_ASOMAN = 3.0              # cuánto suben las fichas MX1.25 sobre la tapa
TIRA_ASOMA = 3.0                 # cuánto sube la tira de 8 con los cables (doblados, de perfil bajo)
# Botones PWR y BOOT, de costado: ángulo de frente (0 = 3 en punto, antihorario).
BOTON_PWR_ANGULO = 35.3
BOTON_BOOT_ANGULO = -31.4

# ---------------------------------------------------------------------------
# Componentes comprados
# ---------------------------------------------------------------------------
BATERIA = (30.0, 30.0, 5.0)      # LiPo 503030, ~400 mAh (ancho, alto, espesor)
BATERIA_ALT_ESPESOR = 4.0        # LiPo 403030, ~300 mAh, mismo largo y ancho
BATERIA_HOLGURA = 0.3            # alrededor y arriba (la LiPo se hincha un poco)
PARLANTE = (30.0, 20.0, 4.5)     # parlante 2030 en cajita (ancho, alto, espesor)

IMAN = (4.0, 2.0)                # imán de neodimio Ø4 x 2 (N52 o N35)
IMAN_BR = (1.18, 1.45)           # remanencia en tesla: N35 (el más flojo) y N52 (el más fuerte)
# Contactos pogo magnéticos RTLECS 2P (paso 2,54): cada par es un macho (resortes)
# y una hembra (plana). Medidas del cuerpo plástico (largo, ancho, alto).
POGO_MACHO = (12.0, 5.0, 5.0)
POGO_HEMBRA = (12.0, 5.0, 4.0)
POGO_RECORRIDO = 0.8             # cuánto asoman los resortes del macho
POGO_RESORTE_N = 0.4             # fuerza de cada resorte comprimido (4 pines)
POGO_IMAN_N = 1.0                # los RTLECS traen imanes propios: atracción por par

VL53_PLACA = (25.0, 10.7, 1.6)   # módulo GY-530 / VL53L0X (ancho, alto, PCB)
VL53_COMPONENTES = 2.6           # lo que sobresale adelante del PCB
VL53_SENSOR_ALTURA = 5.35        # centro del sensor desde el borde inferior del módulo
VL53_CONO = 25.0                 # campo de visión (cono completo) del VL53L0X
USBC_PLACA = (14.0, 12.0, 1.6)   # placa del USB-C hembra (ancho, alto, PCB)
USBC_BOCA = (9.2, 3.4)           # receptáculo visto de frente
USBC_BOCA_ALTURA = 1.7           # centro de la boca sobre el PCB
# El sobremoldeado más grande que admite la norma, y hasta dónde tiene que poder
# llegar (desde el frente del receptáculo) para que el enchufe entre entero.
USBC_SOBREMOLDEADO = (12.35, 6.5)
USBC_SOBREMOLDEADO_HASTA = 0.5

TORNILLO_DOMO = 12.0             # M2 x 12: domo -> postes de la placa
TORNILLO_BASE = 6.0              # M2 x 6: base del dock -> insertos del cuerpo
TORNILLO_CABEZA = (3.8, 1.3)     # M2 cabeza cilíndrica ranurada DIN 84 (diámetro, alto)
INSERTO = (3.2, 4.0)             # inserto M2 a calor: agujero (diámetro, profundidad)

# ---------------------------------------------------------------------------
# Impresión (PLA, boquilla 0,4, capa 0,2)
# ---------------------------------------------------------------------------
CAMA = (220.0, 220.0, 250.0)
PARED_MIN = 1.6                  # 4 perímetros de 0,4
HOLGURA_ENCASTRE = 0.3           # puck <-> pinzas y cuna del dock (radial)
IMAN_ALOJAMIENTO = (4.2, 2.1)    # diámetro x profundidad
POGO_HOLGURA = 0.2               # por lado
AGUJERO_M2 = 2.4                 # pasante para M2
AVELLANADO_M2 = 4.3              # alojamiento (cilíndrico) de la cabeza M2
# Imanes: el alojamiento es de 4,2 x 2,1 en las dos piezas. En el domo abre hacia
# adentro, con DOMO_FONDO - 2,1 de piel hacia la espalda; en el dock arranca
# IMAN_DOCK_HUNDIDO adentro de la placa. Esa separación entre imanes (2,1 mm) es
# la que deja sacar el puck sin tirones (analisis.fuerza_para_sacar_n).
IMAN_DOCK_HUNDIDO = 1.3
MARCA_VBUS = (1.5, 0.4)          # "píxel" hundido al lado del contacto VBUS (lado, hondo)

# ---------------------------------------------------------------------------
# Domo trasero del puck
# ---------------------------------------------------------------------------
DOMO_FONDO = 2.8                 # imanes de 2,1 + 0,7 de piel (3-4 capas)
DOMO_PARED = 1.8
DOMO_ACHIQUE = 0.1               # el domo, 0,1 más chico que la -B: el PLA sale más grande por fuera
# Chaflán a 45° en el borde trasero: guía para entrar en la cuna y evita la "pata
# de elefante". Alrededor de los tres tornillos la pared queda vertical.
DOMO_CHAFLAN = 4.0
POGO_BOCA = 0.4                  # chaflán en la boca de los bolsillos de pogos (contra la cama)
# Chaveta a las 6: un diente del domo que entra en una ranura de la cuna. El puck
# sólo apoya derecho y los pogos quedan alineados (ancho, cuánto asoma, juego).
CHAVETA = (4.0, 1.2, 0.3)
DOMO_HUECO_CABLES = 3.0          # entre la tapa de la -B y la batería (fichas MX1.25, header)
# Alto total: fondo + parlante + batería (con holguras) + hueco de cables.
DOMO_ALTO = round(DOMO_FONDO + PARLANTE[2] + 0.3 + BATERIA[2] + BATERIA_HOLGURA + DOMO_HUECO_CABLES, 2)
PUCK_ESPESOR = DOMO_ALTO + CARCASA_ESPESOR
COLUMNA_PARED = 1.2              # alrededor del alojamiento de la cabeza
TORNILLO_ENGANCHE = 3.0          # rosca mordida en el poste (máximo POSTE_ALTO - 0,5)
# La batería va girada para pasar entre las columnas de los tornillos y de los
# micrófonos: 0,24 mm de margen además de BATERIA_HOLGURA (tests/test_cad.py).
BATERIA_CENTRO = (-1.25, 0.75)
BATERIA_GIRO = 69.0
# Rejilla del parlante (agujeros cuadrados, "pixelados") y su centro de frente.
PARLANTE_CENTRO = (0.0, 4.6)
REJILLA_AGUJERO = 1.6
REJILLA_PASO = 2.8
REJILLA_ZONA = (12.0, 8.0)
# Imanes y pogos en la cara trasera (coordenadas de frente, a, b).
IMANES = ((-17.5, 6.0), (17.5, 6.0), (-12.0, -6.0), (12.0, -6.0))
POGOS = ((0.0, -8.4), (0.0, -15.6))      # centros de los dos pares 2P, largo a lo ancho (1,8 entre los dos)
# Conductos para los micrófonos, por si la -B los escucha por la tapa trasera.
MIC_CONDUCTOS = True
MIC_CONDUCTO = (1.6, 1.2)        # ancho y profundidad de la canaleta en el borde
MIC_TORRE = 2.6                  # radio de la columna que aísla cada conducto (de punta a punta: sin voladizos)

# ---------------------------------------------------------------------------
# Dock (Clawd en vóxeles)
# ---------------------------------------------------------------------------
PIXEL = 5.5                      # un píxel del sprite CLAWD (16 x 10)
BASE = (90.0, 70.0, 3.0)         # la base del dock (pieza aparte): ancho (x), fondo (y), espesor
CUERPO_ANCHO = 12 * PIXEL        # 12 píxeles, como el sprite
CUERPO_ALTO = 9 * PIXEL
INCLINACION = 30.0               # pantalla reclinada 30° desde la vertical
PUCK_FRENTE_Y = 7.0              # y del borde inferior de la pantalla
PUCK_BAJO_Z = 13.0               # z del costado inferior del puck (6 en punto, c = DOMO_CHAFLAN)
PINZA_ABRAZO = 20.0              # cada pinza abraza ±20° alrededor de las 3 y las 9
PINZA_MUESCA = 12.0              # rebaje de ±12° frente al USB-C (y a la ranura TF)
PINZA_REBAJE = 1.5               # profundidad de ese rebaje, más allá de la holgura
PINZA_ARRIBA = 12.0              # hasta dónde sube la pinza (b)
PINZA_ABAJO = -14.0
PINZA_BRAZO = -2.0               # dónde arranca el brazo que asoma del cuerpo (b)
PINZA_ATRAS = -4.0               # desde dónde arranca (c)
# Para sacarlo, el puck se vuelca hacia adelante sobre el borde de la cuna o se
# desliza para arriba: arriba del diámetro horizontal las pinzas son paredes
# rectas, no lo encierran.
PINZA_V = (5.0, 7.0)             # la V que separa los dos dedos (ancho arriba, hondo)
CUNA_ANCHO = 15.0                # la cuna toca el puck entre a = ±15 (±35° de las 6)
ALIVIO = 3.0                     # luz entre el dock y el puck fuera de cuna y pinzas
FRENTE_LIBRE = 1.0               # nada del dock más adelante que la pantalla menos esto
PLACA_ESPESOR = 5.0              # placa de apoyo detrás del puck, hasta el lastre (imán 2,1 + 1,3 + 1,6)
SONIDO_HUECO = 1.5               # rebaje bajo la rejilla del parlante y canaleta de salida
SONIDO_CANAL = 8.0
PATAS_X = (-24.75, -13.75, 13.75, 24.75)   # columnas 3, 5, 10 y 12 del sprite
PATA = (PIXEL, PIXEL, 2 * PIXEL)  # ancho, cuánto asoman adelante (un píxel entero), alto
# Lastre: balines de acero en dos cavidades, cerradas por la base. Arandelas o
# monedas no: por la forma de las cavidades entran entre 37 y 72 g.
LASTRE_MIN_G = 100.0
LASTRE_DENSIDAD = 7.85           # acero, g/cm³
LASTRE_LLENADO = 0.6             # fracción del volumen que ocupan los balines (esferas al azar)
LASTRE_X = (9.5, 30.0)           # |x| de cada cavidad
LASTRE_Y = (40.0, 61.5)          # adelante la recorta la placa de apoyo
LASTRE_ALTO = 28.0               # paredes verticales; después techo a 45°
# El cuerpo se imprime con todo lo de abajo abierto a la cama (sin puentes grandes)
# y la base, una placa aparte, lo cierra: 4 M2 x 6 desde abajo a insertos.
BASE_TORNILLOS = ((-18.5, 9.0), (18.5, 9.0), (-28.0, 64.8), (28.0, 64.8))
CANAL = (6.0, 6.0)               # canal de cables bajo el cuerpo (ancho, alto sobre la tapa)
PARED_FRENTE = 2.0               # pared delante del VL53L0X
VL53_INCLINACION = 20.0          # el módulo mira 20° para arriba: el cono no toca la mesa
VENTANA_VL53 = 4.0               # lado de la ventana cuadrada junto al sensor (después se abre con el cono)
PARED_ATRAS = 2.5                # pared detrás del USB-C (con un rebaje para el sobremoldeado)
BASE_REBAJE_USB = 1.0            # la base baja 1 mm bajo el enchufe USB-C
# Patitas de goma autoadhesivas (obligatorias: sin ellas el PLA patina): centros,
# diámetro y alto. El dock apoya en ellas.
PATITAS = ((-35.0, 4.5), (35.0, 4.5), (-35.0, 65.5), (35.0, 65.5))
PATITA = (8.0, 2.0)
PATITA_MU = 0.6                  # roce goma - mesa
FUERZA_SACAR_MAX = 3.0           # N: sacar el puck sosteniendo el dock, sin tirones

# ---------------------------------------------------------------------------
# Estética del dock: cómo se ve Clawd de frente
# ---------------------------------------------------------------------------
# "actual" es el dock de hoy (el bloque con las pinzas en V). A, B y C son las
# variantes para elegir mirando png/variantes.png: cambiá ESTILO y corré
# generar.py. Lo mecánico (cuna, holguras, placa con imanes y pogos, sensor,
# USB-C, lastre, base) es igual en todas; sólo cambia el volumen de afuera.
ESTILO = "actual"
ESTILOS = ("actual", "A", "B", "C")
# Cada variante es un dibujo de píxeles en el plano de la pantalla, o sea como
# lo ves vos (de frente, desde 30° arriba), con la pantalla en el medio:
#   '#' cuerpo: baja hasta la base y llega hasta el fondo
#   'P' pinza o brazo: "pinza_hondo" píxeles de hondo detrás del frente. Si no
#       tiene nada abajo, se apoya con un chaflán a 45° en su vecino de fila
#       (sin soportes), CHAFLAN_RETIRO más atrás que la pinza; sin vecino, es
#       un error del dibujo
#   'l' pata: como el cuerpo, pero llega hasta el borde de adelante de la base
#   'h' hueco: abajo del cuerpo, la pared retrocede un píxel (sombra). No puede
#       tocar el sensor (salvo con "sensor_atras") y se recorta para dejar
#       PARED_MIN alrededor de los insertos de adelante (piezas.huecos)
#   '.' nada
# "pixel" es el lado de un píxel en mm y "nombre", cómo se llama en los renders.
# Las columnas se centran en x = 0. La última fila con cuerpo termina donde el
# frente (C_FRENTE) baja hasta la pared del sensor (y = PATA[1]), salvo que el
# estilo diga "arriba" (b del borde de arriba de la fila 0); "espalda_b" baja el
# bloque de atrás hasta ese b (si no, queda como hoy). "sensor_atras": el
# VL53L0X va un píxel más atrás, así el medio, entre los dos pares de patas,
# también puede ser hueco. Lo que dibuje el medio lo tapa la pantalla: la cuna,
# las pinzas por dentro y la placa las cava el código, igual que en el dock de
# hoy, y arriba de las pinzas queda ALIVIO_DEDOS alrededor del puck.
CLAWD_ESTILOS = {
    # A: fiel al sprite CLAWD de studio/js/pixel.js (16 x 10). El cuerpo rodea la
    # pantalla, los bracitos-pinza salen a media altura y las cuatro patitas
    # quedan adelante, sueltas, con el hueco del medio (el sensor mira desde ahí).
    "A": {"nombre": "fiel al sprite", "pixel": 7.3, "pinza_hondo": 2, "sensor_atras": True, "dibujo": (
        "..############..",
        "..############..",
        "..############..",
        "..############..",
        "PP############PP",
        "PP############PP",
        "..############..",
        "..############..",
        "..hlhlhhhhlhlh..",
        "..hlhlhhhhlhlh..",
    )},
    # B: la pantalla es la cara y el cuerpo apenas la enmarca (el ancho de hoy);
    # los brazos suben por los costados y las pinzas, abiertas, saludan a la
    # altura de la cabeza (no más arriba: es la variante más alta y liviana).
    "B": {"nombre": "saluda", "pixel": 5.5, "pinza_hondo": 2, "sensor_atras": True, "dibujo": (
        "P.P.############.P.P",
        "PPP.############.PPP",
        ".P..############..P.",
        ".P..############..P.",
        ".P..############..P.",
        ".P..############..P.",
        ".PPP############PPP.",
        "....############....",
        "....############....",
        "....############....",
        "....############....",
        "....lhlhhhhhhlhl....",
        "....lhlhhhhhhlhl....",
    )},
    # C: pinzas de cangrejo. Un cuerpo más angosto que el de A y, a los costados
    # de la cara, dos pinzas grandes y abiertas, sostenidas por la muñeca.
    "C": {"nombre": "pinzas de cangrejo", "pixel": 7.3, "pinza_hondo": 2, "sensor_atras": True, "dibujo": (
        "...##########...",
        "P.P##########P.P",
        "PPP##########PPP",
        "..P##########P..",
        "...##########...",
        "...##########...",
        "...##########...",
        "...##########...",
        "...lhlhhhhlhl...",
        "...lhlhhhhlhl...",
    )},
}
# Lo que queda alrededor del puck arriba de las pinzas (PINZA_ARRIBA) en las
# variantes: luz radial sobre el borde de la -B y hasta dónde, detrás de la
# pantalla. Entra la yema de un dedo para volcarlo o deslizarlo y se llega a PWR.
ALIVIO_DEDOS = (15.0, 8.0)
CHAFLAN_RETIRO = 3.0             # el chaflán bajo una pinza va 3 mm atrás: una línea de sombra la separa
BASE_GRAFITO = True              # en las variantes, la base en PLA grafito (como la -B): se lee como piso

# Masas para el centro de masa (gramos).
MASA_CARCASA_PLACA = 38.0        # -B con la placa y el vidrio
MASA_BATERIA = 9.5
MASA_PARLANTE = 4.0
MASA_IMAN = 0.19
MASA_POGO = 1.0
PLA_DENSIDAD = 1.24              # g/cm³
PLA_LLENADO_EFECTIVO = 0.45      # 4 perímetros + 15 % de relleno en piezas gruesas
PLA_LLENADO_FINO = 0.9           # piezas de paredes finas (domo, tapa): casi macizas

FUENTES: dict[str, tuple[str, str]] = {
    "PLACA_DIAMETRO": ("confirmada", "[W2] dibujo de la placa: Φ46,00"),
    "CARCASA_DIAMETRO": ("confirmada", "[W2] dibujo de la -B: Φ51,00"),
    "CARCASA_ESPESOR": ("confirmada", "[W2] dibujo de la -B: 12,10"),
    "CARCASA_CUERPO_ESPESOR": ("confirmada", "[W2] dibujo de la -B: 11,70"),
    "VIDRIO_DIAMETRO": ("confirmada", "[W2] dibujo de la placa: 48,96"),
    "AREA_ACTIVA_DIAMETRO": ("confirmada", "[W2] dibujo de la placa: 43,76"),
    "POSTES": ("confirmada", "[W2] 20,50 / 14,70 / 13,75 + 13,75, en la placa y en la -B"),
    "POSTE_ROSCA": ("confirmada", "[W2] M2.00-H3.5"),
    "POSTE_ALTO": ("confirmada", "[W2] M2.00-H3.5"),
    "CARCASA_TAPA_A_POSTE": ("MEDIR", "espesor de la tapa trasera de la -B + luz hasta el poste; "
                             "define dónde queda la cabeza del M2 x 12"),
    "HEADER_B": ("confirmada", "[W2] 18,70 en la -B (18,68 en la placa)"),
    "HEADER_PASO": ("confirmada", "[W1] header de 8 pines paso 2,54"),
    "HEADER_PINES": ("confirmada", "[W2] serigrafía del dibujo de la placa"),
    "USB_ANGULO": ("confirmada", "[W2] USB-C sobre la línea del centro, en el borde"),
    "USB_ANCHO": ("confirmada", "estándar USB-C (receptáculo 8,94)"),
    "USB_DESDE_FRENTE": ("MEDIR", "profundidad del USB-C en la -B (de la vista lateral, aproximada)"),
    "MICROFONOS": ("MEDIR", "medidos en píxeles sobre [W2]; además hay que ver por dónde escucha la -B"),
    "CONECTOR_BAT": ("MEDIR", "medido en píxeles sobre [W2]"),
    "CONECTOR_SPK": ("MEDIR", "medido en píxeles sobre [W2]"),
    "FICHA": ("MEDIR", "MX1.25 2P enchufada, con el cable doblado"),
    "FICHAS_ASOMAN": ("MEDIR", "cuánto suben las fichas MX1.25 sobre la tapa de la -B"),
    "TIRA_ASOMA": ("MEDIR", "cuánto sube la tira de 8 con los cables soldados sobre la tapa de la -B"),
    "BOTON_PWR_ANGULO": ("MEDIR", "medido en píxeles sobre [W2]"),
    "BOTON_BOOT_ANGULO": ("MEDIR", "medido en píxeles sobre [W2]"),
    "BATERIA": ("MEDIR", "503030 típica: 5 x 30 x 30; medir la que llegue"),
    "BATERIA_ALT_ESPESOR": ("MEDIR", "403030 típica"),
    "BATERIA_HOLGURA": ("diseño", "lugar para que se hinche un poco"),
    "PARLANTE": ("MEDIR", "2030 típico; el espesor varía entre 4 y 5; la boca, ¿en el centro de la cara?"),
    "IMAN": ("confirmada", "imán comprado Ø4 x 2"),
    "IMAN_BR": ("confirmada", "remanencia típica de N35 (1,17-1,21 T) y N52 (1,42-1,47 T)"),
    "POGO_MACHO": ("MEDIR", "RTLECS 2P: medidas del cuerpo estimadas"),
    "POGO_HEMBRA": ("MEDIR", "RTLECS 2P: medidas del cuerpo estimadas"),
    "POGO_RECORRIDO": ("MEDIR", "cuánto asoman los resortes"),
    "POGO_RESORTE_N": ("MEDIR", "fuerza de los resortes: típico 30-50 gf por pin"),
    "POGO_IMAN_N": ("MEDIR", "atracción de los imanes propios de cada par RTLECS"),
    "VL53_PLACA": ("MEDIR", "GY-530 típico 25 x 10,7"),
    "VL53_COMPONENTES": ("MEDIR", "alto de componentes del módulo"),
    "VL53_SENSOR_ALTURA": ("MEDIR", "sensor en el centro del módulo"),
    "VL53_CONO": ("confirmada", "hoja de datos ST del VL53L0X: FoV 25°"),
    "USBC_PLACA": ("MEDIR", "placa de USB-C hembra con CC 5,1k (varía según el vendedor)"),
    "USBC_BOCA": ("confirmada", "estándar USB-C: 8,94 x 3,26"),
    "USBC_BOCA_ALTURA": ("MEDIR", "altura del receptáculo sobre la plaquita"),
    "USBC_SOBREMOLDEADO": ("confirmada", "norma USB Type-C (USB-IF): sobremoldeado de hasta 12,35 x 6,5"),
    "USBC_SOBREMOLDEADO_HASTA": ("diseño", "norma USB Type-C: el sobremoldeado apoya a 6,5 o menos del "
                                 "datum, ~6,2 adentro del frente del receptáculo"),
    "TORNILLO_DOMO": ("diseño", "M2 x 12"),
    "TORNILLO_BASE": ("diseño", "M2 x 6"),
    "TORNILLO_CABEZA": ("confirmada", "ISO 1207 / DIN 84 M2: cabeza Ø3,8 x 1,3 (Allen DIN 912: 3,8 x 2,0)"),
    "INSERTO": ("MEDIR", "insertos M2 a calor: el agujero depende de la marca (3,2 típico)"),
    "CAMA": ("diseño", "cama de 220 x 220"),
    "PARED_MIN": ("diseño", "4 perímetros de 0,4"),
    "HOLGURA_ENCASTRE": ("diseño", "0,3 radial"),
    "IMAN_ALOJAMIENTO": ("diseño", "4,2 x 2,1 para imán de 4 x 2"),
    "POGO_HOLGURA": ("diseño", "0,2 por lado; se pega con una gota de cianoacrilato"),
    "AGUJERO_M2": ("diseño", "pasante M2"),
    "AVELLANADO_M2": ("diseño", "cabeza Ø3,8 + 0,5"),
    "IMAN_DOCK_HUNDIDO": ("diseño", "2,1 mm entre imanes: se saca sin tirones y alcanza para los resortes"),
    "MARCA_VBUS": ("diseño", "un píxel hundido"),
    "DOMO_FONDO": ("diseño", "imán 2,1 + 0,7"),
    "DOMO_PARED": ("diseño", ""),
    "DOMO_ACHIQUE": ("diseño", "probar el domo en prueba_anillo"),
    "DOMO_CHAFLAN": ("diseño", "45°, guía de entrada"),
    "POGO_BOCA": ("diseño", "contra la pata de elefante"),
    "CHAVETA": ("diseño", "traba el giro: pogos e imanes quedan enfrentados"),
    "DOMO_HUECO_CABLES": ("MEDIR", "cuánto asoman de la -B las fichas MX1.25 y los cables del header"),
    "DOMO_ALTO": ("diseño", "acordado ~15,9"),
    "PUCK_ESPESOR": ("diseño", "acordado ~28"),
    "COLUMNA_PARED": ("diseño", "excepción a PARED_MIN: la cabeza aprieta el piso de la columna, no la "
                      "pared; con 1,6 la batería no pasa entre las columnas"),
    "TORNILLO_ENGANCHE": ("diseño", "menos que POSTE_ALTO para no tocar la placa"),
    "PARLANTE_CENTRO": ("diseño", "ubicación del parlante en el domo"),
    "BATERIA_CENTRO": ("diseño", "búsqueda entre las columnas"),
    "BATERIA_GIRO": ("diseño", "búsqueda entre las columnas"),
    "REJILLA_AGUJERO": ("diseño", ""),
    "REJILLA_PASO": ("diseño", ""),
    "REJILLA_ZONA": ("diseño", ""),
    "IMANES": ("diseño", "lejos de pogos, postes y rejilla"),
    "POGOS": ("diseño", "cerca del header (abajo)"),
    "MIC_CONDUCTOS": ("diseño", "apagar si la -B escucha por el costado"),
    "MIC_CONDUCTO": ("diseño", ""),
    "MIC_TORRE": ("diseño", "excepción a PARED_MIN: 1,0-1,3 alrededor de la canaleta (no hace fuerza)"),
    "PIXEL": ("diseño", "88 mm / 16 píxeles"),
    "BASE": ("diseño", "acordado ~90 x 70"),
    "CUERPO_ANCHO": ("diseño", ""),
    "CUERPO_ALTO": ("diseño", ""),
    "INCLINACION": ("diseño", "acordado 30°"),
    "PUCK_FRENTE_Y": ("diseño", ""),
    "PUCK_BAJO_Z": ("diseño", "lugar abajo para el VL53L0X, el canal y la tapa"),
    "PINZA_ABRAZO": ("diseño", "no llega a PWR (35°) ni a BOOT (-31°)"),
    "PINZA_MUESCA": ("diseño", "USB-C de 8,94 = ±10°"),
    "PINZA_REBAJE": ("diseño", ""),
    "PINZA_BRAZO": ("diseño", ""),
    "PINZA_V": ("diseño", ""),
    "PINZA_ARRIBA": ("diseño", ""),
    "PINZA_ABAJO": ("diseño", ""),
    "PINZA_ATRAS": ("diseño", ""),
    "CUNA_ANCHO": ("diseño", "no llega al micrófono de las 8 (216°)"),
    "ALIVIO": ("diseño", ""),
    "FRENTE_LIBRE": ("diseño", ""),
    "PLACA_ESPESOR": ("diseño", ""),
    "SONIDO_HUECO": ("diseño", ""),
    "SONIDO_CANAL": ("diseño", ""),
    "PATAS_X": ("diseño", "sprite CLAWD de studio/js/pixel.js"),
    "PATA": ("diseño", "asoman un píxel: tiran sombra y se leen como patas"),
    "LASTRE_MIN_G": ("diseño", "acordado >= 100 g"),
    "LASTRE_DENSIDAD": ("confirmada", "acero"),
    "LASTRE_LLENADO": ("MEDIR", "balines de acero de 4,5 mm: esferas al azar ocupan ~0,6; pesar lo que entra"),
    "LASTRE_X": ("diseño", ""),
    "LASTRE_Y": ("diseño", ""),
    "LASTRE_ALTO": ("diseño", ""),
    "BASE_TORNILLOS": ("diseño", "en material macizo, lejos del lastre y los bolsillos"),
    "CANAL": ("diseño", ""),
    "PARED_FRENTE": ("diseño", ""),
    "VL53_INCLINACION": ("diseño", "el borde de abajo del cono (25°) queda 7,5° arriba del horizonte"),
    "VENTANA_VL53": ("diseño", "se abre con el cono de 25° del VL53L0X"),
    "PARED_ATRAS": ("diseño", ""),
    "BASE_REBAJE_USB": ("diseño", "lugar para el sobremoldeado del cable"),
    "PATITAS": ("diseño", "en las esquinas, a ras del borde (el apoyo más grande), lejos de los tornillos"),
    "PATITA": ("MEDIR", "patitas de goma autoadhesivas Ø8 x 2 (tipo Bumpon)"),
    "PATITA_MU": ("MEDIR", "goma sobre madera o melamina: 0,6-0,9"),
    "FUERZA_SACAR_MAX": ("diseño", "un tirón suave con dos dedos"),
    "ESTILO": ("diseño", "el dock de hoy hasta que se elija una variante"),
    "ESTILOS": ("diseño", "el de hoy y las tres variantes de png/variantes.png"),
    "CLAWD_ESTILOS": ("diseño", "sprite CLAWD de studio/js/pixel.js, adaptado a la pantalla redonda"),
    "ALIVIO_DEDOS": ("diseño", "yema de Ø14 hasta ±45° de las 12 y dedo de Ø10 hasta PWR"),
    "CHAFLAN_RETIRO": ("diseño", "con un bisel a 45° bajo el borde de la pinza (sin voladizos)"),
    "BASE_GRAFITO": ("diseño", "con la base coral, entre las patas y a los costados se lee una tarima"),
    "MASA_CARCASA_PLACA": ("MEDIR", "pesar la -B con la placa"),
    "MASA_BATERIA": ("MEDIR", "503030 típica"),
    "MASA_PARLANTE": ("MEDIR", ""),
    "MASA_IMAN": ("confirmada", "Ø4 x 2 de neodimio: 0,19 g"),
    "MASA_POGO": ("MEDIR", ""),
    "PLA_DENSIDAD": ("confirmada", "PLA"),
    "PLA_LLENADO_EFECTIVO": ("MEDIR", "pesar las piezas impresas"),
    "PLA_LLENADO_FINO": ("MEDIR", "pesar las piezas impresas"),
}
