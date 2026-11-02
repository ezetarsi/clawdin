# Clawdin Studio

La página web para manejar a Clawdin desde el navegador. La sirve el VPS en `https://<tu dominio>/`, desde la API del Studio (`server/clawdin/studio_api`, servicio `studio` de `deploy/docker-compose.yml`). No hay app de escritorio ni paso de build: es HTML, CSS y módulos de JavaScript tal cual, sin framework.

| Sección | Qué hace | Estado |
|---|---|---|
| Inicio | La carita animada (el mockup de `design/mockup`), el estado del servidor, del OTA y de la voz, y atajos. | v1 |
| Firmware | Instala el firmware por USB desde Chrome o Edge (Web Serial + esptool-js): elegís la versión, conecta, graba, verifica con MD5 y reinicia. Explica el modo descarga con BOOT si la placa no entra sola. Plan B: ESP Web Tools. | v1 |
| Consola | Monitor serie a 115200 (o más), con pausa, limpiar, guardar en .txt, hora por línea y reinicio de la placa. **Mandar a la placa**: la línea que configura el relay de Claude Code ([docs/relay.md](../docs/relay.md)), tapada y oculta también en el eco. | v1 |
| Actualizaciones | Las versiones publicadas con su changelog, cuál es el destino del OTA, marcar otra, y subir un build nuevo (el .zip de GitHub Actions o los tres archivos sueltos). | v1 |
| Voz | Escuchar la muestra de cada preset y elegir la activa (por defecto `timido_tomas`). | v1 |
| Hablar | Charlar con Clawdin sin la placa: mantener apretado para hablar, la respuesta con su voz, la transcripción y la carita reaccionando. Ver [docs/hablar.md](../docs/hablar.md). | v1 |
| Personalidad y horarios | Cómo es Clawdin (como siempre, más tierno, más gracioso o más serio) y cuánto habla: vale desde su próxima respuesta. Modo oficina o drama y el horario de noche (de fábrica, de 23 a 8): se aplican la próxima vez que se conecta. Los recordatorios y pomodoros con horario fijo figuran como "Todavía no" (el firmware no tiene alarmas). | v2 |
| Dispositivo | Lo que contó Clawdin la última vez que se conectó (cuándo, versión del firmware, batería, volumen, brillo, red y zona horaria), brillo y volumen, su nombre en el Studio y reiniciarlo. | v2 |
| Redes WiFi | Las redes guardadas y cuál usa; agregar una (con contraseña) o borrar otra sin entrar al modo configuración. | v2 |

**Cómo le llega a Clawdin**: el Studio guarda lo pedido en el servidor y xiaozhi-server se lo pasa (`server/clawdin/device_sync`). Si Clawdin está **en línea** (su firmware le preguntó al servidor hace menos de 40 s), le llega en unos segundos: las páginas lo dicen arriba en verde, marcan "Llegando a Clawdin…" lo que está en camino y vuelven a preguntar cada 2,5 s hasta ver cómo quedó (cada 10 s si no hay nada en camino). Si no, se aplica **la próxima vez que se conecte** ("Hola Clawdin" o BOOT): lo dicen arriba, con la última vez que se conectó, y marcan "Se aplica cuando se conecte".

Se entra con el token del Studio: queda en `sessionStorage` (se borra al cerrar la pestaña) y viaja como `Authorization: Bearer` sólo a `/api`. Si la API contesta 401, el Studio borra el token y vuelve a pedirlo.

## Archivos

