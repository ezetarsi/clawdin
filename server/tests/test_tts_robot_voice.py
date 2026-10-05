"""Tests del efecto de robotito (sin red)."""

import ast
import sys
from pathlib import Path

import numpy as np
import pytest

SERVER_DIR = Path(__file__).resolve().parents[1]
if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))

from clawdin.tts.robot_voice import (  # noqa: E402
    DEFAULT_PRESET_NAME,
    PRESETS,
    RobotVoicePreset,
    UnknownPresetError,
    active_rms,
    apply_robot_voice,
    get_preset,
    list_presets,
)

SR = 24000
REFERENCE_SCRIPT = SERVER_DIR.parent / "design" / "voz" / "generar_muestras.py"


def speechlike(sr=SR, seconds=1.2, f0=140.0, seed=0, gain=0.5):
    """Senal parecida a una frase: armonicos con entonacion, silabas y silencios."""
    rng = np.random.default_rng(seed)
    n = int(sr * seconds)
    t = np.arange(n) / sr
    freq = f0 * (1.0 + 0.05 * np.sin(2 * np.pi * 3.0 * t))
    phase = 2 * np.pi * np.cumsum(freq) / sr
    voiced = sum((0.8 ** k) * np.sin(k * phase) for k in range(1, 16))
    syllables = np.clip(np.sin(2 * np.pi * 4.0 * t), 0.0, None) ** 0.5
    x = voiced / np.abs(voiced).max() * syllables + rng.standard_normal(n) * 0.02 * syllables
    x = np.concatenate([np.zeros(int(0.1 * sr)), x, np.zeros(int(0.2 * sr))])
    return (gain * x / np.abs(x).max()).astype(np.float32)


def spectral_centroid(x, sr=SR):
    spectrum = np.abs(np.fft.rfft(x.astype(np.float64))) ** 2
    freqs = np.fft.rfftfreq(x.size, 1.0 / sr)
    return float((freqs * spectrum).sum() / spectrum.sum())


def db(value):
    return 20 * np.log10(max(value, 1e-12))


# --- presets -----------------------------------------------------------------


def test_default_preset_is_the_chosen_voice():
    # El usuario eligió F, el tímido (Tomás), como voz por defecto.
    preset = get_preset(None)
    assert DEFAULT_PRESET_NAME == "timido_tomas"
    assert preset.name == "timido_tomas"
    assert (preset.voice, preset.rate, preset.tts_pitch) == ("es-AR-TomasNeural", "-10%", "+15Hz")
    assert preset.pitch_semitones == 7
    assert (preset.ring_hz, preset.ring_mix) == (50, 0.15)
    assert (preset.bit_depth, preset.chorus_mix, preset.comb_mix) == (12, 0.20, 0.10)
    assert (preset.lowpass_hz, preset.warble_mix, preset.highpass_hz) == (6500, 0.25, 280)


def test_wall_e_3_reference_is_kept():
    # La primera elegida sigue disponible, con sus parámetros originales.
    preset = get_preset("wall_e_3")
    assert get_preset("referencia").name == "wall_e_3"
    assert get_preset("0_referencia_wall_e_3").name == "wall_e_3"
    assert (preset.voice, preset.rate, preset.tts_pitch) == ("es-AR-TomasNeural", "+5%", "+0Hz")
    assert preset.pitch_semitones == 7
    assert (preset.ring_hz, preset.ring_mix) == (65, 0.32)
    assert (preset.bit_depth, preset.chorus_mix, preset.comb_mix) == (10, 0.25, 0.22)
    assert (preset.lowpass_hz, preset.warble_mix, preset.highpass_hz) == (8000, 0, 280)


@pytest.mark.skipif(not REFERENCE_SCRIPT.exists(), reason="falta design/voz/generar_muestras.py")
def test_presets_match_reference_script_table():
    tree = ast.parse(REFERENCE_SCRIPT.read_text(encoding="utf-8"))
    table = next(
        ast.literal_eval(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "V" for t in node.targets)
    )
    assert len(table) == 7
    for (file_name, voice, rate, tts_pitch, pitch, ring_f, ring_mix, bits, chorus, comb,
         lowpass, warble) in table:
        tag = file_name.split("_", 1)[0]
        by_tag = get_preset(tag)
        assert get_preset(file_name) is by_tag  # el nombre de archivo tambien sirve
        assert by_tag.tag == tag
        assert (by_tag.voice, by_tag.rate, by_tag.tts_pitch) == (voice, rate, tts_pitch)
        assert by_tag.pitch_semitones == pitch
        assert (by_tag.ring_hz, by_tag.ring_mix, by_tag.bit_depth) == (ring_f, ring_mix, bits)
        assert (by_tag.chorus_mix, by_tag.comb_mix) == (chorus, comb)
        assert (by_tag.lowpass_hz, by_tag.warble_mix) == (lowpass, warble)


