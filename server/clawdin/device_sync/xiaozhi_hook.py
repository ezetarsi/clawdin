"""Gancho de xiaozhi-server: cuando Clawdin se conecta, aplicar lo del Studio.

Va en ``core/handle/helloHandle.py::handleHelloMessage`` (ver hello_patch.py),
justo después de que el server le manda el hello y arranca el MCP:

    on_device_hello(conn)    # no espera: deja una tarea en el loop

La tarea anota la hora de conexión en status.json, espera a que el MCP del
aparato esté listo (el server pide la lista de herramientas ~1 s después del
hello), aplica lo pendiente con ``sync.sync_device`` y guarda cómo quedó. Si
había un reinicio pendiente, lo pide al final, después de guardar.

Además suelta el long-poll que la placa pudiera tener abierto (http_sync.py):
mientras habla, la placa no tiene que tener las dos conexiones.

Las herramientas se llaman con un JSON-RPC propio por el websocket, no con
``send_mcp_message`` de upstream: ese escribe el mensaje entero en el log
(nivel debug) y acá puede ir la contraseña de una red WiFi.

Todo lo de xiaozhi se importa tarde: el módulo carga fuera del server (tests).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional

from clawdin.studio_api.settings_store import read_settings, settings_path

from .hub import HUB, status_lock
from .state import read_status, status_path, write_status
from .sync import TOOLS, sync_device, utc_now

TAG = "clawdin.device_sync"
READY_TIMEOUT_S = 20.0
READY_POLL_S = 0.25
TOOL_TIMEOUT_S = 8.0
# El aparato virtual de Hablar (studio_api/config.py): no es Clawdin.
STUDIO_DEVICE_ENV = "STUDIO_VOICE_DEVICE_ID"
STUDIO_DEVICE_DEFAULT = "02:00:00:c1:a7:d1"

_py_logger = logging.getLogger(TAG)
_BACKGROUND: set = set()


def _log(conn: Any, level: str, message: str) -> None:
    try:
        getattr(conn.logger.bind(tag=TAG), level)(message)
    except Exception:
        getattr(_py_logger, level, _py_logger.info)(message)


def device_id_of(conn: Any) -> Optional[str]:
    value = getattr(conn, "device_id", None) or (getattr(conn, "headers", None) or {}).get("device-id")
    return str(value)[:64] if value else None


def is_clawdin(conn: Any) -> bool:
    """Un aparato de verdad con MCP (el navegador de Hablar no manda ``mcp``)."""
    features = getattr(conn, "features", None) or {}
    if not features.get("mcp"):
        return False
    studio_device = os.environ.get(STUDIO_DEVICE_ENV) or STUDIO_DEVICE_DEFAULT
    return device_id_of(conn) not in (None, studio_device)


def timezone_offset_of(conn: Any) -> Optional[float]:
    """La hora del aparato: UTC + ``server.timezone_offset`` (el OTA se la manda al encender)."""
    server = ((getattr(conn, "config", None) or {}).get("server")) or {}
    value = server.get("timezone_offset")
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def unwrap(raw: Any) -> Any:
    """Resultado de tools/call -> texto (las mismas reglas que upstream call_mcp_tool)."""
    if isinstance(raw, dict):
        if raw.get("isError") is True:
            raise RuntimeError(f"la herramienta devolvió error: {raw.get('error') or raw.get('content')}")
        content = raw.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict) and "text" in content[0]:
            return content[0]["text"]
    return raw if isinstance(raw, str) else json.dumps(raw)


async def call_device_tool(conn: Any, name: str, arguments: Dict[str, Any], timeout: float = TOOL_TIMEOUT_S) -> Any:
    """tools/call al aparato por el websocket, sin dejar los argumentos en el log."""
    mcp_client = conn.mcp_client
    call_id = await mcp_client.get_next_id()
    future = asyncio.get_running_loop().create_future()
    await mcp_client.register_call_result_future(call_id, future)
    payload = {
        "jsonrpc": "2.0",
        "id": call_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": dict(arguments)},
    }
    try:
        await conn.websocket.send(json.dumps({"type": "mcp", "payload": payload}, ensure_ascii=False))
        raw = await asyncio.wait_for(future, timeout=timeout)
    except BaseException:
        await mcp_client.cleanup_call_result(call_id)
        raise
    return unwrap(raw)


async def wait_for_mcp(conn: Any, timeout: float = READY_TIMEOUT_S, poll: float = READY_POLL_S) -> bool:
    waited = 0.0
    while waited < timeout:
        stop = getattr(conn, "stop_event", None)
        if stop is not None and stop.is_set():
            return False
        client = getattr(conn, "mcp_client", None)
        if client is not None and await client.is_ready():
            return True
        await asyncio.sleep(poll)
        waited += poll
    return False


async def run_sync(conn: Any, *, ready_timeout: float = READY_TIMEOUT_S, poll: float = READY_POLL_S) -> None:
    target = status_path()
    device_id = device_id_of(conn)
    async with status_lock():
        # Primero la hora de conexión: aunque el MCP no llegue a estar listo, el Studio la ve.
        previous = await asyncio.to_thread(read_status, target)
        seen = {**previous, "last_seen": utc_now(), "device_id": device_id}
        await asyncio.to_thread(write_status, target, seen)

        if not await wait_for_mcp(conn, ready_timeout, poll):
            _log(conn, "info", "device_sync: el MCP del aparato no estuvo listo, queda para la próxima")
            return
        settings = await asyncio.to_thread(read_settings, settings_path())
        result = await sync_device(
            lambda name, args: call_device_tool(conn, name, args),
            settings,
            seen,
            device_id=device_id,
            timezone_offset=timezone_offset_of(conn),
            log=lambda level, message: _log(conn, level, message),
        )
        await asyncio.to_thread(write_status, target, result.status)

    if result.reboot:
        _log(conn, "info", "device_sync: reinicio pedido desde el Studio")
        try:
            await call_device_tool(conn, TOOLS["reboot"], {}, timeout=3.0)
        except Exception:
            pass  # se reinicia y no contesta: es lo esperado


async def _guarded(conn: Any) -> None:
    try:
        await run_sync(conn)
    except Exception as exc:  # nunca romper la conexión por esto
        _log(conn, "error", f"device_sync falló: {type(exc).__name__}: {exc}")


def on_device_hello(conn: Any) -> None:
    """Llamado desde handleHelloMessage. No espera nada y nunca tira."""
    try:
        if not is_clawdin(conn):
            return
        HUB.release(device_id_of(conn))
        task = asyncio.get_running_loop().create_task(_guarded(conn))
        _BACKGROUND.add(task)
        task.add_done_callback(_BACKGROUND.discard)
    except Exception as exc:
        _log(conn, "error", f"device_sync no arrancó: {exc}")
