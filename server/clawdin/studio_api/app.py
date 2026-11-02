"""La aplicación aiohttp de Clawdin Studio.

Rutas (JSON, ver README.md):

    GET  /api/health                     sin token
    GET  /api/settings                   PUT /api/settings {voice_preset, personality, device_name}
    GET  /api/device                     PUT /api/device {volume, brightness, drama_mode, night}
    POST /api/device/reboot {cancel?}    POST /api/device/wifi {op: add|remove|cancel, ...}
    GET  /api/voices
    GET  /api/firmware/versions
    POST /api/firmware/upload            multipart: merged, app, version_json
    GET  /api/firmware/ota-target        POST /api/firmware/ota-target {version}
    POST /api/voice/ticket               GET  /api/voice/ws?ticket=... (WebSocket, ver voice_bridge.py)
    GET  /files/firmware/<versión>/<clave>/<merged.bin|app.bin|manifest.json>
    GET  /files/voices/<voz>.mp3
    GET  /...                            la página del Studio (STUDIO_STATIC_DIR)

Todo lo de /api pide ``Authorization: Bearer <STUDIO_TOKEN>`` salvo /api/health y
/api/voice/ws, que pide el ticket de un solo uso de /api/voice/ticket.
/files y la página son públicos y de sólo lectura: ``<audio>`` y ESP Web Tools
piden esas URLs sin encabezados. La <clave> del firmware (32 caracteres del
sha256 de la app) sólo sale de /api/firmware/versions: no se puede adivinar.

Middlewares, de afuera hacia adentro: encabezados de seguridad, CORS, errores a
JSON y token.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import math
import re
import time
from pathlib import PurePosixPath
from typing import Any, Callable, Dict, Optional

from aiohttp import BodyPartReader, web

from . import API_VERSION
from .config import StudioConfig
from .device_store import DeviceStore
from .firmware import UPLOAD_FIELDS, FirmwareError, FirmwareStore
from .security import FailureLimiter, bearer_token, client_key, origin_allowed, safe_resolve, token_matches
from .settings_store import SettingsError, SettingsStore
from .voice_bridge import VOICE_TICKET_PATH, VOICE_WS_PATH, VoiceBridge
from .voices import SampleUnavailable, VoiceSamples, catalog

__all__ = [
    "create_app", "CONFIG_KEY", "DEVICE_KEY", "FIRMWARE_KEY", "LIMITER_KEY", "SETTINGS_KEY", "VOICES_KEY",
    "VOICE_BRIDGE_KEY",
]

log = logging.getLogger("clawdin.studio")

CONFIG_KEY = web.AppKey("clawdin_studio_config", StudioConfig)
SETTINGS_KEY = web.AppKey("clawdin_studio_settings", SettingsStore)
DEVICE_KEY = web.AppKey("clawdin_studio_device", DeviceStore)
RECONCILE_TASK_KEY = web.AppKey("clawdin_studio_reconcile", asyncio.Task)
FIRMWARE_KEY = web.AppKey("clawdin_studio_firmware", FirmwareStore)
VOICES_KEY = web.AppKey("clawdin_studio_voices", VoiceSamples)
LIMITER_KEY = web.AppKey("clawdin_studio_limiter", FailureLimiter)
VOICE_BRIDGE_KEY = web.AppKey("clawdin_studio_voice_bridge", VoiceBridge)

JSON_BODY_LIMIT = 64 * 1024
UPLOAD_CHUNK = 256 * 1024
STATIC_SUFFIXES = frozenset({
    ".html", ".css", ".js", ".mjs", ".json", ".map", ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp",
    ".ico", ".woff", ".woff2", ".ttf", ".otf", ".txt", ".webmanifest", ".mp3", ".wav", ".ogg", ".wasm",
})
# Lo que hay en studio/ pero no es parte de la página.
STATIC_HIDDEN = frozenset({"node_modules", "test", "tests", "tools", "package.json", "package-lock.json"})
VOICE_FILE_RE = re.compile(r"^([a-z0-9_]{1,64})\.mp3$")
AUTH_REALM = 'Bearer realm="clawdin-studio"'
_dumps = functools.partial(json.dumps, ensure_ascii=False)

# Tipos de la página puestos a mano: mimetypes depende del sistema (en Windows sale
# del registro) y los módulos de JavaScript no cargan con un tipo equivocado.
STATIC_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".webmanifest": "application/manifest+json",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".mp3": "audio/mpeg",
    ".wasm": "application/wasm",
}

# La única carpeta de terceros que la página puede cargar: ESP Web Tools 10.4.0
# (el plan B del instalador, que se carga sólo si alguien lo pide). esptool-js va
# copiado en studio/vendor y sale del mismo origen.
EWT_SCRIPT_SRC = "https://unpkg.com/esp-web-tools@10.4.0/dist/web/"

# CSP de la página: la misma con la que se probó la interfaz (studio/README.md y
# studio/tools/dev_server.mjs). Scripts propios (con esptool-js en studio/vendor)
# y la carpeta de ESP Web Tools de la versión fija, no todo unpkg: la página tiene
# el token y desde ahí se puede publicar firmware.
CSP_PAGE = "; ".join((
    "default-src 'self'",
    f"script-src 'self' {EWT_SCRIPT_SRC}",
    "style-src 'self'",
    "img-src 'self' data:",
    "media-src 'self'",
    "connect-src 'self'",
    "frame-src 'self'",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
# La cara (face/, generada del mockup) usa estilos en atributos y se muestra en un
# iframe de la propia página: ahí el marco se permite, sólo desde el mismo origen.
CSP_FACE = CSP_PAGE.replace("style-src 'self'", "style-src 'self' 'unsafe-inline'").replace(
    "frame-ancestors 'none'", "frame-ancestors 'self'")
# Qué puede usar la página del navegador: el micrófono sólo el propio Studio (Hablar),
# Web Serial y Web USB quedan como vienen (sólo el propio origen) y lo demás, nadie.
PERMISSIONS_POLICY = "microphone=(self), camera=(), geolocation=(), payment=(), display-capture=()"
# /api y /files no son páginas: no cargan nada.
CSP_NONE = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

HTTP_MESSAGES = {
    400: "El pedido está mal armado.",
    401: "Falta el token del Studio.",
    403: "No se puede hacer eso.",
    404: "No existe.",
    405: "Ese método no se puede usar acá.",
    413: "El pedido es demasiado grande.",
    415: "Ese tipo de contenido no se acepta.",
    429: "Demasiados intentos. Esperá un rato.",
    500: "Error interno del Studio.",
}


class ApiError(Exception):
    def __init__(self, status: int, message: str, headers: Optional[Dict[str, str]] = None) -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.headers = headers or {}


def json_response(data: Any, status: int = 200, headers: Optional[Dict[str, str]] = None) -> web.Response:
    """Como web.json_response, pero con los acentos legibles."""
    return web.json_response(data, status=status, headers=headers, dumps=_dumps)


def json_error(status: int, message: str, headers: Optional[Dict[str, str]] = None) -> web.Response:
    return json_response({"error": message}, status=status, headers=headers)


def _is_api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _is_files(path: str) -> bool:
    return path == "/files" or path.startswith("/files/")


def _is_face(path: str) -> bool:
    lowered = path.lower()
    return lowered == "/face" or lowered.startswith("/face/")


def _add_vary(response: web.StreamResponse, value: str) -> None:
    current = response.headers.get("Vary")
    if not current:
        response.headers["Vary"] = value
    elif value.lower() not in (item.strip().lower() for item in current.split(",")):
        response.headers["Vary"] = f"{current}, {value}"


# --------------------------------------------------------------------------- middlewares
@web.middleware
async def security_headers_middleware(request: web.Request, handler):
    response = await handler(request)
    path = request.path
    face = _is_face(path)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    # La cara se muestra en un iframe de la propia página (Inicio y Firmware).
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN" if face else "DENY")
    if _is_api(path) or _is_files(path):
        response.headers.setdefault("Content-Security-Policy", CSP_NONE)
    else:
        response.headers.setdefault("Content-Security-Policy", CSP_FACE if face else CSP_PAGE)
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Permissions-Policy", PERMISSIONS_POLICY)
    if _is_api(path):
        response.headers["Cache-Control"] = "no-store"
    return response


@web.middleware
async def cors_middleware(request: web.Request, handler):
    """CORS sólo para el origen del Studio (STUDIO_ORIGIN o el mismo host)."""
    config = request.app[CONFIG_KEY]
    path = request.path
    scoped = _is_api(path) or _is_files(path)
    if not scoped:
        return await handler(request)
    origin = request.headers.get("Origin")
    allowed = origin_allowed(origin, request.host, config.allowed_origins)

    if request.method == "OPTIONS":
        if not allowed or "Access-Control-Request-Method" not in request.headers:
            return json_error(403, "Ese origen no puede usar la API del Studio.")
        response = web.Response(status=204)
        response.headers.update({
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, HEAD, PUT, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Max-Age": "600",
        })
        _add_vary(response, "Origin")
        return response

    if origin and not allowed and request.method not in ("GET", "HEAD"):
        return json_error(403, "Este pedido viene de otro sitio y el Studio no lo acepta.")

    response = await handler(request)
    if allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Expose-Headers"] = "Retry-After"
    _add_vary(response, "Origin")
    return response


@web.middleware
async def errors_middleware(request: web.Request, handler):
    """Todos los errores salen como respuesta (JSON en /api y /files)."""
    path = request.path
    try:
        return await handler(request)
    except ApiError as exc:
        return json_error(exc.status, exc.message, exc.headers)
    except FirmwareError as exc:
        return json_error(exc.status, exc.message)
    except SettingsError as exc:
        return json_error(400, str(exc))
    except web.HTTPException as exc:
        if exc.status < 400:
            raise
        headers = {name: exc.headers[name] for name in ("Allow", "Retry-After") if name in exc.headers}
        message = HTTP_MESSAGES.get(exc.status, exc.reason)
        if _is_api(path) or _is_files(path):
            return json_error(exc.status, message, headers)
        return web.Response(status=exc.status, text=f"{exc.status}: {message}", headers=headers)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("Error atendiendo %s %s", request.method, path)
        return json_error(500, HTTP_MESSAGES[500])


@web.middleware
async def auth_middleware(request: web.Request, handler):
    path = request.path
    if not _is_api(path) or request.method == "OPTIONS":
        return await handler(request)
    if path == "/api/health" and request.method in ("GET", "HEAD"):
        return await handler(request)
    if path == VOICE_WS_PATH and request.method == "GET":
        return await handler(request)  # el navegador no manda Authorization en un WebSocket: va con ticket

    config = request.app[CONFIG_KEY]
    limiter = request.app[LIMITER_KEY]
    key = client_key(request.remote, request.headers.getall("X-Forwarded-For", []), config.trusted_proxies)
    wait = limiter.retry_after(key)
    if wait > 0:
        raise ApiError(429, "Demasiados intentos con un token equivocado. Esperá unos minutos.",
                       {"Retry-After": str(max(1, math.ceil(wait)))})

    provided = bearer_token(request.headers.get("Authorization"))
    if provided is None:
        raise ApiError(401, "Falta el token del Studio.", {"WWW-Authenticate": AUTH_REALM})
    if not provided or not token_matches(provided, config.token):
        limiter.record_failure(key)
        log.warning("Token equivocado desde %s (%s %s)", key, request.method, path)
        raise ApiError(401, "El token no es válido.", {"WWW-Authenticate": AUTH_REALM + ', error="invalid_token"'})
    limiter.reset(key)
    return await handler(request)


# --------------------------------------------------------------------------- ayudas
async def read_json_object(request: web.Request) -> Dict[str, Any]:
    if request.content_type != "application/json":
        raise ApiError(415, "Mandá JSON (Content-Type: application/json).")
    if request.content_length is not None and request.content_length > JSON_BODY_LIMIT:
        raise ApiError(413, "El JSON es demasiado grande.")
    raw = await request.read()
    if len(raw) > JSON_BODY_LIMIT:
        raise ApiError(413, "El JSON es demasiado grande.")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ApiError(400, "El cuerpo no es un JSON válido.") from None
    if not isinstance(data, dict):
        raise ApiError(400, "Mandá un objeto JSON, como {\"voice_preset\": \"timido_tomas\"}.")
    return data


# --------------------------------------------------------------------------- /api
async def health(request: web.Request) -> web.Response:
    return json_response({"status": "ok", "service": "clawdin-studio", "api_version": API_VERSION})


async def get_settings(request: web.Request) -> web.Response:
    return json_response(request.app[SETTINGS_KEY].effective())


async def put_settings(request: web.Request) -> web.Response:
    changes = await read_json_object(request)
    result = await request.app[SETTINGS_KEY].update(changes)
    log.info("Ajustes guardados: voz %s (%s)", result["voice_preset"], result["voice_preset_source"])
    return json_response(result)


# El aparato: lo pedido se aplica la próxima vez que Clawdin se conecta (device_store.py).
async def get_device(request: web.Request) -> web.Response:
    store = request.app[DEVICE_KEY]
    await store.reconcile()
    return json_response(store.view())


async def put_device(request: web.Request) -> web.Response:
    changes = await read_json_object(request)
    result = await request.app[DEVICE_KEY].update(changes)
    log.info("Ajustes del aparato pedidos: %s", ", ".join(sorted(changes)) or "ninguno")
    return json_response(result)


async def device_reboot(request: web.Request) -> web.Response:
    body = await read_json_object(request)
    cancel = body.get("cancel") is True
    result = await request.app[DEVICE_KEY].reboot(cancel=cancel)
    log.info("Reinicio del aparato %s", "cancelado" if cancel else "pedido")
    return json_response(result)


async def device_wifi(request: web.Request) -> web.Response:
    body = await read_json_object(request)
    store = request.app[DEVICE_KEY]
    await store.reconcile()
    result = await store.wifi(body)
    # Nunca la contraseña ni el nombre de la red en el log.
    log.info("WiFi del aparato: %s", body.get("op"))
    return json_response(result)


async def get_voices(request: web.Request) -> web.Response:
    settings = request.app[SETTINGS_KEY].effective()
    return json_response(catalog(active=settings["voice_preset"], default=settings["default_voice_preset"]))


async def list_versions(request: web.Request) -> web.Response:
    versions = await asyncio.to_thread(request.app[FIRMWARE_KEY].list_versions)
    return json_response(versions)


async def upload_firmware(request: web.Request) -> web.Response:
    store = request.app[FIRMWARE_KEY]
    if request.content_type != "multipart/form-data":
        raise ApiError(415, "Mandá los archivos como multipart/form-data (campos merged, app y version_json).")
    if request.content_length is not None and request.content_length > store.max_request_bytes:
        raise ApiError(413, "La subida es más grande de lo que acepta el Studio.")

    staging = await asyncio.to_thread(store.begin_upload)
    try:
        try:
            reader = await request.multipart()
            while True:
                part = await reader.next()
                if part is None:
                    break
                if not isinstance(part, BodyPartReader):
                    raise ApiError(400, "No se aceptan multipart anidados.")
                kind = UPLOAD_FIELDS.get(part.name or "")
                if kind is None:
                    raise ApiError(400, f"Campo desconocido: {part.name!r}. Se esperan merged, app y version_json.")
                staging.start(kind, part.filename)
                while True:
                    chunk = await part.read_chunk(UPLOAD_CHUNK)
                    if not chunk:
                        break
                    staging.write(chunk)
        except ValueError as exc:  # multipart mal armado
            raise ApiError(400, f"El multipart está mal armado: {exc}") from None
        entry = await store.finish_upload(staging)
    finally:
        await asyncio.to_thread(staging.discard)  # si salió bien, la carpeta ya se movió
    return json_response(entry, status=201)


async def get_ota_target(request: web.Request) -> web.Response:
    store = request.app[FIRMWARE_KEY]
    target = store.ota_target()
    # La URL de OTA que tiene que traer el firmware: la página la controla antes de subir.
    expected = {"expected_ota_url": store.expected_ota_url}
    if not target:
        return json_response({"version": None, "board": None, "file": None, "device_url": None, **expected})
    return json_response({**target, "device_url": store.device_url(target.get("file") or ""), **expected})


async def set_ota_target(request: web.Request) -> web.Response:
    body = await read_json_object(request)
    unknown = sorted(set(body) - {"version", "board"})
    if unknown:
        raise ApiError(400, f"No conozco {', '.join(unknown)}. Mandá {{\"version\": \"1.2.0\"}}.")
    if "version" not in body:
        raise ApiError(400, "Falta version: mandá {\"version\": \"1.2.0\"} (o null para no ofrecer ninguna).")
    version, board = body["version"], body.get("board")
    if version is not None and (not isinstance(version, str) or not version.strip()):
        raise ApiError(400, "version tiene que ser un texto como \"1.2.0\" (o null para no ofrecer ninguna).")
    if board is not None and not isinstance(board, str):
        raise ApiError(400, "board tiene que ser un texto.")
    result = await request.app[FIRMWARE_KEY].set_ota_target(version.strip() if version else None, board)
    return json_response(result)


async def api_not_found(request: web.Request) -> web.Response:
    return json_error(404, "No existe ese recurso de la API.")


# --------------------------------------------------------------------------- /files y la página
async def firmware_file(request: web.Request) -> web.StreamResponse:
    store = request.app[FIRMWARE_KEY]
    info = request.match_info
    path = await asyncio.to_thread(store.public_file, info["version"], info["key"], info["name"])
    if path is None:
        raise web.HTTPNotFound()
    content_type = "application/json" if path.suffix == ".json" else "application/octet-stream"
    return web.FileResponse(path, headers={
        "Content-Type": content_type,
        # Las versiones no se pisan: el navegador puede guardarlas para siempre.
        "Cache-Control": "public, max-age=31536000, immutable",
    })


async def voice_sample(request: web.Request) -> web.StreamResponse:
    match = VOICE_FILE_RE.match(request.match_info["name"])
    if not match:
        raise web.HTTPNotFound()
    try:
        path = await request.app[VOICES_KEY].get(match.group(1))
    except KeyError:
        raise web.HTTPNotFound() from None
    except SampleUnavailable as exc:
        raise ApiError(503, str(exc), {"Retry-After": "60"}) from None
    return web.FileResponse(path, headers={"Content-Type": "audio/mpeg", "Cache-Control": "no-cache"})


async def files_not_found(request: web.Request) -> web.Response:
    return json_error(404, HTTP_MESSAGES[404])


async def static_file(request: web.Request) -> web.StreamResponse:
    config = request.app[CONFIG_KEY]
    root = config.static_dir
    if root is None or not root.is_dir():
        return web.Response(status=404, text="Falta la página del Studio (revisá STUDIO_STATIC_DIR).")
    tail = request.match_info.get("tail", "")
    relative = tail + "index.html" if tail == "" or tail.endswith("/") else tail
    first = relative.split("/", 1)[0].lower()  # en Windows "Package.json" es el mismo archivo
    if first in STATIC_HIDDEN or _is_api("/" + relative) or _is_files("/" + relative):
        raise web.HTTPNotFound()
    path = safe_resolve(root, relative, STATIC_SUFFIXES)
    if path is None:
        raise web.HTTPNotFound()
    headers = {"Cache-Control": "no-cache"}
    content_type = STATIC_TYPES.get(PurePosixPath(path.name).suffix.lower())
    if content_type:
        headers["Content-Type"] = content_type
    return web.FileResponse(path, headers=headers)


# --------------------------------------------------------------------------- armado
async def _on_startup(app: web.Application) -> None:
    config = app[CONFIG_KEY]
    store = app[FIRMWARE_KEY]

    def prepare() -> Optional[str]:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        store.root.mkdir(parents=True, exist_ok=True)
        store.cleanup_staging()
        return store.sync_ota_target()

    target = await asyncio.to_thread(prepare)
    log.info(
        "Clawdin Studio: datos en %s, OTA en %s, página en %s, versión ofrecida: %s",
        config.data_dir, config.ota_bin_dir, config.static_dir, target or "ninguna",
    )
    # Borra de settings.json las redes WiFi que el aparato ya tomó (con su contraseña).
    app[RECONCILE_TASK_KEY] = asyncio.get_running_loop().create_task(app[DEVICE_KEY].reconcile_forever())


async def _on_cleanup(app: web.Application) -> None:
    task = app.get(RECONCILE_TASK_KEY)
    if task is not None:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


def create_app(
    config: StudioConfig,
    *,
    voice_renderer=None,
    environ: Optional[Dict[str, str]] = None,
    clock: Callable[[], float] = time.monotonic,
) -> web.Application:
    """Arma la aplicación. ``voice_renderer`` reemplaza a Edge TTS (tests)."""
    app = web.Application(
        middlewares=[security_headers_middleware, cors_middleware, errors_middleware, auth_middleware],
        client_max_size=1024 * 1024,  # JSON; la subida de firmware va por streaming con sus propios límites
    )
    app[CONFIG_KEY] = config
    app[SETTINGS_KEY] = settings = SettingsStore(config.settings_file, environ=environ)
    app[DEVICE_KEY] = DeviceStore(settings, config.device_status_file)
    app[FIRMWARE_KEY] = FirmwareStore(
        config.firmware_dir,
        config.ota_bin_dir,
        board=config.board,
        chip_family=config.chip_family,
        max_merged_bytes=config.max_merged_bytes,
        max_app_bytes=config.max_app_bytes,
        max_version_json_bytes=config.max_version_json_bytes,
        device_ota_base_url=config.device_ota_base_url,
        expected_ota_url=config.expected_ota_url,
    )
    app[VOICES_KEY] = VoiceSamples(config.voices_cache_dir, config.samples_dir, renderer=voice_renderer, clock=clock)
    app[LIMITER_KEY] = FailureLimiter(config.auth_max_failures, config.auth_window_seconds, clock=clock)
    app[VOICE_BRIDGE_KEY] = voice = VoiceBridge(config, clock=clock)

    router = app.router
    router.add_get("/api/health", health)
    router.add_get("/api/settings", get_settings)
    router.add_put("/api/settings", put_settings)
    router.add_get("/api/device", get_device)
    router.add_put("/api/device", put_device)
    router.add_post("/api/device/reboot", device_reboot)
    router.add_post("/api/device/wifi", device_wifi)
    router.add_get("/api/voices", get_voices)
    router.add_get("/api/firmware/versions", list_versions)
    router.add_post("/api/firmware/upload", upload_firmware)
    router.add_get("/api/firmware/ota-target", get_ota_target)
    router.add_post("/api/firmware/ota-target", set_ota_target)
    router.add_post(VOICE_TICKET_PATH, voice.handle_ticket)
    router.add_get(VOICE_WS_PATH, voice.handle_ws)
    router.add_route("*", "/api/{tail:.*}", api_not_found)
    router.add_get("/files/firmware/{version}/{key}/{name}", firmware_file)
    router.add_get("/files/voices/{name}", voice_sample)
    router.add_route("*", "/files/{tail:.*}", files_not_found)
    router.add_get("/{tail:.*}", static_file)

    app.on_startup.append(_on_startup)
    app.on_cleanup.append(_on_cleanup)
    app.on_shutdown.append(voice.shutdown)
    return app
