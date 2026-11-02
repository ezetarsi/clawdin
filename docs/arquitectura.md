# Arquitectura de Clawdin

Cómo se mueven los datos entre el aparato, el servidor de voz, Clawdin Studio, GitHub Actions, los servicios en la nube y Claude Code. Para instalar y desplegar, ver el [README](../README.md) y [deploy/README.md](../deploy/README.md).

## Las piezas

```
┌──────────────────────────── Clawdin (ESP32-S3, firmware xiaozhi + Clawdin) ───────────────────────────┐
│                                                                                                       │
│  micrófono ─▶ AFE (AEC) + MultiNet ("Hola Clawdin") ─▶ Opus 16 kHz ────────┐                           │
│  parlante  ◀─ Opus 24 kHz ◀────────────────────────────────────────────┐   │                           │
│                                                                        │   │   WebSocket (wss)         │
│  xiaozhi Application ─ estado, emociones, textos ─┐                    │   │                           │
│  táctil CST9217 ─────────────────────────────────┤                    │   │                           │
│  BOOT, VBUS/batería (AXP2101), IMU (QMI8658) ─────┼─▶ GestureDirector ─┼───┼─▶ FaceBridge ─▶ FaceEngine│
│  hora local (del OTA) ───────────────────────────┤      │             │   │                   │       │
│  capa BLE (NimBLE)    ◀──────────────────────────┘      │             │   │      FrameCompositor     │
│        ▲ decisión del permiso ◀──────────────────────────┘             │   │      (franjas sucias)     │
│        │                                                               │   │            │              │
│        │                                         CO5300 por QSPI ◀─────┼───┼────────────┘              │
└────────┼───────────────────────────────────────────────────────────────┼───┼──────────────────────────┘
         │ BLE "Claude Clawdin"                                          │   │
 Claude Desktop (Claude Code)                                            │   ▼
                                        ┌────────────────── VPS ─────────┴──────────────────────────────┐
                                        │ Caddy (TLS, filtro Device-Id) ─▶ xiaozhi-server 0.9.7          │
                                        │   VAD Silero ─▶ ASR clawdin_asr ─▶ intents de Clawdin ─┐       │
                                        │                                      │ (no matchea)    │ match │
                                        │                                      ▼                 ▼       │
                                        │                               LLM clawdin_claude   respuesta   │
                                        │                                      │              fija      │
                                        │                                      ▼                 │       │
                                        │                               TTS clawdin_robot ◀──────┘       │
                                        └───────────────────────────────────────────────────────────────┘
                                           │ audio         │ texto          │ texto         │ lat/lon
                                           ▼               ▼                ▼               ▼
                                    Groq u OpenAI     Anthropic      Microsoft Edge TTS   Open-Meteo
```

Y dos caminos más, que no pasan por la placa de la misma manera:

```
Claude Code (hooks en tu PC) ──TLS──▶ broker MQTT (EMQX / HiveMQ) ◀──MQTT TLS── tarea clawdin_relay (WiFi)
   clawdin/<id>/req, evt (firmados con HMAC) ─────────────────────────────────▶ RelayCore ─▶ director
   ◀── clawdin/<id>/dec, presence (firmados) ◀─────────────────────────────────── decisión de un prompt "r-<id>"
   (ver relay.md)

navegador (Hablar) ──wss /api/voice/ws──▶ Caddy ─▶ studio:8080 ──http://xiaozhi:8003 (token del OTA)──▶ xiaozhi-server
                                                              └──ws://xiaozhi:8000 (red interna)───────▶ (como un aparato virtual)
   (ver hablar.md)
```

