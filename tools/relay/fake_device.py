"""Un Clawdin de mentira para probar el relay sin la placa.

Hace lo mismo que firmware/clawdin/relay (RelayCore) del lado de MQTT:
se conecta con su última voluntad (presence offline, retenida), publica
presence online, escucha req y evt, verifica firma, hora y nonce, y contesta
cada pedido con la decisión que dé `policy`. Como el director, un pedido
destructivo (o que no entra en el cartel) nunca sale "approved": sale
"needs_pc". Con BLE contesta "needs_pc" enseguida, sin mostrarlo.

Lo usan los tests (tools/relay/tests) y `clawdin_relay.py --self-test`.
"""

from __future__ import annotations

import threading
import time
from typing import Callable

import relay_protocol as rp
from clawdin_relay import fits_banner
from destructive_command import prompt_needs_pc
from mqtt_min import MiniMqtt

Policy = Callable[[dict], "str | None"]  # outcome, o None = no contestar


def approve_all(_req: dict) -> str:
    return "approved"


class FakeDevice:
    def __init__(self, host: str, port: int, key: bytes, device_id: str, *,
                 policy: Policy = approve_all, delay_s: float = 0.0, ble: bool = False,
                 username: str | None = None, password: str | None = None,
                 clock: Callable[[], int] | None = None):
        self.key = key
        self.device_id = device_id
        self.topics = rp.topics(device_id)
        self.policy = policy
        self.delay_s = delay_s
        self.ble = ble
        self.clock = clock or (lambda: int(time.time()))
        self.verifier = rp.Verifier(key, device_id)
        self.client_id = f"clawdin-dev-{device_id}"
        will, _ = rp.build(key, self.topics["presence"], "presence",
                           {"online": False, "ble": False}, now=self.clock())
        self.mqtt = MiniMqtt(host, port, client_id=self.client_id, username=username,
                             password=password, tls=False, keepalive=30,
                             will=(self.topics["presence"], will, 1, True))
        self.requests: list[dict] = []
        self.events: list[dict] = []
        self.rejected: list[str] = []  # códigos de error de lo que no pasó la verificación
        self.decisions: list[dict] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def start(self) -> "FakeDevice":
        self.mqtt.connect()
        self.mqtt.subscribe([(self.topics["req"], 1), (self.topics["evt"], 1)])
        self.publish_presence(online=True)
        self._thread = threading.Thread(target=self._loop, name="fake-clawdin", daemon=True)
        self._thread.start()
        return self

    def publish_presence(self, online: bool = True) -> None:
        payload, _ = rp.build(self.key, self.topics["presence"], "presence",
                              {"online": online, "ble": self.ble}, now=self.clock())
        with self._lock:
            self.mqtt.publish(self.topics["presence"], payload, qos=1, retain=True)

    def set_ble(self, ble: bool) -> None:
        self.ble = ble
        self.publish_presence(online=True)

    def stop(self, clean: bool = True) -> None:
        """clean=False: se corta sin avisar (el broker publica la LWT)."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(5)
        if clean:
            try:
                payload, _ = rp.build(self.key, self.topics["presence"], "presence",
                                      {"online": False, "ble": False}, now=self.clock())
                self.mqtt.publish(self.topics["presence"], payload, qos=1, retain=True)
            except Exception:
                pass
            self.mqtt.disconnect()
        else:
            self.mqtt.close()

    def _loop(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                try:
                    msg = self.mqtt.wait_message(0.05)
                except Exception:
                    return
            if msg is None:
                time.sleep(0.005)  # que el hilo que contesta pueda tomar el lock
                continue
            topic, payload, _retained = msg
            try:
                data = self.verifier.verify(topic, payload, self.clock())
            except rp.RelayError as exc:
                self.rejected.append(exc.code)
                continue
            if data["type"] == "evt":
                self.events.append(data)
            elif data["type"] == "req" and self.ble:
                # Como RelayCore con BLE: no lo muestra y la PC vuelve al cuadro ya.
                self._publish_decision(data, "needs_pc")
            elif data["type"] == "req":
                self.requests.append(data)
                threading.Thread(target=self._answer, args=(data,), daemon=True).start()

    def _answer(self, req: dict) -> None:
        if self.delay_s:
            time.sleep(self.delay_s)
        outcome = self.policy(req)
        if outcome is None:
            return
        if outcome == "approved" and (prompt_needs_pc(req["tool"], req["hint"])
                                      or not fits_banner(req["tool"], req["hint"])):
            outcome = "needs_pc"  # como GestureDirector::Approve (y RelayBuddyAdapter)
        self._publish_decision(req, outcome)

    def _publish_decision(self, req: dict, outcome: str) -> None:
        payload, fields = rp.build(self.key, self.topics["dec"], "dec",
                                   {"ref": req["id"], "outcome": outcome}, now=self.clock())
        self.decisions.append(fields)
        with self._lock:
            self.mqtt.publish(self.topics["dec"], payload, qos=1)
