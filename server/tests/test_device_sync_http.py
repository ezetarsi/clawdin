"""El long-poll de la placa (clawdin.device_sync.http_sync): plan, informe, token y despertar al guardar."""

import asyncio
import importlib.util
import json
import logging
import sys
import time
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from aiohttp import web  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402

from clawdin.device_sync import hello_patch, http_sync, hub as hub_module, state, xiaozhi_hook  # noqa: E402
from clawdin.device_sync.http_sync import DeviceAuth, SyncHandlers, apply_report, build_plan  # noqa: E402
from clawdin.studio_api.device_store import DeviceStore  # noqa: E402
from clawdin.studio_api.settings_store import SettingsStore  # noqa: E402
from xiaozhi_env import XIAOZHI_DIR  # noqa: E402

PASSWORD = "secreto-del-wifi-123"
DEVICE = "aa:bb:cc:dd:ee:ff"
CLIENT = "c0ffee00-0000-4000-8000-000000000001"
AUTH_KEY = "clave-de-prueba-para-firmar-tokens-0123456789"
AUTH_PY = XIAOZHI_DIR / "core" / "auth.py"
needs_xiaozhi = pytest.mark.skipif(not AUTH_PY.is_file(), reason="no está xiaozhi-server en third_party")


def run(coro):
    return asyncio.run(coro)


