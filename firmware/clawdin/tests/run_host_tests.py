"""Builds and runs the host tests of firmware/clawdin with zig's clang (C++17).

Usage (from anywhere):
    D:\\clawdin\\.venv\\Scripts\\python.exe D:\\clawdin\\firmware\\clawdin\\tests\\run_host_tests.py

Outputs go to <repo>/build/clawdin-firmware. When the face engine sources are
present (firmware/face/include/clawdin_face.h plus firmware/face/src/*.cc) an
extra integration test renders every gesture through the FrameCompositor.
"""

from __future__ import annotations

import glob
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CLAWDIN = os.path.dirname(HERE)
FIRMWARE = os.path.dirname(CLAWDIN)
REPO = os.path.dirname(FIRMWARE)
OUT = os.path.join(REPO, "build", "clawdin-firmware")

SOURCES = [
    os.path.join(CLAWDIN, "director", "gesture_director.cc"),
    os.path.join(CLAWDIN, "director", "destructive_command.cc"),
    os.path.join(CLAWDIN, "director", "motion_classifier.cc"),
    os.path.join(CLAWDIN, "render", "frame_compositor.cc"),
    os.path.join(CLAWDIN, "render", "pixel_font.cc"),
    os.path.join(CLAWDIN, "ble", "json_lite.cc"),
    os.path.join(CLAWDIN, "ble", "line_assembler.cc"),
    os.path.join(CLAWDIN, "ble", "buddy_protocol.cc"),
    os.path.join(CLAWDIN, "ble", "pairing_overlay.cc"),
    os.path.join(HERE, "test_main.cc"),
    os.path.join(HERE, "test_director.cc"),
    os.path.join(HERE, "test_destructive.cc"),
    os.path.join(HERE, "test_motion.cc"),
    os.path.join(HERE, "test_compositor.cc"),
    os.path.join(HERE, "test_ble_parts.cc"),
    os.path.join(HERE, "test_buddy_protocol.cc"),
]

# Relay MQTT (firmware/clawdin/relay, docs/relay.md): núcleo portable y los
# vectores compartidos con tools/relay (gen_test_vectors.py los pasa a C++).
GENERATED = os.path.join(OUT, "generated")
SOURCES += [
    os.path.join(CLAWDIN, "relay", "relay_codec.cc"),
    os.path.join(CLAWDIN, "relay", "relay_protocol.cc"),
    os.path.join(CLAWDIN, "relay", "relay_core.cc"),
    os.path.join(CLAWDIN, "relay", "relay_config.cc"),
    os.path.join(CLAWDIN, "relay", "relay_buddy_adapter.cc"),
    os.path.join(HERE, "test_relay.cc"),
    os.path.join(HERE, "test_destructive_vectors.cc"),
]

# La regla del cartel, igual por BLE y por el relay, y el aviso en el bolsillo.
SOURCES += [
    os.path.join(HERE, "test_prompt_rules.cc"),
    os.path.join(HERE, "test_pocket_alert.cc"),
]

SOURCES += [
    os.path.join(CLAWDIN, "game", "snake_game.cc"),
    os.path.join(CLAWDIN, "game", "voice_commands.cc"),
    os.path.join(HERE, "test_snake.cc"),
    # El long-poll del Studio (sync/): el plan, el informe, la URL y el back-off.
    os.path.join(CLAWDIN, "sync", "studio_sync_protocol.cc"),
    os.path.join(HERE, "test_studio_sync.cc"),
]

INCLUDES = [
    os.path.join(CLAWDIN, "director"),
    os.path.join(CLAWDIN, "render"),
    os.path.join(CLAWDIN, "ble"),
    HERE,
    os.path.join(CLAWDIN, "relay"),
    os.path.join(CLAWDIN, "game"),
    os.path.join(CLAWDIN, "sync"),
    GENERATED,
]


def face_sources() -> list[str]:
    header = os.path.join(FIRMWARE, "face", "include", "clawdin_face.h")
    if not os.path.exists(header):
        return []
    srcs = sorted(glob.glob(os.path.join(FIRMWARE, "face", "src", "**", "*.cc"), recursive=True))
    srcs += sorted(glob.glob(os.path.join(FIRMWARE, "face", "src", "**", "*.cpp"), recursive=True))
    return srcs


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    sys.path.insert(0, HERE)
    import gen_test_vectors
    gen_test_vectors.write_all(GENERATED)
    exe = os.path.join(OUT, "clawdin_host_tests.exe" if os.name == "nt" else "clawdin_host_tests")
    cmd = [sys.executable, "-m", "ziglang", "c++", "-std=c++17", "-O2", "-w"]
    srcs = list(SOURCES)
    extra = face_sources()
    if extra:
        print("Motor de caras encontrado: se agrega la prueba de integracion.")
        srcs.append(os.path.join(HERE, "test_face_integration.cc"))
        srcs.append(os.path.join(CLAWDIN, "display", "face_bridge.cc"))
        srcs += extra
        cmd += [
            "-ffp-contract=off",
            "-I", os.path.join(FIRMWARE, "face", "include"),
            "-I", os.path.join(CLAWDIN, "display"),
            "-DCLAWDIN_HAVE_FACE=1",
        ]
    else:
        print("Motor de caras no encontrado: se omite la prueba de integracion.")
    for inc in INCLUDES:
        cmd += ["-I", inc]
    cmd += srcs + ["-o", exe]
    print("Compilando...")
    build = subprocess.run(cmd, cwd=OUT)
    if build.returncode != 0:
        print("La compilacion fallo.")
        return build.returncode
    print("Ejecutando", exe)
    return subprocess.run([exe], cwd=OUT).returncode


if __name__ == "__main__":
    sys.exit(main())
