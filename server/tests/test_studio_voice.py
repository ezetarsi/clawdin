"""Hablar desde el navegador: tickets y el puente WebSocket del Studio con xiaozhi-server.

El Studio de verdad (aiohttp en 127.0.0.1) contra un xiaozhi falso en el mismo
proceso. El falso usa lo de verdad donde importa: ``AuthManager`` (core/auth.py)
y ``_handle_auth`` de ``core/websocket_server.py`` (sacado del archivo, sin
importar websockets), así el token y los encabezados que manda el puente son los
que el server acepta. Un test aparte pide el token al ``OTAHandler`` real con la
config que sale de ``server/config.example.yaml``.

Se prueba: tickets (emisión, un solo uso, vencimiento, que no sean el token),
el puente (hello, reenvío de texto y audio en las dos direcciones, lo que se
descarta), los cierres de las dos puntas, una charla a la vez, los límites de
duración e inactividad, y que ni el ticket ni los tokens queden en los logs.
"""

import ast
import asyncio
import importlib
import importlib.util
import json
import logging
import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, XIAOZHI_DIR, have_xiaozhi, xiaozhi_modules  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.deploy import render_config  # noqa: E402
from clawdin.studio_api import app as studio_app  # noqa: E402
from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api import voice_bridge as vb  # noqa: E402
from clawdin.studio_api.access_log import StudioAccessLogger, redact_path  # noqa: E402
from clawdin.studio_api.config import (  # noqa: E402
    DEFAULT_VOICE_DEVICE_ID, DEFAULT_VOICE_OTA_URL, DEFAULT_VOICE_WS_URL, ConfigError, StudioConfig,
)

needs_xiaozhi = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")
AUTH_KEY = "0123456789abcdef0123456789abcdef-prueba"


def run(coro):
    return asyncio.run(coro)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


# --------------------------------------------------------------------------- lo real de xiaozhi
def real_auth_manager_class():
    """``AuthManager`` de core/auth.py (sólo usa la biblioteca estándar)."""
    spec = importlib.util.spec_from_file_location("xiaozhi_core_auth", XIAOZHI_DIR / "core" / "auth.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def real_handle_auth(auth_module):
    """``WebSocketServer._handle_auth`` tal cual está en core/websocket_server.py."""
    path = XIAOZHI_DIR / "core" / "websocket_server.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "WebSocketServer")
    node = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == "_handle_auth")
    # La anotación del parámetro nombra websockets.ServerConnection (no está en el venv).
    namespace = {"AuthenticationError": auth_module.AuthenticationError,
                 "websockets": types.SimpleNamespace(ServerConnection=object)}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace["_handle_auth"]


