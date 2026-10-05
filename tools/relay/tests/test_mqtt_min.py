"""mqtt_min contra el broker falso (asyncio en proceso)."""

from __future__ import annotations

import time

import pytest

from fake_broker import FakeBroker, topic_matches
from mqtt_min import MiniMqtt, MqttError, connect_packet


def client(broker, cid="c1", **kwargs) -> MiniMqtt:
    return MiniMqtt("127.0.0.1", broker.port, client_id=cid, tls=False, **kwargs)


def test_publish_subscribe_qos1_and_retained(broker):
    with client(broker, "sub") as sub, client(broker, "pub") as pub:
        pub.publish("clawdin/x/presence", b"retenido", qos=1, retain=True)
        assert sub.subscribe([("clawdin/x/presence", 1), ("clawdin/x/req", 1)]) == [1, 1]
        topic, payload, retained = sub.wait_message(2)
        assert (topic, payload, retained) == ("clawdin/x/presence", b"retenido", True)
        pub.publish("clawdin/x/req", "hola ñ".encode(), qos=1)
        pub.publish("clawdin/x/req", b"qos0", qos=0)
        assert sub.wait_message(2) == ("clawdin/x/req", "hola ñ".encode(), False)
        assert sub.wait_message(2) == ("clawdin/x/req", b"qos0", False)
        assert sub.wait_message(0.2) is None


def test_bad_credentials_and_acl():
    acl = {"pc": {"pub": ["clawdin/+/req"], "sub": ["clawdin/+/dec"]}}
    with FakeBroker(users={"pc": "clave"}, acl=acl) as b:
        with pytest.raises(MqttError, match="usuario o clave"):
            MiniMqtt("127.0.0.1", b.port, client_id="x", username="pc", password="mal", tls=False).connect()
        with MiniMqtt("127.0.0.1", b.port, client_id="x", username="pc", password="clave", tls=False) as c:
            with pytest.raises(MqttError, match="permisos"):
                c.subscribe([("clawdin/x/req", 1)])
        with MiniMqtt("127.0.0.1", b.port, client_id="y", username="pc", password="clave", tls=False) as c:
            c.publish("clawdin/x/dec", b"no deberia", qos=1)  # no permitido: el broker lo descarta
            c.publish("clawdin/x/req", b"si", qos=1)
        time.sleep(0.1)
        assert [m.payload for m in b.published] == [b"si"]


def test_last_will_on_drop(broker):
    will = ("clawdin/x/presence", b"offline", 1, True)
    with client(broker, "watcher") as watcher:
        watcher.subscribe([("clawdin/x/presence", 1)])
        dev = client(broker, "dev", will=will)
        dev.connect()
        assert broker.drop("dev")
        assert watcher.wait_message(2) == ("clawdin/x/presence", b"offline", False)
    assert broker.retained["clawdin/x/presence"][0] == b"offline"


def test_clean_disconnect_does_not_fire_the_will(broker):
    dev = client(broker, "dev", will=("clawdin/x/presence", b"offline", 1, True))
    dev.connect()
    dev.disconnect()
    time.sleep(0.2)
    assert broker.messages("clawdin/x/presence") == []


def test_keepalive_sends_pings(broker):
    with client(broker, "slow", keepalive=1) as c:
        c.subscribe([("nada", 1)])
        assert c.wait_message(2.5) is None  # mandó PINGREQ y siguió vivo
        c.publish("nada", b"x", qos=1)
        assert c.wait_message(2) == ("nada", b"x", False)


def test_packets_cut_in_the_middle_are_kept():
    c = MiniMqtt("127.0.0.1", 1, client_id="x", tls=False)
    publish = bytes([0x30, 7, 0, 3]) + b"a/bxy"
    c._buf += publish[:4]
    assert c._parse_buffer() is None
    c._buf += publish[4:] + b"\xd0"
    assert c._parse_buffer() == (3, 0, b"\x00\x03a/bxy")
    assert c._parse_buffer() is None  # el PINGRESP a medias queda para después
    c._buf += b"\x00"
    assert c._parse_buffer() == (13, 0, b"")


def test_refuses_plain_tcp_to_a_remote_broker():
    with pytest.raises(MqttError, match="TLS"):
        MiniMqtt("broker.example.com", 1883, client_id="x", tls=False)


def test_tls_is_verified_against_the_system_store(monkeypatch):
    """Con TLS usa create_default_context (verifica certificado y nombre) y TLS 1.2 o más."""
    import ssl

    seen = {}

    class FakeContext:
        minimum_version = None

        def wrap_socket(self, sock, server_hostname):
            seen["host"] = server_hostname
            seen["min"] = self.minimum_version
            raise ssl.SSLCertVerificationError("certificado de prueba")

    def fake_default_context(cafile=None):
        seen["cafile"] = cafile
        return FakeContext()

    class FakeSocket:
        def close(self):
            seen["closed"] = True

    monkeypatch.setattr(ssl, "create_default_context", fake_default_context)
    monkeypatch.setattr("socket.create_connection", lambda addr, timeout: FakeSocket())
    c = MiniMqtt("x.s1.eu.hivemq.cloud", 8883, client_id="x", username="u", password="p")
    with pytest.raises(ssl.SSLError):
        c.connect()
    assert seen == {"cafile": None, "host": "x.s1.eu.hivemq.cloud", "min": ssl.TLSVersion.TLSv1_2,
                    "closed": True}


def test_connect_packet_layout():
    pkt = connect_packet("cid", "user", "pass", 30, will=("t", b"w", 1, True))
    assert pkt[0] == 0x10
    body = pkt[2:]
    assert body[:6] == b"\x00\x04MQTT" and body[6] == 4
    assert body[7] == 0x02 | 0x04 | 0x08 | 0x20 | 0x80 | 0x40
    assert body[8:10] == b"\x00\x1e"


def test_topic_filters():
    assert topic_matches("clawdin/+/req", "clawdin/a/req")
    assert topic_matches("clawdin/#", "clawdin/a/req")
    assert not topic_matches("clawdin/+/req", "clawdin/a/dec")
    assert not topic_matches("clawdin/+", "clawdin/a/req")
