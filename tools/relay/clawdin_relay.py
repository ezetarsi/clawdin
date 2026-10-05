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

  0. CLAWDIN_RELAY=off, o una sesión sin nadie mirando (claude -p, el Agent
     SDK: CLAUDE_CODE_ENTRYPOINT sdk-*) -> no hace nada. Ahí PermissionRequest
     corre igual, para pedidos que Claude Code iba a rechazar solo.
  1. Lee ~/.clawdin/relay.json (o la ruta de CLAWDIN_RELAY_CONFIG).
  2. Lo que Clawdin no puede mostrar entero no se le manda -> no decide:
     comandos destructivos (el mismo detector que el firmware, sobre cada texto
     de la entrada), preguntas y planes (AskUserQuestion, ExitPlanMode), un
     Bash sin sandbox, ediciones de archivos sensibles (~/.claude, .git/hooks,
     el propio relay...) y todo lo que no entra en la línea de la pantalla.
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
import threading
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

# El hook de permiso tiene 60 s en settings.json (install_relay.py). Todo lo
# del relay (conectarse, la presencia, esperar a Clawdin) entra en 50 s, así
# siempre queda tiempo para mandarle el "cancel" al aparato; y main() corta el
# proceso a los 57 s sin decidir, pase lo que pase.
HOOK_TIMEOUT_S = 60
HOOK_BUDGET_S = 50.0
WATCHDOG_S = {"permission": 57.0, "notification": 30.0, "stop": 30.0}

# Lo que entra en la línea del cartel de Clawdin, con el corrimiento contra el
# quemado de la pantalla (kBannerMaxChars en firmware/clawdin/director/
# prompt_banner.h; un test verifica que sean iguales). El director muestra
# "<herramienta>: <texto>": lo que no entra ahí no se ve, y lo que no se ve no
# se aprueba en el aparato (la misma regla por BLE y por el relay).
BANNER_MAX_CHARS = 35

# Lo que la fuente del cartel dibuja fuera de ASCII con un glifo propio
# (BannerShowsCodePoint en firmware/clawdin/director/banner_fold.h): letras
# con acento, comillas y rayas tipográficas, signos de ancho completo. Lo demás
# sale '?', se junta con los espacios o no se dibuja, y no se aprueba. Los
# tests lo comparan con firmware/clawdin/tests/banner_vectors.json.
BANNER_SHOWN_BEYOND_ASCII = frozenset(
    cp
    for lo, hi in ((0xAA, 0xAB), (0xB0, 0xB0), (0xB4, 0xB4), (0xB7, 0xB7), (0xBA, 0xBB),
                   (0xC0, 0xC5), (0xC7, 0xCF), (0xD1, 0xD6), (0xD8, 0xDD), (0xE0, 0xE5),
                   (0xE7, 0xEF), (0xF1, 0xF6), (0xF8, 0xFD), (0xFF, 0xFF), (0x2013, 0x2014),
                   (0x2018, 0x2019), (0x201C, 0x201D), (0x2022, 0x2022), (0x3001, 0x3002),
                   (0xFF01, 0xFF1E), (0xFF20, 0xFF5E))
    for cp in range(lo, hi + 1)
)

# Herramientas integradas y el campo que muestra el cuadro de permiso. El resto
# (MCP incluidas) muestra todos sus valores: nunca se elige un campo
# "description" escrito por el modelo en vez de lo que de verdad se ejecuta.
HINT_FIELDS = {
    "Bash": "command", "PowerShell": "command",
    "Read": "file_path", "Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path", "NotebookRead": "notebook_path",
    "WebFetch": "url", "WebSearch": "query",
}
FILE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

# Un "allow" pelado no contesta una pregunta, y aprobar un plan sale del modo
# plan: esos se contestan en la compu.
PC_ONLY_TOOLS = {"AskUserQuestion", "ExitPlanMode"}

# Editar estos archivos puede cambiar qué se aprueba solo (hooks, permisos, el
# relay mismo) o qué corre al abrir una terminal: se decide en la compu.
SENSITIVE_PATH_PARTS = ("/.claude/", "/.clawdin/", "/.git/hooks/", "/.git/config", "/.ssh/",
                        "/.bashrc", "/.bash_profile", "/.zshrc", "/.zprofile", "/.profile",
                        "profile.ps1", "/tools/relay/")

