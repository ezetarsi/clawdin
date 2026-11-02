"""Instala los proveedores de Clawdin dentro de un árbol de xiaozhi-server.

xiaozhi-server no tiene registro de plugins: carga cada proveedor por la ruta
del archivo, relativa a la carpeta desde donde corre ``app.py``:

* LLM: ``core/providers/llm/<type>/<type>.py``  (clase ``LLMProvider``)
* TTS: ``core/providers/tts/<type>.py``         (clase ``TTSProvider``)
* ASR: ``core/providers/asr/<type>.py``         (clase ``ASRProvider``)
* Memoria: ``core/providers/memory/<type>/<type>.py``  (clase ``MemoryProvider``)

Este script copia ahí los cuatro puentes de Clawdin (archivos chiquitos que
importan el paquete ``clawdin``) y aplica dos parches: el de los intents en
``core/handle/intentHandler.py`` y el de los ajustes del Studio al aparato
(``clawdin.device_sync``) en ``core/handle/helloHandle.py`` y ``core/http_server.py``.
Es idempotente.

Uso:

    python -m clawdin.deploy.install_into_server /opt/xiaozhi-esp32-server
    python -m clawdin.deploy.install_into_server <dir> --check      # 0 = todo instalado
    python -m clawdin.deploy.install_into_server <dir> --dry-run
    python -m clawdin.deploy.install_into_server <dir> --add-path /opt/clawdin/server

``<dir>`` es la carpeta que tiene ``app.py`` (en el repo de upstream es
``main/xiaozhi-server``; en la imagen Docker, ``/opt/xiaozhi-esp32-server``).
El paquete ``clawdin`` tiene que estar en ``PYTHONPATH`` (o en
``CLAWDIN_SERVER_DIR``) cuando corra el servidor; ``--add-path`` además lo
agrega a ``sys.path`` desde el parche de intents.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parents[1]  # .../server/clawdin
REPO_ROOT = PACKAGE_DIR.parents[1]  # .../clawdin (el repo)

if __package__ in (None, ""):  # corrido como script: que encuentre el paquete clawdin
    sys.path.insert(0, str(PACKAGE_DIR.parent))


@dataclass(frozen=True)
class Bridge:
    kind: str
    provider_type: str
    source: Path
    target: Path  # relativo a la carpeta del server


BRIDGES: tuple[Bridge, ...] = (
    Bridge(
        "LLM",
        "clawdin_claude",
        PACKAGE_DIR / "llm" / "xiaozhi_shim" / "clawdin_claude.py",
        Path("core") / "providers" / "llm" / "clawdin_claude" / "clawdin_claude.py",
    ),
    Bridge(
        "TTS",
        "clawdin_robot",
        PACKAGE_DIR / "tts" / "server_plugin" / "clawdin_robot.py",
        Path("core") / "providers" / "tts" / "clawdin_robot.py",
    ),
    Bridge(
        "ASR",
        "clawdin_asr",
        PACKAGE_DIR / "asr" / "server_plugin" / "clawdin_asr.py",
        Path("core") / "providers" / "asr" / "clawdin_asr.py",
    ),
    Bridge(
        "Memory",
        "clawdin_memory",
        PACKAGE_DIR / "memory" / "server_plugin" / "clawdin_memory.py",
        Path("core") / "providers" / "memory" / "clawdin_memory" / "clawdin_memory.py",
    ),
)


def _apply_patch_main(argv: list[str]) -> tuple[int, str]:
    from clawdin.intents.deploy import apply_patch

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = apply_patch.main(argv)
    return code, out.getvalue().strip()


def _hello_patch_main(argv: list[str]) -> tuple[int, str]:
    from clawdin.device_sync import hello_patch

    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = hello_patch.main(argv)
    return code, out.getvalue().strip()


def looks_like_xiaozhi_server(server_dir: Path) -> bool:
    return (server_dir / "app.py").is_file() and (server_dir / "core" / "providers").is_dir()


def is_reference_checkout(server_dir: Path) -> bool:
    """True si apunta al clon de sólo lectura de ``third_party`` de este repo."""
    try:
        server_dir.resolve().relative_to((REPO_ROOT / "third_party").resolve())
    except ValueError:
        return False
    return True


def check(server_dir: Path) -> list[str]:
    """Problemas encontrados (lista vacía = todo instalado y al día)."""
    problems: list[str] = []
    for bridge in BRIDGES:
        target = server_dir / bridge.target
        if not target.is_file():
            problems.append(f"{bridge.kind}: falta {bridge.target.as_posix()}")
        elif target.read_bytes() != bridge.source.read_bytes():
            problems.append(f"{bridge.kind}: {bridge.target.as_posix()} está desactualizado")
    code, output = _apply_patch_main([str(server_dir), "--check"])
    if code != 0:
        problems.append(f"intents: core/handle/intentHandler.py {output or 'sin parchear'}")
    code, output = _hello_patch_main([str(server_dir), "--check"])
    if code != 0:
        problems.append(f"device_sync: helloHandle.py / http_server.py {output or 'sin parchear'}")
    return problems


def install(server_dir: Path, *, add_path: str | None = None, dry_run: bool = False, log=print) -> int:
    for bridge in BRIDGES:
        target = server_dir / bridge.target
        if target.is_file() and target.read_bytes() == bridge.source.read_bytes():
            log(f"{bridge.kind}: {bridge.target.as_posix()} ya estaba")
            continue
        log(f"{bridge.kind}: copiar {bridge.source.name} -> {bridge.target.as_posix()}")
        if not dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(bridge.source, target)

    if dry_run:
        code, output = _apply_patch_main([str(server_dir), "--check"])
        log("intents: " + ("ya estaba parcheado" if code == 0 else "se aplicaría el parche"))
        code, output = _hello_patch_main([str(server_dir), "--check"])
        log("device_sync: " + ("ya estaba parcheado" if code == 0 else "se aplicaría el parche"))
        return 0

    argv = [str(server_dir)]
    if add_path:
        argv += ["--add-path", add_path]
    code, output = _apply_patch_main(argv)
    log(f"intents: {output}")
    if code != 0:
        return code
    code, output = _hello_patch_main(argv)
    log(f"device_sync: {output}")
    if code != 0:
        return code

    problems = check(server_dir)
    for problem in problems:
        log(f"PROBLEMA: {problem}")
    return 1 if problems else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server_dir", help="carpeta de xiaozhi-server (la que tiene app.py)")
    parser.add_argument("--check", action="store_true", help="sólo verificar; no escribe nada")
    parser.add_argument("--dry-run", action="store_true", help="mostrar qué haría sin escribir")
    parser.add_argument("--add-path", default=None, help="carpeta server/ de Clawdin a agregar a sys.path en el parche")
    args = parser.parse_args(argv)

    server_dir = Path(args.server_dir)
    if not looks_like_xiaozhi_server(server_dir):
        print(f"{server_dir} no parece xiaozhi-server (falta app.py o core/providers).", file=sys.stderr)
        return 2

    if args.check:
        problems = check(server_dir)
        for problem in problems:
            print(f"PROBLEMA: {problem}")
        print("Clawdin instalado." if not problems else "Falta instalar Clawdin (ver arriba).")
        return 0 if not problems else 1

    if is_reference_checkout(server_dir) and not args.dry_run:
        print(
            "Ese es el clon de referencia de third_party (sólo lectura). "
            "Instalá en una copia o en la imagen Docker.",
            file=sys.stderr,
        )
        return 2

    code = install(server_dir, add_path=args.add_path, dry_run=args.dry_run)
    if code == 0:
        print("Listo." if not args.dry_run else "Listo (sin escribir nada).")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
