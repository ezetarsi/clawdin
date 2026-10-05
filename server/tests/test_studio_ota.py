"""Studio + el OTA real de xiaozhi-server: lo que ve el aparato al buscar actualizaciones.

Se sube firmware por la API del Studio, se elige la versión del OTA y el
``OTAHandler`` de verdad (``core/api/ota_handler.py`` de third_party, con la
config que sale de ``server/config.example.yaml``) contesta el mismo POST que
manda ``Ota::CheckVersion`` en ``main/ota.cc`` de xiaozhi-esp32. Después se baja
el binario por ``/xiaozhi/ota/download/`` como ``Ota::Upgrade`` y se aplica la
misma comparación de versiones que el aparato.

Del server sólo se reemplazan el logger y ``core.utils.util`` (que necesita
opuslib, pydub y requests): ``get_vision_url`` es el código real, extraído del
archivo; ``get_local_ip`` devuelve 127.0.0.1 en lugar de abrir un socket.
"""

import ast
import asyncio
import hashlib
import importlib
import json
import sys
import types
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from xiaozhi_env import SERVER_DIR, XIAOZHI_DIR, have_xiaozhi, xiaozhi_modules  # noqa: E402

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.deploy import render_config  # noqa: E402
from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.config import StudioConfig  # noqa: E402
from clawdin.studio_api.firmware import is_newer_version, parse_app_image  # noqa: E402

pytestmark = pytest.mark.skipif(not have_xiaozhi(), reason="no está el código de xiaozhi-server en third_party")

ENV = {
    "CLAWDIN_DOMAIN": "clawdin.example.com",
    "CLAWDIN_AUTH_KEY": "0123456789abcdef0123456789abcdef",
    "ANTHROPIC_API_KEY": "sk-ant-api03-prueba",
    "GROQ_API_KEY": "gsk_prueba",
}
MAC = "aa:bb:cc:dd:ee:ff"
BOARD = "clawdin-amoled-1.75"


def real_get_vision_url():
    """``get_vision_url`` tal cual está en core/utils/util.py (sin importar el módulo entero)."""
    path = XIAOZHI_DIR / "core" / "utils" / "util.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "get_vision_url")
    namespace = {"get_local_ip": lambda: "127.0.0.1"}
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace["get_vision_url"]


def clawdin_server_config():
    """La config que el server lee: config.yaml de fábrica + nuestra plantilla renderizada."""
    template = (SERVER_DIR / "config.example.yaml").read_text(encoding="utf-8")
    rendered = render_config.render(template, ENV)
    assert not rendered.errors, rendered.errors
    base = render_config.yaml.safe_load((XIAOZHI_DIR / "config.yaml").read_text(encoding="utf-8"))
    config = render_config.merge_configs(base, rendered.config)
    config["firmware_cache_ttl"] = 0  # que mire data/bin en cada pedido (el default es 30 s)
    return config


