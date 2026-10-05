"""Formato de los mensajes del relay de Clawdin (versión 1).

JSON chico (como mucho 1024 bytes), plano (sin objetos ni listas adentro),
firmado con HMAC-SHA256 y una clave compartida de 32 bytes entre la PC y el
aparato. El detalle está en docs/relay.md; el C++ del aparato
(firmware/clawdin/relay/relay_protocol.cc) hace exactamente lo mismo y los dos
se prueban con firmware/clawdin/tests/relay_vectors.json.

Tópicos, por aparato:
    clawdin/<aparato>/req       PC -> aparato  pedido de permiso
    clawdin/<aparato>/dec       aparato -> PC  la decisión
    clawdin/<aparato>/evt       PC -> aparato  avisos: "needs", "done", "cancel"
    clawdin/<aparato>/presence  aparato -> PC  retenido; también es la última voluntad (LWT)

Campos comunes: v (1), type (req|dec|evt|presence, igual al final del tópico),
id y nonce (16 a 32 hex en minúscula, al azar), ts (segundos Unix, UTC) y
sig (64 hex). Por tipo:
    req       tool (1 a 64 bytes), hint (0 a 400 bytes)
    dec       ref (el id del pedido), outcome (approved|denied|no_decision|needs_pc)
    evt       kind (needs|done|cancel), ref (sólo en cancel: el id del pedido)
    presence  online, ble (booleanos)

La firma va sobre bytes canónicos, no sobre el JSON tal cual viaja:

    "clawdin-relay/1\\n" + tópico + "\\n"
    + por cada campo menos sig, en orden de nombre:  nombre "=" valor "\\n"
      texto:    "s" + largo en bytes UTF-8 + ":" + los bytes
      entero:   "i" + decimal
      booleano: "b1" o "b0"

Al recibir se revisa en este orden (el código de error es el mismo en C++):
    too_big  más de 1024 bytes
    json     no es un objeto JSON plano válido (UTF-8, sin claves repetidas,
             sin decimales, sin objetos ni listas adentro)
    version  v no es 1
    field    faltan campos, sobran, o tienen el tipo o el largo equivocado
    topic    el tipo no coincide con el tópico (o el tópico es de otro aparato)
    sig      la firma no coincide
    clock    el que recibe no tiene hora (sólo en el aparato)
    old      ts a más de 60 s de la hora del que recibe (no aplica a presence,
             que es un estado retenido)
    replay   ese nonce ya se vio en los últimos 120 s (o la caché está llena)

Sólo biblioteca estándar.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import time
from collections import OrderedDict

VERSION = 1
MAX_MESSAGE_BYTES = 1024
WINDOW_S = 60
NONCE_CACHE = 64
KEY_BYTES = 32
TOOL_MAX = 64
HINT_MAX = 400
CANON_PREFIX = b"clawdin-relay/1\n"
MAX_INT = 2**53 - 1

TYPES = ("req", "dec", "evt", "presence")
OUTCOMES = ("approved", "denied", "no_decision", "needs_pc")
EVT_KINDS = ("needs", "done", "cancel")

DEVICE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
TOKEN_RE = re.compile(r"^[0-9a-f]{16,32}$")
SIG_RE = re.compile(r"^[0-9a-f]{64}$")

# Campos de cada tipo (además de los comunes), con su tipo de Python.
_COMMON = {"v": int, "type": str, "id": str, "ts": int, "nonce": str, "sig": str}
_FIELDS = {
    "req": {"tool": str, "hint": str},
    "dec": {"ref": str, "outcome": str},
    "evt": {"kind": str},
    "presence": {"online": bool, "ble": bool},
}
_OPTIONAL = {"evt": {"ref": str}}


class RelayError(Exception):
    """Mensaje rechazado. `code` es uno de los de la docstring del módulo."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


def topics(device_id: str) -> dict[str, str]:
    if not DEVICE_ID_RE.match(device_id or ""):
        raise ValueError(f"id de aparato inválido: {device_id!r} (minúsculas, números y guiones, hasta 32)")
    base = f"clawdin/{device_id}"
    return {kind: f"{base}/{kind}" for kind in TYPES}


def parse_key(key_hex: str) -> bytes:
    try:
        key = bytes.fromhex(key_hex or "")
    except ValueError:
        raise ValueError("la clave HMAC tiene que ser hexadecimal") from None
    if len(key) != KEY_BYTES:
        raise ValueError(f"la clave HMAC tiene que tener {KEY_BYTES} bytes ({KEY_BYTES * 2} caracteres hex)")
    return key


def new_token() -> str:
    return secrets.token_hex(8)  # 16 hex: id y nonce


# ---------------------------------------------------------------- canónico y firma

def _encode_value(value) -> bytes:
    if isinstance(value, bool):  # antes que int: True es un int en Python
        return b"b1" if value else b"b0"
    if isinstance(value, int):
        return b"i" + str(value).encode("ascii")
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return b"s" + str(len(raw)).encode("ascii") + b":" + raw
    raise TypeError(f"valor no soportado: {type(value).__name__}")


def canonical(topic: str, fields: dict) -> bytes:
    out = [CANON_PREFIX, topic.encode("utf-8"), b"\n"]
    for name in sorted(k for k in fields if k != "sig"):
        out += [name.encode("ascii"), b"=", _encode_value(fields[name]), b"\n"]
    return b"".join(out)


def sign(key: bytes, topic: str, fields: dict) -> str:
    return hmac.new(key, canonical(topic, fields), hashlib.sha256).hexdigest()


