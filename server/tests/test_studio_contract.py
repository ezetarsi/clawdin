"""Contrato entre la página de Clawdin Studio (studio/) y su API (clawdin.studio_api).

La página y la API se escribieron por separado; acá se prueban juntas, sin red:

1. La API sirve la página real (studio/): cada archivo que carga index.html,
   siguiendo los import de los módulos, con el tipo correcto. Lo que no es de la
   página (tests, herramientas, package.json) no se sirve. Y todo eso está en lo
   que copia deploy/Dockerfile.
2. Los encabezados: la CSP es la misma con la que se probó la interfaz
   (studio/tools/dev_server.mjs), deja cargar ESP Web Tools sólo de su carpeta
   de unpkg (esptool-js va copiado en studio/vendor y se sirve de acá), y la
   carita (face/) se puede mostrar en el iframe de la propia página.
3. El cliente de verdad (studio/js, en Node) contra la API de verdad:
   studio_contract_client.mjs entra con el token, elige una voz, sube un build con
   los nombres que deja la CI, lo marca para el OTA y baja el manifiesto y los
   binarios como el instalador. Después se mira qué quedó del lado del servidor.
"""

import asyncio
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
REPO = SERVER_DIR.parent
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.studio_api import app as studio_app  # noqa: E402
from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.firmware import UPLOAD_FIELDS  # noqa: E402
from clawdin.studio_api.settings_store import read_active_voice_preset  # noqa: E402

STUDIO = REPO / "studio"
SAMPLES = REPO / "design" / "voz" / "muestras_preset"
DOCKERFILE = REPO / "deploy" / "Dockerfile"
CLIENT = Path(__file__).with_name("studio_contract_client.mjs")
NODE = shutil.which("node")
MIN_NODE = (22, 2)