def load_auth_module():
    spec = importlib.util.spec_from_file_location("xiaozhi_core_auth_sync", AUTH_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeAuth:
    """Como DeviceAuth con server.auth apagado: alcanza con el Device-Id."""

    def check(self, headers):
        return bool(headers.get("Device-Id"))


def device_headers(token=None):
    headers = {"Device-Id": DEVICE, "Client-Id": CLIENT}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


SETTINGS = {
    "device": {
        "volume": {"value": 30, "rev": 10},
        "brightness": {"value": 80, "rev": 11},
        "drama_mode": {"value": True, "rev": 12},
        "night": {"value": {"enabled": False, "start": 23, "end": 8}, "rev": 13},
        "reboot": {"rev": 16},
    },
    "wifi_ops": [
        {"rev": 14, "op": "add", "ssid": "Casa", "password": PASSWORD},
        {"rev": 15, "op": "remove", "ssid": "Vieja"},
    ],
}

REPORT = {
    "rev": 16,
    "results": {"volume": "ok", "brightness": "ok", "drama_mode": "ok", "night": "error: no pude"},
    "wifi": [{"id": 14, "result": "ok"}, {"id": 15, "result": "error: that network is not saved"}],
    "reboot": "ok",
    "settings": {"version": "0.0.0.37", "drama_mode": True, "night": {"start_hour": 0, "end_hour": 0},
                 "wifi_saved": ["Casa"]},
    "device": {"audio_speaker": {"volume": 30}, "screen": {"brightness": 80},
               "battery": {"level": 64, "charging": False},
               "network": {"type": "wifi", "ssid": "Casa", "signal": "strong"}},
}


# --------------------------------------------------------------------------- plan
def test_the_plan_is_what_is_pending_in_the_firmware_format():
    plan = build_plan(SETTINGS, {"applied": {"brightness": 11}})
    assert plan == {
        "rev": 16,
        "volume": 30,
        "drama_mode": True,
        "night": {"start_hour": 0, "end_hour": 0},  # apagado: la misma hora
        "wifi": [{"id": 14, "op": "add", "ssid": "Casa", "password": PASSWORD},
                 {"id": 15, "op": "remove", "ssid": "Vieja"}],
        "reboot": True,
    }
    assert PASSWORD not in http_sync.describe_plan(plan)
    assert http_sync.describe_plan(plan) == "volume, drama_mode, night, wifi×2, reboot"
    everything = {"applied": {"volume": 10, "brightness": 11, "drama_mode": 12, "night": 13, "wifi": 15, "reboot": 16}}
    assert build_plan(SETTINGS, everything) is None
    assert build_plan({}, {}) is None


def test_the_plan_never_carries_more_wifi_than_the_firmware_takes():
    ops = [{"rev": i, "op": "remove", "ssid": f"red{i}"} for i in range(1, 15)]
    plan = build_plan({"wifi_ops": ops}, {})
    assert [op["id"] for op in plan["wifi"]] == list(range(1, 11))
    assert plan["rev"] == 10


# --------------------------------------------------------------------------- informe
def test_the_report_marks_what_was_applied_and_how_the_device_is():
    status = apply_report(SETTINGS, {"applied": {"volume": 3}, "missing_tools": ["x"]}, REPORT, now="2026-11-02T12:00:00Z")
    assert status["applied"] == {"volume": 10, "brightness": 11, "drama_mode": 12, "night": 13, "wifi": 15, "reboot": 16}
    assert status["errors"]["night"] == "Clawdin dijo que no: no pude"
    assert status["errors"]["wifi"] == "No pude borrar la red Vieja: that network is not saved"
    assert status["firmware_version"] == "0.0.0.37"
    assert status["night"] == {"enabled": False, "start": 0, "end": 0}
    assert (status["volume"], status["brightness"], status["drama_mode"]) == (30, 80, True)
    assert status["battery"] == {"level": 64, "charging": False}
    assert status["wifi"] == {"current": "Casa", "signal": "strong", "saved": ["Casa"]}
    assert status["last_poll"] == status["last_seen"] == "2026-11-02T12:00:00Z"
    assert status["missing_tools"] == []
    assert PASSWORD not in json.dumps(status)
    assert state.pending_device_changes(SETTINGS, status) == {}
    assert state.pending_wifi_ops(SETTINGS, status) == []


def test_the_report_only_counts_what_was_in_the_plan():
    # Algo pedido después del plan (rev 20 > 16) sigue pendiente aunque la placa diga "ok".
    newer = json.loads(json.dumps(SETTINGS))
    newer["device"]["volume"] = {"value": 55, "rev": 20}
    status = apply_report(newer, {}, {"rev": 16, "results": {"volume": "ok"}, "wifi": [{"id": 99, "result": "ok"}]})
    assert "volume" not in status["applied"] and "wifi" not in status["applied"]
    assert "volume" in state.pending_device_changes(newer, status)
    # Sin "ok" del reinicio, sigue pendiente.
    status = apply_report(SETTINGS, {}, {"rev": 16, "results": {}})
    assert "reboot" not in status["applied"]
    for bad in ({}, {"rev": "16"}, {"rev": -1}, {"rev": True}):
        with pytest.raises(ValueError):
            apply_report(SETTINGS, {}, bad)


def test_a_clean_wifi_round_clears_the_old_wifi_error():
    status = apply_report(SETTINGS, {"errors": {"wifi": "viejo"}}, {"rev": 16, "wifi": [{"id": 14, "result": "ok"}]})
    assert "wifi" not in status["errors"]


# --------------------------------------------------------------------------- token
@needs_xiaozhi
def test_the_token_check_is_the_one_of_the_voice_websocket():
    auth_module = load_auth_module()
    manager = auth_module.AuthManager(secret_key=AUTH_KEY)
    token = manager.generate_token(CLIENT, DEVICE)
    config = {"server": {"auth_key": AUTH_KEY, "auth": {"enabled": True, "allowed_devices": []}}}
    auth = DeviceAuth(config, manager=manager)
    assert auth.check(device_headers(token))
    assert not auth.check(device_headers())
    assert not auth.check({**device_headers(token), "Client-Id": "otro"})
    assert not auth.check({**device_headers(token), "Device-Id": "11:22:33:44:55:66"})
    assert not auth.check({**device_headers(), "Authorization": token})  # sin "Bearer "
    assert not auth.check({"Client-Id": CLIENT, "Authorization": f"Bearer {token}"})
    expired = auth_module.AuthManager(secret_key=AUTH_KEY, expire_seconds=1)
    old = f"{manager._sign(f'{CLIENT}|{DEVICE}|{int(time.time()) - 100}')}.{int(time.time()) - 100}"
    assert not DeviceAuth(config, manager=expired).check(device_headers(old))
    # allowed_devices: pasa sin token, como en el websocket.
    allowed = DeviceAuth({"server": {"auth_key": AUTH_KEY, "auth": {"enabled": True, "allowed_devices": [DEVICE]}}},
                         manager=manager)
    assert allowed.check(device_headers())
    # Con server.auth apagado alcanza el Device-Id (y sin él, nunca).
    off = DeviceAuth({"server": {"auth_key": AUTH_KEY, "auth": {"enabled": False}}})
    assert off.check(device_headers()) and not off.check({})


# --------------------------------------------------------------------------- rutas
@pytest.fixture()
def files(tmp_path, monkeypatch):
    settings_file = tmp_path / "studio" / "settings.json"
    status_file = tmp_path / "device" / "status.json"
    monkeypatch.setenv("STUDIO_SETTINGS_FILE", str(settings_file))
    monkeypatch.setenv(state.STATUS_FILE_ENV, str(status_file))
    settings_file.parent.mkdir(parents=True)
    return settings_file, status_file


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def make_client(handlers):
    app = web.Application()
    app.add_routes([web.get(http_sync.PATH, handlers.get), web.post(http_sync.PATH, handlers.post)])
    return TestClient(TestServer(app))


def test_routes_need_the_device_token(files):
    async def go():
        handlers = SyncHandlers(DeviceAuth({"server": {"auth_key": AUTH_KEY, "auth": {"enabled": True}}},
                                           manager=type("M", (), {"verify_token": lambda *a, **k: False})()))
        async with make_client(handlers) as client:
            for method in ("GET", "POST"):
                response = await client.request(method, http_sync.PATH + "?wait=0", headers=device_headers("malo.1"),
                                                json={"rev": 1} if method == "POST" else None)
                assert response.status == 401
                assert "token" not in (await response.text()).lower()

    run(go())


def test_nothing_pending_is_204_and_marks_it_online(files):
    _, status_file = files

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02), timezone_offset=-3)
        async with make_client(handlers) as client:
            started = time.monotonic()
            response = await client.get(http_sync.PATH + "?rev=0&wait=1", headers=device_headers())
            assert response.status == 204
            assert 0.9 <= time.monotonic() - started < 3
        status = state.read_status(status_file)
        assert status["last_poll"].endswith("Z") and status["device_id"] == DEVICE and status["timezone_offset"] == -3

    run(go())


