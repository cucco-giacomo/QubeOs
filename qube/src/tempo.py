"""Tempo di un brano: BPM e posizione della prima battuta, per la griglia del Qube Developer Kit."""
from __future__ import annotations

import numpy as np



def detect(x, rate, beats_per_bar=4, lo=60.0, hi=200.0):
    """(bpm, frame della prima battuta del primo bar, affidabilità 0-1) da campioni mono (qualsiasi scala).
    Inviluppo degli attacchi (flusso spettrale), autocorrelazione nel campo lo-hi BPM con una leggera preferenza
    per i tempi attorno a 120, poi la fase: la griglia di battute che cade sugli attacchi più forti, e tra i
    movimenti della battuta quello più forte come primo (il «uno»)."""
    x = np.asarray(x, dtype=np.float32)
    if len(x) < rate * 2:
        return 0.0, 0, 0.0
    x = x / (np.abs(x).max() or 1)
    hop, win = 512, 2048
    n = 1 + (len(x) - win) // hop
    if n < 16:
        return 0.0, 0, 0.0
    idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
    frames = x[idx] * np.hanning(win).astype(np.float32)
    mag = np.log1p(40 * np.abs(np.fft.rfft(frames, axis=1)))
    def env(m):
        f = np.concatenate([[0], np.maximum(0, np.diff(m, axis=0)).sum(axis=1)])
        f -= np.convolve(f, np.ones(16) / 16, mode="same")         # via la media lenta
        return np.maximum(f, 0)
    flux = env(mag)
    low = env(mag[:, : max(2, int(180 * win / rate))])             # cassa e basso: dove cade il «uno»
    fps = rate / hop
    ac = np.correlate(flux, flux, mode="full")[len(flux) - 1:]
    lags = np.arange(len(ac))
    lmin, lmax = int(fps * 60 / hi), int(fps * 60 / lo) + 1
    if lmax >= len(ac) - 1:
        return 0.0, 0, 0.0
    bpm_of = 60 * fps / np.maximum(lags, 1)
    prior = np.exp(-0.5 * (np.log2(bpm_of / 120) / 0.9) ** 2)
    score = ac * prior
    L = lmin + int(np.argmax(score[lmin:lmax]))
    # interpolazione parabolica per un BPM non intero
    a, b, c = ac[L - 1], ac[L], ac[L + 1]
    den = a - 2 * b + c
    Lf = L + (0.5 * (a - c) / den if den else 0)
    # raffinamento: autocorrelazione su più periodi (k battute) per un tempo preciso
    best = Lf
    for k in (4, 8, 16):
        m = int(round(Lf * k))
        if m + 2 < len(ac):
            seg = ac[m - 2:m + 3]
            j = int(np.argmax(seg)) - 2
            a, b, c = ac[m + j - 1], ac[m + j], ac[m + j + 1]
            den = a - 2 * b + c
            best = (m + j + (0.5 * (a - c) / den if den else 0)) / k
    bpm = 60 * fps / best
    band = ac[lmin:lmax]
    med = float(np.median(band))
    conf = float(max(0.0, min(1.0, (ac[L] - med) / max(1e-9, float(band.max()) - med + (ac[0] - float(band.max())) * 0.5))))
    # fase: dove cadono le battute
    period = best
    phases = np.arange(0, period, 0.25)
    t = np.arange(0, len(flux) - 1, period)
    ref = low / (low.max() or 1) * 2 + flux / (flux.max() or 1)
    sums = [ref[np.clip(np.round(t + ph).astype(int), 0, len(flux) - 1)].sum() for ph in phases]
    ph = phases[int(np.argmax(sums))]
    # il «uno»: il movimento della battuta con gli attacchi più forti
    beats = np.round(np.arange(ph, len(flux) - 1, period)).astype(int)
    strength = [ref[beats[i::beats_per_bar]].mean() if len(beats[i::beats_per_bar]) else 0
                for i in range(beats_per_bar)]
    first = int(np.argmax(strength))
    off_frames = (ph + first * period) * hop + win / 2 - hop / 2   # centro della finestra in cui sale il flusso
    # rifinitura al campione: attorno a ogni battuta, il punto in cui l'inviluppo sale più in fretta
    beat_f = period * hop
    k = max(1, int(rate * 0.004))
    e = np.convolve(np.abs(x), np.ones(k) / k, mode="same")
    d = np.diff(e)
    w = int(rate * 0.035)
    devs = []
    for c in np.arange(off_frames % beat_f, len(d) - w, beat_f):
        c = int(round(c))
        if c - w < 0:
            continue
        seg = d[c - w:c + w]
        if seg.max() > 0:
            devs.append(int(np.argmax(seg)) - w)
    if devs:
        off_frames += float(np.median(devs))
    bar = period * beats_per_bar * hop
    off_frames = off_frames % bar
    if abs(bpm - round(bpm)) < 0.05:
        bpm = float(round(bpm))
    return float(bpm), int(round(off_frames)), conf


def grid(bpm: float, rate: int, offset: float, beats_per_bar: int, frames: int, bars: bool):
    """Fotogrammi delle battute (bars=True) o dei movimenti nel file."""
    if bpm <= 0:
        return np.zeros(0)
    step = 60.0 / bpm * rate * (beats_per_bar if bars else 1)
    first = offset - np.floor(offset / step) * step
    return np.arange(first, frames + 1, step)


def snap(f: float, bpm: float, rate: int, offset: float, beats_per_bar: int, bars: bool) -> int:
    """La battuta (o il movimento) più vicina a f."""
    if bpm <= 0:
        return int(round(f))
    step = 60.0 / bpm * rate * (beats_per_bar if bars else 1)
    return int(round(offset + round((f - offset) / step) * step))
