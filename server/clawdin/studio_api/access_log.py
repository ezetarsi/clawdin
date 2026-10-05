"""Log de acceso del Studio sin la query de las URLs.

El de aiohttp escribe la línea del pedido entera (``%r``). En el Studio la única
query con algo delicado es el ticket de ``/api/voice/ws?ticket=...`` (vence en 30
segundos y sirve una vez, pero igual no tiene por qué quedar en un log), así que
no se escribe ninguna: queda ``?…`` en su lugar.
"""

from __future__ import annotations

from aiohttp.abc import AbstractAccessLogger

__all__ = ["StudioAccessLogger", "redact_path"]


def redact_path(path: str, query_string: str) -> str:
    return f"{path}?…" if query_string else path


class StudioAccessLogger(AbstractAccessLogger):
    def log(self, request, response, time: float) -> None:
        self.logger.info(
            '%s "%s %s" %s %s %.3fs',
            request.remote,
            request.method,
            redact_path(request.path, request.query_string),
            response.status,
            response.body_length,
            time,
        )
