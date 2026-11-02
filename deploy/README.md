# Servidor de voz y Clawdin Studio en un VPS

El aparato no piensa solo: manda la voz por WebSocket a un servidor, que la transcribe (Whisper en Groq u OpenAI), resuelve lo simple sin LLM (hora, timers, volumen, clima, "chau"), le pregunta el resto a Claude y contesta con la voz de robotito. Ese servidor es [xiaozhi-esp32-server](https://github.com/xinnan-tech/xiaozhi-esp32-server) 0.9.7 con los proveedores de Clawdin adentro.

En el mismo VPS y el mismo dominio corre **Clawdin Studio**, la página para instalar el firmware por USB, publicar actualizaciones por OTA, elegir la voz y charlar con Clawdin desde el navegador ([Hablar](../docs/hablar.md); ver el [README del repo](../README.md#clawdin-studio)). Para Hablar, el Studio entra a xiaozhi por la red interna de Docker (`http://xiaozhi:8003` para el token y `ws://xiaozhi:8000` para la charla).

Se despliega con Docker Compose, igual que upstream, más Caddy para el TLS.

```
                       Internet                                    VPS (Docker)
 Clawdin ── wss://dominio/xiaozhi/v1/ ────────────▶ ┌─────────┐    ┌──────────────────────────────┐
         ── https://dominio/xiaozhi/ota/ ─────────▶ │  Caddy  │───▶│ xiaozhi (8000 ws, 8003 http) │──▶ Groq / OpenAI (ASR)
         ◀── https://dominio/xiaozhi/ota/download/  │  :443   │    │  + clawdin (LLM, TTS, ASR,   │──▶ Anthropic (Claude)
                                                    │         │    │    intents)                  │──▶ Edge TTS (voz)
 navegador ── https://dominio/ ───────────────────▶ │         │───▶│ studio (8080): página, /api, │──▶ Open-Meteo (clima)
                                                    └─────────┘    │   /files, /api/voice/ws ─────┼─▶ xiaozhi (Hablar,
                                                     TLS y         └──────────────────────────────┘   red interna)
                                                     Device-Id      volúmenes compartidos:
                                                     en /xiaozhi    studio-data (ajustes, firmware)
                                                                    ota-bin (la versión del OTA)
                                                                    device-state (cómo está Clawdin)
```

## Qué hay acá

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Parte de la imagen oficial `server_0.9.7`, instala `anthropic` y `pedalboard`, copia `server/clawdin`, la página del Studio (`studio/`) y las muestras de voz, y aplica `install_into_server` (puentes + parches de intents y de `helloHandle.py` y `http_server.py` para los ajustes del aparato). La misma imagen corre el server de voz y el Studio. |
| `entrypoint.sh` | En cada arranque del server de voz arma `data/.config.yaml` desde `server/config.example.yaml` y el `.env`, y verifica la instalación. El Studio no lo usa. |
| `docker-compose.yml` | Servicios `xiaozhi` y `studio` (sin puertos publicados) y `caddy` (80/443). |
| `docker-compose.lan.yml` | Para probar en la red local sin dominio ni TLS. |
| `Caddyfile` | TLS automático; `/xiaozhi/` al server de voz con filtro por `Device-Id` (salvo la descarga del OTA) y todo lo demás al Studio. |
| `.env.example` | Todas las variables, con dónde sacar cada clave. |
| `requirements-clawdin.txt` | Lo que se agrega a la imagen. |

## Requisitos

- Un VPS Linux con Docker y el plugin Compose (`docker compose version`). La imagen de upstream trae torch y funasr: pesa varios GB. Con 2 GB de RAM y 20 GB de disco alcanza para un aparato (a verificar con el uso real).
- Un dominio o subdominio con un registro A (y AAAA si hay IPv6) apuntando a la IP del VPS. El server de voz y el Studio van por el mismo, así que alcanza con uno. Si usás Cloudflare, dejalo en "DNS only" (nube gris) para que Caddy saque el certificado.
- Puertos 80 y 443 abiertos (80 lo usa Let's Encrypt para validar). Los 8000, 8003 y 8080 no se publican.
- Las claves: Anthropic (`ANTHROPIC_API_KEY`) y Groq (`GROQ_API_KEY`) u OpenAI (`OPENAI_API_KEY`).

## Paso a paso

```bash
# 1. Código
git clone <tu repo de clawdin> clawdin      # o copiá la carpeta (sin .venv, build ni third_party)
cd clawdin/deploy

# 2. Variables
cp .env.example .env
openssl rand -hex 32                          # pegalo en CLAWDIN_AUTH_KEY
openssl rand -hex 32                          # otro distinto, en STUDIO_TOKEN (es la contraseña del Studio)
nano .env                                     # dominio y claves
chmod 600 .env

# 3. Arrancar
docker compose up -d --build
docker compose ps                             # studio tiene que quedar "healthy"
docker compose logs -f xiaozhi studio         # xiaozhi: ASR/LLM/TTS de Clawdin y "Websocket地址是"; studio: "datos en ..."
```

Si falta una clave, el contenedor del server de voz se detiene antes de arrancar y el log dice cuál (por ejemplo `ERROR: falta la clave de Anthropic: definí ANTHROPIC_API_KEY (console.anthropic.com)`). Si falta `STUDIO_TOKEN` o `CLAWDIN_DOMAIN`, `docker compose` ni arranca y dice cuál.

Para probar desde afuera:

```bash
# El Studio (sin token)
curl -s https://clawdin.example.com/api/health
# -> {"status": "ok", "service": "clawdin-studio", "api_version": "1.0.0"}

# El server de voz (los pedidos sin Device-Id reciben 404 a propósito)
curl -s -X POST https://clawdin.example.com/xiaozhi/ota/ \
  -H "Device-Id: aa:bb:cc:dd:ee:ff" -H "Client-Id: prueba" -H "Content-Type: application/json" -d '{}'
# -> {"server_time": {..., "timezone_offset": -180}, "firmware": {...}, "websocket": {"url": "wss://clawdin.example.com/xiaozhi/v1/", "token": "..."}}
```

### 4. Clawdin Studio

Abrí `https://<tu dominio>/` en Chrome o Edge y entrá con `STUDIO_TOKEN`. Desde ahí se sube el firmware que compila GitHub Actions, se instala por USB la primera vez y se eligen la versión del OTA y la voz. El paso a paso de la primera instalación está en el [README del repo](../README.md#la-primera-instalación-por-usb).

- El token es lo único que protege subir firmware, cambiar la voz y charlar con Clawdin desde el navegador (sección Hablar, que gasta las claves de Groq u OpenAI y de Anthropic; `STUDIO_VOICE_WS_URL=none` la apaga): largo (32 caracteres o más), sólo en el `.env` y en tu gestor de contraseñas. Para cambiarlo, editá el `.env` y `docker compose up -d studio`.
- 10 intentos con un token equivocado en 10 minutos bloquean esa IP hasta 10 minutos. El Studio ve la IP real: Caddy le pasa `X-Forwarded-For` y el Studio sólo se lo cree a las redes de Docker (`STUDIO_TRUSTED_PROXIES` en `docker-compose.yml`; ahí sólo Caddy llega al Studio). Fuera de Docker, el default es sólo loopback.
- Sin token se ven la página, `/api/health`, las muestras de voz y los binarios del firmware, pero éstos en una ruta con una clave que sólo da la lista de versiones (con token). El firmware no lleva claves: las del server están en este `.env`.
- El Studio sólo acepta firmware compilado para preguntarle a `https://<CLAWDIN_DOMAIN>/xiaozhi/ota/` (o a `STUDIO_EXPECTED_OTA_URL`, si la definís): tiene que ser la misma URL que la variable `CLAWDIN_OTA_URL` del repo en GitHub.

### 5. Atar el aparato al server

El firmware tiene que preguntar a `https://<tu dominio>/xiaozhi/ota/`. Con la compilación en GitHub Actions, eso es la variable del repo `CLAWDIN_OTA_URL`, junto con el secret `CLAWDIN_SIGNING_KEY` para firmar la app (ver [tools/ci/README.md](../tools/ci/README.md)): cargalos antes del primer build; sin ellos no compila.

Si compilás a mano: `bash tools/ci/overlay.sh --ota-url https://<tu dominio>/xiaozhi/ota/ --signing-key <clave.pem> ...` (lo mismo que hace la CI), o `idf.py menuconfig` → *Xiaozhi Assistant* → *Default OTA URL*. Para subirlo al Studio, el `version.json` tiene que decir esa URL en `ota_url`. Algunas versiones de la página de configuración WiFi del aparato también dejan cambiar la URL (a verificar con la placa).

El OTA le devuelve al aparato la URL `wss://` y un token firmado con `CLAWDIN_AUTH_KEY` y, si en el Studio hay una versión más nueva marcada para el OTA, la URL para bajarla.

### 6. Cerrar el server a tu aparato

La MAC de tu Clawdin aparece en el Studio al terminar de instalar por USB, y también en el log al encenderlo:

```bash
docker compose logs xiaozhi | grep "OTA请求设备ID"
```

Ponela en `CLAWDIN_DEVICE_ID` del `.env` (minúsculas, con `:`) y `docker compose up -d`. Desde ahí Caddy contesta 404 a cualquier pedido a `/xiaozhi/` que no traiga ese `Device-Id`. Sin esto, cualquiera que adivine tu dominio podría hablar con Claude con tu clave: el token del OTA se lo da a cualquier aparato que lo pida. Para más de un aparato, agregá otra línea `header Device-Id <mac>` dentro del bloque `not` del `Caddyfile`.

La única excepción es `/xiaozhi/ota/download/`: el firmware de xiaozhi (`Ota::Upgrade` en `main/ota.cc`) baja la actualización sin mandar `Device-Id`, así que esa ruta no se puede filtrar. Sólo sirve el `.bin` que el Studio publicó para el OTA (`<placa>_<versión>.bin`).

## Cómo se reparten los datos

| Volumen | Dónde se monta | Qué tiene |
|---|---|---|
| `xiaozhi-data` | `data/` en xiaozhi | `data/.config.yaml` (con `CLAWDIN_AUTH_KEY`, se arma en cada arranque) y lo que guarde el server. El Studio no lo monta. |
| `studio-data` | `data/studio/` en los dos (en xiaozhi, de sólo lectura) | `settings.json` (la voz elegida, que el TTS lee en cada frase; la personalidad, que el LLM lee en cada respuesta; y lo pedido para el aparato, que se aplica cuando Clawdin se conecta, con las contraseñas WiFi hasta que las toma), el firmware subido (`firmware/<versión>/`) y el cache de muestras. |
| `ota-bin` | `data/bin/` en los dos (en xiaozhi, de sólo lectura) | `<placa>_<versión>.bin` (por ejemplo `clawdin-amoled-1.75_0.2.0.bin`): la versión que ofrece el OTA. La escribe el Studio. |
| `device-state` | `data/device/` en los dos (en el Studio, de sólo lectura) | `status.json`: lo que contó Clawdin la última vez que se conectó (versión, batería, volumen, brillo, redes, cuándo) y qué cambios del Studio ya aplicó. Lo escribe xiaozhi (`clawdin.device_sync`). |
| `xiaozhi-tmp` | `tmp/` en xiaozhi | Logs del server de voz (`tmp/server.log`). |
| `caddy-data`, `caddy-config` | Caddy | Certificados. |

Para guardar una copia de lo del Studio: `docker run --rm -v clawdin_studio-data:/d -v "$PWD":/out alpine tar czf /out/studio-data.tgz -C /d .`

## Operación

| Qué | Cómo |
|---|---|
| Ver logs | `docker compose logs -f xiaozhi` (y `studio`, `caddy`) |
| Cambiar la voz | En el Studio, sección *Voz* (vale desde la frase siguiente). `CLAWDIN_TTS_PRESET` del `.env` es la que se usa mientras no elijas una ahí. |
| Publicar firmware nuevo | En el Studio, *Actualizaciones*: subir el .zip de GitHub Actions y *Usar para el OTA*. Clawdin la baja al prenderse. |
| Ajustes del aparato | En el Studio, *Personalidad y horarios*, *Dispositivo* y *Redes WiFi*. Si Clawdin está en línea (su firmware le pregunta al server cada ~25 s por `/xiaozhi/clawdin/sync`), le llega en unos segundos; si no, la próxima vez que se conecte. `docker compose logs xiaozhi \| grep device_sync` muestra qué le mandó y qué aplicó. |
| Cambiar de ASR | `CLAWDIN_ASR=ClawdinASROpenAI` y `OPENAI_API_KEY` en `.env` |
| Actualizar Clawdin | `git pull && docker compose up -d --build` |
| Ver la config generada | `docker compose exec xiaozhi cat data/.config.yaml`. Las claves de las APIs quedan como `${VARIABLE}` (se leen del entorno), pero `CLAWDIN_AUTH_KEY` está escrita: no la compartas |
| Plantilla propia | copiá `server/config.example.yaml` a `deploy/config.yaml`, descomentá el volumen en `docker-compose.yml` y poné `CLAWDIN_CONFIG_TEMPLATE=/opt/clawdin/config.custom.yaml` |
| Actualizar upstream | no lo hagas a ciegas: el parche de intents y los tests son contra 0.9.7. Cambiá `XIAOZHI_IMAGE`, corré `tools/run_tests` con el `third_party` nuevo y recién ahí reconstruí |

## Probar en la red local (sin dominio)

```bash
# deploy/.env
CLAWDIN_DOMAIN=localhost
CLAWDIN_WEBSOCKET_URL=ws://192.168.1.50:8000/xiaozhi/v1/            # la IP de la máquina con Docker
CLAWDIN_VISION_URL=http://192.168.1.50:8003/mcp/vision/explain       # para que el OTA arme bien la URL de descarga
STUDIO_TOKEN=<openssl rand -hex 32>

docker compose -f docker-compose.yml -f docker-compose.lan.yml up -d --build xiaozhi studio
```

URL de OTA para el firmware: `http://192.168.1.50:8003/xiaozhi/ota/` (el Studio la saca de `CLAWDIN_VISION_URL` y sólo acepta firmware con esa). En GitHub: la variable `CLAWDIN_OTA_URL` con esa URL y `CLAWDIN_OTA_ALLOW_HTTP=true` (sólo vale para compilaciones de `main`, nunca para un tag); a mano, `overlay.sh --allow-http`. El Studio queda en `http://192.168.1.50:8080/`; sin HTTPS, el navegador sólo deja usar el USB y el micrófono (Hablar) desde `http://localhost:8080/` en esa misma máquina. Sin TLS y sin filtro por aparato: sólo en tu red. Acá el Studio no le cree `X-Forwarded-For` a nadie (`docker-compose.lan.yml` pone `STUDIO_TRUSTED_PROXIES=none`): los navegadores llegan directo.

## TLS con nginx en vez de Caddy

Si el VPS ya tiene nginx, publicá los puertos de `xiaozhi` y `studio` sólo en `127.0.0.1` (`"127.0.0.1:8000:8000"`, `"127.0.0.1:8003:8003"` y `"127.0.0.1:8080:8080"`), sacá el servicio `caddy` y usá algo así (certificado con certbot):

```nginx
map $http_device_id $clawdin_ok {
    default            0;
    "aa:bb:cc:dd:ee:ff" 1;          # la MAC de tu Clawdin
}

server {
    listen 443 ssl http2;
    server_name clawdin.example.com;
    ssl_certificate     /etc/letsencrypt/live/clawdin.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/clawdin.example.com/privkey.pem;
    add_header Strict-Transport-Security "max-age=31536000" always;
    client_max_body_size 32m;          # subidas de firmware al Studio

    # La descarga del OTA: el firmware no manda Device-Id.
    location /xiaozhi/ota/download/ {
        proxy_pass http://127.0.0.1:8003;
    }
    location /xiaozhi/v1/ {
        if ($clawdin_ok = 0) { return 404; }
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 3600s;      # la conversación puede quedar abierta
        proxy_send_timeout 3600s;
    }
    location /xiaozhi/ota/ {
        if ($clawdin_ok = 0) { return 404; }
        proxy_pass http://127.0.0.1:8003;
        proxy_set_header X-Real-IP $remote_addr;
    }
    # El long-poll de la placa (lo del Studio al toque): el server lo tiene hasta 30 s.
    location /xiaozhi/clawdin/ {
        if ($clawdin_ok = 0) { return 404; }
        proxy_pass http://127.0.0.1:8003;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_read_timeout 90s;
    }
    location /xiaozhi/ { return 404; }
    location /mcp/ { return 404; }
    # Hablar (docs/hablar.md): un WebSocket al Studio. Sin el Upgrade, el Studio
    # recibe un GET común y contesta 400. Los timeouts pasan los 3600 s que
    # puede durar una charla (STUDIO_VOICE_MAX_SECONDS).
    location = /api/voice/ws {
        proxy_pass http://127.0.0.1:8080;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_read_timeout 3700s;
        proxy_send_timeout 3700s;
    }
    # Todo lo demás: Clawdin Studio.
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
    }
}
```

nginx no acepta guiones bajos en nombres de encabezado por defecto, pero `Device-Id` lleva guion medio, así que `$http_device_id` funciona sin cambiar `underscores_in_headers`. Con Docker, el pedido de nginx le llega al Studio desde la red de Docker, a la que `docker-compose.yml` le cree el `X-Forwarded-For` (`STUDIO_TRUSTED_PROXIES`); sin Docker, desde `127.0.0.1`, que está por defecto.

## Sin Docker (systemd)

1. Python 3.10 y `ffmpeg`, `libopus0`, `tzdata` del sistema.
2. `git clone --branch v0.9.7 https://github.com/xinnan-tech/xiaozhi-esp32-server` y, en `main/xiaozhi-server`, un venv con `pip install -r requirements.txt` y `pip install -r <clawdin>/deploy/requirements-clawdin.txt -c requirements.txt`.
3. `PYTHONPATH=<clawdin>/server python -m clawdin.deploy.install_into_server <xiaozhi-server>` (puentes y los parches: intents, `helloHandle.py` y `http_server.py`).
4. Una unidad de systemd con `WorkingDirectory=<xiaozhi-server>`, `EnvironmentFile=<clawdin>/deploy/.env`, `Environment=PYTHONPATH=<clawdin>/server TZ=America/Argentina/Buenos_Aires CLAWDIN_PROMPT_TEMPLATE=<clawdin>/server/clawdin/llm/prompt_template.txt`, `ExecStartPre=<venv>/bin/python -m clawdin.deploy.render_config --template <clawdin>/server/config.example.yaml --output <xiaozhi-server>/data/.config.yaml` y `ExecStart=<venv>/bin/python app.py`.
5. Otra unidad para el Studio, con el mismo venv y `WorkingDirectory=<xiaozhi-server>`: `Environment=PYTHONPATH=<clawdin>/server STUDIO_DATA_DIR=<xiaozhi-server>/data/studio STUDIO_HOST=127.0.0.1`, un `EnvironmentFile=` con sólo `STUDIO_TOKEN` y `CLAWDIN_DOMAIN`, y `ExecStart=<venv>/bin/python -m clawdin.studio_api`. Para Hablar, sumale al `Environment=` `STUDIO_VOICE_WS_URL=ws://127.0.0.1:8000/xiaozhi/v1/ STUDIO_VOICE_OTA_URL=http://127.0.0.1:8003/xiaozhi/ota/` (sin Docker no hay un `xiaozhi` que resuelva). Sirve la página desde `<clawdin>/studio` y las muestras desde `<clawdin>/design/voz/muestras_preset`.
6. Caddy o nginx delante, como arriba.

## Qué no está probado

Nada de esta carpeta se ejecutó: en la máquina de desarrollo no hay Docker, Caddy ni un VPS. Lo que sí se probó:

- En `server/tests/test_integration_wiring.py` y `test_deploy_*.py`: que `config.example.yaml` + `render_config` dan una config que el `load_config` real del server lee y que su `initialize_modules` real arma nuestros proveedores; el instalador sobre una copia del árbol de 0.9.7; que el `Dockerfile` copia rutas que existen y que `.dockerignore` no las deja afuera; que la página y las muestras quedan donde la API las busca; que el Studio y xiaozhi montan los mismos volúmenes en las rutas que leen el TTS (`data/studio/settings.json`) y el OTA (`data/bin`); las rutas del `Caddyfile` (descarga sin filtro, filtro antes del proxy, el resto al Studio); y que todas las variables están en `.env.example`.
- En `server/tests/test_studio_ota.py`: el `OTAHandler` real de xiaozhi-server ofrece la versión elegida en el Studio y la sirve por `/xiaozhi/ota/download/`.
- En GitHub Actions (`tests.yml`, job "Configuración del deploy"): `docker compose config` y `caddy validate` con la imagen `caddy:2`. Todavía no corrió nunca.
- Hablar: el puente del Studio contra los `AuthManager` y `_handle_auth` reales de xiaozhi y un xiaozhi falso (`server/tests/test_studio_voice.py`), nunca contra un xiaozhi andando ni detrás de Caddy o nginx ([docs/hablar.md](../docs/hablar.md#probar-con-la-placa)).

A verificar en el VPS: que exista la etiqueta `ghcr.io/xinnan-tech/xiaozhi-esp32-server:server_0.9.7` (el workflow de upstream la publica así para cada tag `v*`); que `pip` resuelva `anthropic==1.11.0` y `pedalboard==0.9.24` con las versiones fijadas de upstream (numpy 1.26.4 en Python 3.10); que la API del Studio arranque con Python 3.10 y aiohttp 3.13 de la imagen (el `Dockerfile` la importa al construirse; el job "API del Studio con Python 3.10 y aiohttp 3.13" de `tests.yml` tiene que pasar antes de desplegar Hablar, que localmente sólo se probó con aiohttp 3.14); que los volúmenes anidados (`data/studio`, `data/bin` y `data/device` dentro de `data/`) se monten bien y que el Studio pueda leer `data/device/status.json` que escribe xiaozhi; que el Studio ande con el disco de sólo lectura y sin capacidades; el certificado; el filtro por `Device-Id`; la latencia de Edge TTS y de Groq desde el VPS; y el consumo de RAM.