def test_pending_changes_come_back_right_away_without_logging_passwords(files, caplog):
    settings_file, _ = files
    write_json(settings_file, SETTINGS)

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02))
        async with make_client(handlers) as client:
            response = await client.get(http_sync.PATH + "?wait=20", headers=device_headers())
            assert response.status == 200
            plan = await response.json()
            assert plan["rev"] == 16 and plan["wifi"][0]["password"] == PASSWORD
            assert response.headers["Cache-Control"] == "no-store"

    with caplog.at_level(logging.DEBUG):
        run(go())
    assert PASSWORD not in caplog.text and "Casa" not in caplog.text


def test_a_studio_save_wakes_the_waiting_poll(files, tmp_path):
    settings_file, _ = files
    write_json(settings_file, {})

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02))
        async with make_client(handlers) as client:
            poll = asyncio.ensure_future(client.get(http_sync.PATH + "?wait=20", headers=device_headers()))
            await asyncio.sleep(0.3)
            assert not poll.done()
            # El Studio guarda (otro proceso: sólo cambia el archivo).
            store = SettingsStore(settings_file, canonical_preset=lambda name: name)
            device = DeviceStore(store, tmp_path / "device" / "status.json")
            started = time.monotonic()
            await device.update({"volume": 25})
            response = await asyncio.wait_for(poll, timeout=5)
            assert response.status == 200
            assert time.monotonic() - started < 2, "llega al toque, no a los 20 s"
            assert (await response.json())["volume"] == 25

    run(go())