| Pieza | Dónde | Qué decide |
|---|---|---|
| `FaceEngine` | `firmware/face` | Cómo se ve cada gesto, cuadro por cuadro (port exacto del mockup). |
| `GestureDirector` | `firmware/clawdin/director` | Qué gesto mostrar según capas y prioridades: sistema > permiso > código > gestos de una vez > voz > ambiente. Modo oficina/drama, noche, niveles, pomodoro, aprobación de permisos. |
| `ClawdinFaceDisplay` | `firmware/clawdin/display` | El `Display` de xiaozhi: tarea de 30 cuadros por segundo, táctil, sensores, brillo, NVS. |
| `clawdin_asr` | `server/clawdin/asr` | Audio → texto (Whisper, `language: es`). |
| intents | `server/clawdin/intents` | Si la frase se contesta sin LLM y qué herramientas del aparato llamar. |
| `clawdin_claude` | `server/clawdin/llm` | Persona, conversión al formato de Anthropic, streaming, herramientas, errores hablados. |
| `clawdin_robot` | `server/clawdin/tts` | Texto → voz de robotito (Edge es-AR + efecto). |
| `deploy` | `server/clawdin/deploy`, `deploy/` | Instala los puentes en el server, arma la config desde el `.env`, TLS, el Studio como otro servicio. |
| Clawdin Studio (página) | `studio/` | La web que usás desde Chrome o Edge: instalar por USB (Web Serial + esptool-js), consola serie (y mandarle a la placa la línea del relay), subir versiones y elegir la del OTA, elegir la voz, charlar (Hablar). Valida los builds antes de subirlos. |
| Clawdin Studio (API) | `server/clawdin/studio_api` | Token, versiones de firmware (validación de las imágenes de ESP-IDF), qué versión se ofrece por OTA (`data/bin`), la voz y la personalidad (`settings.json`), lo pedido para el aparato y las muestras. Sirve también la página. |
| Ajustes del aparato | `server/clawdin/device_sync` | Dentro de xiaozhi-server: cuando Clawdin se conecta, aplica lo pedido en el Studio con sus herramientas MCP y anota cómo quedó (`data/device/status.json`). |
| Hablar (puente de voz) | `server/clawdin/studio_api/voice_bridge.py`, `studio/js/talk.js` | Tickets de un solo uso y el puente entre el WebSocket del navegador y xiaozhi por la red interna; en la página, el audio (Opus por WebCodecs), los estados y la carita. Ver [hablar.md](hablar.md). |
| Capa BLE | `firmware/clawdin/ble`, `tools/ble` | El protocolo Hardware Buddy de Claude Desktop por NimBLE, con Secure Connections y la clave en la pantalla; vuelve a revisar cada decisión antes de mandarla. Ver [ble.md](ble.md). |
| Relay de Claude Code | `tools/relay`, `firmware/clawdin/relay` | Lejos de la compu: los permisos de Claude Code por un broker MQTT con TLS y HMAC, por el mismo camino de permisos del director; los destructivos y lo que no se decide en 30 s vuelven a la compu. Ver [relay.md](relay.md). |
| CI del firmware | `.github/workflows`, `tools/ci` | Arma xiaozhi-esp32 con Clawdin, compila con ESP-IDF 6.1, pone la versión (`PROJECT_VER`) y la URL de OTA, y empaqueta la imagen completa, la app y `version.json`. |

## 1. Arranque y conexión

```
Clawdin                                   Caddy                      xiaozhi-server
   │ POST https://dominio/xiaozhi/ota/      │                              │
   │  Device-Id: aa:bb:..  Client-Id: uuid  │ ¿Device-Id permitido? ─ no ─▶ 404
   │───────────────────────────────────────▶│ sí ─────────────────────────▶│ OTAHandler
   │ ◀──────────────────────────────────────┼──────────────────────────────│ server_time (offset −180 min),
   │                                        │                              │ websocket.url = wss://dominio/xiaozhi/v1/,
   │                                        │                              │ websocket.token (JWT con CLAWDIN_AUTH_KEY),
   │                                        │                              │ firmware.url si hay una versión nueva (ver 7)
   │ wss://dominio/xiaozhi/v1/  (Authorization: Bearer token, Device-Id, Protocol-Version)
   │───────────────────────────────────────▶│─────────────────────────────▶│ verifica token
   │ hello {audio 16 kHz Opus 60 ms, features.mcp}                          │
   │──────────────────────────────────────────────────────────────────────▶│ welcome {audio 24 kHz}
   │ ◀── MCP initialize + tools/list ──────────────────────────────────────│
   │ ── herramientas del aparato ─────────────────────────────────────────▶│ (se suman a las de Claude)
```

- El OTA corre en cada encendido y, con la placa en línea, también cuando el Studio elige una versión nueva (el long-poll manda `"update"` y la placa hace el mismo chequeo en ese momento). La URL de OTA se fija al compilar (`CONFIG_OTA_URL`, la variable `CLAWDIN_OTA_URL` del repo en GitHub Actions) y es todo lo que el aparato sabe de su servidor: después de un chequeo exitoso, xiaozhi marca la app como buena (`MarkCurrentVersionValid`) y de ahí en más le hace caso a ese servidor. Por eso la CI no compila sin esa variable y el Studio rechaza un firmware que traiga otra URL (por ejemplo la de fábrica, la nube de xiaozhi).
- `server_time` pone en hora al aparato: sin eso no hay modo noche ni `reloj`. `timezone_offset: -3` en la config del server se manda como −180 minutos.
- El token lo da el OTA a cualquier aparato que lo pida; lo que de verdad cierra el servidor es el filtro de Caddy por `Device-Id` (la MAC). Ver [deploy/README.md](../deploy/README.md).

## 2. Una pregunta de voz

```
 1. wake word (de fábrica) o toque de BOOT      → director: escuchando
 2. Opus 16 kHz, cuadros de 60 ms ──WS──▶ VAD Silero (fin de frase: 200 ms de silencio)
 3. PCM ─▶ clawdin_asr: WAV en memoria ─HTTPS─▶ Groq whisper-large-v3-turbo (language=es, prompt)
          ◀─ "¿qué hora es en Japón?"  (se descartan alucinaciones tipo "Amara.org")
 4. ──WS──▶ {"type":"stt","text":...}           → director: pensando
 5. intentHandler.handle_user_intent
       exit_commands (vacío) → wake words → ★ intents de Clawdin → no matchea ("en Japón")
 6. conn.chat() ─▶ clawdin_claude
       system = plantilla de Clawdin (identidad + cómo hablás + hora/fecha del server)
       historial OpenAI → mensajes de Anthropic; herramientas: handle_exit_intent, get_lunar
       y las MCP del aparato (volumen, brillo, pomodoro, modo drama, WiFi)
       stream ─▶ "🤔 Uy, la hora de Japón no la sé..."
 7. primer emoji ──WS──▶ {"type":"llm","emotion":"thinking"}  → director: pensando/emoción
 8. el server corta el texto en frases (en la primera, también en comas) y saca el emoji
 9. cada frase ─▶ clawdin_robot: Edge TTS es-AR (MP3) → decodifica → efecto → WAV 24 kHz
          ─▶ el server lo pasa a Opus ──WS──▶ {"type":"tts","state":"sentence_start"} + audio
                                              → director: hablando (con la emoción, 2,5 s en modo oficina)
10. {"type":"tts","state":"stop"}             → vuelve a escuchar; 120 s sin voz cierran la sesión
```