# --------------------------------------------------------------------------- xiaozhi falso
class FakeXiaozhi:
    """El websocket /xiaozhi/v1/ y el OTA /xiaozhi/ota/ de xiaozhi-server, con lo justo.

    ``mode``: "chat" contesta como en una charla; "close_after_hello" cierra (1000)
    después de saludar; "silent" no contesta nada.
    """

    def __init__(self, mode="chat", auth_key=AUTH_KEY, auth_enabled=True, ota_key=None):
        self.mode = mode
        self.auth_module = real_auth_manager_class()
        self.auth = self.auth_module.AuthManager(secret_key=auth_key)
        # Con otra clave, el OTA firma tokens que el websocket no acepta.
        self.ota_signer = self.auth_module.AuthManager(secret_key=ota_key or auth_key)
        self.handle_auth = real_handle_auth(self.auth_module)
        self.auth_enabled = auth_enabled
        self.headers = []
        self.received = []
        self.ota_requests = []
        self.closed = asyncio.Event()
        self.connected = asyncio.Event()
        self.app = web.Application()
        self.app.router.add_get("/xiaozhi/v1/", self.websocket)
        self.app.router.add_post("/xiaozhi/ota/", self.ota)
        self.server = None

    async def start(self):
        self.server = TestServer(self.app)
        await self.server.start_server()
        return self

    async def stop(self):
        await self.server.close()

    @property
    def ws_url(self):
        return f"ws://127.0.0.1:{self.server.port}/xiaozhi/v1/"

    @property
    def ota_url(self):
        return f"http://127.0.0.1:{self.server.port}/xiaozhi/ota/"

    async def ota(self, request):
        device_id = request.headers.get("Device-Id")
        client_id = request.headers.get("Client-Id")
        self.ota_requests.append({"device_id": device_id, "client_id": client_id, "body": await request.json()})
        token = self.ota_signer.generate_token(client_id, device_id) if self.auth_enabled else ""
        return web.json_response({"websocket": {"url": "wss://clawdin.example.com/xiaozhi/v1/", "token": token},
                                  "firmware": {"version": "0.0.0", "url": ""}})

    async def websocket(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        headers = {name.lower(): value for name, value in request.headers.items()}
        self.headers.append(headers)
        holder = types.SimpleNamespace(request=types.SimpleNamespace(headers=headers))
        server = types.SimpleNamespace(auth_enable=self.auth_enabled, allowed_devices=set(), auth=self.auth)
        try:
            await self.handle_auth(server, holder)
        except self.auth_module.AuthenticationError:
            await ws.send_str("认证失败")  # lo que hace xiaozhi (websocket_server.py)
            await ws.close()
            self.closed.set()
            return ws
        self.connected.set()
        try:
            async for message in ws:
                if message.type == aiohttp.WSMsgType.TEXT:
                    data = json.loads(message.data)
                    self.received.append(data)
                    await self.on_text(ws, data)
                elif message.type == aiohttp.WSMsgType.BINARY:
                    self.received.append(bytes(message.data))
        finally:
            self.closed.set()
        return ws

    async def on_text(self, ws, data):
        if self.mode == "silent":
            return
        kind = data.get("type")
        if kind == "hello":
            await ws.send_json({"type": "hello", "transport": "websocket", "session_id": "sesion-1",
                                "audio_params": data.get("audio_params")})
            if self.mode == "close_after_hello":
                await ws.close(code=1000)
        elif kind == "listen" and data.get("state") in ("stop", "detect"):
            await ws.send_json({"type": "stt", "text": "hola clawdin", "session_id": "sesion-1"})
            await ws.send_json({"type": "tts", "state": "start", "session_id": "sesion-1"})
            await ws.send_json({"type": "llm", "text": "😊", "emotion": "happy", "session_id": "sesion-1"})
            await ws.send_json({"type": "mcp", "payload": {"jsonrpc": "2.0", "method": "tools/call", "id": 1}})
            await ws.send_json({"type": "tts", "state": "sentence_start", "text": "¡Hola!", "session_id": "sesion-1"})
            await ws.send_bytes(b"\x01opus-24k")
            await ws.send_bytes(b"\x02opus-24k")
            await ws.send_json({"type": "tts", "state": "stop", "session_id": "sesion-1"})


def voice_config(tmp_path, fake=None, **overrides):
    (tmp_path / "static").mkdir(exist_ok=True)
    values = {"voice_ws_url": fake.ws_url if fake else "ws://127.0.0.1:9/xiaozhi/v1/",
              "voice_ota_url": fake.ota_url if fake else None}
    values.update(overrides)
    return T.make_config(tmp_path, **values)


def origin(client):
    return {"Origin": f"http://127.0.0.1:{client.server.port}"}


async def ticket_for(client):
    response = await client.post("/api/voice/ticket", headers=T.auth())
    assert response.status == 200, await response.text()
    return (await response.json())["ticket"]


async def open_voice(client, ticket=None):
    ticket = ticket or await ticket_for(client)
    return await client.ws_connect(f"/api/voice/ws?ticket={ticket}", headers=origin(client))


async def receive_until(ws, predicate, timeout=5.0):
    """Mensajes (dict o bytes) hasta que ``predicate`` da True con el último."""
    got = []
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout)
        if message.type == aiohttp.WSMsgType.TEXT:
            got.append(json.loads(message.data))
        elif message.type == aiohttp.WSMsgType.BINARY:
            got.append(bytes(message.data))
        else:
            raise AssertionError(f"se cerró antes de tiempo: {message.type} {ws.close_code}")
        if predicate(got[-1]):
            return got