def test_the_voice_hello_releases_the_poll(files, monkeypatch):
    async def go():
        hub = hub_module.Hub(watch_seconds=0.02)
        monkeypatch.setattr(xiaozhi_hook, "HUB", hub)
        handlers = SyncHandlers(FakeAuth(), hub=hub)
        async with make_client(handlers) as client:
            poll = asyncio.ensure_future(client.get(http_sync.PATH + "?wait=20", headers=device_headers()))
            await asyncio.sleep(0.3)
            assert hub.waiting(DEVICE) == 1

            class Conn:  # sin MCP listo: el gancho sólo anota la visita
                device_id = DEVICE
                headers = {"device-id": DEVICE}
                features = {"mcp": True}
                config = {}
                mcp_client = None
                stop_event = None

            monkeypatch.setattr(xiaozhi_hook, "READY_TIMEOUT_S", 0.05)
            xiaozhi_hook.on_device_hello(Conn())
            response = await asyncio.wait_for(poll, timeout=3)
            assert response.status == 204
            assert hub.waiting() == 0
            # Otro aparato no suelta el de éste.
            assert hub.release("11:22:33:44:55:66") == 0
            await asyncio.sleep(0.2)

    run(go())


def test_a_second_poll_of_the_same_device_replaces_the_first(files):
    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02))
        async with make_client(handlers) as client:
            first = asyncio.ensure_future(client.get(http_sync.PATH + "?wait=20", headers=device_headers()))
            await asyncio.sleep(0.3)
            second = asyncio.ensure_future(client.get(http_sync.PATH + "?wait=0", headers=device_headers()))
            assert (await asyncio.wait_for(first, timeout=3)).status == 204
            assert (await asyncio.wait_for(second, timeout=3)).status == 204

    run(go())


def test_the_report_updates_the_status_and_the_studio_drops_the_password(files, tmp_path):
    settings_file, status_file = files
    write_json(settings_file, SETTINGS)

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02))
        async with make_client(handlers) as client:
            response = await client.post(http_sync.PATH, headers=device_headers(), json=REPORT)
            assert response.status == 200
            for body, code in ((b"no es json", 400), (b"[1]", 400), (b'{"rev": "x"}', 400),
                               (b'{"rev": 1, "x": "' + b"a" * 20000 + b'"}', 413)):
                response = await client.post(http_sync.PATH, headers={**device_headers(), "Content-Type": "application/json"},
                                             data=body)
                assert response.status == code, body[:20]
        status = state.read_status(status_file)
        assert status["applied"]["wifi"] == 15 and status["device_id"] == DEVICE
        # El Studio ve que está en línea y borra la contraseña ya aplicada.
        store = SettingsStore(settings_file, canonical_preset=lambda name: name)
        device = DeviceStore(store, status_file)
        assert await device.reconcile() is True
        assert PASSWORD not in settings_file.read_text(encoding="utf-8")
        view = device.view()
        assert view["online"] is True and view["pending"] == []

    run(go())


def test_the_studio_says_offline_after_40_seconds(files, tmp_path):
    settings_file, status_file = files
    state.write_status(status_file, {"last_poll": "2026-11-02T12:00:00Z"})
    store = SettingsStore(settings_file, canonical_preset=lambda name: name)
    when = 1793620800.0  # 2026-11-02T12:00:00Z
    assert DeviceStore(store, status_file, clock=lambda: when + 30).view()["online"] is True
    assert DeviceStore(store, status_file, clock=lambda: when + 41).view()["online"] is False
    state.write_status(status_file, {})
    assert DeviceStore(store, status_file, clock=lambda: when).view()["online"] is False


# --------------------------------------------------------------------------- parche de core/http_server.py
HTTP_SERVER = XIAOZHI_DIR / "core" / "http_server.py"


