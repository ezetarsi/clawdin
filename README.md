# Clawdin

Clawdin es Clawd, el cangrejito naranja pixelado de Claude Code, hecho mascota de escritorio. Vive en una pantallita redonda de 1,75" (Waveshare ESP32-S3-Touch-AMOLED-1.75): dos ojos naranjas flotando sobre fondo negro que te miran, parpadean, se ríen de tus chistes y se duermen de noche. Le hablás y te contesta con una vocecita de robot en castellano rioplatense, con Claude como cerebro. Y cuando Claude Code te pide permiso para algo, lo aprobás girando el dedo por el borde de la pantalla (salvo que sea algo peligroso: eso, en la compu).

```
   ┌───────────┐  voz (WebSocket, TLS)  ┌──────────────────────────┐
   │  Clawdin  │ ─────────────────────▶ │ servidor de voz (VPS)     │──▶ Whisper (Groq u OpenAI)
   │  ESP32-S3 │ ◀───────────────────── │ xiaozhi-server + Clawdin  │──▶ Claude Haiku 4.5
   │  466×466  │   audio + emociones    │                           │──▶ Edge TTS + efecto robot
   └───────────┘                        └──────────────────────────┘──▶ Open-Meteo (clima)
         ▲ BLE "Claude Clawdin" (pendiente)
         │
   Claude Desktop (Claude Code): estado, permisos, tokens
```

El detalle de cada flujo está en [docs/arquitectura.md](docs/arquitectura.md).

## Estado

**Todo lo de este repo pasa sus tests en la PC; nada corrió todavía en la placa ni en un VPS.** No hay ESP-IDF instalado en esta máquina, ni Docker, ni claves de API. La capa BLE que conecta Clawdin con Claude Desktop todavía no existe: el firmware tiene los ganchos listos para cuando esté.

| Pieza | Estado |
|---|---|
| Cara (40 gestos, ojos flotantes) | Motor C++ idéntico al mockup cuadro por cuadro (51.402 cuadros comparados). |
| Firmware (director de gestos, dibujo por franjas, táctil, IMU, dock, noche, pomodoro, permisos) | Probado en la PC con stubs de ESP-IDF; falta compilar con ESP-IDF y probar en la placa. |
| Voz de robotito (Edge TTS es-AR + efecto) | Probada; 10 presets con muestras para escuchar. |
| Claude (persona, voseo, emojis → cara) | Probado con el SDK real y respuestas simuladas; falta una prueba con clave. |
| Respuestas sin LLM (hora, fecha, volumen, brillo, clima, chau, callate, pomodoro) | Probadas con 145 frases. |
| Reconocimiento de voz (Whisper en Groq u OpenAI) | Probado contra un servidor HTTP local; falta con clave. |
| Deploy (Docker Compose + Caddy) | Validado por tests (config, instalador, archivos); no se ejecutó. |
| BLE con Claude Desktop | No empezado. |

## Mapa de carpetas

