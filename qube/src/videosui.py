"""Video locali: elenco dei video della cartella (Impostazioni › TV) con un fotogramma come copertina.

I fotogrammi si estraggono in sottofondo, uno alla volta e solo mentre la pagina è aperta (QMediaPlayer
con un QVideoSink: si apre il video, si va a circa un decimo della durata e si prende il primo
fotogramma). Restano in cache come JPEG nella cartella dati, quindi la seconda volta sono immediati.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import log
import sounds
import theme


def _thumb_dir() -> Path:
    from library import data_dir
    d = data_dir() / "video_thumbs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def thumb_path(path: str, size: int = 0) -> Path:
    key = f"{path}|{size}".encode("utf-8", "replace")
    return _thumb_dir() / (hashlib.sha1(key).hexdigest()[:20] + ".jpg")


class Thumbnailer(QObject):
    """Estrae un fotogramma per video, uno alla volta."""
    ready = Signal(str)                    # percorso del video

    def __init__(self, parent=None):
        super().__init__(parent)
        self.queue: list = []
        self.busy = None
        self.player = None
        self.sink = None
        self._timeout = QTimer(self, singleShot=True, interval=8000, timeout=self._give_up)

    def request(self, items: list):
        """items: [(percorso, dimensione)] nell'ordine in cui servono."""
        self.queue = [it for it in items if not thumb_path(*it).exists()]
        if self.busy is None:
            self._next()

    def stop(self):
        self.queue.clear()
        self._finish()

    def _setup(self):
        if self.player is not None:
            return True
        try:
            from PySide6.QtMultimedia import QMediaPlayer, QVideoSink
        except ImportError:
            return False
        self.player = QMediaPlayer(self)
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        self.sink.videoFrameChanged.connect(self._frame)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(lambda *_: self._give_up())
        return True

    def _next(self):
        if not self.queue or not self._setup():
            self.busy = None
            return
        self.busy = self.queue.pop(0)
        self._seeked = False
        self.player.setSource(QUrl.fromLocalFile(self.busy[0]))
        self._timeout.start()

    def _status(self, st):
        from PySide6.QtMultimedia import QMediaPlayer
        if self.busy is None:
            return
        if st in (QMediaPlayer.LoadedMedia, QMediaPlayer.BufferedMedia) and not self._seeked:
            self._seeked = True
            dur = self.player.duration()
            pos = int(min(dur * 0.1, 120_000)) if dur > 0 else 5000
            self._target = pos * 1000          # µs, come startTime() dei fotogrammi
            self.player.setPosition(pos)
            self.player.play()                 # il primo fotogramma dopo il salto arriva al sink
            self.player.setPlaybackRate(4.0)
        elif st == QMediaPlayer.InvalidMedia:
            self._give_up()

    def _frame(self, frame):
        if self.busy is None or not self._seeked or not frame.isValid():
            return
        if 0 <= frame.startTime() < getattr(self, "_target", 0) - 2_000_000:
            return                             # fotogramma di prima del salto
        img = frame.toImage()
        if img.isNull():
            return
        img = img.scaled(480, 270, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        dest = thumb_path(*self.busy)
        try:
            img.save(str(dest), "JPG", 85)
        except OSError:
            pass
        done = self.busy[0]
        self._finish()
        self.ready.emit(done)
        QTimer.singleShot(50, self._next)

    def _give_up(self):
        if self.busy is not None:
            log.info("Video: anteprima non disponibile per %s", self.busy[0])
        self._finish()
        QTimer.singleShot(50, self._next)

    def _finish(self):
        self._timeout.stop()
        self.busy = None
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())


