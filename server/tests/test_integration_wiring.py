"""Integración: que las piezas de Clawdin encajen entre sí y con xiaozhi-server.

1. ``server/config.example.yaml`` -> ``render_config`` -> ``data/.config.yaml`` en
   una copia del árbol de xiaozhi-server con los puentes instalados; después el
   ``load_config`` real del server lo lee y el ``initialize_modules`` real arma
   LLM, TTS, ASR, Intent y Memory con nuestros proveedores.
2. El ``PromptManager`` real con nuestra plantilla: no geolocaliza la IP, no pide
   clima y el proveedor de Claude usa ese prompt tal cual.
3. Contratos con el firmware: nombres y rangos de las herramientas MCP que
   llaman los intents, y emociones que entiende el director de gestos.
4. Coherencia de deploy/: Dockerfile, entrypoint, docker-compose, Caddyfile y
   .env.example.
"""

import asyncio
import importlib
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import REPO_ROOT, SERVER_DIR, XIAOZHI_DIR, copy_server_tree, have_xiaozhi, xiaozhi_modules  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.deploy import install_into_server, render_config  # noqa: E402
from clawdin.intents.config import DEFAULT_TOOL_NAMES, IntentsConfig  # noqa: E402
from clawdin.intents import emotions as intent_emotions  # noqa: E402
from clawdin.llm import persona  # noqa: E402

TEMPLATE = SERVER_DIR / "config.example.yaml"
DEPLOY = REPO_ROOT / "deploy"
FIRMWARE = REPO_ROOT / "firmware"
BOARD_CC = FIRMWARE / "clawdin" / "boards" / "clawdin-amoled-1.75" / "clawdin_amoled_1_75.cc"
DIRECTOR_CC = FIRMWARE / "clawdin" / "director" / "gesture_director.cc"
XIAOZHI_FW_MCP = REPO_ROOT / "third_party" / "xiaozhi-esp32" / "main" / "mcp_server.cc"

ENV = {
    "CLAWDIN_DOMAIN": "clawdin.example.com",
    "CLAWDIN_AUTH_KEY": "0123456789abcdef0123456789abcdef",
    "ANTHROPIC_API_KEY": "sk-ant-api03-prueba-de-integracion",
    "GROQ_API_KEY": "gsk_prueba_de_integracion",
    "CLAWDIN_PROMPT_TEMPLATE": str(SERVER_DIR / "clawdin" / "llm" / "prompt_template.txt"),
}

needs_xiaozhi = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")


# --------------------------------------------------------------------------- 1. el server arranca los módulos
@pytest.fixture()
def installed_tree(tmp_path, monkeypatch):
    root = copy_server_tree(tmp_path / "xiaozhi-server")
    assert install_into_server.main([str(root)]) == 0
    lines = []
    code = render_config.main(
        ["--template", str(TEMPLATE), "--output", str(root / "data" / ".config.yaml")], environ=ENV, out=lines.append
    )
    assert code == 0, lines
    monkeypatch.chdir(root)  # los cargadores buscan core/providers/... relativo al cwd
    for name in ("OPENAI_API_KEY", "CLAWDIN_TTS_PRESET"):
        monkeypatch.delenv(name, raising=False)  # que todo lo demás salga del archivo generado
    # Las claves de las APIs no están en el archivo: el contenedor las tiene en
    # el entorno (env_file: .env) y los proveedores las leen al arrancar.
    for name in ("ANTHROPIC_API_KEY", "GROQ_API_KEY"):
        monkeypatch.setenv(name, ENV[name])
    calls = {}
    with xiaozhi_modules(root, calls=calls):
        yield root, calls


def load_real_config():
    from config import config_loader
    from core.utils.cache.manager import CacheType, cache_manager

    cache_manager.clear(CacheType.CONFIG)  # load_config cachea la config del proceso
    return asyncio.run(config_loader.load_config())


