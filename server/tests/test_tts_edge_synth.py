"""Tests de Edge TTS + efecto, con Edge simulado (sin red)."""

import asyncio
import io
import sys
from pathlib import Path

import numpy as np
import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import edge_tts  # noqa: E402

from clawdin.tts import edge_synth  # noqa: E402
from clawdin.tts.edge_synth import (  # noqa: E402
    EdgeTTSError,
    WavCache,
    decode_audio,
    decode_wav,
    encode_wav,
    fetch_edge_audio,
    synthesize_robot,
    synthesize_robot_wav,
    trim_silence,
)
from clawdin.tts.robot_voice import get_preset  # noqa: E402

SR = 24000


def edge_like_pcm(seconds=0.9, lead=0.15, tail=0.8, f0=150.0):
    """Como lo que devuelve Edge: ~150 ms de silencio, voz y ~800 ms de silencio."""
    n = int(SR * seconds)
    t = np.arange(n) / SR
    voiced = sum((0.7 ** k) * np.sin(2 * np.pi * k * f0 * t) for k in range(1, 12))
    envelope = np.clip(np.sin(2 * np.pi * 3.0 * t), 0.0, None) ** 0.5
    x = 0.5 * voiced / np.abs(voiced).max() * envelope
    return np.concatenate([np.zeros(int(SR * lead)), x, np.zeros(int(SR * tail))]).astype(np.float32)


def mp3_bytes(pcm):
    from pedalboard.io import AudioFile

    buffer = io.BytesIO()
    with AudioFile(buffer, "w", SR, 1, format="mp3") as handle:
        handle.write(pcm.reshape(1, -1))
    return buffer.getvalue()


@pytest.fixture(scope="module")
def edge_mp3():
    return mp3_bytes(edge_like_pcm())


@pytest.fixture
def fake_edge(monkeypatch, edge_mp3):
    calls = []

    class FakeCommunicate:
        def __init__(self, text, voice="", **kwargs):
            calls.append({"text": text, "voice": voice, **kwargs})
            self.audio = FakeCommunicate.audio

        async def stream(self):
            yield {"type": "SentenceBoundary", "offset": 0, "text": "x"}
            for start in range(0, len(self.audio), 4096):
                yield {"type": "audio", "data": self.audio[start:start + 4096]}

    FakeCommunicate.audio = edge_mp3
    FakeCommunicate.calls = calls
    monkeypatch.setattr(edge_tts, "Communicate", FakeCommunicate)
    return FakeCommunicate


def test_fetch_collects_only_audio_chunks(fake_edge, edge_mp3):
    data = asyncio.run(fetch_edge_audio("Hola.", "es-AR-TomasNeural", rate="+5%", pitch="+0Hz"))
    assert data == edge_mp3
    call = fake_edge.calls[0]
    assert (call["voice"], call["rate"], call["pitch"]) == ("es-AR-TomasNeural", "+5%", "+0Hz")
    assert "proxy" not in call


def test_fetch_without_audio_raises(fake_edge):
    fake_edge.audio = b""
    with pytest.raises(EdgeTTSError):
        asyncio.run(fetch_edge_audio("Hola.", "es-AR-TomasNeural"))


def test_fetch_honours_timeout(monkeypatch):
    class SlowCommunicate:
        def __init__(self, *args, **kwargs):
            pass

        async def stream(self):
            await asyncio.sleep(5)
            yield {"type": "audio", "data": b"x"}

    monkeypatch.setattr(edge_tts, "Communicate", SlowCommunicate)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(fetch_edge_audio("Hola.", "es-AR-TomasNeural", timeout=0.05))


def test_decode_mp3_and_wav(edge_mp3):
    pcm, sample_rate = decode_audio(edge_mp3)
    assert sample_rate == SR
    assert pcm.ndim == 1 and pcm.dtype == np.float32
    assert abs(pcm.size / SR - edge_like_pcm().size / SR) < 0.1
    wav_pcm, wav_rate = decode_audio(encode_wav(pcm, sample_rate))
    assert wav_rate == SR
    assert np.allclose(wav_pcm, np.clip(pcm, -1, 1), atol=1.0 / 16000)