def _node_version():
    if NODE is None:
        return None
    try:
        out = subprocess.run([NODE, "--version"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.match(r"v(\d+)\.(\d+)", out.strip())
    return tuple(int(part) for part in match.groups()) if match else None


NODE_VERSION = _node_version()
needs_node = pytest.mark.skipif(NODE_VERSION is None or NODE_VERSION < MIN_NODE,
                                reason="hace falta Node 22.2 o más nuevo (el mismo que pide studio/test)")


def run(coro):
    return asyncio.run(coro)


def studio_config(tmp_path):
    return T.make_config(tmp_path, static_dir=STUDIO, samples_dir=SAMPLES)


async def no_render(voice_id, text):
    raise AssertionError(f"no tiene que generar la muestra de {voice_id}: están todas grabadas")


# --------------------------------------------------------------------------- 1. la página
HTML_REF = re.compile(r"""\b(?:src|href)\s*=\s*["']([^"'#?]+)""")
JS_IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*)["'](\.{1,2}/[^"']+)["']""")


def page_files():
    """Lo que carga la página: index.html, la carita y el grafo de import de los módulos."""
    pending = ["index.html", "face/index.html"]
    seen = set()
    while pending:
        relative = pending.pop()
        if relative in seen:
            continue
        seen.add(relative)
        path = STUDIO / relative
        assert path.is_file(), f"la página pide {relative}, que no existe"
        text = path.read_text(encoding="utf-8")
        here = PurePosixPath(relative).parent
        refs = []
        if path.suffix == ".html":
            refs = [ref for ref in HTML_REF.findall(text) if "://" not in ref and not ref.startswith(("/", "mailto:"))]
        elif path.suffix in (".js", ".mjs"):
            refs = JS_IMPORT.findall(text)
        for ref in refs:
            target = PurePosixPath(*(here / ref).parts)
            parts = []
            for part in target.parts:
                if part == "..":
                    assert parts, f"{relative} pide {ref}, afuera de studio/"
                    parts.pop()
                elif part != ".":
                    parts.append(part)
            pending.append("/".join(parts))
    return seen


def dockerfile_studio_copies():
    """Lo que deploy/Dockerfile copia de studio/ (origen relativo a studio/)."""
    copies = re.findall(r"^COPY\s+studio/(\S+)\s+/opt/clawdin/studio/(\S+)$", DOCKERFILE.read_text(encoding="utf-8"),
                        flags=re.MULTILINE)
    assert copies, "deploy/Dockerfile no copia la página del Studio"
    for source, destination in copies:
        assert source == destination, f"COPY studio/{source} va a otra ruta: {destination}"
        assert (STUDIO / source).exists(), f"COPY studio/{source}: no existe"
    return {source for source, _ in copies}


def test_the_page_only_loads_files_the_image_has():
    copied = dockerfile_studio_copies()
    files = page_files()
    assert {"index.html", "favicon.svg", "css/studio.css", "js/main.js", "face/index.html"} <= files
    missing = sorted(f for f in files if f not in copied and f.split("/", 1)[0] not in copied)
    assert not missing, f"la página carga archivos que la imagen no tiene: {missing}"
    # Y la imagen no lleva lo que no es de la página.
    assert not copied & {"test", "tools", "package.json", "README.md"}


def test_the_api_serves_the_real_page_with_the_right_types(tmp_path):
    types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}

    async def go():
        async with T.studio_client(studio_config(tmp_path), voice_renderer=no_render) as client:
            for relative in sorted(page_files()):
                response = await client.get("/" + relative)
                body = await response.read()
                assert response.status == 200, relative
                assert body == (STUDIO / relative).read_bytes(), relative
                expected = types[PurePosixPath(relative).suffix]
                assert response.headers["Content-Type"].split(";")[0] == expected, relative
                assert response.headers["Cache-Control"] == "no-cache", relative
            root = await client.get("/")
            assert root.status == 200 and await root.read() == (STUDIO / "index.html").read_bytes()
            for hidden in ("/test/api.test.mjs", "/tools/dev_server.mjs", "/package.json", "/README.md",
                           "/test/", "/tools/sync_face.mjs"):
                response = await client.get(hidden)
                assert response.status == 404, hidden

    run(go())


# --------------------------------------------------------------------------- 2. encabezados
def dev_server_csp():
    """La CSP de studio/tools/dev_server.mjs, con la que se probó la interfaz en el navegador."""
    text = (STUDIO / "tools" / "dev_server.mjs").read_text(encoding="utf-8")
    block = re.search(r"export const CSP_APP = \[(.*?)\]\.join\('; '\);", text, flags=re.DOTALL)
    assert block, "cambió la forma de CSP_APP en dev_server.mjs"
    app_csp = "; ".join(re.findall(r'"([^"]+)"', block.group(1)))
    assert "replace(\"style-src 'self'\", \"style-src 'self' 'unsafe-inline'\")" in text
    assert "replace(\"frame-ancestors 'none'\", \"frame-ancestors 'self'\")" in text
    return app_csp


def directives(csp):
    return {part.split()[0]: part.split()[1:] for part in (p.strip() for p in csp.split(";")) if part}


def test_the_api_sends_the_csp_the_page_was_tested_with():
    assert studio_app.CSP_PAGE == dev_server_csp()
    face = directives(studio_app.CSP_FACE)
    assert face["frame-ancestors"] == ["'self'"] and "'unsafe-inline'" in face["style-src"]
    page = directives(studio_app.CSP_PAGE)
    assert page["frame-ancestors"] == ["'none'"] and "'unsafe-inline'" not in page["style-src"]


def test_the_csp_lets_the_installer_load_its_libraries_and_nothing_else():
    flasher = (STUDIO / "js" / "flasher.js").read_text(encoding="utf-8")
    # Lo único de afuera es ESP Web Tools (plan B), de su carpeta con versión fija.
    ewt_version = re.search(r"EWT_VERSION = '([\d.]+)'", flasher).group(1)
    ewt_url = re.search(r"EWT_URL = `([^`]+)`", flasher).group(1).replace("${EWT_VERSION}", ewt_version)
    assert ewt_url.startswith(studio_app.EWT_SCRIPT_SRC), ewt_url
    assert set(re.findall(r"`(https://[^/`]+)/", flasher)) == {"https://unpkg.com"}
    assert directives(studio_app.CSP_PAGE)["script-src"] == ["'self'", studio_app.EWT_SCRIPT_SRC]
    # esptool-js va copiado en studio/vendor: mismo origen, sin CDN.
    esptool_version = re.search(r"ESPTOOL_VERSION = '([\d.]+)'", flasher).group(1)
    assert f"../vendor/esptool-js-${{ESPTOOL_VERSION}}/bundle.js" in flasher
    assert (STUDIO / "vendor" / f"esptool-js-{esptool_version}" / "bundle.js").is_file()


def test_the_vendored_installer_is_served_and_in_the_image(tmp_path):
    flasher = (STUDIO / "js" / "flasher.js").read_text(encoding="utf-8")
    version = re.search(r"ESPTOOL_VERSION = '([\d.]+)'", flasher).group(1)
    relative = f"vendor/esptool-js-{version}/bundle.js"
    copied = dockerfile_studio_copies()
    assert relative.split("/", 1)[0] in copied, "deploy/Dockerfile no copia studio/vendor"

    async def go():
        async with T.studio_client(studio_config(tmp_path), voice_renderer=no_render) as client:
            response = await client.get("/" + relative)
            assert response.status == 200
            assert response.headers["Content-Type"].split(";")[0] == "text/javascript"
            assert await response.read() == (STUDIO / relative).read_bytes()
            assert (await client.get("/vendor/README.md")).status == 404

    run(go())


def test_face_can_be_framed_by_the_studio_and_nothing_else_can(tmp_path):
    async def go():
        async with T.studio_client(studio_config(tmp_path), voice_renderer=no_render) as client:
            face = await client.get("/face/index.html")
            assert face.status == 200
            assert face.headers["X-Frame-Options"] == "SAMEORIGIN"
            assert face.headers["Content-Security-Policy"] == studio_app.CSP_FACE
            for path in ("/", "/index.html", "/js/main.js"):
                page = await client.get(path)
                assert page.headers["X-Frame-Options"] == "DENY", path
                assert page.headers["Content-Security-Policy"] == studio_app.CSP_PAGE, path
                assert page.headers["Cross-Origin-Opener-Policy"] == "same-origin", path
            for path in ("/api/health", "/files/voices/wall_e_3.mp3"):
                other = await client.get(path)
                assert other.status == 200, path
                assert other.headers["Content-Security-Policy"].startswith("default-src 'none'"), path
                assert other.headers["X-Frame-Options"] == "DENY", path

    run(go())


def test_upload_field_names_match():
    api_js = (STUDIO / "js" / "api.js").read_text(encoding="utf-8")
    block = re.search(r"UPLOAD_FIELDS = Object\.freeze\(\{(.*?)\}\)", api_js, flags=re.DOTALL).group(1)
    fields = dict(re.findall(r"(\w+):\s*'([^']+)'", block))
    assert {UPLOAD_FIELDS[fields["merged"]], UPLOAD_FIELDS[fields["app"]], UPLOAD_FIELDS[fields["versionJson"]]} == \
        {"merged", "app", "version"}
    assert (UPLOAD_FIELDS[fields["merged"]], UPLOAD_FIELDS[fields["app"]], UPLOAD_FIELDS[fields["versionJson"]]) == \
        ("merged", "app", "version")


# --------------------------------------------------------------------------- 3. el cliente de verdad
def ci_like_build(directory: Path, version: str = "1.2.0") -> Path:
    """Lo que deja firmware.yml en dist/, con imágenes sintéticas (ver tools/ci/README.md)."""
    directory.mkdir(parents=True)
    app = T.make_app_image(version)
    merged = T.make_merged_image(app)
    (directory / f"clawdin-amoled-1.75-merged-{version}.bin").write_bytes(merged)
    (directory / f"clawdin-amoled-1.75_{version}.bin").write_bytes(app)
    meta = {
        "schema": 1, "version": version, "board": "clawdin-amoled-1.75", "variant": "clawdin-amoled-1.75",
        "chip": "esp32s3", "language": "es-ES", "date": "2026-10-05T12:00:00Z", "commit": "a" * 40,
        "ref": f"v{version}", "tag": f"v{version}", "release": True, "previous_tag": "v1.1.0",
        "changelog": ["La cara parpadea mejor (abc1234)", "Arreglo del parpadeo (def5678)"],
        "commits": [{"sha": "abc1234", "date": "2026-10-04", "subject": "La cara parpadea mejor"}],
        "idf_version": "v6.1", "xiaozhi_commit": "0d576d3d4c049c6f55eaf879725dc23e516511b4",
        "ota_url": "https://clawdin.example.com/xiaozhi/ota/", "run_id": "123",
        "run_url": "https://github.com/ezetarsi/clawdin/actions/runs/123", "workflow": "Firmware",
        "files": {"merged": {"path": f"clawdin-amoled-1.75-merged-{version}.bin", "offset": 0},
                  "app": {"path": f"clawdin-amoled-1.75_{version}.bin"}, "manifest": {"path": "manifest.json"}},
    }
    (directory / "version.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    (directory / "manifest.json").write_text(json.dumps({
        "name": "Clawdin", "version": version, "new_install_prompt_erase": True,
        "builds": [{"chipFamily": "ESP32-S3", "improv": False,
                    "parts": [{"path": f"clawdin-amoled-1.75-merged-{version}.bin", "offset": 0}]}],
    }), encoding="utf-8")
    (directory / "CHANGELOG.md").write_text(f"# Clawdin {version}\n\n- Arreglo del parpadeo\n", encoding="utf-8")
    (directory / "SHA256SUMS").write_text("0" * 64 + "  version.json\n", encoding="utf-8")
    return directory


async def run_client(client, build_dir: Path, other_app: Path, changelog: str = ""):
    base = str(client.make_url("/"))
    cmd = [NODE, str(CLIENT), base, T.TOKEN, str(build_dir), str(other_app)] + ([changelog] if changelog else [])
    proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=120)
    assert proc.returncode == 0, f"el cliente del Studio falló:\n{proc.stdout}\n{proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


@needs_node
def test_the_real_web_client_against_the_real_api(tmp_path):
    build_dir = ci_like_build(tmp_path / "dist")
    other_app = tmp_path / "otra" / "app.bin"
    other_app.parent.mkdir()
    other_app.write_bytes(T.make_app_image("1.1.0"))
    config = studio_config(tmp_path)

    async def go():
        async with T.studio_client(config, voice_renderer=no_render) as client:
            report = await run_client(client, build_dir, other_app, "Arreglo del parpadeo")
            renders = client.app[studio_app.VOICES_KEY].renders
            response = await client.get("/api/firmware/versions", headers=T.auth())
            versions = await response.json()
        return report, renders, versions

    report, renders, versions = run(go())
    assert renders == 0
    assert report["classified"] == {"merged": "clawdin-amoled-1.75-merged-1.2.0.bin",
                                    "app": "clawdin-amoled-1.75_1.2.0.bin", "version_json": "version.json"}
    assert report["voices"][0] == "wall_e_3" and len(report["voices"]) == 10

    # Del lado del servidor: la voz para el TTS y el binario para el OTA de xiaozhi.
    assert read_active_voice_preset(config.settings_file) == report["chosen_voice"] == "chiquitin_tomas"
    published = config.ota_bin_dir / "clawdin-amoled-1.75_1.2.0.bin"
    assert published.read_bytes() == (build_dir / "clawdin-amoled-1.75_1.2.0.bin").read_bytes()
    assert [p.name for p in config.ota_bin_dir.iterdir()] == [published.name]
    assert report["published"]["version"] == "1.2.0" and report["published"]["is_ota_target"] is True
    # La URL que el OTA de xiaozhi le va a dar al aparato (pasa por la excepción del Caddyfile).
    assert versions[0]["device_url"] == "https://clawdin.example.com/xiaozhi/ota/download/clawdin-amoled-1.75_1.2.0.bin"
    assert report["manifest"]["builds"][0]["parts"] == [{"path": "merged.bin", "offset": 0}]

    # Personalidad y aparato: lo que va a leer xiaozhi-server (el LLM y device_sync).
    from clawdin.device_sync.state import pending_device_changes, pending_wifi_ops
    from clawdin.studio_api.settings_store import read_personality, read_settings

    assert read_personality(config.settings_file) == {"tone": "gracioso", "talk": "poco"}
    saved = read_settings(config.settings_file)
    assert set(pending_device_changes(saved, {})) == {"volume", "drama_mode", "night", "reboot"}
    [op] = pending_wifi_ops(saved, {})
    assert (op["ssid"], op["password"]) == ("Casa", report["wifi_password"])
