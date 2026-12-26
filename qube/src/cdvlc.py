"""CD audio con VLC integrato (libvlc, vedi vlcbackend).

VLC legge il disco e decodifica; l'audio però non lo suona VLC: arriva a Qube (callback audio di libvlc,
PCM 16 bit stereo 44,1 kHz) che lo manda all'uscita scelta in Impostazioni › Audio (QAudioSink) e al
visualizzatore. Così volume, uscita e visualizzatore sono gli stessi dei file musicali.
"""
from __future__ import annotations

import ctypes
import time

from PySide6.QtCore import QByteArray, QObject, QTimer, Signal

import log

RATE, CHANNELS, BYTES = 44100, 2, 4          # 16 bit stereo


class PcmOut(QObject):
    """Uscita audio di Qube per il PCM di VLC (QAudioSink in modalità "push")."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink
        import audio as audiodev
        fmt = QAudioFormat()
        fmt.setSampleRate(RATE)
        fmt.setChannelCount(CHANNELS)
        fmt.setSampleFormat(QAudioFormat.Int16)
        self.fmt = fmt
        dev = audiodev.device()
        self.sink = QAudioSink(dev, fmt, self) if dev is not None else QAudioSink(fmt, self)
        self.sink.setBufferSize(RATE * BYTES // 6)          # ~0,17 s: il visualizzatore va col suono
        self.on_play = None                                 # funzione(bytes) per l'audio appena mandato
        self.io = None
        self.pending = bytearray()
        self._volume = 0.7
        self._timer = QTimer(self, interval=20, timeout=self._drain)

    def write(self, data: bytes):
        if self.io is None:
            self.io = self.sink.start()
            self.sink.setVolume(self._volume)
            self._timer.start()
            from PySide6.QtMultimedia import QAudio
            if self.sink.error() != QAudio.Error.NoError and not getattr(self, "_warned", False):
                self._warned = True
                log.warning("CD con VLC: uscita audio non disponibile (%s)", self.sink.error())
        self.pending += data
        self._drain()

    def backlog_ms(self) -> int:
        """Audio già ricevuto da VLC ma non ancora sentito (in attesa + nel buffer della scheda)."""
        queued = len(self.pending)
        if self.io is not None:
            queued += max(0, self.sink.bufferSize() - self.sink.bytesFree())
        return int(queued * 1000 / (RATE * BYTES))

    def _drain(self):
        if self.io is None or not self.pending:
            return
        free = self.sink.bytesFree()
        if free <= 0:
            return
        n = min(free, len(self.pending)) // BYTES * BYTES
        if n:
            chunk = bytes(self.pending[:n])
            done = self.io.write(chunk)
            if done > 0:
                del self.pending[:done]
                if self.on_play is not None:
                    self.on_play(chunk[:done])

    def pause(self):
        self.sink.suspend()

    def resume(self):
        self.sink.resume()

    def flush(self):
        self.pending.clear()
        if self.io is not None:
            self.sink.reset()
            self.io = None

    def set_volume(self, v: float):
        self._volume = v
        self.sink.setVolume(v)

    def stop(self):
        self._timer.stop()
        self.pending.clear()
        self.sink.stop()
        self.io = None


class VlcCd(QObject):
    positionChanged = Signal(int)
    stateChanged = Signal(bool)
    finished = Signal()
    error = Signal(str)
    pcm = Signal(object)                   # QAudioBuffer per il visualizzatore
    _ended = Signal()                      # dal thread di VLC
    _audio = Signal(bytes)                 # dal thread di VLC
    _ctl = Signal(str)                     # pausa / ripresa / svuota, dal thread di VLC

    def __init__(self, parent=None):
        super().__init__(parent)
        import vlcbackend
        vlc = vlcbackend._load()
        inst = vlcbackend.instance()
        if vlc is None or inst is None:
            raise RuntimeError("VLC non disponibile")
        self.vlc, self.inst = vlc, inst
        self.mp = inst.media_player_new()
        self.playing = False
        self.active = False
        self._volume = 0.7
        self._queued = 0                       # byte mandati dal thread di VLC e non ancora arrivati qui
        self._natural = False                  # il brano dopo parte perché il precedente è finito (senza pause)
        self.out = PcmOut(self)
        self.out.on_play = self._to_visualizer
        self._ended.connect(self._on_end)
        self._audio.connect(self._on_audio)
        self._ctl.connect(self._on_ctl)
        ev = self.mp.event_manager()
        ev.event_attach(vlc.EventType.MediaPlayerEndReached, lambda _e: self._ended.emit())
        ev.event_attach(vlc.EventType.MediaPlayerEncounteredError,
                        lambda _e: self.error.emit("VLC non riesce a leggere il CD"))
        # l'audio decodificato arriva a Qube (callback C: vanno tenute in vita)
        D = vlc.CallbackDecorators
        self._cb = (D.AudioPlayCb(self._cb_play), D.AudioPauseCb(lambda o, pts: self._ctl.emit("pause")),
                    D.AudioResumeCb(lambda o, pts: self._ctl.emit("resume")),
                    D.AudioFlushCb(lambda o, pts: self._ctl.emit("flush")), D.AudioDrainCb(lambda o: None))
        self.mp.audio_set_callbacks(*self._cb, None)
        self.mp.audio_set_format("S16N", RATE, CHANNELS)
        self._timer = QTimer(self, interval=400, timeout=self._poll)

    # --- audio dal thread di VLC
    def _cb_play(self, opaque, samples, count, pts):
        if count <= 0 or not samples:
            return
        data = ctypes.string_at(samples, count * BYTES)
        self._queued += len(data)
        self._audio.emit(data)
        # VLC decodifica in anticipo: se Qube ha già più di un secondo da suonare, VLC aspetta
        limit = RATE * BYTES
        t0 = time.monotonic()
        while self.active and self._queued + len(self.out.pending) > limit and time.monotonic() - t0 < 2:
            time.sleep(0.01)

    def _on_audio(self, data: bytes):
        self._queued = max(0, self._queued - len(data))
        self.out.write(data)

    def _to_visualizer(self, data: bytes):
        """Audio appena passato alla scheda: va al visualizzatore (così le barre seguono quello che si sente)."""
        try:
            from PySide6.QtMultimedia import QAudioBuffer
            self.pcm.emit(QAudioBuffer(QByteArray(data), self.out.fmt))
        except Exception:                      # noqa: BLE001
            pass

    def _on_ctl(self, what: str):
        if what == "pause":
            self.out.pause()
        elif what == "resume":
            self.out.resume()
        elif what == "flush":
            self.out.flush()

    # --- comandi
    def play_number(self, drive: str, number: int, offset_ms: int = 0) -> bool:
        d = drive.rstrip("\\").rstrip("/")
        media = self.inst.media_new(f"cdda:///{d}/")
        media.add_option(f":cdda-track={number}")
        if not self._natural:
            self.out.flush()                   # scelto un altro brano: quello che restava non si sente più
        self._natural = False                  # brano successivo naturale: l'audio continua senza pause
        self.mp.set_media(media)
        if self.mp.play() < 0:
            self.error.emit("VLC non riesce ad aprire il CD")
            return False
        self.active = True
        if offset_ms:
            QTimer.singleShot(400, lambda: self.seek(offset_ms))
        self._timer.start()
        log.info("CD con VLC: %s traccia %d", drive, number)
        return True

    def _poll(self):
        if not self.active:
            return
        self.positionChanged.emit(self.position())
        p = bool(self.mp.is_playing())
        if p != self.playing:
            self.playing = p
            self.stateChanged.emit(p)

    def _on_end(self):
        if not self.active:
            return
        self._natural = True
        self.active = False
        self._timer.stop()
        if self.playing:
            self.playing = False
            self.stateChanged.emit(False)
        self.finished.emit()

    def pause(self):
        self.mp.set_pause(1)
        self.out.pause()

    def resume(self):
        self.mp.set_pause(0)
        self.out.resume()

    def toggle(self):
        self.pause() if self.playing else self.resume()
        QTimer.singleShot(150, self._poll)

    def seek(self, ms: int):
        self._natural = False
        self.out.flush()
        self.mp.set_time(max(0, int(ms)))

    def stop(self):
        self.active = False
        self._timer.stop()
        try:
            self.mp.stop()
        except Exception:                      # noqa: BLE001
            pass
        self.out.stop()
        if self.playing:
            self.playing = False
            self.stateChanged.emit(False)

    def close(self):
        self.stop()
        try:
            self.mp.release()
        except Exception:                      # noqa: BLE001
            pass

    def position(self) -> int:
        """Posizione di quello che si sente (VLC è un po' avanti: c'è l'audio in attesa)."""
        return max(0, self.mp.get_time() - self.out.backlog_ms())

    def set_volume(self, v: float):
        self._volume = max(0.0, min(1.0, v))
        self.out.set_volume(self._volume)
