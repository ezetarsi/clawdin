"""Tests del proveedor para xiaozhi-esp32-server, con Edge simulado (sin red).

Usa la clase base real (``core/providers/tts/base.py`` de third_party) y el
cargador real (``core.utils.tts.create_instance``). Solo se reemplazan los
modulos de plomeria que necesitan dependencias que no estan en el venv
(loguru, opuslib_next, pydub, requests): logger, envio de audio, reportes,
codificador Opus y util.
"""

import asyncio
import importlib
import io
import os
import shutil
import sys
import types
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import edge_tts  # noqa: E402
from xiaozhi_env import short_dir  # noqa: E402

XIAOZHI_DIR = Path(
    os.environ.get(
        "XIAOZHI_SERVER_DIR",
        SERVER_DIR.parent / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server",
    )
)
SHIM = SERVER_DIR / "clawdin" / "tts" / "server_plugin" / "clawdin_robot.py"
SR = 24000

pytestmark = pytest.mark.skipif(
    not (XIAOZHI_DIR / "core" / "providers" / "tts" / "base.py").exists(),
    reason="no esta el codigo de xiaozhi-esp32-server en third_party",
)


class _Log:
    def bind(self, **_):
        return self

    def _noop(self, *args, **kwargs):
        pass

    debug = info = warning = error = _noop


def _stub_modules(util_calls):
    logger_mod = types.ModuleType("config.logger")
    logger_mod.setup_logging = lambda: _Log()

    report_mod = types.ModuleType("core.handle.reportHandle")
    report_mod.enqueue_tts_report = lambda *args, **kwargs: None

    send_mod = types.ModuleType("core.handle.sendAudioHandle")

    async def sendAudioMessage(*args, **kwargs):
        return None

    send_mod.sendAudioMessage = sendAudioMessage

    opus_mod = types.ModuleType("core.utils.opus_encoder_utils")

    class OpusEncoderUtils:
        def __init__(self, *args, **kwargs):
            pass

    opus_mod.OpusEncoderUtils = OpusEncoderUtils

    util_mod = types.ModuleType("core.utils.util")

    def audio_bytes_to_data_stream(audio_bytes, file_type, is_opus, callback,
                                   sample_rate=16000, opus_encoder=None):
        # Lo mismo que hace el servidor con un WAV (pydub lo lee sin ffmpeg):
        # leer PCM 16 bits y mandarlo en cuadros de 60 ms.
        util_calls.append({"bytes": audio_bytes, "file_type": file_type, "is_opus": is_opus,
                           "sample_rate": sample_rate, "opus_encoder": opus_encoder})
        assert file_type == "wav"
        with wave.open(io.BytesIO(audio_bytes), "rb") as wav_file:
            frames = wav_file.readframes(wav_file.getnframes())
        frame_bytes = int(sample_rate * 0.06) * 2
        for start in range(0, len(frames), frame_bytes):
            callback(frames[start:start + frame_bytes])

    def audio_to_data_stream(path, is_opus=True, callback=None, sample_rate=16000, opus_encoder=None):
        util_calls.append({"path": path, "is_opus": is_opus})

    util_mod.audio_bytes_to_data_stream = audio_bytes_to_data_stream
    util_mod.audio_to_data_stream = audio_to_data_stream

    return {
        "config.logger": logger_mod,
        "core.handle.reportHandle": report_mod,
        "core.handle.sendAudioHandle": send_mod,
        "core.utils.opus_encoder_utils": opus_mod,
        "core.utils.util": util_mod,
    }


