"""Proveedor ASR de xiaozhi-esp32-server para Clawdin (Whisper en Groq u OpenAI).

Este módulo sólo se puede importar dentro del servidor (necesita
``core.providers.asr.base``). El servidor no lo carga directo: carga
``core/providers/asr/clawdin_asr.py``, que es el puente de
``server_plugin/clawdin_asr.py``. Ver README.md.

Configuración (bloque ``ASR`` de ``data/.config.yaml``):

    ClawdinASR:
      type: clawdin_asr
      base_url: https://api.groq.com/openai/v1/audio/transcriptions
      model_name: whisper-large-v3-turbo
      api_key: ${GROQ_API_KEY}     # o la clave; vacío = variable de entorno del proveedor
      language: es                 # "" = que adivine
      output_dir: tmp/
      # opcionales: prompt, temperature, timeout, connect_timeout, max_retries,
      # response_format, extra_fields, ignored_phrases, ignored_fragments, proxy
"""

from __future__ import annotations

import os
from typing import List, Optional, Tuple

from config.logger import setup_logging
from core.providers.asr.base import ASRProviderBase
from core.providers.asr.dto.dto import InterfaceType

from clawdin.asr.whisper_client import (
    TranscriptionError,
    WhisperClient,
    WhisperSettings,
    iter_settings_summary,
    pcm16_to_wav,
)

TAG = __name__
logger = setup_logging()

PROVIDER_TYPE = "clawdin_asr"


class ClawdinASRProvider(ASRProviderBase):
    def __init__(self, config: dict, delete_audio_file: bool):
        super().__init__()
        self.interface_type = InterfaceType.NON_STREAM
        self.settings = WhisperSettings.from_config(config or {})
        self.client = WhisperClient(self.settings)
        self.output_dir = str((config or {}).get("output_dir") or "tmp/")
        self.delete_audio_file = delete_audio_file
        os.makedirs(self.output_dir, exist_ok=True)
        logger.bind(tag=TAG).info("ASR de Clawdin: " + ", ".join(iter_settings_summary(self.settings)))

    def requires_file(self) -> bool:
        # El WAV se arma en memoria; la base sólo escribe un archivo si delete_audio es false.
        return False

    async def speech_to_text(
        self,
        opus_data: List[bytes],
        session_id: str,
        artifacts: Optional[ASRProviderBase.AudioArtifacts] = None,
    ) -> Tuple[Optional[str], Optional[str]]:
        if artifacts is None or not artifacts.pcm_bytes:
            return "", None
        file_path = artifacts.file_path
        try:
            wav_bytes = pcm16_to_wav(artifacts.pcm_bytes, sample_rate=16000)
            raw = await self.client.transcribe_raw(wav_bytes)
            text = self.client.clean(raw)
            if raw and not text:
                logger.bind(tag=TAG).info(f"Transcripción descartada (ruido o alucinación): {raw!r}")
            return text, file_path
        except TranscriptionError as exc:
            logger.bind(tag=TAG).error(f"Falló el reconocimiento de voz: {exc}")
            return "", file_path
        except Exception as exc:  # nunca tirar: la base espera (texto, ruta)
            logger.bind(tag=TAG).error(f"Error inesperado en el reconocimiento de voz: {exc!r}")
            return "", file_path

    async def close(self):
        try:
            await self.client.aclose()
        finally:
            await super().close()


# Nombre que busca core/utils/asr.py::create_instance.
ASRProvider = ClawdinASRProvider
