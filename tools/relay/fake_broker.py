"""Broker MQTT 3.1.1 falso, en proceso (asyncio en un hilo aparte).

Para los tests del relay y para `clawdin_relay.py --self-test`: escucha sólo en
127.0.0.1, sin TLS. Hace lo que usan el hook y el aparato:
  - CONNECT con usuario y clave (opcional) y última voluntad (LWT);
  - SUBSCRIBE con comodines + y #, QoS 0 y 1 (lo pedido como QoS 2 se baja a 1);
  - PUBLISH QoS 0 y 1 con PUBACK, mensajes retenidos (vacío = borrar);
  - permisos por usuario y tópico, como los de HiveMQ Cloud o EMQX (una
    publicación no permitida se descarta, una suscripción no permitida da 0x80);
  - PINGREQ, DISCONNECT, y la LWT si la conexión se corta sin DISCONNECT.

Para los tests: `published` (todo lo que se publicó), `inject()` (publicar
desde afuera) y `drop()` (cortar a un cliente como si se cayera el WiFi).

Sólo biblioteca estándar.
"""

from __future__ import annotations

import asyncio
import struct
import threading
from dataclasses import dataclass, field

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 12, 13, 14


def topic_matches(pattern: str, topic: str) -> bool:
    p = pattern.split("/")
    t = topic.split("/")
    for i, part in enumerate(p):
        if part == "#":
            return True
        if i >= len(t):
            return False
        if part != "+" and part != t[i]:
            return False
    return len(p) == len(t)


def _length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _packet(kind: int, flags: int, body: bytes) -> bytes:
    return bytes([(kind << 4) | flags]) + _length(len(body)) + body


def _str(data: bytes, pos: int) -> tuple[str, int]:
    n = struct.unpack("!H", data[pos:pos + 2])[0]
    return data[pos + 2:pos + 2 + n].decode("utf-8"), pos + 2 + n


def _bin(data: bytes, pos: int) -> tuple[bytes, int]:
    n = struct.unpack("!H", data[pos:pos + 2])[0]
    return data[pos + 2:pos + 2 + n], pos + 2 + n


@dataclass
class Published:
    client_id: str
    topic: str
    payload: bytes
    retain: bool
    qos: int


@dataclass
class _Client:
    client_id: str
    username: str | None
    writer: asyncio.StreamWriter
    subs: dict[str, int] = field(default_factory=dict)
    will: tuple[str, bytes, int, bool] | None = None
    next_id: int = 0


