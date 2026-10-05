# Arquitectura de Clawdin

Cómo se mueven los datos entre el aparato, el servidor de voz, los servicios en la nube y Claude Code. Para instalar y desplegar, ver el [README](../README.md) y [deploy/README.md](../deploy/README.md).

## Las piezas

```
┌──────────────────────────── Clawdin (ESP32-S3, firmware xiaozhi + Clawdin) ───────────────────────────┐
│                                                                                                       │
│  micrófono ─▶ AFE (AEC, wake word de fábrica) ─▶ Opus 16 kHz ──────────────┐                           │
│  parlante  ◀─ Opus 24 kHz ◀────────────────────────────────────────────┐   │                           │
│                                                                        │   │   WebSocket (wss)         │
│  xiaozhi Application ─ estado, emociones, textos ─┐                    │   │                           │
│  táctil CST9217 ─────────────────────────────────┤                    │   │                           │
│  BOOT, VBUS/batería (AXP2101), IMU (QMI8658) ─────┼─▶ GestureDirector ─┼───┼─▶ FaceBridge ─▶ FaceEngine│
│  hora local (del OTA) ───────────────────────────┤      │             │   │                   │       │
│  capa BLE (pendiente) ◀──────────────────────────┘      │             │   │      FrameCompositor     │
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

| Pieza | Dónde | Qué decide |
|---|---|---|
| `FaceEngine` | `firmware/face` | Cómo se ve cada gesto, cuadro por cuadro (port exacto del mockup). |
| `GestureDirector` | `firmware/clawdin/director` | Qué gesto mostrar según capas y prioridades: sistema > permiso > código > gestos de una vez > voz > ambiente. Modo oficina/drama, noche, niveles, pomodoro, aprobación de permisos. |
| `ClawdinFaceDisplay` | `firmware/clawdin/display` | El `Display` de xiaozhi: tarea de 30 cuadros por segundo, táctil, sensores, brillo, NVS. |
| `clawdin_asr` | `server/clawdin/asr` | Audio → texto (Whisper, `language: es`). |
| intents | `server/clawdin/intents` | Si la frase se contesta sin LLM y qué herramientas del aparato llamar. |
| `clawdin_claude` | `server/clawdin/llm` | Persona, conversión al formato de Anthropic, streaming, herramientas, errores hablados. |
| `clawdin_robot` | `server/clawdin/tts` | Texto → voz de robotito (Edge es-AR + efecto). |
| `deploy` | `server/clawdin/deploy`, `deploy/` | Instala los puentes en el server, arma la config desde el `.env`, TLS. |

## 1. Arranque y conexión

```
Clawdin                                   Caddy                      xiaozhi-server
   │ POST https://dominio/xiaozhi/ota/      │                              │
   │  Device-Id: aa:bb:..  Client-Id: uuid  │ ¿Device-Id permitido? ─ no ─▶ 404
   │───────────────────────────────────────▶│ sí ─────────────────────────▶│ OTAHandler
   │ ◀──────────────────────────────────────┼──────────────────────────────│ server_time (offset −180 min),
   │                                        │                              │ websocket.url = wss://dominio/xiaozhi/v1/,
   │                                        │                              │ websocket.token (JWT con CLAWDIN_AUTH_KEY)
   │ wss://dominio/xiaozhi/v1/  (Authorization: Bearer token, Device-Id, Protocol-Version)
   │───────────────────────────────────────▶│─────────────────────────────▶│ verifica token
   │ hello {audio 16 kHz Opus 60 ms, features.mcp}                          │
   │──────────────────────────────────────────────────────────────────────▶│ welcome {audio 24 kHz}
   │ ◀── MCP initialize + tools/list ──────────────────────────────────────│
   │ ── herramientas del aparato ─────────────────────────────────────────▶│ (se suman a las de Claude)
```

- El OTA corre en cada encendido. La URL de OTA se fija al compilar (`CONFIG_OTA_URL`).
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
- Timers, alarmas, micrófono y viborita todavía no existen en el firmware: Clawdin dice "Uy, eso todavía no lo sé hacer" (v2) y en esa conexión ya no pregunta "¿De cuánto tiempo?". Un test compara la lista de herramientas de los intents con el código del firmware.
- El clima no frena el turno: el texto reconocido se manda al aparato antes de consultar Open-Meteo, que corre en segundo plano.
- "Callate" corta lo que está diciendo (`handleAbortMessage`) y cierra la sesión.

## 4. Claude Code y los permisos (BLE, pendiente)

La capa BLE no existe todavía. El firmware ya tiene el contrato del lado del aparato:

```
Claude Desktop ──BLE "Claude Clawdin"──▶ capa BLE ─▶ ClawdinFaceDisplay
   foto completa, al menos cada 45 s       OnBuddyHeartbeat(total, running, waiting, prompt{id, tool, command})
   un turno terminó                        OnBuddyTurnCompleted()      → tarea_lista
   tokens de salida acumulados             OnBuddyTokens(total)        → niveles (50.000 × n), festejos
   falló un comando                        OnBuddyCommandFailed()      → fallo
   se cortó                                OnBuddyDisconnected()

