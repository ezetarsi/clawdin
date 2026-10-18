"""Cliente de transcripción compatible con OpenAI (``POST .../audio/transcriptions``).

Sirve para Groq (``whisper-large-v3-turbo``, ``whisper-large-v3``) y para OpenAI
(``gpt-4o-mini-transcribe``, ``gpt-4o-transcribe``, ``whisper-1``). No depende del
servidor: sólo de ``aiohttp``, que xiaozhi-server ya trae.

Diferencias con el proveedor ``openai`` de fábrica del servidor
(``core/providers/asr/openai.py``), que sólo manda ``model`` y el archivo:

* Manda ``language: es``. Whisper adivina el idioma con los primeros segundos, y
  con frases cortas ("chau", "pará") a veces se equivoca y transcribe en otro.
* Manda un ``prompt`` corto con el vocabulario de Clawdin ("Clawdin", "Claude
  Code", "pomodoro") para que lo escriba bien.
* No traba el event loop: el de fábrica usa ``requests`` sincrónico adentro de
  una corrutina, y mientras transcribe se frena todo el servidor.
* Descarta las alucinaciones típicas de Whisper en castellano cuando el audio es
  ruido ("Subtítulos realizados por la comunidad de Amara.org", "¡Gracias por ver
  el video!") y el eco del propio ``prompt``.
* Un reintento corto ante errores de red, 429 o 5xx.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import unicodedata
import wave
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Optional

import aiohttp

GROQ_TRANSCRIPTIONS_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
OPENAI_TRANSCRIPTIONS_URL = "https://api.openai.com/v1/audio/transcriptions"

DEFAULT_MODEL = "whisper-large-v3-turbo"
DEFAULT_LANGUAGE = "es"
# Corto a propósito: Whisper lo usa como "texto anterior" (máximo 224 tokens) y
# copia su estilo y su ortografía. Con nombres propios ayuda mucho.
# Sólo vocabulario, nunca frases que alguien le diga a Clawdin: si Whisper
# devuelve el prompt como eco, se descarta, y una orden real que coincidiera con
# el prompt se perdería.
DEFAULT_PROMPT = "Clawdin, Claude Code, pomodoro, mate."
# El eco del prompt se descarta sólo si es (casi) el prompt entero.
PROMPT_ECHO_MIN_RATIO = 0.8

# Aun con el prompt, Whisper escribe el nombre como "Claudín", "Glawim",
# "Clodín", "Cloudin"... Se corrige a "Clawdin": [cg]l + a/o (con u/w) +
# d/g/w opcional + i + n/m/ng, palabra entera. "Claude", "Claudio" y
# "Claudina" no entran (después de la i tiene que terminar en n, m o ng).
NAME = "Clawdin"
_NAME_VARIANTS = re.compile(r"\b[cg]l[aáoó][uw]?[dgw]?[ií](?:ng|n|m)\b", re.IGNORECASE)
# "Claudio" es un nombre de verdad: se corrige sólo cuando es a Clawdin a quien
# le hablan: después de un saludo al principio ("Hola Claudio"), al principio
# y con coma ("Claudio, ¿qué hora es?") o al final después de una coma ("¿Qué
# hora es, Claudio?"). "Claudio y yo fuimos al cine" o "mi primo Claudio" se dejan.
_GREETING = r"(?:hola|che|ey|eh|oye|ok|dale|buen día|buenos días|buenas(?: tardes| noches)?|chau|gracias)"
_CLAUDIO_AFTER_GREETING = re.compile(rf"^(\W*{_GREETING}\W+)claudio\b", re.IGNORECASE)
_CLAUDIO_START = re.compile(r"^(\W*)claudio(?=\s*[,.!?]|\s*$)", re.IGNORECASE)
_CLAUDIO_END = re.compile(r"(,\s*)claudio(?=\W*$)", re.IGNORECASE)

# Frases que Whisper "escucha" en el ruido o el silencio (vienen de los
# subtítulos con los que se entrenó). Se comparan normalizadas y enteras.
DEFAULT_IGNORED_PHRASES: tuple[str, ...] = (
    "Subtítulos realizados por la comunidad de Amara.org",
    "Subtítulos por la comunidad de Amara.org",
    "Subtitulado por la comunidad de Amara.org",
    "¡Gracias por ver el video!",
    "Gracias por ver el video.",
    "Gracias por ver",
    "¡Suscríbete!",
    "Suscríbete al canal",
    "No olvides suscribirte",
    "Música",
    "[Música]",
    "(Música)",
)
# Si aparecen en cualquier parte, la transcripción entera se descarta.
DEFAULT_IGNORED_FRAGMENTS: tuple[str, ...] = ("amara org",)

_PLACEHOLDER_HINTS = ("你", "placeholder", "xxx", "<", "tu_", "tu-", "your", "...")


class TranscriptionError(RuntimeError):
    """El servicio de transcripción contestó con un error o no contestó."""

    def __init__(self, message: str, status: Optional[int] = None, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.retryable = retryable


def _default_key_env(base_url: str) -> str:
    url = (base_url or "").lower()
    if "groq.com" in url:
        return "GROQ_API_KEY"
    if "openai.com" in url:
        return "OPENAI_API_KEY"
    return "CLAWDIN_ASR_API_KEY"


def _looks_like_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(hint in lowered for hint in _PLACEHOLDER_HINTS) or " " in value


def resolve_api_key(config: Mapping[str, Any], base_url: str, environ: Mapping[str, str] = os.environ) -> str:
    """Clave desde la config, ``${VARIABLE}`` o la variable de entorno del proveedor."""
    raw = config.get("api_key")
    env_name = str(config.get("api_key_env") or _default_key_env(base_url))
    if isinstance(raw, str):
        raw = raw.strip()
        match = re.fullmatch(r"\$\{(\w+)\}|\$(\w+)", raw)
        if match:
            return (environ.get(match.group(1) or match.group(2)) or "").strip()
        if raw and not _looks_like_placeholder(raw):
            return raw
    return (environ.get(env_name) or "").strip()


def _as_float(value: Any, default: Optional[float]) -> Optional[float]:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _as_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_phrase(text: str) -> str:
    """Minúsculas, sin tildes ni puntuación, espacios simples."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    no_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    cleaned = re.sub(r"[^\w\s]", " ", no_marks.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def fix_name(text: str) -> str:
    """Las variantes de "Clawdin" que inventa Whisper pasan a "Clawdin"."""
    text = _NAME_VARIANTS.sub(NAME, text)
    for pattern in (_CLAUDIO_AFTER_GREETING, _CLAUDIO_START, _CLAUDIO_END):
        text = pattern.sub(lambda m: m.group(1) + NAME, text, count=1)
    return text