@needs_xiaozhi
def test_real_loader_reads_the_generated_config(installed_tree):
    root, _ = installed_tree
    config = load_real_config()
    assert config["selected_module"]["LLM"] == "ClawdinClaude"
    assert config["selected_module"]["ASR"] == "ClawdinASRGroq"
    assert config["selected_module"]["TTS"] == "ClawdinRobotTTS"
    assert config["selected_module"]["Intent"] == "function_call"
    assert config["Intent"]["function_call"]["functions"] == []
    assert config["server"]["timezone_offset"] * 60 == -180  # lo que el OTA le manda al firmware
    # El saludo de fábrica (en chino) lo atajan los intents: dicen wake_reply.
    assert config["enable_greeting"] is True and config["enable_wakeup_words_response_cache"] is False
    assert config["clawdin_intents"]["wake_reply"] == "¿Eze?"
    assert config["wakeup_words"] == ["HolaClawdin", "你好小智"]
    assert config["end_prompt"]["enable"] is False
    assert config["exit_commands"] == []
    # Las claves de las APIs quedan como ${VARIABLE}: el archivo no tiene secretos.
    assert config["LLM"]["ClawdinClaude"]["api_key"] == "${ANTHROPIC_API_KEY}"
    assert config["ASR"]["ClawdinASRGroq"]["api_key"] == "${GROQ_API_KEY}"
    generated = (root / "data" / ".config.yaml").read_text(encoding="utf-8")
    for secret in (ENV["ANTHROPIC_API_KEY"], ENV["GROQ_API_KEY"]):
        assert secret not in generated
    # Los bloques de fábrica siguen estando (merge recursivo), sin tocar.
    assert config["ASR"]["GroqASR"]["type"] == "openai"
    assert ENV["GROQ_API_KEY"] not in str(config["ASR"]["GroqASR"].get("api_key"))
    dumped = yaml.safe_dump(config, allow_unicode=True)
    assert dumped.count("${") == 3, "sólo las claves de Anthropic, Groq y OpenAI quedan como variables"


@needs_xiaozhi
def test_real_initialize_modules_builds_our_providers(installed_tree):
    root, _ = installed_tree
    config = load_real_config()
    from core.utils import modules_initialize
    from config.logger import setup_logging

    modules = modules_initialize.initialize_modules(
        setup_logging(), config,
        init_vad=False,  # Silero necesita torch; es el de fábrica y no cambia
        init_asr=True, init_llm=True, init_tts=True, init_memory=True, init_intent=True,
    )
    llm_mod = importlib.import_module("clawdin.llm.provider")
    tts_mod = importlib.import_module("clawdin.tts.provider")
    asr_mod = importlib.import_module("clawdin.asr.provider")

    llm = modules["llm"]
    assert isinstance(llm, llm_mod.ClaudeLLMProvider)
    assert llm.model == "claude-haiku-4-5"
    assert llm.system_prompt_mode == "auto"
    assert sys.modules["core.providers.llm.clawdin_claude.clawdin_claude"].__file__.startswith(str(root))

    tts = modules["tts"]
    assert isinstance(tts, tts_mod.ClawdinRobotTTSProvider)
    assert tts.preset.name == "timido_tomas"
    assert sys.modules["core.providers.tts.clawdin_robot"].__file__.startswith(str(root))

    asr = modules["asr"]
    assert isinstance(asr, asr_mod.ClawdinASRProvider)
    assert asr.settings.language == "es"
    assert asr.settings.model_name == "whisper-large-v3-turbo"
    assert asr.settings.api_key == ENV["GROQ_API_KEY"]  # del entorno, no del archivo
    asyncio.run(asr.close())
    assert llm_mod.resolve_api_key(config["LLM"]["ClawdinClaude"]) == ENV["ANTHROPIC_API_KEY"]
    assert llm.client is not None

    assert type(modules["intent"]).__module__.endswith("function_call")
    memory_mod = importlib.import_module("clawdin.memory.provider")
    assert isinstance(modules["memory"], memory_mod.ClawdinMemoryProvider)
    assert sys.modules["core.providers.memory.clawdin_memory.clawdin_memory"].__file__.startswith(str(root))


@needs_xiaozhi
def test_patched_intent_handler_compiles_and_calls_our_hook(installed_tree):
    root, _ = installed_tree
    source = (root / "core" / "handle" / "intentHandler.py").read_text(encoding="utf-8")
    compile(source, "intentHandler.py", "exec")
    hook = source.index("from clawdin.intents.xiaozhi_hook import handle_clawdin_intent")
    assert source.index("checkWakeupWords(conn, filtered_text)") < hook < source.index('if conn.intent_type == "function_call"')


