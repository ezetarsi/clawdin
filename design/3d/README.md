# Piezas impresas de Clawdin

Clawdin vive en dos partes:

- **El puck**: la placa con su carcasa original **-B** de Waveshare y un **domo trasero** impreso, atornillado con tres M2 a los postes de la placa. Adentro van la batería y el parlante, apilados. Atrás tiene imanes y dos pares de contactos pogo. Mide Ø51 y 28 mm de espesor (12,1 de la -B + 15,9 del domo).
- **El dock**: Clawd en vóxeles, el sprite de `studio/js/pixel.js` hecho cangrejo de escritorio. Las pinzas abrazan el puck reclinado 30°, la placa de atrás lo alinea con los imanes, los pogos le pasan 5 V y un bus I2C, y adelante, entre las patitas, un VL53L0X te ve llegar. Abajo lleva lastre y entra un USB-C.

Todo sale de código paramétrico en Python ([manifold3d](https://github.com/elalish/manifold)): cambiás una medida en [`parametros.py`](parametros.py), corrés `generar.py` y salen los STL, el 3MF y los renders nuevos. Los tests (suite `cad`) verifican mallas, holguras, paredes, voladizos y estabilidad.

![Clawdin en su dock](png/conjunto.png)

## Las piezas

| Pieza | STL | Cómo se imprime | Soportes |
|---|---|---|---|
| Domo trasero del puck | `stl/puck_domo.stl` | Cara trasera (imanes, pogos, rejilla) en la cama | No |
| Cuerpo del dock | `stl/dock_cuerpo.stl` | Parado, con lo de abajo en la cama (lastre, canal y bolsillos quedan abiertos a la cama) | No |
| Base del dock | `stl/dock_base.stl` | Acostada, avellanados para abajo | No |
| Prueba: anillo | `stl/prueba_anillo.stl` | Acostado | No |
| Prueba: postes | `stl/prueba_postes.stl` | Acostado | No |
| Prueba: cuna y pinzas | `stl/prueba_cuna.stl` | Sobre la cara del corte | No |
| Prueba: imanes, pogos, inserto | `stl/prueba_imanes_pogo.stl` | Acostada, alojamientos para arriba | No |

¿Y los ojos? Están en la pantalla: el puck es la cara de Clawd (los dos ojos naranjas del mockup), así que el dock no lleva ojos impresos ni hace falta un STL en otro color. Todo se imprime en coral.

`stl/clawdin_piezas.3mf` trae las siete piezas en un solo archivo, en coral y separadas en la cama (el slicer las reacomoda).

Ninguna pieza necesita soportes. Lo único que la impresora tiene que "puentear" son techos cortos: los alojamientos de los imanes (Ø4,2) y de los pogos (5,4 de luz), el techo del bolsillo del VL53L0X (7 mm), el del USB-C (12 mm), la ventana del sensor (9 mm) y los avellanados de los tornillos. El techo del lastre es a 45° y los chaflanes de los brazos y del domo también. Un test (`test_sin_voladizos_grandes`) avisa si un cambio agrega un voladizo grande.

### Previsualizaciones

| | |
|---|---|
| ![El dock](png/dock.png) | ![El puck](png/puck.png) |
| [`png/dock.png`](png/dock.png): cuna, pinzas, placa de apoyo, abajo y la base | [`png/puck.png`](png/puck.png): el domo por fuera y por dentro, despiece y puck armado |
| ![Piezas de prueba](png/pruebas.png) | |
| [`png/pruebas.png`](png/pruebas.png): las piezas de prueba | |

## Impresión

| | |
|---|---|
| Material | PLA coral (~#D97757, el naranja de Clawd). La -B queda negra: el puck es negro con espalda coral. |
| Capa | 0,2 mm (primera capa 0,2). Boquilla 0,4. |
| Paredes | 4 perímetros (1,6 mm). Arriba y abajo, 5 capas. |
| Relleno | Domo y base: 20 % (con 4 perímetros quedan casi macizos). Cuerpo del dock: 15 % gyroid. |
| Temperaturas | Las del PLA que uses. Los insertos se ponen con el soldador a ~220 °C. |
| Cama | Todas entran en 220 x 220. El dock es la más grande: 88 x 70 x 54. |
| Orden | Primero las piezas de prueba (una hora, más o menos), después el resto. |

Con las medidas de hoy, el conjunto armado pesa ~254 g (65 g el cuerpo del dock, 21 g la base, 10 g el domo, 100 g de lastre). Las masas de las piezas son estimadas con `PLA_LLENADO_EFECTIVO`: pesalas después de imprimir.

## Lista de materiales

| Cant. | Qué | Para qué |
|---|---|---|
| 1 | Waveshare ESP32-S3-Touch-AMOLED-1.75**-B** (con carcasa) | El puck |
| 1 | LiPo 503030 (~400 mAh, 5 x 30 x 30) con ficha MX1.25 2P, o 403030 (~300 mAh) | Batería, adentro del domo |
| 1 | Parlante 2030 (20 x 30, 8 Ω, ~1 W) con ficha MX1.25 2P | Adentro del domo, mirando a la rejilla |
| 3 | Tornillos M2 x 12 cabeza cilíndrica | Domo → postes de la placa (reemplazan los tres de la tapa de la -B) |
| 4 | Tornillos M2 x 6 cabeza cilíndrica | Base del dock → insertos |
| 4 (+1) | Insertos M2 a calor (agujero 3,2 x 4) | En el cuerpo del dock; uno más para la pieza de prueba |
| 8 (+3) | Imanes de neodimio Ø4 x 2 | 4 en el domo y 4 en el dock; tres más para la pieza de prueba |
| 2 pares | Contactos pogo magnéticos RTLECS 2P (macho y hembra) | Machos (resortes) en el dock, hembras (planas) en el puck |
| 1 | Módulo VL53L0X (GY-530 o similar) | Sensor de distancia mirando al usuario |
| 1 | Regulador 3,3 V chico (MCP1700-3302E en TO-92 o HT7333) + 2 capacitores de 1 µF | Alimenta el VL53L0X a 3,3 V (ver cableado) |
| 1 | Plaquita USB-C hembra con resistencias CC de 5,1 kΩ | Entrada de 5 V del dock |
| 1 | Diodo Schottky SS34 (3 A, 40 V) o 1N5819 (1 A) | En serie con VBUS, adentro del puck |
| 2 | Resistencias de 100 Ω (opcional) | En serie con SDA y SCL, adentro del puck |
| 1 | Tira de pines macho de 8, paso 2,54 | Para soldar los cables y enchufarla entera en el header |
| ~1 m | Cable de silicona AWG 26–28 (4 colores) | Pogos, sensor, USB-C |
| ~100 g | Arandelas de acero o monedas | Lastre (entran ~110 g con el 60 % de llenado) |
| | Termocontraíble, cinta doble faz de espuma, cianoacrilato o epoxi, 4 patitas de goma (opcional) | |

## Cableado

```
 DOCK                                                        PUCK
 USB-C hembra (CC 5,1k)                                       header de la placa (de atrás: IO18 IO17 IO16 RXD TXD 3V3 GND VBUS)
   VBUS ──┬───────────────────────── pogo VBUS ═╗╔═ pogo VBUS ──▶|── VBUS   (Schottky: ánodo al pogo)
          └─ LDO 3,3 V ─┐                        ║║
   GND  ──┬─────────────┼─────────── pogo GND  ═╣╠═ pogo GND  ───── GND
          │             │                        ║║
 VL53L0X  GND ──────────┘ (y GND del LDO)        ║║
          VIN ── 3,3 V del LDO                   ║║
          SDA ────────────────────── pogo SDA  ═╣╠═ pogo SDA  ──[100 Ω]── IO17
          SCL ────────────────────── pogo SCL  ═╝╚═ pogo SCL  ──[100 Ω]── IO18
```

- **Qué contacto es cuál.** Los dos pares van uno arriba del otro, en el medio, abajo de la cara trasera. Mirando el dock de frente: el par de abajo es **VBUS (izquierda) y GND (derecha)**; el de arriba, **SDA (izquierda) y SCL (derecha)**. En la espalda del domo se ven al revés (VBUS a la derecha del par de abajo), porque es el espejo.
- **El Schottky va en el puck**, entre el pogo y el pin VBUS. Así, cuando el puck se carga por su propio USB-C, los contactos de la espalda no tienen 5 V (no hay nada que se pueda cortocircuitar si lo apoyás sobre algo de metal), y el dock nunca le devuelve corriente a la placa. VBUS queda en ~4,6 V: le alcanza al AXP2101 para cargar y para detectar el dock (`en_casa`).
- **Riesgo: el header tiene 3V3, GND y VBUS juntos.** Un conector suelto de 2 pines (GND + VBUS) enchufado corrido una posición mete 5 V donde va 3V3 y quema la placa. Por eso: **soldá los cables a una tira de 8 pines y enchufala entera** (una tira de 8 en un header de 8 no se puede correr), pegala con una gota de epoxi, y dejá el Schottky en serie. Antes de enchufar, medí con el téster.
- **El bus I2C del dock va aparte (IO17/IO18), no al bus principal.** Los pads SDA/SCL de la placa son el bus del táctil, el códec y el AXP2101: con los contactos al aire en la espalda, una moneda o un clip lo dejarían colgado. IO17 e IO18 están libres en las dos variantes (en la 1.75C, IO16 es el MCLK del audio). Las resistencias de 100 Ω limitan la corriente si algo toca los contactos.
- **El VL53L0X a 3,3 V.** Los módulos tipo GY-530 o Adafruit llevan las resistencias de pull-up del I2C a VIN: con VIN = 5 V el ESP32 vería 5 V en IO17/IO18. Alimentalo con el regulador de 3,3 V desde VBUS (va envuelto en termocontraíble en el canal). Medí: con el dock enchufado, SDA y SCL en reposo tienen que dar ~3,3 V, nunca 5. XSHUT y GPIO1 quedan sin conectar.
- **Firmware**: el dock ya se detecta por VBUS (`en_casa`/`upa`). Leer el VL53L0X por IO17/IO18 todavía no está en el firmware.

## Armado

1. **Piezas de prueba primero** (ver la sección siguiente). Corregí `parametros.py`, corré `generar.py` y los tests.
2. **Dock.** Calentá y meté los 4 insertos desde abajo (agujeros de las esquinas). Soldá los cables a los dos pogo macho, pasalos por el pozo que baja de la placa hasta el canal y pegá los pogos con los resortes asomando `POGO_RECORRIDO` de la placa. Marcá cuál es VBUS.
3. **Imanes.** Decidí una polaridad y respetala: en el domo, los dos imanes de la izquierda (mirando el puck de frente) con el norte para afuera y los dos de la derecha con el sur; en el dock, al revés en cada posición (cada imán atrae al que tiene enfrente). Así el puck sólo se pega derecho. Pegalos a ras con cianoacrilato.
4. **VL53L0X** en su bolsillo, detrás de la ventana del frente, con el sensor centrado en la ventana. El regulador y sus capacitores, en el canal. **USB-C** en su bolsillo de atrás, con la boca en el agujero de la pared; pegalo con epoxi (es lo que más fuerza recibe).
5. **Probá el dock solo**: enchufado, medí 5 V entre los pogos VBUS y GND (y que no estén al revés), y ~3,3 V en SDA y SCL.
6. **Lastre**: arandelas o monedas en las dos cavidades, trabadas con un poco de silicona o cola caliente para que no suenen. Cerrá con la base: 4 M2 x 6. Si querés, patitas de goma.
7. **Puck.** Sacá los tres tornillos de la tapa trasera de la -B (la tapa queda). Enchufá la ficha de la batería y la del parlante por las ventanas de la tapa, y la tira de 8 pines con los cuatro cables (IO17, IO18, GND, VBUS) en el header. En el domo: pogos hembra a ras de la espalda (pegados, VBUS donde corresponde), Schottky y resistencias en los cables con termocontraíble, parlante boca abajo sobre la rejilla (con un burlete de espuma alrededor de la boca), la batería arriba con cinta de espuma. Cerrá el domo contra la -B y atornillá los tres M2 x 12: la cabeza baja por el pozo de cada columna.
8. **Probá el conjunto**: con el puck en el dock y el dock enchufado, Clawdin tiene que mostrar `en_casa`.

## Qué medir primero (piezas de prueba)

| Pieza | Qué te dice | Qué corregir |
|---|---|---|
| `prueba_imanes_pogo` | Cuál de los tres alojamientos (1, 2 y 3 marquitas = Ø4,0 / 4,2 / 4,4) agarra bien el imán sin pegamento; si los pogos entran en sus bolsillos; si el inserto entra derecho. | `IMAN_ALOJAMIENTO`, `POGO_HOLGURA`, `POGO_MACHO`, `POGO_HEMBRA`, `INSERTO` |
| `prueba_anillo` | Si la -B entra con un juego chiquito (0,3 por lado). Si queda floja o no entra, tu impresora agranda o achica. | `HOLGURA_ENCASTRE` |
| `prueba_postes` | Apoyá la cara de arriba (la que no tocó la cama) contra la tapa trasera de la -B, con la muesca arriba: los tres tornillos tienen que caer en los postes, y las ventanas sobre el header, las fichas de batería y parlante y (si los hay) los agujeros de los micrófonos. | `POSTES`, `HEADER_B`, `CONECTOR_BAT`, `CONECTOR_SPK`, `MICROFONOS`, `MIC_CONDUCTOS` |
| `prueba_cuna` | La rebanada de la cuna y las pinzas a la altura de la -B: el puck se apoya con juego, el USB-C y la ranura TF caen en los rebajes, los botones no se aprietan. | `USB_DESDE_FRENTE`, `BOTON_PWR_ANGULO`, `BOTON_BOOT_ANGULO`, `PINZA_ABRAZO` |

## Probar con la placa

Las medidas confirmadas salen de los dibujos acotados de Waveshare (placa sola y con la carcasa -B: Ø46 de la placa, Ø51 x 12,1 de la -B, los tres postes M2 de 3,5 de alto en (0; 20,5) y (±13,75; −14,7), el header a 18,7 abajo del centro); cada una tiene su fuente en `FUENTES` de [`parametros.py`](parametros.py). Las demás están estimadas, y un test verifica que todas estén en esta lista:

- [ ] `CARCASA_TAPA_A_POSTE`: desde la cara de atrás de la -B hasta la punta de los postes. Define dónde queda la cabeza del M2 x 12 (hoy muerde 3 mm de los 3,5 del poste). Si el tornillo no llega o toca fondo, cambiá esto (o el largo del tornillo).
- [ ] `MICROFONOS`: posición de los dos micrófonos (medidos en píxeles sobre el dibujo) y, sobre todo, **por dónde escucha la -B**: si tiene agujeros en la tapa trasera, los conductos del borde del domo los sacan al costado; si los tiene en el costado, se pueden apagar con `MIC_CONDUCTOS`.
- [ ] `USB_DESDE_FRENTE`: profundidad del USB-C en la -B (para el rebaje de la pinza).
- [ ] `CONECTOR_BAT` y `CONECTOR_SPK`: dónde asoman las fichas por la tapa de la -B.
- [ ] `DOMO_HUECO_CABLES`: cuánto sobresalen de la tapa de la -B las fichas MX1.25 y la tira de pines (hoy 3 mm).
- [ ] `BOTON_PWR_ANGULO` y `BOTON_BOOT_ANGULO`: dónde están los botones en el costado de la -B (las pinzas los esquivan por 8° o más).
- [ ] `BATERIA` y `BATERIA_ALT_ESPESOR`: la LiPo que llegue (503030 o 403030).
- [ ] `PARLANTE`: medidas del 2030 y dónde tiene la boca (la rejilla está en el centro de la cara).
- [ ] `POGO_MACHO`, `POGO_HEMBRA` y `POGO_RECORRIDO`: cuerpos de los RTLECS 2P y cuánto asoman los resortes.
- [ ] `VL53_PLACA`, `VL53_COMPONENTES` y `VL53_SENSOR_ALTURA`: el módulo que llegue.
- [ ] `USBC_PLACA` y `USBC_BOCA_ALTURA`: la plaquita de USB-C (varían mucho según el vendedor).
- [ ] `INSERTO`: el agujero que pide tu marca de insertos.
- [ ] `LASTRE_LLENADO`: cuánto acero entra de verdad en las cavidades (con 60 % entran ~110 g).
- [ ] `MASA_CARCASA_PLACA`, `MASA_BATERIA`, `MASA_PARLANTE` y `MASA_POGO`: pesarlos.
- [ ] `PLA_LLENADO_EFECTIVO` y `PLA_LLENADO_FINO`: pesar las piezas impresas.
- [ ] Que la cara se vea derecha con el USB-C a la izquierda (el diseño supone el header abajo).
- [ ] Que con el dock enchufado el AXP2101 vea VBUS a través del Schottky (`en_casa`) y cargue la batería.
- [ ] Que el VL53L0X responda en IO17/IO18 con el puck en el dock (cuando exista el código).
- [ ] Que el parlante se escuche bien con el puck apoyado (sale por el rebaje y la canaleta de la placa) y que el micrófono escuche por los conductos.

## Estabilidad

Con 100 g de lastre, el centro de masa del conjunto queda 28 mm adentro del borde de la base y vuelca recién inclinándolo 49°. Lo que hace falta de verdad es el lastre contra los dedos: un empujón perpendicular a la pantalla, en su borde de arriba, lo vuelca hacia atrás a partir de **1,7 N con lastre** y 1,25 N sin él (un toque firme o un deslizamiento anda por 1 a 1,5 N). Lo calcula `analisis.py`; los tests piden al menos 10 mm de margen, 20° de vuelco y 1,5 N.

## Cómo está hecho

| Archivo | Qué hay |
|---|---|
| `parametros.py` | Todas las medidas, con su estado (`confirmada`, `MEDIR`, `diseño`) y su fuente. Los marcos de referencia del puck (a, b, c) y del dock (x, y, z). |
| `geometria.py` | Cajas, cilindros, revoluciones, el marco del puck dentro del dock (30°). |
| `piezas.py` | Cada pieza, y los modelos de referencia (la -B con sus botones, batería, parlante, imanes, pogos) para el conjunto y los tests. |
| `analisis.py` | Masas, centro de masa, apoyo, vuelco, empujón, paredes. |
| `render.py` | Un rasterizador con z-buffer en numpy (sin OpenGL) para los PNG. |
| `generar.py` | Escribe los STL, el 3MF y los PNG, y muestra las cuentas. |
| `tests/` | La suite `cad`. |

Para regenerar:

```
python -m venv design/3d/.venv
design/3d/.venv/Scripts/python -m pip install -r design/3d/requirements.txt
design/3d/.venv/Scripts/python design/3d/generar.py
```

Los tests corren con `tools/run_tests.py --only cad` (usa `design/3d/.venv` si existe; sin manifold3d, los tests de las piezas se saltean con un aviso). Verifican: mallas cerradas, manifold y de una pieza; que entren en la cama de 220 x 220 y apoyen en z = 0; primera capa grande; holgura de 0,3 entre el puck y cada pinza y la cuna; que las pinzas no toquen botones, USB-C ni la ranura TF; alojamientos de imanes de 4,2 x 2,1 (ni más anchos ni más hondos) y enfrentados; batería y parlante adentro del domo; columnas y tornillos; paredes de 1,6 mm donde corresponde (costado, fondo y chaflán del domo, placa de apoyo, frente del sensor, paredes del lastre y del USB-C); voladizos; lastre de 100 g; centro de masa y vuelco; que nada del conjunto se pise y nada del dock tape la pantalla; y que los STL del repo sean los que salen del código.

Lo que no verifican: que una impresora de verdad respete las holguras, la resistencia de las piezas, el sonido y el micrófono a través del domo, ni nada eléctrico.
