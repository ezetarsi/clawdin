"""Prueba en vivo contra la API de Anthropic (gasta unos pocos tokens de Haiku).

Sólo corre si está definida ``ANTHROPIC_API_KEY``; si no, avisa y sale sin hacer nada.

    python -m clawdin.llm.smoke_live            (desde D:\\clawdin\\server)
    python -m clawdin.llm.smoke_live "Contame un chiste"
"""

from __future__ import annotations

import os
import sys

from .provider import ClaudeLLMProvider

WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Devuelve el clima actual de una ciudad.",
        "parameters": {
            "type": "object",
            "properties": {"location": {"type": "string", "description": "Ciudad"}},
            "required": ["location"],
        },
    },
}


def run(prompts: list[str]) -> int:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY no está definida: no se hace ninguna llamada.")
        return 0
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    provider = ClaudeLLMProvider({"model_name": os.environ.get("CLAWDIN_LLM_MODEL", "claude-haiku-4-5")})

    for prompt in prompts:
        print(f"Vos: {prompt}")
        text = "".join(provider.response("smoke", [{"role": "user", "content": prompt}]))
        print(f"Clawdin: {text}")
        print(f"  uso: {provider.last_usage}\n")

    print("Vos: ¿Qué clima hace en Rosario?")
    dialogue = [{"role": "user", "content": "¿Qué clima hace en Rosario?"}]
    calls = []
    for text, tool_calls in provider.response_with_functions("smoke", dialogue, [WEATHER_TOOL]):
        if text:
            print(f"Clawdin (antes de la herramienta): {text}")
        calls.extend(tool_calls or [])
    if not calls:
        print("Clawdin no llamó a la herramienta.")
        return 1
    call = calls[0]
    print(f"  llamada: {call.function.name}({call.function.arguments})")
    dialogue += [
        {
            "role": "assistant",
            "tool_calls": [
                {"id": call.id, "type": "function", "function": {"name": call.function.name, "arguments": call.function.arguments}}
            ],
        },
        {"role": "tool", "tool_call_id": call.id, "content": "Soleado, 22 grados, viento suave del norte."},
    ]
    answer = "".join(text or "" for text, _ in provider.response_with_functions("smoke", dialogue, [WEATHER_TOOL]))
    print(f"Clawdin: {answer}")
    print(f"  uso: {provider.last_usage}")
    return 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:] or ["Hola, ¿cómo andás?", "Te cuento un chiste: ¿qué le dice un pez a otro? Nada."]))
