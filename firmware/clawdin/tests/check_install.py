"""Checks tools/install_into_xiaozhi.py against xiaozhi's own scripts/build.py.

Builds a scratch "checkout" in build/clawdin-firmware/xiaozhi_install_test with
copies of main/CMakeLists.txt, main/Kconfig.projbuild, the stock board folders'
config.json files and scripts/build.py (all read from the read-only reference
in third_party, never modified), runs the installer twice (idempotence) and
then asks build.py itself to:
  - list every board variant (manufacturer / duplicate checks included), with
    each Clawdin board in its own folder and reporting its own type,
  - resolve CONFIG_BOARD_TYPE_* for both Clawdin variants,
  - confirm USE_DEVICE_AEC accepts the Clawdin board types.
It also checks that the installer upgrades a tree patched by its older version
(both boards in one BOARD_DIR).

    D:\\clawdin\\.venv\\Scripts\\python.exe check_install.py
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLAWDIN = os.path.dirname(HERE)
FIRMWARE = os.path.dirname(CLAWDIN)
REPO = os.path.dirname(FIRMWARE)
XIAOZHI = os.path.join(REPO, "third_party", "xiaozhi-esp32")
SCRATCH = os.path.join(REPO, "build", "clawdin-firmware", "xiaozhi_install_test")


def prepare() -> None:
    if os.path.exists(SCRATCH):
        shutil.rmtree(SCRATCH)
    os.makedirs(os.path.join(SCRATCH, "main"))
    os.makedirs(os.path.join(SCRATCH, "scripts"))
    for name in ("CMakeLists.txt", "Kconfig.projbuild"):
        shutil.copy2(os.path.join(XIAOZHI, "main", name), os.path.join(SCRATCH, "main", name))
    shutil.copy2(os.path.join(XIAOZHI, "scripts", "build.py"), os.path.join(SCRATCH, "scripts", "build.py"))
    wake_words = os.path.join("main", "audio", "wake_words")
    os.makedirs(os.path.join(SCRATCH, wake_words))
    shutil.copy2(os.path.join(XIAOZHI, wake_words, "custom_wake_word.cc"), os.path.join(SCRATCH, wake_words))
    # Stock boards' config.json, so the duplicate/manufacturer checks see them.
    # Boards with "build_options" need component Kconfig files that the scratch
    # copy does not have, so they are left out.
    boards = os.path.join(XIAOZHI, "main", "boards")
    for root, _dirs, files in os.walk(boards):
        if "config.json" in files:
            with open(os.path.join(root, "config.json"), encoding="utf-8") as f:
                if "build_options" in f.read():
                    continue
            rel = os.path.relpath(root, boards)
            dst = os.path.join(SCRATCH, "main", "boards", rel)
            os.makedirs(dst, exist_ok=True)
            shutil.copy2(os.path.join(root, "config.json"), os.path.join(dst, "config.json"))


def run_installer() -> int:
    tool = os.path.join(CLAWDIN, "tools", "install_into_xiaozhi.py")
    rc = 0
    for attempt in (1, 2):
        print(f"-- instalador, pasada {attempt}")
        rc |= subprocess.run([sys.executable, tool, SCRATCH]).returncode
    return rc


def check_with_buildpy() -> int:
    cwd = os.getcwd()
    spec = importlib.util.spec_from_file_location("xiaozhi_build", os.path.join(SCRATCH, "scripts", "build.py"))
    module = importlib.util.module_from_spec(spec)
    failures = 0
    try:
        spec.loader.exec_module(module)  # build.py does os.chdir() to the scratch root
        variants = module._collect_variants()  # también rechaza tipos y nombres repetidos
        boards = ("clawdin-amoled-1.75", "clawdin-amoled-1.75c")
        ours = [v for v in variants if v.get("board") in boards]
        found = sorted((v.get("board"), v.get("name"), v.get("type")) for v in ours)
        print(f"build.py ve {len(variants)} variantes; Clawdin: {found}")
        # Cada placa con su BOARD_TYPE: el OTA de xiaozhi-server busca por ese modelo.
        if found != [(b, b, b) for b in boards]:
            print("FALLO: variantes de Clawdin inesperadas (cada placa con su carpeta y su tipo)")
            failures += 1
        for board in boards:
            with open(os.path.join(SCRATCH, "main", "boards", board, "config.json"), encoding="utf-8") as f:
                cfg = json.load(f)
            for build in cfg["builds"]:
                symbol = module._resolve_board_config(board, cfg["target"],
                                                      build["sdkconfig_append"], variant_name=build["name"])
                print(f"  {board} / {build['name']}: {symbol}")
                expected = [s.split("=")[0] for s in build["sdkconfig_append"] if s.startswith("CONFIG_BOARD_TYPE_")][0]
                if symbol != expected:
                    print(f"FALLO: esperaba {expected}")
                    failures += 1
        deps = module._kconfig_config_board_dependencies("USE_DEVICE_AEC")
        for symbol in ("CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75", "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C"):
            ok = symbol in deps or symbol.removeprefix("CONFIG_") in deps
            print(f"  USE_DEVICE_AEC acepta {symbol}: {'si' if ok else 'NO'}")
            failures += 0 if ok else 1
    except Exception as exc:  # report, do not hide
        print(f"FALLO: build.py lanzo {type(exc).__name__}: {exc}")
        failures += 1
    finally:
        os.chdir(cwd)
    return failures


def check_upgrade_from_old_install() -> int:
    """Un main/CMakeLists.txt parcheado por el instalador viejo (las dos placas en la misma carpeta)."""
    spec = importlib.util.spec_from_file_location("clawdin_installer", os.path.join(CLAWDIN, "tools", "install_into_xiaozhi.py"))
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    with open(os.path.join(XIAOZHI, "main", "CMakeLists.txt"), encoding="utf-8") as f:
        clean = f.read().replace("\r\n", "\n")
    patched, _ = installer.patch_cmake(clean)
    old = patched.replace(installer.CMAKE_BRANCH, installer.OLD_CMAKE_BRANCH)
    upgraded, note = installer.patch_cmake(old)
    ok = (upgraded == patched and installer.OLD_CMAKE_BRANCH not in upgraded
          and upgraded.count('set(BOARD_DIR "clawdin-amoled-1.75c")') == 1)
    print(f"  instalacion vieja: {note} ({'ok' if ok else 'MAL'})")
    return 0 if ok else 1


def main() -> int:
    if not os.path.isdir(XIAOZHI):
        print(f"Falta la referencia en {XIAOZHI}")
        return 2
    prepare()
    if run_installer() != 0:
        print("FALLO: el instalador devolvio error")
        return 1
    failures = check_with_buildpy() + check_upgrade_from_old_install()
    print("Instalacion validada con build.py." if failures == 0 else f"{failures} fallas.")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
