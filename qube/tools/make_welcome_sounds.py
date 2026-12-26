"""Suoni della schermata di benvenuto (Qube 2.28.4), generati per sintesi (originali):

- boot: il suono d'avvio della schermata di benvenuto di qView (circa 5,5 s: un accordo che si apre
  lentamente, campanelle che salgono e una coda riverberata che si spegne prima dei 7 secondi del benvenuto);
- home: la comparsa della dashboard, dopo il benvenuto e ogni volta che si torna a qView da un gioco o da
  un'app (breve fioritura luminosa, senza fruscio).

    python tools/make_welcome_sounds.py assets/packs/qube
"""
import sys
import wave
from pathlib import Path

import numpy as np

SR = 44100
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "assets/packs/qube")
rng = np.random.default_rng(2028)


def out_path(name):
    d = OUT / "suoni" / name
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{name}.wav"


def t_axis(d):
    return np.arange(int(SR * d)) / SR


def hz(semitones_from_a4):
    return 440.0 * 2 ** (semitones_from_a4 / 12)


def bell(f, d, decay=3.0, attack=0.003, bright=0.35):
    """Campanella morbida: fondamentale, ottava e un parziale non armonico che si spegne prima."""
    t = t_axis(d)
    env = np.clip(t / attack, 0, 1) * np.exp(-t * decay)
    y = np.sin(2 * np.pi * f * t) + 0.22 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * decay * 1.5)
    y += bright * np.sin(2 * np.pi * 2.76 * f * t) * np.exp(-t * decay * 4)
    return y * env


def pad(freqs, d, attack, release, detune=0.004, bright=0.25):
    """Accordo tenuto, con ogni nota leggermente sdoppiata (chorus) e un inviluppo lento."""
    t = t_axis(d)
    y = np.zeros_like(t)
    for f in freqs:
        for k in (-1, 1):
            ff = f * (1 + k * detune)
            ph = rng.uniform(0, 2 * np.pi)
            y += np.sin(2 * np.pi * ff * t + ph) + bright * np.sin(2 * np.pi * 2 * ff * t + ph)
    env = np.minimum(1.0, t / attack) ** 2
    rel_start = d - release
    env *= np.where(t > rel_start, np.cos(np.clip((t - rel_start) / release, 0, 1) * np.pi / 2) ** 2, 1.0)
    return y * env / (2 * len(freqs))


def place(buf, x, at):
    i = int(at * SR)
    n = min(len(x), len(buf) - i)
    buf[i:i + n] += x[:n]


def reverb(y, seconds=2.2, wet=0.35, damp=2500.0):
    """Riverbero sintetico: convoluzione con rumore che decade (e si scurisce) nel tempo."""
    n = int(SR * seconds)
    t = np.arange(n) / SR
    ir = rng.standard_normal(n) * np.exp(-t * 6.9 / seconds)
    # le alte si spengono prima: passa-basso a un polo con taglio che scende nel tempo, a blocchi
    out = np.zeros(n)
    lp = 0.0
    block = 256
    for i in range(0, n, block):
        cut = damp * (1 - 0.8 * i / n)
        a = 1 - np.exp(-2 * np.pi * cut / SR)
        seg = ir[i:i + block]
        res = np.empty_like(seg)
        for j, v in enumerate(seg):
            lp += a * (v - lp)
            res[j] = lp
        out[i:i + block] = res
    out /= np.sqrt(np.sum(out ** 2)) + 1e-9
    m = len(y) + n - 1
    size = 1 << (m - 1).bit_length()
    w = np.fft.irfft(np.fft.rfft(y, size) * np.fft.rfft(out, size), size)[:m]
    dry = np.concatenate([y, np.zeros(n - 1)])
    return dry * (1 - wet) + w * wet * 3.0


def save(name, y, peak=0.85, fade_s=0.25):
    y = y / max(1e-6, np.max(np.abs(y))) * peak
    fade = int(SR * fade_s)
    y[-fade:] *= np.linspace(1, 0, fade) ** 2
    data = (np.clip(y, -1, 1) * 32000).astype("<i2")
    with wave.open(str(out_path(name)), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(data.tobytes())


# --- boot: accordo di re maggiore con la nona (aperto, luminoso) che si apre, campanelle in salita
D = 5.6
b = np.zeros(int(SR * D))
root = hz(-19)                                    # re 3 (146,8 Hz)
chord = [root / 2, root, root * 1.5, root * 2.25, root * 2.52, root * 3.0]   # re2 re3 la3 mi4 fa#4 la4
place(b, pad(chord, 4.6, attack=1.1, release=2.2) * 0.9, 0.0)
sub = t_axis(1.6)
place(b, np.sin(2 * np.pi * root / 2 * sub) * np.exp(-sub * 2.2) * np.clip(sub / 0.05, 0, 1) * 0.35, 0.0)
arp = [hz(5), hz(9), hz(12), hz(16), hz(21)]      # re5 fa#5 la5 re6 fa#6: una scala che sale
for i, f in enumerate(arp):
    place(b, bell(f, 2.6, decay=2.4 - 0.2 * i) * (0.42 - 0.04 * i), 0.55 + i * 0.17)
place(b, bell(hz(24), 3.2, decay=1.6, bright=0.2) * 0.22, 1.55)    # la6: l'ultima, lunga, in alto
y = reverb(b, seconds=2.4, wet=0.42)[:int(SR * D)]
save("boot", y, 0.8, fade_s=0.6)

# --- home: fioritura corta (quinta che sale, sopra un accordo morbido), niente fruscio
D = 1.5
h = np.zeros(int(SR * D))
place(h, pad([hz(-9), hz(-5), hz(-2), hz(3)], 1.1, attack=0.06, release=0.9, bright=0.15) * 0.8, 0.0)
place(h, bell(hz(10), 1.2, decay=4.5) * 0.5, 0.0)          # sol5
place(h, bell(hz(17), 1.2, decay=4.0) * 0.42, 0.085)       # re6
place(h, bell(hz(22), 1.1, decay=4.5, bright=0.15) * 0.2, 0.17)   # sol6
y = reverb(h, seconds=1.2, wet=0.3)[:int(SR * D)]
save("home", y, 0.8, fade_s=0.3)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import audiofile  # noqa: E402
print("ok", sorted(p.name for p in audiofile.convert_tree(OUT / "suoni")))
