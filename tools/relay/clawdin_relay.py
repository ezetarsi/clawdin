"""Relay de Claude Code a Clawdin por MQTT: avisos y permisos cuando no estás en la compu.

Hooks de Claude Code (ver docs/relay.md para el bloque de settings.json):

    python clawdin_relay.py permission     PermissionRequest: le pregunta a Clawdin
    python clawdin_relay.py notification   Notification: "te necesita" (de una sola vía)
    python clawdin_relay.py stop           Stop: "terminó" (de una sola vía)

Para vos:

    python clawdin_relay.py --check        se conecta al broker de verdad y muestra si Clawdin está
    python clawdin_relay.py --self-test    prueba todo contra un broker y un Clawdin falsos, en esta compu

Qué hace con un permiso (PermissionRequest), en orden. Cualquier cosa rara corta
ahí y el hook no decide nada: Claude Code te pregunta en la compu como siempre.
Nunca aprueba por error: sólo devuelve "allow" con una decisión "approved"
firmada por el aparato, fresca, para ESTE pedido.

  1. Lee ~/.clawdin/relay.json (o la ruta de CLAWDIN_RELAY_CONFIG).
  2. Comando destructivo (el mismo detector que el firmware) -> no decide.
  3. Estás usando la compu (mouse o teclado hace menos de away_after_s) -> no
     decide, así el cuadro de permiso aparece enseguida. 0 = preguntarle siempre
     a Clawdin. En Linux no se puede saber y se le pregunta siempre.
  4. Se conecta al broker (TLS), mira la presencia retenida del aparato: si no
     está conectado, o está conectado por BLE con Claude Desktop (eso lo maneja
     Claude Desktop), no decide.
  5. Publica el pedido firmado y espera la decisión hasta wait_s (33 s: los 30 s
     del aparato y un margen para la red). approved -> allow, denied -> deny;
     no_decision, needs_pc, se fue el aparato o pasó el tiempo -> no decide (y si
     pasó el tiempo, le avisa al aparato que lo cierre).

Sale siempre con código 0 y escribe en stdout sólo el JSON de la decisión. Lo
que pasó queda en ~/.clawdin/relay.log (sin los comandos ni las claves).

Sólo biblioteca estándar: anda con el Python del sistema en Windows, macOS y Linux.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import relay_protocol as rp  # noqa: E402
from destructive_command import is_destructive_command, prompt_needs_pc  # noqa: E402
from mqtt_min import LOCAL_HOSTS, MiniMqtt, MqttError  # noqa: E402

LOG_MAX_BYTES = 256 * 1024

# Notification: los tipos que quieren decir "te necesita". El resto (auth_success,
# elicitation_complete, quota_*...) no le interesa a Clawdin.
NEEDS_TYPES = {"permission_prompt", "idle_prompt", "elicitation_dialog",
               "elicitation_url_dialog", "agent_needs_input"}


class ConfigError(Exception):
    pass


@dataclass
class Config:
    host: str
    port: int
    tls: bool
    ca_file: str
    username: str
    password: str
    device_id: str
    key: bytes
    wait_s: float = 33.0
    away_after_s: float = 90.0
    presence_wait_s: float = 2.0
    connect_timeout_s: float = 8.0


def home_dir() -> Path:
    return Path(os.environ.get("CLAWDIN_HOME") or (Path.home() / ".clawdin"))


def config_path() -> Path:
    env = os.environ.get("CLAWDIN_RELAY_CONFIG")
    return Path(env) if env else home_dir() / "relay.json"


def _number(data: dict, name: str, default: float, low: float, high: float) -> float:
    value = data.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ConfigError(f"{name} tiene que ser un número entre {low:g} y {high:g}")
    return float(value)


def parse_config(data: dict) -> Config:
    if not isinstance(data, dict):
        raise ConfigError("relay.json tiene que ser un objeto JSON")
    broker = data.get("broker")
    if not isinstance(broker, dict):
        raise ConfigError("falta la sección broker")
    host = broker.get("host")
    if not isinstance(host, str) or not host.strip() or "TU-CLUSTER" in host:
        raise ConfigError("broker.host: poné el host de tu broker (por ejemplo xxxx.s1.eu.hivemq.cloud)")
    host = host.strip()
    port = broker.get("port", 8883)
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ConfigError("broker.port tiene que ser un número de puerto")
    tls = broker.get("tls", True)
    if not isinstance(tls, bool):
        raise ConfigError("broker.tls tiene que ser true o false")
    if not tls and host not in LOCAL_HOSTS:
        raise ConfigError("sin TLS sólo se permite un broker en esta compu: con un broker de afuera, tls: true")
    username = broker.get("username") or ""
    password = broker.get("password") or ""
    if not isinstance(username, str) or not isinstance(password, str):
        raise ConfigError("broker.username y broker.password son texto")
    if tls and (not username or not password):
        raise ConfigError("broker.username y broker.password: el usuario de la PC en tu broker")
    ca_file = broker.get("ca_file") or ""
    if not isinstance(ca_file, str):
        raise ConfigError("broker.ca_file es una ruta o vacío")
    device_id = data.get("device_id")
    if not isinstance(device_id, str) or not rp.DEVICE_ID_RE.match(device_id):
        raise ConfigError("device_id: minúsculas, números y guiones, hasta 32 (el mismo que en el aparato)")
    try:
        key = rp.parse_key(data.get("hmac_key") or "")
    except ValueError as exc:
        raise ConfigError(f"hmac_key: {exc}") from None
    return Config(
        host=host, port=port, tls=tls, ca_file=ca_file, username=username, password=password,
        device_id=device_id, key=key,
        wait_s=_number(data, "wait_s", 33, 5, 120),
        away_after_s=_number(data, "away_after_s", 90, 0, 24 * 3600),
        presence_wait_s=_number(data, "presence_wait_s", 2, 0.2, 10),
        connect_timeout_s=_number(data, "connect_timeout_s", 8, 1, 30),
    )


def load_config(path: Path | None = None) -> Config:
    path = path or config_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"no existe {path}: corré tools/relay/install_relay.py") from None
    except OSError as exc:
        raise ConfigError(f"no pude leer {path}: {exc}") from None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(f"{path} no es JSON válido: {exc}") from None
    return parse_config(data)


def log(message: str) -> None:
    """Una línea en ~/.clawdin/relay.log. Nunca falla (el hook no puede romperse por esto)."""
    try:
        path = home_dir() / "relay.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_MAX_BYTES:
            os.replace(path, path.with_suffix(".log.1"))
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        with path.open("a", encoding="utf-8") as f:
            f.write(f"{stamp} {message}\n")
    except Exception:
        pass


# ---------------------------------------------------------------- qué mostrar

def describe(tool_name: str, tool_input) -> str:
    """El texto que el aparato muestra para el permiso (lo que verías en el cuadro)."""
    if not isinstance(tool_input, dict):
        return ""
    for key in ("command", "file_path", "notebook_path", "url", "query", "pattern", "description", "path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return json.dumps(tool_input, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def idle_seconds() -> float | None:
    """Hace cuánto no tocás el mouse ni el teclado, o None si no se puede saber."""
    try:
        if sys.platform == "win32":
            class LastInputInfo(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

            info = LastInputInfo()
            info.cbSize = ctypes.sizeof(info)
            if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
                return None
            get_tick = ctypes.windll.kernel32.GetTickCount
            get_tick.restype = ctypes.c_uint32
            return ((get_tick() - info.dwTime) & 0xFFFFFFFF) / 1000.0
        if sys.platform == "darwin":
            out = subprocess.run(["ioreg", "-c", "IOHIDSystem", "-d", "4"], capture_output=True,
                                 text=True, timeout=2).stdout
            match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
            return int(match.group(1)) / 1e9 if match else None
    except Exception:
        return None
    return None


def allow_output() -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                   "decision": {"behavior": "allow"}}}


def deny_output() -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                   "decision": {"behavior": "deny",
                                                "message": "Lo rechazaste desde Clawdin."}}}


# ---------------------------------------------------------------- el relay

class Relay:
    def __init__(self, cfg: Config, *, clock=time.time, idle=idle_seconds, mqtt_factory=None):
        self.cfg = cfg
        self.clock = clock
        self.idle = idle
        self.topics = rp.topics(cfg.device_id)
        self.mqtt_factory = mqtt_factory or self._mqtt
        self.last_reason = ""  # por qué no decidió (logs, tests, --self-test)

    def _mqtt(self) -> MiniMqtt:
        return MiniMqtt(self.cfg.host, self.cfg.port, client_id=f"clawdin-pc-{secrets.token_hex(4)}",
                        username=self.cfg.username or None, password=self.cfg.password or None,
                        tls=self.cfg.tls, ca_file=self.cfg.ca_file or None, keepalive=30,
                        timeout=self.cfg.connect_timeout_s)

    def _skip(self, reason: str):
        self.last_reason = reason
        return None

    def _open(self, with_decisions: bool):
        """Conecta, se suscribe y lee la presencia. (mqtt, verifier) o None con last_reason."""
        mqtt = self.mqtt_factory()
        mqtt.connect()
        try:
            return self._read_presence(mqtt, with_decisions)
        except BaseException:
            mqtt.close()
            raise

    def _read_presence(self, mqtt: MiniMqtt, with_decisions: bool):
        subs = [(self.topics["presence"], 1)] + ([(self.topics["dec"], 1)] if with_decisions else [])
        mqtt.subscribe(subs)
        verifier = rp.Verifier(self.cfg.key, self.cfg.device_id)
        deadline = time.monotonic() + self.cfg.presence_wait_s
        presence = None
        while presence is None:
            msg = mqtt.wait_message(deadline - time.monotonic())
            if msg is None:
                break
            topic, payload, _ = msg
            if topic != self.topics["presence"]:
                continue
            try:
                presence = verifier.verify(topic, payload)
            except rp.RelayError as exc:
                mqtt.disconnect()
                return self._skip(f"presencia rechazada ({exc.code}): ¿la misma clave HMAC que el aparato?")
        if presence is None:
            mqtt.disconnect()
            return self._skip("el aparato nunca publicó su presencia")
        if not presence["online"]:
            mqtt.disconnect()
            return self._skip("el aparato está desconectado")
        if presence["ble"]:
            mqtt.disconnect()
            return self._skip("el aparato está con Claude Desktop por BLE")
        return mqtt, verifier

    def permission(self, event: dict) -> dict | None:
        """La salida del hook PermissionRequest, o None para no decidir."""
        self.last_reason = ""
        name = event.get("hook_event_name")
        if name not in (None, "PermissionRequest"):
            return self._skip(f"evento {name}: este modo es sólo para PermissionRequest")
        tool = event.get("tool_name")
        if not isinstance(tool, str) or not tool:
            return self._skip("sin tool_name")
        tool_input = event.get("tool_input")
        hint = describe(tool, tool_input)
        # El texto que ve el aparato y, además, la entrada entera (un comando
        # puede venir en otro campo, por ejemplo en una herramienta MCP).
        everything = json.dumps(tool_input, ensure_ascii=False) if tool_input is not None else ""
        if prompt_needs_pc(tool, hint) or is_destructive_command(everything):
            return self._skip("comando destructivo: se decide en la compu")
        try:
            # Mismo armado que después (ids nuevos): si no entra en 1 KB, ni se conecta.
            rp.build(self.cfg.key, self.topics["req"], "req", {"tool": tool, "hint": hint}, now=int(self.clock()))
        except rp.RelayError:
            return self._skip("no entra entero en el aparato: se decide en la compu")
        if self.cfg.away_after_s > 0:
            idle = self.idle()
            if idle is not None and idle < self.cfg.away_after_s:
                return self._skip(f"estás en la compu (sin tocar nada hace {idle:.0f} s)")
        opened = self._open(with_decisions=True)
        if opened is None:
            return None
        mqtt, verifier = opened
        try:
            return self._ask(mqtt, verifier, tool, hint)
        finally:
            mqtt.disconnect()

    def _ask(self, mqtt: MiniMqtt, verifier: rp.Verifier, tool: str, hint: str) -> dict | None:
        payload, req = rp.build(self.cfg.key, self.topics["req"], "req",
                                {"tool": tool, "hint": hint}, now=int(self.clock()))
        mqtt.publish(self.topics["req"], payload, qos=1)
        deadline = time.monotonic() + self.cfg.wait_s
        while True:
            msg = mqtt.wait_message(deadline - time.monotonic())
            if msg is None:
                self._cancel(mqtt, req["id"])
                return self._skip("pasaron los segundos de espera sin decisión")
            topic, data_raw, _ = msg
            if topic == self.topics["presence"]:
                try:
                    presence = verifier.verify(topic, data_raw)
                except rp.RelayError:
                    continue
                if not presence["online"] or presence["ble"]:
                    return self._skip("el aparato se desconectó o pasó a BLE mientras esperaba")
                continue
            if topic != self.topics["dec"]:
                continue
            try:
                dec = verifier.verify(topic, data_raw, int(self.clock()))
            except rp.RelayError as exc:
                log(f"decisión rechazada: {exc.code}")
                continue
            if dec["ref"] != req["id"]:
                continue  # de otro pedido (otra sesión de Claude Code)
            outcome = dec["outcome"]
            if outcome == "approved":
                # Doble chequeo: nada destructivo sale aprobado, pase lo que pase.
                if prompt_needs_pc(tool, hint):
                    return self._skip("destructivo (doble chequeo)")
                self.last_reason = "aprobado en Clawdin"
                return allow_output()
            if outcome == "denied":
                self.last_reason = "rechazado en Clawdin"
                return deny_output()
            return self._skip(f"Clawdin dijo {outcome}: se decide en la compu")

    def _cancel(self, mqtt: MiniMqtt, req_id: str) -> None:
        try:
            payload, _ = rp.build(self.cfg.key, self.topics["evt"], "evt",
                                  {"kind": "cancel", "ref": req_id}, now=int(self.clock()))
            mqtt.publish(self.topics["evt"], payload, qos=1)
        except Exception:
            pass

    def notify(self, kind: str) -> bool:
        """Aviso de una sola vía ("needs" o "done"). True si se publicó."""
        self.last_reason = ""
        opened = self._open(with_decisions=False)
        if opened is None:
            return False
        mqtt, _verifier = opened
        try:
            payload, _ = rp.build(self.cfg.key, self.topics["evt"], "evt", {"kind": kind},
                                  now=int(self.clock()))
            mqtt.publish(self.topics["evt"], payload, qos=1)
            self.last_reason = f"aviso {kind} enviado"
            return True
        finally:
            mqtt.disconnect()


def notification_kind(event: dict) -> str | None:
    kind = event.get("notification_type")
    if kind is None or kind in NEEDS_TYPES:
        return "needs"
    return None


# ---------------------------------------------------------------- hooks

def read_event() -> dict:
    raw = sys.stdin.buffer.read()
    data = json.loads(raw.decode("utf-8") or "{}")
    return data if isinstance(data, dict) else {}


def run_hook(mode: str, event: dict, relay: Relay | None = None) -> dict | None:
    """Corre un hook. Nunca lanza: ante cualquier error, no decide."""
    started = time.monotonic()
    try:
        relay = relay or Relay(load_config())
        if mode == "permission":
            out = relay.permission(event)
            tool = event.get("tool_name", "?")
            log(f"permiso {tool}: {relay.last_reason or 'sin decisión'} ({time.monotonic() - started:.1f} s)")
            return out
        if mode == "notification":
            kind = notification_kind(event)
            if kind is None:
                return None
            relay.notify(kind)
        elif mode == "stop":
            relay.notify("done")
        log(f"{mode}: {relay.last_reason or 'nada'}")
    except ConfigError as exc:
        log(f"{mode}: configuración: {exc}")
    except (MqttError, OSError, TimeoutError, ValueError, rp.RelayError) as exc:
        log(f"{mode}: {type(exc).__name__}: {exc}")
    except Exception as exc:  # el hook nunca se rompe: Claude Code sigue como siempre
        log(f"{mode}: error inesperado {type(exc).__name__}: {exc}")
    return None


# ---------------------------------------------------------------- --check

def check(out=print) -> int:
    try:
        cfg = load_config()
    except ConfigError as exc:
        out(f"Configuración: {exc}")
        return 1
    out(f"Config: {config_path()}")
    if os.name == "posix":
        mode = config_path().stat().st_mode
        if mode & (stat.S_IRWXG | stat.S_IRWXO):
            out("AVISO: relay.json lo pueden leer otros usuarios: chmod 600")
    out(f"Broker: {cfg.host}:{cfg.port} ({'TLS' if cfg.tls else 'sin TLS'}), usuario {cfg.username}")
    out(f"Aparato: {cfg.device_id}")
    relay = Relay(cfg)
    try:
        mqtt = relay.mqtt_factory()
        mqtt.connect()
    except (MqttError, OSError) as exc:
        out(f"No me pude conectar al broker: {exc}")
        return 1
    try:
        out("Conectado al broker.")
        mqtt.subscribe([(relay.topics["presence"], 1)])
        msg = mqtt.wait_message(3.0)
        if msg is None:
            out("Clawdin todavía no publicó su presencia (¿lo configuraste? ¿tiene WiFi?).")
            return 0
        try:
            presence = rp.Verifier(cfg.key, cfg.device_id).verify(msg[0], msg[1])
        except rp.RelayError as exc:
            out(f"La presencia de Clawdin no pasa la verificación ({exc.code}): ¿la misma clave HMAC y el mismo id?")
            return 1
        when = time.strftime("%d/%m %H:%M", time.localtime(presence["ts"]))
        if not presence["online"]:
            out(f"Clawdin está desconectado (desde las {when}).")
        elif presence["ble"]:
            out(f"Clawdin está conectado y con Claude Desktop por BLE (desde las {when}): los permisos van por ahí.")
        else:
            out(f"Clawdin está conectado (desde las {when}): los permisos van a llegar por el relay.")
        idle = idle_seconds()
        if cfg.away_after_s > 0:
            if idle is None:
                out("No puedo saber si estás usando la compu: se le va a preguntar siempre a Clawdin.")
            else:
                out(f"Se le pregunta a Clawdin cuando no tocás la compu hace {cfg.away_after_s:.0f} s o más.")
        return 0
    except (MqttError, OSError) as exc:
        out(f"El broker cortó: {exc}")
        return 1
    finally:
        mqtt.disconnect()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("mode", nargs="?", choices=("permission", "notification", "stop"))
    parser.add_argument("--check", action="store_true", help="probar la conexión con el broker de verdad")
    parser.add_argument("--self-test", action="store_true", help="probar todo contra un broker falso local")
    args = parser.parse_args(argv)
    if args.self_test or args.check:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass
    if args.self_test:
        import relay_selftest
        return relay_selftest.run()
    if args.check:
        return check()
    if not args.mode:
        parser.print_help()
        return 2
    try:
        event = read_event()
    except Exception as exc:
        log(f"{args.mode}: no pude leer el evento: {exc}")
        return 0
    out = run_hook(args.mode, event)
    if out is not None:
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
