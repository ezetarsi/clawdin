"""Traducción del diálogo y las herramientas de xiaozhi-server al formato de Anthropic."""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.llm.convert import (  # noqa: E402
    INTERRUPTED_TOOL_RESULT,
    PLACEHOLDER_USER_TEXT,
    anthropic_tool_name,
    convert_dialogue,
    convert_tools,
)

XIAOZHI_DIR = SERVER_DIR.parent / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server"

# Copia de DIRECT_ANSWER_TOOL de core/connection.py (no se puede importar sin todo el server).
DIRECT_ANSWER_TOOL = {
    "type": "function",
    "function": {
        "name": "direct_answer",
        "description": "当用户的请求不匹配其他任何工具时，可用此选项直接回复。将回复内容写在response参数里。",
        "parameters": {
            "type": "object",
            "properties": {"response": {"type": "string", "description": "你回复用户的完整内容"}},
            "required": ["response"],
        },
    },
}

EXIT_TOOL = {
    "type": "function",
    "function": {
        "name": "handle_exit_intent",
        "description": "当用户想结束对话或需要退出系统时调用",
        "parameters": {
            "type": "object",
            "properties": {"say_goodbye": {"type": "string", "description": "和用户友好结束对话的告别语"}},
            "required": ["say_goodbye"],
        },
    },
}

VALID_NAME = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


def _load_server_dialogue_module():
    path = XIAOZHI_DIR / "core" / "utils" / "dialogue.py"
    if not path.exists():
        pytest.skip("No está el código de xiaozhi-server en third_party")
    spec = importlib.util.spec_from_file_location("xiaozhi_dialogue_for_tests", path)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # third_party es de sólo lectura
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def _server_dialogue_with_fewshot(module):
    """Arma el historial igual que ConnectionHandler: system + few-shot temporales + charla real."""
    Message, Dialogue = module.Message, module.Dialogue
    dialogue = Dialogue()
    dialogue.update_system_message("<clawdin_persona>persona</clawdin_persona>\n<contexto>hora {{current_time}}</contexto>")
    # Igual a ConnectionHandler._inject_tool_call_fewshot
    dialogue.put(Message(role="user", content="给我讲个故事吧", is_temporary=True))
    dialogue.put(
        Message(
            role="assistant",
            tool_calls=[
                {
                    "id": "fewshot_da_001",
                    "function": {"arguments": '{"response": "好呀，你想听什么类型的呀？"}', "name": "direct_answer"},
                    "type": "function",
                    "index": 0,
                }
            ],
            is_temporary=True,
        )
    )
    dialogue.put(Message(role="tool", tool_call_id="fewshot_da_001", content="已直接回复", is_temporary=True))
    dialogue.put(Message(role="user", content="拜拜", is_temporary=True))
    dialogue.put(
        Message(
            role="assistant",
            tool_calls=[
                {
                    "id": "fewshot_exit_001",
                    "function": {"arguments": '{"say_goodbye": "再见，下次再聊~"}', "name": "handle_exit_intent"},
                    "type": "function",
                    "index": 0,
                }
            ],
            is_temporary=True,
        )
    )
    dialogue.put(Message(role="tool", tool_call_id="fewshot_exit_001", content="退出意图已处理", is_temporary=True))
    dialogue.put(Message(role="assistant", content="再见，下次再聊~", is_temporary=True))
    return dialogue


# ---------------------------------------------------------------------------
# Herramientas
# ---------------------------------------------------------------------------


def test_tools_are_translated_sorted_and_direct_answer_is_removed():
    weather = {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Clima de una ciudad",
            "parameters": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
        },
    }
    functions = [weather, EXIT_TOOL, DIRECT_ANSWER_TOOL]
    original = copy.deepcopy(functions)

    spec = convert_tools(functions)

    assert [tool["name"] for tool in spec.tools] == ["get_weather", "handle_exit_intent"]
    assert spec.tools[0] == {
        "name": "get_weather",
        "description": "Clima de una ciudad",
        "input_schema": {"type": "object", "properties": {"location": {"type": "string"}}, "required": ["location"]},
    }
    assert functions == original, "no hay que modificar la lista cacheada del server"


