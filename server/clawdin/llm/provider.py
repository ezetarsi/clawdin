"""Proveedor de LLM para xiaozhi-server que habla con Claude por la Messages API nativa de Anthropic.

Implementa la misma interfaz que ``core/providers/llm/base.py`` del server:

* ``response(session_id, dialogue)`` -> generador de fragmentos de texto.
* ``response_with_functions(session_id, dialogue, functions)`` -> generador de
  tuplas ``(texto, tool_calls)`` donde ``tool_calls`` imita los deltas de OpenAI
  (``.index``, ``.id``, ``.function.name``, ``.function.arguments``), que es lo
  que espera ``ConnectionHandler._merge_tool_calls``.
* ``response_no_stream(system_prompt, user_prompt, **kwargs)`` -> ``str``.

Decisiones importantes:

* No se mandan ``temperature``/``top_p``/``top_k`` salvo que estén en la config
  (los modelos nuevos rechazan valores no default). Si se configuran, van por
  ``extra_body`` porque el SDK 1.x ya no los acepta como argumentos.
* Las llamadas a herramientas se entregan completas, al final del stream: así
  el server nunca recibe un JSON a medias (que rompería su ``json.loads``).
* Si la API falla, en vez de propagar la excepción se devuelve una frase corta
  en castellano para que Clawdin la diga.
* El prompt caching sólo se activa cuando el prefijo estable (herramientas +
  system) es lo bastante largo para el modelo (4096 tokens en Haiku 4.5).
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Iterator

import anthropic

from .convert import ToolSpec, convert_dialogue, convert_tools, stub_tools
from .persona import (
    CLAWDIN_IDENTITY,
    DEFAULT_UTC_OFFSET_HOURS,
    FALLBACK_MESSAGES,
    PERSONA_SIGNATURE,
    WEEKDAYS_ES,
    apply_studio_style,
    extract_tag,
    is_emoji_char,
    render_system_prompt,
    resolve_timezone,
    spanish_date,
    split_for_cache,
)

TAG = __name__

# Línea de la fecha en <contexto> (prompt_template.txt). El PromptManager del
# server la llena con "2026-10-04 (星期日)": se reescribe en castellano.
_DATE_LINE_RE = re.compile(r"^- Fecha de hoy: .*$", re.MULTILINE)

DEFAULT_MODEL = "claude-haiku-4-5"
DEFAULT_MAX_TOKENS = 200
# Con "habla mucho" en el Studio, que no se corte a mitad de la cuarta oración.
TALKATIVE_MAX_TOKENS = 320
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_CONNECT_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_RETRIES = 1
API_KEY_ENV = "ANTHROPIC_API_KEY"

try:  # Dentro de xiaozhi-server: heredamos la base y usamos su logger.
    from core.providers.llm.base import LLMProviderBase as _ProviderBase  # type: ignore
    from config.logger import setup_logging as _setup_logging  # type: ignore

    _log = _setup_logging().bind(tag=TAG)
except Exception:  # Fuera del server (tests, scripts): base vacía y logging estándar.
    _ProviderBase = object
    _log = logging.getLogger("clawdin.llm")


# ---------------------------------------------------------------------------
# Deltas de tool calls con la forma que espera xiaozhi-server
# ---------------------------------------------------------------------------


@dataclass
class FunctionCallDelta:
    name: str | None
    arguments: str | None


@dataclass
class ToolCallDelta:
    index: int
    id: str
    function: FunctionCallDelta
    type: str = "function"


# ---------------------------------------------------------------------------
# Helpers de configuración
# ---------------------------------------------------------------------------

_REAL_KEY_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")


def _as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def _as_int(value: Any, default: int | None = None) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "" or isinstance(value, bool):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _choice(value: Any, options: tuple[str, ...], default: str) -> str:
    text = str(value).strip().lower() if value not in (None, "") else default
    return text if text in options else default


def _looks_like_placeholder(value: str) -> bool:
    """Detecta valores de ejemplo ("你的api_key", "<tu-clave>", "sk-ant-xxxx", ...)."""
    if _REAL_KEY_RE.fullmatch(value) and not re.search(r"x{4,}|X{4,}", value):
        return False
    lowered = value.lower()
    return (
        "你" in value
        or "placeholder" in lowered
        or "xxx" in lowered
        or "..." in value
        or " " in value
        or value.startswith("<")
        or lowered.startswith(("your", "tu_", "tu-"))
    )


def resolve_api_key(config: dict) -> str | None:
    """API key desde la config o, si ahí hay un placeholder o nada, desde el entorno.

    Acepta ``api_key: ${ANTHROPIC_API_KEY}`` para leer una variable puntual.
    """
    raw = config.get("api_key")
    env_name = str(config.get("api_key_env") or API_KEY_ENV)
    if isinstance(raw, str):
        raw = raw.strip()
        match = re.fullmatch(r"\$\{(\w+)\}|\$(\w+)", raw)
        if match:
            return os.environ.get(match.group(1) or match.group(2)) or None
        if raw and not _looks_like_placeholder(raw):
            return raw
    return os.environ.get(env_name) or None


def _build_timeout(value: Any) -> anthropic.Timeout:
    if isinstance(value, dict):
        return anthropic.Timeout(
            _as_float(value.get("read"), DEFAULT_TIMEOUT_SECONDS),
            connect=_as_float(value.get("connect"), DEFAULT_CONNECT_TIMEOUT_SECONDS),
            write=_as_float(value.get("write"), 10.0),
            pool=_as_float(value.get("pool"), DEFAULT_CONNECT_TIMEOUT_SECONDS),
        )
    seconds = _as_float(value, DEFAULT_TIMEOUT_SECONDS)
    if not seconds or seconds <= 0:
        seconds = DEFAULT_TIMEOUT_SECONDS
    return anthropic.Timeout(seconds, connect=min(DEFAULT_CONNECT_TIMEOUT_SECONDS, seconds))


# Mínimo de tokens cacheables por modelo (debajo de esto el cache no se escribe).
_CACHE_MINIMUMS: tuple[tuple[str, int], ...] = (
    ("opus-5", 512),
    ("sonnet-5-5", 512),
    ("fable-5", 512),
    ("mythos-5", 512),
    ("sonnet-5", 1024),
    ("opus-4-8", 1024),
    ("opus-4-7", 2048),
    ("opus-4-6", 4096),
    ("opus-4-5", 4096),
    ("opus-4-1", 1024),
    ("opus-4", 1024),
    ("sonnet-4", 1024),
    ("haiku-4-5", 4096),
    ("haiku-3-5", 2048),
    ("3-5-haiku", 2048),
)


def min_cacheable_tokens(model: str) -> int:
    model = (model or "").lower()
    for key, minimum in _CACHE_MINIMUMS:
        if key in model:
            return minimum
    return 4096


def estimate_tokens(text: str) -> int:
    """Estimación generosa (~3 caracteres por token).

    Sobreestimar no cuesta nada: si el prefijo real queda debajo del mínimo, la
    API simplemente no escribe el cache y no cobra el recargo.
    """
    return (len(text) + 2) // 3


def classify_error(exc: BaseException) -> str:
    """Clave de ``FALLBACK_MESSAGES`` que corresponde a una excepción."""
    credentials_error = getattr(anthropic, "CredentialsError", None)
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return "auth"
    if credentials_error is not None and isinstance(exc, credentials_error):
        return "auth"
    if isinstance(exc, anthropic.APIConnectionError):  # incluye APITimeoutError
        return "network"
    if isinstance(exc, anthropic.RateLimitError):
        return "busy"
    if isinstance(exc, anthropic.APIStatusError):
        body = getattr(exc, "body", None)
        error = body.get("error") if isinstance(body, dict) else None
        error_type = error.get("type") if isinstance(error, dict) else None
        if error_type in ("overloaded_error", "rate_limit_error", "api_error", "timeout_error"):
            return "busy"
        status = getattr(exc, "status_code", 0) or 0
        if status == 429 or status >= 500:
            return "busy"
        if status in (400, 404, 413, 422):
            return "invalid"
    return "generic"


def _close_quietly(stream: Any) -> None:
    close = getattr(stream, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Estado de un stream
# ---------------------------------------------------------------------------


@dataclass
class _StreamState:
    tools: dict[int, dict] = field(default_factory=dict)
    tool_order: list[int] = field(default_factory=list)
    stop_reason: str | None = None
    usage: dict[str, int] = field(default_factory=dict)
    spoke: bool = False
    lead_seen: bool = False
    held: str = ""

    def keep_leading_emoji_only(self, text: str) -> str:
        """Deja el primer carácter visible (el emoji de la emoción) y saca cualquier otro emoji.

        Edge TTS lee los emojis en voz alta si quedan en el medio de una frase.
        """
        out: list[str] = []
        for ch in text:
            if not self.lead_seen:
                if not ch.isspace():
                    self.lead_seen = True
                out.append(ch)
            elif not is_emoji_char(ch):
                out.append(ch)
        return "".join(out)

    def guard_content_literal(self, text: str) -> str:
        """Evita entregar un fragmento que sea exactamente ``"content"``.

        ``ConnectionHandler.chat`` hace ``if "content" in response`` sobre la tupla
        ``(texto, tool_calls)``; con ese texto exacto intentaría ``response["content"]``
        y rompería el turno. Se junta con el fragmento siguiente.
        """
        text = self.held + text
        self.held = ""
        if text == "content":
            self.held = text
            return ""
        return text

    def flush(self) -> str:
        held, self.held = self.held, ""
        return f"{held} " if held else ""

    def record_usage(self, usage: Any) -> None:
        if usage is None:
            return
        for key in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
            value = getattr(usage, key, None)
            if isinstance(value, int):
                self.usage[key] = value


# ---------------------------------------------------------------------------
# Proveedor
# ---------------------------------------------------------------------------


class ClaudeLLMProvider(_ProviderBase):  # type: ignore[misc, valid-type]
    """Proveedor ``LLM`` de xiaozhi-server para Claude con la persona de Clawdin.

    Config (sección ``LLM.<nombre>`` del ``config.yaml`` del server):

    ``model_name``          modelo (default ``claude-haiku-4-5``).
    ``api_key``             clave o ``${VARIABLE}``; si falta, se usa ``ANTHROPIC_API_KEY``.
    ``max_tokens``          default 200 (respuestas habladas cortas).
    ``temperature``/``top_p``/``top_k``  sólo se mandan si están configurados.
    ``effort``              opcional, para modelos que lo soportan (Haiku 4.5 no).
    ``timeout``             segundos o dict ``{connect, read, write, pool}`` (default 30).
    ``max_retries``         reintentos del SDK (default 1, para no hacer esperar).
    ``base_url``            opcional (proxy o gateway).
    ``system_prompt_mode``  ``auto`` | ``server`` | ``clawdin`` (ver README).
    ``prompt_cache``        ``auto`` | ``always`` | ``never``; ``cache_min_tokens``, ``cache_ttl``.
    ``strip_direct_answer`` saca la herramienta virtual ``direct_answer`` (default sí).
    ``drop_fewshot``        saca los ejemplos few-shot en chino del server (default sí).
    ``strip_inner_emojis``  deja sólo el emoji inicial de cada respuesta (default sí).
    ``identity``            identidad de la persona incorporada (modo ``clawdin`` o ``auto``).
    ``timezone``            zona horaria de la hora en la persona incorporada.
    ``error_messages``      dict para cambiar las frases de emergencia.
    ``studio_personality``  leer la personalidad elegida en el Studio en cada pedido (default sí).
    """

    def __init__(self, config: dict | None = None, client: Any = None):
        cfg = dict(config or {})
        self.model = str(cfg.get("model_name") or cfg.get("model") or DEFAULT_MODEL)
        self.max_tokens = _as_int(cfg.get("max_tokens"), DEFAULT_MAX_TOKENS) or DEFAULT_MAX_TOKENS
        self.temperature = _as_float(cfg.get("temperature"))
        self.top_p = _as_float(cfg.get("top_p"))
        self.top_k = _as_int(cfg.get("top_k"))
        self.effort = str(cfg["effort"]).strip() if cfg.get("effort") else None
        self.system_prompt_mode = _choice(cfg.get("system_prompt_mode"), ("auto", "server", "clawdin"), "auto")
        self.prompt_cache = _choice(cfg.get("prompt_cache"), ("auto", "always", "never"), "auto")
        self.cache_min_tokens = _as_int(cfg.get("cache_min_tokens")) or min_cacheable_tokens(self.model)
        self.cache_ttl = str(cfg["cache_ttl"]) if cfg.get("cache_ttl") else None
        self.strip_direct_answer = _as_bool(cfg.get("strip_direct_answer"), True)
        self.drop_fewshot = _as_bool(cfg.get("drop_fewshot"), True)
        self.strip_inner_emojis = _as_bool(cfg.get("strip_inner_emojis"), True)
        self.identity = str(cfg.get("identity") or CLAWDIN_IDENTITY)
        self.tz = resolve_timezone(
            cfg.get("timezone"), _as_float(cfg.get("utc_offset_fallback"), DEFAULT_UTC_OFFSET_HOURS)
        )
        custom_messages = cfg.get("error_messages") if isinstance(cfg.get("error_messages"), dict) else {}
        self.fallback_messages = {**FALLBACK_MESSAGES, **{k: str(v) for k, v in custom_messages.items() if v}}
        self.studio_personality = _as_bool(cfg.get("studio_personality"), True)
        self.last_usage: dict[str, Any] = {}
        self._persona_warning_logged = False
        self.client = client if client is not None else self._build_client(cfg)

    # -- cliente ---------------------------------------------------------------

    @staticmethod
    def _build_client(cfg: dict) -> Any:
        kwargs: dict[str, Any] = {
            "max_retries": _as_int(cfg.get("max_retries"), DEFAULT_MAX_RETRIES),
            "timeout": _build_timeout(cfg.get("timeout")),
        }
        api_key = resolve_api_key(cfg)
        if api_key:
            kwargs["api_key"] = api_key
        if cfg.get("base_url"):
            kwargs["base_url"] = str(cfg["base_url"])
        try:
            return anthropic.Anthropic(**kwargs)
        except Exception as exc:
            _log.error(f"No se pudo crear el cliente de Anthropic: {type(exc).__name__}: {exc}")
            return None

    # -- interfaz de xiaozhi-server -------------------------------------------

    def response(self, session_id: str, dialogue: list, **kwargs: Any) -> Iterator[str]:
        for text, _calls in self._chat_stream(dialogue, None, kwargs, offer_tools=False):
            if text:
                yield text

    def response_with_functions(
        self, session_id: str, dialogue: list, functions: list | None = None, **kwargs: Any
    ) -> Iterator[tuple[str | None, list[ToolCallDelta] | None]]:
        yield from self._chat_stream(dialogue, functions, kwargs, offer_tools=True)

    def response_no_stream(self, system_prompt: str, user_prompt: str, **kwargs: Any) -> str:
        """Respuesta completa sin persona (la usan la memoria y la detección de intención).

        A diferencia del chat, acá los errores se propagan: esos llamadores tienen
        su propio manejo y esperan JSON, no una frase para decir en voz alta.
        """
        dialogue = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}]
        params, _spec = self.build_request(dialogue, None, kwargs, persona=False)
        if self.client is None:
            raise RuntimeError("El cliente de Anthropic no está disponible (revisá la API key).")
        state = _StreamState()
        parts: list[str] = []
        stream = self.client.messages.create(**params, stream=True)
        try:
            for event in stream:
                etype = getattr(event, "type", None)
                if etype == "message_start":
                    state.record_usage(getattr(getattr(event, "message", None), "usage", None))
                elif etype == "content_block_delta" and getattr(event.delta, "type", None) == "text_delta":
                    parts.append(event.delta.text)
                elif etype == "message_delta":
                    state.stop_reason = getattr(event.delta, "stop_reason", None) or state.stop_reason
                    state.record_usage(getattr(event, "usage", None))
        finally:
            _close_quietly(stream)
        self._log_usage(state)
        return "".join(parts)

    # -- armado del pedido -----------------------------------------------------

    def build_request(
        self, dialogue: list, functions: list | None, kwargs: dict | None = None, *, persona: bool = True
    ) -> tuple[dict, ToolSpec]:
        """Arma los argumentos de ``messages.create`` (sin ``stream``) y el mapa de herramientas."""
        kwargs = kwargs or {}
        converted = convert_dialogue(dialogue, drop_fewshot=self.drop_fewshot)
        system_text = self._resolve_system_prompt(converted.system) if persona else converted.system
        personality = self._read_personality() if persona else {}
        if personality:
            system_text = apply_studio_style(system_text, personality)
        spec = convert_tools(functions, strip_direct_answer=self.strip_direct_answer) if functions else ToolSpec()

        max_tokens = _as_int(kwargs.get("max_tokens"))
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens if max_tokens and max_tokens > 0 else self._default_max_tokens(personality),
            "messages": converted.messages,
        }
        if spec.tools:
            params["tools"] = spec.tools
        elif converted.history_tool_names:
            # Hay tool_use en el historial pero hoy no se ofrecen herramientas: se
            # declaran igual (la API lo exige) y se prohíbe usarlas.
            params["tools"] = stub_tools(converted.history_tool_names)
            params["tool_choice"] = {"type": "none"}

        system = self._system_param(system_text, params.get("tools") or [])
        if system:
            params["system"] = system

        ignored = sorted(k for k in ("temperature", "top_p", "top_k", "frequency_penalty") if k in kwargs)
        if ignored:
            _log.debug(f"Se ignoran parámetros de muestreo por llamada: {', '.join(ignored)}")
        sampling = {
            key: value
            for key, value in (("temperature", self.temperature), ("top_p", self.top_p), ("top_k", self.top_k))
            if value is not None
        }
        if sampling:
            params["extra_body"] = sampling
        if self.effort:
            params["output_config"] = {"effort": self.effort}
        return params, spec

    def _read_personality(self) -> dict[str, str]:
        """Lo que se eligió en Personalidad del Studio (settings.json), leído en cada pedido."""
        if not self.studio_personality:
            return {}
        try:
            from clawdin.studio_api.settings_store import read_personality

            return read_personality()
        except Exception as exc:  # sin archivo o roto: la persona de siempre
            _log.debug(f"Sin personalidad del Studio: {exc}")
            return {}

    def _default_max_tokens(self, personality: dict[str, str]) -> int:
        if personality.get("talk") == "mucho":
            return max(self.max_tokens, TALKATIVE_MAX_TOKENS)
        return self.max_tokens

    def _spanish_date_line(self, server_system: str) -> str:
        """La fecha de nuestra plantilla en castellano (el server la pone en ISO con el día en chino)."""
        if PERSONA_SIGNATURE not in server_system:
            return server_system
        now = datetime.now(self.tz)
        line = f"- Fecha de hoy: {spanish_date(now)} ({WEEKDAYS_ES[now.weekday()]})"
        return _DATE_LINE_RE.sub(lambda _m: line, server_system, count=1)

    def _resolve_system_prompt(self, server_system: str) -> str:
        mode = self.system_prompt_mode
        has_server_prompt = bool(server_system and server_system.strip())
        if mode == "server" and has_server_prompt:
            return self._spanish_date_line(server_system)
        if mode == "auto" and PERSONA_SIGNATURE in (server_system or ""):
            server_system = self._spanish_date_line(server_system)
            if "clawdin" in extract_tag(server_system, "identidad").lower():
                return server_system
            # Plantilla nuestra pero con el ``prompt`` de fábrica del server (小智): va la identidad de Clawdin.
            self._warn_persona_once("La identidad del 'prompt' del server no es la de Clawdin; uso la incorporada.")
            return re.sub(
                r"<identidad>.*?</identidad>",
                lambda _m: f"<identidad>\n{self.identity}\n</identidad>",
                server_system,
                count=1,
                flags=re.DOTALL,
            )
        if mode == "auto" and has_server_prompt:
            self._warn_persona_once(
                "El system prompt del server no usa la plantilla de Clawdin; uso la persona incorporada. "
                "Configurá prompt_template con clawdin/llm/prompt_template.txt o system_prompt_mode: server."
            )
        prompt = render_system_prompt(
            identity=self.identity,
            now=datetime.now(self.tz),
            memory=extract_tag(server_system, "memory"),
        )
        speakers = extract_tag(server_system, "speakers_info")
        if speakers:
            prompt += f"\n<speakers_info>\n{speakers}\n</speakers_info>"
        return prompt

    def _warn_persona_once(self, message: str) -> None:
        if not self._persona_warning_logged:
            self._persona_warning_logged = True
            _log.warning(message)

    def _system_param(self, system_text: str, tools: list[dict]) -> str | list[dict] | None:
        if not system_text or not system_text.strip():
            return None
        stable, volatile = split_for_cache(system_text)
        if not self._should_cache(stable, tools):
            return system_text
        cache_control: dict[str, str] = {"type": "ephemeral"}
        if self.cache_ttl:
            cache_control["ttl"] = self.cache_ttl
        blocks: list[dict] = [{"type": "text", "text": stable, "cache_control": cache_control}]
        if volatile.strip():
            blocks.append({"type": "text", "text": volatile})
        return blocks

    def _should_cache(self, stable: str, tools: list[dict]) -> bool:
        if self.prompt_cache == "never" or not stable.strip():
            return False
        if self.prompt_cache == "always":
            return True
        tools_text = json.dumps(tools, ensure_ascii=False, sort_keys=True) if tools else ""
        return estimate_tokens(stable) + estimate_tokens(tools_text) >= self.cache_min_tokens

    # -- stream ----------------------------------------------------------------

    def _chat_stream(
        self, dialogue: list, functions: list | None, kwargs: dict, *, offer_tools: bool
    ) -> Iterator[tuple[str | None, list[ToolCallDelta] | None]]:
        state = _StreamState()
        spec = ToolSpec()
        try:
            params, spec = self.build_request(dialogue, functions if offer_tools else None, kwargs, persona=True)
            if self.client is None:
                _log.error("No hay cliente de Anthropic (¿falta ANTHROPIC_API_KEY?).")
                yield self.fallback_messages["auth"], None
                return
            stream = self.client.messages.create(**params, stream=True)
        except Exception as exc:
            self._log_error(exc)
            yield self._fallback_text(exc, state), None
            return

        try:
            for event in stream:
                for piece in self._handle_event(event, state):
                    yield piece, None
        except Exception as exc:
            self._log_error(exc)
            yield self._fallback_text(exc, state), None
            return
        finally:
            _close_quietly(stream)

        tail = state.flush()
        if tail:
            yield tail, None

        calls, broken = self._finish_tool_calls(state, spec) if offer_tools else ([], 0)
        if calls:
            yield None, calls
        elif state.stop_reason == "refusal":
            yield (f" {self.fallback_messages['cut']}" if state.spoke else self.fallback_messages["refusal"]), None
        elif broken and not state.spoke:
            yield self.fallback_messages["truncated"], None
        if state.stop_reason == "max_tokens":
            _log.info(f"La respuesta llegó al límite de max_tokens ({self.max_tokens}).")
        self._log_usage(state)

    def _handle_event(self, event: Any, state: _StreamState) -> list[str]:
        etype = getattr(event, "type", None)
        if etype == "content_block_delta":
            delta = event.delta
            dtype = getattr(delta, "type", None)
            if dtype == "text_delta":
                return self._emit(state, delta.text)
            if dtype == "input_json_delta":
                tool = state.tools.get(event.index)
                if tool is not None:
                    tool["parts"].append(getattr(delta, "partial_json", "") or "")
            return []  # thinking_delta, signature_delta, citations_delta: no se dicen
        if etype == "content_block_start":
            block = event.content_block
            btype = getattr(block, "type", None)
            if btype == "tool_use":
                state.tools[event.index] = {
                    "id": block.id,
                    "name": block.name,
                    "parts": [],
                    "initial": getattr(block, "input", None),
                }
                state.tool_order.append(event.index)
            elif btype == "text" and getattr(block, "text", ""):
                return self._emit(state, block.text)
            return []
        if etype == "message_start":
            state.record_usage(getattr(getattr(event, "message", None), "usage", None))
        elif etype == "message_delta":
            state.stop_reason = getattr(event.delta, "stop_reason", None) or state.stop_reason
            state.record_usage(getattr(event, "usage", None))
        return []

    def _emit(self, state: _StreamState, text: str) -> list[str]:
        if not text:
            return []
        if self.strip_inner_emojis:
            text = state.keep_leading_emoji_only(text)
        text = state.guard_content_literal(text)
        if not text:
            return []
        if text.strip():
            state.spoke = True
        return [text]

    @staticmethod
    def _finish_tool_calls(state: _StreamState, spec: ToolSpec) -> tuple[list[ToolCallDelta], int]:
        calls: list[ToolCallDelta] = []
        broken = 0
        for block_index in state.tool_order:
            tool = state.tools[block_index]
            raw = "".join(tool["parts"]).strip()
            if raw:
                try:
                    arguments = json.loads(raw)
                except ValueError:
                    arguments = None
            else:
                initial = tool.get("initial")
                arguments = dict(initial) if isinstance(initial, dict) else {}
            if not isinstance(arguments, dict):
                broken += 1
                _log.warning(f"Se descarta la llamada a {tool['name']}: argumentos incompletos ({raw[:80]!r}).")
                continue
            calls.append(
                ToolCallDelta(
                    index=len(calls),
                    id=tool["id"],
                    function=FunctionCallDelta(
                        name=spec.original_name(tool["name"]),
                        arguments=json.dumps(arguments, ensure_ascii=False),
                    ),
                )
            )
        return calls, broken

    # -- errores y métricas ------------------------------------------------------

    def _fallback_text(self, exc: BaseException, state: _StreamState) -> str:
        if state.spoke:
            return f" {self.fallback_messages['cut']}"
        return self.fallback_messages.get(classify_error(exc), self.fallback_messages["generic"])

    def _log_error(self, exc: BaseException) -> None:
        kind = classify_error(exc)
        status = getattr(exc, "status_code", None)
        request_id = getattr(exc, "request_id", None)
        details = f"Error de Claude ({kind}): {type(exc).__name__}"
        if status:
            details += f" status={status}"
        if request_id:
            details += f" request_id={request_id}"
        details += f": {exc}"
        if kind == "invalid" and status == 404:
            details += f" (¿existe el modelo '{self.model}'?)"
        _log.error(details)

    def _log_usage(self, state: _StreamState) -> None:
        usage = dict(state.usage)
        usage["stop_reason"] = state.stop_reason
        self.last_usage = usage
        _log.info(
            "Claude {model}: entrada {inp} (caché leída {read}, escrita {write}), salida {out}, fin {stop}".format(
                model=self.model,
                inp=usage.get("input_tokens", "?"),
                read=usage.get("cache_read_input_tokens", 0),
                write=usage.get("cache_creation_input_tokens", 0),
                out=usage.get("output_tokens", "?"),
                stop=state.stop_reason,
            )
        )


# Nombre que busca ``core.utils.llm.create_instance`` en xiaozhi-server.
LLMProvider = ClaudeLLMProvider

__all__ = [
    "ClaudeLLMProvider",
    "LLMProvider",
    "ToolCallDelta",
    "FunctionCallDelta",
    "classify_error",
    "estimate_tokens",
    "min_cacheable_tokens",
    "resolve_api_key",
]
