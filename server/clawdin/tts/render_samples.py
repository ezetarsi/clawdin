"""Genera una muestra de cada voz de Clawdin (usa Edge TTS, necesita internet).

Corta el texto en frases, procesa cada una por separado (como hace el
servidor con cada pedazo que le manda al TTS) y las pega. Asi se escucha lo
mismo que va a salir por el parlante: silencios recortados, nivel parejo entre
frases y sin clics en las uniones. Los cortes no son exactamente los del
servidor, que por ejemplo no corta en ".".

Uso (desde D:\\clawdin):
    .venv\\Scripts\\python.exe server\\clawdin\\tts\\render_samples.py
    .venv\\Scripts\\python.exe server\\clawdin\\tts\\render_samples.py --presets wall_e_3,G,H
    .venv\\Scripts\\python.exe server\\clawdin\\tts\\render_samples.py --texto "¡Hola! ¿Qué hacés?" --formato wav
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import time
from pathlib import Path
from typing import List, Optional, Sequence

if __package__ in (None, ""):
    # Ejecutado como archivo suelto: agregar server/ al path.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np

from clawdin.tts.edge_synth import (
    DEFAULT_LEAD_MS,
    DEFAULT_TAIL_MS,
    decode_audio,
    encode_wav,
    fetch_edge_audio,
    trim_silence,
)
from clawdin.tts.robot_voice import (
    RobotVoicePreset,
    active_rms,
    apply_robot_voice,
    get_preset,
    list_presets,
)

DEFAULT_TEXT = (
    "¡Hola! Soy Clawdin. ¿Querés que te ayude con algo? "
    "¡Ja, ja, ja! Ese chiste estuvo buenísimo."
)
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parents[3] / "design" / "voz" / "muestras_preset"
_MAX_PARALLEL_REQUESTS = 3


def split_sentences(text: str) -> List[str]:
    """Corta en frases despues de . ! ? ; : o …"""
    parts = re.split(r"(?<=[.!?;:…])\s+", text.strip())
    return [part.strip() for part in parts if part.strip()]


async def _render_sentence(sentence: str, preset: RobotVoicePreset, semaphore: asyncio.Semaphore):
    async with semaphore:
        started = time.perf_counter()
        data = await fetch_edge_audio(sentence, preset.voice, rate=preset.rate,
                                      pitch=preset.tts_pitch, timeout=30)
        edge_seconds = time.perf_counter() - started
    pcm, sample_rate = decode_audio(data)
    pcm = trim_silence(pcm, sample_rate, DEFAULT_LEAD_MS, DEFAULT_TAIL_MS)
    started = time.perf_counter()
    out = apply_robot_voice(pcm, sample_rate, preset)
    dsp_seconds = time.perf_counter() - started
    return out, sample_rate, edge_seconds, dsp_seconds


def _write(path: Path, pcm: np.ndarray, sample_rate: int) -> None:
    if path.suffix == ".wav":
        path.write_bytes(encode_wav(pcm, sample_rate))
        return
    from pedalboard.io import AudioFile

    with AudioFile(str(path), "w", sample_rate, 1) as handle:
        handle.write(pcm.reshape(1, -1))


async def render_preset(preset: RobotVoicePreset, sentences: Sequence[str], output_dir: Path,
                        audio_format: str, semaphore: asyncio.Semaphore) -> dict:
    results = await asyncio.gather(*(_render_sentence(s, preset, semaphore) for s in sentences))
    sample_rate = results[0][1]
    pieces = [r[0] for r in results]
    audio = np.concatenate(pieces)
    tag = f"{preset.tag}_" if preset.tag else ""
    path = output_dir / f"{tag}{preset.name}.{audio_format}"
    _write(path, audio, sample_rate)
    boundary_jumps = [abs(float(a[-1]) - float(b[0])) for a, b in zip(pieces, pieces[1:])]
    sentence_levels = [20 * np.log10(max(active_rms(p, sample_rate), 1e-9)) for p in pieces]
    return {
        "preset": preset,
        "path": path,
        "seconds": audio.size / sample_rate,
        "edge_seconds": sum(r[2] for r in results),
        "dsp_seconds": sum(r[3] for r in results),
        "peak": float(np.abs(audio).max()),
        "level_spread_db": float(max(sentence_levels) - min(sentence_levels)),
        "max_boundary_jump": max(boundary_jumps, default=0.0),
    }


async def render_all(preset_names: Sequence[str], text: str, output_dir: Path,
                     audio_format: str) -> List[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)
    sentences = split_sentences(text)
    semaphore = asyncio.Semaphore(_MAX_PARALLEL_REQUESTS)
    rows = []
    for name in preset_names:
        preset = get_preset(name)
        row = await render_preset(preset, sentences, output_dir, audio_format, semaphore)
        rows.append(row)
        print(
            f"{row['path'].name:<34} {row['seconds']:5.1f} s  pico {row['peak']:.2f}  "
            f"diferencia de nivel entre frases {row['level_spread_db']:.1f} dB  "
            f"efecto {row['dsp_seconds'] * 1000:.0f} ms  Edge {row['edge_seconds']:.1f} s"
        )
    return rows


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Genera muestras de las voces de Clawdin.")
    parser.add_argument("--presets", default="todos",
                        help="lista separada por comas (nombres o letras) o 'todos'")
    parser.add_argument("--texto", default=DEFAULT_TEXT, help="texto a decir")
    parser.add_argument("--salida", default=str(DEFAULT_OUTPUT_DIR), help="carpeta de salida")
    parser.add_argument("--formato", choices=("mp3", "wav"), default="mp3")
    args = parser.parse_args(argv)

    if args.presets.strip().lower() in ("todos", "all", ""):
        names = list_presets()
    else:
        names = [get_preset(n).name for n in args.presets.split(",") if n.strip()]

    print(f"Generando {len(names)} muestras en {args.salida}")
    asyncio.run(render_all(names, args.texto, Path(args.salida), args.formato))
    return 0


if __name__ == "__main__":
    sys.exit(main())
