"""tools/ci/release_meta.py: versiones, changelog y paquete del firmware."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

import release_meta as rm
from conftest import REPO


# ------------------------------------------------------------ repo de prueba


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def commit(repo: Path, path: str, text: str, message: str) -> str:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    git(repo, "add", path)
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(isolated_git) -> Path:
    path = isolated_git / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    commit(path, "README.md", "hola\n", "Primer commit")
    return path


# ----------------------------------------------------------------- versiones


@pytest.mark.parametrize("tag, expected", [
    ("v0.2.0", "0.2.0"),
    ("v1.0.0", "1.0.0"),
    ("v10.20.30", "10.20.30"),
    ("v99999.0.99999", "99999.0.99999"),
])
def test_valid_tags(tag, expected):
    assert rm.version_from_tag(tag) == expected


@pytest.mark.parametrize("tag", [
    "1.0.0", "v1.0-rc1", "v1.0.0-beta", "v01.2.0", "v1..2", "v", "vX", "v1.2.", "V1.2.3",
    "v1",          # un solo número: el Studio pide de 2 a 4
    "v1.0",        # dos: las de main serían 1.0.N y la v1.0.1 quedaría más vieja que 1.0.5
    "v1.2.3.4",    # cuatro: no quedaría lugar para las compilaciones de main (X.Y.Z.N)
    "v100000.0.0", # más de 5 cifras
])
def test_invalid_tags(tag):
    assert rm.version_from_tag(tag) is None


def test_main_builds_stay_between_two_releases(repo):
    """v1.0.0 → main 1.0.0.N → v1.0.1 tiene que ser más nueva para el aparato."""
    git(repo, "tag", "v1.0.0")
    for n in range(5):
        commit(repo, "firmware/a.cc", f"{n}\n", f"Firmware {n}")
    dev = rm.compute_version("branch", "main", repo)["version"]
    assert dev == "1.0.0.5"
    git(repo, "tag", "v1.0.1")
    release = rm.compute_version("tag", "v1.0.1", repo)["version"]
    assert rm.is_newer(dev, "1.0.0") and rm.is_newer(release, dev) and not rm.is_newer(dev, release)
    # Con dos números no pasaba: 1.0.1 < 1.0.5 (por eso v1.0 ya no es un tag válido).
    assert not rm.is_newer("1.0.1", "1.0.5")
    with pytest.raises(rm.CiError, match="vX.Y.Z"):
        git(repo, "tag", "v1.1")
        rm.compute_version("tag", "v1.1", repo)


@pytest.mark.parametrize("candidate, current, newer", [
    ("0.2.0", "0.1.0", True),
    ("0.1.0.5", "0.1.0", True),   # una compilación de main después del tag
    ("0.1.1", "0.1.0.5", True),   # el tag siguiente le gana
    ("0.1.0", "0.1.0.5", False),
    ("0.1.0", "0.1.0", False),
    ("1.0", "0.9.9", True),
    ("2.5.1", "0.2.0", True),     # por eso PROJECT_VER tiene que ser el de Clawdin
])
def test_is_newer_matches_the_firmware(candidate, current, newer):
    assert rm.is_newer(candidate, current) is newer


def test_without_tags_counts_commits(repo):
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    result = rm.compute_version("branch", "main", repo)
    assert result["version"] == "0.0.0.2"
    assert result["release"] is False and result["tag"] is None and result["previous_tag"] is None
    assert result["commit"] == git(repo, "rev-parse", "HEAD")
    assert result["ref"] == "main"


def test_commits_after_a_tag(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    commit(repo, "server/b.py", "1\n", "Server 1")
    result = rm.compute_version("branch", "main", repo)
    assert result["version"] == "0.1.0.2"
    assert result["previous_tag"] == "v0.1.0"
    assert rm.is_newer(result["version"], "0.1.0")


def test_branch_build_of_a_tagged_commit_uses_the_tag(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    git(repo, "tag", "-a", "v0.2.0", "-m", "anotado")
    result = rm.compute_version("branch", "main", repo)
    assert result["version"] == "0.2.0"
    assert result["release"] is False
    assert result["previous_tag"] == "v0.1.0"


def test_tag_build(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    git(repo, "tag", "v0.2.0")
    result = rm.compute_version("tag", "v0.2.0", repo)
    assert result == {
        "version": "0.2.0",
        "tag": "v0.2.0",
        "release": True,
        "previous_tag": "v0.1.0",
        "commit": git(repo, "rev-parse", "HEAD"),
        "ref": "v0.2.0",
    }


def test_invalid_tags_are_ignored_as_base(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    git(repo, "tag", "v0.2.0-rc1")
    commit(repo, "firmware/a.cc", "2\n", "Firmware 2")
    assert rm.compute_version("branch", "main", repo)["version"] == "0.1.0.2"


def test_nearest_tag_wins(repo):
    git(repo, "tag", "v0.9.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    git(repo, "tag", "v0.3.0")  # más cerca aunque sea menor
    commit(repo, "firmware/a.cc", "2\n", "Firmware 2")
    assert rm.compute_version("branch", "main", repo)["version"] == "0.3.0.1"


def test_tag_build_rejects_bad_names(repo):
    git(repo, "tag", "v1.0-rc1")
    with pytest.raises(rm.CiError, match="no es una versión válida"):
        rm.compute_version("tag", "v1.0-rc1", repo)


def test_tag_build_needs_the_tag_on_head(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    with pytest.raises(rm.CiError, match="no apunta a HEAD"):
        rm.compute_version("tag", "v0.1.0", repo)


def test_lower_release_warns(repo, capsys):
    git(repo, "tag", "v0.5.0")
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    git(repo, "tag", "v0.4.0")
    assert rm.compute_version("tag", "v0.4.0", repo)["version"] == "0.4.0"
    assert "no es más nueva que v0.5.0" in capsys.readouterr().err


def test_shallow_clone_is_rejected(repo, isolated_git):
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    shallow = isolated_git / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", repo.resolve().as_uri(), str(shallow)], check=True)
    with pytest.raises(rm.CiError, match="superficial"):
        rm.compute_version("branch", "main", shallow)


def test_changelog_only_firmware_and_no_merges(repo):
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "Cambia la cara")
    commit(repo, "server/b.py", "1\n", "Cambia el server")
    commit(repo, "tools/ci/x.sh", "1\n", "Cambia la CI")
    git(repo, "checkout", "-q", "-b", "rama")
    commit(repo, "firmware/c.cc", "1\n", "Rama: firmware")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "rama", "-m", "Merge de la rama")
    head = git(repo, "rev-parse", "HEAD")
    subjects = [c["subject"] for c in rm.changelog(head, "v0.1.0", repo)]
    assert subjects == ["Rama: firmware", "Cambia la CI", "Cambia la cara"]
    entry = rm.changelog(head, "v0.1.0", repo)[0]
    assert len(entry["sha"]) == 7 and len(entry["date"]) == 10


def test_changelog_without_previous_tag(repo):
    commit(repo, "firmware/a.cc", "1\n", "Firmware 1")
    head = git(repo, "rev-parse", "HEAD")
    assert [c["subject"] for c in rm.changelog(head, None, repo)] == ["Firmware 1"]


def test_github_outputs(tmp_path):
    out = tmp_path / "out.txt"
    rm.write_outputs(str(out), {"version": "0.1.0", "tag": None, "release": True})
    assert out.read_text(encoding="utf-8") == "version=0.1.0\ntag=\nrelease=true\n"
    with pytest.raises(rm.CiError):
        rm.write_outputs(str(out), {"x": "a\nb"})


def test_cli_version(repo, tmp_path, monkeypatch, capsys):
    git(repo, "tag", "v0.3.0")
    out = tmp_path / "gh.txt"
    assert rm.main(["version", "--repo", str(repo), "--github-output", str(out)]) == 0
    assert "version=0.3.0" in out.read_text(encoding="utf-8")
    assert json.loads(capsys.readouterr().out)["version"] == "0.3.0"
    assert rm.main(["version", "--repo", str(repo), "--ref-type", "tag", "--ref-name", "v3-beta"]) == 1


def test_this_repo_has_a_valid_version():
    shallow = subprocess.run(["git", "rev-parse", "--is-shallow-repository"], cwd=REPO,
                             capture_output=True, text=True).stdout.strip()
    if shallow != "false":
        pytest.skip("el checkout es superficial o no es git")
    version = rm.compute_version("branch", "", REPO)["version"]
    assert rm.check_version(version) == version


# ------------------------------------------------------------------- paquete

PART_TABLE = 0x8000
APP_OFFSET = 0x20000
OTA_URL = "https://clawdin.example.com/xiaozhi/ota/"


def app_image(version: str, size: int = 4096, ota_url: str | None = OTA_URL) -> bytes:
    """Una app sintética con esp_app_desc_t y CONFIG_OTA_URL como texto terminado en cero."""
    data = bytearray(size)
    data[0] = rm.ESP_IMAGE_MAGIC
    data[12:14] = (9).to_bytes(2, "little")  # chip_id: ESP32-S3
    base = rm.APP_DESC_OFFSET
    struct.pack_into("<I", data, base, rm.APP_DESC_MAGIC)
    data[base + 16:base + 16 + len(version)] = version.encode()
    data[base + 48:base + 55] = b"xiaozhi"
    data[base + 112:base + 116] = b"v6.1"
    for i in range(base + 176, size):
        data[i] = i % 251
    if ota_url is not None:
        marker = b"\0" + ota_url.encode() + b"\0"
        data[512:512 + len(marker)] = marker
    return bytes(data)


def signed_app_image(version: str, ota_url: str = OTA_URL, *, corrupt_digest: bool = False) -> bytes:
    """Una app con la forma de una firmada por espsecure (secure boot v2, RSA): un segmento,
    checksum, SHA-256 agregado, relleno hasta 4 KB y el sector de firma."""
    payload = bytearray(app_image(version, size=5000, ota_url=ota_url)[rm.APP_DESC_OFFSET:])
    header = bytearray(24)
    header[0], header[1] = rm.ESP_IMAGE_MAGIC, 1
    header[12:14] = (9).to_bytes(2, "little")
    header[23] = 1  # hash_appended
    image = bytearray(header + struct.pack("<II", 0x3C000020, len(payload)) + payload)
    image += b"\0" * (((len(image) + 16) & ~15) - len(image))  # checksum en el último byte
    image += hashlib.sha256(bytes(image)).digest()
    assert rm.image_length(bytes(image)) == len(image)
    image += b"\xff" * (-len(image) % rm.SIG_SECTOR_ALIGN)
    block = bytearray(rm.SIG_BLOCK_SIZE)
    block[0], block[1] = rm.SIG_BLOCK_MAGIC, 0x02
    block[4:36] = hashlib.sha256(bytes(image)).digest()
    block[36:36 + 776] = bytes(range(256)) * 3 + bytes(8)  # la clave pública (de mentira)
    if corrupt_digest:
        block[4] ^= 0xFF
    return bytes(image + block + b"\xff" * (rm.SIG_SECTOR_ALIGN - rm.SIG_BLOCK_SIZE))


def partition(ptype: int, subtype: int, offset: int, size: int, label: bytes) -> bytes:
    return rm.PARTITION_MAGIC + bytes([ptype, subtype]) + struct.pack("<II", offset, size) + label.ljust(16, b"\0") + b"\0" * 4


def full_image(app: bytes, chip: int = 9) -> bytes:
    data = bytearray(b"\xff" * (APP_OFFSET + len(app)))
    data[0:24] = bytes(24)  # cabecera del bootloader
    data[0] = rm.ESP_IMAGE_MAGIC
    data[12:14] = chip.to_bytes(2, "little")
    table = (partition(1, 2, 0x9000, 0x4000, b"nvs") + partition(1, 0, 0xD000, 0x2000, b"otadata")
             + partition(0, 0x10, APP_OFFSET, 0x3F0000, b"ota_0") + partition(0, 0x11, 0x410000, 0x3F0000, b"ota_1"))
    data[PART_TABLE:PART_TABLE + len(table)] = table
    data[APP_OFFSET:APP_OFFSET + len(app)] = app
    return bytes(data)


def fake_tree(root: Path, version: str, app_version: str | None = None, ota_url: str = OTA_URL,
              full: bytes | None = None, app: bytes | None = None, signed: bool = False) -> Path:
    """Lo que deja build_in_idf.sh: las dos placas de Clawdin como las arma el instalador."""
    tree = root / "xiaozhi"
    for variant in rm.VARIANTS:
        board = tree / "main" / "boards" / variant
        board.mkdir(parents=True)
        shutil.copyfile(REPO / "firmware" / "clawdin" / "boards" / variant / "config.json", board / "config.json")
    build = tree / "build"
    build.mkdir()
    app = app if app is not None else app_image(app_version or version, ota_url=ota_url)
    (build / "xiaozhi.bin").write_bytes(app)
    (build / "merged-binary.bin").write_bytes(full if full is not None else full_image(app))
    (build / "project_description.json").write_text(json.dumps({
        "project_name": "xiaozhi", "project_version": version, "target": "esp32s3", "app_bin": "xiaozhi.bin",
    }), encoding="utf-8")
    lines = ["CONFIG_PARTITION_TABLE_OFFSET=0x8000", f'CONFIG_OTA_URL="{ota_url}"']
    if signed:
        lines += ["CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y", "CONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y"]
    (tree / "sdkconfig").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tree


NOW = datetime(2026, 10, 4, 23, 30, 5, tzinfo=timezone.utc)


def test_package(repo, isolated_git):
    git(repo, "tag", "v0.1.0")
    face_sha = commit(repo, "firmware/a.cc", "1\n", "La cara parpadea mejor")
    commit(repo, "server/a.py", "1\n", "Algo del server")
    git(repo, "tag", "v0.2.0")
    tree = fake_tree(isolated_git, "0.2.0")
    out = isolated_git / "dist"
    environ = {"GITHUB_RUN_ID": "42", "GITHUB_SERVER_URL": "https://github.com",
               "GITHUB_REPOSITORY": "ezetarsi/clawdin", "GITHUB_WORKFLOW": "Firmware"}
    meta = rm.package(tree, "clawdin-amoled-1.75", out, "tag", "v0.2.0", "es-ES",
                      "https://clawdin.example.com/xiaozhi/ota/", "v6.1", "0d576d3d4c049c6f55eaf879725dc23e516511b4",
                      repo, now=NOW, environ=environ)

    merged_name = "clawdin-amoled-1.75-merged-0.2.0.bin"
    app_name = "clawdin-amoled-1.75_0.2.0.bin"
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [merged_name, app_name, "manifest.json", "version.json", "CHANGELOG.md", "SHA256SUMS"])
    assert (out / app_name).read_bytes() == (tree / "build" / "xiaozhi.bin").read_bytes()
    assert (out / merged_name).read_bytes() == (tree / "build" / "merged-binary.bin").read_bytes()

    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        "name": "Clawdin",
        "version": "0.2.0",
        "new_install_prompt_erase": True,
        "new_install_improv_wait_time": 0,
        "builds": [{"chipFamily": "ESP32-S3", "parts": [{"path": merged_name, "offset": 0}]}],
    }

    version = json.loads((out / "version.json").read_text(encoding="utf-8"))
    head = git(repo, "rev-parse", "HEAD")
    assert version == meta
    assert version["version"] == "0.2.0" and version["tag"] == "v0.2.0" and version["release"] is True
    assert version["previous_tag"] == "v0.1.0" and version["ref"] == "v0.2.0"
    assert version["commit"] == head
    assert version["date"] == "2026-10-04T23:30:05Z"
    assert version["board"] == "clawdin-amoled-1.75" and version["variant"] == "clawdin-amoled-1.75"
    assert version["chip"] == "esp32s3" and version["language"] == "es-ES"
    assert version["idf_version"] == "v6.1"  # sale de esp_app_desc_t
    assert version["xiaozhi_commit"] == "0d576d3d4c049c6f55eaf879725dc23e516511b4"
    assert version["ota_url"] == "https://clawdin.example.com/xiaozhi/ota/"
    assert version["signed"] is False
    assert version["changelog"] == [f"La cara parpadea mejor ({face_sha[:7]})"]
    assert [c["subject"] for c in version["commits"]] == ["La cara parpadea mejor"]
    assert version["run_id"] == "42" and version["workflow"] == "Firmware"
    assert version["run_url"] == "https://github.com/ezetarsi/clawdin/actions/runs/42"
    files = version["files"]
    assert files["merged"]["path"] == merged_name and files["merged"]["offset"] == 0
    assert files["app"]["path"] == app_name and files["app"]["flash_offset"] == APP_OFFSET
    assert files["merged"]["sha256"] == hashlib.sha256((out / merged_name).read_bytes()).hexdigest()
    assert files["app"]["size"] == (out / app_name).stat().st_size

    notes = (out / "CHANGELOG.md").read_text(encoding="utf-8")
    assert notes.startswith("# Clawdin 0.2.0")
    assert "desde v0.1.0" in notes and "La cara parpadea mejor" in notes and "Algo del server" not in notes
    sums = (out / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    assert f"{files['app']['sha256']}  {app_name}" in sums


def test_package_names_match_xiaozhi_server_ota(repo, isolated_git):
    """xiaozhi-server busca en data/bin archivos {modelo}_{versión}.bin (ota_handler.py)."""
    pattern = re.compile(r"^(.+?)_([0-9][A-Za-z0-9\.\-_]*)\.bin$")  # copiado de core/api/ota_handler.py
    tree = fake_tree(isolated_git, rm.compute_version("branch", "", repo)["version"])
    meta = rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                      None, None, None, repo, now=NOW, environ={})
    app = pattern.match(meta["files"]["app"]["path"])
    assert app and app.group(1) == "clawdin-amoled-1.75" and app.group(2) == meta["version"]
    # La imagen completa no tiene que parecer un OTA si alguien la copia a data/bin.
    assert pattern.match(meta["files"]["merged"]["path"]) is None
    assert "run_id" not in meta


def test_long_changelogs_fit_in_the_studio(repo):
    for i in range(rm.CHANGELOG_LIMIT + 5):
        commit(repo, "firmware/a.cc", f"{i}\n", f"Cambio {i} " + "x" * 300)
    entries = rm.changelog(git(repo, "rev-parse", "HEAD"), None, repo)
    assert len(entries) == rm.CHANGELOG_LIMIT
    assert all(len(e["subject"]) <= rm.SUBJECT_LIMIT for e in entries)
    text = "\n".join(f"- {e['subject']} ({e['sha']})" for e in entries)
    assert len(text) < 20_000  # MAX_CHANGELOG_CHARS del Studio


# ------------------------------------------------ contrato con el Studio


def studio_firmware_module():
    path = REPO / "server" / "clawdin" / "studio_api" / "firmware.py"
    if not path.is_file():
        pytest.skip("todavía no está server/clawdin/studio_api/firmware.py")
    sys.path.insert(0, str(REPO / "server"))
    try:
        from clawdin.studio_api import firmware
    except Exception as exc:  # el Studio es otro componente: si no importa, no es este test
        pytest.skip(f"no pude importar el Studio: {exc}")
    finally:
        sys.path.remove(str(REPO / "server"))
    return firmware


def test_version_json_is_accepted_by_the_studio(repo, isolated_git):
    firmware = studio_firmware_module()
    git(repo, "tag", "v0.1.0")
    commit(repo, "firmware/a.cc", "1\n", "La cara parpadea mejor")
    tree = fake_tree(isolated_git, "0.1.0.1")
    out = isolated_git / "dist"
    environ = {"GITHUB_RUN_ID": "42", "GITHUB_SERVER_URL": "https://github.com",
               "GITHUB_REPOSITORY": "ezetarsi/clawdin", "GITHUB_WORKFLOW": "Firmware"}
    meta = rm.package(tree, "clawdin-amoled-1.75", out, "branch", "main", "es-ES", None, "v6.1",
                      "0d576d3d4c049c6f55eaf879725dc23e516511b4", repo, now=NOW, environ=environ)
    parsed = firmware.parse_version_json((out / "version.json").read_bytes(), "clawdin-amoled-1.75")
    assert parsed["version"] == "0.1.0.1"
    assert parsed["board"] == "clawdin-amoled-1.75"
    assert parsed["date"] == "2026-10-04T23:30:05Z"
    assert "La cara parpadea mejor" in parsed["changelog"]
    assert parsed["build"]["commit"] == meta["commit"] and parsed["build"]["variant"] == "clawdin-amoled-1.75"
    assert parsed["build"]["run_url"].endswith("/actions/runs/42")
    # La URL de OTA con la que se compiló: el Studio la compara con la de su servidor
    # y la busca adentro de la app, igual que acá.
    assert parsed["ota_url"] == "https://clawdin.example.com/xiaozhi/ota/"
    app_path = out / meta["files"]["app"]["path"]
    assert firmware.file_contains(app_path, firmware.ota_url_marker(parsed["ota_url"]))
    assert firmware.ota_url_marker(parsed["ota_url"]) == rm.ota_url_marker(parsed["ota_url"])
    # Y la app que armamos la lee igual que nosotros.
    info = firmware.parse_app_image((out / meta["files"]["app"]["path"]).read_bytes())
    assert getattr(info, "version", None) == "0.1.0.1"


@pytest.mark.parametrize("version", ["0.0.0.1", "0.2.0", "0.2.0.7", "1.0", "1.0.12"])
def test_every_ci_version_is_a_studio_version(version):
    firmware = studio_firmware_module()
    assert rm.check_version(version) == version
    firmware.parse_version(version)


def test_studio_page_classifies_the_artifact_files(repo, isolated_git):
    """studio/js/build-files.js decide por el nombre qué .bin es cada cosa."""
    module = REPO / "studio" / "js" / "build-files.js"
    node = shutil.which("node")
    if not module.is_file() or node is None:
        pytest.skip("no está studio/js/build-files.js o Node")
    tree = fake_tree(isolated_git, "0.0.0.1")
    meta = rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                      None, None, None, repo, now=NOW, environ={})
    names = sorted(p.name for p in (isolated_git / "dist").iterdir())
    script = (
        f"import {{ classifyBuildFiles }} from {json.dumps(module.resolve().as_uri())};"
        f"const s = classifyBuildFiles({json.dumps([{'name': n} for n in names])});"
        "console.log(JSON.stringify({merged: s.merged?.name, app: s.app?.name, version: s.versionJson?.name}));"
    )
    proc = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True)
    if proc.returncode != 0:
        pytest.skip(f"no pude cargar build-files.js en Node: {proc.stderr.strip()[:200]}")
    slots = json.loads(proc.stdout)
    assert slots == {"merged": meta["files"]["merged"]["path"], "app": meta["files"]["app"]["path"],
                     "version": "version.json"}


def test_package_rejects_wrong_app_version(repo, isolated_git):
    tree = fake_tree(isolated_git, "0.0.0.1", app_version="2.5.1")
    with pytest.raises(rm.CiError, match="dice versión '2.5.1'"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW)


def test_package_rejects_project_version_mismatch(repo, isolated_git):
    tree = fake_tree(isolated_git, "9.9.9")
    with pytest.raises(rm.CiError, match="la compilación dice versión '9.9.9'"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW)


def test_package_rejects_full_image_without_the_app(repo, isolated_git):
    other = full_image(app_image("0.0.0.9"))
    tree = fake_tree(isolated_git, "0.0.0.1", full=other)
    with pytest.raises(rm.CiError, match="no es igual"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW)


def test_package_rejects_unknown_variant_and_other_ota_url(repo, isolated_git):
    tree = fake_tree(isolated_git, "0.0.0.1")
    with pytest.raises(rm.CiError, match="variante"):
        rm.package(tree, "otra-placa", isolated_git / "dist", "branch", "", "es-ES", None, None, None, repo)
    with pytest.raises(rm.CiError, match="CONFIG_OTA_URL"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   "https://otro.example.com/xiaozhi/ota/", None, None, repo)


def test_package_needs_an_empty_out_dir(repo, isolated_git):
    tree = fake_tree(isolated_git, "0.0.0.1")
    out = isolated_git / "dist"
    out.mkdir()
    (out / "viejo.bin").write_bytes(b"x")
    with pytest.raises(rm.CiError, match="no está vacía"):
        rm.package(tree, "clawdin-amoled-1.75", out, "branch", "", "es-ES", None, None, None, repo)


def test_package_rejects_images_for_another_chip(repo, isolated_git):
    app = app_image("0.0.0.1")
    tree = fake_tree(isolated_git, "0.0.0.1", full=full_image(app, chip=0x05))  # bootloader de ESP32-C3
    with pytest.raises(rm.CiError, match="chip 0x05"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={})


def test_package_of_the_c_variant_has_its_own_ota_model(repo, isolated_git):
    """La 1.75C reporta su propio BOARD_TYPE: su app no se llama como la de la 1.75."""
    tree = fake_tree(isolated_git, "0.0.0.1")
    meta = rm.package(tree, "clawdin-amoled-1.75c", isolated_git / "dist", "branch", "", "es-ES",
                      None, None, None, repo, now=NOW, environ={})
    assert meta["board"] == meta["variant"] == "clawdin-amoled-1.75c"
    assert meta["files"]["app"]["path"] == "clawdin-amoled-1.75c_0.0.0.1.bin"
    assert meta["files"]["merged"]["path"] == "clawdin-amoled-1.75c-merged-0.0.0.1.bin"
    pattern = re.compile(r"^(.+?)_([0-9][A-Za-z0-9\.\-_]*)\.bin$")  # core/api/ota_handler.py
    assert pattern.match(meta["files"]["app"]["path"]).group(1) == "clawdin-amoled-1.75c"


def test_package_rejects_a_variant_that_reports_another_board_type(repo, isolated_git):
    tree = fake_tree(isolated_git, "0.0.0.1")
    config = tree / "main" / "boards" / "clawdin-amoled-1.75c" / "config.json"
    config.write_text(config.read_text(encoding="utf-8").replace('"type": "clawdin-amoled-1.75c"',
                                                                  '"type": "clawdin-amoled-1.75"'), encoding="utf-8")
    with pytest.raises(rm.CiError, match="reporta el tipo"):
        rm.package(tree, "clawdin-amoled-1.75c", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={})


def test_package_rejects_an_app_without_the_ota_url_of_sdkconfig(repo, isolated_git):
    app = app_image("0.0.0.1", ota_url="https://api.tenclass.net/xiaozhi/ota/")
    tree = fake_tree(isolated_git, "0.0.0.1", app=app)
    with pytest.raises(rm.CiError, match="no tiene adentro la URL de OTA"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={})


def test_signed_package(repo, isolated_git):
    app = signed_app_image("0.0.0.1")
    tree = fake_tree(isolated_git, "0.0.0.1", app=app, signed=True)
    meta = rm.package(tree, "clawdin-amoled-1.75", isolated_git / "dist", "branch", "", "es-ES",
                      None, None, None, repo, now=NOW, environ={}, require_signed=True)
    assert meta["signed"] is True
    assert meta["signing_key_sha256"] == hashlib.sha256(bytes(range(256)) * 3 + bytes(8)).hexdigest()
    assert "App firmada (RSA-3072)" in (isolated_git / "dist" / "CHANGELOG.md").read_text(encoding="utf-8")


def test_unsigned_or_badly_signed_packages(repo, isolated_git):
    # La CI pide firma: sin --signing-key no se publica nada.
    tree = fake_tree(isolated_git / "a", "0.0.0.1")
    with pytest.raises(rm.CiError, match="no está firmada"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "a" / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={}, require_signed=True)
    meta = rm.package(tree, "clawdin-amoled-1.75", isolated_git / "a" / "dist2", "branch", "", "es-ES",
                      None, None, None, repo, now=NOW, environ={})
    assert meta["signed"] is False and meta["signing_key_sha256"] is None
    # sdkconfig dice firmada pero la app no trae el bloque (Kconfig ignoró algo): falla.
    tree = fake_tree(isolated_git / "b", "0.0.0.1", app=app_image("0.0.0.1"), signed=True)
    with pytest.raises(rm.CiError, match="bloque de firma"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "b" / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={})
    # Un bloque que no es de esta app.
    tree = fake_tree(isolated_git / "c", "0.0.0.1", app=signed_app_image("0.0.0.1", corrupt_digest=True), signed=True)
    with pytest.raises(rm.CiError, match="no corresponde a la app"):
        rm.package(tree, "clawdin-amoled-1.75", isolated_git / "c" / "dist", "branch", "", "es-ES",
                   None, None, None, repo, now=NOW, environ={})


def test_app_desc_reader():
    desc = rm.read_app_desc(app_image("1.2.3"))
    assert desc["version"] == "1.2.3" and desc["project_name"] == "xiaozhi" and desc["idf_ver"] == "v6.1"
    assert rm.read_app_desc(b"\xe9" + b"\0" * 300) is None
