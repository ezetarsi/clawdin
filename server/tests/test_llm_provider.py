"""Proveedor Claude con el cliente de Anthropic simulado (sin red, sin API key real)."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx2
import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.llm import persona  # noqa: E402
from clawdin.llm.provider import (  # noqa: E402
    ClaudeLLMProvider,
    LLMProvider,
    classify_error,
    min_cacheable_tokens,
    resolve_api_key,
)
from clawdin.llm.testing import (  # noqa: E402
    FakeClient,
    api_error,
    make_client,
    message_end,
    message_start,
    sse_body,
    text_block,
    text_response,
    thinking_block,
    tool_block,
)

XIAOZHI_DIR = SERVER_DIR.parent / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server"
SAMPLING_KEYS = {"temperature", "top_p", "top_k"}

DIRECT_ANSWER_TOOL = {
    "type": "function",
    "function": {
        "name": "direct_answer",
        "description": "直接回复",
        "parameters": {"type": "object", "properties": {"response": {"type": "string"}}, "required": ["response"]},
    },
}
WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Clima de una ciudad",
        "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
    },
}


def _server_system_prompt() -> str:
    # Lo que produciría el PromptManager del server con nuestra plantilla.
    return persona.render_template(
        persona.load_template(),
        {
            "base_prompt": persona.CLAWDIN_IDENTITY,
            "current_time": "10:30",
            "today_date": "2026-10-04",
            "today_weekday": "星期日",
        },
    )


CJK_RE = re.compile(r"[\u3000-\u9fff\uf900-\ufaff]")


def _without_date_line(text: str) -> str:
    return re.sub(r"^- Fecha de hoy: .*$", "", text, flags=re.MULTILINE)


def _dialogue(*turns: dict) -> list[dict]:
    return [{"role": "system", "content": _server_system_prompt()}, *turns]


def _provider(*responses, **config) -> tuple[ClaudeLLMProvider, object]:
    client, transport = make_client(*responses)
    return ClaudeLLMProvider({"model_name": "claude-haiku-4-5", **config}, client=client), transport


def _merge_tool_calls_replica(tool_calls_list: list, tools_call) -> None:
    """Réplica de ConnectionHandler._merge_tool_calls (test_replica_merge_matches_upstream la compara)."""
    for tool_call in tools_call:
        tool_index = getattr(tool_call, "index", None)
        if tool_index is None:
            tool_index = len(tool_calls_list) if tool_call.function.name else max(len(tool_calls_list) - 1, 0)
        if tool_index >= len(tool_calls_list):
            tool_calls_list.append({"id": "", "name": "", "arguments": ""})
        if tool_call.id:
            tool_calls_list[tool_index]["id"] = tool_call.id
        if tool_call.function.name:
            tool_calls_list[tool_index]["name"] = tool_call.function.name
        if tool_call.function.arguments:
            tool_calls_list[tool_index]["arguments"] += tool_call.function.arguments


def consume_like_server(generator) -> dict:
    """Réplica del bucle de ConnectionHandler.chat (modo function_call) para consumir el stream."""
    tool_call_flag = False
    tool_calls_list: list[dict] = []
    content_arguments = ""
    spoken: list[str] = []
    emotion_chunk = None
    for response in generator:
        content, tools_call = response
        if "content" in response:  # rareza del server: rompe si el texto es exactamente "content"
            content = response["content"]
            tools_call = None
        if content is not None and len(content) > 0:
            content_arguments += content
        if not tool_call_flag and content_arguments.startswith("<tool_call>"):
            tool_call_flag = True
        if tools_call is not None and len(tools_call) > 0:
            tool_call_flag = True
            _merge_tool_calls_replica(tool_calls_list, tools_call)
        if emotion_chunk is None and content is not None and content.strip():
            emotion_chunk = content
        if content and not tool_call_flag:
            spoken.append(content)
    for call in tool_calls_list:
        json.loads(call.get("arguments") or "{}")  # el server lo hace sin try/except
    return {"spoken": spoken, "text": "".join(spoken), "tool_calls": tool_calls_list, "emotion_chunk": emotion_chunk}


def _load_server_text_utils():
    path = XIAOZHI_DIR / "core" / "utils" / "textUtils.py"
    if not path.exists():
        pytest.skip("No está el código de xiaozhi-server en third_party")
    spec = importlib.util.spec_from_file_location("xiaozhi_text_utils_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # third_party es de sólo lectura
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def _server_emotion(chunk: str) -> str:
    """Corre textUtils.get_emotion del server con una conexión falsa y devuelve la emoción enviada."""
    text_utils = _load_server_text_utils()
    sent: list[str] = []

    class _WebSocket:
        async def send(self, payload):
            sent.append(payload)

    conn = SimpleNamespace(websocket=_WebSocket(), session_id="s1", logger=None)
    asyncio.run(text_utils.get_emotion(conn, chunk))
    return json.loads(sent[0])["emotion"]


# ---------------------------------------------------------------------------
# Streaming de texto
# ---------------------------------------------------------------------------


def test_llm_provider_name_matches_xiaozhi_loader():
    assert LLMProvider is ClaudeLLMProvider


def test_xiaozhi_shim_exposes_the_provider(monkeypatch):
    shim = SERVER_DIR / "clawdin" / "llm" / "xiaozhi_shim" / "clawdin_claude.py"
    monkeypatch.setenv("CLAWDIN_SERVER_DIR", str(SERVER_DIR))
    spec = importlib.util.spec_from_file_location("clawdin_claude_shim_for_tests", shim)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.LLMProvider is ClaudeLLMProvider


def test_streams_text_chunks_in_order():
    provider, transport = _provider(text_response("😆 ¡Ja, ja", ", ja!", " Ese estuvo buenísimo."))

    chunks = list(provider.response("sesion", _dialogue({"role": "user", "content": "¿Qué le dice un pez a otro? Nada."})))

    assert chunks == ["😆 ¡Ja, ja", ", ja!", " Ese estuvo buenísimo."]
    body = transport.last
    assert body["model"] == "claude-haiku-4-5"
    assert body["max_tokens"] == 200
    assert body["stream"] is True
    assert body["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "¿Qué le dice un pez a otro? Nada."}]}
    ]
    assert body["system"].startswith(persona.PERSONA_SIGNATURE)
    assert "tools" not in body


def test_laugh_reply_maps_to_laughing_emotion_in_server():
    provider, _ = _provider(text_response("😆", " ¡Ja, ja, ja!"))
    result = consume_like_server(provider.response_with_functions("s", _dialogue({"role": "user", "content": "chiste"}), []))
    assert result["emotion_chunk"] == "😆"
    assert _server_emotion(result["emotion_chunk"]) == "laughing"


def test_no_sampling_params_are_sent_by_default():
    provider, transport = _provider(text_response("🙂 Hola."), text_response('{"ok": true}'))

    list(provider.response("s", _dialogue({"role": "user", "content": "hola"}), temperature=0.9))
    # mem_local_short llama así: response_no_stream(prompt, msg, max_tokens=2000, temperature=0.2)
    provider.response_no_stream("resumí", "texto", max_tokens=2000, temperature=0.2)

    for body in transport.requests:
        assert not SAMPLING_KEYS & body.keys(), body.keys()
        assert "output_config" not in body
    assert transport.requests[1]["max_tokens"] == 2000


def test_sampling_params_are_sent_only_when_configured():
    provider, transport = _provider(text_response("🙂 Hola."), temperature=0.4, top_p="0.9")
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    assert transport.last["temperature"] == 0.4
    assert transport.last["top_p"] == 0.9
    assert "top_k" not in transport.last


def test_response_no_stream_returns_joined_text_without_persona():
    provider, transport = _provider(text_response('{"function_call": ', '{"name": "continue_chat"}}'))
    text = provider.response_no_stream("Sos un clasificador de intención.", "hola")
    assert text == '{"function_call": {"name": "continue_chat"}}'
    assert transport.last["system"] == "Sos un clasificador de intención."


def test_thinking_blocks_are_not_spoken():
    events = [message_start(), *thinking_block(0, "pensando..."), *text_block(1, "🤔 Creo que sí."), *message_end()]
    provider, _ = _provider(events, model_name="claude-sonnet-4-6")
    assert list(provider.response("s", _dialogue({"role": "user", "content": "¿sí?"}))) == ["🤔 Creo que sí."]


def test_only_the_leading_emoji_survives():
    provider, _ = _provider(text_response("😆 ¡Ja, ja", ", ja! 🦀 Qué", " bueno 😂✨"))
    text = "".join(provider.response("s", _dialogue({"role": "user", "content": "chiste"})))
    assert text.startswith("😆 ")
    assert not any(persona.is_emoji_char(ch) for ch in text[1:]), text


def test_inner_emojis_can_be_kept_when_configured():
    provider, _ = _provider(text_response("🙂 Hola 🦀"), strip_inner_emojis=False)
    assert "".join(provider.response("s", _dialogue({"role": "user", "content": "hola"}))) == "🙂 Hola 🦀"


def test_chunk_equal_to_content_never_reaches_the_server_alone():
    provider, _ = _provider(text_response("🙂 Estoy ", "content", "o de verte."))
    chunks = list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), [WEATHER_TOOL]))
    assert all(text != "content" for text, _ in chunks)
    assert consume_like_server(iter(chunks))["text"] == "🙂 Estoy contento de verte."


def test_content_chunk_at_the_very_end_is_flushed():
    provider, _ = _provider(text_response("🙂 Hola, ", "content"))
    chunks = list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), []))
    assert all(text != "content" for text, _ in chunks)
    assert "".join(text for text, _ in chunks).rstrip() == "🙂 Hola, content"


def test_generator_closed_early_closes_the_http_stream():
    events = [
        SimpleNamespace(type="content_block_delta", index=0, delta=SimpleNamespace(type="text_delta", text="🙂 Uno")),
        SimpleNamespace(type="content_block_delta", index=0, delta=SimpleNamespace(type="text_delta", text=" dos")),
    ]
    client = FakeClient(events)
    provider = ClaudeLLMProvider({}, client=client)
    generator = provider.response("s", _dialogue({"role": "user", "content": "contá"}))
    assert next(generator) == "🙂 Uno"
    generator.close()  # el server corta cuando el usuario interrumpe (client_abort)
    assert client.messages.closed
    assert client.messages.calls[0]["stream"] is True


# ---------------------------------------------------------------------------
# Herramientas
# ---------------------------------------------------------------------------


def test_tools_are_sent_in_anthropic_format_without_direct_answer():
    provider, transport = _provider(text_response("🙂 ¡Hola!"))
    list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), [WEATHER_TOOL, DIRECT_ANSWER_TOOL]))
    assert transport.last["tools"] == [
        {
            "name": "get_weather",
            "description": "Clima de una ciudad",
            "input_schema": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
        }
    ]
    assert "tool_choice" not in transport.last


def test_only_direct_answer_means_no_tools_at_all():
    provider, transport = _provider(text_response("🙂 ¡Hola!"))
    result = consume_like_server(
        provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), [DIRECT_ANSWER_TOOL])
    )
    assert "tools" not in transport.last
    assert result["text"] == "🙂 ¡Hola!"
    assert result["tool_calls"] == []


def test_tool_call_round_trip():
    first = [
        message_start(),
        *tool_block(0, "toolu_01", "get_weather", "", '{"locat', 'ion": "Ros', 'ario"}'),
        *message_end("tool_use"),
    ]
    second = text_response("🙂 En Rosario está soleado,", " con veintidós grados.")
    provider, transport = _provider(first, second)

    dialogue = _dialogue({"role": "user", "content": "¿Qué clima hace en Rosario?"})
    result = consume_like_server(provider.response_with_functions("s", dialogue, [WEATHER_TOOL, DIRECT_ANSWER_TOOL]))

    assert result["spoken"] == []
    assert result["tool_calls"] == [{"id": "toolu_01", "name": "get_weather", "arguments": '{"location": "Rosario"}'}]

    # El server guarda la llamada y el resultado (Action.REQLLM) y vuelve a llamar con depth+1.
    call = result["tool_calls"][0]
    dialogue += [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": call["id"], "function": {"arguments": call["arguments"], "name": call["name"]}, "type": "function", "index": 0}
            ],
        },
        {"role": "tool", "tool_call_id": call["id"], "content": "Soleado, 22 °C"},
    ]
    result2 = consume_like_server(provider.response_with_functions("s", dialogue, [WEATHER_TOOL]))

    assert result2["text"] == "🙂 En Rosario está soleado, con veintidós grados."
    assert transport.last["messages"] == [
        {"role": "user", "content": [{"type": "text", "text": "¿Qué clima hace en Rosario?"}]},
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": "toolu_01", "name": "get_weather", "input": {"location": "Rosario"}}],
        },
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "Soleado, 22 °C"}]},
    ]


def test_text_before_tool_call_is_spoken_and_call_still_arrives():
    events = [
        message_start(),
        *text_block(0, "🤔 Dejame ver."),
        *tool_block(1, "toolu_02", "get_weather", '{"location": "Salta"}'),
        *message_end("tool_use"),
    ]
    provider, _ = _provider(events)
    result = consume_like_server(provider.response_with_functions("s", _dialogue({"role": "user", "content": "clima"}), [WEATHER_TOOL]))
    assert result["text"] == "🤔 Dejame ver."
    assert result["tool_calls"][0]["name"] == "get_weather"


def test_parallel_tool_calls_get_sequential_indexes():
    events = [
        message_start(),
        *text_block(0, "🙂 Va."),
        *tool_block(1, "toolu_a", "get_weather", '{"location": "Jujuy"}'),
        *tool_block(2, "toolu_b", "get_weather", '{"location": "Ushuaia"}'),
        *message_end("tool_use"),
    ]
    provider, _ = _provider(events)
    chunks = list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "clima"}), [WEATHER_TOOL]))
    tool_chunks = [calls for _, calls in chunks if calls]
    assert len(tool_chunks) == 1
    assert [call.index for call in tool_chunks[0]] == [0, 1]
    assert [call.id for call in tool_chunks[0]] == ["toolu_a", "toolu_b"]


def test_tool_names_are_mapped_back_to_the_server_name():
    original = "self.screen.设置亮度"
    tool = {"type": "function", "function": {"name": original, "parameters": {"type": "object", "properties": {"v": {"type": "integer"}}}}}
    provider, transport = _provider(text_response("🙂"))
    list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "x"}), [tool]))
    api_name = transport.last["tools"][0]["name"]
    assert api_name != original

    events = [message_start(), *tool_block(0, "toolu_9", api_name, '{"v": 10}'), *message_end("tool_use")]
    provider2, _ = _provider(events)
    result = consume_like_server(provider2.response_with_functions("s", _dialogue({"role": "user", "content": "x"}), [tool]))
    assert result["tool_calls"] == [{"id": "toolu_9", "name": original, "arguments": '{"v": 10}'}]


def test_truncated_tool_call_is_dropped_with_spoken_fallback():
    events = [
        message_start(),
        *tool_block(0, "toolu_03", "get_weather", '{"location": "Ros', close=False),
        *message_end("max_tokens"),
    ]
    provider, _ = _provider(events)
    result = consume_like_server(provider.response_with_functions("s", _dialogue({"role": "user", "content": "clima"}), [WEATHER_TOOL]))
    assert result["tool_calls"] == []
    assert result["text"] == persona.FALLBACK_MESSAGES["truncated"]


def test_history_with_tool_calls_but_no_functions_declares_stub_tools():
    """Al llegar al límite de profundidad el server llama a response() sin herramientas."""
    provider, transport = _provider(text_response("🙂 Listo."))
    dialogue = _dialogue(
        {"role": "user", "content": "clima"},
        {"role": "assistant", "tool_calls": [{"id": "t1", "function": {"name": "get_weather", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "t1", "content": "lluvia"},
    )
    list(provider.response("s", dialogue))
    assert transport.last["tool_choice"] == {"type": "none"}
    assert [tool["name"] for tool in transport.last["tools"]] == ["get_weather"]


# ---------------------------------------------------------------------------
# Errores
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "response, kind",
    [
        (api_error(529, "overloaded_error"), "busy"),
        (api_error(429, "rate_limit_error"), "busy"),
        (api_error(500, "api_error"), "busy"),
        (api_error(401, "authentication_error"), "auth"),
        (api_error(403, "permission_error"), "auth"),
        (api_error(404, "not_found_error", "model: claude-que-no-existe"), "invalid"),
        (api_error(400, "invalid_request_error"), "invalid"),
        (httpx2.ConnectError("sin red"), "network"),
        (httpx2.ReadTimeout("tarde"), "network"),
    ],
)
def test_api_errors_become_a_short_spoken_fallback(response, kind):
    provider, _ = _provider(response)
    chunks = list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), [WEATHER_TOOL]))
    assert chunks == [(persona.FALLBACK_MESSAGES[kind], None)]
    assert list(_provider(response)[0].response("s", _dialogue({"role": "user", "content": "hola"}))) == [
        persona.FALLBACK_MESSAGES[kind]
    ]


def test_fallback_messages_start_with_an_allowed_emoji():
    for key, message in persona.FALLBACK_MESSAGES.items():
        if key == "cut":
            assert not persona.is_emoji_char(message[0])
        else:
            assert message[0] in persona.ALLOWED_EMOJIS, key


def test_error_in_the_middle_of_the_stream_keeps_what_was_said():
    def mid_stream_error(_request):
        events = [
            message_start(),
            *text_block(0, "🙂 Te cuento que"),
            {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}},
        ]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse_body(events))

    provider, _ = _provider(mid_stream_error)
    chunks = list(provider.response("s", _dialogue({"role": "user", "content": "contá"})))
    assert chunks == ["🙂 Te cuento que", " " + persona.FALLBACK_MESSAGES["cut"]]


def test_mid_stream_error_discards_pending_tool_calls():
    def mid_stream_error(_request):
        events = [
            message_start(),
            *tool_block(0, "toolu_x", "get_weather", '{"location": "Mendoza"}'),
            {"type": "error", "error": {"type": "api_error", "message": "boom"}},
        ]
        return httpx2.Response(200, headers={"content-type": "text/event-stream"}, content=sse_body(events))

    provider, _ = _provider(mid_stream_error)
    result = consume_like_server(provider.response_with_functions("s", _dialogue({"role": "user", "content": "clima"}), [WEATHER_TOOL]))
    assert result["tool_calls"] == []
    assert result["text"] == persona.FALLBACK_MESSAGES["busy"]


def test_refusal_without_text_yields_refusal_message():
    provider, _ = _provider([message_start(), *message_end("refusal")])
    assert list(provider.response("s", _dialogue({"role": "user", "content": "x"}))) == [persona.FALLBACK_MESSAGES["refusal"]]


def test_missing_client_yields_auth_fallback():
    provider = ClaudeLLMProvider({}, client=FakeClient([]))
    provider.client = None
    assert list(provider.response("s", _dialogue({"role": "user", "content": "hola"}))) == [persona.FALLBACK_MESSAGES["auth"]]


def test_response_no_stream_propagates_errors():
    provider, _ = _provider(api_error(529, "overloaded_error"))
    with pytest.raises(Exception) as info:
        provider.response_no_stream("sys", "hola")
    assert classify_error(info.value) == "busy"


def test_custom_error_messages_from_config():
    provider, _ = _provider(api_error(529, "overloaded_error"), error_messages={"busy": "😔 Esperame un cachito."})
    assert list(provider.response("s", _dialogue({"role": "user", "content": "hola"}))) == ["😔 Esperame un cachito."]


# ---------------------------------------------------------------------------
# System prompt y persona
# ---------------------------------------------------------------------------


def test_auto_mode_keeps_a_clawdin_server_prompt_untouched():
    provider, transport = _provider(text_response("🙂"))
    dialogue = _dialogue({"role": "user", "content": "hola"})
    list(provider.response("s", dialogue))
    sent = transport.last["system"]
    # Todo igual salvo la fecha, que el server pone en ISO con el día en chino.
    assert _without_date_line(sent) == _without_date_line(dialogue[0]["content"])
    assert "Hora actual: 10:30" in sent


@pytest.mark.parametrize("mode", ["auto", "server"])
def test_server_date_line_is_rewritten_in_spanish(mode):
    provider, transport = _provider(text_response("🙂"), system_prompt_mode=mode)
    dialogue = _dialogue({"role": "user", "content": "hola"})
    assert "星期日" in dialogue[0]["content"]
    list(provider.response("s", dialogue))
    sent = transport.last["system"]
    assert not CJK_RE.search(sent), "nada en chino dentro de la persona"
    line = re.search(r"^- Fecha de hoy: (.*)$", sent, flags=re.MULTILINE).group(1)
    assert re.fullmatch(r"\d{1,2} de [a-z]+ de \d{4} \((%s)\)" % "|".join(persona.WEEKDAYS_ES), line), line


def test_auto_mode_replaces_a_foreign_prompt_but_keeps_memory_and_speaker():
    foreign = (
        "You are a playful assistant.\n<identity>你是小智</identity>\n<memory>\nLe gusta el mate amargo.\n</memory>"
        "\n<speakers_info>\n当前说话人：Eze\n</speakers_info>"
    )
    provider, transport = _provider(text_response("🙂"))
    list(provider.response("s", [{"role": "system", "content": foreign}, {"role": "user", "content": "hola"}]))
    system = transport.last["system"]
    assert system.startswith(persona.PERSONA_SIGNATURE)
    assert "小智" not in system
    assert "<memory>\nLe gusta el mate amargo.\n</memory>" in system
    assert "当前说话人：Eze" in system
    assert persona.CLAWDIN_IDENTITY in system


def test_auto_mode_swaps_the_factory_identity_inside_our_template():
    """prompt_template de Clawdin pero el 'prompt' de fábrica de xiaozhi (小智) como identidad."""
    system = persona.render_template(
        persona.load_template(), {"base_prompt": "你是小智/小志，来自中国台湾省的00后女生。", "current_time": "10:30"}
    )
    provider, transport = _provider(text_response("🙂"))
    list(provider.response("s", [{"role": "system", "content": system}, {"role": "user", "content": "hola"}]))
    sent = transport.last["system"]
    assert "小智" not in sent
    assert persona.CLAWDIN_IDENTITY in sent
    assert "Hora actual: 10:30" in sent, "el resto del prompt del server se respeta"


def test_server_mode_passes_the_prompt_through():
    provider, transport = _provider(text_response("🙂"), system_prompt_mode="server")
    list(provider.response("s", [{"role": "system", "content": "otra cosa"}, {"role": "user", "content": "hola"}]))
    assert transport.last["system"] == "otra cosa"


def test_clawdin_mode_uses_configured_identity_and_spanish_date():
    provider, transport = _provider(text_response("🙂"), system_prompt_mode="clawdin", identity="Sos Clawdincito.")
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    system = transport.last["system"]
    assert "Sos Clawdincito." in system
    assert any(day in system for day in persona.WEEKDAYS_ES)


def test_missing_system_prompt_uses_the_persona():
    provider, transport = _provider(text_response("🙂"), system_prompt_mode="server")
    list(provider.response("s", [{"role": "user", "content": "hola"}]))
    assert transport.last["system"].startswith(persona.PERSONA_SIGNATURE)


# ---------------------------------------------------------------------------
# Prompt caching
# ---------------------------------------------------------------------------


def test_short_prefix_on_haiku_is_not_cached():
    provider, transport = _provider(text_response("🙂"))
    list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), [WEATHER_TOOL]))
    assert isinstance(transport.last["system"], str)
    assert "cache_control" not in json.dumps(transport.last)


def test_long_prefix_caches_the_stable_part_only():
    many_tools = [
        {
            "type": "function",
            "function": {
                "name": f"tool_{i:02d}",
                "description": "Herramienta de prueba con una descripción bastante larga. " * 12,
                "parameters": {"type": "object", "properties": {"valor": {"type": "string", "description": "x" * 80}}},
            },
        }
        for i in range(40)
    ]
    provider, transport = _provider(text_response("🙂"))
    list(provider.response_with_functions("s", _dialogue({"role": "user", "content": "hola"}), many_tools))
    system = transport.last["system"]
    assert isinstance(system, list) and len(system) == 2
    assert system[0]["cache_control"] == {"type": "ephemeral"}
    assert system[0]["text"].startswith(persona.PERSONA_SIGNATURE)
    assert persona.CONTEXT_MARKER not in system[0]["text"]
    assert system[1]["text"].startswith(persona.CONTEXT_MARKER)
    assert "cache_control" not in system[1]
    assert "10:30" in system[1]["text"], "la hora va en la parte que no se cachea"


def test_cache_can_be_forced_or_disabled():
    provider, transport = _provider(text_response("🙂"), text_response("🙂"), prompt_cache="always", cache_ttl="1h")
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    assert transport.last["system"][0]["cache_control"] == {"type": "ephemeral", "ttl": "1h"}

    provider.prompt_cache = "never"
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    assert isinstance(transport.last["system"], str)


def test_cache_threshold_depends_on_the_model():
    assert min_cacheable_tokens("claude-haiku-4-5") == 4096
    assert min_cacheable_tokens("claude-opus-5-5") == 512
    assert min_cacheable_tokens("claude-sonnet-5-5") == 512
    assert min_cacheable_tokens("claude-sonnet-5") == 1024
    assert min_cacheable_tokens("claude-opus-4-7") == 2048
    assert min_cacheable_tokens("claude-opus-4-6") == 4096
    assert min_cacheable_tokens("modelo-desconocido") == 4096
    provider = ClaudeLLMProvider({"model_name": "claude-sonnet-5-5"}, client=FakeClient([]))
    assert provider.cache_min_tokens == 512


def test_usage_is_recorded():
    events = [message_start(input_tokens=1200, cache_read=900), *text_block(0, "🙂 Hola."), *message_end(output_tokens=7)]
    provider, _ = _provider(events)
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    assert provider.last_usage["input_tokens"] == 1200
    assert provider.last_usage["cache_read_input_tokens"] == 900
    assert provider.last_usage["output_tokens"] == 7
    assert provider.last_usage["stop_reason"] == "end_turn"


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------


def test_api_key_comes_from_env_when_config_has_a_placeholder(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-api03-desde-el-entorno-000000000000")
    assert resolve_api_key({"api_key": "你的api_key"}) == "sk-ant-api03-desde-el-entorno-000000000000"
    assert resolve_api_key({"api_key": "<tu-api-key>"}) == "sk-ant-api03-desde-el-entorno-000000000000"
    assert resolve_api_key({"api_key": "sk-ant-xxxxxxxx"}) == "sk-ant-api03-desde-el-entorno-000000000000"
    assert resolve_api_key({}) == "sk-ant-api03-desde-el-entorno-000000000000"
    monkeypatch.setenv("CLAWDIN_CLAVE", "sk-ant-api03-otra-variable-0000000000000000")
    assert resolve_api_key({"api_key": "${CLAWDIN_CLAVE}"}) == "sk-ant-api03-otra-variable-0000000000000000"
    assert resolve_api_key({"api_key": "sk-ant-api03-real-AbCdEf0123456789"}) == "sk-ant-api03-real-AbCdEf0123456789"


def test_defaults_match_the_project_decisions(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    provider = ClaudeLLMProvider({"type": "clawdin_claude"})  # construye un cliente real, no hace pedidos
    assert provider.model == "claude-haiku-4-5"
    assert provider.max_tokens == 200
    assert provider.temperature is None and provider.top_p is None and provider.top_k is None
    assert provider.client is not None
    assert provider.client.max_retries == 1


def test_model_and_max_tokens_are_configurable():
    provider, transport = _provider(text_response("🙂"), model_name="claude-sonnet-5-5", max_tokens="350", effort="low")
    list(provider.response("s", _dialogue({"role": "user", "content": "hola"})))
    assert transport.last["model"] == "claude-sonnet-5-5"
    assert transport.last["max_tokens"] == 350
    assert transport.last["output_config"] == {"effort": "low"}


# ---------------------------------------------------------------------------
# Personalidad elegida en el Studio (settings.json)
# ---------------------------------------------------------------------------


def _system_text(params: dict) -> str:
    system = params.get("system", "")
    return system if isinstance(system, str) else "".join(block["text"] for block in system)


def test_studio_personality_goes_before_the_context(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    monkeypatch.setenv("STUDIO_SETTINGS_FILE", str(settings))
    provider, _ = _provider(text_response("🙂 Hola"))
    plain, _ = provider.build_request(_dialogue({"role": "user", "content": "hola"}), None)
    assert persona.STUDIO_STYLE_TAG not in _system_text(plain)
    assert plain["max_tokens"] == 200

    settings.write_text(json.dumps({"personality": {"tone": "tierno", "talk": "mucho"}}), encoding="utf-8")
    params, _ = provider.build_request(_dialogue({"role": "user", "content": "hola"}), None)
    text = _system_text(params)
    assert persona.TONE_LINES["tierno"] in text and persona.TALK_LINES["mucho"] in text
    assert text.index(f"<{persona.STUDIO_STYLE_TAG}>") < text.index(persona.CONTEXT_MARKER)
    stable, volatile = persona.split_for_cache(text)
    assert persona.STUDIO_STYLE_TAG in stable and persona.STUDIO_STYLE_TAG not in volatile
    assert params["max_tokens"] == 320, "con 'habla mucho' no se corta a la cuarta oración"

    # Se lee en cada pedido: el cambio vale desde la respuesta siguiente.
    settings.write_text(json.dumps({"personality": {"tone": "serio", "talk": "poco"}}), encoding="utf-8")
    params, _ = provider.build_request(_dialogue({"role": "user", "content": "hola"}), None)
    text = _system_text(params)
    assert persona.TONE_LINES["serio"] in text and persona.TALK_LINES["poco"] in text
    assert persona.TONE_LINES["tierno"] not in text
    assert params["max_tokens"] == 200


def test_studio_personality_can_be_turned_off_and_skips_helper_calls(tmp_path, monkeypatch):
    settings = tmp_path / "settings.json"
    settings.write_text(json.dumps({"personality": {"tone": "gracioso"}}), encoding="utf-8")
    monkeypatch.setenv("STUDIO_SETTINGS_FILE", str(settings))
    provider, _ = _provider(text_response("🙂 Hola"), studio_personality=False)
    params, _ = provider.build_request(_dialogue({"role": "user", "content": "hola"}), None)
    assert persona.STUDIO_STYLE_TAG not in _system_text(params)
    provider, _ = _provider(text_response("🙂 Hola"))
    params, _ = provider.build_request(
        [{"role": "system", "content": "Resumí en JSON."}, {"role": "user", "content": "x"}], None, persona=False
    )
    assert persona.STUDIO_STYLE_TAG not in _system_text(params), "la memoria y los intents no llevan personalidad"


def test_studio_style_block_is_empty_for_the_usual_personality():
    assert persona.studio_style_block({"tone": "normal", "talk": "normal"}) == ""
    assert persona.studio_style_block(None) == ""
    assert persona.apply_studio_style("sin marcador", {"tone": "gracioso"}).endswith(f"</{persona.STUDIO_STYLE_TAG}>")
    once = persona.apply_studio_style("a\n<contexto>\nb", {"tone": "gracioso"})
    assert persona.apply_studio_style(once, {"tone": "gracioso"}) == once



# ---------------------------------------------------------------------------
# Contrato con el bucle real de ConnectionHandler.chat (consume_like_server lo copia)
# ---------------------------------------------------------------------------


def _upstream_connection_source() -> str:
    path = XIAOZHI_DIR / "core" / "connection.py"
    if not path.exists():
        pytest.skip("No está el código de xiaozhi-server en third_party")
    return path.read_bytes().decode("utf-8")


def test_consume_like_server_follows_the_upstream_chat_loop():
    """Si upstream cambia una de estas líneas, la réplica de los tests deja de valer."""
    import ast

    source = _upstream_connection_source()
    tree = ast.parse(source)
    handler = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConnectionHandler")
    chat = next(n for n in handler.body if isinstance(n, ast.FunctionDef) and n.name == "chat")
    chat_lines = [line.strip() for line in ast.get_source_segment(source, chat).splitlines()]
    expected_in_order = [
        "content, tools_call = response",
        'if "content" in response:',
        'content = response["content"]',
        "tools_call = None",
        "if content is not None and len(content) > 0:",
        "content_arguments += content",
        'if not tool_call_flag and content_arguments.startswith("<tool_call>"):',
        "if tools_call is not None and len(tools_call) > 0:",
        "tool_call_flag = True",
        "self._merge_tool_calls(tool_calls_list, tools_call)",
        "if emotion_flag and content is not None and content.strip():",
        "if content is not None and len(content) > 0:",
        "if not tool_call_flag:",
        "response_message.append(content)",
    ]
    position = 0
    for expected in expected_in_order:
        assert expected in chat_lines[position:], f"cambió el bucle de chat(): falta {expected!r}"
        position = chat_lines.index(expected, position) + 1


def _real_merge_tool_calls():
    import ast

    source = _upstream_connection_source()
    tree = ast.parse(source)
    handler = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ConnectionHandler")
    func = next(n for n in handler.body if isinstance(n, ast.FunctionDef) and n.name == "_merge_tool_calls")
    module = ast.Module(body=[func], type_ignores=[])
    namespace: dict = {}
    exec(compile(module, "connection.py::_merge_tool_calls", "exec"), namespace)
    return namespace["_merge_tool_calls"]


def test_replica_merge_matches_upstream():
    real = _real_merge_tool_calls()

    def delta(index, id_, name, args):
        call = SimpleNamespace(id=id_, function=SimpleNamespace(name=name, arguments=args))
        if index is not None:
            call.index = index
        return call

    scenarios = [
        # índices explícitos, dos herramientas en paralelo
        [[delta(0, "a", "get_weather", "")], [delta(0, None, None, '{"loc')], [delta(0, None, None, 'ation": "x"}')],
         [delta(1, "b", "self_volume", "")], [delta(1, None, None, "{}")]],
        # sin índice (como algunos proveedores): el nombre abre una herramienta nueva
        [[delta(None, "a", "uno", "")], [delta(None, None, None, "{}")], [delta(None, "b", "dos", '{"x":')],
         [delta(None, None, None, " 1}")]],
        # argumentos antes del nombre
        [[delta(None, None, None, "{")], [delta(None, "z", "tarde", "}")]],
    ]
    for scenario in scenarios:
        expected: list = []
        got: list = []
        for chunk in scenario:
            real(None, expected, chunk)
            _merge_tool_calls_replica(got, chunk)
        assert got == expected
