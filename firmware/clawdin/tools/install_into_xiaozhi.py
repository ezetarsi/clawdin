"""Copies Clawdin into a xiaozhi-esp32 checkout and registers the board.

    python install_into_xiaozhi.py <xiaozhi-esp32 checkout> [--dry-run]

What it does (idempotent, safe to run again after updating Clawdin):
  1. firmware/clawdin/{director,render,display,drivers,ble,relay,game,sync,cmake} -> main/clawdin/
  2. firmware/face/{include,src}                             -> main/clawdin_face/
  3. firmware/clawdin/boards/clawdin-amoled-1.75             -> main/boards/clawdin-amoled-1.75/
     the same files + boards/clawdin-amoled-1.75c/*           -> main/boards/clawdin-amoled-1.75c/
     (its own config.json, so the C board reports its own BOARD_TYPE and
     xiaozhi-server's OTA never offers one board's firmware to the other)
  4. main/CMakeLists.txt: adds the Clawdin branches to the board chain
  5. main/Kconfig.projbuild: adds the two board types and enables device AEC for them
  6. main/audio/wake_words/custom_wake_word.cc: also listens for the phrases of
     game/voice_commands.h (more wake phrases, la viborita's directions), uses
     its threshold, and hands the ones that are not "wake" to
     clawdin::DispatchVoiceCommand

The patched files keep their newline style (CRLF or LF). It refuses to touch a
folder named third_party (D:\\clawdin\\third_party is the read-only reference
copy) unless --force is given. Uses only the standard library.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLAWDIN = os.path.dirname(HERE)
FIRMWARE = os.path.dirname(CLAWDIN)
FACE = os.path.join(FIRMWARE, "face")

MARKER = "CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75"
CRLF = "\r\n"
LF = "\n"

BOARD = "clawdin-amoled-1.75"
BOARD_C = "clawdin-amoled-1.75c"
BOARDS = (BOARD, BOARD_C)

_BRANCH = """elseif({symbol})
    set(BOARD_DIR "{board}")
    set(BUILTIN_TEXT_FONT font_noto_sans_basic_30_4)
    set(BUILTIN_ICON_FONT font_material_symbols_30_4)
    set(DEFAULT_EMOJI_COLLECTION noto-color-emoji_64)
    include("${{CMAKE_CURRENT_SOURCE_DIR}}/clawdin/cmake/clawdin.cmake")
"""

# One symbol per branch: scripts/build.py maps each CONFIG_BOARD_TYPE_* to its
# BOARD_DIR by parsing these lines and rejects "A OR B" conditions. Each board
# has its own BOARD_DIR, so each reports the "type" of its own config.json.
CMAKE_BRANCH = (_BRANCH.format(symbol="CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75", board=BOARD)
                + _BRANCH.format(symbol="CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C", board=BOARD_C))
# What older versions of this installer wrote (both boards in one BOARD_DIR, so
# both reported the same BOARD_TYPE); it gets replaced.
OLD_CMAKE_BRANCH = (_BRANCH.format(symbol="CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75", board=BOARD)
                    + _BRANCH.format(symbol="CONFIG_BOARD_TYPE_CLAWDIN_AMOLED_1_75C", board=BOARD))

KCONFIG_ENTRIES = """    config BOARD_TYPE_CLAWDIN_AMOLED_1_75
        bool "Clawdin (Waveshare ESP32-S3-Touch-AMOLED-1.75)"
        depends on IDF_TARGET_ESP32S3
    config BOARD_TYPE_CLAWDIN_AMOLED_1_75C
        bool "Clawdin (Waveshare ESP32-S3-Touch-AMOLED-1.75C)"
        depends on IDF_TARGET_ESP32S3
"""

WAKE_WORD_FILE = os.path.join("audio", "wake_words", "custom_wake_word.cc")
WAKE_WORD_MARKER = "clawdin::VoiceCommands"
# (anchor, text inserted after it, or before it when the tuple says so)
WAKE_WORD_PATCHES = (
    ('#define TAG "CustomWakeWord"\n', """
// Clawdin (firmware/clawdin/tools/install_into_xiaozhi.py): more phrases from
// game/voice_commands.h; the ones that are not "wake" go to the board.
#if __has_include("voice_commands.h")
#include "voice_commands.h"
#define CLAWDIN_VOICE_COMMANDS 1
#endif
""", "after"),
    ("    multinet_->set_det_threshold(multinet_model_data_, threshold_);\n", """#ifdef CLAWDIN_VOICE_COMMANDS
    if (clawdin::VoiceThreshold() > 0.0f) {
        threshold_ = clawdin::VoiceThreshold();
        multinet_->set_det_threshold(multinet_model_data_, threshold_);
    }