```
studio/
  index.html            la página (sin scripts ni estilos inline)
  favicon.svg           Clawd en píxeles
  css/studio.css        estilos (oscuro por defecto, tema claro opcional)
  css/hablar.css        estilos de la sección Hablar
  js/
    main.js             arranque
    app.js              entrada con token, barra, menú, rutas (#/firmware, #/voz...)
    api.js              cliente de la API (contrato abajo)
    auth.js             token en sessionStorage
    router.js           rutas por hash
    dom.js              html`` que escapa todo, patch() que respeta el foco
    format.js           versiones (como las compara xiaozhi), tamaños, fechas, changelog
    pixel.js            logo e íconos hechos con rectángulos SVG
    ui.js               avisos, diálogo de confirmación, la carita en un iframe
    serial.js           soporte de Web Serial, monitor de la consola, "hub" del puerto
    flasher.js          instalador con esptool-js (la copia de vendor/, mismo origen)
    esp-image.js        lee encabezados de imágenes de ESP-IDF (chip, versión de la app)
    build-files.js      clasifica y valida los archivos de un build antes de subirlo
    zip.js, md5.js      .zip sin bibliotecas y MD5 para verificar lo grabado
    talk.js             Hablar: micrófono, Opus (WebCodecs), WebSocket, cola de audio, estados y cara
    talk-worklet.js     AudioWorklet que pasa las muestras del micrófono a talk.js
    sections/*.js       una por sección (device-common.js: lo que comparten Personalidad, Dispositivo y Redes WiFi)
  face/
    index.html, face.js generados desde design/mockup (no editar a mano)
    face.css, preview.js modo compacto, puente postMessage con el Studio y modo quieto (movimiento reducido)
  vendor/
    esptool-js-0.6.1/bundle.js  esptool-js tal cual (SHA-256 fijado; ver vendor/README.md)
  tools/
    sync_face.mjs       vuelve a copiar la cara desde design/mockup
    dev_server.mjs      servidor de desarrollo con una API de mentira
    dev_voice.mjs       el ticket y el WebSocket de mentira de Hablar (textos, sin audio)
  test/*.test.mjs       tests de Node
```

Para publicar hacen falta `index.html`, `favicon.svg`, `css/`, `js/`, `face/` y `vendor/`. `tools/`, `test/`, `package.json` y este README no hace falta servirlos.

## Contrato con la API

Base `/api` (se cambia en `index.html`, `<meta name="clawdin-api-base">`). Todo es JSON y todo pide `Authorization: Bearer <token>`, menos `GET /api/health`.

| Pedido | Qué espera el Studio |
|---|---|
| `GET /api/health` | 200 si el servidor anda. Muestra `version` o, si no viene, `api_version` (la API del Studio manda `{"status": "ok", "service": "clawdin-studio", "api_version": "1.0.0"}`). |
| `GET /api/settings` | Un objeto, por ejemplo `{"voice_preset": "wall_e_3", "personality": {"tone": "tierno", "talk": "poco"}, "device_name": "Clawdin", ...}`. Sin `voice_preset` se toma `timido_tomas` como activa. Si trae `voice_preset_source` distinto de `"studio"`, la voz se muestra "por defecto". También sirve para validar el token al entrar (200 o 401). |
| `PUT /api/settings` | El Studio manda **el objeto completo** que recibió en el GET, con lo que cambió (`voice_preset`, `personality` o `device_name`): así un PUT que reemplaza no borra otros ajustes. Si la respuesta trae `voice_preset`, se toma como la configuración nueva; si trae `message`, se muestra. |
| `GET /api/device` | El aparato: `{online, last_poll, last_seen, device_id, firmware_version, battery: {level, charging}, timezone_offset, settings, reported, pending, errors, missing_tools, wifi: {current, signal, saved, pending: [{id, op, ssid}]}, limits}`. `settings` es lo que va a tener (lo pedido si está pendiente; si no, lo que contó) y `reported`, lo que contó la última vez que se conectó; las dos con `volume`, `brightness`, `drama_mode` y `night: {enabled, start, end}`. `pending` lista lo que espera a la próxima conexión (`volume`, `night`, `reboot`...). Nunca trae contraseñas. Lo normaliza `normalizeDevice` de `js/api.js`. |
| `PUT /api/device` | Sólo lo que cambió: `{"volume": 40}`, `{"drama_mode": true}`, `{"night": {"enabled": true, "start": 22, "end": 7}}`. Contesta como el GET. |
| `POST /api/device/reboot` | `{}` pide el reinicio para la próxima conexión; `{"cancel": true}` lo saca. |
| `POST /api/device/wifi` | `{"op": "add", "ssid", "password"}` (vacía si la red es abierta), `{"op": "remove", "ssid"}` o `{"op": "cancel", "id"}`. Un cambio nuevo para la misma red reemplaza al pendiente. La página borra la contraseña del formulario apenas la manda. |
| `GET /api/voices` | `[{id, label, description, sample_url}]` (o `{"voices": [...]}`). `sample_url` tiene que ser http(s) o una ruta (`/files/...`); otra cosa no se reproduce. |
| `GET /api/firmware/versions` | `[{version, date, changelog, size, sha256, manifest_url, ota_url, is_ota_target}]` (o `{"versions": [...]}`). `changelog` puede ser texto (líneas con `- ` son ítems, `## ` títulos) o lista. `date` en ISO 8601 o segundos/milisegundos Unix. Opcionales: `board` (se muestra y se manda al marcar el destino), `build.variant` (se muestra si no es el `board`) y `ota_check_url`, a dónde le pregunta ese firmware por actualizaciones (se muestra, con un aviso si no es este servidor). |
| `GET /api/firmware/ota-target` | Lo usa Actualizaciones sólo por `expected_ota_url`: la URL de OTA que tiene que traer el firmware que se sube. Si no viene (o el pedido falla), la página igual controla que la app traiga la `ota_url` de su `version.json`, y el servidor controla el resto. |
| `POST /api/firmware/ota-target` | Cuerpo `{"version": "1.2.0"}` (más `"board"` sólo si la versión lo trae). Después el Studio vuelve a pedir la lista. |
| `POST /api/firmware/upload` | `multipart/form-data` con tres campos: **`merged`** (merged-binary.bin), **`app`** (xiaozhi.bin) y **`version_json`** (version.json). Los nombres están en `UPLOAD_FIELDS` de `js/api.js`. Si la respuesta trae `version`, se usa en el aviso. |

