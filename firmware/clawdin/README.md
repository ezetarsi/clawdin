# Clawdin en xiaozhi-esp32

Integración de la cara de Clawdin con el firmware [xiaozhi-esp32](https://github.com/78/xiaozhi-esp32) para la Waveshare ESP32-S3-Touch-AMOLED-1.75 (466 × 466, CO5300 por QSPI, táctil CST9217, IMU QMI8658, PMIC AXP2101).

xiaozhi sigue haciendo todo lo de voz (micrófono, wake word, WebSocket con el servidor, TTS). Lo que cambia es la pantalla: en lugar de la interfaz de LVGL con emojis y subtítulos, Clawdin muestra su cara (`firmware/face`), y un director de gestos decide qué cara poner según la voz, el táctil, los sensores y lo que pasa en Claude Code.

## Qué hay en esta carpeta

| Ruta | Qué es | Depende de ESP-IDF |
|---|---|---|
| `director/gesture_director.*` | El director de gestos: capas, prioridades, enfriamientos, modo oficina y drama, noche, niveles, pomodoro, aprobación de permisos | No |
| `director/destructive_command.*` | Detecta comandos destructivos en el permiso pedido (`rm -rf`, `git push --force`...) | No |
| `director/prompt_banner.h` | Si el cartel muestra el permiso entero (35 caracteres, con herramienta y texto, sin controles, sólo lo que la fuente dibuja): la regla de BLE y del relay | No |
| `director/banner_fold.h` | Cómo dibuja la fuente cada carácter: la tabla que comparten `render/pixel_font.cc` y la regla del cartel | No |
| `director/motion_classifier.*` | Convierte el acelerómetro en sacudón, levantar, boca abajo y boca arriba | No |
| `director/gesture_ids.h` | Los ids de gestos que usa el director | No |
| `render/frame_compositor.*` | Rasteriza los rectángulos del motor de caras en franjas RGB565 y calcula qué franjas cambiaron | No |
| `render/pixel_font.*` | Fuente de 5 × 7 en mayúsculas para los carteles (WiFi, activación, el comando del permiso) | No |
| `game/snake_game.*` | La viborita: el tablero, la víbora, las manzanas, el dibujo y los deslizamientos del táctil | No |
| `game/voice_commands.*` | Frases de más para MultiNet: otras formas de despertarlo ("claudito") y la viborita por voz (arriba, abajo, izquierda, derecha, en castellano o en inglés). `install_into_xiaozhi.py` parchea `custom_wake_word.cc` para que las escuche | No |
| `display/face_bridge.*` | Aplica las órdenes del director al `FaceEngine` (alternativas, cortes, `after`) | No |
| `display/clawdin_face_display.*` | El `Display` de xiaozhi: tarea de dibujo, táctil, brillo, sensores, persistencia | Sí |
| `drivers/qmi8658.*` | Lectura mínima del acelerómetro QMI8658 | Sí |
| `ble/json_lite.*`, `ble/line_assembler.*`, `ble/buddy_protocol.*` | El protocolo "Hardware Buddy" de Claude Desktop (`BuddyLink`): JSON, líneas, fotos, permisos, acks | No |
| `ble/byte_ring.h`, `ble/notify_chunker.h` | La cola de bytes entre NimBLE y `clawdin_ble` (con huecos: un pedazo perdido nunca se pega) y las notificaciones partidas al MTU | No |
| `ble/pairing_overlay.*` | El cartel con la clave de emparejamiento | No |
| `ble/buddy_ble.*` | La capa BLE con NimBLE (servicio Nordic UART, seguridad, tareas, NVS) | Sí |
| `relay/relay_core.*`, `relay/relay_codec.*`, `relay/relay_protocol.*`, `relay/relay_config.*`, `relay/relay_buddy_adapter.*`, `relay/console_line.h` | El relay de Claude Code por MQTT ([docs/relay.md](../../docs/relay.md)): mensajes firmados con HMAC, verificación, configuración, el adaptador al director y el lector de líneas de la consola | No |
| `relay/relay_esp.*` | El glue del relay: esp-mqtt con TLS, PSA, NTP, NVS y la consola del USB-C | Sí |
| `sync/studio_sync_protocol.*` | El long-poll del Studio, lo portable: el plan que manda el server, el informe, la URL (sale de la del OTA) y el back-off | No |
| `sync/device_settings.*` | Los ajustes que cambia el Studio (volumen, brillo, modo, noche, redes WiFi, reinicio): las herramientas MCP y el long-poll llaman a las mismas funciones | Sí |
| `sync/studio_sync_esp.*` | La tarea del long-poll: esp_http_client con keep-alive, sólo con xiaozhi libre y WiFi | Sí |
| `boards/clawdin-amoled-1.75/` | La placa de xiaozhi para Clawdin (`config.h`, `config.json`, el `.cc`) | Sí |
| `cmake/clawdin.cmake` | Agrega las fuentes de Clawdin y del motor de caras a `main` | Sí |
| `cmake/Kconfig.clawdin` | Las líneas que hay que sumar a `main/Kconfig.projbuild` | Sí |
| `tools/install_into_xiaozhi.py` | Copia todo a un checkout de xiaozhi y registra la placa | No |
| `tests/` | Pruebas en la PC (ver más abajo) | No |

## Cómo funciona

```
xiaozhi (estado, emociones, mensajes) ─┐
táctil CST9217 ────────────────────────┤
BOOT ──────────────────────────────────┤      GestureDirector      FaceBridge       FaceEngine
VBUS y batería (AXP2101) ──────────────┼────▶  (decide)       ──▶ (aplica)   ──▶  (dibuja rects)
acelerómetro (QMI8658) ────────────────┤          │                                    │
hora local ────────────────────────────┤          ├─▶ brillo (CO5300 0x51)             ▼
Claude Code (BLE y relay MQTT) ────────┘          ├─▶ decisión del permiso      FrameCompositor
                                                  └─▶ acción (abrir la charla)  (franjas sucias)
                                                                                       │
                                                                     esp_lcd_panel_draw_bitmap ─▶ CO5300
```

Una tarea (`clawdin_face`, prioridad 1 en el núcleo 1, como la tarea de LVGL de xiaozhi) corre a 30 cuadros por segundo: lee el táctil y los sensores, avanza el director, aplica sus órdenes al motor de caras, graba el cuadro como lista de rectángulos y manda al panel solo lo que cambió. Con la pantalla apagada (bolsillo o brillo 0) baja a 10 cuadros por segundo y no dibuja, pero sigue procesando eventos.

El ritmo de cuadros se lleva con `esp_timer` (microsegundos) y plazos absolutos: xiaozhi deja FreeRTOS en 100 Hz, así que con `pdMS_TO_TICKS` 30 cuadros por segundo serían 33 y 60 serían 100. Como mucho se dibuja un cuadro por tick.

Varias tareas le hablan al director (BLE, MCP, xiaozhi, la tarea de la cara) y cada una pone su propia hora. La tarea de la cara lee el reloj después de tomar el mutex, y el director, además, nunca deja que el tiempo vaya para atrás: una hora un poco más vieja que la última que vio se toma como la última. Así un latido de BLE que llegó 2 ms "después" del cuadro no hace que el permiso se venza ni que el pomodoro termine de golpe. Las pulsaciones de BOOT llegan por la tarea de `esp_timer`: no toman el mutex, se encolan sin bloqueo y la tarea de la cara se las pasa al director en el cuadro siguiente.

El estado de xiaozhi se lee con `Application::GetDeviceState()` en cada cuadro, así no depende del idioma de los textos de `SetStatus`. `SetEmotion`, `SetChatMessage`, `ShowNotification` y `SetPowerSaveMode` alimentan al director o a los carteles.

### Capas y prioridades

De mayor a menor: **sistema > permiso > código > gestos de una vez > voz > ambiente**. "Sistema" es un agregado para los estados en los que el aparato no puede funcionar normal (configuración de WiFi, actualización, error fatal, descarga de recursos).

- La cara base sale de la capa más alta que quiere la pantalla.
- Un gesto de una vez de la capa L solo se reproduce si L es mayor o igual que la capa de la base actual y que la del gesto de una vez que esté sonando.
- Si llega una base de una capa más alta que el gesto que está sonando (por ejemplo, un permiso en medio de un festejo), el gesto se corta.

| Capa | Base | Gestos de una vez |
|---|---|---|
| Sistema | `actualizando`, `triste` (error), `reposo` con el cartel de WiFi | `nacimiento` (primer encendido) |
| Permiso | `esperando` | `aprobado`, `denegado`, `en_la_compu` |
| Código | `trabajando`, `esperando` (sin datos del permiso) | `tarea_lista`, `subir_nivel`, `subir_nivel_compacto`, `fallo`, `mirada` |
| Gestos de una vez | `mimos` (caricia) | `toque`/`ay`, `mareado`, `upa`, `en_casa`, `siesta`, `te_vi`, `risa`, `sorprendido`, `no_entendi`, `ups`, `sin_senal`, `volumen` |
| Voz | `escuchando`, `pensando`, `hablando`, emociones (`contento`, `triste`, `enojado`, `enamorado`, `confundido`) | |
| Ambiente | `reposo`, `reloj` (en el dock), `durmiendo`, `foco` (pomodoro), `hambre` (batería baja) | |

### Reglas

| Tema | Regla |
|---|---|
| Modo | Oficina por defecto (las emociones se ven 2,5 s y vuelve a `hablando`; `tarea_lista` cada 20 s como mucho). Drama: emociones durante toda la respuesta, `tarea_lista` cada 5 s. Se cambia con la herramienta MCP y queda guardado. Clawdin no suma sonidos propios en ningún modo; los avisos de xiaozhi (activación, errores) siguen sonando (ver "Qué no está probado"). |
| Noche | De 23:00 a 08:00 de fábrica (se cambia desde el Studio con `self.clawdin.set_night_hours` y queda en NVS; la misma hora de inicio y fin la apaga): brillo 10 %, sin festejos (`subir_nivel`, `tarea_lista` de Claude Code), se duerme al minuto sin actividad. Un nivel ganado de noche se festeja a la mañana. |
| Niveles | El nivel n se alcanza con 50.000 × n tokens de salida acumulados. Como mucho 2 festejos completos por día; los siguientes son `subir_nivel_compacto` (si el motor no lo tiene, `te_vi`). Nunca durante un permiso pendiente: se posterga hasta que se resuelve. |
| Pomodoro | 25 minutos por defecto (`foco`); al terminar, `tarea_lista` como aviso, no como festejo: también de noche. Si en ese momento hay un permiso o está en el bolsillo, espera hasta 10 minutos para mostrarlo. Se arranca por voz con `self.clawdin.start_pomodoro`. |
| Emociones | `laughing`/`funny` → `risa`; `happy`, `relaxed`, `cool`... → `contento`; `sad`/`crying` → `triste`; `angry` → `enojado`; `loving`/`kissy` → `enamorado`; `surprised`/`shocked` → `sorprendido`; `thinking` → `pensando`; `confused` → `confundido`. Si llegan antes de que empiece a hablar, se muestran cuando empieza. |
| Voz | Escuchando → `escuchando`; cuando llega tu texto → `pensando`; hablando → `hablando`. Si escuchó 2 s o más y no llegó texto → `no_entendi`. BOOT mientras habla → `ups`. |
| Falla de comando | `OnBuddyCommandFailed()` → `fallo` (si el motor no lo tiene, `ups`). |
| Dock | VBUS presente 500 ms seguidos → `en_casa`; ausente 1 s → `upa`. Sin actividad un minuto en el dock (de día) → `reloj`; a los 10 minutos el brillo baja a 30 % para no marcar la pantalla AMOLED. |
| Marcas en la pantalla | Además, toda la imagen (menos el fondo) se corre hasta 2 px cada 3 minutos, en una grilla de 3 × 3 con pasos pares (`PixelOrbitOffset`). |
| Bolsillo | Boca abajo 1,5 s → `siesta` y la pantalla se apaga a los 1,3 s. Los permisos y los eventos de Claude Code se siguen procesando. Boca arriba → `te_vi`. |
| Sueño | 5 minutos sin actividad fuera del dock → `durmiendo` con brillo 20 %. |
| Táctil | Toque corto → `toque` o `ay` (si es en un ojo). Doble toque → `mirada` (sesiones trabajando y tokens de hoy). Caricia de más de 1,2 s → `mimos`. |
| Enfriamientos | `mareado` 8 s, `upa` y `en_casa` 4 s, `sin_senal` 10 s, `fallo` 4 s, `risa` 3 s, `sorprendido` 4 s, `no_entendi` 3 s, `volumen` 0,8 s. |

### Permisos de Claude Code

- **Aprobar**: arrastrar el dedo 180° o más en sentido horario por el anillo exterior (a más de 9 celdas del centro 12,12). Se aprueba en el momento en que se completa el medio giro, sin esperar a que levantes el dedo. Si el dedo entra al círculo interior, la cuenta vuelve a cero.
- **Rechazar**: deslizar hacia abajo (al menos 4 celdas, en menos de 1 s, casi recto) o mantener BOOT 1 s.
- Se ignoran los toques y las pulsaciones de BOOT que empezaron antes de que el permiso estuviera 600 ms **en pantalla**: `esperando` sin otro gesto encima, con la pantalla prendida y sin un estado de sistema. Un toque que empezó con la pantalla negra (bolsillo, brillo 0) no decide nada aunque siga girando. Si llega un permiso nuevo mientras se ve el `aprobado` o el `denegado` del anterior, ese gesto se corta y la cuenta empieza ahí. Si la PC cambia el comando del mismo permiso, la cuenta vuelve a empezar.
- A los 30 s sin decisión, el aparato devuelve "sin decisión" y deja el permiso para la compu (cartel "Te esperan en la compu").
- **Comandos destructivos**: si el comando visible coincide con `rm -rf`, `git push --force`/`-f`, `git reset --hard`, `Remove-Item -Recurse`, `rd /s`, `del /f`, `format`, `mkfs`, `dd if=`, `:(){` o `> /dev/sd` (sin importar mayúsculas), el giro no aprueba: muestra `en_la_compu` y el cartel "En la compu: ...". Rechazar desde el aparato sigue funcionando. El detector es conservador a propósito y también cuenta variantes cercanas: cualquier borrado recursivo con `rm` (`rm -r`, que en PowerShell es `Remove-Item -Recurse`), los alias de `Remove-Item` (`del`, `erase`, `rd`, `rmdir`, `ri`) con `-r`/`-Recurse`, el nombre con módulo (`Microsoft.PowerShell.Management\Remove-Item`), las líneas cortadas con `\`, `` ` `` o `^`, `git push` con `+rama`, `:rama`, `--mirror`, `--delete` o `--force-with-lease`, `format /fs:ntfs d:`, `dd of=/dev/...`, `Clear-Disk`, `Format-Volume` y lo que se esconde entre comillas o en variables (`X="rm -rf /"; $X`).
- Se revisan la herramienta, el comando y los dos juntos. Si el comando no llega entero al aparato (más de 511 caracteres por BLE) o la PC o la capa que lo trae lo marcan (`SetPrompt(..., pc_destructive)`), también va a la compu: lo que el aparato no recibió completo no lo aprueba. Tampoco lo que no se ve entero en la línea del cartel: `"<herramienta>: <comando>"` en más de 35 caracteres, sin herramienta o sin comando, con caracteres de control o con caracteres que la fuente dibujaría como "?" (o no dibujaría) (`PromptFitsBanner`, `director/prompt_banner.h`, la misma regla por BLE y por el relay; [docs/aviso-y-cortados.md](../../docs/aviso-y-cortados.md#2-comandos-cortados-la-misma-regla-por-ble-y-por-el-relay)).
- Durante un permiso, el toque corto de BOOT no abre la charla.
- **Aviso en el bolsillo**: un permiso del relay (`BuddyPrompt::wake_screen`) con la pantalla apagada (bolsillo o brillo 0) la prende mientras dura y pide un pip (`BoardAction::PromptChime`; la placa lo toca con `popup.ogg` desde la tarea principal de xiaozhi, sólo en reposo y con volumen). De noche, en una charla o sin hora, sólo la pantalla. Mientras dura, un toque o BOOT no sacan del bolsillo: al terminar (decisión y su gesto, 30 s, resuelto en la compu o enlace cortado) se vuelve a apagar. Boca abajo el giro no aprueba (rechazar sí); para aprobar hay que sacarlo. Con el cartel tapado (xiaozhi activándose, la clave de emparejamiento) no se decide nada. Ver [docs/aviso-y-cortados.md](../../docs/aviso-y-cortados.md#1-aviso-en-el-bolsillo).

## Por qué se dibuja por franjas y no con LVGL

Un cuadro completo de 466 × 466 en RGB565 son 434.312 bytes. El CO5300 va por QSPI a 40 MHz con 4 líneas, o sea 20 MB/s: mandar un cuadro entero lleva al menos 21,7 ms. Con un lienzo de LVGL de pantalla completa habría que tenerlo en PSRAM (el ESP32-S3 no puede hacer DMA de SPI directo desde PSRAM sin un buffer intermedio en RAM interna, que xiaozhi justamente evita con franjas de 20 líneas), copiarlo franja por franja en cada cuadro e invalidarlo entero porque la cara se mueve: el bus quedaría casi siempre ocupado y la CPU copiando memoria mientras el audio necesita la suya.

La cara, en cambio, son unas decenas de rectángulos de color liso sobre un fondo liso. Por eso:

1. Cada cuadro se graba como lista de rectángulos (`FrameCompositor`).
2. Se calcula un hash por franja de 16 filas: si la franja no cambió, no se manda.
3. Las franjas que cambiaron se rasterizan en uno de dos buffers de RAM interna con DMA (2 × 466 × 16 × 2 = 29,8 KB, sin PSRAM) y se mandan recortadas a las columnas que cambiaron, alineadas a pares como pide el CO5300.
4. Mientras una franja viaja por DMA se rasteriza la siguiente. Se puede reusar un buffer porque `esp_lcd_panel_draw_bitmap()` manda primero CASET/RASET con `esp_lcd_panel_io_tx_param()`, que espera a que termine la transferencia anterior.

Estimado en la PC con el motor de caras real, 3 s de cada uno de los 40 gestos a 30 cuadros por segundo: en promedio entre 0,1 y 2,2 ms de bus por cuadro y en el peor caso 9,95 ms (`volumen`, que prende el anillo entero). Son cuentas de píxeles cambiados a 10 Mpx/s teóricos: no incluyen los comandos CASET/RASET de cada franja, los cuadros completos de 434 KB (al prender la pantalla, al entrar o salir del velo de `foco` o `acalorado`, cada paso del corrimiento contra marcas) ni el tiempo de CPU del motor y de la mezcla con alfa en el ESP32-S3. Antes de hablar de 30 o 60 cuadros por segundo hay que medirlo en la placa (por ejemplo con `esp_timer_get_time()` alrededor de `RecordFrame` y `PushDirtyBands` en `volumen`, `aprobado` y la entrada a `foco`).

No hay pantalla de LVGL, pero LVGL sigue compilado porque otras partes de xiaozhi lo usan; el display llama a `lv_init()` para que el cargador de recursos pueda crear fuentes sin romperse.

## Requisitos

- **ESP-IDF 6.0.1 o posterior; se recomienda 6.1.** Es lo que pide el README de xiaozhi-esp32 en el commit de referencia (`0d576d3`, del 3 de octubre de 2026). ESP-IDF 5.x ya no está soportado por xiaozhi.
- Un checkout propio de xiaozhi-esp32 (no el de `D:\clawdin\third_party`, que es solo de referencia).
- Python 3 para los scripts.

## Instalación en un checkout de xiaozhi-esp32

### Con el script

```
python D:\clawdin\firmware\clawdin\tools\install_into_xiaozhi.py C:\ruta\a\xiaozhi-esp32
```

Copia las carpetas (las dos placas, cada una en la suya), agrega las placas a `main/CMakeLists.txt` y a `main/Kconfig.projbuild`, y respeta los finales de línea de esos archivos. Se puede volver a correr después de actualizar Clawdin: no duplica nada, y si el checkout lo había parcheado una versión vieja del instalador (las dos placas en la misma carpeta) lo corrige. Con `--dry-run` muestra lo que haría sin escribir.

### A mano

1. Copiar:
   - `firmware/clawdin/` (director, render, display, drivers, ble, relay, game, cmake) a `main/clawdin/` (como el instalador: `cmake/clawdin.cmake` compila las fuentes de `ble/` y `relay/` sin condición)
   - `firmware/face/include` y `firmware/face/src` a `main/clawdin_face/`
   - `firmware/clawdin/boards/clawdin-amoled-1.75/` a `main/boards/clawdin-amoled-1.75/`
   - lo mismo a `main/boards/clawdin-amoled-1.75c/`, y encima los archivos de `firmware/clawdin/boards/clawdin-amoled-1.75c/` (su `config.json`, con `"type": "clawdin-amoled-1.75c"`). Cada placa necesita su carpeta: xiaozhi saca el `BOARD_TYPE` que reporta el aparato del `config.json` de esa carpeta, y el OTA de xiaozhi-server busca las actualizaciones por ese modelo. Con una sola carpeta, las dos placas recibirían el firmware de la otra.
2. En `main/CMakeLists.txt`, dentro de la cadena de placas (por ejemplo antes de la rama de `CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75`), agregar una rama por variante. Tiene que ser un símbolo por `elseif`, porque `scripts/build.py` lee estas líneas:

   ```cmake
   elseif(CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75)
       set(BOARD_DIR "clawdin-amoled-1.75")
       set(BUILTIN_TEXT_FONT font_noto_sans_basic_30_4)
       set(BUILTIN_ICON_FONT font_material_symbols_30_4)
       set(DEFAULT_EMOJI_COLLECTION noto-color-emoji_64)
       include("${CMAKE_CURRENT_SOURCE_DIR}/clawdin/cmake/clawdin.cmake")
   elseif(CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C)
       set(BOARD_DIR "clawdin-amoled-1.75c")
       set(BUILTIN_TEXT_FONT font_noto_sans_basic_30_4)
       set(BUILTIN_ICON_FONT font_material_symbols_30_4)
       set(DEFAULT_EMOJI_COLLECTION noto-color-emoji_64)
       include("${CMAKE_CURRENT_SOURCE_DIR}/clawdin/cmake/clawdin.cmake")
   ```

3. En `main/Kconfig.projbuild`, dentro de `choice BOARD_TYPE`, agregar las dos entradas de `cmake/Kconfig.clawdin`, y sumar `|| BOARD_TYPE_CLAWDIN_AMOLED_1_75 || BOARD_TYPE_CLAWDIN_AMOLED_1_75C` a la lista de `depends on` de `config USE_DEVICE_AEC` (si no, `CONFIG_USE_DEVICE_AEC=y` se ignora).

## Compilar y flashear

Desde la raíz del checkout de xiaozhi, con el entorno de ESP-IDF cargado (`export.ps1` o la terminal de ESP-IDF):

```
python scripts/build.py clawdin-amoled-1.75 --name clawdin-amoled-1.75 --language es-ES
idf.py -p COM5 flash monitor
```

- Para la variante C: `python scripts/build.py clawdin-amoled-1.75c --name clawdin-amoled-1.75c --language es-ES` (su propia carpeta de placa).
- `build.py` elige el target (`esp32s3`), aplica el `sdkconfig_append` de `config.json` y deja `build/merged-binary.bin`, que también se puede grabar con `esptool.py --chip esp32s3 write_flash 0x0 build/merged-binary.bin`.
- Alternativa sin `build.py`: `idf.py set-target esp32s3`, `idf.py menuconfig` → *Xiaozhi Assistant* → *Board Type* → *Clawdin (Waveshare ESP32-S3-Touch-AMOLED-1.75)*, después `idf.py build flash monitor`.
- `--language es-ES` usa los textos y sonidos en español de España de xiaozhi. La voz rioplatense la pone el servidor.
- Palabra de activación: "Hola Clawdin", sin modelo entrenado. En lugar de WakeNet ("你好小智") usa MultiNet7 en inglés (`CONFIG_USE_CUSTOM_WAKE_WORD`, en `config.json`), que reconoce una frase escrita. La frase va escrita como suena en inglés (`ola claudin`); el texto que viaja al servidor es `CONFIG_CUSTOM_WAKE_WORD_DISPLAY` y tiene que estar en `wakeup_words` (`server/config.example.yaml`). Umbral 10 (`CONFIG_CUSTOM_WAKE_WORD_THRESHOLD`, más chico es más sensible): con 20, la voz de Eze daba 0,21 y casi no despertaba.
- Hora local: xiaozhi pone el reloj con el `server_time` (con `timezone_offset`) que devuelve el servidor en la consulta de versión. Para la Argentina el servidor tiene que mandar `-180`. Sin hora, no hay modo noche ni `reloj`. `server/config.example.yaml` ya pone `timezone_offset: -3` (el server lo multiplica por 60).
- Servidor propio: la URL de OTA por defecto de xiaozhi es la de su nube (`api.tenclass.net`). Para usar el servidor de Clawdin, compilá con `CONFIG_OTA_URL` apuntando a `https://<tu dominio>/xiaozhi/ota/` (en `idf.py menuconfig` → *Xiaozhi Assistant* → *Default OTA URL*, o en el `sdkconfig_append` de tu copia de `config.json`). Un firmware con la URL de fábrica, una vez instalado, le hace caso a esa nube y no a tu servidor; el Studio no lo acepta. Ver `deploy/README.md`.
- Firma: los builds de la CI van firmados (`tools/ci/overlay.sh --signing-key`, ver `tools/ci/README.md`) y sólo aceptan por OTA apps firmadas con la misma clave. Un build local sin firmar acepta cualquier app por OTA: sirve para probar en la mesa, no para una placa que reciba actualizaciones del VPS.

## Conectar la capa BLE de Claude Desktop

La capa BLE está en `ble/` y la prende la placa (`StartBuddyBle`, con `CLAWDIN_BUDDY_BLE` en `config.h`); cómo emparejar, la seguridad y los límites están en [docs/ble.md](../../docs/ble.md). Se engancha con el display así (sirve también para otra fuente de eventos), desde cualquier tarea:

```cpp
#include "clawdin_face_display.h"

auto* face = static_cast<clawdin::ClawdinFaceDisplay*>(Board::GetInstance().GetDisplay());

clawdin::BuddyHeartbeat hb;   // foto completa del estado, al menos cada 45 s
hb.total = 2;
hb.running = 1;
hb.waiting = 1;
hb.SetPrompt("toolu_01", "Bash", "npm test");  // sin SetPrompt = no hay permiso pendiente
// Mejor todavía: que la PC revise el comando ENTERO y lo marque (el aparato
// solo ve 511 caracteres; si no entra, lo manda a la compu igual):
// hb.SetPrompt("toolu_02", "Bash", comando, /*pc_destructive=*/true);
face->OnBuddyHeartbeat(hb);

face->OnBuddyTurnCompleted();         // una sesión terminó su turno
face->OnBuddyTokens(total_salida);    // total acumulado de tokens de salida (si baja, se toma como reinicio)
face->OnBuddyCommandFailed();         // falló un comando
face->OnBuddyDisconnected();          // se cortó el BLE
```

La decisión del aparato sale por una función débil que la capa BLE puede redefinir:

```cpp
extern "C" void clawdin_on_approval_decision(const char* prompt_id, const char* outcome) {
    // outcome: "approved", "denied", "no_decision" o "needs_pc"
}
```

`ble/buddy_ble.cc` la redefine; sin NimBLE queda la de la placa, que sólo escribe en el log. Todos los métodos son seguros entre tareas (usan el mutex del display). La herramienta del permiso elige el ícono de `esperando`: `Bash`/shell → consola, `Edit`/`Write` → edición, `WebFetch`/`WebSearch` → web.

El relay por MQTT (`relay/`, ver [docs/relay.md](../../docs/relay.md)) usa este mismo camino con prompts `r-<id>`: sus decisiones las toma `clawdin_relay_on_approval_decision` antes de llegar a `clawdin_on_approval_decision`. Los ids `r-...` son del relay: si Claude Desktop mandara uno así, la capa BLE se lo pasa al director con un alias (`~...`). `ble/buddy_ble.cc` define `extern "C" bool clawdin_buddy_ble_connected(void)` a partir de `BuddyLink::desktop_alive()` (el enlace cifrado y una foto de hace menos de 30 s), en un atómico que el relay lee sin bloquear (una vez por segundo, en cada evento de MQTT y antes de cada heartbeat): mientras da `true`, el relay no manda heartbeats, suelta su permiso sin tocar el director y la PC no le pasa permisos.

## Herramientas MCP nuevas

| Herramienta | Para qué |
|---|---|
| `self.clawdin.start_pomodoro` (`minutes`, 1 a 120, 25 por defecto) | Arranca el pomodoro (`foco`) |
| `self.clawdin.stop_pomodoro` | Lo corta |
| `self.clawdin.set_drama_mode` (`enabled`) | Modo drama u oficina (queda guardado) |

Y cuatro "sólo del usuario" (el LLM no las ve) para Clawdin Studio: las llama xiaozhi-server cuando Clawdin se conecta, con lo que quedó pendiente en el Studio (`server/clawdin/device_sync`).

| Herramienta | Para qué |
|---|---|
| `self.clawdin.get_settings` | Versión del firmware, modo, horario de noche y los nombres de las redes WiFi guardadas (sin contraseñas) |
| `self.clawdin.set_night_hours` (`start_hour`, `end_hour`, de 0 a 23) | El horario de noche; queda en NVS (`night_start`, `night_end`) y se aplica al arrancar |
| `self.clawdin.wifi_add` (`ssid`, `password`) | Guarda una red (o le cambia la contraseña) en el `SsidManager` de esp-wifi-connect |
| `self.clawdin.wifi_remove` (`ssid`) | Se olvida de una red; la conexión de ahora sigue hasta que se reinicie |

Las cuatro llaman a `sync/device_settings.h`, igual que el long-poll de abajo.

## Lo del Studio al toque (long-poll)

`sync/studio_sync_esp.cc` arranca una tarea de prioridad 1 (`clawdin_sync`, 6 KB de pila) que sólo trabaja con xiaozhi en `idle` hace 3 s y la WiFi con IP: hablando, escuchando, conectando, actualizando o en el modo configuración cierra su conexión y espera. Ahí le pregunta al server `GET <host>/xiaozhi/clawdin/sync?rev=…&wait=20…25` (el host sale de la URL de OTA: la de NVS o `CONFIG_OTA_URL`) con los encabezados del websocket de voz (`Authorization: Bearer` con el token que da el OTA, `Device-Id`, `Client-Id`). El server lo tiene hasta `wait` segundos: 204 si no hay nada, 200 con el plan apenas el Studio guarda. Si mientras espera lo despertás, el server suelta el pedido cuando se abre el websocket.

Con un plan (`studio_sync_protocol.h`: volumen, brillo, modo, noche, hasta 10 redes y el reinicio), lo aplica en el task principal de xiaozhi (`Application::Schedule`, como una herramienta MCP), manda el informe por `POST` al mismo camino (los resultados y lo mismo que `self.clawdin.get_settings` y `self.get_device_status`, sin contraseñas) y, si el server lo recibió, recién ahí se reinicia si se lo pidieron. Si el informe no llega, el server vuelve a mandar el mismo plan (todo es idempotente).

Memoria: una sola conexión con keep-alive (`esp_http_client_perform`), el cuerpo en un buffer de 4 KB en PSRAM que se borra después de leerlo (puede traer una contraseña), los buffers de `esp_http_client` de 2 KB y 1,5 KB (más de 1 KB va a PSRAM con `CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=1024` de xiaozhi) y mbedTLS en PSRAM (`CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC=y`, `CONFIG_MBEDTLS_DYNAMIC_BUFFER=y`). Con errores (sin red, 401, un 404 de un server sin el endpoint, un plan que no se entiende) espera de 5 s a 5 minutos con un 20 % al azar. El log tiene líneas cortas (`ClawdinSync`): nunca el token ni las redes.

Se conserva `self.system.reconfigure_wifi`. El brillo sigue usando `self.screen.set_brightness` de xiaozhi: es el brillo "del usuario", y el director le pone techo (noche 10 %, sueño 20 %, bolsillo 0 %).

## Ajustes

- `boards/clawdin-amoled-1.75/config.h`: `CLAWDIN_DISPLAY_FPS` (30; como mucho un cuadro por tick de FreeRTOS, o sea 100 con la configuración de xiaozhi) `CLAWDIN_IMU_SCREEN_UP_SIGN` (1; si `siesta` salta con la pantalla hacia arriba, poné -1) y `CLAWDIN_BUDDY_BLE` (1; en 0 no prende el BLE con Claude Desktop, ver [docs/ble.md](../../docs/ble.md#configuración)).
- `display/clawdin_face_display.h`, `ClawdinDisplayConfig`: `orbit_step_ms` (3 minutos; 0 apaga el corrimiento contra marcas).
- `director/gesture_director.h`, `DirectorConfig`: todos los tiempos y umbrales (guarda de 600 ms, 30 s de espera, radio 9, 180°, 50.000 tokens por nivel, 2 festejos por día, noche 23 a 8, brillo del dock quieto 30 % a los 10 minutos, etc.).
- Lo que se guarda en NVS (espacio `clawdin`): tokens acumulados, último total informado, tokens de hoy, festejos de hoy, si ya nació, el modo y el horario de noche (`night_start`, `night_end`). Se escribe al subir de nivel, al festejar y cada 5 minutos si hay tokens nuevos. La capa BLE usa el espacio `clawdin_ble` (nombre, dueño, aprobados y rechazados; los emparejamientos los guarda NimBLE en el suyo) y el relay `clawdin_relay` (su configuración, con las claves). Una instalación completa por USB borra todo.

## Pruebas

Desde `D:\clawdin`:

```
.venv\Scripts\python.exe firmware\clawdin\tests\run_host_tests.py
.venv\Scripts\python.exe firmware\clawdin\tests\check_esp_sources.py
.venv\Scripts\python.exe firmware\clawdin\tests\check_install.py
```

| Script | Qué verifica | Resultado |
|---|---|---|
| `run_host_tests.py` | Con zig c++ (C++17): relay de Claude Code (códec, firma, vectores compartidos con la PC, `RelayCore`, el límite del cartel contra el dibujo real y el adaptador con el director real), director (prioridades, aprobación, guarda de 600 ms desde que el permiso se ve, 30 s, destructivos, comandos largos, BOOT, festejos, niveles, noche, bolsillo, dock y su brillo, pomodoro, horas que llegan desordenadas desde otras tareas, desborde del reloj de 32 bits), detector de comandos destructivos (74 casos positivos y 34 negativos), clasificador de movimiento, compositor contra un rasterizador de referencia, carteles sin memoria dinámica (contador de `operator new`) e iguales a la versión anterior, corrimiento contra marcas, y la integración con el motor de caras real (los 40 gestos por el compositor, el puente, que cada gesto nuevo tenga alternativa y un escenario completo permiso → aprobación → trabajo), y la capa BLE sin radio: JSON (válidos, malformados, anidamiento, enteros, escapes, UTF-8), armado de líneas (pedazos, líneas gigantes, pedazos viejos), la cola de bytes, el cartel de la clave píxel por píxel, el protocolo de Claude Desktop (fotos, ids, decisiones, acks, folder push, hora, 30 s de silencio, bytes al azar) y el permiso de punta a punta con el director (destructivos nunca aprobados); y el long-poll del Studio (el plan, planes rotos que no se aplican, el informe sin contraseñas, la URL y el back-off). | Pasa todo |
| `check_esp_sources.py` | Compila (gnu++23, sin excepciones ni RTTI, `-Wall -Wextra`) el display, el driver, la placa y lo portable contra los headers reales de xiaozhi (`display.h`, `settings.h`, `backlight.h`, `axp2101.h`, `mcp_server.h`, `device_state.h`) y stubs de ESP-IDF y de NimBLE (copiados de los headers de ESP-IDF 6.1), con y sin LVGL, el relay (consola propia por USB-Serial-JTAG, la REPL de ESP-IDF 6.1 y 5.5 si faltan los headers del driver, la UART y sin esp-mqtt), el long-poll del Studio (`sync/`, con un stub de `esp_http_client` de ESP-IDF 5.x), y la capa BLE y la placa también sin Bluetooth. | Compila sin advertencias |
| `check_install.py` | Corre el instalador dos veces sobre una copia y le pide al `scripts/build.py` de xiaozhi que liste las variantes y resuelva `CONFIG_BOARD_TYPE_*` de las dos variantes de Clawdin, y que confirme que `USE_DEVICE_AEC` las acepta. | Pasa |

Las salidas quedan en `D:\clawdin\build\clawdin-firmware`.

## Qué no está probado

Nada de esto corrió en el ESP32-S3 ni se compiló con ESP-IDF (no está instalado en esta máquina). En concreto:

- **Compilación real con ESP-IDF 6.x.** El chequeo usa stubs escritos a mano para ESP-IDF, `esp_lcd_touch`, CO5300, TCA9554, `application.h`, `board.h`, `wifi_board.h`, `button.h` y los códecs. Si alguna firma real difiere (por ejemplo `esp_lcd_touch_get_coordinates`, que en `esp_lcd_touch` 1.2 está marcada como obsoleta; se silencia la advertencia con un `pragma`), va a aparecer recién al compilar de verdad. Tampoco se probó el enlazado.
- **El panel.** Que las actualizaciones parciales con coordenadas pares se vean bien en el CO5300, el orden de bytes (se mandan en big endian, igual que xiaozhi con `swap_bytes`), el brillo por el comando 0x51 y que reusar un buffer de DMA dos franjas después sea seguro (depende de que `tx_param` espere las transferencias en curso, como hace `esp_lcd` hoy).
- **Rendimiento real.** Los milisegundos de bus son estimaciones a 20 MB/s; falta medir la CPU (el motor usa `double`, que en el S3 es por software), la convivencia con el audio en el núcleo 1 y si 30 cuadros por segundo se sostienen mientras habla.
- **Táctil.** La orientación (se copiaron `mirror_x` y `mirror_y` de la placa original), la sensibilidad del giro por el anillo y el filtro de dos lecturas vacías antes de soltar.
- **IMU.** La dirección (se prueban 0x6B y 0x6A), la configuración de registros del QMI8658 escrita de memoria del datasheet, el signo del eje Z y los umbrales del clasificador, que solo se probaron con señales sintéticas.
- **AXP2101.** Que el bit 5 del registro 0x00 sea "VBUS presente" en esta placa. Las lecturas del PMIC (VBUS cada 250 ms, batería cada 5 s) no reinician el aparato si el bus I2C falla: se saltean y queda el último valor.
- **NVS** y la capa BLE con Claude Desktop (ver "Probar con la placa" en [docs/ble.md](../../docs/ble.md#probar-con-la-placa)).
- **El relay por MQTT**: la consola del USB-C, TLS con un broker real, NTP y la memoria con las dos conexiones TLS y el BLE (ver "Probar con la placa" en [docs/relay.md](../../docs/relay.md#probar-con-la-placa)).
- **El long-poll del Studio** (`sync/`): `esp_http_client` real (el chequeo usa un stub de su API de ESP-IDF 5.x), que `esp_http_client_perform` reuse la conexión con keep-alive detrás de Caddy, la memoria interna libre con MultiNet cargado y las dos conexiones TLS (relay y sync), y la pila de 6 KB durante el handshake (la tarea avisa en el log si le quedan menos de 1 KB).
- **Sonidos.** El director expone `SoundsAllowed()` (falso en modo oficina y de noche), pero nada lo consulta todavía: los sonidos propios de xiaozhi (activación, errores, aviso al escuchar) no se silencian desde acá, porque salen de `Application` y no del display. Clawdin no agrega sonidos.
- **Gestos que el motor todavía no tiene:** `fallo` (se usa `ups`), `en_la_compu` (se usa `no_entendi`) y `subir_nivel_compacto` (se usa `te_vi`).
- **Carteles.** La fuente solo tiene mayúsculas y ASCII; los acentos se pierden y el resto de los caracteres sale como `?`. Falta ver si el texto de configuración de WiFi se lee bien en la pantalla redonda.

## Diferencias con la placa de fábrica

- No hay interfaz de LVGL: sin subtítulos, emojis, barra de estado, ícono de batería ni aviso de batería baja con sonido. Las herramientas MCP de tema y de captura de pantalla no se registran (no aplican).
- BOOT ya no tiene doble toque para cambiar el modo AEC.
- No se apaga solo a los 5 minutos en batería (`PowerSaveTimer` sacado): el modo bolsillo mantiene vivo al aparato.
- El brillo lo aplica la tarea de la cara, no el temporizador del `Backlight`, así solo una tarea habla con el panel por QSPI.
