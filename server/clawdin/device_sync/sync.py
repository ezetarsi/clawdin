"""Aplicar lo pendiente y leer cómo quedó el aparato, con una función ``call_tool``.

No sabe nada de xiaozhi: ``call_tool(nombre, argumentos)`` es una corrutina que
llama a una herramienta MCP del aparato y devuelve su resultado (texto o JSON),
o tira una excepción. Así se prueba sin server (``tests/test_device_sync.py``).

Qué pasa con cada error:

* La herramienta no existe (firmware viejo): queda pendiente, con el aviso de
  actualizar el firmware.
* El aparato contestó con un error (``MCP错误``, ``isError``): no se reintenta
  (volvería a fallar igual); queda el mensaje en ``errors``.
* No contestó a tiempo o se cortó: queda pendiente y se prueba la próxima vez.

Las redes se aplican en orden y se cortan en el primer error que se puede
reintentar, así ``applied["wifi"]`` siempre es "todo hasta acá está hecho".
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Dict, List, Mapping, Optional

from .state import (
    SETTING_KEYS,
    WIFI_KEY,
    applied_revs,
    clean_night,
    pending_device_changes,
    pending_wifi_ops,
)

__all__ = ["TOOLS", "SyncResult", "sync_device", "utc_now"]

CallTool = Callable[[str, Dict[str, Any]], Awaitable[Any]]

# Herramientas del aparato. Las de xiaozhi están en main/mcp_server.cc; las de
# Clawdin, en firmware/clawdin/boards/clawdin-amoled-1.75/clawdin_amoled_1_75.cc.
TOOLS = {
    "status": "self.get_device_status",
    "info": "self.clawdin.get_settings",
    "volume": "self.audio_speaker.set_volume",
    "brightness": "self.screen.set_brightness",
    "drama_mode": "self.clawdin.set_drama_mode",
    "night": "self.clawdin.set_night_hours",
    "wifi_add": "self.clawdin.wifi_add",
    "wifi_remove": "self.clawdin.wifi_remove",
    "reboot": "self.reboot",
}

OLD_FIRMWARE = "El firmware de Clawdin no sabe hacer esto todavía: actualizalo y se aplica solo."
NO_ANSWER = "Clawdin no contestó a tiempo: se vuelve a probar la próxima vez que se conecte."
_UNSUPPORTED_MARKERS = ("unknown tool", "method not implemented")
_REJECTED_MARKERS = ("mcp错误", "devolvió error", "工具调用错误")


BOARD_NAME_RE = re.compile(r"^[a-z0-9.-]{1,64}$")  # el de main/CMakeLists.txt de xiaozhi


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def classify(exc: BaseException) -> str:
    """``unsupported``, ``rejected`` (el aparato dijo que no) o ``retry``."""
    text = str(exc).lower()
    if any(marker in text for marker in _UNSUPPORTED_MARKERS):
        return "unsupported"
    if any(marker in text for marker in _REJECTED_MARKERS):
        return "rejected"
    return "retry"


def device_message(exc: BaseException) -> str:
    """Lo que dijo el aparato, sin el envoltorio del server."""
    text = str(exc)
    for prefix in ("MCP错误:", "MCP错误：", "工具调用错误:", "la herramienta devolvió error:"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    return text.strip()[:200] or type(exc).__name__


def _as_json(raw: Any) -> Optional[Dict[str, Any]]:
    data = raw
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def _int(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return int(round(value))


def _tool_args(key: str, value: Any) -> Dict[str, Any]:
    if key == "volume":
        return {"volume": value}
    if key == "brightness":
        return {"brightness": value}
    if key == "drama_mode":
        return {"enabled": value}
    # night: con el horario apagado, la misma hora de inicio y de fin.
    start, end = (value["start"], value["end"]) if value["enabled"] else (0, 0)
    return {"start_hour": start, "end_hour": end}


class SyncResult:
    """El status nuevo y, si hay que reiniciar, después de guardarlo."""

    def __init__(self, status: Dict[str, Any], reboot: bool) -> None:
        self.status = status
        self.reboot = reboot


def read_device_status(raw: Any, status: Dict[str, Any]) -> None:
    """self.get_device_status de xiaozhi -> volumen, brillo, batería y la red en uso."""
    data = _as_json(raw)
    if data is None:
        return
    speaker = data.get("audio_speaker") if isinstance(data.get("audio_speaker"), dict) else {}
    screen = data.get("screen") if isinstance(data.get("screen"), dict) else {}
    if _int(speaker.get("volume")) is not None:
        status["volume"] = _int(speaker.get("volume"))
    if _int(screen.get("brightness")) is not None:
        status["brightness"] = _int(screen.get("brightness"))
    battery = data.get("battery")
    if isinstance(battery, dict) and _int(battery.get("level")) is not None:
        status["battery"] = {"level": _int(battery.get("level")), "charging": battery.get("charging") is True}
    else:
        status.pop("battery", None)
    network = data.get("network")
    if isinstance(network, dict) and isinstance(network.get("ssid"), str):
        wifi = dict(status.get("wifi") or {})
        wifi["current"] = network["ssid"] or None
        if isinstance(network.get("signal"), str):
            wifi["signal"] = network["signal"]
        status["wifi"] = wifi


def read_clawdin_settings(raw: Any, status: Dict[str, Any]) -> None:
    """self.clawdin.get_settings -> versión, horario de noche, modo y redes guardadas."""
    data = _as_json(raw)
    if data is None:
        return
    if isinstance(data.get("version"), str) and data["version"]:
        status["firmware_version"] = data["version"][:32]
    # El modelo (BOARD_NAME): con él se sabe qué archivo de data/bin es para esta placa.
    # Sólo lo manda el firmware que sabe buscar una actualización al toque.
    if isinstance(data.get("board"), str) and BOARD_NAME_RE.match(data["board"]):
        status["board"] = data["board"]
    if isinstance(data.get("drama_mode"), bool):
        status["drama_mode"] = data["drama_mode"]
    night = data.get("night")
    if isinstance(night, dict):
        cleaned = clean_night({"start": night.get("start_hour"), "end": night.get("end_hour")})
        if cleaned is not None:
            status["night"] = cleaned
    saved = data.get("wifi_saved")
    if isinstance(saved, list):
        wifi = dict(status.get("wifi") or {})
        wifi["saved"] = [ssid for ssid in saved if isinstance(ssid, str)][:20]
        status["wifi"] = wifi


async def sync_device(
    call_tool: CallTool,
    settings: Mapping[str, Any],
    previous: Mapping[str, Any],
    *,
    device_id: Optional[str] = None,
    timezone_offset: Optional[float] = None,
    now: Optional[str] = None,
    log: Callable[[str, str], None] = lambda level, message: None,
) -> SyncResult:
    """Aplica lo pendiente de ``settings`` y devuelve el status nuevo.

    Si había un reinicio pendiente, ``result.reboot`` es True y ya figura como
    aplicado: quien llama guarda el status y después llama a ``self.reboot``
    (el aparato se desconecta y no contesta).
    """
    status: Dict[str, Any] = {k: v for k, v in dict(previous).items() if k not in ("applied", "errors")}
    applied = applied_revs(previous)
    old_errors = previous.get("errors")
    errors = {str(k): str(v) for k, v in old_errors.items()} if isinstance(old_errors, dict) else {}
    missing: List[str] = []
    status["last_seen"] = now or utc_now()
    if device_id:
        status["device_id"] = device_id
    if timezone_offset is not None:
        status["timezone_offset"] = timezone_offset

    async def attempt(key: str, tool: str, args: Dict[str, Any], what: str = "") -> str:
        """Llama y anota el error. Devuelve ``ok``, ``unsupported``, ``rejected`` o ``retry``."""
        try:
            await call_tool(tool, args)
        except Exception as exc:
            kind = classify(exc)
            if kind == "unsupported":
                missing.append(tool)
                errors[key] = OLD_FIRMWARE
            elif kind == "rejected":
                errors[key] = f"{what or 'Clawdin dijo que no'}: {device_message(exc)}"
            else:
                errors[key] = NO_ANSWER
            log("warning", f"device_sync: {tool} falló ({kind}): {type(exc).__name__}")
            return kind
        errors.pop(key, None)
        return "ok"

    pending = pending_device_changes(settings, previous)
    for key in SETTING_KEYS:
        entry = pending.get(key)
        if entry is None:
            continue
        outcome = await attempt(key, TOOLS[key], _tool_args(key, entry["value"]))
        if outcome in ("ok", "rejected"):
            applied[key] = entry["rev"]
        if outcome == "ok":
            log("info", f"device_sync: {key} aplicado")

    for op in pending_wifi_ops(settings, previous):
        if op["op"] == "add":
            args = {"ssid": op["ssid"], "password": op["password"]}
            outcome = await attempt(WIFI_KEY, TOOLS["wifi_add"], args, f"No pude agregar la red {op['ssid']}")
        else:
            args = {"ssid": op["ssid"]}
            outcome = await attempt(WIFI_KEY, TOOLS["wifi_remove"], args, f"No pude borrar la red {op['ssid']}")
        if outcome not in ("ok", "rejected"):
            break  # en orden: lo que sigue espera a la próxima conexión
        applied[WIFI_KEY] = op["rev"]
        log("info", f"device_sync: red {'agregada' if op['op'] == 'add' else 'borrada'}")

    # Cómo quedó: las dos lecturas son de sólo lectura y no tocan nada.
    for name, reader in (("status", read_device_status), ("info", read_clawdin_settings)):
        try:
            reader(await call_tool(TOOLS[name], {}), status)
        except Exception as exc:
            if classify(exc) == "unsupported":
                missing.append(TOOLS[name])
            log("warning", f"device_sync: no pude leer {TOOLS[name]}: {type(exc).__name__}")

    reboot = False
    entry = pending.get("reboot")
    if entry is not None:
        applied["reboot"] = entry["rev"]
        errors.pop("reboot", None)
        reboot = True

    status["applied"] = applied
    status["errors"] = errors
    status["missing_tools"] = sorted(set(missing))
    return SyncResult(status, reboot)
