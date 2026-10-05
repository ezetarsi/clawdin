"""Tests de clawdin.deploy.render_config: la plantilla -> data/.config.yaml."""

import os
import stat
import sys
from pathlib import Path

import pytest
import yaml

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.deploy import render_config as rc  # noqa: E402

REPO_ROOT = SERVER_DIR.parent
TEMPLATE = SERVER_DIR / "config.example.yaml"
UPSTREAM_CONFIG = REPO_ROOT / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server" / "config.yaml"

GOOD_ENV = {
    "CLAWDIN_DOMAIN": "clawdin.example.com",
    "CLAWDIN_AUTH_KEY": "0123456789abcdef0123456789abcdef",
    "ANTHROPIC_API_KEY": "sk-ant-api03-prueba",
    "GROQ_API_KEY": "gsk_prueba",
}


def sub(text, env):
    result = rc.RenderResult(config={})
    return rc.substitute(text, env, result, "x"), result


# --------------------------------------------------------------------------- sustitución
@pytest.mark.parametrize(
    "text, env, expected",
    [
        ("${A}", {"A": "1"}, "1"),
        ("pre-${A}-post", {"A": "x"}, "pre-x-post"),
        ("${A:-def}", {}, "def"),
        ("${A:-def}", {"A": ""}, "def"),
        ("${A-def}", {"A": ""}, ""),
        ("${A-def}", {}, "def"),
        ("${A:--34.6}", {}, "-34.6"),
        ("${A:-wss://${B}/v1/}", {"B": "dom"}, "wss://dom/v1/"),
        ("${A:-wss://${B}/v1/}", {"A": "ws://lan:8000/", "B": "dom"}, "ws://lan:8000/"),
        ("$${A}", {"A": "no"}, "${A}"),
        ("precio $5", {}, "precio $5"),
        ("${A:-a: b # c}", {}, "a: b # c"),
    ],
)
def test_substitution_grammar(text, env, expected):
    value, result = sub(text, env)
    assert value == expected
    assert result.errors == []


def test_required_and_plain_missing_are_errors():
    value, result = sub("${A:?poné A} y ${B}", {})
    assert value == " y "
    assert result.errors == ["x: poné A", "x: falta la variable B"]
    assert result.missing == {"A", "B"}


def test_default_with_required_inside_is_lazy():
    _, result = sub("${URL:-wss://${DOM:?falta DOM}/}", {"URL": "ws://x/"})
    assert result.errors == []
    _, result = sub("${URL:-wss://${DOM:?falta DOM}/}", {})
    assert result.errors == ["x: falta DOM"]


@pytest.mark.parametrize("bad", ["${A", "${1A}", "${A:+x}"])
def test_malformed_placeholders_raise(bad):
    with pytest.raises(rc.RenderError):
        sub(bad, {"A": "1"})


def test_values_with_yaml_specials_do_not_break_the_document():
    template = "a: ${X}\nb:\n  - ${Y}\n"
    result = rc.render(template, {"X": "valor: con # cosas", "Y": "uno, dos"})
    assert result.config == {"a": "valor: con # cosas", "b": ["uno, dos"]}


def test_only_whole_placeholders_with_numeric_defaults_become_numbers():
    template = "n: ${N:--3}\nf: ${F:--34.6037}\nmix: v${N:-1}\nkey: ${K}\nkey2: ${K2:-abc}\nlat: ${LAT:-0.0}\n"
    result = rc.render(template, {"K": "0123", "K2": "456", "LAT": "-31.42"})
    assert result.config["n"] == -3
    assert result.config["f"] == pytest.approx(-34.6037)
    assert result.config["mix"] == "v1"
    assert result.config["key"] == "0123", "una clave hecha de dígitos sigue siendo texto"
    assert result.config["key2"] == "456"
    assert result.config["lat"] == pytest.approx(-31.42)
    result = rc.render("lat: ${LAT:-0.0}\n", {"LAT": "Córdoba"})
    assert result.config["lat"] == "Córdoba"  # no es número: queda texto, y validate() lo marca


def test_weather_coordinates_must_be_numbers():
    cfg = render_example(dict(GOOD_ENV, CLAWDIN_WEATHER_LAT="Córdoba")).config
    errors, _ = rc.validate(cfg, GOOD_ENV, upstream())
    assert any("CLAWDIN_WEATHER_LAT" in e for e in errors)


def test_env_file_parsing(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comentario\n\nA=1\nexport B = dos\nC=\"con # numeral\"\nD='simple'\nE=valor # comentario\nF=\nruido\n",
        encoding="utf-8",
    )
    assert rc.load_env_file(env_file) == {
        "A": "1", "B": "dos", "C": "con # numeral", "D": "simple", "E": "valor", "F": "",
    }


# --------------------------------------------------------------------------- la plantilla real
def render_example(env):
    return rc.render(TEMPLATE.read_text(encoding="utf-8"), env)


def upstream():
    if not UPSTREAM_CONFIG.is_file():
        pytest.skip("no está el config.yaml de xiaozhi-server en third_party")
    return yaml.safe_load(UPSTREAM_CONFIG.read_text(encoding="utf-8"))