Errores: cualquier respuesta no 2xx con `{"error": "..."}`, `{"message": "..."}` o `{"detail": "..."}` muestra ese texto como detalle. 401 cierra la sesión del Studio. 409 (versión repetida) y 413 (archivo grande) tienen mensajes propios.

Archivos bajo `/files/...` (manifiestos, binarios, muestras): el Studio los pide **sin token y sin credenciales**, así que tienen que poder bajarse sin autenticación. La página usa las URLs que le da la API (la del firmware lleva una clave que no se adivina). Desde otro origen harían falta CORS; lo esperado es el mismo origen.

### El manifiesto de cada versión

Formato de ESP Web Tools (lo usan el instalador propio y el plan B):

```json
{
  "name": "Clawdin",
  "version": "1.2.0",
  "builds": [
    { "chipFamily": "ESP32-S3", "parts": [ { "path": "merged.bin", "offset": 0 } ] }
  ]
}
```

`path` es relativo a la URL del manifiesto. Con un solo `chipFamily`, el Studio baja los binarios **antes** de tocar la placa: si el servidor falla, no queda nada a medio grabar.

### version.json

El Studio lee `version` (de 2 a 4 números con puntos, sin ceros adelante: lo mismo que acepta la API y que puede comparar `Ota::ParseVersion` de xiaozhi), `ota_url` (la URL de OTA con la que se compiló) y `changelog` (o `notes`) para mostrarlo antes de subir. `version` y `ota_url` son obligatorios: la API rechaza un build sin ellos.

## Lo que controla antes de subir un build

Lee los encabezados de las imágenes (sin mandar nada todavía). Son los mismos controles que hace la API, que tiene la última palabra:

- que las dos sean imágenes de ESP32 para el **ESP32-S3** (`chip_id` 9);
- que la "imagen completa" no sea la app sola (y al revés), y que tenga la tabla de particiones en 0x8000;
- que la versión de `version.json`, la de la app (`esp_app_desc_t`) y la de la app que viene dentro de la imagen completa (en 0x20000 o en cualquier límite de 64 KB) sean **la misma**. Si no, el servidor publicaría una versión y el aparato tendría grabada otra: xiaozhi la vería siempre "más nueva" y se actualizaría en cada arranque;
- que la app de adentro de la imagen completa sea **byte por byte** la app del OTA (si no, por USB y por OTA se instalaría firmware distinto, por ejemplo de la otra variante de la placa);
- que el firmware le pregunte por actualizaciones **a este servidor**: `ota_url` de `version.json` igual a la `expected_ota_url` de la API, y adentro de la app como texto terminado en cero. Un firmware con otra URL (la de fábrica, la nube de xiaozhi) le haría caso a ese otro servidor para siempre;
- que la versión no esté publicada (la API nunca pisa una: contesta 409);
- avisa (sin bloquear) si no es más nueva que el destino del OTA actual.

Acepta el .zip del artefacto de GitHub Actions (también un .zip dentro de otro) o los archivos sueltos; ignora `bootloader.bin`, `partition-table.bin`, `ota_data_initial.bin` y parecidos.

