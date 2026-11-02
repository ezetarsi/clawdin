"""Configuración de la API de Clawdin Studio, desde variables de entorno.

Ninguna clave va escrita en archivos: el token sale de ``STUDIO_TOKEN``.

| Variable | Para qué | Default |
|---|---|---|
| ``STUDIO_TOKEN`` | Token Bearer de la API (obligatorio, 32 caracteres o más) | — |
| ``STUDIO_DATA_DIR`` | Carpeta de datos del Studio (obligatoria) | — |
| ``STUDIO_SETTINGS_FILE`` | Archivo de ajustes, si no va en la carpeta de datos | ``$STUDIO_DATA_DIR/settings.json`` |
| ``STUDIO_OTA_BIN_DIR`` | Carpeta ``data/bin`` de xiaozhi-server (lo que ofrece el OTA) | ``$STUDIO_DATA_DIR/../bin`` |
| ``STUDIO_DEVICE_STATUS_FILE`` | Lo que contó el aparato la última vez que se conectó (lo escribe xiaozhi-server) | ``$STUDIO_DATA_DIR/../device/status.json`` |
| ``STUDIO_STATIC_DIR`` | La página del Studio | ``<repo>/studio`` |
| ``STUDIO_SAMPLES_DIR`` | Muestras de voz ya grabadas | ``<repo>/design/voz/muestras_preset`` si existe |
| ``STUDIO_ORIGIN`` | Orígenes permitidos para CORS, separados por coma | sólo el mismo origen |
| ``STUDIO_TRUSTED_PROXIES`` | Redes de los proxies (Caddy) cuyo ``X-Forwarded-For`` se cree; ``none`` para ninguno | sólo loopback |
| ``STUDIO_HOST`` / ``STUDIO_PORT`` | Dónde escucha | ``0.0.0.0`` / ``8080`` |
| ``STUDIO_MAX_FIRMWARE_MB`` | Tamaño máximo de la imagen completa | ``16`` |
| ``STUDIO_BOARD`` | ``BOARD_TYPE`` que reporta el firmware (el OTA de xiaozhi busca por eso) | ``clawdin-amoled-1.75`` |
| ``STUDIO_EXPECTED_OTA_URL`` | La URL de OTA que tiene que traer adentro el firmware que se sube | la de ``CLAWDIN_VISION_URL`` o ``CLAWDIN_DOMAIN`` |
| ``CLAWDIN_TTS_PRESET`` | La voz cuando el Studio no eligió ninguna | ``timido_tomas`` |
| ``CLAWDIN_VISION_URL`` / ``CLAWDIN_DOMAIN`` | La URL que el OTA le da al aparato y la URL de OTA de este servidor | — |
| ``STUDIO_VOICE_WS_URL`` | El websocket de xiaozhi-server para hablar desde el navegador (``none`` lo apaga) | ``ws://xiaozhi:8000/xiaozhi/v1/`` |
| ``STUDIO_VOICE_OTA_URL`` | El OTA de xiaozhi-server, que da el token del aparato virtual (``none``: sin token) | ``http://xiaozhi:8003/xiaozhi/ota/`` |
| ``STUDIO_VOICE_DEVICE_ID`` | El ``Device-Id`` del aparato virtual del Studio | ``02:00:00:c1:a7:d1`` |
| ``STUDIO_VOICE_MAX_SECONDS`` / ``STUDIO_VOICE_IDLE_SECONDS`` | Duración máxima de una charla y cuánto aguanta sin actividad | ``600`` / ``120`` |

Sin ``STUDIO_EXPECTED_OTA_URL`` ni ``CLAWDIN_DOMAIN`` (o ``CLAWDIN_VISION_URL``) el Studio
no acepta firmware: no tiene contra qué controlar a quién le va a preguntar el aparato.
"""

from __future__ import annotations

import ipaddress
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Tuple, Union
from urllib.parse import urlsplit

from .settings_store import SETTINGS_FILE_ENV, SETTINGS_FILE_NAME

__all__ = ["ConfigError", "StudioConfig", "MIN_TOKEN_LENGTH", "DEFAULT_BOARD"]