# Sesiones sin nadie mirando (claude -p y el Agent SDK). A verificar con cada
# versión de Claude Code: la documentación no lista los valores.
NON_INTERACTIVE_ENTRYPOINTS = {"sdk-cli", "sdk-py", "sdk-ts"}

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
        # Más de ~33 s no cambia nada: el aparato se rinde a los 30.
        wait_s=_number(data, "wait_s", 33, 5, 40),
        away_after_s=_number(data, "away_after_s", 90, 0, 24 * 3600),
        presence_wait_s=_number(data, "presence_wait_s", 2, 0.2, 5),
        connect_timeout_s=_number(data, "connect_timeout_s", 8, 1, 15),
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

MAX_DEPTH = 16


def iter_strings(value, depth: int = 0):
    """Cada texto de la entrada sin escapar (claves incluidas), recorriendo dicts y listas.

    Más de MAX_DEPTH niveles lanza ValueError (no es algo que mande Claude Code).
    """
    if depth > MAX_DEPTH:
        raise ValueError("entrada demasiado anidada")
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from iter_strings(item, depth + 1)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from iter_strings(item, depth + 1)


def _values_text(value, depth: int = 0) -> str:
    """Los valores sin escapar, en orden de clave y separados por espacios."""
    if depth > MAX_DEPTH:
        raise ValueError("entrada demasiado anidada")
    if isinstance(value, dict):
        parts = [_values_text(value[k], depth + 1) for k in sorted(value, key=str)]
    elif isinstance(value, (list, tuple)):
        parts = [_values_text(v, depth + 1) for v in value]
    elif value is None:
        return ""
    else:
        return value if isinstance(value, str) else json.dumps(value)
    return " ".join(p for p in parts if p)


def _short_path(path: str, cwd) -> str:
    """La ruta relativa a la carpeta del proyecto si está adentro (más corta, como en el cuadro)."""
    if not isinstance(cwd, str) or not cwd or not os.path.isabs(path) or not os.path.isabs(cwd):
        return path
    try:
        if os.path.commonpath([os.path.normcase(path), os.path.normcase(cwd)]) != os.path.normcase(cwd):
            return path
        rel = os.path.relpath(path, cwd)
    except ValueError:  # otra unidad en Windows
        return path
    return path if rel in (".", "") else rel.replace("\\", "/")


def describe(tool_name: str, tool_input, cwd=None) -> str:
    """El texto que el aparato muestra para el permiso (lo que verías en el cuadro).

    Las herramientas integradas muestran su campo (el comando, el archivo, la
    URL); cualquier otra, todos sus valores sin escapar.
    """
    if not isinstance(tool_input, dict):
        return ""
    field = HINT_FIELDS.get(tool_name)
    if field is not None:
        value = tool_input.get(field)
        if isinstance(value, str) and value:
            return _short_path(value, cwd) if field.endswith("_path") else value
    return _values_text(tool_input)


def banner_text(tool: str, hint: str) -> str:
    """Lo que escribe el director en el cartel (GestureDirector::UpdateBanner)."""
    return f"{tool}: {hint}" if tool and hint else (hint or tool)


def fits_banner(tool: str, hint: str) -> bool:
    """Si el cartel de Clawdin muestra el pedido entero (una línea, sin cortar).

    El mismo criterio que PromptFitsBanner (prompt_banner.h): hacen falta la
    herramienta y el texto, cada uno con algo visible además de espacios (una
    herramienta MCP sin argumentos se decide en la compu); nada de caracteres
    de control (un salto de línea escondería otro comando; un NUL lo cortaría
    en el C++) ni de lo que la fuente no dibuja tal cual
    (BANNER_SHOWN_BEYOND_ASCII); y, como mucho, BANNER_MAX_CHARS caracteres.
    ToBannerAscii junta espacios seguidos y nunca alarga el texto: contar los
    caracteres tal cual es el lado seguro.
    """
    if not tool or not hint:
        return False
    for part in (tool, hint):
        if not part.strip(" "):
            return False
        for ch in part:
            cp = ord(ch)
            if cp < 0x20 or cp == 0x7F or (cp >= 0x80 and cp not in BANNER_SHOWN_BEYOND_ASCII):
                return False
    return len(tool) + 2 + len(hint) <= BANNER_MAX_CHARS


