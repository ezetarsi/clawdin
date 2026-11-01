"""Los workflows de .github y los scripts de tools/ci: que parseen, que todo lo que
nombran exista en el repo y que respeten las reglas de seguridad de la CI.

No reemplaza correrlos en GitHub (eso sólo se ve allá), pero atrapa rutas mal
escritas, acciones sin fijar, expresiones en scripts y versiones desparejas.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import BASH, CI_DIR, REPO, XIAOZHI_REF, read_pins

WORKFLOWS = REPO / ".github" / "workflows"
FIRMWARE = WORKFLOWS / "firmware.yml"
TESTS = WORKFLOWS / "tests.yml"
BOARD_CONFIG = REPO / "firmware" / "clawdin" / "boards" / "clawdin-amoled-1.75" / "config.json"
SHA_RE = re.compile(r"^[0-9a-f]{40}$")
REPO_PATH_RE = re.compile(r"(?<![\w/.-])((?:tools|firmware|server|design|deploy|docs|\.github)/[A-Za-z0-9_./*-]+)")
# Rutas que la CI crea mientras corre.
RUNTIME_PREFIXES = ("build/", "dist", "debug", "third_party/")


def load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # YAML 1.1: la clave "on" se lee como True.
    if True in data:
        data["on"] = data.pop(True)
    return data


def all_steps(workflow: dict):
    for job_id, job in workflow["jobs"].items():
        for step in job.get("steps", []):
            yield job_id, step


@pytest.fixture(scope="module", params=sorted(p.name for p in WORKFLOWS.glob("*.yml")))
def workflow(request):
    return request.param, load(WORKFLOWS / request.param)


def test_the_ci_workflows_exist():
    assert {"firmware.yml", "tests.yml"} <= {p.name for p in WORKFLOWS.glob("*.yml")}


def test_checkouts_do_not_keep_the_token(workflow):
    name, data = workflow
    for job_id, step in all_steps(data):
        if step.get("uses", "").startswith("actions/checkout@"):
            assert (step.get("with") or {}).get("persist-credentials") is False, f"{name}/{job_id}"


def test_workflows_parse(workflow):
    name, data = workflow
    assert {"name", "on", "permissions", "jobs"} <= set(data), name
    assert data["permissions"] == {"contents": "read"}, "por defecto, el token sólo lee"
    for job_id, job in data["jobs"].items():
        assert "uses" in job or ("runs-on" in job and job.get("steps")), job_id
        if "steps" in job:
            assert job.get("timeout-minutes"), f"{job_id} sin timeout-minutes"
        for need in ([job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs", [])):
            assert need in data["jobs"], f"{job_id} necesita {need}, que no existe"


def test_expressions_are_closed(workflow):
    name, _ = workflow
    for number, line in enumerate((WORKFLOWS / name).read_text(encoding="utf-8").splitlines(), 1):
        assert line.count("${{") == line.count("}}"), f"{name}:{number}: {line}"


def test_actions_are_pinned(workflow):
    name, data = workflow
    for job_id, job in data["jobs"].items():
        refs = [job["uses"]] if "uses" in job else [s["uses"] for s in job.get("steps", []) if "uses" in s]
        for ref in refs:
            if ref.startswith("./"):
                assert (REPO / ref).is_file(), ref
                continue
            action, _, version = ref.partition("@")
            if action.startswith("actions/"):
                assert re.fullmatch(r"v\d+", version), f"{ref}: las de GitHub, por versión mayor"
            else:
                assert SHA_RE.match(version), f"{ref}: las de terceros, por commit"


def test_no_expressions_inside_run_scripts(workflow):
    """Contra la inyección en scripts: los valores entran por env, nunca con ${{ }} en run."""
    name, data = workflow
    for job_id, step in all_steps(data):
        if "run" in step:
            assert "${{" not in step["run"], f"{name}/{job_id}/{step.get('name')}"


def test_referenced_repo_paths_exist(workflow):
    name, data = workflow
    texts = []
    for _, step in all_steps(data):
        texts.append(step.get("run", ""))
        for key, value in (step.get("with") or {}).items():
            if key in ("command", "cache-dependency-path", "path"):
                texts.append(str(value))
    found = set()
    for text in texts:
        for match in REPO_PATH_RE.findall(text):
            path = match.rstrip(".,;:)")
            if path.startswith(RUNTIME_PREFIXES):
                continue
            found.add(path)
            assert (REPO / path).exists(), f"{name} nombra {path}, que no existe"
    if name == "firmware.yml":
        assert {"tools/ci/upstream.env", "tools/ci/release_meta.py", "tools/ci/overlay.sh",
                "tools/ci/build_in_idf.sh"} <= found
    elif name == "tests.yml":
        assert {"tools/ci/fetch_upstream.sh", "tools/ci/requirements-dev.txt", "tools/run_tests.py"} <= found
    for _, step in all_steps(data):
        if "working-directory" in step:
            assert (REPO / step["working-directory"]).is_dir(), f"{name}: {step['working-directory']} no existe"


def test_firmware_triggers():
    on = load(FIRMWARE)["on"]
    assert on["push"]["branches"] == ["main"]
    assert on["push"]["tags"] == ["v*"]
    assert "firmware/**" in on["push"]["paths"]
    assert {"tools/ci/**", ".github/workflows/firmware.yml"} <= set(on["push"]["paths"])
    for pattern in on["push"]["paths"]:
        assert (REPO / pattern.split("*")[0]).exists(), pattern
    assert "workflow_dispatch" in on


def test_dispatch_variants_exist_in_the_board_config():
    variant = load(FIRMWARE)["on"]["workflow_dispatch"]["inputs"]["variant"]
    names = []
    for board in ("clawdin-amoled-1.75", "clawdin-amoled-1.75c"):
        config = json.loads((BOARD_CONFIG.parents[1] / board / "config.json").read_text(encoding="utf-8"))
        # Cada variante es una carpeta con su propio tipo (el modelo del OTA).
        assert config["type"] == board and [b["name"] for b in config["builds"]] == [board]
        names.append(board)
    assert variant["options"] == names
    assert variant["default"] in names
    assert "inputs.variant || 'clawdin-amoled-1.75'" in FIRMWARE.read_text(encoding="utf-8")


def test_env_references_are_defined():
    data = load(FIRMWARE)
    defined = set(data.get("env", {})) | set(read_pins())
    used = set(re.findall(r"\$\{\{[^}]*\benv\.([A-Z0-9_]+)", FIRMWARE.read_text(encoding="utf-8")))
    assert used and used <= defined, used - defined


def test_build_step_uses_the_official_action_safely():
    build = load(FIRMWARE)["jobs"]["build"]
    steps = [s for s in build["steps"] if s.get("uses", "").startswith("espressif/esp-idf-ci-action@")]
    assert len(steps) == 1
    inputs = steps[0]["with"]
    assert inputs["esp_idf_version"] == "${{ env.ESP_IDF_VERSION }}"
    assert inputs["target"] == "esp32s3"
    command = inputs["command"]
    assert command.startswith("bash tools/ci/build_in_idf.sh ")
    # Va dentro de comillas simples de "bash -c" en la acción: sin comillas ni
    # expresiones con valores que no estén validados.
    assert "'" not in command and '"' not in command
    assert set(re.findall(r"\$\{\{\s*([^}]+?)\s*\}\}", command)) == {"env.XIAOZHI_TREE", "env.VARIANT", "env.LANGUAGE"}


def test_only_the_release_job_can_write():
    jobs = load(FIRMWARE)["jobs"]
    for job_id, job in jobs.items():
        if job_id == "release":
            assert job["permissions"] == {"contents": "write"}
            assert job["if"] == "github.ref_type == 'tag'"
            assert set(job["needs"]) == {"build", "tests"}
        else:
            assert "permissions" not in job, job_id
    assert jobs["tests"]["uses"] == "./.github/workflows/tests.yml"
    assert "workflow_call" in load(TESTS)["on"]


def test_caches_are_keyed_on_what_they_depend_on():
    caches = [s for s in load(FIRMWARE)["jobs"]["build"]["steps"] if s.get("uses", "").startswith("actions/cache@")]
    paths = {s["with"]["path"]: s["with"]["key"] for s in caches}
    assert set(paths) == {"build/ci/cache/ccache", "build/ci/cache/idf-component-manager"}
    assert "ESP_IDF_VERSION" in paths["build/ci/cache/ccache"] and "VARIANT" in paths["build/ci/cache/ccache"]
    assert "XIAOZHI_ESP32_COMMIT" in paths["build/ci/cache/idf-component-manager"]
    script = (CI_DIR / "build_in_idf.sh").read_text(encoding="utf-8")
    assert "build/ci/cache/ccache" in script and "build/ci/cache/idf-component-manager" in script


def _run_tests_module():
    import importlib.util

    import sys

    name = "clawdin_run_tests"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, REPO / "tools" / "run_tests.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # dataclasses lo busca ahí
        spec.loader.exec_module(module)
    return sys.modules[name]


def test_tests_workflow_runs_every_suite():
    steps = load(TESTS)["jobs"]["host"]["steps"]
    runs = "\n".join(s.get("run", "") for s in steps)
    # Una sola corrida de tools/run_tests.py, sin --only: todas las suites.
    assert re.search(r"^\.venv/bin/python tools/run_tests\.py$", runs, flags=re.MULTILINE)
    assert "--only" not in runs
    assert "requirements-dev.txt" in runs
    fetched = re.findall(r"fetch_upstream\.sh (\S+) (\S+)", runs)
    assert fetched == [("xiaozhi-esp32", "third_party/xiaozhi-esp32"),
                       ("xiaozhi-esp32-server", "third_party/xiaozhi-esp32-server")]
    node = [s for s in steps if s.get("uses", "").startswith("actions/setup-node@")]
    assert node and int(str(node[0]["with"]["node-version"]).split(".")[0]) >= 22


def test_run_tests_covers_the_studio_and_the_ci():
    """tools/run_tests.py (lo que corre tests.yml) incluye el Studio y estos mismos tests."""
    module = _run_tests_module()
    suites = {suite.name: suite for suite in module.suites("python", "node")}
    assert list(suites) == ["server", "mockup", "face", "fw-host", "fw-esp", "fw-install", "studio", "ci", "relay", "ble", "cad"]
    studio, ci = suites["studio"], suites["ci"]
    assert "design/3d/tests" in suites["cad"].command and suites["cad"].cwd == REPO
    assert studio.command[:2] == ["node", "--test"] and "studio/test/*.test.mjs" in studio.command
    assert studio.cwd == REPO and studio.min_node >= (22, 2)
    assert list((REPO / "studio" / "test").glob("*.test.mjs")), "no hay tests del Studio"
    assert "tools/ci/tests" in ci.command and ci.cwd == REPO
    # Resumen de node --test con el reporter spec.
    output = "ℹ tests 52\nℹ suites 0\nℹ pass 51\nℹ fail 1\nℹ cancelled 0\nℹ skipped 0\n"
    assert module.summarize(studio, output) == "52 tests: 51 pass, 1 fail, 0 skipped"


def test_the_studio_api_is_tested_with_the_image_python_and_aiohttp():
    """La API del Studio corre en la imagen de xiaozhi-server (Python 3.10, aiohttp 3.13)."""
    job = load(TESTS)["jobs"]["studio-python-3-10"]
    python = [s for s in job["steps"] if s.get("uses", "").startswith("actions/setup-python@")]
    assert python and str(python[0]["with"]["python-version"]) == "3.10"
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert "requirements-studio-image.txt" in runs and "tests/test_studio_*.py" in runs
    pins = dict(line.split("==") for line in (CI_DIR / "requirements-studio-image.txt").read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.startswith("#"))
    upstream = REPO / "third_party" / "xiaozhi-esp32-server" / "main" / "xiaozhi-server" / "requirements.txt"
    if upstream.is_file():
        wanted = {}
        for line in upstream.read_text(encoding="utf-8", errors="replace").splitlines():
            name, sep, version = line.split("#")[0].strip().partition("==")
            if sep:
                wanted[name.lower().replace("_", "-")] = version.strip()
        # Lo que el Dockerfile reinstala encima de upstream (edge-tts).
        dockerfile = (REPO / "deploy" / "Dockerfile").read_text(encoding="utf-8")
        wanted.update(re.findall(r"pip install [^\n]*?\b(edge-tts)==([\w.]+)", dockerfile))
        for name in ("aiohttp", "edge-tts", "numpy"):
            assert pins[name] == wanted[name], f"{name}: la imagen trae {wanted[name]}"
    clawdin = dict(line.split("==") for line in (REPO / "deploy" / "requirements-clawdin.txt").read_text(encoding="utf-8").splitlines()
                   if "==" in line and not line.startswith("#"))
    assert pins["pedalboard"] == clawdin["pedalboard"]


def test_firmware_needs_the_ota_url_and_the_signing_key_for_every_build():
    build = load(FIRMWARE)["jobs"]["build"]
    text = FIRMWARE.read_text(encoding="utf-8")
    check = next(s for s in build["steps"] if s.get("id") == "names")
    # Sin URL de OTA o sin clave, ningún build sigue (no sólo los tags), y http sólo fuera de un tag.
    assert 'if [ -z "$CLAWDIN_OTA_URL" ]; then' in check["run"] and "IS_TAG" not in check["run"]
    assert check["env"]["HAS_SIGNING_KEY"] == "${{ secrets.CLAWDIN_SIGNING_KEY != '' }}"
    assert check["env"]["ALLOW_HTTP"].startswith("${{ github.ref_type != 'tag' &&")
    names = [s.get("name", "") for s in build["steps"]]
    overlay = next(s for s in build["steps"] if "overlay.sh" in s.get("run", ""))
    assert '--signing-key "$CLAWDIN_SIGNING_KEY_FILE"' in overlay["run"]
    package = next(s for s in build["steps"] if "release_meta.py package" in s.get("run", ""))
    assert "--require-signed" in package["run"]
    cleanup = next(s for s in build["steps"] if s.get("name") == "Borrar la clave de firma")
    assert cleanup["if"] == "${{ always() }}" and "clawdin_signing_key.pem" in cleanup["run"]
    assert names.index("Borrar la clave de firma") < names.index("Subir el firmware")
    # La clave entra sólo por env (nunca con ${{ }} en un script) y no se muestra.
    assert text.count("secrets.CLAWDIN_SIGNING_KEY }}") == 1
    assert "--clobber" not in text, "una release no se pisa"


def test_deploy_job_validates_compose_and_caddy():
    job = load(TESTS)["jobs"]["deploy"]
    runs = "\n".join(s.get("run", "") for s in job["steps"])
    assert "docker compose -f docker-compose.yml config --quiet" in runs
    assert "docker-compose.lan.yml" in runs
    assert "caddy validate" in runs and "caddy:2" in runs
    assert "rm -f .env" in runs, "el .env de prueba se borra"
    # La imagen de Caddy es la misma que usa el deploy.
    compose = yaml.safe_load((REPO / "deploy" / "docker-compose.yml").read_text(encoding="utf-8"))
    assert compose["services"]["caddy"]["image"] == "caddy:2"


# ----------------------------------------------------------- versiones fijadas


def test_pins():
    pins = read_pins()
    assert set(pins) == {"XIAOZHI_ESP32_URL", "XIAOZHI_ESP32_COMMIT", "XIAOZHI_SERVER_URL",
                         "XIAOZHI_SERVER_COMMIT", "ESP_IDF_VERSION"}
    assert pins["XIAOZHI_ESP32_COMMIT"] == "0d576d3d4c049c6f55eaf879725dc23e516511b4"
    assert pins["XIAOZHI_SERVER_COMMIT"] == "87c6df77b0220ddbd8fc804f984f83f69f3225e5"
    assert pins["ESP_IDF_VERSION"] == "v6.1"
    for key in ("XIAOZHI_ESP32_COMMIT", "XIAOZHI_SERVER_COMMIT"):
        assert SHA_RE.match(pins[key]), key


def test_pins_match_the_reference_checkouts():
    pins = read_pins()
    checked = 0
    for name, key in (("xiaozhi-esp32", "XIAOZHI_ESP32_COMMIT"), ("xiaozhi-esp32-server", "XIAOZHI_SERVER_COMMIT")):
        path = REPO / "third_party" / name
        if (path / ".git").exists():
            head = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
            assert head == pins[key], f"third_party/{name} está en {head[:7]} y upstream.env dice {pins[key][:7]}"
            checked += 1
    if not checked:
        pytest.skip("no está third_party")


def test_idf_version_matches_upstream_ci():
    build_yml = XIAOZHI_REF / ".github" / "workflows" / "build.yml"
    if not build_yml.is_file():
        pytest.skip("no está third_party/xiaozhi-esp32")
    images = set(re.findall(r"image:\s*espressif/idf:(\S+)", build_yml.read_text(encoding="utf-8")))
    assert images == {read_pins()["ESP_IDF_VERSION"]}


# ------------------------------------------------------------------ scripts


@pytest.mark.parametrize("script", sorted(p.name for p in CI_DIR.glob("*.sh")))
def test_shell_scripts(script):
    raw = (CI_DIR / script).read_bytes()
    assert b"\r\n" not in raw, f"{script} tiene finales CRLF"
    if BASH is None:
        pytest.skip("no encontré bash")
    proc = subprocess.run([BASH, "-n", str(CI_DIR / script)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def test_requirements_are_pinned():
    lines = [line.split("#")[0].strip() for line in
             (CI_DIR / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()]
    reqs = dict(line.split("==") for line in lines if line)
    assert all(re.fullmatch(r"\d+(\.\d+)*", v) for v in reqs.values()), reqs
    assert {"pytest", "pytest-asyncio", "ziglang", "anthropic", "pedalboard", "PyYAML", "numpy",
            "edge-tts", "aiohttp", "httpx2"} <= set(reqs)
