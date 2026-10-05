"""Prueba en vivo opcional: sólo corre si ANTHROPIC_API_KEY está definida (gasta pocos tokens de Haiku)."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.llm import persona  # noqa: E402
from clawdin.llm.provider import ClaudeLLMProvider  # noqa: E402
from clawdin.llm.smoke_live import WEATHER_TOOL  # noqa: E402

pytestmark = pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"), reason="ANTHROPIC_API_KEY no está definida (prueba en vivo opcional)"
)


@pytest.fixture(scope="module")
def provider() -> ClaudeLLMProvider:
    return ClaudeLLMProvider({"model_name": os.environ.get("CLAWDIN_LLM_MODEL", "claude-haiku-4-5")})


def _answer(provider: ClaudeLLMProvider, text: str) -> str:
    return "".join(provider.response("live", [{"role": "user", "content": text}])).strip()


def test_live_short_spanish_answer_with_leading_emoji(provider):
    answer = _answer(provider, "Hola, ¿cómo andás?")
    assert answer and answer[0] in persona.ALLOWED_EMOJIS, answer
    assert not re.search(r"[*#`]|https?://", answer), answer
    assert answer not in persona.FALLBACK_MESSAGES.values(), f"la API falló: {answer}"


def test_live_laughs_at_a_joke(provider):
    answer = _answer(provider, "Te cuento un chiste: ¿qué le dice un pez a otro? Nada.")
    assert answer.startswith(persona.LAUGH_EMOJI), answer
    assert "ja" in answer.lower()


def test_live_tool_round_trip(provider):
    dialogue = [{"role": "user", "content": "¿Qué clima hace en Rosario?"}]
    calls = [call for _, tool_calls in provider.response_with_functions("live", dialogue, [WEATHER_TOOL]) for call in (tool_calls or [])]
    assert calls and calls[0].function.name == "get_weather"
    call = calls[0]
    dialogue += [
        {"role": "assistant", "tool_calls": [{"id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}}]},
        {"role": "tool", "tool_call_id": call.id, "content": "Soleado, 22 grados."},
    ]
    answer = "".join(text or "" for text, _ in provider.response_with_functions("live", dialogue, [WEATHER_TOOL])).strip()
    assert answer and answer[0] in persona.ALLOWED_EMOJIS, answer
