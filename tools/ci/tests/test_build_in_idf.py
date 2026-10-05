"""tools/ci/build_in_idf.sh de punta a punta, con un ESP-IDF de mentira.

El ESP-IDF de verdad sólo corre en GitHub. Acá un idf.py falso hace lo mínimo
para que el scripts/build.py REAL de xiaozhi recorra su camino completo:
reconfigure arma sdkconfig con los SDKCONFIG_DEFAULTS que le pasa build.py (así
se ve que la placa, el idioma y la URL de OTA llegan a sdkconfig y que build.py
los valida), build deja una app sintética con PROJECT_VER adentro y merge-bin
la imagen completa. Después release_meta.py arma el paquete con eso.

Lo que NO prueba: que el código compile con ESP-IDF ni que el binario sirva.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import release_meta as rm
from conftest import BASH, CI_DIR, REPO, XIAOZHI_REF, needs_bash, read_pins, run_bash, xiaozhi_ref_commit

ROOT = Path(os.environ.get("CLAWDIN_OVERLAY_TEST_DIR", REPO / "build" / "ci-overlay-test")) / "fake-idf"
TREE = ROOT / "xiaozhi-esp32"
VERSION = "0.0.0.1"
OTA_URL = "https://clawdin.example.com/xiaozhi/ota/"

pytestmark = [
    needs_bash,
    pytest.mark.skipif(xiaozhi_ref_commit() != read_pins()["XIAOZHI_ESP32_COMMIT"],
                       reason="third_party/xiaozhi-esp32 no está o no está en el commit fijado"),
]

FAKE_IDF_PY = r'''
"""idf.py de mentira para los tests de tools/ci (ver test_build_in_idf.py)."""
import json, os, re, struct, sys
from pathlib import Path

args = sys.argv[1:]
if args == ["--version"]:
    print("ESP-IDF v6.1-fake")
    sys.exit(0)
defines = dict(a[2:].split("=", 1) for a in args if a.startswith("-D"))
command = [a for a in args if not a.startswith("-")]
build = Path("build")
build.mkdir(exist_ok=True)
log = Path(sys.argv[0]).with_name("calls.log")
with log.open("a", encoding="utf-8") as f:
    f.write(" ".join(args) + "\n")

def project_version():
    for line in Path("CMakeLists.txt").read_text(encoding="utf-8").splitlines():
        m = re.match(r'set\(PROJECT_VER "([^"]*)"\)', line.strip())
        if m:
            return m.group(1)
    return "?"

def sdkconfig_value(key):
    for line in Path("sdkconfig").read_text(encoding="utf-8").splitlines():
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip('"')
    return None

def app_image(version):
    data = bytearray(4096)
    data[0] = 0xE9
    data[12:14] = (9).to_bytes(2, "little")
    struct.pack_into("<I", data, 32, 0xABCD5432)
    data[48:48 + len(version)] = version.encode()
    data[80:87] = b"xiaozhi"
    data[144:148] = b"v6.1"
    url = sdkconfig_value("CONFIG_OTA_URL")  # como CONFIG_OTA_URL en .rodata
    if url:
        marker = b"\0" + url.encode() + b"\0"
        data[512:512 + len(marker)] = marker
    return bytes(data)

if command == ["reconfigure"]:
    target = defines["IDF_TARGET"]
    values = {"CONFIG_IDF_TARGET": f'"{target}"'}
    for name in defines["SDKCONFIG_DEFAULTS"].split(";"):
        for path in (Path(name), Path(f"{name}.{target}")):
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("CONFIG_") and "=" in line:
                        key, value = line.split("=", 1)
                        values[key] = value
    Path("sdkconfig").write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    (build / "CMakeCache.txt").write_text(f"IDF_TARGET:STRING={target}\n", encoding="utf-8")
elif command == ["build"]:
    if os.environ.get("FAKE_IDF_NO_MQTT"):  # como el #pragma message de relay_esp.cc
        print("relay_esp.cc:40:9: warning: Clawdin relay: mqtt_client.h (esp-mqtt) not found, "
              "the relay is built without MQTT [-W#pragma-messages]")
    if os.environ.get("FAKE_IDF_NO_USJ_DRIVER"):  # el otro #pragma message de relay_esp.cc
        print("relay_esp.cc:58:9: warning: Clawdin relay: driver/usb_serial_jtag.h not found, "
              "the console runs on ESP-IDF's REPL [-W#pragma-messages]")
    version = project_version()
    (build / "xiaozhi.bin").write_bytes(app_image(version))
    (build / "project_description.json").write_text(json.dumps({
        "project_name": "xiaozhi", "project_version": version, "target": "esp32s3", "app_bin": "xiaozhi.bin",
    }), encoding="utf-8")
elif command == ["merge-bin"]:
    app = (build / "xiaozhi.bin").read_bytes()
    data = bytearray(b"\xff" * (0x20000 + len(app)))
    data[0:24] = bytes(24)
    data[0] = 0xE9
    data[12:14] = (9).to_bytes(2, "little")
    entry = b"\xaa\x50" + bytes([0, 0x10]) + struct.pack("<II", 0x20000, 0x3F0000) + b"ota_0".ljust(16, b"\0") + bytes(4)
    data[0x8000:0x8000 + 32] = entry
    data[0x20000:] = app
    (build / "merged-binary.bin").write_bytes(bytes(data))
else:
    print(f"idf.py falso: no sé hacer {args}", file=sys.stderr)
    sys.exit(2)
'''


def posix(path: Path | str) -> str:
    text = str(path)
    return text.replace("\\", "/") if os.name == "nt" else text


@pytest.fixture(scope="module")
def fake_idf():
    idf = ROOT / "idf"
    (idf / "tools" / "cmake").mkdir(parents=True, exist_ok=True)
    (idf / "tools" / "idf.py").write_text(FAKE_IDF_PY, encoding="utf-8")
    (idf / "tools" / "cmake" / "version.cmake").write_text(
        "set(IDF_VERSION_MAJOR 6)\nset(IDF_VERSION_MINOR 1)\nset(IDF_VERSION_PATCH 0)\n", encoding="utf-8")
    calls = idf / "tools" / "calls.log"
    if calls.exists():
        calls.unlink()
    bin_dir = ROOT / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    python = posix(sys.executable)
    for name, body in (("idf.py", f'exec "{python}" "{posix(idf / "tools" / "idf.py")}" "$@"\n'),
                       ("python", f'exec "{python}" "$@"\n')):
        script = bin_dir / name
        script.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8", newline="\n")
        script.chmod(0o755)
    return idf, bin_dir, calls


def run_build(fake_idf, extra_env: dict | None = None, variant: str = "clawdin-amoled-1.75") -> subprocess.CompletedProcess:
    """build_in_idf.sh con el idf.py y el python falsos primero en el PATH de bash."""
    idf, bin_dir, _ = fake_idf
    env = {**os.environ, "IDF_PATH": str(idf),
           "IDF_COMPONENT_CACHE_PATH": str(ROOT / "cache" / "idf-component-manager"),
           "CCACHE_DIR": str(ROOT / "cache" / "ccache"), **(extra_env or {})}
    script = 'export PATH="$(cd "$1" && pwd):$PATH"; shift; exec bash "$@"'
    return subprocess.run([BASH, "-c", script, "_", str(bin_dir), str(CI_DIR / "build_in_idf.sh"),
                           str(TREE), variant, "es-ES"],
                          cwd=REPO, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")


@pytest.fixture(scope="module")
def built(fake_idf):
    proc = run_bash(CI_DIR / "overlay.sh", "--from", str(XIAOZHI_REF), "--dest", str(TREE),
                    "--version", VERSION, "--ota-url", OTA_URL, "--force")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    proc = run_build(fake_idf)
    (ROOT / "build_in_idf.log").write_text(proc.stdout + proc.stderr, encoding="utf-8")
    return proc, fake_idf[2]


def test_build_in_idf_runs_xiaozhi_build_py(built):
    proc, calls = built
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    out = proc.stdout + proc.stderr
    assert f"versión de la app: {VERSION}" in out
    assert f"URL de OTA: {OTA_URL}" in out
    lines = calls.read_text(encoding="utf-8").splitlines()
    # build.py: reconfigure con los defaults de upstream + el fragmento de la placa, build y merge-bin.
    assert any("reconfigure" in line and "-DBOARD_NAME=clawdin-amoled-1.75" in line
               and "-DIDF_TARGET=esp32s3" in line for line in lines), lines
    assert lines[-2:] == ["build", "merge-bin"]


def test_sdkconfig_has_board_language_and_ota_url(built):
    sdkconfig = (TREE / "sdkconfig").read_text(encoding="utf-8")
    assert "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75=y" in sdkconfig
    assert "CONFIG_LANGUAGE_ES_ES=y" in sdkconfig
    assert "CONFIG_USE_DEVICE_AEC=y" in sdkconfig
    assert "CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y" in sdkconfig  # la consola del relay (docs/relay.md)
    assert f'CONFIG_OTA_URL="{OTA_URL}"' in sdkconfig
    fragment = (TREE / "build" / "xiaozhi-build.sdkconfig.defaults").read_text(encoding="utf-8")
    assert "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75=y" in fragment


def test_build_in_idf_rejects_a_tree_whose_version_does_not_match(built, fake_idf):
    """Si alguien edita PROJECT_VER después del overlay, la compilación no pasa."""
    proc, _ = built
    assert proc.returncode == 0
    marker = TREE / ".clawdin-overlay"
    original = marker.read_text(encoding="utf-8")
    try:
        marker.write_text(original.replace(f"version={VERSION}", "version=9.9.9"), encoding="utf-8")
        again = run_build(fake_idf)
        assert again.returncode != 0 and "esperaba '9.9.9'" in again.stderr
    finally:
        marker.write_text(original, encoding="utf-8")


def test_package_from_the_fake_build(built, isolated_git):
    proc, _ = built
    assert proc.returncode == 0
    repo = isolated_git / "repo"
    repo.mkdir()
    for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "Primer commit"]):
        subprocess.run(["git", *args], cwd=repo, check=True)
    meta = rm.package(TREE, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "main", "es-ES",
                      OTA_URL, "v6.1", read_pins()["XIAOZHI_ESP32_COMMIT"], repo, environ={})
    assert meta["version"] == VERSION and meta["ota_url"] == OTA_URL and meta["idf_version"] == "v6.1"
    manifest = json.loads((isolated_git / "dist" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["builds"][0]["parts"] == [{"path": meta["files"]["merged"]["path"], "offset": 0}]
    # Sin --signing-key, la CI (que pide --require-signed) no lo publicaría.
    assert meta["signed"] is False
    with pytest.raises(rm.CiError, match="no está firmada"):
        rm.package(TREE, "clawdin-amoled-1.75", isolated_git / "dist2", "branch", "main", "es-ES",
                   OTA_URL, "v6.1", None, repo, environ={}, require_signed=True)


def test_build_in_idf_rejects_unknown_variants(built, fake_idf):
    proc = run_build(fake_idf, variant="otra-placa")
    assert proc.returncode != 0 and "variante desconocida" in proc.stderr


def test_the_c_variant_builds_from_its_own_board_folder(built, fake_idf, isolated_git):
    """Va al final: recompila el árbol compartido con la 1.75C (y después lo deja como estaba)."""
    try:
        proc = run_build(fake_idf, variant="clawdin-amoled-1.75c")
        assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
        calls = fake_idf[2].read_text(encoding="utf-8").splitlines()
        assert any("reconfigure" in line and "-DBOARD_NAME=clawdin-amoled-1.75c" in line for line in calls)
        sdkconfig = (TREE / "sdkconfig").read_text(encoding="utf-8")
        assert "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C=y" in sdkconfig
        assert "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75=y" not in sdkconfig
        repo = isolated_git / "repo"
        repo.mkdir()
        for args in (["init", "-q", "-b", "main"], ["commit", "-q", "--allow-empty", "-m", "Primer commit"]):
            subprocess.run(["git", *args], cwd=repo, check=True)
        meta = rm.package(TREE, "clawdin-amoled-1.75c", isolated_git / "dist", "branch", "main", "es-ES",
                          OTA_URL, "v6.1", None, repo, environ={})
        assert meta["board"] == "clawdin-amoled-1.75c"
        assert meta["files"]["app"]["path"] == f"clawdin-amoled-1.75c_{VERSION}.bin"
    finally:
        assert run_build(fake_idf).returncode == 0


def test_build_in_idf_rejects_a_relay_without_mqtt(built, fake_idf):
    """Si mqtt_client.h no llegó al build, el relay no se conectaría nunca: no sale así."""
    proc, _ = built
    assert proc.returncode == 0
    again = run_build(fake_idf, {"FAKE_IDF_NO_MQTT": "1"})
    assert again.returncode != 0 and "sin esp-mqtt" in again.stderr


def test_build_in_idf_rejects_a_relay_console_on_esp_idfs_repl(built, fake_idf):
    """Sin los headers del driver de USB-Serial-JTAG el relay vuelve a la REPL de ESP-IDF, que corta la línea."""
    proc, _ = built
    assert proc.returncode == 0
    again = run_build(fake_idf, {"FAKE_IDF_NO_USJ_DRIVER": "1"})
    assert again.returncode != 0 and "driver/usb_serial_jtag.h" in again.stderr
