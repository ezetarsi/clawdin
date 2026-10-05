"""install_relay.py: crea ~/.clawdin/relay.json sin secretos del repo, imprime los
hooks (no toca ~/.claude) y arma la línea del aparato."""

from __future__ import annotations

import base64
import json
import os
import stat
import subprocess
import sys

import pytest

import clawdin_relay as cr
import install_relay as ir
from conftest import RELAY


def test_creates_config_with_fresh_key_and_never_overwrites(clawdin_home, capsys):
    assert ir.main([]) == 0
    path = clawdin_home / "relay.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(bytes.fromhex(data["hmac_key"])) == 32
    assert data["device_id"].startswith("clawdin-")
    out = capsys.readouterr().out
    assert "Falta completar" in out  # host, usuario y clave los pone el usuario
    assert data["hmac_key"] not in out  # la clave no se imprime
    before = path.read_text(encoding="utf-8")
    assert ir.main([]) == 0
    assert path.read_text(encoding="utf-8") == before
    assert "no lo toco" in capsys.readouterr().out
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    else:
        acl = subprocess.run(["icacls", str(path)], capture_output=True, text=True).stdout
        assert "(I)" not in acl  # sin permisos heredados


def test_prints_the_hooks_block_and_does_not_touch_claude_settings(clawdin_home, capsys):
    ir.main([])
    out = capsys.readouterr().out
    block = json.loads(out[out.index('{\n  "hooks"'):out.index("\n}\n") + 2])
    hooks = block["hooks"]
    perm = hooks["PermissionRequest"][0]["hooks"][0]
    assert perm["type"] == "command" and perm["args"][-1] == "permission"
    assert perm["args"][0].endswith("clawdin_relay.py")
    assert perm["timeout"] >= 45  # 33 s de espera más la conexión
    assert "async" not in perm  # el permiso SÍ tiene que esperar
    assert perm["timeout"] == cr.HOOK_TIMEOUT_S > cr.WATCHDOG_S["permission"] > cr.HOOK_BUDGET_S
    for name, mode in (("Notification", "notification"), ("Stop", "stop")):
        entry = hooks[name][0]["hooks"][0]
        assert entry["args"][-1] == mode and entry["async"] is True
        # Con "async" Claude Code no aplica "timeout": no se pone para no mentir.
        assert "timeout" not in entry
    home = clawdin_home.parent
    assert not (home / ".claude").exists()


def test_device_line_roundtrip(clawdin_home):
    ir.main([])
    path = clawdin_home / "relay.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["broker"].update(host="x.s1.eu.hivemq.cloud", password="clave-pc")
    path.write_text(json.dumps(data), encoding="utf-8")
    cfg = cr.load_config(path)
    line = ir.device_line(cfg, "clawdin-aparato", "clave-del-aparato")
    command, arg = line.split(" ")
    assert command == "clawdin-relay-config"
    decoded = json.loads(base64.b64decode(arg))
    assert decoded == {"v": 1, "host": "x.s1.eu.hivemq.cloud", "port": 8883, "user": "clawdin-aparato",
                       "pass": "clave-del-aparato", "key": data["hmac_key"], "id": data["device_id"]}
    assert "clave-pc" not in base64.b64decode(arg).decode()  # la clave de la PC no viaja al aparato
    with pytest.raises(cr.ConfigError):
        ir.device_line(cfg, "clawdin-aparato", "")


def test_device_line_cli_reads_the_password_from_stdin(clawdin_home):
    ir.main([])
    path = clawdin_home / "relay.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["broker"].update(host="x.s1.eu.hivemq.cloud", password="clave-pc")
    path.write_text(json.dumps(data), encoding="utf-8")
    env = dict(os.environ)
    proc = subprocess.run([sys.executable, str(RELAY / "install_relay.py"), "--device-line",
                           "--device-password-stdin"], input="secreta\n", capture_output=True, text=True,
                          encoding="utf-8", env=env, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    line = proc.stdout.strip().splitlines()[-1]
    assert line.startswith("clawdin-relay-config ")
    assert json.loads(base64.b64decode(line.split(" ")[1]))["pass"] == "secreta"


def test_no_key_is_written_if_permissions_cannot_be_restricted(clawdin_home, monkeypatch, capsys):
    monkeypatch.setattr(ir, "restrict_permissions", lambda path, out=print: False)
    assert ir.main([]) == 1
    assert not (clawdin_home / "relay.json").exists()
    assert "no escribí la clave" in capsys.readouterr().out


def test_board_console_is_usb_serial_jtag_primary():
    """La REPL del relay lee del USB-C sólo si USB-Serial-JTAG es la consola PRIMARIA (ESP-IDF 6.1)."""
    boards = RELAY.parents[1] / "firmware" / "clawdin" / "boards"
    for board in ("clawdin-amoled-1.75", "clawdin-amoled-1.75c"):
        config = json.loads((boards / board / "config.json").read_text(encoding="utf-8"))
        for build in config["builds"]:
            assert "CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y" in build["sdkconfig_append"], board


def test_hook_python_prefers_the_system_interpreter():
    exe = ir.hook_python()
    assert os.path.isfile(exe)
    if sys.prefix != sys.base_prefix:  # en un venv: el Python base (el venv se puede borrar)
        assert os.path.dirname(exe).lower() != os.path.join(sys.prefix, "scripts").lower()
