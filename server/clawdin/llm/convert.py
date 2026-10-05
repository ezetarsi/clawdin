"""Traducción entre el diálogo de xiaozhi-server (formato OpenAI) y la Messages API de Anthropic.

xiaozhi-server arma el historial como una lista de dicts estilo OpenAI:

* ``{"role": "system", "content": str}``
* ``{"role": "user" | "assistant", "content": str}``
* ``{"role": "assistant", "tool_calls": [{"id", "type": "function", "function": {"name", "arguments": str}}]}``
* ``{"role": "tool", "tool_call_id": str, "content": str}``

y las herramientas como ``[{"type": "function", "function": {"name", "description", "parameters"}}]``.

Anthropic pide otra forma: el system va aparte, las llamadas son bloques ``tool_use``
dentro del mensaje del asistente y cada una necesita su ``tool_result`` en el mensaje
de usuario que sigue inmediatamente. Este módulo hace esa traducción y repara los
casos raros que genera el server (resultados fuera de lugar, llamadas sin resultado,
ejemplos few-shot en chino, la herramienta virtual ``direct_answer``).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

DIRECT_ANSWER_TOOL_NAME = "direct_answer"
FEWSHOT_ID_PREFIX = "fewshot_"
PLACEHOLDER_USER_TEXT = "…"
EMPTY_TOOL_RESULT = "(sin resultado)"
INTERRUPTED_TOOL_RESULT = '{"status": "interrupted", "message": "la acción se canceló o se interrumpió"}'

_TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_INVALID_ID_CHARS_RE = re.compile(r"[^a-zA-Z0-9_-]")
_DATA_URL_RE = re.compile(r"^data:(?P<media>[\w.+-]+/[\w.+-]+);base64,(?P<data>.+)$", re.DOTALL)


# ---------------------------------------------------------------------------
# Herramientas
# ---------------------------------------------------------------------------


def anthropic_tool_name(name: str) -> str:
    """Nombre válido para Anthropic (``^[a-zA-Z0-9_-]{1,64}$``), determinístico y sin colisiones.

    xiaozhi permite caracteres chinos en los nombres de herramientas MCP; esos se
    reemplazan y se agrega un hash corto para poder volver al nombre original.
    """
    name = str(name)
    if _TOOL_NAME_RE.match(name):
        return name
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    base = _INVALID_ID_CHARS_RE.sub("_", name)[:55].strip("_") or "tool"
    return f"{base}_{digest}"


def _normalize_schema(schema: Any) -> dict:
    if not isinstance(schema, dict) or schema.get("type") not in (None, "object"):
        return {"type": "object", "properties": {}}
    schema = copy.deepcopy(schema)  # nunca tocar la lista cacheada del server
    schema["type"] = "object"
    schema.setdefault("properties", {})
    return schema


@dataclass
class ToolSpec:
    """Herramientas ya traducidas y el mapa para volver a los nombres del server."""

    tools: list[dict] = field(default_factory=list)
    name_map: dict[str, str] = field(default_factory=dict)  # nombre Anthropic -> nombre del server

    def original_name(self, api_name: str) -> str:
        return self.name_map.get(api_name, api_name)


def convert_tools(functions: Iterable[Any] | None, *, strip_direct_answer: bool = True) -> ToolSpec:
    """Convierte la lista de funciones del server (formato OpenAI) a herramientas de Anthropic.

    Se ordenan por nombre para que el prefijo cacheable sea estable. Con
    ``strip_direct_answer`` se saca la herramienta virtual ``direct_answer``: Claude
    contesta mejor en texto plano, que además es lo que usa el server para la emoción.
    """
    spec = ToolSpec()
    for item in functions or []:
        if not isinstance(item, dict):
            continue
        fn = item.get("function") if isinstance(item.get("function"), dict) else item
        name = fn.get("name")
        if not name:
            continue
        if strip_direct_answer and name == DIRECT_ANSWER_TOOL_NAME:
            continue
        api_name = anthropic_tool_name(name)
        if api_name in spec.name_map:
            continue
        tool = {"name": api_name, "input_schema": _normalize_schema(fn.get("parameters"))}
        description = fn.get("description")
        if description:
            tool["description"] = str(description)
        spec.tools.append(tool)
        spec.name_map[api_name] = str(name)
    spec.tools.sort(key=lambda tool: tool["name"])
    return spec


def stub_tools(names: Iterable[str]) -> list[dict]:
    """Definiciones mínimas para herramientas que sólo aparecen en el historial."""
    return [
        {
            "name": name,
            "description": "Herramienta usada antes en esta charla; ahora no está disponible.",
            "input_schema": {"type": "object", "properties": {}},
        }
        for name in sorted(set(names))
    ]


# ---------------------------------------------------------------------------
# Diálogo
# ---------------------------------------------------------------------------


@dataclass
class ConvertedDialogue:
    system: str
    messages: list[dict]
    history_tool_names: list[str]  # nombres (Anthropic) usados en bloques tool_use del historial


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _text_block(text: Any) -> dict | None:
    if text is None:
        return None
    text = text if isinstance(text, str) else str(text)
    if not text.strip():
        return None
    return {"type": "text", "text": text}


def _image_block(part: dict) -> dict | None:
    image = part.get("image_url")
    url = image.get("url") if isinstance(image, dict) else image
    if not isinstance(url, str) or not url:
        return None
    match = _DATA_URL_RE.match(url)
    if match:
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": match.group("media"), "data": match.group("data")},
        }
    if url.startswith(("http://", "https://")):
        return {"type": "image", "source": {"type": "url", "url": url}}
    return None


def _content_blocks(content: Any, *, allow_images: bool) -> list[dict]:
    if content is None:
        return []
    if isinstance(content, str):
        block = _text_block(content)
        return [block] if block else []
    if isinstance(content, list):
        blocks: list[dict] = []
        for part in content:
            if isinstance(part, str):
                block = _text_block(part)
            elif isinstance(part, dict):
                kind = part.get("type")
                if kind == "text":
                    block = _text_block(part.get("text"))
                elif kind == "image_url" and allow_images:
                    block = _image_block(part)
                elif kind == "image" and allow_images and isinstance(part.get("source"), dict):
                    block = copy.deepcopy(part)
                else:
                    block = None
            else:
                block = None
            if block:
                blocks.append(block)
        return blocks
    block = _text_block(content)
    return [block] if block else []


def _parse_arguments(arguments: Any) -> dict:
    if isinstance(arguments, dict):
        return copy.deepcopy(arguments)
    if arguments in (None, ""):
        return {}
    try:
        parsed = json.loads(arguments)
    except (TypeError, ValueError):
        return {"raw_arguments": str(arguments)}
    return parsed if isinstance(parsed, dict) else {"value": parsed}


def _tool_result_text(content: Any) -> str:
    if content is None:
        return EMPTY_TOOL_RESULT
    if not isinstance(content, str):
        try:
            content = json.dumps(content, ensure_ascii=False)
        except (TypeError, ValueError):
            content = str(content)
    return content if content.strip() else EMPTY_TOOL_RESULT


def _sanitize_id(raw: Any) -> str:
    return _INVALID_ID_CHARS_RE.sub("_", str(raw)) if raw not in (None, "") else ""


def _fewshot_drop_indexes(messages: list[dict]) -> set[int]:
    """Índices de los ejemplos few-shot que inyecta xiaozhi (``tool_call_id`` = ``fewshot_*``).

    Están en chino y le enseñarían a Claude a contestar en otro idioma; además
    Claude no los necesita para usar herramientas.
    """
    drop: set[int] = set()
    fewshot_ids: set[str] = set()
    count = len(messages)
    for index, message in enumerate(messages):
        if message.get("role") != "assistant" or not message.get("tool_calls"):
            continue
        ids = [str(_get(call, "id") or "") for call in message["tool_calls"]]
        if not ids or not all(call_id.startswith(FEWSHOT_ID_PREFIX) for call_id in ids):
            continue
        fewshot_ids.update(ids)
        drop.add(index)
        if index > 0 and messages[index - 1].get("role") == "user":
            drop.add(index - 1)
        cursor = index + 1
        while cursor < count and messages[cursor].get("role") == "tool":
            cursor += 1
        while (
            cursor < count
            and messages[cursor].get("role") == "assistant"
            and not messages[cursor].get("tool_calls")
        ):
            drop.add(cursor)
            cursor += 1
    for index, message in enumerate(messages):
        if message.get("role") == "tool" and str(message.get("tool_call_id") or "") in fewshot_ids:
            drop.add(index)
    return drop


def convert_dialogue(
    dialogue: Iterable[Any],
    *,
    drop_fewshot: bool = True,
    direct_answer_as_text: bool = True,
) -> ConvertedDialogue:
    """Convierte el diálogo del server a ``(system, messages)`` de Anthropic.

    * Todos los mensajes ``system`` se juntan en el system prompt.
    * Mensajes seguidos del mismo rol se unen en uno solo.
    * Cada ``tool_use`` recibe su ``tool_result`` en el mensaje de usuario siguiente,
      aunque el server haya dejado el resultado más adelante; si no hay resultado se
      usa uno de "interrumpido". Los resultados huérfanos se descartan.
    * Las llamadas a ``direct_answer`` del historial pasan a ser texto del asistente.
    * El primer mensaje siempre es del usuario.
    """
    messages = [dict(m) for m in dialogue or [] if isinstance(m, dict) and m.get("role")]

    system_parts = [
        m.get("content") for m in messages if m.get("role") == "system" and isinstance(m.get("content"), str)
    ]
    system = "\n\n".join(part for part in system_parts if part.strip())
    messages = [m for m in messages if m.get("role") != "system"]

    if drop_fewshot:
        drop = _fewshot_drop_indexes(messages)
        messages = [m for i, m in enumerate(messages) if i not in drop]

    results_by_id: dict[str, Any] = {}
    for message in messages:
        if message.get("role") == "tool":
            results_by_id.setdefault(_sanitize_id(message.get("tool_call_id")), message.get("content"))

    out: list[dict] = []
    history_tool_names: list[str] = []
    used_ids: set[str] = set()
    generated = 0

    def append(role: str, blocks: list[dict]) -> None:
        if not blocks:
            return
        if out and out[-1]["role"] == role:
            out[-1]["content"].extend(blocks)
        else:
            out.append({"role": role, "content": list(blocks)})

    for message in messages:
        role = message.get("role")
        if role == "tool":
            continue  # se insertan junto a su tool_use
        if role == "user":
            append("user", _content_blocks(message.get("content"), allow_images=True))
            continue
        if role != "assistant":
            continue

        blocks = _content_blocks(message.get("content"), allow_images=False)
        tool_uses: list[dict] = []
        results: list[dict] = []
        for call in message.get("tool_calls") or []:
            function = _get(call, "function") or {}
            name = _get(function, "name") or _get(call, "name")
            if not name:
                continue
            arguments = _parse_arguments(_get(function, "arguments", _get(call, "arguments")))
            raw_id = _sanitize_id(_get(call, "id"))
            if direct_answer_as_text and name == DIRECT_ANSWER_TOOL_NAME:
                block = _text_block(arguments.get("response"))
                if block:
                    blocks.append(block)
                continue
            call_id = raw_id
            if not call_id or call_id in used_ids:
                generated += 1
                call_id = f"toolu_clawdin_{generated}"
            used_ids.add(call_id)
            api_name = anthropic_tool_name(name)
            history_tool_names.append(api_name)
            tool_uses.append({"type": "tool_use", "id": call_id, "name": api_name, "input": arguments})
            content = results_by_id.get(raw_id) if raw_id else None
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": call_id,
                    "content": _tool_result_text(content) if content is not None else INTERRUPTED_TOOL_RESULT,
                }
            )
        if tool_uses:
            append("assistant", blocks + tool_uses)
            append("user", results)
        else:
            append("assistant", blocks)

    if not out or out[0]["role"] != "user":
        out.insert(0, {"role": "user", "content": [{"type": "text", "text": PLACEHOLDER_USER_TEXT}]})

    # Un mensaje final del asistente no puede terminar con espacios.
    last = out[-1]
    if last["role"] == "assistant" and last["content"] and last["content"][-1].get("type") == "text":
        stripped = last["content"][-1]["text"].rstrip()
        if stripped:
            last["content"][-1] = {"type": "text", "text": stripped}
        else:
            last["content"].pop()
            if not last["content"]:
                out.pop()

    return ConvertedDialogue(system=system, messages=out, history_tool_names=history_tool_names)