REPO_ROOT = Path(__file__).resolve().parents[3]  # server/clawdin/studio_api -> repo (en Docker, /opt/clawdin)
MIN_TOKEN_LENGTH = 32
DEFAULT_BOARD = "clawdin-amoled-1.75"
BOARD_RE = re.compile(r"^[a-z0-9.-]{1,64}$")  # la misma regla que xiaozhi para BOARD_TYPE
MiB = 1024 * 1024

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
# Sólo loopback: cualquier otro proxy se declara (deploy/docker-compose.yml pone las
# redes de Docker, donde sólo Caddy llega al Studio). Creerle a toda la red local
# dejaría que alguien de la LAN se invente una IP por pedido y esquive el bloqueo.
DEFAULT_TRUSTED_PROXIES = ("127.0.0.0/8", "::1/128")
VISION_PATH = "/mcp/vision/explain"
# Hablar desde el navegador (voice_bridge.py): el Studio entra a xiaozhi-server por la
# red interna de Docker, como un aparato más (no pasa por Caddy ni por su filtro de Device-Id).
DEFAULT_VOICE_WS_URL = "ws://xiaozhi:8000/xiaozhi/v1/"
DEFAULT_VOICE_OTA_URL = "http://xiaozhi:8003/xiaozhi/ota/"
# Una MAC "administrada localmente" (el 02 del principio): nunca es la de un aparato
# de verdad. En los logs de xiaozhi aparece como el Device-Id del Studio.
DEFAULT_VOICE_DEVICE_ID = "02:00:00:c1:a7:d1"
VOICE_WS_URL_RE = re.compile(r"^wss?://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/+=-]*)?$")
VOICE_HTTP_URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/+=-]*)?$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9:_.-]{1,64}$")
_OFF = ("none", "ninguno", "off", "-")
# La misma regla que tools/ci/overlay.sh para CLAWDIN_OTA_URL (va adentro del firmware).
OTA_URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/+=-]*)?$")


class ConfigError(ValueError):
    """La configuración no sirve (el mensaje dice qué falta)."""


def _parse_networks(raw: str) -> Tuple[Network, ...]:
    text = raw.strip()
    if text.lower() in ("none", "ninguno", "-"):
        return ()
    networks = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        try:
            networks.append(ipaddress.ip_network(item, strict=False))
        except ValueError:
            raise ConfigError(f"STUDIO_TRUSTED_PROXIES: {item!r} no es una red válida (ejemplo: 172.16.0.0/12)") from None
    return tuple(networks)


def _parse_origins(raw: str) -> Tuple[str, ...]:
    origins = []
    for item in raw.split(","):
        item = item.strip().rstrip("/")
        if not item:
            continue
        parts = urlsplit(item)
        if parts.scheme not in ("http", "https") or not parts.netloc or parts.path or parts.query:
            raise ConfigError(f"STUDIO_ORIGIN: {item!r} tiene que ser un origen como https://studio.ejemplo.com")
        origins.append(f"{parts.scheme}://{parts.netloc.lower()}")
    return tuple(origins)


def _vision_url(env: Mapping[str, str]) -> Optional[str]:
    """``server.vision_explain`` de config.example.yaml: ``CLAWDIN_VISION_URL`` o
    ``https://CLAWDIN_DOMAIN/mcp/vision/explain``."""
    vision = (env.get("CLAWDIN_VISION_URL") or "").strip()
    if not vision:
        domain = (env.get("CLAWDIN_DOMAIN") or "").strip()
        if not domain:
            return None
        vision = f"https://{domain}{VISION_PATH}"
    return vision if VISION_PATH in vision else None


def _device_ota_base(env: Mapping[str, str]) -> Optional[str]:
    """La base de la URL que arma el OTA de xiaozhi (core/api/ota_handler.py).

    El server toma ``server.vision_explain`` y le cambia ``/mcp/vision/explain``
    por ``/xiaozhi/ota/download/<archivo>``.
    """
    vision = _vision_url(env)
    return vision.replace(VISION_PATH, "/xiaozhi/ota/download/") if vision else None


def _expected_ota_url(env: Mapping[str, str]) -> Optional[str]:
    """La URL de OTA de este servidor: la que tiene que traer compilada el firmware.

    ``STUDIO_EXPECTED_OTA_URL`` si está; si no, la misma base que la descarga del
    OTA con ``/xiaozhi/ota/`` (``https://CLAWDIN_DOMAIN/xiaozhi/ota/`` en el VPS,
    ``http://<IP>:8003/xiaozhi/ota/`` en la red local con ``CLAWDIN_VISION_URL``).
    """
    explicit = (env.get("STUDIO_EXPECTED_OTA_URL") or "").strip()
    if explicit:
        return explicit
    vision = _vision_url(env)
    return vision.replace(VISION_PATH, "/xiaozhi/ota/") if vision else None


