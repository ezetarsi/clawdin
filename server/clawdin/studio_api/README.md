# API de Clawdin Studio

Clawdin Studio es la página web del VPS para flashear a Clawdin por USB, publicar actualizaciones por OTA y elegir su voz. Esta carpeta es su API: una aplicación aiohttp que además sirve la página (`studio/` del repo) y los archivos públicos (firmware y muestras de voz).

```
navegador ──HTTPS──▶ Caddy ──▶ Studio (aiohttp, :8080)
                                 ├─ /api/...     JSON, con token
                                 ├─ /files/...   firmware y muestras, públicos y de sólo lectura
                                 └─ /...         la página (studio/)
                                       │ escribe
                                       ▼
                          volumen de datos de xiaozhi-server
                           ├─ studio/settings.json ──▶ lo leen el TTS (voz), el LLM (personalidad)
                           │                          y device_sync (cambios para el aparato)
                           ├─ studio/firmware/<versión>/...
                           ├─ bin/<placa>_<versión>.bin ──▶ lo ofrece el OTA de xiaozhi
                           └─ device/status.json ◀── lo escribe xiaozhi cuando Clawdin se conecta
```

## Cómo se corre

```powershell
# En la PC (desde D:\clawdin\server)
$env:STUDIO_TOKEN = "<openssl rand -hex 32>"
$env:STUDIO_DATA_DIR = "D:\clawdin\build\studio-data\studio"
$env:CLAWDIN_DOMAIN = "clawdin.example.com"   # sin esto no se puede subir firmware (ver abajo)
..\.venv\Scripts\python.exe -m clawdin.studio_api            # http://localhost:8080
..\.venv\Scripts\python.exe -m clawdin.studio_api --check    # sólo valida la configuración
```

En el VPS corre como un servicio más de Docker Compose, con la misma imagen que xiaozhi-server y volúmenes compartidos con él (ver "En el deploy").

## Variables de entorno

| Variable | Para qué | Default |
|---|---|---|
| `STUDIO_TOKEN` | Token de la API. **Obligatorio**, 32 caracteres o más, ASCII sin espacios: `openssl rand -hex 32`. | — |
| `STUDIO_DATA_DIR` | Carpeta de datos del Studio. **Obligatoria**. En Docker: `/opt/xiaozhi-esp32-server/data/studio`. | — |
| `STUDIO_OTA_BIN_DIR` | El `data/bin` de xiaozhi-server. | `$STUDIO_DATA_DIR/../bin` |
| `STUDIO_SETTINGS_FILE` | El archivo de ajustes, si no va en la carpeta de datos. | `$STUDIO_DATA_DIR/settings.json` |
| `STUDIO_DEVICE_STATUS_FILE` | Lo que contó Clawdin la última vez que se conectó (lo escribe xiaozhi-server, que lo busca en `CLAWDIN_DEVICE_STATUS_FILE` o `data/device/status.json`). | `$STUDIO_DATA_DIR/../device/status.json` |
| `STUDIO_STATIC_DIR` | La página. | `<repo>/studio` (en la imagen, `/opt/clawdin/studio`) |
| `STUDIO_SAMPLES_DIR` | Muestras de voz ya grabadas. | `<repo>/design/voz/muestras_preset` si existe |
| `STUDIO_ORIGIN` | Orígenes permitidos para CORS, separados por coma (`https://studio.ejemplo.com`). Vacío: sólo el mismo origen. | vacío |
| `STUDIO_TRUSTED_PROXIES` | Redes cuyo `X-Forwarded-For` se cree (Caddy). `none` para ninguna. `deploy/docker-compose.yml` pone las redes de Docker (ahí sólo Caddy llega al Studio) y `docker-compose.lan.yml`, `none`. | sólo loopback |
| `STUDIO_HOST`, `STUDIO_PORT` | Dónde escucha. | `0.0.0.0`, `8080` |
| `STUDIO_MAX_FIRMWARE_MB` | Tamaño máximo de la imagen completa (la app, como mucho 8 MB). | `16` |
| `STUDIO_BOARD` | `BOARD_TYPE` que reporta el firmware por defecto (`version.json` puede decir `clawdin-amoled-1.75c`). | `clawdin-amoled-1.75` |
| `STUDIO_EXPECTED_OTA_URL` | La URL de OTA de este servidor: el firmware que se sube tiene que traer esa (`CONFIG_OTA_URL`). | `https://<CLAWDIN_DOMAIN>/xiaozhi/ota/`, o la base de `CLAWDIN_VISION_URL` con `/xiaozhi/ota/` |
| `CLAWDIN_TTS_PRESET` | La voz cuando el Studio no eligió ninguna (la misma variable del server de voz). | `timido_tomas` |
| `CLAWDIN_DOMAIN`, `CLAWDIN_VISION_URL` | La URL que el OTA le da al aparato y la URL de OTA de este servidor. Sin ninguna (ni `STUDIO_EXPECTED_OTA_URL`), el Studio no acepta firmware (503). | — |
| `STUDIO_VOICE_WS_URL`, `STUDIO_VOICE_OTA_URL` | Hablar desde el navegador: el websocket y el OTA de xiaozhi-server por la red interna (`none` en el websocket apaga Hablar; en el OTA, no pide token). Ver [docs/hablar.md](../../../docs/hablar.md). | `ws://xiaozhi:8000/xiaozhi/v1/`, `http://xiaozhi:8003/xiaozhi/ota/` |
| `STUDIO_VOICE_DEVICE_ID`, `STUDIO_VOICE_MAX_SECONDS`, `STUDIO_VOICE_IDLE_SECONDS` | El `Device-Id` del aparato virtual del Studio, la duración máxima de una charla y cuánto aguanta sin mensajes. | `02:00:00:c1:a7:d1`, `600`, `120` |

