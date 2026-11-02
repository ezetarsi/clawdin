"""Hook for xiaozhi-server: answer deterministic intents before the LLM.

Plugged into core/handle/intentHandler.py::handle_user_intent (see
deploy/apply_patch.py), right after the exit-command and wake-word checks:

    if await handle_clawdin_intent(conn, text):
        return True          # startToChat() stops here: conn.chat() never runs

For a matched utterance the hook
  1. starts a new turn (sentence_id) and sends the STT text to the device,
     or aborts the current speech for "callate";
  2. in a background task (so device MCP replies, which arrive through the
     same websocket loop, are never blocked) runs the device tool calls,
     sends the emotion message and queues the reply into conn.tts, which is
     the configured TTS (Clawdin's robot voice);
  3. ends the session afterwards when the intent asks for it.

Matching never touches the network. The weather (Open-Meteo, up to a few
seconds) is fetched in the background task too, after the transcript was
sent; if the place is unknown there, the turn goes to the LLM (conn.chat).

Everything that touches xiaozhi internals lives in XiaozhiBridge and is
imported lazily, so this module imports fine outside the server (tests).
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import uuid
from typing import Any, Optional

from .config import IntentsConfig
from .engine import ClawdinIntents, SessionState
from .result import DeviceToolCall, IntentResult, ToolOutcome, is_unsupported_tool_error

TAG = "clawdin.intents"
CONFIG_KEY = "clawdin_intents"
SESSION_ATTR = "clawdin_intent_session"

_py_logger = logging.getLogger(TAG)
_ENGINES: dict[str, ClawdinIntents] = {}
_BACKGROUND: set[asyncio.Task] = set()

# With enable_greeting, xiaozhi-server 0.9.7 answers the wake word by chatting
# this fixed text (listenMessageHandler.py); the hook catches it before the LLM.
WAKE_GREETING_TEXT = "嘿，你好呀"


def get_engine(server_config: dict) -> ClawdinIntents:
    """One engine per distinct ``clawdin_intents`` section (weather cache is shared)."""
    section = (server_config or {}).get(CONFIG_KEY) or {}
    key = json.dumps(section, sort_keys=True, default=str)
    engine = _ENGINES.get(key)
    if engine is None:
        engine = ClawdinIntents(IntentsConfig.from_dict(section))
        _ENGINES[key] = engine
    return engine


def get_session(conn: Any) -> SessionState:
    session = getattr(conn, SESSION_ATTR, None)
    if session is None:
        session = SessionState()
        setattr(conn, SESSION_ATTR, session)
    return session


class XiaozhiBridge:
    """Adapter over xiaozhi-server internals. Tests replace it with a fake."""

    def log(self, conn: Any, level: str, message: str) -> None:
        logger = getattr(conn, "logger", None)
        try:
            getattr(logger.bind(tag=TAG), level)(message)
        except Exception:
            getattr(_py_logger, level, _py_logger.info)(message)

    def new_turn(self, conn: Any) -> None:
        conn.sentence_id = uuid.uuid4().hex
        conn.client_abort = False

    async def send_stt(self, conn: Any, text: str) -> None:
        from core.handle.sendAudioHandle import send_stt_message

        await send_stt_message(conn, text)

    async def send_emotion(self, conn: Any, reply: str) -> None:
        if (getattr(conn, "features", None) or {}).get("emoji", True) is False:
            return
        from core.utils import textUtils

        await textUtils.get_emotion(conn, reply)

    def speak(self, conn: Any, text: str) -> None:
        """Same sequence as intentHandler.speak_txt, without touching the dialogue."""
        from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO

        sid = conn.sentence_id
        store = getattr(conn.tts, "store_tts_text", None)
        if callable(store):
            store(sid, text)
        conn.tts.tts_text_queue.put(
            TTSMessageDTO(sentence_id=sid, sentence_type=SentenceType.FIRST, content_type=ContentType.ACTION)
        )
        conn.tts.tts_one_sentence(conn, ContentType.TEXT, content_detail=text, sentence_id=sid)
        conn.tts.tts_text_queue.put(
            TTSMessageDTO(sentence_id=sid, sentence_type=SentenceType.LAST, content_type=ContentType.ACTION)
        )

    async def abort(self, conn: Any) -> None:
        from core.handle.abortHandle import handleAbortMessage

        await handleAbortMessage(conn)

    async def finish_silent(self, conn: Any) -> None:
        from core.handle.sendAudioHandle import send_tts_message

        await send_tts_message(conn, "stop", None)

    async def close(self, conn: Any) -> None:
        await conn.close()

    def chat(self, conn: Any, text: str) -> None:
        """Hand the turn to the LLM, like the end of upstream startToChat (STT already sent)."""
        conn.client_abort = False
        conn.executor.submit(conn.chat, text)

    def record(self, conn: Any, role: str, content: str) -> None:
        from core.utils.dialogue import Message

        conn.dialogue.put(Message(role=role, content=content))

    async def call_tool(self, conn: Any, name: str, arguments: dict, timeout: float) -> Any:
        """Call a device-side MCP tool by its firmware name (e.g. "self.clawdin.start_pomodoro").

        Tools listed by the device go through upstream call_mcp_tool. Tools the
        device registered as user-only (hidden from the LLM to save tokens) are
        not in mcp_client.tools, so they are called with a raw JSON-RPC request.
        """
        from core.providers.tools.device_mcp.mcp_handler import call_mcp_tool, send_mcp_message
        from core.utils.util import sanitize_tool_name

        mcp_client = getattr(conn, "mcp_client", None)
        if mcp_client is None or not await mcp_client.is_ready():
            raise RuntimeError("el dispositivo no tiene MCP listo")
        sanitized = sanitize_tool_name(name)
        if mcp_client.has_tool(sanitized):
            return await call_mcp_tool(conn, mcp_client, sanitized, dict(arguments), timeout=max(1, math.ceil(timeout)))

        call_id = await mcp_client.get_next_id()
        future = asyncio.get_running_loop().create_future()
        await mcp_client.register_call_result_future(call_id, future)
        await send_mcp_message(
            conn,
            {
                "jsonrpc": "2.0",
                "id": call_id,
                "method": "tools/call",
                "params": {"name": name, "arguments": dict(arguments)},
            },
        )
        try:
            raw = await asyncio.wait_for(future, timeout=timeout)
        except BaseException:
            await mcp_client.cleanup_call_result(call_id)
            raise
        return unwrap_mcp_result(raw)


def unwrap_mcp_result(raw: Any) -> Any:
    """MCP tools/call result -> text (same rules as upstream call_mcp_tool)."""
    if isinstance(raw, dict):
        if raw.get("isError") is True:
            raise RuntimeError(f"la herramienta devolvió error: {raw.get('error') or raw.get('content')}")
        content = raw.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict) and "text" in content[0]:
            return content[0]["text"]
    return raw if isinstance(raw, str) else json.dumps(raw)


def extract_path(raw: Any, path: tuple[str, ...]) -> Optional[int]:
    """Read e.g. ("audio_speaker", "volume") from self.get_device_status output."""
    data = raw
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except (ValueError, TypeError):
            return None
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return None
        data = data[key]
    try:
        return int(round(float(data)))
    except (TypeError, ValueError):
        return None


async def run_tool_call(conn: Any, call: DeviceToolCall, bridge: XiaozhiBridge, timeout: float) -> ToolOutcome:
    arguments = dict(call.arguments)
    previous = None
    if call.adjust is not None:
        try:
            status = await bridge.call_tool(conn, call.status_tool, {}, timeout)
            previous = extract_path(status, call.adjust.status_path)
        except Exception as exc:  # status unavailable: use the fallback value
            bridge.log(conn, "warning", f"no pude leer el estado del dispositivo: {exc}")
        arguments[call.adjust.argument] = call.adjust.resolve(previous)
    try:
        result = await bridge.call_tool(conn, call.name, arguments, timeout)
        return ToolOutcome(call, True, arguments, result=result, previous=previous)
    except Exception as exc:
        bridge.log(conn, "warning", f"falló {call.name}: {exc}")
        return ToolOutcome(call, False, arguments, error=str(exc) or type(exc).__name__, previous=previous)


async def execute_result(
    conn: Any,
    text: str,
    result: IntentResult,
    bridge: XiaozhiBridge,
    config: IntentsConfig,
    turn_id: Optional[str] = None,
) -> str:
    """Run tool calls, then speak (or stay quiet) and close if needed. Returns the reply."""
    try:
        outcomes = [
            await run_tool_call(conn, call, bridge, config.device_tool_timeout_s) for call in result.tool_calls
        ]
        for outcome in outcomes:
            if not outcome.ok and is_unsupported_tool_error(outcome.error):
                get_session(conn).unsupported_tools.add(outcome.call.name)
        reply = result.final_reply(outcomes)
        if turn_id is not None and getattr(conn, "sentence_id", None) != turn_id:
            # The user already said something else while the device tools ran:
            # do not talk over the new turn.
            bridge.log(conn, "info", f"turno viejo, no digo: {reply!r}")
            return ""
        if reply:
            if config.record_in_dialogue:
                bridge.record(conn, "user", text)
                bridge.record(conn, "assistant", reply)
            if result.end_session:
                conn.close_after_chat = True  # closed by sendAudioMessage after the LAST chunk
            await bridge.send_emotion(conn, reply)
            bridge.speak(conn, reply)
        else:
            if not result.stop_speaking:
                await bridge.finish_silent(conn)
            if result.end_session:
                await bridge.close(conn)
        return reply
    except Exception as exc:
        bridge.log(conn, "error", f"error ejecutando intent {result.intent}: {exc}")
        try:
            await bridge.finish_silent(conn)
        except Exception:
            pass
        return ""


async def run_deferred(
    conn: Any,
    text: str,
    result: IntentResult,
    bridge: XiaozhiBridge,
    config: IntentsConfig,
    turn_id: Optional[str] = None,
) -> str:
    """Build a network-bound reply (weather) and speak it, or fall back to the LLM."""
    try:
        built = await result.deferred()
    except Exception as exc:
        bridge.log(conn, "error", f"error armando intent {result.intent}: {exc}")
        built = None
    if turn_id is not None and getattr(conn, "sentence_id", None) != turn_id:
        bridge.log(conn, "info", f"turno viejo, descarto {result.intent}")
        return ""
    if built is None or not built.skip_llm:
        bridge.log(conn, "info", f"intent {result.intent} sin respuesta propia, sigue el LLM")
        try:
            bridge.chat(conn, text)
        except Exception as exc:
            bridge.log(conn, "error", f"no pude pasarle el turno al LLM: {exc}")
            try:
                await bridge.finish_silent(conn)
            except Exception:
                pass
        return ""
    bridge.log(conn, "info", f"intent determinista {built.intent}: {built.reply!r}")
    return await execute_result(conn, text, built, bridge, config, turn_id)


async def answer_wake_word(conn: Any, config: IntentsConfig, bridge: XiaozhiBridge) -> bool:
    """Says wake_reply ("¿Eze?") and leaves the device listening, or stays quiet."""
    if not config.wake_reply:
        await bridge.finish_silent(conn)
        return True
    bridge.log(conn, "info", f"palabra de activación: {config.wake_reply!r}")
    bridge.new_turn(conn)
    bridge.speak(conn, config.wake_reply)
    return True


async def handle_clawdin_intent(
    conn: Any,
    text: str,
    bridge: Optional[XiaozhiBridge] = None,
    engine: Optional[ClawdinIntents] = None,
) -> bool:
    """True when the utterance was handled here and must NOT reach the LLM."""
    bridge = bridge or XiaozhiBridge()
    try:
        engine = engine or get_engine(getattr(conn, "config", None) or {})
        if not engine.config.enabled:
            return False
        if text.strip() == WAKE_GREETING_TEXT:
            return await answer_wake_word(conn, engine.config, bridge)
        result = await engine.handle(text, get_session(conn), defer_network=True)
    except Exception as exc:  # never break the conversation: fall back to the LLM
        bridge.log(conn, "error", f"clawdin intents falló, sigue el LLM: {exc}")
        return False
    if result is None or not result.skip_llm:
        return False

    if result.deferred is None:
        bridge.log(conn, "info", f"intent determinista {result.intent}: {result.reply!r}")
    turn_id = None
    if result.stop_speaking:
        await bridge.abort(conn)
    else:
        bridge.new_turn(conn)
        turn_id = getattr(conn, "sentence_id", None)
        await bridge.send_stt(conn, text)

    if result.deferred is not None:
        job = run_deferred(conn, text, result, bridge, engine.config, turn_id)
    else:
        job = execute_result(conn, text, result, bridge, engine.config, turn_id)
    task = asyncio.create_task(job)
    _BACKGROUND.add(task)
    task.add_done_callback(_BACKGROUND.discard)
    return True
