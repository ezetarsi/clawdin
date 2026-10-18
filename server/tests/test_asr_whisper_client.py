"""Tests del cliente de Whisper (Groq/OpenAI) contra un servidor HTTP local de verdad.

No usan la red: un ``aiohttp.web`` en 127.0.0.1 hace de Groq, recibe el
multipart real y contesta como la API (JSON, texto, 401, 503, demoras).
"""

import asyncio
import io
import json
import sys
import wave
from pathlib import Path

import pytest
from aiohttp import web

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.asr import whisper_client as wc  # noqa: E402

PCM_1S = (b"\x10\x00\xf0\xff" * 8000)  # 1 s de 16 kHz mono, 16 bits


# --------------------------------------------------------------------------- servidor falso
class FakeTranscriptionServer:
    """Hace de /audio/transcriptions. ``script`` es la lista de respuestas, en orden."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.runner = None
        self.url = None

    async def handle(self, request: web.Request) -> web.StreamResponse:
        reader = await request.multipart()
        fields, files = [], {}
        async for part in reader:
            data = await part.read()
            if part.filename:
                files[part.name] = {"filename": part.filename, "type": part.headers.get("Content-Type"), "data": data}
            else:
                fields.append((part.name, data.decode("utf-8")))
        self.requests.append({"auth": request.headers.get("Authorization"), "fields": fields, "files": files})
        step = self.script.pop(0) if self.script else {"json": {"text": "sin guion"}}
        if step.get("sleep"):
            await asyncio.sleep(step["sleep"])
        if "json" in step:
            return web.json_response(step["json"], status=step.get("status", 200))
        return web.Response(text=step.get("text", ""), status=step.get("status", 200))

    async def __aenter__(self):
        app = web.Application()
        app.router.add_post("/openai/v1/audio/transcriptions", self.handle)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}/openai/v1/audio/transcriptions"
        return self

    async def __aexit__(self, *exc):
        await self.runner.cleanup()


def settings_for(url, **overrides):
    config = {"base_url": url, "api_key": "gsk_test_123", "timeout": 2, "connect_timeout": 1}
    config.update(overrides)
    return wc.WhisperSettings.from_config(config, environ={})


def transcribe(script, wav=None, **overrides):
    async def go():
        async with FakeTranscriptionServer(script) as server:
            client = wc.WhisperClient(settings_for(server.url, **overrides))
            try:
                text = await client.transcribe(wav or wc.pcm16_to_wav(PCM_1S))
                return text, server.requests
            finally:
                await client.aclose()

    return asyncio.run(go())


def transcribe_error(script, **overrides):
    async def go():
        async with FakeTranscriptionServer(script) as server:
            client = wc.WhisperClient(settings_for(server.url, **overrides))
            try:
                with pytest.raises(wc.TranscriptionError) as info:
                    await client.transcribe(wc.pcm16_to_wav(PCM_1S))
                return info.value, server.requests
            finally:
                await client.aclose()

    return asyncio.run(go())


# --------------------------------------------------------------------------- configuración
def test_defaults_are_groq_whisper_turbo_in_spanish():
    s = wc.WhisperSettings.from_config({"api_key": "gsk_abc"}, environ={})
    assert s.base_url == "https://api.groq.com/openai/v1/audio/transcriptions"
    assert s.model_name == "whisper-large-v3-turbo"
    assert s.language == "es"
    assert "Clawdin" in s.prompt
    assert s.temperature == 0.0


@pytest.mark.parametrize(
    "config, environ, expected",
    [
        ({"api_key": "gsk_literal"}, {"GROQ_API_KEY": "gsk_env"}, "gsk_literal"),
        ({"api_key": "${MI_CLAVE}"}, {"MI_CLAVE": "gsk_var"}, "gsk_var"),
        ({"api_key": "你的Groq API密钥"}, {"GROQ_API_KEY": "gsk_env"}, "gsk_env"),
        ({"api_key": ""}, {"GROQ_API_KEY": "gsk_env"}, "gsk_env"),
        ({}, {"GROQ_API_KEY": "gsk_env"}, "gsk_env"),
        ({"base_url": wc.OPENAI_TRANSCRIPTIONS_URL}, {"OPENAI_API_KEY": "sk-proj-1", "GROQ_API_KEY": "gsk"}, "sk-proj-1"),
        ({"api_key_env": "OTRA"}, {"OTRA": "k1", "GROQ_API_KEY": "gsk"}, "k1"),
        ({"base_url": "https://mi-proxy.local/v1/audio/transcriptions"}, {"CLAWDIN_ASR_API_KEY": "k2"}, "k2"),
    ],
)
def test_api_key_resolution(config, environ, expected):
    assert wc.WhisperSettings.from_config(config, environ=environ).api_key == expected


def test_missing_key_fails_with_a_clear_spanish_message():
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        wc.WhisperSettings.from_config({"api_key": "你的Groq API密钥"}, environ={})
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        wc.WhisperSettings.from_config({"base_url": wc.OPENAI_TRANSCRIPTIONS_URL}, environ={})


def test_form_fields_order_and_optional_ones():
    s = wc.WhisperSettings.from_config({"api_key": "k", "model_name": "whisper-large-v3"}, environ={})
    names = [name for name, _ in wc.form_fields(s)]
    assert names == ["model", "language", "prompt", "temperature", "response_format"]
    assert dict(wc.form_fields(s))["temperature"] == "0.0"

    bare = wc.WhisperSettings.from_config(
        {"api_key": "k", "language": "", "prompt": "", "temperature": None}, environ={}
    )
    assert [name for name, _ in wc.form_fields(bare)] == ["model", "response_format"]


def test_extra_fields_send_lists_as_repeated_array_fields():
    s = wc.WhisperSettings.from_config(
        {
            "api_key": "k",
            "model_name": "gpt-transcribe",
            "language": "",
            "extra_fields": {"languages": ["es"], "keywords": ["Clawdin", "Claude Code"], "stream": False},
        },
        environ={},
    )
    fields = wc.form_fields(s)
    assert ("languages[]", "es") in fields
    assert [v for n, v in fields if n == "keywords[]"] == ["Clawdin", "Claude Code"]
    assert ("stream", "false") in fields
    assert "language" not in dict(fields)


def test_extra_fields_must_be_a_mapping():
    with pytest.raises(ValueError):
        wc.WhisperSettings.from_config({"api_key": "k", "extra_fields": ["no"]}, environ={})


def test_pcm16_to_wav_is_16k_mono_and_drops_odd_byte():
    wav = wc.pcm16_to_wav(PCM_1S + b"\x01")
    with wave.open(io.BytesIO(wav)) as handle:
        assert handle.getframerate() == 16000
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getnframes() == 16000


# --------------------------------------------------------------------------- limpieza
@pytest.mark.parametrize(
    "raw",
    [
        "Subtítulos realizados por la comunidad de Amara.org",
        "  subtitulos realizados por la comunidad de amara.org  ",
        "¡Gracias por ver el video!",
        "Gracias por ver.",
        "Música",
        "Hola. Subtítulos por la comunidad de Amara.org",
        "...",
        "",
        wc.DEFAULT_PROMPT,
    ],
)
def test_clean_drops_known_hallucinations_and_prompt_echo(raw):
    client = wc.WhisperClient(wc.WhisperSettings(api_key="k"))
    assert client.clean(raw) == ""


@pytest.mark.parametrize(
    "raw",
    [
        "Hola Clawdin",
        "Gracias",
        "¿Qué hora es?",
        "Poné música",
        "Chau",
        "Che, contame un chiste",
        # Órdenes reales de más de 20 letras (antes se confundían con el eco
        # del prompt y Clawdin no contestaba).
        "Hola Clawdin, che, ¿qué hora es?",
        "¿Qué hora es? Poné un pomodoro.",
        "Estoy programando con Claude Code",
        "Clawdin, poné un pomodoro",
        "Claude Code",
    ],
)
def test_clean_keeps_real_speech(raw):
    client = wc.WhisperClient(wc.WhisperSettings(api_key="k"))
    assert client.clean(raw) == raw


@pytest.mark.parametrize(
    "raw, expected",
    [
        # Las que salieron en Hablar el 2026-10-18.
        ("Hola, Claudín.", "Hola, Clawdin."),
        ("Hola, Glawim.", "Hola, Clawdin."),
        ("Hola Claudín, ¿qué hora es?", "Hola Clawdin, ¿qué hora es?"),
        ("claudin poné un pomodoro", "Clawdin poné un pomodoro"),
        ("Clodín", "Clawdin"),
        ("Cloudin, contame un chiste", "Clawdin, contame un chiste"),
        ("Glaudín", "Clawdin"),
        ("CLAWDÍN", "Clawdin"),
        ("Clauding", "Clawdin"),
        ("Hola Clawdin", "Hola Clawdin"),
        # "Claudio" sólo cuando le hablan a Clawdin.
        ("Claudio, ¿qué hora es?", "Clawdin, ¿qué hora es?"),
        ("Hola Claudio.", "Hola Clawdin."),
        ("¡Hola, Claudio!", "¡Hola, Clawdin!"),
        ("Che claudio, poné un pomodoro", "Che Clawdin, poné un pomodoro"),
        ("¿Qué hora es, Claudio?", "¿Qué hora es, Clawdin?"),
        ("Buenas tardes, Claudio", "Buenas tardes, Clawdin"),
    ],
)
def test_clean_fixes_how_whisper_spells_clawdin(raw, expected):
    client = wc.WhisperClient(wc.WhisperSettings(api_key="k"))
    assert client.clean(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "Estoy programando con Claude Code",
        "Le pregunté a Claude",
        "Mi primo Claudio",
        "Hoy vino Claudio a casa",
        "Claudio y yo fuimos al cine",
        "Claudina vino ayer",
        "El clarín suena",
        "Poné algo de Gladys",
    ],
)
def test_fix_name_leaves_other_words_alone(raw):
    assert wc.fix_name(raw) == raw


def test_default_prompt_is_only_vocabulary():
    # Nadie le dice esto a Clawdin como orden: el eco se puede descartar sin
    # perder frases reales.
    assert "?" not in wc.DEFAULT_PROMPT and "Poné" not in wc.DEFAULT_PROMPT
    for word in ("Clawdin", "Claude Code", "pomodoro"):
        assert word in wc.DEFAULT_PROMPT


def test_prompt_echo_needs_almost_the_whole_prompt():
    prompt = "Hola, Clawdin. Che, ¿qué hora es? Poné un pomodoro. Estoy programando con Claude Code."
    client = wc.WhisperClient(wc.WhisperSettings(api_key="k", prompt=prompt))
    assert client.clean(prompt) == ""
    assert client.clean("Che, ¿qué hora es? Poné un pomodoro. Estoy programando con Claude Code.") == ""
    # Un pedazo corto del prompt es una orden posible: se queda.
    assert client.clean("¿Qué hora es? Poné un pomodoro.") == "¿Qué hora es? Poné un pomodoro."
    assert client.clean("Estoy programando con Claude Code") == "Estoy programando con Claude Code"


# --------------------------------------------------------------------------- HTTP de verdad
def test_sends_multipart_with_wav_and_spanish_hints():
    text, requests = transcribe([{"json": {"text": " Hola Clawdin, ¿qué hora es? "}}])
    assert text == "Hola Clawdin, ¿qué hora es?"
    (request,) = requests
    assert request["auth"] == "Bearer gsk_test_123"
    fields = dict(request["fields"])
    assert fields["model"] == "whisper-large-v3-turbo"
    assert fields["language"] == "es"
    assert fields["response_format"] == "json"
    assert "Clawdin" in fields["prompt"]
    upload = request["files"]["file"]
    assert upload["filename"].endswith(".wav")
    assert upload["type"] == "audio/wav"
    with wave.open(io.BytesIO(upload["data"])) as handle:
        assert handle.getframerate() == 16000 and handle.getnframes() == 16000


def test_plain_text_response_format():
    text, _ = transcribe([{"text": "Poné un pomodoro\n"}], response_format="text")
    assert text == "Poné un pomodoro"


def test_hallucination_from_the_service_becomes_empty():
    text, _ = transcribe([{"json": {"text": "Subtítulos realizados por la comunidad de Amara.org"}}])
    assert text == ""


def test_retries_once_on_503_then_succeeds():
    text, requests = transcribe([{"status": 503, "text": "busy"}, {"json": {"text": "Chau"}}])
    assert text == "Chau"
    assert len(requests) == 2


def test_retries_on_429():
    text, requests = transcribe([{"status": 429, "json": {"error": "rate"}}, {"json": {"text": "Hola"}}])
    assert text == "Hola" and len(requests) == 2


def test_does_not_retry_auth_errors():
    error, requests = transcribe_error([{"status": 401, "json": {"error": {"message": "Invalid API Key"}}}])
    assert error.status == 401 and not error.retryable
    assert "401" in str(error)
    assert len(requests) == 1


def test_gives_up_after_the_retry():
    error, requests = transcribe_error([{"status": 500, "text": "x"}, {"status": 502, "text": "y"}])
    assert error.status == 502 and len(requests) == 2


def test_timeout_is_a_transcription_error():
    error, _ = transcribe_error([{"sleep": 1.5, "json": {"text": "tarde"}}] * 2, timeout=0.5, max_retries=0)
    assert error.retryable


def test_bad_json_and_missing_text_are_errors():
    error, _ = transcribe_error([{"text": "<html>oops</html>"}])
    assert "JSON" in str(error)
    error, _ = transcribe_error([{"json": {"no_text": True}}])
    assert "text" in str(error)


def test_connection_refused_is_retryable_error():
    async def go():
        client = wc.WhisperClient(settings_for("http://127.0.0.1:9/v1/audio/transcriptions", max_retries=0))
        try:
            with pytest.raises(wc.TranscriptionError) as info:
                await client.transcribe(wc.pcm16_to_wav(PCM_1S))
            return info.value
        finally:
            await client.aclose()

    assert asyncio.run(go()).retryable


def test_session_is_reused_within_a_loop_and_recreated_in_a_new_one():
    async def two_calls():
        async with FakeTranscriptionServer([{"json": {"text": "uno"}}, {"json": {"text": "dos"}}]) as server:
            client = wc.WhisperClient(settings_for(server.url))
            await client.transcribe(wc.pcm16_to_wav(PCM_1S))
            first = client._session
            await client.transcribe(wc.pcm16_to_wav(PCM_1S))
            same = client._session is first
            await client.aclose()
            return same, client._session

    same, after_close = asyncio.run(two_calls())
    assert same and after_close is None


def test_settings_summary_never_includes_the_key():
    s = wc.WhisperSettings(api_key="gsk_super_secreta")
    assert "gsk_super_secreta" not in json.dumps(list(wc.iter_settings_summary(s)))
