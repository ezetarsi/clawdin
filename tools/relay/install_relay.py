"""Instala el relay de Clawdin en esta compu (sin tocar la configuración de Claude Code).

    python tools/relay/install_relay.py                  crea ~/.clawdin/relay.json e imprime el bloque de hooks
    python tools/relay/install_relay.py --device-line    imprime la línea para configurar el aparato

Qué hace:
  1. Si no existe ~/.clawdin/relay.json, lo crea a partir de relay.example.json
     con una clave HMAC nueva (32 bytes al azar) y un id de aparato nuevo, y lo
     deja legible sólo para tu usuario (chmod 600; en Windows, icacls sin
     herencia y sólo tu usuario). Si ya existe, no lo toca: lo revisa y te dice
     qué falta.
  2. Imprime el bloque "hooks" para que lo pegues vos en ~/.claude/settings.json
     (este script NO modifica tu configuración de Claude Code).
  3. Con --device-line: te pide el usuario y la clave del APARATO en el broker
     (no se guardan en la PC) y arma la línea "clawdin-relay-config ..." que se
     pega en la consola del Studio con Clawdin enchufado por USB.

Sólo biblioteca estándar.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from clawdin_relay import HOOK_TIMEOUT_S, ConfigError, config_path, home_dir, load_config  # noqa: E402

EXAMPLE = HERE / "relay.example.json"
HOOK = HERE / "clawdin_relay.py"
DEVICE_PREFIX = "clawdin-relay-config"
DEVICE_LINE_MAX = 900  # el aparato lee líneas de hasta 1023 caracteres


def hook_python() -> str:
    """El Python que va a correr el hook: el del sistema, no el de un venv que se puede borrar."""
    exe = sys.executable
    if sys.prefix != sys.base_prefix:
        base = getattr(sys, "_base_executable", "") or ""
        if base and Path(base).is_file():
            exe = base
    return exe


def hooks_block(python: str, script: str) -> dict:
    def hook(mode: str, timeout: int | None = None, run_async: bool = False) -> dict:
        entry = {"type": "command", "command": python, "args": [script, mode]}
        if timeout is not None:
            entry["timeout"] = timeout
        if run_async:
            entry["async"] = True
        return entry

    return {
        "hooks": {
            # El relay entra en 50 s (conexión + 33 s esperando a Clawdin) y se
            # corta solo a los 57: 60 s de timeout.
            "PermissionRequest": [{"matcher": "*", "hooks": [hook("permission", HOOK_TIMEOUT_S)]}],
            # Avisos: en segundo plano, no frenan a Claude Code. Con "async"
            # Claude Code no aplica "timeout": el hook se corta solo a los 30 s.
            "Notification": [{"matcher": "*", "hooks": [hook("notification", run_async=True)]}],
            "Stop": [{"hooks": [hook("stop", run_async=True)]}],
        }
    }


def restrict_permissions(path: Path, out=print) -> bool:
    """Que sólo tu usuario pueda leer el archivo."""
    try:
        if os.name == "nt":
            user = os.environ.get("USERNAME") or getpass.getuser()
            proc = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:F"],
                                  capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                out(f"AVISO: no pude restringir los permisos de {path} (icacls: {proc.stdout.strip() or proc.stderr.strip()})")
                return False
        else:
            path.chmod(0o600)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        out(f"AVISO: no pude restringir los permisos de {path}: {exc}")
        return False


def create_config(path: Path, out=print) -> dict:
    data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    data["hmac_key"] = secrets.token_hex(32)
    data["device_id"] = f"clawdin-{secrets.token_hex(3)}"
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.parent.chmod(0o700)
    # Se crea vacío, se restringe y recién después se escribe la clave. Si no
    # se pudo restringir, la clave no se escribe.
    path.touch(exist_ok=False)
    if not restrict_permissions(path, out):
        path.unlink(missing_ok=True)
        raise ConfigError(f"no pude dejar {path} legible sólo para tu usuario: no escribí la clave")
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return data


def device_config(cfg, username: str, password: str) -> dict:
    return {"v": 1, "host": cfg.host, "port": cfg.port, "user": username, "pass": password,
            "key": cfg.key.hex(), "id": cfg.device_id}


def device_line(cfg, username: str, password: str) -> str:
    if not cfg.tls:
        raise ConfigError("el aparato sólo se conecta con TLS: configurá un broker de verdad (tls: true)")
    if not username or not password:
        raise ConfigError("hacen falta el usuario y la clave del aparato en el broker")
    raw = json.dumps(device_config(cfg, username, password), ensure_ascii=False, separators=(",", ":"))
    line = f"{DEVICE_PREFIX} {base64.b64encode(raw.encode('utf-8')).decode('ascii')}"
    if len(line) > DEVICE_LINE_MAX:
        raise ConfigError("la configuración del aparato quedó muy larga (¿host, usuario o clave enormes?)")
    return line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--device-line", action="store_true",
                        help="armar la línea de configuración para el aparato")
    parser.add_argument("--device-user", default="clawdin-aparato", help="usuario del aparato en el broker")
    parser.add_argument("--device-password-stdin", action="store_true",
                        help="leer la clave del aparato de la entrada estándar (sin preguntar)")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    path = config_path()
    if args.device_line:
        try:
            cfg = load_config(path)
            if args.device_password_stdin:
                password = sys.stdin.readline().strip()
            else:
                password = getpass.getpass(f"Clave del usuario {args.device_user} (la del APARATO en el broker): ")
            line = device_line(cfg, args.device_user, password)
        except ConfigError as exc:
            print(f"No puedo armar la línea: {exc}")
            return 1
        print("Pegá esta línea en Clawdin Studio > Consola > Mandar a la placa, con Clawdin enchufado por USB.")
        print("Tiene la clave del broker y la clave HMAC: no la guardes ni la mandes por chat.")
        print()
        print(line)
        return 0

    if path.exists():
        print(f"Ya existe {path}: no lo toco.")
    else:
        try:
            create_config(path)
        except ConfigError as exc:
            print(f"No pude crear la configuración: {exc}")
            return 1
        print(f"Creé {path} con una clave HMAC y un id de aparato nuevos.")
        print("Completá broker.host, broker.username y broker.password (los del usuario de la PC en tu broker).")
    try:
        cfg = load_config(path)
        print(f"La configuración está completa (aparato {cfg.device_id}). Probala con:")
        print(f'  "{hook_python()}" "{HOOK}" --check')
    except ConfigError as exc:
        print(f"Falta completar: {exc}")
    print()
    print("Hooks para Claude Code: agregá esto a ~/.claude/settings.json (si ya tenés \"hooks\",")
    print("sumá estas tres entradas a las tuyas). Este script no lo hace por vos.")
    print()
    print(json.dumps(hooks_block(hook_python(), str(HOOK)), indent=2))
    print()
    print(f"Logs del relay: {home_dir() / 'relay.log'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