@pytest.mark.skipif(not HTTP_SERVER.is_file(), reason="no está xiaozhi-server en third_party")
def test_the_patch_adds_the_routes_before_the_http_server_starts():
    source = HTTP_SERVER.read_text(encoding="utf-8").replace("\r\n", "\n")
    patched = hello_patch.patch_source(source, patch=hello_patch.HTTP)
    compile(patched, "http_server.py", "exec")
    assert patched.index("add_sync_routes(app, self.config)") < patched.index("runner = web.AppRunner(app)")
    assert patched.index("web.get(\"/mcp/vision/explain\"") < patched.index(hello_patch.HTTP.begin)
    assert hello_patch.patch_source(patched, patch=hello_patch.HTTP) == patched
    assert hello_patch.revert_source(patched, patch=hello_patch.HTTP) == source


@needs_xiaozhi
def test_the_routes_mount_on_a_real_aiohttp_app_with_the_real_auth(files, monkeypatch):
    auth_module = load_auth_module()
    fake_core = type(sys)("core")
    fake_core.auth = auth_module
    monkeypatch.setitem(sys.modules, "core", fake_core)
    monkeypatch.setitem(sys.modules, "core.auth", auth_module)
    config = {"server": {"auth_key": AUTH_KEY, "timezone_offset": -3, "auth": {"enabled": True, "allowed_devices": []}}}
    token = auth_module.AuthManager(secret_key=AUTH_KEY).generate_token(CLIENT, DEVICE)

    async def go():
        app = web.Application()
        handlers = http_sync.add_sync_routes(app, config)
        handlers.hub = hub_module.Hub(watch_seconds=0.02)
        assert handlers.timezone_offset == -3.0
        async with TestClient(TestServer(app)) as client:
            ok = await client.get(http_sync.PATH + "?wait=0", headers=device_headers(token))
            bad = await client.get(http_sync.PATH + "?wait=0", headers=device_headers("otro.123"))
            return ok.status, bad.status

    assert run(go()) == (204, 401)


def test_report_keeps_the_applied_value_not_the_brightness_mid_fade():
    """La placa informa el brillo mientras todavía va del 10 al 100: vale el 100."""
    settings = {"device": {"brightness": {"value": 100, "rev": 5}}}
    report = {"rev": 5, "results": {"brightness": "ok"},
              "device": {"screen": {"brightness": 10}}}
    new = http_sync.apply_report(settings, {"brightness": 10}, report, now="2026-11-02T18:00:00Z")
    assert new["brightness"] == 100
    assert new["applied"]["brightness"] == 5


# --------------------------------------------------------------------------- actualización al toque
NEW_BOARD = {"firmware_version": "0.0.0.40", "board": "clawdin-amoled-1.75", "applied": {"volume": 7}}


