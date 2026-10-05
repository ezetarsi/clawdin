"""Efecto "robotito tipo Wall-E" para la voz de Clawdin.

Es la misma cadena que ``design/voz/generar_muestras.py`` (la que se uso para
elegir la voz), pero pensada para correr en el servidor frase por frase:

* ``apply_robot_voice`` es una funcion pura: misma entrada, misma salida, y el
  largo de la salida es igual al de la entrada.
* Cada frase arranca y termina exactamente en cero (fundido corto), asi que se
  pueden encadenar frases sin clics.
* El nivel de salida se normaliza por energia de la parte hablada (modo
  ``"rms"``) y un limitador con anticipacion garantiza que no haya picos por
  encima de ``ceiling``. Asi todas las frases suenan igual de fuerte, cosa que
  la normalizacion por pico de la referencia no garantiza.

Orden de la cadena (identico a la referencia):
PitchShift -> modulacion en anillo -> Bitcrush -> Chorus -> Chorus rapido
("warble") -> Delay corto (comb) -> HighpassFilter -> LowpassFilter ->
Compressor -> Gain -> nivel de salida -> fundidos.
"""

from __future__ import annotations

import dataclasses
import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Union

import numpy as np
from pedalboard import (
    Bitcrush,
    Chorus,
    Compressor,
    Delay,
    Gain,
    HighpassFilter,
    LowpassFilter,
    Pedalboard,
    PitchShift,
)

__all__ = [
    "DEFAULT_PRESET_NAME",
    "LEVEL_MODES",
    "PRESETS",
    "PRESET_ALIASES",
    "RobotVoicePreset",
    "UnknownPresetError",
    "active_rms",
    "apply_robot_voice",
    "get_preset",
    "list_presets",
]

DEFAULT_PRESET_NAME = "timido_tomas"
LEVEL_MODES = ("rms", "peak", "none")

# Formatos que acepta Edge TTS.
_RATE_RE = re.compile(r"^[+-]\d{1,3}%$")
_PITCH_RE = re.compile(r"^[+-]\d{1,4}Hz$")

# Medicion del nivel de la parte hablada.
_RMS_FRAME_MS = 20.0
_RMS_GATE_DB = -35.0  # cuadros a mas de 35 dB por debajo del mas fuerte no cuentan
_SILENCE_RMS = 1e-6
_LIMITER_LOOKAHEAD_MS = 4.0


class UnknownPresetError(ValueError):
    """El nombre de preset no existe."""


