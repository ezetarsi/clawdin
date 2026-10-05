"""relay_protocol: armar, firmar, verificar, ventana de tiempo y nonces."""

from __future__ import annotations

import json

import pytest

import relay_protocol as rp

DEVICE = "clawdin-x"
T = rp.topics(DEVICE)
NOW = 1_760_000_000


def test_topics_and_device_ids():
    assert T == {"req": "clawdin/clawdin-x/req", "dec": "clawdin/clawdin-x/dec",
                 "evt": "clawdin/clawdin-x/evt", "presence": "clawdin/clawdin-x/presence"}
    for bad in ("", "Clawdin", "-x", "a/b", "a+b", "x" * 33, "clawdin#"):
        with pytest.raises(ValueError):
            rp.topics(bad)


def test_keys():
    assert rp.parse_key("00" * 32) == bytes(32)
    for bad in ("", "00" * 31, "zz" * 32, "00" * 33):
        with pytest.raises(ValueError):
            rp.parse_key(bad)


def test_build_and_verify_roundtrip(key):
    payload, fields = rp.build(key, T["req"], "req", {"tool": "Bash", "hint": "npm test ñ"}, now=NOW)
    assert len(payload) < 1024
    data = rp.Verifier(key, DEVICE).verify(T["req"], payload, NOW + 5)
    assert data == fields
    assert data["tool"] == "Bash"


def test_build_refuses_what_the_other_side_rejects(key):
    with pytest.raises(rp.RelayError):
        rp.build(key, T["req"], "req", {"tool": "Bash", "hint": "x" * 401}, now=NOW)
    with pytest.raises(rp.RelayError):
        rp.build(key, T["dec"], "dec", {"ref": "nope", "outcome": "approved"}, now=NOW)
    with pytest.raises(rp.RelayError):
        rp.build(key, T["evt"], "evt", {"kind": "cancel"}, now=NOW)  # cancel sin ref
    with pytest.raises(rp.RelayError, match="too_big"):
        rp.build(key, T["req"], "req", {"tool": "Bash", "hint": "\x01" * 200}, now=NOW)  # 6 bytes cada uno


def test_window_and_replay(key):
    verifier = rp.Verifier(key, DEVICE)
    payload, _ = rp.build(key, T["dec"], "dec", {"ref": "0" * 16, "outcome": "denied"}, now=NOW)
    for now in (NOW - 61, NOW + 61):
        with pytest.raises(rp.RelayError, match="old"):
            verifier.verify(T["dec"], payload, now)
    verifier.verify(T["dec"], payload, NOW + 60)
    with pytest.raises(rp.RelayError, match="replay"):
        verifier.verify(T["dec"], payload, NOW + 60)
    with pytest.raises(rp.RelayError, match="clock"):
        rp.Verifier(key, DEVICE).verify(T["dec"], payload, 0)


def test_presence_has_no_window_but_needs_the_key(key):
    payload, _ = rp.build(key, T["presence"], "presence", {"online": True, "ble": False}, now=NOW)
    assert rp.Verifier(key, DEVICE).verify(T["presence"], payload, NOW + 86400 * 30)["online"]
    with pytest.raises(rp.RelayError, match="sig"):
        rp.Verifier(bytes(32), DEVICE).verify(T["presence"], payload, NOW)


def test_nonce_cache_fails_closed(key):
    verifier = rp.Verifier(key, DEVICE, cache_size=4)
    msgs = [rp.build(key, T["evt"], "evt", {"kind": "done"}, now=NOW)[0] for _ in range(5)]
    for m in msgs[:4]:
        verifier.verify(T["evt"], m, NOW)
    with pytest.raises(rp.RelayError, match="replay"):
        verifier.verify(T["evt"], msgs[4], NOW)
    # Pasada la ventana entera, la caché se vacía.
    late = rp.build(key, T["evt"], "evt", {"kind": "done"}, now=NOW + 121)[0]
    verifier.verify(T["evt"], late, NOW + 121)


def test_signature_covers_topic_and_every_field(key):
    payload, fields = rp.build(key, T["dec"], "dec", {"ref": "a" * 16, "outcome": "denied"}, now=NOW)
    forged = dict(fields, outcome="approved")
    with pytest.raises(rp.RelayError, match="sig"):
        rp.Verifier(key, DEVICE).verify(T["dec"], rp.encode(forged), NOW)
    other = rp.topics("clawdin-y")
    with pytest.raises(rp.RelayError, match="topic"):
        rp.Verifier(key, "clawdin-y").verify(other["req"], payload, NOW)
    # El pedido de la PC reenviado como "decisión" no sirve: el tipo va firmado.
    req, _ = rp.build(key, T["req"], "req", {"tool": "Bash", "hint": "ls"}, now=NOW)
    with pytest.raises(rp.RelayError, match="topic"):
        rp.Verifier(key, DEVICE).verify(T["dec"], req, NOW)


def test_canonical_bytes():
    fields = {"v": 1, "type": "presence", "id": "0" * 16, "ts": 5, "nonce": "1" * 16,
              "online": True, "ble": False, "sig": "ignored"}
    assert rp.canonical("t", fields) == (
        b"clawdin-relay/1\nt\nble=b0\nid=s16:0000000000000000\nnonce=s16:1111111111111111\n"
        b"online=b1\nts=i5\ntype=s8:presence\nv=i1\n")
    assert rp.canonical("t", {"hint": "ñ"}) == b"clawdin-relay/1\nt\nhint=s2:\xc3\xb1\n"


def test_json_is_strict():
    base = json.dumps({"v": 1, "type": "evt", "id": "0" * 16, "ts": 1, "nonce": "1" * 16,
                       "kind": "done", "sig": "0" * 64})
    assert rp.parse(base.encode())["kind"] == "done"
    for bad in (b"", b"null", b"[]", b"{", base.replace('"ts": 1', '"ts": 1.0').encode(),
                base.encode() + b" x", b'{"v":1,"v":1}'):
        with pytest.raises(rp.RelayError, match="json"):
            rp.parse(bad)
