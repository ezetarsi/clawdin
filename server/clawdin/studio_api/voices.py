"""Las voces de Clawdin para el Studio: catálogo y muestras para escuchar.

Cada voz es un preset de ``clawdin.tts.robot_voice`` (Edge TTS + efecto de
robotito). La muestra de cada una se busca, en este orden:

1. en el cache del Studio (``$STUDIO_DATA_DIR/voices/<id>-<huella>.mp3``);
2. entre las muestras ya grabadas (``STUDIO_SAMPLES_DIR``, por defecto
   ``design/voz/muestras_preset``, con nombres como ``0_wall_e_3.mp3``);
3. si no está, se genera en el momento con la misma cadena que usa el
   servidor de voz (``edge_synth.synthesize_robot``) y queda en el cache.

La huella sale de los parámetros del preset y del texto: si cambia el efecto,
la muestra se vuelve a generar. Como la URL es pública (``<audio>`` no manda
encabezados), sólo se generan las voces que existen, de a una por vez, y
después de un error se espera un minuto antes de reintentar.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import io
import logging
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .fsutil import atomic_write_bytes

__all__ = ["SAMPLE_TEXT", "SampleUnavailable", "VOICE_INFO", "VoiceSamples", "catalog", "render_sample_mp3"]

log = logging.getLogger("clawdin.studio.voices")

# El mismo texto que render_samples.py (las muestras de design/voz se grabaron con este).
SAMPLE_TEXT = (
    "¡Hola! Soy Clawdin. ¿Querés que te ayude con algo? "
    "¡Ja, ja, ja! Ese chiste estuvo buenísimo."
)
SAMPLE_FORMAT = "mp3"
SAMPLE_RENDER_VERSION = "1"  # subirlo si cambia la forma de armar las muestras
FAILURE_COOLDOWN_SECONDS = 60.0

# Nombre corto y descripción para el Studio. Las voces nuevas que no estén acá
# usan el label del preset.
VOICE_INFO: Dict[str, tuple] = {
    "wall_e_3": ("Wall-E 3", "La primera elegida: Tomás (Argentina) con el robotito clásico."),
    "cangrejito_tomas": ("Cangrejito", "Tomás (Argentina), un poco más agudo y rápido."),
    "bebe_robot_tomas": ("Bebé robot", "Tomás (Argentina), más lento y agudo, con vibrato."),
    "cangrejito_mateo_uy": ("Cangrejito uruguayo", "Mateo (Uruguay) con el efecto del cangrejito."),
    "tierna_valentina_uy": ("Tierna", "Valentina (Uruguay), suave y con vibrato."),
    "burbujita_elena": ("Burbujita", "Elena (Argentina), aguda y burbujeante."),
    "timido_tomas": ("Tímido", "La elegida: Tomás (Argentina), más lento, tímido y opaco."),
    "chiquitin_tomas": ("Chiquitín", "Tomás (Argentina), agudito y suave, casi sin metal."),
    "pompita_elena": ("Pompita", "Elena (Argentina), dulce y sin bitcrush."),
    "juguete_valentina_uy": ("Juguete a cuerda", "Valentina (Uruguay), como un juguete a cuerda."),
}

Renderer = Callable[[str, str], Awaitable[bytes]]


class SampleUnavailable(Exception):
    """No se pudo conseguir la muestra (el mensaje es para el Studio)."""


def _presets():
    from clawdin.tts.robot_voice import PRESETS, list_presets

    return [PRESETS[name] for name in list_presets()]


def sample_url(voice_id: str, prefix: str = "/files/voices") -> str:
    return f"{prefix}/{voice_id}.{SAMPLE_FORMAT}"


def catalog(active: Optional[str] = None, default: Optional[str] = None,
            prefix: str = "/files/voices") -> List[Dict[str, Any]]:
    """La lista de ``GET /api/voices``."""
    voices = []
    for preset in _presets():
        label, description = VOICE_INFO.get(preset.name, (preset.label or preset.name, ""))
        voices.append({
            "id": preset.name,
            "label": label,
            "description": description,
            "sample_url": sample_url(preset.name, prefix),
            "tag": preset.tag,
            "edge_voice": preset.voice,
            "is_default": preset.name == default,
            "is_active": preset.name == active,
        })
    return voices


def fingerprint(preset, text: str) -> str:
    raw = repr((SAMPLE_RENDER_VERSION, dataclasses.astuple(preset), text)).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def encode_mp3(pcm, sample_rate: int) -> bytes:
    import numpy as np
    from pedalboard.io import AudioFile

    buffer = io.BytesIO()
    samples = np.asarray(pcm, dtype=np.float32).reshape(1, -1)
    with AudioFile(buffer, "w", int(sample_rate), 1, format="mp3") as handle:
        handle.write(samples)
    return buffer.getvalue()


async def render_sample_mp3(voice_id: str, text: str = SAMPLE_TEXT) -> bytes:
    """Genera la muestra con Edge TTS y el efecto de Clawdin, frase por frase (como el server)."""
    import numpy as np

    from clawdin.tts.edge_synth import synthesize_robot
    from clawdin.tts.render_samples import split_sentences
    from clawdin.tts.robot_voice import get_preset

    preset = get_preset(voice_id)
    results = await asyncio.gather(*(synthesize_robot(sentence, preset, timeout=30)
                                     for sentence in split_sentences(text)))
    sample_rate = results[0][1]
    audio = np.concatenate([pcm for pcm, _ in results])
    return await asyncio.to_thread(encode_mp3, audio, sample_rate)


class VoiceSamples:
    def __init__(self, cache_dir: Path, bundled_dir: Optional[Path] = None, *,
                 renderer: Optional[Renderer] = None, text: str = SAMPLE_TEXT,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.cache_dir = Path(cache_dir)
        self.bundled_dir = Path(bundled_dir) if bundled_dir else None
        self.renderer: Renderer = renderer or render_sample_mp3
        self.text = text
        self.clock = clock
        self._locks: Dict[str, asyncio.Lock] = {}
        self._render_slot = asyncio.Semaphore(1)
        self._failed_at: Dict[str, float] = {}
        self.renders = 0  # para los tests y los logs

    def known(self, voice_id: str) -> Optional[Any]:
        for preset in _presets():
            if preset.name == voice_id:
                return preset
        return None

    def cached_path(self, preset) -> Path:
        return self.cache_dir / f"{preset.name}-{fingerprint(preset, self.text)}.{SAMPLE_FORMAT}"

    def bundled_path(self, preset) -> Optional[Path]:
        if self.bundled_dir is None:
            return None
        tag = f"{preset.tag}_" if preset.tag else ""
        path = self.bundled_dir / f"{tag}{preset.name}.{SAMPLE_FORMAT}"
        return path if path.is_file() else None

    async def get(self, voice_id: str) -> Path:
        """La ruta de la muestra; la genera si hace falta. KeyError si la voz no existe."""
        preset = self.known(voice_id)
        if preset is None:
            raise KeyError(voice_id)
        cached = self.cached_path(preset)
        if cached.is_file():
            return cached
        bundled = self.bundled_path(preset)
        if bundled is not None:
            return bundled
        lock = self._locks.setdefault(preset.name, asyncio.Lock())
        async with lock:
            if cached.is_file():  # la generó otro pedido mientras esperábamos
                return cached
            failed = self._failed_at.get(preset.name)
            if failed is not None and self.clock() - failed < FAILURE_COOLDOWN_SECONDS:
                raise SampleUnavailable("No pude generar la muestra hace un ratito; probá de nuevo en un minuto.")
            async with self._render_slot:
                try:
                    self.renders += 1
                    data = await self.renderer(preset.name, self.text)
                    if not data:
                        raise ValueError("la muestra salió vacía")
                    await asyncio.to_thread(atomic_write_bytes, cached, data)
                except Exception as exc:  # Edge caído, sin internet, etc.
                    self._failed_at[preset.name] = self.clock()
                    log.warning("No pude generar la muestra de %s: %s", preset.name, exc)
                    raise SampleUnavailable(
                        "No pude generar la muestra (¿el servidor tiene internet para Edge TTS?)."
                    ) from exc
            self._failed_at.pop(preset.name, None)
            log.info("Muestra de %s generada en %s", preset.name, cached)
            return cached