def test_the_offered_firmware_is_the_newest_file_for_that_board(tmp_path):
    for name in ("clawdin-amoled-1.75_0.0.0.41.bin", "clawdin-amoled-1.75_0.0.0.9.bin",
                 "clawdin-amoled-1.75c_0.0.0.50.bin", "clawdin-amoled-1.75_beta.bin", "notas.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert http_sync.offered_firmware(tmp_path, "clawdin-amoled-1.75") == "0.0.0.41"
    assert http_sync.offered_firmware(tmp_path, "clawdin-amoled-1.75c") == "0.0.0.50"
    assert http_sync.offered_firmware(tmp_path, "otra") is None
    assert http_sync.offered_firmware(tmp_path / "no-esta", "clawdin-amoled-1.75") is None


def test_a_newer_firmware_goes_in_the_plan_alone():
    plan = build_plan({}, NEW_BOARD, "0.0.0.41")
    assert plan == {"rev": 7, "update": "0.0.0.41"}
    assert http_sync.describe_plan(plan) == "update 0.0.0.41"
    # Con lo demás pendiente va junto, sin cambiar la revisión.
    plan = build_plan(SETTINGS, NEW_BOARD, "0.0.0.41")
    assert plan["update"] == "0.0.0.41" and plan["rev"] == 16
    # La misma versión o una más vieja: nada.
    assert build_plan({}, NEW_BOARD, "0.0.0.40") is None
    assert build_plan({}, NEW_BOARD, "0.0.0.39") is None
    assert build_plan({}, NEW_BOARD, None) is None
    # Sin saber qué versión tiene, no se le ofrece nada.
    assert build_plan({}, {"board": "clawdin-amoled-1.75"}, "0.0.0.41") is None


def test_the_update_goes_once_and_again_after_half_an_hour():
    report = {"rev": 7, "results": {}, "update": "0.0.0.41"}
    status = apply_report({}, NEW_BOARD, report, now="2026-11-02T18:00:00Z")
    assert status["update_tried"] == "0.0.0.41" and status["update_tried_at"] == "2026-11-02T18:00:00Z"
    tried_at = 1793642400.0  # 2026-11-02T18:00:00Z
    assert build_plan({}, status, "0.0.0.41", now=tried_at + 60) is None
    assert build_plan({}, status, "0.0.0.41", now=tried_at + http_sync.UPDATE_RETRY_SECONDS + 1)["update"] == "0.0.0.41"
    # Otra versión nueva no espera.
    assert build_plan({}, status, "0.0.0.42", now=tried_at + 60)["update"] == "0.0.0.42"
    # Un informe con cualquier cosa en "update" no se anota.
    assert "update_tried" not in apply_report({}, NEW_BOARD, {"rev": 7, "update": "../../x"})


def test_the_report_learns_the_board_model():
    report = {"rev": 1, "settings": {"version": "0.0.0.41", "board": "clawdin-amoled-1.75"}}
    assert apply_report({}, {}, report)["board"] == "clawdin-amoled-1.75"
    report["settings"]["board"] = "Mal Nombre/../"
    assert "board" not in apply_report({}, {}, report)


def test_choosing_a_version_for_the_ota_wakes_the_waiting_poll(files, tmp_path, monkeypatch):
    settings_file, status_file = files
    write_json(settings_file, {})
    write_json(status_file, NEW_BOARD)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "clawdin-amoled-1.75_0.0.0.40.bin").write_bytes(b"vieja")
    monkeypatch.setenv(hub_module.OTA_BIN_DIR_ENV, str(bin_dir))

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(also=hub_module.ota_bin_dir, watch_seconds=0.02))
        async with make_client(handlers) as client:
            poll = asyncio.ensure_future(client.get(http_sync.PATH + "?wait=20", headers=device_headers()))
            await asyncio.sleep(0.3)
            assert not poll.done()
            # El Studio publica la nueva y saca la vieja (FirmwareStore._publish).
            started = time.monotonic()
            (bin_dir / "clawdin-amoled-1.75_0.0.0.41.bin").write_bytes(b"nueva")
            (bin_dir / "clawdin-amoled-1.75_0.0.0.40.bin").unlink()
            response = await asyncio.wait_for(poll, timeout=5)
            assert response.status == 200
            assert time.monotonic() - started < 2, "llega al toque, no a los 20 s"
            assert (await response.json())["update"] == "0.0.0.41"

    run(go())


def test_an_old_board_that_never_said_its_model_gets_no_update(files, tmp_path, monkeypatch):
    """Un firmware sin "update" lo ignoraría y lo volvería a pedir sin parar."""
    _, status_file = files
    write_json(status_file, {"firmware_version": "0.0.0.40"})
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "clawdin-amoled-1.75_0.0.0.41.bin").write_bytes(b"nueva")
    monkeypatch.setenv(hub_module.OTA_BIN_DIR_ENV, str(bin_dir))

    async def go():
        handlers = SyncHandlers(FakeAuth(), hub=hub_module.Hub(watch_seconds=0.02))
        async with make_client(handlers) as client:
            response = await client.get(http_sync.PATH + "?wait=0", headers=device_headers())
            return response.status

    assert run(go()) == 204
