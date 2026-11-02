"""Inserta los ganchos de device_sync en xiaozhi-server (idempotente).

Uso (lo corre ``clawdin.deploy.install_into_server``, también se puede a mano):

    python -m clawdin.device_sync.hello_patch <xiaozhi-server>
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --check     # 1 si falta alguno
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --revert
    python -m clawdin.device_sync.hello_patch <xiaozhi-server> --add-path /opt/clawdin/server

Edita DOS archivos y deja una copia de cada uno al lado (``.clawdin-orig``):

* core/handle/helloHandle.py: en handleHelloMessage(), justo después de que el
  server arranca el MCP del aparato, ``on_device_hello(conn)`` (xiaozhi_hook.py).
* core/http_server.py: en SimpleHttpServer.start(), antes de arrancar el
  servidor HTTP (el del OTA), las rutas del long-poll (http_sync.py).
"""

from __future__ import annotations

import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

BEGIN_MARK = "# >>> clawdin-device-sync"
END_MARK = "# <<< clawdin-device-sync"


@dataclass(frozen=True)
class Patch:
    name: str
    target: Path
    indent: str
    anchor: str
    after: bool  # el bloque va después del ancla (si no, antes)
    note: str
    body: tuple  # líneas del bloque, sin la sangría base

    @property
    def begin(self) -> str:
        return self.indent + BEGIN_MARK

    @property
    def end(self) -> str:
        return self.indent + END_MARK

    def block(self, add_path: str | None = None) -> str:
        lines = [f"{self.begin} ({self.note})"]
        if add_path:
            lines += [
                "import sys as _clawdin_sys",
                f"if {add_path!r} not in _clawdin_sys.path:",
                f"    _clawdin_sys.path.insert(0, {add_path!r})",
            ]
            lines = [lines[0]] + [self.indent + line for line in lines[1:]]
        lines += [self.indent + line for line in self.body]
        lines.append(self.end)
        return "\n".join(lines) + "\n"


HELLO = Patch(
    name="helloHandle",
    target=Path("core") / "handle" / "helloHandle.py",
    indent="    ",
    anchor=(
        '    if features and features.get("mcp"):\n'
        "        asyncio.create_task(send_mcp_initialize_message(conn))\n"
    ),
    after=True,
    note="ajustes del Studio al aparato; ver clawdin/device_sync",
    body=(
        "try:",
        "    from clawdin.device_sync.xiaozhi_hook import on_device_hello",
        "except ImportError as _clawdin_err:",
        '    conn.logger.bind(tag=TAG).warning(f"clawdin.device_sync no disponible: {_clawdin_err}")',
        "else:",
        "    on_device_hello(conn)",
    ),
)

HTTP = Patch(
    name="http_server",
    target=Path("core") / "http_server.py",
    indent="                ",
    anchor="                # 运行服务\n                runner = web.AppRunner(app)\n",
    after=False,
    note="long-poll del Studio para la placa; ver clawdin/device_sync/http_sync.py",
    body=(
        "try:",
        "    from clawdin.device_sync.http_sync import add_sync_routes",
        "except ImportError as _clawdin_err:",
        '    self.logger.bind(tag=TAG).warning(f"clawdin.device_sync no disponible: {_clawdin_err}")',
        "else:",
        "    add_sync_routes(app, self.config)",
    ),
)

PATCHES = (HELLO, HTTP)

# Lo de antes, para quien lo use con un solo archivo (los tests de helloHandle).
TARGET = HELLO.target
BEGIN = HELLO.begin
END = HELLO.end
ANCHOR = HELLO.anchor


def hook_block(add_path: str | None = None, patch: Patch = HELLO) -> str:
    return patch.block(add_path)


def is_patched(source: str, patch: Patch = HELLO) -> bool:
    return patch.begin in source and patch.end in source


def patch_source(source: str, add_path: str | None = None, patch: Patch = HELLO) -> str:
    if is_patched(source, patch):
        return source
    if source.count(patch.anchor) != 1:
        raise SystemExit(
            f"No encontré el punto de enganche en {patch.target.as_posix()}. "
            "¿Cambió xiaozhi-server? Ver clawdin/device_sync/__init__.py."
        )
    block = patch.block(add_path)
    if patch.after:
        return source.replace(patch.anchor, patch.anchor + "\n" + block, 1)
    return source.replace(patch.anchor, block + "\n" + patch.anchor, 1)


def revert_source(source: str, patch: Patch = HELLO) -> str:
    if not is_patched(source, patch):
        return source
    start = source.index(patch.begin)
    end = source.index(patch.end) + len(patch.end) + 1
    before, after = source[:start], source[end:]
    if patch.after and before.endswith("\n\n"):
        before = before[:-1]
    if not patch.after and after.startswith("\n"):
        after = after[1:]
    return before + after


def _run(patch: Patch, server_dir: Path, args) -> tuple[int, str]:
    target = server_dir / patch.target
    if not target.is_file():
        return 2, f"No existe {target}"
    raw = target.read_bytes().decode("utf-8")
    crlf = "\r\n" in raw
    source = raw.replace("\r\n", "\n")

    def write(text: str) -> None:
        compile(text, str(target), "exec")
        target.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    if args.check:
        ok = is_patched(source, patch)
        return (0 if ok else 1), f"{patch.name}: {'parcheado' if ok else 'SIN parchear'}"
    if args.revert:
        new = revert_source(source, patch)
        if new == source:
            return 0, f"{patch.name}: no estaba parcheado."
        write(new)
        return 0, f"{patch.name}: parche quitado de {target}"
    if is_patched(source, patch):
        return 0, f"{patch.name}: Ya estaba parcheado: {target}"
    new = patch_source(source, args.add_path, patch)
    backup = target.with_name(target.name + ".clawdin-orig")
    if not backup.exists():
        shutil.copy2(target, backup)
    write(new)
    return 0, f"{patch.name}: parche aplicado en {target} (backup: {backup.name})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server_dir", help="carpeta de xiaozhi-server (la que tiene app.py)")
    parser.add_argument("--check", action="store_true", help="sólo verificar")
    parser.add_argument("--revert", action="store_true", help="sacar los parches")
    parser.add_argument("--add-path", default=None, help="carpeta 'server' de Clawdin a agregar a sys.path")
    args = parser.parse_args(argv)

    worst = 0
    for patch in PATCHES:
        code, message = _run(patch, Path(args.server_dir), args)
        print(message, file=sys.stderr if code == 2 else sys.stdout)
        worst = max(worst, code)
    return worst


if __name__ == "__main__":
    raise SystemExit(main())
