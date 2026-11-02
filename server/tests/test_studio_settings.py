"""Ajustes de Clawdin Studio: ida y vuelta por la API, validación y escritura atómica."""

import asyncio
import json
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.settings_store import (  # noqa: E402
    SettingsStore,
    read_active_voice_preset,
    read_personality,
    read_settings,
    settings_path,
)


def run(coro):
    return asyncio.run(coro)


async def call(client, method, path, body=None, headers=None, **kwargs):
    if body is not None:
        kwargs["json"] = body
    response = await client.request(method, path, headers={**T.auth(), **(headers or {})}, **kwargs)
    return response.status, await response.json()


def settings_file(tmp_path):
    return tmp_path / "data" / "studio" / "settings.json"


def test_round_trip(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await call(client, "GET", "/api/settings")
            assert status == 200
            assert data == {"voice_preset": "timido_tomas", "voice_preset_source": "default",
                            "default_voice_preset": "timido_tomas",
                            "personality": {"tone": "normal", "talk": "normal"}, "device_name": "Clawdin",
                            "updated_at": None}

            status, saved = await call(client, "PUT", "/api/settings", {"voice_preset": "G"})
            assert status == 200
            assert saved["voice_preset"] == "chiquitin_tomas"  # la letra se guarda con el nombre
            assert saved["voice_preset_source"] == "studio"
            assert saved["updated_at"].endswith("Z")

            status, again = await call(client, "GET", "/api/settings")
            assert again == saved
            on_disk = json.loads(settings_file(tmp_path).read_text(encoding="utf-8"))
            assert on_disk["voice_preset"] == "chiquitin_tomas" and on_disk["schema"] == 1

            # El Studio puede devolver el mismo objeto que recibió (con las claves de sólo lectura).
            status, echoed = await call(client, "PUT", "/api/settings", {**again, "voice_preset": "pompita_elena"})
            assert status == 200 and echoed["voice_preset"] == "pompita_elena"

            # null vuelve a la voz de la config.
            status, reset = await call(client, "PUT", "/api/settings", {"voice_preset": None})
            assert reset["voice_preset"] == "timido_tomas" and reset["voice_preset_source"] == "default"
            assert "voice_preset" not in json.loads(settings_file(tmp_path).read_text(encoding="utf-8"))

    run(go())


def test_personality_and_name_round_trip_and_keep_the_rest(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            await call(client, "PUT", "/api/settings", {"voice_preset": "G"})
            await call(client, "PUT", "/api/device", {"volume": 20})
            status, data = await call(client, "PUT", "/api/settings", {
                "personality": {"tone": "tierno", "talk": "poco"}, "device_name": "  Clawdin del escritorio ",
            })
            assert status == 200
            assert data["personality"] == {"tone": "tierno", "talk": "poco"}
            assert data["device_name"] == "Clawdin del escritorio"
            assert data["voice_preset"] == "chiquitin_tomas", "no se pierde la voz"
            on_disk = json.loads(settings_file(tmp_path).read_text(encoding="utf-8"))
            assert on_disk["device"]["volume"]["value"] == 20, "ni lo pendiente del aparato"
            assert read_personality(settings_file(tmp_path)) == {"tone": "tierno", "talk": "poco"}

            # La página de Voz devuelve el objeto entero: tiene que seguir andando.
            status, again = await call(client, "PUT", "/api/settings", {**data, "voice_preset": "B"})
            assert status == 200 and again["personality"] == data["personality"]

            status, data = await call(client, "PUT", "/api/settings", {"personality": None, "device_name": ""})
            assert data["personality"] == {"tone": "normal", "talk": "normal"} and data["device_name"] == "Clawdin"

    run(go())


def test_read_personality_without_a_file_is_the_usual_one(tmp_path):
    assert read_personality(tmp_path / "no-esta.json") == {"tone": "normal", "talk": "normal"}
    broken = tmp_path / "s.json"
    broken.write_text('{"personality": {"tone": "malvado", "talk": "mucho"}}', encoding="utf-8")
    assert read_personality(broken) == {"tone": "normal", "talk": "mucho"}


def test_default_comes_from_clawdin_tts_preset(tmp_path):
    async def go():
        environ = {"CLAWDIN_TTS_PRESET": "H"}
        async with T.studio_client(T.make_config(tmp_path), environ=environ) as client:
            status, data = await call(client, "GET", "/api/settings")
            assert data["voice_preset"] == "pompita_elena"
            assert data["voice_preset_source"] == "env"
            status, data = await call(client, "PUT", "/api/settings", {"voice_preset": "wall_e_3"})
            assert data["voice_preset"] == "wall_e_3" and data["voice_preset_source"] == "studio"
            assert data["default_voice_preset"] == "pompita_elena"

    run(go())


@pytest.mark.parametrize("body, status, fragment", [
    ({"voice_preset": "dalek"}, 400, "dalek"),
    ({"voice_preset": 3}, 400, "voice_preset"),
    ({"voice_preset": "x" * 100}, 400, "voice_preset"),
    ({"voz": "G"}, 400, "voz"),
    ({"voice_preset": "G", "wifi": {"ssid": "casa"}}, 400, "wifi"),
    ({"personality": {"tone": "malvado"}}, 400, "tono"),
    ({"personality": {"talk": "nada"}}, 400, "habla"),
    ({"personality": "tierno"}, 400, "personality"),
    ({"device_name": "x" * 41}, 400, "nombre"),
    ({"device_name": 7}, 400, "nombre"),
    (["G"], 400, "objeto"),
    ("G", 400, "objeto"),
])
def test_invalid_settings_are_rejected_and_nothing_changes(tmp_path, body, status, fragment):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            await call(client, "PUT", "/api/settings", {"voice_preset": "B"})
            before = settings_file(tmp_path).read_bytes()
            got, data = await call(client, "PUT", "/api/settings", body)
            assert got == status
            assert fragment in data["error"]
            assert settings_file(tmp_path).read_bytes() == before

    run(go())


def test_body_must_be_small_json(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await call(client, "PUT", "/api/settings", data=b"voice_preset=G",
                                      headers={"Content-Type": "application/x-www-form-urlencoded"})
            assert status == 415
            status, data = await call(client, "PUT", "/api/settings", data=b"{no es json",
                                      headers={"Content-Type": "application/json"})
            assert status == 400
            big = json.dumps({"voice_preset": "G", "relleno": "x" * 70_000}).encode()
            status, data = await call(client, "PUT", "/api/settings", data=big,
                                      headers={"Content-Type": "application/json"})
            assert status == 413
            huge = b'{"voice_preset": "' + b"x" * (2 * 1024 * 1024) + b'"}'
            response = await client.put("/api/settings", data=huge,
                                        headers={**T.auth(), "Content-Type": "application/json"})
            assert response.status == 413
            assert not settings_file(tmp_path).exists()

    run(go())


def test_writes_are_atomic_and_leave_no_temp_files(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            names = ["A", "B", "C", "D", "E", "F", "G", "H", "I", "0"] * 3
            results = await asyncio.gather(*(call(client, "PUT", "/api/settings", {"voice_preset": n}) for n in names))
            assert all(status == 200 for status, _ in results)
            folder = settings_file(tmp_path).parent
            assert sorted(p.name for p in folder.iterdir() if p.is_file()) == ["settings.json"]
            data = json.loads(settings_file(tmp_path).read_text(encoding="utf-8"))
            final = (await call(client, "GET", "/api/settings"))[1]["voice_preset"]
            assert data["voice_preset"] == final

    run(go())


def test_reader_sees_every_change_right_away(tmp_path):
    """El TTS lee en cada frase: dos cambios seguidos del mismo largo no se confunden con un cache."""
    path = tmp_path / "settings.json"
    store = SettingsStore(path, environ={})
    assert read_active_voice_preset(path) is None
    for name in ("bebe_robot_tomas", "cangrejito_tomas", "bebe_robot_tomas", "cangrejito_tomas"):
        asyncio.run(store.update({"voice_preset": name}))
        assert read_active_voice_preset(path) == name


@pytest.mark.parametrize("content", [
    b"", b"{roto", b"[]", b'"G"', b'{"voice_preset": 3}', b"\xff\xfe",
    b'{"voice_preset": "G"}' + b" " * 70_000,  # más de 64 KB: no se lee
], ids=["vacio", "roto", "lista", "texto", "numero", "binario", "gigante"])
def test_reader_ignores_broken_files(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_bytes(content)
    assert read_active_voice_preset(path) is None
    assert isinstance(read_settings(path), dict)


def test_settings_path_precedence(tmp_path):
    assert settings_path({}) == Path("data") / "studio" / "settings.json"
    assert settings_path({"STUDIO_DATA_DIR": str(tmp_path)}) == tmp_path / "settings.json"
    explicit = tmp_path / "otro.json"
    assert settings_path({"STUDIO_DATA_DIR": "x", "STUDIO_SETTINGS_FILE": str(explicit)}) == explicit


def test_stored_preset_that_no_longer_exists_falls_back(tmp_path):
    path = settings_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"voice_preset": "voz_que_se_borro"}), encoding="utf-8")

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await call(client, "GET", "/api/settings")
            assert status == 200
            assert data["voice_preset"] == "timido_tomas" and data["voice_preset_source"] == "default"

    run(go())
