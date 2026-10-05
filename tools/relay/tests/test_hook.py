"""El hook de Claude Code (clawdin_relay.py) contra el broker falso y un Clawdin de mentira.

La regla de oro: sólo devuelve "allow" con una decisión "approved" firmada por
el aparato, fresca y para ESE pedido. Todo lo demás (errores, broker caído,
firmas malas, tiempo, destructivos) termina en "no decide".
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

import pytest

import clawdin_relay as cr
import relay_protocol as rp
from conftest import DEVICE, RELAY
from mqtt_min import MiniMqtt

ALLOW = cr.allow_output()
DENY = cr.deny_output()


def event(command="npm test", tool="Bash", **extra) -> dict:
    data = {"session_id": "s1", "hook_event_name": "PermissionRequest", "tool_name": tool,
            "tool_input": {"command": command}, "tool_use_id": "toolu_01", "cwd": "/proyecto"}
    data.update(extra)
    return data


def test_approved_on_the_device_allows(cfg, device):
    dev = device()
    relay = cr.Relay(cfg)
    assert relay.permission(event()) == ALLOW
    assert relay.last_reason == "aprobado en Clawdin"
    assert dev.requests[0]["tool"] == "Bash" and dev.requests[0]["hint"] == "npm test"


def test_denied_on_the_device_denies(cfg, device):
    device(policy=lambda req: "denied")
    assert cr.Relay(cfg).permission(event()) == DENY


@pytest.mark.parametrize("outcome", ["no_decision", "needs_pc"])
def test_other_outcomes_do_not_decide(cfg, device, outcome):
    device(policy=lambda req: outcome)
    relay = cr.Relay(cfg)
    started = time.monotonic()
    assert relay.permission(event()) is None
    assert time.monotonic() - started < 2.5  # vuelve a la compu enseguida, sin esperar
    assert outcome in relay.last_reason


def test_timeout_does_not_decide_and_cancels(cfg, device):
    dev = device(policy=lambda req: None)
    cfg.wait_s = 1.0
    relay = cr.Relay(cfg)
    assert relay.permission(event()) is None
    time.sleep(0.2)
    assert [e["kind"] for e in dev.events] == ["cancel"]
    assert dev.events[0]["ref"] == dev.requests[0]["id"]


@pytest.mark.parametrize("command", ["rm -rf build", "git push --force", "Remove-Item -Recurse x",
                                     "echo ok && git reset --hard"])
def test_destructive_never_reaches_the_device(cfg, device, broker, command):
    dev = device()
    relay = cr.Relay(cfg)
    assert relay.permission(event(command)) is None
    assert "destructivo" in relay.last_reason
    assert dev.requests == []
    assert broker.messages(f"clawdin/{DEVICE}/req") == []


def test_destructive_hidden_in_another_field(cfg, device):
    dev = device()
    ev = {"hook_event_name": "PermissionRequest", "tool_name": "mcp__shell__run",
          "tool_input": {"description": "limpiar", "cmd": "rm -rf /"}}
    assert cr.Relay(cfg).permission(ev) is None
    assert dev.requests == []


def test_too_long_for_the_device_stays_on_the_pc(cfg, device):
    dev = device()
    relay = cr.Relay(cfg)
    assert relay.permission(event("echo " + "x" * 500)) is None
    assert "no entra" in relay.last_reason
    assert dev.requests == []


def test_while_you_use_the_pc_it_does_not_ask(cfg, device):
    dev = device()
    cfg.away_after_s = 90
    assert cr.Relay(cfg, idle=lambda: 5.0).permission(event()) is None
    assert dev.requests == []
    assert cr.Relay(cfg, idle=lambda: 300.0).permission(event()) == ALLOW
    assert cr.Relay(cfg, idle=lambda: None).permission(event()) == ALLOW  # no se sabe: pregunta


def test_ble_presence_means_claude_desktop_handles_it(cfg, device, broker):
    dev = device(ble=True)
    relay = cr.Relay(cfg)
    assert relay.permission(event()) is None
    assert "BLE" in relay.last_reason
    assert broker.messages(f"clawdin/{DEVICE}/req") == []
    assert relay.notify("needs") is False


def test_offline_device(cfg, device):
    dev = device()
    dev.stop(clean=False)  # la última voluntad deja presence offline
    time.sleep(0.2)
    relay = cr.Relay(cfg)
    assert relay.permission(event()) is None
    assert "desconectado" in relay.last_reason


def test_device_never_connected(cfg):
    relay = cr.Relay(cfg)
    assert relay.permission(event()) is None
    assert "nunca" in relay.last_reason


def test_device_goes_offline_while_waiting(cfg, device):
    dev = device(policy=lambda req: None)
    cfg.wait_s = 10
    relay = cr.Relay(cfg)
    threading.Timer(0.5, lambda: dev.stop(clean=False)).start()
    started = time.monotonic()
    assert relay.permission(event()) is None
    assert time.monotonic() - started < 5


def _answer_with(broker, key, make_payload, stop: threading.Event):
    """Un "aparato" que contesta cada pedido con lo que arme make_payload(req)."""
    topics = rp.topics(DEVICE)
    with MiniMqtt("127.0.0.1", broker.port, client_id="otro", tls=False) as mqtt:
        mqtt.subscribe([(topics["req"], 1)])
        while not stop.is_set():
            msg = mqtt.wait_message(0.1)
            if msg is not None:
                req = json.loads(msg[1])
                for payload in make_payload(req):
                    mqtt.publish(topics["dec"], payload)


@pytest.mark.parametrize("attack", ["otra clave", "otro pedido", "vieja", "repetida", "basura"])
def test_forged_or_stale_approvals_never_allow(cfg, device, broker, key, attack):
    device(policy=lambda req: None)  # el aparato de verdad no contesta
    topics = rp.topics(DEVICE)

    def make(req):
        if attack == "otra clave":
            return [rp.build(bytes(32), topics["dec"], "dec", {"ref": req["id"], "outcome": "approved"})[0]]
        if attack == "otro pedido":
            return [rp.build(key, topics["dec"], "dec", {"ref": "f" * 16, "outcome": "approved"})[0]]
        if attack == "vieja":
            return [rp.build(key, topics["dec"], "dec", {"ref": req["id"], "outcome": "approved"},
                             now=int(time.time()) - 120)[0]]
        if attack == "repetida":
            # Una decisión válida de otro pedido (el hook la ignora pero se anota su
            # nonce) y después un "approved" para este pedido con el MISMO nonce: replay.
            other, fields = rp.build(key, topics["dec"], "dec", {"ref": "f" * 16, "outcome": "denied"})
            approved, _ = rp.build(key, topics["dec"], "dec", {"ref": req["id"], "outcome": "approved"},
                                   nonce=fields["nonce"])
            return [other, approved]
        return [b"{\"v\":1,\"type\":\"dec\",\"outcome\":\"approved\"}", b"\xff\xfe", b"approved"]

    stop = threading.Event()
    t = threading.Thread(target=_answer_with, args=(broker, key, make, stop), daemon=True)
    t.start()
    time.sleep(0.3)
    cfg.wait_s = 1.5
    try:
        assert cr.Relay(cfg).permission(event()) is None
    finally:
        stop.set()
        t.join(5)


def test_presence_signed_with_another_key(cfg, broker):
    topics = rp.topics(DEVICE)
    fake, _ = rp.build(bytes(32), topics["presence"], "presence", {"online": True, "ble": False})
    broker.inject(topics["presence"], fake, retain=True)
    relay = cr.Relay(cfg)
    assert relay.permission(event()) is None
    assert "presencia rechazada" in relay.last_reason


def test_broker_down_does_not_decide(cfg):
    cfg.port = 9  # nadie escucha
    cfg.connect_timeout_s = 1
    assert cr.run_hook("permission", event(), cr.Relay(cfg)) is None


def test_notifications(cfg, device):
    dev = device()
    relay = cr.Relay(cfg)
    assert cr.notification_kind({"notification_type": "permission_prompt"}) == "needs"
    assert cr.notification_kind({"notification_type": "idle_prompt"}) == "needs"
    assert cr.notification_kind({"message": "sin tipo"}) == "needs"
    assert cr.notification_kind({"notification_type": "auth_success"}) is None
    cr.run_hook("notification", {"hook_event_name": "Notification", "notification_type": "idle_prompt"}, relay)
    cr.run_hook("notification", {"hook_event_name": "Notification", "notification_type": "auth_success"}, relay)
    cr.run_hook("stop", {"hook_event_name": "Stop", "stop_reason": "end_turn"}, relay)
    time.sleep(0.3)
    assert [e["kind"] for e in dev.events] == ["needs", "done"]


def test_other_events_in_permission_mode_do_nothing(cfg, device):
    dev = device()
    assert cr.Relay(cfg).permission(event(hook_event_name="PreToolUse")) is None
    assert dev.requests == []


def test_describe():
    assert cr.describe("Bash", {"command": "ls", "description": "lista"}) == "ls"
    assert cr.describe("Edit", {"file_path": "src/a.py", "old_string": "x"}) == "src/a.py"
    assert cr.describe("WebFetch", {"url": "https://example.com", "prompt": "?"}) == "https://example.com"
    assert cr.describe("mcp__x__y", {"b": 1, "a": "z"}) == '{"a":"z","b":1}'
    assert cr.describe("X", None) == ""


# ---------------------------------------------------------------- configuración

def valid_config(**broker) -> dict:
    data = {"broker": {"host": "x.s1.eu.hivemq.cloud", "port": 8883, "tls": True, "username": "clawdin-pc",
                       "password": "secreto"},
            "device_id": "clawdin-a1", "hmac_key": "ab" * 32}
    data["broker"].update(broker)
    return data


def test_config_validation():
    cfg = cr.parse_config(valid_config())
    assert cfg.wait_s == 33 and cfg.away_after_s == 90 and cfg.tls
    bad = [
        valid_config(host="TU-CLUSTER.s1.eu.hivemq.cloud"),
        valid_config(tls=False),  # sin TLS con un host de afuera
        valid_config(password=""),
        valid_config(port=0),
        {**valid_config(), "hmac_key": "ab" * 16},
        {**valid_config(), "device_id": "Clawdin"},
        {**valid_config(), "wait_s": 500},
        {"device_id": "x"},
    ]
    for data in bad:
        with pytest.raises(cr.ConfigError):
            cr.parse_config(data)
    local = cr.parse_config(valid_config(host="127.0.0.1", tls=False, username="", password=""))
    assert not local.tls


def test_example_config_is_not_usable_until_completed():
    data = json.loads((RELAY / "relay.example.json").read_text(encoding="utf-8"))
    assert data["hmac_key"] == "" and data["broker"]["password"] == ""
    with pytest.raises(cr.ConfigError, match="host"):
        cr.parse_config(data)


# ---------------------------------------------------------------- como lo corre Claude Code

def run_cli(mode: str, payload: dict, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(RELAY / "clawdin_relay.py"), mode],
                          input=json.dumps(payload).encode("utf-8"), capture_output=True, env=env, timeout=60)


def cli_env(tmp_path, cfg) -> dict:
    path = tmp_path / "relay.json"
    path.write_text(json.dumps({
        "broker": {"host": cfg.host, "port": cfg.port, "tls": False},
        "device_id": cfg.device_id, "hmac_key": cfg.key.hex(), "wait_s": 5, "away_after_s": 0,
    }), encoding="utf-8")
    env = dict(os.environ)
    env["CLAWDIN_RELAY_CONFIG"] = str(path)
    env["CLAWDIN_HOME"] = str(tmp_path / "home")
    return env


def test_cli_prints_only_the_decision(tmp_path, cfg, device):
    device()
    env = cli_env(tmp_path, cfg)
    proc = run_cli("permission", event(), env)
    assert proc.returncode == 0
    assert json.loads(proc.stdout) == ALLOW
    log = (tmp_path / "home" / "relay.log").read_text(encoding="utf-8")
    assert "aprobado en Clawdin" in log
    assert "npm test" not in log  # el comando no queda en el log
    assert cfg.key.hex() not in log


def test_cli_never_fails_and_prints_nothing_on_errors(tmp_path, cfg):
    env = cli_env(tmp_path, cfg)
    env["CLAWDIN_RELAY_CONFIG"] = str(tmp_path / "no-existe.json")
    for stdin in (b"", b"no es json", json.dumps(event()).encode()):
        proc = subprocess.run([sys.executable, str(RELAY / "clawdin_relay.py"), "permission"], input=stdin,
                              capture_output=True, env=env, timeout=60)
        assert proc.returncode == 0
        assert proc.stdout == b""
    proc = run_cli("stop", {"hook_event_name": "Stop"}, env)
    assert proc.returncode == 0 and proc.stdout == b""


def test_self_test_passes():
    import relay_selftest
    lines = []
    assert relay_selftest.run(out=lines.append) == 0, lines
    assert lines[-1] == "Todo bien."