@pytest.fixture(scope="module")
def xz():
    """Carga la base real del servidor y nuestro proveedor; al final deja sys.modules como estaba."""
    saved_path = list(sys.path)
    saved_modules = dict(sys.modules)
    util_calls = []
    sys.path.insert(0, str(XIAOZHI_DIR))
    sys.modules.update(_stub_modules(util_calls))
    try:
        base = importlib.import_module("core.providers.tts.base")
        dto = importlib.import_module("core.providers.tts.dto.dto")
        loader = importlib.import_module("core.utils.tts")
        provider = importlib.import_module("clawdin.tts.provider")
        yield SimpleNamespace(base=base, dto=dto, loader=loader, provider=provider,
                              util_calls=util_calls)
    finally:
        sys.path[:] = saved_path
        # Sólo se descarga lo que depende del server (core, config, clawdin, stubs).
        # Las librerías de terceros (pedalboard, numpy...) quedan: una extensión en C
        # que se saca de sys.modules no se puede volver a importar bien en el mismo
        # proceso, y rompía a los tests que corrían después.
        for name in list(sys.modules):
            if name not in saved_modules and name.split(".")[0] in ("core", "config", "clawdin"):
                del sys.modules[name]
        sys.modules.update(saved_modules)


def edge_like_mp3(seconds=0.9, f0=150.0):
    from pedalboard.io import AudioFile

    n = int(SR * seconds)
    t = np.arange(n) / SR
    voiced = sum((0.7 ** k) * np.sin(2 * np.pi * k * f0 * t) for k in range(1, 12))
    envelope = np.clip(np.sin(2 * np.pi * 3.0 * t), 0.0, None) ** 0.5
    x = 0.5 * voiced / np.abs(voiced).max() * envelope
    x = np.concatenate([np.zeros(int(SR * 0.15)), x, np.zeros(int(SR * 0.8))]).astype(np.float32)
    buffer = io.BytesIO()
    with AudioFile(buffer, "w", SR, 1, format="mp3") as handle:
        handle.write(x.reshape(1, -1))
    return buffer.getvalue()


@pytest.fixture(scope="module")
def mp3():
    return edge_like_mp3()


@pytest.fixture
def fake_edge(monkeypatch, mp3, xz):
    calls = []

    class FakeCommunicate:
        audio = mp3

        def __init__(self, text, voice="", **kwargs):
            calls.append({"text": text, "voice": voice, **kwargs})

        async def stream(self):
            for start in range(0, len(self.audio), 2048):
                yield {"type": "audio", "data": self.audio[start:start + 2048]}

    FakeCommunicate.calls = calls
    monkeypatch.setattr(edge_tts, "Communicate", FakeCommunicate)
    monkeypatch.delenv("CLAWDIN_TTS_PRESET", raising=False)
    xz.provider._SHARED_CACHE.clear()
    xz.util_calls.clear()
    yield FakeCommunicate
    xz.provider._SHARED_CACHE.clear()


def make(xz, tmp_path, delete_audio_file=True, **config):
    config.setdefault("type", "clawdin_robot")
    config.setdefault("output_dir", str(short_dir(tmp_path, 120)) + os.sep)
    return xz.provider.TTSProvider(config, delete_audio_file)


def read_wav(data):
    with wave.open(io.BytesIO(data), "rb") as wav_file:
        params = (wav_file.getnchannels(), wav_file.getsampwidth(), wav_file.getframerate())
        frames = wav_file.readframes(wav_file.getnframes())
    return params, np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


# --- clase y configuracion -----------------------------------------------------


def test_is_a_real_xiaozhi_tts_provider(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path)
    assert isinstance(tts, xz.base.TTSProviderBase)
    assert xz.provider.TTSProvider is xz.provider.ClawdinRobotTTSProvider
    assert tts.interface_type == xz.dto.InterfaceType.NON_STREAM
    assert tts.audio_file_type == "wav"
    assert tts.preset.name == "timido_tomas"
    assert (tts.voice, tts.edge_rate, tts.edge_pitch) == ("es-AR-TomasNeural", "-10%", "+15Hz")


def test_preset_from_config_by_letter(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, preset="B")
    assert tts.preset.name == "bebe_robot_tomas"
    asyncio.run(tts.text_to_speak("Hola.", None))
    call = fake_edge.calls[0]
    assert (call["voice"], call["rate"], call["pitch"]) == ("es-AR-TomasNeural", "-5%", "+30Hz")


