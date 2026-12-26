"""Visualizzatore audio multibanda: analisi dello spettro in tempo reale e disegno fluido a 60 fps.

L'audio arriva già decodificato da QtMultimedia (QAudioBufferOutput, Qt 6.8+): per ogni blocco si calcolano
più spettri su finestre sovrapposte (circa 60 al secondo), raggruppati in bande a scala logaritmica
con una leggera compensazione degli acuti. Il guadagno si adatta da solo al volume del brano.
Il disegno leviga i valori nel tempo (salita rapida, discesa morbida) e tra bande vicine,
con barre arrotondate, una curva d'inviluppo luminosa e i picchi che ricadono piano.
"""
import math
import time
from collections import deque

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import theme

try:
    import numpy as np
except ImportError:          # senza numpy il visualizzatore resta spento
    np = None

FFT_SIZE = 2048
FPS = 60


class Analyzer(QObject):
    """Riceve i blocchi audio e produce fotogrammi di livelli (0..1) per banda."""

    def __init__(self, bands: int = 64, fmin: float = 35.0, fmax: float = 16000.0, parent=None):
        super().__init__(parent)
        self.bands, self.fmin, self.fmax = bands, fmin, fmax
        self.frames: deque = deque(maxlen=24)
        self._rate = 0
        self._ring = np.zeros(FFT_SIZE, dtype=np.float32) if np is not None else None
        self._pending = 0.0
        self._ref = -20.0                       # livello di riferimento adattivo (dB)
        self._window = None
        self._bins = None
        self.available = np is not None

    def reset(self):
        self.frames.clear()
        if self._ring is not None:
            self._ring[:] = 0

    def _setup(self, rate: int):
        self._rate = rate
        self._window = np.hanning(FFT_SIZE).astype(np.float32)
        freqs = np.fft.rfftfreq(FFT_SIZE, 1.0 / rate)
        top = min(self.fmax, rate * 0.48)
        edges = np.geomspace(self.fmin, top, self.bands + 1)
        self._bins = []
        for lo, hi in zip(edges[:-1], edges[1:]):
            idx = np.nonzero((freqs >= lo) & (freqs < hi))[0]
            if idx.size == 0:                    # banda più stretta di un bin: il più vicino al centro
                idx = np.array([int(np.argmin(np.abs(freqs - math.sqrt(lo * hi))))])
            self._bins.append(idx)
        centers = np.sqrt(edges[:-1] * edges[1:])
        self._tilt = (4.5 * np.log2(centers / 1000.0)).astype(np.float32)   # +4,5 dB per ottava

    @staticmethod
    def to_mono(buf) -> "np.ndarray | None":
        from PySide6.QtMultimedia import QAudioFormat
        fmt = buf.format()
        ch = max(1, fmt.channelCount())
        sf = fmt.sampleFormat()
        raw = bytes(buf.constData())
        if sf == QAudioFormat.Float:
            a = np.frombuffer(raw, dtype=np.float32)
        elif sf == QAudioFormat.Int16:
            a = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sf == QAudioFormat.Int32:
            a = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sf == QAudioFormat.UInt8:
            a = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            return None
        n = a.size // ch
        return a[:n * ch].reshape(n, ch).mean(axis=1) if ch > 1 else a

    def feed(self, buf) -> None:
        if np is None:
            return
        rate = buf.format().sampleRate()
        if rate <= 0:
            return
        if rate != self._rate:
            self._setup(rate)
        mono = self.to_mono(buf)
        if mono is None or mono.size == 0:
            return
        hop = rate / FPS
        pos = 0
        while pos < mono.size:
            take = int(min(mono.size - pos, max(1, round(hop - self._pending))))
            chunk = mono[pos:pos + take]
            self._ring = np.roll(self._ring, -chunk.size)
            self._ring[-chunk.size:] = chunk
            pos += take
            self._pending += take
            if self._pending >= hop - 0.5:
                self._pending -= hop
                self.frames.append(self._spectrum())

    def _spectrum(self):
        spec = np.abs(np.fft.rfft(self._ring * self._window)) / (FFT_SIZE / 4)
        power = spec * spec
        mags = np.array([math.sqrt(float(power[idx].mean())) for idx in self._bins], dtype=np.float32)
        db = 20.0 * np.log10(mags + 1e-9) + self._tilt
        peak = float(db.max())
        # riferimento: sale subito coi passaggi forti, scende lentamente (guadagno automatico)
        self._ref = peak if peak > self._ref else max(-45.0, self._ref - 0.06)
        span = 52.0
        return np.clip((db - (self._ref - span)) / span, 0.0, 1.0) ** 1.35

    def pop(self):
        """Fotogramma successivo (None se non ce ne sono). Se si accumulano, si salta avanti."""
        if not self.frames:
            return None
        while len(self.frames) > 6:
            self.frames.popleft()
        return self.frames.popleft()


