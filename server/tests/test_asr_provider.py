"""Tests del proveedor ASR dentro del código real de xiaozhi-server.

Usa ``core/providers/asr/base.py`` (incluido ``speech_to_text_wrapper``, que es
lo que llama el server), el cargador ``core.utils.asr.create_instance`` y el
puente copiado a ``core/providers/asr/clawdin_asr.py`` en una copia del árbol.
Groq lo hace un servidor HTTP local (ver test_asr_whisper_client.py).
"""

import asyncio
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, copy_server_tree, have_xiaozhi, short_dir, xiaozhi_modules  # noqa: E402
from test_asr_whisper_client import PCM_1S, FakeTranscriptionServer  # noqa: E402

BRIDGE = SERVER_DIR / "clawdin" / "asr" / "server_plugin" / "clawdin_asr.py"

pytestmark = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")


@pytest.fixture()
def tree(tmp_path, monkeypatch):
    root = copy_server_tree(tmp_path / "xiaozhi-server")
    shutil.copyfile(BRIDGE, root / "core" / "providers" / "asr" / "clawdin_asr.py")
    monkeypatch.chdir(root)  # create_instance busca core/providers/asr/<type>.py relativo al cwd
    logs = []
    with xiaozhi_modules(root, log_sink=logs):
        yield root, logs


def make(url, tmp_path, delete_audio=True, **extra):
    from core.utils import asr as loader

    config = {
        "type": "clawdin_asr",
        "base_url": url,
        "api_key": "gsk_test",
        "model_name": "whisper-large-v3-turbo",
        "language": "es",
        "output_dir": str(short_dir(tmp_path, 120) / "asr_tmp"),
        "timeout": 2,
    }
    config.update(extra)
    return loader.create_instance("clawdin_asr", config, delete_audio)


def test_loader_finds_the_bridge_and_builds_our_provider(tree, tmp_path):
    root, logs = tree
    provider = make("http://127.0.0.1:9/x", tmp_path)
    from core.providers.asr.base import ASRProviderBase
    from core.providers.asr.dto.dto import InterfaceType
    from clawdin.asr.provider import ClawdinASRProvider

    assert isinstance(provider, ClawdinASRProvider)
    assert isinstance(provider, ASRProviderBase)
    assert provider.interface_type == InterfaceType.NON_STREAM
    assert provider.requires_file() is False
    assert sys.modules["core.providers.asr.clawdin_asr"].__file__.startswith(str(root))
    assert any("ASR de Clawdin" in message for _, message in logs)
    assert not any("gsk_test" in message for _, message in logs), "la clave no va al log"


def test_missing_key_stops_the_server_at_startup(tree, tmp_path, monkeypatch):
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        make("https://api.groq.com/openai/v1/audio/transcriptions", tmp_path, api_key="你的Groq API密钥")


def run_wrapper(script, tmp_path, delete_audio=True, **extra):
    """Lo mismo que hace el server en handle_voice_stop: speech_to_text_wrapper(pcm, session)."""

    async def go():
        async with FakeTranscriptionServer(script) as server:
            provider = make(server.url, tmp_path, delete_audio, **extra)
            try:
                result = await provider.speech_to_text_wrapper([PCM_1S[:16000], PCM_1S[16000:]], "sesion-1")
            finally:
                await provider.close()
            return result, server.requests, provider

    return asyncio.run(go())


def test_wrapper_sends_the_joined_pcm_as_wav_and_returns_text(tree, tmp_path):
    (text, path), requests, provider = run_wrapper([{"json": {"text": "¿Qué hora es?"}}], tmp_path)
    assert text == "¿Qué hora es?"
    assert path is None  # delete_audio: true y sin archivo
    assert len(requests[0]["files"]["file"]["data"]) == 44 + len(PCM_1S)
    assert dict(requests[0]["fields"])["language"] == "es"
    assert provider.client._session is None, "close() cierra la sesión HTTP"
    assert os.listdir(short_dir(tmp_path, 120) / "asr_tmp") == []


def test_wrapper_keeps_the_wav_when_delete_audio_is_false(tree, tmp_path):
    (text, path), _, _ = run_wrapper([{"json": {"text": "Hola"}}], tmp_path, delete_audio=False)
    assert text == "Hola"
    assert path and Path(path).is_file() and Path(path).suffix == ".wav"


def test_service_errors_become_empty_text_not_exceptions(tree, tmp_path):
    (text, _), requests, _ = run_wrapper([{"status": 401, "json": {"error": "bad key"}}], tmp_path)
    assert text == "" and len(requests) == 1
    _, logs = tree
    assert any(level == "error" and "401" in message for level, message in logs)


def test_hallucinations_are_dropped_and_logged(tree, tmp_path):
    (text, _), _, _ = run_wrapper([{"json": {"text": "¡Gracias por ver el video!"}}], tmp_path)
    assert text == ""
    _, logs = tree
    assert any("descartada" in message for _, message in logs)


def test_empty_audio_returns_empty_without_calling_the_service(tree, tmp_path):
    async def go():
        async with FakeTranscriptionServer([]) as server:
            provider = make(server.url, tmp_path)
            result = await provider.speech_to_text([], "s", None)
            await provider.close()
            return result, server.requests

    result, requests = asyncio.run(go())
    assert result == ("", None) and requests == []
