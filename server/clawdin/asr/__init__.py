"""Reconocimiento de voz de Clawdin: Whisper en la nube (Groq u OpenAI).

* ``whisper_client``: el pedido HTTP a ``/audio/transcriptions`` (compatible con
  OpenAI), sin depender del servidor. Usable desde cualquier parte.
* ``provider``: proveedor ASR para xiaozhi-esp32-server (sólo dentro del servidor).

``provider`` no se importa acá a propósito: necesita el código del servidor.
"""

from .whisper_client import (
    DEFAULT_IGNORED_PHRASES,
    DEFAULT_PROMPT,
    TranscriptionError,
    WhisperClient,
    WhisperSettings,
    pcm16_to_wav,
)

__all__ = [
    "DEFAULT_IGNORED_PHRASES",
    "DEFAULT_PROMPT",
    "TranscriptionError",
    "WhisperClient",
    "WhisperSettings",
    "pcm16_to_wav",
]