class Visualizer(QWidget):
    """Barre arrotondate + inviluppo luminoso + picchi che ricadono; si ferma da solo nel silenzio."""

    def __init__(self, player, k: float, bands: int = 84, parent=None):
        super().__init__(parent)
        self.player = player
        self.k = k
        self.n = bands
        self.analyzer = Analyzer(bands, parent=self)
        self.level = [0.0] * bands
        self.target = [0.0] * bands
        self.peaks = [0.0] * bands
        self.peak_v = [0.0] * bands
        self._last = time.monotonic()
        self._timer = QTimer(self, interval=int(1000 / FPS), timeout=self._tick)
        self._timer.setTimerType(Qt.PreciseTimer)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.message = ""
        if not self.analyzer.available:
            self.enabled = False
            self.message = "Visualizzatore non disponibile: manca numpy (python -m pip install numpy)"
        else:
            self.enabled = player.attach_visualizer(self._on_buffer)
            if not self.enabled:
                self.message = "Visualizzatore non disponibile: " + (player.visualizer_error or "audio non accessibile")
        self._got_audio = False
        self._watchdog = QTimer(self, singleShot=True, interval=3500, timeout=self._check_audio)
        player.stateChanged.connect(self._state)

    def _on_buffer(self, buf):
        if not self._got_audio:
            self._got_audio = True
            if self.message:
                self.message = ""
                self.update()
        if self.isVisible():
            self.analyzer.feed(buf)
            if not self._timer.isActive():
                self._last = time.monotonic()
                self._timer.start()

    def _check_audio(self):
        """La musica suona ma l'audio non arriva al visualizzatore: lo si dice (e si scrive nel registro)."""
        if getattr(self.player, "external_audio", False):
            return                                  # CD audio: lo suona Windows, l'audio non passa da Qube
        if self.enabled and self.player.playing and not self._got_audio:
            import os
            self.message = "Il visualizzatore non riceve l'audio da questo sistema"
            import log
            log.warning("Visualizzatore: nessun dato audio dopo 3,5 s di riproduzione (QT_MEDIA_BACKEND=%s)",
                        os.environ.get("QT_MEDIA_BACKEND", "predefinito"))
            self.update()

    def _state(self, playing: bool):
        if playing and self.enabled and not self._got_audio and self.isVisible():
            self._watchdog.start()
        if not playing:
            self.analyzer.reset()
            self.target = [0.0] * self.n
        if not self._timer.isActive() and self.isVisible():
            self._last = time.monotonic()
            self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now
        frame = self.analyzer.pop()
        if frame is not None:
            # levigatura tra bande vicine
            f = list(frame)
            n = self.n
            self.target = [(f[max(0, i - 1)] * 0.25 + f[i] * 0.5 + f[min(n - 1, i + 1)] * 0.25) for i in range(n)]
        elif not self.player.playing:
            self.target = [0.0] * self.n
        up = 1 - math.exp(-dt * 28)              # salita rapida
        down = 1 - math.exp(-dt * 7)             # discesa morbida
        active = False
        for i in range(self.n):
            t, v = self.target[i], self.level[i]
            v += (t - v) * (up if t > v else down)
            self.level[i] = v
            # picchi: restano un attimo, poi ricadono con gravità
            if v >= self.peaks[i]:
                self.peaks[i], self.peak_v[i] = v, -0.35
            else:
                self.peak_v[i] += dt * 2.2
                if self.peak_v[i] > 0:
                    self.peaks[i] = max(v, self.peaks[i] - self.peak_v[i] * dt)
            if v > 0.002 or self.peaks[i] > 0.002:
                active = True
        self.update()
        if not active and not self.player.playing:
            self._timer.stop()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if self.message:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(max(10, int(15 * self.k))))
            p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter | Qt.TextWordWrap, "♪  " + self.message)
            return
        base = h * 0.78                          # linea di base: sotto c'è il riflesso
        n = self.n
        gap = max(2.0, w / n * 0.36)
        bw = (w - gap * (n - 1)) / n
        rad = min(bw / 2, 4 * self.k)
        rest = max(1.5, 2 * self.k)
        accent = QColor(theme.ACCENT)
        hover = QColor(theme.ACCENT_HOVER)
        top_c = QColor(hover)
        top_c.setAlpha(235)
        bot_c = QColor(accent)
        bot_c.setAlpha(90)
        grad = QLinearGradient(0, base - h * 0.75, 0, base)
        grad.setColorAt(0, top_c)
        grad.setColorAt(1, bot_c)
        refl = QLinearGradient(0, base, 0, h)
        rc = QColor(accent)
        rc.setAlpha(60)
        refl.setColorAt(0, rc)
        rc.setAlpha(0)
        refl.setColorAt(1, rc)
        tops = []
        # linea di base continua (a riposo si vede solo questa)
        line_c = QColor(accent)
        line_c.setAlpha(70)
        p.setPen(QPen(line_c, max(1.0, 1.2 * self.k)))
        p.drawLine(QPointF(0, base), QPointF(w, base))
        p.setPen(Qt.NoPen)
        for i, v in enumerate(self.level):
            x = i * (bw + gap)
            bh = v * base * 0.96
            tops.append(QPointF(x + bw / 2, base - max(rest, bh)))
            if bh < rest:
                continue
            r = QRectF(x, base - bh, bw, bh)
            p.setBrush(grad)
            p.drawRoundedRect(r, min(rad, bh / 2), min(rad, bh / 2))
            rh = min(h - base - 2, bh * 0.35)
            if rh > 1:
                p.setBrush(refl)
                p.drawRoundedRect(QRectF(x, base + 2, bw, rh), min(rad, rh / 2), min(rad, rh / 2))
        # inviluppo: curva morbida (Catmull-Rom) sopra le barre, con alone
        if len(tops) > 2 and max(self.level) > 0.01:
            path = QPainterPath(tops[0])
            for i in range(len(tops) - 1):
                p0 = tops[max(0, i - 1)]
                p1, p2 = tops[i], tops[i + 1]
                p3 = tops[min(len(tops) - 1, i + 2)]
                c1 = QPointF(p1.x() + (p2.x() - p0.x()) / 6, p1.y() + (p2.y() - p0.y()) / 6)
                c2 = QPointF(p2.x() - (p3.x() - p1.x()) / 6, p2.y() - (p3.y() - p1.y()) / 6)
                path.cubicTo(c1, c2, p2)
            path.translate(0, -max(4.0, 6 * self.k))
            glow = QColor(hover)
            glow.setAlpha(50)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(glow, max(4.0, 7 * self.k), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            line = QColor("#ffffff")
            line.setAlpha(170)
            p.setPen(QPen(line, max(1.2, 1.8 * self.k), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
        # picchi
        p.setPen(Qt.NoPen)
        cap = QColor(theme.ACCENT_HOVER)
        cap.setAlpha(150)
        p.setBrush(cap)
        ch = max(1.5, 2 * self.k)
        for i, pk in enumerate(self.peaks):
            if pk > 0.04 and pk - self.level[i] > 0.03:
                x = i * (bw + gap)
                y = base - pk * base * 0.96 - ch - 2 * self.k
                p.drawRoundedRect(QRectF(x, y, bw, ch), ch / 2, ch / 2)