async def closed_code(ws, timeout=5.0):
    while True:
        message = await asyncio.wait_for(ws.receive(), timeout)
        if message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
            return ws.close_code


# --------------------------------------------------------------------------- tickets
def test_tickets_are_single_use_and_expire():
    clock = Clock()
    book = vb.TicketBook(ttl=30, clock=clock)
    first = book.issue()
    assert len(first) >= 40 and first != book.issue()
    assert book.redeem(first) is True
    assert book.redeem(first) is False, "un solo uso"
    late = book.issue()
    clock.now += 30
    assert book.redeem(late) is False, "venció a los 30 s"
    for bad in (None, "", 123, "x" * 500, first.upper()):
        assert book.redeem(bad) is False
    # Sólo se guarda el hash del ticket, nunca el ticket.
    fresh = book.issue()
    assert all(isinstance(k, bytes) and fresh.encode() not in k for k in book._pending)


def test_only_a_few_tickets_wait_at_the_same_time():
    book = vb.TicketBook(max_pending=3, clock=Clock())
    tickets = [book.issue() for _ in range(5)]
    assert len(book) == 3
    assert not book.redeem(tickets[0]) and not book.redeem(tickets[1])
    assert all(book.redeem(t) for t in tickets[2:])


def test_ticket_needs_the_studio_token_and_is_not_the_token(tmp_path):
    async def go():
        async with T.studio_client(voice_config(tmp_path)) as client:
            assert (await client.post("/api/voice/ticket")).status == 401
            assert (await client.post("/api/voice/ticket", headers=T.auth("z" * 40))).status == 401
            response = await client.post("/api/voice/ticket", headers=T.auth())
            assert response.status == 200
            assert response.headers["Cache-Control"] == "no-store"
            data = await response.json()
            assert data["path"] == "/api/voice/ws" and data["expires_in"] == 30
            assert data["max_seconds"] == 600 and data["idle_seconds"] == 120
            assert data["ticket"] != T.TOKEN and T.TOKEN not in json.dumps(data)
            assert (await client.get("/api/voice/ticket", headers=T.auth())).status == 404  # como el resto de /api

    run(go())


def test_voice_can_be_turned_off(tmp_path):
    async def go():
        async with T.studio_client(voice_config(tmp_path, voice_ws_url=None)) as client:
            response = await client.post("/api/voice/ticket", headers=T.auth())
            assert response.status == 503
            assert "STUDIO_VOICE_WS_URL" in (await response.json())["error"]
            assert (await client.get("/api/voice/ws?ticket=x")).status == 503

    run(go())


def test_the_websocket_needs_a_fresh_ticket_and_the_studio_origin(tmp_path):
    clock = Clock()

    async def go():
        async with T.studio_client(voice_config(tmp_path), clock=clock) as client:
            ws_headers = {"Connection": "Upgrade", "Upgrade": "websocket", "Sec-WebSocket-Version": "13",
                          "Sec-WebSocket-Key": "dGhlIHNhbXBsZSBub25jZQ==", **origin(client)}
            # Sin ticket, con uno inventado o con el token del Studio: 401, sin abrir el WebSocket.
            for query in ("", "?ticket=", "?ticket=inventado", f"?ticket={T.TOKEN}"):
                response = await client.get(f"/api/voice/ws{query}", headers=ws_headers)
                assert response.status == 401, query
            # El token tampoco sirve como Bearer: el WebSocket pide ticket.
            response = await client.get("/api/voice/ws", headers={**ws_headers, **T.auth()})
            assert response.status == 401
            # Vencido.
            ticket = await ticket_for(client)
            clock.now += 31
            assert (await client.get(f"/api/voice/ws?ticket={ticket}", headers=ws_headers)).status == 401
            # Desde otro sitio: 403, y el ticket sigue sin usarse.
            ticket = await ticket_for(client)
            other = {**ws_headers, "Origin": "https://otro-sitio.example"}
            assert (await client.get(f"/api/voice/ws?ticket={ticket}", headers=other)).status == 403
            # No es un WebSocket: 400, y tampoco gasta el ticket.
            assert (await client.get(f"/api/voice/ws?ticket={ticket}")).status == 400
            ws = await client.ws_connect(f"/api/voice/ws?ticket={ticket}", headers=origin(client))
            # Ya usado (y el server de voz no existe: 4502).
            assert await closed_code(ws) == vb.CLOSE_UPSTREAM_FAILED
            assert (await client.get(f"/api/voice/ws?ticket={ticket}", headers=ws_headers)).status == 401

    run(go())