@needs_xiaozhi
def test_intents_engine_gets_the_firmware_tool_names_from_the_config(installed_tree):
    config = load_real_config()
    cfg = IntentsConfig.from_dict(config["clawdin_intents"])
    assert cfg.tool("focus_start") == "self.clawdin.start_pomodoro"
    assert cfg.pomodoro_max_minutes == 120
    assert cfg.weather.latitude == pytest.approx(-34.6037)
    assert cfg.timezone == "America/Argentina/Buenos_Aires"


# --------------------------------------------------------------------------- 2. prompt
@needs_xiaozhi
def test_prompt_manager_with_our_template_never_geolocates_nor_fetches_weather(installed_tree):
    _, calls = installed_tree
    config = load_real_config()
    from core.utils.prompt_manager import PromptManager

    manager = PromptManager(config)
    assert manager.base_prompt_template and persona.PERSONA_SIGNATURE in manager.base_prompt_template
    manager.update_context_info(SimpleNamespace(device_id="aa:bb:cc:dd:ee:ff"), "200.45.10.1")
    assert "get_ip_info" not in calls, "con nuestra plantilla no se consulta whois.pconline.com.cn"
    assert "httpx_get" not in calls, "context_providers vacío: ningún pedido HTTP"

    prompt = manager.build_enhanced_prompt(config["prompt"], "aa:bb:cc:dd:ee:ff", "200.45.10.1")
    assert persona.CLAWDIN_IDENTITY in prompt
    assert "{{current_time}}" in prompt  # el server la completa en cada pedido
    assert "{}" not in prompt and "广州" not in prompt

    llm_mod = importlib.import_module("clawdin.llm.provider")
    llm = llm_mod.ClaudeLLMProvider(config["LLM"]["ClawdinClaude"])
    resolved = llm._resolve_system_prompt(prompt)
    date_line = re.compile(r"^- Fecha de hoy: .*$", re.MULTILINE)
    assert date_line.sub("", resolved) == date_line.sub("", prompt), "sólo cambia la línea de la fecha"
    # El server pone el día de la semana en chino (星期...): a Claude le llega en castellano.
    params, _ = llm.build_request(
        [{"role": "system", "content": prompt}, {"role": "user", "content": "hola"}], None
    )
    system = params["system"] if isinstance(params["system"], str) else "".join(b["text"] for b in params["system"])
    assert not re.search(r"[\u3000-\u9fff]", system), "nada en chino en el system prompt"
    assert any(day in system for day in persona.WEEKDAYS_ES)


def test_example_prompt_is_the_persona_identity():
    cfg = yaml.safe_load(TEMPLATE.read_text(encoding="utf-8"))
    assert cfg["prompt"] == persona.CLAWDIN_IDENTITY


# --------------------------------------------------------------------------- 3. contratos con el firmware
def _tools_in(source: str) -> dict[str, str]:
    """nombre -> texto de la llamada AddTool/AddUserOnlyTool (hasta el lambda)."""
    tools = {}
    for match in re.finditer(r'Add(?:UserOnly)?Tool\(\s*"([^"]+)"(.*?)\[', source, flags=re.DOTALL):
        tools[match.group(1)] = match.group(2)
    return tools


def firmware_tools() -> dict[str, str]:
    tools = _tools_in(BOARD_CC.read_text(encoding="utf-8"))
    if XIAOZHI_FW_MCP.is_file():
        tools.update(_tools_in(XIAOZHI_FW_MCP.read_text(encoding="utf-8")))
    return tools


# Herramientas que los intents ya saben llamar pero el firmware todavía no tiene
# (roadmap v2). Si el firmware las agrega, este test avisa para sacarlas de acá
# y actualizar el README.
PENDING_FIRMWARE_TOOLS = {
    "self.timer.start", "self.timer.cancel", "self.timer.status",
    "self.alarm.set", "self.alarm.cancel", "self.microphone.mute",
}


