# Clawdin y Claude Desktop por BLE

Clawdin habla el protocolo **Hardware Buddy** de Claude Desktop: por Bluetooth LE le llega el estado de tus sesiones de Claude Code (cuántas hay, cuáles trabajan, cuáles esperan un permiso, los tokens) y desde el aparato podés **aprobar o rechazar los permisos** sin ir a la compu. Lo destructivo (`rm -rf`, `git push --force`...) nunca se aprueba desde Clawdin: eso, en la compu.

El protocolo es de Anthropic ([anthropics/claude-desktop-buddy](https://github.com/anthropics/claude-desktop-buddy), `REFERENCE.md`): JSON en UTF-8, un objeto por línea, sobre el servicio Nordic UART. Es una función para desarrolladores de Claude Desktop, no un producto con soporte oficial.

Estado: **probado en la PC** (el protocolo, la seguridad del lado del firmware, el flujo completo de un permiso con el director de verdad y un simulador de Claude Desktop contra el núcleo del firmware). **Falta compilarlo con ESP-IDF de verdad** ([En la primera compilación](#en-la-primera-compilación-github-actions)) y **probarlo con la placa** ([Probar con la placa](#probar-con-la-placa)).

## Emparejar

1. En Claude Desktop (Windows o macOS): **Help → Troubleshooting → Enable Developer Mode**. Aparece el menú **Developer**.
2. **Developer → Open Hardware Buddy…** abre la ventana de emparejamiento.
3. Tocá **Connect** y elegí **Claude Clawdin** en la lista. La primera vez el sistema pide permiso para usar el Bluetooth.
4. En la pantalla de Clawdin aparece el cartel **EMPAREJAR** con una clave de 6 dígitos (por ejemplo `482 907`). Escribila en la compu cuando el sistema la pida.
5. Listo: el cartel se va, el enlace queda cifrado y la ventana de Hardware Buddy muestra el estado de Clawdin (nombre, batería, tiempo encendido, aprobados, rechazados y nivel).

El BLE se prende unos segundos después que el resto: Clawdin espera a que xiaozhi esté andando y su motor de audio armado (o 45 s, si no hay WiFi). Si recién lo enchufaste y no aparece en la lista, esperá un poco.

Después se reconecta solo cada vez que los dos están prendidos, sin volver a pedir la clave (la clave del enlace queda guardada en los dos lados). La ventana sólo hace falta para emparejar o mirar las estadísticas.

- **Después de grabar por USB la imagen completa** (se borra el NVS, y con él los emparejamientos): sacá "Claude Clawdin" de la configuración de Bluetooth de la compu y emparejá de nuevo. Si no, la compu se queda con el emparejamiento viejo, no puede cifrar y Clawdin corta la conexión. Por OTA no se pierde.
- **Olvidarlo:** el botón **Forget** de la ventana le manda `unpair` a Clawdin, que borra todos los emparejamientos guardados. La próxima vez pide una clave nueva. Si la compu igual se queda con el emparejamiento viejo (en la configuración de Bluetooth del sistema), no va a poder cifrar y Clawdin corta la conexión: sacalo también de ahí.
- **Si la compu lo olvidó por su cuenta** (por ejemplo, lo sacaste de la configuración de Bluetooth del sistema) y Clawdin todavía lo recuerda: **reiniciá Clawdin y emparejá en los 5 minutos siguientes**. En esa ventana Clawdin borra el emparejamiento viejo y muestra una clave nueva; después lo rechaza (ver [Seguridad](#seguridad)).
- **Windows:** si Claude Desktop no te pide la clave, emparejalo primero desde *Configuración → Bluetooth y dispositivos → Agregar dispositivo → Bluetooth → Claude Clawdin* (ahí sí pide la clave) y después tocá Connect en la ventana de Hardware Buddy.
- Si el cartel queda en pantalla y nadie escribe la clave, se va solo a los 90 segundos. Una conexión que no se cifra en 60 segundos se corta (hay una sola: no puede quedar tomada).
- Se puede emparejar con hasta 3 compus; con una cuarta se olvida la más vieja. Sólo una puede estar conectada a la vez.
- En el **primer** emparejamiento, el dueño y la hora (que Claude Desktop manda una sola vez al conectar) pueden perderse si llegan antes de que el enlace esté cifrado: quedan en la reconexión siguiente.

## Qué se ve en la pantalla

| Lo que pasa en Claude Code | Clawdin |
|---|---|
| Alguna sesión trabajando | `trabajando` |
| Un permiso pendiente | `esperando`, con el ícono de la herramienta (consola, edición, web) y el cartel "Bash: npm test" |
| Un permiso destructivo, que no llegó entero al aparato o que no entra entero en el cartel (35 caracteres con la herramienta; ver [Seguridad](#seguridad)) | `esperando` con el cartel "En la compu: ..."; si girás, `en_la_compu` |
| Lo aprobaste o rechazaste en el aparato | `aprobado` / `denegado` |
| Hay sesiones esperando pero el permiso no se puede identificar | cartel "Te esperan en la compu" |
| Claude terminó su turno (`"completed": true` en la foto; si la PC no lo manda, un mensaje del asistente sin más herramientas) | `tarea_lista` (en modo oficina, cada 20 s como mucho) |
| Un comando falló (un `tool_result` con error que no es tu "no") | `fallo` |
| Tokens de salida | niveles cada 50.000 × n, con festejo (2 por día) |
| Primer emparejamiento | cartel **EMPAREJAR**, la clave grande y "ESCRIBILO EN LA COMPU", con la pantalla prendida aunque esté de noche o boca abajo |
| 30 segundos sin noticias de la PC, o se cortó el BLE | desconectado: se cierra el permiso pendiente y vuelve a lo de siempre. Si al reconectar la PC manda el mismo permiso, vuelve a aparecer y se puede decidir |

Los gestos y sus reglas (guarda de 600 ms, festejos, noche, bolsillo) son los del director: [firmware/clawdin/README.md](../firmware/clawdin/README.md#permisos-de-claude-code).

## Cómo se decide un permiso

| En el aparato | El director dice | Clawdin le manda a Claude Desktop |
|---|---|---|
| Giro de 180° o más en sentido horario por el borde | `approved` | `{"cmd":"permission","id":"…","decision":"once"}` |
| Deslizar hacia abajo, o BOOT apretado 1 s | `denied` | `{"cmd":"permission","id":"…","decision":"deny"}` |
| Giro sobre un comando destructivo o que no entra entero en el cartel | `needs_pc` | nada: decide la compu |
| 30 s sin decidir | `no_decision` | nada: decide la compu |

El `id` vuelve exactamente como vino (con sus escapes), aunque sea más largo que lo que guarda el director.

## Lo que entiende y lo que contesta

| De Claude Desktop | Qué hace Clawdin | Contesta |
|---|---|---|
| Foto del estado: `total`, `running`, `waiting`, `tokens`, `prompt{id, tool, hint}` (cuando cambia algo y cada 10 s) | `OnBuddyHeartbeat`, `OnBuddyTokens` (sólo si cambió) | nada |
| `"completed": true` en la foto (lo que usa el firmware de referencia) | `OnBuddyTurnCompleted`, una vez, cuando pasa de `false` (o de no estar) a `true` | nada |
| `{"evt":"turn","role":"assistant","content":[…]}` | `OnBuddyTurnCompleted` si el mensaje no trae `tool_use`, **sólo mientras las fotos no traigan `completed`** | nada |
| `{"evt":"turn",…}` con un `tool_result` con `"is_error":true` | `OnBuddyCommandFailed`, salvo que sea tu "no" (texto "doesn't want to proceed" o "tool use was rejected", o un deny desde el aparato en los últimos 5 s) | nada |
| `{"time":[epoch, offset]}` | pone la hora **sólo si todavía no está en hora** (la del OTA manda) | nada |
| `{"cmd":"status"}` | | `{"ack":"status","ok":true,"n":0,"data":{name, owner, sec, bat{pct, usb}, sys{up, heap, heap_psram, stk_ble, stk_host}, stats{appr, deny, lvl}}}` |
| `{"cmd":"name","name":"…"}` | lo guarda en NVS (hasta 32 bytes) y lo muestra en el status. El nombre de Bluetooth sigue siendo "Claude Clawdin" | `{"ack":"name","ok":true,"n":0}` |
| `{"cmd":"owner","name":"…"}` | lo guarda en NVS | `{"ack":"owner","ok":true,"n":0}` |
| `{"cmd":"unpair"}` | borra todos los emparejamientos | `{"ack":"unpair","ok":true,"n":0}` |
| `char_begin`, `file`, `chunk`, `file_end`, `char_end` (soltar una carpeta en la ventana) | nada: Clawdin no guarda archivos | `ok:false` con `"error":"Clawdin no recibe archivos"`, enseguida (la PC no espera el timeout) |
| Cualquier otro `cmd` | nada | `ok:false` con `"error":"comando desconocido"` |
| JSON roto, líneas de más de 8 KB, cosas que no conoce | se descartan sin romper nada | nada |

En el status, `heap` es la **RAM interna** libre: la que escasea (la placa de referencia no tiene PSRAM, así que mide lo mismo). `heap_psram`, `stk_ble` y `stk_host` (lo mínimo que les sobró a las pilas de `clawdin_ble` y del host de NimBLE, en bytes) son extras de Clawdin: la PC ignora los campos que no conoce.

`msg` y `entries` (las líneas de la charla) llegan pero no se muestran: la cara no tiene lugar para texto corrido.

## Seguridad

- **Cifrado obligatorio.** LE Secure Connections con bonding y protección contra intermediarios (MITM), sin el pareo viejo ("legacy"), clave de 128 bits. Clawdin se anuncia como *DisplayOnly*: inventa la clave, la muestra y la escribís en la compu. Las dos características (RX y TX) y la suscripción a TX sólo funcionan con el enlace cifrado y autenticado: el aparato **no acepta nada sin cifrar** (lo que la PC escriba antes, NimBLE lo rechaza o lo tira). Por las dudas, el núcleo tampoco procesa bytes ni manda decisiones si el enlace no está cifrado. `"sec": true` en el status quiere decir eso.
- **Un pareo fallido corta la conexión** (clave mal escrita, o una compu que intenta emparejar sin clave). Una conexión que no se cifra en 60 s, también.
- **Volver a emparejar una compu conocida** sólo se acepta en los 5 minutos después de prender el BLE. Si se aceptara siempre, cualquiera que copie la dirección Bluetooth de tu compu podría hacer que Clawdin borre el emparejamiento bueno (sin saber la clave no aprueba nada, pero te obliga a emparejar de nuevo).
- **La clave no va al log**, sólo a la pantalla.
- **Nada destructivo se aprueba desde el aparato**, en tres capas: el director no aprueba (muestra `en_la_compu`), la capa BLE vuelve a revisar el comando antes de mandar `once` (aunque el director dijera `approved`), y un permiso que alguna vez fue destructivo queda así aunque la PC le cambie el texto, aunque mande el mismo id escrito con otros escapes (`"req_1"` y `"req_1"` son el mismo) y aunque vuelva después de un corte. Esa memoria (8 ids) está separada de la de los que sólo no entraban en el cartel: muchos comandos largos seguidos no hacen olvidar un destructivo.
- **El detector de destructivos lee lo que PowerShell lee:** las rayas tipográficas (U+2013, U+2014, U+2015) cuentan como `-` (`rm C:\p –r` es `Remove-Item -Recurse`), las comillas tipográficas como comillas y los espacios raros como espacios, en el aparato y en el hook del relay.
- **Lo que no llega entero va a la compu:** un comando de más de 511 caracteres, uno que no vino o vino vacío, una herramienta que no vino, vino vacía o no es un texto, un carácter nulo o caracteres de control (también DEL y los C1, escapados o crudos) que esconden parte del texto (por ejemplo `ls\u0000; rm -rf /` o secuencias de escape de terminal), o una herramienta con un nombre larguísimo. En todos esos casos rechazar sí se puede.
- **Lo que no entra entero en la pantalla tampoco se aprueba**, igual que por el relay. El cartel es una sola línea: `"<herramienta>: <comando>"` en 35 caracteres como mucho (contados en caracteres, no en bytes), con herramienta y comando (los dos con algo visible), sin caracteres de control y sólo con lo que la fuente dibuja tal cual: lo que saldría "?" (emoji, chino, cirílico, el euro), los invisibles y de dirección (U+200B, U+202E, U+2028...), los espacios raros (NBSP) y "¿" "¡" no se aprueban, porque aprobar un "?" es aprobar algo que no viste (`director/banner_fold.h`, la misma tabla que usa la fuente). Un comando seguro más largo ya no se aprueba cortado con "..": queda para la compu como un destructivo (el giro contesta `needs_pc`, rechazar sí se puede, la capa BLE no manda `once` aunque el director dijera `approved`, y queda así aunque la PC cambie el texto). Es la misma función para los dos caminos, `PromptFitsBanner` (`firmware/clawdin/director/prompt_banner.h`), adentro de `PromptNeedsPc`. El costo: muchos comandos reales se aprueban en la compu; ver [aviso-y-cortados.md](aviso-y-cortados.md#2-comandos-cortados-la-misma-regla-por-ble-y-por-el-relay).
- **La regla confía en que el `hint` de Claude Desktop sea el comando entero.** La referencia del protocolo sólo muestra un ejemplo (`"hint": "rm -rf /tmp/foo"`) y no dice si es la entrada completa, un recorte o un resumen. El relay lo arma él mismo con lo que de verdad corre (nunca una `description`); por BLE no hay cómo verificarlo desde el aparato. Está en [Probar con la placa](#probar-con-la-placa) (paso 25): si Desktop recorta o resume, hay que mandar a la compu todo lo de BLE que no se pueda verificar.
- **Los ids `r-...` son del relay** (la placa le ofrece primero a él cada decisión con ese prefijo). Si Claude Desktop mandara uno así, viaja al director con un alias (`~...`) y su decisión vuelve por BLE.
- **Un id que no se puede devolver igual** (de 256 bytes o más) no se contesta nunca, ni para aprobar ni para rechazar: decide sólo la compu. El director igual muestra `denegado` si lo rechazás en el aparato.
- **Un pedazo perdido nunca se pega.** Si la cola de bytes del aparato se llena (la tarea `clawdin_ble` se trabó), lo que no entró se pierde, la línea cortada se tira entera y también lo que llegue hasta el próximo `\n`. Así no puede armarse otra línea válida, por ejemplo un permiso sin la parte destructiva del comando. Si la PC escribió con respuesta, se entera del error.
- **Una decisión vale para el permiso pendiente y una sola vez:** si el id no es el de la foto más reciente, si la PC ya lo resolvió o si ya se contestó, no se manda nada.
- **Sin archivos.** El folder push se rechaza siempre, así que no hay rutas que validar ni nada que se pueda pisar.
- Lo que viaja por el aire después de emparejar va cifrado (AES-CCM).
- **La regla de los destructivos la sostiene el firmware de Clawdin, no Claude Desktop:** la PC acepta `once` de cualquier aparato emparejado. Las claves de los emparejamientos quedan en NVS sin cifrar (no hay cifrado de flash): quien se lleve el aparato y lea la flash podría hacerse pasar por Clawdin. **Si perdés el aparato**, tocá Forget en Claude Desktop y sacalo también de la configuración de Bluetooth de la compu.

## Límites

- Una conexión a la vez. Hasta 3 compus emparejadas.
- Líneas de hasta 8 KB (un evento `turn` llega hasta 4 KB; una foto con un comando largo puede ser más). Lo que no entra se descarta entero.
- "Turno terminado" sale de `completed` en la foto; si la PC no lo manda, de una regla simple sobre el evento `turn` (ver la tabla). "Comando fallido" sale siempre del evento `turn`. Hay que confirmar con la placa qué manda Claude Desktop de verdad.
- Si la decisión no llega a la PC (se cortó el enlace justo, o NimBLE no pudo notificar), el director ya mostró `aprobado` o `denegado`: queda en el log (`decide la compu`) y Claude Code sigue esperando en la compu, como con `no_decision`.
- La hora de Claude Desktop sólo se usa si el aparato no la tiene (por ejemplo, arrancó sin WiFi). Si después llega la del OTA, gana esa.
- BLE y WiFi comparten la radio del ESP32-S3 (coexistencia por software): puede sumar algo de latencia a la voz. Hay que medirlo. xiaozhi apaga el ahorro de energía del WiFi mientras hablás (`WIFI_PS_NONE`, con `ESP_ERROR_CHECK`); desde ESP-IDF 5.0 la coexistencia ya no exige el modo "modem sleep", pero hay que confirmarlo en la placa.
- El aprovisionamiento de WiFi por BluFi usa el mismo Bluetooth: si alguien lo prende en xiaozhi, la capa BLE de Clawdin no arranca (queda una línea en el log). Clawdin configura el WiFi por el hotspot, como viene de fábrica.

## Cómo está hecho

```
Claude Desktop ──BLE "Claude Clawdin" (Nordic UART, cifrado)──▶ tarea de NimBLE
   escritura en RX ─▶ ByteRing (16 KB, PSRAM, con huecos) ──▶ tarea clawdin_ble ─▶ LineAssembler (8 KB) ─▶ BuddyLink
                                                                                        │
       ClawdinFaceDisplay::OnBuddyHeartbeat / TurnCompleted / Tokens / CommandFailed / Disconnected
                                                                                        │
   tarea de la cara: director ─▶ clawdin_on_approval_decision ─▶ cola ─▶ BuddyLink ─▶ NotifyChunker ─▶ TX
```

| Archivo | Qué hace | ESP-IDF |
|---|---|---|
| `firmware/clawdin/ble/json_lite.*` | JSON sin memoria dinámica: valida la línea (RFC 8259, anidamiento acotado, sin recursión) y lee campos sobre el texto; escribe con escapes | No |
| `firmware/clawdin/ble/line_assembler.*` | Junta los pedazos hasta el `\n`, descarta líneas gigantes enteras, pedazos viejos y líneas con un hueco | No |
| `firmware/clawdin/ble/buddy_protocol.*` | `BuddyLink`: el protocolo entero (fotos, turnos, hora, comandos, acks, decisiones, 30 s de silencio) y cómo se vacía la cola | No |
| `firmware/clawdin/ble/pairing_overlay.*` | El cartel de la clave con la fuente de 5 × 7, dentro del círculo de 466 px | No |
| `firmware/clawdin/ble/byte_ring.h` | Cola de bytes entre la tarea de NimBLE y `clawdin_ble`, sin locks; marca un hueco donde se perdió algo | No |
| `firmware/clawdin/ble/notify_chunker.h` | Parte cada línea en notificaciones de MTU − 3 bytes; si una quedó cortada, manda un `\n` antes de la siguiente para que la PC no las pegue | No |
| `firmware/clawdin/ble/buddy_ble.*` | NimBLE: servicio, seguridad, publicidad, tareas, NVS, status | Sí |

- **Arranque:** el constructor de la placa sólo reserva los buffers (en PSRAM), lee NVS y crea la tarea `clawdin_ble`. En este xiaozhi el AFE (palabra de activación y proceso de voz) pide su RAM interna tarde: la primera vez que el aparato pasa a `idle`, desde la tarea `main` (`EnableWakeWordDetection` → `InitializeAudioEngine`). Por eso la tarea espera a que xiaozhi esté andando (estado `idle` o hablando) **y** a que el motor de audio exista (`IsWakeWordRunning()` o `IsAudioProcessorRunning()`, que se prenden después de crear el AFE); si la placa no tiene palabra de activación, alcanza con 10 s andando, y 45 s como mucho, para cuando no hay WiFi. Recién ahí mira la RAM (lo deja en el log: `Prender el BLE (...): RAM interna ..., DMA ...`) y prende el controlador y NimBLE sólo si quedan al menos 72 KB de RAM interna libre y un bloque de 16 KB. Si no alcanza, lo dice en el log y reintenta cada 30 s; Clawdin sigue andando sin Claude Desktop. Así el BLE no le saca la RAM al AFE, al audio ni a `esp_wifi_start()` (que tiene `ESP_ERROR_CHECK`: si fallara, la placa entraría en un ciclo de reinicios).
- **Tareas:** los callbacks de NimBLE no tocan el display ni NVS; dejan bytes en la cola y eventos en otra. Los bytes avisan con un solo evento a la vez, así la cola de eventos queda para los de control (conexión, cifrado, clave, decisiones). `clawdin_ble` (prioridad 2, por encima de la cara e igual que `opus_codec` y `activation` de xiaozhi; pila de 8 KB) hace todo lo demás y se despierta con cada evento o cada 200 ms. La tarea de la cara sólo encola la decisión (si la cola está llena, espera 20 ms como mucho).
- **Publicidad:** rápida (cada 100 a 150 ms) durante 30 s después de prender o de un corte, después lenta (cada 0,5 a 1 s) para dejarle la radio al WiFi. El UUID del servicio va en el paquete y el nombre completo en la respuesta al escaneo (no entran juntos en 31 bytes; igual que el firmware de referencia).
- **Conexión:** con el enlace cifrado, Clawdin pide un intervalo de 50 a 100 ms (el tráfico son unos pocos KB cada 10 s). Si la PC no acepta, sigue con el suyo.
- **Notificaciones:** partidas en MTU − 3 bytes (hasta 244), con reintentos si NimBLE se queda sin buffers. Si una línea queda a medias, la próxima sale después de un `\n` suelto.
- **NVS** (espacio `clawdin_ble`): `name`, `owner`, `appr`, `deny`. Los emparejamientos los guarda NimBLE en su propio espacio de NVS.
- **El cartel de la clave** lo dibuja `ClawdinFaceDisplay` encima de la cara (en el `FrameCompositor`, con el corrimiento contra marcas), sin tocar el `FaceEngine`, que sigue idéntico al mockup. Mientras está, la pantalla queda al 60 % como mínimo y no se muestran otros carteles.
- **Log:** cada 10 minutos, `Recursos (cada 10 min): RAM interna libre …, PSRAM libre …, pila libre clawdin_ble …, nimble_host …`.

### Configuración

En el `config.json` de las dos placas (`sdkconfig_append`): Bluetooth con NimBLE, sólo periférico (sin central ni observador), una conexión, 3 bonds guardados en NVS, Secure Connections sin legacy, MTU preferido 247, memoria de NimBLE en PSRAM (`CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL`), coexistencia con el WiFi por software, `CONFIG_BT_CTRL_BLE_MAX_ACT=2` (una publicidad y una conexión: cada instancia de más son 828 bytes de RAM interna) y el controlador y el host de NimBLE en el núcleo 1 (`CONFIG_BT_CTRL_PINNED_TO_CORE_1`, `CONFIG_BT_NIMBLE_PINNED_TO_CORE_1`), lejos del WiFi y de `audio_input`, que están en el 0, como recomienda la guía de coexistencia de ESP-IDF para el S3. Un test controla que las dos placas tengan las mismas líneas.

- `CLAWDIN_BUDDY_BLE` en `boards/clawdin-amoled-1.75/config.h` (1 por defecto): en 0 no se prende al arrancar. Para recuperar también la RAM y el flash, sacá las líneas `CONFIG_BT_*` del `config.json`.
- Tamaño: se estimó que la app pesaba unos 2.494.464 bytes antes del BLE (un número de referencia: no sale de un build de este repo, porque la CI todavía no corrió) y la partición de la app (`partitions/v2/16m.csv` de xiaozhi, `ota_0` y `ota_1`) es de 4.128.768. Se le reservan 600 KB a NimBLE y a la coexistencia y sobra más de 1 MB, sin contar lo que suma el relay (esp-mqtt ya viene con xiaozhi). Ojo: el test que lo controla sólo suma constantes; el número de verdad sale de la primera compilación ([En la primera compilación](#en-la-primera-compilación-github-actions)).
- RAM interna: el controlador de BLE usa RAM interna aunque el host esté en PSRAM. Los umbrales para prender (72 KB libres y un bloque de 16 KB, en `buddy_ble.cc`) son una estimación: se ajustan con la placa.

## Probarlo en la PC

```powershell
# El núcleo (JSON, armado de líneas, cola con huecos, notificaciones, protocolo, cartel, flujo con el director): fw-host
.venv\Scripts\python.exe tools\run_tests.py --only fw-host
# Que la capa de NimBLE compile contra los headers de xiaozhi y stubs de NimBLE (con y sin Bluetooth): fw-esp
.venv\Scripts\python.exe tools\run_tests.py --only fw-esp
# El simulador contra el núcleo del firmware, UUIDs, config de las placas y lugar en la partición: ble
.venv\Scripts\python.exe tools\run_tests.py --only ble
```

La suite `ble` compila `tools/ble/tests/buddy_link_cli.cc` (el `BuddyLink` y el director de verdad en un programa de consola) y le manda lo que arma el simulador: el escenario completo, permisos destructivos que nunca se aprueban, los que no entran en el cartel (justo el largo, uno más, UTF-8, controles, sin herramienta), ids con escapes, silencio, líneas gigantes.

## buddy_sim.py: Claude Desktop de mentira, para la placa

`tools/ble/buddy_sim.py` hace lo mismo que Claude Desktop: escanea, se conecta a "Claude Clawdin", manda owner, la hora y status, fotos cada 10 s y un permiso, espera tu decisión en el aparato y la muestra. Después manda un fin de turno, un folder push (tiene que dar `ok:false`) y status otra vez.

Necesita [bleak](https://github.com/hbldh/bleak), que no está en el venv del repo:

```powershell
python -m venv .venv-ble
.venv-ble\Scripts\python.exe -m pip install bleak
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --scan                    # qué se ve
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py                           # permiso "npm test"
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --hint "rm -rf build"     # destructivo
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --no-response --burst 10  # sin respuesta y 10 turn de 4 KB seguidos
.venv-ble\Scripts\python.exe tools\ble\buddy_sim.py --unpair                  # borrar los emparejamientos
```

En Windows emparejalo antes desde la configuración de Bluetooth del sistema (ahí escribís la clave que muestra Clawdin); en macOS el sistema la pide solo. Sin bleak, el script explica cómo instalarlo y sale con código 2.

## En la primera compilación (GitHub Actions)

No hace falta la placa: lo hace GitHub Actions. El BLE ya está en `main` junto con el relay.

1. **Compilación real.** En la primera corrida de `firmware.yml` sobre `main` (Actions → Firmware) anotar el tamaño de la app con el BLE y el relay juntos (tiene que quedar bien abajo de 4.128.768 bytes) y el resumen de `idf.py size` (IRAM y DRAM: que el controlador de BLE entre). Los stubs de la PC sólo comprueban sintaxis y tipos. Con el tamaño de verdad, actualizar `tools/ble/tests/test_ble_config.py`.

## Probar con la placa

La placa llega entre el 14 y el 21 de octubre. Las mediciones de RAM se hacen **con las dos capas andando**: el relay configurado y conectado al broker ([relay.md](relay.md#probar-con-la-placa)), Claude Desktop por BLE y la voz. Orden de arranque: el constructor de la placa crea las tareas `clawdin_ble`, `clawdin_relay` y `clawdin_console` (sus pilas, unos 18 KB internos, se reservan ahí); el BLE espera al motor de audio de xiaozhi y el relay espera el WiFi y la hora (NTP), y abre su conexión TLS con el broker, que puede llegar antes o después del BLE. Si el relay toma la RAM antes, el BLE lo ve en su medición y reintenta cada 30 s.

Las comparaciones (`CLAWDIN_BUDDY_BLE` en 0, sacar `PINNED_TO_CORE_1`) piden otro firmware: instalalo **por OTA con un número de versión más alto** (no por USB, que borra el NVS y con él los emparejamientos y la configuración del relay). Si lo grabás por USB, después hay que emparejar de nuevo y volver a mandar la línea del relay.

En orden:

1. **Arranque.** En el monitor serie, después de que xiaozhi quede en `idle` y arme el AFE (`Before AFE create: ...`): `Prender el BLE (el motor de audio ya está armado): RAM interna ..., DMA ...` y `BLE 'Claude Clawdin' prendido; RAM interna libre: X -> Y bytes`. Que la línea del BLE salga **después** de la del AFE. Si en cambio aparece `No alcanza la RAM interna para el BLE`, anotar los números, ajustar los umbrales (o poner `CLAWDIN_BUDDY_BLE` en 0) y avisar. Que la palabra de activación, el audio y la cara sigan andando igual.
2. **RAM con todo andando.** Con WiFi, voz (hablarle), el relay conectado al broker y Claude Desktop conectado, mirar la línea `Recursos` del log y `heap` en el status: la RAM interna libre no tiene que bajar de unos 20 KB. Con eso, calibrar `kMinInternalFreeToStart`.
3. **Pilas.** En la misma línea (o `stk_ble` y `stk_host` en el status), después de un permiso, un status y un turn grande: que a `clawdin_ble` y a `nimble_host` les sobre al menos 1 KB. Si no, subir la pila (`kWorkerStack`, `CONFIG_BT_NIMBLE_HOST_TASK_STACK_SIZE`). Las del relay y de MQTT las muestra `clawdin-relay-estado`.
4. **Escaneo.** `buddy_sim.py --scan` ve "Claude Clawdin" con el servicio Nordic UART (primero con la publicidad rápida, y a los 30 s sigue apareciendo con la lenta).
5. **Emparejar desde Claude Desktop** (Windows). El cartel EMPAREJAR: que la clave se lea bien en la pantalla redonda (tamaño, contraste, centrado, nada cortado por el borde), también de noche y boca abajo. Al escribirla, el cartel se va y la ventana de Hardware Buddy muestra `sec` y el status (nombre, batería, tiempo encendido, nivel). En este **primer** emparejamiento, mirar si el status ya trae `owner` y si llegó la hora; si no, que lleguen en la reconexión siguiente (y anotarlo acá).
6. **Clave mal escrita:** se corta la conexión y el cartel se va. **Conectar sin emparejar** (por ejemplo, con nRF Connect sin cifrar): a los 60 s Clawdin corta.
7. **Reconexión:** reiniciar Clawdin y la compu; se reconecta sola sin pedir clave (emparejamiento guardado en NVS).
8. **Forget** en la ventana: Clawdin contesta el `unpair` y la próxima vez pide una clave nueva. Sacarlo sólo de la configuración de Bluetooth del sistema: emparejar de nuevo funciona en los 5 minutos después de reiniciar Clawdin, y después no (queda `Una compu conocida quiere emparejar de nuevo` en el log).
9. **Permiso seguro** (por ejemplo `npm test` en Claude Code): girar por el borde aprueba y Claude Code sigue; deslizar hacia abajo o BOOT 1 s lo rechaza.
10. **Permiso destructivo** (`rm -rf build`): el giro muestra `en_la_compu` y no manda nada; BOOT 1 s lo rechaza.
11. **Sin decidir 30 s:** "Te esperan en la compu" y no se manda nada.
12. **Corte con un permiso pendiente:** apagar y prender el Bluetooth de la compu antes de los 30 s; cuando Claude Desktop vuelve con el mismo permiso, reaparece y se puede aprobar.
13. **Cerrar Claude Desktop:** a los 30 s Clawdin deja de mostrar el permiso y vuelve a lo de siempre.
14. **Eventos `turn` y `completed`:** con Claude Desktop de verdad, mirar en el log qué llega (roles, `tool_use`, `tool_result` con `is_error`) y si las fotos traen `completed`. Confirmar que `tarea_lista` sale al final del turno (no en el medio, por un texto antes de una herramienta) y `fallo` sólo cuando falla un comando, no cuando decís que no.
15. **Tokens:** los niveles suben con los tokens de salida y el festejo no pisa un permiso.
16. **Hora:** arrancar sin WiFi y conectar Claude Desktop pone la hora (modo noche, `reloj`); con WiFi manda la del OTA.
17. **WiFi y BLE juntos:** hablarle a Clawdin con Claude Desktop conectado; que el audio no se corte y medir la latencia de la primera palabra contra la de sin BLE (`CLAWDIN_BUDDY_BLE` en 0). Que no se reinicie al empezar a hablar (xiaozhi pone `WIFI_PS_NONE` con `ESP_ERROR_CHECK`) ni aparezca "Should enable WiFi modem sleep" en el log, y que el BLE siga conectado mientras habla. Si hay cortes, comparar sin el núcleo 1 (sacar las dos líneas `CONFIG_BT_*_PINNED_TO_CORE_1`) y con otro intervalo de conexión.
18. **Cola llena:** `buddy_sim.py --no-response --burst 10` mientras le hablás. Si aparece `Cola de BLE llena` en el log, que la línea cortada no llegue (nada raro en la pantalla) y que todo siga después; con respuesta (sin `--no-response`), que la PC vea el error.
19. **Notificaciones partidas:** el status llega entero con el MTU que negocie Windows (y con 23 si algún cliente no negocia).
20. **Batería:** el porcentaje y `usb` del status coinciden con la realidad (con y sin el cable).
21. **NVS:** `name` y `owner`, y los aprobados y rechazados, sobreviven un reinicio.
22. **Horas conectado:** el `heap` del status (RAM interna) y las pilas no bajan con el tiempo, con el relay también conectado.
23. **Permisos de Claude Code en la terminal:** con Claude Desktop conectado, pedir un permiso desde `claude` en una terminal (y desde el editor) y mirar si aparece en Hardware Buddy. Mientras Claude Desktop está conectado el relay no decide nada, así que si esas sesiones no aparecen, sus permisos no le llegan a Clawdin por ningún camino: anotarlo en la tabla de [relay.md](relay.md#qué-pasa-si-algo-falla) y decidir si el relay tiene que seguir con las sesiones de la terminal.
24. **Comandos que no entran en el cartel:** `buddy_sim.py --hint` con 29 caracteres se aprueba con el giro; con 30 (o un `npm run build -- --watch=false` de verdad desde Claude Desktop), el cartel dice "En la compu: ...", el giro muestra `en_la_compu` y la decisión queda en la compu; deslizar lo rechaza. Contar cuántos permisos reales de un día quedan para la compu ([aviso-y-cortados.md](aviso-y-cortados.md#probar-con-la-placa)).
25. **¿El `hint` es lo que corre?** Con Claude Desktop, comparar el `hint` que llega (se ve en el cartel; en uno largo, el principio de "En la compu: ...") con el comando que de verdad se ejecuta: un Bash largo, uno de varias líneas, uno con `description`, un Edit/Write y una herramienta MCP con argumentos. Si en algún caso es un recorte o un resumen, ese permiso se tiene que decidir en la compu: anotarlo y cambiar la regla por BLE.
