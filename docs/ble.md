# Clawdin y Claude Desktop por BLE

Clawdin habla el protocolo **Hardware Buddy** de Claude Desktop: por Bluetooth LE le llega el estado de tus sesiones de Claude Code (cuántas hay, cuáles trabajan, cuáles esperan un permiso, los tokens) y desde el aparato podés **aprobar o rechazar los permisos** sin ir a la compu. Lo destructivo (`rm -rf`, `git push --force`...) nunca se aprueba desde Clawdin: eso, en la compu.

El protocolo es de Anthropic ([anthropics/claude-desktop-buddy](https://github.com/anthropics/claude-desktop-buddy), `REFERENCE.md`): JSON en UTF-8, un objeto por línea, sobre el servicio Nordic UART. Es una función para desarrolladores de Claude Desktop, no un producto con soporte oficial.

Estado: **probado en la PC** (el protocolo, la seguridad del lado del firmware, el flujo completo de un permiso con el director de verdad y un simulador de Claude Desktop contra el núcleo del firmware). **Falta probarlo con la placa**: ver [Probar con la placa](#probar-con-la-placa).

## Emparejar

1. En Claude Desktop (Windows o macOS): **Help → Troubleshooting → Enable Developer Mode**. Aparece el menú **Developer**.
2. **Developer → Open Hardware Buddy…** abre la ventana de emparejamiento.
3. Tocá **Connect** y elegí **Claude Clawdin** en la lista. La primera vez el sistema pide permiso para usar el Bluetooth.
4. En la pantalla de Clawdin aparece el cartel **EMPAREJAR** con una clave de 6 dígitos (por ejemplo `482 907`). Escribila en la compu cuando el sistema la pida.
5. Listo: el cartel se va, el enlace queda cifrado y la ventana de Hardware Buddy muestra el estado de Clawdin (nombre, batería, tiempo encendido, aprobados, rechazados y nivel).

Después se reconecta solo cada vez que los dos están prendidos, sin volver a pedir la clave (la clave del enlace queda guardada en los dos lados). La ventana sólo hace falta para emparejar o mirar las estadísticas.

- **Olvidarlo:** el botón **Forget** de la ventana le manda `unpair` a Clawdin, que borra todos los emparejamientos guardados. La próxima vez pide una clave nueva. Si la compu igual se queda con el emparejamiento viejo (en la configuración de Bluetooth del sistema), no va a poder cifrar y Clawdin corta la conexión: sacalo también de ahí.
- **Si la compu lo olvidó por su cuenta** (por ejemplo, lo sacaste de la configuración de Bluetooth del sistema) y Clawdin todavía lo recuerda: al volver a conectar, Clawdin borra el emparejamiento viejo y muestra una clave nueva.
- **Windows:** si Claude Desktop no te pide la clave, emparejalo primero desde *Configuración → Bluetooth y dispositivos → Agregar dispositivo → Bluetooth → Claude Clawdin* (ahí sí pide la clave) y después tocá Connect en la ventana de Hardware Buddy.
- Si el cartel queda en pantalla y nadie escribe la clave, se va solo a los 90 segundos.
- Se puede emparejar con hasta 3 compus; con una cuarta se olvida la más vieja. Sólo una puede estar conectada a la vez.

## Qué se ve en la pantalla

| Lo que pasa en Claude Code | Clawdin |
|---|---|
| Alguna sesión trabajando | `trabajando` |
| Un permiso pendiente | `esperando`, con el ícono de la herramienta (consola, edición, web) y el cartel "Bash: npm test" |
| Un permiso destructivo, o que el aparato no puede ver entero | `esperando` con el cartel "En la compu: ..."; si girás, `en_la_compu` |
| Lo aprobaste o rechazaste en el aparato | `aprobado` / `denegado` |
| Hay sesiones esperando pero el permiso no se puede identificar | cartel "Te esperan en la compu" |
| Claude terminó su turno (respondió sin pedir más herramientas) | `tarea_lista` (en modo oficina, cada 20 s como mucho) |
| Un comando falló (un `tool_result` con error que no es tu "no") | `fallo` |
| Tokens de salida | niveles cada 50.000 × n, con festejo (2 por día) |
| Primer emparejamiento | cartel **EMPAREJAR**, la clave grande y "ESCRIBILO EN LA COMPU", con la pantalla prendida aunque esté de noche o boca abajo |
| 30 segundos sin noticias de la PC, o se cortó el BLE | desconectado: se cierra el permiso pendiente y vuelve a lo de siempre |

Los gestos y sus reglas (guarda de 600 ms, festejos, noche, bolsillo) son los del director: [firmware/clawdin/README.md](../firmware/clawdin/README.md#permisos-de-claude-code).

## Cómo se decide un permiso

| En el aparato | El director dice | Clawdin le manda a Claude Desktop |
|---|---|---|
| Giro de 180° o más en sentido horario por el borde | `approved` | `{"cmd":"permission","id":"…","decision":"once"}` |
| Deslizar hacia abajo, o BOOT apretado 1 s | `denied` | `{"cmd":"permission","id":"…","decision":"deny"}` |
| Giro sobre un comando destructivo | `needs_pc` | nada: decide la compu |
| 30 s sin decidir | `no_decision` | nada: decide la compu |

El `id` vuelve exactamente como vino (con sus escapes), aunque sea más largo que lo que guarda el director.

## Lo que entiende y lo que contesta

| De Claude Desktop | Qué hace Clawdin | Contesta |
|---|---|---|
| Foto del estado: `total`, `running`, `waiting`, `tokens`, `prompt{id, tool, hint}` (cuando cambia algo y cada 10 s) | `OnBuddyHeartbeat`, `OnBuddyTokens` (sólo si cambió) | nada |
| `{"evt":"turn","role":"assistant","content":[…]}` | `OnBuddyTurnCompleted` si el mensaje no trae `tool_use` | nada |
| `{"evt":"turn",…}` con un `tool_result` con `"is_error":true` | `OnBuddyCommandFailed`, salvo que sea tu "no" (texto "doesn't want to proceed" o "tool use was rejected", o un deny desde el aparato en los últimos 5 s) | nada |
| `{"time":[epoch, offset]}` | pone la hora **sólo si todavía no está en hora** (la del OTA manda) | nada |
| `{"cmd":"status"}` | | `{"ack":"status","ok":true,"n":0,"data":{name, owner, sec, bat{pct, usb}, sys{up, heap}, stats{appr, deny, lvl}}}` |
| `{"cmd":"name","name":"…"}` | lo guarda en NVS (hasta 32 bytes) y lo muestra en el status. El nombre de Bluetooth sigue siendo "Claude Clawdin" | `{"ack":"name","ok":true,"n":0}` |
| `{"cmd":"owner","name":"…"}` | lo guarda en NVS | `{"ack":"owner","ok":true,"n":0}` |
| `{"cmd":"unpair"}` | borra todos los emparejamientos | `{"ack":"unpair","ok":true,"n":0}` |
| `char_begin`, `file`, `chunk`, `file_end`, `char_end` (soltar una carpeta en la ventana) | nada: Clawdin no guarda archivos | `ok:false` con `"error":"Clawdin no recibe archivos"`, enseguida (la PC no espera el timeout) |
| Cualquier otro `cmd` | nada | `ok:false` con `"error":"comando desconocido"` |
| JSON roto, líneas de más de 8 KB, cosas que no conoce | se descartan sin romper nada | nada |

`msg` y `entries` (las líneas de la charla) llegan pero no se muestran: la cara no tiene lugar para texto corrido.

## Seguridad

- **Cifrado obligatorio.** LE Secure Connections con bonding y protección contra intermediarios (MITM), sin el pareo viejo ("legacy"), clave de 128 bits. Clawdin se anuncia como *DisplayOnly*: inventa la clave, la muestra y la escribís en la compu. Las dos características (RX y TX) y la suscripción a TX sólo funcionan con el enlace cifrado y autenticado; sin eso no se lee ni se escribe nada. Por las dudas, el núcleo tampoco procesa bytes ni manda decisiones si el enlace no está cifrado. `"sec": true` en el status quiere decir eso.
- **Un pareo fallido corta la conexión** (clave mal escrita, o una compu que intenta emparejar sin clave).
- **La clave no va al log**, sólo a la pantalla.
- **Nada destructivo se aprueba desde el aparato**, en tres capas: el director no aprueba (muestra `en_la_compu`), la capa BLE vuelve a revisar el comando antes de mandar `once` (aunque el director dijera `approved`), y un permiso que alguna vez fue destructivo queda así aunque la PC le cambie el texto.
- **Lo que no se ve entero va a la compu:** un comando de más de 511 caracteres, uno que no vino o vino vacío, uno con un carácter nulo o caracteres de control que esconden parte del texto (por ejemplo `ls\u0000; rm -rf /` o secuencias de escape de terminal), una herramienta con un nombre larguísimo, o un id que no se puede devolver igual. Rechazar sí se puede.
- **Una decisión vale para el permiso pendiente y una sola vez:** si el id no es el de la foto más reciente, si la PC ya lo resolvió o si ya se contestó, no se manda nada.
- **Sin archivos.** El folder push se rechaza siempre, así que no hay rutas que validar ni nada que se pueda pisar.
- Lo que viaja por el aire después de emparejar va cifrado (AES-CCM); antes de emparejar no viaja nada.

## Límites

- Una conexión a la vez. Hasta 3 compus emparejadas.
- Líneas de hasta 8 KB (un evento `turn` llega hasta 4 KB; una foto con un comando largo puede ser más). Lo que no entra se descarta entero.
- "Turno terminado" y "comando fallido" salen del contenido del evento `turn` con reglas simples (ver la tabla); hay que confirmar con la placa qué manda Claude Desktop de verdad.
- La hora de Claude Desktop sólo se usa si el aparato no la tiene (por ejemplo, arrancó sin WiFi). Si después llega la del OTA, gana esa.
- BLE y WiFi comparten la radio del ESP32-S3 (coexistencia por software): puede sumar algo de latencia a la voz. Hay que medirlo. xiaozhi apaga el ahorro de energía del WiFi mientras hablás (`WIFI_PS_NONE`, con `ESP_ERROR_CHECK`); desde ESP-IDF 5.0 la coexistencia ya no exige el modo "modem sleep", pero hay que confirmarlo en la placa.
- El aprovisionamiento de WiFi por BluFi usa el mismo Bluetooth: si alguien lo prende en xiaozhi, la capa BLE de Clawdin no arranca (queda una línea en el log). Clawdin configura el WiFi por el hotspot, como viene de fábrica.

## Cómo está hecho

```
Claude Desktop ──BLE "Claude Clawdin" (Nordic UART, cifrado)──▶ tarea de NimBLE
   escritura en RX ─▶ ByteRing (16 KB, PSRAM) ──▶ tarea clawdin_ble ─▶ LineAssembler (8 KB) ─▶ BuddyLink
                                                                             │
       ClawdinFaceDisplay::OnBuddyHeartbeat / TurnCompleted / Tokens / CommandFailed / Disconnected
                                                                             │
   tarea de la cara: director ─▶ clawdin_on_approval_decision ─▶ cola ─▶ BuddyLink ─▶ notificación en TX
```

| Archivo | Qué hace | ESP-IDF |
|---|---|---|
| `firmware/clawdin/ble/json_lite.*` | JSON sin memoria dinámica: valida la línea (RFC 8259, anidamiento acotado, sin recursión) y lee campos sobre el texto; escribe con escapes | No |
| `firmware/clawdin/ble/line_assembler.*` | Junta los pedazos hasta el `\n`, descarta líneas gigantes enteras y pedazos viejos | No |
| `firmware/clawdin/ble/buddy_protocol.*` | `BuddyLink`: el protocolo entero (fotos, turnos, hora, comandos, acks, decisiones, 30 s de silencio) | No |
| `firmware/clawdin/ble/pairing_overlay.*` | El cartel de la clave con la fuente de 5 × 7, dentro del círculo de 466 px | No |
| `firmware/clawdin/ble/byte_ring.h` | Cola de bytes entre la tarea de NimBLE y `clawdin_ble`, sin locks | No |
| `firmware/clawdin/ble/buddy_ble.*` | NimBLE: servicio, seguridad, publicidad, tareas, NVS, status | Sí |

- **Tareas:** los callbacks de NimBLE no tocan el display ni NVS; dejan bytes y eventos. `clawdin_ble` (prioridad 2, por encima de la cara y por debajo del audio) hace todo lo demás y se despierta con cada evento o cada 200 ms. La tarea de la cara sólo encola la decisión.
- **Publicidad:** cada 100 a 150 ms, con el UUID del servicio en el paquete y el nombre completo en la respuesta al escaneo (no entran juntos en 31 bytes; igual que el firmware de referencia).
- **Notificaciones:** partidas en MTU − 3 bytes (hasta 244), con reintentos si NimBLE se queda sin buffers.
- **NVS** (espacio `clawdin_ble`): `name`, `owner`, `appr`, `deny`. Los emparejamientos los guarda NimBLE en su propio espacio de NVS.
- **El cartel de la clave** lo dibuja `ClawdinFaceDisplay` encima de la cara (en el `FrameCompositor`, con el corrimiento contra marcas), sin tocar el `FaceEngine`, que sigue idéntico al mockup. Mientras está, la pantalla queda al 60 % como mínimo y no se muestran otros carteles.

### Configuración

En el `config.json` de las dos placas (`sdkconfig_append`): Bluetooth con NimBLE, sólo periférico (sin central ni observador), una conexión, 3 bonds guardados en NVS, Secure Connections sin legacy, MTU preferido 247, memoria de NimBLE en PSRAM (`CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL`) y coexistencia con el WiFi por software. Un test controla que las dos placas tengan las mismas líneas.

- `CLAWDIN_BUDDY_BLE` en `boards/clawdin-amoled-1.75/config.h` (1 por defecto): en 0 no se prende al arrancar. Para recuperar también la RAM y el flash, sacá las líneas `CONFIG_BT_*` del `config.json`.
- Tamaño: la app pesaba 2.494.464 bytes antes del BLE y la partición de la app (`partitions/v2/16m.csv` de xiaozhi, `ota_0` y `ota_1`) es de 4.128.768. Se le reservan 600 KB a NimBLE y a la coexistencia y sobra más de 1 MB; el número de verdad sale del primer build.
- RAM interna: el controlador de BLE usa RAM interna aunque el host esté en PSRAM. Al arrancar, el log dice cuánta quedaba antes y después (`RAM interna libre: X -> Y bytes`).

## Probarlo en la PC

```powershell
# El núcleo (JSON, armado de líneas, protocolo, cartel, flujo con el director): suite fw-host
.venv\Scripts\python.exe tools\run_tests.py --only fw-host
# Que la capa de NimBLE compile contra los headers de xiaozhi y stubs de NimBLE (con y sin Bluetooth): fw-esp
.venv\Scripts\python.exe tools\run_tests.py --only fw-esp
# El simulador contra el núcleo del firmware, UUIDs, config de las placas y lugar en la partición: ble
.venv\Scripts\python.exe tools\run_tests.py --only ble
```

La suite `ble` compila `tools/ble/tests/buddy_link_cli.cc` (el `BuddyLink` y el director de verdad en un programa de consola) y le manda lo que arma el simulador: el escenario completo, permisos destructivos que nunca se aprueban, ids con escapes, silencio, líneas gigantes.

## buddy_sim.py: Claude Desktop de mentira, para la placa

`tools/ble/buddy_sim.py` hace lo mismo que Claude Desktop: escanea, se conecta a "Claude Clawdin", manda owner, la hora y status, fotos cada 10 s y un permiso, espera tu decisión en el aparato y la muestra. Después manda un fin de turno, un folder push (tiene que dar `ok:false`) y status otra vez.

Necesita [bleak](https://github.com/hbldh/bleak), que no está en el venv del repo:

```powershell
python -m venv .venv-ble
.venv-ble\Scripts\python.exe -m pip install bleak
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --scan                 # qué se ve
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py                        # permiso "npm test"
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --hint "rm -rf build"  # destructivo
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --unpair               # borrar los emparejamientos
```

En Windows emparejalo antes desde la configuración de Bluetooth del sistema (ahí escribís la clave que muestra Clawdin); en macOS el sistema la pide solo. Sin bleak, el script explica cómo instalarlo y sale con código 2.

## Probar con la placa

La placa llega entre el 14 y el 21 de octubre. En orden:

1. **Compilación real.** Que el build de GitHub Actions compile con NimBLE (los stubs de la PC no son ESP-IDF) y anotar el tamaño de la app: tiene que quedar bien abajo de 4.128.768 bytes.
2. **Arranque.** En el monitor serie: `BLE 'Claude Clawdin' prendido; RAM interna libre: X -> Y bytes`. Que la palabra de activación, el audio y la cara sigan andando igual (la RAM interna es lo justo). Si no alcanza, `CLAWDIN_BUDDY_BLE 0` y avisar.
3. **Escaneo.** `buddy_sim.py --scan` ve "Claude Clawdin" con el servicio Nordic UART.
4. **Emparejar desde Claude Desktop** (Windows). El cartel EMPAREJAR: que la clave se lea bien en la pantalla redonda (tamaño, contraste, centrado, nada cortado por el borde), también de noche y boca abajo. Al escribirla, el cartel se va y la ventana de Hardware Buddy muestra `sec` y el status (nombre, batería, tiempo encendido, nivel).
5. **Clave mal escrita:** se corta la conexión y el cartel se va.
6. **Reconexión:** reiniciar Clawdin y la compu; se reconecta sola sin pedir clave (emparejamiento guardado en NVS).
7. **Forget** en la ventana: Clawdin contesta el `unpair` y la próxima vez pide una clave nueva. Lo mismo si se lo saca desde la configuración de Bluetooth del sistema.
8. **Permiso seguro** (por ejemplo `npm test` en Claude Code): girar por el borde aprueba y Claude Code sigue; deslizar hacia abajo o BOOT 1 s lo rechaza.
9. **Permiso destructivo** (`rm -rf build`): el giro muestra `en_la_compu` y no manda nada; BOOT 1 s lo rechaza.
10. **Sin decidir 30 s:** "Te esperan en la compu" y no se manda nada.
11. **Cerrar Claude Desktop:** a los 30 s Clawdin deja de mostrar el permiso y vuelve a lo de siempre.
12. **Eventos `turn`:** con `buddy_sim.py` y con Claude Desktop de verdad, mirar en el log qué llega (roles, `tool_use`, `tool_result` con `is_error`) y confirmar que `tarea_lista` sale al final del turno y `fallo` sólo cuando falla un comando, no cuando decís que no.
13. **Tokens:** los niveles suben con los tokens de salida y el festejo no pisa un permiso.
14. **Hora:** arrancar sin WiFi y conectar Claude Desktop pone la hora (modo noche, `reloj`); con WiFi manda la del OTA.
15. **WiFi y BLE juntos:** hablarle a Clawdin con Claude Desktop conectado; que el audio no se corte y medir la latencia de la primera palabra contra la de sin BLE. Que no se reinicie al empezar a hablar (xiaozhi pone `WIFI_PS_NONE` con `ESP_ERROR_CHECK`) ni aparezca "Should enable WiFi modem sleep" en el log, y que el BLE siga conectado mientras habla.
16. **Notificaciones partidas:** el status llega entero con el MTU que negocie Windows (y con 23 si algún cliente no negocia).
17. **Batería:** el porcentaje y `usb` del status coinciden con la realidad (con y sin el cable).
18. **NVS:** `name` y `owner`, y los aprobados y rechazados, sobreviven un reinicio.
19. **Horas conectado:** el `heap` del status no baja con el tiempo.