# --------------------------------------------------------------------------- el puente
@needs_xiaozhi
def test_a_whole_turn_goes_through_the_bridge(tmp_path):
    async def go():
        fake = await FakeXiaozhi().start()
        try:
            config = voice_config(tmp_path, fake)
            async with T.studio_client(config) as client:
                ws = await open_voice(client)
                # El hello del navegador se rearma: Opus 16 kHz, 60 ms y sin MCP.
                await ws.send_json({"type": "hello", "version": 3, "features": {"mcp": True},
                                    "audio_params": {"format": "pcm", "sample_rate": 48000}})
                welcome = await receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "hello")
                assert welcome[-1]["session_id"] == "sesion-1"
                assert fake.received[0] == {"type": "hello", "version": 1, "transport": "websocket", "features": {},
                                            "audio_params": vb.BROWSER_AUDIO_PARAMS}

                # Encabezados del aparato virtual: los que pide xiaozhi (el token lo verificó _handle_auth real).
                headers = fake.headers[0]
                assert headers["device-id"] == DEFAULT_VOICE_DEVICE_ID
                assert headers["protocol-version"] == "1"
                assert headers["authorization"].startswith("Bearer ")
                assert fake.ota_requests[0]["client_id"] == headers["client-id"]
                assert fake.ota_requests[0]["body"]["board"]["type"] == "clawdin-studio"
                assert T.TOKEN not in json.dumps(headers)

                # Lo que no es audio ni hello/listen/abort no pasa.
                for junk in ("no es json", "[1, 2]", json.dumps({"type": "mcp", "payload": {}}),
                             json.dumps({"type": "server", "action": "update_config"}),
                             json.dumps({"type": "listen", "state": "detect", "text": "[device_call] decí algo"}),
                             json.dumps({"type": "listen", "state": "otro"})):
                    await ws.send_str(junk)

                # Un turno: listen start, tres tramas de Opus, listen stop.
                await ws.send_json({"type": "listen", "state": "start", "mode": "auto", "session_id": "x"})
                frames = [bytes([i]) * 120 for i in range(1, 4)]
                for frame in frames:
                    await ws.send_bytes(frame)
                await ws.send_json({"type": "listen", "state": "stop"})
                turn = await receive_until(ws, lambda m: isinstance(m, dict) and m.get("state") == "stop")
                assert fake.received[1:] == [{"type": "listen", "state": "start", "mode": "manual"}, *frames,
                                             {"type": "listen", "state": "stop", "mode": "manual"}]
                kinds = [m if isinstance(m, bytes) else (m["type"], m.get("state") or m.get("emotion")) for m in turn]
                assert kinds == [("stt", None), ("tts", "start"), ("llm", "happy"), ("tts", "sentence_start"),
                                 b"\x01opus-24k", b"\x02opus-24k", ("tts", "stop")], "sin el mensaje MCP"
                assert turn[0]["text"] == "hola clawdin" and turn[3]["text"] == "¡Hola!"

                # Escribir en vez de hablar: listen detect con texto.
                await ws.send_json({"type": "listen", "state": "detect", "text": "  ¿qué hora es?  "})
                await receive_until(ws, lambda m: isinstance(m, dict) and m.get("state") == "stop")
                assert fake.received[-1] == {"type": "listen", "state": "detect", "mode": "manual", "text": "¿qué hora es?"}
                await ws.send_json({"type": "abort", "reason": "wake_word_detected"})

                # El navegador cierra: el puente cierra xiaozhi y queda libre.
                await ws.close()
                await asyncio.wait_for(fake.closed.wait(), 5)
                assert fake.received[-1] == {"type": "abort"}
                for _ in range(50):
                    if client.server.app[studio_app.VOICE_BRIDGE_KEY].active is None:
                        break
                    await asyncio.sleep(0.02)
                assert client.server.app[studio_app.VOICE_BRIDGE_KEY].active is None
                assert (await client.post("/api/voice/ticket", headers=T.auth())).status == 200
        finally:
            await fake.stop()

    run(go())