@dataclass
class WhisperSettings:
    api_key: str
    base_url: str = GROQ_TRANSCRIPTIONS_URL
    model_name: str = DEFAULT_MODEL
    language: str = DEFAULT_LANGUAGE
    prompt: str = DEFAULT_PROMPT
    temperature: Optional[float] = 0.0
    response_format: str = "json"
    timeout_s: float = 10.0
    connect_timeout_s: float = 4.0
    max_retries: int = 1
    retry_delay_s: float = 0.3
    extra_fields: dict = field(default_factory=dict)
    ignored_phrases: tuple = DEFAULT_IGNORED_PHRASES
    ignored_fragments: tuple = DEFAULT_IGNORED_FRAGMENTS
    proxy: Optional[str] = None

    @classmethod
    def from_config(cls, config: Mapping[str, Any], environ: Mapping[str, str] = os.environ) -> "WhisperSettings":
        """Arma la configuración desde el bloque ``ASR`` de ``data/.config.yaml``.

        ``language`` y ``prompt`` vacíos (``""``) no se mandan. ``temperature: null``
        tampoco. Si no hay clave, tira ``ValueError`` con un mensaje claro: mejor que
        el servidor no arranque a que Clawdin no entienda nada sin decir por qué.
        """
        config = dict(config or {})
        base_url = str(config.get("base_url") or GROQ_TRANSCRIPTIONS_URL).strip()
        api_key = resolve_api_key(config, base_url, environ)
        if not api_key:
            env_name = str(config.get("api_key_env") or _default_key_env(base_url))
            raise ValueError(
                f"Falta la clave del reconocimiento de voz: definí {env_name} en el .env "
                f"(o poné api_key en el bloque ASR de data/.config.yaml)."
            )
        language = config.get("language", DEFAULT_LANGUAGE)
        prompt = config.get("prompt", DEFAULT_PROMPT)
        extra = config.get("extra_fields") or {}
        if not isinstance(extra, Mapping):
            raise ValueError("extra_fields del ASR tiene que ser un diccionario")
        ignored = config.get("ignored_phrases")
        fragments = config.get("ignored_fragments")
        return cls(
            api_key=api_key,
            base_url=base_url,
            model_name=str(config.get("model_name") or DEFAULT_MODEL).strip(),
            language="" if language is None else str(language).strip(),
            prompt="" if prompt is None else str(prompt).strip(),
            temperature=_as_float(config.get("temperature", 0.0), None),
            response_format=str(config.get("response_format") or "json").strip(),
            timeout_s=_as_float(config.get("timeout"), 10.0) or 10.0,
            connect_timeout_s=_as_float(config.get("connect_timeout"), 4.0) or 4.0,
            max_retries=max(0, _as_int(config.get("max_retries", 1), 1)),
            extra_fields=dict(extra),
            ignored_phrases=tuple(ignored) if ignored is not None else DEFAULT_IGNORED_PHRASES,
            ignored_fragments=tuple(fragments) if fragments is not None else DEFAULT_IGNORED_FRAGMENTS,
            proxy=(str(config["proxy"]).strip() or None) if config.get("proxy") else None,
        )