El TTS (dentro de xiaozhi-server) busca los ajustes en `STUDIO_SETTINGS_FILE`, después en `$STUDIO_DATA_DIR/settings.json` y si no en `data/studio/settings.json` relativo a su carpeta de trabajo, que en Docker es `/opt/xiaozhi-esp32-server/data/studio/settings.json`. Por eso **no conviene poner `STUDIO_DATA_DIR` en el `.env` compartido** si el Studio monta el volumen en otra ruta: alcanza con montarlo en la misma ruta que xiaozhi-server.

## La API

Todo es JSON. Todo lo de `/api` pide `Authorization: Bearer <STUDIO_TOKEN>`, salvo `GET /api/health`. Los errores vienen como `{"error": "mensaje para mostrar"}` con el código HTTP que corresponde.

| Método y ruta | Qué hace |
|---|---|
| `GET /api/health` | `{"status": "ok", "service": "clawdin-studio", "api_version": "1.0.0"}`. Sin token. |
| `GET /api/settings` | `{"voice_preset", "voice_preset_source", "default_voice_preset", "personality": {"tone", "talk"}, "device_name", "updated_at"}`. `voice_preset_source` es `studio`, `env` o `default`. |
| `PUT /api/settings` | `{"voice_preset": "G"}`. Acepta el nombre, la letra o el archivo de muestra y guarda el nombre (`chiquitin_tomas`). `null` vuelve a la voz de la config. `personality`: `tone` es `normal`, `tierno`, `gracioso` o `serio` y `talk`, `poco`, `normal` o `mucho` (`null` vuelve a lo de siempre). `device_name`: hasta 40 letras, sólo para mostrar en el Studio. Se puede mandar el mismo objeto que devolvió el GET (las claves de sólo lectura se ignoran); cualquier otra clave es 400. |
| `GET /api/device` | Lo que contó Clawdin la última vez que se conectó y lo que espera a la próxima: `{"online", "last_poll", "last_seen", "device_id", "firmware_version", "battery", "timezone_offset", "settings", "reported", "pending", "errors", "missing_tools", "wifi": {"current", "signal", "saved", "pending"}, "limits"}` (ver "El aparato"). Nunca devuelve contraseñas. |
| `PUT /api/device` | `{"volume": 0-100, "brightness": 0-100, "drama_mode": bool, "night": {"enabled", "start": 0-23, "end": 0-23}}`, cualquiera de ellos. Queda pendiente hasta que Clawdin se conecte. Contesta como el GET. |
| `POST /api/device/reboot` | `{}` pide reiniciarlo la próxima vez que se conecte (después de aplicar lo demás); `{"cancel": true}` lo saca. |
| `POST /api/device/wifi` | `{"op": "add", "ssid", "password"}` (de 8 a 64 caracteres ASCII, o vacía para una red abierta), `{"op": "remove", "ssid"}` o `{"op": "cancel", "id"}`. Hasta 10 pendientes; uno nuevo para la misma red reemplaza al anterior. Ni la contraseña ni el nombre de la red van al log. |
| `GET /api/voices` | `[{"id", "label", "description", "sample_url", "tag", "edge_voice", "is_default", "is_active"}]`, en el orden de las muestras (0, A a I). |
| `GET /api/firmware/versions` | Las versiones, de la más nueva a la más vieja (comparando números): `[{"version", "date", "changelog", "size", "sha256", "manifest_url", "ota_url", "is_ota_target", "board", "chip_family", "uploaded_at", "build", "ota_check_url", "app_info", "files", "device_url"}]`. `size` y `sha256` son de la app (lo que baja el OTA); `files` tiene los de la imagen completa también. `ota_check_url` es a dónde le pregunta ese firmware por actualizaciones. `device_url` es la URL que recibe el aparato, sólo en la versión elegida. |
| `POST /api/firmware/upload` | Multipart con `merged` (la imagen completa, `merged-binary.bin`), `app` (la app sola, `xiaozhi.bin`) y `version_json` (el `version.json` del build). También acepta `merged_bin`, `app_bin` y `version`. Devuelve 201 con la versión, como en la lista. |
| `GET /api/firmware/ota-target` | La versión que se ofrece por OTA: `{"version", "board", "file", "sha256", "updated_at", "device_url", "expected_ota_url"}`, o todo en `null` salvo `expected_ota_url` (la URL de OTA que tiene que traer el firmware: la página la controla antes de subir). |
| `POST /api/firmware/ota-target` | `{"version": "1.2.0"}` (y opcionalmente `"board"`, que tiene que coincidir). `{"version": null}` deja de ofrecer. |
| `POST /api/voice/ticket` | Ticket de un solo uso para Hablar: `{"ticket", "expires_in": 30, "path": "/api/voice/ws", "max_seconds", "idle_seconds"}`. 409 si ya hay una charla abierta, 503 si Hablar está apagado. |
| `GET /api/voice/ws?ticket=…` | WebSocket de Hablar: sin `Authorization` (el navegador no lo puede mandar), con el ticket; lo puentea a xiaozhi-server. Ver `voice_bridge.py` y [docs/hablar.md](../../../docs/hablar.md). |
| `GET /files/firmware/<versión>/<clave>/merged.bin`, `app.bin`, `manifest.json` | Sin token (ESP Web Tools no manda encabezados). La `<clave>` son los primeros 32 caracteres del sha256 de la app: sólo sale de `/api/firmware/versions`, así que no se pueden bajar recorriendo números de versión. Sin la clave (o con otra) es 404. El manifiesto es el de ESP Web Tools (`chipFamily: ESP32-S3`, `merged.bin` en el offset 0). `version.json` (changelog y commits) no se sirve. |
| `GET /files/voices/<id>.mp3` | La muestra de cada voz. Pública: la pide un `<audio>`. |