@needs_xiaozhi
def test_one_conversation_at_a_time(tmp_path):
    async def go():
        fake = await FakeXiaozhi().start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                spare = await ticket_for(client)
                first = await open_voice(client)
                await first.send_json({"type": "hello"})
                await receive_until(first, lambda m: isinstance(m, dict) and m.get("type") == "hello")
                response = await client.post("/api/voice/ticket", headers=T.auth())
                assert response.status == 409
                assert "otra pestaña" in (await response.json())["error"]
                second = await open_voice(client, spare)
                assert await closed_code(second) == vb.CLOSE_BUSY
                # La primera sigue andando.
                await first.send_json({"type": "listen", "state": "stop"})
                await receive_until(first, lambda m: isinstance(m, dict) and m.get("type") == "stt")
                await first.close()
        finally:
            await fake.stop()

    run(go())


@needs_xiaozhi
def test_when_xiaozhi_ends_the_chat_the_browser_hears_it(tmp_path):
    async def go():
        fake = await FakeXiaozhi(mode="close_after_hello").start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                ws = await open_voice(client)
                await ws.send_json({"type": "hello"})
                assert await closed_code(ws) == vb.CLOSE_SERVER_ENDED
        finally:
            await fake.stop()

    run(go())


@needs_xiaozhi
def test_a_rejected_token_or_a_missing_server_is_explained(tmp_path):
    async def go():
        # xiaozhi pide token y el puente no lo pidió (OTA apagado en el Studio): "认证失败" y cierre.
        fake = await FakeXiaozhi().start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake, voice_ota_url=None)) as client:
                ws = await open_voice(client)
                assert await closed_code(ws) == vb.CLOSE_UPSTREAM_FAILED
                assert fake.headers and "authorization" not in fake.headers[0]
        finally:
            await fake.stop()
        # Un token firmado con otra clave.
        fake = await FakeXiaozhi(ota_key="otra-clave-0123456789abcdef").start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                ws = await open_voice(client)
                assert await closed_code(ws) == vb.CLOSE_UPSTREAM_FAILED
        finally:
            await fake.stop()
        # Sin server de voz (nadie escucha en el puerto 9).
        async with T.studio_client(voice_config(tmp_path)) as client:
            ws = await open_voice(client)
            assert await closed_code(ws) == vb.CLOSE_UPSTREAM_FAILED

    run(go())


@needs_xiaozhi
def test_limits_close_both_ends(tmp_path):
    async def go():
        fake = await FakeXiaozhi(mode="silent").start()
        try:
            # Inactividad: nadie manda nada.
            config = voice_config(tmp_path, fake, voice_idle_seconds=0.3, voice_max_seconds=30)
            async with T.studio_client(config) as client:
                ws = await open_voice(client)
                assert await closed_code(ws) == vb.CLOSE_IDLE
                await asyncio.wait_for(fake.closed.wait(), 5)
            # Duración: aunque haya actividad.
            fake.closed.clear()
            config = voice_config(tmp_path, fake, voice_idle_seconds=10, voice_max_seconds=0.6)
            async with T.studio_client(config) as client:
                ws = await open_voice(client)
                code = None
                for _ in range(40):
                    await ws.send_json({"type": "listen", "state": "start"})
                    try:
                        message = await asyncio.wait_for(ws.receive(), 0.05)
                    except asyncio.TimeoutError:
                        continue
                    if message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED):
                        code = ws.close_code
                        break
                assert code == vb.CLOSE_TOO_LONG
                await asyncio.wait_for(fake.closed.wait(), 5)
            # Audio que no puede ser una trama de Opus.
            fake.closed.clear()
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                ws = await open_voice(client)
                await ws.send_bytes(b"\x00" * (vb.MAX_AUDIO_BYTES + 1))
                assert await closed_code(ws) == vb.CLOSE_BAD_MESSAGE
                await asyncio.wait_for(fake.closed.wait(), 5)
        finally:
            await fake.stop()

    run(go())


