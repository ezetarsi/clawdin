"""Firmware en Clawdin Studio: subir, listar, servir, validar y elegir la versión del OTA.

Las imágenes son falsas pero con el formato real de ESP-IDF (cabecera de imagen,
esp_app_desc_t y tabla de particiones de xiaozhi), ver clawdin.studio_api.testing.
"""

import asyncio
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import urljoin

import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.studio_api import testing as T  # noqa: E402
from clawdin.studio_api.firmware import (  # noqa: E402
    CHIP_IDS,
    FirmwareError,
    file_contains,
    is_newer_version,
    ota_url_marker,
    parse_app_image,
    parse_version,
    upstream_model_of,
)


def run(coro):
    return asyncio.run(coro)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def upload(client, files, headers=None):
    response = await client.post("/api/firmware/upload", data=T.form_for(files), headers=headers or T.auth())
    return response.status, await response.json()


async def get_json(client, path):
    response = await client.get(path, headers=T.auth())
    assert response.status == 200, path
    return await response.json()


def firmware_dir(tmp_path):
    return tmp_path / "data" / "studio" / "firmware"


def bin_dir(tmp_path):
    return tmp_path / "data" / "bin"


def leftovers(tmp_path):
    staging = firmware_dir(tmp_path) / ".staging"
    return sorted(p.name for p in staging.iterdir()) if staging.is_dir() else []


# --------------------------------------------------------------------------- subir y listar
def test_upload_list_and_download(tmp_path):
    files = T.build("1.2.0", changelog=["Voz nueva", "Arreglo del parpadeo"], commit="abc1234",
                    variant="clawdin-amoled-1.75", run_url="https://github.com/x/y/actions/runs/1")

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, entry = await upload(client, files)
            assert status == 201, entry
            assert entry["version"] == "1.2.0"
            assert entry["date"] == "2026-10-04T12:00:00Z"
            assert entry["changelog"] == "- Voz nueva\n- Arreglo del parpadeo"
            assert entry["size"] == len(files["app"]) and entry["sha256"] == sha(files["app"])
            assert entry["files"]["merged"]["sha256"] == sha(files["merged"])
            assert entry["files"]["merged"]["size"] == len(files["merged"])
            assert entry["is_ota_target"] is False and entry["device_url"] is None
            assert entry["board"] == "clawdin-amoled-1.75" and entry["chip_family"] == "ESP32-S3"
            assert entry["build"] == {"commit": "abc1234", "variant": "clawdin-amoled-1.75",
                                      "run_url": "https://github.com/x/y/actions/runs/1"}
            assert entry["app_info"]["project_name"] == "xiaozhi"
            assert entry["ota_check_url"] == T.OTA_URL

            versions = await get_json(client, "/api/firmware/versions")
            assert versions == [entry]

            # Las rutas públicas llevan una clave que sólo da la API (no se adivinan con el número).
            key = T.file_key(files["app"])
            assert entry["ota_url"] == f"/files/firmware/1.2.0/{key}/app.bin"
            assert entry["manifest_url"] == f"/files/firmware/1.2.0/{key}/manifest.json"

            # El OTA baja la app; ESP Web Tools lee el manifiesto y de ahí la imagen completa.
            response = await client.get(entry["ota_url"])
            assert response.status == 200 and await response.read() == files["app"]
            assert "immutable" in response.headers["Cache-Control"]
            response = await client.get(entry["manifest_url"])
            manifest = await response.json()
            assert manifest["builds"][0]["chipFamily"] == "ESP32-S3"
            part = manifest["builds"][0]["parts"][0]
            assert part["offset"] == 0
            merged_url = urljoin(entry["manifest_url"], part["path"])
            assert merged_url == entry["files"]["merged"]["url"]
            response = await client.get(merged_url)
            assert await response.read() == files["merged"]
            # Sin la clave (o con otra) no hay nada, y version.json (changelog, commits) no es público.
            other_key = "0" * 32 if key != "0" * 32 else "1" * 32
            for path in ("/files/firmware/1.2.0/app.bin", "/files/firmware/1.2.0/manifest.json",
                         f"/files/firmware/1.2.0/{other_key}/app.bin", f"/files/firmware/1.2.0/{key.upper()}/app.bin",
                         f"/files/firmware/1.2.0/{key}/version.json", "/files/firmware/1.2.0/version.json"):
                response = await client.get(path)
                assert response.status == 404, path
            assert leftovers(tmp_path) == []

    run(go())


