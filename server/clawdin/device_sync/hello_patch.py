"""Inserta el gancho de device_sync en xiaozhi-server (idempotente).

Uso (lo corre ``clawdin.deploy.install_into_server``, también se puede a mano):

    python -m clawdin.device_sync.hello_patch <xiaozhi-server>
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --check     # 1 si falta
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --revert
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --add-path /opt/clawdin/server

Edita UN archivo, core/handle/helloHandle.py: agrega un bloque en
handleHelloMessage() justo después de que el server arranca el MCP del aparato.
Deja una copia al lado (helloHandle.py.clawdin-orig).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

TARGET = Path("core") / "handle" / "helloHandle.py"
BEGIN = "    # >>> clawdin-device-sync"
END = "    # <<< clawdin-device-sync"
ANCHOR = (
    '    if features and features.get("mcp"):\n'
    "        asyncio.create_task(send_mcp_initialize_message(conn))\n"
)


def hook_block(add_path: str | None = None) -> str:
    lines = [BEGIN + " (ajustes del Studio al aparato; ver clawdin/device_sync)"]
    if add_path:
        lines += [
            "    import sys as _clawdin_sys",
            f"    if {add_path!r} not in _clawdin_sys.path:",
            f"        _clawdin_sys.path.insert(0, {add_path!r})",
        ]
    lines += [
        "    try:",
        "        from clawdin.device_sync.xiaozhi_hook import on_device_hello",
        "    except ImportError as _clawdin_err:",
        '        conn.logger.bind(tag=TAG).warning(f"clawdin.device_sync no disponible: {_clawdin_err}")',
        "    else:",
        "        on_device_hello(conn)",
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
            "No encontré el punto de enganche (send_mcp_initialize_message) en helloHandle.py. "
            "¿Cambió xiaozhi-server? Ver clawdin/device_sync/__init__.py."
        )
    return source.replace(ANCHOR, ANCHOR + "\n" + hook_block(add_path), 1)


def revert_source(source: str) -> str:
    if not is_patched(source):
        return source
    start = source.index(BEGIN)
    end = source.index(END) + len(END) + 1
    before = source[:start]
    if before.endswith("\n\n"):
        before = before[:-1]
    return before + source[end:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server_dir", help="carpeta de xiaozhi-server (la que tiene app.py)")
    parser.add_argument("--check", action="store_true", help="sólo verificar")
    parser.add_argument("--revert", action="store_true", help="sacar el parche")
    parser.add_argument("--add-path", default=None, help="carpeta 'server' de Clawdin a agregar a sys.path")
    args = parser.parse_args(argv)

    target = Path(args.server_dir) / TARGET
    if not target.is_file():
        print(f"No existe {target}", file=sys.stderr)
        return 2
    raw = target.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    source = raw.replace("\r\n", "\n")

    def write(text: str) -> None:
        compile(text, str(target), "exec")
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