def is_sensitive_path(path) -> bool:
    if not isinstance(path, str) or not path:
        return False
    norm = "/" + path.replace("\\", "/").lower().lstrip("/")
    if any(part in norm for part in SENSITIVE_PATH_PARTS):
        return True
    return norm.startswith("/" + HERE.as_posix().lower().lstrip("/"))


def pc_only_reason(tool: str, tool_input, hint: str) -> str | None:
    """Por qué este permiso se decide sí o sí en la compu, o None si Clawdin lo puede ver entero."""
    if tool in PC_ONLY_TOOLS:
        return "pregunta o plan: se contesta en la compu"
    # El texto del cartel, cada texto de la entrada sin escapar (un comando puede
    # venir en otro campo, después de un salto de línea o entre comillas) y, de
    # yapa, la entrada entera como JSON.
    texts = list(iter_strings(tool_input))
    everything = json.dumps(tool_input, ensure_ascii=False) if tool_input is not None else ""
    if (prompt_needs_pc(tool, hint) or any(is_destructive_command(t) for t in texts)
            or is_destructive_command(everything)):
        return "comando destructivo: se decide en la compu"
    if isinstance(tool_input, dict):
        if tool_input.get("dangerouslyDisableSandbox"):
            return "sin sandbox: se decide en la compu"
        if tool in FILE_TOOLS and any(is_sensitive_path(tool_input.get(k)) for k in ("file_path", "notebook_path")):
            return "archivo sensible: se decide en la compu"
    if not fits_banner(tool, hint):
        return "no entra entero en la pantalla de Clawdin: se decide en la compu"
    return None


def disabled_reason(env=None) -> str | None:
    """Por qué el relay no tiene que hacer nada en esta sesión, o None."""
    env = os.environ if env is None else env
    if str(env.get("CLAWDIN_RELAY", "")).strip().lower() in ("off", "0", "no", "false"):
        return "apagado con CLAWDIN_RELAY"
    entry = env.get("CLAUDE_CODE_ENTRYPOINT", "")
    if entry in NON_INTERACTIVE_ENTRYPOINTS:
        return f"sesión sin nadie mirando ({entry})"
    return None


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
    def __init__(self, cfg: Config, *, clock=time.time, idle=idle_seconds, mqtt_factory=None,
                 budget_s: float = HOOK_BUDGET_S):
        self.cfg = cfg
        self.budget_s = budget_s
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
        started = time.monotonic()
        tool_input = event.get("tool_input")
        try:
            hint = describe(tool, tool_input, event.get("cwd"))
            reason = pc_only_reason(tool, tool_input, hint)
        except ValueError:
            return self._skip("entrada demasiado anidada: se decide en la compu")
        if reason is not None:
            return self._skip(reason)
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
            # Lo que queda del presupuesto, con 2 s para el "cancel" del final.
            left = started + self.budget_s - 2.0 - time.monotonic()
            if left < min(self.cfg.wait_s, 5.0):
                return self._skip("se fue el tiempo conectándose: se decide en la compu")
            return self._ask(mqtt, verifier, tool, hint, min(self.cfg.wait_s, left))
        finally:
            mqtt.disconnect()

    def _ask(self, mqtt: MiniMqtt, verifier: rp.Verifier, tool: str, hint: str, wait_s: float) -> dict | None:
        payload, req = rp.build(self.cfg.key, self.topics["req"], "req",
                                {"tool": tool, "hint": hint}, now=int(self.clock()))
        mqtt.publish(self.topics["req"], payload, qos=1)
        deadline = time.monotonic() + wait_s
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
                # Doble chequeo: nada destructivo ni que no se viera entero sale aprobado.
                if prompt_needs_pc(tool, hint) or not fits_banner(tool, hint):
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
        off = disabled_reason()
        if off is not None:
            log(f"{mode}: {off}")
            return None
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
    off = disabled_reason()
    if off is not None:
        out(f"AVISO: en esta terminal el relay no haría nada ({off}).")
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
    # Pase lo que pase (un DNS colgado, un broker que no contesta), el proceso
    # termina antes que el timeout de Claude Code y sin decidir. Los avisos van
    # con "async", y ahí Claude Code no aplica ningún timeout: éste es el único.
    watchdog = threading.Timer(WATCHDOG_S[args.mode], os._exit, args=(0,))
    watchdog.daemon = True
    watchdog.start()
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
