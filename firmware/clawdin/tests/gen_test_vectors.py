"""Convierte los vectores compartidos con Python en headers de C++ para fw-host.

    destructive_vectors.json -> <out>/destructive_vectors.inc
    relay_vectors.json       -> <out>/relay_vectors.inc
    banner_vectors.json      -> <out>/banner_vectors.inc

Los JSON son la fuente (los usa también tools/relay/tests): acá sólo se pasan
a literales de C con escapes octales, así un caso con saltos de línea, comillas,
NUL o bytes que no son UTF-8 llega igual al test. Lo llama run_host_tests.py.
"""

from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SAFE = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 !#$%&'()*+,-./:;<=>@[]^_`{|}~")


def c_bytes(data: bytes) -> str:
    """Literal de C (sin trigraphs ni escapes hex que se coman el carácter siguiente)."""
    return '"' + "".join(chr(b) if b in SAFE else f"\\{b:03o}" for b in data) + '"'


def c_str(text: str) -> str:
    return c_bytes(text.encode("utf-8"))


def destructive_inc(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    lines = ["// Generado por gen_test_vectors.py desde destructive_vectors.json: no editar.", "#pragma once", ""]
    lines.append("static const char* const kDestructiveVectors[] = {")
    lines += [f"    {c_str(c)}," for c in data["destructive"]]
    lines.append("};")
    lines.append("static const char* const kSafeVectors[] = {")
    lines += [f"    {c_str(c)}," for c in data["safe"]]
    lines.append("};")
    lines.append("struct PromptVector { const char* tool; const char* hint; bool needs_pc; };")
    lines.append("static const PromptVector kPromptVectors[] = {")
    lines += [f"    {{{c_str(p['tool'])}, {c_str(p['hint'])}, {'true' if p['needs_pc'] else 'false'}}},"
              for p in data["prompts"]]
    lines.append("};")
    return "\n".join(lines) + "\n"


def relay_inc(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    lines = ["// Generado por gen_test_vectors.py desde relay_vectors.json: no editar.", "#pragma once",
             "#include <cstddef>", ""]
    lines.append(f"static const char kRelayKeyHex[] = {c_str(data['key_hex'])};")
    lines.append(f"static const char kRelayDevice[] = {c_str(data['device_id'])};")
    lines.append(f"static const long long kRelayNow = {int(data['now'])}LL;")
    lines.append("struct RelayVector {")
    lines.append("    const char* name; const char* topic; const char* payload; size_t payload_len;")
    lines.append("    const char* expect; const char* canonical; size_t canonical_len; const char* sig;")
    lines.append("};")
    lines.append("static const RelayVector kRelayVectors[] = {")
    for case in data["cases"]:
        payload = bytes.fromhex(case["payload_hex"])
        canonical = bytes.fromhex(case.get("canonical_hex", ""))
        lines.append(
            f"    {{{c_str(case['name'])}, {c_str(case['topic'])}, {c_bytes(payload)}, {len(payload)}, "
            f"{c_str(case['expect'])}, {c_bytes(canonical)}, {len(canonical)}, {c_str(case.get('sig', ''))}}},")
    lines.append("};")
    return "\n".join(lines) + "\n"


def banner_inc(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    lines = ["// Generado por gen_test_vectors.py desde banner_vectors.json: no editar.", "#pragma once",
             "#include <cstddef>", "#include <cstdint>", ""]
    lines.append(f"static const size_t kBannerVectorsMaxChars = {int(data['max_chars'])};")
    lines.append("struct BannerRange { uint32_t lo; uint32_t hi; };")
    lines.append("static const BannerRange kBannerShownBeyondAscii[] = {")
    lines += [f"    {{0x{lo:04X}, 0x{hi:04X}}}," for lo, hi in data["shown_beyond_ascii"]]
    lines.append("};")
    lines.append("struct BannerVector { const char* tool; const char* hint; bool fits; };")
    lines.append("static const BannerVector kBannerVectors[] = {")
    lines += [f"    {{{c_str(c['tool'])}, {c_str(c['hint'])}, {'true' if c['fits'] else 'false'}}},"
              for c in data["cases"]]
    lines.append("};")
    return "\n".join(lines) + "\n"


def write_all(out_dir: str) -> None:
    os.makedirs(out_dir, exist_ok=True)
    for name, fn in (("destructive_vectors", destructive_inc), ("relay_vectors", relay_inc),
                     ("banner_vectors", banner_inc)):
        text = fn(os.path.join(HERE, f"{name}.json"))
        target = os.path.join(out_dir, f"{name}.inc")
        old = None
        if os.path.exists(target):
            with open(target, encoding="utf-8") as f:
                old = f.read()
        if old != text:
            with open(target, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)


if __name__ == "__main__":
    import sys
    write_all(sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "..", "..", "..", "build", "clawdin-firmware", "generated"))
