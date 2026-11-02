# Clawdin

Clawdin es Clawd, el cangrejito naranja pixelado de Claude Code, hecho mascota de escritorio. Vive en una pantallita redonda de 1,75" (Waveshare ESP32-S3-Touch-AMOLED-1.75): dos ojos naranjas flotando sobre fondo negro que te miran, parpadean, se ríen de tus chistes y se duermen de noche. Le hablás y te contesta con una vocecita de robot en castellano rioplatense, con Claude como cerebro. Y cuando Claude Code te pide permiso para algo, lo aprobás girando el dedo por el borde de la pantalla (salvo que sea algo peligroso: eso, en la compu).

```
                                         ┌───────────────────────────────┐
   ┌───────────┐  voz (WebSocket, TLS)   │ VPS                           │
   │  Clawdin  │ ──────────────────────▶ │  servidor de voz              │──▶ Whisper (Groq u OpenAI)
   │  ESP32-S3 │ ◀────────────────────── │  (xiaozhi-server + Clawdin)   │──▶ Claude Haiku 4.5
   │  466×466  │   audio + emociones     │                               │──▶ Edge TTS + efecto robot
   │           │ ◀── firmware por OTA ── │  Clawdin Studio (la web)      │──▶ Open-Meteo (clima)
   └───────────┘                         └───────────────────────────────┘
      ▲     ▲ USB, la primera vez                        ▲ https://<dominio>/
      │     └────────────────────────────────────────────┘
      │          Chrome o Edge, con el firmware que compila GitHub Actions
      │ BLE "Claude Clawdin"
   Claude Desktop (Claude Code): estado, permisos, tokens

   Claude Code (hooks en tu PC) ──TLS──▶ broker MQTT (EMQX / HiveMQ) ◀──MQTT TLS── Clawdin (WiFi)
      permisos y avisos lejos de la compu, firmados con HMAC

   navegador (Hablar) ──wss /api/voice/ws──▶ Studio ──red interna──▶ servidor de voz
      charlar con Clawdin sin la placa
```

El detalle de cada flujo está en [docs/arquitectura.md](docs/arquitectura.md); el relay por MQTT en [docs/relay.md](docs/relay.md) y Hablar en [docs/hablar.md](docs/hablar.md).

## Estado

**Todo lo de este repo pasa sus tests en la PC; nada corrió todavía en la placa, en un VPS ni en GitHub Actions.** No hay ESP-IDF instalado en esta máquina, ni Docker, ni claves de API, ni placa. La capa BLE con Claude Desktop, el relay de Claude Code por MQTT y Hablar están probados en la PC (con un simulador de Claude Desktop, un broker falso y un xiaozhi falso), y las piezas impresas, verificadas por código; falta la placa, un broker de verdad y el VPS.

| Pieza | Estado |
|---|---|
| Cara (40 gestos, ojos flotantes) | Motor C++ idéntico al mockup cuadro por cuadro (51.402 cuadros comparados). |
| Firmware (director de gestos, dibujo por franjas, táctil, IMU, dock, noche, pomodoro, permisos) | Probado en la PC con stubs de ESP-IDF; falta la primera compilación real (en GitHub Actions) y probar en la placa. |
| Compilación del firmware (GitHub Actions) | Workflows y scripts probados en la PC con un ESP-IDF de mentira; falta la primera corrida en GitHub. |
| Clawdin Studio (la web del VPS) | Página y API probadas por separado y juntas (el código de la página contra la API de verdad); falta grabar una placa de verdad y correrlo en el VPS. |
| Voz de robotito (Edge TTS es-AR + efecto) | Probada; 10 presets con muestras para escuchar, elegibles desde el Studio. |
| Claude (persona, voseo, emojis → cara) | Probado con el SDK real y respuestas simuladas; falta una prueba con clave. |
| Respuestas sin LLM (hora, fecha, volumen, brillo, clima, chau, callate, pomodoro) | Probadas con 145 frases. |
| Reconocimiento de voz (Whisper en Groq u OpenAI) | Probado contra un servidor HTTP local; falta con clave. |
| Deploy (Docker Compose + Caddy) | Validado por tests (servicios, volúmenes, rutas de Caddy, imagen, variables); la CI valida la sintaxis con `docker compose config` y `caddy validate`. No se ejecutó. |
| BLE con Claude Desktop | Protocolo, seguridad y flujo de permisos probados en la PC (con el director de verdad y un simulador de Claude Desktop); falta la placa. [docs/ble.md](docs/ble.md) |
| Relay de Claude Code por MQTT | Hooks, protocolo firmado y núcleo del aparato probados en la PC con un broker falso y un Clawdin de mentira; falta la placa y un broker real. [docs/relay.md](docs/relay.md) |
| Hablar (Studio) | Probado con `dev_server.mjs` y contra un xiaozhi falso con el código real de autenticación de xiaozhi-server; falta el VPS. [docs/hablar.md](docs/hablar.md) |
| Piezas impresas (puck y dock) | Diseñadas y verificadas por código (mallas, holguras, paredes, estabilidad); falta imprimirlas y medir. [design/3d/README.md](design/3d/README.md) |