def pcm16_to_wav(pcm: bytes, sample_rate: int = 16000, channels: int = 1) -> bytes:
    """PCM 16 bits little endian -> WAV en memoria (lo que manda xiaozhi: 16 kHz mono)."""
    if len(pcm) % 2:
        pcm = pcm[:-1]
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(2)
        wav_file.setframerate(sample_rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


def _field_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def form_fields(settings: WhisperSettings) -> list[tuple[str, str]]:
    """Campos de texto del multipart, en orden (sin el archivo).

    En ``extra_fields`` una lista se manda como ``campo[]`` repetido, que es como
    la API de OpenAI recibe arreglos en multipart (``timestamp_granularities[]``).
    """
    fields: list[tuple[str, str]] = [("model", settings.model_name)]
    if settings.language:
        fields.append(("language", settings.language))
    if settings.prompt:
        fields.append(("prompt", settings.prompt))
    if settings.temperature is not None:
        fields.append(("temperature", _field_value(settings.temperature)))
    if settings.response_format:
        fields.append(("response_format", settings.response_format))
    for key, value in settings.extra_fields.items():
        if isinstance(value, (list, tuple)):
            name = key if key.endswith("[]") else f"{key}[]"
            fields.extend((name, _field_value(item)) for item in value)
        elif value is not None:
            fields.append((key, _field_value(value)))
    return fields


class WhisperClient:
    """Manda un WAV y devuelve el texto. Reusa la conexión HTTP mientras viva."""

    def __init__(self, settings: WhisperSettings):
        self.settings = settings
        self._session: Optional[aiohttp.ClientSession] = None
        self._session_loop: Optional[asyncio.AbstractEventLoop] = None
        self._ignored = {normalize_phrase(p) for p in settings.ignored_phrases if normalize_phrase(p)}
        self._fragments = tuple(f for f in (normalize_phrase(x) for x in settings.ignored_fragments) if f)
        self._prompt_norm = normalize_phrase(settings.prompt)

    # ------------------------------------------------------------------ http
    def _get_session(self) -> aiohttp.ClientSession:
        loop = asyncio.get_running_loop()
        if self._session is None or self._session.closed or self._session_loop is not loop:
            timeout = aiohttp.ClientTimeout(total=self.settings.timeout_s, connect=self.settings.connect_timeout_s)
            self._session = aiohttp.ClientSession(timeout=timeout)
            self._session_loop = loop
        return self._session

    async def aclose(self) -> None:
        session, self._session = self._session, None
        if session is not None and not session.closed:
            await session.close()

    def _build_form(self, wav_bytes: bytes) -> aiohttp.FormData:
        form = aiohttp.FormData()
        for name, value in form_fields(self.settings):
            form.add_field(name, value)
        form.add_field("file", wav_bytes, filename="clawdin.wav", content_type="audio/wav")
        return form

    async def _post_once(self, wav_bytes: bytes) -> str:
        session = self._get_session()
        headers = {"Authorization": f"Bearer {self.settings.api_key}"}
        try:
            async with session.post(
                self.settings.base_url,
                data=self._build_form(wav_bytes),
                headers=headers,
                proxy=self.settings.proxy,
            ) as response:
                body = await response.text()
                if response.status == 200:
                    return self._parse(body)
                retryable = response.status == 429 or response.status >= 500
                raise TranscriptionError(
                    f"el servicio de transcripción respondió {response.status}: {body[:300]}",
                    status=response.status,
                    retryable=retryable,
                )
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            raise TranscriptionError(f"no pude hablar con el servicio de transcripción: {exc!r}", retryable=True) from exc

    def _parse(self, body: str) -> str:
        if self.settings.response_format in ("text", "srt", "vtt"):
            return body.strip()
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise TranscriptionError(f"respuesta que no es JSON: {body[:200]}") from exc
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise TranscriptionError(f"respuesta sin 'text': {body[:200]}")
        return text.strip()

    # ------------------------------------------------------------------ API
    async def transcribe_raw(self, wav_bytes: bytes) -> str:
        """Texto tal cual lo devuelve el servicio (con reintentos)."""
        attempts = self.settings.max_retries + 1
        for attempt in range(attempts):
            try:
                return await self._post_once(wav_bytes)
            except TranscriptionError as exc:
                if not exc.retryable or attempt == attempts - 1:
                    raise
                await asyncio.sleep(self.settings.retry_delay_s)
        raise AssertionError("unreachable")  # pragma: no cover

    def clean(self, text: str) -> str:
        """Descarta alucinaciones conocidas y el eco del prompt; si no, devuelve el
        texto con el nombre de Clawdin bien escrito."""
        norm = normalize_phrase(text)
        if not norm:
            return ""
        if norm in self._ignored:
            return ""
        if any(fragment in norm for fragment in self._fragments):
            return ""
        if self._is_prompt_echo(norm):
            return ""
        return fix_name(text.strip())

    def _is_prompt_echo(self, norm: str) -> bool:
        """El prompt entero, o un pedazo que es casi todo el prompt."""
        prompt = self._prompt_norm
        if not prompt:
            return False
        if norm == prompt:
            return True
        return len(norm) >= PROMPT_ECHO_MIN_RATIO * len(prompt) and norm in prompt

    async def transcribe(self, wav_bytes: bytes) -> str:
        return self.clean(await self.transcribe_raw(wav_bytes))


def iter_settings_summary(settings: WhisperSettings) -> Iterable[str]:
    """Resumen para el log, sin la clave."""
    yield f"url={settings.base_url}"
    yield f"modelo={settings.model_name}"
    yield f"idioma={settings.language or 'auto'}"
    yield f"prompt={'sí' if settings.prompt else 'no'}"
