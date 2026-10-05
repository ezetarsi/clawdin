import asyncio, numpy as np, edge_tts
from pedalboard import Pedalboard, PitchShift, Bitcrush, Chorus, Delay, HighpassFilter, LowpassFilter, Gain, Compressor
from pedalboard.io import AudioFile
TEXT = "¡Hola! Soy Clawdin. ¿Querés que te ayude con algo? ¡Ja, ja, ja! Ese chiste estuvo buenísimo."
async def tts(voice, path, rate, pitch): await edge_tts.Communicate(TEXT, voice, rate=rate, pitch=pitch).save(path)
def load(p, sr=24000):
    with AudioFile(p).resampled_to(sr) as f: a = f.read(f.frames)
    return a.mean(axis=0, keepdims=True).astype(np.float32), sr
def ringmod(a, sr, f, mix):
    t = np.arange(a.shape[1]) / sr; return (a*(1-mix) + a*np.sin(2*np.pi*f*t)*mix).astype(np.float32)
def render(base, out, pitch, ring_f, ring_mix, bits, chorus, comb, lp=8000, warble=0.0):
    a, sr = load(base)
    a = Pedalboard([PitchShift(semitones=pitch)])(a, sr)
    if ring_mix: a = ringmod(a, sr, ring_f, ring_mix)
    ch = []
    if bits: ch.append(Bitcrush(bit_depth=bits))
    if chorus: ch.append(Chorus(rate_hz=1.2, depth=0.2, centre_delay_ms=6, mix=chorus))
    if warble: ch.append(Chorus(rate_hz=5.0, depth=0.12, centre_delay_ms=4, mix=warble))
    if comb: ch.append(Delay(delay_seconds=0.009, feedback=0.45, mix=comb))
    a = Pedalboard(ch + [HighpassFilter(280), LowpassFilter(lp), Compressor(threshold_db=-18, ratio=3), Gain(3)])(a, sr)
    a = a / max(1e-6, np.abs(a).max()) * 0.89
    with AudioFile(out, "w", sr, 1) as f: f.write(a)
    print(out)
# (archivo, voz, rate, pitch_tts, pitch_post, ring_f, ring_mix, bits, chorus, comb, lowpass, warble)
V = [
 ("0_referencia_wall_e_3", "es-AR-TomasNeural", "+5%", "+0Hz", 7, 65, 0.32, 10, 0.25, 0.22, 8000, 0),
 ("A_cangrejito_tomas",    "es-AR-TomasNeural", "+8%", "+20Hz", 8, 70, 0.25, 11, 0.25, 0.18, 8000, 0),
 ("B_bebe_robot_tomas",    "es-AR-TomasNeural", "-5%", "+30Hz", 10, 80, 0.18, 12, 0.20, 0.12, 8000, 0.45),
 ("C_cangrejito_mateo_uy", "es-UY-MateoNeural", "+8%", "+20Hz", 8, 70, 0.25, 11, 0.25, 0.18, 8000, 0),
 ("D_tierna_valentina_uy", "es-UY-ValentinaNeural", "+5%", "+15Hz", 5, 70, 0.22, 12, 0.25, 0.15, 8000, 0.3),
 ("E_burbujita_elena",     "es-AR-ElenaNeural", "+5%", "+25Hz", 6, 90, 0.20, 12, 0.35, 0.12, 8000, 0.35),
 ("F_timido_tomas",        "es-AR-TomasNeural", "-10%", "+15Hz", 7, 50, 0.15, 12, 0.20, 0.10, 6500, 0.25),
]
for name, voice, rate, ptts, *fx in V:
    base = f"voz_tierna/base_{name}.mp3"
    asyncio.run(tts(voice, base, rate, ptts))
    render(base, f"voz_tierna/{name}.mp3", *fx)