#endif
""", "after"),
    ("    esp_mn_commands_clear();\n", """#ifdef CLAWDIN_VOICE_COMMANDS
    for (const auto& c : clawdin::VoiceCommands()) {
        commands_.push_back({c.phrase, c.text, c.action});
        ESP_LOGI(TAG, "Command: %s, Text: %s, Action: %s", c.phrase.c_str(), c.text.c_str(), c.action.c_str());
    }
#endif
""", "before"),
    ('                if (command.action == "wake") {\n', """#ifdef CLAWDIN_VOICE_COMMANDS
                if (command.action != "wake") {
                    // Not a wake-up: the board handles it and detection keeps running.
                    clawdin::DispatchVoiceCommand(command.action);
                    continue;
                }
#endif
""", "before"),
)

AEC_ANCHOR = "BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75C"
AEC_ADDITION = " || BOARD_TYPE_CLAWDIN_AMOLED_1_75 || BOARD_TYPE_CLAWDIN_AMOLED_1_75C"


def log(msg: str) -> None:
    print(msg)


def copy_tree(src: str, dst: str, dry: bool) -> None:
    log(f"  copiar {src} -> {dst}")
    if dry:
        return
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def read_text(path: str) -> tuple[str, str]:
    """Returns the text with LF newlines and the file's own newline style."""
    with open(path, encoding="utf-8", newline="") as f:
        raw = f.read()
    newline = CRLF if CRLF in raw else LF
    return raw.replace(CRLF, LF), newline


def write_text(path: str, text: str, newline: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace(LF, newline))


def patch_cmake(text: str) -> tuple[str, str]:
    if CMAKE_BRANCH in text:
        return text, "ya estaba"
    if OLD_CMAKE_BRANCH in text:
        return text.replace(OLD_CMAKE_BRANCH, CMAKE_BRANCH), "actualizada (cada placa con su carpeta)"
    if MARKER in text:
        raise RuntimeError("main/CMakeLists.txt tiene una rama de Clawdin que no reconozco; "
                           "instalá sobre un checkout limpio de xiaozhi-esp32")
    anchor = "elseif(CONFIG_BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75)"
    idx = text.find(anchor)
    if idx < 0:
        # Fallback: before the endif() that closes the board chain.
        bd = text.find('message(FATAL_ERROR "The selected board does not define BOARD_DIR")')
        if bd < 0:
            raise RuntimeError("no encontre la cadena de placas en main/CMakeLists.txt")
        idx = text.rfind("endif()", 0, bd)
        if idx < 0:
            raise RuntimeError("no encontre el endif() de la cadena de placas")
    return text[:idx] + CMAKE_BRANCH + text[idx:], "agregada"


# main's component needs esp_http_client for the Studio long-poll (sync/). It
# can't go in clawdin.cmake: xiaozhi resets MAIN_PRIV_REQUIRES_EXTRA after the
# board chain. Unconditional on purpose: scripts/build.py parses the
# CONFIG_BOARD_TYPE_* conditions of this file.
REQUIRES_ANCHOR = 'set(MAIN_PRIV_REQUIRES_EXTRA "")\n'
REQUIRES_ADDITION = ("# Clawdin (install_into_xiaozhi.py): el long-poll del Studio (clawdin/sync).\n"
                     "list(APPEND MAIN_PRIV_REQUIRES_EXTRA esp_http_client)\n")


def patch_cmake_requires(text: str) -> tuple[str, str]:
    if REQUIRES_ADDITION in text:
        return text, "esp_http_client ya estaba"
    if text.count(REQUIRES_ANCHOR) != 1:
        raise RuntimeError("no encontre set(MAIN_PRIV_REQUIRES_EXTRA \"\") en main/CMakeLists.txt")
    return text.replace(REQUIRES_ANCHOR, REQUIRES_ANCHOR + REQUIRES_ADDITION, 1), "esp_http_client agregado"


def patch_kconfig(text: str) -> tuple[str, list[str]]:
    notes = []
    lines = text.splitlines(keepends=True)
    if MARKER.replace("CONFIG_", "") not in text:
        insert_at = None
        for i, line in enumerate(lines):
            if line.strip() == "config BOARD_TYPE_WAVESHARE_ESP32_S3_TOUCH_AMOLED_1_75C":
                j = i + 1
                while j < len(lines) and lines[j].startswith("        "):
                    j += 1
                insert_at = j
                break
        if insert_at is None:
            for i, line in enumerate(lines):
                if line.strip() == "choice BOARD_TYPE":
                    for j in range(i, len(lines)):
                        if lines[j].strip() == "endchoice":
                            insert_at = j
                            break
                    break
        if insert_at is None:
            raise RuntimeError("no encontre 'choice BOARD_TYPE' en main/Kconfig.projbuild")
        lines[insert_at:insert_at] = [KCONFIG_ENTRIES]
        notes.append("tipos de placa agregados")
    else:
        notes.append("tipos de placa: ya estaban")

    text = "".join(lines)
    start = text.find("config USE_DEVICE_AEC")
    if start < 0:
        notes.append("AVISO: no encontre USE_DEVICE_AEC")
        return text, notes
    end = text.find("help", start)
    block = text[start:end]
    if "BOARD_TYPE_CLAWDIN_AMOLED_1_75" in block:
        notes.append("AEC: ya estaba")
    elif AEC_ANCHOR in block:
        # Only the first occurrence inside the depends list.
        pos = block.find(AEC_ANCHOR) + len(AEC_ANCHOR)
        block = block[:pos] + AEC_ADDITION + block[pos:]
        text = text[:start] + block + text[end:]
        notes.append("AEC habilitado para Clawdin")
    else:
        notes.append("AVISO: no pude agregar Clawdin a USE_DEVICE_AEC (hacelo a mano)")
    return text, notes


