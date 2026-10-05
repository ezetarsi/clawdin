# Motor de caras de Clawdin

Port a C++17 portable del mockup `design/mockup/clawd_face_v2.widget.html`, que sigue siendo la fuente de verdad. Dibuja los 40 gestos de Clawd en la pantalla redonda de 466 × 466 px del Waveshare ESP32-S3-Touch-AMOLED-1.75, con los mismos números que el mockup: el test de paridad compara cuadro por cuadro y hoy dan idénticos.

- Sin ESP-IDF ni LVGL: se compila igual en la PC y en el ESP32-S3.
- Sin memoria dinámica: todo el estado vive en `FaceEngine` (224 bytes medidos en la PC) y `render()` no reserva nada. El test lo verifica contando las llamadas a `operator new`.
- Sin excepciones ni RTTI (compila con `-fno-exceptions -fno-rtti`, como ESP-IDF por defecto).

## Archivos

| Ruta | Qué es |
|---|---|
| `include/clawdin_face.h` | API pública (namespace `clawdin`) |
| `src/clawdin_face.cpp` | El motor: helpers con semántica de JS, glifos, los 40 gestos y la tabla |
| `test/run_tests.js` | Corre todo: test del mockup, chequeo estático, compilación, test de API y paridad |
| `test/test_api.cpp` | Test de comportamiento de la API |
| `test/parity_host.cpp` | Ejecuta los escenarios de paridad con el motor C++ y vuelca los rectángulos |
| `test/mockup_runner.js` | Ejecuta el `<script>` real del mockup en node con `Math.random` y `Date` reemplazados |
| `test/scenarios.js` | Los escenarios de paridad (los mismos comandos para JS y C++) |
| `tools/face_snapshot.cpp` | Genera un PNG con cuadros de un gesto, para mirarlos sin la placa |

## API

```cpp
#include "clawdin_face.h"

clawdin::FaceEngine face;                 // 466 px por defecto; FaceEngine(240) para otra pantalla
face.setStyle(clawdin::Style::FloatingEyes);
face.setBase("reposo", now_ms);
face.play("risa", now_ms);                // gesto de una sola vez; después vuelve a "reposo"
face.render(now_ms, fill_rect, &fb);      // un cuadro completo
```

Tipos:

```cpp
struct Rgb { uint8_t r, g, b; };
enum class Style : uint8_t { FloatingEyes = 0, OrangeBody = 1 };
using FillRectFn = void (*)(void* user, int x, int y, int w, int h, Rgb color, uint8_t alpha);
```

