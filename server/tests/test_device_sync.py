"""clawdin.device_sync: qué está pendiente, cómo se aplica y el gancho de xiaozhi-server."""

import asyncio
import json
import logging
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from clawdin.device_sync import hello_patch, state, xiaozhi_hook  # noqa: E402
from clawdin.device_sync.sync import NO_ANSWER, OLD_FIRMWARE, TOOLS, sync_device  # noqa: E402
from xiaozhi_env import XIAOZHI_DIR  # noqa: E402

PASSWORD = "secreto-del-wifi-123"

DEVICE_STATUS = json.dumps({
    "audio_speaker": {"volume": 40},
    "screen": {"brightness": 55},
    "battery": {"level": 77, "charging": True},
    "network": {"type": "wifi", "ssid": "Casa", "signal": "strong"},
})
CLAWDIN_SETTINGS = json.dumps({
    "version": "1.4.0",
    "drama_mode": True,
    "night": {"start_hour": 22, "end_hour": 7},
    "wifi_saved": ["Casa", "Oficina"],
})


def run(coro):
    return asyncio.run(coro)


def settings_with(**device):
    return {"device": {key: value for key, value in device.items()}}


class FakeDevice:
    """call_tool de mentira: anota las llamadas y contesta como el firmware."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail or {}

    async def __call__(self, name, args):
        self.calls.append((name, dict(args)))
        if name in self.fail:
            raise self.fail[name]
        if name == TOOLS["status"]:
            return DEVICE_STATUS
        if name == TOOLS["info"]:
            return CLAWDIN_SETTINGS
        return "true"

    def names(self):
        return [name for name, _ in self.calls]


# --------------------------------------------------------------------------- state
def test_pending_is_what_has_a_newer_rev_than_applied():
    settings = settings_with(volume={"value": 30, "rev": 5}, brightness={"value": 80, "rev": 3}, reboot={"rev": 9})
    settings["wifi_ops"] = [
        {"rev": 4, "op": "add", "ssid": "Casa", "password": PASSWORD},
        {"rev": 6, "op": "remove", "ssid": "Vieja"},
    ]
    status = {"applied": {"volume": 5, "brightness": 2, "wifi": 4}}
    assert set(state.pending_device_changes(settings, status)) == {"brightness", "reboot"}
    assert [op["rev"] for op in state.pending_wifi_ops(settings, status)] == [6]
    assert state.max_rev(settings, status) == 9


def test_bad_entries_are_ignored():
    settings = {
        "device": {
            "volume": {"value": 130, "rev": 1},
            "brightness": {"value": 50, "rev": 0},
            "drama_mode": {"value": "sí", "rev": 2},
            "night": {"value": {"start": 23, "end": 24}, "rev": 3},
            "otra": {"value": 1, "rev": 4},
        },
        "wifi_ops": [
            {"rev": 1, "op": "add", "ssid": "", "password": ""},
            {"rev": 2, "op": "add", "ssid": "x" * 33, "password": ""},
            {"rev": 3, "op": "add", "ssid": "Casa", "password": "corta"},
            {"rev": 4, "op": "borrar", "ssid": "Casa"},
        ],
    }
    assert state.pending_device_changes(settings, {}) == {}
    assert state.pending_wifi_ops(settings, {}) == []


def test_night_with_the_same_hours_is_off():
    assert state.clean_night({"enabled": True, "start": 5, "end": 5}) == {"enabled": False, "start": 5, "end": 5}
    assert state.clean_night({"start": 23, "end": 8}) == {"enabled": True, "start": 23, "end": 8}
    assert state.clean_night({"start": True, "end": 8}) is None


def test_status_file_round_trip(tmp_path):
    target = tmp_path / "device" / "status.json"
    assert state.read_status(target) == {}
    state.write_status(target, {"last_seen": "x"})
    assert state.read_status(target) == {"last_seen": "x", "schema": 1}
    assert state.status_path({}) == Path("data") / "device" / "status.json"
    assert state.status_path({state.STATUS_FILE_ENV: str(target)}) == target


# --------------------------------------------------------------------------- sync
def test_applies_everything_pending_in_order_and_reads_the_device():
    settings = settings_with(
        volume={"value": 30, "rev": 1},
        brightness={"value": 90, "rev": 1},
        drama_mode={"value": False, "rev": 1},
        night={"value": {"enabled": True, "start": 22, "end": 7}, "rev": 1},
    )
    settings["wifi_ops"] = [
        {"rev": 2, "op": "add", "ssid": "Casa", "password": PASSWORD},
        {"rev": 3, "op": "remove", "ssid": "Vieja"},
    ]
    device = FakeDevice()
    result = run(sync_device(device, settings, {}, device_id="aa:bb", timezone_offset=-3, now="2026-11-02T12:00:00Z"))
    assert device.calls[:6] == [
        (TOOLS["volume"], {"volume": 30}),
        (TOOLS["brightness"], {"brightness": 90}),
        (TOOLS["drama_mode"], {"enabled": False}),
        (TOOLS["night"], {"start_hour": 22, "end_hour": 7}),
        (TOOLS["wifi_add"], {"ssid": "Casa", "password": PASSWORD}),
        (TOOLS["wifi_remove"], {"ssid": "Vieja"}),
    ]
    assert device.names()[6:] == [TOOLS["status"], TOOLS["info"]]
    status = result.status
    assert result.reboot is False
    assert status["applied"] == {"volume": 1, "brightness": 1, "drama_mode": 1, "night": 1, "wifi": 3}
    assert status["errors"] == {} and status["missing_tools"] == []
    assert status["last_seen"] == "2026-11-02T12:00:00Z" and status["device_id"] == "aa:bb"
    assert status["timezone_offset"] == -3
    assert status["firmware_version"] == "1.4.0"
    assert (status["volume"], status["brightness"], status["drama_mode"]) == (40, 55, True)
    assert status["battery"] == {"level": 77, "charging": True}
    assert status["night"] == {"enabled": True, "start": 22, "end": 7}
    assert status["wifi"] == {"current": "Casa", "signal": "strong", "saved": ["Casa", "Oficina"]}
    assert PASSWORD not in json.dumps(status)
    assert state.pending_device_changes(settings, status) == {}
    assert state.pending_wifi_ops(settings, status) == []


def test_night_off_goes_as_equal_hours():
    settings = settings_with(night={"value": {"enabled": False, "start": 23, "end": 8}, "rev": 1})
    device = FakeDevice()
    run(sync_device(device, settings, {}))
    assert device.calls[0] == (TOOLS["night"], {"start_hour": 0, "end_hour": 0})


def test_nothing_pending_only_reads():
    settings = settings_with(volume={"value": 30, "rev": 1})
    device = FakeDevice()
    result = run(sync_device(device, settings, {"applied": {"volume": 1}}))
    assert device.names() == [TOOLS["status"], TOOLS["info"]]
    assert result.status["applied"] == {"volume": 1}


def test_old_firmware_keeps_it_pending_and_says_so():
    settings = settings_with(night={"value": {"enabled": True, "start": 22, "end": 7}, "rev": 1})
    settings["wifi_ops"] = [{"rev": 2, "op": "add", "ssid": "Casa", "password": PASSWORD}]
    unknown = Exception("MCP错误: Unknown tool: self.clawdin.set_night_hours")
    device = FakeDevice(fail={
        TOOLS["night"]: unknown,
        TOOLS["wifi_add"]: Exception("MCP错误: Unknown tool: self.clawdin.wifi_add"),
        TOOLS["info"]: Exception("MCP错误: Unknown tool: self.clawdin.get_settings"),
    })
    result = run(sync_device(device, settings, {}))
    status = result.status
    assert "night" not in status["applied"] and "wifi" not in status["applied"]
    assert status["errors"]["night"] == OLD_FIRMWARE and status["errors"]["wifi"] == OLD_FIRMWARE
    assert TOOLS["night"] in status["missing_tools"] and TOOLS["info"] in status["missing_tools"]
    assert status["volume"] == 40  # lo de xiaozhi se lee igual
    assert set(state.pending_device_changes(settings, status)) == {"night"}


def test_a_rejection_is_not_retried_but_a_timeout_is():
    settings = settings_with(volume={"value": 30, "rev": 1}, brightness={"value": 90, "rev": 1})
    settings["wifi_ops"] = [
        {"rev": 2, "op": "remove", "ssid": "Nada"},
        {"rev": 3, "op": "add", "ssid": "Casa", "password": PASSWORD},
        {"rev": 4, "op": "add", "ssid": "Otra", "password": ""},
    ]

    class Picky(FakeDevice):
        async def __call__(self, name, args):
            if name == TOOLS["wifi_add"] and args["ssid"] == "Casa":
                self.calls.append((name, dict(args)))
                raise asyncio.TimeoutError()
            return await super().__call__(name, args)

    device = Picky(fail={
        TOOLS["volume"]: Exception("MCP错误: Invalid volume"),
        TOOLS["brightness"]: asyncio.TimeoutError(),
        TOOLS["wifi_remove"]: Exception("MCP错误: that network is not saved"),
    })
    status = run(sync_device(device, settings, {})).status
    assert status["applied"] == {"volume": 1, "wifi": 2}
    assert status["errors"]["volume"].endswith("Invalid volume")
    assert status["errors"]["brightness"] == NO_ANSWER
    # La red que no se pudo borrar se da por hecha; la que no contestó corta la fila.
    assert status["errors"]["wifi"] == NO_ANSWER
    assert (TOOLS["wifi_add"], {"ssid": "Otra", "password": ""}) not in device.calls
    assert [op["rev"] for op in state.pending_wifi_ops(settings, status)] == [3, 4]


def test_old_errors_clear_when_it_works():
    settings = settings_with(volume={"value": 30, "rev": 2})
    previous = {"applied": {"volume": 1}, "errors": {"volume": NO_ANSWER}}
    status = run(sync_device(FakeDevice(), settings, previous)).status
    assert status["errors"] == {} and status["applied"]["volume"] == 2


def test_reboot_is_marked_applied_and_left_to_the_caller():
    settings = settings_with(reboot={"rev": 7})
    device = FakeDevice()
    result = run(sync_device(device, settings, {}))
    assert result.reboot is True
    assert result.status["applied"]["reboot"] == 7
    assert TOOLS["reboot"] not in device.names()


# --------------------------------------------------------------------------- gancho
class FakeMcpClient:
    def __init__(self, ready=True):
        self.ready = ready
        self.next_id = 10
        self.call_results = {}

    async def is_ready(self):
        return self.ready

    async def get_next_id(self):
        self.next_id += 1
        return self.next_id

    async def register_call_result_future(self, call_id, future):
        self.call_results[call_id] = future

    async def cleanup_call_result(self, call_id):
        self.call_results.pop(call_id, None)


class FakeWebsocket:
    """Contesta cada tools/call como el firmware (resuelve el future del MCP)."""

    def __init__(self, client, answers):
        self.client = client
        self.answers = answers
        self.sent = []

    async def send(self, text):
        message = json.loads(text)
        self.sent.append(message)
        payload = message["payload"]
        name = payload["params"]["name"]
        answer = self.answers.get(name, "true")
        future = self.client.call_results.pop(payload["id"])
        if isinstance(answer, Exception):
            future.set_exception(answer)
        else:
            future.set_result({"content": [{"type": "text", "text": answer}], "isError": False})


class FakeConn:
    def __init__(self, *, device_id="aa:bb:cc:dd:ee:ff", mcp=True, ready=True, answers=None):
        self.device_id = device_id
        self.headers = {"device-id": device_id}
        self.features = {"mcp": mcp}
        self.config = {"server": {"timezone_offset": -3}}
        self.mcp_client = FakeMcpClient(ready)
        default = {TOOLS["status"]: DEVICE_STATUS, TOOLS["info"]: CLAWDIN_SETTINGS}
        self.websocket = FakeWebsocket(self.mcp_client, {**default, **(answers or {})})
        self.logs = []
        self.logger = self

    def bind(self, **kwargs):
        return self

    def info(self, message):
        self.logs.append(message)

    warning = error = debug = info


@pytest.fixture()
def files(tmp_path, monkeypatch):
    settings_file = tmp_path / "studio" / "settings.json"
    status_file = tmp_path / "device" / "status.json"
    monkeypatch.setenv("STUDIO_SETTINGS_FILE", str(settings_file))
    monkeypatch.setenv(state.STATUS_FILE_ENV, str(status_file))
    monkeypatch.setattr(xiaozhi_hook, "_LOCK", None)
    return settings_file, status_file


def write_settings(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def test_the_hook_applies_and_writes_the_status(files, caplog):
    settings_file, status_file = files
    settings = settings_with(volume={"value": 30, "rev": 1}, reboot={"rev": 2})
    settings["wifi_ops"] = [{"rev": 3, "op": "add", "ssid": "Casa", "password": PASSWORD}]
    write_settings(settings_file, settings)
    conn = FakeConn()
    with caplog.at_level(logging.DEBUG):
        run(xiaozhi_hook.run_sync(conn, ready_timeout=1, poll=0.01))
    status = state.read_status(status_file)
    assert status["applied"] == {"volume": 1, "wifi": 3, "reboot": 2}
    assert status["device_id"] == "aa:bb:cc:dd:ee:ff" and status["timezone_offset"] == -3.0
    assert status["firmware_version"] == "1.4.0"
    sent = [m["payload"]["params"]["name"] for m in conn.websocket.sent]
    assert sent[-1] == TOOLS["reboot"], "el reinicio va último, después de guardar"
    assert all(m["type"] == "mcp" and m["payload"]["method"] == "tools/call" for m in conn.websocket.sent)
    # La contraseña va al aparato y a ningún otro lado.
    assert any(m["payload"]["params"]["arguments"].get("password") == PASSWORD for m in conn.websocket.sent)
    assert PASSWORD not in status_file.read_text(encoding="utf-8")
    assert PASSWORD not in " ".join(conn.logs) and PASSWORD not in caplog.text
    assert conn.mcp_client.call_results == {}


def test_the_hook_notes_the_visit_even_if_mcp_never_gets_ready(files):
    _, status_file = files
    conn = FakeConn(ready=False)
    run(xiaozhi_hook.run_sync(conn, ready_timeout=0.05, poll=0.01))
    status = state.read_status(status_file)
    assert status["last_seen"].endswith("Z") and "applied" not in status
    assert conn.websocket.sent == []


def test_the_hook_ignores_the_studio_browser_and_devices_without_mcp(files):
    _, status_file = files

    async def go(conn):
        xiaozhi_hook.on_device_hello(conn)
        await asyncio.sleep(0.05)

    run(go(FakeConn(mcp=False)))
    run(go(FakeConn(device_id=xiaozhi_hook.STUDIO_DEVICE_DEFAULT)))
    assert not status_file.exists()


def test_the_hook_never_breaks_the_hello(files):
    class Broken:
        features = {"mcp": True}
        device_id = "aa"

        @property
        def config(self):
            raise RuntimeError("boom")

    xiaozhi_hook.on_device_hello(Broken())  # sin loop corriendo: lo anota en el log y sigue


def test_a_tool_that_times_out_cleans_its_future(files):
    conn = FakeConn()

    async def go():
        conn.websocket.send = lambda text: asyncio.sleep(0)  # el aparato no contesta
        with pytest.raises(asyncio.TimeoutError):
            await xiaozhi_hook.call_device_tool(conn, TOOLS["volume"], {"volume": 1}, timeout=0.05)

    run(go())
    assert conn.mcp_client.call_results == {}


# --------------------------------------------------------------------------- parche de helloHandle
HELLO = XIAOZHI_DIR / "core" / "handle" / "helloHandle.py"


@pytest.mark.skipif(not HELLO.is_file(), reason="no está xiaozhi-server en third_party")
def test_the_patch_fits_the_real_hello_handler():
    source = HELLO.read_text(encoding="utf-8").replace("\r\n", "\n")
    patched = hello_patch.patch_source(source)
    compile(patched, "helloHandle.py", "exec")
    assert hello_patch.is_patched(patched)
    assert patched.index(hello_patch.BEGIN) > patched.index("send_mcp_initialize_message(conn))")
    assert "on_device_hello(conn)" in patched and "TAG = __name__" in patched
    assert hello_patch.patch_source(patched) == patched
    assert hello_patch.revert_source(patched) == source
    with_path = hello_patch.patch_source(source, "/opt/clawdin/server")
    compile(with_path, "helloHandle.py", "exec")
    assert "'/opt/clawdin/server'" in with_path


def test_the_patch_refuses_an_unknown_hello_handler():
    with pytest.raises(SystemExit):
        hello_patch.patch_source("async def handleHelloMessage(conn, msg):\n    pass\n")