@dataclass(frozen=True)
class RobotVoicePreset:
    """Todo lo que define una voz de Clawdin: la voz de Edge y el efecto.

    Los valores por defecto son los de la referencia elegida
    (``0_referencia_wall_e_3``) y los parametros fijos de
    ``generar_muestras.py``.
    """

    name: str
    label: str = ""
    tag: str = ""  # letra o numero del archivo de muestras ("0", "A", ...)

    # Edge TTS
    voice: str = "es-AR-TomasNeural"
    rate: str = "+0%"
    tts_pitch: str = "+0Hz"

    # Cadena de efectos
    pitch_semitones: float = 7.0
    ring_hz: float = 65.0
    ring_mix: float = 0.32
    bit_depth: float = 10.0  # 0 apaga el bitcrush
    chorus_mix: float = 0.25
    warble_mix: float = 0.0
    comb_mix: float = 0.22
    highpass_hz: float = 280.0
    lowpass_hz: float = 8000.0

    # Parametros fijos de la referencia
    chorus_rate_hz: float = 1.2
    chorus_depth: float = 0.2
    chorus_delay_ms: float = 6.0
    warble_rate_hz: float = 5.0
    warble_depth: float = 0.12
    warble_delay_ms: float = 4.0
    comb_delay_ms: float = 9.0
    comb_feedback: float = 0.45
    compressor_threshold_db: float = -18.0
    compressor_ratio: float = 3.0
    gain_db: float = 3.0

    # Nivel de salida
    level_mode: str = "rms"  # "rms" (parejo entre frases), "peak" (como la referencia) o "none"
    # Energia de la parte hablada, en dBFS. -18 es la mediana de las muestras
    # de referencia normalizadas por pico (entre -19.4 y -16.4 segun preset).
    target_rms_db: float = -18.0
    ceiling: float = 0.89  # pico maximo (lo mismo que normalizaba la referencia)
    max_gain_db: float = 24.0  # para no levantar ruido en frases casi mudas

    # Bordes de cada frase
    fade_in_ms: float = 3.0
    fade_out_ms: float = 10.0
    tail_ms: float = 120.0  # relleno interno para que los efectos terminen de procesar

    def __post_init__(self) -> None:
        problems = []
        if not self.name or not isinstance(self.name, str):
            problems.append("el nombre no puede estar vacío")
        if not isinstance(self.voice, str) or not self.voice:
            problems.append("falta la voz de Edge")
        if not isinstance(self.rate, str) or not _RATE_RE.match(self.rate):
            problems.append(f"rate {self.rate!r} tiene que ser tipo '+5%'")
        if not isinstance(self.tts_pitch, str) or not _PITCH_RE.match(self.tts_pitch):
            problems.append(f"tts_pitch {self.tts_pitch!r} tiene que ser tipo '+0Hz'")
        for field_name in ("ring_mix", "chorus_mix", "warble_mix", "comb_mix"):
            value = getattr(self, field_name)
            if not 0.0 <= float(value) <= 1.0:
                problems.append(f"{field_name} tiene que estar entre 0 y 1 (vale {value})")
        if not -24.0 <= float(self.pitch_semitones) <= 24.0:
            problems.append("pitch_semitones tiene que estar entre -24 y 24")
        if not (float(self.bit_depth) == 0.0 or 1.0 <= float(self.bit_depth) <= 32.0):
            problems.append("bit_depth tiene que ser 0 (apagado) o estar entre 1 y 32")
        if float(self.ring_hz) < 0.0:
            problems.append("ring_hz no puede ser negativo")
        if not 0.0 <= float(self.comb_feedback) < 1.0:
            problems.append("comb_feedback tiene que estar entre 0 y 1 (sin incluir 1)")
        if float(self.highpass_hz) < 0.0 or float(self.lowpass_hz) <= float(self.highpass_hz):
            problems.append("lowpass_hz tiene que ser mayor que highpass_hz")
        if self.level_mode not in LEVEL_MODES:
            problems.append(f"level_mode tiene que ser uno de {', '.join(LEVEL_MODES)}")
        if not 0.0 < float(self.ceiling) <= 1.0:
            problems.append("ceiling tiene que estar entre 0 y 1")
        for field_name in ("fade_in_ms", "fade_out_ms", "tail_ms", "max_gain_db"):
            if float(getattr(self, field_name)) < 0.0:
                problems.append(f"{field_name} no puede ser negativo")
        if problems:
            raise ValueError(f"Preset de voz {self.name!r} inválido: " + "; ".join(problems))

    def with_overrides(self, **overrides) -> "RobotVoicePreset":
        """Copia del preset con algunos campos cambiados (valida los nombres)."""
        if not overrides:
            return self
        valid = {f.name for f in dataclasses.fields(self)}
        unknown = sorted(set(overrides) - valid)
        if unknown:
            raise ValueError(
                "Campos de preset desconocidos: " + ", ".join(unknown)
                + ". Válidos: " + ", ".join(sorted(valid))
            )
        return dataclasses.replace(self, **overrides)

    def edge_params(self) -> Dict[str, str]:
        """Argumentos para ``edge_tts.Communicate``."""
        return {"voice": self.voice, "rate": self.rate, "pitch": self.tts_pitch}


def _preset(tag, name, label, voice, rate, tts_pitch, pitch, ring_hz, ring_mix,
            bits, chorus, comb, lowpass, warble) -> RobotVoicePreset:
    # Mismo orden de columnas que la tabla V de generar_muestras.py.
    return RobotVoicePreset(
        name=name, label=label, tag=tag, voice=voice, rate=rate, tts_pitch=tts_pitch,
        pitch_semitones=pitch, ring_hz=ring_hz, ring_mix=ring_mix, bit_depth=bits,
        chorus_mix=chorus, comb_mix=comb, lowpass_hz=lowpass, warble_mix=warble,
    )


