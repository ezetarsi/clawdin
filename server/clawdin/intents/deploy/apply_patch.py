"""Insert the Clawdin intents hook into xiaozhi-server (idempotent).

Usage (from the deploy box, once per xiaozhi-server checkout/image build):

    python apply_patch.py /opt/xiaozhi-esp32-server/main/xiaozhi-server
    python apply_patch.py <xiaozhi-server> --check      # exit 1 if not patched
    python apply_patch.py <xiaozhi-server> --revert
    python apply_patch.py <xiaozhi-server> --add-path /opt/clawdin/server

It edits ONE file, core/handle/intentHandler.py, adding a block right after
the wake-word check inside handle_user_intent(). A backup is written next to
it as intentHandler.py.clawdin-orig. --add-path makes the block put the
Clawdin server folder on sys.path (handy in Docker when PYTHONPATH is awkward).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

TARGET = Path("core") / "handle" / "intentHandler.py"
BEGIN = "    # >>> clawdin-intents"
END = "    # <<< clawdin-intents"
ANCHOR = "    if await checkWakeupWords(conn, filtered_text):\n        return True\n"


def hook_block(add_path: str | None = None) -> str:
    lines = [
        BEGIN + " (respuestas deterministas, cero tokens de LLM; ver clawdin/intents/README.md)",
    ]
    if add_path:
        lines += [
            "    import sys as _clawdin_sys",
            f"    if {add_path!r} not in _clawdin_sys.path:",
            f"        _clawdin_sys.path.insert(0, {add_path!r})",
        ]
    lines += [
        "    try:",
        "        from clawdin.intents.xiaozhi_hook import handle_clawdin_intent",
        "    except ImportError as _clawdin_err:",
        '        conn.logger.bind(tag=TAG).warning(f"clawdin.intents no disponible: {_clawdin_err}")',
        "    else:",
        "        if await handle_clawdin_intent(conn, text):",
        "            return True",
        END,
    ]
    return "\n".join(lines) + "\n"


def is_patched(source: str) -> bool:
    return BEGIN in source and END in source


def patch_source(source: str, add_path: str | None = None) -> str:
    if is_patched(source):
        return source
    if source.count(ANCHOR) != 1:
        raise SystemExit(
            "No encontré el punto de enganche (checkWakeupWords) en intentHandler.py. "
            "¿Cambió xiaozhi-server? Revisá README.md para aplicarlo a mano."
        )
    return source.replace(ANCHOR, ANCHOR + "\n" + hook_block(add_path), 1)


def revert_source(source: str) -> str:
    if not is_patched(source):
        return source
    start = source.index(BEGIN)
    end = source.index(END) + len(END) + 1  # include newline
    before = source[:start]
    if before.endswith("\n\n"):
        before = before[:-1]
    return before + source[end:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server_dir", help="carpeta main/xiaozhi-server")
    parser.add_argument("--check", action="store_true", help="solo verificar")
    parser.add_argument("--revert", action="store_true", help="sacar el parche")
    parser.add_argument("--add-path", default=None, help="carpeta 'server' de Clawdin a agregar a sys.path")
    args = parser.parse_args(argv)

    target = Path(args.server_dir) / TARGET
    if not target.is_file():
        print(f"No existe {target}", file=sys.stderr)
        return 2
    raw = target.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw  # Windows checkouts use CRLF; keep whatever the file had
    source = raw.replace("\r\n", "\n")

    def write(text: str) -> None:
        compile(text, str(target), "exec")  # never leave a broken file behind
        target.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    if args.check:
        ok = is_patched(source)
        print("parcheado" if ok else "SIN parchear")
        return 0 if ok else 1

    if args.revert:
        new = revert_source(source)
        if new == source:
            print("No estaba parcheado.")
            return 0
        write(new)
        print(f"Parche quitado de {target}")
        return 0

    if is_patched(source):
        print(f"Ya estaba parcheado: {target}")
        return 0
    new = patch_source(source, args.add_path)
    backup = target.with_name(target.name + ".clawdin-orig")
    if not backup.exists():
        shutil.copy2(target, backup)
    write(new)
    print(f"Parche aplicado en {target} (backup: {backup.name})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
