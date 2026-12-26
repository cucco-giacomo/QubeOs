"""Riproduzione dei DVD video a schermo intero dentro qView.

Il film arriva da discserve (i VOB del titolo come un file unico) e viene disegnato da questo widget:
i fotogrammi escono da un QVideoSink e si disegnano con il formato giusto (16:9 o 4:3 letto dal DVD),
così sopra il video si possono disegnare i comandi. Col controller:
A play/pausa · sinistra/destra 10 secondi · LB/RB 1 minuto · Y lingua dell'audio · B esce.
"""
import sys
import time

from PySide6.QtCore import QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

import icons
import log
import theme

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer, QVideoSink
    AVAILABLE = True
except ImportError:                          # QtMultimedia mancante
    AVAILABLE = False

OSD_SECONDS = 3.5


def _fmt(ms: int) -> str:
    s = max(0, int(ms // 1000))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _keep_awake(on: bool):
    """Durante il film lo schermo non si spegne e il PC non va in sospensione."""
    import linuxsys
    linuxsys.inhibit_sleep("video", on)


class VideoPage(QWidget):
    closed = Signal()

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.hide()
        self.title = ""
        self.aspect = None
        self.langs: list = []
        self.image = QImage()
        self.message = ""
        self._note = ""                       # avviso breve (es. lingua dell'audio)
        self._note_until = 0.0
        self._osd_until = 0.0
        self.player = None
        self.vlcp = None                      # VLC integrato (vlcbackend), per i DVD
        self.using_vlc = False
        self.zap = None                       # IPTV: zap(+1/-1) cambia canale (su/giù, LB/RB)
        if not AVAILABLE:
            return
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        import audio as audiodev
        audiodev.track(self.audio)          # uscita scelta in Impostazioni › Audio
        self.sink = QVideoSink(self)
        self.player.setVideoSink(self.sink)
        # metodo di un QObject: il segnale (emesso dal thread video) arriva nel thread dell'interfaccia
        self.sink.videoFrameChanged.connect(self._frame)
        self.player.errorOccurred.connect(self._error)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.playbackStateChanged.connect(lambda _: self.update())
        self._timer = QTimer(self, interval=250, timeout=self._tick)

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    # --- apertura e chiusura
    def open(self, url: str, title: str, aspect: str = "16:9", langs: list | None = None, volume: float = 0.8,
             dvd: bool = False):
        self.title = title
        self.dvd = dvd
        # formato del DVD (gli IFO lo dicono); per i file si usa quello dei fotogrammi
        self.aspect = {"4:3": 4 / 3, "16:9": 16 / 9}.get(aspect)
        self.langs = list(langs or [])
        self.image = QImage()
        self.message = "" if AVAILABLE else "Riproduzione video non disponibile (QtMultimedia mancante)"
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._show_osd()
        if self.player is None:
            return
        log.info("DVD: riproduzione di «%s»", title)
        self.audio.setVolume(volume)
        self.player.setSource(QUrl(url))
        self.player.play()
        self._timer.start()
        _keep_awake(True)

    def open_vlc(self, mrl: str, title: str, aspect: str = "16:9", volume: float = 0.8) -> str:
        """DVD (anche protetti) con VLC integrato: i fotogrammi arrivano qui, niente altre finestre.
        Restituisce "" o il motivo per cui non si può."""
        import vlcbackend
        if self.vlcp is None:
            try:
                self.vlcp = vlcbackend.VlcPlayer(self)
            except Exception as e:            # noqa: BLE001
                return str(e)
            self.vlcp.frame.connect(self._vlc_frame)
            self.vlcp.ended.connect(self.close_video)
            self.vlcp.failed.connect(self._vlc_failed)
        self.title, self.dvd, self.using_vlc = title, True, True
        self.aspect = {"4:3": 4 / 3, "16:9": 16 / 9}.get(aspect, 16 / 9)
        self.langs = []
        self.image = QImage()
        self.message = ""
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._show_osd()
        log.info("DVD: «%s» con VLC integrato (%s)", title, mrl)
        self.vlcp.open(mrl, self.aspect, volume)
        if getattr(self, "_timer", None) is not None:
            self._timer.start()
        _keep_awake(True)
        return ""

    def _vlc_frame(self, img):
        if self.using_vlc and self.isVisible():
            self.image = img
            self.update()

    def _vlc_failed(self, msg: str):
        log.warning("VLC: %s", msg)
        self.message = msg
        self.update()

    def close_video(self):
        if not self.isVisible():
            return
        self.zap = None
        if self.using_vlc and self.vlcp is not None:
            self.vlcp.stop()
            self.using_vlc = False
            if getattr(self, "_timer", None) is not None:
                self._timer.stop()
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
            self._timer.stop()
        _keep_awake(False)
        self.image = QImage()
        self.hide()
        self.closed.emit()

    # --- eventi del lettore
    def _frame(self, frame):
        img = frame.toImage()
        if not img.isNull():
            self.image = img
            self.update()

    def _error(self, err, msg):
        if err == QMediaPlayer.NoError:
            return
        log.warning("Video: errore di riproduzione: %s", msg)
        if getattr(self, "dvd", False):
            self.message = ("Questo DVD non si può leggere.\nQuasi sempre è un DVD commerciale protetto da copia (CSS): "
                            "il sistema non permette di leggerlo senza decifrarlo, e Qube non può farlo.")
        else:
            self.message = "Impossibile riprodurre il video" + (f": {msg}" if msg else "")
        self.update()

    def _status(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self.close_video()
        else:
            self.update()

    def _tick(self):
        if time.monotonic() < self._osd_until + 0.3 or self._note or self.message:
            self.update()
        playing = self._is_playing()
        self.setCursor(Qt.BlankCursor if playing and time.monotonic() > self._osd_until else Qt.ArrowCursor)

    def _is_playing(self) -> bool:
        if self.using_vlc and self.vlcp is not None:
            return self.vlcp.playing
        return self.player is not None and self.player.playbackState() == QMediaPlayer.PlayingState

    def _pos_dur(self) -> tuple[int, int]:
        if self.using_vlc and self.vlcp is not None:
            return self.vlcp.position(), self.vlcp.duration()
        if self.player is None:
            return 0, 0
        return self.player.position(), self.player.duration()

    def _show_osd(self):
        self._osd_until = time.monotonic() + OSD_SECONDS
        self.update()

    # --- comandi
    def toggle(self):
        if self.using_vlc and self.vlcp is not None:
            self.vlcp.toggle()
            self._show_osd()
            return
        if self.player is None:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()
        self._show_osd()

    def seek(self, delta_ms: int):
        if self.using_vlc and self.vlcp is not None:
            pos, dur = self._pos_dur()
            target = max(0, pos + delta_ms)
            self.vlcp.seek(min(target, dur - 1000) if dur > 0 else target)
            self._show_osd()
            return
        if self.player is None or not self.player.isSeekable():
            return
        dur = self.player.duration()
        pos = max(0, self.player.position() + delta_ms)
        self.player.setPosition(min(pos, dur - 1000) if dur > 0 else pos)
        self._show_osd()

    def next_audio(self):
        if self.using_vlc and self.vlcp is not None:
            name = self.vlcp.next_audio()
            self._note_text(f"Audio: {name}" if name else "Un'unica lingua dell'audio")
            return
        if self.player is None:
            return
        tracks = self.player.audioTracks()
        if len(tracks) < 2:
            self._note_text("Un'unica lingua dell'audio")
            return
        i = (self.player.activeAudioTrack() + 1) % len(tracks)
        self.player.setActiveAudioTrack(i)
        name = self.langs[i] if i < len(self.langs) and len(self.langs) == len(tracks) else ""
        if not name:
            lang = tracks[i].value(QMediaMetaData.Language)
            try:
                from PySide6.QtCore import QLocale
                name = QLocale(lang).nativeLanguageName() if lang else ""
            except Exception:
                name = ""
        self._note_text(f"Audio: {name or f'traccia {i + 1}'}")

    def _note_text(self, text: str):
        self._note, self._note_until = text, time.monotonic() + 2.5
        self._show_osd()

    def keyPressEvent(self, e):
        k = e.key()
        if self.zap is not None and k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown):
            self.zap(-1 if k in (Qt.Key_Up, Qt.Key_PageUp) else 1)   # canale prima / dopo
            return
        if self.using_vlc and self.vlcp is not None:
            # menu del DVD: le frecce scelgono le voci, A conferma
            nav = {Qt.Key_Up: "up", Qt.Key_Down: "down", Qt.Key_Left: "left", Qt.Key_Right: "right",
                   Qt.Key_Return: "activate", Qt.Key_Enter: "activate"}
            if k in nav and self.vlcp.in_menu():
                self.vlcp.navigate(nav[k])
                return
            if k in (Qt.Key_MediaPrevious, Qt.Key_M):          # LT: menu del DVD
                self.vlcp.navigate("menu")
                self._note_text("Menu del DVD")
                return
            if k == Qt.Key_MediaNext:                            # RT: capitolo successivo
                self.vlcp.next_chapter()
                self._note_text("Capitolo successivo")
                return
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.close_video()
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space, Qt.Key_MediaPlay, Qt.Key_MediaTogglePlayPause):
            self.toggle()
        elif k == Qt.Key_Left:
            self.seek(-10_000)
        elif k == Qt.Key_Right:
            self.seek(10_000)
        elif k in (Qt.Key_PageUp, Qt.Key_Q):
            self.seek(-60_000)
        elif k in (Qt.Key_PageDown, Qt.Key_E):
            self.seek(60_000)
        elif k == Qt.Key_Y:
            self.next_audio()
        else:
            self._show_osd()

    def focusNextPrevChild(self, nxt: bool) -> bool:
        return False

    def wheelEvent(self, e):
        self._show_osd()

    def mousePressEvent(self, e):
        self.toggle()

    def resizeEvent(self, e):
        super().resizeEvent(e)

    # --- disegno
    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#000000"))
        w, h = self.width(), self.height()
        if not self.image.isNull():
            a = self.aspect or self.image.width() / max(1, self.image.height())
            vw = min(w, h * a)
            vh = vw / a
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF((w - vw) / 2, (h - vh) / 2, vw, vh), self.image)
        now = time.monotonic()
        px = self.px
        if self.message:
            p.setPen(QColor("#f4f6fa"))
            p.setFont(theme.font_px(px(24), QFont.DemiBold))
            p.drawText(self.rect().adjusted(px(80), 0, -px(80), 0), Qt.AlignCenter | Qt.TextWordWrap,
                       self.message + "\n\nB per tornare indietro")
            return
        player = self.player
        if self.using_vlc:
            loading = self.image.isNull()
        else:
            loading = player is not None and player.mediaStatus() in (
                QMediaPlayer.LoadingMedia, QMediaPlayer.StalledMedia, QMediaPlayer.BufferingMedia) and self.image.isNull()
        if loading:
            p.setPen(QColor(255, 255, 255, 170))
            p.setFont(theme.font_px(px(22)))
            p.drawText(self.rect(), Qt.AlignCenter, "Lettura del DVD…")
        if self._note and now > self._note_until:
            self._note = ""
        if self._note:
            p.setFont(theme.font_px(px(20), QFont.DemiBold))
            tw = p.fontMetrics().horizontalAdvance(self._note) + px(40)
            r = QRectF(w - tw - px(48), px(40), tw, px(50))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(r, px(12), px(12))
            p.setPen(QColor("#f4f6fa"))
            p.drawText(r, Qt.AlignCenter, self._note)
        paused = not self._is_playing() and (self.using_vlc or player is not None)
        if self.using_vlc and self.vlcp is not None and self.vlcp.in_menu():
            paused = False                         # nel menu del DVD i comandi non servono
        if now > self._osd_until and not paused:
            return
        # comandi in basso
        band = px(190)
        g = QLinearGradient(0, h - band, 0, h)
        g.setColorAt(0, QColor(0, 0, 0, 0))
        g.setColorAt(1, QColor(0, 0, 0, 215))
        p.fillRect(QRectF(0, h - band, w, band), g)
        m = px(60)
        p.setPen(QColor("#f4f6fa"))
        p.setFont(theme.font_px(px(30), QFont.Bold))
        p.drawText(QRectF(m, h - px(160), w - 2 * m, px(44)), Qt.AlignLeft | Qt.AlignVCenter,
                   ("❚❚  " if paused else "") + self.title)
        pos, dur = self._pos_dur()
        bar = QRectF(m, h - px(100), w - 2 * m, px(6))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 60))
        p.drawRoundedRect(bar, px(3), px(3))
        if dur > 0:
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * min(1.0, pos / dur), bar.height()),
                              px(3), px(3))
        p.setPen(QColor(255, 255, 255, 170))
        p.setFont(theme.font_px(px(16)))
        p.drawText(QRectF(m, h - px(84), w - 2 * m, px(30)), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{_fmt(pos)}  /  {_fmt(dur)}" if dur > 0 else _fmt(pos))
        p.drawText(QRectF(m, h - px(84), w - 2 * m, px(30)), Qt.AlignRight | Qt.AlignVCenter,
                   icons.keys_text("A pausa  ·  ← → 10 s  ·  LB RB 1 min  ·  Y audio  ·  LT menu  ·  RT capitolo  ·  B esci"
                                   if self.using_vlc else "A pausa  ·  ← → 10 s  ·  LB RB 1 min  ·  Y audio  ·  B esci"))