_PRESET_LIST = [
    # Referencia Wall-E 3 (la primera que eligió el usuario).
    _preset("0", "wall_e_3", "Referencia Wall-E 3",
            "es-AR-TomasNeural", "+5%", "+0Hz", 7, 65, 0.32, 10, 0.25, 0.22, 8000, 0),
    # Las mas tiernas de generar_muestras.py (A a F).
    _preset("A", "cangrejito_tomas", "Cangrejito (Tomás)",
            "es-AR-TomasNeural", "+8%", "+20Hz", 8, 70, 0.25, 11, 0.25, 0.18, 8000, 0),
    _preset("B", "bebe_robot_tomas", "Bebé robot (Tomás)",
            "es-AR-TomasNeural", "-5%", "+30Hz", 10, 80, 0.18, 12, 0.20, 0.12, 8000, 0.45),
    _preset("C", "cangrejito_mateo_uy", "Cangrejito (Mateo, Uruguay)",
            "es-UY-MateoNeural", "+8%", "+20Hz", 8, 70, 0.25, 11, 0.25, 0.18, 8000, 0),
    _preset("D", "tierna_valentina_uy", "Tierna (Valentina, Uruguay)",
            "es-UY-ValentinaNeural", "+5%", "+15Hz", 5, 70, 0.22, 12, 0.25, 0.15, 8000, 0.3),
    _preset("E", "burbujita_elena", "Burbujita (Elena)",
            "es-AR-ElenaNeural", "+5%", "+25Hz", 6, 90, 0.20, 12, 0.35, 0.12, 8000, 0.35),
    _preset("F", "timido_tomas", "Tímido (Tomás): la voz elegida",
            "es-AR-TomasNeural", "-10%", "+15Hz", 7, 50, 0.15, 12, 0.20, 0.10, 6500, 0.25),
    # Nuevas para explorar algo mas "inocente": menos metal (anillo mas agudo y
    # mas suave), menos bitcrush, un poco de vibrato de juguete y agudos mas
    # redondeados.
    _preset("G", "chiquitin_tomas", "Chiquitín (Tomás): agudito y suave",
            "es-AR-TomasNeural", "+0%", "+35Hz", 9, 110, 0.12, 12, 0.20, 0.10, 7000, 0.30),
    _preset("H", "pompita_elena", "Pompita (Elena): dulce, casi sin metal",
            "es-AR-ElenaNeural", "+0%", "+20Hz", 4, 120, 0.12, 0, 0.30, 0.08, 7000, 0.25),
    _preset("I", "juguete_valentina_uy", "Juguete a cuerda (Valentina, Uruguay)",
            "es-UY-ValentinaNeural", "+3%", "+25Hz", 6, 100, 0.15, 12, 0.25, 0.15, 6500, 0.15),
]

PRESETS: Dict[str, RobotVoicePreset] = {p.name: p for p in _PRESET_LIST}


def _normalize_key(name: str) -> str:
    return re.sub(r"[\s\-]+", "_", str(name).strip().lower())


def _build_aliases() -> Dict[str, str]:
    aliases: Dict[str, str] = {"referencia": "wall_e_3", "default": DEFAULT_PRESET_NAME}
    for preset in _PRESET_LIST:
        tag = preset.tag.lower()
        aliases[tag] = preset.name
        aliases[f"{tag}_{preset.name}"] = preset.name
    # Nombre de archivo original de la referencia.
    aliases["0_referencia_wall_e_3"] = "wall_e_3"
    return aliases


PRESET_ALIASES: Dict[str, str] = _build_aliases()


def list_presets() -> List[str]:
    """Nombres de todos los presets, en el orden de las muestras."""
    return [p.name for p in _PRESET_LIST]


def get_preset(name: Union[str, RobotVoicePreset, None] = None) -> RobotVoicePreset:
    """Busca un preset por nombre, letra ("A") o nombre de archivo de muestra.

    No distingue mayusculas, y acepta guiones o espacios en lugar de "_".
    ``None`` o "" devuelven el preset por defecto (``timido_tomas``).
    """
    if isinstance(name, RobotVoicePreset):
        return name
    if name is None or str(name).strip() == "":
        return PRESETS[DEFAULT_PRESET_NAME]
    key = _normalize_key(name)
    key = PRESET_ALIASES.get(key, key)
    try:
        return PRESETS[key]
    except KeyError:
        raise UnknownPresetError(
            f"No existe el preset de voz {name!r}. Opciones: {', '.join(list_presets())}"
        ) from None


# ---------------------------------------------------------------------------
# Procesamiento
# ---------------------------------------------------------------------------


