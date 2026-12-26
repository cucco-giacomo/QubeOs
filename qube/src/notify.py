"""Notifiche: le notifiche a cubo (CubeToast, quelle che non chiedono niente) e la vecchia scheda in alto a destra.

È una piccola finestra sempre in primo piano che non prende mai il focus né i clic: compare sopra qView,
sopra la finestra normale e sopra i giochi in finestra o a schermo intero senza bordi.
"""
import time

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import icons
import musiclib
import theme

SHOW_MS = 4200


# notifiche silenziate (configurazione iniziale, primi 10 secondi di Qube): si scartano, non si accodano
MUTED = None


def muted() -> bool:
    try:
        return bool(MUTED is not None and MUTED())
    except Exception:                                     # noqa: BLE001
        return False


class TrackToast(QWidget):
    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.title = self.sub = ""
        self.header, self.icon = "IN RIPRODUZIONE", "music"
        self.cover = QImage()
        self.k = 1.0
        self._hide_timer = QTimer(self, singleShot=True, interval=SHOW_MS, timeout=self._slide_out)
        self._anim = QPropertyAnimation(self, b"pos", self)
        self._anim.setDuration(320)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade.setDuration(320)
        self._out = False
        self._anim.finished.connect(self._after_anim)

    def show_track(self, title: str, artist: str, album: str, cover: QImage, screen=None):
        self.show_message("IN RIPRODUZIONE", "music", title or "Brano senza titolo",
                          "  ·  ".join(x for x in (artist, album) if x), cover, screen)

    def show_message(self, header: str, icon: str, title: str, sub: str, cover: QImage, screen=None):
        """Notifica generica (es. "DISCO INSERITO"): intestazione con icona, titolo, sottotitolo e immagine."""
        if muted():
            return
        self.header, self.icon = header, icon
        screen = screen or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        self.k = max(0.7, min(2.0, screen.geometry().height() / 1080))
        k = self.k
        self.title = title
        self.sub = sub
        self.cover = cover if cover is not None else QImage()
        w, h = int(440 * k), int(108 * k)
        self.resize(w, h)
        margin = int(24 * k)
        end = QPoint(geo.right() - w - margin, geo.top() + margin)
        start = QPoint(geo.right() + 4, end.y())
        self._out = False
        self._anim.stop()
        self._fade.stop()
        if not self.isVisible():
            self.move(start)
            self.setWindowOpacity(0.0)
            self.show()
            self._anim.setStartValue(start)
        else:
            self._anim.setStartValue(self.pos())
        self._anim.setEndValue(end)
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(1.0)
        self._anim.start()
        self._fade.start()
        self.raise_()
        _on_top(self)
        self.update()
        self._hide_timer.start()

    def _slide_out(self):
        self._out = True
        self._anim.stop()
        self._anim.setStartValue(self.pos())
        self._anim.setEndValue(self.pos() + QPoint(int(60 * self.k), 0))
        self._fade.stop()
        self._fade.setStartValue(self.windowOpacity())
        self._fade.setEndValue(0.0)
        self._anim.start()
        self._fade.start()

    def _after_anim(self):
        if self._out:
            self.hide()

    def paintEvent(self, e):
        k = self.k
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = 16 * k
        p.setPen(QPen(theme.qcolor(theme.TEXT, 40), 1))
        p.setBrush(theme.qcolor(theme.SURFACE_2, 242))
        p.drawRoundedRect(r, radius, radius)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(r.x(), r.y() + radius, 4 * k, r.height() - 2 * radius), 2 * k, 2 * k)
        m = 14 * k
        cs = r.height() - 2 * m
        cover = QRectF(r.x() + m + 4 * k, r.y() + m, cs, cs)
        img = self.cover
        if img.isNull():
            img = musiclib.placeholder(self.title, self.sub, int(cs * 2), label=False)
        clip = QPainterPath()
        clip.addRoundedRect(cover, 10 * k, 10 * k)
        p.save()
        p.setClipPath(clip)
        p.drawImage(cover, img.scaled(int(cs * 2), int(cs * 2), Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        p.restore()
        x = cover.right() + 14 * k
        tw = r.right() - x - m
        hf = theme.font_px(int(12 * k), QFont.Bold)
        tf = theme.font_px(int(19 * k), QFont.Bold)
        sf = theme.font_px(int(14 * k))
        ih = 14 * k
        p.drawPixmap(QRectF(x, r.y() + m + 2 * k, ih, ih).toRect(), icons.pixmap(self.icon, theme.ACCENT_HOVER, int(ih)))
        p.setFont(hf)
        p.setPen(QColor(theme.ACCENT_HOVER))
        p.drawText(QRectF(x + ih + 6 * k, r.y() + m, tw, 18 * k), Qt.AlignLeft | Qt.AlignVCenter, self.header)
        p.setFont(tf)
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(x, r.y() + m + 22 * k, tw, 28 * k), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(tf).elidedText(self.title, Qt.ElideRight, int(tw)))
        p.setFont(sf)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(x, r.y() + m + 50 * k, tw, 22 * k), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(sf).elidedText(self.sub, Qt.ElideRight, int(tw)))