Tiempo hasta la primera palabra, estimado: VAD 0,2 s + ASR (sin medir desde el VPS) + primer token de Haiku (sin medir) + Edge TTS 1,1 a 1,7 s por frase medido desde la PC de desarrollo + el efecto (unos 0,2 s para 6 a 10 s de audio). Edge es lo más lento; el proveedor recorta el silencio que Edge agrega al principio y al final, y cachea las frases repetidas.

### Lo que el server de fábrica hacía en chino y está apagado

| Comportamiento de fábrica | Qué hacía | En Clawdin |
|---|---|---|
| Saludo al despertar (`enable_greeting`) | Contestaba con audios y frases fijas en chino | Apagado: se despierta y escucha |
| Despedida por silencio (`end_prompt`) | Le pedía al LLM una despedida con un prompt en chino | Apagado: corta sin hablar |
| `{{local_address}}`, `{{weather_info}}` | Geolocalizaba la IP en whois.pconline.com.cn y pedía el clima a QWeather en chino | La plantilla no los usa; el clima lo da Open-Meteo desde los intents |
| Plugins del `function_call` | Clima QWeather, noticias chinas, cambio de rol, búsqueda Metaso, música | `functions: []` |
| `system_error_response` | Frase en chino | "😔 Uy, algo me salió mal. ¿Probamos de nuevo en un ratito?" |

## 3. Una respuesta sin LLM (intents)

```
"poné un pomodoro" ─▶ ASR ─▶ handle_user_intent ─▶ ★ handle_clawdin_intent
   normaliza ("pomo doro" → "pomodoro", números en letras) ─▶ matcher (frase entera) ─▶ pomodoro_start
   engine ─▶ IntentResult(reply "😌 Pomodoro de 25 minutos...", tool self.clawdin.start_pomodoro {minutes: 25})
   hook:  stt al aparato
          ─▶ tools/call self.clawdin.start_pomodoro ──WS (MCP)──▶ firmware ─▶ director: foco
          ─▶ emoción "relaxed" ─▶ TTS de la respuesta ─▶ cierra la sesión al terminar el audio
          ─▶ guarda pregunta y respuesta en el historial (por si después le preguntás a Claude)
```

- Cero tokens. Hora, fecha, volumen, brillo, clima, "chau", "callate", micrófono, pomodoro, timers, alarmas y la viborita.
- Las herramientas del aparato se llaman por MCP: `call_mcp_tool` si el aparato las lista, o un `tools/call` crudo si están ocultas para el LLM.
- Timers, alarmas y micrófono todavía no existen en el firmware: Clawdin dice "Uy, eso todavía no lo sé hacer" (v2) y en esa conexión ya no pregunta "¿De cuánto tiempo?". Un test compara la lista de herramientas de los intents con el código del firmware.
- El clima no frena el turno: el texto reconocido se manda al aparato antes de consultar Open-Meteo, que corre en segundo plano.
- "Callate" corta lo que está diciendo (`handleAbortMessage`) y cierra la sesión.

## 4. Claude Code y los permisos (BLE y relay)

Los permisos le llegan al director por dos caminos, con la misma interfaz (`OnBuddyHeartbeat` con un prompt): la capa BLE (`firmware/clawdin/ble`), que habla el protocolo "Hardware Buddy" de Claude Desktop por el servicio Nordic UART, con LE Secure Connections y bonding (la clave de 6 dígitos sale en la pantalla; ver [ble.md](ble.md)), y el relay por MQTT (`firmware/clawdin/relay`), para cuando no estás en la compu (ver [relay.md](relay.md) y "4b" más abajo).

```
Claude Desktop ──BLE "Claude Clawdin"──▶ capa BLE ─▶ ClawdinFaceDisplay
   foto completa (si cambia y cada 10 s)   OnBuddyHeartbeat(total, running, waiting, prompt{id, tool, hint})
   "completed" en la foto (o evt turn      OnBuddyTurnCompleted()      → tarea_lista
     del asistente sin tool_use)
   tokens de salida acumulados             OnBuddyTokens(total)        → niveles (50.000 × n), festejos
   evt turn con tool_result is_error       OnBuddyCommandFailed()      → fallo
   se cortó, o 30 s sin foto               OnBuddyDisconnected()       (si vuelve el mismo permiso, se reabre)

director, con un permiso pendiente (capa "permiso", cara esperando, ícono según la herramienta):
   giro ≥ 180° horario por el anillo  → "approved"     (salvo destructivo o que no entra → en_la_compu, "needs_pc")
   deslizar hacia abajo o BOOT 1 s    → "denied"
   30 s sin decisión                  → "no_decision"  (cartel "Te esperan en la compu")
   ─▶ callback de la placa:
      prompt "r-<id>" con el relay configurado ─▶ clawdin_relay_on_approval_decision ─▶ MQTT clawdin/<id>/dec (4b)
      el resto ─▶ clawdin_on_approval_decision(prompt_id, outcome) ─▶ capa BLE ─▶ Claude Desktop
         approved → {"cmd":"permission","id":…,"decision":"once"}   denied → "deny"   needs_pc, no_decision → nada
```

