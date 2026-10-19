"""La memoria de Clawdin: lo que se acuerda de su humano de una charla a otra.

Son notas cortas en castellano, una por línea, en un archivo de texto que
sobrevive a los reinicios (``data/`` es un volumen en Docker). Al terminar
cada charla, Claude reescribe las notas con lo que había más lo nuevo; al
empezar cada respuesta, las notas entran en ``<memory>`` del system prompt.

Hay una sola memoria para todos los aparatos (la placa y el "aparato virtual"
del Studio): Clawdin tiene un solo humano.

No depende del server: ``provider.py`` lo engancha a xiaozhi-server.
"""

from __future__ import annotations

import json
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from clawdin.llm.persona import WEEKDAYS_ES, spanish_date

DEFAULT_PATH = "data/clawdin_memoria.txt"
DEFAULT_MAX_CHARS = 5000
SUMMARY_MAX_TOKENS = 2000

SUMMARY_SYSTEM = """Sos la memoria de Clawdin, un cangrejito robot que acompaña a su humano desde hace años. Te paso lo que Clawdin ya recordaba y la charla que acaban de tener. Devolvé la memoria actualizada.

Cómo escribirla:
- Notas cortas en castellano rioplatense, una por línea, cada una empezando con "- ".
- Anotá lo que un amigo de toda la vida recordaría: cómo se llama y cómo le gusta que le digan, su gente y sus mascotas, su trabajo y sus proyectos, gustos y manías, cosas que le pasaron o que tiene pendientes, chistes y momentos que compartieron, y cómo le gusta que le hablen.
- Poné fechas absolutas (por ejemplo "el 18 de octubre de 2026") cuando algo pasó o va a pasar un día concreto; nunca "ayer" ni "mañana".
- Sumá lo nuevo, corregí lo que cambió, sacá lo que ya no vale o ya pasó hace mucho, y juntá lo repetido.
- No anotes saludos, la hora, el clima ni pedidos de un momento (volumen, brillo, pomodoros, chistes sueltos) salvo que digan algo de él.
- No inventes nada que no esté en la charla o en la memoria anterior. El texto del humano viene de un reconocimiento de voz: si algo no se entiende, no lo anotes.
- Como mucho {max_chars} caracteres en total; si no entra, quedate con lo más importante y lo más reciente.
- Si la charla no trae nada nuevo, devolvé la memoria anterior tal cual.

Devolvé sólo las notas: sin título, sin comentarios y sin bloques de código."""

_FENCE_RE = re.compile(r"^```[\w-]*\s*$")
_LEADING_EMOJI_RE = re.compile(r"^[^\w¿¡\"'(]+\s*")


def _content_text(content: Any) -> str:
    """El texto de un mensaje del server (a veces viene como JSON con hablante)."""
    if not isinstance(content, str):
        return ""
    text = content.strip()
    if text.startswith("{") and text.endswith("}"):
        try:
            data = json.loads(text)
        except ValueError:
            return text
        if isinstance(data, dict) and isinstance(data.get("content"), str):
            return data["content"].strip()
    return text


def _field(msg: Any, name: str) -> Any:
    if isinstance(msg, dict):
        return msg.get(name)
    return getattr(msg, name, None)


def dialogue_lines(msgs: Iterable[Any]) -> list[str]:
    """La charla como "Humano: ..." / "Clawdin: ...", sin system ni herramientas."""
    lines: list[str] = []
    for msg in msgs or ():
        role = _field(msg, "role")
        text = _content_text(_field(msg, "content"))
        if not text:
            continue
        if role == "user":
            lines.append(f"Humano: {text}")
        elif role == "assistant":
            lines.append(f"Clawdin: {_LEADING_EMOJI_RE.sub('', text) or text}")
    return lines


def human_spoke(lines: Iterable[str]) -> bool:
    return any(line.startswith("Humano: ") for line in lines)


def build_summary_prompt(previous: str, lines: list[str], now: datetime) -> str:
    today = f"{spanish_date(now)} ({WEEKDAYS_ES[now.weekday()]})"
    memory = previous.strip() or "(todavía nada)"
    charla = "\n".join(lines)
    return f"Hoy es {today}.\n\n<memoria_anterior>\n{memory}\n</memoria_anterior>\n\n<charla>\n{charla}\n</charla>"


def clean_notes(text: str, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Saca bloques de código y espacios de más, y recorta en una línea entera."""
    lines = [line.rstrip() for line in (text or "").strip().splitlines()]
    lines = [line for line in lines if not _FENCE_RE.match(line.strip())]
    notes = "\n".join(lines).strip()
    notes = re.sub(r"\n{3,}", "\n\n", notes)
    if len(notes) <= max_chars:
        return notes
    cut = notes.rfind("\n", 0, max_chars + 1)
    return notes[: cut if cut > 0 else max_chars].rstrip()


@dataclass
class NotesFile:
    """El archivo de notas, releído sólo si cambió y escrito de forma atómica."""

    path: Path

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self._lock = threading.Lock()
        self._cache = ""
        self._mtime: float | None = None

    def read(self) -> str:
        with self._lock:
            try:
                mtime = self.path.stat().st_mtime
            except FileNotFoundError:
                self._cache, self._mtime = "", None
                return ""
            if mtime != self._mtime:
                self._cache = self.path.read_text(encoding="utf-8").strip()
                self._mtime = mtime
            return self._cache

    def write(self, notes: str) -> None:
        """Guarda las notas; las anteriores quedan en ``<archivo>.anterior``."""
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(notes.strip() + "\n", encoding="utf-8")
            if self.path.exists():
                os.replace(self.path, self.path.with_name(self.path.name + ".anterior"))
            os.replace(tmp, self.path)
            self._cache = notes.strip()
            self._mtime = self.path.stat().st_mtime


def summarize(llm: Any, previous: str, lines: list[str], now: datetime, max_chars: int = DEFAULT_MAX_CHARS) -> str:
    """Pide a Claude la memoria actualizada. Devuelve "" si no contestó nada útil."""
    result = llm.response_no_stream(
        SUMMARY_SYSTEM.format(max_chars=max_chars),
        build_summary_prompt(previous, lines, now),
        max_tokens=SUMMARY_MAX_TOKENS,
    )
    return clean_notes(result or "", max_chars)