@needs_xiaozhi
def test_shutting_down_the_studio_closes_the_chat(tmp_path):
    async def go():
        fake = await FakeXiaozhi().start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                ws = await open_voice(client)
                await ws.send_json({"type": "hello"})
                await receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "hello")
                await client.server.app[studio_app.VOICE_BRIDGE_KEY].shutdown(client.server.app)
                assert await closed_code(ws) == vb.CLOSE_GOING_AWAY
                await asyncio.wait_for(fake.closed.wait(), 5)
        finally:
            await fake.stop()

    run(go())


@needs_xiaozhi
def test_logs_have_no_ticket_and_no_token(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    seen = {}

    async def go():
        fake = await FakeXiaozhi().start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                ticket = await ticket_for(client)
                ws = await open_voice(client, ticket)
                await ws.send_json({"type": "hello"})
                await receive_until(ws, lambda m: isinstance(m, dict) and m.get("type") == "hello")
                await ws.send_json({"type": "listen", "state": "detect", "text": "un secreto que dije"})
                await receive_until(ws, lambda m: isinstance(m, dict) and m.get("state") == "stop")
                await ws.close()
                await asyncio.wait_for(fake.closed.wait(), 5)
                await asyncio.sleep(0.1)
                seen["ticket"] = ticket
                seen["device_token"] = fake.headers[0]["authorization"].split(" ", 1)[1]
        finally:
            await fake.stop()

    run(go())
    text = caplog.text
    assert "Hablar: charla abierta" in text and "Hablar: charla cerrada" in text
    for secret in (seen["ticket"], seen["device_token"], T.TOKEN, "un secreto que dije"):
        assert secret not in text


def test_the_access_log_never_writes_the_query():
    assert redact_path("/api/voice/ws", "ticket=abc") == "/api/voice/ws?…"
    assert redact_path("/api/health", "") == "/api/health"
    records = []
    logger = logging.getLogger("prueba.acceso")
    handler = logging.Handler()
    handler.emit = lambda record: records.append(record.getMessage())
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        request = types.SimpleNamespace(remote="203.0.113.5", method="GET", path="/api/voice/ws",
                                        query_string="ticket=SUPER-SECRETO")
        response = types.SimpleNamespace(status=101, body_length=0)
        StudioAccessLogger(logger, "").log(request, response, 0.25)
    finally:
        logger.removeHandler(handler)
    assert records == ['203.0.113.5 "GET /api/voice/ws?…" 101 0 0.250s']


# --------------------------------------------------------------------------- el OTA real
@needs_xiaozhi
def test_the_real_ota_gives_a_token_the_real_websocket_server_accepts(tmp_path, monkeypatch):
    """El token que pide el puente (con la config de Clawdin) lo acepta _handle_auth de xiaozhi."""
    env = {"CLAWDIN_DOMAIN": "clawdin.example.com", "CLAWDIN_AUTH_KEY": AUTH_KEY,
           "ANTHROPIC_API_KEY": "sk-ant-api03-prueba", "GROQ_API_KEY": "gsk_prueba"}
    template = (SERVER_DIR / "config.example.yaml").read_text(encoding="utf-8")
    rendered = render_config.render(template, env)
    assert not rendered.errors, rendered.errors
    base = render_config.yaml.safe_load((XIAOZHI_DIR / "config.yaml").read_text(encoding="utf-8"))
    server_config = render_config.merge_configs(base, rendered.config)
    assert server_config["server"]["auth"]["enabled"] is True
    monkeypatch.chdir(tmp_path)  # el OTA mira <cwd>/data/bin
    with xiaozhi_modules():
        util = types.ModuleType("core.utils.util")
        util.get_local_ip = lambda: "127.0.0.1"
        util.get_vision_url = lambda config: "https://clawdin.example.com/mcp/vision/explain"
        sys.modules["core.utils.util"] = util
        ota_module = importlib.import_module("core.api.ota_handler")
        handler = ota_module.OTAHandler(server_config)
    ota_app = web.Application()
    ota_app.router.add_post("/xiaozhi/ota/", handler.handle_post)
    auth_module = real_auth_manager_class()
    handle_auth = real_handle_auth(auth_module)

    async def go():
        server = TestServer(ota_app)
        await server.start_server()
        try:
            async with aiohttp.ClientSession() as http:
                url = f"http://127.0.0.1:{server.port}/xiaozhi/ota/"
                token = await vb.fetch_device_token(http, url, DEFAULT_VOICE_DEVICE_ID, "cliente-1")
        finally:
            await server.close()
        assert token
        ws_server = types.SimpleNamespace(
            auth_enable=True, allowed_devices=set(),
            auth=auth_module.AuthManager(secret_key=server_config["server"]["auth_key"]))

        def holder(**headers):
            return types.SimpleNamespace(request=types.SimpleNamespace(headers=headers))

        await handle_auth(ws_server, holder(**{"device-id": DEFAULT_VOICE_DEVICE_ID, "client-id": "cliente-1",
                                               "authorization": f"Bearer {token}"}))
        with pytest.raises(auth_module.AuthenticationError):
            await handle_auth(ws_server, holder(**{"device-id": DEFAULT_VOICE_DEVICE_ID, "client-id": "otro",
                                                   "authorization": f"Bearer {token}"}))
        # El modelo del aparato virtual no tiene firmware: el OTA nunca le ofrece una versión.
        assert not (tmp_path / "data" / "bin").exists() or not list((tmp_path / "data" / "bin").glob("clawdin-studio_*"))

    run(go())


# --------------------------------------------------------------------------- config y encabezados
def test_voice_config_from_the_environment(tmp_path):
    base = {"STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "studio")}
    config = StudioConfig.from_env(base)
    assert config.voice_ws_url == DEFAULT_VOICE_WS_URL == "ws://xiaozhi:8000/xiaozhi/v1/"
    assert config.voice_ota_url == DEFAULT_VOICE_OTA_URL == "http://xiaozhi:8003/xiaozhi/ota/"
    assert (config.voice_max_seconds, config.voice_idle_seconds) == (600, 120)
    off = StudioConfig.from_env({**base, "STUDIO_VOICE_WS_URL": "none", "STUDIO_VOICE_OTA_URL": "none"})
    assert off.voice_ws_url is None and off.voice_ota_url is None
    lan = StudioConfig.from_env({**base, "STUDIO_VOICE_WS_URL": "ws://192.168.1.50:8000/xiaozhi/v1/",
                                 "STUDIO_VOICE_DEVICE_ID": "02:00:00:00:00:07", "STUDIO_VOICE_MAX_SECONDS": "300",
                                 "STUDIO_VOICE_IDLE_SECONDS": "60"})
    assert lan.voice_ws_url.startswith("ws://192.168.1.50") and lan.voice_device_id == "02:00:00:00:00:07"
    assert (lan.voice_max_seconds, lan.voice_idle_seconds) == (300, 60)
    for bad in ({"STUDIO_VOICE_WS_URL": "http://xiaozhi:8000/"}, {"STUDIO_VOICE_OTA_URL": "ftp://x/"},
                {"STUDIO_VOICE_DEVICE_ID": "a b"}, {"STUDIO_VOICE_MAX_SECONDS": "5"},
                {"STUDIO_VOICE_IDLE_SECONDS": "9000"}, {"STUDIO_VOICE_IDLE_SECONDS": "mucho"}):
        with pytest.raises(ConfigError):
            StudioConfig.from_env({**base, **bad})


def test_the_page_may_use_the_microphone_and_nobody_else_can(tmp_path):
    async def go():
        async with T.studio_client(voice_config(tmp_path)) as client:
            page = await client.get("/")
            policy = page.headers["Permissions-Policy"]
            directives = dict(part.strip().split("=", 1) for part in policy.split(","))
            assert directives["microphone"] == "(self)"
            assert directives["camera"] == "()" and directives["geolocation"] == "()"
            assert "serial" not in directives, "Web Serial (Firmware y Consola) queda como viene"
            # connect-src 'self' alcanza para el wss:// del mismo origen (CSP nivel 3).
            assert "connect-src 'self'" in page.headers["Content-Security-Policy"]

    run(go())


def test_the_dev_server_sends_the_same_permissions_policy():
    """La página se probó en el navegador con studio/tools/dev_server.mjs: mismos permisos que la API."""
    text = (SERVER_DIR.parent / "studio" / "tools" / "dev_server.mjs").read_text(encoding="utf-8")
    match = re.search(r"export const PERMISSIONS_POLICY = '([^']+)';", text)
    assert match, "cambió la forma de PERMISSIONS_POLICY en dev_server.mjs"
    assert match.group(1) == studio_app.PERMISSIONS_POLICY


def test_the_capture_worklet_is_served_as_javascript(tmp_path):
    """talk.js lo carga con audioWorklet.addModule (no es un import: el contrato de la página no lo ve)."""
    talk = (SERVER_DIR.parent / "studio" / "js" / "talk.js").read_text(encoding="utf-8")
    assert "new URL('./talk-worklet.js', import.meta.url)" in talk

    async def go():
        config = T.make_config(tmp_path, static_dir=SERVER_DIR.parent / "studio")
        async with T.studio_client(config) as client:
            response = await client.get("/js/talk-worklet.js")
            assert response.status == 200
            assert response.headers["Content-Type"].split(";")[0] == "text/javascript"
            assert "registerProcessor('clawdin-capture'" in await response.text()

    run(go())


# --------------------------------------------------------------------------- la página de verdad
NODE = shutil.which("node")
VOICE_CLIENT = Path(__file__).with_name("studio_voice_client.mjs")


def _node_major():
    if NODE is None:
        return None
    try:
        out = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"v(\d+)\.", out.strip())
    return int(match.group(1)) if match else None


@needs_xiaozhi
@pytest.mark.skipif((_node_major() or 0) < 22, reason="hace falta Node 22 o más nuevo (WebSocket global)")
def test_the_real_talk_page_code_through_the_real_bridge(tmp_path):
    """studio/js/talk.js en Node, con el WebSocket de Node, contra el Studio y un xiaozhi falso."""
    result = {}

    async def go():
        fake = await FakeXiaozhi().start()
        try:
            async with T.studio_client(voice_config(tmp_path, fake)) as client:
                cmd = [NODE, str(VOICE_CLIENT), str(client.make_url("/")), T.TOKEN]
                proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, encoding="utf-8",
                                               errors="replace", timeout=120)
                assert proc.returncode == 0, f"el cliente falló:\n{proc.stdout}\n{proc.stderr}"
                result["report"] = json.loads(proc.stdout.strip().splitlines()[-1])
                await asyncio.wait_for(fake.closed.wait(), 5)
                result["received"] = list(fake.received)
        finally:
            await fake.stop()

    run(go())
    report, received = result["report"], result["received"]
    assert report["socket_url"].startswith("ws://127.0.0.1:") and report["socket_url"].endswith("/api/voice/ws?ticket=…")
    # Lo que le llegó a xiaozhi: el saludo, el turno con las tramas en orden y el texto escrito.
    assert received[0]["audio_params"] == vb.BROWSER_AUDIO_PARAMS
    assert received[1] == {"type": "listen", "state": "start", "mode": "manual"}
    frames = received[2:2 + report["encoded"]]
    assert [len(f) for f in frames] == report["packets"], "cada trama de Opus, entera y en orden"
    assert all(isinstance(f, bytes) for f in frames) and report["encoded"] >= 10
    assert received[2 + report["encoded"]] == {"type": "listen", "state": "stop", "mode": "manual"}
    assert received[-1] == {"type": "listen", "state": "detect", "mode": "manual", "text": "¿qué hora es?"}
    # Lo que vio la página.
    assert report["decoded"] == ["\x01opus-24k", "\x02opus-24k"]
    assert report["statuses"][:4] == ["connecting", "ready", "listening", "thinking"]
    assert report["statuses"][-2:] == ["speaking", "ready"]
    assert report["transcript"] == [["user", "hola clawdin"], ["clawdin", "¡Hola!"],
                                    ["user", "hola clawdin"], ["clawdin", "¡Hola!"]]
    assert report["track_stopped"] is True