### Subir firmware

```bash
curl -fsS -H "Authorization: Bearer $STUDIO_TOKEN" \
  -F merged=@build/merged-binary.bin -F app=@build/xiaozhi.bin -F version_json=@version.json \
  https://studio.ejemplo.com/api/firmware/upload
```

`version.json`:

```json
{
  "version": "2.5.2",
  "date": "2026-10-04T12:00:00Z",
  "changelog": ["Voz nueva", "Arreglo del parpadeo"],
  "board": "clawdin-amoled-1.75",
  "variant": "clawdin-amoled-1.75",
  "ota_url": "https://clawdin.example.com/xiaozhi/ota/",
  "commit": "abc1234",
  "run_url": "https://github.com/.../actions/runs/123"
}
```

`version` y `ota_url` son obligatorios. `changelog` puede ser texto o lista (también se acepta `notes`); de lo demás se guardan `variant`, `name`, `commit`, `ref`, `run_id`, `run_url`, `idf_version`, `xiaozhi_commit`, `built_by` y `workflow` (sueltos o dentro de `"build": {...}`).

Lo que se valida, para no mandarle al aparato algo que no puede usar:

- **La versión son de 2 a 4 números con puntos, sin ceros adelante** (`1.2.0`, `2.5.1.3`). `Ota::ParseVersion` de xiaozhi ignora cualquier otra cosa (`1.2.0-beta`, `v1.2`), así que esa versión nunca se instalaría.
- **La app es de ESP32-S3** (byte 0xE9, chip 9, `esp_app_desc_t`) y su versión interna (`PROJECT_VER` del build) es la de `version.json`. Si no coincidieran, el aparato vería "hay una versión nueva" en cada encendido y la bajaría de nuevo para siempre.
- **El firmware le pregunta a este servidor**: `ota_url` de `version.json` es la URL de OTA de este servidor (`STUDIO_EXPECTED_OTA_URL`, o la que sale de `CLAWDIN_DOMAIN`) y la app la tiene adentro como texto terminado en cero (así queda `CONFIG_OTA_URL` en `.rodata`). Un firmware compilado con otra URL (la de fábrica de xiaozhi, sin la variable `CLAWDIN_OTA_URL`) se marca como bueno al primer chequeo contra ese otro servidor y de ahí en más sólo le hace caso a él, que le puede mandar cualquier firmware: volver atrás pide grabarlo por USB. Sin URL de OTA configurada en el Studio, toda subida es 503.
- **La imagen completa** empieza con el bootloader del ESP32-S3, tiene la tabla de particiones en 0x8000, la app que trae entra en su partición y es **byte por byte** `app.bin` (si no, 400: por USB y por OTA se instalaría firmware distinto, por ejemplo de la otra variante de la placa).
- Tamaños: la app hasta 8 MB, la imagen completa hasta `STUDIO_MAX_FIRMWARE_MB`, `version.json` hasta 64 KB.
- Las versiones no se pisan: subir una que ya existe es 409. Cada subida se arma en `firmware/.staging/` y se renombra entera, así que una subida cortada no deja nada a medias (y lo que quede en `.staging` se borra al arrancar).

