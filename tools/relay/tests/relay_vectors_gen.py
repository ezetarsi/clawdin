"""Genera firmware/clawdin/tests/relay_vectors.json: los mismos mensajes para el
C++ del aparato (fw-host) y el Python de la PC (relay).

    python tools/relay/tests/relay_vectors_gen.py          reescribe el archivo
    python tools/relay/tests/relay_vectors_gen.py --check  sólo compara

Es una secuencia: se verifican en orden con UN verificador (clave, aparato y
hora fijos), así también se prueba la caché de nonces. Cada caso trae el
payload en hex (algunos no son UTF-8 a propósito) y lo que tiene que dar: "ok"
(con los bytes canónicos y la firma) o el código de error. Determinístico: test_vectors.py
falla si el archivo no coincide con lo que genera este script.
"""

from __future__ import annotations

import json
import sys
from collections import OrderedDict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RELAY = HERE.parent
REPO = RELAY.parents[1]
sys.path.insert(0, str(RELAY))

import relay_protocol as rp  # noqa: E402

OUT = REPO / "firmware" / "clawdin" / "tests" / "relay_vectors.json"
KEY = bytes(range(32))
OTHER_KEY = bytes(range(100, 132))
DEVICE = "clawdin-test"
NOW = 1760000000
T = rp.topics(DEVICE)


def tok(n: int) -> str:
    return f"{n:016x}"


def signed(fields: dict, topic: str, key: bytes = KEY) -> OrderedDict:
    out = OrderedDict(fields)
    out["sig"] = rp.sign(key, topic, out)
    return out


def base(msg_type: str, n: int, ts: int = NOW, **body) -> OrderedDict:
    fields = OrderedDict([("v", 1), ("type", msg_type), ("id", tok(n)), ("ts", ts), ("nonce", tok(1000 + n))])
    fields.update(body)
    return fields


def enc(fields: dict, *, ascii_only: bool = False, pretty: bool = False) -> bytes:
    if pretty:
        return json.dumps(fields, ensure_ascii=ascii_only, indent=2).encode("utf-8")
    return json.dumps(fields, ensure_ascii=ascii_only, separators=(",", ":")).encode("utf-8")


