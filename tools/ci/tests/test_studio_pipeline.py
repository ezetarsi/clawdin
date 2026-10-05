"""De la CI al OTA, sin placa: lo que arma ``release_meta.py package`` (lo mismo que
sube firmware.yml como artefacto) se sube con el código de verdad de la página del
Studio (studio/js, en Node) a la API de verdad del Studio, se marca como destino
del OTA y queda en data/bin con el nombre que busca el OTA de xiaozhi-server.

Usa el mismo cliente que server/tests/test_studio_contract.py
(server/tests/studio_contract_client.mjs); acá cambia de dónde sale el build.
"""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import sys

import pytest

import release_meta as rm
from conftest import REPO
from test_release_meta import NOW, app_image, commit, fake_tree, git, repo  # noqa: F401 (repo es un fixture)

SERVER = REPO / "server"
CLIENT = SERVER / "tests" / "studio_contract_client.mjs"
NODE = shutil.which("node")


def node_ok() -> bool:
    if NODE is None:
        return False
    out = subprocess.run([NODE, "--version"], capture_output=True, text=True).stdout.strip()
    match = re.match(r"v(\d+)\.(\d+)", out)
    return bool(match) and (int(match.group(1)), int(match.group(2))) >= (22, 2)


def studio_modules():
    if str(SERVER) not in sys.path:
        sys.path.insert(0, str(SERVER))
    try:
        from clawdin.studio_api import app as studio_app
        from clawdin.studio_api import testing as studio_testing
    except Exception as exc:  # sin aiohttp o sin el Studio: no es lo que prueba este archivo
        pytest.skip(f"no pude importar la API del Studio: {exc}")
    return studio_app, studio_testing


@pytest.mark.skipif(not node_ok(), reason="hace falta Node 22.2 o más nuevo")
def test_a_ci_build_goes_through_the_studio_to_the_ota(repo, isolated_git, tmp_path):  # noqa: F811
    studio_app, T = studio_modules()

    # Una compilación de main después del tag v1.1.0, como la arma firmware.yml.
    git(repo, "tag", "v1.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Arreglo del parpadeo")
    tree = fake_tree(isolated_git, "1.1.0.1")
    dist = isolated_git / "dist"
    environ = {"GITHUB_RUN_ID": "42", "GITHUB_SERVER_URL": "https://github.com",
               "GITHUB_REPOSITORY": "ezetarsi/clawdin", "GITHUB_WORKFLOW": "Firmware"}
    meta = rm.package(tree, "clawdin-amoled-1.75", dist, "branch", "main", "es-ES",
                      "https://clawdin.example.com/xiaozhi/ota/", "v6.1",
                      "0d576d3d4c049c6f55eaf879725dc23e516511b4", repo, now=NOW, environ=environ)
    assert meta["version"] == "1.1.0.1"
    other_app = tmp_path / "otra-app.bin"
    other_app.write_bytes(app_image("1.1.0"))

    async def no_render(voice_id, text):
        raise AssertionError(f"no tiene que generar la muestra de {voice_id}")

    config = T.make_config(tmp_path / "studio", static_dir=REPO / "studio",
                           samples_dir=REPO / "design" / "voz" / "muestras_preset")

    async def go():
        async with T.studio_client(config, voice_renderer=no_render) as client:
            cmd = [NODE, str(CLIENT), str(client.make_url("/")), T.TOKEN, str(dist), str(other_app),
                   "Arreglo del parpadeo"]
            proc = await asyncio.to_thread(subprocess.run, cmd, capture_output=True, text=True,
                                           encoding="utf-8", errors="replace", timeout=120)
            return proc

    proc = asyncio.run(go())
    assert proc.returncode == 0, f"el cliente del Studio falló:\n{proc.stdout}\n{proc.stderr}"
    report = json.loads(proc.stdout.strip().splitlines()[-1])

    # La página reconoce los archivos de la CI por el nombre.
    assert report["classified"] == {"merged": meta["files"]["merged"]["path"], "app": meta["files"]["app"]["path"],
                                    "version_json": "version.json"}
    assert report["version"] == "1.1.0.1"
    # El OTA de xiaozhi-server busca data/bin/<modelo>_<versión>.bin: el nombre que ya trae la app de la CI.
    published = sorted(p.name for p in config.ota_bin_dir.iterdir())
    assert published == [meta["files"]["app"]["path"]] == ["clawdin-amoled-1.75_1.1.0.1.bin"]
    assert (config.ota_bin_dir / published[0]).read_bytes() == (dist / published[0]).read_bytes()