## OTA: cómo llega la versión al aparato

No hay un endpoint paralelo: el aparato sigue preguntando al OTA de xiaozhi-server (`POST /xiaozhi/ota/`, `core/api/ota_handler.py`). Ese OTA busca en `data/bin` archivos `<modelo>_<versión>.bin`, donde el modelo es el `board.type` que manda el aparato (su `BOARD_TYPE`: `clawdin-amoled-1.75` o `clawdin-amoled-1.75c`), y ofrece el de versión más alta que la del aparato, con la URL `https://<dominio>/xiaozhi/ota/download/<archivo>` (la arma con `server.vision_explain`).

Al elegir una versión, el Studio copia su `app.bin` a `data/bin/<placa>_<versión>.bin` (copia atómica, verificando el sha256; la placa es el `board` de su `version.json`) y borra los otros `.bin` de los modelos de Clawdin (el de `STUDIO_BOARD`, el de la versión que se ofrecía y el de la nueva). **El Studio es dueño de esos `data/bin/<placa>_*.bin`**: lo que se ponga ahí a mano se borra. Los de otros modelos y otros archivos no se tocan. Al arrancar, si falta el binario elegido, lo vuelve a poner.

Límites que vienen de xiaozhi y conviene saber:

- **Sólo se ofrecen versiones más nuevas que la del aparato.** El server compara antes de ofrecer y el aparato vuelve a comparar; el server nunca manda `force`. Para volver atrás, compilá la versión vieja con un número más alto.
- El OTA de xiaozhi cachea la lista de `data/bin` 30 segundos (`firmware_cache_ttl`). Si el aparato pregunta justo después de cambiar la versión elegida, le puede ofrecer la anterior, que el Studio ya borró: la descarga da 404, el aparato sigue con la que tiene y la toma en el próximo encendido.
- El aparato pregunta al encender. No hay forma de pedirle que actualice ya desde el Studio (v1).
- Cada variante del firmware reporta su propio `BOARD_TYPE` (`clawdin-amoled-1.75` o `clawdin-amoled-1.75c`, cada una con su carpeta de placa): el OTA nunca le ofrece a una el firmware de la otra. Las versiones se guardan por número, así que el mismo número no se puede subir para las dos variantes (409): compilá cada una con su número, o subí sólo la de tu placa.
- El aparato sólo instala apps firmadas con la misma clave que la que tiene (secret `CLAWDIN_SIGNING_KEY` de la CI, ver `tools/ci/README.md`). El Studio no verifica la firma: una app sin firmar o con otra clave se sube, pero el aparato la rechaza al actualizar (`esp_ota_end`) y sigue con la suya.