def test_versions_are_listed_newest_first_by_number(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            for version in ("1.9.0", "1.10.0", "1.2.0", "2.0"):
                assert (await upload(client, T.build(version)))[0] == 201
            versions = await get_json(client, "/api/firmware/versions")
            assert [v["version"] for v in versions] == ["2.0", "1.10.0", "1.9.0", "1.2.0"]

    run(go())


def test_versions_are_never_overwritten(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            first = T.build("1.2.0")
            assert (await upload(client, first))[0] == 201
            other = T.build("1.2.0", changelog="otro")
            other["app"] = T.make_app_image("1.2.0", seed=b"otro build")
            other["merged"] = T.make_merged_image(other["app"])
            status, data = await upload(client, other)
            assert status == 409 and "1.2.0" in data["error"]
            assert (firmware_dir(tmp_path) / "1.2.0" / "app.bin").read_bytes() == first["app"]
            assert leftovers(tmp_path) == []

    run(go())


def test_merged_whose_app_differs_from_the_ota_app_is_rejected(tmp_path):
    """Misma versión, distinto contenido: por ejemplo la imagen completa de la 1.75 con la app de la 1.75c."""
    files = T.build("1.2.0")
    files["merged"] = T.make_merged_image(T.make_app_image("1.2.0", seed=b"otra variante"))

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await upload(client, files)
            assert status == 400 and "no es igual" in data["error"] and "ota_0" in data["error"]
            assert await get_json(client, "/api/firmware/versions") == []
            assert leftovers(tmp_path) == []

    run(go())


def test_a_good_upload_records_that_merged_contains_the_app(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            assert (await upload(client, T.build("1.2.0")))[0] == 201
        meta = json.loads((firmware_dir(tmp_path) / "1.2.0" / "version.json").read_text(encoding="utf-8"))
        assert meta["merged"]["contains_app"] is True and meta["merged"]["app_partition"] == "ota_0"
        assert meta["ota_check_url"] == T.OTA_URL

    run(go())


# --------------------------------------------------------------------------- la URL de OTA del firmware
VENDOR_CLOUD = "https://api.tenclass.net/xiaozhi/ota/"  # la de fábrica de xiaozhi


@pytest.mark.parametrize("name, files, fragment", [
    ("version.json sin ota_url (build de main sin CLAWDIN_OTA_URL)",
     T.build("1.2.0", app_ota_url=VENDOR_CLOUD, ota_url=None), "falta ota_url"),
    ("compilado para la nube de xiaozhi",
     T.build("1.2.0", app_ota_url=VENDOR_CLOUD, ota_url=VENDOR_CLOUD), "api.tenclass.net"),
    ("compilado para otro servidor por http",
     T.build("1.2.0", app_ota_url="http://clawdin.example.com/xiaozhi/ota/",
             ota_url="http://clawdin.example.com/xiaozhi/ota/"), "http://clawdin.example.com/xiaozhi/ota/"),
    ("version.json dice la buena y la app trae otra",
     T.build("1.2.0", app_ota_url=VENDOR_CLOUD), "no tiene adentro"),
    ("la app no trae ninguna", T.build("1.2.0", app_ota_url=None), "no tiene adentro"),
    ("la app trae la buena como prefijo de otra",
     T.build("1.2.0", app_ota_url=T.OTA_URL + "x/"), "no tiene adentro"),
    ("ota_url que no es texto", T.build("1.2.0", ota_url=123), "ota_url"),
])
def test_firmware_that_would_ask_another_server_is_rejected(tmp_path, name, files, fragment):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await upload(client, files)
            assert status == 400, (name, data)
            assert fragment in data["error"], (name, data["error"])
            assert await get_json(client, "/api/firmware/versions") == []
            assert leftovers(tmp_path) == []

    run(go())


def test_without_the_server_ota_url_nothing_can_be_uploaded(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path, expected_ota_url=None)) as client:
            status, data = await upload(client, T.build("1.2.0"))
            assert status == 503 and "CLAWDIN_DOMAIN" in data["error"]
            response = await client.get("/api/firmware/ota-target", headers=T.auth())
            assert (await response.json())["expected_ota_url"] is None
            assert leftovers(tmp_path) == []

    run(go())


def test_a_version_for_another_ota_url_is_never_offered(tmp_path):
    """Si el server cambia de URL de OTA, lo subido para la anterior no se ofrece."""
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            assert (await upload(client, T.build("1.2.0")))[0] == 201
        other = T.make_config(tmp_path, expected_ota_url="https://otro.example.com/xiaozhi/ota/")
        async with T.studio_client(other) as client:
            response = await client.post("/api/firmware/ota-target", json={"version": "1.2.0"}, headers=T.auth())
            assert response.status == 400 and "otro.example.com" in (await response.json())["error"]
            assert published(tmp_path) == []

    run(go())


def test_the_page_can_ask_which_ota_url_is_expected(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            response = await client.get("/api/firmware/ota-target", headers=T.auth())
            assert (await response.json()) == {"version": None, "board": None, "file": None, "device_url": None,
                                               "expected_ota_url": T.OTA_URL}
            assert (await client.get("/api/firmware/ota-target")).status == 401

    run(go())


# --------------------------------------------------------------------------- validación
def _bad(**changes):
    files = T.build("1.2.0")
    files.update(changes)
    return files


BAD_UPLOADS = {
    "app de otra versión (bucle de OTA)": (_bad(app=T.make_app_image("1.1.0")), 400, "PROJECT_VER"),
    "app para ESP32-C3": (_bad(app=T.make_app_image("1.2.0", chip_id=CHIP_IDS["ESP32-C3"])), 400, "ESP32-C3"),
    "bootloader en vez de la app": (_bad(app=T.make_app_image("1.2.0", magic=0)), 400, "esp_app_desc_t"),
    "app que no es imagen": (_bad(app=b"PK\x03\x04" + b"\x00" * 400), 400, "0xE9"),
    "app chiquita": (_bad(app=b"\xe9" * 10), 400, "chica"),
    "merged sin tabla": (_bad(merged=T.make_merged_image(T.make_app_image("1.2.0"), with_table=False)), 400, "0x8000"),
    "merged de otra versión": (_bad(merged=T.make_merged_image(T.make_app_image("1.1.0"))), 400, "mismo build"),
    "merged para ESP32": (_bad(merged=T.make_merged_image(T.make_app_image("1.2.0"), chip_id=0)), 400, "ESP32"),
    "version.json roto": (_bad(version_json=b"{version: 1.2.0"), 400, "JSON"),
    "version.json lista": (_bad(version_json=b"[1, 2]"), 400, "objeto"),
    "versión con sufijo": (_bad(version_json=T.version_json("1.2.0-beta")), 400, "puntos"),
    "versión con v": (_bad(version_json=T.version_json("v1.2.0")), 400, "puntos"),
    "versión de un número": (_bad(version_json=T.version_json("12")), 400, "puntos"),
    "versión con cero adelante": (_bad(version_json=T.version_json("1.02.0")), 400, "puntos"),
    "versión con traversal": (_bad(version_json=T.version_json("../1.2.0")), 400, "puntos"),
    "board inválido": (_bad(version_json=T.version_json("1.2.0", board="Clawdin_1")), 400, "board"),
    "fecha rara": (_bad(version_json=T.version_json("1.2.0", date="ayer")), 400, "fecha"),
    "changelog raro": (_bad(version_json=T.version_json("1.2.0", changelog={"a": 1})), 400, "changelog"),
    "app vacía": (_bad(app=b""), 400, "vacío"),
}


@pytest.mark.parametrize("name", list(BAD_UPLOADS))
def test_bad_uploads_are_rejected_and_leave_nothing(tmp_path, name):
    files, status, fragment = BAD_UPLOADS[name]

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            got, data = await upload(client, files)
            assert got == status, data
            assert fragment in data["error"], data["error"]
            assert await get_json(client, "/api/firmware/versions") == []
            assert leftovers(tmp_path) == []
            assert not (firmware_dir(tmp_path) / "1.2.0").exists()

    run(go())


@pytest.mark.parametrize("fields, fragment", [
    ({"merged", "app"}, "version.json"),
    ({"app", "version_json"}, "merged"),
    ({"merged", "version_json"}, "la app"),
])
def test_missing_parts(tmp_path, fields, fragment):
    files = {key: value for key, value in T.build("1.2.0").items() if key in fields}

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await upload(client, files)
            assert status == 400 and fragment in data["error"] and "Faltan" in data["error"]
            assert leftovers(tmp_path) == []

    run(go())


def test_unknown_or_repeated_fields_are_rejected(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, data = await upload(client, {**T.build("1.2.0"), "extra": b"hola"})
            assert status == 400 and "extra" in data["error"]
            from aiohttp import FormData

            form = FormData()
            files = T.build("1.2.0")
            for name in ("merged", "app", "app", "version_json"):
                form.add_field(name, files.get(name, files["app"]), filename=f"{name}.bin")
            response = await client.post("/api/firmware/upload", data=form, headers=T.auth())
            assert response.status == 400 and "dos veces" in (await response.json())["error"]
            assert leftovers(tmp_path) == []

    run(go())


def test_field_aliases_are_accepted(tmp_path):
    files = T.build("1.2.0")
    renamed = {"merged_bin": files["merged"], "app_bin": files["app"], "version": files["version_json"]}

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            assert (await upload(client, renamed))[0] == 201

    run(go())


def test_size_limits(tmp_path):
    config = T.make_config(tmp_path, max_app_bytes=16 * 1024, max_merged_bytes=256 * 1024)

    async def go():
        async with T.studio_client(config) as client:
            big_app = T.make_app_image("1.2.0", size=64 * 1024)
            files = {"merged": T.make_merged_image(big_app), "app": big_app, "version_json": T.version_json("1.2.0")}
            status, data = await upload(client, files)
            assert status == 413 and "la app" in data["error"]

            # Content-Length más grande que todo lo permitido: se corta antes de leer.
            response = await client.post("/api/firmware/upload", data=b"x" * (600 * 1024),
                                         headers={**T.auth(), "Content-Type": "multipart/form-data; boundary=zz"})
            assert response.status == 413

            response = await client.post("/api/firmware/upload", json={"version": "1.2.0"}, headers=T.auth())
            assert response.status == 415
            assert leftovers(tmp_path) == []
            assert await get_json(client, "/api/firmware/versions") == []

    run(go())


def test_real_sized_images_stream_past_the_json_body_limit(tmp_path):
    """Un build de verdad pesa varios MB: la subida va por streaming, no por el límite de 1 MB del JSON."""
    app = T.make_app_image("2.5.1.7", size=2_600_000)
    files = {"merged": T.make_merged_image(app), "app": app, "version_json": T.version_json("2.5.1.7")}
    assert len(files["merged"]) > 2_700_000

    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, entry = await upload(client, files)
            assert status == 201, entry
            assert entry["files"]["merged"]["sha256"] == sha(files["merged"])
            response = await client.get(entry["files"]["merged"]["url"])
            assert await response.read() == files["merged"]
        meta = json.loads((firmware_dir(tmp_path) / "2.5.1.7" / "version.json").read_text(encoding="utf-8"))
        assert meta["merged"]["contains_app"] is True

    run(go())


def test_upload_with_wrong_token_writes_nothing(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            status, _ = await upload(client, T.build("1.2.0"), headers={"Authorization": "Bearer nop"})
            assert status == 401
            assert leftovers(tmp_path) == []
            assert sorted(p.name for p in firmware_dir(tmp_path).iterdir()) == []

    run(go())


# --------------------------------------------------------------------------- OTA
def published(tmp_path):
    folder = bin_dir(tmp_path)
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def test_ota_target_publishes_only_the_chosen_version(tmp_path):
    builds = {version: T.build(version) for version in ("1.1.0", "1.2.0")}

    async def go():
        bin_dir(tmp_path).mkdir(parents=True)
        (bin_dir(tmp_path) / "otro-modelo_9.9.9.bin").write_bytes(b"ajeno")
        (bin_dir(tmp_path) / "notas.txt").write_text("ajeno")
        (bin_dir(tmp_path) / "clawdin-amoled-1.75_0.9.0.bin").write_bytes(b"viejo, puesto a mano")
        async with T.studio_client(T.make_config(tmp_path)) as client:
            for files in builds.values():
                assert (await upload(client, files))[0] == 201
            response = await client.get("/api/firmware/ota-target", headers=T.auth())
            assert (await response.json())["version"] is None

            response = await client.post("/api/firmware/ota-target", json={"version": "1.1.0"}, headers=T.auth())
            target = await response.json()
            assert response.status == 200, target
            assert target["file"] == "clawdin-amoled-1.75_1.1.0.bin"
            assert target["device_url"] == "https://clawdin.example.com/xiaozhi/ota/download/clawdin-amoled-1.75_1.1.0.bin"
            assert published(tmp_path) == ["clawdin-amoled-1.75_1.1.0.bin", "notas.txt", "otro-modelo_9.9.9.bin"]
            assert (bin_dir(tmp_path) / target["file"]).read_bytes() == builds["1.1.0"]["app"]

            versions = {v["version"]: v for v in await get_json(client, "/api/firmware/versions")}
            assert versions["1.1.0"]["is_ota_target"] and not versions["1.2.0"]["is_ota_target"]
            assert versions["1.1.0"]["device_url"] == target["device_url"]

            # Cambiar de versión: queda sólo la nueva (con el mismo frontend que manda board).
            response = await client.post("/api/firmware/ota-target",
                                         json={"version": "1.2.0", "board": "clawdin-amoled-1.75"}, headers=T.auth())
            assert response.status == 200
            assert published(tmp_path) == ["clawdin-amoled-1.75_1.2.0.bin", "notas.txt", "otro-modelo_9.9.9.bin"]
            assert sha((bin_dir(tmp_path) / "clawdin-amoled-1.75_1.2.0.bin").read_bytes()) == sha(builds["1.2.0"]["app"])
            assert not [p for p in bin_dir(tmp_path).iterdir() if p.name.endswith(".tmp")]

            # Volver a una anterior también se puede (el aparato sólo la baja si es más nueva que la suya).
            response = await client.post("/api/firmware/ota-target", json={"version": "1.1.0"}, headers=T.auth())
            assert response.status == 200
            assert "clawdin-amoled-1.75_1.1.0.bin" in published(tmp_path)

            # null: no se ofrece ninguna.
            response = await client.post("/api/firmware/ota-target", json={"version": None}, headers=T.auth())
            assert response.status == 200 and (await response.json())["version"] is None
            assert published(tmp_path) == ["notas.txt", "otro-modelo_9.9.9.bin"]
            versions = await get_json(client, "/api/firmware/versions")
            assert not any(v["is_ota_target"] for v in versions)

    run(go())


@pytest.mark.parametrize("body, status", [
    ({"version": "3.0.0"}, 404),
    ({"version": "1.2"}, 404),
    ({"version": "../1.2.0"}, 400),
    ({"version": 120}, 400),
    ({"version": "1.2.0", "board": "otra-placa"}, 400),
    ({"version": "1.2.0", "force": 1}, 400),
    ({}, 400),  # para dejar de ofrecer hay que decirlo: {"version": null}
    ({"version": ""}, 400),
    ({"version": None}, 200),
])
def test_ota_target_validation(tmp_path, body, status):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            await upload(client, T.build("1.2.0"))
            response = await client.post("/api/firmware/ota-target", json=body, headers=T.auth())
            assert response.status == status, await response.text()
            assert published(tmp_path) == []

    run(go())


def test_ota_target_refuses_a_tampered_app(tmp_path):
    async def go():
        async with T.studio_client(T.make_config(tmp_path)) as client:
            await upload(client, T.build("1.2.0"))
            app_file = firmware_dir(tmp_path) / "1.2.0" / "app.bin"
            app_file.write_bytes(app_file.read_bytes()[:-1] + b"!")
            response = await client.post("/api/firmware/ota-target", json={"version": "1.2.0"}, headers=T.auth())
            assert response.status == 500 and "sha256" in (await response.json())["error"]
            assert published(tmp_path) == []

    run(go())


def test_startup_restores_the_published_binary(tmp_path):
    async def go():
        files = T.build("1.2.0")
        async with T.studio_client(T.make_config(tmp_path)) as client:
            await upload(client, files)
            await client.post("/api/firmware/ota-target", json={"version": "1.2.0"}, headers=T.auth())
        (bin_dir(tmp_path) / "clawdin-amoled-1.75_1.2.0.bin").unlink()
        (firmware_dir(tmp_path) / ".staging" / "abandonada").mkdir(parents=True)
        async with T.studio_client(T.make_config(tmp_path)):
            assert (bin_dir(tmp_path) / "clawdin-amoled-1.75_1.2.0.bin").read_bytes() == files["app"]
            assert leftovers(tmp_path) == []

    run(go())


# --------------------------------------------------------------------------- reglas sueltas
@pytest.mark.parametrize("current, offered, expected", [
    ("1.0.0", "1.1.0", True), ("1.1.0", "1.1.0", False), ("1.2.0", "1.1.9", False),
    ("1.1", "1.1.0", True), ("1.1.0", "1.1", False), ("2.5.1", "10.0.0", True),
    ("1.0.0", "1.1.0-beta", False), ("raro", "1.0.0", False), ("1.0.0", "", False),
])
def test_device_version_comparison_matches_ota_cc(current, offered, expected):
    assert is_newer_version(current, offered) is expected


def test_file_contains_finds_text_across_chunk_borders(tmp_path):
    marker = ota_url_marker(T.OTA_URL)
    assert marker == T.OTA_URL.encode() + b"\x00"
    path = tmp_path / "app.bin"
    for start in (0, 1000, 1024 - 5, 1024 - len(marker), 3 * 1024 - 1, 4096 - len(marker)):
        data = bytearray(b"\xaa" * 4096)
        data[start:start + len(marker)] = marker
        path.write_bytes(bytes(data))
        assert file_contains(path, marker, chunk_size=1024), start
    path.write_bytes(b"\xaa" * 100 + T.OTA_URL.encode() + b"x\x00")  # sin el cero justo después: es otra URL
    assert not file_contains(path, marker, chunk_size=16)


def test_upstream_file_naming():
    assert upstream_model_of("clawdin-amoled-1.75_1.2.0.bin") == "clawdin-amoled-1.75"
    assert upstream_model_of("otro_modelo_1.0.bin") == "otro_modelo"
    assert upstream_model_of("a_1_2.0.bin") == "a"  # la versión empieza en el primer "_<dígito>"
    assert upstream_model_of("notas.txt") is None
    with pytest.raises(FirmwareError):
        parse_version("1.2.0.0.0")
    assert parse_version("2.5.1.3") == (2, 5, 1, 3)
    assert parse_app_image(T.make_app_image("2.5.1.3")[:288]).version == "2.5.1.3"
