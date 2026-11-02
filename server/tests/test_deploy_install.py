"""Tests de clawdin.deploy.install_into_server sobre una copia del árbol de xiaozhi-server."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, XIAOZHI_DIR, copy_server_tree, have_xiaozhi  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))
from clawdin.deploy import install_into_server as inst  # noqa: E402

pytestmark = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")

HOOK_MARK = "# >>> clawdin-intents"


def tree_hash(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


@pytest.fixture()
def tree(tmp_path):
    return copy_server_tree(tmp_path / "xiaozhi-server")


def run(argv):
    return inst.main([str(a) for a in argv])


def test_install_copies_the_bridges_and_patches_intents(tree, capsys):
    assert run([tree, "--check"]) == 1
    assert run([tree]) == 0
    for bridge in inst.BRIDGES:
        target = tree / bridge.target
        assert target.read_bytes() == bridge.source.read_bytes(), bridge.kind
    handler = (tree / "core" / "handle" / "intentHandler.py").read_text(encoding="utf-8")
    assert HOOK_MARK in handler
    compile(handler, "intentHandler.py", "exec")
    assert (tree / "core" / "handle" / "intentHandler.py.clawdin-orig").is_file()
    hello = (tree / "core" / "handle" / "helloHandle.py").read_text(encoding="utf-8")
    assert "# >>> clawdin-device-sync" in hello and "on_device_hello(conn)" in hello
    compile(hello, "helloHandle.py", "exec")
    http = (tree / "core" / "http_server.py").read_text(encoding="utf-8")
    assert "# >>> clawdin-device-sync" in http and "add_sync_routes(app, self.config)" in http
    compile(http, "http_server.py", "exec")
    assert run([tree, "--check"]) == 0
    assert "Clawdin instalado." in capsys.readouterr().out


def test_bridges_land_where_the_upstream_loaders_look(tree):
    run([tree])
    # core/utils/llm.py: core/providers/llm/<type>/<type>.py ; tts y asr: core/providers/<kind>/<type>.py
    assert (tree / "core/providers/llm/clawdin_claude/clawdin_claude.py").is_file()
    assert (tree / "core/providers/tts/clawdin_robot.py").is_file()
    assert (tree / "core/providers/asr/clawdin_asr.py").is_file()
    assert (tree / "core/providers/memory/clawdin_memory/clawdin_memory.py").is_file()
    loaders = {kind: (tree / "core" / "utils" / f"{kind}.py").read_text(encoding="utf-8") for kind in ("llm", "tts", "asr")}
    assert "os.path.join('core', 'providers', 'llm', class_name, f'{class_name}.py')" in loaders["llm"]
    assert "'core', 'providers', 'asr', f'{class_name}.py'" in loaders["asr"]


def test_install_is_idempotent(tree, capsys):
    assert run([tree]) == 0
    first = tree_hash(tree)
    capsys.readouterr()
    assert run([tree]) == 0
    out = capsys.readouterr().out
    assert tree_hash(tree) == first
    assert out.count("ya estaba") == len(inst.BRIDGES)
    assert "Ya estaba parcheado" in out
    handler = (tree / "core" / "handle" / "intentHandler.py").read_text(encoding="utf-8")
    assert handler.count(HOOK_MARK) == 1


def test_check_detects_stale_bridge_and_missing_patch(tree, capsys):
    run([tree])
    (tree / "core/providers/tts/clawdin_robot.py").write_text("# viejo\n", encoding="utf-8")
    assert run([tree, "--check"]) == 1
    assert "desactualizado" in capsys.readouterr().out
    run([tree])
    from clawdin.intents.deploy import apply_patch

    assert apply_patch.main([str(tree), "--revert"]) == 0
    capsys.readouterr()
    assert run([tree, "--check"]) == 1
    assert "intents" in capsys.readouterr().out
    run([tree])
    from clawdin.device_sync import hello_patch

    assert hello_patch.main([str(tree), "--revert"]) == 0
    capsys.readouterr()
    assert run([tree, "--check"]) == 1
    assert "device_sync" in capsys.readouterr().out


def test_dry_run_writes_nothing(tree, capsys):
    before = tree_hash(tree)
    assert run([tree, "--dry-run"]) == 0
    assert tree_hash(tree) == before
    assert "se aplicaría el parche" in capsys.readouterr().out


def test_add_path_goes_into_the_hook(tree):
    assert run([tree, "--add-path", "/opt/clawdin/server"]) == 0
    handler = (tree / "core" / "handle" / "intentHandler.py").read_text(encoding="utf-8")
    assert "'/opt/clawdin/server'" in handler


def test_keeps_crlf_line_endings_of_a_windows_checkout(tree):
    handler = tree / "core" / "handle" / "intentHandler.py"
    raw = handler.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    handler.write_bytes(raw)
    assert run([tree]) == 0
    data = handler.read_bytes()
    assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")


def test_refuses_the_reference_checkout_in_third_party():
    before = tree_hash(XIAOZHI_DIR / "core")
    assert inst.is_reference_checkout(XIAOZHI_DIR)
    assert run([XIAOZHI_DIR]) == 2
    assert tree_hash(XIAOZHI_DIR / "core") == before


def test_rejects_a_folder_that_is_not_xiaozhi(tmp_path):
    assert run([tmp_path]) == 2


def test_runs_as_a_plain_script_too(tree):
    script = SERVER_DIR / "clawdin" / "deploy" / "install_into_server.py"
    proc = subprocess.run(
        [sys.executable, str(script), str(tree)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env={"PYTHONIOENCODING": "utf-8", "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert run([tree, "--check"]) == 0