class FakeBroker:
    """`users`: {usuario: clave} (None = sin autenticación).
    `acl`: {usuario: {"pub": [filtros], "sub": [filtros]}} (None = todo permitido)."""

    def __init__(self, users: dict[str, str] | None = None, acl: dict | None = None):
        self.users = users
        self.acl = acl
        self.port = 0
        self.published: list[Published] = []
        self.retained: dict[str, tuple[bytes, int]] = {}
        self.connections = 0
        self._clients: dict[str, _Client] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._server: asyncio.base_events.Server | None = None
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ ciclo de vida

    def start(self) -> int:
        self._thread = threading.Thread(target=self._run, name="fake-mqtt-broker", daemon=True)
        self._thread.start()
        if not self._ready.wait(10):
            raise RuntimeError("el broker falso no arrancó")
        return self.port

    def _run(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)

        async def boot() -> None:
            self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
            self.port = self._server.sockets[0].getsockname()[1]
            self._ready.set()

        loop.run_until_complete(boot())
        try:
            loop.run_forever()
        finally:
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.close()

    def stop(self) -> None:
        loop = self._loop
        if loop is None:
            return

        async def shutdown() -> None:
            if self._server is not None:
                self._server.close()
            for client in list(self._clients.values()):
                client.writer.close()

        try:
            asyncio.run_coroutine_threadsafe(shutdown(), loop).result(5)
        except Exception:
            pass
        loop.call_soon_threadsafe(loop.stop)
        if self._thread is not None:
            self._thread.join(5)
        self._loop = None

    def __enter__(self) -> "FakeBroker":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()

    # ------------------------------------------------------------ para los tests

    def inject(self, topic: str, payload: bytes, retain: bool = False, qos: int = 1) -> None:
        """Publica como si lo hiciera otro cliente (sin permisos)."""
        asyncio.run_coroutine_threadsafe(
            self._route("(test)", topic, payload, qos, retain), self._loop).result(5)

    def drop(self, client_id: str) -> bool:
        """Corta la conexión de un cliente sin DISCONNECT (dispara su LWT)."""

        async def do() -> bool:
            client = self._clients.get(client_id)
            if client is None:
                return False
            client.writer.transport.abort()
            return True

        return asyncio.run_coroutine_threadsafe(do(), self._loop).result(5)

    def messages(self, topic: str) -> list[Published]:
        with self._lock:
            return [m for m in self.published if m.topic == topic]

    def client_ids(self) -> list[str]:
        return list(self._clients)

    # ------------------------------------------------------------ protocolo

    def _allowed(self, username: str | None, action: str, topic: str) -> bool:
        if self.acl is None:
            return True
        rules = self.acl.get(username or "", {})
        return any(topic_matches(pattern, topic) for pattern in rules.get(action, []))

    def _sub_allowed(self, username: str | None, pattern: str) -> bool:
        if self.acl is None:
            return True
        rules = self.acl.get(username or "", {})
        return pattern in rules.get("sub", []) or any(
            topic_matches(rule, pattern) for rule in rules.get("sub", []) if "+" not in pattern and "#" not in pattern)

    async def _read(self, reader: asyncio.StreamReader) -> tuple[int, int, bytes]:
        header = (await reader.readexactly(1))[0]
        length = 0
        multiplier = 1
        for _ in range(4):
            byte = (await reader.readexactly(1))[0]
            length += (byte & 0x7F) * multiplier
            if not byte & 0x80:
                break
            multiplier *= 128
        body = await reader.readexactly(length) if length else b""
        return header >> 4, header & 0x0F, body

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        client: _Client | None = None
        clean = False
        try:
            kind, _flags, body = await asyncio.wait_for(self._read(reader), 10)
            if kind != CONNECT:
                return
            client = self._handle_connect(body, writer)
            if client is None:
                await writer.drain()
                return
            self.connections += 1
            while True:
                kind, flags, body = await self._read(reader)
                if kind == PUBLISH:
                    await self._handle_publish(client, flags, body)
                elif kind == SUBSCRIBE:
                    await self._handle_subscribe(client, body)
                elif kind == PINGREQ:
                    writer.write(_packet(PINGRESP, 0, b""))
                elif kind == DISCONNECT:
                    clean = True
                    return
                # PUBACK de los clientes: nada que hacer.
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.TimeoutError, OSError):
            pass
        finally:
            if client is not None and self._clients.get(client.client_id) is client:
                del self._clients[client.client_id]
                if not clean and client.will is not None:
                    topic, message, qos, retain = client.will
                    await self._route(client.client_id, topic, message, qos, retain)
            try:
                writer.close()
            except Exception:
                pass

    def _handle_connect(self, body: bytes, writer: asyncio.StreamWriter) -> _Client | None:
        name, pos = _str(body, 0)
        level, flags = body[pos], body[pos + 1]
        pos += 4  # nivel, flags, keepalive
        if name != "MQTT" or level != 4:
            writer.write(_packet(CONNACK, 0, bytes([0, 1])))
            return None
        client_id, pos = _str(body, pos)
        will = None
        if flags & 0x04:
            will_topic, pos = _str(body, pos)
            will_message, pos = _bin(body, pos)
            will = (will_topic, will_message, (flags >> 3) & 0x03, bool(flags & 0x20))
        username = password = None
        if flags & 0x80:
            username, pos = _str(body, pos)
        if flags & 0x40:
            raw, pos = _bin(body, pos)
            password = raw.decode("utf-8")
        if self.users is not None and self.users.get(username or "") != password:
            writer.write(_packet(CONNACK, 0, bytes([0, 4])))
            return None
        old = self._clients.get(client_id)
        if old is not None:
            old.will = None  # mismo client id: el viejo se va sin LWT
            old.writer.transport.abort()
        client = _Client(client_id, username, writer, will=will)
        self._clients[client_id] = client
        writer.write(_packet(CONNACK, 0, bytes([0, 0])))
        return client

    async def _handle_publish(self, client: _Client, flags: int, body: bytes) -> None:
        qos = (flags >> 1) & 0x03
        retain = bool(flags & 0x01)
        topic, pos = _str(body, 0)
        if qos:
            pid = body[pos:pos + 2]
            pos += 2
            client.writer.write(_packet(PUBACK, 0, pid))
        payload = body[pos:]
        if self._allowed(client.username, "pub", topic):
            await self._route(client.client_id, topic, payload, min(qos, 1), retain)

    async def _handle_subscribe(self, client: _Client, body: bytes) -> None:
        pid = body[:2]
        pos = 2
        granted = []
        new = []
        while pos < len(body):
            pattern, pos = _str(body, pos)
            qos = min(body[pos], 1)
            pos += 1
            if self._sub_allowed(client.username, pattern):
                client.subs[pattern] = qos
                granted.append(qos)
                new.append(pattern)
            else:
                granted.append(0x80)
        client.writer.write(_packet(SUBACK, 0, pid + bytes(granted)))
        for topic, (payload, qos) in list(self.retained.items()):
            for pattern in new:
                if topic_matches(pattern, topic):
                    self._deliver(client, topic, payload, min(qos, client.subs[pattern]), True)
                    break

    async def _route(self, sender: str, topic: str, payload: bytes, qos: int, retain: bool) -> None:
        with self._lock:
            self.published.append(Published(sender, topic, payload, retain, qos))
        if retain:
            if payload:
                self.retained[topic] = (payload, qos)
            else:
                self.retained.pop(topic, None)
        for client in list(self._clients.values()):
            best = -1
            for pattern, sub_qos in client.subs.items():
                if topic_matches(pattern, topic):
                    best = max(best, sub_qos)
            if best >= 0:
                self._deliver(client, topic, payload, min(qos, best), False)
                try:
                    await client.writer.drain()
                except (ConnectionError, OSError):
                    pass

    def _deliver(self, client: _Client, topic: str, payload: bytes, qos: int, retain: bool) -> None:
        raw = topic.encode("utf-8")
        body = struct.pack("!H", len(raw)) + raw
        if qos:
            client.next_id = client.next_id % 0xFFFF + 1
            body += struct.pack("!H", client.next_id)
        flags = (qos << 1) | (1 if retain else 0)
        try:
            client.writer.write(_packet(PUBLISH, flags, body + payload))
        except (ConnectionError, OSError, RuntimeError):
            pass
