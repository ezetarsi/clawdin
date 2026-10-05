"""Arma ``data/.config.yaml`` de xiaozhi-server a partir de ``config.example.yaml``.

xiaozhi-server lee ``config.yaml`` (los defaults de fábrica) y encima le aplica
``data/.config.yaml`` (``config/config_loader.py``: ``merge_configs``, recursivo,
las listas se reemplazan enteras). No expande variables de entorno, así que las
claves no pueden quedar como ``${...}`` en el archivo que lee. Este script:

1. lee la plantilla (``server/config.example.yaml``);
2. reemplaza ``${VAR}``, ``${VAR:-default}`` y ``${VAR:?mensaje}`` en los valores
   (no en el texto crudo: un valor con ``:`` o ``#`` no rompe el YAML). Los
   defaults pueden tener otras variables adentro. ``$${`` queda como ``${``;
3. valida lo indispensable (claves de los proveedores elegidos, URL del
   websocket, clave de autenticación) contra la config de fábrica si está;
4. escribe el resultado con permisos 600.

Las claves de las APIs van en la plantilla como ``$${VARIABLE}``: quedan como
``${VARIABLE}`` en el archivo y los proveedores de Clawdin las leen del entorno
al arrancar, así que ``data/.config.yaml`` no las guarda. ``server.auth_key`` sí
queda escrita (el server la lee sólo de ahí).

Uso:

    python -m clawdin.deploy.render_config --template config.example.yaml --output data/.config.yaml
    python -m clawdin.deploy.render_config --template ... --check            # sólo validar
    python -m clawdin.deploy.render_config --template ... --env-file .env --output -   # para mirar

Con ``--output -`` los valores secretos (``api_key``, ``auth_key``, ``secret``,
``token``, ``password``) se muestran como ``***``: sirve para revisar la config,
no para usarla.

Si la salida es ``<dir>/data/.config.yaml`` y existe ``<dir>/config.yaml``, se usa
como base para validar (o pasala con ``--base``).
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

if __package__ in (None, ""):  # corrido como script: que encuentre el paquete clawdin
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_INT_RE = re.compile(r"-?\d+")
_FLOAT_RE = re.compile(r"-?\d+\.\d+")
_PLACEHOLDER_HINTS = ("你", "placeholder", "xxx", "your", "tu_", "tu-")


class RenderError(ValueError):
    """Faltan variables obligatorias o la plantilla está mal escrita."""


@dataclass
class RenderResult:
    config: dict
    used: set = field(default_factory=set)  # variables leídas del entorno
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    missing: set = field(default_factory=set)  # variables obligatorias que faltaron


# --------------------------------------------------------------------------- sustitución
def _find_closing(text: str, start: int) -> int:
    """Índice de la ``}`` que cierra el ``${`` que empieza en ``start``."""
    depth = 0
    i = start
    while i < len(text):
        if text.startswith("${", i):
            depth += 1
            i += 2
            continue
        if text[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    raise RenderError(f"falta cerrar '${{' en: {text!r}")


def substitute(text: str, env: Mapping[str, str], result: RenderResult, where: str = "") -> str:
    """Reemplaza las variables de ``text``. Los errores se juntan en ``result.errors``."""
    out: list[str] = []
    i = 0
    while i < len(text):
        if text.startswith("$${", i):
            out.append("${")
            i += 3
            continue
        if not text.startswith("${", i):
            out.append(text[i])
            i += 1
            continue
        end = _find_closing(text, i)
        body = text[i + 2:end]
        match = _NAME_RE.match(body)
        if not match:
            raise RenderError(f"nombre de variable inválido en {where or text!r}: ${{{body}}}")
        name, rest = match.group(0), body[match.end():]
        value = env.get(name)
        result.used.add(name)
        if rest == "":
            if value is None:
                result.errors.append(f"{where}: falta la variable {name}")
                result.missing.add(name)
                value = ""
        elif rest.startswith(":-") or rest.startswith("-"):
            default = rest[2:] if rest.startswith(":-") else rest[1:]
            empty_counts = rest.startswith(":-")
            if value is None or (empty_counts and value == ""):
                value = substitute(default, env, result, where)
        elif rest.startswith(":?") or rest.startswith("?"):
            message = rest[2:] if rest.startswith(":?") else rest[1:]
            empty_counts = rest.startswith(":?")
            if value is None or (empty_counts and value == ""):
                message = substitute(message, env, result, where) if message else f"falta la variable {name}"
                result.errors.append(f"{where}: {message}")
                result.missing.add(name)
                value = ""
        else:
            raise RenderError(f"sintaxis no soportada en {where or text!r}: ${{{body}}} (usá :- o :?)")
        out.append(value)
        i = end + 1
    return "".join(out)


def _coerce(original: str, rendered: str) -> Any:
    """Devuelve un número si el valor era sólo una variable con default numérico.

    ``latitude: ${LAT:--34.6}`` queda como número; ``api_key: ${KEY}`` queda
    siempre como texto, aunque la clave sean sólo dígitos (no pierde ceros).
    """
    stripped = original.strip()
    if not (stripped.startswith("${") and _find_closing(stripped, 0) == len(stripped) - 1):
        return rendered
    match = _NAME_RE.match(stripped[2:-1])
    rest = stripped[2:-1][match.end():] if match else ""
    default = rest[2:] if rest.startswith(":-") else rest[1:] if rest.startswith("-") else None
    if default is None or not (_INT_RE.fullmatch(default) or _FLOAT_RE.fullmatch(default)):
        return rendered
    value = rendered.strip()
    if _INT_RE.fullmatch(value):
        return int(value)
    if _FLOAT_RE.fullmatch(value):
        return float(value)
    return rendered


def _walk(node: Any, env: Mapping[str, str], result: RenderResult, path: str) -> Any:
    if isinstance(node, dict):
        return {key: _walk(value, env, result, f"{path}.{key}" if path else str(key)) for key, value in node.items()}
    if isinstance(node, list):
        return [_walk(value, env, result, f"{path}[{n}]") for n, value in enumerate(node)]
    if isinstance(node, str) and "$" in node:
        return _coerce(node, substitute(node, env, result, path))
    return node


def render(template_text: str, env: Mapping[str, str]) -> RenderResult:
    data = yaml.safe_load(template_text) or {}
    if not isinstance(data, dict):
        raise RenderError("la plantilla tiene que ser un diccionario YAML")
    result = RenderResult(config={})
    result.config = _walk(data, env, result, "")
    return result


# --------------------------------------------------------------------------- validación
def merge_configs(default_config: Any, custom_config: Any) -> Any:
    """Copia de ``config/config_loader.py::merge_configs`` de xiaozhi-server 0.9.7."""
    if not isinstance(default_config, Mapping) or not isinstance(custom_config, Mapping):
        return custom_config
    merged = dict(default_config)
    for key, value in custom_config.items():
        if key in merged and isinstance(merged[key], Mapping) and isinstance(value, Mapping):
            merged[key] = merge_configs(merged[key], value)
        else:
            merged[key] = value
    return merged


def _is_placeholder(value: Any) -> bool:
    if not isinstance(value, str) or not value.strip():
        return True
    lowered = value.lower()
    return any(hint in lowered for hint in _PLACEHOLDER_HINTS) or " " in value.strip()


def _selected(cfg: dict, module: str) -> tuple[str | None, dict | None]:
    name = (cfg.get("selected_module") or {}).get(module)
    if not name:
        return None, None
    block = (cfg.get(module) or {}).get(name)
    return name, block if isinstance(block, dict) else None


def _llm_key(block: dict, env: Mapping[str, str]) -> str | None:
    raw = block.get("api_key")
    if isinstance(raw, str) and raw.strip() and not _is_placeholder(raw) and not raw.strip().startswith("$"):
        return raw.strip()
    env_name = str(block.get("api_key_env") or "ANTHROPIC_API_KEY")
    return env.get(env_name) or None


def validate(cfg: dict, env: Mapping[str, str], base: dict | None = None,
             missing: set | frozenset = frozenset()) -> tuple[list[str], list[str]]:
    """(errores, advertencias) de la config ya renderizada.

    ``missing``: variables que ya se informaron como faltantes al renderizar
    (para no repetir el mismo error con otras palabras).
    """
    errors: list[str] = []
    warnings: list[str] = []
    merged = merge_configs(base, cfg) if base else cfg

    if merged.get("manager-api", {}).get("url"):
        warnings.append("hay manager-api.url: el server va a ignorar este archivo y pedir la config al panel")

    for module in ("VAD", "ASR", "LLM", "TTS", "Intent", "Memory"):
        name, block = _selected(merged, module)
        if name is None:
            if module in ("ASR", "LLM", "TTS"):
                errors.append(f"selected_module.{module} está vacío")
            continue
        # Sin la config de fábrica no se puede saber si el bloque viene de ahí.
        if block is None and base is not None:
            errors.append(f"selected_module.{module} = {name}, pero no existe el bloque {module}.{name}")

    name, block = _selected(merged, "LLM")
    if (block and block.get("type") == "clawdin_claude" and not _llm_key(block, env)
            and "ANTHROPIC_API_KEY" not in missing):
        errors.append("falta la clave de Anthropic: definí ANTHROPIC_API_KEY (console.anthropic.com)")

    name, block = _selected(merged, "ASR")
    if block:
        asr_type = block.get("type")
        if asr_type == "clawdin_asr":
            from clawdin.asr.whisper_client import GROQ_TRANSCRIPTIONS_URL, resolve_api_key

            if not resolve_api_key(block, str(block.get("base_url") or GROQ_TRANSCRIPTIONS_URL), env):
                errors.append(f"falta la clave del ASR {name}: definí GROQ_API_KEY u OPENAI_API_KEY según el proveedor")
        elif asr_type == "openai" and _is_placeholder(block.get("api_key")):
            errors.append(f"falta la clave del ASR {name} (api_key)")

    name, block = _selected(merged, "TTS")
    if block and block.get("type") == "clawdin_robot":
        preset = env.get("CLAWDIN_TTS_PRESET") or block.get("preset") or "timido_tomas"
        try:
            from clawdin.tts.robot_voice import UnknownPresetError, get_preset
        except ImportError as exc:  # sin numpy/pedalboard no se puede validar el preset
            warnings.append(f"no pude validar el preset de voz ({exc})")
        else:
            try:
                get_preset(str(preset))
            except UnknownPresetError as exc:
                errors.append(f"preset de voz desconocido: {exc}")

    server = merged.get("server") or {}
    ws = str(server.get("websocket") or "")
    ws_already_reported = bool(missing & {"CLAWDIN_DOMAIN", "CLAWDIN_WEBSOCKET_URL"})
    if not ws_already_reported:
        if not ws or "你" in ws:
            errors.append("server.websocket no está configurado (definí CLAWDIN_DOMAIN o CLAWDIN_WEBSOCKET_URL)")
        elif not ws.startswith(("ws://", "wss://")):
            errors.append(f"server.websocket tiene que empezar con ws:// o wss://: {ws}")
        elif ws.startswith("ws://"):
            warnings.append("server.websocket usa ws:// (sin TLS): sólo para pruebas en la red local")

    auth = server.get("auth") or {}
    key = str(server.get("auth_key") or "")
    if auth.get("enabled") and (len(key) < 16 or "你" in key) and "CLAWDIN_AUTH_KEY" not in missing:
        errors.append("server.auth está activado pero falta CLAWDIN_AUTH_KEY (16 caracteres o más; ej.: openssl rand -hex 32)")

    offset = server.get("timezone_offset")
    if offset is not None and not isinstance(offset, (int, float)):
        errors.append(f"server.timezone_offset tiene que ser un número de horas (Argentina: -3), no {offset!r}")

    weather = ((merged.get("clawdin_intents") or {}).get("weather")) or {}
    for key, env_name in (("latitude", "CLAWDIN_WEATHER_LAT"), ("longitude", "CLAWDIN_WEATHER_LON")):
        if key in weather and not isinstance(weather[key], (int, float)):
            errors.append(f"clawdin_intents.weather.{key} tiene que ser un número ({env_name}), no {weather[key]!r}")

    for command in merged.get("exit_commands") or []:
        if str(command).strip().lower() in ("chau", "nos vemos", "adiós", "adios", "hasta luego"):
            warnings.append(f"exit_commands tiene '{command}': corta la conexión antes de que Clawdin se despida")

    template = merged.get("prompt_template")
    if template and not Path(str(template)).exists():
        warnings.append(f"no encuentro prompt_template: {template} (en el contenedor tiene que existir esa ruta)")

    return errors, warnings


# --------------------------------------------------------------------------- CLI
def load_env_file(path: Path) -> dict[str, str]:
    """Lee un .env simple (KEY=VALUE, comentarios con #, comillas opcionales)."""
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def summary(cfg: dict) -> list[str]:
    lines = []
    for module in ("VAD", "ASR", "LLM", "TTS", "Intent", "Memory"):
        name, block = _selected(cfg, module)
        if not name:
            continue
        detail = ""
        if block:
            parts = [str(block.get("type", ""))]
            for key in ("model_name", "preset", "base_url"):
                if block.get(key):
                    parts.append(f"{key}={block[key]}")
            detail = " (" + ", ".join(p for p in parts if p) + ")"
        lines.append(f"{module}: {name}{detail}")
    server = cfg.get("server") or {}
    if server.get("websocket"):
        lines.append(f"websocket: {server['websocket']}")
    return lines


HEADER = (
    "# Generado por clawdin.deploy.render_config a partir de {template}.\n"
    "# No lo edites: se vuelve a generar en cada arranque. Cambiá la plantilla o el .env.\n"
)


_SECRET_KEY_HINTS = ("api_key", "auth_key", "secret", "token", "password")
_ENV_REF_RE = re.compile(r"\$\{\w+\}")


def redact_secrets(node: Any) -> Any:
    """Copia de la config con los valores secretos como ``***`` (salvo ``${VARIABLE}``)."""
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            secret = any(hint in str(key).lower() for hint in _SECRET_KEY_HINTS)
            if secret and isinstance(value, str) and value.strip() and not _ENV_REF_RE.fullmatch(value.strip()):
                out[key] = "***"
            else:
                out[key] = redact_secrets(value)
        return out
    if isinstance(node, list):
        return [redact_secrets(value) for value in node]
    return node


def write_output(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def main(argv: list[str] | None = None, environ: Mapping[str, str] | None = None,
         out: Callable[[str], None] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--template", required=True, help="config.example.yaml (o tu copia)")
    parser.add_argument("--output", default=None, help="data/.config.yaml del server, o '-' para la salida estándar")
    parser.add_argument("--base", default=None, help="config.yaml de fábrica del server, para validar")
    parser.add_argument("--env-file", default=None, help="archivo .env con variables (el entorno real tiene prioridad)")
    parser.add_argument("--check", action="store_true", help="sólo validar, no escribir")
    args = parser.parse_args(argv)
    if out is None:
        # Con --output - el YAML va a stdout; los mensajes, a stderr.
        stream = sys.stderr if args.output == "-" else sys.stdout
        out = lambda message: print(message, file=stream)  # noqa: E731

    env: dict[str, str] = {}
    if args.env_file:
        env.update(load_env_file(Path(args.env_file)))
    env.update(dict(os.environ if environ is None else environ))

    template_path = Path(args.template)
    try:
        result = render(template_path.read_text(encoding="utf-8"), env)
    except (RenderError, yaml.YAMLError) as exc:
        out(f"ERROR en la plantilla {template_path}: {exc}")
        return 2

    base_path = Path(args.base) if args.base else None
    if base_path is None and args.output and args.output != "-":
        candidate = Path(args.output).resolve().parent.parent / "config.yaml"
        if candidate.is_file():
            base_path = candidate
    base = yaml.safe_load(base_path.read_text(encoding="utf-8")) if base_path else None

    errors, warnings = validate(result.config, env, base, result.missing)
    errors = result.errors + errors
    for warning in warnings:
        out(f"aviso: {warning}")
    if errors:
        for error in errors:
            out(f"ERROR: {error}")
        out("No se generó la config. Revisá el .env (hay un ejemplo en deploy/.env.example).")
        return 1

    for line in summary(merge_configs(base, result.config) if base else result.config):
        out(f"  {line}")
    if args.check or not args.output:
        out("Config válida." + ("" if args.check else " (sin --output no se escribe nada)"))
        return 0

    to_stdout = args.output == "-"
    text = HEADER.format(template=template_path.name) + yaml.safe_dump(
        redact_secrets(result.config) if to_stdout else result.config,
        allow_unicode=True, sort_keys=False, width=1000, default_flow_style=False,
    )
    if to_stdout:
        out("(los valores secretos se muestran como ***)")
        buffer = getattr(sys.stdout, "buffer", None)
        if buffer is not None:  # UTF-8 aunque la consola sea cp1252 (Windows)
            sys.stdout.flush()
            buffer.write(text.encode("utf-8"))
            buffer.flush()
        else:
            sys.stdout.write(text)
    else:
        write_output(Path(args.output), text)
        out(f"Config escrita en {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