## Voces

`GET /api/voices` lista los presets de `clawdin.tts.robot_voice`. La muestra de cada uno (`/files/voices/<id>.mp3`) sale, en este orden, del cache del Studio (`$STUDIO_DATA_DIR/voices/`), de `STUDIO_SAMPLES_DIR` (`0_wall_e_3.mp3`, `A_cangrejito_tomas.mp3`...) o se genera en el momento con Edge TTS y el efecto de robotito, frase por frase como el server de voz, y queda en el cache. El nombre del cache lleva una huella de los parámetros del preset: si cambia el efecto, la muestra se regenera. Como la URL es pública, sólo se generan voces que existen, de a una por vez, y después de un error se espera un minuto (503 con `Retry-After`).

## Ajustes y la voz del server

`PUT /api/settings` escribe `settings.json` de forma atómica. El proveedor de TTS (`clawdin/tts/provider.py`) lo lee en cada frase: la voz nueva vale desde la frase siguiente, también en conexiones ya abiertas, sin reiniciar nada. La voz del Studio le gana a `CLAWDIN_TTS_PRESET` y al `preset` de la config; los `voice`, `rate`, `pitch` y `preset_overrides` de la config se siguen aplicando encima. Si el archivo está roto o nombra una voz que ya no existe, el TTS sigue con la de la config y lo avisa una vez en el log.

## El aparato

El Studio no le habla al aparato directamente: guarda lo pedido y xiaozhi-server se lo pasa por uno de dos caminos, los dos con el mismo plan y las mismas revisiones.

- **En línea, al toque.** Con un firmware que lo tiene (`firmware/clawdin/sync`), mientras Clawdin está libre y con WiFi le pregunta al server `GET /xiaozhi/clawdin/sync?rev=…&wait=…` con los encabezados del websocket de voz (el token del OTA, `Device-Id`, `Client-Id`), que se controlan igual que en el websocket. El server (`clawdin/device_sync/http_sync.py`, en el HTTP de xiaozhi, el puerto del OTA) lo tiene hasta 25 s y contesta 204 si no hay nada; apenas el Studio guarda (mira `settings.json` cada medio segundo mientras alguien espera) contesta 200 con el plan. La placa lo aplica en su task principal con las mismas funciones que sus herramientas MCP (el reinicio al final), manda el informe por `POST` al mismo camino y vuelve a preguntar. Mientras habla no pregunta, y si se despierta en medio de una espera el server la suelta apenas se abre el websocket. Sin el endpoint (un server viejo) la placa recibe 404 y espera, de 5 s hasta 5 minutos.
- **Al conectarse.** El respaldo, para un firmware sin long-poll o lo que haya quedado pendiente:

