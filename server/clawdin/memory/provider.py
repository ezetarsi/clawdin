"""Proveedor de memoria de xiaozhi-esp32-server para Clawdin.

El server lo carga con ``Memory: {ClawdinMemoria: {type: clawdin_memory}}``
desde ``core/providers/memory/clawdin_memory/clawdin_memory.py``, que es el
puente de ``server_plugin/clawdin_memory.py``. Ver notes.py.

* ``query_memory``: antes de cada respuesta; lo que devuelve va en ``<memory>``.
* ``save_memory``: al cortarse la conexión, en un hilo aparte (el server no
  espera). Usa el LLM de la charla (``init_memory`` lo deja en ``self.llm``).
"""

from __future__ import annotations

from datetime import datetime

from config.logger import setup_logging
from core.providers.memory.base import MemoryProviderBase

from clawdin.llm.persona import resolve_timezone
from clawdin.memory.notes import (
    DEFAULT_MAX_CHARS,
    DEFAULT_PATH,
    NotesFile,
    dialogue_lines,
    human_spoke,
    summarize,
)

TAG = __name__
logger = setup_logging()

PROVIDER_TYPE = "clawdin_memory"


class ClawdinMemoryProvider(MemoryProviderBase):
    def __init__(self, config: dict, summary_memory=None):
        super().__init__(config)
        cfg = config or {}
        self.llm = None
        self.notes = NotesFile(cfg.get("path") or DEFAULT_PATH)
        try:
            self.max_chars = int(cfg.get("max_chars") or DEFAULT_MAX_CHARS)
        except (TypeError, ValueError):
            self.max_chars = DEFAULT_MAX_CHARS
        self.tz = resolve_timezone(cfg.get("timezone"))
        logger.bind(tag=TAG).info(
            f"Memoria de Clawdin: {self.notes.path} ({len(self.notes.read())} caracteres guardados)"
        )

    def init_memory(self, role_id, llm, **kwargs):
        # Una sola memoria para todos los aparatos: role_id (el Device-Id) no se usa.
        super().init_memory(role_id, llm)

    async def query_memory(self, query: str) -> str:
        return self.notes.read()

    async def save_memory(self, msgs, session_id=None):
        lines = dialogue_lines(msgs)
        if not human_spoke(lines):
            return None
        if self.llm is None:
            logger.bind(tag=TAG).error("Memoria de Clawdin: no hay LLM para resumir la charla")
            return None
        previous = self.notes.read()
        try:
            notes = summarize(self.llm, previous, lines, datetime.now(self.tz), self.max_chars)
        except Exception as exc:  # la memoria nunca tiene que voltear al server
            logger.bind(tag=TAG).error(f"Memoria de Clawdin: no pude resumir la charla: {exc!r}")
            return None
        if not notes:
            logger.bind(tag=TAG).warning("Memoria de Clawdin: el resumen vino vacío; queda la anterior")
            return previous
        if notes != previous:
            self.notes.write(notes)
        logger.bind(tag=TAG).info(f"Memoria de Clawdin guardada ({len(notes)} caracteres)")
        return notes


MemoryProvider = ClawdinMemoryProvider