- Comandos destructivos (`rm -rf`, `git push --force`/`-f`, `git reset --hard`, `Remove-Item -Recurse`, `rd /s`, `del /f`, `format`, `mkfs`, `dd if=`, `:(){`, `> /dev/sd` y variantes cercanas, incluidos los alias de PowerShell y las líneas cortadas): el giro no aprueba, rechazar sí funciona. Un comando que no llega entero al aparato (más de 511 caracteres, caracteres de control), o que la PC marca como destructivo, también va a la compu.
- **Lo que no entra entero en el cartel se decide en la compu, por los dos caminos.** El cartel es una sola línea ("Bash: npm test", hasta 35 caracteres, con herramienta y texto, sin caracteres de control y sólo con lo que la fuente dibuja tal cual, `director/banner_fold.h`): `PromptFitsBanner` (`director/prompt_banner.h`), adentro de `PromptNeedsPc`, lo trata como un destructivo. Por el relay la PC ni lo manda; por BLE el giro contesta `needs_pc`. Ver [aviso-y-cortados.md](aviso-y-cortados.md#2-comandos-cortados-la-misma-regla-por-ble-y-por-el-relay).
- Se ignoran toques y BOOT que empezaron antes de que el permiso estuviera 600 ms en pantalla de verdad (sin otro gesto encima, pantalla prendida, el cartel sin tapar por el texto de xiaozhi activándose ni por la clave de emparejamiento).
- Con un permiso pendiente no hay festejos; se postergan. De noche tampoco.
- El modo bolsillo apaga la pantalla pero sigue procesando permisos y eventos. Un permiso del relay con la pantalla apagada (bolsillo o brillo 0) la prende mientras dura y pide un pip (`BoardAction::PromptChime` → `PlaySound(OGG_POPUP)` en la tarea principal de xiaozhi, sólo en reposo y con volumen); de noche, en una charla o sin hora, sólo la pantalla. Boca abajo el giro no aprueba (rechazar sí); para aprobar, sacarlo. Los de BLE y los avisos de una sola vía no la prenden. Ver [aviso-y-cortados.md](aviso-y-cortados.md#1-aviso-en-el-bolsillo).
- La capa BLE vuelve a revisar antes de mandar `once`: nada destructivo, sólo el permiso pendiente, una vez, con el enlace cifrado.
- Los ids `r-...` son del relay. Si Claude Desktop mandara uno así, la capa BLE lo pasa al director con un alias (`~...`) para que su decisión no se la quede el relay.

### 4b. El relay por MQTT

```
PermissionRequest ─▶ clawdin_relay.py (tu PC): destructivo, largo, pregunta, estás en la compu ─▶ no decide
   ─TLS─▶ presence (retenida) de Clawdin: offline o ble:true ─▶ no decide
   ─TLS─▶ clawdin/<id>/req {tool, hint} firmado ─▶ broker ─▶ tarea clawdin_relay: firma, hora (NTP), nonce
          ─▶ RelayBuddyAdapter ─▶ OnBuddyHeartbeat(prompt "r-<id>") ─▶ director (igual que arriba)
          ◀─ clawdin/<id>/dec {ref, outcome} firmado ◀─ clawdin_relay_on_approval_decision
   approved ─▶ allow   denied ─▶ deny   needs_pc / no_decision / 33 s ─▶ el cuadro de siempre en la compu
```

- Con Claude Desktop conectado por BLE manda Claude Desktop: el relay publica `presence {ble: true}`, la PC no le manda pedidos y, en el aparato, nada del relay llega al director (el adaptador mira `clawdin_buddy_ble_connected()` antes de cada heartbeat).
- La configuración (broker, usuario, clave HMAC, id) entra una vez por la consola del USB-C (Studio → Consola → Mandar a la placa) y queda en NVS (`clawdin_relay`).
## 5. La cara, cuadro por cuadro

```
cada 33 ms (tarea clawdin_face, núcleo 1):
  leer táctil, IMU, VBUS ─▶ GestureDirector.Tick ─▶ órdenes (base, gesto de una vez, brillo)
  ─▶ FaceBridge (alternativas para gestos que el motor no tiene, cortes, 'after')
  ─▶ FaceEngine.render ─▶ lista de rectángulos ─▶ FrameCompositor
  ─▶ hash por franja de 16 filas ─▶ sólo las franjas que cambiaron, recortadas a columnas pares
  ─▶ 2 buffers DMA de 14,9 KB en RAM interna ─▶ esp_lcd_panel_draw_bitmap ─▶ CO5300 (QSPI 40 MHz)
```

Estimado en la PC (píxeles cambiados a 10 Mpx/s, sin CASET/RASET ni cuadros completos): entre 0,1 y 2,2 ms de bus por cuadro en promedio (peor caso 9,95 ms) contra 21,7 ms de un cuadro completo. El tiempo de CPU en el ESP32-S3 está sin medir.

## 6. Clawdin Studio

```
navegador ──HTTPS──▶ Caddy ──▶ studio:8080 (python -m clawdin.studio_api)
                               ├─ /          la página (studio/: HTML, CSS y módulos de JS)
                               ├─ /api/...   JSON, con Authorization: Bearer <STUDIO_TOKEN>
                               ├─ /files/... firmware y muestras de voz (sin token, sólo lectura)
                               └─ /api/voice/ws  Hablar (con ticket) ──red interna──▶ xiaozhi:8003 (token), xiaozhi:8000 (ws)
              │ escribe                                           │ escribe (al elegir el OTA)
              ▼                                                   ▼
    studio-data: settings.json, firmware/<versión>/       ota-bin: <placa>_<versión>.bin
              │ lee (montado de sólo lectura)                     │ lee (montado de sólo lectura)
              ▼                                                   ▼
    TTS clawdin_robot, en cada frase                      OTAHandler de xiaozhi, cuando Clawdin pregunta
```

- Todo va por el mismo dominio que la voz: Caddy manda `/xiaozhi/` al server de voz (con el filtro de `Device-Id`) y todo lo demás al Studio.
- El token del Studio (`STUDIO_TOKEN`) se pega una vez en la página, queda en `sessionStorage` de esa pestaña y viaja sólo a `/api` como `Authorization: Bearer`. La API lo compara en tiempo constante y bloquea a quien se equivoca 10 veces en 10 minutos.
- `/files` va sin token porque `<audio>` y ESP Web Tools no mandan encabezados; sólo sirve `firmware/<versión>/<clave>/{merged.bin, app.bin, manifest.json}` y `voices/<voz>.mp3`. La clave son 32 caracteres del sha256 de la app y sólo sale de `/api/firmware/versions`: los binarios no se pueden adivinar recorriendo versiones. `version.json` (changelog y commits del repo privado) no se sirve.
- La página lleva una `Content-Security-Policy` estricta: scripts propios (esptool-js va copiado en `studio/vendor`, con el SHA-256 fijado en un test) y, de afuera, sólo la carpeta de ESP Web Tools 10.4.0 en unpkg (el plan B, que se carga sólo si alguien lo pide). La página tiene el token: un script de un CDN podría leerlo y publicar firmware. La carita (`/face/`) es lo único que se puede mostrar en un iframe, y sólo dentro del Studio.
- **La voz:** `PUT /api/settings {"voice_preset": "chiquitin_tomas"}` escribe `settings.json` de forma atómica. El TTS (`clawdin_robot`) lo lee antes de cada frase: el cambio vale desde la frase siguiente, también en una charla abierta. Le gana a `CLAWDIN_TTS_PRESET`; si el archivo está roto, sigue con la voz de la config.
- **La personalidad:** `PUT /api/settings {"personality": {"tone": "tierno", "talk": "poco"}}`. El LLM la lee de `settings.json` en cada respuesta y agrega un bloque cortito antes de `<contexto>` (en la parte que se cachea); con "habla mucho" sube `max_tokens` a 320. "Como siempre" no agrega nada.
- **El aparato (Personalidad y horarios, Dispositivo, Redes WiFi):** el Studio no le habla al aparato directamente. Guarda lo pedido en `settings.json` (`device` y `wifi_ops`, cada cambio con una revisión). **Si Clawdin está en línea y libre**, su firmware (`firmware/clawdin/sync`) le está preguntando al server `GET /xiaozhi/clawdin/sync` (el long-poll de `clawdin.device_sync.http_sync`, en el HTTP de xiaozhi, con el mismo token que el websocket de voz): el server ve el cambio en menos de un segundo y le contesta con el plan; la placa lo aplica en su task principal con las mismas funciones que sus herramientas MCP y manda el informe por POST, que queda en `status.json`. El Studio lo muestra en línea (preguntó hace menos de 40 s) y ve el resultado en unos segundos. Mientras habla no pregunta: si se despierta en medio de una espera, el hello del websocket la suelta. **Si no está en línea**, cuando Clawdin se conecta el gancho de `helloHandle.py` (`clawdin.device_sync`, lo instala `install_into_server`) espera su MCP, aplica lo pendiente (volumen, brillo, modo, horario de noche, redes y, al final, el reinicio), lee cómo quedó y escribe `data/device/status.json` (volumen `device-state`). El Studio lo lee para mostrar el estado y lo pendiente, y borra de `settings.json` las redes ya aplicadas, con su contraseña. Las herramientas nuevas del firmware (`self.clawdin.get_settings`, `set_night_hours`, `wifi_add`, `wifi_remove`) son "sólo del usuario": el LLM no las ve.

```
Studio ──PUT /api/device──▶ settings.json ──┬─(en línea: GET /xiaozhi/clawdin/sync lo espera)──▶ 200 plan ──▶ Clawdin
                                  ▲         │                                     POST informe ◀───────────────┘
                                  │         └─(al conectarse: hello + MCP listo)──▶ tools/call por el websocket
                                  │ borra las redes aplicadas                                  │
                             status.json ◀────────────── xiaozhi escribe lo aplicado y el estado ┘
```

- **Hablar:** la página charla con Clawdin sin la placa: pide un ticket de un solo uso (`POST /api/voice/ticket`), abre `wss://<dominio>/api/voice/ws?ticket=…` y el Studio lo puentea a `ws://xiaozhi:8000/xiaozhi/v1/` por la red interna, como un aparato virtual con su token del OTA (Opus 16 kHz de ida, 24 kHz de vuelta, una charla a la vez, 10 minutos). Ver [hablar.md](hablar.md).

## 7. Firmware: de GitHub Actions al aparato

```
GitHub Actions (firmware.yml, contenedor espressif/idf:v6.1)
   overlay.sh       xiaozhi-esp32 (0d576d3) + firmware/clawdin; PROJECT_VER = versión; CONFIG_OTA_URL
                    (https, obligatoria); app firmada con el secret CLAWDIN_SIGNING_KEY (RSA-3072)
   build_in_idf.sh  scripts/build.py <variante> --name <variante> --language es-ES
   release_meta.py  chip ESP32-S3, versión y URL de OTA adentro de la app, bloque de firma,
                    la app de la imagen completa = la del OTA
   ─▶ artefacto (y release con un tag v*): <variante>-merged-<v>.bin, <variante>_<v>.bin,
      manifest.json, version.json, CHANGELOG.md, SHA256SUMS
        │ lo bajás y lo soltás en el Studio (Actualizaciones)
        ▼
página   lee las cabeceras: ESP32-S3, versión de version.json = la de la app = la de la imagen completa,
         la app de la imagen completa = la del OTA, ota_url = la de este servidor y está adentro de la app
   ─▶ POST /api/firmware/upload (merged, app, version_json)
API      valida lo mismo, arma manifest.json (ESP Web Tools) y guarda firmware/<v>/ (nunca pisa una versión)
        │
        ├─ USB, la primera vez (sección Firmware)
        │     manifest.json ─▶ baja merged.bin ─▶ esptool-js por Web Serial: modo descarga, graba en 0x0,
        │     verifica con MD5, reinicia ─▶ muestra la MAC (para CLAWDIN_DEVICE_ID)
        │
        └─ OTA (Usar para el OTA)
              POST /api/firmware/ota-target ─▶ copia app.bin a data/bin/<placa>_<v>.bin
              (verifica el sha256) y saca las otras de los modelos de Clawdin
                    │ la próxima vez que Clawdin se prende
                    ▼
Clawdin  POST /xiaozhi/ota/ {board.type: clawdin-amoled-1.75 (o -1.75c), application.version}
OTAHandler de xiaozhi: la versión más alta de data/bin de ese modelo, si es más nueva que la del aparato
   ◀─ firmware.url = https://dominio/xiaozhi/ota/download/<placa>_<v>.bin
Clawdin  GET de esa URL (sin Device-Id: Caddy la deja pasar) ─▶ la otra partición OTA
         ─▶ esp_ota_end verifica la firma (la misma clave que la app que corre) ─▶ reinicia
```

- La versión es de 2 a 4 números (`0.2.0`, `0.2.0.5`): el tag `vX.Y.Z` (siempre tres números, así `X.Y.Z.N` de `main` queda entre dos versiones) o, en `main`, `<tag>.<commits desde el tag>`. Es lo único que el aparato sabe comparar (`Ota::ParseVersion`), y se valida en la CI, en la página y en la API.
- Cada placa reporta su modelo (`BOARD_TYPE`, el `"type"` del `config.json` de su carpeta): `clawdin-amoled-1.75` o `clawdin-amoled-1.75c`. El OTA de xiaozhi busca por ese modelo, así que una placa nunca recibe el firmware de la otra (tienen pines distintos).
- La app va firmada (RSA-3072, el esquema de secure boot v2, pero sin secure boot por hardware: no se queman eFuses). Al actualizar por OTA, el aparato sólo acepta apps firmadas con una clave del bloque de firma de la app que está corriendo. Alguien con el token del Studio o con acceso a `data/bin` ya no puede mandarle cualquier firmware: necesita la clave, que vive en un secret de GitHub. Si la clave se pierde, hay que grabar por USB un build firmado con una nueva.
- La versión de `version.json` tiene que ser la que lleva la app adentro (`esp_app_desc_t`): si no, el aparato vería siempre "una versión nueva" y se actualizaría en cada encendido.
- Nunca baja de versión, el server cachea `data/bin` 30 segundos y el aparato pregunta sólo al encenderse.
- Por USB se graba la imagen completa desde 0x0: se borra lo que el aparato guarda en NVS (WiFi, tokens, modo, emparejamientos BLE y configuración del relay; hay que volver a emparejar y a mandar la línea del relay). Por OTA sólo cambia la partición de la app.
- El detalle de la compilación, las versiones y los archivos de cada build está en [tools/ci/README.md](../tools/ci/README.md).

## 8. Configuración y secretos

```
deploy/.env  (claves, dominio, MAC; chmod 600, fuera de git)
   │ docker compose: env_file
   ▼
entrypoint.sh ─▶ clawdin.deploy.render_config
                   plantilla server/config.example.yaml (${VAR}, ${VAR:-default}, ${VAR:?mensaje})
                   + validación (claves de los proveedores elegidos, websocket, auth, preset, coordenadas)
                 ─▶ data/.config.yaml (600; las claves de las APIs quedan como ${VAR})
                 ─▶ clawdin.deploy.install_into_server --check
   ▼
python app.py ─▶ load_config: config.yaml de fábrica + data/.config.yaml (merge recursivo; las listas se reemplazan)
```

- Ninguna clave está en el repo ni en la imagen. El server no expande variables de entorno; por eso se renderiza en cada arranque.
- Las claves de Anthropic, Groq y OpenAI tampoco quedan en `data/.config.yaml` (que vive en un volumen persistente): la plantilla las pone como `$${VAR}`, el archivo queda con `${VAR}` y los proveedores de Clawdin las leen del entorno del contenedor. La única que queda escrita es `CLAWDIN_AUTH_KEY`, porque el server la lee sólo de `server.auth_key`.
- Si falta una clave, el contenedor no arranca y el log dice cuál.
- Caddy sólo recibe `CLAWDIN_DOMAIN` y `CLAWDIN_DEVICE_ID`.
- El Studio no lee el `.env` entero: `docker-compose.yml` le pasa sólo `STUDIO_TOKEN`, `STUDIO_ORIGIN`, `CLAWDIN_DOMAIN`, `CLAWDIN_VISION_URL`, `STUDIO_EXPECTED_OTA_URL`, `STUDIO_TRUSTED_PROXIES` y `CLAWDIN_TTS_PRESET`, y las de Hablar (`STUDIO_VOICE_WS_URL`, `STUDIO_VOICE_OTA_URL`, `STUDIO_VOICE_DEVICE_ID`, `STUDIO_VOICE_MAX_SECONDS` y `STUDIO_VOICE_IDLE_SECONDS`); ninguna clave de las APIs. Tampoco monta `data/` (donde está `data/.config.yaml`): sólo `data/studio`, `data/bin` y `data/device` (éste de sólo lectura), los tres volúmenes que comparte con xiaozhi. Corre con el disco de la imagen de sólo lectura y sin capacidades de Linux.
- En GitHub, `CLAWDIN_OTA_URL` es una variable del repo (no un secreto: queda adentro del firmware). El único secret es `CLAWDIN_SIGNING_KEY`, la clave con la que se firma la app: entra al paso que la escribe en un archivo del runner (nunca a un script con `${{ }}` ni a un artefacto) y se borra al terminar, falle lo que falle.

## 9. Qué sale a Internet y qué se guarda

| Destino | Qué recibe | Cuándo |
|---|---|---|
| Groq u OpenAI | El audio de cada frase (WAV 16 kHz) | Cada vez que hablás |
| Anthropic | El texto de la charla de la sesión y el system prompt | Cuando la frase no la contestan los intents |
| Microsoft (Edge TTS) | El texto de cada respuesta | Cada respuesta hablada |
| Open-Meteo | Coordenadas de la ciudad configurada (o el nombre de la que preguntes) | Al preguntar el clima (cache de 10 min) |
| Let's Encrypt | El dominio | Al sacar o renovar el certificado |
| unpkg (desde tu navegador) | El pedido de ESP Web Tools 10.4.0 | Sólo si usás el plan B del instalador (esptool-js sale del propio Studio) |
| GitHub | El código del repo (privado) | En cada build de la CI; los artefactos y releases quedan ahí |
| Broker MQTT (EMQX o HiveMQ, si usás el relay) | La herramienta y el texto de cada permiso que se manda (TLS los cifra en el camino, no al broker), los avisos ("te necesita", "terminó") y la presencia de Clawdin. No puede aprobar nada: todo va firmado con HMAC | Cuando Claude Code pide un permiso y no estás en la compu, en cada aviso, y la presencia cada 5 minutos |
| Servidores NTP (`pool.ntp.org`, `time.google.com`, `time.cloudflare.com`) | Un pedido UDP desde el aparato | Con el relay configurado: al arrancar y cada 6 horas |

Con esta config no se usan los servicios en China que trae xiaozhi-server de fábrica: la geolocalización por IP (whois.pconline.com.cn), el clima de QWeather y el panel de administración.

Qué se guarda:

- **Aparato (NVS):** tokens acumulados y de hoy, festejos de hoy, si ya "nació", modo oficina/drama, brillo y volumen. De Claude Desktop (espacio `clawdin_ble`): el nombre y el dueño que manda, los aprobados y rechazados, y las claves de los emparejamientos BLE. Del relay (espacio `clawdin_relay`): broker, usuario y clave del aparato en el broker, clave HMAC e id. Nada de esto va cifrado (no hay cifrado de flash ni de NVS).
- **Servidor:** nada de la charla entre sesiones (`Memory: nomem`); los WAV temporales se borran (`delete_audio: true`). Los logs (`tmp/server.log`) tienen los textos reconocidos. El Studio guarda la voz elegida, el firmware subido y la versión ofrecida por OTA.
- **Navegador:** el token del Studio, sólo mientras está abierta la pestaña (`sessionStorage`), y el tema claro u oscuro. Lo que se manda a la placa por la consola se recuerda sólo en memoria, para tapar su eco.
- **PC (si usás el relay):** `~/.clawdin/relay.json` (broker, usuario y clave de la PC, clave HMAC; legible sólo por tu usuario) y `~/.clawdin/relay.log` (qué pasó con cada permiso, sin comandos ni claves).

## 10. Tests que cubren las uniones

| Unión | Test |
|---|---|
| Mockup ↔ motor C++ | `firmware/face/test/run_tests.js` (paridad cuadro por cuadro) |
| Motor ↔ director ↔ compositor | `firmware/clawdin/tests/test_face_integration.cc` |
| Firmware ↔ headers de xiaozhi | `firmware/clawdin/tests/check_esp_sources.py` |
| Protocolo BLE ↔ director (un permiso de punta a punta, destructivos) | `firmware/clawdin/tests/test_buddy_protocol.cc` |
| Simulador de Claude Desktop ↔ núcleo BLE del firmware, UUIDs, config de las placas | `tools/ble/tests` |
| Placa ↔ `scripts/build.py` de xiaozhi | `firmware/clawdin/tests/check_install.py` |
| Intents ↔ herramientas MCP del firmware | `server/tests/test_integration_wiring.py` |
| Emojis de Claude y de los intents ↔ emociones del director | `server/tests/test_integration_wiring.py` |
| Plantilla ↔ `load_config`, `initialize_modules` y `PromptManager` reales | `server/tests/test_integration_wiring.py` |
| Puentes y parche ↔ árbol de xiaozhi-server 0.9.7 | `server/tests/test_deploy_install.py`, `test_intents_hook.py` |
| ASR ↔ clase base y cargador reales | `server/tests/test_asr_provider.py` |
| TTS ↔ clase base y cargador reales | `server/tests/test_tts_provider.py` |
| LLM ↔ `Dialogue` y `textUtils` reales | `server/tests/test_llm_provider.py`, `test_llm_persona.py` |
| `deploy/` ↔ repo (rutas, variables, versión fijada) | `server/tests/test_integration_wiring.py` |
| `deploy/` ↔ Studio (servicio, volúmenes que leen el TTS y el OTA, rutas de Caddy, imagen, `.dockerignore`) | `server/tests/test_deploy_studio.py`; sintaxis con `docker compose config` y `caddy validate` en `tests.yml` |
| Página del Studio ↔ API del Studio (el código de `studio/js` en Node contra la API de verdad, la página servida, la CSP) | `server/tests/test_studio_contract.py` |
| Studio ↔ OTA real de xiaozhi-server | `server/tests/test_studio_ota.py` |
| Studio ↔ TTS (cambio de voz en una charla abierta) | `server/tests/test_studio_tts.py` |
| Studio ↔ aparato: lo pendiente, los ganchos de `helloHandle.py` y `http_server.py` reales, las herramientas y argumentos del firmware, contraseñas fuera de la API y del log | `server/tests/test_device_sync.py`, `test_studio_device.py`, `test_integration_wiring.py`, `test_deploy_install.py` |
| Long-poll: token como el websocket (`AuthManager` real), despertar al guardar, soltar con el hello, informe; el plan y el informe del lado del firmware | `server/tests/test_device_sync_http.py`; `firmware/clawdin/tests/test_studio_sync.cc` |
| CI ↔ Studio (`version.json`, nombres de los archivos, de `release_meta.py package` hasta `data/bin`) | `tools/ci/tests/test_release_meta.py`, `test_studio_pipeline.py` |
| CI ↔ xiaozhi-esp32 (`overlay.sh`, `scripts/build.py`) | `tools/ci/tests/test_overlay.py`, `test_build_in_idf.py` |
| Lo que se sube a git (tamaño, secretos, binarios) | `tools/ci/tests/test_repo.py` |
| Relay: protocolo firmado C++ ↔ Python (los mismos vectores) | `firmware/clawdin/tests/relay_vectors.json` en `test_relay.cc` (fw-host) y `tools/relay/tests/test_vectors.py` (relay) |
| Relay: hook de Claude Code ↔ broker MQTT falso ↔ Clawdin de mentira | `tools/relay/tests/test_hook.py` |
| Relay: adaptador ↔ director real; traspaso a BLE sin cerrar el prompt de Claude Desktop; consola del USB-C | `firmware/clawdin/tests/test_relay.cc` |
| La regla del cartel, igual por BLE (`BuddyLink`) y por el relay (adaptador), con el director real; el aviso en el bolsillo | `firmware/clawdin/tests/test_prompt_rules.cc`, `test_pocket_alert.cc`, `tools/ble/tests` |
| Hablar: puente ↔ `AuthManager` y `_handle_auth` reales de xiaozhi-server; `talk.js` ↔ Studio | `server/tests/test_studio_voice.py`, `server/tests/studio_voice_client.mjs` |
| Hablar: el nginx de la guía pasa el WebSocket | `server/tests/test_deploy_studio.py` |
| Piezas impresas ↔ medidas de la placa (holguras, paredes, estabilidad) | `design/3d/tests` |
