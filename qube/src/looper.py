"""Lettore di musica con punti di loop precisi al campione.

QSoundEffect ripete solo il file intero; qui un QAudioSink legge il WAV (PCM 16 bit) da un QIODevice che, arrivato
a loop_end, riparte da loop_start senza un solo campione di silenzio. L'intro (prima di loop_start) suona una
volta. Usato dai sottofondi di Qube e dal Qube Developer Kit (che lo usa anche per «prova il giunto»).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PySide6.QtCore import QByteArray, QIODevice, QObject, QTimer, Signal

import log


class _LoopDevice(QIODevice):
    """Legge il PCM: intro una volta, poi [ls, le) all'infinito. Con la coda (tail_end > le), a ogni ritorno
    all'inizio del loop quello che nel file viene dopo le (il riverbero finale, fino a tail_end) continua a
    suonare sopra l'inizio del giro nuovo: le due parti si sommano, come se il brano fosse suonato di seguito."""
    FADE = 0.012                                   # s: sfumatura finale di una coda tagliata prima della fine

    def __init__(self, pcm: bytes, frame_bytes: int, start_frame: int, end_frame: int, begin_frame: int = 0,
                 tail_end: int = 0, rate: int = 44100):
        super().__init__()
        ch = frame_bytes // 2
        self.a = np.frombuffer(pcm, "<i2")[: len(pcm) // 2 // ch * ch].reshape(-1, ch)
        self.fb = frame_bytes
        self.ls, self.le = start_frame, end_frame
        self.pos = begin_frame
        self.loops = 0
        self.stop_after: int | None = None      # «prova il giunto»: fermati dopo N fotogrammi
        self.played = 0
        n = len(self.a)
        self.tail_end = min(n, tail_end) if tail_end > end_frame else 0
        self.tails: list[int] = []                 # posizioni delle code che stanno ancora suonando
        tl = self.tail_end - end_frame
        k = min(tl, int(rate * self.FADE)) if self.tail_end and self.tail_end < n else 0
        self.tail_gain = None
        if k > 0:                                  # coda tagliata: sfuma in 12 ms per non fare clic
            g = np.ones(tl, np.float32)
            g[-k:] = np.linspace(1, 0, k, dtype=np.float32)
            self.tail_gain = g

    def frame(self) -> int:
        return self.pos

    def _main(self, want: int) -> np.ndarray:
        parts, got = [], 0
        while got < want:
            end = self.le if self.pos < self.le else len(self.a)     # partito oltre la fine: fino in fondo
            n = min(want - got, end - self.pos)
            if self.pos == self.le or n <= 0:
                if self.pos == self.le:            # fine del giro: si torna all'inizio del loop
                    if self.tail_end:
                        self.tails.append(-got)    # la coda parte da le, in questo punto del blocco
                    self.pos = self.ls
                    self.loops += 1
                    continue
                break
            parts.append(self.a[self.pos:self.pos + n])
            self.pos += n
            got += n
        if not parts:
            return np.zeros((0, self.a.shape[1]), np.int16)
        return np.concatenate(parts) if len(parts) > 1 else parts[0]

    def readData(self, maxlen: int):
        want = maxlen // self.fb
        if self.stop_after is not None:
            want = min(want, self.stop_after - self.played)
        if want <= 0:
            return b""
        out = self._main(want)
        if self.tails and len(out):
            mix = out.astype(np.int32)
            keep = []
            tl = self.tail_end - self.le
            for t in self.tails:                   # t: fotogrammi della coda già suonati (negativo = parte dopo)
                start_in_block = max(0, -t)
                t0 = max(0, t)
                n = min(len(mix) - start_in_block, tl - t0)
                if n > 0:
                    seg = self.a[self.le + t0:self.le + t0 + n].astype(np.int32)
                    if self.tail_gain is not None:
                        seg = (seg * self.tail_gain[t0:t0 + n, None]).astype(np.int32)
                    mix[start_in_block:start_in_block + n] += seg
                t_next = t0 + max(0, n) if t >= 0 else max(0, n)
                if t_next < tl:
                    keep.append(t_next)
            self.tails = keep
            out = np.clip(mix, -32768, 32767).astype(np.int16)
        self.played += len(out)
        return out.tobytes()

    def writeData(self, data):
        return -1

    def bytesAvailable(self) -> int:
        return 1 << 20 if (self.stop_after is None or self.played < self.stop_after) else 0

    def isSequential(self) -> bool:
        return True


def read_wav(path: Path) -> tuple[bytes, int, int]:
    """(PCM 16 bit, frequenza, canali) di un MP3, OGG, FLAC o WAV."""
    import audiofile
    return audiofile.pcm16(path)


class LoopPlayer(QObject):
    """Un sottofondo in loop. play(path, loop_start_frame, loop_end_frame); stop() sfuma in 150 ms."""
    position = Signal(int)          # fotogramma attuale (per il cursore del Developer Kit)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sink = None
        self.dev = None
        self._volume = 1.0
        self.rate = 44100
        self._fade = QTimer(self, interval=15, timeout=self._fade_step)
        self._fade_left = 0
        self._in = QTimer(self, interval=15, timeout=self._fade_in_step)   # entrata sfumata
        self._in_left = self._in_steps = 0
        self._tick = QTimer(self, interval=40, timeout=self._report)
        self.path: Path | None = None

    def isPlaying(self) -> bool:
        return self.sink is not None and self.dev is not None

    def setVolume(self, v: float) -> None:
        self._volume = max(0.0, min(1.0, float(v)))
        if self.sink is not None and not self._fade.isActive() and not self._in.isActive():
            self.sink.setVolume(self._volume)

    def play(self, path: Path, loop_start: int = 0, loop_end: int = 0, begin: int = 0, stop_after_frames: int = 0,
             tail_end: int = 0, fade_in_ms: int = 0):
        """loop_end 0 = fine del file; stop_after_frames > 0: si ferma da solo dopo quei fotogrammi; tail_end > loop_end:
        coda sovrapposta (quello che c'è tra loop_end e tail_end suona sopra l'inizio del giro successivo)."""
        from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink
        self._kill()
        try:
            pcm, rate, ch = read_wav(path)
        except (OSError, EOFError, ValueError) as e:
            log.warning("Loop: impossibile leggere %s: %s", path, e)
            return False
        fb = 2 * ch
        frames = len(pcm) // fb
        le = loop_end if 0 < loop_end <= frames else frames
        ls = max(0, min(le - 1, loop_start))
        fmt = QAudioFormat()
        fmt.setSampleRate(rate)
        fmt.setChannelCount(ch)
        fmt.setSampleFormat(QAudioFormat.Int16)
        import audio as audiodev
        device = audiodev.device()
        self.sink = QAudioSink(device, fmt, self) if device is not None else QAudioSink(fmt, self)
        self.sink.setVolume(0.0 if fade_in_ms > 0 else self._volume)
        if fade_in_ms > 0:
            self._in_steps = self._in_left = max(1, fade_in_ms // 15)
            self._in.start()
        self.dev = _LoopDevice(pcm, fb, ls, le, max(0, min(frames - 1, begin)), tail_end, rate)
        if stop_after_frames > 0:
            self.dev.stop_after = stop_after_frames
        self.dev.open(QIODevice.ReadOnly)
        self.rate = rate
        self.path = path
        self.sink.stateChanged.connect(self._state)
        self.sink.start(self.dev)
        self._tick.start()
        return True

    def frame(self) -> int:
        return self.dev.frame() if self.dev is not None else 0

    def _report(self):
        if self.dev is not None:
            self.position.emit(self.dev.frame())

    def _state(self, st):
        from PySide6.QtMultimedia import QAudio
        if st == QAudio.State.IdleState and self.dev is not None and self.dev.stop_after is not None \
                and self.dev.played >= self.dev.stop_after:
            self._kill()
            self.finished.emit()

    def _fade_in_step(self):
        if self.sink is None or self._fade.isActive():
            self._in.stop()
            return
        self._in_left -= 1
        x = 1 - self._in_left / self._in_steps
        self.sink.setVolume(self._volume * x * x)          # curva morbida: parte piano
        if self._in_left <= 0:
            self._in.stop()

    def stop(self, fade_ms: int = 150):
        if self.sink is None:
            return
        cur = self.sink.volume()
        self._in.stop()
        if self._volume > 0 and cur < self._volume:      # ancora in entrata: esce da dove era arrivato
            self._volume = cur
        if fade_ms <= 0:
            self._kill()
            return
        self._fade_left = max(1, fade_ms // 15)
        self._fade_steps = self._fade_left
        self._fade.start()

    def _fade_step(self):
        if self.sink is None:
            self._fade.stop()
            return
        self._fade_left -= 1
        self.sink.setVolume(self._volume * self._fade_left / self._fade_steps)
        if self._fade_left <= 0:
            self._fade.stop()
            self._kill()

    def _kill(self):
        self._tick.stop()
        self._fade.stop()
        self._in.stop()
        if self.sink is not None:
            try:
                self.sink.stop()
            except RuntimeError:
                pass
            self.sink.deleteLater()
        if self.dev is not None:
            self.dev.close()
        self.sink = None
        self.dev = None
