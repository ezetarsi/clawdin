"""/api/device: lo que se pide para el aparato, lo que contó y las redes WiFi (sin contraseñas)."""

import asyncio
import json
import logging
import sys
from pathlib import Path

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.device_sync import state  # noqa: E402
from clawdin.studio_api import testing as T  # noqa: E402

PASSWORD = "secreto-del-wifi-123"


def run(coro):
    return asyncio.run(coro)


async def call(client, method, path, body=None, headers=None):
    kwargs = {"json": body} if body is not None else {}
    response = await client.request(method, path, headers={**T.auth(), **(headers or {})}, **kwargs)
    return response.status, await response.json()


def paths(tmp_path):
    return tmp_path / "data" / "studio" / "settings.json", tmp_path / "data" / "device" / "status.json"


def on_disk(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_status_file_sits_next_to_the_studio_data(tmp_path):
    config = T.make_config(tmp_path)
    assert config.device_status_file == (tmp_path / "data" / "device" / "status.json").resolve()
    from clawdin.studio_api.config import StudioConfig

    env = {"STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "s"), "STUDIO_DEVICE_STATUS_FILE": str(tmp_path / "x.json")}
    assert StudioConfig.from_env(env).device_status_file == (tmp_path / "x.json").resolve()


def test_never_connected(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "GET", "/api/device")
            assert status == 200
            assert view["last_seen"] is None and view["firmware_version"] is None and view["battery"] is None
            assert view["settings"] == {"volume": None, "brightness": None, "drama_mode": None, "night": None}
            assert view["pending"] == [] and view["wifi"]["saved"] is None and view["wifi"]["pending"] == []

    run(go())


def test_changes_wait_for_the_next_connection(tmp_path):
    settings_file, status_file = paths(tmp_path)

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "PUT", "/api/device", {
                "volume": 30, "brightness": 85, "drama_mode": True, "night": {"enabled": True, "start": 22, "end": 7},
            })
            assert status == 200
            assert view["pending"] == ["volume", "brightness", "drama_mode", "night"]
            assert view["settings"] == {"volume": 30, "brightness": 85, "drama_mode": True,
                                        "night": {"enabled": True, "start": 22, "end": 7}}
            saved = on_disk(settings_file)["device"]
            rev = saved["volume"]["rev"]
            assert saved["volume"] == {"value": 30, "rev": rev} and rev > 1_700_000_000_000

            # Clawdin se conecta y xiaozhi-server anota lo que aplicó.
            state.write_status(status_file, {
                "last_seen": "2026-11-02T12:00:00Z", "firmware_version": "1.4.0", "volume": 30, "brightness": 85,
                "drama_mode": True, "night": {"enabled": True, "start": 22, "end": 7},
                "battery": {"level": 80, "charging": False}, "timezone_offset": -3,
                "applied": {key: rev for key in ("volume", "brightness", "drama_mode", "night")},
                "errors": {}, "missing_tools": [],
            })
            status, view = await call(client, "GET", "/api/device")
            assert view["pending"] == []
            assert view["last_seen"] == "2026-11-02T12:00:00Z" and view["firmware_version"] == "1.4.0"
            assert view["battery"] == {"level": 80, "charging": False} and view["timezone_offset"] == -3

            # Un cambio nuevo tiene una revisión más alta aunque el reloj no avance.
            status, view = await call(client, "PUT", "/api/device", {"volume": 10})
            assert view["pending"] == ["volume"] and view["settings"]["volume"] == 10
            assert view["reported"]["volume"] == 30
            assert on_disk(settings_file)["device"]["volume"]["rev"] > rev

    run(go())


def test_bad_device_values_are_400(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            for body in ({"volume": 101}, {"brightness": "mucho"}, {"drama_mode": 1},
                         {"night": {"start": 25, "end": 8}}, {"color": "rojo"}):
                status, data = await call(client, "PUT", "/api/device", body)
                assert status == 400, body
                assert data["error"]

    run(go())


def test_reboot_and_cancel(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "POST", "/api/device/reboot", {})
            assert status == 200 and view["pending"] == ["reboot"]
            status, view = await call(client, "POST", "/api/device/reboot", {"cancel": True})
            assert view["pending"] == []

    run(go())


def test_wifi_passwords_are_kept_only_until_the_device_takes_them(tmp_path, caplog):
    settings_file, status_file = paths(tmp_path)

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "POST", "/api/device/wifi", {"op": "add", "ssid": "Casa", "password": PASSWORD})
            assert status == 200
            [pending] = view["wifi"]["pending"]
            assert pending["op"] == "add" and pending["ssid"] == "Casa" and isinstance(pending["id"], int)
            status, view = await call(client, "POST", "/api/device/wifi", {"op": "remove", "ssid": "Vieja"})
            assert [p["ssid"] for p in view["wifi"]["pending"]] == ["Casa", "Vieja"]
            assert PASSWORD in settings_file.read_text(encoding="utf-8")

            # Nada de lo que devuelve la API trae la contraseña.
            for path in ("/api/device", "/api/settings"):
                response = await client.get(path, headers=T.auth())
                assert PASSWORD not in await response.text()

            # Un cambio nuevo para la misma red reemplaza al pendiente.
            status, view = await call(client, "POST", "/api/device/wifi", {"op": "add", "ssid": "Casa", "password": "otra-clave-1"})
            ops = on_disk(settings_file)["wifi_ops"]
            assert [(op["ssid"], op["op"]) for op in ops] == [("Vieja", "remove"), ("Casa", "add")]
            assert PASSWORD not in settings_file.read_text(encoding="utf-8")

            # El aparato toma todo: el Studio borra las operaciones (y la contraseña).
            last = max(op["rev"] for op in ops)
            state.write_status(status_file, {"applied": {"wifi": last}, "wifi": {"current": "Casa", "saved": ["Casa"]}})
            status, view = await call(client, "GET", "/api/device")
            assert view["wifi"] == {"current": "Casa", "signal": None, "saved": ["Casa"], "pending": []}
            assert on_disk(settings_file)["wifi_ops"] == []
            assert "otra-clave-1" not in settings_file.read_text(encoding="utf-8")

    with caplog.at_level(logging.DEBUG):
        run(go())
    assert PASSWORD not in caplog.text and "otra-clave-1" not in caplog.text


def test_the_background_cleanup_removes_applied_passwords(tmp_path):
    settings_file, status_file = paths(tmp_path)

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            from clawdin.studio_api.app import DEVICE_KEY

            store = client.server.app[DEVICE_KEY]
            await call(client, "POST", "/api/device/wifi", {"op": "add", "ssid": "Casa", "password": PASSWORD})
            rev = on_disk(settings_file)["wifi_ops"][0]["rev"]
            assert await store.reconcile() is False
            state.write_status(status_file, {"applied": {"wifi": rev}})
            assert await store.reconcile() is True
            assert PASSWORD not in settings_file.read_text(encoding="utf-8")
            assert await store.reconcile() is False

    run(go())


def test_wifi_cancel_and_validation(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "POST", "/api/device/wifi", {"op": "add", "ssid": "Abierta", "password": ""})
            assert status == 200
            op_id = view["wifi"]["pending"][0]["id"]
            status, view = await call(client, "POST", "/api/device/wifi", {"op": "cancel", "id": op_id})
            assert view["wifi"]["pending"] == []
            for body in (
                {"op": "add", "ssid": "", "password": PASSWORD},
                {"op": "add", "ssid": "x" * 33, "password": PASSWORD},
                {"op": "add", "ssid": "Casa", "password": "corta"},
                {"op": "add", "ssid": "Casa", "password": "x" * 65},
                {"op": "add", "ssid": "Casa", "password": "contraseña1"},
                {"op": "remove", "ssid": "Casa", "password": PASSWORD},
                {"op": "rename", "ssid": "Casa"},
                {"op": "cancel", "id": "uno"},
            ):
                status, data = await call(client, "POST", "/api/device/wifi", body)
                assert status == 400, body
                assert PASSWORD not in json.dumps(data)

    run(go())


def test_device_routes_need_the_token(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            for method, path in (("GET", "/api/device"), ("PUT", "/api/device"), ("POST", "/api/device/reboot"),
                                 ("POST", "/api/device/wifi")):
                response = await client.request(method, path, json={})
                assert response.status == 401, path

    run(go())


def test_errors_and_old_firmware_reach_the_page(tmp_path):
    _, status_file = paths(tmp_path)
    state.write_status(status_file, {
        "errors": {"night": "El firmware de Clawdin no sabe hacer esto todavía", "otra": "x"},
        "missing_tools": ["self.clawdin.set_night_hours"],
    })

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, view = await call(client, "GET", "/api/device")
            assert view["errors"] == {"night": "El firmware de Clawdin no sabe hacer esto todavía"}
            assert view["missing_tools"] == ["self.clawdin.set_night_hours"]

    run(go())