@pytest.mark.skipif(not XIAOZHI_FW_MCP.is_file(), reason="no está xiaozhi-esp32 en third_party")
def test_every_intent_tool_exists_in_the_firmware_or_is_a_known_gap():
    tools = firmware_tools()
    for key, name in DEFAULT_TOOL_NAMES.items():
        if name in PENDING_FIRMWARE_TOOLS:
            assert name not in tools, f"{name} ya existe en el firmware: sacala de PENDING_FIRMWARE_TOOLS"
        else:
            assert name in tools, f"el intent '{key}' llama a {name}, que el firmware no registra"


def test_pomodoro_tool_arguments_match_the_firmware():
    tools = firmware_tools()
    decl = tools[DEFAULT_TOOL_NAMES["focus_start"]]
    prop = re.search(r'Property\("minutes",\s*kPropertyTypeInteger,\s*(\d+),\s*(\d+),\s*(\d+)\)', decl)
    assert prop, decl
    default, low, high = map(int, prop.groups())
    cfg = IntentsConfig()
    assert default == cfg.pomodoro_default_minutes == 25
    assert low <= 1 and cfg.pomodoro_max_minutes <= high
    assert "Property(" not in tools[DEFAULT_TOOL_NAMES["focus_stop"]]


@pytest.mark.skipif(not XIAOZHI_FW_MCP.is_file(), reason="no está xiaozhi-esp32 en third_party")
def test_stock_volume_and_brightness_argument_names():
    tools = firmware_tools()
    assert 'Property("volume", kPropertyTypeInteger, 0, 100)' in tools["self.audio_speaker.set_volume"]
    assert 'Property("brightness", kPropertyTypeInteger, 0, 100)' in tools["self.screen.set_brightness"]


@pytest.mark.skipif(not XIAOZHI_FW_MCP.is_file(), reason="no está xiaozhi-esp32 en third_party")
def test_every_tool_the_studio_sync_calls_exists_with_those_arguments():
    from clawdin.device_sync.sync import TOOLS, _tool_args

    tools = firmware_tools()
    for key, name in TOOLS.items():
        assert name not in PENDING_FIRMWARE_TOOLS
        assert name in tools, f"device_sync llama a {name} ({key}), que el firmware no registra"
    expected = {
        "volume": _tool_args("volume", 50),
        "brightness": _tool_args("brightness", 50),
        "drama_mode": _tool_args("drama_mode", True),
        "night": _tool_args("night", {"enabled": True, "start": 23, "end": 8}),
        "wifi_add": {"ssid": "", "password": ""},
        "wifi_remove": {"ssid": ""},
    }
    for key, arguments in expected.items():
        declared = set(re.findall(r'Property\("([a-z_]+)"', tools[TOOLS[key]]))
        assert declared == set(arguments), f"{TOOLS[key]}: el firmware declara {declared}, el server manda {set(arguments)}"
    board = BOARD_CC.read_text(encoding="utf-8")
    for key in ("info", "night", "wifi_add", "wifi_remove"):
        # Sólo para el server: el LLM no las ve (y no gasta tokens).
        assert f'AddUserOnlyTool("{TOOLS[key]}"' in board


def director_emotions() -> set[str]:
    return set(re.findall(r'Eq\(emotion,\s*"([a-z_]+)"\)', DIRECTOR_CC.read_text(encoding="utf-8")))


# Emociones que el director ignora a propósito (no hay cara para eso).
IGNORED_BY_DIRECTOR = {"sleepy"}


def test_every_emotion_clawdin_can_say_moves_the_face():
    handled = director_emotions()
    llm_emotions = {emotion for emotion, _ in persona.ALLOWED_EMOJIS.values()}
    intent_emotions_used = {
        intent_emotions.EMOJI_MAP[getattr(intent_emotions, name)]
        for name in ("HAPPY", "WINK", "COOL", "RELAXED", "THINKING", "SAD", "NEUTRAL", "SURPRISED", "SLEEPY", "LAUGHING")
    }
    for emotion in sorted(llm_emotions | intent_emotions_used):
        assert emotion in handled or emotion in IGNORED_BY_DIRECTOR, f"el director no maneja '{emotion}'"
    assert "laughing" in handled and persona.ALLOWED_EMOJIS[persona.LAUGH_EMOJI][0] == "laughing"


