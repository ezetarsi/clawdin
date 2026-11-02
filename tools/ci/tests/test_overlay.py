"""tools/ci/overlay.sh contra la copia de referencia de xiaozhi-esp32.

Exporta third_party/xiaozhi-esp32 (sólo lo lee) a build/ci-overlay-test,
le aplica Clawdin y verifica el resultado archivo por archivo, y además le pide
al scripts/build.py de xiaozhi que liste y resuelva las placas de Clawdin en el
árbol armado. Sin third_party (o sin bash) estos tests se saltean.
"""

from __future__ import annotations

import filecmp
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import CI_DIR, REPO, XIAOZHI_REF, needs_bash, read_pins, run_bash, xiaozhi_ref_commit

OVERLAY = CI_DIR / "overlay.sh"
FETCH = CI_DIR / "fetch_upstream.sh"
TEST_ROOT = Path(os.environ.get("CLAWDIN_OVERLAY_TEST_DIR", REPO / "build" / "ci-overlay-test"))
TREE = TEST_ROOT / "xiaozhi-esp32"
VERSION = "0.1.0.3"
OTA_URL = "https://clawdin.example.com/xiaozhi/ota/"

PINNED = read_pins()["XIAOZHI_ESP32_COMMIT"]
needs_reference = pytest.mark.skipif(
    xiaozhi_ref_commit() != PINNED,
    reason=f"third_party/xiaozhi-esp32 no está o no está en {PINNED[:7]}",
)
pytestmark = [needs_bash]

PATCHED = {"CMakeLists.txt", "main/CMakeLists.txt", "main/Kconfig.projbuild", "sdkconfig.defaults",
           "main/audio/wake_words/custom_wake_word.cc"}
COPIED = {
    "firmware/clawdin/director": "main/clawdin/director",
    "firmware/clawdin/render": "main/clawdin/render",
    "firmware/clawdin/display": "main/clawdin/display",
    "firmware/clawdin/drivers": "main/clawdin/drivers",
    "firmware/clawdin/relay": "main/clawdin/relay",
    "firmware/clawdin/ble": "main/clawdin/ble",
    "firmware/clawdin/game": "main/clawdin/game",
    "firmware/clawdin/sync": "main/clawdin/sync",
    "firmware/clawdin/cmake": "main/clawdin/cmake",
    "firmware/face/include": "main/clawdin_face/include",
    "firmware/face/src": "main/clawdin_face/src",
    "firmware/clawdin/boards/clawdin-amoled-1.75": "main/boards/clawdin-amoled-1.75",
}
# La 1.75C: el código de la 1.75 con su propio config.json (y README).
BOARD_C = "main/boards/clawdin-amoled-1.75c"