# --------------------------------------------------------------------------- notifiche a cubo
def _clamp(t: float) -> float:
    return max(0.0, min(1.0, t))


def _seg(t: float, a: float, b: float) -> float:
    return _clamp((t - a) / (b - a)) if b > a else float(t >= b)


def _ease_out(t: float) -> float:
    return 1 - (1 - t) ** 3


def _ease_back(t: float, s: float = 1.7) -> float:
    t -= 1
    return t * t * ((s + 1) * t + s) + 1


def _mix(c1: QColor, c2: QColor, t: float) -> QColor:
    return QColor(int(c1.red() + (c2.red() - c1.red()) * t), int(c1.green() + (c2.green() - c1.green()) * t),
                  int(c1.blue() + (c2.blue() - c1.blue()) * t))


def _on_top(w: QWidget) -> None:
    """Sempre in primo piano davvero (anche sopra qView e i giochi senza bordi), senza prendere il focus."""
    try:
        import winctl
        winctl.keep_topmost(int(w.winId()))
    except Exception:                                        # noqa: BLE001
        pass


_diag_left = [3]


def _diagnose(w: QWidget, text: str) -> None:
    """Le prime notifiche di ogni avvio finiscono nel registro con posizione e stato: se non si vedono, si capisce
    perché (finestra fuori dallo schermo, non mostrata, trasparente…)."""
    if _diag_left[0] <= 0:
        return
    _diag_left[0] -= 1

    def report():
        try:
            import log
            g = w.geometry()
            scr = w.screen().name() if w.screen() is not None else "?"
            log.info("Notifica «%s»: visibile=%s %dx%d in %d,%d · schermo %s · opacità %.2f",
                     text[:60], w.isVisible(), g.width(), g.height(), g.x(), g.y(), scr, w.windowOpacity())
        except Exception:                                    # noqa: BLE001
            pass
    QTimer.singleShot(400, report)


# tipi di notifica → icona (chi chiama può anche indicarla direttamente)
ICON_HINTS = (("controller", "gamepad"), ("pad", "gamepad"), ("batteria", "bolt"), ("download", "download"),
              ("scaric", "download"), ("install", "download"), ("aggiornament", "refresh"), ("obiettiv", "trophy"),
              ("home", "home"), ("copertin", "image"), ("tema", "palette"), ("sfond", "image"),
              ("carattere", "font"), ("suon", "volume"), ("audio", "volume"), ("wi-fi", "wifi"), ("rete", "globe"),
              ("bluetooth", "bluetooth"), ("disco", "disc"), ("cd", "disc"), ("dvd", "film"), ("steam", "library"),
              ("gioco", "gamepad"), ("errore", "info"), ("impossibile", "info"), ("non ", "info"),
              ("salvat", "check"), ("aggiunt", "check"), ("rimoss", "trash"), ("musica", "music"),
              ("brano", "music"), ("meteo", "sun"))


def guess_icon(text: str) -> str:
    low = (text or "").lower()
    for word, icon in ICON_HINTS:
        if word in low:
            return icon
    return "cube"