def test_direct_answer_can_be_kept_when_configured():
    spec = convert_tools([DIRECT_ANSWER_TOOL], strip_direct_answer=False)
    assert [tool["name"] for tool in spec.tools] == ["direct_answer"]


def test_tool_without_parameters_gets_an_object_schema():
    spec = convert_tools([{"type": "function", "function": {"name": "get_time"}}])
    assert spec.tools == [{"name": "get_time", "input_schema": {"type": "object", "properties": {}}}]


def test_tool_names_with_invalid_characters_are_mapped_back():
    original = "self.audio_speaker.设置音量"
    spec = convert_tools([{"type": "function", "function": {"name": original, "parameters": {"type": "object"}}}])
    api_name = spec.tools[0]["name"]
    assert VALID_NAME.match(api_name)
    assert api_name == anthropic_tool_name(original), "el nombre tiene que ser determinístico"
    assert spec.original_name(api_name) == original
    assert anthropic_tool_name("self.a") != anthropic_tool_name("self_a")


# ---------------------------------------------------------------------------
# Diálogo
# ---------------------------------------------------------------------------


def test_system_goes_apart_and_roles_are_merged():
    converted = convert_dialogue(
        [
            {"role": "system", "content": "persona"},
            {"role": "user", "content": "hola"},
            {"role": "user", "content": "¿estás?"},
            {"role": "assistant", "content": "🙂 ¡Acá estoy!"},
        ]
    )
    assert converted.system == "persona"
    assert converted.messages == [
        {"role": "user", "content": [{"type": "text", "text": "hola"}, {"type": "text", "text": "¿estás?"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "🙂 ¡Acá estoy!"}]},
    ]


def test_tool_call_round_trip_history():
    """Lo que guarda el server tras una llamada (texto previo + tool_calls + resultado) vuelve como tool_use/tool_result."""
    converted = convert_dialogue(
        [
            {"role": "system", "content": "persona"},
            {"role": "user", "content": "¿qué clima hace en Rosario?"},
            {"role": "assistant", "content": "🤔 A ver..."},
            {
                "role": "assistant",
                "tool_calls": [
                    {
                        "id": "toolu_01",
                        "type": "function",
                        "index": 0,
                        "function": {"name": "get_weather", "arguments": '{"location": "Rosario"}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "toolu_01", "content": "Soleado, 22 grados"},
        ]
    )
    assert converted.messages == [
        {"role": "user", "content": [{"type": "text", "text": "¿qué clima hace en Rosario?"}]},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "🤔 A ver..."},
                {"type": "tool_use", "id": "toolu_01", "name": "get_weather", "input": {"location": "Rosario"}},
            ],
        },
        {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "Soleado, 22 grados"}],
        },
    ]
    assert converted.history_tool_names == ["get_weather"]


def test_record_flow_with_final_assistant_text_and_new_question():
    converted = convert_dialogue(
        [
            {"role": "user", "content": "subí el volumen"},
            {"role": "assistant", "tool_calls": [{"id": "t1", "function": {"name": "set_volume", "arguments": ""}}]},
            {"role": "tool", "tool_call_id": "t1", "content": "ok"},
            {"role": "assistant", "content": "Listo"},
            {"role": "user", "content": "gracias"},
        ]
    )
    roles = [m["role"] for m in converted.messages]
    assert roles == ["user", "assistant", "user", "assistant", "user"]
    assert converted.messages[1]["content"][0]["input"] == {}


