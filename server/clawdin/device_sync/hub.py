"""Lo que comparten, dentro de xiaozhi-server, el gancho del hello y el long-poll.

* ``status_lock()``: un solo candado para leer y escribir status.json (el
  gancho y los pedidos del long-poll corren en el mismo loop de asyncio).
* ``HUB``: despierta a los long-polls que esperan. Un cambio en settings.json
  (lo guardó el Studio) despierta a todos; un hello del aparato (abrió el
  websocket de voz) suelta el suyo, para que la placa no tenga las dos
  conexiones abiertas a la vez.

xiaozhi monta data/studio de sólo lectura y el Studio corre en otro
contenedor: el cambio se ve mirando la fecha y el tamaño de settings.json cada
``WATCH_SECONDS``, sólo mientras hay alguien esperando.
"""

from __future__ import annotations

import asyncio
import os
from typing import Callable, Dict, Optional, Set, Tuple

from clawdin.studio_api.settings_store import settings_path

__all__ = ["HUB", "Hub", "settings_signature", "status_lock"]

WATCH_SECONDS = 0.5

_LOCK: Optional[Tuple[asyncio.AbstractEventLoop, asyncio.Lock]] = None


def status_lock() -> asyncio.Lock:
    """El candado de status.json (uno por loop: en el server hay uno solo; los tests crean varios)."""
    global _LOCK
    loop = asyncio.get_running_loop()
    if _LOCK is None or _LOCK[0] is not loop:
        _LOCK = (loop, asyncio.Lock())
    return _LOCK[1]


def settings_signature(path: os.PathLike) -> Optional[Tuple[int, int]]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


class Hub:
    def __init__(
        self,
        *,
        path: Callable[[], os.PathLike] = settings_path,
        watch_seconds: float = WATCH_SECONDS,
    ) -> None:
        self._path = path
        self._watch_seconds = watch_seconds
        self._waiters: Dict[str, Set[asyncio.Future]] = {}
        self._watcher: Optional[asyncio.Task] = None

    def waiting(self, device_id: Optional[str] = None) -> int:
        if device_id is not None:
            return len(self._waiters.get(device_id, ()))
        return sum(len(group) for group in self._waiters.values())

    async def wait(self, device_id: str, timeout: float) -> str:
        """``changed`` (settings.json cambió), ``released`` (hello u otro pedido) o ``timeout``."""
        future = asyncio.get_running_loop().create_future()
        self._waiters.setdefault(device_id, set()).add(future)
        self._ensure_watcher()
        try:
            return await asyncio.wait_for(asyncio.shield(future), timeout=max(0.0, timeout))
        except asyncio.TimeoutError:
            return "timeout"
        finally:
            group = self._waiters.get(device_id)
            if group is not None:
                group.discard(future)
                if not group:
                    self._waiters.pop(device_id, None)

    def _resolve(self, futures, reason: str) -> int:
        count = 0
        for future in list(futures):
            if not future.done():
                future.set_result(reason)
                count += 1
        return count

    def notify_all(self, reason: str = "changed") -> int:
        return sum(self._resolve(group, reason) for group in list(self._waiters.values()))

    def release(self, device_id: Optional[str]) -> int:
        """Suelta los long-polls de ese aparato (abrió el websocket de voz, o pidió otro)."""
        if not device_id:
            return 0
        return self._resolve(self._waiters.get(device_id, ()), "released")

    def _ensure_watcher(self) -> None:
        loop = asyncio.get_running_loop()
        if self._watcher is None or self._watcher.done() or self._watcher.get_loop() is not loop:
            self._watcher = loop.create_task(self._watch())

    async def _watch(self) -> None:
        last = settings_signature(self._path())  # un stat: microsegundos, no hace falta un hilo
        while self.waiting():
            await asyncio.sleep(self._watch_seconds)
            current = settings_signature(self._path())
            if current != last:
                last = current
                self.notify_all("changed")


HUB = Hub()