def test_example_renders_with_the_minimum_env():
    result = render_example(GOOD_ENV)
    assert result.errors == []
    cfg = result.config
    assert cfg["server"]["websocket"] == "wss://clawdin.example.com/xiaozhi/v1/"
    assert cfg["server"]["timezone_offset"] == -3
    assert cfg["server"]["auth_key"] == GOOD_ENV["CLAWDIN_AUTH_KEY"]
    # Las claves quedan como ${VARIABLE}: los proveedores las leen del entorno.
    assert cfg["LLM"]["ClawdinClaude"]["api_key"] == "${ANTHROPIC_API_KEY}"
    assert cfg["ASR"]["ClawdinASRGroq"]["api_key"] == "${GROQ_API_KEY}"
    assert cfg["ASR"]["ClawdinASROpenAI"]["api_key"] == "${OPENAI_API_KEY}"
    assert cfg["TTS"]["ClawdinRobotTTS"]["preset"] == "timido_tomas"
    assert cfg["clawdin_intents"]["weather"]["latitude"] == pytest.approx(-34.6037)
    errors, warnings = rc.validate(cfg, GOOD_ENV, upstream())
    assert errors == []


def test_example_lists_every_missing_secret_once():
    result = render_example({})
    errors, _ = rc.validate(result.config, {}, upstream(), result.missing)
    joined = "\n".join(result.errors + errors)
    for name in ("CLAWDIN_DOMAIN", "CLAWDIN_AUTH_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY"):
        assert name in joined
    assert joined.count("ANTHROPIC_API_KEY") == 1, "el mismo faltante no se repite con otras palabras"
    assert len(result.errors + errors) == 4


def test_lan_websocket_override_does_not_need_a_domain():
    env = dict(GOOD_ENV)
    del env["CLAWDIN_DOMAIN"]
    env["CLAWDIN_WEBSOCKET_URL"] = "ws://192.168.1.50:8000/xiaozhi/v1/"
    result = render_example(env)
    assert result.errors == []
    errors, warnings = rc.validate(result.config, env, upstream())
    assert errors == []
    assert any("ws://" in w for w in warnings)


def test_switching_asr_to_openai_needs_the_openai_key():
    env = dict(GOOD_ENV, CLAWDIN_ASR="ClawdinASROpenAI")
    result = render_example(env)
    errors, _ = rc.validate(result.config, env, upstream())
    assert any("OPENAI_API_KEY" in e for e in errors)
    env["OPENAI_API_KEY"] = "sk-proj-prueba"
    result = render_example(env)
    assert rc.validate(result.config, env, upstream())[0] == []


def test_rendered_example_has_no_api_keys(monkeypatch):
    from clawdin.asr.whisper_client import GROQ_TRANSCRIPTIONS_URL
    from clawdin.asr.whisper_client import resolve_api_key as asr_key
    from clawdin.llm.provider import resolve_api_key as llm_key

    env = dict(GOOD_ENV, OPENAI_API_KEY="sk-proj-prueba")
    result = render_example(env)
    text = yaml.safe_dump(result.config, allow_unicode=True)
    for name in ("ANTHROPIC_API_KEY", "GROQ_API_KEY", "OPENAI_API_KEY"):
        assert env[name] not in text, f"{name} quedó escrita en la config"
    # Los proveedores de Clawdin la resuelven del entorno al arrancar.
    assert asr_key(result.config["ASR"]["ClawdinASRGroq"], GROQ_TRANSCRIPTIONS_URL, env) == "gsk_prueba"
    monkeypatch.setenv("ANTHROPIC_API_KEY", env["ANTHROPIC_API_KEY"])
    assert llm_key(result.config["LLM"]["ClawdinClaude"]) == env["ANTHROPIC_API_KEY"]


def test_missing_anthropic_key_is_still_reported():
    env = dict(GOOD_ENV)
    del env["ANTHROPIC_API_KEY"]
    result = render_example(env)
    assert result.errors == []  # $${...} no es una variable para render
    errors, _ = rc.validate(result.config, env, upstream(), result.missing)
    assert errors == ["falta la clave de Anthropic: definí ANTHROPIC_API_KEY (console.anthropic.com)"]


def test_upstream_asr_fallbacks_are_opt_in():
    # Los de fábrica (type: openai) no leen ${VARIABLE}: no vienen armados y
    # elegirlos sin agregar el bloque da un error claro.
    assert "GroqASR" not in render_example(GOOD_ENV).config["ASR"]
    env = dict(GOOD_ENV, CLAWDIN_ASR="GroqASR")
    result = render_example(env)
    errors, _ = rc.validate(result.config, env, upstream())
    assert any("GroqASR" in e for e in errors)


def test_unknown_selection_and_bad_preset_are_reported():
    env = dict(GOOD_ENV, CLAWDIN_ASR="NoExiste", CLAWDIN_TTS_PRESET="trompeta")
    result = render_example(env)
    errors, _ = rc.validate(result.config, env, upstream())
    assert any("ASR.NoExiste" in e for e in errors)
    assert any("preset" in e for e in errors)


