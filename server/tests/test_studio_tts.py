"""La voz elegida en Clawdin Studio llega al TTS del servidor de voz sin reiniciarlo.

Usa la clase base real de xiaozhi-server (third_party) con los stubs de
``xiaozhi_env`` y Edge simulado. La elección se hace por la API del Studio y
el mismo proveedor (una conexión ya abierta) la aplica desde la frase siguiente.
"""

import asyncio
import importlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, have_xiaozhi, short_dir, xiaozhi_modules  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

import edge_tts  # noqa: E402

from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.settings_store import SettingsStore  # noqa: E402

pytestmark = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")

B = ("es-AR-TomasNeural", "-5%", "+30Hz")  # bebe_robot_tomas
H = ("es-AR-ElenaNeural", "+0%", "+20Hz")  # pompita_elena
I = ("es-UY-ValentinaNeural", "+3%", "+25Hz")  # juguete_valentina_uy


@pytest.fixture
def tts(tmp_path, monkeypatch):
    settings = tmp_path / "data" / "studio" / "settings.json"
    monkeypatch.setenv("STUDIO_SETTINGS_FILE", str(settings))
    monkeypatch.delenv("STUDIO_DATA_DIR", raising=False)
    monkeypatch.delenv("CLAWDIN_TTS_PRESET", raising=False)
    fake = T.fake_edge_communicate(T.edge_like_mp3())
    monkeypatch.setattr(edge_tts, "Communicate", fake)
    log = []
    with xiaozhi_modules(log_sink=log):
        provider = importlib.import_module("clawdin.tts.provider")
        provider._SHARED_CACHE.clear()
        yield SimpleNamespace(provider=provider, fake=fake, settings=settings, log=log)
        provider._SHARED_CACHE.clear()


def make(tts, tmp_path, **config):
    config.setdefault("type", "clawdin_robot")
    config.setdefault("output_dir", str(short_dir(tmp_path, 120)) + os.sep)
    return tts.provider.TTSProvider(config, True)


def last_voice(tts):
    call = tts.fake.calls[-1]
    return call["voice"], call["rate"], call["pitch"]


def choose_in_studio(tmp_path, settings_file, voice):
    async def go():
        config = T.make_config(tmp_path, settings_file=settings_file)
        async with T.studio_client(config) as client:
            response = await client.put("/api/settings", json={"voice_preset": voice}, headers=T.auth())
            assert response.status == 200, await response.text()

    asyncio.run(go())


def test_voice_chosen_in_the_studio_applies_to_the_next_sentence(tts, tmp_path):
    engine = make(tts, tmp_path, preset="B")  # una conexión ya abierta, con la voz de la config
    assert engine.preset.name == "bebe_robot_tomas"
    asyncio.run(engine.text_to_speak("¡Chau!", None))
    assert last_voice(tts) == B

    choose_in_studio(tmp_path, tts.settings, "H")
    asyncio.run(engine.text_to_speak("¡Chau!", None))
    assert last_voice(tts) == H  # la misma frase no sale del cache con la voz vieja
    assert len(tts.fake.calls) == 2
    assert (engine.preset.name, engine.voice, engine.edge_rate, engine.edge_pitch) == ("pompita_elena", *H)
    assert any("pompita_elena" in message for _, message in tts.log)

    # null en el Studio: vuelve a la voz de la config (y esa frase ya estaba en el cache).
    choose_in_studio(tmp_path, tts.settings, None)
    asyncio.run(engine.text_to_speak("¡Chau!", None))
    assert engine.preset.name == "bebe_robot_tomas" and len(tts.fake.calls) == 2
    asyncio.run(engine.text_to_speak("Otra frase.", None))
    assert last_voice(tts) == B


def test_studio_voice_beats_the_env_var_and_new_connections_start_with_it(tts, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAWDIN_TTS_PRESET", "C")
    asyncio.run(SettingsStore(tts.settings, environ={}).update({"voice_preset": "I"}))
    engine = make(tts, tmp_path, preset="B")
    assert engine.preset.name == "juguete_valentina_uy"
    asyncio.run(engine.text_to_speak("Hola.", None))
    assert last_voice(tts) == I


def test_broken_or_unknown_studio_voice_falls_back_to_the_config(tts, tmp_path):
    tts.settings.parent.mkdir(parents=True)
    tts.settings.write_text('{"voice_preset": "dalek"}', encoding="utf-8")
    engine = make(tts, tmp_path, preset="B")
    asyncio.run(engine.text_to_speak("Uno.", None))
    asyncio.run(engine.text_to_speak("Dos.", None))
    assert last_voice(tts) == B
    warnings = [m for level, m in tts.log if level == "warning" and "dalek" in m]
    assert len(warnings) == 1  # avisa una vez, no en cada frase

    tts.settings.write_text("{roto", encoding="utf-8")
    asyncio.run(engine.text_to_speak("Tres.", None))
    assert last_voice(tts) == B


def test_config_overrides_still_apply_on_top_of_the_studio_voice(tts, tmp_path):
    engine = make(tts, tmp_path, preset="B", voice="es-UY-MateoNeural")
    choose_in_studio(tmp_path, tts.settings, "H")
    asyncio.run(engine.text_to_speak("Hola.", None))
    assert last_voice(tts) == ("es-UY-MateoNeural", "+0%", "+20Hz")
    assert engine.preset.pitch_semitones == 4  # el efecto de pompita_elena


def test_without_studio_settings_nothing_changes(tts, tmp_path):
    engine = make(tts, tmp_path)
    assert engine.preset.name == "timido_tomas"
    asyncio.run(engine.text_to_speak("Hola.", None))
    assert last_voice(tts) == ("es-AR-TomasNeural", "-10%", "+15Hz")
