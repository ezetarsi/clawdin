"""El long-poll de la placa: lo del Studio llega al toque mientras Clawdin está en línea.

Rutas en el servidor HTTP de xiaozhi (puerto 8003, el del OTA; las agrega el
parche de ``core/http_server.py``, ver hello_patch.py). Caddy las pasa por el
mismo filtro de ``Device-Id`` que el resto de ``/xiaozhi/``::

    GET  /xiaozhi/clawdin/sync?rev=<n>&wait=<s>   204 nada pendiente, 200 el plan
    POST /xiaozhi/clawdin/sync                     el informe de la placa

La placa manda los mismos encabezados que en el websocket de voz
(``Authorization: Bearer <token del OTA>``, ``Device-Id``, ``Client-Id``) y se
controlan igual que ahí (``WebSocketServer._handle_auth``: ``server.auth``,
``allowed_devices`` y el token firmado con ``server.auth_key``).

El GET espera hasta ``wait`` segundos (como mucho ``MAX_WAIT_SECONDS``) a que
haya algo pendiente: se despierta cuando el Studio guarda (``hub.HUB`` mira
settings.json) y lo suelta un hello del mismo aparato (abrió el websocket de
voz). El plan (``build_plan``) es lo mismo que aplicaría ``sync.sync_device``
por MCP, en el formato de ``firmware/clawdin/sync/studio_sync_protocol.h``.
Lleva las contraseñas de las redes a agregar: nunca van al log.

Si el Studio eligió para el OTA una versión más nueva que la de la placa
(``offered_firmware``: el archivo de data/bin para su modelo, el mismo que le
daría ``core/api/ota_handler.py``), el plan lleva ``"update": "<versión>"`` y la
placa le pregunta al OTA en ese momento, sin esperar a reiniciarse. Se manda
una vez por versión (``update_tried`` en status.json) y se vuelve a probar a los
``UPDATE_RETRY_SECONDS`` si sigue con la vieja. Sólo a una placa que contó su
modelo (``board``): las anteriores no lo entienden y lo pedirían sin parar.

El POST (``apply_report``) anota en status.json lo que se aplicó (con la
misma regla de revisiones que el gancho del hello) y cómo quedó el aparato. El
Studio, al verlo, borra de settings.json las redes ya aplicadas.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional

from clawdin.studio_api.firmware import UPSTREAM_BIN_RE, VERSION_RE, is_newer_version
from clawdin.studio_api.settings_store import read_settings, settings_path

from .hub import HUB, Hub, ota_bin_dir, settings_signature, status_lock
from .state import (
    SETTING_KEYS,
    WIFI_KEY,
    applied_revs,
    max_rev,
    device_entries,
    pending_device_changes,
    pending_wifi_ops,
    read_status,
    status_path,
    wifi_ops,
    write_status,
)
from .sync import _tool_args, read_clawdin_settings, read_device_status, utc_now

__all__ = ["PATH", "DeviceAuth", "SyncHandlers", "add_sync_routes", "apply_report", "build_plan", "offered_firmware"]

TAG = "clawdin.device_sync"
PATH = "/xiaozhi/clawdin/sync"
DEFAULT_WAIT_SECONDS = 25
MAX_WAIT_SECONDS = 30
MAX_PLAN_WIFI = 10  # el firmware no acepta más por plan (studio_sync_protocol.h)
MAX_REPORT_BYTES = 16 * 1024
# La placa pregunta cada ~25 s: con esto alcanza para saber que está en línea.
POLL_WRITE_EVERY_SECONDS = 10.0
# Si pidió la actualización y sigue con la versión vieja (se cortó la red, el
# OTA no contestó), se le vuelve a ofrecer pasado este tiempo.
UPDATE_RETRY_SECONDS = 30 * 60

_py_logger = logging.getLogger(TAG)


def _log(level: str, message: str) -> None:
    try:  # dentro de xiaozhi: su logger (loguru)
        from config.logger import setup_logging  # type: ignore

        getattr(setup_logging().bind(tag=TAG), level)(message)
    except Exception:
        getattr(_py_logger, level, _py_logger.info)(message)


# --------------------------------------------------------------------------- autenticación
class DeviceAuth:
    """La misma regla que el websocket de xiaozhi (``_handle_auth``)."""

    def __init__(self, config: Mapping[str, Any], manager: Any = None) -> None:
        server = (config or {}).get("server") or {}
        auth = server.get("auth") or {}
        self.enabled = bool(auth.get("enabled", False))
        self.allowed = set(auth.get("allowed_devices") or [])
        if manager is None and self.enabled:
            from core.auth import AuthManager  # type: ignore

            manager = AuthManager(secret_key=server["auth_key"], expire_seconds=auth.get("expire_seconds"))
        self.manager = manager

    def check(self, headers: Mapping[str, str]) -> bool:
        device_id = headers.get("Device-Id") or headers.get("device-id")
        if not device_id:
            return False
        if not self.enabled:
            return True
        if self.allowed and device_id in self.allowed:
            return True
        token = headers.get("Authorization") or headers.get("authorization") or ""
        if not token.startswith("Bearer "):
            return False
        client_id = headers.get("Client-Id") or headers.get("client-id")
        try:
            return bool(self.manager.verify_token(token[7:], client_id=client_id, username=device_id))
        except Exception:
            return False


# --------------------------------------------------------------------------- plan e informe
def offered_firmware(directory: os.PathLike, board: Optional[str]) -> Optional[str]:
    """La versión más alta de data/bin para ese modelo: la que le daría el OTA de xiaozhi."""
    try:
        names = os.listdir(directory)
    except OSError:
        return None
    best: Optional[str] = None
    for name in names:
        match = UPSTREAM_BIN_RE.match(name)
        if not match or match.group(1) != board or not VERSION_RE.match(match.group(2)):
            continue
        if best is None or is_newer_version(best, match.group(2)):
            best = match.group(2)
    return best


def _seconds_since(stamp: Any, now: float) -> Optional[float]:
    if not isinstance(stamp, str):
        return None
    try:
        return now - datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def wanted_update(status: Mapping[str, Any], offered: Optional[str], now: Optional[float] = None) -> Optional[str]:
    """``offered`` si la placa la tiene que ir a buscar ahora, o None."""
    current = status.get("firmware_version")
    if not offered or not isinstance(current, str) or not is_newer_version(current, offered):
        return None
    if status.get("update_tried") == offered:
        since = _seconds_since(status.get("update_tried_at"), time.time() if now is None else now)
        if since is not None and 0 <= since < UPDATE_RETRY_SECONDS:
            return None
    return offered


def build_plan(
    settings: Mapping[str, Any],
    status: Mapping[str, Any],
    offered: Optional[str] = None,
    *,
    now: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Lo pendiente, en el formato del firmware, o None si no hay nada.

    ``offered``: la versión del OTA para el modelo de la placa (``offered_firmware``).
    """
    pending = pending_device_changes(settings, status)
    ops = pending_wifi_ops(settings, status)[:MAX_PLAN_WIFI]
    update = wanted_update(status, offered, now)
    if not pending and not ops and update is None:
        return None
    plan: Dict[str, Any] = {}
    revs: List[int] = []
    for key in SETTING_KEYS:
        entry = pending.get(key)
        if entry is None:
            continue
        revs.append(entry["rev"])
        if key == "night":
            plan["night"] = _tool_args("night", entry["value"])
        else:
            plan[key] = entry["value"]
    if ops:
        plan["wifi"] = []
        for op in ops:
            item = {"id": op["rev"], "op": op["op"], "ssid": op["ssid"]}
            if op["op"] == "add":
                item["password"] = op["password"]
            plan["wifi"].append(item)
            revs.append(op["rev"])
    if "reboot" in pending:
        plan["reboot"] = True
        revs.append(pending["reboot"]["rev"])
    if update is not None:
        plan["update"] = update
    # Sólo la actualización: una revisión que no tapa nada pendiente.
    plan["rev"] = max(revs) if revs else max_rev(settings, status)
    return plan


