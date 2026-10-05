"""Edge TTS + voz de robotito, sin depender de xiaozhi-esp32-server.

Sirve para el proveedor del servidor, para ``render_samples.py`` y para
cualquier otra parte de Clawdin que quiera generar frases con su voz (por
ejemplo respuestas fijas pregrabadas).

Flujo de una frase:
    texto -> Edge TTS (MP3 24 kHz) -> decodificar -> recortar silencios de los
    bordes -> ``apply_robot_voice`` -> WAV PCM 16 bits mono 24 kHz.
"""

from __future__ import annotations

import asyncio
import io
import threading
import wave
from collections import OrderedDict
from typing import Hashable, Optional, Tuple, Union

import numpy as np

import edge_tts

from .robot_voice import RobotVoicePreset, apply_robot_voice, get_preset

__all__ = [
    "EDGE_SAMPLE_RATE",
    "EdgeTTSError",
    "WavCache",
    "decode_audio",
    "decode_wav",
    "encode_wav",
    "fetch_edge_audio",
    "synthesize_robot",
    "synthesize_robot_wav",
    "trim_silence",
]

EDGE_SAMPLE_RATE = 24000
DEFAULT_LEAD_MS = 50.0
DEFAULT_TAIL_MS = 200.0
_SILENCE_THRESHOLD_DB = -40.0  # respecto del pico de la frase
_SILENCE_FLOOR = 10.0 ** (-60.0 / 20.0)


class EdgeTTSError(RuntimeError):
    """Edge TTS no devolvió audio."""


async def fetch_edge_audio(
    text: str,
    voice: str,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    volume: str = "+0%",
    proxy: Optional[str] = None,
    timeout: Optional[float] = None,
) -> bytes:
    """Pide la frase a Edge TTS y devuelve el MP3 tal cual llega."""
    kwargs = {"voice": voice, "rate": rate, "volume": volume, "pitch": pitch}
    if proxy:
        kwargs["proxy"] = proxy
    communicate = edge_tts.Communicate(text, **kwargs)

    async def collect() -> bytes:
        chunks = []
        async for chunk in communicate.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                chunks.append(chunk["data"])
        return b"".join(chunks)

    if timeout and timeout > 0:
        data = await asyncio.wait_for(collect(), timeout)
    else:
        data = await collect()
    if not data:
        raise EdgeTTSError(f"Edge TTS no devolvió audio para {text!r} (voz {voice})")
    return data


def _decode_with_pedalboard(data: bytes) -> Tuple[np.ndarray, int]:
    from pedalboard.io import AudioFile

    with AudioFile(io.BytesIO(data)) as audio_file:
        sample_rate = int(audio_file.samplerate)
        audio = audio_file.read(audio_file.frames)
    return np.asarray(audio, dtype=np.float32).mean(axis=0), sample_rate


def _decode_with_pydub(data: bytes) -> Tuple[np.ndarray, int]:
    from pydub import AudioSegment  # viene con xiaozhi-esp32-server

    segment = AudioSegment.from_file(io.BytesIO(data), parameters=["-nostdin"])
    segment = segment.set_channels(1).set_sample_width(2)
    samples = np.frombuffer(segment.raw_data, dtype=np.int16).astype(np.float32) / 32768.0
    return samples, int(segment.frame_rate)


def decode_audio(data: bytes) -> Tuple[np.ndarray, int]:
    """Decodifica MP3/WAV en memoria a float32 mono. Devuelve ``(pcm, sample_rate)``."""
    if data[:4] == b"RIFF":
        return decode_wav(data)
    try:
        return _decode_with_pedalboard(data)
    except Exception as first_error:  # pragma: no cover - depende de la plataforma
        try:
            return _decode_with_pydub(data)
        except Exception:
            raise first_error