def _as_mono_float32(pcm) -> np.ndarray:
    x = np.asarray(pcm)
    if x.dtype == np.int16:
        x = x.astype(np.float32) / 32768.0
    elif x.dtype == np.int32:
        x = x.astype(np.float32) / 2147483648.0
    elif x.dtype == np.uint8:
        x = (x.astype(np.float32) - 128.0) / 128.0
    x = x.astype(np.float32, copy=False)
    if x.ndim == 2:
        # (canales, muestras) o (muestras, canales): el eje corto son los canales.
        channel_axis = 0 if x.shape[0] <= x.shape[1] else 1
        x = x.mean(axis=channel_axis)
    elif x.ndim != 1:
        raise ValueError("pcm tiene que ser mono (1 dimensión) o (canales, muestras)")
    return np.nan_to_num(x, nan=0.0, posinf=1.0, neginf=-1.0).astype(np.float32, copy=False)


def _ring_modulate(x: np.ndarray, sample_rate: int, freq_hz: float, mix: float) -> np.ndarray:
    # Igual que ringmod() de la referencia; la fase arranca en 0 en cada frase,
    # asi que la salida es deterministica.
    t = np.arange(x.shape[0], dtype=np.float64) / float(sample_rate)
    carrier = np.sin(2.0 * np.pi * float(freq_hz) * t).astype(np.float32)
    return (x * (1.0 - mix) + x * carrier * mix).astype(np.float32)


def _build_chain(preset: RobotVoicePreset, sample_rate: int) -> Pedalboard:
    nyquist_safe = 0.45 * sample_rate
    plugins = []
    if preset.bit_depth:
        plugins.append(Bitcrush(bit_depth=float(preset.bit_depth)))
    if preset.chorus_mix:
        plugins.append(Chorus(rate_hz=preset.chorus_rate_hz, depth=preset.chorus_depth,
                              centre_delay_ms=preset.chorus_delay_ms, mix=preset.chorus_mix))
    if preset.warble_mix:
        plugins.append(Chorus(rate_hz=preset.warble_rate_hz, depth=preset.warble_depth,
                              centre_delay_ms=preset.warble_delay_ms, mix=preset.warble_mix))
    if preset.comb_mix:
        plugins.append(Delay(delay_seconds=preset.comb_delay_ms / 1000.0,
                             feedback=preset.comb_feedback, mix=preset.comb_mix))
    highpass = min(float(preset.highpass_hz), nyquist_safe * 0.5)
    lowpass = min(float(preset.lowpass_hz), nyquist_safe)
    if highpass > 0:
        plugins.append(HighpassFilter(cutoff_frequency_hz=highpass))
    plugins.append(LowpassFilter(cutoff_frequency_hz=lowpass))
    plugins.append(Compressor(threshold_db=preset.compressor_threshold_db,
                              ratio=preset.compressor_ratio))
    plugins.append(Gain(gain_db=preset.gain_db))
    return Pedalboard(plugins)


def active_rms(pcm: np.ndarray, sample_rate: int, gate_db: float = _RMS_GATE_DB) -> float:
    """RMS de la parte con voz (ignora silencios y colas)."""
    x = np.asarray(pcm, dtype=np.float64)
    if x.size == 0:
        return 0.0
    frame = max(1, int(round(sample_rate * _RMS_FRAME_MS / 1000.0)))
    count = x.size // frame
    if count == 0:
        return float(np.sqrt(np.mean(x * x)))
    frames = x[: count * frame].reshape(count, frame)
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    loudest = float(rms.max())
    if loudest <= _SILENCE_RMS:
        return 0.0
    threshold = max(loudest * 10.0 ** (gate_db / 20.0), _SILENCE_RMS)
    active = rms[rms >= threshold]
    return float(np.sqrt(np.mean(active * active)))


def _moving_min(values: np.ndarray, radius: int) -> np.ndarray:
    padded = np.pad(values, radius, mode="edge")
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * radius + 1)
    return windows.min(axis=1)


def _moving_mean(values: np.ndarray, radius: int) -> np.ndarray:
    width = 2 * radius + 1
    padded = np.pad(values, radius, mode="edge").astype(np.float64)
    cumsum = np.concatenate(([0.0], np.cumsum(padded)))
    return (cumsum[width:] - cumsum[:-width]) / width