def describe_plan(plan: Mapping[str, Any]) -> str:
    """Para el log: qué se manda, sin redes ni contraseñas."""
    parts = [key for key in SETTING_KEYS if key in plan]
    if plan.get("wifi"):
        parts.append(f"wifi×{len(plan['wifi'])}")
    if plan.get("reboot"):
        parts.append("reboot")
    if plan.get("update"):
        parts.append(f"update {plan['update']}")
    return ", ".join(parts)


def _device_error(result: str) -> str:
    text = result[len("error:"):].strip() if result.startswith("error:") else result
    return text[:200] or "error"


def apply_report(
    settings: Mapping[str, Any],
    status: Mapping[str, Any],
    report: Mapping[str, Any],
    *,
    now: Optional[str] = None,
) -> Dict[str, Any]:
    """status.json nuevo con lo que la placa dice que aplicó y cómo quedó."""
    rev = report.get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        raise ValueError("rev")
    new: Dict[str, Any] = {k: v for k, v in dict(status).items() if k not in ("applied", "errors")}
    applied = applied_revs(status)
    old_errors = status.get("errors")
    errors = {str(k): str(v) for k, v in old_errors.items()} if isinstance(old_errors, dict) else {}
    entries = device_entries(settings)

    results = report.get("results") if isinstance(report.get("results"), dict) else {}
    confirmed: Dict[str, Any] = {}
    for key in SETTING_KEYS:
        result, entry = results.get(key), entries.get(key)
        if not isinstance(result, str) or entry is None or entry["rev"] > rev:
            continue
        applied[key] = max(applied.get(key, 0), entry["rev"])
        if result == "ok":
            errors.pop(key, None)
            confirmed[key] = entry["value"]
        else:
            errors[key] = f"Clawdin dijo que no: {_device_error(result)}"

    ops = {op["rev"]: op for op in wifi_ops(settings)}
    wifi_results = report.get("wifi") if isinstance(report.get("wifi"), list) else []
    wifi_errors: List[str] = []
    seen_wifi = False
    for item in wifi_results:
        if not isinstance(item, dict):
            continue
        op_id, result = item.get("id"), item.get("result")
        if not isinstance(op_id, int) or isinstance(op_id, bool) or op_id > rev or not isinstance(result, str):
            continue
        seen_wifi = True
        applied[WIFI_KEY] = max(applied.get(WIFI_KEY, 0), op_id)
        if result != "ok":
            op = ops.get(op_id)
            what = (f"agregar la red {op['ssid']}" if op["op"] == "add" else f"borrar la red {op['ssid']}") if op else "cambiar una red"
            wifi_errors.append(f"No pude {what}: {_device_error(result)}")
    if seen_wifi:
        if wifi_errors:
            errors[WIFI_KEY] = " ".join(wifi_errors)[:400]
        else:
            errors.pop(WIFI_KEY, None)

    reboot = entries.get("reboot")
    if report.get("reboot") == "ok" and reboot is not None and reboot["rev"] <= rev:
        applied["reboot"] = max(applied.get("reboot", 0), reboot["rev"])
        errors.pop("reboot", None)

    update = report.get("update")
    if isinstance(update, str) and VERSION_RE.match(update):
        new["update_tried"] = update
        new["update_tried_at"] = now or utc_now()

    read_clawdin_settings(report.get("settings"), new)
    read_device_status(report.get("device"), new)
    # Lo que aplicó recién vale lo pedido: el brillo baja o sube de a poco
    # (~0,5 s) y el informe sale antes, con el valor de la mitad del camino.
    new.update(confirmed)
    stamp = now or utc_now()
    new["last_seen"] = stamp
    new["last_poll"] = stamp
    new["applied"] = applied
    new["errors"] = errors
    new["missing_tools"] = []  # contestó el firmware nuevo: tiene todas las herramientas
    return new