1. `PUT /api/device` y compañía guardan lo pedido en `settings.json` (`device` y `wifi_ops`), cada cambio con una revisión (milisegundos del reloj, siempre creciente).
2. Cuando Clawdin se conecta, `clawdin.device_sync` (un gancho en `core/handle/helloHandle.py` de xiaozhi, que pone `install_into_server`) espera a que su MCP esté listo, aplica lo pendiente con sus herramientas (`self.audio_speaker.set_volume`, `self.screen.set_brightness`, `self.clawdin.set_drama_mode`, `self.clawdin.set_night_hours`, `self.clawdin.wifi_add`, `self.clawdin.wifi_remove` y, al final, `self.reboot`), lee cómo quedó (`self.get_device_status` y `self.clawdin.get_settings`) y escribe `data/device/status.json` con lo aplicado (`applied`), los errores y la hora.
3. El Studio lee `status.json`: un cambio sigue pendiente mientras su revisión sea mayor que la aplicada. `online` es `true` si la placa preguntó (`last_poll`) hace menos de 40 s; la página lo muestra y vuelve a preguntar cada 2,5 s mientras algo está llegando (cada 10 s si no). Las operaciones de WiFi ya aplicadas (con su contraseña) las borra de `settings.json` en cada pedido a `/api/device` y en un ciclo cada 15 segundos, aunque nadie abra el Studio. xiaozhi monta `data/studio` de sólo lectura, así que esa limpieza la hace el Studio.

Si el firmware no tiene una herramienta (una versión vieja), lo pendiente se queda esperando con el aviso de actualizar; si Clawdin dice que no (por ejemplo, borrar una red que no tiene), no se reintenta y queda el mensaje; si no contesta a tiempo, se prueba en la próxima conexión. La personalidad no necesita al aparato: el LLM (`clawdin/llm/provider.py`) la lee de `settings.json` en cada respuesta.

## Seguridad

