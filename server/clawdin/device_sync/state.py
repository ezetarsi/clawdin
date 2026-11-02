"""Lo que el Studio le pide al aparato y lo que el aparato contó (sólo biblioteca estándar).

En ``settings.json`` (lo escribe el Studio)::

    "device": {
        "volume":     {"value": 60, "rev": 1730000000000},
        "brightness": {"value": 80, "rev": ...},
        "drama_mode": {"value": false, "rev": ...},
        "night":      {"value": {"enabled": true, "start": 23, "end": 8}, "rev": ...},
        "reboot":     {"rev": ...}
    },
    "wifi_ops": [
        {"rev": ..., "op": "add", "ssid": "Casa", "password": "..."},
        {"rev": ..., "op": "remove", "ssid": "Viejo"}
    ]

En ``status.json`` (lo escribe xiaozhi-server cuando Clawdin se conecta)::

    {"schema": 1, "device_id": "aa:bb:...", "last_seen": "2026-11-02T12:00:00Z",
     "firmware_version": "1.4.0", "volume": 60, "brightness": 80,
     "battery": {"level": 85, "charging": false}, "drama_mode": false,
     "night": {"enabled": true, "start": 23, "end": 8}, "timezone_offset": -3,
     "wifi": {"current": "Casa", "saved": ["Casa", "Oficina"]},
     "applied": {"volume": 1730000000000, "wifi": ...},
     "errors": {"night": "..."}, "missing_tools": [...]}

Un cambio está pendiente mientras su ``rev`` sea mayor que ``applied[clave]``.
Las redes se aplican en orden: ``applied["wifi"]`` es la última operación hecha.
Los números de revisión salen del reloj (milisegundos), así que siguen creciendo
aunque se borre ``settings.json``.

Dónde está ``status.json``: ``CLAWDIN_DEVICE_STATUS_FILE`` o
``data/device/status.json`` relativo a la carpeta de trabajo (en Docker,
/opt/xiaozhi-esp32-server/data/device, el volumen ``device-state``). El Studio
lo busca en ``STUDIO_DEVICE_STATUS_FILE`` o ``$STUDIO_DATA_DIR/../device/status.json``.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = [
    "DEVICE_KEYS",
    "SETTING_KEYS",
    "STATUS_FILE_ENV",
    "clean_device_entry",
    "clean_wifi_op",
    "max_rev",
    "pending_device_changes",
    "pending_wifi_ops",
    "read_status",
    "status_path",
    "write_status",
]

STATUS_FILE_ENV = "CLAWDIN_DEVICE_STATUS_FILE"
STATUS_FILE_NAME = "status.json"
DEFAULT_STATUS_FILE = Path("data") / "device" / STATUS_FILE_NAME
SCHEMA_VERSION = 1
MAX_STATUS_BYTES = 64 * 1024

# Ajustes con valor, en el orden en que se aplican; "reboot" va siempre al final.
SETTING_KEYS = ("volume", "brightness", "drama_mode", "night")
DEVICE_KEYS = SETTING_KEYS + ("reboot",)
WIFI_KEY = "wifi"

MAX_SSID_BYTES = 32  # 802.11
MIN_PASSWORD = 8  # WPA2: de 8 a 63 caracteres (o 64 hexadecimales); vacía = red abierta
MAX_PASSWORD = 64


# --------------------------------------------------------------------------- validación
def _rev(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _percent(value: Any) -> Optional[int]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = int(round(value))
    return number if 0 <= number <= 100 else None


def _hour(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 23 else None


def clean_night(value: Any) -> Optional[Dict[str, Any]]:
    """``{"enabled", "start", "end"}`` con horas de 0 a 23, o None si no sirve."""
    if not isinstance(value, Mapping):
        return None
    start, end = _hour(value.get("start")), _hour(value.get("end"))
    enabled = value.get("enabled", True)
    if start is None or end is None or not isinstance(enabled, bool):
        return None
    return {"enabled": enabled and start != end, "start": start, "end": end}


def clean_value(key: str, value: Any) -> Any:
    """El valor de un ajuste, o None si no es válido para esa clave."""
    if key in ("volume", "brightness"):
        return _percent(value)
    if key == "drama_mode":
        return value if isinstance(value, bool) else None
    if key == "night":
        return clean_night(value)
    return None


def clean_device_entry(key: str, entry: Any) -> Optional[Dict[str, Any]]:
    if key not in DEVICE_KEYS or not isinstance(entry, Mapping):
        return None
    rev = _rev(entry.get("rev"))
    if rev is None:
        return None
    if key == "reboot":
        return {"rev": rev}
    value = clean_value(key, entry.get("value"))
    return None if value is None else {"value": value, "rev": rev}


def valid_ssid(ssid: Any) -> bool:
    return isinstance(ssid, str) and ssid != "" and len(ssid.encode("utf-8")) <= MAX_SSID_BYTES and ssid.isprintable()


def valid_password(password: Any) -> bool:
    if password == "":
        return True
    return (
        isinstance(password, str)
        and MIN_PASSWORD <= len(password) <= MAX_PASSWORD
        and password.isascii()
        and password.isprintable()
    )


def clean_wifi_op(op: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(op, Mapping):
        return None
    rev, kind, ssid = _rev(op.get("rev")), op.get("op"), op.get("ssid")
    if rev is None or kind not in ("add", "remove") or not valid_ssid(ssid):
        return None
    if kind == "remove":
        return {"rev": rev, "op": "remove", "ssid": ssid}
    password = op.get("password", "")
    if not valid_password(password):
        return None
    return {"rev": rev, "op": "add", "ssid": ssid, "password": password}


# --------------------------------------------------------------------------- pendientes
def applied_revs(status: Mapping[str, Any]) -> Dict[str, int]:
    applied = status.get("applied") if isinstance(status, Mapping) else None
    if not isinstance(applied, Mapping):
        return {}
    return {str(key): value for key, value in applied.items() if _rev(value) is not None}


def device_entries(settings: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    raw = settings.get("device") if isinstance(settings, Mapping) else None
    if not isinstance(raw, Mapping):
        return {}
    entries = {}
    for key in DEVICE_KEYS:
        entry = clean_device_entry(key, raw.get(key))
        if entry is not None:
            entries[key] = entry
    return entries


def wifi_ops(settings: Mapping[str, Any]) -> List[Dict[str, Any]]:
    raw = settings.get("wifi_ops") if isinstance(settings, Mapping) else None
    if not isinstance(raw, list):
        return []
    ops = [op for op in (clean_wifi_op(item) for item in raw) if op is not None]
    return sorted(ops, key=lambda op: op["rev"])


def pending_device_changes(settings: Mapping[str, Any], status: Mapping[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Los ajustes pedidos en el Studio que el aparato todavía no aplicó."""
    applied = applied_revs(status)
    return {key: entry for key, entry in device_entries(settings).items() if entry["rev"] > applied.get(key, 0)}