def test_env_var_wins_over_config(xz, fake_edge, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWDIN_TTS_PRESET", "pompita_elena")
    assert make(xz, tmp_path, preset="B").preset.name == "pompita_elena"


def test_config_overrides(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, preset="wall_e_3", voice="es-UY-MateoNeural", rate=12, pitch="-5",
               preset_overrides={"ring_mix": 0.1, "pitch_semitones": 8})
    assert (tts.preset.voice, tts.preset.rate, tts.preset.tts_pitch) == ("es-UY-MateoNeural", "+12%", "-5Hz")
    assert (tts.preset.ring_mix, tts.preset.pitch_semitones) == (0.1, 8)
    asyncio.run(tts.text_to_speak("Hola.", None))
    assert fake_edge.calls[0]["voice"] == "es-UY-MateoNeural"


def test_private_voice_wins_like_edge_py(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, voice="es-AR-TomasNeural", private_voice="es-AR-ElenaNeural")
    assert tts.voice == "es-AR-ElenaNeural"


@pytest.mark.parametrize("config", [{"preset": "dalek"}, {"rate": "rapido"},
                                    {"preset_overrides": {"ring_mix": 3}},
                                    {"preset_overrides": {"robotness": 1}}])
def test_bad_config_fails_at_startup(xz, fake_edge, tmp_path, config):
    with pytest.raises(ValueError):
        make(xz, tmp_path, **config)


# --- audio ---------------------------------------------------------------------


def test_text_to_speak_returns_wav_bytes(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path)
    data = asyncio.run(tts.text_to_speak("¡Hola! Soy Clawdin.", None))
    assert isinstance(data, bytes)
    params, pcm = read_wav(data)
    assert params == (1, 2, SR)
    assert 0.9 < pcm.size / SR < 1.3  # silencios de Edge recortados
    assert pcm[0] == 0.0 and pcm[-1] == 0.0
    assert np.abs(pcm).max() <= 0.89 + 1e-3
    assert fake_edge.calls[0]["text"] == "¡Hola! Soy Clawdin."


def test_text_to_speak_writes_file_when_asked(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, delete_audio_file=False)
    target = tmp_path / "sub" / "frase.wav"
    assert asyncio.run(tts.text_to_speak("Hola.", str(target))) is None
    params, _ = read_wav(target.read_bytes())
    assert params == (1, 2, SR)
    assert not (tmp_path / "sub" / "frase.wav.part").exists()


def test_repeated_phrases_come_from_cache(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path)
    first = asyncio.run(tts.text_to_speak("¡Chau!", None))
    second = asyncio.run(make(xz, tmp_path).text_to_speak("¡Chau!", None))
    assert first == second
    assert len(fake_edge.calls) == 1


def test_cache_can_be_disabled(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, cache_size=0)
    asyncio.run(tts.text_to_speak("¡Chau!", None))
    asyncio.run(tts.text_to_speak("¡Chau!", None))
    assert len(fake_edge.calls) == 2


def test_punctuation_only_gives_short_silence_without_calling_edge(xz, fake_edge, tmp_path):
    data = asyncio.run(make(xz, tmp_path).text_to_speak("...", None))
    params, pcm = read_wav(data)
    assert params == (1, 2, SR) and pcm.size > 0 and not pcm.any()
    assert fake_edge.calls == []


def test_trim_silence_can_be_disabled(xz, fake_edge, tmp_path):
    data = asyncio.run(make(xz, tmp_path, trim_silence=False).text_to_speak("Hola.", None))
    _, pcm = read_wav(data)
    assert pcm.size / SR > 1.7  # 0.15 + 0.9 + 0.8 s, como lo manda Edge


@pytest.mark.parametrize(
    "text, expected",
    [
        ("¡Hola", "¡Hola!"),
        ("¿Querés que te ayude", "¿Querés que te ayude?"),
        ("¿Querés que te ayude?", "¿Querés que te ayude?"),
        ("¡Hola! Soy Clawdin", "¡Hola! Soy Clawdin"),
        ("Son las tres", "Son las tres"),
        ("¡¿En serio ", "¡¿En serio!?"),
    ],
)
def test_restore_spanish_marks(xz, text, expected):
    assert xz.provider.restore_spanish_marks(text) == expected


def test_base_sentence_splitter_output_gets_its_exclamation_back(xz, fake_edge, tmp_path):
    # Camino real del servidor: la base corta la primera frase y le saca el "!".
    tts = make(xz, tmp_path, delete_audio_file=True)
    tts.conn = SimpleNamespace(sample_rate=24000)
    tts.opus_encoder = object()
    tts.tts_text_buff = ["¡Hola! Soy Clawdin, tu cangrejito."]
    tts.is_first_sentence = True
    segment = tts._get_segment_text()
    assert segment == "¡Hola"
    tts.to_tts_stream(segment, opus_handler=lambda frame: None)
    assert fake_edge.calls[0]["text"] == "¡Hola!"


# --- integracion con la base real -------------------------------------------------


def test_base_to_tts_in_memory_mode_decodes_our_wav(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, delete_audio_file=True)
    tts.conn = SimpleNamespace(sample_rate=16000)
    frames = tts.to_tts("¡Hola! Soy **Clawdin**.")
    assert frames, "la base no devolvió audio"
    assert xz.util_calls[-1]["file_type"] == "wav"
    assert fake_edge.calls[0]["text"] == "¡Hola! Soy Clawdin."  # la base limpio el markdown


def test_base_to_tts_file_mode_returns_existing_wav(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, delete_audio_file=False)
    path = tts.to_tts("Hola.")
    assert path.endswith(".wav") and os.path.exists(path)
    params, _ = read_wav(Path(path).read_bytes())
    assert params == (1, 2, SR)


def test_base_streaming_path_queues_first_sentence_and_audio(xz, fake_edge, tmp_path):
    tts = make(xz, tmp_path, delete_audio_file=True)
    tts.conn = SimpleNamespace(sample_rate=24000)
    tts.opus_encoder = object()
    received = []
    tts.to_tts_stream("¿Querés que te ayude?", opus_handler=received.append)
    sentence_type, _, text, _ = tts.tts_audio_queue.get_nowait()
    assert sentence_type == xz.dto.SentenceType.FIRST
    assert text == "¿Querés que te ayude?"
    assert received
    call = xz.util_calls[-1]
    assert call["file_type"] == "wav" and call["opus_encoder"] is tts.opus_encoder


def test_edge_failure_is_retried_by_the_base_and_gives_up(xz, fake_edge, tmp_path):
    fake_edge.audio = b""
    tts = make(xz, tmp_path, delete_audio_file=True)
    tts.conn = SimpleNamespace(sample_rate=16000)
    assert tts.to_tts("Hola.") is None
    assert len(fake_edge.calls) == 5


def test_text_to_speak_error_is_explicit(xz, fake_edge, tmp_path):
    fake_edge.audio = b""
    with pytest.raises(Exception, match="Clawdin TTS falló"):
        asyncio.run(make(xz, tmp_path).text_to_speak("Hola.", None))


# --- cargador real del servidor ----------------------------------------------------


def test_real_loader_finds_the_bridge_file(xz, fake_edge, tmp_path, monkeypatch):
    # Simula haber copiado el puente en core/providers/tts/ del servidor.
    server_root = tmp_path / "xiaozhi"
    target_dir = server_root / "core" / "providers" / "tts"
    target_dir.mkdir(parents=True)
    shutil.copy(SHIM, target_dir / "clawdin_robot.py")
    monkeypatch.chdir(server_root)
    monkeypatch.syspath_prepend(str(server_root))

    config = {"type": "clawdin_robot", "preset": "H", "output_dir": str(tmp_path) + os.sep}
    tts = xz.loader.create_instance("clawdin_robot", config, True)
    assert isinstance(tts, xz.provider.ClawdinRobotTTSProvider)
    assert isinstance(tts, xz.base.TTSProviderBase)
    assert tts.preset.name == "pompita_elena"
    assert sys.modules["core.providers.tts.clawdin_robot"].__file__.startswith(str(server_root))


def test_loader_rejects_type_without_file(xz, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError):
        xz.loader.create_instance("clawdin_robot", {}, True)
