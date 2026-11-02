"""Ajustes de Clawdin Studio (``settings.json``).

El Studio los escribe (``PUT /api/settings``) y el proveedor de TTS los lee en
cada frase con ``read_active_voice_preset``: un cambio de voz vale desde la
frase siguiente, sin reiniciar el servidor de voz.

Dónde está el archivo, en este orden:

1. ``STUDIO_SETTINGS_FILE``.
2. ``$STUDIO_DATA_DIR/settings.json``.
3. ``data/studio/settings.json``, relativo a la carpeta de trabajo. En Docker,
   xiaozhi-server corre en /opt/xiaozhi-esp32-server, así que el TTS lo busca
   en /opt/xiaozhi-esp32-server/data/studio/settings.json (el volumen de datos
   que comparte con el Studio).

Formato::

    {"schema": 1, "voice_preset": "timido_tomas",
     "personality": {"tone": "tierno", "talk": "poco"}, "device_name": "Clawdin",
     "device": {...}, "wifi_ops": [...], "updated_at": "2026-10-04T22:00:00Z"}

Sin ``voice_preset`` (o sin archivo) manda lo de siempre: ``CLAWDIN_TTS_PRESET``
y después el ``preset`` de la config del server.

``personality`` la lee el LLM en cada pedido (``read_personality``). ``device`` y
``wifi_ops`` son los cambios para el aparato que se aplican la próxima vez que
se conecta: los escribe ``device_store.py`` y su formato está en
``clawdin/device_sync/state.py``. ``wifi_ops`` puede tener contraseñas de WiFi
hasta que el aparato las toma: nunca salen por la API ni van al log.

Este módulo sólo usa la biblioteca estándar: lo importa el TTS dentro del
server, en cada conexión.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from clawdin.device_sync.state import clean_device_entry, clean_wifi_op

from .fsutil import atomic_write_json

__all__ = [
    "DATA_DIR_ENV",
    "SETTINGS_FILE_ENV",
    "SettingsError",
    "SettingsStore",
    "read_active_voice_preset",
    "read_personality",
    "read_settings",
    "settings_path",
]

SETTINGS_FILE_ENV = "STUDIO_SETTINGS_FILE"
DATA_DIR_ENV = "STUDIO_DATA_DIR"
SETTINGS_FILE_NAME = "settings.json"
DEFAULT_DATA_DIR = Path("data") / "studio"
SCHEMA_VERSION = 1
MAX_SETTINGS_BYTES = 64 * 1024
FALLBACK_VOICE_PRESET = "timido_tomas"  # = clawdin.tts.robot_voice.DEFAULT_PRESET_NAME
TTS_PRESET_ENV = "CLAWDIN_TTS_PRESET"

# Lo que se puede cambiar con PUT y lo que GET agrega por su cuenta (se ignora en PUT,
# así el Studio puede devolver el mismo objeto que recibió).
WRITABLE_KEYS = ("voice_preset", "personality", "device_name")
READ_ONLY_KEYS = ("voice_preset_source", "default_voice_preset", "updated_at", "schema")

# Personalidad: el tono y cuánto habla (el LLM lo lee en cada pedido).
TONES = ("normal", "tierno", "gracioso", "serio")
TALK_LEVELS = ("poco", "normal", "mucho")
DEFAULT_PERSONALITY = {"tone": "normal", "talk": "normal"}
DEFAULT_DEVICE_NAME = "Clawdin"
MAX_DEVICE_NAME = 40


class SettingsError(ValueError):
    """Un ajuste inválido (el mensaje es para mostrar en el Studio)."""


# --------------------------------------------------------------------------- lectura (TTS)
def settings_path(environ: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if environ is None else environ
    explicit = (env.get(SETTINGS_FILE_ENV) or "").strip()
    if explicit:
        return Path(explicit)
    data_dir = (env.get(DATA_DIR_ENV) or "").strip()
    if data_dir:
        return Path(data_dir) / SETTINGS_FILE_NAME
    return DEFAULT_DATA_DIR / SETTINGS_FILE_NAME


def read_settings(path: Optional[os.PathLike] = None) -> Dict[str, Any]:
    """El contenido de settings.json, o ``{}`` si no está o no se puede leer.

    Lee el archivo entero cada vez (es chiquito): como el Studio lo reemplaza
    con ``os.replace``, nunca se ve uno a medias.
    """
    target = Path(path) if path is not None else settings_path()
    try:
        with open(target, "rb") as handle:
            raw = handle.read(MAX_SETTINGS_BYTES + 1)
    except OSError:
        return {}
    if len(raw) > MAX_SETTINGS_BYTES:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def read_active_voice_preset(path: Optional[os.PathLike] = None) -> Optional[str]:
    """El preset de voz elegido en el Studio, o None si no eligió ninguno."""
    value = read_settings(path).get("voice_preset")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def clean_personality(value: Any) -> Dict[str, str]:
    """``{"tone", "talk"}`` conocidos; lo que falte o no se entienda, el de siempre."""
    data = value if isinstance(value, Mapping) else {}
    tone, talk = data.get("tone"), data.get("talk")
    return {
        "tone": tone if tone in TONES else DEFAULT_PERSONALITY["tone"],
        "talk": talk if talk in TALK_LEVELS else DEFAULT_PERSONALITY["talk"],
    }


def read_personality(path: Optional[os.PathLike] = None) -> Dict[str, str]:
    """La personalidad elegida en el Studio (``normal``/``normal`` si no eligió nada)."""
    return clean_personality(read_settings(path).get("personality"))


# --------------------------------------------------------------------------- escritura (Studio)
def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _default_canonical_preset(name: str) -> str:
    # Import tardío: robot_voice trae numpy y pedalboard.
    from clawdin.tts.robot_voice import UnknownPresetError, get_preset

    try:
        return get_preset(name).name
    except UnknownPresetError as exc:
        raise SettingsError(str(exc)) from None


class SettingsStore:
    """Lee y escribe settings.json para la API (las escrituras son atómicas)."""

    def __init__(
        self,
        path: os.PathLike,
        *,
        environ: Optional[Mapping[str, str]] = None,
        canonical_preset: Callable[[str], str] = _default_canonical_preset,
    ) -> None:
        self.path = Path(path)
        self._environ = os.environ if environ is None else environ
        self._canonical = canonical_preset
        self._lock = asyncio.Lock()

    def stored(self) -> Dict[str, Any]:
        """Lo guardado, sólo con las claves conocidas y bien formadas."""
        data = read_settings(self.path)
        clean: Dict[str, Any] = {}
        preset = data.get("voice_preset")
        if isinstance(preset, str) and preset.strip():
            clean["voice_preset"] = preset.strip()
        if isinstance(data.get("personality"), Mapping):
            clean["personality"] = clean_personality(data["personality"])
        name = data.get("device_name")
        if isinstance(name, str) and name.strip():
            clean["device_name"] = name.strip()[:MAX_DEVICE_NAME]
        device = data.get("device")
        if isinstance(device, Mapping):
            entries = {key: clean_device_entry(key, entry) for key, entry in device.items()}
            clean["device"] = {key: entry for key, entry in entries.items() if entry is not None}
        ops = data.get("wifi_ops")
        if isinstance(ops, list):
            clean["wifi_ops"] = [op for op in (clean_wifi_op(item) for item in ops) if op is not None]
        updated = data.get("updated_at")
        if isinstance(updated, str):
            clean["updated_at"] = updated
        return clean

    async def mutate(self, change: Callable[[Dict[str, Any]], None]) -> Dict[str, Any]:
        """Lee, cambia con ``change(data)`` y guarda, todo con el candado. Devuelve lo guardado."""
        async with self._lock:
            data = self.stored()
            change(data)
            data["schema"] = SCHEMA_VERSION
            data["updated_at"] = _utc_now()
            await asyncio.to_thread(atomic_write_json, self.path, data)
            return data

    def default_voice_preset(self) -> str:
        """La voz sin Studio: ``CLAWDIN_TTS_PRESET`` o la de fábrica (``timido_tomas``)."""
        raw = (self._environ.get(TTS_PRESET_ENV) or "").strip()
        if raw:
            try:
                return self._canonical(raw)
            except SettingsError:
                pass
        return FALLBACK_VOICE_PRESET

    def effective(self) -> Dict[str, Any]:
        stored = self.stored()
        default = self.default_voice_preset()
        preset, source = default, ("env" if (self._environ.get(TTS_PRESET_ENV) or "").strip() else "default")
        if "voice_preset" in stored:
            try:
                preset, source = self._canonical(stored["voice_preset"]), "studio"
            except SettingsError:
                pass  # un preset que ya no existe: el TTS también vuelve al de la config
        return {
            "voice_preset": preset,
            "voice_preset_source": source,
            "default_voice_preset": default,
            "personality": stored.get("personality") or dict(DEFAULT_PERSONALITY),
            "device_name": stored.get("device_name") or DEFAULT_DEVICE_NAME,
            "updated_at": stored.get("updated_at"),
        }

    async def update(self, changes: Any) -> Dict[str, Any]:
        if not isinstance(changes, Mapping):
            raise SettingsError("Los ajustes tienen que ser un objeto JSON.")
        unknown = sorted(str(key) for key in changes if key not in WRITABLE_KEYS and key not in READ_ONLY_KEYS)
        if unknown:
            raise SettingsError(
                f"No conozco {'el ajuste' if len(unknown) == 1 else 'los ajustes'} {', '.join(unknown)}. "
                f"Por ahora se puede cambiar: {', '.join(WRITABLE_KEYS)}."
            )
        if not any(key in changes for key in WRITABLE_KEYS):
            return self.effective()

        new_preset: Optional[str] = None
        value = changes.get("voice_preset")
        if value is not None and value != "":
            if not isinstance(value, str) or len(value) > 64:
                raise SettingsError("voice_preset tiene que ser el nombre de una voz (texto corto).")
            new_preset = self._canonical(value.strip())
        personality = self._personality(changes["personality"]) if "personality" in changes else None
        name = self._device_name(changes["device_name"]) if "device_name" in changes else None

        def change(data: Dict[str, Any]) -> None:
            if "voice_preset" in changes:
                if new_preset is None:
                    data.pop("voice_preset", None)  # null o "": volver a la voz de la config
                else:
                    data["voice_preset"] = new_preset
            if "personality" in changes:
                data["personality"] = personality
            if "device_name" in changes:
                if name:
                    data["device_name"] = name
                else:
                    data.pop("device_name", None)

        await self.mutate(change)
        return self.effective()

    @staticmethod
    def _personality(value: Any) -> Dict[str, str]:
        if value is None:
            return dict(DEFAULT_PERSONALITY)
        if not isinstance(value, Mapping):
            raise SettingsError('personality tiene que ser un objeto, como {"tone": "tierno", "talk": "poco"}.')
        if value.get("tone", "normal") not in TONES:
            raise SettingsError(f"El tono tiene que ser uno de: {', '.join(TONES)}.")
        if value.get("talk", "normal") not in TALK_LEVELS:
            raise SettingsError(f"Cuánto habla tiene que ser uno de: {', '.join(TALK_LEVELS)}.")
        return clean_personality(value)

    @staticmethod
    def _device_name(value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str) or len(value.strip()) > MAX_DEVICE_NAME or not value.isprintable():
            raise SettingsError(f"El nombre tiene que ser un texto de hasta {MAX_DEVICE_NAME} letras.")
        return value.strip()