@pytest.mark.parametrize(
    "alias, expected",
    [
        ("wall_e_3", "wall_e_3"),
        ("Wall-E 3", "wall_e_3"),
        ("0_referencia_wall_e_3", "wall_e_3"),
        ("referencia", "wall_e_3"),
        ("A", "cangrejito_tomas"),
        ("a_cangrejito_tomas", "cangrejito_tomas"),
        ("b", "bebe_robot_tomas"),
        ("C", "cangrejito_mateo_uy"),
        ("D_tierna_valentina_uy", "tierna_valentina_uy"),
        ("burbujita_elena", "burbujita_elena"),
        ("F", "timido_tomas"),
        ("g", "chiquitin_tomas"),
        ("H", "pompita_elena"),
        ("i", "juguete_valentina_uy"),
        ("", "timido_tomas"),
    ],
)
def test_presets_are_selectable_by_name_letter_or_file(alias, expected):
    assert get_preset(alias).name == expected


def test_list_presets_has_reference_and_cute_ones_in_order():
    names = list_presets()
    assert names[0] == "wall_e_3"
    assert names[1:7] == [
        "cangrejito_tomas", "bebe_robot_tomas", "cangrejito_mateo_uy",
        "tierna_valentina_uy", "burbujita_elena", "timido_tomas",
    ]
    assert set(names) == set(PRESETS)
    assert len({PRESETS[n].tag for n in names}) == len(names)


def test_unknown_preset_raises_with_options():
    with pytest.raises(UnknownPresetError, match="wall_e_3"):
        get_preset("dalek")


@pytest.mark.parametrize(
    "bad",
    [
        {"ring_mix": 1.5},
        {"rate": "5%"},
        {"tts_pitch": "+3"},
        {"bit_depth": 0.5},
        {"level_mode": "loud"},
        {"comb_feedback": 1.0},
        {"lowpass_hz": 200.0},
        {"ceiling": 1.2},
    ],
)
def test_invalid_values_are_rejected(bad):
    with pytest.raises(ValueError):
        get_preset("wall_e_3").with_overrides(**bad)


def test_with_overrides_rejects_unknown_fields():
    with pytest.raises(ValueError, match="desconocidos"):
        get_preset("wall_e_3").with_overrides(robotness=11)


def test_edge_params():
    assert get_preset("B").edge_params() == {
        "voice": "es-AR-TomasNeural", "rate": "-5%", "pitch": "+30Hz",
    }


# --- DSP ---------------------------------------------------------------------


@pytest.mark.parametrize("length", [0, 1, 7, 100, 2399, SR + 17])
def test_length_is_preserved(length):
    x = speechlike(seconds=2.0)[:length]
    y = apply_robot_voice(x, SR, "wall_e_3")
    assert y.shape == (length,)
    assert y.dtype == np.float32


@pytest.mark.parametrize("name", list_presets())
def test_every_preset_is_finite_and_never_clips(name):
    x = speechlike(seed=3, gain=0.9)
    y = apply_robot_voice(x, SR, name)
    preset = get_preset(name)
    assert y.shape == x.shape
    assert np.isfinite(y).all()
    assert float(np.abs(y).max()) <= preset.ceiling + 1e-6
    assert float(np.abs(y).max()) > 0.1  # no se quedo muda


def test_hot_or_broken_input_does_not_clip_or_nan():
    x = np.sign(speechlike(seed=5)).astype(np.float32) * 1.0  # cuadrada a 0 dBFS
    x[100] = np.nan
    x[200] = np.inf
    y = apply_robot_voice(x, SR, "wall_e_3")
    assert np.isfinite(y).all()
    assert float(np.abs(y).max()) <= get_preset("wall_e_3").ceiling + 1e-6