@dataclass(frozen=True)
class StudioConfig:
    token: str = field(repr=False)
    data_dir: Path
    ota_bin_dir: Optional[Path] = None
    settings_file: Optional[Path] = None
    device_status_file: Optional[Path] = None
    static_dir: Optional[Path] = None
    samples_dir: Optional[Path] = None
    allowed_origins: Tuple[str, ...] = ()
    trusted_proxies: Tuple[Network, ...] = ()
    host: str = "0.0.0.0"
    port: int = 8080
    board: str = DEFAULT_BOARD
    chip_family: str = "ESP32-S3"
    max_merged_bytes: int = 16 * MiB
    max_app_bytes: int = 8 * MiB
    max_version_json_bytes: int = 64 * 1024
    auth_max_failures: int = 10
    auth_window_seconds: float = 600.0
    device_ota_base_url: Optional[str] = None
    expected_ota_url: Optional[str] = None
    # Hablar desde el navegador. Sin voice_ws_url la sección Hablar no se puede usar
    # (el default de la clase, para los tests; from_env pone el de Docker).
    voice_ws_url: Optional[str] = None
    voice_ota_url: Optional[str] = None
    voice_device_id: str = DEFAULT_VOICE_DEVICE_ID
    voice_max_seconds: float = 600.0
    voice_idle_seconds: float = 120.0

    def __post_init__(self) -> None:
        if not isinstance(self.token, str) or len(self.token.strip()) < MIN_TOKEN_LENGTH:
            raise ConfigError(
                f"STUDIO_TOKEN tiene que tener {MIN_TOKEN_LENGTH} caracteres o más (generalo con: openssl rand -hex 32)"
            )
        if self.token != self.token.strip() or any(ord(ch) < 33 or ord(ch) > 126 for ch in self.token):
            raise ConfigError("STUDIO_TOKEN sólo puede tener caracteres ASCII visibles, sin espacios")
        if not BOARD_RE.match(self.board):
            raise ConfigError(f"STUDIO_BOARD inválido: {self.board!r} (minúsculas, dígitos, '.' y '-')")
        if self.expected_ota_url is not None and not OTA_URL_RE.match(self.expected_ota_url):
            raise ConfigError(
                f"La URL de OTA del servidor no sirve: {self.expected_ota_url!r} (revisá STUDIO_EXPECTED_OTA_URL, "
                "CLAWDIN_DOMAIN o CLAWDIN_VISION_URL; ejemplo: https://clawdin.example.com/xiaozhi/ota/)"
            )
        if self.voice_ws_url is not None and not VOICE_WS_URL_RE.match(self.voice_ws_url):
            raise ConfigError(f"STUDIO_VOICE_WS_URL no sirve: {self.voice_ws_url!r} (ejemplo: ws://xiaozhi:8000/xiaozhi/v1/)")
        if self.voice_ota_url is not None and not VOICE_HTTP_URL_RE.match(self.voice_ota_url):
            raise ConfigError(f"STUDIO_VOICE_OTA_URL no sirve: {self.voice_ota_url!r} (ejemplo: http://xiaozhi:8003/xiaozhi/ota/)")
        if not DEVICE_ID_RE.match(self.voice_device_id):
            raise ConfigError(f"STUDIO_VOICE_DEVICE_ID inválido: {self.voice_device_id!r} (letras, dígitos, ':', '_', '.' y '-')")
        if not (self.voice_max_seconds > 0 and self.voice_idle_seconds > 0):
            raise ConfigError("STUDIO_VOICE_MAX_SECONDS y STUDIO_VOICE_IDLE_SECONDS tienen que ser mayores que cero")
        object.__setattr__(self, "data_dir", Path(self.data_dir).resolve())
        if self.ota_bin_dir is None:
            object.__setattr__(self, "ota_bin_dir", self.data_dir.parent / "bin")
        if self.settings_file is None:
            object.__setattr__(self, "settings_file", self.data_dir / SETTINGS_FILE_NAME)
        if self.device_status_file is None:
            object.__setattr__(self, "device_status_file", self.data_dir.parent / "device" / "status.json")
        for name in ("ota_bin_dir", "settings_file", "device_status_file", "static_dir", "samples_dir"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, Path(value).resolve())

    @property
    def firmware_dir(self) -> Path:
        return self.data_dir / "firmware"

    @property
    def voices_cache_dir(self) -> Path:
        return self.data_dir / "voices"

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "StudioConfig":
        env = os.environ if environ is None else environ

        def get(name: str) -> str:
            return (env.get(name) or "").strip()

        token = env.get("STUDIO_TOKEN") or ""
        if not token.strip():
            raise ConfigError("falta STUDIO_TOKEN (generalo con: openssl rand -hex 32)")
        data_dir = get("STUDIO_DATA_DIR")
        if not data_dir:
            raise ConfigError(
                "falta STUDIO_DATA_DIR: la carpeta donde el Studio guarda firmware, muestras y ajustes "
                "(en Docker, /opt/xiaozhi-esp32-server/data/studio, el volumen que comparte con xiaozhi-server)"
            )

        static_dir = Path(get("STUDIO_STATIC_DIR")) if get("STUDIO_STATIC_DIR") else REPO_ROOT / "studio"
        if get("STUDIO_SAMPLES_DIR"):
            samples_dir: Optional[Path] = Path(get("STUDIO_SAMPLES_DIR"))
        else:
            bundled = REPO_ROOT / "design" / "voz" / "muestras_preset"
            samples_dir = bundled if bundled.is_dir() else None

        try:
            port = int(get("STUDIO_PORT") or 8080)
            max_mb = float(get("STUDIO_MAX_FIRMWARE_MB") or 16)
        except ValueError:
            raise ConfigError("STUDIO_PORT y STUDIO_MAX_FIRMWARE_MB tienen que ser números") from None
        if not 0 < port < 65536:
            raise ConfigError(f"STUDIO_PORT fuera de rango: {port}")
        if not 1 <= max_mb <= 64:
            raise ConfigError("STUDIO_MAX_FIRMWARE_MB tiene que estar entre 1 y 64")
        max_merged = int(max_mb * MiB)

        trusted = env.get("STUDIO_TRUSTED_PROXIES")

        def voice_url(name: str, default: str) -> Optional[str]:
            value = get(name) or default
            return None if value.lower() in _OFF else value

        try:
            voice_max = float(get("STUDIO_VOICE_MAX_SECONDS") or 600)
            voice_idle = float(get("STUDIO_VOICE_IDLE_SECONDS") or 120)
        except ValueError:
            raise ConfigError("STUDIO_VOICE_MAX_SECONDS y STUDIO_VOICE_IDLE_SECONDS tienen que ser números") from None
        if not 30 <= voice_max <= 3600 or not 10 <= voice_idle <= voice_max:
            raise ConfigError("STUDIO_VOICE_MAX_SECONDS va de 30 a 3600 y STUDIO_VOICE_IDLE_SECONDS, de 10 a ese máximo")

        return cls(
            token=token,
            data_dir=Path(data_dir),
            ota_bin_dir=Path(get("STUDIO_OTA_BIN_DIR")) if get("STUDIO_OTA_BIN_DIR") else None,
            settings_file=Path(get(SETTINGS_FILE_ENV)) if get(SETTINGS_FILE_ENV) else None,
            device_status_file=Path(get("STUDIO_DEVICE_STATUS_FILE")) if get("STUDIO_DEVICE_STATUS_FILE") else None,
            static_dir=static_dir,
            samples_dir=samples_dir,
            allowed_origins=_parse_origins(get("STUDIO_ORIGIN")),
            trusted_proxies=_parse_networks(trusted if trusted is not None else ",".join(DEFAULT_TRUSTED_PROXIES)),
            host=get("STUDIO_HOST") or "0.0.0.0",
            port=port,
            board=get("STUDIO_BOARD") or DEFAULT_BOARD,
            max_merged_bytes=max_merged,
            max_app_bytes=min(8 * MiB, max_merged),
            device_ota_base_url=_device_ota_base(env),
            expected_ota_url=_expected_ota_url(env),
            voice_ws_url=voice_url("STUDIO_VOICE_WS_URL", DEFAULT_VOICE_WS_URL),
            voice_ota_url=voice_url("STUDIO_VOICE_OTA_URL", DEFAULT_VOICE_OTA_URL),
            voice_device_id=get("STUDIO_VOICE_DEVICE_ID") or DEFAULT_VOICE_DEVICE_ID,
            voice_max_seconds=voice_max,
            voice_idle_seconds=voice_idle,
        )
