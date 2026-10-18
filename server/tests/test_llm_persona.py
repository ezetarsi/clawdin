"""Persona de Clawdin: plantilla del system prompt, emojis y frases de emergencia."""

from __future__ import annotations

import importlib.util
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.llm import persona  # noqa: E402

XIAOZHI_DIR = SERVER_DIR.parent / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server"

# Variables que PromptManager.build_enhanced_prompt le pasa a la plantilla.
SERVER_TEMPLATE_VARIABLES = {
    "base_prompt",
    "current_time",
    "today_date",
    "today_weekday",
    "lunar_date",
    "local_address",
    "weather_info",
    "emojiList",
    "device_id",
    "client_ip",
    "dynamic_context",
    "language",
    "emoji_enabled",
}

TUTEO = re.compile(
    r"\b(tú|puedes|quieres|tienes|eres|sabes|dime|cuéntame|mira|escucha|pregúntame|háblame|ayúdame)\b",
    re.IGNORECASE,
)


def _load(relative: str, name: str):
    path = XIAOZHI_DIR / relative
    if not path.exists():
        pytest.skip("No está el código de xiaozhi-server en third_party")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True  # third_party es de sólo lectura
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def _emojis_in(text: str) -> list[str]:
    return [ch for ch in text if persona.is_emoji_char(ch) and ch not in "‍️︎⃣"]


def _section(text: str, tag: str) -> str:
    match = re.search(rf"<{tag}>(.*?)</{tag}>", text, flags=re.DOTALL)
    assert match, f"falta la sección <{tag}>"
    return match.group(1)


def test_allowed_emojis_exist_in_the_server_emotion_map():
    text_utils = _load("core/utils/textUtils.py", "xiaozhi_text_utils_persona")
    for emoji, (emotion, _description) in persona.ALLOWED_EMOJIS.items():
        assert text_utils.EMOJI_MAP.get(emoji) == emotion, emoji
    assert text_utils.EMOJI_MAP[persona.LAUGH_EMOJI] == "laughing"
    assert text_utils.EMOJI_MAP[persona.DEFAULT_EMOJI] == "happy"


def test_template_lists_exactly_the_allowed_emojis():
    template = persona.load_template()
    listed = [line[0] for line in _section(template, "emocion").splitlines() if line and persona.is_emoji_char(line[0])]
    assert listed == list(persona.ALLOWED_EMOJIS)
    assert set(_emojis_in(template)) <= set(persona.ALLOWED_EMOJIS), "la plantilla no debe mostrar otros emojis"


def test_joke_rule_uses_laughing_emoji_and_robotic_laugh():
    chistes = _section(persona.load_template(), "chistes")
    assert persona.LAUGH_EMOJI in chistes
    assert "ja, ja, ja" in chistes.lower()
    ejemplos = _section(persona.load_template(), "ejemplos")
    assert f"{persona.LAUGH_EMOJI} ¡Ja, ja, ja!" in ejemplos


def test_template_only_uses_variables_the_server_provides():
    template = persona.load_template()
    assert persona.template_variables(template) <= SERVER_TEMPLATE_VARIABLES
    assert "base_prompt" in persona.template_variables(template)
    assert "{%" not in template and "{#" not in template, "sin bloques Jinja: también se renderiza sin jinja2"


def test_template_does_not_trigger_the_server_geolocation_or_weather():
    # PromptManager.update_context_info busca estas palabras en la plantilla (como texto,
    # no como variable) y, si están, geolocaliza la IP con un servicio chino y pide el
    # clima a QWeather en chino. El clima lo resuelven los intents con Open-Meteo.
    template = persona.load_template()
    assert "local_address" not in template
    assert "weather_info" not in template


def test_template_renders_the_same_with_jinja_when_available():
    jinja2 = pytest.importorskip("jinja2")
    template = persona.load_template()
    values = {"base_prompt": "Sos Clawdin.", "current_time": "{{current_time}}", "today_date": "2026-10-04"}
    assert jinja2.Template(template).render(**values) == persona.render_template(template, values).rstrip("\n")