def encode(fields: dict) -> bytes:
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def build(key: bytes, topic: str, msg_type: str, body: dict, *, now: int | None = None,
          msg_id: str | None = None, nonce: str | None = None) -> tuple[bytes, dict]:
    """Arma, firma y codifica un mensaje. Devuelve (bytes, campos)."""
    fields = {"v": VERSION, "type": msg_type, "id": msg_id or new_token(),
              "ts": int(time.time()) if now is None else int(now), "nonce": nonce or new_token()}
    fields.update(body)
    _check_fields(fields)  # nunca mandar algo que el otro lado rechazaría
    fields["sig"] = sign(key, topic, fields)
    payload = encode(fields)
    if len(payload) > MAX_MESSAGE_BYTES:
        raise RelayError("too_big", f"{len(payload)} bytes")
    return payload, fields


# ---------------------------------------------------------------- lectura estricta

def _no_duplicates(pairs):
    out = {}
    for name, value in pairs:
        if name in out:
            raise ValueError(f"clave repetida: {name}")
        out[name] = value
    return out


def _no_float(text):
    raise ValueError(f"número con decimales: {text}")


def _no_constant(text):
    raise ValueError(f"constante no permitida: {text}")


def parse(payload: bytes) -> dict:
    if len(payload) > MAX_MESSAGE_BYTES:
        raise RelayError("too_big", f"{len(payload)} bytes")
    try:
        text = payload.decode("utf-8")
        data = json.loads(text, object_pairs_hook=_no_duplicates,
                          parse_float=_no_float, parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise RelayError("json", str(exc)) from None
    if not isinstance(data, dict):
        raise RelayError("json", "no es un objeto")
    for name, value in data.items():
        if isinstance(value, (dict, list)):
            raise RelayError("json", f"{name}: objetos y listas no van")
        if isinstance(value, str):
            try:
                value.encode("utf-8")
            except UnicodeEncodeError:
                raise RelayError("json", f"{name}: surrogate suelto") from None
        try:
            name.encode("utf-8")
        except UnicodeEncodeError:
            raise RelayError("json", "clave con surrogate suelto") from None
    if "v" not in data or isinstance(data["v"], bool) or data["v"] != VERSION:
        raise RelayError("version", repr(data.get("v")))
    _check_fields(data, with_sig=True)
    return data


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _check_fields(data: dict, *, with_sig: bool = False) -> None:
    msg_type = data.get("type")
    if not isinstance(msg_type, str) or msg_type not in TYPES:
        raise RelayError("field", f"type {msg_type!r}")
    expected = dict(_COMMON)
    if not with_sig:
        expected.pop("sig")
    expected.update(_FIELDS[msg_type])
    optional = _OPTIONAL.get(msg_type, {})
    for name, kind in expected.items():
        if name not in data:
            raise RelayError("field", f"falta {name}")
    for name, value in data.items():
        kind = expected.get(name) or optional.get(name)
        if kind is None:
            raise RelayError("field", f"sobra {name}")
        if kind is int:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_INT:
                raise RelayError("field", f"{name} no es un entero válido")
        elif not isinstance(value, kind):
            raise RelayError("field", f"{name} no es {kind.__name__}")
    if not TOKEN_RE.match(data["id"]) or not TOKEN_RE.match(data["nonce"]):
        raise RelayError("field", "id o nonce")
    if with_sig and not SIG_RE.match(data["sig"]):
        raise RelayError("field", "sig")
    if msg_type == "req":
        if not 1 <= _utf8_len(data["tool"]) <= TOOL_MAX or _utf8_len(data["hint"]) > HINT_MAX:
            raise RelayError("field", "tool o hint muy largos")
    elif msg_type == "dec":
        if not TOKEN_RE.match(data["ref"]) or data["outcome"] not in OUTCOMES:
            raise RelayError("field", "ref u outcome")
    elif msg_type == "evt":
        if data["kind"] not in EVT_KINDS:
            raise RelayError("field", "kind")
        has_ref = "ref" in data
        if has_ref != (data["kind"] == "cancel") or (has_ref and not TOKEN_RE.match(data["ref"])):
            raise RelayError("field", "ref (sólo y siempre en cancel)")


class Verifier:
    """Verifica mensajes de un aparato: firma, ventana de ±60 s y nonces repetidos."""

    def __init__(self, key: bytes, device_id: str, *, window_s: int = WINDOW_S,
                 cache_size: int = NONCE_CACHE):
        self.key = key
        self.topics = topics(device_id)
        self.window_s = window_s
        self.cache_size = cache_size
        self._seen: OrderedDict[str, int] = OrderedDict()  # nonce -> ts de vencimiento

    def verify(self, topic: str, payload: bytes, now: int | None = None) -> dict:
        data = parse(payload)
        if topic != self.topics[data["type"]]:
            raise RelayError("topic", topic)
        expected = sign(self.key, topic, data)
        if not hmac.compare_digest(expected, data["sig"]):
            raise RelayError("sig")
        if data["type"] == "presence":
            return data  # estado retenido: puede tener horas
        now = int(time.time()) if now is None else int(now)
        if now <= 0:
            raise RelayError("clock")
        if abs(now - data["ts"]) > self.window_s:
            raise RelayError("old", f"ts {data['ts']} contra {now}")
        self._remember(data["nonce"], now)
        return data

    def _remember(self, nonce: str, now: int) -> None:
        for seen, expires in list(self._seen.items()):
            if expires < now:  # vence después de la ventana entera
                del self._seen[seen]
        if nonce in self._seen:
            raise RelayError("replay", nonce)
        if len(self._seen) >= self.cache_size:
            raise RelayError("replay", "caché de nonces llena")  # falla cerrado
        self._seen[nonce] = now + 2 * self.window_s