| Método | Qué hace |
|---|---|
| `FaceEngine(int size_px = 466)` | Grilla de 24 × 24 celdas; una celda = `size_px / 24` px. Arranca en `reposo`. |
| `setStyle(Style)` / `style()` | `FloatingEyes`: fondo negro y ojos naranja #D97757 (el de siempre, también en el dock). `OrangeBody`: cuerpo naranja y rasgos oscuros. |
| `bool setBase(id, now_ms)` | Gesto persistente. `false` si el id no existe o es de una sola vez. Reinicia la animación aunque sea la misma base: si no querés eso, compará antes con `baseId()`. |
| `bool play(id, now_ms)` | Gesto de una sola vez. Al terminar vuelve a la base, o pasa a su `after` (por ejemplo `aprobado` → `trabajando`). Reemplaza a otro de una sola vez en curso. Con un id persistente lo pone de base y, como `play()` del mockup, corta el gesto de una sola vez en curso (sin su `after`); `setBase()` en cambio lo deja terminar. `false` si el id no existe. |
| `setPointer(cx, cy, active, now_ms)` | Dedo en celdas 0..24. Los gestos con mirada (`reposo`, `escuchando`, `hablando`, `hambre`, `mic_off`, `reloj`) lo siguen hasta 1,5 s después de la última actualización. `active = false` es "sacó el dedo". |
| `tap(cx, cy, now_ms)` | Toque corto: `ay` si cae sobre un ojo (zonas 6,5–9,5 y 14,5–17,5 en x, 7,5–12,5 en y, bordes excluidos), `toque` si no. Se ignora mientras corre otro gesto de una sola vez que no sea `toque` ni `ay`. |
| `setMicLevel(0..1)` / `setSpeakLevel(0..1)` | Niveles reales para las barras de `escuchando` y la boca de `hablando`. Mientras nunca se llamen se usan los niveles sintéticos del mockup; un valor negativo vuelve al modo sintético. Con voz real, `hablando` asiente cuando el nivel pasa de silencio (menos de 0,08 durante 250 ms) a sonido. |
| `setLocalTime(h, m, s)` | Hora para `reloj` (por defecto 12:00:00). Llamalo cada segundo. |
| `setSeed(seed)` | Semilla del calendario de parpadeos (mulberry32): parpadea 130 ms cada 2,2 a 5 s. |
| `render(now_ms, fill, user)` | Cuadro completo: fondo, gesto y velo de atenuación si el gesto lo pide (`acalorado`, `foco`). `fill` puede ser `nullptr` (solo avanza el estado). |
| `baseId()` / `activeId()` / `isOneShotPlaying()` | Estado actual. El fin de un gesto de una sola vez se procesa en `render()`. |
| `gestureCount()` / `gestureId(i)` / `gestureIsOneShot(id)` | La tabla de gestos, en el orden del mockup. |

### El callback de dibujo

- Se llama una vez por rectángulo y en orden de dibujo. El primero siempre es el fondo de pantalla completa.
- Mezcla "source over": `dst = color · a/255 + dst · (1 − a/255)`.
- Puede llegar `alpha = 0` (en JS era un alfa positivo menor a 1/510): no pintes nada.
- En algún caso raro las coordenadas pueden salir un píxel de la pantalla: recortá en el callback.

### Tiempos

`now_ms` es un reloj monótono en milisegundos, por ejemplo `esp_timer_get_time() / 1000`. El motor lo extiende a 64 bits con diferencias con signo, así que sobrevive al desborde de `uint32_t` a los 49,7 días. Usá el mismo reloj en todas las llamadas.

### Comportamientos para tener en cuenta

- **`setBase()` durante un gesto de una sola vez no lo corta.** La nueva base aparece cuando termina, y en ese caso se ignora el `after` del gesto (ganó la base que pidió el firmware). Es distinto del mockup, donde tocar un botón de base corta el gesto en curso (para eso está `play()` con un id persistente); se hizo así para que, por ejemplo, el hook de Claude Code que avisa "trabajando" no corte el `aprobado` a los 50 ms.
- **Un cuadro de la base anterior.** Igual que el mockup, en el cuadro exacto en que termina un gesto con `after` se dibuja la base que había, con su animación en cero. Dura un solo cuadro (33 ms a 30 fps); se dejó así para que la paridad sea exacta.
- **La mirada se suaviza por cuadro** (15 % por llamada a `render()`), igual que el mockup. A menos fps sigue al dedo más lento.

### Extensiones opcionales

No son parte del contrato mínimo. Con los valores por defecto el dibujo es idéntico al mockup.

| Método | Gesto | Por defecto |
|---|---|---|
| `setLevel(n)` | `subir_nivel` muestra el número de nivel (0..999) | 12 |
| `setGlance(sesiones, "12K")` | `mirada`: sesiones trabajando y tokens de hoy (dígitos y `K`, hasta 4) | 2, "12K" |
| `setPairingCode("482913")` | `codigo`: exactamente 6 dígitos, si no se ignora | "482913" |
| `setVolume(0..1)` | `volumen`: cuántas de las 24 luces del anillo | 16 de 24 |
| `setUpdateProgress(0..1)` | `actualizando`: progreso real; con 1 muestra el tilde. Negativo = demo en loop | demo |
| `setFocusRemaining(0..1)` | `foco`: luces que quedan de 12 (pomodoro de 25 min) | 7 de 12 |
| `setApprovalTool(0..2)` | `esperando`: 0 Bash, 1 edición, 2 web. Negativo = rota cada 3 s | rota |
| `gestureCategory(id)` / `gestureDuration(id)` | Datos de la tabla | |