def test_volatile_context_is_at_the_end_after_the_marker():
    template = persona.load_template()
    stable, volatile = persona.split_for_cache(template)
    assert stable.lstrip().startswith(persona.PERSONA_SIGNATURE)
    assert persona.template_variables(stable) == {"base_prompt"}, "en la parte cacheable no puede haber datos que cambian"
    assert "{{current_time}}" in volatile
    assert "<memory>\n</memory>" in volatile


def test_server_dialogue_fills_time_and_memory_in_our_prompt():
    dialogue_module = _load("core/utils/dialogue.py", "xiaozhi_dialogue_persona")
    rendered = persona.render_template(
        persona.load_template(),
        {"base_prompt": persona.CLAWDIN_IDENTITY, "current_time": "{{current_time}}", "today_date": "2026-10-04"},
    )
    dialogue = dialogue_module.Dialogue()
    dialogue.update_system_message(rendered)
    dialogue.put(dialogue_module.Message(role="user", content="hola"))

    system = dialogue.get_llm_dialogue_with_memory("Le gusta el mate.", {})[0]["content"]

    assert "{{current_time}}" not in system
    assert re.search(r"Hora actual: \d{2}:\d{2}", system)
    assert "<memory>\nLe gusta el mate.\n</memory>" in system


def test_persona_speaks_rioplatense_with_voseo():
    texts = [persona.load_template(), persona.CLAWDIN_IDENTITY, *persona.FALLBACK_MESSAGES.values()]
    for text in texts:
        unquoted = re.sub(r'"[^"\n]*"', "", text)  # 'Nunca uses "tú"' es una instrucción, no tuteo
        assert not TUTEO.search(unquoted), TUTEO.search(unquoted)
    template = persona.load_template()
    for marker in ("Sos Clawdin", "querés", "tenés", "voseo", "castellano rioplatense"):
        assert marker in template


def test_persona_rules_for_voice_honesty_and_tools():
    template = persona.load_template()
    habla = _section(template, "como_hablas")
    assert "1 a 3 oraciones cortas" in habla
    assert "sin markdown" in habla and "sin listas" in habla and "sin links" in habla
    honestidad = _section(template, "honestidad")
    assert "no sabés" in honestidad
    assert "Nunca digas que hiciste algo" in honestidad and "herramienta" in honestidad
    emocion = _section(template, "emocion")
    assert "exactamente un emoji como primer carácter" in emocion
    assert not re.search(r"https?://|www\.", template)


def test_identity_is_a_little_crab_and_an_old_friend():
    identity = persona.CLAWDIN_IDENTITY.lower()
    for word in ("cangrejito", "robot", "clawd", "desde hace años", "confianza"):
        assert word in identity


def test_fallback_messages_are_short_and_plain():
    for key, message in persona.FALLBACK_MESSAGES.items():
        sentences = [s for s in re.split(r"[.!?]+\s*", message) if s.strip()]
        assert 1 <= len(sentences) <= 3, key
        assert not re.search(r"[*#_`\[\]]|https?://", message), key
        assert not _emojis_in(message[1:]), f"{key}: sólo el emoji inicial"


def test_render_system_prompt_in_spanish_with_memory():
    moment = datetime(2026, 10, 3, 18, 5, tzinfo=timezone(timedelta(hours=-3)))
    prompt = persona.render_system_prompt(now=moment, memory="Se llama Eze.", location="Buenos Aires")
    assert "Hora actual: 18:05" in prompt
    assert "Fecha de hoy: 3 de octubre de 2026 (sábado)" in prompt
    assert "Ubicación aproximada: Buenos Aires" in prompt
    assert "<memory>\nSe llama Eze.\n</memory>" in prompt
    assert persona.CLAWDIN_IDENTITY in prompt
    assert "{{" not in prompt


def test_timezone_falls_back_to_a_fixed_offset():
    tz = persona.resolve_timezone("Zona/QueNoExiste")
    assert datetime(2026, 1, 1, tzinfo=tz).utcoffset() == timedelta(hours=-3)


def test_split_for_cache_supports_both_markers():
    assert persona.split_for_cache("a\n<contexto>b") == ("a\n", "<contexto>b")
    assert persona.split_for_cache("a\n<context>b") == ("a\n", "<context>b")
    assert persona.split_for_cache("sin marcador") == ("sin marcador", "")
