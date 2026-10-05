"""Corre todos los tests de Clawdin y muestra un resumen por suite.

    D:\\clawdin\\.venv\\Scripts\\python.exe D:\\clawdin\\tools\\run_tests.py
    .venv/bin/python tools/run_tests.py --only server,face
    python tools/run_tests.py --list
    python tools/run_tests.py -v            # muestra la salida completa de cada suite

Suites (en este orden):

    server        pytest de server/tests (LLM, TTS, ASR, intents, deploy, integración)
    mockup        design/mockup/test_mockup.js (los 40 gestos del mockup, index.html en sync)
    face          firmware/face/test/run_tests.js (motor de caras C++ vs mockup JS, paridad)
    fw-host       firmware/clawdin/tests/run_host_tests.py (director, compositor, integración)
    fw-esp        firmware/clawdin/tests/check_esp_sources.py (compila contra headers de xiaozhi)
    fw-install    firmware/clawdin/tests/check_install.py (instalador + build.py de xiaozhi)
    studio        node --test studio/test/*.test.mjs (Clawdin Studio: API, vistas, consola, instalador)
    ci            pytest de tools/ci/tests (overlay, build con ESP-IDF falso, versión y paquete, workflows, repo)
    relay         pytest de tools/relay/tests (hooks de Claude Code, MQTT contra un broker falso, protocolo)
    ble           pytest de tools/ble/tests (simulador de Claude Desktop contra el núcleo BLE, config de las placas)
    cad           pytest de design/3d/tests (piezas impresas: mallas, holguras, paredes, estabilidad)

Necesita el venv del repo (pytest, numpy, pedalboard, anthropic, aiohttp,
ziglang...) y Node 22.2 o más nuevo. La suite cad usa design/3d/.venv si existe
(manifold3d); si no, corre con el venv del repo y saltea lo que necesita el CAD. La salida de cada suite queda en
build/test-logs/<suite>.log. Devuelve 0 sólo si todas las suites pasan; una suite
que no se pudo correr (por ejemplo, falta Node) cuenta como fallida.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LOG_DIR = REPO / "build" / "test-logs"
# studio/test usa zlib.crc32, DecompressionStream("deflate-raw") y globs en --test.
MIN_NODE = (22, 2)


@dataclass
class Suite:
    name: str
    description: str
    command: list[str]
    cwd: Path
    summary: str  # regex de la línea de resumen (la última que coincida)
    needs: list[Path] = field(default_factory=list)  # archivos que tienen que existir
    min_node: tuple[int, ...] | None = None  # versión mínima de Node, si la suite lo usa
    summary_keys: tuple[str, ...] = ()  # node --test: arma "52 tests: 52 pass, 0 fail"


@dataclass
class Result:
    suite: Suite
    status: str  # "ok", "falló", "no corrió"
    seconds: float
    detail: str
    log: Path | None = None


def suites(python: str, node: str | None) -> list[Suite]:
    node_cmd = node or "node"
    cad_python = find_cad_python(python)
    return [
        Suite(
            "server",
            "Python: LLM, TTS, ASR, intents, deploy e integración con xiaozhi-server",
            [python, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider",
             "--basetemp", str(REPO / "build" / "pytest")],
            REPO / "server",
            r"\d+ (passed|failed).*",
            [REPO / "server" / "tests"],
        ),
        Suite(
            "mockup",
            "Mockup JS: 40 gestos en los dos estilos, index.html en sync",
            [node_cmd, str(REPO / "design" / "mockup" / "test_mockup.js")],
            REPO,
            r"^(OK|FAIL.*|ERROR.*)$",
            [REPO / "design" / "mockup" / "test_mockup.js"],
        ),
        Suite(
            "face",
            "Motor de caras C++: build estricto, test_api y paridad con el mockup",
            [node_cmd, str(REPO / "firmware" / "face" / "test" / "run_tests.js")],
            REPO,
            r"^(OK|FALL[OÓ]).*pasos.*$",
            [REPO / "firmware" / "face" / "test" / "run_tests.js"],
        ),
        Suite(
            "fw-host",
            "Firmware en la PC: director, comandos destructivos, compositor, integración",
            [python, str(REPO / "firmware" / "clawdin" / "tests" / "run_host_tests.py")],
            REPO,
            r"\d+ pruebas, \d+ verificaciones.*",
            [REPO / "firmware" / "clawdin" / "tests" / "run_host_tests.py"],
        ),
        Suite(
            "fw-esp",
            "Firmware para el ESP32: compila contra los headers reales de xiaozhi (stubs de ESP-IDF)",
            [python, str(REPO / "firmware" / "clawdin" / "tests" / "check_esp_sources.py")],
            REPO,
            r"^(Todo compila.*|.*(error|ERROR|fall).*)$",
            [REPO / "firmware" / "clawdin" / "tests" / "check_esp_sources.py"],
        ),
        Suite(
            "fw-install",
            "Instalador en una copia de xiaozhi-esp32 + scripts/build.py",
            [python, str(REPO / "firmware" / "clawdin" / "tests" / "check_install.py")],
            REPO,
            r"^(Instalaci[oó]n validada.*|.*(error|ERROR|fall).*)$",
            [REPO / "firmware" / "clawdin" / "tests" / "check_install.py"],
        ),
        Suite(
            "studio",
            "Clawdin Studio (Node): cliente de la API, vistas, consola serie, instalador, zip, MD5",
            # El glob lo expande Node (no hay shell); el reporter fijo da el mismo
            # resumen con o sin terminal.
            [node_cmd, "--test", "--test-reporter=spec", "studio/test/*.test.mjs"],
            REPO,
            r"^\S*\s*(pass|fail) \d+$",
            [REPO / "studio" / "test"],
            min_node=MIN_NODE,
            summary_keys=("tests", "pass", "fail", "skipped"),
        ),
        Suite(
            "ci",
            "CI del firmware: overlay, build con ESP-IDF falso, versión y paquete, workflows y repo",
            # Con la carpeta temporal por defecto: los repos de git de prueba
            # adentro de build/ son mucho más lentos en Windows.
            [python, "-m", "pytest", "tools/ci/tests", "-q", "-p", "no:cacheprovider"],
            REPO,
            r"\d+ (passed|failed).*",
            [REPO / "tools" / "ci" / "tests"],
        ),
        Suite(
            "relay",
            "Relay MQTT: hooks de Claude Code, cliente MQTT contra un broker falso, protocolo e instalador",
            [python, "-m", "pytest", "tools/relay/tests", "-q", "-p", "no:cacheprovider"],
            REPO,
            r"\d+ (passed|failed).*",
            [REPO / "tools" / "relay" / "tests"],
        ),
        Suite(
            "ble",
            "BLE con Claude Desktop: simulador (sin radio) contra el núcleo del firmware, config de las placas",
            [python, "-m", "pytest", "tools/ble/tests", "-q", "-p", "no:cacheprovider"],
            REPO,
            r"\d+ (passed|failed).*",
            [REPO / "tools" / "ble" / "tests"],
        ),
        Suite(
            "cad",
            "Piezas impresas: mallas cerradas, cama, holguras, paredes, estabilidad, STL en sync",
            [cad_python, "-m", "pytest", "design/3d/tests", "-q", "-rs", "-p", "no:cacheprovider"],
            REPO,
            r"\d+ (passed|failed|skipped).*",
            [REPO / "design" / "3d" / "tests"],
        ),
    ]


def node_version(node: str) -> tuple[int, ...] | None:
    try:
        proc = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", proc.stdout.strip())
    return tuple(int(part) for part in match.groups()) if match else None


def find_python() -> str:
    """El python del venv del repo si existe; si no, el que corre este script."""
    for candidate in (REPO / ".venv" / "Scripts" / "python.exe", REPO / ".venv" / "bin" / "python"):
        if candidate.is_file():
            return str(candidate)
    return sys.executable


def find_cad_python(default: str) -> str:
    """design/3d/.venv (manifold3d) si existe; si no, el del repo."""
    base = REPO / "design" / "3d" / ".venv"
    for candidate in (base / "Scripts" / "python.exe", base / "bin" / "python"):
        if candidate.is_file():
            return str(candidate)
    return default


def summarize(suite: Suite, output: str) -> str:
    if suite.summary_keys:
        # node --test (reporter spec) termina con "ℹ tests 52", "ℹ pass 52", "ℹ fail 0"...
        counts = {}
        for line in output.splitlines():
            match = re.match(r"^\S*\s*([a-z]+) (\d+)$", line.strip())
            if match and match.group(1) in suite.summary_keys:
                counts[match.group(1)] = int(match.group(2))
        if "tests" in counts:
            rest = ", ".join(f"{counts[key]} {key}" for key in suite.summary_keys[1:] if key in counts)
            return f"{counts['tests']} tests: {rest}"
    pattern = re.compile(suite.summary, flags=re.IGNORECASE)
    found = ""
    for line in output.splitlines():
        line = line.strip()
        if line and pattern.search(line):
            found = pattern.search(line).group(0)
    if found:
        return found
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else "(sin salida)"


def run_suite(suite: Suite, verbose: bool, env: dict) -> Result:
    missing = [p for p in suite.needs if not p.exists()]
    if missing:
        return Result(suite, "no corrió", 0.0, f"falta {missing[0]}")
    exe = suite.command[0]
    if shutil.which(exe) is None and not Path(exe).is_file():
        return Result(suite, "no corrió", 0.0, f"no encuentro '{exe}' (¿está instalado?)")
    if suite.min_node:
        found = node_version(exe)
        wanted = ".".join(map(str, suite.min_node))
        if found is None:
            return Result(suite, "no corrió", 0.0, f"no pude ver la versión de Node (hace falta {wanted} o más nueva)")
        if found < suite.min_node:
            have = ".".join(map(str, found))
            return Result(suite, "no corrió", 0.0, f"Node {have} es viejo: hace falta {wanted} o más nueva")

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = LOG_DIR / f"{suite.name}.log"
    start = time.monotonic()
    try:
        proc = subprocess.run(
            suite.command, cwd=suite.cwd, env=env, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
    except OSError as exc:
        return Result(suite, "no corrió", time.monotonic() - start, str(exc))
    seconds = time.monotonic() - start
    output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    log.write_text(output, encoding="utf-8")
    if verbose:
        print(output)
    status = "ok" if proc.returncode == 0 else "falló"
    detail = summarize(suite, output)
    if proc.returncode != 0:
        detail = f"código {proc.returncode}: {detail}"
    return Result(suite, status, seconds, detail, log)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", default="", help="suites separadas por coma (por defecto, todas)")
    parser.add_argument("--list", action="store_true", help="listar las suites y salir")
    parser.add_argument("-v", "--verbose", action="store_true", help="mostrar la salida completa")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    python = find_python()
    node = shutil.which("node")
    all_suites = suites(python, node)
    if args.list:
        for suite in all_suites:
            print(f"{suite.name:<11} {suite.description}")
        return 0

    selected = all_suites
    if args.only:
        wanted = [name.strip() for name in args.only.split(",") if name.strip()]
        unknown = sorted(set(wanted) - {s.name for s in all_suites})
        if unknown:
            print(f"Suites desconocidas: {', '.join(unknown)}. Usá --list.", file=sys.stderr)
            return 2
        selected = [s for s in all_suites if s.name in wanted]

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONUTF8", "1")

    print(f"Python: {python}")
    print(f"Node:   {node or 'no encontrado'}")
    print()
    results = []
    for suite in selected:
        print(f"-> {suite.name}: {suite.description} ...", flush=True)
        result = run_suite(suite, args.verbose, env)
        results.append(result)
        print(f"   {result.status.upper()} en {result.seconds:.1f} s: {result.detail}", flush=True)
        if result.status != "ok" and result.log and not args.verbose:
            tail = result.log.read_text(encoding="utf-8").splitlines()[-40:]
            print("   --- últimas líneas ---")
            for line in tail:
                print(f"   {line}")

    print()
    print("Resumen")
    print("-------")
    width = max(len(r.suite.name) for r in results)
    for r in results:
        print(f"{r.suite.name:<{width}}  {r.status:<9}  {r.seconds:6.1f} s  {r.detail}")
    failed = [r for r in results if r.status != "ok"]
    print()
    if failed:
        print(f"{len(failed)} de {len(results)} suites con problemas. Logs en {LOG_DIR}")
        return 1
    print(f"Todas las suites pasan ({len(results)}). Logs en {LOG_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