## Gestos

Persistentes (base):

| Categoría | Gestos |
|---|---|
| conversacion | `reposo`*, `escuchando`*, `pensando`, `hablando`*, `contento`, `triste`, `enojado`, `confundido`, `enamorado` |
| claude | `trabajando`, `esperando` |
| fisico | `mimos` |
| sistema | `hambre`*, `actualizando`, `codigo`, `mic_off`*, `acalorado` |
| ambiente | `durmiendo`, `reloj`*, `foco` |

\* siguen al dedo con la mirada.

De una sola vez:

| Gesto | Categoría | Duración | Después |
|---|---|---|---|
| `sorprendido` | conversacion | 1,5 s | base |
| `no_entendi` | conversacion | 1,8 s | base |
| `ups` | conversacion | 1 s | base |
| `risa` | conversacion | 2,5 s | `reposo` |
| `aprobado` | claude | 1,6 s | `trabajando` |
| `denegado` | claude | 1,4 s | `reposo` |
| `tarea_lista` | claude | 2,4 s | `reposo` |
| `subir_nivel` | claude | 3 s | base |
| `mirada` | claude | 3,5 s | base |
| `toque` | fisico | 0,25 s | base |
| `ay` | fisico | 1,2 s | base |
| `mareado` | fisico | 3 s | base |
| `siesta` | fisico | 4 s | base |
| `upa` | fisico | 1,4 s | base |
| `en_casa` | sistema | 2,2 s | base |
| `chau` | sistema | 2,6 s | base |
| `sin_senal` | sistema | 3,5 s | base |
| `volumen` | sistema | 1,6 s | base |
| `nacimiento` | sistema | 4,2 s | `reposo` |
| `te_vi` | ambiente | 1,6 s | base |

`risa` es nuevo (también en el mockup): cuando le contás un chiste aprieta los ojos (`>` `<`), se sacude con la boca abierta y le caen lagrimitas de risa; a los 1,6 s queda contento (`^ ^`) hasta terminar.

## Tests

Desde `D:\clawdin`:

```
node firmware\face\test\run_tests.js
```

Necesita node y el venv del proyecto con `ziglang` (`D:\clawdin\.venv`). Compila con:

```
D:\clawdin\.venv\Scripts\python.exe -m ziglang c++ -std=c++17 -O2 -w -ffp-contract=off -fno-exceptions -fno-rtti -Ifirmware\face\include ...
```

Pasos:

1. **Mockup**: `design/mockup/test_mockup.js` corre los 40 gestos en los dos estilos, verifica que no haya errores, que nada se dibuje más allá de 10,6 celdas del centro y que `index.html` esté al día con el widget.
2. **Chequeo estático**: el motor no usa `new`, `malloc`, contenedores, `printf`, ESP-IDF ni LVGL.
3. **Compilación**: el motor tiene que compilar sin warnings con `-Wall -Wextra -Wpedantic -Wshadow -Wconversion -Werror`; después se arman `build/face/test_api.exe` y `build/face/parity_host.exe`.
4. **API**: `test_api` (936 verificaciones): ids desconocidos, vuelta a la base y `after`, `setBase` durante un gesto, toque en ojo izquierdo, derecho y fuera de los ojos, bordes, estructura del cuadro, velo, semilla, desborde de `uint32_t`, audio real, hora local, extensiones y cero reservas de memoria.
5. **Paridad** (criterio de aceptación): `scenarios.js` arma 109 escenarios: cada gesto en los dos estilos (los de una sola vez de punta a punta más 1,5 s de vuelta, los persistentes 13 s), mirada siguiendo un arrastre, toques, cambio de estilo, cadenas con `after`, reloj a distintas horas, 60 s de parpadeos, tiempos de más de 2³¹ ms, pasos de 13 ms y cuadros con jitter. El mockup corre con `Math.random = mulberry32(seed)` y `Date` fijo; el motor C++ ejecuta los mismos comandos; se comparan todos los rectángulos (cantidad y orden iguales, coordenadas a ±1 px, alfa a ±1/255, colores idénticos).

