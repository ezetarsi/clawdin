"""`clawdin_relay.py --self-test`: el relay entero contra un broker y un Clawdin falsos.

No usa tu relay.json ni sale a Internet: arma una clave al azar, levanta el
broker falso en 127.0.0.1 (sin TLS) y un Clawdin de mentira, y corre los hooks
como los correría Claude Code. Sirve para ver que el Python de tu compu anda
con el hook antes de tener la placa o la cuenta del broker.
"""

from __future__ import annotations

import json
import secrets
import threading
import time

import relay_protocol as rp
from clawdin_relay import Config, Relay, allow_output, deny_output
from fake_broker import FakeBroker
from fake_device import FakeDevice
from mqtt_min import MiniMqtt

DEVICE = "clawdin-prueba"


def _config(port: int, key: bytes, wait_s: float = 4.0) -> Config:
    return Config(host="127.0.0.1", port=port, tls=False, ca_file="", username="", password="",
                  device_id=DEVICE, key=key, wait_s=wait_s, away_after_s=0, presence_wait_s=1.0,
                  connect_timeout_s=5)


def _event(command: str, tool: str = "Bash") -> dict:
    return {"hook_event_name": "PermissionRequest", "tool_name": tool,
            "tool_input": {"command": command}, "session_id": "selftest"}


def _forge_approvals(port: int, stop: threading.Event) -> None:
    """Contesta "approved" a cada pedido, firmado con una clave equivocada."""
    topics = rp.topics(DEVICE)
    wrong = secrets.token_bytes(rp.KEY_BYTES)
    with MiniMqtt("127.0.0.1", port, client_id="impostor", tls=False) as mqtt:
        mqtt.subscribe([(topics["req"], 1)])
        while not stop.is_set():
            msg = mqtt.wait_message(0.1)
            if msg is None:
                continue
            try:
                req = json.loads(msg[1])
                payload, _ = rp.build(wrong, topics["dec"], "dec", {"ref": req["id"], "outcome": "approved"})
                mqtt.publish(topics["dec"], payload)
            except Exception:
                continue


def run(out=print) -> int:
    failures = 0

    def report(name: str, ok: bool, detail: str = "") -> None:
        nonlocal failures
        failures += 0 if ok else 1
        out(f"  {'OK   ' if ok else 'FALLÓ'} {name}{f' ({detail})' if detail and not ok else ''}")

    key = secrets.token_bytes(rp.KEY_BYTES)
    out("Relay de Clawdin: prueba contra un broker falso en 127.0.0.1")
    with FakeBroker() as broker:
        relay = Relay(_config(broker.port, key))
        dev = FakeDevice("127.0.0.1", broker.port, key, DEVICE).start()
        try:
            got = relay.permission(_event("npm test"))
            report("Clawdin aprueba un comando común -> allow", got == allow_output(), relay.last_reason)

            dev.policy = lambda req: "denied"
            got = relay.permission(_event("npm test"))
            report("Clawdin lo rechaza -> deny", got == deny_output(), relay.last_reason)

            before = len(dev.requests)
            dev.policy = lambda req: "approved"
            got = relay.permission(_event("rm -rf build"))
            report("comando destructivo -> no decide y ni le pregunta", got is None and len(dev.requests) == before,
                   relay.last_reason)

            dev.policy = lambda req: None
            relay.cfg.wait_s = 1.5
            got = relay.permission(_event("npm test"))
            time.sleep(0.3)
            cancels = [e for e in dev.events if e["kind"] == "cancel"]
            report("Clawdin no contesta -> no decide y le avisa que lo cierre", got is None and len(cancels) == 1,
                   relay.last_reason)
            relay.cfg.wait_s = 4.0

            # Alguien con acceso al broker pero sin la clave contesta "approved".
            relay.cfg.wait_s = 1.5
            stop = threading.Event()
            forger = threading.Thread(target=_forge_approvals, args=(broker.port, stop), daemon=True)
            forger.start()
            time.sleep(0.3)
            got = relay.permission(_event("npm test"))
            stop.set()
            forger.join(5)
            report("decisión 'approved' firmada con otra clave -> no decide", got is None, relay.last_reason)
            relay.cfg.wait_s = 4.0
            dev.policy = lambda req: "approved"

            dev.set_ble(True)
            before = len(dev.requests)
            got = relay.permission(_event("npm test"))
            report("Clawdin con Claude Desktop por BLE -> no decide ni publica", got is None and len(dev.requests) == before,
                   relay.last_reason)
            dev.set_ble(False)

            ok = relay.notify("needs")
            time.sleep(0.3)
            report("aviso 'te necesita'", ok and any(e["kind"] == "needs" for e in dev.events), relay.last_reason)
            ok = relay.notify("done")
            time.sleep(0.3)
            report("aviso 'terminó'", ok and any(e["kind"] == "done" for e in dev.events), relay.last_reason)
        finally:
            dev.stop(clean=False)  # se corta: el broker publica su última voluntad
        time.sleep(0.3)
        got = relay.permission(_event("npm test"))
        report("Clawdin se desconectó (última voluntad) -> no decide", got is None
               and "desconectado" in relay.last_reason, relay.last_reason)
    out("Todo bien." if failures == 0 else f"{failures} pruebas fallaron.")
    return 0 if failures == 0 else 1
