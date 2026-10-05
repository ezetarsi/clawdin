"""Cliente MQTT 3.1.1 mínimo, sincrónico, sobre TLS (o TCP sólo para localhost).

Lo justo para el hook del relay: CONNECT con usuario y clave, SUBSCRIBE,
PUBLISH QoS 0 y 1 (espera el PUBACK), recibir PUBLISH (contesta PUBACK a los
QoS 1), PINGREQ cuando hace falta y DISCONNECT. Sin QoS 2, sin sesiones
persistentes (clean session siempre) y sin reconexión: cada hook abre una
conexión, hace lo suyo y la cierra.

¿Por qué no paho-mqtt? El hook corre con el Python del sistema
(C:\\Program Files\\Python312 en Windows) cada vez que Claude Code pide un
permiso: sin dependencias no hay nada que instalar ni que se rompa al
actualizar, y el protocolo que hace falta entra en 250 líneas.

TLS: ssl.create_default_context() (verifica el certificado y el nombre del
broker con los certificados del sistema; en Windows, los de Windows). Se puede
pasar un ca_file para un broker con su propia CA. Sin TLS sólo se acepta
127.0.0.1 / localhost (el broker falso de los tests y de --self-test).

Sólo biblioteca estándar.
"""

from __future__ import annotations

import socket
import ssl
import struct
import time
from collections import deque

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, PINGREQ, PINGRESP, DISCONNECT = 8, 9, 12, 13, 14

MAX_PACKET = 64 * 1024  # el relay usa mensajes de menos de 1 KB
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")

CONNACK_ERRORS = {
    1: "el broker no acepta MQTT 3.1.1",
    2: "el broker rechazó el client id",
    3: "el broker no está disponible",
    4: "usuario o clave incorrectos",
    5: "no autorizado",
}


class MqttError(Exception):
    pass


