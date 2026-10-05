"""Voces en Clawdin Studio: catálogo, muestras grabadas y muestras generadas con el efecto (sin red)."""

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

from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.voices import FAILURE_COOLDOWN_SECONDS, SAMPLE_TEXT  # noqa: E402
from clawdin.tts.render_samples import split_sentences  # noqa: E402
from clawdin.tts.robot_voice import PRESETS, list_presets  # noqa: E402

BUNDLED = SERVER_DIR.parent / "design" / "voz" / "muestras_preset"


class Clock:
    def __init__(self):
        self.now = 50.0

    def __call__(self):
        return self.now


def run(coro):
    return asyncio.run(coro)


async def voices(client):
    response = await client.get("/api/voices", headers=T.auth())
    assert response.status == 200
    return await response.json()


def mp3_seconds(data: bytes) -> float:
    from pedalboard.io import AudioFile

    with AudioFile(io.BytesIO(data)) as handle:
        return handle.frames / handle.samplerate


def test_catalog_lists_every_preset_and_marks_the_active_one(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            listed = await voices(client)
            assert [v["id"] for v in listed] == list_presets()
            for voice in listed:
                assert voice["label"] and voice["description"]
                assert voice["sample_url"] == f"/files/voices/{voice['id']}.mp3"
                assert voice["edge_voice"] == PRESETS[voice["id"]].voice
            assert [v["id"] for v in listed if v["is_active"]] == ["timido_tomas"]
            assert [v["id"] for v in listed if v["is_default"]] == ["timido_tomas"]

            await client.put("/api/settings", json={"voice_preset": "G"}, headers=T.auth())
            listed = await voices(client)
            assert [v["id"] for v in listed if v["is_active"]] == ["chiquitin_tomas"]
            assert [v["id"] for v in listed if v["is_default"]] == ["timido_tomas"]

    run(go())


@pytest.mark.skipif(not BUNDLED.is_dir(), reason="no están las muestras de design/voz")
def test_bundled_samples_are_served_without_rendering(tmp_path):
    calls = []

    async def renderer(voice_id, text):
        calls.append(voice_id)
        return b"no"

    async def go():
        async with T.studio_client(T.make_config(tmp_path, samples_dir=BUNDLED), voice_renderer=renderer) as client:
            for voice in await voices(client):
                response = await client.get(voice["sample_url"])  # sin token: lo pide un <audio>
                assert response.status == 200, voice["id"]
                assert response.headers["Content-Type"] == "audio/mpeg"
                body = await response.read()
                tag = PRESETS[voice["id"]].tag
                assert body == (BUNDLED / f"{tag}_{voice['id']}.mp3").read_bytes()
        assert calls == []

    run(go())


def test_missing_sample_is_rendered_with_the_robot_effect_and_cached(tmp_path, monkeypatch):
    fake = T.fake_edge_communicate(T.edge_like_mp3())
    monkeypatch.setattr(edge_tts, "Communicate", fake)

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            response = await client.get("/files/voices/bebe_robot_tomas.mp3")
            assert response.status == 200
            body = await response.read()
            # Una frase por pedido a Edge, con la voz, velocidad y tono del preset, como el server.
            sentences = split_sentences(SAMPLE_TEXT)
            assert [call["text"] for call in fake.calls] == sentences
            assert {(c["voice"], c["rate"], c["pitch"]) for c in fake.calls} == {("es-AR-TomasNeural", "-5%", "+30Hz")}
            # Cuatro frases de ~0,9 s con el silencio de Edge recortado (no los 1,85 s crudos).
            assert 3.0 < mp3_seconds(body) < 6.0
            cached = list((tmp_path / "data" / "studio" / "voices").glob("bebe_robot_tomas-*.mp3"))
            assert len(cached) == 1 and cached[0].read_bytes() == body

            # La segunda vez sale del cache, sin Edge.
            calls_before = len(fake.calls)
            response = await client.get("/files/voices/bebe_robot_tomas.mp3")
            assert await response.read() == body and len(fake.calls) == calls_before

    run(go())


def test_concurrent_requests_render_once(tmp_path):
    started = []

    async def go():
        gate = asyncio.Event()  # se crea dentro del loop del test

        async def renderer(voice_id, text):
            started.append(voice_id)
            await gate.wait()
            return T.edge_like_mp3(seconds=0.3)

        async with T.studio_client(T.make_config(tmp_path), voice_renderer=renderer) as client:
            tasks = [asyncio.ensure_future(client.get("/files/voices/wall_e_3.mp3")) for _ in range(5)]
            await asyncio.sleep(0.2)
            gate.set()
            responses = await asyncio.gather(*tasks)
            bodies = {await r.read() for r in responses}
            assert all(r.status == 200 for r in responses) and len(bodies) == 1
        assert started == ["wall_e_3"]

    run(go())


def test_render_failure_gives_503_and_waits_before_retrying(tmp_path):
    clock = Clock()
    calls = []

    async def renderer(voice_id, text):
        calls.append(voice_id)
        if len(calls) == 1:
            raise RuntimeError("sin internet")
        return T.edge_like_mp3(seconds=0.3)

    async def go():
        async with T.studio_client(T.make_config(tmp_path), voice_renderer=renderer, clock=clock) as client:
            response = await client.get("/files/voices/pompita_elena.mp3")
            assert response.status == 503 and response.headers["Retry-After"] == "60"
            assert "internet" in (await response.json())["error"]
            response = await client.get("/files/voices/pompita_elena.mp3")
            assert response.status == 503 and len(calls) == 1  # no reintenta enseguida
            clock.now += FAILURE_COOLDOWN_SECONDS + 1
            response = await client.get("/files/voices/pompita_elena.mp3")
            assert response.status == 200 and len(calls) == 2

    run(go())


@pytest.mark.parametrize("name", [
    "dalek.mp3", "WALL_E_3.mp3", "wall_e_3.wav", "wall_e_3", "0_wall_e_3.mp3", "..%2fwall_e_3.mp3", "wall_e_3.mp3.mp3",
])
def test_unknown_samples_are_404_and_never_rendered(tmp_path, name):
    calls = []

    async def renderer(voice_id, text):
        calls.append(voice_id)
        return b"x"

    async def go():
        async with T.studio_client(T.make_config(tmp_path), voice_renderer=renderer) as client:
            response = await client.get(f"/files/voices/{name}")
            assert response.status == 404
        assert calls == []

    run(go())


def _decode(data: bytes):
    from pedalboard.io import AudioFile

    with AudioFile(io.BytesIO(data)) as handle:
        return handle.read(handle.frames).mean(axis=0), handle.samplerate


def _band(audio, sample_rate, freq, width=8.0):
    """Pico del espectro cerca de ``freq``, relativo al pico de todo el espectro."""
    spectrum = np.abs(np.fft.rfft(audio * np.hanning(len(audio))))
    freqs = np.fft.rfftfreq(len(audio), 1.0 / sample_rate)
    return float(spectrum[(freqs > freq - width) & (freqs < freq + width)].max() / spectrum.max())


@pytest.mark.parametrize("voice_id", ["wall_e_3", "pompita_elena"])
def test_rendered_audio_really_went_through_the_effect(tmp_path, monkeypatch, voice_id):
    """La muestra no es el MP3 de Edge pegado: el efecto le sube el tono según el preset."""
    raw = T.edge_like_mp3(f0=150.0)
    monkeypatch.setattr(edge_tts, "Communicate", T.fake_edge_communicate(raw))

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            return await (await client.get(f"/files/voices/{voice_id}.mp3")).read()

    rendered, sample_rate = _decode(run(go()))
    original, _ = _decode(raw)
    shifted = 150.0 * 2 ** (PRESETS[voice_id].pitch_semitones / 12)
    assert _band(original, sample_rate, 150.0) == 1.0 and _band(original, sample_rate, shifted) < 0.05
    assert _band(rendered, sample_rate, 150.0) < 0.2
    assert max(_band(rendered, sample_rate, shifted), _band(rendered, sample_rate, 2 * shifted)) > 0.5