# --------------------------------------------------------------------------- rutas
def _json(status: int, body: Any = None):
    from aiohttp import web

    if body is None:
        return web.Response(status=status, headers={"Cache-Control": "no-store"})
    return web.json_response(body, status=status, headers={"Cache-Control": "no-store"},
                             dumps=lambda value: json.dumps(value, ensure_ascii=False))


class SyncHandlers:
    def __init__(
        self,
        auth: DeviceAuth,
        *,
        hub: Hub = HUB,
        timezone_offset: Optional[float] = None,
        clock=time.monotonic,
    ) -> None:
        self.auth = auth
        self.hub = hub
        self.timezone_offset = timezone_offset
        self._clock = clock
        self._last_poll_write: Dict[str, float] = {}

    async def _note_poll(self, device_id: str) -> None:
        """last_poll en status.json (para que el Studio sepa que está en línea), cada tanto."""
        now = self._clock()
        if now - self._last_poll_write.get(device_id, -1e9) < POLL_WRITE_EVERY_SECONDS:
            return
        self._last_poll_write[device_id] = now
        target = status_path()
        async with status_lock():
            status = await asyncio.to_thread(read_status, target)
            stamp = utc_now()
            status.update({"last_poll": stamp, "last_seen": stamp, "device_id": device_id})
            if self.timezone_offset is not None:
                status["timezone_offset"] = self.timezone_offset
            await asyncio.to_thread(write_status, target, status)

    async def get(self, request):
        if not self.auth.check(request.headers):
            _log("warning", f"device_sync: long-poll sin autorización de {request.headers.get('Device-Id') or '?'}")
            return _json(401, {"error": "unauthorized"})
        device_id = request.headers.get("Device-Id")
        try:
            wait = int(request.query.get("wait", DEFAULT_WAIT_SECONDS))
        except ValueError:
            wait = DEFAULT_WAIT_SECONDS
        wait = max(0, min(MAX_WAIT_SECONDS, wait))
        # Un pedido nuevo del mismo aparato reemplaza al anterior (se cortó y volvió).
        self.hub.release(device_id)
        await self._note_poll(device_id)
        deadline = self._clock() + wait
        path = settings_path()
        while True:
            signature = settings_signature(path)
            settings = await asyncio.to_thread(read_settings, path)
            status = await asyncio.to_thread(read_status, status_path())
            offered = offered_firmware(ota_bin_dir(), status.get("board")) if status.get("board") else None
            plan = build_plan(settings, status, offered)
            if plan is not None:
                _log("info", f"device_sync: plan {plan['rev']} para {device_id} ({describe_plan(plan)})")
                return _json(200, plan)
            remaining = deadline - self._clock()
            if remaining <= 0:
                return _json(204)
            if settings_signature(path) != signature:
                continue  # cambió mientras lo leíamos
            reason = await self.hub.wait(device_id, remaining)
            if reason == "released":
                return _json(204)

    async def post(self, request):
        if not self.auth.check(request.headers):
            _log("warning", f"device_sync: informe sin autorización de {request.headers.get('Device-Id') or '?'}")
            return _json(401, {"error": "unauthorized"})
        if request.content_length is not None and request.content_length > MAX_REPORT_BYTES:
            return _json(413, {"error": "too large"})
        raw = await request.content.read(MAX_REPORT_BYTES + 1)
        if len(raw) > MAX_REPORT_BYTES:
            return _json(413, {"error": "too large"})
        try:
            report = json.loads(raw.decode("utf-8"))
        except ValueError:
            return _json(400, {"error": "bad json"})
        if not isinstance(report, dict):
            return _json(400, {"error": "bad report"})
        device_id = request.headers.get("Device-Id")
        target = status_path()
        try:
            async with status_lock():
                settings = await asyncio.to_thread(read_settings, settings_path())
                status = await asyncio.to_thread(read_status, target)
                new = apply_report(settings, status, report)
                new["device_id"] = device_id
                if self.timezone_offset is not None:
                    new["timezone_offset"] = self.timezone_offset
                await asyncio.to_thread(write_status, target, new)
        except ValueError:
            return _json(400, {"error": "bad report"})
        self._last_poll_write[device_id] = self._clock()
        _log("info", f"device_sync: {device_id} aplicó el plan {report.get('rev')}")
        return _json(200, {"ok": True})


def add_sync_routes(app, config: Mapping[str, Any]) -> SyncHandlers:
    """Llamado desde ``SimpleHttpServer.start`` (parche de core/http_server.py)."""
    from aiohttp import web

    server = (config or {}).get("server") or {}
    offset = server.get("timezone_offset")
    try:
        offset = None if isinstance(offset, bool) else float(offset)
    except (TypeError, ValueError):
        offset = None
    handlers = SyncHandlers(DeviceAuth(config), timezone_offset=offset)
    app.add_routes([web.get(PATH, handlers.get), web.post(PATH, handlers.post)])
    return handlers
