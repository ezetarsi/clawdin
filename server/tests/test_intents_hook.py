"""xiaozhi-server integration of the deterministic intents.

1. handle_clawdin_intent with a fake bridge (turn flow, tools, closing).
2. The REAL XiaozhiBridge running inside the PATCHED upstream intentHandler.py,
   with xiaozhi's internal modules replaced by small stubs (no server deps).
3. Contract checks: the upstream functions/signatures the bridge relies on
   still exist in third_party/xiaozhi-esp32-server (read-only, via ast).
4. deploy/apply_patch.py: apply, idempotency, revert, CRLF, --check.
"""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import json
import re
import subprocess
import sys
import types
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.intents import ClawdinIntents, IntentsConfig, SessionState  # noqa: E402
from clawdin.intents import xiaozhi_hook  # noqa: E402
from clawdin.intents.deploy import apply_patch  # noqa: E402
from clawdin.intents.emotions import EMOJI_MAP  # noqa: E402

UPSTREAM = SERVER_DIR.parent / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server"
INTENT_HANDLER = UPSTREAM / "core" / "handle" / "intentHandler.py"
PATCH_FILE = SERVER_DIR / "clawdin" / "intents" / "deploy" / "intentHandler.patch"
needs_upstream = pytest.mark.skipif(not INTENT_HANDLER.exists(), reason="third_party/xiaozhi-esp32-server no está")


def run(coro):
    return asyncio.run(coro)