def patch_custom_wake_word(text: str) -> tuple[str, str]:
    if WAKE_WORD_MARKER in text:
        return text, "ya tiene las frases de Clawdin"
    for anchor, addition, where in WAKE_WORD_PATCHES:
        if text.count(anchor) != 1:
            raise SystemExit(f"{WAKE_WORD_FILE}: no encontré {anchor.strip()!r} (¿cambió xiaozhi?)")
        text = text.replace(anchor, anchor + addition if where == "after" else addition + anchor, 1)
    return text, "agregadas las frases de Clawdin"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("xiaozhi", help="carpeta del checkout de xiaozhi-esp32")
    parser.add_argument("--dry-run", action="store_true", help="mostrar sin escribir")
    parser.add_argument("--force", action="store_true", help="permitir una carpeta third_party")
    args = parser.parse_args()

    root = os.path.abspath(args.xiaozhi)
    main_dir = os.path.join(root, "main")
    if not os.path.isfile(os.path.join(main_dir, "CMakeLists.txt")):
        log(f"No parece un checkout de xiaozhi-esp32: falta {os.path.join(main_dir, 'CMakeLists.txt')}")
        return 2
    parts = root.replace(os.sep, "/").lower().split("/")
    if "third_party" in parts and not args.force:
        log("Ese es el clon de referencia de solo lectura (third_party). Usa otro checkout.")
        return 2
    if not os.path.isfile(os.path.join(FACE, "include", "clawdin_face.h")):
        log(f"Falta el motor de caras en {FACE}")
        return 2

    log("Copiando archivos:")
    for sub in ("director", "render", "display", "drivers", "ble", "relay", "game", "sync", "cmake"):
        copy_tree(os.path.join(CLAWDIN, sub), os.path.join(main_dir, "clawdin", sub), args.dry_run)
    for sub in ("include", "src"):
        copy_tree(os.path.join(FACE, sub), os.path.join(main_dir, "clawdin_face", sub), args.dry_run)
    boards_src = os.path.join(CLAWDIN, "boards")
    copy_tree(os.path.join(boards_src, BOARD), os.path.join(main_dir, "boards", BOARD), args.dry_run)
    # La 1.75C: el mismo código (config.h elige sus pines) con su propio config.json.
    board_c_dst = os.path.join(main_dir, "boards", BOARD_C)
    copy_tree(os.path.join(boards_src, BOARD), board_c_dst, args.dry_run)
    for name in sorted(os.listdir(os.path.join(boards_src, BOARD_C))):
        src = os.path.join(boards_src, BOARD_C, name)
        if os.path.isfile(src):
            log(f"  copiar {src} -> {os.path.join(board_c_dst, name)}")
            if not args.dry_run:
                shutil.copyfile(src, os.path.join(board_c_dst, name))

    cmake_path = os.path.join(main_dir, "CMakeLists.txt")
    cmake, cmake_nl = read_text(cmake_path)
    cmake, cmake_note = patch_cmake(cmake)
    log(f"main/CMakeLists.txt: rama de Clawdin {cmake_note}")
    cmake, requires_note = patch_cmake_requires(cmake)
    log(f"main/CMakeLists.txt: {requires_note}")

    kconfig_path = os.path.join(main_dir, "Kconfig.projbuild")
    kconfig, kconfig_nl = read_text(kconfig_path)
    kconfig, notes = patch_kconfig(kconfig)
    for n in notes:
        log(f"main/Kconfig.projbuild: {n}")

    wake_path = os.path.join(main_dir, WAKE_WORD_FILE)
    wake, wake_nl = read_text(wake_path)
    wake, wake_note = patch_custom_wake_word(wake)
    log(f"main/{WAKE_WORD_FILE.replace(os.sep, '/')}: {wake_note}")

    if not args.dry_run:
        write_text(cmake_path, cmake, cmake_nl)
        write_text(kconfig_path, kconfig, kconfig_nl)
        write_text(wake_path, wake, wake_nl)
    log("Listo." if not args.dry_run else "Simulacion: no se escribio nada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
