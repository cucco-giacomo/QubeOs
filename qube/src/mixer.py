"""Mixer dei suoni dell'interfaccia: un solo flusso audio (QAudioSink) sempre aperto, in cui i suoni vengono
mescolati in tempo reale.

Perché: QSoundEffect su Windows (backend FFmpeg di Qt 6.8+) a ogni nuovo play rimanda per un istante l'ultimo
pezzo del buffer precedente (il «microsecondo» del suono di prima), anche usando più copie. Qui ogni play è una
voce nuova che parte dal primo campione del file già decodificato in memoria: nessun buffer vecchio può
ripartire. Le voci si sommano (più suoni insieme senza tagliarsi); una voce rubata sfuma in 5 ms.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QIODevice, QObject

import log

RATE = 48000
LATENCY = 0.035                 # secondi di buffer del flusso: abbastanza per non scattare, poco ritardo
MAX_VOICES = 24


def load(path: Path) -> np.ndarray | None:
    """MP3/OGG/FLAC/WAV (mono o stereo, qualsiasi frequenza) → float32 stereo a RATE."""
    import audiofile
    try:
        x, rate = audiofile.read(path)
    except (OSError, ValueError, EOFError) as e:
        log.warning("Mixer: impossibile leggere %s: %s", path, e)
        return None
    ch = x.shape[1]
    if ch == 1:
        x = np.repeat(x, 2, axis=1)
    if rate != RATE and len(x) > 1:                   # ricampionamento lineare (suoni brevi: basta e avanza)
        n_out = int(round(len(x) * RATE / rate))
        t_src = np.arange(len(x)) / rate
        t_out = np.arange(n_out) / RATE
        x = np.stack([np.interp(t_out, t_src, x[:, c]) for c in range(2)], axis=1).astype(np.float32)
    return np.ascontiguousarray(x, dtype=np.float32)


class _Voice:
    __slots__ = ("data", "pos", "gain", "name", "fade")

    def __init__(self, data, gain, name):
        self.data, self.pos, self.gain, self.name, self.fade = data, 0, gain, name, -1


class _MixDevice(QIODevice):
    def __init__(self, mixer):
        super().__init__()
        self.mixer = mixer

    def readData(self, maxlen: int):
        frames = maxlen // 4
        if frames <= 0:
            return b""
        out = np.zeros((frames, 2), np.float32)
        alive = []
        for v in self.mixer.voices:
            n = min(frames, len(v.data) - v.pos)
            if n > 0:
                chunk = v.data[v.pos:v.pos + n] * v.gain
                if v.fade >= 0:                        # voce rubata: sfuma e finisce
                    k = min(n, v.fade)
                    ramp = np.linspace(1.0, 0.0, k, dtype=np.float32)[:, None] if k else None
                    if k:
                        chunk[:k] *= ramp
                    chunk[k:] = 0
                    v.fade -= k
                    n = k if v.fade <= 0 else n
                out[:n] += chunk[:n]
                v.pos += n
            if v.pos < len(v.data) and not (v.fade == 0):
                alive.append(v)
        self.mixer.voices = alive
        np.clip(out, -1.0, 1.0, out=out)
        return (out * 32767).astype("<i2").tobytes()

    def writeData(self, data):
        return -1

    def bytesAvailable(self) -> int:
        return 1 << 16

    def isSequential(self) -> bool:
        return True


class Mixer(QObject):
    def __init__(self):
        super().__init__()
        self.voices: list[_Voice] = []
        self.sink = None
        self.dev = None
        self._device_id = None

    def _ensure(self):
        try:
            import audio as audiodev
            from PySide6.QtMultimedia import QAudioFormat, QAudioSink
        except ImportError:
            return False
        device = audiodev.device()
        did = bytes(device.id()) if device is not None else b""
        if self.sink is not None and did == self._device_id:
            return True
        self.close()
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.Int16)
        self.sink = QAudioSink(device, fmt, self) if device is not None else QAudioSink(fmt, self)
        self.sink.setBufferSize(int(RATE * LATENCY) * 4)
        self.dev = _MixDevice(self)
        self.dev.open(QIODevice.ReadOnly)
        self.sink.start(self.dev)
        self._device_id = did
        return True

    def play(self, data: np.ndarray, gain: float = 1.0, name: str = ""):
        if data is None or not len(data):
            return
        if not self._ensure():
            return
        if len(self.voices) >= MAX_VOICES:              # troppe voci: la più vecchia sfuma in 5 ms
            self.voices[0].fade = int(RATE * 0.005)
        self.voices.append(_Voice(data, float(gain), name))

    def stop_all(self, fade_ms: float = 5):
        for v in self.voices:
            v.fade = max(1, int(RATE * fade_ms / 1000))

    def active(self) -> list[str]:
        return [v.name for v in self.voices]

    def close(self):
        if self.sink is not None:
            try:
                self.sink.stop()
            except RuntimeError:
                pass
            self.sink.deleteLater()
        if self.dev is not None:
            self.dev.close()
        self.sink = self.dev = None


_mixer: Mixer | None = None


def get() -> Mixer:
    global _mixer
    if _mixer is None:
        _mixer = Mixer()
    return _mixer