# --------------------------------------------------------------------------- 4. deploy/
def test_dockerfile_copies_existing_paths_and_pins_the_tested_upstream():
    text = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    for src, _dst in re.findall(r"^COPY\s+(\S+)\s+(\S+)", text, flags=re.MULTILINE):
        assert (REPO_ROOT / src).exists(), f"COPY {src}: no existe en el repo"
    ignored = [line.strip() for line in (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
               if line.strip() and not line.startswith("#")]
    for needed in ("server", "deploy"):
        assert needed not in ignored
    image = re.search(r"ARG XIAOZHI_IMAGE=(\S+)", text).group(1)
    logger_py = XIAOZHI_DIR / "config" / "logger.py"
    if logger_py.is_file():
        version = re.search(r'SERVER_VERSION = "([\d.]+)"', logger_py.read_text(encoding="utf-8")).group(1)
        assert image.endswith(f":server_{version}"), "la imagen tiene que ser la versión contra la que se probó"


def test_entrypoint_is_posix_sh_with_lf_and_uses_the_template_from_the_image():
    raw = (DEPLOY / "entrypoint.sh").read_bytes()
    assert raw.startswith(b"#!/bin/sh\n") and b"\r\n" not in raw
    text = raw.decode("utf-8")
    dockerfile = (DEPLOY / "Dockerfile").read_text(encoding="utf-8")
    template_dst = re.search(r"COPY server/config\.example\.yaml (\S+)", dockerfile).group(1)
    assert template_dst in text
    assert "clawdin.deploy.render_config" in text and 'exec "$@"' in text


def test_compose_builds_from_the_repo_root_and_mounts_existing_files():
    compose = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text(encoding="utf-8"))
    build = compose["services"]["xiaozhi"]["build"]
    assert (DEPLOY / build["context"]).resolve() == REPO_ROOT.resolve()
    assert (DEPLOY / build["context"] / build["dockerfile"]).is_file()
    assert "ports" not in compose["services"]["xiaozhi"], "el server no se publica: sólo Caddy"
    for volume in compose["services"]["caddy"]["volumes"]:
        source = volume.split(":")[0]
        if source.startswith("./"):
            assert (DEPLOY / source).is_file(), source


def _env_example_names() -> set[str]:
    names = set()
    for line in (DEPLOY / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)=", line.strip())
        if match:
            names.add(match.group(1))
    return names


def test_every_variable_is_documented_in_env_example():
    documented = _env_example_names()
    # Sólo los valores del YAML (los comentarios de la plantilla explican la sintaxis con "${VAR}").
    values = yaml.safe_dump(yaml.safe_load(TEMPLATE.read_text(encoding="utf-8")), allow_unicode=True)
    used = set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", values))
    used |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]*)", (DEPLOY / "docker-compose.yml").read_text(encoding="utf-8")))
    used |= set(re.findall(r'"\$\{([A-Z][A-Z0-9_]*)', (DEPLOY / "entrypoint.sh").read_text(encoding="utf-8")))
    missing = sorted(used - documented)
    assert not missing, f"faltan en deploy/.env.example: {missing}"


def test_env_example_has_no_secrets_filled_in():
    for line in (DEPLOY / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Z_]*(KEY|SECRET|TOKEN)[A-Z_]*)=(.*)$", line.strip())
        if match:
            assert match.group(3) == "", f"{match.group(1)} tiene que quedar vacío en el ejemplo"


def test_caddyfile_only_uses_variables_that_compose_passes_to_caddy():
    caddy_env = yaml.safe_load((DEPLOY / "docker-compose.yml").read_text(encoding="utf-8"))["services"]["caddy"]["environment"]
    used = set(re.findall(r"\{\$([A-Z_]+)", (DEPLOY / "Caddyfile").read_text(encoding="utf-8")))
    assert used and used <= set(caddy_env)


def test_requirements_pin_the_versions_the_tests_ran_with():
    from importlib.metadata import version

    pins = dict(
        line.split("==") for line in (DEPLOY / "requirements-clawdin.txt").read_text(encoding="utf-8").splitlines()
        if "==" in line and not line.startswith("#")
    )
    assert pins["anthropic"] == version("anthropic")
    assert pins["pedalboard"] == version("pedalboard")