def test_tool_result_is_pulled_next_to_its_call_and_goes_first():
    """_ensure_tool_calls_complete del server agrega resultados al final; Anthropic los necesita justo después."""
    converted = convert_dialogue(
        [
            {"role": "user", "content": "poné música"},
            {"role": "assistant", "tool_calls": [{"id": "t1", "function": {"name": "play_music", "arguments": "{}"}}]},
            {"role": "user", "content": "mejor no"},
            {"role": "tool", "tool_call_id": "t1", "content": '{"status": "interrupted"}'},
        ]
    )
    assert converted.messages[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": '{"status": "interrupted"}'},
            {"type": "text", "text": "mejor no"},
        ],
    }


def test_missing_result_gets_interrupted_placeholder_and_orphans_are_dropped():
    converted = convert_dialogue(
        [
            {"role": "user", "content": "hola"},
            {"role": "tool", "tool_call_id": "huerfano", "content": "nadie me llamó"},
            {"role": "assistant", "tool_calls": [{"id": "t9", "function": {"name": "get_time", "arguments": "{}"}}]},
        ]
    )
    assert converted.messages[0] == {"role": "user", "content": [{"type": "text", "text": "hola"}]}
    assert converted.messages[-1]["content"] == [
        {"type": "tool_result", "tool_use_id": "t9", "content": INTERRUPTED_TOOL_RESULT}
    ]
    assert "nadie me llamó" not in json.dumps(converted.messages, ensure_ascii=False)


def test_tool_ids_and_names_are_sanitized_consistently():
    converted = convert_dialogue(
        [
            {"role": "user", "content": "hola"},
            {
                "role": "assistant",
                "tool_calls": [{"id": "functions.get_time:0", "function": {"name": "self.get_time", "arguments": "{}"}}],
            },
            {"role": "tool", "tool_call_id": "functions.get_time:0", "content": "las 10"},
        ]
    )
    tool_use = converted.messages[1]["content"][0]
    tool_result = converted.messages[2]["content"][0]
    assert re.fullmatch(r"[a-zA-Z0-9_-]+", tool_use["id"])
    assert tool_use["id"] == tool_result["tool_use_id"]
    assert tool_result["content"] == "las 10"
    assert VALID_NAME.match(tool_use["name"])


def test_direct_answer_calls_in_history_become_plain_text():
    converted = convert_dialogue(
        [
            {"role": "user", "content": "contame algo"},
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "da1", "function": {"name": "direct_answer", "arguments": '{"response": "🙂 Había una vez..."}'}}
                ],
            },
            {"role": "tool", "tool_call_id": "da1", "content": "已直接回复"},
            {"role": "user", "content": "¿y?"},
        ]
    )
    assert converted.messages == [
        {"role": "user", "content": [{"type": "text", "text": "contame algo"}]},
        {"role": "assistant", "content": [{"type": "text", "text": "🙂 Había una vez..."}]},
        {"role": "user", "content": [{"type": "text", "text": "¿y?"}]},
    ]
    assert converted.history_tool_names == []


def test_server_fewshot_examples_are_removed():
    module = _load_server_dialogue_module()
    dialogue = _server_dialogue_with_fewshot(module)
    dialogue.put(module.Message(role="user", content="¿Cómo andás?"))

    raw = dialogue.get_llm_dialogue_with_memory(None, {})
    converted = convert_dialogue(raw)

    assert converted.system.startswith("<clawdin_persona>")
    assert converted.messages == [{"role": "user", "content": [{"type": "text", "text": "¿Cómo andás?"}]}]
    assert converted.history_tool_names == []


def test_server_fewshot_examples_can_be_kept():
    module = _load_server_dialogue_module()
    dialogue = _server_dialogue_with_fewshot(module)
    dialogue.put(module.Message(role="user", content="¿Cómo andás?"))

    converted = convert_dialogue(dialogue.get_llm_dialogue_with_memory(None, {}), drop_fewshot=False)

    roles = [m["role"] for m in converted.messages]
    assert roles[0] == "user" and roles[-1] == "user"
    assert all(roles[i] != roles[i + 1] for i in range(len(roles) - 1)), roles
    assert converted.history_tool_names == ["handle_exit_intent"]