def trim_silence(
    pcm: np.ndarray,
    sample_rate: int,
    lead_ms: float = DEFAULT_LEAD_MS,
    tail_ms: float = DEFAULT_TAIL_MS,
) -> np.ndarray:
    """Deja ``lead_ms`` de silencio antes de la voz y ``tail_ms`` despues.

    Edge agrega ~150 ms de silencio al principio y hasta ~800 ms al final de
    cada frase. Recortarlo baja la latencia de la primera frase y evita pausas
    largas entre frases. Si sobra poco silencio al final se rellena con ceros,
    asi la cola de los efectos (chorus, comb) entra en la frase.
    """
    x = np.asarray(pcm, dtype=np.float32).reshape(-1)
    lead = int(round(sample_rate * max(0.0, lead_ms) / 1000.0))
    tail = int(round(sample_rate * max(0.0, tail_ms) / 1000.0))
    if x.size == 0:
        return x
    magnitude = np.abs(x)
    peak = float(magnitude.max())
    threshold = max(peak * 10.0 ** (_SILENCE_THRESHOLD_DB / 20.0), _SILENCE_FLOOR)
    loud = np.flatnonzero(magnitude > threshold)
    if loud.size == 0:
        return np.zeros(min(x.size, lead + tail), dtype=np.float32)
    start = max(0, int(loud[0]) - lead)
    end = int(loud[-1]) + 1 + tail
    trimmed = x[start:min(end, x.size)]
    missing = end - x.size
    if missing > 0:
        trimmed = np.concatenate([trimmed, np.zeros(missing, dtype=np.float32)])
    return trimmed.astype(np.float32, copy=False)


def encode_wav(pcm: np.ndarray, sample_rate: int) -> bytes:
    """float32 mono -> WAV PCM 16 bits (lo que pydub lee sin ffmpeg)."""
    x = np.clip(np.asarray(pcm, dtype=np.float32).reshape(-1), -1.0, 1.0)
    samples = np.round(x * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(int(sample_rate))
        wav_file.writeframes(samples.tobytes())
    return buffer.getvalue()


def decode_wav(data: bytes) -> Tuple[np.ndarray, int]:
    """WAV PCM 16 bits -> ``(float32 mono, sample_rate)``."""
    with wave.open(io.BytesIO(data), "rb") as wav_file:
        if wav_file.getsampwidth() != 2:
            raise ValueError("Solo se soporta WAV de 16 bits")
        channels = wav_file.getnchannels()
        sample_rate = wav_file.getframerate()
        frames = wav_file.readframes(wav_file.getnframes())
    samples = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples, sample_rate


async def synthesize_robot(
    text: str,
    preset: Union[str, RobotVoicePreset, None] = None,
    *,
    trim: bool = True,
    lead_ms: float = DEFAULT_LEAD_MS,
    tail_ms: float = DEFAULT_TAIL_MS,
    volume: str = "+0%",
    proxy: Optional[str] = None,
    timeout: Optional[float] = None,
) -> Tuple[np.ndarray, int]:
    """Genera una frase con la voz de Clawdin. Devuelve ``(pcm float32, sample_rate)``.

    El decodificado y el efecto corren en un hilo aparte para no trabar el
    event loop del servidor.
    """
    voice = get_preset(preset)
    data = await fetch_edge_audio(
        text, voice.voice, rate=voice.rate, pitch=voice.tts_pitch,
        volume=volume, proxy=proxy, timeout=timeout,
    )

    def process() -> Tuple[np.ndarray, int]:
        pcm, sample_rate = decode_audio(data)
        if trim:
            pcm = trim_silence(pcm, sample_rate, lead_ms, tail_ms)
        return apply_robot_voice(pcm, sample_rate, voice), sample_rate

    return await asyncio.to_thread(process)


async def synthesize_robot_wav(
    text: str,
    preset: Union[str, RobotVoicePreset, None] = None,
    **kwargs,
) -> bytes:
    """Igual que ``synthesize_robot`` pero devuelve el WAV listo."""
    pcm, sample_rate = await synthesize_robot(text, preset, **kwargs)
    return encode_wav(pcm, sample_rate)


class WavCache:
    """LRU chiquito y seguro entre hilos para frases que se repiten ("¡Chau!")."""

    def __init__(self, max_items: int = 64) -> None:
        self.max_items = max(0, int(max_items))
        self._items: "OrderedDict[Hashable, bytes]" = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: Hashable) -> Optional[bytes]:
        if self.max_items == 0:
            return None
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: Hashable, value: bytes) -> None:
        if self.max_items == 0:
            return
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.max_items:
                self._items.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._items.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