def ref_state() -> tuple[str, str]:
    head = subprocess.run(["git", "-C", str(XIAOZHI_REF), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    status = subprocess.run(["git", "-C", str(XIAOZHI_REF), "status", "--porcelain", "--ignored"],
                            capture_output=True, text=True).stdout
    return head, status


def files_under(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and ".git" not in p.relative_to(root).parts}


@pytest.fixture(scope="module")
def tree():
    if xiaozhi_ref_commit() != PINNED:
        pytest.skip(f"third_party/xiaozhi-esp32 no está o no está en {PINNED[:7]}")
    before = ref_state()
    proc = run_bash(OVERLAY, "--from", str(XIAOZHI_REF), "--dest", str(TREE),
                    "--version", VERSION, "--ota-url", OTA_URL, "--force")
    (TEST_ROOT / "overlay.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert ref_state() == before, "overlay.sh cambió third_party/xiaozhi-esp32"
    return TREE


def test_upstream_files_are_untouched_except_the_patched_ones(tree):
    ref_files = files_under(XIAOZHI_REF)
    assert ref_files, "la referencia está vacía"
    missing = sorted(ref_files - files_under(tree))
    assert not missing, f"faltan archivos de upstream: {missing[:5]}"
    changed = sorted(f for f in ref_files - PATCHED
                     if not filecmp.cmp(XIAOZHI_REF / f, tree / f, shallow=False))
    assert not changed, f"overlay.sh cambió archivos de upstream que no tenía que tocar: {changed[:5]}"


def test_clawdin_sources_are_copied_verbatim(tree):
    for src, dst in COPIED.items():
        src_files = {f for f in files_under(REPO / src) if "__pycache__" not in f and not f.endswith(".pyc")}
        assert src_files, src
        assert files_under(tree / dst) == src_files, dst
        for f in src_files:
            assert filecmp.cmp(REPO / src / f, tree / dst / f, shallow=False), f"{dst}/{f}"


def test_the_c_board_is_the_same_code_with_its_own_config(tree):
    base = REPO / "firmware" / "clawdin" / "boards" / "clawdin-amoled-1.75"
    own = REPO / "firmware" / "clawdin" / "boards" / "clawdin-amoled-1.75c"
    assert files_under(tree / BOARD_C) == files_under(base) | files_under(own)
    for f in files_under(tree / BOARD_C):
        source = own / f if (own / f).is_file() else base / f
        assert filecmp.cmp(source, tree / BOARD_C / f, shallow=False), f
    types = {board: json.loads((tree / "main" / "boards" / board / "config.json").read_text(encoding="utf-8"))["type"]
             for board in ("clawdin-amoled-1.75", "clawdin-amoled-1.75c")}
    assert types == {"clawdin-amoled-1.75": "clawdin-amoled-1.75", "clawdin-amoled-1.75c": "clawdin-amoled-1.75c"}


def test_nothing_else_is_added(tree):
    added = files_under(tree) - files_under(XIAOZHI_REF)
    expected_prefixes = tuple(f"{dst}/" for dst in COPIED.values()) + (f"{BOARD_C}/",)
    unexpected = sorted(f for f in added if not f.startswith(expected_prefixes) and f != ".clawdin-overlay")
    assert not unexpected, unexpected


def test_main_component_requires_esp_http_client(tree):
    """El long-poll del Studio (clawdin/sync) compila contra esp_http_client."""
    cmake = (tree / "main" / "CMakeLists.txt").read_text(encoding="utf-8")
    assert cmake.count("list(APPEND MAIN_PRIV_REQUIRES_EXTRA esp_http_client)") == 1
    reset = cmake.index('set(MAIN_PRIV_REQUIRES_EXTRA "")')
    assert reset < cmake.index("esp_http_client") < cmake.index("idf_component_register(")


def test_project_version_is_clawdin(tree):
    lines = (tree / "CMakeLists.txt").read_text(encoding="utf-8").splitlines()
    assert [line.strip() for line in lines if "PROJECT_VER" in line] == [f'set(PROJECT_VER "{VERSION}")']


def test_ota_url_in_sdkconfig_defaults(tree):
    text = (tree / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert text.rstrip().splitlines()[-1].strip() == f'CONFIG_OTA_URL="{OTA_URL}"'
    original = (XIAOZHI_REF / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert text.startswith(original)


def test_board_is_registered(tree):
    cmake = (tree / "main" / "CMakeLists.txt").read_text(encoding="utf-8")
    for symbol in ("CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75", "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C"):
        assert cmake.count(f"elseif({symbol})") == 1
    assert cmake.count('include("${CMAKE_CURRENT_SOURCE_DIR}/clawdin/cmake/clawdin.cmake")') == 2
    # Cada placa con su carpeta: xiaozhi saca BOARD_TYPE del config.json de BOARD_DIR.
    for board in ("clawdin-amoled-1.75", "clawdin-amoled-1.75c"):
        assert cmake.count(f'set(BOARD_DIR "{board}")') == 1, board
    kconfig = (tree / "main" / "Kconfig.projbuild").read_text(encoding="utf-8")
    assert kconfig.count("config BOARD_TYPE_CLAWDIN_AMOLED_1_75\n") + kconfig.count("config BOARD_TYPE_CLAWDIN_AMOLED_1_75\r\n") == 1
    assert "|| BOARD_TYPE_CLAWDIN_AMOLED_1_75 || BOARD_TYPE_CLAWDIN_AMOLED_1_75C" in kconfig


def test_marker(tree):
    marker = (tree / ".clawdin-overlay").read_text(encoding="utf-8")
    assert f"xiaozhi_commit={PINNED}" in marker
    assert f"version={VERSION}" in marker and f"ota_url={OTA_URL}" in marker
    assert "signed=0" in marker


def test_xiaozhi_build_py_sees_both_variants(tree):
    """Lo mismo que hace build.py antes de compilar, sin ESP-IDF."""
    proc = subprocess.run([sys.executable, "scripts/build.py", "--list-boards", "--json"], cwd=tree,
                          capture_output=True, text=True, encoding="utf-8")
    assert proc.returncode == 0, proc.stderr
    boards = ("clawdin-amoled-1.75", "clawdin-amoled-1.75c")
    ours = {v["name"]: v for v in json.loads(proc.stdout) if v["board"] in boards}
    assert set(ours) == {"clawdin-amoled-1.75", "clawdin-amoled-1.75c"}
    assert ours["clawdin-amoled-1.75"]["config"] == "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75"
    assert ours["clawdin-amoled-1.75c"]["config"] == "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C"
    # Cada una reporta su tipo: el OTA de xiaozhi-server no le ofrece a una el firmware de la otra.
    for name in boards:
        assert ours[name]["board"] == ours[name]["type"] == name

    cwd = os.getcwd()
    try:
        spec = importlib.util.spec_from_file_location("xiaozhi_build_overlay", tree / "scripts" / "build.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)  # hace os.chdir() al árbol
        assert module._board_type_exists("clawdin-amoled-1.75")
        assert module._board_type_exists("clawdin-amoled-1.75c")
        assert "es-ES" in module._collect_languages()
        deps = module._kconfig_config_board_dependencies("USE_DEVICE_AEC")
        assert {"BOARD_TYPE_CLAWDIN_AMOLED_1_75", "BOARD_TYPE_CLAWDIN_AMOLED_1_75C"} <= {
            d.removeprefix("CONFIG_") for d in deps}
    finally:
        os.chdir(cwd)


def test_force_rebuilds_the_tree(tree):
    proc = run_bash(OVERLAY, "--from", str(XIAOZHI_REF), "--dest", str(TREE), "--version", VERSION,
                    "--ota-url", OTA_URL, "--force")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    text = (tree / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert text.count("CONFIG_OTA_URL=") == 1


# ------------------------------------------------------------ lo que rechaza


def scratch(name: str) -> Path:
    path = TEST_ROOT / "refusals" / name
    if path.exists():
        shutil.rmtree(path)
    return path


def test_refuses_to_reuse_a_tree_without_force(tree):
    proc = run_bash(OVERLAY, "--from", str(XIAOZHI_REF), "--dest", str(TREE))
    assert proc.returncode != 0 and "--force" in proc.stderr


def test_force_never_deletes_a_folder_it_did_not_create():
    dest = scratch("ajena")
    dest.mkdir(parents=True)
    (dest / "importante.txt").write_text("no me borres", encoding="utf-8")
    proc = run_bash(OVERLAY, "--dest", str(dest), "--force")
    assert proc.returncode != 0 and ".clawdin-overlay" in proc.stderr
    assert (dest / "importante.txt").read_text(encoding="utf-8") == "no me borres"


@pytest.mark.parametrize("version", ["1.0-rc1", "v1.0", "1..2", "1.2.", "1." * 16 + "1"])
def test_rejects_versions_the_firmware_cannot_compare(version):
    dest = scratch("version")
    proc = run_bash(OVERLAY, "--dest", str(dest), "--version", version)
    assert proc.returncode != 0 and "versión inválida" in proc.stderr
    assert not dest.exists()


@pytest.mark.parametrize("url", [
    "clawdin.example.com/xiaozhi/ota/",
    "ftp://clawdin.example.com/xiaozhi/ota/",
    "https://clawdin.example.com/xiaozhi/ota/$(id)",
    "https://clawdin.example.com/x;rm -rf /",
    "https://clawdin.example.com/xiaozhi/ota/?a=1&b=2",
    'https://clawdin.example.com/"',
])
def test_rejects_ota_urls_that_could_break_the_build(url):
    dest = scratch("url")
    proc = run_bash(OVERLAY, "--dest", str(dest), "--ota-url", url)
    assert proc.returncode != 0 and "URL de OTA inválida" in proc.stderr
    assert not dest.exists()


def test_plain_http_ota_urls_need_an_explicit_opt_in():
    dest = scratch("http")
    url = "http://192.168.1.50:8003/xiaozhi/ota/"
    proc = run_bash(OVERLAY, "--dest", str(dest), "--ota-url", url)
    assert proc.returncode != 0 and "tiene que ser https://" in proc.stderr
    assert not dest.exists()
    # Con --allow-http (o CLAWDIN_OTA_ALLOW_HTTP=true) la URL pasa; acá falla después, en --from.
    for args, env in ((["--allow-http"], {}), ([], {"CLAWDIN_OTA_ALLOW_HTTP": "true"})):
        proc = run_bash(OVERLAY, "--dest", str(dest), "--ota-url", url, "--from", str(dest / "no-existe"), *args, env=env)
        assert proc.returncode != 0 and "--from: no existe" in proc.stderr, proc.stderr
        assert "sin TLS" in proc.stderr


def fake_pem(path: Path, kind: str = "PRIVATE KEY") -> Path:
    # El encabezado se arma en partes: tools/ci/tests/test_repo.py busca claves privadas en el repo.
    begin, end = "-----BEGIN ", "-----END "
    path.write_text(f"{begin}{kind}-----\nMIIBclavedementira\n{end}{kind}-----\n", encoding="utf-8")
    return path


def test_rejects_signing_keys_that_are_not_private_keys(tmp_path):
    dest = scratch("clave")
    for key in (tmp_path / "no-existe.pem", fake_pem(tmp_path / "publica.pem", "PUBLIC KEY")):
        proc = run_bash(OVERLAY, "--dest", str(dest), "--signing-key", str(key))
        assert proc.returncode != 0 and "--signing-key" in proc.stderr, proc.stderr
        assert "MIIB" not in proc.stdout + proc.stderr, "nunca muestra la clave"
    assert not dest.exists()


@needs_reference
def test_signing_key_asks_for_signed_apps(tmp_path):
    dest = scratch("firmada")
    key = fake_pem(tmp_path / "clawdin.pem", "RSA PRIVATE KEY")
    try:
        proc = run_bash(OVERLAY, "--from", str(XIAOZHI_REF), "--dest", str(dest), "--version", VERSION,
                        "--ota-url", OTA_URL, "--signing-key", str(key))
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "MIIB" not in proc.stdout + proc.stderr, "nunca muestra la clave"
        assert (dest / "clawdin_signing_key.pem").read_bytes() == key.read_bytes()
        lines = [line.strip() for line in (dest / "sdkconfig.defaults").read_text(encoding="utf-8").splitlines()]
        assert lines[-5:] == [
            "CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y",
            "CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y",
            "CONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y",
            "CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=y",
            'CONFIG_SECURE_BOOT_SIGNING_KEY="clawdin_signing_key.pem"',
        ]
        assert f'CONFIG_OTA_URL="{OTA_URL}"' in lines
        assert "signed=1" in (dest / ".clawdin-overlay").read_text(encoding="utf-8")
    finally:
        shutil.rmtree(dest, ignore_errors=True)


def test_never_writes_into_third_party():
    dest = REPO / "third_party" / "clawdin-overlay-test"
    proc = run_bash(OVERLAY, "--dest", str(dest))
    assert proc.returncode != 0 and "third_party" in proc.stderr
    assert not dest.exists()


def test_rejects_a_checkout_at_another_commit(isolated_git):
    other = isolated_git / "otro-xiaozhi"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    (other / "README.md").write_text("otro\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(other), "add", "README.md"], check=True)
    subprocess.run(["git", "-C", str(other), "commit", "-q", "-m", "otro"], check=True)
    dest = scratch("otro-commit")
    proc = run_bash(OVERLAY, "--from", str(other), "--dest", str(dest))
    assert proc.returncode != 0 and "fijado" in proc.stderr
    assert not dest.exists()


@needs_reference
@pytest.mark.skipif((XIAOZHI_REF / ".git" / "clawdin-fetch").exists(),
                    reason="third_party lo armó fetch_upstream.sh (CI): no es una copia de referencia")
def test_fetch_refuses_to_write_into_the_reference_third_party():
    proc = run_bash(FETCH, "xiaozhi-esp32", str(REPO / "third_party" / "otra-copia"))
    assert proc.returncode != 0 and "third_party" in proc.stderr
    assert not (REPO / "third_party" / "otra-copia").exists()


def test_fetch_rejects_unknown_upstreams():
    proc = run_bash(FETCH, "otro", str(scratch("fetch")))
    assert proc.returncode != 0 and "desconocido" in proc.stderr


def test_custom_wake_word_listens_for_clawdin_phrases(tree):
    """Las frases de game/voice_commands.h: más formas de despertarlo y la viborita por voz."""
    text = (tree / "main" / "audio" / "wake_words" / "custom_wake_word.cc").read_text(encoding="utf-8")
    original = (XIAOZHI_REF / "main" / "audio" / "wake_words" / "custom_wake_word.cc").read_text(encoding="utf-8")
    assert text.count('#if __has_include("voice_commands.h")') == 1
    assert text.count("clawdin::VoiceCommands()") == 1
    assert text.count("clawdin::VoiceThreshold()") == 2
    assert text.count("clawdin::DispatchVoiceCommand(command.action)") == 1
    # Sólo agrega: sin las líneas de Clawdin queda igual que upstream.
    assert len(text.splitlines()) - len(original.splitlines()) == 26
    assert (tree / "main" / "clawdin" / "game" / "voice_commands.h").is_file()