def test_real_server_history_after_tool_call_with_interruption():
    """Historial real del server con una llamada sin resultado (cortada) y una pregunta nueva."""
    module = _load_server_dialogue_module()
    Message = module.Message
    dialogue = module.Dialogue()
    dialogue.update_system_message("persona")
    dialogue.put(Message(role="user", content="poné un tema"))
    dialogue.put(
        Message(
            role="assistant",
            tool_calls=[{"id": "toolu_x", "function": {"name": "play_music", "arguments": "{}"}, "type": "function", "index": 0}],
        )
    )
    dialogue.put(Message(role="user", content="no, pará"))

    converted = convert_dialogue(dialogue.get_llm_dialogue_with_memory(None, {}))

    assert [m["role"] for m in converted.messages] == ["user", "assistant", "user"]
    assert converted.messages[2]["content"][0]["type"] == "tool_result"
    assert converted.messages[2]["content"][0]["tool_use_id"] == "toolu_x"
    assert converted.messages[2]["content"][1] == {"type": "text", "text": "no, pará"}


def test_empty_content_is_skipped_and_first_message_is_user():
    converted = convert_dialogue(
        [
            {"role": "system", "content": "persona"},
            {"role": "assistant", "content": "🙂 ¡Hola! Soy Clawdin."},
            {"role": "user", "content": "   "},
            {"role": "user", "content": None},
            {"role": "user", "content": "hola"},
        ]
    )
    assert converted.messages[0] == {"role": "user", "content": [{"type": "text", "text": PLACEHOLDER_USER_TEXT}]}
    assert converted.messages[1]["role"] == "assistant"
    assert converted.messages[2] == {"role": "user", "content": [{"type": "text", "text": "hola"}]}


def test_final_assistant_message_has_no_trailing_whitespace():
    converted = convert_dialogue([{"role": "user", "content": "hola"}, {"role": "assistant", "content": "🙂 Hola  \n"}])
    assert converted.messages[-1]["content"][-1]["text"] == "🙂 Hola"


def test_invalid_arguments_are_kept_as_raw_text():
    converted = convert_dialogue(
        [
            {"role": "user", "content": "hola"},
            {"role": "assistant", "tool_calls": [{"id": "t1", "function": {"name": "x", "arguments": "{roto"}}]},
            {"role": "tool", "tool_call_id": "t1", "content": ""},
        ]
    )
    assert converted.messages[1]["content"][0]["input"] == {"raw_arguments": "{roto"}
    assert converted.messages[2]["content"][0]["content"] == "(sin resultado)"


def test_multimodal_user_content_with_data_url_image():
    converted = convert_dialogue(
        [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "¿qué ves?"},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,QUJD"}},
                ],
            }
        ]
    )
    assert converted.messages[0]["content"] == [
        {"type": "text", "text": "¿qué ves?"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "QUJD"}},
    ]


def test_messages_always_alternate_and_tool_results_follow_tool_uses():
    """Propiedad general sobre un historial desordenado."""
    converted = convert_dialogue(
        [
            {"role": "system", "content": "a"},
            {"role": "assistant", "content": "inicio"},
            {"role": "assistant", "tool_calls": [{"id": "a1", "function": {"name": "f", "arguments": "{}"}}]},
            {"role": "assistant", "tool_calls": [{"id": "a2", "function": {"name": "g", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "a2", "content": "r2"},
            {"role": "user", "content": "hola"},
            {"role": "tool", "tool_call_id": "a1", "content": "r1"},
            {"role": "system", "content": "b"},
        ]
    )
    messages = converted.messages
    assert converted.system == "a\n\nb"
    assert messages[0]["role"] == "user"
    for current, following in zip(messages, messages[1:]):
        assert current["role"] != following["role"]
        uses = [b["id"] for b in current["content"] if b["type"] == "tool_use"]
        if uses:
            results = [b["tool_use_id"] for b in following["content"] if b["type"] == "tool_result"]
            assert results == uses
            kinds = [b["type"] for b in following["content"]]
            assert kinds[: len(uses)] == ["tool_result"] * len(uses)