def pending_wifi_ops(settings: Mapping[str, Any], status: Mapping[str, Any]) -> List[Dict[str, Any]]:
    done = applied_revs(status).get(WIFI_KEY, 0)
    return [op for op in wifi_ops(settings) if op["rev"] > done]


def max_rev(settings: Mapping[str, Any], status: Mapping[str, Any]) -> int:
    revs = [entry["rev"] for entry in device_entries(settings).values()]
    revs += [op["rev"] for op in wifi_ops(settings)]
    revs += list(applied_revs(status).values())
    return max(revs, default=0)


# --------------------------------------------------------------------------- status.json
def status_path(environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    explicit = (env.get(STATUS_FILE_ENV) or "").strip()
    return Path(explicit) if explicit else DEFAULT_STATUS_FILE


def read_status(path: os.PathLike) -> Dict[str, Any]:
    """El contenido de status.json, o ``{}`` si no está o no se puede leer."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_STATUS_BYTES + 1)
    except OSError:
        return {}
    if len(raw) > MAX_STATUS_BYTES:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def write_status(path: os.PathLike, status: Mapping[str, Any]) -> None:
    # Import tardío: fsutil vive en el paquete del Studio (también sólo biblioteca estándar).
    from clawdin.studio_api.fsutil import atomic_write_json

    data = dict(status)
    data["schema"] = SCHEMA_VERSION
    atomic_write_json(path, data)
