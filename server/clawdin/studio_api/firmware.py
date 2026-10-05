"""Versiones de firmware: validación, almacenamiento y el OTA de xiaozhi.

En disco (``$STUDIO_DATA_DIR/firmware``)::

    <versión>/merged.bin      imagen completa para grabar por USB en 0x0
    <versión>/app.bin         la app sola, la que baja el aparato por OTA
    <versión>/version.json    metadatos normalizados (tamaños, sha256, changelog...)
    <versión>/manifest.json   manifiesto de ESP Web Tools
    ota_target.json           la versión que se ofrece por OTA
    .staging/                 subidas a medio camino

Cada subida se arma en ``.staging`` y se renombra entera a ``<versión>``: una
versión está completa o no está. Las versiones no se pisan (409).

OTA sin endpoint paralelo: el OTA de xiaozhi-server (``core/api/ota_handler.py``)
busca en ``data/bin`` archivos ``<modelo>_<versión>.bin``, donde el modelo es el
``board.type`` que manda el aparato (su ``BOARD_TYPE``), y le ofrece el de versión
más alta que la suya, con la URL ``/xiaozhi/ota/download/<archivo>``. El Studio
deja ahí sólo la versión elegida, como copia atómica de ``app.bin``, y borra las
otras de ese modelo. El aparato sigue preguntando a ``/xiaozhi/ota/`` como siempre.

Lo que valida de cada subida (para no mandarle al aparato algo que no puede usar):

* la versión de ``version.json`` son de 2 a 4 números con puntos: el aparato
  (``Ota::ParseVersion`` en ``main/ota.cc``) ignora cualquier otra cosa;
* ``app.bin`` es una app de ESP32-S3 (byte 0xE9, chip 9, ``esp_app_desc_t``) y su
  versión interna es la de ``version.json``. Si no coincidieran, el aparato
  volvería a bajar la misma "actualización" en cada encendido;
* la URL de OTA con la que se compiló (``ota_url`` de ``version.json``, que
  también tiene que estar adentro de ``app.bin``) es la de este servidor. Un
  firmware que le pregunta a otro (por ejemplo a la nube de xiaozhi) se marca
  como bueno al primer chequeo contra ese otro servidor y de ahí en más sólo le
  hace caso a él: volver atrás pide grabarlo por USB;
* ``merged.bin`` empieza con el bootloader del ESP32-S3, tiene tabla de
  particiones en 0x8000 y la app que trae es byte por byte ``app.bin`` (si no,
  por USB y por OTA se instalaría firmware distinto, por ejemplo de otra placa).

Los binarios y el manifiesto se sirven sin token (ESP Web Tools no manda
encabezados) en ``/files/firmware/<versión>/<clave>/``, donde la clave son los
primeros 32 caracteres del sha256 de la app: sólo los conoce quien tiene el
token (la lista de versiones), así no se pueden adivinar recorriendo números.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import struct
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, BinaryIO, Dict, List, Optional, Tuple

from .fsutil import atomic_copy, atomic_write_json, fsync_dir
from .security import safe_resolve

__all__ = [
    "AppImageInfo",
    "FirmwareConflict",
    "FirmwareError",
    "FirmwareNotFound",
    "FirmwareStore",
    "UPLOAD_FIELDS",
    "UploadTooLarge",
    "file_contains",
    "is_newer_version",
    "ota_url_marker",
    "parse_app_image",
    "parse_partition_table",
    "parse_version",
    "parse_version_json",  # también lo usan los tests de tools/ci (contrato con version.json)
    "upstream_model_of",
]

log = logging.getLogger("clawdin.studio.firmware")

# 2 a 4 números sin ceros a la izquierda: "1.2.0", "2.5.1.3". Es lo que el aparato
# compara (Ota::ParseVersion) y lo que acepta el nombre de archivo del OTA de xiaozhi.
VERSION_RE = re.compile(r"^(0|[1-9]\d{0,4})(\.(0|[1-9]\d{0,4})){1,3}$")
BOARD_RE = re.compile(r"^[a-z0-9.-]{1,64}$")
# Igual que core/api/ota_handler.py (_refresh_bin_cache_if_needed).
UPSTREAM_BIN_RE = re.compile(r"^(.+?)_([0-9][A-Za-z0-9\.\-_]*)\.bin$")

ESP_IMAGE_MAGIC = 0xE9
APP_DESC_MAGIC = 0xABCD5432
IMAGE_HEADER_SIZE = 24  # esp_image_header_t
SEGMENT_HEADER_SIZE = 8  # esp_image_segment_header_t
APP_DESC_OFFSET = IMAGE_HEADER_SIZE + SEGMENT_HEADER_SIZE
APP_DESC_SIZE = 256  # esp_app_desc_t
PARTITION_TABLE_OFFSET = 0x8000
PARTITION_ENTRY = struct.Struct("<2sBBII16sI")
PARTITION_MAGIC = b"\xAA\x50"
PARTITION_TYPE_APP = 0x00
CHIP_NAMES = {
    0x00: "ESP32", 0x02: "ESP32-S2", 0x05: "ESP32-C3", 0x09: "ESP32-S3", 0x0C: "ESP32-C2",
    0x0D: "ESP32-C6", 0x10: "ESP32-H2", 0x12: "ESP32-P4", 0x14: "ESP32-C61", 0x17: "ESP32-C5",
}
CHIP_IDS = {name: chip for chip, name in CHIP_NAMES.items()}

APP_FILE = "app.bin"
MERGED_FILE = "merged.bin"
META_FILE = "version.json"
MANIFEST_FILE = "manifest.json"
TARGET_FILE = "ota_target.json"
STAGING_DIR = ".staging"
# version.json no: tiene el changelog y los commits del repo (privado); la página
# los lee de /api/firmware/versions, con token.
PUBLIC_FILES = frozenset({APP_FILE, MERGED_FILE, MANIFEST_FILE})
FILE_KEY_CHARS = 32  # del sha256 de la app, en la ruta pública
FILE_KEY_RE = re.compile(r"^[0-9a-f]{32}$")
SCHEMA_VERSION = 1
MAX_CHANGELOG_CHARS = 20_000
MAX_BUILD_VALUE_CHARS = 300
MAX_OTA_URL_CHARS = 300
BUILD_KEYS = ("variant", "name", "commit", "ref", "run_id", "run_url", "idf_version",
              "xiaozhi_commit", "built_by", "workflow")

# Campos del multipart (los nombres canónicos son merged, app y version_json).
UPLOAD_FIELDS = {
    "merged": "merged", "merged_bin": "merged", "merged_image": "merged",
    "app": "app", "app_bin": "app",
    "version_json": "version", "version": "version",
}
KIND_LABELS = {"merged": "la imagen completa (merged)", "app": "la app (app)", "version": "version.json (version_json)"}
KIND_FILES = {"merged": MERGED_FILE, "app": APP_FILE}


class FirmwareError(Exception):
    """Algo de la subida o del OTA que no sirve. El mensaje es para el Studio."""

    status = 400

    def __init__(self, message: str, status: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        if status is not None:
            self.status = status


class FirmwareConflict(FirmwareError):
    status = 409


class FirmwareNotFound(FirmwareError):
    status = 404


class UploadTooLarge(FirmwareError):
    status = 413


# --------------------------------------------------------------------------- versiones
def parse_version(version: str) -> Tuple[int, ...]:
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise FirmwareError(
            f"La versión {version!r} no sirve: tienen que ser de 2 a 4 números separados por puntos "
            "(por ejemplo 1.2.0), que es lo único que el aparato sabe comparar."
        )
    return tuple(int(part) for part in version.split("."))


def is_newer_version(current: str, offered: str) -> bool:
    """``Ota::IsNewVersionAvailable`` de xiaozhi-esp32 (main/ota.cc), en Python.

    Si alguna de las dos no se puede leer, no hay actualización.
    """

    def parse(text: str) -> Optional[List[int]]:
        numbers = []
        for segment in text.split("."):
            if not segment or not segment.isdigit() or not segment.isascii():
                return None
            numbers.append(int(segment))
        return numbers

    old, new = parse(current), parse(offered)
    if old is None or new is None:
        return False
    for a, b in zip(old, new):
        if b > a:
            return True
        if b < a:
            return False
    return len(new) > len(old)


def upstream_model_of(filename: str) -> Optional[str]:
    """El modelo que el OTA de xiaozhi le asigna a un archivo de data/bin (o None)."""
    match = UPSTREAM_BIN_RE.match(filename)
    return match.group(1) if match else None


# --------------------------------------------------------------------------- imágenes ESP32
def _cstr(raw: bytes) -> str:
    return raw.split(b"\x00", 1)[0].decode("ascii", "replace").strip()


def _chip_name(chip_id: int) -> str:
    return CHIP_NAMES.get(chip_id, f"un chip desconocido (id {chip_id})")


@dataclass(frozen=True)
class AppImageInfo:
    chip_id: int
    version: str
    project_name: str
    compile_date: str
    compile_time: str
    idf_version: str
    elf_sha256: str

    def describe(self) -> Dict[str, str]:
        return {
            "project_name": self.project_name,
            "idf_version": self.idf_version,
            "compile_time": f"{self.compile_date} {self.compile_time}".strip(),
            "elf_sha256": self.elf_sha256,
        }


def check_image_header(head: bytes, where: str, chip_id: int) -> None:
    if len(head) < IMAGE_HEADER_SIZE or head[0] != ESP_IMAGE_MAGIC:
        raise FirmwareError(f"{where}: no es una imagen de ESP32 (no empieza con el byte 0xE9).")
    found = struct.unpack_from("<H", head, 12)[0]
    if found != chip_id:
        raise FirmwareError(f"{where}: está compilada para {_chip_name(found)} y Clawdin es {_chip_name(chip_id)}.")


def parse_app_image(head: bytes, where: str = "app", chip_id: int = CHIP_IDS["ESP32-S3"]) -> AppImageInfo:
    """Lee la cabecera de una app de ESP-IDF (los primeros 288 bytes alcanzan)."""
    if len(head) < APP_DESC_OFFSET + APP_DESC_SIZE:
        raise FirmwareError(f"{where}: es demasiado chica para ser una app de ESP32.")
    check_image_header(head, where, chip_id)
    if struct.unpack_from("<I", head, APP_DESC_OFFSET)[0] != APP_DESC_MAGIC:
        raise FirmwareError(
            f"{where}: no tiene la descripción de la app (esp_app_desc_t). ¿Es el bootloader o la imagen completa "
            "en lugar de la app sola?"
        )
    d = APP_DESC_OFFSET
    version = _cstr(head[d + 16:d + 48])
    return AppImageInfo(
        chip_id=chip_id,
        version=version,
        project_name=_cstr(head[d + 48:d + 80]),
        compile_time=_cstr(head[d + 80:d + 96]),
        compile_date=_cstr(head[d + 96:d + 112]),
        idf_version=_cstr(head[d + 112:d + 144]),
        elf_sha256=head[d + 144:d + 176].hex(),
    )


@dataclass(frozen=True)
class Partition:
    label: str
    type: int
    subtype: int
    offset: int
    size: int


def parse_partition_table(data: bytes, offset: int = PARTITION_TABLE_OFFSET) -> List[Partition]:
    entries = []
    for index in range(96):
        start = offset + index * PARTITION_ENTRY.size
        raw = data[start:start + PARTITION_ENTRY.size]
        if len(raw) < PARTITION_ENTRY.size or raw[:2] != PARTITION_MAGIC:
            break
        _magic, ptype, subtype, poffset, size, label, _flags = PARTITION_ENTRY.unpack(raw)
        entries.append(Partition(_cstr(label), ptype, subtype, poffset, size))
    return entries


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_bytes(a: BinaryIO, b: BinaryIO, length: int) -> bool:
    remaining = length
    while remaining > 0:
        size = min(remaining, 1024 * 1024)
        if a.read(size) != b.read(size):
            return False
        remaining -= size
    return True


def file_contains(path: Path, needle: bytes, chunk_size: int = 1024 * 1024) -> bool:
    """True si ``needle`` está en el archivo (también si cae entre dos bloques)."""
    if not needle:
        return True
    overlap = len(needle) - 1
    tail = b""
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                return False
            data = tail + chunk
            if needle in data:
                return True
            tail = data[-overlap:] if overlap else b""


def ota_url_marker(url: str) -> bytes:
    """Cómo queda CONFIG_OTA_URL adentro de la app: el texto y el cero que lo termina
    (``Ota::GetCheckVersionUrl`` en main/ota.cc lo usa tal cual, desde .rodata)."""
    return url.encode("ascii", "replace") + b"\x00"


# --------------------------------------------------------------------------- version.json
def _utc_iso(moment: datetime) -> str:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _utc_now() -> str:
    return _utc_iso(datetime.now(timezone.utc))


def _parse_date(value: Any) -> Optional[str]:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise FirmwareError("version.json: date tiene que ser una fecha ISO 8601, como 2026-10-04T12:00:00Z.")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"  # Python 3.10 no entiende la Z
    try:
        return _utc_iso(datetime.fromisoformat(text))
    except ValueError:
        raise FirmwareError(f"version.json: no entiendo la fecha {value!r} (usá ISO 8601, como 2026-10-04T12:00:00Z).") from None


def _parse_changelog(data: Dict[str, Any]) -> str:
    value = next((data[key] for key in ("changelog", "notes", "release_notes") if key in data), "")
    if value is None:
        value = ""
    if isinstance(value, list):
        if not all(isinstance(item, str) for item in value):
            raise FirmwareError("version.json: changelog tiene que ser un texto o una lista de textos.")
        value = "\n".join(f"- {item.strip()}" for item in value if item.strip())
    if not isinstance(value, str):
        raise FirmwareError("version.json: changelog tiene que ser un texto o una lista de textos.")
    if len(value) > MAX_CHANGELOG_CHARS:
        raise FirmwareError(f"version.json: el changelog es muy largo (máximo {MAX_CHANGELOG_CHARS} caracteres).")
    return value.replace("\r\n", "\n").strip()


def _parse_ota_url(data: Dict[str, Any]) -> Optional[str]:
    """``ota_url`` de version.json: la URL de OTA con la que se compiló (CONFIG_OTA_URL)."""
    value = data.get("ota_url")
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > MAX_OTA_URL_CHARS or not value.strip():
        raise FirmwareError("version.json: ota_url tiene que ser un texto: la URL de OTA con la que se compiló el firmware.")
    return value.strip()


def parse_version_json(raw: bytes, default_board: str) -> Dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        raise FirmwareError("version.json no es un JSON válido.") from None
    if not isinstance(data, dict):
        raise FirmwareError("version.json tiene que ser un objeto JSON, como {\"version\": \"1.2.0\"}.")
    version = data.get("version")
    if isinstance(version, str):
        version = version.strip()
    parse_version(version)
    board = data.get("board") or default_board
    if not isinstance(board, str) or not BOARD_RE.match(board):
        raise FirmwareError(f"version.json: board {board!r} no sirve (minúsculas, dígitos, '.' y '-', como clawdin-amoled-1.75).")
    build: Dict[str, str] = {}
    sources = [data, data.get("build") if isinstance(data.get("build"), dict) else {}]
    for source in sources:
        for key in BUILD_KEYS:
            value = source.get(key)
            if isinstance(value, (str, int, float)) and not isinstance(value, bool) and str(value).strip():
                build.setdefault(key, str(value).strip()[:MAX_BUILD_VALUE_CHARS])
    return {
        "version": version,
        "board": board,
        "date": _parse_date(data.get("date")),
        "changelog": _parse_changelog(data),
        "build": build,
        "ota_url": _parse_ota_url(data),
    }


# --------------------------------------------------------------------------- subida
@dataclass
class _Part:
    kind: str
    filename: Optional[str]
    size: int = 0
    sha256: str = ""


class UploadStaging:
    """Una subida en curso: los archivos van a ``.staging/<id>/`` mientras llegan."""

    def __init__(self, directory: Path, limits: Dict[str, int]) -> None:
        self.dir = directory
        self.limits = limits
        self.parts: Dict[str, _Part] = {}
        self.version_raw: Optional[bytes] = None
        self._current: Optional[_Part] = None
        self._handle: Optional[BinaryIO] = None
        self._buffer: Optional[bytearray] = None
        self._hasher = None
        directory.mkdir(parents=True)

    def start(self, kind: str, filename: Optional[str]) -> None:
        if kind in self.parts or (self._current is not None and self._current.kind == kind):
            raise FirmwareError(f"{KIND_LABELS[kind]} vino dos veces.")
        self.finish_part()
        self._current = _Part(kind, filename)
        self._hasher = hashlib.sha256()
        if kind in KIND_FILES:
            self._handle = open(self.dir / KIND_FILES[kind], "wb")
        else:
            self._buffer = bytearray()

    def write(self, chunk: bytes) -> None:
        part = self._current
        if part is None:
            raise RuntimeError("write() sin start()")
        part.size += len(chunk)
        limit = self.limits[part.kind]
        if part.size > limit:
            raise UploadTooLarge(f"{KIND_LABELS[part.kind]} pasa el máximo de {_human(limit)}.")
        self._hasher.update(chunk)
        if self._handle is not None:
            self._handle.write(chunk)
        else:
            self._buffer.extend(chunk)

    def finish_part(self) -> None:
        part = self._current
        if part is None:
            return
        if self._handle is not None:
            self._handle.flush()
            os.fsync(self._handle.fileno())
            self._handle.close()
            self._handle = None
        if self._buffer is not None:
            self.version_raw = bytes(self._buffer)
            self._buffer = None
        part.sha256 = self._hasher.hexdigest()
        self.parts[part.kind] = part
        self._current = None

    def discard(self) -> None:
        if self._handle is not None:
            with contextlib.suppress(OSError):
                self._handle.close()
            self._handle = None
        shutil.rmtree(self.dir, ignore_errors=True)

    def path(self, kind: str) -> Path:
        return self.dir / KIND_FILES[kind]


def _human(size: int) -> str:
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):g} MB"
    return f"{size / 1024:g} KB"


# --------------------------------------------------------------------------- almacenamiento
class FirmwareStore:
    def __init__(
        self,
        root: Path,
        ota_bin_dir: Path,
        *,
        board: str,
        chip_family: str = "ESP32-S3",
        max_merged_bytes: int = 16 * 1024 * 1024,
        max_app_bytes: int = 8 * 1024 * 1024,
        max_version_json_bytes: int = 64 * 1024,
        device_ota_base_url: Optional[str] = None,
        expected_ota_url: Optional[str] = None,
        files_prefix: str = "/files/firmware",
    ) -> None:
        self.root = Path(root)
        self.ota_bin_dir = Path(ota_bin_dir)
        self.board = board
        self.chip_family = chip_family
        self.chip_id = CHIP_IDS[chip_family]
        self.limits = {"merged": max_merged_bytes, "app": max_app_bytes, "version": max_version_json_bytes}
        self.device_ota_base_url = device_ota_base_url
        self.expected_ota_url = expected_ota_url
        self.files_prefix = files_prefix.rstrip("/")
        self._lock = asyncio.Lock()

    @property
    def max_request_bytes(self) -> int:
        return sum(self.limits.values()) + 64 * 1024  # más los encabezados del multipart

    # ------------------------------------------------------------------ lectura
    def load_meta(self, version: str) -> Optional[Dict[str, Any]]:
        if not isinstance(version, str) or not VERSION_RE.match(version):
            return None
        path = self.root / version / META_FILE
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        try:
            ok = (meta["version"] == version and len(meta["app"]["sha256"]) == 64
                  and len(meta["merged"]["sha256"]) == 64)
        except (KeyError, TypeError):
            ok = False
        if not ok:
            log.warning("Metadatos rotos en %s: no la muestro", path)
            return None
        return meta

    def ota_target(self) -> Optional[Dict[str, Any]]:
        try:
            data = json.loads((self.root / TARGET_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("version"), str):
            return None
        return data

    def list_versions(self) -> List[Dict[str, Any]]:
        if not self.root.is_dir():
            return []
        target = self.ota_target()
        metas = []
        for child in self.root.iterdir():
            if child.is_dir() and VERSION_RE.match(child.name):
                meta = self.load_meta(child.name)
                if meta is not None:
                    metas.append(meta)
        metas.sort(key=lambda meta: parse_version(meta["version"]), reverse=True)
        return [self.entry(meta, target) for meta in metas]

    @staticmethod
    def file_key(meta: Dict[str, Any]) -> str:
        return meta["app"]["sha256"][:FILE_KEY_CHARS]

    def files_base(self, meta: Dict[str, Any]) -> str:
        return f"{self.files_prefix}/{meta['version']}/{self.file_key(meta)}"

    def entry(self, meta: Dict[str, Any], target: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        version = meta["version"]
        base = self.files_base(meta)
        is_target = bool(target) and target.get("version") == version
        app, merged = meta["app"], meta["merged"]
        return {
            "version": version,
            "date": meta.get("date") or meta.get("uploaded_at"),
            "changelog": meta.get("changelog", ""),
            "size": app["size"],
            "sha256": app["sha256"],
            "manifest_url": f"{base}/{MANIFEST_FILE}",
            "ota_url": f"{base}/{APP_FILE}",
            "is_ota_target": is_target,
            "board": meta.get("board"),
            "chip_family": meta.get("chip_family", self.chip_family),
            "uploaded_at": meta.get("uploaded_at"),
            "build": meta.get("build", {}),
            # A dónde le pregunta este firmware por actualizaciones (CONFIG_OTA_URL).
            "ota_check_url": meta.get("ota_check_url"),
            "app_info": {key: app.get(key) for key in ("project_name", "idf_version", "compile_time")},
            "files": {
                "app": {"url": f"{base}/{APP_FILE}", "size": app["size"], "sha256": app["sha256"]},
                "merged": {"url": f"{base}/{MERGED_FILE}", "size": merged["size"], "sha256": merged["sha256"]},
                "manifest": {"url": f"{base}/{MANIFEST_FILE}"},
            },
            "device_url": self.device_url(target["file"]) if is_target and target.get("file") else None,
        }

    def device_url(self, filename: str) -> Optional[str]:
        return self.device_ota_base_url + filename if self.device_ota_base_url else None

    def public_file(self, version: str, key: str, name: str) -> Optional[Path]:
        if not VERSION_RE.match(version or "") or not FILE_KEY_RE.match(key or "") or name not in PUBLIC_FILES:
            return None
        meta = self.load_meta(version)
        if meta is None or not hmac.compare_digest(key, self.file_key(meta)):
            return None
        return safe_resolve(self.root, f"{version}/{name}", {".bin", ".json"})

    # ------------------------------------------------------------------ subida
    def begin_upload(self) -> UploadStaging:
        return UploadStaging(self.root / STAGING_DIR / uuid.uuid4().hex, self.limits)

    def cleanup_staging(self) -> None:
        """Borra subidas que quedaron a medias (al arrancar no hay ninguna en curso)."""
        shutil.rmtree(self.root / STAGING_DIR, ignore_errors=True)

    async def finish_upload(self, staging: UploadStaging) -> Dict[str, Any]:
        staging.finish_part()
        missing = [KIND_LABELS[kind] for kind in ("merged", "app", "version") if kind not in staging.parts]
        if missing:
            raise FirmwareError("Faltan archivos: " + ", ".join(missing) + ".")
        empty = [KIND_LABELS[kind] for kind, part in staging.parts.items() if part.size == 0]
        if empty:
            raise FirmwareError("Llegaron vacíos: " + ", ".join(empty) + ".")
        declared = parse_version_json(staging.version_raw or b"", self.board)
        self.check_declared_ota_url(declared["ota_url"])
        meta = await asyncio.to_thread(self._describe, staging, declared)
        async with self._lock:
            final = self.root / declared["version"]
            if final.exists():
                raise FirmwareConflict(
                    f"Ya existe la versión {declared['version']}. Las versiones no se pisan: "
                    "compilá una con un número más alto."
                )
            await asyncio.to_thread(self._commit, staging, final, meta)
            target = self.ota_target()
        log.info("Firmware %s subido (app %s bytes, sha256 %s)", meta["version"], meta["app"]["size"], meta["app"]["sha256"])
        return self.entry(meta, target)

    def check_declared_ota_url(self, declared: Optional[str]) -> None:
        """La URL de OTA de version.json tiene que ser la de este servidor."""
        expected = self.expected_ota_url
        if not expected:
            raise FirmwareError(
                "El Studio no sabe cuál es la URL de OTA de este servidor, así que no puede controlar a quién le "
                "va a preguntar el firmware por actualizaciones. Definí CLAWDIN_DOMAIN (o STUDIO_EXPECTED_OTA_URL) "
                "y reiniciá el Studio.",
                status=503,
            )
        if declared is None:
            raise FirmwareError(
                "version.json no dice a qué servidor le pregunta este firmware por actualizaciones (falta "
                f"ota_url). Compilalo en GitHub Actions con la variable CLAWDIN_OTA_URL = {expected}."
            )
        if declared != expected:
            raise FirmwareError(
                f"Este firmware le pregunta por actualizaciones a {declared} y este servidor es {expected}. "
                "Si lo instalás, Clawdin deja de hablar con tu servidor y ese otro le puede mandar cualquier "
                f"firmware (volver atrás pide grabarlo por USB). Compilalo con CLAWDIN_OTA_URL = {expected}."
            )

    def _describe(self, staging: UploadStaging, declared: Dict[str, Any]) -> Dict[str, Any]:
        version = declared["version"]
        app_path, merged_path = staging.path("app"), staging.path("merged")
        app_size, merged_size = staging.parts["app"].size, staging.parts["merged"].size

        with open(app_path, "rb") as handle:
            app_info = parse_app_image(handle.read(APP_DESC_OFFSET + APP_DESC_SIZE), "app", self.chip_id)
        if app_info.version != version:
            raise FirmwareError(
                f"La app dice ser la versión {app_info.version!r} y version.json dice {version!r}. Tienen que "
                "coincidir: si no, el aparato bajaría la misma actualización en cada encendido. Revisá "
                "PROJECT_VER en el build."
            )
        # version.json ya dijo la URL; que la app compilada la tenga de verdad.
        if not file_contains(app_path, ota_url_marker(declared["ota_url"])):
            raise FirmwareError(
                f"La app no tiene adentro la URL de OTA {declared['ota_url']}: version.json dice una cosa y el "
                "firmware otra. Subí los archivos de un mismo build de la CI."
            )

        with open(merged_path, "rb") as merged, open(app_path, "rb") as app:
            head = merged.read(PARTITION_TABLE_OFFSET + 96 * PARTITION_ENTRY.size)
            check_image_header(head, "merged", self.chip_id)
            partitions = parse_partition_table(head)
            if not partitions:
                raise FirmwareError(
                    "merged: no encuentro la tabla de particiones en 0x8000. ¿Es merged-binary.bin "
                    "(la imagen completa para grabar en 0x0)?"
                )
            apps = sorted((p for p in partitions if p.type == PARTITION_TYPE_APP), key=lambda p: p.offset)
            slot, merged_app = None, None
            for partition in apps:
                merged.seek(partition.offset)
                candidate = merged.read(APP_DESC_OFFSET + APP_DESC_SIZE)
                if candidate[:1] == bytes([ESP_IMAGE_MAGIC]):
                    slot, merged_app = partition, parse_app_image(candidate, "merged", self.chip_id)
                    break
            if slot is None:
                raise FirmwareError("merged: la imagen completa no trae ninguna app en sus particiones.")
            if merged_app.version != version:
                raise FirmwareError(
                    f"merged: la app de la imagen completa es la versión {merged_app.version!r} y version.json "
                    f"dice {version!r}. Subí los dos archivos del mismo build."
                )
            if app_size > slot.size:
                raise FirmwareError(
                    f"La app ({app_size} bytes) no entra en la partición {slot.label} ({slot.size} bytes)."
                )
            merged.seek(slot.offset)
            contains_app = merged_size >= slot.offset + app_size and _same_bytes(merged, app, app_size)

        if not contains_app:
            raise FirmwareError(
                f"merged: la app que trae la imagen completa (partición {slot.label}) no es igual a la app para el "
                "OTA, aunque digan la misma versión. Subí los dos archivos del mismo build: si no, por USB y por "
                "OTA se instalaría firmware distinto (por ejemplo, de la otra variante de la placa)."
            )
        return {
            "schema": SCHEMA_VERSION,
            "version": version,
            "board": declared["board"],
            "chip_family": self.chip_family,
            "date": declared["date"],
            "uploaded_at": _utc_now(),
            "changelog": declared["changelog"],
            "build": declared["build"],
            "ota_check_url": declared["ota_url"],
            "app": {"file": APP_FILE, "size": app_size, "sha256": staging.parts["app"].sha256, **app_info.describe()},
            "merged": {
                "file": MERGED_FILE, "size": merged_size, "sha256": staging.parts["merged"].sha256,
                "app_offset": slot.offset, "app_partition": slot.label, "contains_app": contains_app,
            },
        }

    def _commit(self, staging: UploadStaging, final: Path, meta: Dict[str, Any]) -> None:
        manifest = {
            "name": "Clawdin",
            "version": meta["version"],
            "new_install_prompt_erase": True,
            "builds": [{"chipFamily": self.chip_family, "parts": [{"path": MERGED_FILE, "offset": 0}]}],
        }
        atomic_write_json(staging.dir / MANIFEST_FILE, manifest)
        atomic_write_json(staging.dir / META_FILE, meta)
        os.rename(staging.dir, final)  # atómico: la versión aparece entera
        fsync_dir(self.root)

    # ------------------------------------------------------------------ OTA
    async def set_ota_target(self, version: Optional[str], board: Optional[str] = None) -> Dict[str, Any]:
        async with self._lock:
            if version is None:
                await asyncio.to_thread(self._unpublish, None)
                with contextlib.suppress(FileNotFoundError):
                    os.unlink(self.root / TARGET_FILE)
                log.info("OTA: ya no se ofrece ninguna versión")
                return {"version": None, "board": None, "file": None, "device_url": None, "updated_at": _utc_now()}
            if not isinstance(version, str) or not VERSION_RE.match(version):
                raise FirmwareError("Mandá {\"version\": \"1.2.0\"} con una versión subida (o null para no ofrecer ninguna).")
            meta = self.load_meta(version)
            if meta is None:
                raise FirmwareNotFound(f"No existe la versión {version}.")
            if board is not None and board != meta["board"]:
                raise FirmwareError(f"La versión {version} es para {meta['board']}, no para {board}.")
            # Se subió cuando el server tenía otra URL de OTA (o antes de controlarla).
            check_url = meta.get("ota_check_url")
            if not self.expected_ota_url or check_url != self.expected_ota_url:
                raise FirmwareError(
                    f"La versión {version} le pregunta por actualizaciones a {check_url or 'una URL que no se sabe'} "
                    f"y este servidor es {self.expected_ota_url or '(sin URL de OTA configurada)'}: no la ofrezco."
                )
            filename = await asyncio.to_thread(self._publish, meta)
            target = {
                "version": version,
                "board": meta["board"],
                "file": filename,
                "sha256": meta["app"]["sha256"],
                "updated_at": _utc_now(),
            }
            await asyncio.to_thread(atomic_write_json, self.root / TARGET_FILE, target)
        log.info("OTA: se ofrece %s como %s", version, filename)
        return {**target, "device_url": self.device_url(filename), "ota_url": f"{self.files_base(meta)}/{APP_FILE}"}

    def _publish(self, meta: Dict[str, Any]) -> str:
        """Deja app.bin en data/bin como <board>_<versión>.bin y saca las otras del mismo modelo."""
        source = self.root / meta["version"] / APP_FILE
        expected = meta["app"]["sha256"]
        if _sha256_file(source) != expected:
            raise FirmwareError(
                f"El app.bin guardado de la versión {meta['version']} no coincide con su sha256: "
                "no lo ofrezco. Subí esa versión de nuevo con otro número.",
                status=500,
            )
        filename = f"{meta['board']}_{meta['version']}.bin"
        destination = self.ota_bin_dir / filename
        if not (destination.is_file() and _sha256_file(destination) == expected):
            atomic_copy(source, destination)
        self._unpublish(keep=filename)
        return filename

    def _unpublish(self, keep: Optional[str]) -> None:
        """Borra de data/bin lo que el OTA ofrecería para nuestros modelos, salvo ``keep``."""
        if not self.ota_bin_dir.is_dir():
            return
        models = {self.board}
        previous = self.ota_target()
        if previous and isinstance(previous.get("board"), str):
            models.add(previous["board"])
        if keep:
            models.add(upstream_model_of(keep) or self.board)
        for path in self.ota_bin_dir.iterdir():
            name = path.name
            if name == keep or not path.is_file():
                continue
            leftover = name.startswith(".") and name.endswith(".tmp") and any(name.startswith(f".{m}_") for m in models)
            if upstream_model_of(name) in models or leftover:
                with contextlib.suppress(FileNotFoundError):
                    path.unlink()
                log.info("OTA: saco %s de %s", name, self.ota_bin_dir)

    def sync_ota_target(self) -> Optional[str]:
        """Al arrancar: que data/bin tenga la versión elegida (por si se borró el volumen)."""
        target = self.ota_target()
        if not target:
            return None
        meta = self.load_meta(target["version"])
        if meta is None:
            log.warning("OTA: la versión elegida %s ya no existe; no se ofrece nada", target["version"])
            return None
        try:
            self._publish(meta)
        except (FirmwareError, OSError) as exc:
            log.error("OTA: no pude dejar lista la versión %s: %s", target["version"], exc)
            return None
        return target["version"]