| Carpeta | Qué hay |
|---|---|
| `design/mockup/` | El mockup de la cara (`clawd_face_v2.widget.html`, fuente de verdad de los gestos) e `index.html` para abrir en el navegador. |
| `design/voz/` | `generar_muestras.py` (el script con el que se eligió la voz), `muestras/` (las originales) y `muestras_preset/` (los 10 presets del proveedor, incluidos los nuevos más inocentes G, H e I). |
| `firmware/face/` | Motor de caras en C++17 portable, sin memoria dinámica. Ver su [README](firmware/face/README.md). |
| `firmware/clawdin/` | Integración con [xiaozhi-esp32](https://github.com/78/xiaozhi-esp32): director de gestos, dibujo, placa `clawdin-amoled-1.75`, instalador. Ver su [README](firmware/clawdin/README.md). |
| `server/clawdin/llm/` | Proveedor de Claude para xiaozhi-server y la persona de Clawdin. [README](server/clawdin/llm/README.md) |
| `server/clawdin/tts/` | La voz de robotito. [README](server/clawdin/tts/README.md) |
| `server/clawdin/asr/` | Whisper en la nube con idioma y vocabulario de Clawdin. [README](server/clawdin/asr/README.md) |
| `server/clawdin/intents/` | Respuestas deterministas, sin tokens. [README](server/clawdin/intents/README.md) |
| `server/clawdin/deploy/` | `install_into_server` (puentes + parche) y `render_config` (plantilla + `.env` → `data/.config.yaml`). |
| `server/config.example.yaml` | La configuración del servidor de voz (plantilla con `${VARIABLES}`). |
| `server/tests/` | Tests de Python, incluida la integración con el código real de xiaozhi-server. |
| `deploy/` | Docker Compose, Caddy, `.env.example` y la guía del VPS. [README](deploy/README.md) |
| `docs/` | [Arquitectura y flujos de datos](docs/arquitectura.md). |
| `tools/` | `run_tests.ps1`, `run_tests.sh` y `run_tests.py`: todos los tests de una. |
| `third_party/` | Clones de referencia, **sólo lectura**: xiaozhi-esp32 (`0d576d3`) y xiaozhi-esp32-server (`v0.9.7`). No están en git. |
| `build/` | Salidas de compilación y logs de tests. Se puede borrar. |

## Arranque rápido (en la PC, sin placa)

Requisitos: Python 3.12 con el venv del repo en `.venv` (pytest, numpy, pedalboard, edge-tts, anthropic, pyyaml, aiohttp, ziglang) y Node.

```powershell
# Todos los tests (unos 25 segundos)
powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1
# o sólo algunas suites
powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1 -Only server,face
```

En Linux, macOS o Git Bash: `tools/run_tests.sh` (acepta `--only` y `--list`).

Otras cosas para probar sin la placa:

- **Ver la cara:** abrí `design/mockup/index.html` en el navegador (funciona sin internet).
- **Escuchar las voces:** `design/voz/muestras_preset/*.mp3`. Para generar otras frases (necesita internet):
  `.venv\Scripts\python.exe server\clawdin\tts\render_samples.py --presets wall_e_3,G,H,I --texto "¡Hola! ¿Qué hacés?"`
- **Hablar con Claude como Clawdin** (necesita `ANTHROPIC_API_KEY`): `cd server` y `..\.venv\Scripts\python.exe -m clawdin.llm.smoke_live`.
- **Ver la config que usaría el server:** `cd server` y `..\.venv\Scripts\python.exe -m clawdin.deploy.render_config --template config.example.yaml --env-file ..\deploy\.env --output -`.

## Lo que tenés que hacer vos

1. **Clave de Anthropic.** En https://console.anthropic.com: cargá crédito y creá una API key (Settings → API keys). Va en `ANTHROPIC_API_KEY`. El modelo por defecto es `claude-haiku-4-5` (se cambia con `CLAWDIN_LLM_MODEL`).
2. **Clave del reconocimiento de voz.** Recomendado: Groq (https://console.groq.com/keys, tiene capa gratuita) → `GROQ_API_KEY`. Alternativa: OpenAI (https://platform.openai.com/api-keys) → `OPENAI_API_KEY` y `CLAWDIN_ASR=ClawdinASROpenAI`.
3. **Un VPS y un dominio.** Linux con Docker, 2 GB de RAM y 20 GB de disco como punto de partida, y un subdominio apuntando a su IP. Después seguí [deploy/README.md](deploy/README.md): copiar `.env.example`, completar, `docker compose up -d --build`.
4. **ESP-IDF, cuando llegue la placa.** xiaozhi pide ESP-IDF 6.0.1 o posterior (se recomienda 6.1). Instalalo con el instalador oficial de Espressif o la extensión de VS Code, cloná tu propia copia de xiaozhi-esp32 (no uses la de `third_party`), corré `firmware/clawdin/tools/install_into_xiaozhi.py`, poné la URL de OTA de tu servidor y compilá. Todo está en [firmware/clawdin/README.md](firmware/clawdin/README.md) y en el paso 4 de [deploy/README.md](deploy/README.md).
5. **Cerrar el servidor a tu Clawdin.** Al encenderlo la primera vez, copiá su MAC del log del servidor a `CLAWDIN_DEVICE_ID`.
6. **Modo desarrollador de Claude Desktop.** Lo va a necesitar la conexión BLE con Clawdin (nombre "Claude Clawdin"). En las versiones actuales está en el menú Help → Troubleshooting → Enable Developer Mode (a verificar en tu versión).
7. **Elegir la voz.** La elegida es `wall_e_3`. Si querés algo más inocente para un cangrejito, escuchá G (`chiquitin_tomas`), H (`pompita_elena`) e I (`juguete_valentina_uy`) en `design/voz/muestras_preset/` y cambiá `CLAWDIN_TTS_PRESET`. Si ninguna te convence, se pueden armar más: cada preset es un puñado de números en `server/clawdin/tts/robot_voice.py`.

Ninguna clave va en el repo: todas se leen del entorno (`deploy/.env`, que está en `.gitignore`).

## Hoja de ruta

### v1: Clawdin en el escritorio

Lo que está hecho y probado en la PC:

- La cara con sus 40 gestos, ojos flotantes también en el dock, modo oficina (por defecto) y drama, modo noche de 23 a 8 (brillo 10 %, sin festejos), sueño, bolsillo, dock y reloj.
- Voz con Claude Haiku 4.5: respuestas cortas en voseo, un emoji al principio que mueve la cara, risa con 😆 cuando le contás un chiste.
- Respuestas sin LLM: hora, fecha, volumen, brillo, clima, "chau", "callate" y pomodoro de 25 minutos por voz.
- Voz de robotito tipo Wall-E y Whisper en la nube con idioma y vocabulario de Clawdin.
- Permisos de Claude Code en el director: aprobar girando 180° o más en sentido horario por el anillo, rechazar deslizando hacia abajo o con BOOT 1 s, 30 s de espera, comandos destructivos sólo desde la compu. El nivel n se alcanza con 50.000 × n tokens de salida acumulados, como mucho 2 festejos completos por día, gesto cuando falla un comando.
- Servidor listo para desplegar con Docker y TLS.

Para despertarlo, por ahora: un toque corto en BOOT o la palabra de fábrica de xiaozhi, "ni hao Xiaozhi" (你好小智). "Hola Clawdin" necesita un modelo propio (v3).

Lo que falta para cerrar v1:

- Compilar con ESP-IDF y probar en la placa (panel, táctil, IMU, AXP2101, rendimiento con el audio).
- Desplegar el servidor y probarlo con claves reales (latencia de punta a punta, voz real, persona de Claude).
- La capa BLE "Claude Clawdin" con Claude Desktop: estado de las sesiones, permisos, tokens y fallas de comandos. Del lado del firmware los ganchos ya existen (`ClawdinFaceDisplay::OnBuddy*` y `clawdin_on_approval_decision`).
- Elegir la voz definitiva.

### v2: más cosas que hacer con él

- Timers, alarmas, silenciar el micrófono y la viborita en el firmware. Los intents ya los entienden y los piden con nombres acordados; hoy Clawdin contesta "Uy, eso todavía no lo sé hacer".
- Los tres gestos que el director pide y el motor todavía no tiene: `fallo`, `en_la_compu` y `subir_nivel_compacto` (hoy usan `ups`, `no_entendi` y `te_vi`).
- Silenciar los sonidos propios de xiaozhi en modo oficina y de noche.
- Memoria corta de la charla (`mem_local_short` del servidor con Claude).
- Actualizaciones de firmware por OTA desde el propio servidor.
- ASR en streaming para bajar la latencia de la primera respuesta.

### v3: más Clawdin

- Palabra de activación "Hola Clawdin" (entrenar un modelo propio; hoy queda la de fábrica).
- Una figura impresa en 3D que haga de cuerpo y de dock.
- Notificaciones desde el teléfono Android.
- Respuestas sin internet para lo básico cuando el VPS no está.

## Tests

`tools/run_tests.ps1` (o `.sh`) corre seis suites y deja los logs en `build/test-logs/`:

| Suite | Qué prueba |
|---|---|
| `server` | pytest de `server/tests`: LLM, TTS, ASR, intents, deploy y la integración con el código real de xiaozhi-server (cargador de config, `initialize_modules`, `PromptManager`, parche de intents) |
| `mockup` | Los 40 gestos del mockup en los dos estilos; `index.html` en sync |
| `face` | Motor de caras: build estricto, API y paridad con el mockup |
| `fw-host` | Director, comandos destructivos, clasificador de movimiento, compositor e integración con el motor |
| `fw-esp` | Las fuentes para el ESP32 compilan contra los headers reales de xiaozhi (con stubs de ESP-IDF) |
| `fw-install` | El instalador del firmware en una copia de xiaozhi-esp32 y su `scripts/build.py` |

Lo que no cubren: nada que necesite ESP-IDF, la placa, Docker, un VPS o claves reales.