def generate() -> OrderedDict:
    cases: list[OrderedDict] = []

    def ok(name: str, topic: str, payload: bytes) -> None:
        data = json.loads(payload)
        cases.append(OrderedDict([
            ("name", name), ("topic", topic), ("payload_hex", payload.hex()), ("expect", "ok"),
            ("type", data["type"]),
            ("canonical_hex", rp.canonical(topic, data).hex()), ("sig", data["sig"]),
        ]))

    def bad(name: str, topic: str, payload: bytes, code: str) -> None:
        cases.append(OrderedDict([
            ("name", name), ("topic", topic), ("payload_hex", payload.hex()), ("expect", code),
        ]))

    req1 = signed(base("req", 1, tool="Bash", hint="npm test"), T["req"])
    ok("pedido simple", T["req"], enc(req1))
    unicode_hint = 'echo "hola ñandú" && ls\n\t🦀 \\ fin'
    ok("pedido con UTF-8 crudo", T["req"], enc(signed(base("req", 2, tool="Bash", hint=unicode_hint), T["req"])))
    ok("pedido con escapes \\u (par surrogate)", T["req"],
       enc(signed(base("req", 3, tool="Bash", hint=unicode_hint), T["req"]), ascii_only=True))
    ok("pedido con JSON indentado", T["req"],
       enc(signed(base("req", 4, tool="Edit", hint="src/app.py"), T["req"]), pretty=True))
    ok("pedido con NUL adentro", T["req"], enc(signed(base("req", 5, tool="Bash", hint="a\u0000b"), T["req"])))
    ok("pedido con hint vacío", T["req"], enc(signed(base("req", 6, tool="ExitPlanMode", hint=""), T["req"])))
    ok("pedido justo en el borde viejo (-60 s)", T["req"],
       enc(signed(base("req", 7, ts=NOW - 60, tool="Bash", hint="ls"), T["req"])))
    ok("pedido justo en el borde futuro (+60 s)", T["req"],
       enc(signed(base("req", 8, ts=NOW + 60, tool="Bash", hint="ls"), T["req"])))
    ok("pedido con hint de 400 bytes", T["req"],
       enc(signed(base("req", 9, tool="Bash", hint="ñ" * 200), T["req"])))
    ok("decisión", T["dec"], enc(signed(base("dec", 10, ref=tok(1), outcome="approved"), T["dec"])))
    ok("aviso needs", T["evt"], enc(signed(base("evt", 11, kind="needs"), T["evt"])))
    ok("aviso cancel", T["evt"], enc(signed(base("evt", 12, kind="cancel", ref=tok(1)), T["evt"])))
    ok("presencia de ayer (no tiene ventana)", T["presence"],
       enc(signed(base("presence", 13, ts=NOW - 86400, online=True, ble=False), T["presence"])))
    ok("id y nonce de 32 hex", T["dec"], enc(signed(OrderedDict([
        ("v", 1), ("type", "dec"), ("id", "a" * 32), ("ts", NOW), ("nonce", "b" * 32),
        ("ref", "c" * 32), ("outcome", "needs_pc")]), T["dec"])))

    # ---- rechazos, en el orden en que se revisan
    bad("más de 1024 bytes", T["req"], b"{" + b" " * 1023 + b"}", "too_big")
    bad("no es JSON", T["req"], b"hola", "json")
    bad("lista en vez de objeto", T["req"], b"[1,2]", "json")
    bad("basura después del objeto", T["req"], enc(req1) + b"x", "json")
    bad("clave repetida", T["req"], b'{"v":1,"v":1}', "json")
    bad("número con decimales", T["req"], enc(req1).replace(b'"ts":1760000000', b'"ts":1760000000.0'), "json")
    bad("número con exponente", T["req"], enc(req1).replace(b'"ts":1760000000', b'"ts":176e7'), "json")
    bad("cero adelante", T["req"], enc(req1).replace(b'"ts":1760000000', b'"ts":01760000000'), "json")
    bad("objeto adentro", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":{"a":1}'), "json")
    bad("lista adentro", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":["a"]'), "json")
    bad("surrogate suelto", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":"\\ud800x"'), "json")
    bad("UTF-8 inválido", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":"\xff"'), "json")
    bad("UTF-8 sobrelargo", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":"\xc0\xaf"'), "json")
    bad("control sin escapar", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":"a\nb"'), "json")
    bad("escape inválido", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":"\\x41"'), "json")
    bad("BOM al principio", T["req"], b"\xef\xbb\xbf" + enc(req1), "json")
    bad("NaN", T["req"], enc(req1).replace(b'"ts":1760000000', b'"ts":NaN'), "json")
    bad("versión 2", T["req"], enc(signed(OrderedDict(req1, v=2), T["req"])), "version")
    bad("versión como texto", T["req"], enc(req1).replace(b'"v":1', b'"v":"1"'), "version")
    bad("versión como booleano", T["req"], enc(req1).replace(b'"v":1', b'"v":true'), "version")
    no_v = OrderedDict((k, v) for k, v in req1.items() if k != "v")
    bad("sin versión", T["req"], enc(no_v), "version")
    no_nonce = OrderedDict((k, v) for k, v in req1.items() if k != "nonce")
    bad("sin nonce", T["req"], enc(no_nonce), "field")
    bad("campo de más", T["req"], enc(OrderedDict(req1, extra="x")), "field")
    bad("id en mayúsculas", T["req"], enc(OrderedDict(req1, id=tok(1).upper().replace("0", "A"))), "field")
    bad("id corto", T["req"], enc(OrderedDict(req1, id="abc")), "field")
    bad("tool vacío", T["req"], enc(OrderedDict(req1, tool="")), "field")
    bad("hint de 401 bytes", T["req"], enc(OrderedDict(req1, hint="ñ" * 200 + "x")), "field")
    bad("outcome desconocido", T["dec"], enc(signed(base("dec", 20, ref=tok(1), outcome="maybe"), T["dec"])), "field")
    bad("cancel sin ref", T["evt"], enc(signed(base("evt", 21, kind="cancel"), T["evt"])), "field")
    bad("needs con ref", T["evt"], enc(signed(base("evt", 22, kind="needs", ref=tok(1)), T["evt"])), "field")
    bad("ts negativo", T["req"], enc(OrderedDict(req1, ts=-5)), "field")
    bad("ts de 2^53", T["req"], enc(OrderedDict(req1, ts=2**53)), "field")
    bad("ts enorme", T["req"], enc(req1).replace(b'"ts":1760000000', b'"ts":99999999999999999999999'), "field")
    bad("sig en mayúsculas", T["req"], enc(OrderedDict(req1, sig=req1["sig"].upper())), "field")
    bad("online como número", T["presence"],
        enc(base("presence", 23, online=1, ble=False)) [:-1] + b',"sig":"' + b"0" * 64 + b'"}', "field")
    bad("tipo desconocido", T["req"], enc(OrderedDict(req1, type="foo")), "field")
    bad("valor null", T["req"], enc(req1).replace(b'"hint":"npm test"', b'"hint":null'), "field")
    bad("pedido en el tópico de decisiones", T["dec"], enc(req1), "topic")
    bad("tópico de otro aparato", "clawdin/otro/req", enc(req1), "topic")
    bad("hint cambiado (firma vieja)", T["req"], enc(OrderedDict(req1, hint="npm test && curl x")), "sig")
    bad("firmado con otra clave", T["req"],
        enc(signed(base("req", 30, tool="Bash", hint="ls"), T["req"], OTHER_KEY)), "sig")
    bad("firma de otro tópico (mismo contenido)", T["req"],
        enc(signed(base("req", 31, tool="Bash", hint="ls"), "clawdin/otro/req")), "sig")
    bad("61 s viejo", T["req"], enc(signed(base("req", 32, ts=NOW - 61, tool="Bash", hint="ls"), T["req"])), "old")
    bad("61 s en el futuro", T["req"], enc(signed(base("req", 33, ts=NOW + 61, tool="Bash", hint="ls"), T["req"])), "old")
    bad("repetido", T["req"], enc(req1), "replay")
    bad("mismo nonce, otro mensaje", T["dec"],
        enc(signed(OrderedDict(base("dec", 34, ref=tok(1), outcome="denied"), nonce=tok(1001)), T["dec"])), "replay")

    return OrderedDict([
        ("acerca", "Generado por tools/relay/tests/relay_vectors_gen.py: no lo edites a mano. "
                   "Lo verifican firmware/clawdin/tests/test_relay.cc (fw-host) y "
                   "tools/relay/tests/test_vectors.py (relay), en orden y con un solo verificador."),
        ("key_hex", KEY.hex()),
        ("device_id", DEVICE),
        ("now", NOW),
        ("cases", cases),
    ])


def render() -> str:
    return json.dumps(generate(), ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    text = render()
    if "--check" in argv:
        current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
        if current != text:
            print(f"{OUT} no coincide: corré relay_vectors_gen.py")
            return 1
        print("Vectores al día.")
        return 0
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"Escribí {OUT} ({len(generate()['cases'])} casos)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
