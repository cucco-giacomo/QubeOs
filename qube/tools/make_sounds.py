"""Genera i suoni dell'interfaccia di Qube per sintesi (originali, nessuna licenza da rispettare).

    python tools/make_sounds.py assets/packs/qube          -> solo lo spostamento
    python tools/make_sounds.py assets/packs/qube --all    -> tutti (sovrascrive anche quelli forniti)
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 48000
OUT = Path([a for a in sys.argv[1:] if not a.startswith('--')][0])


def out_path(name):
    """Pacchetto strutturato: suoni/<nome>/<nome>.wav, sottofondi in musica/<nome>/<nome>.wav."""
    d = OUT / ("musica" if name.startswith("amb_") else "suoni") / name
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.wav"
rng = np.random.default_rng(7)


def t_axis(dur):
    return np.arange(int(SR * dur)) / SR


def env(n, attack=0.004, decay=8.0):
    t = np.arange(n) / SR
    a = np.clip(t / attack, 0, 1)
    return a * np.exp(-t * decay)


def tone(freq, dur, decay=10.0, harmonics=((1, 1.0), (2, 0.25), (3, 0.08)), attack=0.004, glide=0.0):
    t = t_axis(dur)
    f = freq * (1 + glide * t / dur)
    phase = 2 * np.pi * np.cumsum(f) / SR
    s = sum(a * np.sin(h * phase) for h, a in harmonics)
    return s * env(len(t), attack, decay)


def place(buf, sig, at):
    i = int(at * SR)
    buf[i:i + len(sig)] += sig[: max(0, len(buf) - i)]
    return buf


def lowpass(x, cutoff):
    alpha = 1 - np.exp(-2 * np.pi * cutoff / SR)
    y = np.zeros_like(x)
    acc = 0.0
    for i, v in enumerate(x):
        acc += alpha * (v - acc)
        y[i] = acc
    return y


def reverb(x, amount=0.25):
    out = x.copy()
    for d, g in ((0.031, 0.5), (0.047, 0.4), (0.071, 0.3), (0.103, 0.22), (0.149, 0.15)):
        k = int(d * SR)
        out[k:] += x[:-k] * g * amount * 2
    return out


def save(name, x, gain=0.8, tail=0.05):
    x = np.concatenate([x, np.zeros(int(tail * SR))])
    x = x / (np.max(np.abs(x)) + 1e-9) * gain
    fade = int(0.004 * SR)
    x[-fade:] *= np.linspace(1, 0, fade)
    stereo = np.stack([x, x], axis=1)
    data = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out_path(name)), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


OUT.mkdir(parents=True, exist_ok=True)

# spostamento: "toc" morbido e basso (il vecchio "tic" a 1760 Hz stancava, sentito centinaia di volte)
def soft_tick():
    t = t_axis(0.065)
    f = 620 * (1 - 0.18 * np.minimum(t / 0.02, 1))            # la nota scende appena: suono "di legno"
    phase = 2 * np.pi * np.cumsum(f) / SR
    s = np.sin(phase) + 0.18 * np.sin(2 * phase) + 0.05 * np.sin(3 * phase)
    x = s * env(len(t), attack=0.0025, decay=75)
    click = lowpass(rng.normal(0, 1, len(t)) * env(len(t), 0.0005, 420), 2400) * 0.12
    return lowpass(x + click, 3000)


save("move", reverb(soft_tick(), 0.1), gain=0.5, tail=0.02)


# fine del menu (prima/ultima voce, bordo della griglia): un «bump» sordo che rimbalza appena, come contro un muro.
# Diverso dall'errore (due note tonali che scendono): qui niente nota, solo un urto smorzato.
def bump(f0=260, dur=0.07):
    t = t_axis(dur)
    f = f0 * (1 - 0.3 * np.minimum(t / 0.03, 1))
    phase = 2 * np.pi * np.cumsum(f) / SR
    x = (np.sin(phase) + 0.25 * np.sin(2 * phase)) * env(len(t), attack=0.002, decay=60)
    thump = lowpass(rng.normal(0, 1, len(t)) * env(len(t), 0.0005, 300), 900) * 0.25
    return lowpass(x + thump, 1600)


b = np.zeros(int(SR * 0.13))
place(b, bump(), 0)
place(b, bump(230, 0.05) * 0.35, 0.055)             # il piccolo rimbalzo
save("edge", reverb(b, 0.06), gain=0.5, tail=0.02)

# riquadro con cui non si può interagire: «toc toc» chiuso, due colpetti uguali, smorzati e più acuti del bump
b = np.zeros(int(SR * 0.16))
for at in (0.0, 0.075):
    place(b, bump(470, 0.05) * 0.9, at)
save("blocked", reverb(b, 0.05), gain=0.45, tail=0.02)

if "--all" not in sys.argv:
    # indietro, conferma, cambio scheda e avvio sono file forniti (assets/packs/qube): non si rigenerano
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
    import audiofile  # noqa: E402
    print("ok", sorted(p.name for p in audiofile.convert_tree(OUT)))
    sys.exit(0)

# indietro: due note che scendono
b = np.zeros(int(SR * 0.22))
place(b, tone(1319, 0.11, decay=30), 0)
place(b, tone(880, 0.15, decay=24), 0.05)
save("back", reverb(b, 0.22), gain=0.65)

# cambio scheda: fruscio filtrato + nota
n = int(SR * 0.16)
noise = lowpass(rng.standard_normal(n), 2400) * np.sin(np.linspace(0, np.pi, n)) ** 2
b = noise * 0.9
place(b, tone(1175, 0.1, decay=35) * 0.6, 0.03)
save("tab", reverb(b, 0.2), gain=0.55)

# play/pausa musica: clic doppio
b = np.zeros(int(SR * 0.08))
place(b, tone(2093, 0.03, decay=120), 0)
place(b, tone(1568, 0.03, decay=120), 0.028)
save("toggle", b, gain=0.5)

# avvio del gioco: accordo che sale con scintillio
dur = 1.1
b = np.zeros(int(SR * dur))
for i, f in enumerate((523.25, 659.25, 783.99, 1046.5)):
    place(b, tone(f, 0.9 - i * 0.08, decay=3.2, attack=0.02, glide=0.015,
                  harmonics=((1, 1), (2, 0.3), (3, 0.12), (4, 0.05))) * 0.55, i * 0.07)
sweep_n = int(SR * 0.5)
sweep = lowpass(rng.standard_normal(sweep_n), 5000) * np.linspace(0, 1, sweep_n) ** 2 * np.linspace(1, 0, sweep_n)
place(b, sweep * 0.35, 0.0)
for i in range(7):
    place(b, tone(2093 * (1 + i * 0.125), 0.12, decay=30) * 0.18, 0.28 + i * 0.045)
save("launch", reverb(b, 0.35), gain=0.8)

# errore: due note basse
b = np.zeros(int(SR * 0.3))
place(b, tone(220, 0.13, decay=18, harmonics=((1, 1), (2, 0.5), (3, 0.3))), 0)
place(b, tone(196, 0.16, decay=16, harmonics=((1, 1), (2, 0.5), (3, 0.3))), 0.12)
save("error", b, gain=0.6)

# i pacchetti di Qube usano MP3 (i WAV generati sopra servono solo come passaggio)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import audiofile  # noqa: E402
print("ok", sorted(p.name for p in audiofile.convert_tree(OUT)))
