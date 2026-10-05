# Servidor de voz de Clawdin en un VPS

El aparato no piensa solo: manda la voz por WebSocket a un servidor, que la transcribe (Whisper en Groq u OpenAI), resuelve lo simple sin LLM (hora, timers, volumen, clima, "chau"), le pregunta el resto a Claude y contesta con la voz de robotito. Ese servidor es [xiaozhi-esp32-server](https://github.com/xinnan-tech/xiaozhi-esp32-server) 0.9.7 con los proveedores de Clawdin adentro.

Se despliega con Docker Compose, igual que upstream, más Caddy para el TLS.

```
                      Internet                         VPS (Docker)
 Clawdin ──wss://dominio/xiaozhi/v1/──▶ ┌────────┐    ┌───────────────────────────────┐
         ──https://dominio/xiaozhi/ota/▶│ Caddy  │───▶│ xiaozhi (8000 ws, 8003 http)   │──▶ Groq / OpenAI (ASR)
                                        │ :443   │    │  + clawdin (LLM, TTS, ASR,     │──▶ Anthropic (Claude)
                                        └────────┘    │    intents)                    │──▶ Edge TTS (voz)
                                     TLS, filtro por  └───────────────────────────────┘──▶ Open-Meteo (clima)
                                     Device-Id
```

## Qué hay acá

| Archivo | Para qué |
|---|---|
| `Dockerfile` | Parte de la imagen oficial `server_0.9.7`, instala `anthropic` y `pedalboard`, copia `server/clawdin` y aplica `install_into_server` (puentes + parche de intents). |
| `entrypoint.sh` | En cada arranque arma `data/.config.yaml` desde `server/config.example.yaml` y el `.env`, y verifica la instalación. |
| `docker-compose.yml` | Servicios `xiaozhi` (sin puertos publicados) y `caddy` (80/443). |
| `docker-compose.lan.yml` | Para probar en la red local sin dominio ni TLS. |
| `Caddyfile` | TLS automático, proxy de `/xiaozhi/v1/` y `/xiaozhi/ota/`, filtro por `Device-Id`. |
| `.env.example` | Todas las variables, con dónde sacar cada clave. |
| `requirements-clawdin.txt` | Lo que se agrega a la imagen. |

## Requisitos

- Un VPS Linux con Docker y el plugin Compose (`docker compose version`). La imagen de upstream trae torch y funasr: pesa varios GB. Con 2 GB de RAM y 20 GB de disco alcanza para un aparato (a verificar con el uso real).
- Un dominio o subdominio con un registro A (y AAAA si hay IPv6) apuntando a la IP del VPS. Si usás Cloudflare, dejalo en "DNS only" (nube gris) para que Caddy saque el certificado.
- Puertos 80 y 443 abiertos (80 lo usa Let's Encrypt para validar). Los 8000 y 8003 no se publican.
- Las claves: Anthropic (`ANTHROPIC_API_KEY`) y Groq (`GROQ_API_KEY`) u OpenAI (`OPENAI_API_KEY`).

## Paso a paso

```bash
# 1. Código
git clone <tu repo de clawdin> clawdin      # o copiá la carpeta (sin .venv, build ni third_party)
cd clawdin/deploy

# 2. Variables
cp .env.example .env
openssl rand -hex 32                          # pegalo en CLAWDIN_AUTH_KEY
nano .env                                     # dominio y claves
chmod 600 .env

# 3. Arrancar
docker compose up -d --build
docker compose logs -f xiaozhi                # tiene que listar ASR/LLM/TTS de Clawdin y "Websocket地址是"
```

Si falta una clave, el contenedor se detiene antes de arrancar el server y el log dice cuál (por ejemplo `ERROR: falta la clave de Anthropic: definí ANTHROPIC_API_KEY (console.anthropic.com)`).

Para probar desde afuera (los pedidos sin `Device-Id` reciben 404 a propósito):

```bash
curl -s -X POST https://clawdin.example.com/xiaozhi/ota/ \
  -H "Device-Id: aa:bb:cc:dd:ee:ff" -H "Client-Id: prueba" -H "Content-Type: application/json" -d '{}'
# -> {"server_time": {..., "timezone_offset": -180}, "websocket": {"url": "wss://clawdin.example.com/xiaozhi/v1/", "token": "..."}}
```

### 4. Atar el aparato al server

En el firmware, la URL de OTA tiene que ser `https://<tu dominio>/xiaozhi/ota/`:

- al compilar: `idf.py menuconfig` → *Xiaozhi Assistant* → *Default OTA URL*, o agregá `"CONFIG_OTA_URL=\"https://<tu dominio>/xiaozhi/ota/\""` al `sdkconfig_append` de `firmware/clawdin/boards/clawdin-amoled-1.75/config.json` en tu copia;
- o, si tu versión de la página de configuración WiFi del aparato tiene la opción avanzada de OTA, desde ahí (a verificar con la placa).

El OTA le devuelve al aparato la URL `wss://` y un token firmado con `CLAWDIN_AUTH_KEY`.

### 5. Cerrar el server a tu aparato

Al encenderlo por primera vez, buscá su MAC en el log:

```bash
docker compose logs xiaozhi | grep "OTA请求设备ID"
```

Ponela en `CLAWDIN_DEVICE_ID` del `.env` (minúsculas, con `:`) y `docker compose up -d`. Desde ahí Caddy contesta 404 a cualquier pedido que no traiga ese `Device-Id`. Sin esto, cualquiera que adivine tu dominio podría hablar con Claude con tu clave: el token del OTA se lo da a cualquier aparato que lo pida. Para más de un aparato, agregá otra línea `header Device-Id <mac>` dentro del bloque `not` del `Caddyfile`.

## Operación

| Qué | Cómo |
|---|---|
| Ver logs | `docker compose logs -f xiaozhi` (y `caddy`) |
| Cambiar la voz | `CLAWDIN_TTS_PRESET=pompita_elena` en `.env`, después `docker compose up -d` |
| Cambiar de ASR | `CLAWDIN_ASR=ClawdinASROpenAI` y `OPENAI_API_KEY` en `.env` |
| Actualizar Clawdin | `git pull && docker compose up -d --build` |
| Ver la config generada | `docker compose exec xiaozhi cat data/.config.yaml`. Las claves de las APIs quedan como `${VARIABLE}` (se leen del entorno), pero `CLAWDIN_AUTH_KEY` está escrita: no la compartas |
| Plantilla propia | copiá `server/config.example.yaml` a `deploy/config.yaml`, descomentá el volumen en `docker-compose.yml` y poné `CLAWDIN_CONFIG_TEMPLATE=/opt/clawdin/config.custom.yaml` |
| Actualizar upstream | no lo hagas a ciegas: el parche de intents y los tests son contra 0.9.7. Cambiá `XIAOZHI_IMAGE`, corré `tools/run_tests` con el `third_party` nuevo y recién ahí reconstruí |

## Probar en la red local (sin dominio)

```bash
# deploy/.env
CLAWDIN_DOMAIN=localhost
CLAWDIN_WEBSOCKET_URL=ws://192.168.1.50:8000/xiaozhi/v1/     # la IP de la máquina con Docker

docker compose -f docker-compose.yml -f docker-compose.lan.yml up -d --build xiaozhi
```

URL de OTA para el firmware: `http://192.168.1.50:8003/xiaozhi/ota/`. Sin TLS y sin filtro por aparato: sólo en tu red.

## TLS con nginx en vez de Caddy

Si el VPS ya tiene nginx, publicá los puertos del servicio `xiaozhi` sólo en `127.0.0.1` (`"127.0.0.1:8000:8000"` y `"127.0.0.1:8003:8003"`), sacá el servicio `caddy`, y usá algo así (certificado con certbot):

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

    if ($clawdin_ok = 0) { return 404; }

    location /xiaozhi/v1/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header X-Real-IP $remote_addr;
        proxy_read_timeout 3600s;      # la conversación puede quedar abierta
        proxy_send_timeout 3600s;
    }
    location /xiaozhi/ota/ {
        proxy_pass http://127.0.0.1:8003;
        proxy_set_header X-Real-IP $remote_addr;
    }
    location / { return 404; }
}
```

nginx no acepta guiones bajos en nombres de encabezado por defecto, pero `Device-Id` lleva guion medio, así que `$http_device_id` funciona sin cambiar `underscores_in_headers`.

## Sin Docker (systemd)

1. Python 3.10 y `ffmpeg`, `libopus0`, `tzdata` del sistema.
2. `git clone --branch v0.9.7 https://github.com/xinnan-tech/xiaozhi-esp32-server` y, en `main/xiaozhi-server`, un venv con `pip install -r requirements.txt` y `pip install -r <clawdin>/deploy/requirements-clawdin.txt -c requirements.txt`.
3. `PYTHONPATH=<clawdin>/server python -m clawdin.deploy.install_into_server <xiaozhi-server>`.
4. Una unidad de systemd con `WorkingDirectory=<xiaozhi-server>`, `EnvironmentFile=<clawdin>/deploy/.env`, `Environment=PYTHONPATH=<clawdin>/server TZ=America/Argentina/Buenos_Aires CLAWDIN_PROMPT_TEMPLATE=<clawdin>/server/clawdin/llm/prompt_template.txt`, `ExecStartPre=<venv>/bin/python -m clawdin.deploy.render_config --template <clawdin>/server/config.example.yaml --output <xiaozhi-server>/data/.config.yaml` y `ExecStart=<venv>/bin/python app.py`.
5. Caddy o nginx delante, como arriba.

## Qué no está probado

Nada de esta carpeta se ejecutó: en la máquina de desarrollo no hay Docker, Caddy ni un VPS. Lo que sí se probó (en `server/tests/test_integration_wiring.py` y `test_deploy_*.py`):

- que `config.example.yaml` + `render_config` dan una config que el `load_config` real del server lee, y que su `initialize_modules` real arma nuestros proveedores de LLM, TTS y ASR más `function_call` y `nomem`;
- el instalador sobre una copia del árbol de 0.9.7 (puentes, parche, idempotencia, CRLF);
- que el `Dockerfile` copia rutas que existen, que la imagen fijada es la versión probada, que el `entrypoint.sh` es `sh` con LF, y que todas las variables están en `.env.example`.

A verificar en el VPS: que exista la etiqueta `ghcr.io/xinnan-tech/xiaozhi-esp32-server:server_0.9.7` (el workflow de upstream la publica así para cada tag `v*`), que `pip` resuelva `anthropic==1.11.0` y `pedalboard==0.9.25` con las versiones fijadas de upstream (numpy 1.26.4 en Python 3.10), la sintaxis del `Caddyfile`, el certificado, el filtro por `Device-Id`, la latencia de Edge TTS y de Groq desde el VPS, y el consumo de RAM.