def test_wav_is_16_bit_mono_and_round_trips():
    x = np.linspace(-1.2, 1.2, 1000).astype(np.float32)
    data = encode_wav(x, 16000)
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    y, sample_rate = decode_wav(data)
    assert sample_rate == 16000 and y.size == 1000
    assert np.abs(y).max() <= 1.0
    assert np.allclose(y, np.clip(x, -1, 1), atol=1e-4)


def test_trim_silence_keeps_requested_margins():
    x = edge_like_pcm(seconds=0.5, lead=0.5, tail=1.0)
    trimmed = trim_silence(x, SR, lead_ms=50, tail_ms=200)
    assert 0.5 + 0.2 <= trimmed.size / SR <= 0.5 + 0.05 + 0.2 + 0.01
    loud = np.flatnonzero(np.abs(trimmed) > 0.005)
    assert abs(loud[0] / SR - 0.05) < 0.01
    assert abs((trimmed.size - 1 - loud[-1]) / SR - 0.2) < 0.01


def test_trim_silence_pads_when_tail_is_short():
    x = edge_like_pcm(seconds=0.5, lead=0.0, tail=0.0)
    trimmed = trim_silence(x, SR, lead_ms=50, tail_ms=200)
    last_loud = np.flatnonzero(np.abs(trimmed) > 0.005)[-1]
    assert (trimmed.size - 1 - last_loud) / SR >= 0.19
    assert np.all(trimmed[-int(0.15 * SR):] == 0.0)


def test_trim_silence_of_pure_silence_is_short():
    trimmed = trim_silence(np.zeros(SR * 2, dtype=np.float32), SR, 50, 200)
    assert trimmed.size <= int(0.25 * SR) + 1
    assert np.all(trimmed == 0)


def test_synthesize_robot_uses_preset_voice_and_trims(fake_edge):
    pcm, sample_rate = asyncio.run(synthesize_robot("¡Hola! Soy Clawdin.", "B"))
    preset = get_preset("B")
    call = fake_edge.calls[0]
    assert call["text"] == "¡Hola! Soy Clawdin."
    assert (call["voice"], call["rate"], call["pitch"]) == (preset.voice, preset.rate, preset.tts_pitch)
    assert sample_rate == SR
    # 0.9 s de voz + 50 ms antes + 200 ms despues (el silencio de Edge se recorta)
    assert 0.9 < pcm.size / SR < 1.3
    assert pcm[0] == 0.0 and pcm[-1] == 0.0
    assert np.abs(pcm).max() <= preset.ceiling + 1e-6


def test_synthesize_without_trim_keeps_edge_length(fake_edge, edge_mp3):
    pcm, _ = asyncio.run(synthesize_robot("Hola.", "wall_e_3", trim=False))
    decoded, _ = decode_audio(edge_mp3)
    assert pcm.size == decoded.size


def test_synthesize_robot_wav_is_deterministic(fake_edge):
    first = asyncio.run(synthesize_robot_wav("Hola.", "wall_e_3"))
    second = asyncio.run(synthesize_robot_wav("Hola.", "wall_e_3"))
    assert first == second
    assert first[:4] == b"RIFF"


def test_synthesize_passes_proxy(fake_edge):
    asyncio.run(synthesize_robot("Hola.", "wall_e_3", proxy="http://proxy:8080"))
    assert fake_edge.calls[0]["proxy"] == "http://proxy:8080"


def test_wav_cache_is_lru():
    cache = WavCache(max_items=2)
    cache.put("a", b"1")
    cache.put("b", b"2")
    assert cache.get("a") == b"1"  # "a" pasa a ser el mas reciente
    cache.put("c", b"3")
    assert cache.get("b") is None
    assert cache.get("a") == b"1" and cache.get("c") == b"3"
    assert len(cache) == 2
    disabled = WavCache(max_items=0)
    disabled.put("a", b"1")
    assert disabled.get("a") is None


def test_module_has_no_xiaozhi_dependency():
    assert "core.providers.tts.base" not in edge_synth.__dict__.values()
    source = Path(edge_synth.__file__).read_text(encoding="utf-8")
    assert "from core" not in source and "import core" not in source
