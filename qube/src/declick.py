"""Riparazione dei "clic" dei CD letti male.

Alcune unità restituiscono, nei dati audio, brevi pezzetti sbagliati (di solito 1-8 campioni: errori
di lettura che un lettore CD da salotto nasconderebbe interpolando, ma che in lettura digitale
arrivano così come sono). Si sentono come clic, crepitii, suono "sporco".

Per ogni canale: il segnale meno la sua mediana mobile (che ignora i pezzetti brevi) dà lo "scarto";
dove lo scarto è enorme rispetto a quello tipico dei dintorni c'è un errore. Quei campioni vengono
ricostruiti dai vicini sani (interpolazione). La musica vera non cambia: un suono reale dura molto più
di pochi campioni e la mediana lo segue.
"""
from __future__ import annotations

import numpy as np

WIN = 9                    # mediana su 9 campioni: i pezzi fino a 4 campioni non la spostano
MAX_RUN = 12               # oltre questa lunghezza non è un clic: si lascia stare
THRESH = 12.0              # scarto / scarto tipico dei dintorni (provato su una traccia vera: sotto
                           # questo valore si toccherebbero anche suoni veri molto brillanti)
SINGLE = 40.0              # un campione isolato si ripara solo se è proprio fuori scala
FLOOR = 300.0              # sotto questa ampiezza (su 32768) non si tocca niente


def _median9(x: np.ndarray) -> np.ndarray:
    pad = WIN // 2
    xp = np.pad(x, pad, mode="edge")
    win = np.lib.stride_tricks.sliding_window_view(xp, WIN)
    return np.median(win, axis=1)


def _local_level(e: np.ndarray, n: int = 256) -> np.ndarray:
    a = np.abs(e)
    k = np.ones(n) / n
    return np.convolve(a, k, mode="same")


def repair_channel(x: np.ndarray) -> tuple[np.ndarray, int]:
    """(canale riparato, numero di clic riparati). x: float64."""
    if len(x) < WIN * 4:
        return x, 0
    e = x - _median9(x)
    level = _local_level(e)
    score = np.abs(e) / (level + 20)
    bad = (score > THRESH) & (np.abs(e) > FLOOR)
    bad[0] = bad[-1] = False
    if not bad.any():
        return x, 0
    idx = np.flatnonzero(bad)
    breaks = np.flatnonzero(np.diff(idx) > 1)            # gruppi consecutivi
    starts = np.r_[idx[0], idx[breaks + 1]]
    ends = np.r_[idx[breaks], idx[-1]]
    ln = ends - starts + 1
    keep = (ln <= MAX_RUN) & ((ln >= 2) | (score[starts] > SINGLE))
    fix = np.zeros(len(x), bool)
    for s, t in zip(starts[keep], ends[keep]):
        fix[max(1, s - 1):min(len(x) - 1, t + 2)] = True   # un campione in più per parte: il bordo è "a metà"
    if not fix.any():
        return x, 0
    y = x.copy()
    good = ~fix
    pos = np.arange(len(x))
    y[fix] = np.interp(pos[fix], pos[good], x[good])
    return y, int(keep.sum())


def repair_pcm(data: bytes, context: bytes = b"") -> tuple[bytes, int]:
    """PCM 16 bit stereo (come sul CD) riparato. `context`: i byte appena prima (per i bordi);
    restituisce solo la parte corrispondente a `data`."""
    if not data:
        return data, 0
    ctx = context[-4 * 64:] if context else b""
    raw = np.frombuffer(ctx + data, dtype="<i2").astype(np.float64).reshape(-1, 2)
    out = np.empty_like(raw)
    total = 0
    for c in range(2):
        out[:, c], n = repair_channel(raw[:, c])
        total += n
    res = np.clip(np.round(out), -32768, 32767).astype("<i2").tobytes()
    return res[len(ctx):], total


def repair_array(a: np.ndarray, block: int = 1 << 20) -> tuple[np.ndarray, int]:
    """Array (campioni, canali) int16 riparato a blocchi (file interi)."""
    out = a.copy()
    total = 0
    over = 64
    for c in range(a.shape[1]):
        x = a[:, c].astype(np.float64)
        for s in range(0, len(x), block):
            lo, hi = max(0, s - over), min(len(x), s + block + over)
            y, n = repair_channel(x[lo:hi])
            out[s:min(len(x), s + block), c] = np.clip(np.round(y[s - lo:s - lo + min(block, len(x) - s)]),
                                                       -32768, 32767).astype(a.dtype)
            total += n
    return out, total