def test_validation_warnings():
    cfg = render_example(GOOD_ENV).config
    cfg["exit_commands"] = ["chau"]
    cfg["manager-api"] = {"url": "http://panel"}
    _, warnings = rc.validate(cfg, GOOD_ENV, upstream())
    assert any("exit_commands" in w for w in warnings)
    assert any("manager-api" in w for w in warnings)


def test_short_auth_key_and_string_timezone_are_errors():
    cfg = render_example(dict(GOOD_ENV, CLAWDIN_AUTH_KEY="corta")).config
    cfg["server"]["timezone_offset"] = "-3"
    errors, _ = rc.validate(cfg, GOOD_ENV, upstream())
    assert any("CLAWDIN_AUTH_KEY" in e for e in errors)
    assert any("timezone_offset" in e for e in errors)


# --------------------------------------------------------------------------- CLI
def run_cli(args, env):
    lines = []
    code = rc.main(args, environ=env, out=lines.append)
    return code, lines


def test_cli_writes_a_private_file_that_the_server_merge_accepts(tmp_path):
    server = tmp_path / "xiaozhi-server"
    (server / "data").mkdir(parents=True)
    (server / "config.yaml").write_text(UPSTREAM_CONFIG.read_text(encoding="utf-8") if UPSTREAM_CONFIG.is_file() else "{}",
                                        encoding="utf-8")
    output = server / "data" / ".config.yaml"
    code, lines = run_cli(["--template", str(TEMPLATE), "--output", str(output)], GOOD_ENV)
    assert code == 0, lines
    text = output.read_text(encoding="utf-8")
    assert text.startswith("# Generado por clawdin.deploy.render_config")
    # Sólo las claves de las APIs quedan como variables (se leen del entorno).
    assert text.count("${") == 3
    for name in ("ANTHROPIC_API_KEY", "GROQ_API_KEY"):
        assert GOOD_ENV[name] not in text
    assert yaml.safe_load(text)["server"]["auth_key"] == GOOD_ENV["CLAWDIN_AUTH_KEY"]
    if os.name == "posix":
        assert stat.S_IMODE(output.stat().st_mode) == 0o600
    assert any("ASR: ClawdinASRGroq" in line for line in lines)
    assert not any(GOOD_ENV["ANTHROPIC_API_KEY"] in line for line in lines), "el resumen no muestra claves"


def test_cli_fails_without_secrets_and_writes_nothing(tmp_path):
    output = tmp_path / "data" / ".config.yaml"
    code, lines = run_cli(["--template", str(TEMPLATE), "--output", str(output)], {})
    assert code == 1
    assert not output.exists()
    assert any("deploy/.env.example" in line for line in lines)


def test_cli_env_file_and_real_env_priority(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("\n".join(f"{k}={v}" for k, v in GOOD_ENV.items()) + "\nCLAWDIN_TTS_PRESET=G\n", encoding="utf-8")
    output = tmp_path / "out.yaml"
    code, _ = run_cli(
        ["--template", str(TEMPLATE), "--env-file", str(env_file), "--output", str(output)],
        {"CLAWDIN_TTS_PRESET": "pompita_elena"},
    )
    assert code == 0
    assert yaml.safe_load(output.read_text(encoding="utf-8"))["TTS"]["ClawdinRobotTTS"]["preset"] == "pompita_elena"


def test_cli_check_mode_does_not_write(tmp_path):
    code, lines = run_cli(["--template", str(TEMPLATE), "--check"], GOOD_ENV)
    assert code == 0 and lines[-1].startswith("Config válida")


def test_cli_reports_template_errors(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: ${SIN_CERRAR\n", encoding="utf-8")
    code, lines = run_cli(["--template", str(bad), "--check"], {})
    assert code == 2 and "ERROR en la plantilla" in lines[0]


def test_cli_stdout_output_redacts_secrets(capsys):
    env = dict(GOOD_ENV)
    template = "server:\n  auth_key: ${CLAWDIN_AUTH_KEY}\nLLM:\n  X:\n    api_key: ${ANTHROPIC_API_KEY}\n    otra: $${ANTHROPIC_API_KEY}\n    model_name: m\n"
    code, lines = run_cli(["--template", str(TEMPLATE), "--output", "-"], env)
    assert code == 0, lines
    printed = capsys.readouterr().out
    assert "auth_key: '***'" in printed
    for name in ("CLAWDIN_AUTH_KEY", "ANTHROPIC_API_KEY", "GROQ_API_KEY"):
        assert env[name] not in printed
    assert any("***" in line for line in lines)
    redacted = rc.redact_secrets(rc.render(template, env).config)
    assert redacted["server"]["auth_key"] == "***"
    assert redacted["LLM"]["X"]["api_key"] == "***"
    assert redacted["LLM"]["X"]["otra"] == "${ANTHROPIC_API_KEY}"
    assert redacted["LLM"]["X"]["model_name"] == "m"