Resultado actual: 40/40 gestos, 111/111 escenarios, 51.402 cuadros y 720.017 rectángulos, todos idénticos (diferencia máxima de alfa 0,5/255, que es el redondeo a 8 bits). Para comprobar que la paridad detecta errores se probaron 10 mutaciones chicas del motor (amplitud de un gesto, 1 ms más de parpadeo, un borde `>` por `>=`, el generador, el suavizado de la mirada, el `after`, el redondeo, la hora, `fmod` y el velo): las 10 se detectan.

Con `--keep-dumps` quedan los volcados en `build/face/dump_js.txt` y `build/face/dump_cpp.txt`.

Si editás el widget, regenerá la página autónoma con `node design\mockup\make_index.js`. `design/mockup/index.html` se abre con doble clic, sin internet.

### Ver cuadros sin la placa

```
python -m ziglang c++ -std=c++17 -O2 -ffp-contract=off -Ifirmware\face\include firmware\face\src\clawdin_face.cpp firmware\face\tools\face_snapshot.cpp -o build\face\face_snapshot.exe
build\face\face_snapshot.exe build\face\risa.png 0 risa 40 160 330 700 1750 2300
```

Argumentos: archivo PNG, estilo (0 o 1), gesto y los instantes en ms desde que empieza.

## Por qué los números dan iguales

- Todo en `double` y con el mismo orden de operaciones que el JS, así IEEE 754 da los mismos bits.
- `Math.round` con su semántica exacta (empates hacia +infinito, `ceil(x)` y corrección), que coincide con `floor(x + 0.5)` salvo en los bordes donde esa suma se redondea mal.
- `%` de JS = `fmod` (conserva el signo del dividendo). `Math.hypot` copiado de V8 (suma de Kahan).
- Tamaños con `Math.max(1, x1 − x0)` y alfa recortado a [0, 1].
- Sin contracción de FMA: en la PC hay que compilar con `-ffp-contract=off` (zig apunta a la CPU nativa y clang fusionaría `a*b+c`). Nunca usar `-ffast-math`. En el ESP32-S3 el `double` es por software y no hay FMA de doble precisión, así que no aplica.

## Cómo lo va a usar el firmware

El motor no sabe nada del hardware: el firmware (base xiaozhi-esp32) le pasa eventos y tiempos, y le da un callback que pinta en un framebuffer.

**Dibujo.** La placa usa el CO5300 por QSPI en RGB565 y xiaozhi usa LVGL. La forma más simple:

1. Un buffer de 466 × 466 RGB565 en PSRAM (434.312 bytes), por ejemplo el de un `lv_canvas` que reemplaza a la UI de emojis de xiaozhi.
2. Un timer de LVGL (o una tarea) a unos 30 fps que, con `DisplayLockGuard`, llama a `face.render(now_ms, fill_rgb565, &fb)` y después invalida el canvas.
3. El callback convierte `Rgb` a RGB565 (respetando el orden de bytes que espera el panel), mezcla con el alfa y recorta a la pantalla. Rectángulos con `alpha == 255` se rellenan directo; con `alpha == 0` no se hace nada.
4. El CO5300 necesita áreas de escritura con coordenadas pares: xiaozhi ya lo resuelve con su `rounder_event_cb`.