def _encode_length(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def _utf8(text: str) -> bytes:
    raw = text.encode("utf-8")
    if len(raw) > 0xFFFF:
        raise MqttError("texto demasiado largo para MQTT")
    return struct.pack("!H", len(raw)) + raw


def packet(kind: int, flags: int, body: bytes) -> bytes:
    return bytes([(kind << 4) | flags]) + _encode_length(len(body)) + body


def connect_packet(client_id: str, username: str | None, password: str | None, keepalive: int,
                   will: tuple[str, bytes, int, bool] | None = None) -> bytes:
    flags = 0x02  # clean session
    payload = _utf8(client_id)
    if will is not None:
        topic, message, qos, retain = will
        flags |= 0x04 | (qos << 3) | (0x20 if retain else 0)
        payload += _utf8(topic) + struct.pack("!H", len(message)) + message
    if username:
        flags |= 0x80
        payload += _utf8(username)
        if password:
            flags |= 0x40
            payload += struct.pack("!H", len(password.encode("utf-8"))) + password.encode("utf-8")
    body = _utf8("MQTT") + bytes([4, flags]) + struct.pack("!H", keepalive) + payload
    return packet(CONNECT, 0, body)


class MiniMqtt:
    """Una conexión MQTT. Todos los métodos son bloqueantes y con tiempo límite."""

    def __init__(self, host: str, port: int, *, client_id: str, username: str | None = None,
                 password: str | None = None, tls: bool = True, ca_file: str | None = None,
                 keepalive: int = 30, timeout: float = 8.0,
                 will: tuple[str, bytes, int, bool] | None = None):
        if not tls and host not in LOCAL_HOSTS:
            raise MqttError("sin TLS sólo se permite un broker en esta compu (127.0.0.1)")
        self.host = host
        self.port = int(port)
        self.client_id = client_id
        self.username = username
        self.password = password
        self.tls = tls
        self.ca_file = ca_file or None
        self.keepalive = keepalive
        self.timeout = timeout
        self.will = will
        self.sock: socket.socket | None = None
        self._buf = bytearray()
        self._inbox: deque[tuple[str, bytes, bool]] = deque()
        self._next_id = 0
        self._last_send = 0.0

    # ------------------------------------------------------------ conexión

    def connect(self) -> None:
        deadline = time.monotonic() + self.timeout
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        try:
            if self.tls:
                ctx = ssl.create_default_context(cafile=self.ca_file)
                ctx.minimum_version = ssl.TLSVersion.TLSv1_2
                sock = ctx.wrap_socket(raw, server_hostname=self.host)
            else:
                sock = raw
        except Exception:
            raw.close()
            raise
        self.sock = sock
        self._send(connect_packet(self.client_id, self.username, self.password, self.keepalive, self.will))
        kind, _flags, body = self._read_packet(deadline)
        if kind != CONNACK or len(body) != 2:
            self.close()
            raise MqttError("el broker no contestó CONNACK")
        if body[1] != 0:
            self.close()
            raise MqttError(CONNACK_ERRORS.get(body[1], f"CONNACK con código {body[1]}"))

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
        self.sock = None

    def disconnect(self) -> None:
        if self.sock is None:
            return
        try:
            self._send(packet(DISCONNECT, 0, b""))
        except OSError:
            pass
        self.close()

    def __enter__(self) -> "MiniMqtt":
        self.connect()
        return self

    def __exit__(self, *exc) -> None:
        self.disconnect()

    # ------------------------------------------------------------ operaciones

    def subscribe(self, topics: list[tuple[str, int]]) -> list[int]:
        pid = self._packet_id()
        body = struct.pack("!H", pid) + b"".join(_utf8(t) + bytes([q]) for t, q in topics)
        self._send(packet(SUBSCRIBE, 0x02, body))
        _flags, ack = self._wait_ack(SUBACK, pid)
        codes = list(ack[2:])
        if any(code == 0x80 for code in codes):
            raise MqttError("el broker no dejó suscribirse (¿permisos del usuario en el broker?)")
        return codes

    def publish(self, topic: str, payload: bytes, qos: int = 1, retain: bool = False) -> None:
        if qos not in (0, 1):
            raise MqttError("sólo QoS 0 o 1")
        flags = (qos << 1) | (1 if retain else 0)
        body = _utf8(topic)
        pid = 0
        if qos:
            pid = self._packet_id()
            body += struct.pack("!H", pid)
        self._send(packet(PUBLISH, flags, body + payload))
        if qos:
            self._wait_ack(PUBACK, pid)

    def wait_message(self, timeout: float) -> tuple[str, bytes, bool] | None:
        """El próximo PUBLISH que llegue: (tópico, payload, retenido), o None."""
        if self._inbox:
            return self._inbox.popleft()
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                self._pump(deadline)
            except TimeoutError:
                return None
            if self._inbox:
                return self._inbox.popleft()

    # ------------------------------------------------------------ interno

    def _packet_id(self) -> int:
        self._next_id = self._next_id % 0xFFFF + 1
        return self._next_id

    def _send(self, data: bytes) -> None:
        if self.sock is None:
            raise MqttError("no hay conexión")
        self.sock.settimeout(self.timeout)
        self.sock.sendall(data)
        self._last_send = time.monotonic()

    def _wait_ack(self, kind: int, pid: int) -> tuple[int, bytes]:
        deadline = time.monotonic() + self.timeout
        while True:
            got, flags, body = self._read_packet(deadline)
            if got == kind and len(body) >= 2 and struct.unpack("!H", body[:2])[0] == pid:
                return flags, body
            self._handle(got, flags, body)

    def _pump(self, deadline: float) -> None:
        """Lee un paquete (o manda PINGREQ si hace falta) antes de `deadline`."""
        ping_every = max(1.0, self.keepalive / 2)
        while True:
            now = time.monotonic()
            if now >= deadline:
                raise TimeoutError
            if self.keepalive and now - self._last_send >= ping_every:
                self._send(packet(PINGREQ, 0, b""))
            step = min(deadline, self._last_send + ping_every) if self.keepalive else deadline
            try:
                kind, flags, body = self._read_packet(step)
            except TimeoutError:
                continue
            self._handle(kind, flags, body)
            return

    def _handle(self, kind: int, flags: int, body: bytes) -> None:
        if kind == PUBLISH:
            qos = (flags >> 1) & 0x03
            if len(body) < 2:
                raise MqttError("PUBLISH roto")
            tlen = struct.unpack("!H", body[:2])[0]
            if len(body) < 2 + tlen:
                raise MqttError("PUBLISH roto")
            topic = body[2:2 + tlen].decode("utf-8", "replace")
            rest = body[2 + tlen:]
            if qos:
                if len(rest) < 2:
                    raise MqttError("PUBLISH roto")
                pid = rest[:2]
                rest = rest[2:]
                self._send(packet(PUBACK, 0, pid))
            self._inbox.append((topic, bytes(rest), bool(flags & 0x01)))
        # PINGRESP, PUBACK viejos, etc.: nada que hacer.

    def _read_packet(self, deadline: float) -> tuple[int, int, bytes]:
        # Un paquete se saca del buffer sólo cuando llegó entero: si se vence
        # el plazo a la mitad, lo leído queda para la próxima vuelta.
        while True:
            parsed = self._parse_buffer()
            if parsed is not None:
                return parsed
            self._receive(deadline)

    def _parse_buffer(self) -> tuple[int, int, bytes] | None:
        buf = self._buf
        if len(buf) < 2:
            return None
        length = 0
        multiplier = 1
        pos = 1
        while True:
            if pos >= len(buf):
                return None
            byte = buf[pos]
            length += (byte & 0x7F) * multiplier
            pos += 1
            if not byte & 0x80:
                break
            if pos > 4:
                raise MqttError("largo de paquete inválido")
            multiplier *= 128
        if length > MAX_PACKET:
            raise MqttError(f"paquete de {length} bytes: demasiado grande")
        if len(buf) < pos + length:
            return None
        header = buf[0]
        body = bytes(buf[pos:pos + length])
        del buf[:pos + length]
        return header >> 4, header & 0x0F, body

    def _receive(self, deadline: float) -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        if self.sock is None:
            raise MqttError("no hay conexión")
        self.sock.settimeout(remaining)
        try:
            chunk = self.sock.recv(4096)
        except (socket.timeout, TimeoutError):
            raise TimeoutError from None
        except ssl.SSLWantReadError:
            return
        if not chunk:
            raise MqttError("el broker cerró la conexión")
        self._buf += chunk
