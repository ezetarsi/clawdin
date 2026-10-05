"""Versión, changelog y paquete del firmware de Clawdin (lo usa la CI).

    python tools/ci/release_meta.py version [--ref-type branch|tag] [--ref-name NOMBRE]
                                            [--github-output ARCHIVO]
    python tools/ci/release_meta.py package --tree build/ci/xiaozhi-esp32
                                            --variant clawdin-amoled-1.75 --out dist
                                            [--ref-type ...] [--ref-name ...]
                                            [--language es-ES] [--ota-url URL]
                                            [--idf-version v6.1] [--require-signed]

Versiones (el firmware de xiaozhi compara números separados por puntos y descarta
cualquier otra cosa, ver Ota::ParseVersion en main/ota.cc; el Studio, además,
pide de 2 a 4 números de hasta 5 cifras):

- Tag vX.Y.Z → X.Y.Z. Cualquier otro tag v* se rechaza (v1.0, v1.0-rc1, v1,
  v1.2.3.4): el aparato ignoraría esa versión, o no podría comparar la suya y
  nunca se actualizaría. Con v1.0, las compilaciones de main serían 1.0.N y la
  versión siguiente, 1.0.1, quedaría más vieja que 1.0.5: por eso tres números.
- Commit con un tag válido encima → la versión de ese tag.
- Cualquier otro commit → <último tag>.<commits desde el tag>, por ejemplo
  0.2.0.5. Es más nueva que 0.2.0 y más vieja que 0.2.1. Sin tags: 0.0.0.<commits>.

El changelog son los commits (sin merges) desde el tag anterior que tocan el
firmware o su compilación (CHANGELOG_PATHS).

"package" toma lo que dejó tools/ci/build_in_idf.sh en el árbol de xiaozhi,
verifica las imágenes (la app está adentro de la imagen completa, en la
partición que arranca, lleva la versión correcta y la URL de OTA de sdkconfig
y, si se compiló firmada, trae el bloque de firma) y arma en --out:

    <variante>-merged-<versión>.bin imagen completa para USB, offset 0x0
    <tipo>_<versión>.bin            la app para OTA; con este nombre va directo a
                                    data/bin de xiaozhi-server ({modelo}_{versión}.bin)
    manifest.json                   manifiesto de ESP Web Tools
    version.json                    versión, commit, fecha, changelog y archivos
    CHANGELOG.md                    notas de la versión (en castellano)
    SHA256SUMS

Los nombres y version.json son los que espera la subida del Studio
(server/clawdin/studio_api/firmware.py y studio/js/build-files.js): el .bin con
"merged" en el nombre es la imagen completa, el otro .bin es la app, y de
version.json lee version, board, date, commit, ref, variant, changelog (lista
de textos), idf_version, xiaozhi_commit, run_id, run_url, workflow y ota_url
(el Studio sólo acepta firmware cuya ota_url sea la de su servidor y esté
adentro de la app).

Sólo usa la biblioteca estándar.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# Cada variante es una carpeta de main/boards con su config.json, y su "type" (el
# BOARD_TYPE que reporta el aparato y que busca el OTA de xiaozhi-server) es el
# mismo nombre: así una placa nunca recibe el firmware de la otra.
VARIANTS = ("clawdin-amoled-1.75", "clawdin-amoled-1.75c")
BOARD_DIR_NAME = VARIANTS[0]  # la de por defecto
PRODUCT_NAME = "Clawdin"

# Lo que cambia el binario del firmware.
CHANGELOG_PATHS = ("firmware", "tools/ci", ".github/workflows/firmware.yml")
# El Studio acepta hasta 20.000 caracteres de changelog: 80 commits de hasta 150.
CHANGELOG_LIMIT = 80
SUBJECT_LIMIT = 150

# Números sin ceros a la izquierda y de hasta 5 cifras (como VERSION_RE del Studio).
_NUM = r"(?:0|[1-9][0-9]{0,4})"
TAG_RE = re.compile(rf"^v({_NUM}\.{_NUM}\.{_NUM})$")      # vX.Y.Z
VERSION_RE = re.compile(rf"^{_NUM}(?:\.{_NUM}){{1,3}}$")    # de 2 a 4 números

CHIP_FAMILIES = {
    "esp32": "ESP32",
    "esp32s2": "ESP32-S2",
    "esp32s3": "ESP32-S3",
    "esp32c2": "ESP32-C2",
    "esp32c3": "ESP32-C3",
    "esp32c6": "ESP32-C6",
    "esp32h2": "ESP32-H2",
}
# esp_chip_id_t, en el byte 12 de esp_image_header_t (bootloader y app).
CHIP_IDS = {"esp32": 0x00, "esp32s2": 0x02, "esp32c3": 0x05, "esp32s3": 0x09,
            "esp32c2": 0x0C, "esp32c6": 0x0D, "esp32h2": 0x10}
CHIP_ID_OFFSET = 12

ESP_IMAGE_MAGIC = 0xE9
APP_DESC_MAGIC = 0xABCD5432
APP_DESC_OFFSET = 0x20  # esp_image_header_t (24) + esp_image_segment_header_t (8)
PARTITION_MAGIC = b"\xaa\x50"
PARTITION_TYPE_APP = 0x00
PARTITION_SUBTYPE_FACTORY = 0x00
PARTITION_SUBTYPE_OTA_0 = 0x10

# Bloque de firma de secure boot v2 (ets_secure_boot_sig_block_t): espsecure lo
# pone al principio del sector de 4 KB que sigue a la imagen (alineada a 4 KB), y
# esp_image_format.c lo busca ahí. 0xE7, versión 2 (RSA) o 3 (ECDSA), dos bytes
# reservados, el SHA-256 de la imagen alineada, la clave pública y la firma.
SIG_BLOCK_MAGIC = 0xE7
SIG_BLOCK_SIZE = 1216
SIG_SECTOR_ALIGN = 4096
SIG_RSA_KEY = slice(36, 36 + 776)  # n, e, rinv y mdash: el digest de la clave sale de acá


class CiError(Exception):
    """Error para mostrar sin traceback."""


def in_actions() -> bool:
    return os.environ.get("GITHUB_ACTIONS") == "true"


def warn(message: str) -> None:
    print(f"::warning::{message}" if in_actions() else f"AVISO: {message}", file=sys.stderr)


def info(message: str) -> None:
    print(message, file=sys.stderr)


# ---------------------------------------------------------------- versiones


def version_from_tag(name: str) -> str | None:
    """'v1.2.3' -> '1.2.3'; None si el tag no es una versión de Clawdin."""
    match = TAG_RE.match(name)
    return match.group(1) if match else None


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def is_newer(candidate: str, current: str) -> bool:
    """Igual que Ota::IsNewVersionAvailable del firmware."""
    a, b = version_key(candidate), version_key(current)
    for x, y in zip(a, b):
        if x != y:
            return x > y
    return len(a) > len(b)


def check_version(version: str) -> str:
    if not VERSION_RE.match(version):
        raise CiError(f"versión inválida para el firmware: {version!r} (de 2 a 4 números de hasta 5 cifras)")
    return version


def git(*args: str, repo: Path = REPO) -> str:
    try:
        proc = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", check=False)
    except FileNotFoundError as exc:
        raise CiError("no encuentro git") from exc
    if proc.returncode != 0:
        raise CiError(f"git {' '.join(args)} falló: {proc.stderr.strip()}")
    return proc.stdout.strip()


def tag_commit(tag: str, repo: Path) -> str:
    return git("rev-list", "-n", "1", f"refs/tags/{tag}", repo=repo)


def version_tags_merged(rev: str, repo: Path) -> list[str]:
    out = git("tag", "--merged", rev, "--list", "v*", repo=repo)
    return [t for t in out.splitlines() if t and version_from_tag(t)]


def nearest_tag(head: str, repo: Path, exclude_commit: str | None = None) -> str | None:
    """El tag de versión alcanzable desde head con menos commits en el medio."""
    distances: dict[str, int] = {}
    for tag in version_tags_merged(head, repo):
        if exclude_commit and tag_commit(tag, repo) == exclude_commit:
            continue
        distances[tag] = int(git("rev-list", "--count", f"refs/tags/{tag}..{head}", repo=repo))
    if not distances:
        return None
    closest = min(distances.values())
    # Varios tags en el mismo commit: el de versión más alta.
    return max((t for t, d in distances.items() if d == closest),
               key=lambda t: version_key(version_from_tag(t) or "0"))


def compute_version(ref_type: str = "branch", ref_name: str = "", repo: Path = REPO) -> dict:
    """La versión de HEAD según las reglas del docstring del módulo."""
    if git("rev-parse", "--is-shallow-repository", repo=repo) == "true":
        raise CiError("el clon es superficial: la versión y el changelog necesitan la historia "
                      "completa (actions/checkout con fetch-depth: 0)")
    head = git("rev-parse", "HEAD", repo=repo)
    result = {
        "version": "",
        "tag": None,
        "release": False,
        "previous_tag": None,
        "commit": head,
        "ref": ref_name or git("rev-parse", "--abbrev-ref", "HEAD", repo=repo),
    }

    if ref_type == "tag":
        version = version_from_tag(ref_name)
        if version is None:
            raise CiError(f"el tag {ref_name!r} no es una versión válida: tiene que ser vX.Y.Z "
                          "(v0.2.0, v1.0.0), sin ceros a la izquierda ni sufijos como -rc1")
        if tag_commit(ref_name, repo) != head:
            raise CiError(f"el tag {ref_name} no apunta a HEAD ({head[:7]})")
        result.update(version=version, tag=ref_name, release=True,
                      previous_tag=nearest_tag(head, repo, exclude_commit=head))
    else:
        at_head = [t for t in version_tags_merged(head, repo) if tag_commit(t, repo) == head]
        if at_head:
            tag = max(at_head, key=lambda t: version_key(version_from_tag(t) or "0"))
            result.update(version=version_from_tag(tag) or "",
                          previous_tag=nearest_tag(head, repo, exclude_commit=head))
        else:
            base = nearest_tag(head, repo)
            if base:
                count = int(git("rev-list", "--count", f"refs/tags/{base}..{head}", repo=repo))
                result.update(version=f"{version_from_tag(base)}.{count}", previous_tag=base)
            else:
                count = int(git("rev-list", "--count", head, repo=repo))
                result.update(version=f"0.0.0.{count}")

    check_version(result["version"])
    previous = result["previous_tag"]
    if result["release"] and previous and not is_newer(result["version"], version_from_tag(previous) or "0"):
        warn(f"{result['tag']} no es más nueva que {previous}: los aparatos con {previous} "
             "no la van a tomar como actualización")
    return result


def changelog(head: str, previous_tag: str | None, repo: Path = REPO,
              paths: tuple[str, ...] = CHANGELOG_PATHS) -> list[dict]:
    rev_range = f"refs/tags/{previous_tag}..{head}" if previous_tag else head
    out = git("log", "--no-merges", f"--max-count={CHANGELOG_LIMIT}",
              "--format=%H%x1f%cs%x1f%s", rev_range, "--", *paths, repo=repo)
    entries = []
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 3:
            sha, date, subject = parts
            subject = subject.strip()
            if len(subject) > SUBJECT_LIMIT:
                subject = subject[:SUBJECT_LIMIT - 1].rstrip() + "…"
            entries.append({"sha": sha[:7], "date": date, "subject": subject})
    return entries


# ----------------------------------------------------------------- imágenes


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cstr(raw: bytes) -> str:
    return raw.split(b"\0", 1)[0].decode("ascii", errors="replace")


def read_app_desc(app: bytes) -> dict | None:
    """esp_app_desc_t al principio del primer segmento de la app, o None."""
    if len(app) < APP_DESC_OFFSET + 176 or app[0] != ESP_IMAGE_MAGIC:
        return None
    (magic,) = struct.unpack_from("<I", app, APP_DESC_OFFSET)
    if magic != APP_DESC_MAGIC:
        return None
    base = APP_DESC_OFFSET
    return {
        "version": cstr(app[base + 16:base + 48]),
        "project_name": cstr(app[base + 48:base + 80]),
        "time": cstr(app[base + 80:base + 96]),
        "date": cstr(app[base + 96:base + 112]),
        "idf_ver": cstr(app[base + 112:base + 144]),
    }


def boot_app_offset(image: bytes, table_offset: int) -> int:
    """Offset de la partición de app que arranca con otadata vacío (factory u ota_0)."""
    apps: dict[int, int] = {}
    for pos in range(table_offset, min(table_offset + 0xC00, len(image)), 32):
        entry = image[pos:pos + 32]
        if len(entry) < 32 or entry[:2] != PARTITION_MAGIC:
            break
        ptype, subtype, offset = entry[2], entry[3], struct.unpack_from("<I", entry, 4)[0]
        if ptype == PARTITION_TYPE_APP and subtype not in apps:
            apps[subtype] = offset
    for subtype in (PARTITION_SUBTYPE_FACTORY, PARTITION_SUBTYPE_OTA_0):
        if subtype in apps:
            return apps[subtype]
    raise CiError(f"no encontré una partición de app (factory u ota_0) en la tabla de 0x{table_offset:x}")


def image_length(app: bytes) -> int:
    """Largo de la imagen como lo calcula esp_image_format.c: cabecera, segmentos,
    relleno hasta el checksum (último byte de un bloque de 16) y el SHA-256 si
    la cabecera dice hash_appended."""
    if len(app) < 24 or app[0] != ESP_IMAGE_MAGIC:
        raise CiError("la app no es una imagen de ESP-IDF (falta el byte mágico 0xE9)")
    pos = 24
    for index in range(app[1]):
        if pos + 8 > len(app):
            raise CiError(f"el segmento {index} de la app queda afuera del archivo")
        (length,) = struct.unpack_from("<I", app, pos + 4)
        pos += 8 + length
    pos = (pos + 16) & ~15
    if app[23] == 1:
        pos += 32
    if pos > len(app):
        raise CiError("la cabecera de la app dice que es más larga que el archivo")
    return pos


def verify_signature_block(app: bytes) -> dict:
    """El bloque de firma de secure boot v2 donde lo busca esp_image_format.c.

    No verifica la firma criptográfica (eso lo hace el aparato al actualizar):
    controla que esté el bloque y que sea de esta app (su SHA-256).
    """
    end = image_length(app)
    offset = -(-end // SIG_SECTOR_ALIGN) * SIG_SECTOR_ALIGN
    block = app[offset:offset + SIG_BLOCK_SIZE]
    if len(block) < SIG_BLOCK_SIZE or block[0] != SIG_BLOCK_MAGIC or block[1] not in (0x02, 0x03):
        raise CiError(f"la app no trae el bloque de firma en 0x{offset:x}: salió sin firmar "
                      "(revisá CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT y la clave)")
    if block[4:36] != hashlib.sha256(app[:offset]).digest():
        raise CiError("el bloque de firma de la app no corresponde a la app (el SHA-256 no coincide)")
    return {"offset": offset, "scheme": "rsa3072" if block[1] == 0x02 else "ecdsa",
            "key_sha256": hashlib.sha256(block[SIG_RSA_KEY]).hexdigest() if block[1] == 0x02 else None}


def ota_url_marker(url: str) -> bytes:
    """CONFIG_OTA_URL como queda en la app: el texto y el cero que lo termina (lo
    mismo que busca el Studio, server/clawdin/studio_api/firmware.py)."""
    return url.encode("ascii", "replace") + b"\0"


def sdkconfig_value(sdkconfig: Path, key: str) -> str | None:
    if not sdkconfig.is_file():
        return None
    for line in sdkconfig.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith(f"{key}="):
            return line.split("=", 1)[1].strip().strip('"')
    return None


def verify_images(full: Path, app: Path, version: str, table_offset: int, target: str) -> dict:
    full_bytes = full.read_bytes()
    app_bytes = app.read_bytes()
    if len(full_bytes) < 24 or full_bytes[0] != ESP_IMAGE_MAGIC:
        raise CiError(f"{full.name} no empieza con el bootloader (byte mágico 0xE9 en 0x0)")
    if len(app_bytes) < 24 or app_bytes[0] != ESP_IMAGE_MAGIC:
        raise CiError(f"{app.name} no es una imagen de app de ESP-IDF (falta el byte mágico 0xE9)")
    expected_chip = CHIP_IDS[target]
    for name, data in ((f"el bootloader de {full.name}", full_bytes), (app.name, app_bytes)):
        (chip,) = struct.unpack_from("<H", data, CHIP_ID_OFFSET)
        if chip != expected_chip:
            raise CiError(f"{name} es para el chip 0x{chip:02x} y la placa es {target} (0x{expected_chip:02x})")
    offset = boot_app_offset(full_bytes, table_offset)
    if full_bytes[offset:offset + len(app_bytes)] != app_bytes:
        raise CiError(f"la app de {full.name} en 0x{offset:x} no es igual a {app.name}")
    desc = read_app_desc(app_bytes)
    if desc is None:
        warn(f"no encontré esp_app_desc_t en {app.name}: no pude verificar la versión adentro del binario")
    elif desc["version"] != version:
        raise CiError(f"{app.name} dice versión {desc['version']!r} y esperaba {version!r} "
                      "(¿overlay.sh sin --version?)")
    return {"app_offset": offset, "app_desc": desc}


# ------------------------------------------------------------------ paquete


def render_changelog_md(meta: dict) -> str:
    date = meta["date"].replace("T", " ").replace("Z", " UTC")
    lines = [
        f"# {PRODUCT_NAME} {meta['version']}",
        "",
        f"- Placa: `{meta['variant']}` ({meta['chip']}), idioma {meta['language']}",
        f"- Commit: `{meta['commit'][:7]}` ({meta['ref']}), compilado el {date}",
        f"- xiaozhi-esp32 `{meta['xiaozhi_commit'][:7]}`, ESP-IDF {meta['idf_version']}",
        f"- URL de OTA: {meta['ota_url'] or 'la de fábrica de xiaozhi (no se configuró CLAWDIN_OTA_URL)'}",
        ("- App firmada (RSA-3072): sólo acepta por OTA apps firmadas con la misma clave"
         + (f" (`{meta['signing_key_sha256'][:16]}…`)" if meta.get("signing_key_sha256") else ""))
        if meta.get("signed") else "- App sin firmar: acepta cualquier firmware por OTA",
        "",
    ]
    since = f"desde {meta['previous_tag']}" if meta["previous_tag"] else "(no hay versión anterior)"
    lines += [f"## Cambios en el firmware {since}", ""]
    lines += [f"- {entry}" for entry in meta["changelog"]] or ["- Sin cambios en el firmware."]
    files = meta["files"]
    lines += [
        "",
        "## Archivos",
        "",
        "| Archivo | Para qué |",
        "|---|---|",
        f"| `{files['merged']['path']}` | Imagen completa para grabar por USB en 0x0. Deja la memoria como "
        "recién grabada: se pierden el WiFi y lo que Clawdin guarda. |",
        f"| `{files['app']['path']}` | La app para actualizar por OTA. Con este nombre va a `data/bin` de xiaozhi-server. |",
        "| `manifest.json` | Manifiesto de ESP Web Tools (grabar desde Chrome o Edge). |",
        "| `version.json` | Versión, commit, fecha, cambios y sumas SHA-256 (lo que lee el Studio). |",
        "",
    ]
    return "\n".join(lines)


def ci_run_info(environ: dict | None = None) -> dict:
    """Datos de la corrida de GitHub Actions, si la hay."""
    env = os.environ if environ is None else environ
    info = {}
    if env.get("GITHUB_RUN_ID"):
        info["run_id"] = env["GITHUB_RUN_ID"]
        if env.get("GITHUB_SERVER_URL") and env.get("GITHUB_REPOSITORY"):
            info["run_url"] = f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    if env.get("GITHUB_WORKFLOW"):
        info["workflow"] = env["GITHUB_WORKFLOW"]
    return info


def package(tree: Path, variant: str, out: Path, ref_type: str, ref_name: str,
            language: str, ota_url: str | None, idf_version: str | None,
            xiaozhi_commit: str | None, repo: Path = REPO, now: datetime | None = None,
            environ: dict | None = None, require_signed: bool = False) -> dict:
    meta = compute_version(ref_type, ref_name, repo)
    version = meta["version"]

    if variant not in VARIANTS:
        raise CiError(f"variante desconocida: {variant!r} (hay: {', '.join(VARIANTS)})")
    board = tree / "main" / "boards" / variant / "config.json"
    if not board.is_file():
        raise CiError(f"falta {board}: ¿corrió tools/ci/overlay.sh?")
    cfg = json.loads(board.read_text(encoding="utf-8"))
    board_type, target = cfg["type"], cfg["target"]
    variants = [b.get("name") for b in cfg.get("builds", [])]
    if variant not in variants:
        raise CiError(f"la variante {variant!r} no está en {board} (hay: {', '.join(variants)})")
    if board_type != variant:
        raise CiError(f"{board} reporta el tipo {board_type!r}: cada variante tiene que reportar el suyo "
                      f"({variant!r}), si no el OTA le ofrecería este firmware a la otra placa")
    if target not in CHIP_FAMILIES or target not in CHIP_IDS:
        raise CiError(f"no sé el chipFamily de ESP Web Tools para {target}")

    build = tree / "build"
    desc_path = build / "project_description.json"
    if not desc_path.is_file():
        raise CiError(f"falta {desc_path}: ¿terminó la compilación?")
    desc = json.loads(desc_path.read_text(encoding="utf-8"))
    if desc.get("project_version") != version:
        raise CiError(f"la compilación dice versión {desc.get('project_version')!r} y la de este commit es {version!r}")
    if desc.get("target", target) != target:
        raise CiError(f"la compilación es para {desc.get('target')} y la placa es {target}")
    merged_src = build / "merged-binary.bin"
    app_src = build / desc.get("app_bin", "xiaozhi.bin")
    for path in (merged_src, app_src):
        if not path.is_file() or path.stat().st_size == 0:
            raise CiError(f"falta {path}")
    table_offset = int(sdkconfig_value(tree / "sdkconfig", "CONFIG_PARTITION_TABLE_OFFSET") or "0x8000", 0)
    checks = verify_images(merged_src, app_src, version, table_offset, target)

    built_ota_url = sdkconfig_value(tree / "sdkconfig", "CONFIG_OTA_URL")
    if ota_url and built_ota_url is not None and built_ota_url != ota_url:
        raise CiError(f"sdkconfig tiene CONFIG_OTA_URL={built_ota_url!r} y esperaba {ota_url!r}")
    app_bytes = app_src.read_bytes()
    # El Studio busca esto mismo en la app antes de publicarla.
    if built_ota_url and ota_url_marker(built_ota_url) not in app_bytes:
        raise CiError(f"la app no tiene adentro la URL de OTA de sdkconfig ({built_ota_url})")

    signed = sdkconfig_value(tree / "sdkconfig", "CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT") == "y"
    signature = verify_signature_block(app_bytes) if signed else None
    if require_signed and not signed:
        raise CiError("la app no está firmada (falta CONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y): "
                      "overlay.sh necesita --signing-key")

    if out.exists() and any(out.iterdir()):
        raise CiError(f"{out} no está vacía")
    out.mkdir(parents=True, exist_ok=True)
    # "merged" en el nombre: así lo reconoce el Studio (studio/js/build-files.js).
    # Sin "_<número>" en el nombre: xiaozhi-server no lo confunde con un OTA.
    merged_name = f"{variant}-merged-{version}.bin"
    # {modelo}_{versión}.bin: lo que busca el OTA de xiaozhi-server en data/bin.
    app_name = f"{board_type}_{version}.bin"
    shutil.copyfile(merged_src, out / merged_name)
    shutil.copyfile(app_src, out / app_name)

    app_desc = checks["app_desc"] or {}
    stamp = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    commits = changelog(meta["commit"], meta["previous_tag"], repo)
    result = {
        "schema": 1,
        "version": version,
        "board": board_type,
        "variant": variant,
        "chip": target,
        "language": language,
        "date": stamp.isoformat().replace("+00:00", "Z"),
        "commit": meta["commit"],
        "ref": meta["ref"],
        "tag": meta["tag"],
        "release": meta["release"],
        "previous_tag": meta["previous_tag"],
        "changelog": [f"{c['subject']} ({c['sha']})" for c in commits],
        "commits": commits,
        "idf_version": app_desc.get("idf_ver") or idf_version or "",
        "xiaozhi_commit": xiaozhi_commit or "",
        "ota_url": built_ota_url or ota_url or None,
        "signed": signed,
        "signing_key_sha256": (signature or {}).get("key_sha256"),
        **ci_run_info(environ),
        "files": {
            "merged": {"path": merged_name, "offset": 0, "size": (out / merged_name).stat().st_size,
                       "sha256": sha256(out / merged_name)},
            "app": {"path": app_name, "size": (out / app_name).stat().st_size,
                    "sha256": sha256(out / app_name), "flash_offset": checks["app_offset"]},
            "manifest": {"path": "manifest.json"},
        },
    }

    manifest = {
        "name": PRODUCT_NAME,
        "version": version,
        "new_install_prompt_erase": True,
        "new_install_improv_wait_time": 0,
        "builds": [{"chipFamily": CHIP_FAMILIES[target], "parts": [{"path": merged_name, "offset": 0}]}],
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (out / "version.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "CHANGELOG.md").write_text(render_changelog_md(result), encoding="utf-8")
    sums = [f"{sha256(out / name)}  {name}" for name in
            (merged_name, app_name, "manifest.json", "version.json", "CHANGELOG.md")]
    (out / "SHA256SUMS").write_text("\n".join(sums) + "\n", encoding="utf-8")
    return result


# ---------------------------------------------------------------------- CLI


def write_outputs(path: str | None, values: dict) -> None:
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            text = "" if value is None else ("true" if value is True else "false" if value is False else str(value))
            if "\n" in text:
                raise CiError(f"salida con salto de línea: {key}")
            handle.write(f"{key}={text}\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    def ref_args(p: argparse.ArgumentParser) -> None:
        p.add_argument("--ref-type", default=os.environ.get("REF_TYPE") or "branch", choices=("branch", "tag"))
        p.add_argument("--ref-name", default=os.environ.get("REF_NAME") or "")
        p.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)

    p_version = sub.add_parser("version", help="calcula la versión de HEAD")
    ref_args(p_version)
    p_version.add_argument("--github-output", default=os.environ.get("GITHUB_OUTPUT"))

    p_package = sub.add_parser("package", help="arma la carpeta con lo que se publica")
    ref_args(p_package)
    p_package.add_argument("--tree", required=True, help="árbol de xiaozhi compilado")
    p_package.add_argument("--variant", required=True)
    p_package.add_argument("--out", required=True)
    p_package.add_argument("--language", default="es-ES")
    p_package.add_argument("--ota-url", default=os.environ.get("CLAWDIN_OTA_URL") or None)
    p_package.add_argument("--idf-version", default=os.environ.get("ESP_IDF_VERSION") or None)
    p_package.add_argument("--xiaozhi-commit", default=os.environ.get("XIAOZHI_ESP32_COMMIT") or None)
    p_package.add_argument("--require-signed", action="store_true",
                           help="falla si la app no salió firmada (la CI lo pide siempre)")

    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    try:
        if args.command == "version":
            result = compute_version(args.ref_type, args.ref_name, Path(args.repo))
            write_outputs(args.github_output, result)
            print(json.dumps(result, indent=2))
        else:
            result = package(Path(args.tree), args.variant, Path(args.out), args.ref_type, args.ref_name,
                             args.language, args.ota_url, args.idf_version, args.xiaozhi_commit,
                             Path(args.repo), require_signed=args.require_signed)
            info(f"Paquete de {PRODUCT_NAME} {result['version']} en {args.out}:")
            for entry in sorted(Path(args.out).iterdir()):
                info(f"  {entry.name} ({entry.stat().st_size} bytes)")
            print(json.dumps(result, indent=2, ensure_ascii=False))
    except CiError as exc:
        print(f"::error::{exc}" if in_actions() else f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