def _limit(y: np.ndarray, sample_rate: int, ceiling: float) -> np.ndarray:
    """Limitador con anticipacion: baja la ganancia suavemente antes de cada pico.

    Para cada muestra la ganancia suavizada es un promedio de minimos que
    incluyen la ganancia necesaria en esa muestra, asi que nunca queda por
    encima de ``ceiling``.
    """
    magnitude = np.abs(y)
    if magnitude.size == 0 or float(magnitude.max()) <= ceiling:
        return y
    needed = np.minimum(1.0, ceiling / np.maximum(magnitude, 1e-12))
    radius = max(1, int(round(sample_rate * _LIMITER_LOOKAHEAD_MS / 1000.0)))
    gain = _moving_mean(_moving_min(needed, radius), radius // 2)
    return (y * gain).astype(np.float32)


def _apply_level(y: np.ndarray, sample_rate: int, preset: RobotVoicePreset) -> np.ndarray:
    if preset.level_mode == "peak":
        peak = float(np.abs(y).max()) if y.size else 0.0
        y = y / max(1e-6, peak) * preset.ceiling
    elif preset.level_mode == "rms":
        rms = active_rms(y, sample_rate)
        if rms > _SILENCE_RMS:
            gain = 10.0 ** (preset.target_rms_db / 20.0) / rms
            gain = min(gain, 10.0 ** (preset.max_gain_db / 20.0))
            y = y * np.float32(gain)
    return _limit(y.astype(np.float32), sample_rate, preset.ceiling)


def _apply_fades(y: np.ndarray, sample_rate: int, fade_in_ms: float, fade_out_ms: float) -> np.ndarray:
    n = y.shape[0]
    if n == 0:
        return y
    n_in = min(int(round(sample_rate * fade_in_ms / 1000.0)), n // 2)
    n_out = min(int(round(sample_rate * fade_out_ms / 1000.0)), n - n_in)
    y = y.copy()
    if n_in > 0:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(n_in) / n_in)
        y[:n_in] *= ramp.astype(np.float32)  # la primera muestra queda en 0 exacto
    if n_out > 0:
        ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(n_out) / n_out)
        y[n - n_out:] *= ramp[::-1].astype(np.float32)  # la ultima muestra queda en 0 exacto
    return y


def apply_robot_voice(
    pcm,
    sample_rate: int,
    preset: Union[str, RobotVoicePreset, None] = DEFAULT_PRESET_NAME,
) -> np.ndarray:
    """Aplica la voz de robotito a un bloque de audio mono (una frase).

    Args:
        pcm: audio mono float32 en [-1, 1] (tambien acepta int16 o
            ``(canales, muestras)``, que se mezcla a mono).
        sample_rate: frecuencia de muestreo en Hz (Edge TTS entrega 24000).
        preset: nombre de preset (ver ``list_presets()``) o un
            ``RobotVoicePreset``.

    Returns:
        ``np.ndarray`` float32 mono del mismo largo que la entrada, sin NaN,
        con picos <= ``preset.ceiling`` y con la primera y la ultima muestra en
        cero.
    """
    voice = get_preset(preset)
    sample_rate = int(sample_rate)
    if sample_rate <= 0:
        raise ValueError("sample_rate tiene que ser positivo")
    x = _as_mono_float32(pcm)
    n = x.shape[0]
    if n == 0:
        return np.zeros(0, dtype=np.float32)

    # Relleno al final para que el pitch shifter y los efectos procesen bien
    # el final de la frase; despues se recorta al largo original.
    tail = int(round(sample_rate * voice.tail_ms / 1000.0))
    work = np.concatenate([x, np.zeros(tail, dtype=np.float32)]) if tail else x.copy()

    if voice.pitch_semitones:
        work = Pedalboard([PitchShift(semitones=float(voice.pitch_semitones))])(work, sample_rate)
        work = np.asarray(work, dtype=np.float32).reshape(-1)
    if voice.ring_mix:
        work = _ring_modulate(work, sample_rate, voice.ring_hz, float(voice.ring_mix))
    work = _build_chain(voice, sample_rate)(work, sample_rate)
    work = np.asarray(work, dtype=np.float32).reshape(-1)[:n]
    work = np.nan_to_num(work, nan=0.0, posinf=0.0, neginf=0.0)

    out = _apply_level(work, sample_rate, voice)
    out = _apply_fades(out, sample_rate, voice.fade_in_ms, voice.fade_out_ms)
    return np.clip(out, -voice.ceiling, voice.ceiling).astype(np.float32)