- **Token**: `Authorization: Bearer` en todo `/api` (salvo health), comparado en tiempo constante (se comparan los SHA-256 de los dos, así tampoco se filtra el largo). Nunca va en la URL ni en los logs. Un pedido con token equivocado no lee el cuerpo (una subida sin token no escribe nada).
- **Intentos fallidos**: 10 en 10 minutos por cliente bloquean a ese cliente (429 con `Retry-After`) hasta que el más viejo salga de la ventana; mientras tanto ni se compara el token. Pedidos sin token no cuentan. La IP sale de `X-Forwarded-For` sólo si la conexión viene de un proxy de confianza (por defecto sólo loopback), y se toma el último salto que no es un proxy; un salto que no es una IP cuenta como la conexión (un `X-Forwarded-For` inventado no sirve para esquivar el bloqueo ni para llenar la memoria del contador).
- **CORS**: sólo para `STUDIO_ORIGIN` o el mismo host. Un pedido que cambia algo (`PUT`, `POST`) con un `Origin` de otro sitio es 403 aunque traiga el token.
- **Rutas**: `/files` sólo sirve `firmware/<versión>/<clave>/<merged.bin|app.bin|manifest.json>` y `voices/<voz>.mp3`. La página sólo sirve archivos con extensiones de la lista (html, css, js, json, imágenes, fuentes, audio), nunca archivos o carpetas ocultos, ni `test/`, `tools/`, `node_modules/` o `package.json`. Se rechazan `..`, `.`, segmentos vacíos, barras invertidas, `:`, comodines y caracteres de control, y lo que quede afuera de la carpeta después de resolver enlaces simbólicos. No hay listados de carpetas. `/files` y la página son de sólo lectura.
- **Lo que va sin token**: los binarios del firmware y las muestras de voz (ESP Web Tools y `<audio>` no mandan encabezados). Los binarios, en una ruta con una clave que sólo da la lista de versiones; `version.json` (changelog y commits del repo privado) no se sirve. El firmware de xiaozhi no lleva claves: las del server están en el `.env` del VPS, y el token del websocket lo da el OTA en cada encendido. La descarga del OTA de xiaozhi (`/xiaozhi/ota/download/<placa>_<versión>.bin`) sigue sin filtro: es de upstream y el aparato no manda encabezados al bajar.
- Encabezados: `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` y `X-Frame-Options: DENY` en todo, salvo `/face/` (la carita que la página muestra en un iframe propio), que va con `SAMEORIGIN`. La página lleva la `Content-Security-Policy` con la que se probó la interfaz: scripts propios (esptool-js va copiado en `studio/vendor`) y, de afuera, sólo `https://unpkg.com/esp-web-tools@10.4.0/dist/web/` (el plan B; la página tiene el token, así que no se deja cargar nada más de un CDN); en `/face/` además `style-src 'unsafe-inline'` y `frame-ancestors 'self'`. También `Cross-Origin-Opener-Policy: same-origin` y `Permissions-Policy: microphone=(self), camera=(), geolocation=(), payment=(), display-capture=()` (el micrófono, sólo para Hablar en la misma página; `test_studio_voice.py` controla que sea la misma que la de `tools/dev_server.mjs`); `/api` y `/files` llevan `default-src 'none'`. `Cache-Control: no-store` en `/api`. Los tipos de la página (`.js` como `text/javascript`, etc.) van fijos, sin depender del sistema.

## En el deploy

Ya está conectado en `deploy/` (ver [deploy/README.md](../../../deploy/README.md)):

- **Servicio `studio`** en `deploy/docker-compose.yml`: la misma imagen que `xiaozhi` (`clawdin-xiaozhi:local`), con `entrypoint: python -m clawdin.studio_api`, sólo las variables que usa (no recibe las claves de Anthropic ni de Groq), el disco de la imagen de sólo lectura, sin capacidades de Linux y con un healthcheck a `/api/health`.
- **Volúmenes compartidos**, montados en la misma ruta en los dos contenedores: `studio-data` en `data/studio` (el Studio escribe; xiaozhi lo monta de sólo lectura y el TTS lee la voz de `data/studio/settings.json`), `ota-bin` en `data/bin` (el Studio publica; el OTA de xiaozhi sirve) y `device-state` en `data/device` (xiaozhi escribe `status.json`; el Studio lo monta de sólo lectura). El Studio no ve el resto de `data/`, donde está `data/.config.yaml` con `CLAWDIN_AUTH_KEY`.
- **La página en la imagen**: `deploy/Dockerfile` copia `studio/index.html`, `favicon.svg`, `css/`, `js/`, `face/` y `vendor/` (esptool-js) a `/opt/clawdin/studio`, y `design/voz/muestras_preset` a `/opt/clawdin/design/voz/muestras_preset` (los defaults de `STUDIO_STATIC_DIR` y `STUDIO_SAMPLES_DIR`).
- **Caddy** (`deploy/Caddyfile`), todo en `CLAWDIN_DOMAIN`: `/xiaozhi/ota/download/*` sin filtro (`Ota::Upgrade` en `main/ota.cc` baja el firmware sin `Device-Id`), el resto de `/xiaozhi/` con el filtro de `Device-Id`, `/mcp/` 404 y todo lo demás al Studio.
- **`deploy/.env.example`**: `STUDIO_TOKEN=` (vacío, obligatorio), y `STUDIO_ORIGIN`, `STUDIO_EXPECTED_OTA_URL` y `STUDIO_TRUSTED_PROXIES` comentados.
- **El firmware**: la CI (`tools/ci/`) compila con `CONFIG_OTA_URL` (la variable `CLAWDIN_OTA_URL` del repo, que tiene que ser la URL de OTA de este Studio), con `PROJECT_VER` igual a la versión de `version.json`, y firmado.