async def drain_background():
    for _ in range(50):
        pending = [t for t in list(xiaozhi_hook._BACKGROUND) if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


# =================================================================== 1. fake bridge


class FakeBridge(xiaozhi_hook.XiaozhiBridge):
    def __init__(self, device_status=None, failing_tools=(), status_fails=False, unknown_tools=()):
        self.events: list[tuple] = []
        self.device_status = device_status if device_status is not None else {
            "audio_speaker": {"volume": 60},
            "screen": {"brightness": 70},
        }
        self.failing_tools = set(failing_tools)
        self.unknown_tools = set(unknown_tools)
        self.status_fails = status_fails

    def log(self, conn, level, message):
        self.events.append(("log", level, message))

    def new_turn(self, conn):
        self.events.append(("new_turn",))
        conn.sentence_id = "turn"
        conn.client_abort = False

    async def send_stt(self, conn, text):
        self.events.append(("stt", text))

    async def send_emotion(self, conn, reply):
        self.events.append(("emotion", reply[0]))

    def speak(self, conn, text):
        self.events.append(("speak", text))

    async def abort(self, conn):
        self.events.append(("abort",))

    async def finish_silent(self, conn):
        self.events.append(("finish_silent",))

    async def close(self, conn):
        self.events.append(("close",))

    def record(self, conn, role, content):
        self.events.append(("record", role, content))

    def chat(self, conn, text):
        self.events.append(("chat", text))

    async def call_tool(self, conn, name, arguments, timeout):
        self.events.append(("tool", name, dict(arguments)))
        if name == "self.get_device_status":
            if self.status_fails:
                raise RuntimeError("sin estado")
            return json.dumps(self.device_status)
        if name in self.unknown_tools:
            raise RuntimeError("MCP错误: Unknown tool: " + name)  # what upstream raises
        if name in self.failing_tools:
            raise RuntimeError("timeout")
        return "true"

    def kinds(self):
        return [e[0] for e in self.events if e[0] != "log"]

    def spoken(self):
        return [e[1] for e in self.events if e[0] == "speak"]

    def tools(self):
        return [(e[1], e[2]) for e in self.events if e[0] == "tool"]


class SimpleConn:
    def __init__(self, config=None):
        self.config = config if config is not None else {}
        self.close_after_chat = False
        self.sentence_id = None
        self.client_abort = False


def handle(text, bridge, conn=None, engine=None):
    conn = conn or SimpleConn()

    async def go():
        handled = await xiaozhi_hook.handle_clawdin_intent(conn, text, bridge=bridge, engine=engine)
        await drain_background()
        return handled

    return run(go()), conn


def test_matched_intent_skips_llm_and_speaks():
    bridge = FakeBridge()
    handled, conn = handle("¿Qué día es hoy?", bridge)
    assert handled is True
    assert bridge.kinds()[:2] == ["new_turn", "stt"]
    assert ("stt", "¿Qué día es hoy?") in bridge.events
    assert ("emotion", "🙂") in bridge.events
    assert len(bridge.spoken()) == 1 and bridge.spoken()[0].startswith("🙂 Hoy es ")
    assert ("record", "user", "¿Qué día es hoy?") in bridge.events
    assert conn.close_after_chat is False


def test_unmatched_goes_to_llm_untouched():
    bridge = FakeBridge()
    handled, conn = handle("Contame un chiste", bridge)
    assert handled is False
    assert bridge.kinds() == []
    assert conn.sentence_id is None


def test_stop_aborts_and_closes_without_speaking():
    bridge = FakeBridge()
    handled, _ = handle("Callate", bridge)
    assert handled is True
    assert bridge.kinds() == ["abort", "close"]


def test_exit_speaks_then_closes_after_audio():
    bridge = FakeBridge()
    handled, conn = handle("Chau Clawdin", bridge)
    assert handled and conn.close_after_chat is True
    assert bridge.spoken()[0].startswith("😉 ")
    assert "close" not in bridge.kinds()  # sendAudioMessage closes after the LAST chunk


def test_tools_run_before_speaking():
    bridge = FakeBridge()
    handled, conn = handle("Poné un pomodoro", bridge)
    assert handled
    kinds = bridge.kinds()
    assert kinds.index("tool") < kinds.index("speak")
    assert bridge.tools() == [("self.clawdin.start_pomodoro", {"minutes": 25})]
    assert conn.close_after_chat is True


def test_relative_volume_reads_status_then_sets():
    bridge = FakeBridge()
    handle("Subí el volumen", bridge)
    assert bridge.tools() == [("self.get_device_status", {}), ("self.audio_speaker.set_volume", {"volume": 80})]
    assert bridge.spoken() == ["🙂 Listo, volumen al 80."]


def test_relative_volume_already_max():
    bridge = FakeBridge(device_status={"audio_speaker": {"volume": 100}})
    handle("Subí el volumen", bridge)
    assert bridge.spoken() == ["😎 Ya estoy al máximo."]


def test_relative_brightness_without_status_uses_fallback():
    bridge = FakeBridge(status_fails=True)
    handle("Bajá el brillo", bridge)
    assert bridge.tools()[-1] == ("self.screen.set_brightness", {"brightness": 50})
    assert bridge.spoken() == ["🙂 Listo, brillo al 50."]


def test_tool_failure_speaks_failure_reply():
    bridge = FakeBridge(failing_tools={"self.game.start"})
    handle("Juguemos a la viborita", bridge)
    assert bridge.spoken() == ["😔 Uy, no pude abrir la viborita."]


def test_missing_tool_says_not_yet_and_skips_the_follow_up():
    from clawdin.intents.result import UNSUPPORTED_REPLY

    bridge = FakeBridge(unknown_tools={"self.timer.start"})
    conn = SimpleConn()
    handle("Poné un timer de 5 minutos", bridge, conn=conn)
    assert bridge.spoken() == [UNSUPPORTED_REPLY]
    assert UNSUPPORTED_REPLY.startswith("😳 ")
    # Same connection: no "¿De cuánto tiempo?" for something it cannot do.
    handle("Poné un timer", bridge, conn=conn)
    assert bridge.spoken() == [UNSUPPORTED_REPLY, UNSUPPORTED_REPLY]
    assert xiaozhi_hook.get_session(conn).pending is None
    # Other intents keep working.
    handle("Poné un pomodoro", bridge, conn=conn)
    assert bridge.spoken()[-1].startswith("😌 Pomodoro de 25 minutos")


class FakeWeather:
    def __init__(self, place=True, fail=False):
        self.place = place
        self.fail = fail
        self.calls = []
        self.before_forecast = None

    async def geocode(self, name):
        self.calls.append(("geocode", name))
        if not self.place:
            return None
        from clawdin.intents.weather import Place

        return Place(name="Córdoba", latitude=-31.4, longitude=-64.2, country="Argentina", country_code="AR")

    async def forecast(self, lat, lon):
        self.calls.append(("forecast", lat, lon))
        if self.before_forecast is not None:
            self.before_forecast()
        from clawdin.intents.weather import WeatherUnavailable

        if self.fail:
            raise WeatherUnavailable("sin red")
        return {
            "current": {"temperature_2m": 21.4, "apparent_temperature": 21.0, "weather_code": 1,
                        "precipitation": 0, "wind_speed_10m": 10},
            "daily": {"time": ["2026-10-04", "2026-10-05", "2026-10-06"], "weather_code": [1, 61, 3],
                      "temperature_2m_max": [24, 19, 22], "temperature_2m_min": [12, 11, 10],
                      "precipitation_probability_max": [5, 80, 20]},
        }


class TranscriptFirstBridge(FakeBridge):
    """Records how many network calls had run when the transcript was sent."""

    def __init__(self, weather):
        super().__init__()
        self.weather = weather

    async def send_stt(self, conn, text):
        self.events.append(("stt", text, len(self.weather.calls)))


def test_weather_sends_the_transcript_before_the_network():
    weather = FakeWeather()
    engine = ClawdinIntents(IntentsConfig(), weather_client=weather)
    bridge = TranscriptFirstBridge(weather)
    handled, _ = handle("¿Cómo está el clima?", bridge, engine=engine)
    assert handled is True
    stt = [e for e in bridge.events if e[0] == "stt"]
    assert stt == [("stt", "¿Cómo está el clima?", 0)], "el texto sale antes de llamar a Open-Meteo"
    assert weather.calls and weather.calls[0][0] == "forecast"
    (reply,) = bridge.spoken()
    assert "21" in reply


def test_weather_for_unknown_place_goes_to_the_llm_after_the_transcript():
    weather = FakeWeather(place=False)
    engine = ClawdinIntents(IntentsConfig(), weather_client=weather)
    bridge = TranscriptFirstBridge(weather)
    handled, _ = handle("¿Cómo está el clima en Narnia?", bridge, engine=engine)
    assert handled is True
    assert bridge.kinds()[:2] == ["new_turn", "stt"]
    assert ("chat", "¿Cómo está el clima en Narnia?") in bridge.events
    assert bridge.spoken() == []


def test_weather_unavailable_says_so():
    weather = FakeWeather(fail=True)
    engine = ClawdinIntents(IntentsConfig(), weather_client=weather)
    bridge = FakeBridge()
    handle("¿Va a llover mañana?", bridge, engine=engine)
    assert bridge.spoken() == ["😔 No pude ver el clima ahora. Probá en un ratito."]


def test_weather_reply_is_dropped_if_the_user_spoke_again():
    weather = FakeWeather()
    engine = ClawdinIntents(IntentsConfig(), weather_client=weather)
    conn = SimpleConn()

    def user_spoke_again():
        conn.sentence_id = "otro-turno"

    weather.before_forecast = user_spoke_again
    bridge = FakeBridge()
    handle("¿Cómo está el clima?", bridge, conn=conn, engine=engine)
    assert bridge.spoken() == [] and not any(e[0] == "chat" for e in bridge.events)


def test_stale_turn_is_not_spoken():
    class SlowDeviceBridge(FakeBridge):
        async def call_tool(self, conn, name, arguments, timeout):
            conn.sentence_id = "another-turn"  # the user spoke again meanwhile
            return await super().call_tool(conn, name, arguments, timeout)

    bridge = SlowDeviceBridge()
    handled, conn = handle("Poné un pomodoro", bridge)
    assert handled is True
    assert bridge.spoken() == [] and conn.close_after_chat is False


def test_engine_crash_falls_back_to_llm():
    class Boom(ClawdinIntents):
        async def handle(self, text, session=None):
            raise RuntimeError("kaboom")

    bridge = FakeBridge()
    handled, _ = handle("¿Qué hora es?", bridge, engine=Boom())
    assert handled is False
    assert bridge.kinds() == []


def test_disabled_by_config():
    bridge = FakeBridge()
    handled, _ = handle("¿Qué hora es?", bridge, conn=SimpleConn({"clawdin_intents": {"enabled": False}}))
    assert handled is False


def test_wake_word_greeting_says_the_wake_reply_and_listens():
    bridge = FakeBridge()
    conn = SimpleConn({"clawdin_intents": {"wake_reply": "¿Eze?"}})
    handled, _ = handle(xiaozhi_hook.WAKE_GREETING_TEXT, bridge, conn=conn, engine=None)
    assert handled is True
    # Sin transcripción, sin historial y sin cerrar: dice "¿Eze?" y queda escuchando.
    assert bridge.kinds() == ["new_turn", "speak"]
    assert bridge.spoken() == ["¿Eze?"]
    assert conn.close_after_chat is False


def test_wake_word_greeting_without_reply_stays_quiet():
    bridge = FakeBridge()
    handled, _ = handle("嘿，你好呀", bridge, conn=SimpleConn({"clawdin_intents": {"wake_reply": ""}}))
    assert handled is True
    assert bridge.kinds() == ["finish_silent"]


def test_session_state_lives_on_the_connection():
    bridge = FakeBridge()
    conn = SimpleConn()
    handle("Poné un timer", bridge, conn=conn)
    assert isinstance(getattr(conn, xiaozhi_hook.SESSION_ATTR), SessionState)
    assert bridge.spoken() == ["🤔 ¿De cuánto tiempo?"]
    handle("diez minutos", bridge, conn=conn)
    assert bridge.tools() == [("self.timer.start", {"seconds": 600})]


def test_extract_path_and_unwrap():
    assert xiaozhi_hook.extract_path('{"audio_speaker": {"volume": 70}}', ("audio_speaker", "volume")) == 70
    assert xiaozhi_hook.extract_path({"screen": {}}, ("screen", "brightness")) is None
    assert xiaozhi_hook.extract_path("no json", ("a",)) is None
    assert xiaozhi_hook.unwrap_mcp_result({"content": [{"type": "text", "text": "true"}], "isError": False}) == "true"
    with pytest.raises(RuntimeError):
        xiaozhi_hook.unwrap_mcp_result({"isError": True, "content": []})


# =================================================================== 2. real bridge + patched upstream


def _remove_punctuation_and_length(text):
    full = "！＂＃＄％＆＇（）＊＋，－。／：；＜＝＞？＠［＼］＾＿｀｛｜｝～"
    half = r'!"#$%&\'()*+,-./:;<=>?@[\]^_`{|}~'
    result = "".join(c for c in text if c not in full and c not in half and c not in " 　")
    return len(result), result


class FakeMCPClient:
    """Mirror of upstream MCPClient's public surface."""

    def __init__(self, listed_tools):
        self.tools = {re.sub(r"[^a-zA-Z0-9_\-]", "_", n): {"name": n} for n in listed_tools}
        self.call_results = {}
        self.next_id = 10

    async def is_ready(self):
        return True

    def has_tool(self, name):
        return name in self.tools

    async def get_next_id(self):
        self.next_id += 1
        return self.next_id

    async def register_call_result_future(self, id, future):
        self.call_results[id] = future

    async def resolve_call_result(self, id, result):
        fut = self.call_results.pop(id, None)
        if fut and not fut.done():
            fut.set_result(result)

    async def reject_call_result(self, id, exc):
        fut = self.call_results.pop(id, None)
        if fut and not fut.done():
            fut.set_exception(exc)

    async def cleanup_call_result(self, id):
        self.call_results.pop(id, None)


class FakeDevice:
    """Answers MCP tools/call like the firmware would (asynchronously)."""

    STOCK = ["self.get_device_status", "self.audio_speaker.set_volume", "self.screen.set_brightness"]

    def __init__(self, hidden_tools=("self.clawdin.start_pomodoro", "self.game.start", "self.timer.start"), silent=False):
        self.hidden_tools = set(hidden_tools)
        self.silent = silent
        self.volume = 40
        self.calls = []

    def run_tool(self, name, args):
        self.calls.append((name, dict(args)))
        if name == "self.get_device_status":
            return json.dumps({"audio_speaker": {"volume": self.volume}, "screen": {"brightness": 70}})
        if name == "self.audio_speaker.set_volume":
            self.volume = args["volume"]
        return "true"

    def on_raw_message(self, conn, payload):
        if self.silent:
            return
        name = payload["params"]["name"]
        call_id = payload["id"]
        client = conn.mcp_client
        loop = asyncio.get_running_loop()
        if name in self.hidden_tools or name in self.STOCK:
            result = {"content": [{"type": "text", "text": self.run_tool(name, payload["params"]["arguments"])}], "isError": False}
            loop.call_soon(lambda: asyncio.ensure_future(client.resolve_call_result(call_id, result)))
        else:
            loop.call_soon(lambda: asyncio.ensure_future(client.reject_call_result(call_id, RuntimeError("Unknown tool: " + name))))


class FakeTTS:
    def __init__(self):
        self.queue = []
        self.spoken = []
        self.stored = {}
        outer = self

        class Q:
            def put(self, item):
                outer.queue.append(item)

        self.tts_text_queue = Q()

    def store_tts_text(self, sentence_id, text):
        self.stored[sentence_id] = text

    def tts_one_sentence(self, conn, content_type, content_detail=None, content_file=None, sentence_id=None):
        self.spoken.append((sentence_id, content_detail))


class FakeLogger:
    def __init__(self, sink):
        self.sink = sink

    def bind(self, **kw):
        return self

    def __getattr__(self, level):
        return lambda msg: self.sink.append((level, msg))


class FakeDialogue:
    def __init__(self):
        self.messages = []

    def put(self, msg):
        self.messages.append((msg.role, msg.content))


class XiaozhiConn:
    def __init__(self, device, listed=FakeDevice.STOCK, mcp=True, config=None):
        self.config = config if config is not None else {"clawdin_intents": {"device_tool_timeout_s": 0.5}}
        self.logs = []
        self.logger = FakeLogger(self.logs)
        self.cmd_exit = ["退出"]
        self.intent_type = "function_call"
        self.features = {"mcp": True, "emoji": True}
        self.tts = FakeTTS()
        self.dialogue = FakeDialogue()
        self.mcp_client = FakeMCPClient(listed) if mcp else None
        self.device = device
        self.close_after_chat = False
        self.closed = False
        self.sentence_id = None
        self.client_abort = False
        self.client_is_speaking = False
        self.session_id = "s1"
        self.events = []

    async def close(self, ws=None):
        self.closed = True


@pytest.fixture
def xiaozhi(monkeypatch, tmp_path):
    """Install stub xiaozhi modules and load the PATCHED upstream intentHandler.py."""
    if not INTENT_HANDLER.exists():
        pytest.skip("third_party/xiaozhi-esp32-server no está")

    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__path__ = []
        for k, v in attrs.items():
            setattr(m, k, v)
        monkeypatch.setitem(sys.modules, name, m)
        return m

    for pkg in ["core", "core.handle", "core.utils", "core.providers", "core.providers.tts",
                "core.providers.tts.dto", "core.providers.tools", "core.providers.tools.device_mcp", "plugins_func"]:
        mod(pkg)

    class Message:
        def __init__(self, role, content=None, **kw):
            self.role, self.content = role, content

    class SentenceType(Enum):
        FIRST = "FIRST"
        MIDDLE = "MIDDLE"
        LAST = "LAST"

    class ContentType(Enum):
        TEXT = "TEXT"
        FILE = "FILE"
        ACTION = "ACTION"

    @dataclass
    class TTSMessageDTO:
        sentence_id: str
        sentence_type: SentenceType
        content_type: ContentType
        content_detail: str = None
        content_file: str = None

    class Action(Enum):
        ERROR = -1
        NOTFOUND = 0
        NONE = 1
        RESPONSE = 2
        REQLLM = 3

    class ActionResponse:
        def __init__(self, action, result=None, response=None):
            self.action, self.result, self.response = action, result, response

    async def checkWakeupWords(conn, text):
        return False

    async def send_stt_message(conn, text):
        conn.events.append(("stt", text))
        conn.client_is_speaking = True

    async def send_tts_message(conn, state, text=None):
        conn.events.append(("tts", state))

    async def get_emotion(conn, text):
        emoji = next((c for c in text if c in EMOJI_MAP), "🙂")
        conn.events.append(("llm_emotion", emoji, EMOJI_MAP.get(emoji, "happy")))

    async def handleAbortMessage(conn):
        conn.events.append(("abort",))
        conn.client_abort = True

    async def call_mcp_tool(conn, mcp_client, tool_name, args="{}", timeout=30):
        conn.events.append(("call_mcp_tool", tool_name, dict(args), timeout))
        actual = mcp_client.tools[tool_name]["name"]
        return conn.device.run_tool(actual, args)

    async def send_mcp_message(conn, payload):
        conn.events.append(("send_mcp", payload))
        conn.device.on_raw_message(conn, payload)

    mod("core.utils.dialogue", Message=Message)
    mod("core.providers.tts.dto.dto", SentenceType=SentenceType, ContentType=ContentType, TTSMessageDTO=TTSMessageDTO)
    mod("core.handle.helloHandle", checkWakeupWords=checkWakeupWords)
    mod("plugins_func.register", Action=Action, ActionResponse=ActionResponse)
    mod("core.handle.sendAudioHandle", send_stt_message=send_stt_message, send_tts_message=send_tts_message)
    mod("core.handle.reportHandle", enqueue_tool_report=lambda *a, **k: None)
    mod(
        "core.utils.util",
        remove_punctuation_and_length=_remove_punctuation_and_length,
        sanitize_tool_name=lambda name: re.sub(r"[^a-zA-Z0-9_\-一-鿿]", "_", name),
    )
    text_utils = mod("core.utils.textUtils", get_emotion=get_emotion)
    sys.modules["core.utils"].textUtils = text_utils
    mod("core.handle.abortHandle", handleAbortMessage=handleAbortMessage)
    mod("core.providers.tools.device_mcp.mcp_handler", call_mcp_tool=call_mcp_tool, send_mcp_message=send_mcp_message)

    source = INTENT_HANDLER.read_bytes().decode("utf-8").replace("\r\n", "\n")
    patched = tmp_path / "intentHandler_patched.py"
    patched.write_text(apply_patch.patch_source(source), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("patched_intent_handler", patched)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    xiaozhi_hook._ENGINES.clear()
    yield module
    xiaozhi_hook._ENGINES.clear()


def call_upstream(module, conn, text):
    async def go():
        handled = await module.handle_user_intent(conn, text)
        await drain_background()
        return handled

    return run(go())


def test_patched_upstream_answers_time_without_llm(xiaozhi):
    conn = XiaozhiConn(FakeDevice())
    assert call_upstream(xiaozhi, conn, "¿Qué hora es?") is True
    assert conn.events[0] == ("stt", "¿Qué hora es?")
    assert ("llm_emotion", "🙂", "happy") in conn.events
    (sid, text), = conn.tts.spoken
    assert sid == conn.sentence_id and re.match(r"🙂 (Son las|Es la) ", text)
    first, last = conn.tts.queue[0], conn.tts.queue[-1]
    assert first.sentence_type.name == "FIRST" and last.sentence_type.name == "LAST"
    assert conn.tts.stored[sid] == text
    assert conn.dialogue.messages == [("user", "¿Qué hora es?"), ("assistant", text)]


def test_patched_upstream_lets_llm_handle_the_rest(xiaozhi):
    conn = XiaozhiConn(FakeDevice())
    assert call_upstream(xiaozhi, conn, "Contame un chiste") is False
    assert call_upstream(xiaozhi, conn, "¿Qué hora es en Japón?") is False
    assert conn.events == [] and conn.tts.spoken == []


def test_patched_upstream_speaker_json_payload(xiaozhi):
    conn = XiaozhiConn(FakeDevice())
    payload = json.dumps({"speaker": "Eze", "content": "¿Qué día es hoy?"}, ensure_ascii=False)
    assert call_upstream(xiaozhi, conn, payload) is True
    assert conn.events[0] == ("stt", "¿Qué día es hoy?")


def test_listed_device_tool_goes_through_call_mcp_tool(xiaozhi):
    device = FakeDevice()
    conn = XiaozhiConn(device)
    assert call_upstream(xiaozhi, conn, "Subí el volumen") is True
    calls = [e for e in conn.events if e[0] == "call_mcp_tool"]
    assert [c[1] for c in calls] == ["self_get_device_status", "self_audio_speaker_set_volume"]
    assert calls[1][2] == {"volume": 60}
    assert device.volume == 60
    assert conn.tts.spoken[0][1] == "🙂 Listo, volumen al 60."


def test_hidden_device_tool_uses_raw_jsonrpc(xiaozhi):
    device = FakeDevice()
    conn = XiaozhiConn(device)
    assert call_upstream(xiaozhi, conn, "Poné un pomodoro") is True
    sent = [e[1] for e in conn.events if e[0] == "send_mcp"]
    assert sent and sent[0]["method"] == "tools/call"
    assert sent[0]["params"] == {"name": "self.clawdin.start_pomodoro", "arguments": {"minutes": 25}}
    assert device.calls == [("self.clawdin.start_pomodoro", {"minutes": 25})]
    assert conn.tts.spoken[0][1].startswith("😌 Pomodoro de 25 minutos")
    assert conn.close_after_chat is True


def test_missing_device_tool_says_not_yet(xiaozhi):
    conn = XiaozhiConn(FakeDevice(hidden_tools=()))
    assert call_upstream(xiaozhi, conn, "Juguemos a la viborita") is True
    assert conn.tts.spoken[0][1] == "😳 Uy, eso todavía no lo sé hacer."
    assert conn.mcp_client.call_results == {}


def test_device_timeout_speaks_failure(xiaozhi):
    conn = XiaozhiConn(FakeDevice(silent=True), config={"clawdin_intents": {"device_tool_timeout_s": 0.05}})
    assert call_upstream(xiaozhi, conn, "Poné un timer de 5 minutos") is True
    assert conn.tts.spoken[0][1] == "😔 Uy, no pude poner el timer."
    assert conn.mcp_client.call_results == {}


def test_no_mcp_on_device(xiaozhi):
    conn = XiaozhiConn(FakeDevice(), mcp=False)
    assert call_upstream(xiaozhi, conn, "Poné un pomodoro") is True
    assert conn.tts.spoken[0][1] == "😔 Uy, no pude arrancar el pomodoro."


def test_callate_aborts_and_closes(xiaozhi):
    conn = XiaozhiConn(FakeDevice())
    assert call_upstream(xiaozhi, conn, "Callate") is True
    assert conn.events == [("abort",)]
    assert conn.closed is True and conn.tts.spoken == []


def test_chau_closes_after_speaking(xiaozhi):
    conn = XiaozhiConn(FakeDevice())
    assert call_upstream(xiaozhi, conn, "Bueno, chau") is True
    assert conn.close_after_chat is True and conn.closed is False
    assert conn.tts.spoken[0][1].startswith("😉 ")


# =================================================================== 3. upstream contract


def _defs(path: Path) -> dict[str, ast.AST]:
    tree = ast.parse(path.read_bytes().decode("utf-8"))
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out[node.name] = node
        elif isinstance(node, ast.ClassDef):
            out[node.name] = node
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    out[f"{node.name}.{sub.name}"] = sub
    return out


def _params(node) -> list[str]:
    return [a.arg for a in node.args.args]


@needs_upstream
def test_upstream_contract_signatures():
    send = _defs(UPSTREAM / "core/handle/sendAudioHandle.py")
    assert isinstance(send["send_stt_message"], ast.AsyncFunctionDef) and _params(send["send_stt_message"]) == ["conn", "text"]
    assert _params(send["send_tts_message"])[:3] == ["conn", "state", "text"]
    abort = _defs(UPSTREAM / "core/handle/abortHandle.py")
    assert _params(abort["handleAbortMessage"]) == ["conn"]
    text_utils = _defs(UPSTREAM / "core/utils/textUtils.py")
    assert isinstance(text_utils["get_emotion"], ast.AsyncFunctionDef) and _params(text_utils["get_emotion"]) == ["conn", "text"]
    mcp = _defs(UPSTREAM / "core/providers/tools/device_mcp/mcp_handler.py")
    assert _params(mcp["call_mcp_tool"]) == ["conn", "mcp_client", "tool_name", "args", "timeout"]
    assert _params(mcp["send_mcp_message"]) == ["conn", "payload"]
    for method in ["is_ready", "has_tool", "get_next_id", "register_call_result_future", "cleanup_call_result",
                   "resolve_call_result", "reject_call_result"]:
        assert f"MCPClient.{method}" in mcp, method
    util = _defs(UPSTREAM / "core/utils/util.py")
    assert _params(util["sanitize_tool_name"]) == ["name"]
    base = _defs(UPSTREAM / "core/providers/tts/base.py")
    one = next(v for k, v in base.items() if k.endswith(".tts_one_sentence"))
    assert "sentence_id" in _params(one) and "content_detail" in _params(one)
    assert any(k.endswith(".store_tts_text") for k in base)
    dto_src = (UPSTREAM / "core/providers/tts/dto/dto.py").read_text(encoding="utf-8")
    for field in ["sentence_id", "sentence_type", "content_type", "content_detail"]:
        assert field in dto_src
    dialogue = _defs(UPSTREAM / "core/utils/dialogue.py")
    assert _params(dialogue["Message.__init__"])[1:3] == ["role", "content"]


@needs_upstream
def test_upstream_emoji_map_matches_ours():
    tree = ast.parse((UPSTREAM / "core/utils/textUtils.py").read_text(encoding="utf-8"))
    upstream_map = next(
        ast.literal_eval(n.value) for n in tree.body
        if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "EMOJI_MAP" for t in n.targets)
    )
    assert upstream_map == EMOJI_MAP


@needs_upstream
def test_upstream_flow_skips_llm_when_intent_handled():
    src = (UPSTREAM / "core/handle/receiveAudioHandle.py").read_bytes().decode("utf-8")
    i_intent = src.index("intent_handled = await handle_user_intent(conn, actual_text)")
    i_return = src.index("if intent_handled:", i_intent)
    i_chat = src.index("conn.executor.submit(conn.chat", i_return)
    assert i_intent < i_return < i_chat
    # XiaozhiBridge.chat repeats the end of startToChat for the weather fallback.
    tail = src[i_return:i_chat + 60]
    assert "conn.client_abort = False" in tail and "conn.executor.submit(conn.chat, actual_text)" in tail
    conn_defs = _defs(UPSTREAM / "core/connection.py")
    assert _params(conn_defs["ConnectionHandler.chat"])[:2] == ["self", "query"]
    conn_src = (UPSTREAM / "core/connection.py").read_bytes().decode("utf-8")
    assert "self.executor = " in conn_src
    send_src = (UPSTREAM / "core/handle/sendAudioHandle.py").read_bytes().decode("utf-8")
    assert "if conn.close_after_chat:" in send_src and "await conn.close()" in send_src


# =================================================================== 4. apply_patch.py


@needs_upstream
def test_patch_inserted_before_function_call_shortcut():
    source = INTENT_HANDLER.read_bytes().decode("utf-8").replace("\r\n", "\n")
    patched = apply_patch.patch_source(source)
    compile(patched, "intentHandler.py", "exec")
    assert patched.index("checkWakeupWords(conn, filtered_text)") < patched.index("handle_clawdin_intent(conn, text)")
    assert patched.index("handle_clawdin_intent(conn, text)") < patched.index('if conn.intent_type == "function_call":')
    assert apply_patch.patch_source(patched) == patched  # idempotent
    assert apply_patch.revert_source(patched) == source


@needs_upstream
def test_patch_file_matches_generator():
    added = [l[1:] for l in PATCH_FILE.read_text(encoding="utf-8").splitlines()
             if l.startswith("+") and not l.startswith("+++")]
    expected = [""] + apply_patch.hook_block().rstrip("\n").split("\n")
    assert added == expected


def _fake_server(tmp_path, crlf):
    target = tmp_path / "xs" / "core" / "handle" / "intentHandler.py"
    target.parent.mkdir(parents=True)
    src = INTENT_HANDLER.read_bytes().decode("utf-8").replace("\r\n", "\n")
    target.write_bytes((src.replace("\n", "\r\n") if crlf else src).encode("utf-8"))
    return tmp_path / "xs", target, src


@needs_upstream
@pytest.mark.parametrize("crlf", [False, True], ids=["lf", "crlf"])
def test_apply_patch_cli(tmp_path, crlf):
    server, target, original = _fake_server(tmp_path, crlf)
    script = SERVER_DIR / "clawdin" / "intents" / "deploy" / "apply_patch.py"
    py = sys.executable

    assert subprocess.run([py, str(script), str(server), "--check"], capture_output=True).returncode == 1
    assert subprocess.run([py, str(script), str(server)], capture_output=True).returncode == 0
    raw = target.read_bytes().decode("utf-8")
    assert ("\r\n" in raw) == crlf
    assert apply_patch.BEGIN in raw
    assert (target.parent / "intentHandler.py.clawdin-orig").exists()
    assert subprocess.run([py, str(script), str(server), "--check"], capture_output=True).returncode == 0
    assert subprocess.run([py, str(script), str(server)], capture_output=True).returncode == 0  # idempotent
    assert target.read_bytes().decode("utf-8").count(apply_patch.BEGIN) == 1
    assert subprocess.run([py, str(script), str(server), "--revert"], capture_output=True).returncode == 0
    assert target.read_bytes().decode("utf-8").replace("\r\n", "\n") == original


def test_apply_patch_add_path_and_missing_anchor():
    block = apply_patch.hook_block("/opt/clawdin/server")
    assert "_clawdin_sys.path.insert(0, '/opt/clawdin/server')" in block
    with pytest.raises(SystemExit):
        apply_patch.patch_source("async def handle_user_intent(conn, text):\n    return False\n")