class CubeToast(QWidget):
    """Notifiche che non chiedono niente: un cubo del colore di Qube compare, la faccia di destra si srotola
    (lunga quanto il testo) e il testo appare sopra; se il testo non sta in una riga, dalla faccia srotolata si
    spiega un lato verso il basso con la seconda riga. Poi tutto si riavvolge. Nella vista NXE in alto al
    centro, altrove in basso al centro. Finestra sempre in primo piano che non prende né focus né clic: si vede
    sopra qView, la finestra desktop e i giochi in finestra o senza bordi."""

    HOLD = 3.2                      # secondi con il testo aperto

    def __init__(self):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.k = 1.0
        self.lines: list[str] = []
        self.icon = "cube"
        self.nxe = False
        self.t = 0.0
        self._start = 0.0
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._queue: list[tuple] = []

    # API compatibile con TrackToast
    def show_track(self, title: str, artist: str, album: str, cover: QImage = None, screen=None):
        self.show_note(" · ".join(x for x in (title or "Brano senza titolo", artist) if x), "music", screen)

    def show_message(self, header: str, icon: str, title: str, sub: str, cover: QImage = None, screen=None):
        self.show_note(" · ".join(x for x in (title, sub) if x) or header.capitalize(), icon, screen)

    def show_note(self, text: str, icon: str = "", screen=None, area=None):
        """area: rettangolo (coordinate dello schermo) in cui centrarla, di solito la finestra di qView."""
        if not text or muted():
            return
        if self.isVisible() and self.t < self._hold_end:       # una nuova notifica sostituisce quella aperta
            self._queue = [(text, icon, screen, area)]
            self.t = max(self.t, self._hold_end)                # quella aperta si riavvolge subito
            self._start = time.monotonic() - self.t
            return
        self._open(text, icon, screen)

    def _open(self, text: str, icon: str, screen, area=None):
        import skin
        screen = screen or QGuiApplication.primaryScreen()
        geo = area if area is not None else screen.geometry()
        self.k = k = max(0.7, min(2.0, screen.geometry().height() / 1080))
        self.nxe = skin.nxe()
        self.icon = icon or guess_icon(text)
        self.S = 58 * k
        self.font = theme.font_px(int(23 * k))
        if self.nxe:
            self.font.setFamily(theme.nxe_family())
            self.font.setWeight(QFont.Light)
        fm = QFontMetrics(self.font)
        maxw = 560 * k
        self.pad = 20 * k
        words = text.split()
        if fm.horizontalAdvance(text) <= maxw or len(words) < 2:
            self.lines = [fm.elidedText(text, Qt.ElideRight, int(maxw * 1.25))]
        else:                                   # due righe di lunghezza simile
            best = None
            for i in range(1, len(words)):
                a, b = " ".join(words[:i]), " ".join(words[i:])
                w = max(fm.horizontalAdvance(a), fm.horizontalAdvance(b))
                if best is None or w < best[0]:
                    best = (w, a, b)
            self.lines = [fm.elidedText(best[1], Qt.ElideRight, int(maxw * 1.25)),
                          fm.elidedText(best[2], Qt.ElideRight, int(maxw * 1.25))]
        self.W = max(140 * k, max(fm.horizontalAdvance(l) for l in self.lines) + 2 * self.pad + 4)
        two = len(self.lines) > 1
        unroll = 0.35 + 0.25 * self.W / (520 * k)
        self._t_unroll = (0.35, 0.35 + unroll)
        self._t_text = (self._t_unroll[1] - 0.1, self._t_unroll[1] + 0.2)
        e = self._t_text[1]
        self._t_flap = self._t_text2 = None
        if two:
            self._t_flap, self._t_text2 = (e, e + 0.35), (e + 0.25, e + 0.5)
            e += 0.5
        self._hold_end = e + self.HOLD
        self._total = self._hold_end + 0.7
        # finestra: cubo + faccia srotolata + lato in basso, più il margine per l'ombra e il rimbalzo
        m = int(24 * k)
        self._m = m
        w = int(self.S + self.W + 2 * m)
        h = int(self.S * (1.9 if two else 1.0) + self.S * 0.32 + 2 * m)
        self.resize(w, h)
        x = geo.x() + (geo.width() - w) // 2
        y = geo.y() + int(24 * k) if self.nxe else geo.bottom() - h - int(96 * k)   # sopra la fila dei tasti
        self.move(x, y)
        self.t = 0.0
        self._start = time.monotonic()
        self.show()
        self.raise_()
        _on_top(self)
        self._timer.start()
        _diagnose(self, text)

    def _tick(self):
        self.t = time.monotonic() - self._start
        if self.t >= self._total:
            self._timer.stop()
            self.hide()
            if self._queue:
                self._open(*self._queue.pop(0))
            return
        self.update()

    def paintEvent(self, e):
        if not self.lines:
            return
        t, S, W, k = self.t, self.S, self.W, self.k
        d = S * 0.32
        x, y = self._m, self._m + d
        out = _seg(t, self._hold_end, self._total)
        k_un = _ease_out(_seg(t, *self._t_unroll)) * (1 - _ease_out(_seg(out, 0.0, 0.55)))
        k_cube = _ease_back(_seg(t, 0.0, 0.35)) if t < self._hold_end else 1 - _ease_out(_seg(out, 0.5, 1.0))
        k_txt = _seg(t, *self._t_text) * (1 - _seg(out, 0.0, 0.2))
        two = self._t_flap is not None
        k_flap = _ease_out(_seg(t, *self._t_flap)) * (1 - _ease_out(_seg(out, 0.0, 0.35))) if two else 0.0
        k_txt2 = _seg(t, *self._t_text2) * (1 - _seg(out, 0.0, 0.15)) if two else 0.0
        if k_cube <= 0.001:
            return
        accent = QColor(theme.ACCENT)
        top_c, side_c = accent.lighter(135), accent.darker(165)
        if self.nxe:
            panel, ink = QColor("#f3f5f6"), QColor("#2b3036")
        else:
            panel, ink = _mix(QColor(theme.SURFACE), QColor(theme.TEXT), 0.13), QColor(theme.TEXT)
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        with theme.unscaled():
            cx, cy = x + S / 2, y + S / 2
            p.translate(cx, cy)
            p.scale(k_cube, k_cube)
            p.translate(-cx, -cy)
            base = min(1.0, k_cube * 1.5)
            p.setOpacity(base)
            p.setPen(Qt.NoPen)
            for i in range(6):                   # ombra morbida
                p.setBrush(QColor(0, 0, 0, 12))
                p.drawRoundedRect(QRectF(x - i, y + 6 * k - i * 0.4, S + W * k_un + d * (1 - k_un) + 2 * i, S + 2 * i),
                                  4 + i, 4 + i)
                if k_flap > 0.001:
                    p.drawRoundedRect(QRectF(x + S - i, y + S + 6 * k - i * 0.4, W + 2 * i, S * 0.9 * k_flap + 2 * i),
                                      4 + i, 4 + i)
            # la faccia di destra si srotola, incernierata al bordo destro della faccia frontale
            far_x = x + S + d + (W - d) * k_un
            lift = -d * (1 - k_un)
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPolygonF
            p.setBrush(_mix(side_c, panel, k_un))
            p.drawPolygon(QPolygonF([QPointF(x + S, y), QPointF(far_x, y + lift), QPointF(far_x, y + S + lift),
                                     QPointF(x + S, y + S)]))
            if k_flap > 0.001:                   # il lato che si spiega verso il basso
                fh = S * 0.9 * k_flap
                p.setBrush(_mix(panel.darker(170), panel.darker(108), k_flap))
                p.drawRect(QRectF(x + S, y + S, W, fh))
                p.setPen(QPen(QColor(0, 0, 0, 30), 1))
                p.drawLine(QPointF(x + S, y + S), QPointF(x + S + W, y + S))
                p.setPen(Qt.NoPen)
            if k_un < 1:                         # coperchio: sparisce mentre la faccia si apre
                p.setOpacity(base * (1 - k_un))
                p.setBrush(top_c)
                p.drawPolygon(QPolygonF([QPointF(x, y), QPointF(x + d, y - d), QPointF(x + S + d, y - d),
                                         QPointF(x + S, y)]))
                p.setOpacity(base)
            from PySide6.QtGui import QLinearGradient
            g = QLinearGradient(x, y, x, y + S)
            g.setColorAt(0, accent.lighter(112))
            g.setColorAt(1, accent.darker(110))
            p.setBrush(g)
            p.drawRect(QRectF(x, y, S, S))
            isz = S * 0.52
            pm = icons.pixmap(self.icon, "#ffffff", int(isz))
            p.drawPixmap(QRectF(x + (S - isz) / 2, y + (S - isz) / 2, isz, isz), pm, QRectF(pm.rect()))
            p.setFont(self.font)
            if k_txt > 0:
                p.setOpacity(base * k_txt)
                p.setPen(ink)
                p.drawText(QRectF(x + S + self.pad + (1 - k_txt) * 8 * k, y, W - 2 * self.pad, S),
                           Qt.AlignVCenter | Qt.AlignLeft, self.lines[0])
            if k_txt2 > 0:
                p.setOpacity(base * k_txt2)
                p.setPen(ink)
                p.drawText(QRectF(x + S + self.pad, y + S - 4 * k - (1 - k_txt2) * 6 * k, W - 2 * self.pad, S * 0.9),
                           Qt.AlignVCenter | Qt.AlignLeft, self.lines[1])