Los tests de `server/tests/test_deploy_studio.py` controlan que estas piezas sigan encajando.

## Tests

Desde `D:\clawdin\server`:

```powershell
..\.venv\Scripts\python.exe -m pytest tests -k studio -p no:cacheprovider
```

| Archivo | Qué prueba |
|---|---|
| `test_studio_security.py` | Token en cada ruta de `/api`, tokens equivocados, comparación en tiempo constante, bloqueo por intentos fallidos y `X-Forwarded-For`, CORS y origen, rutas que intentan salir de la carpeta (con la línea de pedido cruda, sin que el cliente normalice), sin listados, extensiones, `/files` de sólo lectura. |
| `test_studio_settings.py` | Ida y vuelta, validación, escritura atómica con pedidos simultáneos, lectura inmediata de cada cambio, archivos rotos. |
| `test_studio_firmware.py` | Subir, listar, bajar (también con el manifiesto de ESP Web Tools, y que sin la clave de la ruta no se baje nada), imágenes de varios MB, validaciones (también la URL de OTA de `version.json` y de adentro de la app, y la app de la imagen completa igual a la del OTA), límites, versiones que no se pisan, elegir la versión del OTA y qué queda en `data/bin`. |
| `test_studio_ota.py` | El `OTAHandler` real de xiaozhi-server con la config de `config.example.yaml`: el pedido que manda el aparato recibe la versión elegida en el Studio, la baja por `/xiaozhi/ota/download/` y la compara como `ota.cc`. |
| `test_studio_voices.py` | Catálogo, muestras grabadas, muestras generadas con el efecto (Edge simulado) y cacheadas, un solo render a la vez, espera después de un error. |
| `test_studio_tts.py` | El proveedor de TTS real cambia de voz en una conexión abierta cuando se elige otra en el Studio. |
| `test_studio_contract.py` | La página real (`studio/`) servida por esta API: cada archivo que carga, con su tipo, y nada de `test/` ni `tools/`; la CSP igual a la que se probó en el navegador; la carita en un iframe propio; y el código de la página (en Node) contra esta API: entrar, elegir la voz, subir un build con los nombres de la CI, marcarlo para el OTA y bajar el manifiesto y los binarios como el instalador. |
| `test_deploy_studio.py` | `deploy/`: el servicio `studio`, los volúmenes que leen el TTS y el OTA, las rutas de Caddy, la imagen y `.dockerignore`. |

Las imágenes de firmware de los tests son falsas pero con el formato de ESP-IDF (`clawdin/studio_api/testing.py`).

`tools/ci/tests/test_studio_pipeline.py` sube por la página lo que arma la CI (`release_meta.py package`) y mira que llegue a `data/bin`.

## Qué no está probado

- Nada corrió en el VPS, en Docker ni detrás de Caddy (la CI valida la sintaxis del `Caddyfile` y del compose), y no hay un firmware real compilado: las imágenes son sintéticas. Que `merged-binary.bin` de un build real traiga la app idéntica a `xiaozhi.bin` (`contains_app`, ahora obligatorio) y que la URL de OTA quede en la app como texto terminado en cero están sin verificar con un build real (`release_meta.py` de la CI controla las dos cosas antes de publicar: si no, falla ahí).
- El server usa Python 3.10 y aiohttp 3.13; en la PC los tests corrieron con Python 3.12 y aiohttp 3.14. `tests.yml` tiene un job (`studio-python-3-10`) que corre los tests del Studio con las versiones de la imagen, pero todavía no corrió en GitHub.
- La generación de muestras con Edge TTS de verdad (los tests lo simulan).
- Que ESP Web Tools o esptool-js graben bien la imagen desde `/files/...` y que el aparato complete un OTA real.