@pytest.fixture
def ota_module(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # OTAHandler usa <cwd>/data/bin, como en /opt/xiaozhi-esp32-server
    with xiaozhi_modules():
        sys.modules["core.utils.util"] = types.ModuleType("core.utils.util")
        sys.modules["core.utils.util"].get_local_ip = lambda: "127.0.0.1"
        sys.modules["core.utils.util"].get_vision_url = real_get_vision_url()
        yield importlib.import_module("core.api.ota_handler")


def system_info(version: str, board: str = BOARD) -> dict:
    """Lo que arma Board::GetSystemInfoJson (main/boards/common/board.cc y wifi_board.cc)."""
    return {
        "version": 2, "language": "es-ES", "flash_size": 16777216, "minimum_free_heap_size": "180000",
        "mac_address": MAC, "uuid": "6f1c2a40-0000-4000-8000-000000000001", "chip_model_name": "esp32s3",
        "chip_info": {"model": 9, "cores": 2, "revision": 2, "features": 18},
        "application": {"name": "xiaozhi", "version": version, "compile_time": "Oct  4 2026T12:00:00Z",
                        "idf_version": "v6.1", "elf_sha256": "00" * 32},
        "partition_table": [{"label": "ota_0", "type": 0, "subtype": 16, "address": 131072, "size": 4128768}],
        "ota": {"label": "ota_0"},
        "display": {"monochrome": False, "width": 466, "height": 466},
        "board": {"type": board, "name": board, "manufacturer": "", "ssid": "casa", "rssi": -48,
                  "channel": 6, "ip": "192.168.1.50", "mac": MAC},
    }


async def check_version(ota_client, version: str, board: str = BOARD) -> dict:
    """El POST de Ota::CheckVersion, con sus encabezados (Ota::SetupHttp)."""
    headers = {
        "Activation-Version": "1", "Device-Id": MAC, "Client-Id": "6f1c2a40-0000-4000-8000-000000000001",
        "User-Agent": f"{board}/{version}", "Accept-Language": "es-ES", "Content-Type": "application/json",
    }
    response = await ota_client.post("/xiaozhi/ota/", data=json.dumps(system_info(version, board)), headers=headers)
    assert response.status == 200
    return json.loads(await response.text())


def device_would_upgrade(current: str, reply: dict) -> bool:
    """Lo que decide Ota::CheckVersion con la respuesta (sin el campo force, que el server no manda)."""
    firmware = reply.get("firmware") or {}
    if not isinstance(firmware.get("version"), str) or not isinstance(firmware.get("url"), str):
        return False
    return is_newer_version(current, firmware["version"]) and bool(firmware["url"])


# handle_download de upstream devuelve (en vez de lanzar) el 404: aiohttp avisa que está deprecado.
@pytest.mark.filterwarnings("ignore:returning HTTPException object is deprecated:DeprecationWarning")
def test_device_ota_check_offers_the_version_chosen_in_the_studio(tmp_path, ota_module):
    (tmp_path / "static").mkdir()
    studio_config = StudioConfig.from_env({
        **ENV, "STUDIO_TOKEN": T.TOKEN, "STUDIO_DATA_DIR": str(tmp_path / "data" / "studio"),
        "STUDIO_STATIC_DIR": str(tmp_path / "static"), "STUDIO_TRUSTED_PROXIES": "none",
    })
    assert studio_config.ota_bin_dir == (tmp_path / "data" / "bin").resolve()
    builds = {version: T.build(version) for version in ("1.1.0", "1.2.0")}

    # Las rutas de OTA de core/http_server.py (SimpleHttpServer.start), sin el server entero.
    handler = ota_module.OTAHandler(clawdin_server_config())
    ota_app = web.Application()
    ota_app.add_routes([
        web.get("/xiaozhi/ota/", handler.handle_get),
        web.post("/xiaozhi/ota/", handler.handle_post),
        web.get("/xiaozhi/ota/download/{filename}", handler.handle_download),
    ])

    async def go():
        async with T.studio_client(studio_config) as studio, TestClient(TestServer(ota_app)) as ota:
            for files in builds.values():
                response = await studio.post("/api/firmware/upload", data=T.form_for(files), headers=T.auth())
                assert response.status == 201
            listed = {v["version"]: v for v in await (await studio.get("/api/firmware/versions", headers=T.auth())).json()}

            # Sin versión elegida, el server no ofrece nada aunque haya firmware subido.
            reply = await check_version(ota, "1.0.0")
            assert reply["firmware"] == {"version": "1.0.0", "url": ""}
            assert not device_would_upgrade("1.0.0", reply)

            # Se elige la 1.1.0 (aunque la 1.2.0 sea más nueva): el aparato recibe la 1.1.0.
            response = await studio.post("/api/firmware/ota-target", json={"version": "1.1.0"}, headers=T.auth())
            target = await response.json()
            reply = await check_version(ota, "1.0.0")
            assert reply["firmware"]["version"] == "1.1.0"
            url = reply["firmware"]["url"]
            assert url == "https://clawdin.example.com/xiaozhi/ota/download/clawdin-amoled-1.75_1.1.0.bin"
            assert url == target["device_url"]  # lo que muestra el Studio es lo que recibe el aparato
            assert device_would_upgrade("1.0.0", reply)
            # El resto de la respuesta sigue igual: websocket con token y la hora argentina.
            assert reply["websocket"]["url"] == "wss://clawdin.example.com/xiaozhi/v1/" and reply["websocket"]["token"]
            assert reply["server_time"]["timezone_offset"] == -180

            # Ota::Upgrade: GET a esa URL (Caddy la pasa tal cual al puerto 8003).
            response = await ota.get(urlsplit(url).path)
            assert response.status == 200
            image = await response.read()
            assert hashlib.sha256(image).hexdigest() == listed["1.1.0"]["sha256"]
            assert parse_app_image(image[:288]).version == "1.1.0"  # lo que lee esp_app_desc_t al bajar

            # Se cambia a la 1.2.0: el próximo chequeo ya la ofrece.
            await studio.post("/api/firmware/ota-target", json={"version": "1.2.0"}, headers=T.auth())
            reply = await check_version(ota, "1.1.0")
            assert reply["firmware"]["version"] == "1.2.0" and device_would_upgrade("1.1.0", reply)
            response = await ota.get(urlsplit(reply["firmware"]["url"]).path)
            assert hashlib.sha256(await response.read()).hexdigest() == listed["1.2.0"]["sha256"]
            assert (await ota.get("/xiaozhi/ota/download/clawdin-amoled-1.75_1.1.0.bin")).status == 404

            # Ya actualizado: no hay nada que bajar.
            reply = await check_version(ota, "1.2.0")
            assert reply["firmware"]["url"] == "" and not device_would_upgrade("1.2.0", reply)
            # Otra placa no recibe el firmware de Clawdin.
            reply = await check_version(ota, "1.0.0", board="waveshare-esp32-s3-touch-amoled-1.75")
            assert reply["firmware"]["url"] == ""

            # Volver a una versión anterior: el server sólo ofrece versiones más nuevas que la del aparato.
            await studio.post("/api/firmware/ota-target", json={"version": "1.1.0"}, headers=T.auth())
            reply = await check_version(ota, "1.2.0")
            assert reply["firmware"]["url"] == "" and not device_would_upgrade("1.2.0", reply)

            # Sin versión elegida, otra vez nada.
            await studio.post("/api/firmware/ota-target", json={"version": None}, headers=T.auth())
            reply = await check_version(ota, "1.0.0")
            assert reply["firmware"]["url"] == ""

    asyncio.run(go())