def _size(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB".replace(".", ",") if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"


class LocalVideosPage(QWidget):
    """Elenco a righe: anteprima a sinistra, titolo, cartella e dimensione. Su/giù scorre (morbido),
    A riproduce, B torna indietro."""
    back = Signal()
    play = Signal(str, str)                # percorso, titolo

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl, self.k = ctl, k
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.items: list = []
        self.current = 0
        self._scroll = 0.0
        self._hl = 0.0                         # posizione animata dell'evidenziatore (in righe)
        self._images: dict = {}
        self.thumbs = Thumbnailer(self)
        self.thumbs.ready.connect(self._thumb_ready)
        from tiles import _anim
        self._scroll_anim = _anim(self, 300, self._set_scroll)
        self._hl_anim = _anim(self, 200, self._set_hl)
        ctl.videos.changed.connect(self.reload)

    def px(self, n: float) -> float:
        return n * self.k

    # --- dati
    def reload(self):
        self.items = list(self.ctl.videos.videos)
        self.current = max(0, min(self.current, len(self.items) - 1))
        self._hl = float(self.current)
        if self.isVisible():
            self.thumbs.request([(p, s) for p, _, s, _ in self._visible_first()])
        self.update()

    def _visible_first(self):
        """Prima i video vicini alla selezione: le anteprime arrivano dove si sta guardando."""
        c = self.current
        return sorted(self.items, key=lambda it: abs(self.items.index(it) - c))

    def _thumb_ready(self, path: str):
        self._images.pop(path, None)
        self.update()

    def _image(self, path: str, size: int):
        if path not in self._images:
            f = thumb_path(path, size)
            img = QImage(str(f)) if f.exists() else QImage()
            self._images[path] = img if not img.isNull() else None
        return self._images[path]

    def showEvent(self, e):
        super().showEvent(e)
        self.reload()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.thumbs.stop()

    # --- geometria
    def _row_h(self) -> float:
        return self.px(150)

    def _top(self) -> float:
        return self.px(190)

    def _ensure_visible(self):
        h, view = self._row_h(), self.height() - self._top() - self.px(60)
        y = self.current * h
        target = self._scroll
        if y < target:
            target = y
        elif y + h > target + view:
            target = y + h - view
        target = max(0.0, min(max(0.0, len(self.items) * h - view), target))
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(self._scroll)
        self._scroll_anim.setEndValue(target)
        self._scroll_anim.start()

    def _set_scroll(self, v):
        self._scroll = float(v)
        self.update()

    def _set_hl(self, v):
        self._hl = float(v)
        self.update()

    def _select(self, i: int):
        i = max(0, min(len(self.items) - 1, i))
        if i == self.current:
            return
        sounds.play("move")
        self._hl_anim.stop()
        self._hl_anim.setStartValue(self._hl)
        self._hl_anim.setEndValue(float(i))
        self._hl_anim.start()
        self.current = i
        self._ensure_visible()

    # --- input
    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self.back.emit()
        elif k == Qt.Key_Up:
            self._select(self.current - 1)
        elif k == Qt.Key_Down:
            self._select(self.current + 1)
        elif k in (Qt.Key_PageUp, Qt.Key_Left):
            self._select(self.current - 5)
        elif k in (Qt.Key_PageDown, Qt.Key_Right):
            self._select(self.current + 5)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and self.items:
            path, title, _, _ = self.items[self.current]
            self.play.emit(path, title)
        else:
            super().keyPressEvent(e)

    def _row_at(self, y: float) -> int:
        i = int((y - self._top() + self._scroll) // self._row_h())
        return i if 0 <= i < len(self.items) and y >= self._top() else -1

    def mousePressEvent(self, e):
        i = self._row_at(e.position().y())
        if i >= 0:
            if i == self.current:
                path, title, _, _ = self.items[i]
                self.play.emit(path, title)
            else:
                self._select(i)

    def wheelEvent(self, e):
        self._select(self.current - (1 if e.angleDelta().y() > 0 else -1))

    # --- disegno
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, QColor(theme.SURFACE_2))
        g.setColorAt(1, QColor(theme.BG))
        p.fillRect(self.rect(), g)
        px = self.px
        m = px(80)
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font_px(int(px(44)), QFont.Bold))
        p.drawText(QRectF(m, px(60), w - 2 * m, px(60)), Qt.AlignLeft | Qt.AlignVCenter, "Video locali")
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font_px(int(px(18))))
        folder = getattr(self.ctl.videos, "folder", "") or ""
        sub = f"{len(self.items)} video  ·  {folder}" if self.items else \
            "Nessun video trovato. Scegli la cartella in Impostazioni › TV."
        p.drawText(QRectF(m, px(118), w - 2 * m, px(36)), Qt.AlignLeft | Qt.AlignVCenter, sub)

        top, rh = self._top(), self._row_h()
        p.save()
        p.setClipRect(QRectF(0, top - px(12), w, h - top))
        # evidenziatore (scivola da una riga all'altra)
        if self.items:
            y = top + self._hl * rh - self._scroll
            r = QRectF(m - px(14), y, w - 2 * m + px(28), rh - px(14))
            p.setPen(QPen(QColor(theme.ACCENT), max(2.0, px(2.5))))
            p.setBrush(theme.qcolor(theme.ACCENT, 40))
            p.drawRoundedRect(r, px(16), px(16))
        first = max(0, int(self._scroll // rh) - 1)
        for i in range(first, min(len(self.items), first + int(h // rh) + 3)):
            path, title, size, _ = self.items[i]
            y = top + i * rh - self._scroll
            th = rh - px(34)
            tw = th * 16 / 9
            box = QRectF(m, y + px(10), tw, th)
            clip = QPainterPath()
            clip.addRoundedRect(box, px(10), px(10))
            p.save()
            p.setClipPath(clip, Qt.IntersectClip)
            img = self._image(path, size)
            if img is not None:
                p.drawImage(box, img.scaled(int(tw * 2), int(th * 2), Qt.KeepAspectRatioByExpanding,
                                            Qt.SmoothTransformation))
            else:
                gg = QLinearGradient(box.topLeft(), box.bottomRight())
                gg.setColorAt(0, QColor("#2a3550"))
                gg.setColorAt(1, QColor("#10151f"))
                p.fillRect(box, gg)
                import icons
                s = th * 0.36
                p.drawPixmap(QRectF(box.center().x() - s / 2, box.center().y() - s / 2, s, s).toRect(),
                             icons.pixmap("film", theme.MUTED, int(s)))
            p.restore()
            x = box.right() + px(28)
            p.setPen(QColor(theme.TEXT))
            p.setFont(theme.font_px(int(px(24)), QFont.Bold))
            p.drawText(QRectF(x, y + px(22), w - x - m, px(36)), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(title, Qt.ElideRight, int(w - x - m)))
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(int(px(17))))
            parent = Path(path).parent.name
            p.drawText(QRectF(x, y + px(62), w - x - m, px(30)), Qt.AlignLeft | Qt.AlignVCenter,
                       "  ·  ".join(t for t in (Path(path).suffix.lstrip(".").upper(), _size(size), parent) if t))
        p.restore()
