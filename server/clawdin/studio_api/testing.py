"""Ayudas para los tests del Studio: imágenes ESP32 falsas pero bien formadas, config y clientes.

Las imágenes respetan los formatos reales de ESP-IDF (``esp_image_header_t``,
``esp_image_segment_header_t``, ``esp_app_desc_t`` y la tabla de particiones),
así la validación del Studio se prueba igual que con un build de verdad.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import struct
from pathlib import Path
from typing import Any, AsyncIterator, Dict, Optional, Tuple

from .firmware import APP_DESC_MAGIC, CHIP_IDS, PARTITION_ENTRY, PARTITION_MAGIC, PARTITION_TABLE_OFFSET

TOKEN = "prueba-0123456789abcdef0123456789abcdef"  # 38 caracteres; sólo para tests
BOARD = "clawdin-amoled-1.75"
# La URL de OTA del server de los tests (CLAWDIN_DOMAIN=clawdin.example.com): la
# que traen compilada las apps de make_app_image y el ota_url de version_json.
OTA_URL = "https://clawdin.example.com/xiaozhi/ota/"
S3 = CHIP_IDS["ESP32-S3"]
APP_OFFSET = 0x20000
APP_PARTITION_SIZE = 0x3F0000

# xiaozhi-esp32 partitions/v2/16m.csv
PARTITIONS = (
    ("nvs", 0x01, 0x02, 0x9000, 0x4000),
    ("otadata", 0x01, 0x00, 0xD000, 0x2000),
    ("phy_init", 0x01, 0x01, 0xF000, 0x1000),
    ("ota_0", 0x00, 0x10, APP_OFFSET, APP_PARTITION_SIZE),
    ("ota_1", 0x00, 0x11, APP_OFFSET + APP_PARTITION_SIZE, APP_PARTITION_SIZE),
    ("assets", 0x01, 0x82, 0x800000, 0x800000),
)


def image_header(chip_id: int = S3, segments: int = 1) -> bytes:
    # magic, segment_count, spi_mode, spi_speed/size, entry_addr, wp_pin, spi_pin_drv[3],
    # chip_id, min_chip_rev, min_chip_rev_full, max_chip_rev_full, reserved[4], hash_appended
    return struct.pack("<BBBBIB3sHBHH4sB", 0xE9, segments, 2, 0x4F, 0x40375000, 0xEE, b"\x00\x00\x00",
                       chip_id, 0, 0, 99, b"\x00" * 4, 1)


def app_desc(version: str, project: str = "xiaozhi", idf: str = "v6.1", magic: int = APP_DESC_MAGIC) -> bytes:
    elf = hashlib.sha256(version.encode()).digest()
    return struct.pack(
        "<IIII32s32s16s16s32s32sHHB3s72s", magic, 0, 0, 0, version.encode(), project.encode(),
        b"12:00:00", b"Oct  4 2026", idf.encode(), elf, 0, 0, 16, b"\x00" * 3, b"\x00" * 72,
    )


def make_app_image(version: str, *, chip_id: int = S3, size: int = 8192, project: str = "xiaozhi",
                   magic: int = APP_DESC_MAGIC, seed: bytes = b"", ota_url: Optional[str] = OTA_URL) -> bytes:
    """Una app de ESP-IDF mínima: cabecera, un segmento con esp_app_desc_t, la URL de
    OTA como texto terminado en cero (como CONFIG_OTA_URL en .rodata) y relleno."""
    head = image_header(chip_id) + struct.pack("<II", 0x3C000020, size - 32) + app_desc(version, project, magic=magic)
    if ota_url is not None:
        head += b"\x00" + ota_url.encode("ascii") + b"\x00"
    filler = bytearray()
    counter = 0
    while len(head) + len(filler) < size:
        filler += hashlib.sha256(seed + version.encode() + counter.to_bytes(4, "little")).digest()
        counter += 1
    return (head + bytes(filler))[:size]


def partition_table(entries=PARTITIONS) -> bytes:
    table = b"".join(
        PARTITION_ENTRY.pack(PARTITION_MAGIC, ptype, subtype, offset, size, label.encode(), 0)
        for label, ptype, subtype, offset, size in entries
    )
    return table + b"\xff" * 32


def make_merged_image(app: bytes, *, chip_id: int = S3, app_offset: int = APP_OFFSET,
                      with_table: bool = True) -> bytes:
    """Lo que arma ``idf.py merge-bin``: bootloader en 0x0, tabla en 0x8000, app en su partición."""
    bootloader = image_header(chip_id) + b"\x00" * 1000
    image = bytearray(b"\xff" * (app_offset + len(app)))
    image[0:len(bootloader)] = bootloader
    if with_table:
        table = partition_table()
        image[PARTITION_TABLE_OFFSET:PARTITION_TABLE_OFFSET + len(table)] = table
    image[app_offset:app_offset + len(app)] = app
    return bytes(image)


def version_json(version: str, **extra: Any) -> bytes:
    """El version.json de la CI (``ota_url=None`` lo deja sin URL de OTA)."""
    data = {"version": version, "board": BOARD, "date": "2026-10-04T12:00:00Z",
            "changelog": f"Cambios de la {version}", "ota_url": OTA_URL, **extra}
    return json.dumps(data).encode("utf-8")


def build(version: str, *, app_version: Optional[str] = None, app_ota_url: Optional[str] = OTA_URL,
          **extra: Any) -> Dict[str, bytes]:
    """Los tres archivos de un build: {"merged", "app", "version_json"}."""
    app = make_app_image(app_version or version, ota_url=app_ota_url)
    return {"merged": make_merged_image(app), "app": app, "version_json": version_json(version, **extra)}


def file_key(app: bytes) -> str:
    """La clave de la ruta pública del firmware (/files/firmware/<versión>/<clave>/...)."""
    return hashlib.sha256(app).hexdigest()[:32]


def form_for(files: Dict[str, bytes]):
    from aiohttp import FormData

    names = {"merged": "merged-binary.bin", "app": "xiaozhi.bin", "version_json": "version.json"}
    form = FormData()
    for field, data in files.items():
        content_type = "application/json" if field == "version_json" else "application/octet-stream"
        form.add_field(field, data, filename=names.get(field, field), content_type=content_type)
    return form


def auth(token: str = TOKEN) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_config(root: Path, **overrides: Any):
    from .config import StudioConfig

    root = Path(root)
    values: Dict[str, Any] = {
        "token": TOKEN,
        "data_dir": root / "data" / "studio",
        "static_dir": root / "static",
        "samples_dir": None,
        "trusted_proxies": (),
        "device_ota_base_url": "https://clawdin.example.com/xiaozhi/ota/download/",
        "expected_ota_url": OTA_URL,
    }
    values.update(overrides)
    return StudioConfig(**values)


@contextlib.asynccontextmanager
async def studio_client(config, **kwargs: Any) -> AsyncIterator[Any]:
    from aiohttp.test_utils import TestClient, TestServer

    from .app import create_app

    kwargs.setdefault("environ", {})
    app = create_app(config, **kwargs)
    async with TestClient(TestServer(app)) as client:
        yield client


def edge_like_mp3(seconds: float = 0.9, f0: float = 150.0, sample_rate: int = 24000) -> bytes:
    """Un MP3 como los de Edge: silencio, una "voz" con armónicos y silencio largo al final."""
    import io

    import numpy as np
    from pedalboard.io import AudioFile

    n = int(sample_rate * seconds)
    t = np.arange(n) / sample_rate
    voiced = sum((0.7 ** k) * np.sin(2 * np.pi * k * f0 * t) for k in range(1, 12))
    envelope = np.clip(np.sin(2 * np.pi * 3.0 * t), 0.0, None) ** 0.5
    x = 0.5 * voiced / np.abs(voiced).max() * envelope
    x = np.concatenate([np.zeros(int(sample_rate * 0.15)), x, np.zeros(int(sample_rate * 0.8))]).astype(np.float32)
    buffer = io.BytesIO()
    with AudioFile(buffer, "w", sample_rate, 1, format="mp3") as handle:
        handle.write(x.reshape(1, -1))
    return buffer.getvalue()


def fake_edge_communicate(audio: bytes):
    """Una clase que reemplaza a ``edge_tts.Communicate`` y anota cada pedido en ``.calls``."""
    calls = []

    class FakeCommunicate:
        def __init__(self, text, voice="", **kwargs):
            calls.append({"text": text, "voice": voice, **kwargs})

        async def stream(self):
            for start in range(0, len(FakeCommunicate.audio), 2048):
                yield {"type": "audio", "data": FakeCommunicate.audio[start:start + 2048]}

    FakeCommunicate.audio = audio
    FakeCommunicate.calls = calls
    return FakeCommunicate


async def raw_request(host: str, port: int, raw_path: str, method: str = "GET",
                      headers: Optional[Dict[str, str]] = None) -> Tuple[int, bytes]:
    """Manda la línea de pedido tal cual (sin que el cliente normalice ".." ni "%2e")."""
    reader, writer = await asyncio.open_connection(host, port)
    lines = [f"{method} {raw_path} HTTP/1.1", f"Host: {host}:{port}", "Connection: close"]
    lines += [f"{name}: {value}" for name, value in (headers or {}).items()]
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
    await writer.drain()
    data = await reader.read()
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    status_line, _, rest = data.partition(b"\r\n")
    status = int(status_line.split()[1]) if status_line.startswith(b"HTTP/") else 0
    body = rest.partition(b"\r\n\r\n")[2]
    return status, body