## Mapa de carpetas

| Carpeta | Qué hay |
|---|---|
| `design/mockup/` | El mockup de la cara (`clawd_face_v2.widget.html`, fuente de verdad de los gestos) e `index.html` para abrir en el navegador. |
| `design/3d/` | Piezas impresas en 3D hechas por código: el domo trasero del puck, el dock-cangrejo y piezas de prueba (STL, 3MF, renders, armado y cableado). Ver su [README](design/3d/README.md). |
| `design/voz/` | `generar_muestras.py` (el script con el que se eligió la voz), `muestras/` (las originales) y `muestras_preset/` (los 10 presets del proveedor; son las que se escuchan en el Studio). |
| `firmware/face/` | Motor de caras en C++17 portable, sin memoria dinámica. Ver su [README](firmware/face/README.md). |
| `firmware/clawdin/` | Integración con [xiaozhi-esp32](https://github.com/78/xiaozhi-esp32): director de gestos, dibujo, placa `clawdin-amoled-1.75`, capa BLE, relay por MQTT, instalador. Ver su [README](firmware/clawdin/README.md). |
| `studio/` | **Clawdin Studio**: la página web (HTML, CSS y módulos de JavaScript, sin build). [README](studio/README.md) |
| `server/clawdin/studio_api/` | La API del Studio (aiohttp): token, firmware y OTA, voces y el puente de Hablar con el server de voz. También sirve la página. [README](server/clawdin/studio_api/README.md) |
| `server/clawdin/llm/` | Proveedor de Claude para xiaozhi-server y la persona de Clawdin. [README](server/clawdin/llm/README.md) |
| `server/clawdin/tts/` | La voz de robotito (lee la voz elegida en el Studio en cada frase). [README](server/clawdin/tts/README.md) |
| `server/clawdin/asr/` | Whisper en la nube con idioma y vocabulario de Clawdin. [README](server/clawdin/asr/README.md) |
| `server/clawdin/intents/` | Respuestas deterministas, sin tokens. [README](server/clawdin/intents/README.md) |
| `server/clawdin/deploy/` | `install_into_server` (puentes + parche) y `render_config` (plantilla + `.env` → `data/.config.yaml`). |
| `server/config.example.yaml` | La configuración del servidor de voz (plantilla con `${VARIABLES}`). |
| `server/tests/` | Tests de Python, incluida la integración con el código real de xiaozhi-server y el contrato entre la página y la API del Studio. |
| `deploy/` | Docker Compose (server de voz, Studio, Caddy), `Caddyfile`, `.env.example` y la guía del VPS. [README](deploy/README.md) |
| `.github/workflows/` | `firmware.yml` (compila el firmware y publica las versiones) y `tests.yml` (todos los tests en Linux). |
| `tools/ci/` | Los scripts de la compilación en GitHub Actions y sus tests. [README](tools/ci/README.md) |
| `docs/` | [Arquitectura y flujos de datos](docs/arquitectura.md), [BLE con Claude Desktop](docs/ble.md), [relay por MQTT](docs/relay.md) y [Hablar desde el navegador](docs/hablar.md). |
| `tools/ble/` | `buddy_sim.py`: hace de Claude Desktop por BLE para probar la placa. |
| `tools/relay/` | El relay de Claude Code por MQTT: hooks, instalador y prueba sin placa. Ver [docs/relay.md](docs/relay.md). |
| `tools/` | `run_tests.ps1`, `run_tests.sh` y `run_tests.py`: todos los tests de una. |
| `third_party/` | Clones de referencia, **sólo lectura**: xiaozhi-esp32 (`0d576d3`) y xiaozhi-esp32-server (`v0.9.7`). No están en git; la CI los baja con `tools/ci/fetch_upstream.sh`. |
| `build/` | Salidas de compilación y logs de tests. Se puede borrar. |

## Clawdin Studio

Clawdin Studio es la página web que sirve el propio VPS, en `https://<tu dominio>/`. No hay app de escritorio: se usa desde Chrome o Edge en la compu (el USB necesita Web Serial, que Firefox y Safari no tienen).

| Sección | Para qué |
|---|---|
| Inicio | La carita animada, si el servidor anda, qué versión se ofrece por OTA y qué voz está activa. |
| Firmware | Instalar el firmware por USB desde el navegador, con consola de lo que pasa y ayuda para el modo BOOT. |
| Consola | El monitor serie de Clawdin en vivo (pausa, guardar en .txt, reiniciar la placa) y **Mandar a la placa**: la línea que configura el relay de Claude Code ([docs/relay.md](docs/relay.md)). |
| Actualizaciones | Las versiones publicadas con su changelog, subir un build de GitHub Actions y elegir cuál baja Clawdin por WiFi. |
| Voz | Escuchar las muestras de los 10 presets y elegir la activa (por defecto `timido_tomas`). Vale desde la frase siguiente, sin reiniciar nada. |
| Hablar | Charlar con Clawdin sin la placa: mantener apretado para hablar, la transcripción y la carita reaccionando. Gasta las claves de Groq (u OpenAI) y Anthropic. [docs/hablar.md](docs/hablar.md) |
| Personalidad y horarios | Más tierno, más gracioso o más serio, y cuánto habla (vale desde la respuesta siguiente); modo oficina o drama y el horario de noche (de fábrica, de 23 a 8). Los recordatorios con horario fijo todavía no (el firmware no tiene alarmas). |
| Dispositivo | Cuándo se conectó por última vez, versión, batería, red y zona horaria; brillo, volumen, su nombre en el Studio y reiniciarlo. |
| Redes WiFi | Las redes guardadas y cuál usa; agregar o borrar una sin el modo configuración. |

Lo que se cambia del aparato **le llega al toque si Clawdin está en línea** (mientras está libre le pregunta al servidor cada ~25 s y el servidor le contesta apenas guardás) y, si está apagado o sin WiFi, **la próxima vez que se conecta**. El Studio muestra si está en línea y, en unos segundos, cómo quedó (`server/clawdin/device_sync`, `firmware/clawdin/sync`). La contraseña de una red WiFi queda en el servidor sólo hasta que Clawdin la toma.

**Cómo se entra:** abrí `https://<tu dominio>/` y pegá el token del Studio (`STUDIO_TOKEN` del `deploy/.env` del VPS). Queda guardado sólo en esa pestaña (`sessionStorage`) y viaja únicamente a `/api`. Todo lo que cambia algo (subir firmware, elegir el OTA, cambiar la voz) y charlar en Hablar (gasta claves) pide ese token; 10 intentos fallidos en 10 minutos bloquean a quien los hizo. La página y las muestras de voz son públicas y de sólo lectura. Los binarios del firmware se bajan sin token (ESP Web Tools no manda encabezados), pero en una ruta con una clave que sólo da la lista de versiones (con token); los datos de cada versión (changelog, commits) sólo salen de la API. El firmware no lleva claves. La página no carga código de terceros salvo ESP Web Tools (plan B del instalador, sólo si lo pedís); esptool-js va copiado en `studio/vendor`.

Para probar la interfaz en la PC sin VPS: `node studio/tools/dev_server.mjs` (una API de mentira en `http://127.0.0.1:5180/`; el token sale en la consola).

## Firmware: dónde están los builds

El firmware se compila en GitHub Actions (`.github/workflows/firmware.yml`), no en la PC: no hace falta instalar ESP-IDF. Detalle completo en [tools/ci/README.md](tools/ci/README.md).

| Cuándo | Qué compila | Dónde queda |
|---|---|---|
| Push a `main` que toca `firmware/`, `tools/ci/` o el workflow | `clawdin-amoled-1.75`, versión `<último tag>.<commits desde el tag>` (por ejemplo `0.2.0.5`) | *Actions → Firmware →* la corrida *→ Artifacts*: `clawdin-firmware-<variante>-<versión>` (un .zip). |
| *Actions → Firmware → Run workflow* | La variante que elijas (`clawdin-amoled-1.75` o `-1.75c`) | Igual, en *Artifacts*. |
| Push de un tag `vX.Y.Z` (tres números) | Corre todos los tests, compila y publica | *Releases* del repo, con los mismos archivos. Una release no se pisa. |

Cada build trae la imagen completa para el USB (`<variante>-merged-<versión>.bin`), la app para el OTA (`<variante>_<versión>.bin`, por ejemplo `clawdin-amoled-1.75_0.2.0.bin`), `manifest.json`, `version.json`, `CHANGELOG.md` y `SHA256SUMS`. Al Studio se le puede soltar el .zip del artefacto entero o esos archivos sueltos. El repo es privado: para bajar los artefactos tenés que estar logueado en GitHub.

Antes del primer build hacen falta dos cosas en GitHub (*Settings → Secrets and variables → Actions*); sin ellas ningún build sale:

- La variable **`CLAWDIN_OTA_URL`** = `https://<tu dominio>/xiaozhi/ota/`. Va adentro del firmware: es a dónde pregunta Clawdin por su servidor y por actualizaciones. Un firmware con la URL de fábrica le haría caso para siempre a la nube de xiaozhi (y el Studio no lo acepta).
- El secret **`CLAWDIN_SIGNING_KEY`**: una clave RSA-3072 para firmar la app (`openssl genrsa -out clawdin_signing_key.pem 3072`, pegá el archivo entero). Clawdin sólo acepta por OTA apps firmadas con esa clave. **Guardá una copia fuera de GitHub**: si la perdés, las placas sólo se pueden actualizar grabándolas por USB con un build firmado con la clave nueva. Detalle en [tools/ci/README.md](tools/ci/README.md).

## La primera instalación (por USB)

Con el VPS ya andando (ver [deploy/README.md](deploy/README.md)) y un build en GitHub:

1. **Subí el build al Studio.** Bajá el artefacto (o los archivos de la release), entrá a `https://<tu dominio>/`, sección *Actualizaciones*, y soltá el .zip. El Studio controla antes de subir que sea para el ESP32-S3, que la versión de `version.json` sea la misma que la que trae la app adentro, que la imagen completa traiga esa misma app y que el firmware le pregunte por actualizaciones a tu servidor.
2. **Conectá la placa** a la compu con un cable USB-C de datos.
3. En *Firmware*, elegí la versión y tocá **Conectar e instalar**. El navegador te muestra los puertos: suele llamarse "USB JTAG/serial debug unit". Baja el firmware del servidor, lo graba en 0x0, verifica con MD5 y reinicia la placa (uno a tres minutos).
4. **Si dice que la placa no responde:** desenchufala, mantené apretado **BOOT**, enchufala con BOOT apretado, soltalo y probá de nuevo (la página lo explica paso a paso). Si falla siempre, en la misma página está el plan B, ESP Web Tools.
5. **WiFi.** La primera vez Clawdin no conoce ninguna red: crea la suya (`Xiaozhi-XXXX`) y muestra un cartel. Conectá el teléfono a esa red y completá la página que se abre (o entrá a la dirección que dice el cartel, normalmente `http://192.168.4.1`). Esto es de xiaozhi y está sin probar con la placa.
6. **Cerrá el servidor a tu Clawdin.** Al terminar de instalar, el Studio muestra la MAC de la placa. Ponela en `CLAWDIN_DEVICE_ID` del `deploy/.env` y `docker compose up -d` en el VPS: desde ahí sólo tu Clawdin puede hablar con el servidor.

La imagen completa deja la memoria como recién grabada: se borran el WiFi guardado, lo que Clawdin recuerda (tokens, modo), los emparejamientos BLE con Claude Desktop y la configuración del relay. Después de grabarla hay que sacar "Claude Clawdin" de la configuración de Bluetooth de la compu y emparejar de nuevo ([docs/ble.md](docs/ble.md#emparejar)), y volver a mandar la línea del relay ([docs/relay.md](docs/relay.md#3-clawdin)). Por eso, una vez instalado, las actualizaciones van por OTA. También se puede grabar un `…-merged-….bin` de la compu sin subirlo (*Firmware → Opciones avanzadas*).

## Actualizaciones por OTA

No hay un servicio de OTA aparte: Clawdin usa el chequeo de versión de xiaozhi y el Studio sólo decide qué se ofrece.

1. Subí el build nuevo en *Actualizaciones* (queda publicado, todavía sin ofrecerse).
2. Tocá **Usar para el OTA**. El Studio copia la app a `data/bin/<placa>_<versión>.bin` del server de voz (por ejemplo `clawdin-amoled-1.75_0.2.0.bin`), verificando el sha256, y saca la anterior: siempre hay una sola versión ofrecida.
3. Clawdin le pregunta al servidor (`POST https://<dominio>/xiaozhi/ota/`, con su MAC y su versión) cada vez que se prende y, si está en línea, también apenas tocás el botón: el long-poll del Studio le avisa que hay una versión nueva para su placa (ver [`server/clawdin/device_sync/http_sync.py`](server/clawdin/device_sync/http_sync.py)). Si la ofrecida es más nueva, la baja de `/xiaozhi/ota/download/…`, la graba en la otra partición y se reinicia solo (la cara muestra `actualizando`). El WiFi y lo que recuerda no se pierden.

Lo que conviene saber:

- **Sólo se actualiza para arriba.** El aparato compara números (`1.2.0.3` < `1.2.1`); nunca baja de versión. Para volver atrás, compilá la versión vieja con un número más alto, o instalala por USB.
- Pregunta al encenderse, no en cualquier momento. El server cachea la lista de `data/bin` 30 segundos: si se enciende justo después de cambiar la versión ofrecida, puede que le ofrezca la anterior, ya borrada; la descarga falla, sigue con la que tiene y la toma en el próximo encendido.
- Cada variante de la placa reporta su propio modelo (`clawdin-amoled-1.75` o `clawdin-amoled-1.75c`), así que el OTA nunca le ofrece a una el firmware de la otra. El Studio ofrece una sola versión a la vez: marcá la de tu placa.
- Clawdin sólo instala por OTA apps firmadas con la clave del secret `CLAWDIN_SIGNING_KEY`; una app sin firmar o con otra clave falla al actualizar y sigue con la que tiene.
- La descarga del firmware no pasa por el filtro de `Device-Id` de Caddy (xiaozhi no manda ese encabezado al bajarlo); el chequeo de versión y la voz sí.

## Arranque rápido (en la PC, sin placa)

Requisitos: Python 3.12 con el venv del repo en `.venv` (las versiones están en `tools/ci/requirements-dev.txt`: pytest, numpy, pedalboard, edge-tts, anthropic, pyyaml, aiohttp, ziglang, manifold3d) y Node 22.2 o más nuevo.

```powershell
# Todos los tests (unos cinco minutos)
powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1
# o sólo algunas suites
powershell -ExecutionPolicy Bypass -File D:\clawdin\tools\run_tests.ps1 -Only server,studio
```

En Linux, macOS o Git Bash: `tools/run_tests.sh` (acepta `--only` y `--list`). Para crear el venv desde cero: `python -m venv .venv` y `.venv\Scripts\python.exe -m pip install -r tools\ci\requirements-dev.txt`.

Otras cosas para probar sin la placa:

- **Ver la cara:** abrí `design/mockup/index.html` en el navegador (funciona sin internet).
- **Ver el Studio:** `node studio/tools/dev_server.mjs` y abrí `http://127.0.0.1:5180/`.
- **La API del Studio de verdad:** desde `server`, `$env:STUDIO_TOKEN` (32 caracteres o más), `$env:STUDIO_DATA_DIR = "D:\clawdin\build\studio-data\studio"` y `$env:CLAWDIN_DOMAIN` (sin dominio no acepta firmware: es de donde saca la URL de OTA que tiene que traer), después `..\.venv\Scripts\python.exe -m clawdin.studio_api` (`http://localhost:8080`, sirve también la página).
- **Escuchar las voces:** `design/voz/muestras_preset/*.mp3`. Para generar otras frases (necesita internet):
  `.venv\Scripts\python.exe server\clawdin\tts\render_samples.py --presets wall_e_3,G,H,I --texto "¡Hola! ¿Qué hacés?"`
- **Hablar con Claude como Clawdin** (necesita `ANTHROPIC_API_KEY`): `cd server` y `..\.venv\Scripts\python.exe -m clawdin.llm.smoke_live`.
- **Ver la config que usaría el server:** `cd server` y `..\.venv\Scripts\python.exe -m clawdin.deploy.render_config --template config.example.yaml --env-file ..\deploy\.env --output -`.

## Lo que tenés que hacer vos

1. **Clave de Anthropic.** En https://console.anthropic.com: cargá crédito y creá una API key (Settings → API keys). Va en `ANTHROPIC_API_KEY`. El modelo por defecto es `claude-haiku-4-5` (se cambia con `CLAWDIN_LLM_MODEL`).
2. **Clave del reconocimiento de voz.** Recomendado: Groq (https://console.groq.com/keys, tiene capa gratuita) → `GROQ_API_KEY`. Alternativa: OpenAI (https://platform.openai.com/api-keys) → `OPENAI_API_KEY` y `CLAWDIN_ASR=ClawdinASROpenAI`.
3. **Un VPS y un dominio.** Linux con Docker, 2 GB de RAM y 20 GB de disco como punto de partida, y un subdominio apuntando a su IP. Después seguí [deploy/README.md](deploy/README.md): copiar `.env.example`, completar (incluido `STUDIO_TOKEN`: `openssl rand -hex 32`), `docker compose up -d --build`.
4. **La variable `CLAWDIN_OTA_URL` y el secret `CLAWDIN_SIGNING_KEY` en GitHub** (ver "Firmware: dónde están los builds"; guardá una copia de la clave fuera de GitHub) y un primer build: un tag `v0.1.0` o *Run workflow*. Revisá la primera corrida: es la primera vez que el firmware se compila con ESP-IDF de verdad, y la primera vez firmado.
5. **Instalar por USB desde el Studio** y cerrar el servidor a tu Clawdin con su MAC (ver "La primera instalación").
6. **Modo desarrollador de Claude Desktop** y emparejar Clawdin: Help → Troubleshooting → Enable Developer Mode, después Developer → Open Hardware Buddy… → Connect → "Claude Clawdin" y escribí la clave que muestra la pantalla. Ver [docs/ble.md](docs/ble.md).
7. **(Opcional) El relay de Claude Code por MQTT**, para aprobar permisos lejos de la compu: un broker (EMQX o HiveMQ, plan gratis), `install_relay.py` en la PC y la línea del aparato por la *Consola* del Studio. Paso a paso en [docs/relay.md](docs/relay.md#instalación-paso-a-paso-windows).
8. **Imprimir y armar el puck y el dock** (opcional; Clawdin anda sin ellos): las piezas, el material y el cableado están en [design/3d/README.md](design/3d/README.md). Primero las piezas de prueba, para medir.
9. **Elegir la voz** en la sección *Voz* del Studio. La de fábrica es `timido_tomas` (F, el tímido); si querés algo más inocente para un cangrejito, probá G (`chiquitin_tomas`), H (`pompita_elena`) e I (`juguete_valentina_uy`). Si ninguna te convence, se pueden armar más: cada preset es un puñado de números en `server/clawdin/tts/robot_voice.py`.

Ninguna clave va en el repo: todas se leen del entorno (`deploy/.env`, que está en `.gitignore`). Un test (`tools/ci/tests/test_repo.py`) revisa que nada de lo que se subiría a git tenga claves, binarios generados o archivos de más de 5 MB.

Si preferís compilar en tu PC igual se puede (ESP-IDF 6.1, ver [firmware/clawdin/README.md](firmware/clawdin/README.md) y la sección "Usarlo en la PC" de [tools/ci/README.md](tools/ci/README.md)), pero ya no hace falta.

## Hoja de ruta

### v1: Clawdin en el escritorio

Lo que está hecho y probado en la PC:

- La cara con sus 40 gestos, ojos flotantes también en el dock, modo oficina (por defecto) y drama, modo noche de 23 a 8 (brillo 10 %, sin festejos), sueño, bolsillo, dock y reloj.
- Voz con Claude Haiku 4.5: respuestas cortas en voseo, un emoji al principio que mueve la cara, risa con 😆 cuando le contás un chiste.
- Respuestas sin LLM: hora, fecha, volumen, brillo, clima, "chau", "callate" y pomodoro de 25 minutos por voz.
- Voz de robotito tipo Wall-E y Whisper en la nube con idioma y vocabulario de Clawdin.
- Permisos de Claude Code en el director: aprobar girando 180° o más en sentido horario por el anillo, rechazar deslizando hacia abajo o con BOOT 1 s, 30 s de espera, comandos destructivos sólo desde la compu. El nivel n se alcanza con 50.000 × n tokens de salida acumulados, como mucho 2 festejos completos por día, gesto cuando falla un comando.
- Servidor listo para desplegar con Docker y TLS.
- **Clawdin Studio**: instalar por USB desde el navegador, consola serie, actualizaciones por OTA desde el propio servidor, elegir la voz y charlar con Clawdin sin la placa (Hablar).
- **Firmware compilado en GitHub Actions**, con versión, changelog y releases.
- **Claude Code en el aparato**, por dos caminos: BLE con Claude Desktop (Hardware Buddy) y, lejos de la compu, el relay por MQTT con TLS y HMAC.
- **El puck y el dock impresos en 3D**, diseñados por código (falta imprimirlos).

Para despertarlo: "Hola Clawdin" o un toque corto en BOOT. La frase la reconoce MultiNet7 en inglés, sin modelo entrenado (ver `firmware/clawdin/README.md`).

Lo que falta para cerrar v1:

- La primera compilación en GitHub Actions y probar en la placa (panel, táctil, IMU, AXP2101, rendimiento con el audio).
- Desplegar el servidor y el Studio y probarlos con claves reales (latencia de punta a punta, voz real, persona de Claude, grabar por USB, un OTA completo).
- Probar con la placa la capa BLE "Claude Clawdin" con Claude Desktop (la lista está en [docs/ble.md](docs/ble.md#probar-con-la-placa)).
- Probar el relay con la placa y un broker real ([docs/relay.md](docs/relay.md#probar-con-la-placa)), con el aviso en el bolsillo y la regla del cartel ([docs/aviso-y-cortados.md](docs/aviso-y-cortados.md#probar-con-la-placa)).
- Probar Hablar con el server de voz de verdad ([docs/hablar.md](docs/hablar.md#probar-con-la-placa)).
- Imprimir y armar el puck y el dock, y medir lo estimado ([design/3d/README.md](design/3d/README.md#probar-con-la-placa)).
- Leer el VL53L0X del dock (IO17/IO18) en el firmware: hoy el dock sólo se detecta por VBUS.
- Elegir la voz definitiva (ahora se cambia desde el Studio).

### v2: más cosas que hacer con él

- En el Studio: personalidad y horarios, ajustes del aparato y redes WiFi (hechos: se aplican cuando Clawdin se conecta; falta probarlos con la placa). Faltan los recordatorios y pomodoros con horario fijo, que necesitan alarmas en el firmware.
- Timers, alarmas y silenciar el micrófono en el firmware. Los intents ya los entienden y los piden con nombres acordados; hoy Clawdin contesta "Uy, eso todavía no lo sé hacer".
- Los tres gestos que el director pide y el motor todavía no tiene: `fallo`, `en_la_compu` y `subir_nivel_compacto` (hoy usan `ups`, `no_entendi` y `te_vi`).
- Silenciar los sonidos propios de xiaozhi en modo oficina y de noche. El pip de un permiso en el bolsillo queda afuera en modo oficina (si no, casi nunca sonaría; de noche ya no suena): ver [docs/aviso-y-cortados.md](docs/aviso-y-cortados.md#1-aviso-en-el-bolsillo).
- Memoria corta de la charla (`mem_local_short` del servidor con Claude).
- ASR en streaming para bajar la latencia de la primera respuesta.

### v3: más Clawdin

- Palabra de activación "Hola Clawdin" (entrenar un modelo propio; hoy queda la de fábrica).
- Notificaciones desde el teléfono Android.
- Respuestas sin internet para lo básico cuando el VPS no está.

## Tests

`tools/run_tests.ps1` (o `.sh`) corre las suites de la tabla y deja los logs en `build/test-logs/`. En GitHub, `.github/workflows/tests.yml` corre las mismas en Linux en cada push a `main` y en cada pull request, y además valida `docker-compose.yml` y el `Caddyfile` con Docker.

| Suite | Qué prueba |
|---|---|
| `server` | pytest de `server/tests`: LLM, TTS, ASR, intents, deploy, la integración con el código real de xiaozhi-server (cargador de config, `initialize_modules`, `PromptManager`, parche de intents, OTA), la API del Studio, el puente de Hablar y su contrato con la página (el código de `studio/js` en Node contra la API de verdad) |
| `mockup` | Los 40 gestos del mockup en los dos estilos; `index.html` en sync |
| `face` | Motor de caras: build estricto, API y paridad con el mockup |
| `fw-host` | Director, comandos destructivos, clasificador de movimiento, compositor, integración con el motor, el núcleo BLE y el del relay |
| `fw-esp` | Las fuentes para el ESP32 compilan contra los headers reales de xiaozhi (con stubs de ESP-IDF) |
| `fw-install` | El instalador del firmware en una copia de xiaozhi-esp32 y su `scripts/build.py` |
| `studio` | La página del Studio en Node: cliente de la API, vistas, consola serie con un puerto falso, instalador con un esptool falso, Hablar, zip, MD5, imágenes de ESP-IDF |
| `ci` | `tools/ci/tests`: armado de xiaozhi con Clawdin, compilación con un ESP-IDF de mentira, versión y paquete, de la CI al OTA pasando por el Studio, workflows, y lo que se subiría a git |
| `relay` | `tools/relay/tests`: el hook de Claude Code contra un broker MQTT falso y un Clawdin de mentira, el cliente MQTT, el protocolo firmado y el instalador ([docs/relay.md](docs/relay.md)) |
| `ble` | La capa BLE con Claude Desktop (`docs/ble.md`): `buddy_sim.py` contra el núcleo del firmware, UUIDs, config de las placas y lugar en la partición |
| `cad` | `design/3d/tests`: las piezas impresas (mallas cerradas, cama, holguras, paredes, voladizos, estabilidad, STL en sync); usa `design/3d/.venv` si existe |

Lo que no cubren: nada que necesite ESP-IDF de verdad, la placa, Docker, un VPS, GitHub Actions o claves reales.