## Instalador por USB

- Usa [esptool-js](https://github.com/espressif/esptool-js) **0.6.1**, copiado en `vendor/` y servido desde el mismo origen (la misma línea 0.6 que usa ESP Web Tools 10.4.0). La página tiene el token: no carga código de un CDN sin control de integridad. Copia la secuencia de ESP Web Tools: `main()` (entra al modo descarga con el reset de USB-JTAG del ESP32-S3), `writeFlash` comprimido con `flashSize/Mode/Freq: "keep"`, verificación por MD5, y `setRTS(true)` + `after()` para reiniciar.
- A 115200 por defecto: con el USB propio del ESP32-S3 la velocidad no importa. Con un adaptador USB-serie se puede subir en las opciones avanzadas.
- Si la placa no contesta (esptool-js se rinde a los 6 s), explica el modo descarga con BOOT y resalta esa parte de la página.
- Al terminar muestra la MAC que imprimió esptool: es el `Device-Id` que xiaozhi manda al servidor (`esp_read_mac(ESP_MAC_WIFI_STA)`), el que va en `CLAWDIN_DEVICE_ID`.
- El puerto lo puede tener uno solo: si la consola lo tiene abierto, el instalador la cierra antes.
- Plan B: [ESP Web Tools](https://esphome.github.io/esp-web-tools/) **10.4.0** desde `unpkg.com`, con el mismo manifiesto, sólo cuando alguien toca "Cargar ESP Web Tools". La CSP sólo deja cargar la carpeta `esp-web-tools@10.4.0/dist/web/` de unpkg. Está en inglés.
- Toda instalación por USB graba la imagen completa desde 0x0, que también pisa la NVS (0x9000): se pierden el WiFi guardado y lo que Clawdin recuerda. "Borrar el chip entero" además borra lo que la imagen no pisa (la otra partición de la app).
- También graba un `merged-binary.bin` de la compu (opciones avanzadas), después de controlar que sea la imagen completa para el ESP32-S3.

## Cómo servirlo

En el VPS ya lo hace la API del Studio (`server/clawdin/studio_api/app.py`), con los tipos y encabezados de abajo; `server/tests/test_studio_contract.py` controla que su CSP sea la misma que la de `tools/dev_server.mjs` y que sirva cada archivo que carga la página. Lo que sigue es para servirlo con otra cosa.

- Tipos MIME: `.js` como `text/javascript` (los módulos no cargan con otro tipo), `.svg` como `image/svg+xml`, `.mp3` como `audio/mpeg`.
- Sin listado de directorios. `Cache-Control: no-cache` en `index.html`, `js/` y `css/` (los nombres no llevan hash: así un deploy nuevo se ve enseguida).
- HTTPS obligatorio: Web Serial sólo funciona en páginas seguras (o en localhost).
- Encabezados recomendados (son los que manda `tools/dev_server.mjs`, y con ellos se probó todo):

```
# Todo el Studio menos /face/
Content-Security-Policy: default-src 'self'; script-src 'self' https://unpkg.com/esp-web-tools@10.4.0/dist/web/; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'
# /face/ (el mockup usa style="..." y se muestra en un iframe del Studio)
Content-Security-Policy: (la misma, con style-src 'self' 'unsafe-inline' y frame-ancestors 'self')
X-Content-Type-Options: nosniff
Referrer-Policy: no-referrer
Cross-Origin-Opener-Policy: same-origin
Permissions-Policy: microphone=(self), camera=(), geolocation=(), payment=(), display-capture=()
```

Si las muestras o los binarios se sirven desde otro dominio, hay que sumarlo a `media-src` y `connect-src`.

**Ojo con `X-Frame-Options`:** la carita de Inicio y de Firmware es `face/index.html` dentro de un iframe del propio Studio. Con `X-Frame-Options: DENY` en `/face/` queda en blanco. Ahí tiene que ir `SAMEORIGIN` (o nada, con `frame-ancestors 'self'` en la CSP); en el resto del Studio, `DENY` está bien. La API del Studio ya lo hace así.

## Desarrollo

Requisitos: Node 22 o más nuevo (se probó con 24.18).

```powershell
# Tests (también es la suite "studio" de tools/run_tests.py): API con fetch y XHR de mentira, vistas, controladores, consola con
# un puerto falso, instalador con un esptool falso, zip, MD5, imágenes de ESP-IDF
# y que la cara esté en sync con design/mockup.
node --test "studio/test/*.test.mjs"

# Interfaz con una API de mentira en memoria, en http://127.0.0.1:5180/
# (el token sale en la consola; las versiones de ejemplo no se pueden instalar a propósito)
node studio/tools/dev_server.mjs

# Si cambiaste design/mockup/clawd_face_v2.widget.html
node studio/tools/sync_face.mjs
```

## Qué se probó y qué no

Probado en la PC:

- Hablar, en el panel de Claude con `dev_server.mjs` (puerto 5190): el panel bloquea el micrófono y la página muestra cómo habilitarlo; con un `getUserMedia` reemplazado por un oscilador, el `AudioEncoder` Opus de verdad, el AudioWorklet con la CSP, el WebSocket del mismo origen (`connect-src 'self'`), mantener apretada la barra espaciadora, el toque corto que deja el micrófono abierto, escribir (los espacios del campo no disparan el micrófono), terminar la charla y el ancho de celular. El `AudioDecoder` Opus de Chromium saca 48 kHz aunque el audio venga a 24 kHz. También decodifica la trama de silencio que el puente le manda a xiaozhi después de un texto escrito (`f8 ff fe`: 20 ms), y el ancho de celular (375 px) deja el botón de hablar entero en la pantalla, con la carita chica al lado del estado. Sin probar: un micrófono de verdad, escuchar la respuesta (el servidor de desarrollo no manda audio) y el server de voz real.
- Los tests de Node (`node --test studio/test/`; la suite `studio` de `tools/run_tests.py`).
- En un navegador Chromium (el panel de Claude), con `dev_server.mjs` y la CSP de arriba: entrada con token malo y bueno, 401 que devuelve a la entrada, salir; todas las secciones (en Personalidad, Dispositivo y Redes WiFi: guardar cada tarjeta, el diálogo de reinicio, agregar una red con una contraseña corta y con una buena, sin errores en la consola); tema claro; ancho de celular (375 px) sin scroll horizontal; subida de un build sintético por la vista (con XHR y multipart de verdad) con las versiones que no coinciden bloqueadas; marcar el destino del OTA con el diálogo; elegir voz y reproducir y parar una muestra real; la consola con un puerto falso (colores, pausa, hora, reinicio por RTS, desconexión); el instalador con **esptool-js 0.6.1 real cargado desde jsdelivr** contra un puerto que no contesta (falla a los 6 s y ofrece BOOT), y la descarga que falla antes de tocar la placa; ESP Web Tools 10.4.0 cargado desde unpkg. También se corrió el instalador contra el bundle real de esptool-js en Node, con el mismo resultado.
- La cara (`face/index.html`) sola, en modo compacto y completo, con su puente de mensajes.

Sin probar:

- **Grabar una placa de verdad** (no había placa): la secuencia está copiada de ESP Web Tools, pero el modo descarga automático, la velocidad real y el reinicio en la Waveshare 1.75 están sin verificar.
- La carita dentro del iframe del Studio: el panel donde se probó bloquea todos los iframes. La página de la cara y el puente se probaron por separado.
- El selector de puertos del navegador (en las pruebas se reemplazó `navigator.serial.requestPort`).
- Firefox y Safari (los mensajes de "no se puede" se probaron con los user agents en los tests).
- Con los cambios de seguridad (esptool-js desde `vendor/`, la CSP que sólo deja la carpeta de ESP Web Tools en unpkg) no se volvió a abrir en un navegador: la copia de esptool-js es el mismo archivo que se probó desde jsdelivr (carga en Node en `test/static.test.mjs`), pero que ESP Web Tools cargue con la CSP nueva los otros archivos que importa `install-button.js` (`install-dialog-….js` y compañía, de la misma carpeta) está sin verificar.
- La API real del Studio, pero sólo desde Node: `server/tests/test_studio_contract.py` corre el código de esta página (cliente de la API, Inicio, Voz, Actualizaciones, el validador de builds y la parte del instalador que baja el manifiesto y los binarios) contra la API de verdad sirviendo esta carpeta, con un build con los nombres de la CI. `tools/ci/tests/test_studio_pipeline.py` hace lo mismo con lo que arma `release_meta.py`. En un navegador contra la API real no se probó.