director, con un permiso pendiente (capa "permiso", cara esperando, ícono según la herramienta):
   giro ≥ 180° horario por el anillo  → "approved"     (salvo comando destructivo → en_la_compu, "needs_pc")
   deslizar hacia abajo o BOOT 1 s    → "denied"
   30 s sin decisión                  → "no_decision"  (cartel "Te esperan en la compu")
   ─▶ clawdin_on_approval_decision(prompt_id, outcome) ─▶ capa BLE ─▶ Claude Desktop
```

- Comandos destructivos (`rm -rf`, `git push --force`/`-f`, `git reset --hard`, `Remove-Item -Recurse`, `rd /s`, `del /f`, `format`, `mkfs`, `dd if=`, `:(){`, `> /dev/sd` y variantes cercanas, incluidos los alias de PowerShell y las líneas cortadas): el giro no aprueba, rechazar sí funciona. Un comando que no entra entero en el aparato, o que la PC marca como destructivo, también va a la compu.
- Se ignoran toques y BOOT que empezaron antes de que el permiso estuviera 600 ms en pantalla de verdad (sin otro gesto encima, pantalla prendida).
- Con un permiso pendiente no hay festejos; se postergan. De noche tampoco.
- El modo bolsillo apaga la pantalla pero sigue procesando permisos y eventos.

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

## 6. Configuración y secretos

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

## 7. Qué sale a Internet y qué se guarda

| Destino | Qué recibe | Cuándo |
|---|---|---|
| Groq u OpenAI | El audio de cada frase (WAV 16 kHz) | Cada vez que hablás |
| Anthropic | El texto de la charla de la sesión y el system prompt | Cuando la frase no la contestan los intents |
| Microsoft (Edge TTS) | El texto de cada respuesta | Cada respuesta hablada |
| Open-Meteo | Coordenadas de la ciudad configurada (o el nombre de la que preguntes) | Al preguntar el clima (cache de 10 min) |
| Let's Encrypt | El dominio | Al sacar o renovar el certificado |

Con esta config no se usan los servicios en China que trae xiaozhi-server de fábrica: la geolocalización por IP (whois.pconline.com.cn), el clima de QWeather y el panel de administración.

Qué se guarda:

- **Aparato (NVS):** tokens acumulados y de hoy, festejos de hoy, si ya "nació", modo oficina/drama, brillo y volumen.
- **Servidor:** nada de la charla entre sesiones (`Memory: nomem`); los WAV temporales se borran (`delete_audio: true`). Los logs (`tmp/server.log`) tienen los textos reconocidos.
- **Navegador:** nada.

## 8. Tests que cubren las uniones

| Unión | Test |
|---|---|
| Mockup ↔ motor C++ | `firmware/face/test/run_tests.js` (paridad cuadro por cuadro) |
| Motor ↔ director ↔ compositor | `firmware/clawdin/tests/test_face_integration.cc` |
| Firmware ↔ headers de xiaozhi | `firmware/clawdin/tests/check_esp_sources.py` |
| Placa ↔ `scripts/build.py` de xiaozhi | `firmware/clawdin/tests/check_install.py` |
| Intents ↔ herramientas MCP del firmware | `server/tests/test_integration_wiring.py` |
| Emojis de Claude y de los intents ↔ emociones del director | `server/tests/test_integration_wiring.py` |
| Plantilla ↔ `load_config`, `initialize_modules` y `PromptManager` reales | `server/tests/test_integration_wiring.py` |
| Puentes y parche ↔ árbol de xiaozhi-server 0.9.7 | `server/tests/test_deploy_install.py`, `test_intents_hook.py` |
| ASR ↔ clase base y cargador reales | `server/tests/test_asr_provider.py` |
| TTS ↔ clase base y cargador reales | `server/tests/test_tts_provider.py` |
| LLM ↔ `Dialogue` y `textUtils` reales | `server/tests/test_llm_provider.py`, `test_llm_persona.py` |
| `deploy/` ↔ repo (rutas, variables, versión fijada) | `server/tests/test_integration_wiring.py` |
