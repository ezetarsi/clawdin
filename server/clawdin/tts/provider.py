"""Proveedor TTS de xiaozhi-esp32-server con la voz de robotito de Clawdin.

Este modulo solo se puede importar dentro del servidor (necesita
``core.providers.tts.base``). El servidor no lo carga directo: carga
``core/providers/tts/clawdin_robot.py``, que es el puente de
``server_plugin/clawdin_robot.py``. Ver README.md.

Contrato con el servidor (igual que ``edge.py``):

* ``text_to_speak(text, None)`` devuelve los bytes del audio (cuando
  ``delete_audio: true``, el default del servidor).
* ``text_to_speak(text, ruta)`` escribe el audio en ``ruta`` y devuelve None.
* ``audio_file_type`` le dice al servidor como decodificarlo. Aca es ``"wav"``
  (PCM 16 bits mono 24 kHz), que pydub lee sin pasar por ffmpeg; el servidor
  despues lo remuestrea a ``conn.sample_rate`` y lo codifica en Opus.

Configuracion (bloque ``TTS`` de ``data/.config.yaml``):

    ClawdinRobotTTS:
      type: clawdin_robot
      preset: timido_tomas        # o cangrejito_tomas, "A", "B", ...
      output_dir: tmp/
      # opcionales:
      # preset_overrides: {ring_mix: 0.2, pitch_semitones: 8}
      # voice: es-AR-TomasNeural  # pisa la voz del preset
      # rate: "+5%"               # o 5
      # pitch: "+0Hz"             # o 0
      # trim_silence: true
      # lead_silence_ms: 50
      # tail_silence_ms: 200
      # cache_size: 64            # 0 lo apaga
      # proxy: http://...

La voz elegida en Clawdin Studio (``voice_preset`` de su settings.json, ver
``clawdin.studio_api.settings_store``) le gana a ``CLAWDIN_TTS_PRESET`` y a
``preset``. Se lee en cada frase: cambiarla no necesita reiniciar el server.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, Optional

import numpy as np

from config.logger import setup_logging
from core.providers.tts.base import TTSProviderBase

from clawdin.tts.edge_synth import (
    DEFAULT_LEAD_MS,
    DEFAULT_TAIL_MS,
    EDGE_SAMPLE_RATE,
    WavCache,
    encode_wav,
    synthesize_robot,
)
from clawdin.tts.robot_voice import DEFAULT_PRESET_NAME, RobotVoicePreset, get_preset
from clawdin.studio_api.settings_store import read_active_voice_preset

TAG = __name__
logger = setup_logging()

PRESET_ENV_VAR = "CLAWDIN_TTS_PRESET"
PROVIDER_TYPE = "clawdin_robot"

# Compartido entre conexiones: el servidor crea un proveedor por conexion.
_SHARED_CACHE = WavCache(max_items=64)

_SILENT_WAV_MS = 60.0


def _as_bool(value: Any, default: bool) -> bool:
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "si", "sí", "on")


def restore_spanish_marks(text: str) -> str:
    """Cierra los "¡" y "¿" que quedaron abiertos.

    El servidor le saca a cada frase la puntuacion del final ("!" y "." si,
    "?" no), pero deja la de apertura: "¡Hola!" llega como "¡Hola". Cerrarla
    ayuda a que Edge le ponga la entonacion de exclamacion o de pregunta.
    """
    text = text.rstrip()
    if text.count("¡") > text.count("!"):
        text += "!"
    if text.count("¿") > text.count("?"):
        text += "?"
    return text


def _edge_value(value: Any, unit: str, field: str) -> Optional[str]:
    """Acepta 5, "5", "+5" o "+5%" (o "Hz") y devuelve el formato de Edge."""
    if value is None or value == "":
        return None
    text = str(value).strip()
    if text.endswith(unit):
        text = text[: -len(unit)]
    if not re.fullmatch(r"[+-]?\d+(\.0+)?", text):
        raise ValueError(f"{field} inválido para Edge TTS: {value!r} (ejemplo: +5{unit})")
    return f"{int(float(text)):+d}{unit}"


class ClawdinRobotTTSProvider(TTSProviderBase):
    """Edge TTS + efecto de robotito, frase por frase."""

    def __init__(self, config: Dict[str, Any], delete_audio_file: bool):
        super().__init__(config, delete_audio_file)
        self.audio_file_type = "wav"

        preset_name = (
            os.environ.get(PRESET_ENV_VAR) or config.get("preset") or DEFAULT_PRESET_NAME
        )
        preset = get_preset(preset_name)

        overrides: Dict[str, Any] = dict(config.get("preset_overrides") or {})
        voice = config.get("private_voice") or config.get("voice")
        if voice:
            overrides["voice"] = str(voice)
        rate = _edge_value(config.get("rate"), "%", "rate")
        if rate:
            overrides["rate"] = rate
        pitch = _edge_value(config.get("pitch"), "Hz", "pitch")
        if pitch:
            overrides["tts_pitch"] = pitch
        self.preset: RobotVoicePreset = preset.with_overrides(**overrides)
        self._overrides = overrides
        self._configured_preset = self.preset
        self._studio_presets: Dict[str, RobotVoicePreset] = {}
        self._studio_problem: Optional[str] = None

        # Mismos nombres que edge.py, por si alguien los mira.
        self.voice = self.preset.voice
        self.edge_rate = self.preset.rate
        self.edge_pitch = self.preset.tts_pitch
        self._use_preset(self._current_preset(), announce=False)

        self.proxy: Optional[str] = config.get("proxy") or None
        self.trim_silence = _as_bool(config.get("trim_silence"), True)
        self.lead_silence_ms = float(config.get("lead_silence_ms", DEFAULT_LEAD_MS))
        self.tail_silence_ms = float(config.get("tail_silence_ms", DEFAULT_TAIL_MS))

        cache_size = int(config.get("cache_size", _SHARED_CACHE.max_items))
        self._cache: Optional[WavCache] = _SHARED_CACHE if cache_size > 0 else None
        if cache_size > _SHARED_CACHE.max_items:
            _SHARED_CACHE.max_items = cache_size

        logger.bind(tag=TAG).info(
            f"Voz de Clawdin: preset {self.preset.name} ({self.preset.voice} "
            f"{self.preset.rate} {self.preset.tts_pitch}, "
            f"{self.preset.pitch_semitones:+g} semitonos)"
        )

    def _current_preset(self) -> RobotVoicePreset:
        """La voz elegida en Clawdin Studio, si hay una válida; si no, la de la config."""
        name = read_active_voice_preset()
        if not name:
            return self._configured_preset
        preset = self._studio_presets.get(name)
        if preset is None:
            try:
                preset = get_preset(name).with_overrides(**self._overrides)
            except ValueError as exc:  # UnknownPresetError también es ValueError
                if self._studio_problem != name:
                    self._studio_problem = name
                    logger.bind(tag=TAG).warning(
                        f"Clawdin Studio pide la voz {name!r}, que no sirve ({exc}); sigo con "
                        f"{self._configured_preset.name}"
                    )
                return self._configured_preset
            self._studio_presets[name] = preset
        return preset

    def _use_preset(self, preset: RobotVoicePreset, announce: bool = True) -> None:
        if preset == self.preset:
            return
        self.preset = preset
        self.voice, self.edge_rate, self.edge_pitch = preset.voice, preset.rate, preset.tts_pitch
        if announce:
            logger.bind(tag=TAG).info(f"Voz de Clawdin: ahora {preset.name} (elegida en Clawdin Studio)")

    def _cache_key(self, text: str):
        return (text, self.preset, self.trim_silence, self.lead_silence_ms, self.tail_silence_ms)

    async def render_wav(self, text: str) -> bytes:
        """WAV de una frase con la voz de Clawdin (usa el cache si puede)."""
        self._use_preset(self._current_preset())
        if not any(ch.isalnum() for ch in text or ""):
            # Solo puntuacion o vacio: Edge no devuelve audio y el servidor
            # reintentaria 5 veces. Mandamos un silencio cortito.
            silence = np.zeros(int(EDGE_SAMPLE_RATE * _SILENT_WAV_MS / 1000.0), dtype=np.float32)
            return encode_wav(silence, EDGE_SAMPLE_RATE)

        text = restore_spanish_marks(text)
        key = self._cache_key(text)
        if self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                return cached

        pcm, sample_rate = await synthesize_robot(
            text,
            self.preset,
            trim=self.trim_silence,
            lead_ms=self.lead_silence_ms,
            tail_ms=self.tail_silence_ms,
            proxy=self.proxy,
            timeout=self.tts_timeout,
        )
        wav = encode_wav(pcm, sample_rate)
        if self._cache is not None:
            self._cache.put(key, wav)
        return wav

    async def text_to_speak(self, text, output_file):
        try:
            wav = await self.render_wav(text)
        except Exception as exc:
            raise Exception(f"Clawdin TTS falló: {exc}") from exc

        if not output_file:
            return wav

        directory = os.path.dirname(output_file)
        if directory:
            os.makedirs(directory, exist_ok=True)
        partial = output_file + ".part"
        try:
            with open(partial, "wb") as handle:
                handle.write(wav)
            os.replace(partial, output_file)
        finally:
            if os.path.exists(partial):
                os.remove(partial)
        return None


# Nombre que busca core.utils.tts.create_instance.
TTSProvider = ClawdinRobotTTSProvider