```cpp
static void fill_rgb565(void* user, int x, int y, int w, int h, clawdin::Rgb c, uint8_t a) {
  auto* fb = static_cast<uint16_t*>(user);
  if (a == 0) return;
  int x0 = x < 0 ? 0 : x, y0 = y < 0 ? 0 : y;
  int x1 = x + w > 466 ? 466 : x + w, y1 = y + h > 466 ? 466 : y + h;
  for (int yy = y0; yy < y1; yy++)
    for (int xx = x0; xx < x1; xx++) {
      uint16_t& d = fb[yy * 466 + xx];
      int dr = (d >> 11) << 3, dg = ((d >> 5) & 63) << 2, db = (d & 31) << 3;
      int r = (c.r * a + dr * (255 - a)) / 255, g = (c.g * a + dg * (255 - a)) / 255, b = (c.b * a + db * (255 - a)) / 255;
      d = static_cast<uint16_t>(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
    }
}
```

**Componente de ESP-IDF.** `firmware/face` se puede registrar tal cual:

```cmake
idf_component_register(SRCS "src/clawdin_face.cpp" INCLUDE_DIRS "include")
```

**Eventos → gestos** (lo decide el firmware; esto es la intención de diseño):

| Evento | Llamada |
|---|---|
| Palabra de activación | `setBase("escuchando")` y `setMicLevel()` con el nivel del ES7210 |
| Texto del ASR enviado | `setBase("pensando")` |
| Empieza el TTS | `setBase("hablando")` y `setSpeakLevel()` con el nivel de salida |
| Emoción de la respuesta | `setBase("contento")`, `triste`, `enojado`, `confundido`, `enamorado`, o `play("sorprendido")` |
| El usuario cuenta un chiste | `play("risa")` |
| ASR vacío / interrupción | `play("no_entendi")` / `play("ups")` |
| Claude Code trabajando / pide permiso | `setBase("trabajando")` / `setBase("esperando")` + `setApprovalTool()` |
| Aprobado / denegado / tarea lista | `play("aprobado")` / `play("denegado")` / `play("tarea_lista")` |
| Subida de nivel (máximo 2 festejos completos por día, nunca de noche) | `setLevel(n)` + `play("subir_nivel")` |
| Doble toque | `setGlance()` + `play("mirada")` |
| Touch del CST9217 | `setPointer()` mientras arrastra, `tap()` en un toque corto |
| IMU QMI8658: sacudida / levantado / boca abajo | `play("mareado")` / `play("upa")` / `play("siesta")` |
| Dock / batería baja / apagado | `play("en_casa")` / `setBase("hambre")` / `play("chau")` |
| WiFi caído al hablarle / pairing BLE / micrófono silenciado | `play("sin_senal")` / `setPairingCode()` + `setBase("codigo")` / `setBase("mic_off")` |
| Volumen / OTA / temperatura alta | `setVolume()` + `play("volumen")` / `setUpdateProgress()` + `setBase("actualizando")` / `setBase("acalorado")` |
| Encendido por primera vez | `play("nacimiento")` |
| Inactividad en el dock / pomodoro | `setBase("reloj")` o `setBase("durmiendo")` / `setFocusRemaining()` + `setBase("foco")` |

El modo noche (brillo al 10 %) y el modo oficina o drama son del firmware: el brillo va por comando al panel y el motor no cambia.

## Lo que falta verificar en la placa

- **Tiempo por cuadro en el ESP32-S3.** El S3 no tiene FPU de doble precisión: cada `sin`/`cos` en `double` es por software. Estimo bien por debajo de 2 ms por cuadro para la lógica, pero no está medido. Lo que más pesa seguramente es pintar y mandar 434 KB por QSPI a 30 fps; si hace falta, se puede enviar solo el rectángulo que cambió.
- La conversión de colores y el orden de bytes de RGB565 en el panel real.
- Que los niveles reales de micrófono y parlante se vean bien (las curvas de `setMicLevel` y `setSpeakLevel` son una primera propuesta, no salen del mockup).
