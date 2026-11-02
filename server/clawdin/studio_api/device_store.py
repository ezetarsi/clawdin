"""Los ajustes del aparato desde el Studio: lo que se pide y lo que el aparato contó.

El Studio no le habla al aparato directamente. Guarda lo pedido en
``settings.json`` y xiaozhi-server se lo pasa (ver ``clawdin/device_sync``):
al toque si la placa está en línea y libre (su long-poll lo ve en menos de un
segundo), o la próxima vez que Clawdin se conecta. Este módulo:

* ``view()``: el estado para la página, armado con ``status.json`` (lo que contó
  el aparato, si está en línea) y lo pendiente. Nunca incluye contraseñas.
* ``update()``, ``reboot()``, ``wifi()``: guardan lo pedido, con una revisión nueva.
* ``reconcile()``: borra de ``settings.json`` las redes que el aparato ya tomó
  (con su contraseña). Lo llama cada pedido de /api/device y un ciclo cada
  ``RECONCILE_SECONDS`` (``app.py``): así la contraseña no queda guardada más
  de lo necesario aunque nadie abra el Studio.
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from clawdin.device_sync.state import (
    DEVICE_KEYS,
    MAX_PASSWORD,
    MAX_SSID_BYTES,
    MIN_PASSWORD,
    SETTING_KEYS,
    WIFI_KEY,
    applied_revs,
    clean_value,
    max_rev,
    pending_device_changes,
    pending_wifi_ops,
    read_status,
    valid_password,
    valid_ssid,
    wifi_ops,
)

from .settings_store import SettingsError, SettingsStore

__all__ = ["DeviceStore", "MAX_PENDING_WIFI", "ONLINE_SECONDS", "RECONCILE_SECONDS"]

RECONCILE_SECONDS = 15.0
# La placa pregunta cada ~25 s mientras está libre (el long-poll de device_sync/http_sync.py):
# si preguntó hace menos que esto, está en línea y lo pedido llega al toque.
ONLINE_SECONDS = 40.0
MAX_PENDING_WIFI = 10  # el aparato guarda hasta 10 redes (SsidManager de esp-wifi-connect)

LABELS = {
    "volume": "el volumen",
    "brightness": "el brillo",
    "drama_mode": "el modo",
    "night": "el horario de noche",
}


class DeviceStore:
    def __init__(self, settings: SettingsStore, status_file: os.PathLike, *, clock: Callable[[], float] = time.time) -> None:
        self.settings = settings
        self.status_file = Path(status_file)
        self._clock = clock

    def status(self) -> Dict[str, Any]:
        return read_status(self.status_file)

    # ------------------------------------------------------------------ lectura
    def view(self) -> Dict[str, Any]:
        settings = self.settings.stored()
        status = self.status()
        pending = pending_device_changes(settings, status)
        pending_ops = pending_wifi_ops(settings, status)
        requested = {key: entry["value"] for key, entry in (settings.get("device") or {}).items() if "value" in entry}

        def current(key: str) -> Any:
            # Lo pendiente manda (es lo que va a tener); si no, lo que contó el aparato.
            if key in pending:
                return pending[key]["value"]
            if key in status:
                return clean_value(key, status[key])
            return requested.get(key)

        wifi = status.get("wifi") if isinstance(status.get("wifi"), Mapping) else {}
        saved = wifi.get("saved") if isinstance(wifi.get("saved"), list) else None
        battery = status.get("battery") if isinstance(status.get("battery"), Mapping) else None
        errors = status.get("errors") if isinstance(status.get("errors"), Mapping) else {}
        offset = status.get("timezone_offset")
        last_poll = status.get("last_poll") if isinstance(status.get("last_poll"), str) else None
        return {
            "online": self._recent(last_poll),
            "last_poll": last_poll,
            "last_seen": status.get("last_seen") if isinstance(status.get("last_seen"), str) else None,
            "device_id": status.get("device_id") if isinstance(status.get("device_id"), str) else None,
            "firmware_version": status.get("firmware_version") if isinstance(status.get("firmware_version"), str) else None,
            "battery": {"level": battery.get("level"), "charging": battery.get("charging") is True} if battery else None,
            "timezone_offset": offset if isinstance(offset, (int, float)) and not isinstance(offset, bool) else None,
            "settings": {key: current(key) for key in SETTING_KEYS},
            "reported": {key: clean_value(key, status.get(key)) for key in SETTING_KEYS},
            "pending": [key for key in DEVICE_KEYS if key in pending],
            "errors": {str(k): str(v) for k, v in errors.items() if str(k) in DEVICE_KEYS + (WIFI_KEY,)},
            "missing_tools": [t for t in status.get("missing_tools") or [] if isinstance(t, str)],
            "wifi": {
                "current": wifi.get("current") if isinstance(wifi.get("current"), str) else None,
                "signal": wifi.get("signal") if isinstance(wifi.get("signal"), str) else None,
                "saved": [s for s in saved if isinstance(s, str)] if saved is not None else None,
                # Sin contraseñas: sólo qué se va a hacer con qué red.
                "pending": [{"id": op["rev"], "op": op["op"], "ssid": op["ssid"]} for op in pending_ops],
            },
            "limits": {"ssid_bytes": MAX_SSID_BYTES, "password_min": MIN_PASSWORD, "password_max": MAX_PASSWORD},
        }

    def _recent(self, stamp: Optional[str]) -> bool:
        if not stamp:
            return False
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return False
        return -5.0 <= self._clock() - when <= ONLINE_SECONDS

    # ------------------------------------------------------------------ escritura
    def _next_rev(self, data: Mapping[str, Any]) -> int:
        """Milisegundos del reloj, pero siempre más que cualquier revisión conocida."""
        return max(max_rev(data, self.status()) + 1, int(self._clock() * 1000))

    async def update(self, changes: Any) -> Dict[str, Any]:
        if not isinstance(changes, Mapping):
            raise SettingsError("Los ajustes tienen que ser un objeto JSON.")
        unknown = sorted(str(key) for key in changes if key not in SETTING_KEYS)
        if unknown:
            raise SettingsError(f"No conozco {', '.join(unknown)}. Se puede cambiar: {', '.join(SETTING_KEYS)}.")
        values = {}
        for key, raw in changes.items():
            value = clean_value(key, raw)
            if value is None:
                raise SettingsError(self._invalid(key))
            values[key] = value
        if not values:
            return self.view()

        def change(data: Dict[str, Any]) -> None:
            device = dict(data.get("device") or {})
            rev = self._next_rev(data)
            for key, value in values.items():
                device[key] = {"value": value, "rev": rev}
            data["device"] = device

        await self.settings.mutate(change)
        return self.view()

    @staticmethod
    def _invalid(key: str) -> str:
        if key in ("volume", "brightness"):
            return f"{LABELS[key].capitalize()} va de 0 a 100."
        if key == "drama_mode":
            return "drama_mode es true (modo drama) o false (modo oficina)."
        return 'El horario de noche es {"enabled": true, "start": 23, "end": 8}, con horas de 0 a 23.'

    async def reboot(self, cancel: bool = False) -> Dict[str, Any]:
        def change(data: Dict[str, Any]) -> None:
            device = dict(data.get("device") or {})
            if cancel:
                device.pop("reboot", None)
            else:
                device["reboot"] = {"rev": self._next_rev(data)}
            data["device"] = device

        await self.settings.mutate(change)
        return self.view()

    async def wifi(self, request: Any) -> Dict[str, Any]:
        """``{"op": "add", "ssid", "password"}``, ``{"op": "remove", "ssid"}`` o ``{"op": "cancel", "id"}``."""
        if not isinstance(request, Mapping):
            raise SettingsError("Mandá un objeto JSON.")
        op = request.get("op")
        if op == "cancel":
            target = request.get("id")
            if not isinstance(target, int) or isinstance(target, bool):
                raise SettingsError("Para cancelar mandá el id del cambio pendiente.")

            def cancel(data: Dict[str, Any]) -> None:
                data["wifi_ops"] = [item for item in data.get("wifi_ops") or [] if item.get("rev") != target]

            await self.settings.mutate(cancel)
            return self.view()
        if op not in ("add", "remove"):
            raise SettingsError('op tiene que ser "add", "remove" o "cancel".')
        ssid = request.get("ssid")
        if not valid_ssid(ssid):
            raise SettingsError(f"El nombre de la red tiene que tener entre 1 y {MAX_SSID_BYTES} letras.")
        password = request.get("password", "") if op == "add" else None
        if op == "add":
            if password is None:
                password = ""
            if not valid_password(password):
                raise SettingsError(
                    f"La contraseña tiene que tener entre {MIN_PASSWORD} y {MAX_PASSWORD} caracteres "
                    "(sin acentos ni eñes), o quedar vacía si la red es abierta."
                )
        elif "password" in request:
            raise SettingsError("Para borrar una red no hace falta la contraseña.")

        def change(data: Dict[str, Any]) -> None:
            status = self.status()
            done = applied_revs(status).get(WIFI_KEY, 0)
            # Un cambio nuevo para la misma red reemplaza al que estaba esperando.
            ops: List[Dict[str, Any]] = [
                item for item in wifi_ops(data) if item["rev"] > done and item["ssid"] != ssid
            ]
            if len(ops) >= MAX_PENDING_WIFI:
                raise SettingsError("Ya hay muchos cambios de WiFi esperando. Conectá a Clawdin y probá de nuevo.")
            item: Dict[str, Any] = {"rev": self._next_rev(data), "op": op, "ssid": ssid}
            if op == "add":
                item["password"] = password
            data["wifi_ops"] = ops + [item]

        await self.settings.mutate(change)
        return self.view()

    # ------------------------------------------------------------------ limpieza
    def _needs_reconcile(self, data: Mapping[str, Any], status: Mapping[str, Any]) -> bool:
        done = applied_revs(status).get(WIFI_KEY, 0)
        return any(item["rev"] <= done for item in wifi_ops(data))

    async def reconcile(self) -> bool:
        """Saca de settings.json las redes ya aplicadas. True si cambió algo."""
        data, status = self.settings.stored(), self.status()
        if not self._needs_reconcile(data, status):
            return False

        def change(current: Dict[str, Any]) -> None:
            done = applied_revs(self.status()).get(WIFI_KEY, 0)
            current["wifi_ops"] = [item for item in wifi_ops(current) if item["rev"] > done]

        await self.settings.mutate(change)
        return True

    async def reconcile_forever(self, every: float = RECONCILE_SECONDS) -> None:
        while True:
            try:
                await self.reconcile()
            except Exception:  # un archivo a medias o un disco lleno: se prueba en la próxima vuelta
                pass
            await asyncio.sleep(every)
