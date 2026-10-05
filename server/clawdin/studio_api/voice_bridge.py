"""Hablar con Clawdin desde el navegador: tickets y el puente WebSocket con xiaozhi-server.

    página (Hablar)                         Studio                               xiaozhi-server
       │ POST /api/voice/ticket (Bearer)  ──▶ ticket de un solo uso (30 s)
       │ wss://<dominio>/api/voice/ws?ticket=…
       │─────────────────────────────────▶ canjea el ticket
       │                                   POST http://xiaozhi:8003/xiaozhi/ota/ ─▶ token del aparato virtual
       │                                   ws://xiaozhi:8000/xiaozhi/v1/ (Device-Id, Client-Id,
       │                                   Protocol-Version, Authorization) ───────▶ verifica el token
       │ hello, listen start/stop, abort ─▶ (revisados) ─────────────────────────▶
       │ Opus 16 kHz, 60 ms ─────────────▶ ─────────────────────────────────────▶ VAD, ASR, LLM, TTS
       │ ◀──────────────────────────────── ◀── hello, stt, llm (emoción), tts y Opus 24 kHz

El navegador no puede mandar ``Authorization`` al abrir un WebSocket: por eso la
página pide un ticket con el token del Studio (por ``fetch``, como el resto de la
API) y lo pone en la URL. El ticket sirve una sola vez, vence a los 30 segundos y
el Studio guarda sólo su SHA-256. El token del Studio nunca va en la URL, y el log
de acceso (``access_log.py``) no escribe la query.

El Studio entra a xiaozhi como un aparato más, por la red interna de Docker: no
pasa por Caddy (que sólo deja entrar a ``/xiaozhi/`` el ``Device-Id`` de Clawdin) y
no necesita ``CLAWDIN_AUTH_KEY``. El token se lo pide al OTA de xiaozhi igual que el
aparato (``websocket.token`` de la respuesta), con el ``Device-Id`` del aparato
virtual (``STUDIO_VOICE_DEVICE_ID``) y un ``Client-Id`` nuevo por charla.

Lo que manda el navegador se revisa antes de pasarlo: sólo ``hello`` (el Studio lo
rearma: Opus 16 kHz mono, 60 ms, sin MCP), ``listen`` (start, stop y detect con
texto) y ``abort``, y audio de hasta 8 KB por mensaje. De xiaozhi pasa todo menos
MCP (el aparato virtual no tiene herramientas) y los textos que no son JSON (el
"认证失败" de un token rechazado).

Después de un texto escrito (``listen detect``), el puente le manda a xiaozhi una
trama de Opus de silencio. xiaozhi 0.9.7 prende ``just_woken_up`` con cualquier
``detect`` que no sea la palabra de activación y tira el audio durante 2 s desde
la primera trama que llega después (core/handle/receiveAudioHandle.py). Sin esa
trama, los 2 s caerían en el próximo turno hablado y una frase corta se perdería
entera; con ella, corren mientras Clawdin contesta lo que escribiste.

Límites: una charla a la vez (otra pestaña recibe 409 al pedir el ticket, o el
cierre 4409), ``STUDIO_VOICE_MAX_SECONDS`` de duración (10 min) y
``STUDIO_VOICE_IDLE_SECONDS`` sin mensajes en ninguna dirección (2 min). Al
cortar se cierran las dos puntas, con un código que la página explica:

    4000  xiaozhi cerró la charla (por ejemplo, después de "chau")
    4400  el navegador mandó algo que no es audio ni un mensaje permitido
    4408  sin actividad          4409  ya hay otra charla abierta
    4410  pasó el tiempo máximo  4502  no se pudo conectar con el server de voz
    4503  se cortó la conexión con el server de voz
    1001  el Studio se está apagando
    1009  el navegador mandó un mensaje más grande de lo permitido (lo cierra aiohttp)

Del contenido no se loguea nada: ni textos, ni audio, ni el ticket, ni el token.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import secrets
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Dict, Optional, Tuple

import aiohttp
from aiohttp import web

from .config import StudioConfig
from .security import origin_allowed

__all__ = [
    "OPUS_SILENCE",
    "VOICE_TICKET_PATH",
    "VOICE_WS_PATH",
    "TicketBook",
    "VoiceBridge",
    "VoiceUpstreamError",
    "browser_message",
    "fetch_device_token",
    "sanitize_browser_text",
]

log = logging.getLogger("clawdin.studio.voice")

VOICE_TICKET_PATH = "/api/voice/ticket"
VOICE_WS_PATH = "/api/voice/ws"

TICKET_TTL = 30.0
MAX_PENDING_TICKETS = 8
MAX_TICKET_LENGTH = 128
# Un Opus de 60 ms a 16 kHz pesa unos cientos de bytes; 8 KB deja margen de sobra.
MAX_AUDIO_BYTES = 8 * 1024
MAX_TEXT_BYTES = 4 * 1024
MAX_TYPED_TEXT = 300
# Lo que manda xiaozhi (textos y audio de 24 kHz) es chico; esto sólo frena algo raro.
MAX_UPSTREAM_MESSAGE = 1024 * 1024
HEARTBEAT_SECONDS = 25.0
CONNECT_TIMEOUT = 10.0
# Todo el armado (token del OTA + websocket) en este plazo: la página espera el
# saludo 12 s (HELLO_TIMEOUT_MS de talk.js), así llega a mostrar el 4502 del puente.
CONNECT_BUDGET = 8.0
# Una trama de Opus de silencio (20 ms, CELT; la misma que manda Discord al
# dejar de hablar). Cualquier decodificador de Opus la acepta a 16 kHz.
OPUS_SILENCE = b"\xf8\xff\xfe"

# El audio que sale del navegador (lo mismo que manda el aparato, ver docs/arquitectura.md §2).
BROWSER_AUDIO_PARAMS = {"format": "opus", "sample_rate": 16000, "channels": 1, "frame_duration": 60}
LISTEN_STATES = frozenset({"start", "stop", "detect"})
# El modelo que el aparato virtual le dice al OTA: no hay firmware de ese modelo en data/bin.
VIRTUAL_BOARD = "clawdin-studio"

CLOSE_BROWSER_LEFT = 1000
CLOSE_GOING_AWAY = 1001
CLOSE_SERVER_ENDED = 4000
CLOSE_BAD_MESSAGE = 4400
CLOSE_IDLE = 4408
CLOSE_BUSY = 4409
CLOSE_TOO_LONG = 4410
CLOSE_UPSTREAM_FAILED = 4502
CLOSE_UPSTREAM_LOST = 4503

# Motivo corto (va en el cierre del WebSocket; la página arma el texto con el código).
CLOSE_REASONS = {
    CLOSE_BROWSER_LEFT: "browser-closed",
    CLOSE_GOING_AWAY: "studio-shutdown",
    CLOSE_SERVER_ENDED: "server-ended",
    CLOSE_BAD_MESSAGE: "bad-message",
    CLOSE_IDLE: "idle",
    CLOSE_BUSY: "busy",
    CLOSE_TOO_LONG: "too-long",
    CLOSE_UPSTREAM_FAILED: "voice-server-unavailable",
    CLOSE_UPSTREAM_LOST: "voice-server-lost",
}


class VoiceUpstreamError(Exception):
    """No se pudo abrir la charla con xiaozhi-server (el mensaje no lleva secretos)."""


# --------------------------------------------------------------------------- tickets
class TicketBook:
    """Tickets de un solo uso para abrir el WebSocket.

    Se guarda el SHA-256 de cada ticket (no el ticket) con su vencimiento. Como
    mucho ``max_pending`` sin usar: el más viejo se descarta.
    """

    def __init__(self, ttl: float = TICKET_TTL, max_pending: int = MAX_PENDING_TICKETS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = float(ttl)
        self.max_pending = max(1, int(max_pending))
        self.clock = clock
        self._pending: "OrderedDict[bytes, float]" = OrderedDict()

    @staticmethod
    def _digest(ticket: str) -> bytes:
        return hashlib.sha256(ticket.encode("utf-8", "surrogatepass")).digest()

    def _prune(self, now: float) -> None:
        for digest in [d for d, expires in self._pending.items() if expires <= now]:
            del self._pending[digest]

    def issue(self) -> str:
        now = self.clock()
        self._prune(now)
        ticket = secrets.token_urlsafe(32)
        self._pending[self._digest(ticket)] = now + self.ttl
        while len(self._pending) > self.max_pending:
            self._pending.popitem(last=False)
        return ticket

    def redeem(self, ticket: Any) -> bool:
        """True si el ticket es válido; en ese caso ya no sirve más."""
        now = self.clock()
        self._prune(now)
        if not isinstance(ticket, str) or not ticket or len(ticket) > MAX_TICKET_LENGTH:
            return False
        return self._pending.pop(self._digest(ticket), None) is not None

    def __len__(self) -> int:
        self._prune(self.clock())
        return len(self._pending)


# --------------------------------------------------------------------------- mensajes del navegador
def browser_message(raw: str) -> Optional[Dict[str, Any]]:
    """El mensaje que se le pasa a xiaozhi, o None si no se pasa.

    hello se rearma entero (el Studio decide el formato del audio y que no hay MCP);
    listen y abort se copian sólo con los campos que xiaozhi usa.
    """
    if len(raw.encode("utf-8", "surrogatepass")) > MAX_TEXT_BYTES:
        return None
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: un JSON anidado miles de niveles
        return None
    if not isinstance(message, dict):
        return None
    kind = message.get("type")
    if kind == "hello":
        out: Dict[str, Any] = {"type": "hello", "version": 1, "transport": "websocket",
                               "features": {}, "audio_params": dict(BROWSER_AUDIO_PARAMS)}
    elif kind == "listen":
        state = message.get("state")
        if state not in LISTEN_STATES:
            return None
        out = {"type": "listen", "state": state, "mode": "manual"}
        if state == "detect":
            text = message.get("text")
            if not isinstance(text, str) or not text.strip() or len(text) > MAX_TYPED_TEXT:
                return None
            # "[device_call]" al principio es una orden interna de xiaozhi (hacerlo hablar sin LLM).
            if text.lstrip().startswith("[device_call]"):
                return None
            # Medio emoji suelto (un \ud83d sin su pareja) no se puede mandar en UTF-8.
            try:
                text.encode("utf-8")
            except UnicodeEncodeError:
                return None
            out["text"] = text.strip()
    elif kind == "abort":
        out = {"type": "abort"}
    else:
        return None
    return out


def sanitize_browser_text(raw: str) -> Optional[str]:
    """``browser_message`` como el texto JSON que va a xiaozhi."""
    message = browser_message(raw)
    return None if message is None else json.dumps(message, ensure_ascii=False)


def upstream_text_for_browser(raw: str) -> Tuple[bool, bool]:
    """(es JSON de xiaozhi, se pasa al navegador)."""
    try:
        message = json.loads(raw)
    except ValueError:
        return False, False
    if not isinstance(message, dict):
        return False, False
    return True, message.get("type") != "mcp"


# --------------------------------------------------------------------------- token del aparato virtual
async def fetch_device_token(http: aiohttp.ClientSession, ota_url: str, device_id: str, client_id: str) -> str:
    """El token que el OTA de xiaozhi le da a un aparato (``websocket.token``).

    Es el mismo pedido que ``Ota::CheckVersion`` del firmware, con un modelo que no
    tiene firmware en data/bin. Devuelve "" si el server no pide token.
    """
    body = {"application": {"name": VIRTUAL_BOARD, "version": "0.0.0"},
            "board": {"type": VIRTUAL_BOARD, "name": VIRTUAL_BOARD}}
    headers = {"Device-Id": device_id, "Client-Id": client_id, "Content-Type": "application/json",
               "User-Agent": f"{VIRTUAL_BOARD}/0.0.0"}
    try:
        async with http.post(ota_url, data=json.dumps(body), headers=headers,
                             timeout=aiohttp.ClientTimeout(total=CONNECT_TIMEOUT)) as response:
            if response.status != 200:
                raise VoiceUpstreamError(f"el OTA de xiaozhi contestó {response.status}")
            data = await response.json(content_type=None)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
        raise VoiceUpstreamError(f"no pude pedirle el token al OTA de xiaozhi ({type(exc).__name__})") from None
    websocket = data.get("websocket") if isinstance(data, dict) else None
    if not isinstance(websocket, dict):
        raise VoiceUpstreamError("el OTA de xiaozhi no devolvió los datos del websocket")
    token = websocket.get("token")
    return token if isinstance(token, str) else ""


# --------------------------------------------------------------------------- el puente
class _Session:
    def __init__(self, clock: Callable[[], float]) -> None:
        self.clock = clock
        self.started = clock()
        self.last_activity = self.started
        self.audio_in = 0
        self.audio_out = 0
        self.discarded = 0  # mensajes del navegador que no pasaron (se loguea la cuenta al cerrar)
        self.close_code = CLOSE_BROWSER_LEFT  # si el handler se cancela es porque se cortó el navegador

    def touch(self) -> None:
        self.last_activity = self.clock()


class VoiceBridge:
    """Los tickets y la charla abierta (una sola a la vez)."""

    def __init__(self, config: StudioConfig, *, clock: Callable[[], float] = time.monotonic,
                 session_clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self.tickets = TicketBook(clock=clock)
        self.session_clock = session_clock
        self.active: Optional[web.WebSocketResponse] = None

    @property
    def enabled(self) -> bool:
        return self.config.voice_ws_url is not None

    # ---------------------------------------------------------------- POST /api/voice/ticket
    async def handle_ticket(self, request: web.Request) -> web.Response:
        if not self.enabled:
            return _error(503, "Hablar desde el navegador está apagado en este servidor (STUDIO_VOICE_WS_URL).")
        if self.active is not None:
            return _error(409, "Ya hay una charla abierta desde otra pestaña o navegador. Cerrala y probá de nuevo.")
        ticket = self.tickets.issue()
        return web.json_response({
            "ticket": ticket,
            "expires_in": int(self.tickets.ttl),
            "path": VOICE_WS_PATH,
            "max_seconds": self.config.voice_max_seconds,
            "idle_seconds": self.config.voice_idle_seconds,
        }, headers={"Cache-Control": "no-store"})

    # ---------------------------------------------------------------- GET /api/voice/ws
    async def handle_ws(self, request: web.Request) -> web.StreamResponse:
        if not self.enabled:
            raise web.HTTPServiceUnavailable()
        origin = request.headers.get("Origin")
        # Un navegador siempre manda Origin: que sea el del Studio (otro sitio no puede usar un ticket ajeno).
        if origin is not None and not origin_allowed(origin, request.host, self.config.allowed_origins):
            log.warning("Hablar: WebSocket desde otro origen rechazado")
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=HEARTBEAT_SECONDS, max_msg_size=MAX_TEXT_BYTES + MAX_AUDIO_BYTES)
        if not ws.can_prepare(request).ok:
            raise web.HTTPBadRequest()
        if not self.tickets.redeem(request.query.get("ticket")):
            raise web.HTTPUnauthorized()
        await ws.prepare(request)
        if self.active is not None:
            await ws.close(code=CLOSE_BUSY, message=CLOSE_REASONS[CLOSE_BUSY].encode())
            return ws
        self.active = ws
        try:
            await self._run(ws)
        finally:
            self.active = None
        return ws

    async def shutdown(self, app: web.Application) -> None:
        ws = self.active
        if ws is not None and not ws.closed:
            await ws.close(code=CLOSE_GOING_AWAY, message=CLOSE_REASONS[CLOSE_GOING_AWAY].encode())

    # ---------------------------------------------------------------- la charla
    async def _run(self, ws: web.WebSocketResponse) -> None:
        config = self.config
        session = _Session(self.session_clock)
        client_id = str(uuid.uuid4())
        timeout = aiohttp.ClientTimeout(total=None, connect=CONNECT_TIMEOUT, sock_connect=CONNECT_TIMEOUT)
        async with aiohttp.ClientSession(timeout=timeout) as http:

            async def connect() -> aiohttp.ClientWebSocketResponse:
                token = ""
                if config.voice_ota_url:
                    token = await fetch_device_token(http, config.voice_ota_url, config.voice_device_id, client_id)
                headers = {"Device-Id": config.voice_device_id, "Client-Id": client_id, "Protocol-Version": "1"}
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                return await http.ws_connect(config.voice_ws_url, headers=headers, heartbeat=None, autoping=True,
                                             max_msg_size=MAX_UPSTREAM_MESSAGE)

            try:
                upstream = await asyncio.wait_for(connect(), CONNECT_BUDGET)
            except (VoiceUpstreamError, aiohttp.ClientError, asyncio.TimeoutError, OSError) as exc:
                detail = str(exc) if isinstance(exc, VoiceUpstreamError) else type(exc).__name__
                log.warning("Hablar: no pude conectar con el server de voz (%s)", detail)
                await ws.close(code=CLOSE_UPSTREAM_FAILED, message=CLOSE_REASONS[CLOSE_UPSTREAM_FAILED].encode())
                return

            log.info("Hablar: charla abierta (aparato virtual %s)", config.voice_device_id)
            try:
                session.close_code = await self._pump(ws, upstream, session)
            finally:
                # También si aiohttp cancela el handler (el navegador cortó la conexión de golpe):
                # queda el código que ya se haya decidido, o CLOSE_BROWSER_LEFT.
                code = session.close_code
                log.info("Hablar: charla cerrada a los %.0f s (%s): %d audios del navegador, %d de Clawdin, "
                         "%d mensajes descartados", session.clock() - session.started,
                         CLOSE_REASONS.get(code, code), session.audio_in, session.audio_out, session.discarded)
                with contextlib.suppress(Exception):
                    if not upstream.closed:
                        await upstream.close()
                with contextlib.suppress(Exception):
                    if not ws.closed:
                        await ws.close(code=code, message=CLOSE_REASONS.get(code, "").encode())

    async def _pump(self, ws: web.WebSocketResponse, upstream: aiohttp.ClientWebSocketResponse,
                    session: _Session) -> int:
        """Pasa mensajes hasta que algo corta; devuelve el código de cierre para el navegador."""
        config = self.config
        state = {"json_from_server": False}

        async def from_browser() -> int:
            async for message in ws:
                if message.type == aiohttp.WSMsgType.BINARY:
                    if not 0 < len(message.data) <= MAX_AUDIO_BYTES:
                        return CLOSE_BAD_MESSAGE
                    await upstream.send_bytes(message.data)
                    session.audio_in += 1
                elif message.type == aiohttp.WSMsgType.TEXT:
                    forward = browser_message(message.data)
                    if forward is None:
                        session.discarded += 1  # sin una línea de log por mensaje: se cuentan
                        continue
                    await upstream.send_str(json.dumps(forward, ensure_ascii=False))
                    if forward["type"] == "listen" and forward["state"] == "detect":
                        # Que los 2 s sordos de xiaozhi corran ahora (ver arriba, "Después de un texto escrito").
                        await upstream.send_bytes(OPUS_SILENCE)
                elif message.type == aiohttp.WSMsgType.ERROR:
                    # Un mensaje más grande que max_msg_size: aiohttp ya cerró con 1009 (y
                    # puede cancelar el handler enseguida: el código se anota ya).
                    session.close_code = CLOSE_BAD_MESSAGE
                    return CLOSE_BAD_MESSAGE
                else:
                    break
                session.touch()
            return CLOSE_BROWSER_LEFT  # el navegador cerró: no hay a quién avisarle

        async def from_upstream() -> int:
            async for message in upstream:
                if message.type == aiohttp.WSMsgType.BINARY:
                    await ws.send_bytes(message.data)
                    session.audio_out += 1
                elif message.type == aiohttp.WSMsgType.TEXT:
                    is_json, forward = upstream_text_for_browser(message.data)
                    state["json_from_server"] = state["json_from_server"] or is_json
                    if forward:
                        await ws.send_str(message.data)
                else:
                    break
                session.touch()
            if not state["json_from_server"]:
                # Cerró sin contestar el hello: token rechazado, Device-Id faltante, server raro.
                return CLOSE_UPSTREAM_FAILED
            if upstream.close_code in (1000, 1001):
                return CLOSE_SERVER_ENDED
            return CLOSE_UPSTREAM_LOST

        async def watchdog() -> int:
            while True:
                now = session.clock()
                if now - session.started >= config.voice_max_seconds:
                    return CLOSE_TOO_LONG
                if now - session.last_activity >= config.voice_idle_seconds:
                    return CLOSE_IDLE
                left = min(config.voice_max_seconds - (now - session.started),
                           config.voice_idle_seconds - (now - session.last_activity))
                await asyncio.sleep(max(0.05, min(1.0, left)))

        tasks = [
            asyncio.create_task(from_browser(), name="voz-navegador"),
            asyncio.create_task(from_upstream(), name="voz-xiaozhi"),
            asyncio.create_task(watchdog(), name="voz-limites"),
        ]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        task = next(iter(done))
        try:
            return task.result()
        except (ConnectionError, aiohttp.ClientError) as exc:
            # Falló un envío: la punta a la que se le mandaba ya se había ido.
            log.info("Hablar: se cortó una punta (%s)", type(exc).__name__)
            return CLOSE_UPSTREAM_LOST
        except Exception as exc:  # noqa: BLE001 - cualquier otra cosa cierra las dos puntas con su código
            # Sólo el tipo: el mensaje de la excepción puede traer lo que mandó el navegador.
            log.warning("Hablar: falló el puente (%s)", type(exc).__name__)
            return CLOSE_BAD_MESSAGE if task is tasks[0] else CLOSE_UPSTREAM_LOST


def _error(status: int, message: str) -> web.Response:
    return web.json_response({"error": message}, status=status, dumps=lambda data: json.dumps(data, ensure_ascii=False))
