# Piezas impresas de Clawdin

Clawdin vive en dos partes:

- **El puck**: la placa con su carcasa original **-B** de Waveshare y un **domo trasero** impreso, atornillado con tres M2 a los postes de la placa. Adentro van la batería y el parlante, apilados. Atrás tiene dos pares de contactos pogo, imanes escondidos detrás de una piel de 0,7 mm y un diente (la chaveta) a las 6. Mide Ø51 y 28 mm de espesor (12,1 de la -B + 15,9 del domo).
- **El dock**: Clawd en vóxeles, el sprite de `studio/js/pixel.js` hecho cangrejo de escritorio. Las pinzas abrazan el puck reclinado 30°, la placa de atrás lo alinea con los imanes y la chaveta, los pogos le pasan 5 V y un bus I2C, y adelante, entre las patitas, un VL53L0X te ve llegar. Abajo lleva lastre, patitas de goma y entra un USB-C. Funciona, pero de frente parece un bloque: hay [tres variantes estéticas para elegir](#cómo-se-ve-tres-variantes-para-elegir), con lo mecánico igual.

Todo sale de código paramétrico en Python ([manifold3d](https://github.com/elalish/manifold)): cambiás una medida en [`parametros.py`](parametros.py), corrés `generar.py` y salen los STL, los 3MF y los renders nuevos. Los tests (suite `cad`) verifican mallas, holguras, paredes, voladizos, imanes, cómo sale el puck, el sensor, el USB-C y la estabilidad.

![Clawdin en su dock](png/conjunto.png)

## Las piezas

| Pieza | STL | Cómo se imprime | Soportes |
|---|---|---|---|
| Domo trasero del puck | `stl/puck_domo.stl` | Cara trasera (pogos, rejilla) en la cama | No |
| Cuerpo del dock | `stl/dock_cuerpo.stl` | Parado, con lo de abajo en la cama (lastre, canal y bolsillos quedan abiertos a la cama) | No |
| Cuerpo del dock, variantes A, B y C | `stl/variantes/dock_cuerpo_A.stl` (`_B`, `_C`) | Igual que el cuerpo. Son para mirarlas en el slicer: para imprimir una, elegila con `ESTILO` (ver abajo) | No |
| Base del dock | `stl/dock_base.stl` | Acostada, con los alojamientos de las cabezas de los tornillos para abajo | No |
| Prueba: imanes, pogos, inserto | `stl/prueba_imanes_pogo.stl` | Acostada, alojamientos para arriba (como en el domo) | No |
| Prueba: anillo | `stl/prueba_anillo.stl` | Acostado | No |
| Prueba: postes | `stl/prueba_postes.stl` | Acostado | No |
| Prueba: pinzas | `stl/prueba_pinzas.stl` | Parada, como el dock (es una rebanada horizontal del cuerpo) | No |
| Prueba: placa | `stl/prueba_placa.stl` | Parada, como el dock (es un trozo del cuerpo) | No |

¿Y los ojos? Están en la pantalla: el puck es la cara de Clawd (los dos ojos naranjas del firmware), así que el dock no lleva ojos impresos. Todo se imprime en coral, salvo la base de las variantes, que va en grafito (ver abajo).

Hay dos 3MF, cada uno con sus piezas ya acomodadas en una cama de 220 x 220: `stl/clawdin_pruebas.3mf` (las cinco de prueba, que van primero) y `stl/clawdin_piezas.3mf` (domo, cuerpo y base).

Ninguna pieza necesita soportes, pero la impresora sí tiene que "puentear" algunos techos. Son puentes rectos entre dos paredes: el del bolsillo del USB-C (15 mm), el del VL53L0X (26 mm, inclinado 20° porque el sensor mira para arriba), el del canal (6 mm), el del rebaje del enchufe USB-C, la ventana del sensor, los alojamientos de los imanes del dock, los fondos de los insertos y los pisos de los alojamientos de las cabezas de los tornillos. Los bolsillos de los pogos del dock y la cavidad de los cables de atrás quedan en una cara a 60°: su techo es un voladizo corto (5,4 mm) que puede salir un poco caído. Como los pogos se pegan, no importa, pero `prueba_placa` lo muestra antes. El techo del lastre y los chaflanes de los brazos son a 45°. Un test (`test_sin_voladizos_nuevos`) agrupa los voladizos, verifica que cada uno sea uno de los de esta lista y no crezca, y falla si aparece uno nuevo de más de 3 mm².

### Previsualizaciones

| | |
|---|---|
| ![El dock](png/dock.png) | ![El puck](png/puck.png) |
| [`png/dock.png`](png/dock.png): cuna, pinzas, placa de apoyo, la vista de abajo con los bolsillos numerados (los números del armado) y la base | [`png/puck.png`](png/puck.png): la espalda del domo, el domo por dentro con el parlante y la batería en su lugar, el despiece y el puck armado |
| ![Piezas de prueba](png/pruebas.png) | |
| [`png/pruebas.png`](png/pruebas.png): las piezas de prueba | |

La vista "como lo ves vos" de `png/conjunto.png` es la de quien está sentado frente al escritorio: de frente y desde 30° arriba, perpendicular a la pantalla.

## Cómo se ve: tres variantes para elegir

**El dock que va es la variante A** (`ESTILO = "A"`, elegida el 5 de octubre de 2026): los STL, los 3MF y los PNG de la carpeta salen con ella. El primer dock (`ESTILO = "actual"`) anda, pero de frente parece un bloque y no el cangrejo. Las variantes A, B y C se leen como Clawd, el sprite `CLAWD` de `studio/js/pixel.js`: un cuerpo ancho, las pinzas a los costados y cuatro patitas finas en dos pares, con un hueco al medio. Los ojos los sigue poniendo la pantalla.

![Las tres variantes y el dock de hoy, de frente, en la misma escala](png/variantes.png)

[`png/variantes.png`](png/variantes.png) tiene las tres y el dock de hoy con el mismo encuadre, en tres filas: con la cara de siempre (fondo negro y ojos naranjas), con la cara naranja y con la cara naranja sin las líneas de las aristas. La última fila es la más parecida a una pieza impresa de un solo color: ahí las aristas casi no se ven, sólo los saltos de profundidad y la sombra.

**La cara pesa más que la variante.** Con la cara de siempre, la pantalla es un disco negro grande en el medio del cuerpo coral, y cualquier variante se lee como "una caja con una pantalla redonda". El firmware ya tiene el estilo `OrangeBody` (`firmware/face`): la pantalla entera coral (#D97757, el mismo naranja del PLA) y los ojos oscuros, como el sprite. Con ella, la pantalla se funde con el cuerpo y se lee Clawd en las cuatro, también en el dock de hoy. Usarla en el dock es una decisión del firmware (gasta un poco más y gasta el OLED más parejo), no de estas piezas.

| | A: fiel al sprite | B: saluda | C: pinzas de cangrejo | Hoy |
|---|---|---|---|---|
| Cómo es | El sprite tal cual, con píxeles de 7,3 mm. El cuerpo (12 x 8 píxeles) rodea la pantalla, los bracitos-pinza de 2 x 2 salen a media altura y abrazan el puck, y las cuatro patitas quedan sueltas adelante, con el hueco del medio. | La pantalla es la cara y el cuerpo apenas la enmarca: tiene el ancho de hoy, con píxeles de 5,5 mm. Los brazos suben por los costados, separados del cuerpo, y las pinzas, abiertas, saludan a la altura de la cabeza. | Mi propuesta: un cuerpo más angosto que el de A (10 píxeles de 7,3) y, a los costados de la cara, dos pinzas grandes y abiertas, sostenidas por la muñeca. Es el más cangrejo de los tres. | El bloque con las pinzas en V. |
| Lámina (de frente, con la cara naranja, de 3/4 y de costado) | [`png/variante_A.png`](png/variante_A.png) | [`png/variante_B.png`](png/variante_B.png) | [`png/variante_C.png`](png/variante_C.png) | [`png/conjunto.png`](png/conjunto.png) |
| Cuerpo del dock (ancho x fondo x alto) | 117 x 70 x 68 mm | 110 x 70 x 70 mm | 117 x 70 x 68 mm | 88 x 70 x 54 mm |
| PLA del cuerpo | ~104 g | ~70 g | ~82 g | ~64 g |
| Conjunto armado, con lastre | ~293 g | ~259 g | ~270 g | ~252 g |
| Empujón en el borde de arriba de la pantalla: vuelca / patina | 1,83 / 3,04 N | 1,59 / 2,69 N | 1,67 / 2,81 N | 1,56 / 2,63 N |
| Empujón en lo más alto del cuerpo: vuelca de frente / de costado | 1,72 / 1,54 N | 1,43 / 1,33 N | 1,57 / 1,42 N | 2,27 / 1,64 N |
| Sacar el puck y apretar PWR | Se llega con el dedo (alivio alrededor del puck) | Igual | Igual | Libre arriba de las pinzas |

Lo mecánico es lo mismo en las cuatro: la cuna, la parte de las pinzas que abraza el puck, la placa con imanes y pogos, el USB-C, el lastre, la base y las patitas de goma. Cambia el volumen de afuera y, en las variantes, el VL53L0X va un píxel más atrás (abajo, "el hueco del medio").

**Estabilidad.** Donde más se toca, el borde de arriba de la pantalla, las tres aguantan un empujón algo más fuerte que el dock de hoy: pesan más y casi todo ese peso va adelante del borde de atrás del apoyo. Pero son más altas (el cuerpo rodea la cara) y B y C, más livianas que A: empujadas en lo más alto del cuerpo (la punta de una pinza, el borde de arriba), vuelcan antes que el dock de hoy, y B, la más alta y liviana, a partir de ~1,3 N de costado. Es un roce firme arriba de todo, no un toque en la pantalla; los tests piden 1,4 N de frente y 1,3 N de costado ahí, y 1,5 N en la pantalla.

**El puck no pivota sobre la placa.** En las variantes la placa sigue detrás de todo el puck: los resortes de los pogos (abajo) no lo pueden hacer pivotar sobre el borde de arriba de la placa y un toque arriba de la pantalla lo aprieta contra ella. En el dock de hoy la placa termina en b = 19 mm, 6,5 mm debajo del borde del puck: con imanes N35 y sin contar los imanes propios de los pogos, los imanes le ganan a los resortes por poco (52,8 contra 50,1 N·mm) y un toque de ~0,4 N en el borde de arriba alcanzaría para despegar los pogos de abajo. Con los imanes de los pogos (`POGO_IMAN_N`, a medir) sobra; está en "Probar con la placa".

**Por qué se lee como Clawd.** Mirando "como lo ves vos" se mira perpendicular a la pantalla, así que lo que se ve es el plano de la pantalla (las coordenadas a y b del puck). Cada variante es un dibujo de píxeles en ese plano, en `CLAWD_ESTILOS` de [`parametros.py`](parametros.py), y de frente se ve tal cual. Un test lo verifica tirando un rayo por cada píxel. Con estas letras:

- `#`: el cuerpo, que baja hasta la base y llega hasta el fondo;
- `P`: una pinza o un brazo. Si no tiene nada abajo, lo sostiene un chaflán a 45° hacia su vecino, 3 mm más atrás que la pinza (`CHAFLAN_RETIRO`) y unido a ella con un bisel: de frente, una línea de sombra separa la pinza de lo que la sostiene;
- `l`: una pata, que llega hasta el borde de adelante de la base;
- `h`: un hueco. Abajo del cuerpo, la pared retrocede un píxel con un chaflán: se ve una franja oscura y las patitas quedan sueltas. Junto a los insertos de adelante el hueco se recorta y deja 1,6 mm alrededor (si casi no queda hueco, el código avisa). Frente al sensor sólo se puede si el estilo dice `"sensor_atras": True`: el VL53L0X va un píxel más atrás, con la misma pared adelante, y mira por el hueco del medio. Las tres variantes lo usan, así que las cuatro patitas quedan sueltas, con el hueco ancho al medio, como el sprite. Un test mide que cada hueco quede por lo menos 3 mm más atrás que las patas.

Como en el dock de hoy, todo el frente queda 1 mm detrás de la pantalla (`FRENTE_LIBRE`): nada se pone delante de la cara. Arriba de las pinzas, alrededor del puck, las variantes dejan 15 mm de luz hasta 8 mm detrás de la pantalla (`ALIVIO_DEDOS`): entra la yema de un dedo para volcar o deslizar el puck (hasta ±45° de las 12) y se llega al botón PWR. De frente se ve como un nicho alrededor de la cara. La base de las variantes va en PLA grafito (`BASE_GRAFITO`): con la base coral, entre las patas y a los costados del cuerpo se ve una tarima clara; oscura, se lee como el piso. Si la preferís coral, poné `BASE_GRAFITO = False`.

**Cómo elegir una:**

1. Mirá [`png/variantes.png`](png/variantes.png) (las tres y el dock de hoy, de frente, en la misma escala) y la lámina de cada una. Para verla en 3D, abrí `stl/variantes/dock_cuerpo_A.stl` (o `_B`, `_C`) en el slicer.
2. En [`parametros.py`](parametros.py), cambiá `ESTILO` (hoy `"A"`) por `"B"`, `"C"` o `"actual"`.
3. Corré `generar.py` y los tests. `stl/dock_cuerpo.stl`, `prueba_pinzas.stl`, `prueba_placa.stl`, los 3MF (con la base en grafito) y los PNG salen con esa variante. El domo, la base y las otras piezas de prueba no cambian.

Para retocar una, cambiá su dibujo o el tamaño del píxel en `CLAWD_ESTILOS`, regenerá y corré los tests: te avisan si algo dejó de entrar, de sostenerse o de imprimirse sin soportes.

**Al imprimir:** A y C miden 117 mm de ancho (las pinzas asoman 13 mm de cada lado de la base) y B, 110 mm. Las tres entran en la cama de 220 x 220 y no agregan voladizos: las pinzas se sostienen con chaflanes a 45°, y las de B, además, en el brazo. Con el sensor un píxel más atrás se corren el techo de su bolsillo, la ventana y el techo del canal; la ventana queda un poco más grande (un voladizo de 60 mm² contra 42) y la punta del techo del sensor entra en `prueba_placa`. Con 15 % de relleno, A lleva ~40 g más de PLA que el dock de hoy, C ~18 g y B ~6 g, más ~21 g de PLA grafito para la base.

**Preguntas abiertas para el firmware** (no se tocan acá): con la cara naranja se lee mejor (ver arriba). Además, los ojos del dock quedan juntos y chicos para el cuerpo que los rodea: sus centros están a 14,6 mm, el 17 % del cuerpo de A, cuando en el sprite son el 58 %. Se podría probar en el mockup un modo dock con los ojos más separados (unos 25 mm entre centros).

## Impresión

| | |
|---|---|
| Material | PLA coral (~#D97757, el naranja de Clawd), unos 125 g en total (cuerpo 64, base 21, domo 11 y ~27 de las pruebas). La -B queda negra: el puck es negro con la espalda coral. Si elegís una variante, la base va en PLA grafito (~21 g) y el cuerpo pesa más (ver la tabla de las variantes). |
| Capa | 0,2 mm (primera capa 0,2). Boquilla 0,4. |
| Paredes | 4 perímetros (1,6 mm). Arriba y abajo, 5 capas. |
| Relleno | Domo y base: 20 % (con 4 perímetros quedan casi macizos). Cuerpo del dock: 15 % gyroid. |
| Temperaturas | Las del PLA que uses. Los insertos se ponen con el soldador a ~220 °C. |
| Cama | Todas entran en 220 x 220. El cuerpo del dock es la más grande: 88 x 70 x 54. |
| Orden | Primero las piezas de prueba (`clawdin_pruebas.3mf`, una hora y media más o menos), después el resto. |

Con las medidas de hoy, el conjunto armado pesa ~252 g: 64 g el cuerpo del dock, 21 g la base, 65 g el puck armado (con 11 g del domo) y 100 g de lastre. Las masas de las piezas impresas son estimadas con `PLA_LLENADO_EFECTIVO`: pesalas después de imprimir.

## Lista de materiales

| Cant. | Qué | Para qué |
|---|---|---|
| 1 | Waveshare ESP32-S3-Touch-AMOLED-1.75**-B** (con carcasa) | El puck |
| 1 | LiPo 503030 (~400 mAh, 5 x 30 x 30) con ficha MX1.25 2P, o 403030 (~300 mAh) | Batería, adentro del domo |
| 1 | Parlante 2030 (20 x 30, 8 Ω, ~1 W) con ficha MX1.25 2P | Adentro del domo, mirando a la rejilla |
| 3 | Tornillos M2 x 12 de cabeza cilíndrica ranurada, DIN 84 / ISO 1207 (cabeza de 1,3 mm) | Domo → postes de la placa (reemplazan los tres de la tapa de la -B) |
| 4 (+1) | Tornillos M2 x 6 DIN 84 / ISO 1207 | Base del dock → insertos; uno más para la pieza de prueba |
| 4 (+1) | Insertos M2 a calor (agujero 3,2 x 4) | En el cuerpo del dock; uno más para la pieza de prueba |
| 8 (+5) | Imanes de neodimio Ø4 x 2 (N35 a N52) | 4 en el domo y 4 en el dock; cinco más para las piezas de prueba |
| 2 pares | Contactos pogo magnéticos RTLECS 2P (macho y hembra) | Machos (resortes) en el dock, hembras (planas) en el puck |
| 1 | Módulo VL53L0X (GY-530 o similar) | Sensor de distancia mirando al usuario |
| 1 | Regulador 3,3 V chico (MCP1700-3302E en TO-92 o HT7333) + 2 capacitores de 1 µF | Alimenta el VL53L0X a 3,3 V (ver cableado) |
| 1 | Fusible reseteable (PTC, polyfuse) de 0,5 A | En el VBUS del dock, antes de los pogos |
| 1 | Plaquita USB-C hembra con resistencias CC de 5,1 kΩ | Entrada de 5 V del dock |
| 1 | Diodo Schottky SS34 (3 A, 40 V) o 1N5819 (1 A) | En serie con VBUS, adentro del puck |
| 2 | Resistencias de 100 Ω (opcional) | En serie con SDA y SCL, adentro del puck |
| 1 | Tira de pines macho de 8, paso 2,54 (mejor acodada o de perfil bajo) | Para soldar los cables y enchufarla entera en el header |
| ~1 m | Cable de silicona AWG 26–28 (4 colores) | Pogos, sensor, USB-C |
| ~110 g | Balines de acero de 4,5 mm (los de aire comprimido) | Lastre. Arandelas o monedas **no**: por la forma de las cavidades entran apenas 37 a 72 g |
| 4 | Patitas de goma autoadhesivas Ø8 x 2 (tipo Bumpon) | **Obligatorias**: sin ellas el PLA patina sobre la mesa |
| | Termocontraíble, cinta doble faz de espuma, burlete de espuma fino, cianoacrilato, epoxi, silicona o cola caliente | Varios (ver el armado) |
| | Herramientas: soldador (con una punta para los insertos), téster, destornillador plano chico para M2, pinza de puntas | |

Si conseguís M2 Allen (DIN 912, cabeza de 2,0 mm) en lugar de DIN 84, cambiá `TORNILLO_CABEZA` a `(3.8, 2.0)` y regenerá: si no, la cabeza asoma 0,7 mm por debajo de la base.

## Cableado

```
DOCK
  USB-C VBUS ──[PTC 0,5 A]──┬────────────────────────── pogo VBUS
                            └── LDO IN
  LDO OUT ───────────────────── VL53L0X VIN
  USB-C GND ──┬──────────────────────────────────────── pogo GND
              ├── LDO GND
              └── VL53L0X GND
  VL53L0X SDA ───────────────────────────────────────── pogo SDA
  VL53L0X SCL ───────────────────────────────────────── pogo SCL
  (1 µF entre LDO IN y GND y otro entre LDO OUT y GND, pegados al LDO;
   XSHUT y GPIO1 del VL53L0X quedan sin conectar)

PUCK (tira de 8 en el header; pin 1 = IO18 ... pin 8 = VBUS)
  pogo VBUS ──▶|────────── pin 8 VBUS    (Schottky: ánodo al pogo, la raya hacia el header)
  pogo GND  ────────────── pin 7 GND
  pogo SDA  ──[100 Ω]───── pin 2 IO17
  pogo SCL  ──[100 Ω]───── pin 1 IO18
```

Pin a pin:

| Desde | Hasta | Notas |
|---|---|---|
| USB-C VBUS (dock) | PTC → pogo VBUS y LDO IN | El PTC corta si algo pone en corto los pogos |
| USB-C GND (dock) | pogo GND, LDO GND, VL53L0X GND | |
| LDO OUT | VL53L0X VIN | Mirá el pinout en la hoja de datos de tu regulador: en el MCP1700 en TO-92 es GND-IN-OUT |
| Capacitores de 1 µF | Uno entre LDO IN y GND y otro entre LDO OUT y GND | Pegados al LDO |
| VL53L0X SDA / SCL | pogo SDA / pogo SCL | |
| pogo VBUS (puck) | ánodo del Schottky; cátodo (la raya) → pin 8 VBUS | |
| pogo GND (puck) | pin 7 GND | |
| pogo SDA (puck) | 100 Ω → pin 2 IO17 | |
| pogo SCL (puck) | 100 Ω → pin 1 IO18 | |

- **Qué contacto es cuál.** Los dos pares van uno arriba del otro, en el medio, abajo de la cara trasera. Mirando el dock de frente, el par de abajo es **VBUS (izquierda) y GND (derecha)**; el de arriba, **SDA (izquierda) y SCL (derecha)**. Al lado del contacto VBUS hay un **píxel hundido**, en la placa del dock y en la espalda del domo: ahí va VBUS. En la espalda del domo se ve al revés (VBUS a la derecha del par de abajo), porque es el espejo; el píxel lo marca igual.
- **El puck sólo apoya derecho.** La chaveta del domo (el diente de las 6) entra en la ranura de la cuna: el puck no puede girar y los pogos quedan enfrentados.
- **El Schottky va en el puck**, entre el pogo y el pin VBUS. Así, cuando el puck se carga por su propio USB-C, los contactos de su espalda no tienen 5 V, y el dock nunca le devuelve corriente a la placa. VBUS queda en ~4,6 V: le alcanza al AXP2101 para cargar y para detectar el dock (`en_casa`).
- **El PTC va en el dock.** Los pogos del dock sí tienen 5 V siempre que está enchufado, con VBUS y GND al lado y los imanes cerca, que atraen clips y ganchitos. El fusible reseteable corta un cortocircuito y se rearma solo.
- **Riesgo: el header tiene 3V3, GND y VBUS juntos, y una tira se puede enchufar mal.** Una tira recta de 8 pines no tiene traba: entra corrida una posición (con un pin afuera) o girada 180°, y en los dos casos mete VBUS en un pin que no es el suyo y puede quemar la placa. El Schottky no evita eso. Entonces:
  1. Soldá los cables a la tira en los pines 1 (IO18), 2 (IO17), 7 (GND) y 8 (VBUS), y pintá el extremo del pin 8 en la tira **y** en la tapa de la -B, al lado del pin VBUS.
  2. Al enchufarla, fijate que los 8 pines entren y que no quede ninguno afuera, y que las dos marcas queden juntas.
  3. Antes de apoyar el puck en el dock por primera vez, con el téster en continuidad: el pogo GND del puck tiene que pitar con la carcasa metálica de su USB-C; el pogo VBUS no tiene que pitar con ella; y el pogo VBUS tiene que dar una caída de diodo (~0,2–0,4 V en la escala de diodos) hacia el pin VBUS del header.
  4. Recién ahí, una gota de epoxi para que la tira no se mueva.
  Si cuando llegue la placa la ventana de la tapa de la -B resulta justa para el header, anotalo: ahí sí sirve de traba contra el corrimiento (no contra el giro).
- **El bus I2C del dock va aparte (IO17/IO18), no al bus principal.** Los pads SDA/SCL de la placa son el bus del táctil, el códec y el AXP2101: con los contactos al aire en la espalda, una moneda o un clip lo dejarían colgado. Según los `config.h` de xiaozhi y la serigrafía del header, IO17 e IO18 están libres en las dos variantes (en la 1.75C, IO16 es el MCLK del audio); **confirmalo con el esquemático de Waveshare** antes de soldar (está en la lista de abajo). Las resistencias de 100 Ω limitan la corriente si algo toca los contactos.
- **El VL53L0X a 3,3 V.** Los módulos tipo GY-530 o Adafruit llevan las resistencias de pull-up del I2C a VIN: con VIN = 5 V, el ESP32 vería 5 V en IO17/IO18. Por eso va alimentado con el regulador de 3,3 V desde VBUS (el regulador va envuelto en termocontraíble en el canal). Medí: con el dock enchufado, SDA y SCL en reposo tienen que dar ~3,3 V, nunca 5.
- **Firmware**: el dock ya se detecta por VBUS (`en_casa`/`upa`). Leer el VL53L0X por IO17/IO18 todavía no está en el firmware.

## Armado

Los números entre paréntesis son los de la vista de abajo de [`png/dock.png`](png/dock.png).

1. **Piezas de prueba primero** (ver la sección siguiente). Corregí `parametros.py`, corré `generar.py` y los tests.
2. **Insertos.** Calentá y meté los 4 insertos desde abajo, en los cuatro agujeros redondos (6): dos adelante, al lado del bolsillo del sensor, y dos en las esquinas de atrás. Hacelo antes del lastre: la pared entre los insertos de atrás y el lastre es de 1,7 mm y se calienta.
3. **Pogos del dock.** Soldá un cable a cada pin de los dos pogo macho y pasá los cables por el pozo (5), que baja de la placa al canal (2). Pegá los pogos hasta el fondo de su bolsillo, con cianoacrilato: los resortes asoman ~0,8 mm de la placa. El contacto VBUS va del lado del píxel hundido.
4. **El resto del dock**, en este orden (los cables van por el canal):
   - el regulador con sus dos capacitores, envuelto en termocontraíble, en el canal (2);
   - el VL53L0X en su bolsillo (1), con los componentes mirando a la ventana y el sensor centrado en ella; el bolsillo está inclinado: el módulo apoya en su pared de adelante y queda mirando 20° para arriba;
   - la plaquita USB-C en su bolsillo de atrás (3), con el receptáculo contra la pared y la boca en el agujero. Pegala con epoxi: es lo que más fuerza recibe.
   Soldá según la tabla del cableado.
5. **Probá el dock solo**: enchufado, medí 5 V entre los pogos VBUS y GND (y que no estén al revés) y ~3,3 V en SDA y SCL, nunca 5.
6. **Imanes.** No hace falta saber cuál es el norte. Pegá los 4 del dock, a fondo en su alojamiento (quedan 1,3 mm hundidos; la cara de afuera queda a 1,4 mm de la placa): los dos de la izquierda con una cara para afuera y los dos de la derecha con la otra. Después, para cada posición del domo, apoyá un imán suelto sobre el del dock que le queda enfrente: la cara que se pega al del dock es la que va **hacia la espalda** del domo. Marcala con fibra antes de despegarlo y pegalo **desde adentro** del domo, a fondo, contra la piel de 0,7 mm. Pegá de a uno y alejá los demás, porque saltan. Así el puck sólo se pega derecho, y la atracción aprieta los imanes contra el plástico en lugar de arrancarlos.
7. **Lastre**: ~100 g de balines de acero en las dos cavidades (4), trabados con silicona o cola caliente para que no suenen ni se salgan. Cerrá con la base: 4 M2 x 6. Pegá las 4 patitas de goma en las esquinas de abajo, a ras de los bordes, centradas en (±35; 4,5) y (±35; 65,5) mm (desde el centro del borde de adelante): son el apoyo y lo que evita que patine.
8. **Puck.** Sacá los tres tornillos de la tapa trasera de la -B (la tapa queda). Enchufá la ficha de la batería y la del parlante por las ventanas de la tapa, y la tira de 8 pines con los cuatro cables (ver el riesgo del header más arriba). En el domo:
   - pogos hembra a ras de la espalda, pegados, con VBUS del lado del píxel hundido;
   - el Schottky y las resistencias en los cables, con termocontraíble;
   - el parlante **a lo ancho** (30 mm de izquierda a derecha, mirando el domo con la chaveta abajo), con la boca sobre la rejilla y un burlete de espuma alrededor de la boca;
   - la batería encima, **girada unos 21° en sentido horario** (mirando el domo por dentro con la chaveta abajo) y corrida 1 mm a la izquierda, entre las columnas, con cinta de espuma. Así queda en la imagen "por dentro" de [`png/puck.png`](png/puck.png). Si no entra, no la fuerces: un pinchazo en una LiPo es peligroso.
   Cerrá el domo contra la -B y atornillá los tres M2 x 12: la cabeza baja por el pozo de cada columna.
9. **Probá el conjunto**: hacé las mediciones de continuidad del header (paso 3 del riesgo), apoyá el puck desde arriba con la chaveta en la ranura y, con el dock enchufado, Clawdin tiene que mostrar `en_casa`.

**Para sacar el puck**, sostené el dock con una mano y con la otra volcá el puck hacia vos, tirando del borde de arriba: gira sobre el borde de la cuna y se despega. También sale deslizándolo para arriba o tirando derecho para adelante. Arriba del diámetro horizontal las pinzas son paredes rectas y no lo encierran. Hacen falta unos 2,0 N con imanes N35 y 2,7 N con N52, contando ~1 N por cada par de pogos magnéticos. Con una sola mano, el dock patina o se vuelca para adelante a partir de ~1,3 N: por eso hay que sostenerlo. Los imanes quedan a 2,1 mm uno del otro: pegados (a 0,2 mm) harían más de tres veces esa fuerza. Igual siguen apretando el puck con 2,7 N contra los 1,6 N de los resortes de los pogos.

## Qué medir primero (piezas de prueba)

| Pieza | Qué te dice | Qué corregir |
|---|---|---|
| `prueba_imanes_pogo` | Cuál de los tres alojamientos (1, 2 y 3 marquitas = Ø4,0 / 4,2 / 4,4) agarra bien el imán sin pegamento; si los pogos entran en sus bolsillos (la hembra pasante, con la boca contra la cama como en el domo); si el inserto entra derecho; y si la cabeza de tu tornillo M2 queda a ras en su alojamiento. | `IMAN_ALOJAMIENTO`, `POGO_HOLGURA`, `POGO_MACHO`, `POGO_HEMBRA`, `INSERTO`, `TORNILLO_CABEZA` |
| `prueba_anillo` | Si la -B entra con un juego chiquito (0,3 por lado), y **probá también el domo** cuando lo imprimas (la chaveta entra por la ranura del anillo). Si queda flojo o no entra, tu impresora agranda o achica. | `HOLGURA_ENCASTRE`, `DOMO_ACHIQUE`, `CHAVETA` |
| `prueba_postes` | Apoyá la cara de arriba (la que no tocó la cama) contra la tapa trasera de la -B, con la muesca arriba: los tres tornillos tienen que caer en los postes, y las ventanas sobre el header, las fichas de batería y parlante y (si los hay) los agujeros de los micrófonos. | `POSTES`, `HEADER_B`, `CONECTOR_BAT`, `CONECTOR_SPK`, `MICROFONOS`, `MIC_CONDUCTOS` |
| `prueba_pinzas` | Una rebanada del dock a la altura del USB-C, impresa parada como el dock (las capas escalonan igual). Apoyá la -B entre las pinzas: tiene que entrar con juego, el USB-C y la ranura TF tienen que caer en los rebajes y los botones no se tienen que apretar. También trae los dos imanes de arriba. | `HOLGURA_ENCASTRE`, `USB_DESDE_FRENTE`, `BOTON_PWR_ANGULO`, `BOTON_BOOT_ANGULO`, `PINZA_ABRAZO` |
| `prueba_placa` | El trozo del dock con la cuna, la ranura de la chaveta, dos alojamientos de imán, los bolsillos de los pogos y el píxel de VBUS, en la orientación del dock (la cara a 60°). Ahí se ve cómo salen los techos de los pogos, si los imanes entran a fondo y si el domo apoya con la chaveta en la ranura. | `IMAN_DOCK_HUNDIDO`, `POGO_MACHO`, `POGO_HOLGURA`, `CHAVETA` |

## Probar con la placa

Las medidas confirmadas salen de los dibujos acotados de Waveshare (placa sola y con la carcasa -B: Ø46 de la placa, Ø51 x 12,1 de la -B, los tres postes M2 de 3,5 de alto en (0; 20,5) y (±13,75; −14,7), el header a 18,7 abajo del centro), de hojas de datos o de la norma USB Type-C. Cada una tiene su fuente en `FUENTES` de [`parametros.py`](parametros.py). Las demás están estimadas, y un test verifica que todas estén en esta lista:

- [ ] `CARCASA_TAPA_A_POSTE`: desde la cara de atrás de la -B hasta la punta de los postes. Define dónde queda la cabeza del M2 x 12 (hoy muerde 3 mm de los 3,5 del poste). Si el tornillo no llega o toca fondo, cambiá esto (o el largo del tornillo).
- [ ] `MICROFONOS`: posición de los dos micrófonos (medidos en píxeles sobre el dibujo) y, sobre todo, **por dónde escucha la -B**: si tiene agujeros en la tapa trasera, los conductos del borde del domo los sacan al costado; si los tiene en el costado, se pueden apagar con `MIC_CONDUCTOS`.
- [ ] `USB_DESDE_FRENTE`: profundidad del USB-C en la -B (para el rebaje de la pinza).
- [ ] `CONECTOR_BAT` y `CONECTOR_SPK`: dónde asoman las fichas por la tapa de la -B.
- [ ] `FICHA`, `FICHAS_ASOMAN` y `TIRA_ASOMA`: cuánto ocupan y cuánto bajan hacia el domo las fichas MX1.25 enchufadas y la tira de 8 con los cables soldados (hoy 3 mm). Un test verifica que la batería no las pise: si lo medido no entra, falla. Ahí se puede usar una tira acodada, la batería 403030 o subir `DOMO_HUECO_CABLES`.
- [ ] `DOMO_HUECO_CABLES`: el hueco entre la batería y la tapa de la -B (hoy 3 mm).
- [ ] `BOTON_PWR_ANGULO` y `BOTON_BOOT_ANGULO`: dónde están los botones en el costado de la -B (las pinzas los esquivan por 8° o más).
- [ ] `BATERIA` y `BATERIA_ALT_ESPESOR`: la LiPo que llegue (503030 o 403030).
- [ ] `PARLANTE`: medidas del 2030 y dónde tiene la boca (la rejilla está en el centro de la cara).
- [ ] `POGO_MACHO`, `POGO_HEMBRA` y `POGO_RECORRIDO`: cuerpos de los RTLECS 2P y cuánto asoman los resortes.
- [ ] `POGO_RESORTE_N` y `POGO_IMAN_N`: la fuerza de los resortes y la de los imanes propios de cada par de pogos (con un dinamómetro o una balanza de cocina). Entran en el presupuesto de fuerzas: sujetar el puck y poder sacarlo.
- [ ] `VL53_PLACA`, `VL53_COMPONENTES` y `VL53_SENSOR_ALTURA`: el módulo que llegue.
- [ ] `USBC_PLACA` y `USBC_BOCA_ALTURA`: la plaquita de USB-C (varían mucho según el vendedor).
- [ ] `INSERTO`: el agujero que pide tu marca de insertos.
- [ ] `LASTRE_LLENADO`: cuántos gramos de balines entran de verdad en las cavidades (con 60 % entran ~109 g).
- [ ] `MASA_CARCASA_PLACA`, `MASA_BATERIA`, `MASA_PARLANTE` y `MASA_POGO`: pesarlos.
- [ ] `PLA_LLENADO_EFECTIVO` y `PLA_LLENADO_FINO`: pesar las piezas impresas.
- [ ] `PATITA` y `PATITA_MU`: las patitas que compres y cuánto agarran en tu escritorio (el dock no tiene que patinar con un toque firme en la pantalla).
- [ ] Que IO17 e IO18 estén libres de verdad: confirmarlo con el esquemático de Waveshare (lo de hoy sale de los `config.h` de xiaozhi y de la serigrafía), sobre todo que no los use el lector TF.
- [ ] Que la cara se vea derecha con el USB-C a la izquierda (el diseño supone el header abajo).
- [ ] Las mediciones del header antes de apoyar el puck por primera vez (ver "Riesgo" en el cableado), y si la ventana de la tapa de la -B traba la tira.
- [ ] Que con el dock enchufado el AXP2101 vea VBUS a través del Schottky (`en_casa`) y cargue la batería.
- [ ] Que el VL53L0X responda en IO17/IO18 con el puck en el dock (cuando exista el código), y que con el puck en el dock y **nadie adelante** mida lejos (más de 1 m), no la mesa ni el dock.
- [ ] Que el parlante se escuche bien con el puck apoyado (sale por el rebaje y la canaleta de la placa) y que el micrófono escuche por los conductos.
- [ ] Que el puck se saque como dice el armado (sosteniendo el dock) sin un tirón, y que apoyado quede firme con los pogos haciendo contacto.
- [ ] Con la variante que elijas impresa, a la luz del escritorio: que de frente se lea Clawd (los renders no tienen sombras) y que el puck entre y salga igual que con el dock de hoy, con el dedo en el nicho de arriba, y que se llegue a PWR. Antes, imprimí su `prueba_pinzas` (cambia con la variante).
- [ ] Comparar el naranja del AMOLED con la cara `OrangeBody` contra el PLA coral, a la luz de la oficina: si se funden, la cara naranja hace que cualquier variante se lea Clawd.
- [ ] En las variantes, que el VL53L0X (un píxel más atrás) siga viendo por el hueco del medio sin ver las patas ni la mesa.
- [ ] En el dock de hoy, con el puck apoyado: un toque en el borde de arriba de la pantalla no tiene que despegar los pogos de abajo (la placa termina 6,5 mm debajo del borde y, sin los imanes de los pogos, los imanes le ganan a los resortes por poco). Medí `POGO_IMAN_N`: con ~1 N por par sobra.
- [ ] Empujar de costado lo más alto de la variante elegida (B: ~1,3 N la vuelca) y decidir si alcanza o hace falta más lastre adelante.
- [ ] En B, darle un golpe de costado a la punta de un brazo: son postes de 5,5 x 11 mm impresos parados, y un golpe tira entre capas. Si se rompe, `"pinza_hondo": 3` o brazos de dos píxeles.
- [ ] En A y C, que las pinzas, que asoman 13 mm de cada lado de la base, no se enganchen ni hagan palanca, y que los chaflanes y biseles bajo las pinzas salgan bien sin soportes.

## Estabilidad

Con 100 g de lastre y apoyado en las patitas, el centro de masa del conjunto queda 27 mm adentro del borde del apoyo, y recién vuelca inclinándolo 46°. Lo que importa de verdad es cómo aguanta los dedos. Un empujón perpendicular a la pantalla, en su borde de arriba, lo vuelca hacia atrás a partir de **1,56 N con lastre** (1,16 N sin él) y lo hace patinar sobre las patitas a partir de 2,6 N. Un toque firme o un deslizamiento anda por 1 a 1,5 N. Sin las patitas, el PLA sobre la mesa patinaría con alrededor de 1 N: por eso son obligatorias.

Lo calcula `analisis.py`, que usa el lastre que entra o 100 g, lo que sea menos, y lo pone en el centro de las cavidades (más arriba que lo real: peor caso). Los tests piden al menos 10 mm de margen, 20° de vuelco y 1,5 N antes de volcar o de patinar. Las variantes y el empujón en lo más alto del cuerpo están en [la tabla de las variantes](#cómo-se-ve-tres-variantes-para-elegir). Si hace falta más margen, lo que más rinde es lastre más adelante. Bajo la cuna hay poco lugar libre (entre el VL53L0X, los insertos y el canal), así que quedaría para otra vuelta si el toque real resulta más fuerte.

## Paredes más finas que 1,6 mm (a propósito)

- `COLUMNA_PARED` (1,2 mm): alrededor del alojamiento de la cabeza de cada M2 x 12. La cabeza aprieta el piso de la columna, no la pared, y con 1,6 mm la batería no pasa entre las columnas.
- `MIC_TORRE`: 1,0 a 1,3 mm alrededor de la canaleta de cada micrófono. No hace fuerza.
- La piel de 0,7 mm detrás de los imanes del domo (3 o 4 capas): la atracción del dock aprieta el imán contra ella.
- La pared de 0,5 mm entre el rebaje del enchufe USB-C y el receptáculo, que queda agujereada por la boca. La plaquita va pegada con epoxi y la fuerza del enchufe la toma la pared de adelante de su bolsillo.

## Cómo está hecho

| Archivo | Qué hay |
|---|---|
| `parametros.py` | Todas las medidas, con su estado (`confirmada`, `MEDIR`, `diseño`) y su fuente. Los marcos de referencia del puck (a, b, c) y del dock (x, y, z). El estilo del dock (`ESTILO`) y el dibujo de cada variante (`CLAWD_ESTILOS`). |
| `geometria.py` | Cajas, cilindros, conos, revoluciones, el marco del puck dentro del dock (30°). |
| `piezas.py` | Cada pieza y los modelos de referencia para el conjunto y los tests: la -B con sus botones, batería, parlante, imanes, pogos, fichas y patitas. Los estilos del dock: `clawd()` arma el volumen de afuera a partir del dibujo y `con_estilo()` calcula todo con otra variante. |
| `analisis.py` | Masas, centro de masa, apoyo, vuelco, empujón y deslizamiento, fuerza de los imanes (modelo de cargas superficiales), lo que cuesta sacar el puck, voladizos. |
| `render.py` | Un rasterizador con z-buffer en numpy (sin OpenGL) para los PNG, con rótulos (y la misma escala para varias vistas). |
| `generar.py` | Escribe los STL, los 3MF y los PNG (también los de las variantes) y muestra las cuentas de este README. |
| `tests/` | La suite `cad`. |

Para regenerar (en Linux o macOS, `design/3d/.venv/bin/python` en lugar de `design/3d/.venv/Scripts/python`):

```
python -m venv design/3d/.venv
design/3d/.venv/Scripts/python -m pip install -r design/3d/requirements.txt
design/3d/.venv/Scripts/python design/3d/generar.py
```

Los tests corren con `tools/run_tests.py --only cad` (usa `design/3d/.venv` si existe; sin manifold3d, los tests de las piezas se saltean con un aviso). Todo lo que depende del dock corre una vez por estilo (el de hoy, A, B y C). Verifican:

- mallas cerradas, manifold y de una pieza;
- que entren en la cama de 220 x 220 y apoyen en z = 0, con la primera capa grande;
- la holgura de 0,3 entre el puck y cada pinza y la cuna, y que las pinzas no toquen botones, USB-C ni la ranura TF;
- que el puck salga volcándolo, deslizándolo para arriba o tirando de frente, y que la chaveta trabe el giro;
- los alojamientos de imanes de 4,2 x 2,1 (ni más anchos ni más hondos) y enfrentados, el modelo de fuerza de los imanes y el presupuesto de fuerzas (sujeta contra los resortes y se saca con 3 N o menos);
- la marca de VBUS en el puck y en el dock;
- batería y parlante adentro del domo, sin pisar las fichas ni la tira del header;
- columnas y tornillos;
- paredes de 1,6 mm donde corresponde (costado, fondo y chaflán del domo, alrededor de las cabezas, placa de apoyo, frente y techo del sensor, paredes del lastre y del USB-C);
- que el cono del VL53L0X no toque nada ni vea la mesa, y que entre entero un enchufe USB-C con el sobremoldeado más grande de la norma;
- voladizos agrupados y conocidos, el lastre, las patitas, el centro de masa, el vuelco, el empujón y el deslizamiento;
- que nada del conjunto se pise ni tape la pantalla, y que los STL y los 3MF del repo sean los que salen del código y estén acomodados en la cama;
- que las piezas del dock, leídas como un slicer (float32, vértices soldados), no tengan triángulos degenerados ni láminas de espesor cero, y que el cuerpo no quede volando sobre las esquinas pixeladas de la base;
- que el puck no pivote sobre el borde de arriba de la placa (momentos de imanes, peso y resortes de los pogos), que la yema de un dedo llegue al canto de la -B hasta ±45° de las 12 y un dedo al botón PWR, y el empujón en lo más alto del cuerpo, de frente y de costado;
- en las variantes: que A sea el sprite `CLAWD` tal cual, que los dibujos sean simétricos y tengan cuatro patitas en dos pares y pinzas a los costados, que de frente se vea el dibujo y las patitas queden sueltas (cada hueco, 3 mm más atrás que las patas), que el lastre siga encerrado con 1,6 mm de pared, que ningún hueco toque el sensor (salvo con el sensor atrás) ni caiga sobre un inserto, que ninguna pinza quede en el aire, y que los STL de `stl/variantes` estén al día.

Lo que no verifican: que una impresora de verdad respete las holguras, la resistencia de las piezas, el sonido y el micrófono a través del domo, ni nada eléctrico.
