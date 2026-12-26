"""Suoni aggiunti in Qube 2.26.4, generati per sintesi (originali): entrata nei menu, apertura dello Store,
apertura della guida, cambio di lama e i due sottofondi in loop (dashboard: tappeto lento;
Store: musichetta ritmata da negozio).

    python tools/make_extra_sounds.py assets/packs/qube
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 44100
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "assets/packs/qube")


def out_path(name):
    """Pacchetto strutturato: suoni/<nome>/<nome>.wav, sottofondi in musica/<nome>/<nome>.wav."""
    d = OUT / ("musica" if name.startswith("amb_") else "suoni") / name
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.wav"
rng = np.random.default_rng(2026)


def t_axis(d):
    return np.arange(int(SR * d)) / SR


def note(f, d, decay=6.0, attack=0.004, h=((1, 1.0), (2, 0.2), (3, 0.05)), glide=0.0):
    t = t_axis(d)
    freq = f * (1 + glide * t / d)
    ph = 2 * np.pi * np.cumsum(freq) / SR
    y = sum(a * np.sin(ph * k) for k, a in h)
    env = np.clip(t / attack, 0, 1) * np.exp(-t * decay)
    return y * env


def place(buf, x, at):
    i = int(at * SR)
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n]


def noise_swish(d, lo=0.02, hi=0.3, amp=0.5):
    n = int(SR * d)
    y = np.zeros(n)
    lp = 0.0
    w = rng.uniform(-1, 1, n)
    for i in range(n):
        x = i / n
        lp += (w[i] - lp) * (lo + (hi - lo) * np.sin(np.pi * x))
        y[i] = lp * np.sin(np.pi * x) ** 2 * amp
    return y


def save(name, y, peak=0.8):
    y = y / max(1e-6, np.max(np.abs(y))) * peak
    fade = int(SR * 0.006)
    y[-fade:] *= np.linspace(1, 0, fade)
    data = (np.clip(y, -1, 1) * 32000).astype("<i2")
    with wave.open(str(out_path(name)), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def loop(name, d, chords, pluck=None, peak=0.32):
    """Sottofondo che si ripete senza giunture: frequenze con un numero intero di cicli nella durata."""
    t = t_axis(d)
    y = np.zeros_like(t)
    q = lambda f: round(f * d) / d
    seg = d / len(chords)
    for ci, chord in enumerate(chords):
        # ogni accordo sale e scende dolcemente, sovrapposto al successivo (finestra periodica)
        center = (ci + 0.5) * seg
        dist = np.minimum(np.abs(t - center), d - np.abs(t - center))
        win = np.clip(1 - dist / seg, 0, 1) ** 1.5
        for f in chord:
            y += win * (np.sin(2 * np.pi * q(f) * t) + 0.18 * np.sin(2 * np.pi * q(2 * f) * t))
    lfo = 0.85 + 0.15 * np.sin(2 * np.pi * t * (2 / d))
    y *= lfo
    if pluck:
        for at, f in pluck:
            n = note(f, 1.6, decay=2.2, h=((1, 1.0), (2, 0.3), (4, 0.06)))
            for start in (at, at - d):                   # anche la coda che sborda torna all'inizio
                i = int(start * SR)
                a, b = max(0, i), min(len(y), i + len(n))
                if b > a:
                    y[a:b] += n[a - i:b - i] * 0.35
    y = y / max(1e-6, np.max(np.abs(y))) * peak
    data = (y * 32000).astype("<i2")
    with wave.open(str(out_path(name)), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


def write_loop(name, start_frame, end_frame, bpm=0.0):
    """loop.json accanto alla musica: intro prima di loop_start, poi si ripete [loop_start, loop_end)."""
    import json
    (out_path(name).parent / "loop.json").write_text(json.dumps({
        "loop_start": round(start_frame / SR, 6), "loop_end": round(end_frame / SR, 6), "sample_rate": SR,
        "loop_start_frame": int(start_frame), "loop_end_frame": int(end_frame),
        **({"bpm": bpm, "beats_per_bar": 4, "bar_offset_frame": 0,
            "loop_bars": round((end_frame - start_frame) / (240.0 / bpm * SR), 3)} if bpm else {})},
        indent=2), encoding="utf-8")


def shop(name, bpm=118, intro_bars=2, bars=8, peak=0.36):
    """Sottofondo dello Store: musichetta da negozio con intro e punti di loop.
    Intro (2 battute): marimba da sola che sale e un fruscio; poi il pezzo (8 battute, si ripete): marimba in
    arpeggi su I-vi-IV-V, basso, cassa e charleston, e una melodia in due frasi (A nelle prime 4, B nelle altre).
    Le code delle note che sbordano dalla fine del loop tornano su loop_start: il giunto non si sente."""
    beat = 60.0 / bpm
    bar_s = beat * 4
    intro = intro_bars * bar_s
    body = bars * bar_s
    ls, le = int(round(intro * SR)), int(round((intro + body) * SR))
    y = np.zeros(le)

    def put(x, at, g=1.0, wrap=True):
        i = int(round(at * SR))
        if not wrap and i + len(x) > ls:             # intro: la coda si chiude (20 ms) prima di loop_start,
            x = x[:max(0, ls - i)].copy()            # così dopo ogni giro il punto di loop è identico
            f = min(len(x), int(0.02 * SR))
            if f:
                x[-f:] *= np.linspace(1, 0, f)
        a, b = max(0, i), min(le, i + len(x))
        if b > a:
            y[a:b] += x[a - i:b - i] * g
        if wrap and i + len(x) > le:                 # coda oltre la fine: riparte da loop_start
            spill = x[le - i:] if i < le else x
            y[ls:ls + len(spill)] += spill[:le - ls] * g

    marimba = lambda f: note(f, 0.7, decay=7.5, attack=0.002, h=((1, 1.0), (3.93, 0.25), (9.2, 0.04)))
    bass = lambda f: note(f, beat * 1.8, decay=3.0, attack=0.004, h=((1, 1.0), (2, 0.45), (3, 0.15)))
    lead = lambda f, dur: note(f, dur + 0.5, decay=3.2, attack=0.01, h=((1, 1.0), (2, 0.18), (3, 0.06)))
    prog = [(261.6, 329.6, 392.0), (220.0, 261.6, 329.6), (174.6, 220.0, 261.6), (196.0, 246.9, 293.7)]
    roots = [65.4, 55.0, 87.3, 98.0]
    pattern = (0, 1, 2, 3, 2, 1, 0, 2)
    hat_n = int(SR * 0.05)
    C5, D5, E5, F5, G5, A5, B5, C6 = 523.3, 587.3, 659.3, 698.5, 784.0, 880.0, 987.8, 1046.5
    # melodia: (battito d'inizio, durata in battiti, nota) per ogni battuta; frase A e frase B
    phrase_a = [[(0, 1, E5), (1, 1, G5), (2, 1.5, A5), (3.5, 0.5, G5)],
                [(0, 1, E5), (1, 1, D5), (2, 2, C5)],
                [(0, 1, C5), (1, 1, E5), (2, 1, F5), (3, 1, A5)],
                [(0, 1.5, G5), (1.5, 0.5, F5), (2, 1, E5), (3, 1, D5)]]
    phrase_b = [[(0, 1, G5), (1, 1, A5), (2, 1, B5), (3, 1, C6)],
                [(0, 1.5, A5), (1.5, 0.5, G5), (2, 2, E5)],
                [(0, 1, F5), (1, 1, A5), (2, 1, G5), (3, 1, F5)],
                [(0, 1, E5), (1, 1, D5), (2, 2, G5)]]
    # intro: arpeggio di marimba che cresce, senza ritmica, e un fruscio che porta dentro il pezzo
    for bar in range(intro_bars):
        chord = prog[3] if bar == intro_bars - 1 else prog[0]
        for k, idx in enumerate(pattern):
            f = chord[0] * 2 if idx == 3 else chord[idx]
            g = 0.25 + 0.3 * (bar * 8 + k) / (intro_bars * 8)
            put(marimba(f * 2), bar * bar_s + k * beat / 2, g, wrap=False)
    put(noise_swish(bar_s * 0.9, 0.01, 0.2, 0.5), intro - bar_s * 0.9, 0.35, wrap=False)
    # il pezzo che si ripete
    for bar in range(bars):
        ci = bar % 4
        chord = prog[ci]
        t0 = intro + bar * bar_s
        for k, idx in enumerate(pattern):
            f = chord[0] * 2 if idx == 3 else chord[idx]
            put(marimba(f * 2), t0 + k * beat / 2, 0.5 if k % 2 == 0 else 0.36)
        for st, du, f in (phrase_a if bar < 4 else phrase_b)[ci]:
            put(lead(f, du * beat), t0 + st * beat, 0.34)
        for b in (0, 2, 2.5):
            put(bass(roots[ci] * 2), t0 + b * beat, 0.7)
        for b in range(4):
            put(note(60, 0.25, decay=18, attack=0.002, glide=-0.5), t0 + b * beat, 0.55 if b % 2 == 0 else 0.3)
            hat = rng.uniform(-1, 1, hat_n)
            hat = np.diff(hat, prepend=0) * np.exp(-np.arange(hat_n) / SR * 90)
            put(hat, t0 + (b + 0.5) * beat, 0.22)
    y = y / max(1e-6, np.max(np.abs(y))) * peak
    data = (y * 32000).astype("<i2")
    with wave.open(str(out_path(name)), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())
    write_loop(name, ls, le, bpm=float(bpm))


OUT.mkdir(parents=True, exist_ok=True)

# entrata in un menu: due note di vetro che salgono
b = np.zeros(int(SR * 0.32))
place(b, note(1046.5, 0.25, decay=14), 0)
place(b, note(1568.0, 0.25, decay=12), 0.055)
save("enter", b, 0.7)

# apertura della guida: si gonfia dal basso e si apre con un accordo morbido
b = np.zeros(int(SR * 0.8))
place(b, noise_swish(0.35, 0.01, 0.12, 0.6), 0)
for f in (392.0, 523.3, 659.3, 784.0):
    place(b, note(f, 0.6, decay=5, attack=0.03, glide=0.02) * 0.6, 0.12)
save("guide", b, 0.72)

# cambio di lama: fruscio corto e un tocco secco, diverso dal cambio di scheda
b = np.zeros(int(SR * 0.22))
place(b, noise_swish(0.14, 0.05, 0.45, 0.8), 0)
place(b, note(1760.0, 0.08, decay=40, h=((1, 1.0), (3, 0.2))) * 0.5, 0.06)
save("blade", b, 0.6)

# sottofondi in loop
loop("amb_dash", 24.0, [(130.8, 196.0, 329.6), (110.0, 164.8, 261.6), (98.0, 146.8, 246.9), (116.5, 174.6, 293.7)])
write_loop("amb_dash", 0, int(24.0 * SR), bpm=80.0)   # tutto il file si ripete: 8 battute a 80 BPM
shop("amb_store")
# i pacchetti di Qube usano MP3 (i WAV generati sopra servono solo come passaggio)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import audiofile  # noqa: E402
print("ok", sorted(p.name for p in audiofile.convert_tree(OUT)))