def test_silence_stays_silent():
    y = apply_robot_voice(np.zeros(SR // 2, dtype=np.float32), SR, "wall_e_3")
    assert float(np.abs(y).max()) == 0.0


def test_is_deterministic():
    x = speechlike(seed=1)
    a = apply_robot_voice(x, SR, "bebe_robot_tomas")
    b = apply_robot_voice(x.copy(), SR, "bebe_robot_tomas")
    assert np.array_equal(a, b)


def test_input_is_not_modified():
    x = speechlike(seed=2)
    before = x.copy()
    apply_robot_voice(x, SR, "wall_e_3")
    assert np.array_equal(x, before)


def test_pitch_shift_alone_moves_centroid_up_by_about_seven_semitones():
    only_pitch = get_preset("wall_e_3").with_overrides(
        name="solo_pitch", ring_mix=0, bit_depth=0, chorus_mix=0, comb_mix=0,
        warble_mix=0, highpass_hz=20.0, lowpass_hz=11000.0,
    )
    x = speechlike(seed=4)
    shifted = apply_robot_voice(x, SR, only_pitch)
    flat = apply_robot_voice(x, SR, only_pitch.with_overrides(pitch_semitones=0))
    ratio = spectral_centroid(shifted) / spectral_centroid(flat)
    assert 1.3 < ratio < 1.7, ratio  # 2 ** (7 / 12) = 1.498


def test_full_chain_pitch_shift_moves_centroid_up():
    x = speechlike(seed=6)
    shifted = apply_robot_voice(x, SR, "wall_e_3")
    flat = apply_robot_voice(x, SR, get_preset("wall_e_3").with_overrides(pitch_semitones=0))
    assert spectral_centroid(shifted) > 1.1 * spectral_centroid(flat)


def test_chunks_start_and_end_at_zero_so_concatenation_has_no_clicks():
    first = apply_robot_voice(speechlike(seed=7, seconds=0.8), SR, "wall_e_3")
    second = apply_robot_voice(speechlike(seed=8, seconds=0.6, f0=170), SR, "wall_e_3")
    for chunk in (first, second):
        assert chunk[0] == 0.0
        assert chunk[-1] == 0.0
    joined = np.concatenate([first, second])
    boundary = first.size
    jump_at_boundary = float(np.abs(np.diff(joined[boundary - 5: boundary + 5])).max())
    typical_jump = float(np.percentile(np.abs(np.diff(joined)), 99))
    assert jump_at_boundary <= typical_jump


def test_rms_mode_gives_the_same_loudness_to_quiet_and_loud_sentences():
    preset = get_preset("wall_e_3")
    loud = apply_robot_voice(speechlike(seed=9, gain=0.9), SR, preset)
    quiet = apply_robot_voice(speechlike(seed=9, gain=0.15), SR, preset)
    other = apply_robot_voice(speechlike(seed=10, f0=190, seconds=0.7, gain=0.5), SR, preset)
    levels = [db(active_rms(y, SR)) for y in (loud, quiet, other)]
    for level in levels:
        assert abs(level - preset.target_rms_db) < 1.5, levels
    assert max(levels) - min(levels) < 1.0, levels


def test_peak_mode_matches_the_reference_chain():
    from pedalboard import (Bitcrush, Chorus, Compressor, Delay, Gain, HighpassFilter,
                            LowpassFilter, Pedalboard, PitchShift)

    # Copia de render() de design/voz/generar_muestras.py.
    p = get_preset("wall_e_3")
    a = speechlike(seed=11, seconds=1.5)[None, :]
    a = Pedalboard([PitchShift(semitones=p.pitch_semitones)])(a, SR)
    t = np.arange(a.shape[1]) / SR
    a = (a * (1 - p.ring_mix) + a * np.sin(2 * np.pi * p.ring_hz * t) * p.ring_mix).astype(np.float32)
    a = Pedalboard([
        Bitcrush(bit_depth=p.bit_depth),
        Chorus(rate_hz=1.2, depth=0.2, centre_delay_ms=6, mix=p.chorus_mix),
        Delay(delay_seconds=0.009, feedback=0.45, mix=p.comb_mix),
        HighpassFilter(280), LowpassFilter(p.lowpass_hz),
        Compressor(threshold_db=-18, ratio=3), Gain(3),
    ])(a, SR)
    reference = (a / max(1e-6, np.abs(a).max()) * 0.89)[0]

    ours = apply_robot_voice(speechlike(seed=11, seconds=1.5), SR, p.with_overrides(level_mode="peak"))
    middle = slice(500, ours.size - 4000)  # fuera de los fundidos y del final del pitch shifter
    assert np.abs(ours[middle] - reference[middle]).max() < 1e-3


@pytest.mark.parametrize("sample_rate", [8000, 16000, 22050, 48000])
def test_other_sample_rates_work(sample_rate):
    x = speechlike(sr=sample_rate, seed=12)
    y = apply_robot_voice(x, sample_rate, "pompita_elena")
    assert y.shape == x.shape
    assert np.isfinite(y).all()
    assert float(np.abs(y).max()) > 0.05


def test_accepts_int16_and_stereo():
    x = speechlike(seed=13)
    as_int16 = (x * 32767).astype(np.int16)
    y16 = apply_robot_voice(as_int16, SR, "wall_e_3")
    assert y16.shape == x.shape and np.isfinite(y16).all()
    stereo = np.stack([x, x])
    ys = apply_robot_voice(stereo, SR, "wall_e_3")
    assert ys.shape == x.shape
    assert np.allclose(ys, apply_robot_voice(x, SR, "wall_e_3"), atol=1e-6)


def test_accepts_a_preset_object():
    custom = RobotVoicePreset(name="mio", pitch_semitones=3, ring_mix=0.1, bit_depth=0)
    y = apply_robot_voice(speechlike(seed=14), SR, custom)
    assert np.isfinite(y).all()
