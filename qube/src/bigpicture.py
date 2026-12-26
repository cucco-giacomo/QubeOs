"""qView: modalità a schermo intero per TV e controller (internamente "Big Picture").

Dashboard ispirata a Xbox 360 (2011): schede home / libreria / musica / impostazioni.
Nella home il gioco in corso (o l'ultimo avviato) occupa una tessera grande in primo piano.
La libreria è unica, con i filtri per launcher (Tutti, Recenti, Steam, PC).
"""
import time

from PySide6.QtCore import QDate, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QImage, QKeySequence, QLinearGradient, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLayout, QStackedWidget, QVBoxLayout, QWidget

import covers
import fx
import icons
import music
import sounds
import theme
import winctl
from confirm import ConfirmPanel
from gamepage import GamePage
from library import Game
from musicui import MusicPanel
from qsettings import SECTIONS, SYSTEM, SettingsView
from tiles import Tile, TileBoard, _anim, featured_layout, flow, paint_tile
from widgets import PLATFORM_NAME, PivotBar, filter_games, most_recent, relative_time

TABS = [  # chiave, (etichetta storica), etichetta
    ("friends", "amici", "Amici"),     # prima della Home (LB dalla Home); qView si apre comunque sulla Home
    ("home", "home", "Home"),
    ("library", "libreria", "Libreria"),
    ("music", "musica", "Musica"),
    ("tv", "tv", "TV"),
    ("perf", "prestazioni", "Prestazioni"),
    ("store", "store", "Store"),
    ("settings", "impostazioni", "Impostazioni"),
]
TAB_KEYS = [t[0] for t in TABS]
HOME = TAB_KEYS.index("home")
LIB_FILTERS = [("all", "Tutti"), ("recent", "Recenti"), ("steam", "Steam"), ("manual", "PC")]


def lib_filters(games) -> list[tuple[str, str]]:
    """Filtri della libreria: Tutti, Recenti, poi un filtro per ogni negozio che ha giochi, e PC."""
    from widgets import PLATFORM_NAME, STORE_ORDER
    have = {g.platform for g in games}
    out = [("all", "Tutti"), ("recent", "Recenti")]
    out += [(p, PLATFORM_NAME[p].replace(" Games", "").replace(" Connect", "")) for p in STORE_ORDER if p in have]
    if "manual" in have:
        out.append(("manual", "PC"))
    return out


def _fmt_time(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


# --------------------------------------------------------------------------- barra dei tasti

def _cap(text: str) -> str:
    """Suggerimento tradotto, con l'iniziale maiuscola."""
    import i18n
    t = i18n.tr(text)
    return t[:1].upper() + t[1:]


class HintBar(QWidget):
    """Suggerimenti dei tasti del controller, in basso."""
    GLYPH_COLORS = {"A": "#3ea83a", "B": "#d8322e", "X": "#2f6fd6", "Y": "#e8b521"}

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.hints: list[tuple[str, str]] = []
        self.right = ""
        self.setFixedHeight(self.px(70))

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    def set_hints(self, hints: list[tuple[str, str]], right: str = ""):
        self.hints, self.right = hints, right
        self.update()

    def _hint_width(self, f: float) -> float:
        """Larghezza dei suggerimenti con le misure moltiplicate per f."""
        gf = theme.font_px(max(1, int(self.px(14) * f)), QFont.Bold)
        tf = theme.font_px(max(1, int(self.px(18) * f)))
        x = 0.0
        for glyph, text in self.hints:
            if glyph in self.GLYPH_COLORS and not icons.is_keycap(glyph):
                x += self.px(30) * f
            else:
                x += QFontMetrics(gf).horizontalAdvance(icons.glyph(glyph)) + self.px(18) * f
            x += self.px(10) * f
            x += QFontMetrics(tf).horizontalAdvance(_cap(text)) + self.px(38) * f
        return x

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))
        p.fillRect(QRectF(self.px(80), 0, self.width() - self.px(160), 1), theme.qcolor(theme.TEXT, 40))
        avail = self.width() - self.px(160)
        right_font = theme.font_px(self.px(15))
        import i18n
        right = i18n.tr(self.right) if self.right else ""
        right_w = QFontMetrics(right_font).horizontalAdvance(right) + self.px(30) if right else 0
        # se non c'è spazio: prima sparisce il testo a destra, poi i suggerimenti si rimpiccioliscono
        f = 1.0
        show_right = bool(self.right) and self._hint_width(1.0) + right_w <= avail
        need = self._hint_width(1.0)
        if need > avail and need > 0:
            f = max(0.6, avail / need * 0.98)
        cy = self.height() / 2
        x = float(self.px(80))
        q = lambda n: self.px(n) * f
        gf = theme.font_px(max(1, int(self.px(14) * f)), QFont.Bold)
        tf = theme.font_px(max(1, int(self.px(18) * f)))
        for glyph, text in self.hints:
            p.setFont(gf)
            if glyph in self.GLYPH_COLORS and not icons.is_keycap(glyph):
                d = q(30)
                r = QRectF(x, cy - d / 2, d, d)
            else:
                w = QFontMetrics(gf).horizontalAdvance(icons.glyph(glyph)) + q(18)
                r = QRectF(x, cy - q(13), w, q(26))
            icons.paint_button(p, r, glyph, theme.TEXT, gf)     # disegnato come il pacchetto di icone
            x = r.right() + q(10)
            p.setFont(tf)
            p.setPen(QColor(theme.TEXT))
            text = _cap(text)                       # già tradotto: la misura è quella del testo disegnato
            tw = QFontMetrics(tf).horizontalAdvance(text)
            p.drawText(QRectF(x, 0, tw + 4, self.height()), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextDontClip, text)
            x += tw + q(38)
        if show_right:
            p.setFont(right_font)
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(0, 0, self.width() - self.px(80), self.height()), Qt.AlignRight | Qt.AlignVCenter,
                       right)


# --------------------------------------------------------------------------- batteria del controller

class BatteryChip(QWidget):
    """Batteria del controller senza fili (SDL e /sys/class/power_supply), accanto all'ora.
    Col cavo o senza controller non c'è."""

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.st = None
        self.setFocusPolicy(Qt.NoFocus)
        self._font = theme.font_px(int(20 * k), QFont.DemiBold)
        self._timer = QTimer(self, interval=15000, timeout=self.refresh)
        self._timer.start()
        QTimer.singleShot(0, self.refresh)
        QTimer.singleShot(4000, self.refresh)              # la percentuale Bluetooth arriva da un thread
        self.hide()

    def refresh(self):
        import gamepad
        try:
            st = gamepad.battery_status()
        except Exception:                                   # noqa: BLE001
            st = None
        if st is not None and st["kind"] != "batteria":
            st = None
        self.st = st
        self.setVisible(st is not None)
        if st is not None:
            self.setToolTip(f"Batteria del controller: {st['percent']}%" if st["percent"] is not None
                            else "Batteria del controller")
        self.updateGeometry()
        self.update()

    def _text(self) -> str:
        return f"{self.st['percent']}%" if self.st and self.st.get("percent") is not None else ""

    def sizeHint(self):
        w = QFontMetrics(self._font).horizontalAdvance(self._text()) if self._text() else 0
        return QSize(int(w + 62 * self.k), int(48 * self.k))

    def paintEvent(self, e):
        if not self.st:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor(theme.TEXT, 16))
        rad = theme.radius(r.height() / 2, r.width(), r.height())
        p.drawRoundedRect(r, rad, rad)
        k = self.k
        body = QRectF(r.x() + 14 * k, r.center().y() - 8 * k, 30 * k, 16 * k)
        col = QColor(theme.TEXT)
        level = self.st["level"]
        pct = self.st.get("percent")
        low = level == 0 or (pct is not None and pct <= 15)
        p.setPen(QPen(col, max(1.0, 1.6 * k)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(body, 2.5 * k, 2.5 * k)
        p.fillRect(QRectF(body.right() + 1 * k, body.center().y() - 3.5 * k, 3 * k, 7 * k), col)
        inner = body.adjusted(3 * k, 3 * k, -3 * k, -3 * k)
        frac = (pct / 100) if pct is not None else level / 3
        fill = QColor(230, 70, 50) if low else col
        p.fillRect(QRectF(inner.x(), inner.y(), max(2 * k, inner.width() * frac), inner.height()), fill)
        if self._text():
            p.setFont(self._font)
            p.setPen(QColor(230, 70, 50) if low else col)
            p.drawText(QRectF(body.right() + 10 * k, r.y(), r.right() - body.right(), r.height()),
                       Qt.AlignLeft | Qt.AlignVCenter, self._text())


# --------------------------------------------------------------------------- meteo

class WeatherChip(QWidget):
    """Icona del tempo e temperatura, in alto a destra."""
    clicked = Signal()

    def __init__(self, service, k: float, parent=None):
        super().__init__(parent)
        self.service = service
        self.k = k
        self._hover = False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self._font = theme.font_px(int(24 * k), QFont.DemiBold)
        service.updated.connect(self._updated)
        self._updated(service.data)

    def _updated(self, data: dict):
        self.data = data or {}
        self.setVisible(self.service.enabled)
        if self.data:
            self.setToolTip(f"{self.data['city']}: {self.data['label']}, {self.data['temp']}{self.service.unit}"
                            + ("\n(dati non aggiornati)" if self.data.get("stale") else ""))
        else:
            self.setToolTip("Meteo non disponibile" + (f": {self.service.error}" if self.service.error else ""))
        self.updateGeometry()
        self.update()

    def _text(self) -> str:
        return f"{self.data['temp']}°" if self.data else "—"

    def sizeHint(self):
        w = QFontMetrics(self._font).horizontalAdvance(self._text())
        return QSize(int(w + 66 * self.k), int(48 * self.k))

    def enterEvent(self, e):
        self._hover = True
        self.update()

    def leaveEvent(self, e):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()

    def paintEvent(self, e):
        import weather
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor(theme.TEXT, 30 if self._hover else 16))
        rad = theme.radius(r.height() / 2, r.width(), r.height())      # con gli angoli netti: squadrato
        p.drawRoundedRect(r, rad, rad)
        s = 34 * self.k
        icon_r = QRectF(r.x() + 10 * self.k, r.center().y() - s / 2, s, s)
        if self.data:
            weather.paint_icon(p, icon_r, self.data["icon"], self.data.get("day", True))
        else:
            p.setOpacity(0.5)
            weather.paint_icon(p, icon_r, "cloud")
            p.setOpacity(1)
        p.setFont(self._font)
        p.setPen(QColor(theme.TEXT if self.data and not self.data.get("stale") else theme.MUTED))
        p.drawText(QRectF(icon_r.right() + 8 * self.k, r.y(), r.right() - icon_r.right(), r.height()),
                   Qt.AlignLeft | Qt.AlignVCenter, self._text())


class WeatherCard(QWidget):
    """Previsioni: città, condizioni attuali e prossimi giorni."""
    settings_requested = Signal()

    def __init__(self, service, k: float, parent=None):
        super().__init__(parent)
        self.service = service
        self.k = k
        self.setFixedSize(int(470 * k), int(250 * k))
        self.setCursor(Qt.PointingHandCursor)
        service.updated.connect(lambda _: self.isVisible() and self.update())
        self._autohide = QTimer(self, singleShot=True, interval=10_000, timeout=self.hide)

    def showEvent(self, e):
        super().showEvent(e)
        self._autohide.start()

    def refresh(self):
        if time.time() - self.service.data.get("time", 0) > 15 * 60:
            self.service.refresh()
        self.update()

    def mousePressEvent(self, e):
        self.hide()
        self.settings_requested.emit()

    def paintEvent(self, e):
        import weather
        k = self.k
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(theme.qcolor(theme.TEXT, 30), 1))
        p.setBrush(QColor(theme.SURFACE_2))
        p.drawRoundedRect(r, 18 * k, 18 * k)
        d = self.service.data
        m = 24 * k
        if not d:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(int(18 * k)))
            msg = "Meteo non disponibile" + (f"\n{self.service.error}" if self.service.error else "")
            p.drawText(r.adjusted(m, m, -m, -m), Qt.AlignCenter | Qt.TextWordWrap,
                       msg + "\n\nClic per le impostazioni del meteo")
            return
        big = 84 * k
        weather.paint_icon(p, QRectF(r.x() + m, r.y() + m, big, big), d["icon"], d.get("day", True))
        x = r.x() + m + big + 18 * k
        p.setPen(QColor(theme.TEXT))
        p.setFont(theme.font_px(int(46 * k), QFont.Bold))
        p.drawText(QRectF(x, r.y() + m - 6 * k, 200 * k, 56 * k), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{d['temp']}{self.service.unit}")
        p.setFont(theme.font_px(int(17 * k), QFont.DemiBold))
        p.drawText(QRectF(x, r.y() + m + 50 * k, r.right() - x - m, 24 * k), Qt.AlignLeft | Qt.AlignVCenter,
                   d["label"])
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font_px(int(15 * k)))
        city = d["city"] or "Posizione attuale"
        p.drawText(QRectF(x, r.y() + m + 74 * k, r.right() - x - m, 22 * k), Qt.AlignLeft | Qt.AlignVCenter,
                   city + ("  ·  dati non aggiornati" if d.get("stale") else ""))
        days = d.get("days", [])[:5]
        if days:
            top = r.y() + m + big + 26 * k
            cw = (r.width() - 2 * m) / len(days)
            for i, day in enumerate(days):
                cx = r.x() + m + i * cw
                p.setPen(QColor(theme.TEXT if i == 0 else theme.MUTED))
                p.setFont(theme.font_px(int(14 * k), QFont.DemiBold))
                p.drawText(QRectF(cx, top, cw, 20 * k), Qt.AlignCenter, day["day"].capitalize())
                weather.paint_icon(p, QRectF(cx + cw / 2 - 20 * k, top + 24 * k, 40 * k, 40 * k), day["icon"])
                f = theme.font_px(int(15 * k), QFont.DemiBold)
                p.setFont(f)
                hi, lo = f"{day['max']}°", f"{day['min']}°"
                fm = QFontMetrics(f)
                gap = 8 * k
                tw = fm.horizontalAdvance(hi) + gap + fm.horizontalAdvance(lo)
                tx = cx + (cw - tw) / 2
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(tx, top + 68 * k, tw, 20 * k), Qt.AlignLeft | Qt.AlignVCenter, hi)
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(tx, top + 68 * k, tw, 20 * k), Qt.AlignRight | Qt.AlignVCenter, lo)


# --------------------------------------------------------------------------- passaggio tra le schede

def _grab_content(w: QWidget) -> QPixmap:
    """Istantanea trasparente di una pagina: i suoi contenuti senza lo sfondo della finestra
    (QWidget.grab lo riempirebbe col colore del tema, e scorrendo "taglierebbe" lo sfondo)."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QRegion
    dpr = w.devicePixelRatioF()
    pm = QPixmap(max(1, int(w.width() * dpr)), max(1, int(w.height() * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    w.render(pm, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
    return pm


class EdgeView(QWidget):
    """Bordi della pagina della dashboard, sopra le tessere (non riceve clic):
    - a destra, dove la pagina ha spazio libero, si intravede la pagina della scheda successiva,
      in trasparenza, che sfuma verso lo sfondo (come sulle dashboard delle console);
    - dove le tessere continuano oltre il bordo, non vengono tagliate di netto ma sfumano nello sfondo
      (a destra; a sinistra quando la pagina è scorsa).
    Lo sfondo lo ridisegna il Dashboard stesso (`paint_background`), quindi le sfumature combaciano."""

    def __init__(self, dash):
        super().__init__(dash)
        self.dash = dash
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.peek = None                 # istantanea (trasparente) della pagina della scheda successiva
        self.peek_tab = -1

    def clear_peek(self):
        if self.peek is not None:
            self.peek = None
            self.update()

    def refresh_peek(self):
        """La scheda dopo si disegna dal vivo (le sue tessere vere), non da un'istantanea: basta ridisegnare."""
        self.update()

    def _board(self):
        return self.dash.boards.get(TAB_KEYS[self.dash.tab])

    def _fade(self, p: QPainter, x0: float, w: float, to_right: bool):
        """Striscia di sfondo che va da trasparente a pieno (verso il bordo). Ogni striscia si calcola una
        volta per sfondo; durante la dissolvenza tra due sfondi si sovrappongono le due strisce già pronte
        (prima si ricalcolava a ogni fotogramma di ogni animazione)."""
        if w <= 1:
            return
        d = self.dash
        pt = QPointF(x0, 0)
        if d._bg_old is not None and d._fade < 1:
            p.drawPixmap(pt, self._strip(d._bg_old, x0, w, to_right))
            p.save()
            p.setOpacity(p.opacity() * d._fade)
            p.drawPixmap(pt, self._strip(d._bg_now, x0, w, to_right))
            p.restore()
        else:
            p.drawPixmap(pt, self._strip(d._bg_now, x0, w, to_right))

    def _strip(self, bg, x0: float, w: float, to_right: bool) -> QPixmap:
        dpr = self.devicePixelRatioF()
        h = self.height()
        d = self.dash
        key = (id(bg), round(x0, 1), round(w, 1), h, to_right, dpr, self.x(), self.y(), d.width(), d.height())
        cache = self.__dict__.setdefault("_strips", {})
        strip = cache.get(key)
        if strip is not None:
            return strip
        if len(cache) > 8:
            cache.clear()
        strip = QPixmap(int(w * dpr) + 1, int(h * dpr) + 1)
        strip.setDevicePixelRatio(dpr)
        strip.fill(Qt.transparent)
        sp = QPainter(strip)
        origin = self.mapTo(d, QPoint(int(x0), 0))
        src = QRect(origin.x(), origin.y(), int(w) + 1, h)
        sp.drawImage(QRectF(0, 0, src.width(), src.height()), d._composed(bg), QRectF(src))
        sp.setCompositionMode(QPainter.CompositionMode_DestinationIn)
        g = QLinearGradient(0, 0, w, 0)
        g.setColorAt(0.0, QColor(0, 0, 0, 0 if to_right else 255))
        g.setColorAt(1.0, QColor(0, 0, 0, 255 if to_right else 0))
        sp.fillRect(QRectF(0, 0, w + 1, h), g)
        sp.end()
        cache[key] = strip
        return strip

    def paintEvent(self, e):
        board = self._board()
        if board is None or not board.tiles or getattr(self.dash, "_slide", None) is not None:
            return
        p = QPainter(self)
        bx = board.mapTo(self.dash, QPoint(0, 0)).x() - self.x()      # board non è figlia di EdgeView
        w = self.width()
        zone = max(self.dash.px(90), board.uw * 0.5)              # quanto si vede della pagina dopo
        right = bx + max(board._rect(i).right() for i in range(len(board.tiles)))
        if right < w - zone - board.gap and self._paint_next(p, board, right + board.gap * 2.5):
            pass
        elif right > w - 2:
            fw = max(self.dash.px(70), board.uw * 0.32)
            self._fade(p, w - fw, fw, True)                       # le tessere continuano: sfumano
        if board._scroll > 1:
            fw = max(self.dash.px(50), board.uw * 0.22)
            self._fade(p, 0, fw, False)


    def _paint_next(self, p: QPainter, board, x0: float) -> bool:
        """Le prime colonne della scheda successiva, disegnate dal vivo subito dopo le tessere di questa
        (alla stessa altezza), in trasparenza e sfumate verso il bordo destro."""
        d = self.dash
        nxt = d.tab + 1
        if nxt >= len(TAB_KEYS):
            return False
        nb = d.boards.get(TAB_KEYS[nxt])
        if nb is None or nb is board:
            return False
        if nb.size() != board.size():
            nb.resize(board.size())             # pagina nascosta: Qt non la impagina da solo
        if not nb.tiles or not nb.uw:
            return False
        by = board.mapTo(d, QPoint(0, 0)).y() - self.y()
        dx = x0 - nb.pad
        w = self.width()
        dpr = self.devicePixelRatioF()
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.setOpacity(0.55)
        drawn = False
        for t in nb.tiles:
            r = nb._base_rect(t).translated(dx, by)
            if r.left() > w or r.right() < x0:
                continue
            paint_tile(p, r, t, False, False, nb.label_px, dpr, None)
            drawn = True
        p.restore()
        if drawn:
            self._fade(p, x0 + (w - x0) * 0.15, (w - x0) * 0.85, True)
        return drawn


class SlideTransition(QWidget):
    """"Swoosh": la pagina vecchia scivola via (sfumando), la nuova entra dal lato opposto.
    Scorrono solo i contenuti (istantanee trasparenti delle pagine): lo sfondo resta fermo,
    ridisegnato da `background(painter, rettangolo)` del Dashboard esattamente com'è sotto."""
    finished = Signal()

    def __init__(self, parent: QWidget, area, old: QPixmap, new: QPixmap, direction: int, duration: int = 380,
                 background=None):
        super().__init__(parent)
        self.old, self.new, self.dir = old, new, 1 if direction > 0 else -1
        self.background = background
        self.t = 0.0
        self.setGeometry(area)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.anim = _anim(self, duration, self._set)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.finished.connect(self._done)
        self.show()
        self.raise_()
        self.anim.start()

    def _set(self, v):
        self.t = float(v)
        self.update()

    def _done(self):
        self.finished.emit()
        self.hide()
        self.deleteLater()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w = self.width()
        t = self.t
        if self.background is not None:
            p.save()
            p.translate(-self.x(), -self.y())
            self.background(p, self.geometry())
            p.restore()
        else:
            p.fillRect(self.rect(), QColor(theme.BG))
        p.setOpacity(max(0.0, 1 - t * 1.4))
        p.drawPixmap(int(-self.dir * w * 0.55 * t), 0, self.old)
        p.setOpacity(min(1.0, 0.25 + t))
        p.drawPixmap(int(self.dir * w * 0.35 * (1 - t)), 0, self.new)
        # scia luminosa nel colore d'accento che attraversa lo schermo
        p.setOpacity(max(0.0, 0.5 - abs(t - 0.35)) * 0.9)
        x = w * (0.5 - self.dir * (t - 0.35) * 1.6)
        g = QLinearGradient(x - w * 0.18, 0, x + w * 0.18, 0)
        c = QColor(theme.ACCENT)
        c.setAlpha(0)
        g.setColorAt(0.0, c)
        c.setAlpha(110)
        g.setColorAt(0.5, c)
        c.setAlpha(0)
        g.setColorAt(1.0, c)
        p.fillRect(self.rect(), g)


# --------------------------------------------------------------------------- dashboard

class _LateWindow:
    """La finestra di qView cercata solo al momento della chiamata: durante la costruzione della Dashboard
    window() è ancora la Dashboard stessa (non ha i metodi di BigPicture)."""

    def __init__(self, widget):
        self._w = widget

    def __getattr__(self, name):
        return lambda *a, **kw: getattr(self._w.window(), name)(*a, **kw)


class Dashboard(QWidget):
    open_game = Signal(object)
    open_album = Signal(object)
    open_playlist = Signal(str)
    open_perf = Signal(object)
    open_weather = Signal()
    open_social = Signal()
    open_friend = Signal(object)
    resume_game = Signal()
    close_game = Signal()
    open_settings = Signal(str)
    exit_requested = Signal()
    quit_requested = Signal()          # Chiudi Qube (Impostazioni › Sistema): si chiude tutto, non torna al desktop
    tabChanged = Signal(str)

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.store = ctl.store
        self.player: music.MusicPlayer = ctl.music
        self.k = k
        self.tab = HOME
        self.lib_filter = 0
        self.lib_filters = lib_filters(self.store.games)
        self._solo = None                  # un solo filtro della Libreria (Minecraft aperto dalla sua voce)
        self.home_edit = False
        import suggest
        self.tip_index = suggest.first_tip()
        self._tip_timer = QTimer(self, interval=40_000, timeout=lambda: self.next_tip(manual=False))
        self._tip_timer.start()
        self._bg_now = self._bg_old = None
        self._bg_game: Game | None = None
        self._fade = 1.0
        # dissolvenza tra due sfondi: ridisegna tutta la finestra, quindi 30 fotogrammi al secondo bastano
        # (a 4K ogni fotogramma copia e fonde due immagini da 33 MB)
        from PySide6.QtCore import QEasingCurve, QTimeLine
        self._fade_anim = QTimeLine(380, self)
        self._fade_anim.setUpdateInterval(33)
        self._fade_anim.setEasingCurve(QEasingCurve(QEasingCurve.OutCubic))
        self._fade_anim.valueChanged.connect(self._set_fade)
        self._fade_anim.finished.connect(lambda: self._set_fade(1.0))
        self._compose_cache: dict = {}
        self.setAttribute(Qt.WA_OpaquePaintEvent)     # lo sfondo copre tutto: niente cancellazione inutile
        self._bg_timer = QTimer(self, singleShot=True, interval=140, timeout=self._load_background)
        self._bg_wait = False
        # cambi di scheda ravvicinati (LB/RB tenuti o premuti in fretta): niente animazioni d'entrata,
        # dissolvenze dello sfondo e istantanee della scheda dopo finché non ci si ferma (_peek_timer)
        self._last_switch = 0.0
        covers.events().changed.connect(self._bg_arrived)

        px = self.px
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_header())
        self.count = None
        root.addSpacing(px(18))

        self.inner = QStackedWidget()
        self.boards: dict[str, TileBoard] = {}
        for key in TAB_KEYS:
            if key == "music":
                self.music_panel = MusicPanel(self.player, k, lambda: self.ctl.music_folder(),
                                              lambda path: self.ctl.set_music_folder(path), ctl=self.ctl)
                self.music_panel.tabStep.connect(self._tab_step)
                self.music_panel.edgeStep.connect(self.swoosh)
                self.music_panel.openAlbum.connect(self.open_album)
                self.music_panel.openPlaylist.connect(self.open_playlist)
                if self.music_panel.flow is not None:
                    for mb in (self.music_panel.board, self.music_panel.ar_board, self.music_panel.pl_board):
                        mb.contextRequested.connect(lambda t, _pos: self.show_options(t))
                self.inner.addWidget(self.music_panel)
                continue
            board = self._make_board(key)
            self.boards[key] = board
            self.inner.addWidget(self._library_page(board) if key == "library" else board)
        root.addWidget(self.inner, 1)
        self.edges = EdgeView(self)
        self._peek_timer = QTimer(self, singleShot=True, interval=120, timeout=self._refresh_peek)
        for b in self.boards.values():
            b.on_change = self._board_changed
        self.boards["home"].installEventFilter(self)       # Home in modifica: i tasti li gestisce la Dashboard

        self.info = QWidget()
        info = QVBoxLayout(self.info)
        info.setContentsMargins(px(80), px(8), px(80), px(14))
        info.setSpacing(0)
        self.name = QLabel()
        self.name.setFont(theme.font_px(px(34), QFont.Bold))
        self.meta = QLabel()
        self.meta.setFont(theme.font_px(px(17)))
        self.meta.setStyleSheet(f"color: {theme.MUTED};")
        info.addWidget(self.name)
        info.addWidget(self.meta)
        root.addWidget(self.info)

        self.store.changed.connect(self._store_changed)
        self.store.updated.connect(self._store_updated)
        for sig in (self.player.trackChanged, self.player.stateChanged, self.player.metaChanged):
            sig.connect(self._music_changed)
        # album, playlist e mix fissati nella Home esistono solo dopo la lettura della musica: quando arriva
        # (o cambiano le playlist) la Home si ricostruisce, e i riquadri ricompaiono al loro posto
        self._home_music_timer = QTimer(self, singleShot=True, interval=300, timeout=self._home_music_ready)
        self.player.libraryChanged.connect(self._home_music_timer.start)
        self.player.playlistsChanged.connect(self._home_music_timer.start)
        # stile NXE: al posto delle schede e dei riquadri, i canali uno sopra l'altro
        self.nxe = None
        self.nxe_active = False
        import nxeview
        if nxeview.enabled(self.ctl.settings):
            self._nxe_blank = QWidget()
            self.inner.addWidget(self._nxe_blank)
            self.nxe = nxeview.NXEView(self)
            for w in self._brand:
                w.hide()
        QTimer(self, interval=10_000, timeout=self._tick).start()
        # amici di Steam per il riquadro Social: ogni minuto, solo con la Home in vista e se c'è il riquadro
        self._friends_timer = QTimer(self, interval=30_000, timeout=self._refresh_friends)
        self._friends_timer.start()
        QTimer.singleShot(1500, lambda: self._refresh_friends(force=True))
        self._tick()
        self.rebuild()
        self._music_changed()
        self.set_tab(HOME, animate=False)

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    # --- costruzione
    def _build_header(self) -> QWidget:
        px = self.px
        labels = [(t[2]) for t in TABS]
        self.pivot = PivotBar(labels, px(21))
        self.pivot.currentChanged.connect(self._pivot_changed)

        header = QWidget()
        lay = QHBoxLayout(header)
        lay.setContentsMargins(px(56), px(30), px(56), 0)
        logo = QLabel()
        logo.setPixmap(icons.pixmap("cube", size=px(34)))
        name = QLabel("Qube")
        name.setFont(theme.font_px(px(26), QFont.Bold))
        lay.addWidget(logo, 0, Qt.AlignVCenter)
        lay.addSpacing(px(8))
        lay.addWidget(name, 0, Qt.AlignVCenter)
        self._brand = (logo, name)          # con i canali il logo sta in basso a destra (lo disegna la vista)
        lay.addSpacing(px(48))
        lay.addWidget(self.pivot, 0, Qt.AlignVCenter)
        lay.addStretch(1)

        self.now_playing = QLabel()
        self.now_playing.setFont(theme.font_px(px(16)))
        self.now_playing.setStyleSheet(f"color: {theme.MUTED};")
        self.now_playing.setMaximumWidth(px(420))
        lay.addWidget(self.now_playing, 0, Qt.AlignVCenter)
        lay.addSpacing(px(28))

        clock_col = QVBoxLayout()
        clock_col.setSpacing(0)
        self.clock = QLabel()
        self.clock.setFont(theme.font_px(px(26), QFont.Bold))
        self.clock.setAlignment(Qt.AlignRight)
        self.date = QLabel()
        self.date.setFont(theme.font_px(px(14)))
        self.date.setStyleSheet(f"color: {theme.MUTED};")
        self.date.setAlignment(Qt.AlignRight)
        clock_col.addWidget(self.clock)
        clock_col.addWidget(self.date)
        lay.addLayout(clock_col)
        lay.addSpacing(px(24))

        self.battery_chip = BatteryChip(self.k)
        lay.addWidget(self.battery_chip, 0, Qt.AlignVCenter)
        lay.addSpacing(px(10))
        # indicatore del meteo (al posto dell'ingranaggio): clic = previsioni dei prossimi giorni
        self.weather_chip = WeatherChip(self.ctl.weather, self.k)
        self.weather_chip.clicked.connect(self._toggle_weather_card)
        lay.addWidget(self.weather_chip, 0, Qt.AlignVCenter)
        return header

    def _toggle_weather_card(self):
        card = getattr(self, "weather_card", None)
        if card is None:
            card = self.weather_card = WeatherCard(self.ctl.weather, self.k, self)
            card.settings_requested.connect(lambda: self.open_settings.emit("weather"))
        if card.isVisible():
            card.hide()
            return
        sounds.play("enter")
        card.refresh()
        chip = self.weather_chip
        top_right = chip.mapTo(self, chip.rect().bottomRight())
        card.move(top_right.x() - card.width(), top_right.y() + self.px(12))
        card.show()
        card.raise_()
        fx.fade_in(card, 180)

    def _library_page(self, board: TileBoard) -> QWidget:
        """Libreria unica: filtri per launcher sopra le copertine (Y o clic per cambiare filtro)."""
        px = self.px
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(6))
        row = QHBoxLayout()
        row.setContentsMargins(px(80), 0, px(80), 0)
        self.filter_bar = PivotBar([label for _, label in self.lib_filters], px(18), focusable=True)
        self.filter_bar.currentChanged.connect(lambda i: self.set_filter(i, sound=False))
        self.filter_bar.installEventFilter(self)
        row.addWidget(self.filter_bar, 0, Qt.AlignVCenter)
        row.addSpacing(px(24))
        self.filter_hint = QLabel()
        self.filter_hint.setFont(theme.font_px(px(15)))
        self.filter_hint.setStyleSheet(f"color: {theme.MUTED};")
        row.addWidget(self.filter_hint, 0, Qt.AlignVCenter)
        row.addStretch(1)
        lay.addLayout(row)
        lay.addWidget(board, 1)
        return page

    def open_minecraft(self):
        """La voce «Minecraft»: la Libreria con tutte le istanze (Prism e i launcher configurati), da sola: le altre
        schede della Libreria (Tutti, Recenti, i negozi) non compaiono finché non si esce."""
        keys = [k for k, _ in self.lib_filters]
        if "minecraft" not in keys:
            return
        self.set_tab(TAB_KEYS.index("library"), sound=False)
        sounds.play("tab")
        self._set_solo("minecraft")

    def _set_solo(self, key):
        """Libreria con un solo filtro (key) oppure con tutti (None)."""
        keys = [k for k, _ in self.lib_filters]
        if key is not None and key not in keys:
            key = None
        was = self._solo
        self._solo = key
        if key is None:
            if was is not None:                      # Minecraft è un'app: uscendo la Libreria resta com'era
                self.lib_filter = getattr(self, "_lib_filter_before", 0)
            items, idx = [label for _, label in self.lib_filters], min(self.lib_filter, len(keys) - 1)
        else:
            if was is None:
                self._lib_filter_before = self.lib_filter
            self.lib_filter = keys.index(key)
            items, idx = [label for k, label in self.lib_filters if k == key], 0
        self.filter_bar.items = items
        self.filter_bar.updateGeometry()
        self.filter_bar.set_index(idx, emit=False)
        self.filter_bar.update()
        self.filter_bar.setVisible(key is None)        # Minecraft da solo: niente schede della Libreria sopra
        self.filter_hint.setVisible(key is None)
        board = self.boards["library"]
        board.set_builder(self._builder("library"), reset_scroll=True)
        self._update_count()
        if key is not None and TAB_KEYS[self.tab] == "library":
            if not self.filter_bar.hasFocus():
                board.setFocus()
            board.play_intro(1, duration=360, stagger=35)
        win = self.window()
        if hasattr(win, "_update_hints"):
            win._update_hints()                       # con Minecraft da solo niente «Y filtro»

    def set_filter(self, i: int, sound: bool = True):
        if self._solo is not None:                   # Minecraft da solo: non ci sono altre schede
            if sound:
                sounds.play("edge")
            return
        i %= len(self.lib_filters)
        if sound:
            sounds.play("tab")
        self.lib_filter = i
        self.filter_bar.set_index(i, emit=False)
        board = self.boards["library"]
        board.set_builder(self._builder("library"), reset_scroll=True)
        self._update_count()
        if TAB_KEYS[self.tab] == "library":
            if not self.filter_bar.hasFocus():
                board.setFocus()
            board.play_intro(1, duration=360, stagger=35)

    def _make_board(self, key: str) -> TileBoard:
        px = self.px
        portrait = (key == "library")
        if portrait:
            import badges
            board = TileBoard(aspect=badges.portrait_aspect(2 / 3), min_unit_h=px(230), max_unit_h=px(380), max_rows=2, pad=px(80),
                              gap=px(20), top_pad=px(14), label_px=px(17), grow=px(6))
        elif key in ("settings", "store"):
            # guida in stile Xbox 360: elenco delle categorie a sinistra, sottomenu a riquadri a destra
            board = TileBoard(aspect=1.15, min_unit_h=px(66), max_unit_h=px(112), max_rows=6, pad=px(80),
                              gap=px(14), top_pad=px(14), label_px=px(16), grow=px(4))
        elif key == "friends":
            # amici: tessere verticali con la foto profilo grande
            board = TileBoard(aspect=0.8, min_unit_h=px(300), max_unit_h=px(760), max_rows=2, pad=px(80),
                              gap=px(20), top_pad=px(14), label_px=px(17), grow=px(6))
        else:
            rows, lo, hi = (3, 128, 230)
            if key == "home":
                import homegrid
                rows, lo, hi = homegrid.DENSITIES.get(self.ctl.settings.home_density, homegrid.DENSITIES["normal"])
            board = TileBoard(aspect=(16 / 9), min_unit_h=px(lo), max_unit_h=px(hi),
                              max_rows=rows, pad=px(80), gap=(px(20)), top_pad=px(14),
                              label_px=(px(17)), grow=px(7))
        board.empty_text = "Nessun gioco in questa sezione"
        board.currentChanged.connect(self._current_changed)
        board.activated.connect(self._activate)
        board.can_activate = self._can_activate
        board.contextRequested.connect(lambda t, _pos: self.show_options(t))
        return board

    def _builder(self, key: str, section: str | None = None):
        if key == "home":
            return self._home_builder()
        if key == "friends":
            import socialui
            return socialui.friends_builder(self.open_friend.emit)
        if key == "settings":
            return self._settings_builder()
        if key == "store":
            import storeui
            self._store_cat = getattr(self, "_store_cat", "") or (
                "themes" if getattr(self, "_store_mode", "store") == "look" else "apps")
            return storeui.builder(self, self._store_cat, getattr(self, "_store_mode", "store"),
                                   bar=getattr(self, "_look_bar", False))
        if key == "perf":
            import perfui
            return perfui.build_tiles(self.ctl, self.open_settings.emit)
        if key == "tv":
            import tvui
            return tvui.build_tiles(self.ctl, _LateWindow(self))
        section = section or self.lib_filters[min(self.lib_filter, len(self.lib_filters) - 1)][0]
        games = filter_games(self.store.games, section)
        if section != "minecraft":
            # Minecraft: una sola voce «Minecraft» (anche in Tutti), le istanze stanno dentro
            from widgets import group_minecraft, sort_key
            mc = [g for g in self.store.games if g.platform == "minecraft"
                  and (section != "recent" or g.last_played > 0)]
            if section in ("all", "recent") and mc:
                games = sorted(group_minecraft([g for g in games if g.platform != "minecraft"] + mc),
                               key=sort_key(section))
            else:
                games = group_minecraft(games)
        s = self.ctl.session
        running = s.game if s is not None and s.active else None
        featured = next((g for g in games if running is not None and g.id == running.id), None) or most_recent(games)
        label = ("In pausa" if s.suspended else "In esecuzione") if featured is running and running else "Ultimo gioco"
        return lambda rows: featured_layout(games, rows, featured, portrait=True, label=label)

    def _settings_builder(self):
        import hubui
        cat = getattr(self, "_hub_cat", "") or hubui.CATEGORIES[0][0]
        self._hub_cat = cat
        return hubui.builder(self, cat)

    def _hub_select(self, tile):
        """Spostandosi nell'elenco (Impostazioni, Store) i riquadri a destra seguono la categoria."""
        if tile is None or tile.kind != "navrow":
            return
        if tile.key.startswith("sc:"):
            cat = tile.key[3:]
            if cat != getattr(self, "_store_cat", ""):
                self._store_cat = cat
                self.boards["store"].set_builder(self._builder("store"), keep_key=tile.key)
        elif tile.key != getattr(self, "_hub_cat", ""):
            self._hub_cat = tile.key
            self.boards["settings"].set_builder(self._settings_builder(), keep_key=tile.key)

    def _hub_nav_key(self) -> str:
        return ("sc:" + self._store_cat) if TAB_KEYS[self.tab] == "store" else self._hub_cat

    def open_store_item(self, category: str, item_key: str = "", mode: str = "store"):
        """Riapre lo Store (o Aspetto) dove si era (dopo che un tema ha ricostruito qView)."""
        self._set_store_mode(mode)
        self._store_cat = category
        self.set_tab(TAB_KEYS.index("store"), animate=False, sound=False)
        board = self.boards["store"]
        board.set_builder(self._builder("store"), keep_key="si:" + item_key if item_key else "sc:" + category)
        self._sync_look_bar()

    def _set_store_mode(self, mode: str):
        """Aspetto (fuori dalla vista NXE) è un'app con sottomenu: le sue categorie prendono il posto della fila
        delle schede in alto, come un menu globale; uscendo torna la fila delle schede."""
        import storeui
        self._store_mode = mode
        bar = mode == "look" and getattr(self, "nxe", None) is None
        if bar:
            self.pivot.items = [t for _k, t, _i in storeui.look_categories()]
            self.edges.hide()
        elif getattr(self, "_look_bar", False):
            self.pivot.items = [t[2] for t in TABS]
            self.pivot.set_index(self.tab, emit=False)
            self.edges.show()
            self._place_edges()
        self._look_bar = bar
        self.pivot.updateGeometry()
        self.pivot.update()

    def _sync_look_bar(self):
        if getattr(self, "_look_bar", False):
            import storeui
            keys = [k for k, _t, _i in storeui.look_categories()]
            cat = self._store_cat if self._store_cat in keys else keys[0]
            self.pivot.set_index(keys.index(cat), emit=False)

    def _pivot_changed(self, i: int):
        if getattr(self, "_look_bar", False):
            self._look_select(i)
        else:
            self.set_tab(i)

    def _look_select(self, i: int):
        """Menu globale di Aspetto: LB/RB o un clic sulla fila in alto cambiano categoria."""
        import storeui
        keys = [k for k, _t, _i in storeui.look_categories()]
        i = max(0, min(len(keys) - 1, i))
        if keys[i] == self._store_cat:
            return
        sounds.play("tab")
        self._store_cat = keys[i]
        self.pivot.set_index(i, emit=False)
        board = self.boards["store"]
        board.set_builder(self._builder("store"), reset_scroll=True)
        board.setFocus()

    def open_look(self, category: str = "themes"):
        """Impostazioni › Aspetto: come lo Store, ma solo ciò che è installato, e A applica."""
        self.open_store(category, mode="look")

    def open_store(self, category: str = "", mode: str = "store"):
        if "store" in TAB_KEYS:
            self._set_store_mode(mode)
            self._store_cat = category
            self._force_store_intro = mode == "store"      # ogni apertura dello Store ha il suo caricamento
            self.set_tab(TAB_KEYS.index("store"))
            if "store" in self.boards:
                self._store_cat = category or ("themes" if mode == "look" else "apps")   # set_tab l'aveva riletta
                self.boards["store"].set_builder(self._builder("store"), reset_scroll=True,
                                                 keep_key=None if self._look_bar else "sc:" + self._store_cat)
            self._sync_look_bar()

    def _home_builder(self):
        import homegrid
        ctx = homegrid.Context(self)
        entries = homegrid.layout(self.ctl.settings)
        edit = self.home_edit
        return lambda rows: homegrid.build(ctx, entries, rows, edit=edit)

    # --- Home personalizzabile (stile Metro)
    def _home_entries(self) -> list:
        import homegrid
        return homegrid.layout(self.ctl.settings)

    def _save_home(self, entries: list, keep_key: str | None = None, animate: bool = True):
        self.ctl.settings.home_layout = entries
        self.ctl._save_settings()
        self.boards["home"].set_builder(self._home_builder(), keep_key=keep_key, animate=animate)

    def _home_rows(self) -> int:
        board = self.boards["home"]
        board._metrics()
        return max(1, board.rows)

    def pinned(self, ref: str) -> bool:
        return any(e["ref"] == ref for e in self._home_entries())

    def pin(self, ref: str, size: str = "1x1"):
        import homegrid
        entries = homegrid.place(self._home_entries(), self._home_rows())    # gli altri restano dove sono
        if ref != "w:recent" and any(e["ref"] == ref for e in entries):
            return
        entries.append({"ref": homegrid.new_ref(ref), "size": size})
        self._save_home(homegrid.place(entries, self._home_rows()))
        sounds.play("enter")
        self.window().toast("Aggiunto alla Home")

    def unpin(self, ref: str):
        import homegrid
        entries = [e for e in homegrid.place(self._home_entries(), self._home_rows()) if e["ref"] != ref]
        self._save_home(entries)
        sounds.play("back")
        if not self.home_edit:
            self.window().toast("Rimosso dalla Home")

    def show_options(self, tile=None):
        """Pulsante View (o tasto Menu / O, o clic destro): opzioni del riquadro selezionato."""
        import homegrid
        from qsettings import Row
        key = TAB_KEYS[self.tab]
        if key == "settings" or self.home_edit:
            return
        if tile is None:
            tile = self._focused_tile()
        rows = []
        if key == "home":
            rows.append(Row("action", "Personalizza la Home", "Sposta, ridimensiona e rimuovi i riquadri",
                            icon="sliders", run=self.start_home_edit))
            rows.append(Row("action", "Aggiungi un riquadro", "Orologio, meteo, musica, giochi recenti e altro",
                            icon="plus", run=self.add_widget_menu))
            ref = getattr(tile, "ref", None) if tile is not None else None
            if ref:
                rows.append(Row("action", "Rimuovi dalla Home", tile.title or (tile.game.name if tile.game else ""),
                                icon="close", run=lambda: self.unpin(ref)))
            rows.append(Row("action", "Ripristina la Home predefinita", "Torna alla disposizione iniziale",
                            icon="refresh", run=self.reset_home))
        elif key == "music":
            mp = self.music_panel
            if mp.flow is None:
                return
            rows = mp.view_option_rows()
            ref = homegrid.ref_for(tile) if tile is not None and tile.kind != "group" else None
            if ref is not None:
                name = tile.title or ""
                if self.pinned(ref):
                    rows.insert(0, Row("action", "Rimuovi dalla Home", name, icon="close", run=lambda: self.unpin(ref)))
                else:
                    size = "2x1" if tile.kind == "music" else "1x1"
                    rows[0:0] = [Row("action", "Aggiungi alla Home", name, icon="home", run=lambda: self.pin(ref, size)),
                                 Row("action", "Aggiungi alla Home in grande", "Riquadro 2×2", icon="plus",
                                     run=lambda: self.pin(ref, "2x2"))]
        elif tile is not None and homegrid.is_disc(tile):
            rows.append(Row("info", "I dischi compaiono da soli nella Home quando li inserisci",
                            "Un CD o un DVD non si può fissare: è un supporto rimovibile", icon="disc"))
        else:
            ref = homegrid.ref_for(tile) if tile is not None else None
            if ref is None:
                self.window().toast("Questo elemento non si può aggiungere alla Home")
                return
            name = tile.title or (tile.game.name if tile.game is not None else "")
            if self.pinned(ref):
                rows.append(Row("action", "Rimuovi dalla Home", name, icon="close", run=lambda: self.unpin(ref)))
            else:
                size = "2x1" if tile.kind in ("tvapp", "music") else "1x1"
                rows.append(Row("action", "Aggiungi alla Home", name, icon="home", run=lambda: self.pin(ref, size)))
                rows.append(Row("action", "Aggiungi alla Home in grande", "Riquadro 2×2", icon="plus",
                                run=lambda: self.pin(ref, "2x2")))
        sounds.play("enter")
        self.window().options.ask("Opzioni", rows)

    def _focused_tile(self):
        key = TAB_KEYS[self.tab]
        if key == "music":
            mp = self.music_panel
            if mp.flow is None:
                return None
            board = mp.current_board()
            return board.current_tile() if board is not None else None
        board = self.boards.get(key)
        return board.current_tile() if board is not None else None

    def add_widget_menu(self, editing: bool = False):
        import homegrid
        from qsettings import Row
        present = {e["ref"] for e in self._home_entries()}
        rows = []
        if editing:
            s = self.ctl.settings
            rows.append(Row("choice", "Densità dei riquadri", "Più riquadri piccoli o meno riquadri grandi",
                            get=lambda: s.home_density, set=self.set_home_density,
                            options=[(k, v) for k, v in homegrid.DENSITY_NAMES.items()], icon="sliders"))
            slots = self._home_tile_names()
            if slots:
                rows.append(Row("choice", "Il disco compare al posto di", "Quando inserisci un CD o un DVD prende il "
                                "posto e la misura di questo riquadro", get=lambda: s.disc_slot,
                                set=self.set_disc_slot, options=slots, icon="disc"))
            rows.append(Row("action", "Togli gli spazi vuoti", "Riavvicina i riquadri, nello stesso ordine",
                            icon="sliders", run=self._compact_home))
        for ref, title, desc, icon, size in homegrid.WIDGETS:
            if ref != "w:recent" and ref in present:
                continue
            if ref == "w:weather" and not self.ctl.settings.weather_enabled:
                continue
            rows.append(Row("action", title, desc, icon=icon,
                            run=lambda ref=ref, size=size: self._add_widget(ref, size)))
        rows.append(Row("info", "Dalle altre schede", "Premi View su un gioco, un album, una playlist o un'app per "
                        "aggiungerlo alla Home", icon="info"))
        self.window().options.ask("Aggiungi un riquadro", rows)

    def _home_tile_names(self) -> list:
        """[(ref, nome)] dei riquadri della Home (tranne il gioco in primo piano), in ordine di lettura."""
        board = self.boards["home"]
        seen, out = set(), []
        for t in sorted(board.tiles, key=lambda t: (t.col, t.row)):
            t = getattr(t, "host", None) or t          # disco inserito: conta il riquadro che sostituisce
            ref = getattr(t, "ref", None)
            if not ref or ref == "w:hero" or ref in seen:
                continue
            seen.add(ref)
            name = t.title or (t.game.name if getattr(t, "game", None) is not None else "")
            if not name or ref.startswith("w:"):
                import homegrid
                name = next((w[1] for w in homegrid.WIDGETS if ref.startswith(w[0])), name or ref)
                if ref.startswith("w:recent") and t.game is not None:
                    name = f"{name}: {t.game.name}"
            out.append((ref, name))
        cur = self.ctl.settings.disc_slot
        if cur and cur not in seen:
            out.insert(0, (cur, "(non più nella Home)"))
        return out

    def set_disc_slot(self, ref: str):
        self.ctl.settings.disc_slot = ref
        self.ctl._save_settings()
        self.boards["home"].set_builder(self._home_builder())

    def set_home_density(self, density: str):
        """Densità della Home: righe e misura dei riquadri; le posizioni si riadattano (niente sovrapposizioni)."""
        import homegrid
        self.ctl.settings.home_density = density
        rows, lo, hi = homegrid.DENSITIES.get(density, homegrid.DENSITIES["normal"])
        board = self.boards["home"]
        board.max_rows, board.min_uh, board.max_uh = rows, self.px(lo), self.px(hi)
        board._metrics()
        entries = homegrid.place(self._home_entries(), max(1, board.rows))
        self._save_home(entries)
        sounds.play("enter")

    def _add_widget(self, ref: str, size: str):
        self.pin(ref, size)
        board = self.boards["home"]
        if board.tiles:                       # il nuovo riquadro è l'ultimo della lista: lo si seleziona
            last = max(range(len(board.tiles)), key=lambda i: (getattr(board.tiles[i], "ref", None) is not None,
                                                                 self._entry_index(board.tiles[i])))
            board.set_current(last)
            self._current_changed(board.current_tile())

    def _entry_index(self, tile) -> int:
        ref = getattr(tile, "ref", None)
        refs = [e["ref"] for e in self._home_entries()]
        return refs.index(ref) if ref in refs else -1

    def _refresh_friends(self, force: bool = False):
        """Amici di Steam: con la scheda Amici in vista ogni 30 secondi (e all'avvio, per il menu laterale)."""
        if not force and (not self.isVisible() or TAB_KEYS[self.tab] != "friends"):
            return
        import steamfriends
        steamfriends.service().refresh(lambda _snap: self._friends_ready())

    def _friends_ready(self):
        board = self.boards["friends"]
        board.set_builder(self._builder("friends"))
        if TAB_KEYS[self.tab] == "friends":
            self._current_changed(board.current_tile())
            # si parte dal primo amico, non dal titolo del gruppo
            t = board.current_tile()
            if t is not None and t.kind == "group":
                idx = next((i for i, x in enumerate(board.tiles) if x.kind == "friendcard"), -1)
                if idx >= 0:
                    board.set_current(idx, animate=False)

    def _home_music_ready(self):
        if self.player.scanning:
            return
        refs = [e["ref"] for e in self._home_entries()]
        if any(r.startswith(("album:", "playlist:")) or r == "mix" for r in refs):
            self.boards["home"].set_builder(self._home_builder())

    def _compact_home(self):
        import homegrid
        self._save_home(homegrid.compact(self._home_entries(), self._home_rows()))
        sounds.play("enter")

    def reset_home(self):
        self.ctl.settings.home_layout = None
        self.ctl._save_settings()
        self.boards["home"].set_builder(self._home_builder(), reset_scroll=True)
        self.window().toast("Home ripristinata")

    def start_home_edit(self):
        if TAB_KEYS[self.tab] != "home" or self.nxe_active:
            self.set_tab(HOME, sound=False, classic=True)
        import homegrid
        # da qui in poi la disposizione è dell'utente, con le posizioni di ogni riquadro
        self.ctl.settings.home_layout = homegrid.place(self._home_entries(), self._home_rows())
        self.home_edit = True
        board = self.boards["home"]
        board.edit_mode, board.moving = True, False
        board.size_label = lambda t: homegrid.SIZE_NAMES.get(self._entry_size(t), "")
        board.set_builder(self._home_builder())
        board.setFocus()
        sounds.play("enter")
        self._current_changed(board.current_tile())
        self.window()._update_hints()

    def _entry_size(self, tile) -> str:
        ref = getattr(tile, "ref", None)
        return next((e["size"] for e in self._home_entries() if e["ref"] == ref), "")

    def stop_home_edit(self):
        if not self.home_edit:
            return
        self.home_edit = False
        board = self.boards["home"]
        board.edit_mode = board.moving = False
        self.ctl._save_settings()
        board.set_builder(self._home_builder())
        sounds.play("back")
        self._current_changed(board.current_tile())
        self.window()._update_hints()

    def _home_edit_key(self, e) -> bool:
        """Tasti della Home in modifica. True = gestito."""
        import homegrid
        board = self.boards["home"]
        k = e.key()
        tile = board.current_tile()
        ref = getattr(tile, "ref", None) if tile is not None else None
        entries = self._home_entries()
        idx = next((i for i, x in enumerate(entries) if x["ref"] == ref), -1)
        arrows = (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down)
        if k in arrows:
            if board.moving and idx >= 0:
                # una cella alla volta; chi sta nel posto nuovo passa nello spazio lasciato libero
                dc, dr = {Qt.Key_Left: (-1, 0), Qt.Key_Right: (1, 0), Qt.Key_Up: (0, -1), Qt.Key_Down: (0, 1)}[k]
                moved = homegrid.move(entries, ref, dc, dr, self._home_rows())
                if moved is None:
                    sounds.play("edge")           # bordo della griglia
                    board.bump(dc, dr)
                else:
                    sounds.play("move")
                    self._save_home(moved, keep_key=tile.key)
                    board._ensure_visible(board.current)
            else:
                n = board._neighbor(k)
                if n >= 0:
                    board.set_current(n)
            return True
        if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select):
            if idx >= 0:
                board.moving = not board.moving
                sounds.play("enter" if board.moving else "toggle")
                board.update()
                self._current_changed(tile)
                self.window()._update_hints()
            return True
        if k in (Qt.Key_MediaTogglePlayPause, Qt.Key_MediaPlay, Qt.Key_X):
            if idx >= 0:
                sizes = homegrid.SIZES
                size = sizes[(sizes.index(entries[idx]["size"]) + 1) % len(sizes)]
                sounds.play("toggle")
                self._save_home(homegrid.resize(entries, ref, size, self._home_rows()), keep_key=tile.key)
                self._current_changed(board.current_tile())
            return True
        if k in (Qt.Key_Y, Qt.Key_Delete):
            if idx >= 0:
                n = board.current
                entries = [e for e in homegrid.place(entries, self._home_rows()) if e["ref"] != ref]
                board.moving = False
                self._save_home(entries)          # lo spazio resta vuoto: gli altri non si muovono
                board.set_current(min(n, len(board.tiles) - 1), animate=False)
                sounds.play("back")
            return True
        if k in (Qt.Key_Menu, Qt.Key_O):
            board.moving = False
            self.add_widget_menu(editing=True)
            return True
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            if board.moving:
                board.moving = False
                board.update()
                sounds.play("toggle")
                self._current_changed(tile)
                self.window()._update_hints()
            else:
                self.stop_home_edit()
            return True
        if k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E, Qt.Key_Tab, Qt.Key_Backtab,
                 Qt.Key_MediaNext, Qt.Key_MediaPrevious):
            return True                         # si resta sulla Home finché non si finisce
        return False

    def next_tip(self, manual: bool = True):
        """Suggerimento successivo (A sul riquadro, o da solo ogni 40 secondi)."""
        import suggest
        self.tip_index = (self.tip_index + 1) % len(suggest.TIPS)
        board = self.boards["home"]
        tile = next((t for t in board.tiles if t.key == "tip"), None)
        if tile is None:
            return
        tile.title = suggest.TIPS[self.tip_index]
        board.update()
        if board.current_tile() is tile:
            self._current_changed(tile)
        if manual:
            self._tip_timer.start()          # il prossimo cambio automatico riparte da adesso

    def _show_all(self):
        self.set_tab(TAB_KEYS.index("library"))
        if self.lib_filter != 0:
            self.set_filter(0, sound=False)

    def rebuild(self):
        new = lib_filters(self.store.games)
        if new != self.lib_filters:                  # è comparso (o sparito) un negozio
            key = self.lib_filters[self.lib_filter][0] if self.lib_filter < len(self.lib_filters) else "all"
            self.lib_filters = new
            keys = [k for k, _ in new]
            self.lib_filter = keys.index(key) if key in keys else 0
            if self._solo is not None:
                self._set_solo(self._solo)
            else:
                self.filter_bar.items = [label for _, label in new]
                self.filter_bar.updateGeometry()
                self.filter_bar.set_index(self.lib_filter, emit=False)
                self.filter_bar.update()
        for key, board in self.boards.items():
            board.set_builder(self._builder(key))
        self._update_count()

    def _update_count(self):
        n = len(filter_games(self.store.games, self.lib_filters[min(self.lib_filter, len(self.lib_filters) - 1)][0]))
        self.filter_hint.setText(f"{n} {'gioco' if n == 1 else 'giochi'}")

    # --- schede
    def rapid(self, window: float = 0.45) -> bool:
        """True se l'ultimo cambio di scheda è di meno di `window` secondi fa (si stanno sfogliando le schede)."""
        return time.monotonic() - self._last_switch < window

    def set_tab(self, i: int, animate: bool = True, sound: bool = True, classic: bool = False):
        """Stile NXE: la Home è la vista a canali (classic=True apre la Home a riquadri)."""
        if (getattr(self, "_store_mode", "store") == "look" and TAB_KEYS[self.tab] == "store"
                and TAB_KEYS[i % len(TABS)] != "store"):
            self._set_store_mode("store")            # uscendo da Aspetto la scheda torna a essere lo Store
            if "store" in self.boards:
                self.boards["store"].set_builder(self._builder("store"), reset_scroll=True)
        from_nxe = getattr(self, "nxe", None) is not None and self.nxe.isVisible()
        self._hide_nxe()
        forced, self._force_store_intro = getattr(self, "_force_store_intro", False), False
        to_store = (TAB_KEYS[i % len(TABS)] == "store" and animate and sound
                    and getattr(self, "_store_mode", "store") == "store"
                    and (forced or from_nxe or (TAB_KEYS[self.tab] != "store" and not self.rapid())))
        if to_store and self._store_intro():
            sound = False                            # il suono è quello dell'avvio di un gioco
        self._set_tab(i, animate, sound)
        if getattr(self, "nxe", None) is not None and self.tab == HOME and not classic:
            self.show_nxe(focus=self.isVisible())

    def _store_intro(self) -> bool:
        """Entrando nello Store: suono d'avvio, breve caricamento come quello della dashboard, poi lo Store."""
        try:
            from intro import StoreIntro
            host = self.window()
            if getattr(self, "_store_veil", None) is not None or host is None:
                return False
            veil = StoreIntro(host)
            self._store_veil = veil

            def done():
                self._store_veil = None
                board = self.boards.get("store")
                if board is not None and TAB_KEYS[self.tab] == "store":
                    board.setFocus()
            veil.done.connect(done)
            veil.start()
            return True
        except Exception:
            import log
            import traceback
            log.error("caricamento dello Store non riuscito:\n%s", traceback.format_exc())
            return False

    def _set_tab(self, i: int, animate: bool = True, sound: bool = True):
        i %= len(TABS)
        if self._solo is not None:                   # uscendo (o rientrando) la Libreria torna con tutte le schede
            self._set_solo(None)
        if self.home_edit and i != HOME:
            self.stop_home_edit()
        if getattr(self, "weather_card", None) is not None:
            self.weather_card.hide()
        rapid = self.rapid()
        self._last_switch = time.monotonic()
        if animate and sound:
            sounds.play("tab")                       # anche verso lo Store: niente suono di apertura suo
        if not hasattr(self, "_prev_tab"):
            self._prev_tab = i
        old = self.boards.get(TAB_KEYS[self.tab])
        if old is not None and old._intro_ms is not None:
            old._intro_anim.stop()                 # la scheda lasciata non anima più (non si vede)
            old._end_intro()
        self.tab = i
        self.pivot.set_index(i, emit=False)
        self.inner.setCurrentIndex(i)
        key = TAB_KEYS[i]
        self.info.setVisible(key != "music")
        # sfogliando in fretta lo sfondo aspetta che ci si fermi (prima ogni scheda avviava la sua dissolvenza)
        self._bg_timer.setInterval(380 if rapid else 140)
        intro = 0
        if key == "music":
            self.music_panel.activate()
            board = self.music_panel.current_board() if hasattr(self.music_panel, "current_board") else None
            if animate and not rapid and board is not None:
                board.play_intro(1 if i >= self._prev_tab else -1, duration=380, stagger=40)
                intro = board._intro_anim.duration()
        else:
            board = self.boards[key]
            board.setFocus()
            self._current_changed(board.current_tile())
            if animate and not rapid:
                board.play_intro(1 if i >= self._prev_tab else -1, duration=420, stagger=45)
                intro = board._intro_anim.duration()
            elif board._intro_ms is not None:
                board._intro_anim.stop()
                board._end_intro()
        self._prev_tab = i
        if key == "friends":
            self._refresh_friends()
        self._update_count()
        self.tabChanged.emit(key)
        self._place_edges()
        # l'istantanea della scheda dopo (che si intravede a destra) costa: si fa a fine animazione,
        # e mai mentre si sfoglia
        if hasattr(self, "edges"):
            self.edges.clear_peek()
        if hasattr(self, "_peek_timer"):
            self._peek_timer.start(max(450, intro + 60))

    def hold_intro(self):
        """Durante il video di avvio: tessere nascoste."""
        for b in self.boards.values():
            b.hold_intro()

    def play_intro(self):
        """Entrata della dashboard: le tessere arrivano a colonne, il resto in dissolvenza."""
        board = self.boards.get(TAB_KEYS[self.tab])
        if board:
            board.play_intro(1, duration=650, stagger=75)
        for key, b in self.boards.items():
            if b is not board:
                b._end_intro()
        fx.fade_in(self.info, 900)

    def focus_current(self):
        if self.nxe_active:
            self.nxe.setFocus()
            return
        key = TAB_KEYS[self.tab]
        if key == "music":
            self.music_panel.activate()
        else:
            self.boards[key].setFocus()

    # --- reazioni
    def _store_changed(self, gid: str):
        self.rebuild()

    def _store_updated(self, game):
        self.rebuild()

    def _music_changed(self, *_):
        status = self.player.status() if self.player.available else None
        self.boards["home"].music = status
        cur = self.player.current() if self.player.available else None
        for t in self.boards["home"].tiles:
            if t.kind == "music":
                t.image = (cur.cover or "") if cur is not None else ""    # copertina sui riquadri larghi
        self.boards["home"].update()
        if status:
            title, artist, playing = status
            text = ("♪  " if playing else "❚❚  ") + title + (f"  —  {artist}" if artist else "")
            self.now_playing.setText(self.now_playing.fontMetrics().elidedText(
                text, Qt.ElideRight, self.px(420)))
        else:
            self.now_playing.setText("")
        cur = self.boards["home"].current_tile()
        if TAB_KEYS[self.tab] == "home" and cur is not None and cur.kind == "music":
            self._current_changed(cur)

    def _can_activate(self, tile: Tile) -> bool:
        """Se A su questo riquadro fa qualcosa (le stesse regole di _activate): altrimenti suona «bloccato»."""
        if tile.kind in ("storeitem", "navrow"):
            return True
        if tile.kind in ("perfgame", "perflive"):
            return tile.game is not None or bool(tile.action)
        if tile.kind in ("game", "feature") and tile.game:
            return True
        return bool(tile.action)

    def _activate(self, tile: Tile):
        if tile.kind == "storeitem":
            import storeui
            storeui.activate(self, tile)
            return
        if tile.kind == "navrow":                   # A su una categoria: si entra nei suoi riquadri
            board = self.boards[TAB_KEYS[self.tab]]
            self._hub_select(tile)
            i = next((i for i, t in enumerate(board.tiles) if t.kind != "navrow"), None)
            if i is not None:
                sounds.play("enter")
                board.set_current(i)
            return
        if tile.kind in ("perfgame", "perflive") and tile.game is not None:
            self.open_perf.emit(tile.game)
        elif tile.key.startswith("run-") and tile.action:
            tile.action()                       # gioco in corso: si torna al gioco
        elif tile.kind in ("game", "feature") and tile.game:
            from widgets import is_group
            if is_group(tile.game):
                self.open_minecraft()
            else:
                self.open_game.emit(tile.game)
        elif tile.action:
            tile.action()

    def _current_changed(self, tile: Tile | None):
        if isinstance(self.sender(), TileBoard) and (self.sender() is not self.boards.get(TAB_KEYS[self.tab])
                                                     or getattr(self, "nxe_active", False)):
            return
        if TAB_KEYS[self.tab] in ("settings", "store") and not getattr(self, "nxe_active", False):
            self._hub_select(tile)
        if (tile is None or tile.game is None) and self._bg_game is not None:
            self._bg_game = None             # riquadro senza immagine: torna lo sfondo normale
            self._bg_timer.start()
        name = meta = ""
        if self.home_edit and TAB_KEYS[self.tab] == "home":
            board = self.boards["home"]
            if tile is not None and getattr(tile, "ref", None) is None:
                meta = "Riquadro automatico (disco o gioco in corso): compare e scompare da solo"
            elif board.moving:
                meta = "Frecce: sposta il riquadro   ·   A o B: posalo qui"
            else:
                import homegrid
                size = homegrid.SIZE_NAMES.get(self._entry_size(tile), "") if tile is not None else ""
                meta = f"Misura: {size}   ·   A sposta   ·   X cambia misura   ·   Y rimuovi   ·   View aggiungi"
            self.name.setText("Personalizza la Home")
            self.meta.setText(meta)
            return
        if tile is not None:
            if tile.kind in ("perfgame", "perflive") and tile.game is not None:
                name = tile.game.name
                if tile.kind == "perflive":
                    meta = "In corso: FPS e utilizzo dal vivo  ·  A per i dettagli"
                else:
                    a = tile.data or {}
                    fps = a.get("fps_avg")
                    meta = "   ·   ".join(x for x in (
                        f"{round(fps)} FPS medi" if fps else "", f"limita: {a.get('label', '')}",
                        f"{a.get('sessions', 0)} sessioni") if x)
                self._bg_game = tile.game
                self._bg_timer.start()
            elif tile.game is not None:
                g = tile.game
                name = g.name
                parts = [PLATFORM_NAME.get(g.platform, g.platform), relative_time(g.last_played)]
                if tile.badge and tile.subtitle and tile.subtitle != tile.badge:
                    parts.insert(0, f"{tile.badge}: {tile.subtitle}")
                elif tile.badge:
                    parts.insert(0, tile.badge)
                if g.play_count:
                    parts.append(f"{g.play_count} {'avvio' if g.play_count == 1 else 'avvii'}")
                meta = "   ·   ".join(parts)
                self._bg_game = g
                self._bg_timer.start()
            elif tile.kind == "music":
                status = self.player.status() if self.player.available else None
                name = tile.title
                meta = (f"{status[0]}" + (f" — {status[1]}" if status[1] else "")) if status else \
                    "Ascolta la tua musica mentre scegli a cosa giocare"
            elif tile.kind == "tip":
                name, meta = "Lo sapevi?", icons.keys_text("A per il prossimo suggerimento")
            elif tile.kind in ("friendcard", "group") and TAB_KEYS[self.tab] == "friends":
                import socialui
                import steamfriends
                snap = steamfriends.service().snapshot
                if tile.kind == "friendcard":
                    name, meta = tile.data.display, (tile.data.status or "Amico") + "   ·   " + socialui.friends_status(snap)
                else:
                    name, meta = "Amici", socialui.friends_status(snap)
            else:
                name, meta = tile.title, (tile.subtitle + " giochi" if tile.key == "all" else tile.subtitle)
        self.name.setText(name)
        self.meta.setText(meta)

    # --- sfondo e orologio
    def _tick(self):
        import i18n
        loc = i18n.locale()
        self.clock.setText(QTime.currentTime().toString("HH:mm"))
        if any(t.kind == "clock" for t in self.boards["home"].tiles):
            self.boards["home"].update()
        self.date.setText(loc.toString(QDate.currentDate(), "dddd d MMMM"))

    def _set_fade(self, v):
        self._fade = float(v)
        self.update()

    def _bg_arrived(self):
        if self._bg_wait:
            self._load_background()

    def _load_background(self):
        self._bg_timer.setInterval(140)
        if self.rapid(0.38):
            self._bg_timer.start(380)  # si stanno sfogliando le schede: si cambia quando ci si ferma
            return
        g = self._bg_game
        import skin
        if not skin.BG_GAME or (skin.nxe() and self.nxe_active):
            g = None              # sfondo sempre quello dello stile (sulla NXE: il cielo verde, come la console)
        bg = covers.render_backdrop(g, self.width(), self.height())    # già composto, da un thread
        self._bg_wait = bg is covers.PENDING
        if self._bg_wait:
            return                     # lo prepara un thread: intanto resta lo sfondo di prima
        if bg is self._bg_now:
            return
        self._bg_old, self._bg_now = self._bg_now, bg
        self._fade_anim.stop()
        self._fade = 0.0
        self._fade_anim.setCurrentTime(0)
        self._fade_anim.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._bg_timer.start()
        self._place_edges()
        QTimer.singleShot(50, self.edges.refresh_peek)

    def _slide_done(self):
        self._slide = None
        self.edges.update()

    def _refresh_peek(self):
        """Istantanea della scheda dopo, ma non mentre si sfogliano le schede o un'animazione è in corso."""
        board = self.boards.get(TAB_KEYS[self.tab])
        if self.rapid() or (board is not None and board._intro_ms is not None):
            self._peek_timer.start(300)
            return
        self.edges.refresh_peek()

    def _board_changed(self, rebuilt: bool):
        self.edges.update()
        if rebuilt:
            self._peek_timer.start()             # una tessera cambiata: istantanea della pagina successiva

    def _place_edges(self):
        if hasattr(self, "edges"):
            self.edges.setGeometry(self.inner.geometry())
            self.edges.raise_()
        if getattr(self, "nxe", None) is not None:
            self.nxe.setGeometry(self.inner.geometry().adjusted(0, -self.px(10), 0, self.px(40)))
            self.nxe.raise_()

    # --- vista NXE
    def show_nxe(self, focus: bool = True):
        """Stile NXE: i canali al posto di schede e riquadri (B da una scheda classica ci riporta qui)."""
        if self.nxe is None:
            return
        self.nxe_active = True
        self.inner.setCurrentWidget(self._nxe_blank)
        self.edges.hide()
        self.pivot.hide()
        self._place_edges()
        self.nxe.show()
        self.nxe.raise_()
        self.nxe.reload()
        if focus:
            self.nxe.setFocus()
        self.nxe.announce()
        self.tabChanged.emit("nxe")
        self._bg_timer.start()
        import skin
        if skin.nxe():                       # orologio bianco sul cielo verde
            self.clock.setStyleSheet("color: white;")
            self.date.setStyleSheet("color: rgba(255,255,255,200);")

    def _hide_nxe(self):
        if getattr(self, "nxe", None) is None or not self.nxe_active:
            return
        self.nxe_active = False
        self.nxe.hide()
        self.edges.hide()
        # con i canali le altre schede si aprono come app a tutto schermo: niente fila delle schede in alto
        self.pivot.hide()
        self._bg_timer.start()
        self.clock.setStyleSheet("")
        self.date.setStyleSheet(f"color: {theme.MUTED};")

    def leave_nxe(self, key: str):
        """Dalla vista NXE a una scheda classica (la musica, le opzioni della Home…)."""
        self._hide_nxe()
        self.set_tab(TAB_KEYS.index(key), animate=False, sound=False, classic=True)
        self.focus_current()

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if self.home_edit and e.type() == QEvent.KeyPress and obj is self.boards.get("home"):
            return self._home_edit_key(e)
        if obj is getattr(self, "filter_bar", None) and e.type() == QEvent.KeyPress:
            k = e.key()
            if k == Qt.Key_Down:                     # dai filtri alle copertine
                sounds.play("move")
                self.boards["library"].setFocus()
                return True
            if k == Qt.Key_Up:
                return True
        return super().eventFilter(obj, e)

    def _tab_step(self, step: int):
        """LB/RB da dentro una scheda (la Musica): con i canali NXE ogni scheda è un'app e non si cambia."""
        if getattr(self, "nxe", None) is None:
            self.set_tab(self.tab + step)

    def swoosh(self, step: int):
        """Passa alla scheda vicina scorrendo (fine della scheda + destra/sinistra)."""
        if getattr(self, "nxe", None) is not None:
            sounds.play("edge")                      # con i canali non si scivola nella scheda vicina: bordo
            return
        if getattr(self, "_slide", None) is not None:
            return
        area = self.inner.geometry()
        old = _grab_content(self.inner.currentWidget())    # solo i contenuti, senza sfondo
        side = "left" if step > 0 else "right"
        self.set_tab(self.tab + step, animate=False, sound=False)
        key = TAB_KEYS[self.tab]
        board = self.boards.get(key)
        if key == "music":
            mp = self.music_panel
            if mp.flow is not None and mp.current_board() is not None:
                mp.current_board().enter_from(side)
        elif board is not None:
            board.enter_from(side)
        new = _grab_content(self.inner.currentWidget())
        sounds.play("tab")                       # scorrimento tra schede: il suono di scheda, niente whoosh
        self._slide = SlideTransition(self, area, old, new, step, background=self.paint_background)
        self._slide.finished.connect(self._slide_done)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Left, Qt.Key_Right):
            self.swoosh(-1 if k == Qt.Key_Left else 1)   # bordo della scheda: si passa alla vicina
        elif k == Qt.Key_Up and TAB_KEYS[self.tab] == "library" and self._solo is not None:
            sounds.play("edge")                      # Minecraft da solo: sopra non c'è niente
        elif k == Qt.Key_Up and TAB_KEYS[self.tab] == "library":
            sounds.play("move")                      # su dalla prima riga: i filtri
            self.filter_bar.setFocus()
        elif k in (Qt.Key_Up, Qt.Key_Down) and isinstance(self.focusWidget(), TileBoard):
            sounds.play("edge")                      # prima o ultima riga di riquadri
        elif k == Qt.Key_Y and TAB_KEYS[self.tab] == "library":
            self.set_filter(self.lib_filter + 1)
        elif k == Qt.Key_Y and TAB_KEYS[self.tab] == "tv":
            t = self.boards["tv"].current_tile()      # Y su un'app aperta: la chiude
            if t is not None and t.kind == "tvapp" and self.ctl.tv.is_running(t.data.key):
                sounds.play("back")
                self.ctl.tv.close(t.data.key)
                QTimer.singleShot(400, lambda: self.boards["tv"].set_builder(self._builder("tv")))
        elif k in (Qt.Key_X, Qt.Key_F5, Qt.Key_MediaTogglePlayPause) and TAB_KEYS[self.tab] == "friends":
            sounds.play("enter")                    # X sulla scheda Amici: aggiorna
            self._refresh_friends(force=True)
        elif k in (Qt.Key_Menu, Qt.Key_O):
            self.show_options()                      # View: opzioni (aggiungi alla Home, personalizza…)
        elif getattr(self, "_look_bar", False) and TAB_KEYS[self.tab] == "store" and k in (
                Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab, Qt.Key_PageDown, Qt.Key_E, Qt.Key_Tab):
            step = -1 if k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab) else 1
            self._look_select(self.pivot.index + step)
        elif (getattr(self, "_look_bar", False) and TAB_KEYS[self.tab] == "store"
              and k in (Qt.Key_Escape, Qt.Key_Backspace)):
            sounds.play("back")                      # da Aspetto si torna alle Impostazioni, sulla voce Aspetto
            self.set_tab(TAB_KEYS.index("settings"), sound=False)
            self._hub_cat = "cat:system"
            self.boards["settings"].set_builder(self._settings_builder(), keep_key="appearance")
        elif (self.nxe is not None and TAB_KEYS[self.tab] == "library" and self._solo is None
              and k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab, Qt.Key_PageDown, Qt.Key_E, Qt.Key_Tab)):
            # NXE: nella Libreria LB/RB cambiano filtro (tutti, recenti, steam…)
            self.set_filter(self.lib_filter + (-1 if k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab) else 1))
        elif self.nxe is not None and k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab, Qt.Key_PageDown,
                                            Qt.Key_E, Qt.Key_Tab):
            pass                                     # con i canali ogni scheda è un'app: LB/RB non la cambiano
        elif k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab):
            self.set_tab(self.tab - 1)
        elif k in (Qt.Key_PageDown, Qt.Key_E, Qt.Key_Tab):
            self.set_tab(self.tab + 1)
        elif (k in (Qt.Key_Escape, Qt.Key_Backspace) and TAB_KEYS[self.tab] in ("settings", "store")
              and (t := self.boards[TAB_KEYS[self.tab]].current_tile()) is not None and t.kind != "navrow"):
            sounds.play("back")                      # B su un riquadro: si torna all'elenco
            self.boards[TAB_KEYS[self.tab]].select_key(self._hub_nav_key())
        elif (k in (Qt.Key_Escape, Qt.Key_Backspace) and TAB_KEYS[self.tab] == "store" and self.nxe is None
              and getattr(self, "_store_mode", "store") == "look"):
            sounds.play("back")                      # da Aspetto si torna alle Impostazioni, sulla voce Aspetto
            self.set_tab(TAB_KEYS.index("settings"), sound=False)
            self._hub_cat = "cat:system"
            self.boards["settings"].set_builder(self._settings_builder(), keep_key="appearance")
        elif (k in (Qt.Key_Escape, Qt.Key_Backspace) and self._solo is not None and self.nxe is None
              and TAB_KEYS[self.tab] == "library"):
            sounds.play("back")                      # da Minecraft si torna alla Libreria di prima, sulla sua voce
            self._set_solo(None)
            board = self.boards["library"]
            i = next((i for i, t in enumerate(board.tiles) if t.game is not None
                      and getattr(t.game, "qube_group", "") == "minecraft"), None)
            if i is not None:
                board.set_current(i)
        elif k in (Qt.Key_Escape, Qt.Key_Backspace) and self.nxe is not None and not self.nxe_active:
            sounds.play("back")                      # stile NXE: da una scheda classica si torna ai canali
            self.show_nxe()
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            # B / Esc: torna alla home, ma non esce mai da qView
            # (si esce col pulsante ⏻ in alto, da Impostazioni › Torna al desktop o con F11)
            if self.tab != HOME:
                sounds.play("back")
                self.set_tab(HOME, sound=False)
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt: bool) -> bool:
        return False   # Tab cambia scheda invece di spostare il focus

    def _composed(self, bg) -> QImage:
        """Sfondo già composto (immagine + sfumature) per la dimensione attuale: si calcola una volta,
        poi ogni fotogramma copia solo la parte da ridisegnare. Gli sfondi dei giochi arrivano già composti
        (covers.render_backdrop); qui si compone solo il fondo semplice, o uno di misura diversa."""
        if bg is not None and bg.width() == self.width() and bg.height() == self.height():
            return bg
        key = (id(bg), self.width(), self.height())
        cached = self._compose_cache.get(key)
        if cached is not None:
            return cached
        w, h = max(1, self.width()), max(1, self.height())
        if bg is not None:
            # composto per un'altra misura (finestra appena ridimensionata): adattato finché arriva quello giusto
            pm = bg.scaled(w, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            if len(self._compose_cache) > 2:
                self._compose_cache.clear()
            self._compose_cache[key] = pm
            return pm
        pm = QImage(w, h, QImage.Format_RGB32)
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, theme.qcolor(theme.BG, 200))
        g.setColorAt(0.25, theme.qcolor(theme.BG, 110))
        g.setColorAt(0.6, theme.qcolor(theme.BG, 150))
        g.setColorAt(1.0, theme.qcolor(theme.BG, 245))
        p.fillRect(pm.rect(), g)
        p.end()
        if len(self._compose_cache) > 2:
            self._compose_cache.clear()
        self._compose_cache[key] = pm
        return pm

    def paint_background(self, p: QPainter, r):
        """Sfondo del Dashboard nel rettangolo `r` (coordinate del Dashboard)."""
        if self._bg_old is not None and self._fade < 1:
            p.drawImage(r, self._composed(self._bg_old), r)
            p.setOpacity(self._fade)
        p.drawImage(r, self._composed(self._bg_now), r)
        p.setOpacity(1.0)

    def paintEvent(self, e):
        p = QPainter(self)
        self.paint_background(p, e.rect())


# --------------------------------------------------------------------------- finestra

def scale_for(screen) -> float:
    """Scala dell'interfaccia (1 = 1920×1080): la più piccola tra altezza e larghezza, così su schermi
    4:3/5:4 (1280×1024) o bassi (1366×768) tutto sta dentro lo schermo."""
    g = screen.geometry()
    return max(0.5, min(2.2, g.height() / 1080, g.width() / 1920))


class BigPicture(QWidget):
    exited = Signal()
    vlc_progress = Signal(float)              # download del componente VLC (dal thread)
    vlc_done = Signal(str)

    def __init__(self, ctl, screen=None, intro: bool = True, section: str | None = None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint)
        self.ctl = ctl
        self.store = ctl.store
        self.player: music.MusicPlayer = ctl.music
        self.setWindowTitle("Qube – qView")
        self.setWindowIcon(icons.app_icon())
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAutoFillBackground(True)
        screen = screen or QGuiApplication.primaryScreen()
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.k = scale_for(screen)

        root = QVBoxLayout(self)
        # la finestra è sempre grande quanto lo schermo: il contenuto non la può allargare (se non ci sta
        # viene stretto dentro, non esce dallo schermo)
        root.setSizeConstraint(QLayout.SetNoConstraint)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stack = QStackedWidget()
        self.dash = Dashboard(ctl, self.k)
        self.page = GamePage(big=True, scale=self.k * 1.3)
        self.settings_view = SettingsView(ctl, self.k)
        self.settings_view.list.pad_hints = True          # qView: si vede cosa fa A sulla riga scelta
        self.stack.addWidget(self.dash)
        self.stack.addWidget(self.page)
        self.stack.addWidget(self.settings_view)
        from collection import CollectionPage
        self.collection = CollectionPage(ctl, self.k)
        self.stack.addWidget(self.collection)
        self._amb_timer = QTimer(self, interval=400, timeout=self._update_ambient)   # sottofondi
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence("Ctrl+Shift+D"), self, self.ctl.toggle_audio_debug,
                  context=Qt.ApplicationShortcut)            # debug audio in sovraimpressione
        # e subito a ogni cambio di pagina o di scheda: aprendo qualcosa il sottofondo si ferma all'istante
        self.stack.currentChanged.connect(lambda *_: QTimer.singleShot(0, self._update_ambient))
        self.dash.tabChanged.connect(lambda *_: QTimer.singleShot(0, self._update_ambient))
        self._amb_timer.start()
        self.nxe_logo = None
        if self.dash.nxe is not None:            # con i canali il cubo resta sempre, in ogni sezione
            from nxeview import NXELogo
            self.nxe_logo = NXELogo(self, self.dash)
            self.stack.currentChanged.connect(lambda *_: self.nxe_logo.raise_())
        from perfui import PerfPage
        self.perf_page = PerfPage(ctl, self.k)
        self.stack.addWidget(self.perf_page)
        from weatherui import WeatherPage
        self.weather_page = WeatherPage(ctl, self.k)
        self.weather_page.fade_with_curtain = True       # dissolvenza leggera (velo) anche se non è opaca
        self.stack.addWidget(self.weather_page)
        from videosui import LocalVideosPage
        self.videos_page = LocalVideosPage(ctl, self.k)
        self.videos_page.fade_with_curtain = True
        self.stack.addWidget(self.videos_page)
        from booklet import BookletPage
        self.booklet_page = BookletPage(self.k)              # libretto del CD
        self.booklet_page.fade_with_curtain = True
        self.booklet_page.back.connect(self._close_booklet)
        self.stack.addWidget(self.booklet_page)
        from iptvui import IptvPage
        self.iptv_page = IptvPage(ctl, self.k)               # canali IPTV (lista M3U)
        self.iptv_page.fade_with_curtain = True
        self.iptv_page.back.connect(lambda: (self.show_dashboard(), self.dash.set_tab(TAB_KEYS.index("tv"), sound=False)))
        self.iptv_page.play.connect(self.play_channel)
        self.stack.addWidget(self.iptv_page)
        from socialui import FriendPage
        self.friend_page = FriendPage(ctl, self.k)          # un amico: foto, stato, profilo e azioni
        self.friend_page.fade_with_curtain = True
        self.friend_page.back.connect(self.show_dashboard)
        self.stack.addWidget(self.friend_page)
        root.addWidget(self.stack, 1)
        self.hints = HintBar(self.k)
        root.addWidget(self.hints)
        self.confirm = ConfirmPanel(self, self.k)
        from collection import PlaylistChooser
        self.options = PlaylistChooser(self, self.k)     # opzioni del riquadro (pulsante View)
        from videoplayer import VideoPage
        self.video = VideoPage(self.k, self)            # DVD e video a schermo intero (sopra tutto)
        from launchscreen import LaunchScreen
        self.launch_screen = LaunchScreen(ctl, self.k, self)   # avvio di un gioco: sfondo, logo, caricamento
        ctl.store.error.connect(lambda *_: self.launch_screen.finish())
        self.video.closed.connect(self._video_closed)
        self._tv_state = None
        ctl.discs.changed.connect(self._tv_refresh)
        ctl.videos.changed.connect(self._tv_refresh)
        self._tv_timer = QTimer(self, interval=3000, timeout=self._tv_refresh)   # app aperte o chiuse
        self._tv_timer.start()

        # messaggio a comparsa in alto (es. "Cambio account Steam…")
        self._toast = QLabel(self)
        self._toast.setFont(theme.font_px(int(18 * self.k), QFont.DemiBold))
        self._toast.setStyleSheet(
            f"background: {theme.rgba(theme.SURFACE_3, 235)}; color: {theme.TEXT};"
            f" border: 1px solid {theme.rgba(theme.ACCENT, 160)}; border-radius: {int(14 * self.k)}px;"
            f" padding: {int(12 * self.k)}px {int(26 * self.k)}px;")
        self._toast.hide()
        self._toast_timer = QTimer(self, singleShot=True, interval=6000, timeout=self._toast.hide)

        self.dash.open_game.connect(self.open_game)
        self.dash.open_album.connect(self.open_album)
        self.dash.open_playlist.connect(self.open_playlist)
        self.collection.back.connect(self.show_dashboard)
        self.dash.open_perf.connect(self.open_perf)
        self.perf_page.back.connect(self.show_dashboard)
        self.dash.open_weather.connect(self.open_weather)
        self.dash.open_social.connect(self.open_social)
        self.dash.open_friend.connect(self.open_friend)
        self.weather_page.back.connect(self.show_dashboard)
        self.videos_page.back.connect(self.show_dashboard)
        self.videos_page.play.connect(self.play_file)
        ctl.weather.updated.connect(self._weather_updated)
        self.dash.resume_game.connect(self._resume)
        self.dash.close_game.connect(self._ask_close_running)
        self.dash.open_settings.connect(self.open_settings)
        self.dash.exit_requested.connect(self.close)
        self.dash.quit_requested.connect(self.ask_quit)
        self.dash.tabChanged.connect(lambda _: self._update_hints())
        self.page.back.connect(self.show_dashboard)
        self.page.play.connect(self._play)
        self.page.close_game.connect(self._ask_close)
        self.settings_view.closed.connect(self._settings_closed)
        self.store.updated.connect(self._store_updated)
        self.ctl.gamepad.connectedChanged.connect(self._update_hints)

        for keys, slot in (("P", self._toggle_music), (".", self.player.next), (",", self.player.previous)):
            sc = QShortcut(QKeySequence(keys), self)
            sc.activated.connect(slot)

        self.keeper = winctl.ZOrderKeeper(self)
        self.show_dashboard(animate=False)
        self.intro = None
        self._away = False                 # davanti c'è andato un gioco o un'app: al ritorno suona «home»
        self._home_sound_at = 0.0
        if section and section.startswith(("store:", "look:")):
            mode, cat, item = (section.split(":", 2) + ["", ""])[:3]
            self.dash.open_store_item(cat, item, "look" if mode == "look" else "store")
            self._queue_intro()
        elif section:
            self.dash.set_tab(TAB_KEYS.index("settings"), animate=False, sound=False)
            self.open_settings(section, sound=False)
            self._queue_intro()
        elif intro:
            self._start_intro()
        else:
            self._queue_intro()

    # --- animazione di avvio
    def _queue_intro(self):
        """Le tessere restano nascoste fin dal primo disegno e poi entrano: prima comparivano al loro posto,
        sparivano e rientravano (lo scatto «vanno e tornano»)."""
        self.dash.hold_intro()
        QTimer.singleShot(50, self.dash.play_intro)

    def _start_intro(self):
        """Schermata di benvenuto (7 s, suono d'avvio), rotellina di ¾ di giro, poi la dashboard col suono home.
        La prima volta che si apre qView prima c'è la prima configurazione (il nome da salutare)."""
        self.dash.hold_intro()
        self.hints.hide()
        if self.nxe_logo is not None:
            self.nxe_logo.hide()                      # il cubo della NXE è della dashboard: non sul benvenuto
        import firstrun
        installer = getattr(self.ctl, "installer", False)
        if installer or firstrun.needed(self.ctl.settings):
            import oobe
            self.intro = oobe.FirstBoot(self, installer=installer)   # configurazione iniziale (o installer di Qube OS)
            self.intro.done.connect(self._setup_done)
            QTimer.singleShot(0, self.intro.start)
            return
        self._begin_welcome()

    def _begin_welcome(self):
        from intro import WelcomeIntro
        self.intro = WelcomeIntro(self)
        self.intro.revealing.connect(self._intro_revealing)
        self.intro.done.connect(self._intro_done)
        QTimer.singleShot(0, self.intro.start)

    def start_tutorial(self):
        import tutorial
        if getattr(self, "tutorial", None) is not None or not self.isVisible():
            return
        self.tutorial = tutorial.Tutorial(self)
        self.tutorial.closed.connect(self._tutorial_closed)
        self.tutorial.start()

    def _tutorial_closed(self):
        self.tutorial = None
        self.dash.focus_current()

    def _setup_done(self):
        """Configurazione iniziale finita: parte il benvenuto che saluta il giocatore."""
        self.intro = None
        self._begin_welcome()

    def _intro_revealing(self):
        self._home_sound_at = time.monotonic()        # il suono home l'ha appena fatto il benvenuto
        self.hints.show()
        fx.fade_in(self.hints, 900)
        if self.nxe_logo is not None:
            self.nxe_logo.show()
        self.dash.play_intro()

    def _intro_done(self):
        self.intro = None
        self.dash.focus_current()
        self._update_ambient()
        if getattr(self.ctl, "tutorial_pending", False):   # appena finita la configurazione: il giro guidato
            self.ctl.tutorial_pending = False
            QTimer.singleShot(700, self.start_tutorial)
        QTimer.singleShot(1200, self.ctl.propose_art)     # immagini trovate durante il benvenuto o la configurazione

    # --- suono «home»: la dashboard ricompare (dopo il benvenuto, tornando da un gioco o da un'app)
    def home_sound(self, why: str, force: bool = False):
        now = time.monotonic()
        if getattr(self, "intro", None) is not None or (not force and now - getattr(self, "_home_sound_at", 0.0) < 1.5):
            return
        self._home_sound_at = now
        self._away = False
        sounds.play("home", why)

    def _away_now(self) -> bool:
        """Davanti a qView c'è un gioco (o un programma avviato dalla libreria) o un'app della TV."""
        s = self.ctl.session
        if s is not None and s.active and not s.suspended:
            return True
        try:
            return bool(self.ctl.tv.running)
        except Exception:                             # noqa: BLE001
            return False

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() != QEvent.ActivationChange or not hasattr(self, "_away"):
            return
        if self.isActiveWindow():
            if self._away:
                self.home_sound("ritorno a qView da un gioco o da un'app")
        elif QApplication.activeWindow() is None and self._away_now():
            self._away = True                         # è passato davanti un altro programma: il gioco o l'app

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if getattr(self, "nxe_logo", None) is not None:
            self.nxe_logo.place()
        if self.intro is not None:
            self.intro.setGeometry(self.rect())
        if getattr(self, "pad_setup", None) is not None:
            self.pad_setup.setGeometry(self.rect())
        if getattr(self, "tutorial", None) is not None:
            self.tutorial.setGeometry(self.rect())
        if self.confirm.isVisible():
            self.confirm.setGeometry(self.rect())
        if self.launch_screen.isVisible():
            self.launch_screen.setGeometry(self.rect())
        if self.video.isVisible():
            self.video.setGeometry(self.rect())

    # --- primo piano
    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(400, self.keeper.start)

    def bring_to_front(self):
        """Richiamata dal tasto Home del controller."""
        if self.isMinimized():
            self.showFullScreen()
        if not winctl.bring_to_front(int(self.winId())):
            self.raise_()
            self.activateWindow()
        self._restore_focus()

    def _restore_focus(self):
        if self.intro is not None:
            self.intro.setFocus()
            return
        if getattr(self, "pad_setup", None) is not None:
            self.pad_setup.setFocus()
            return
        if self.video.isVisible():
            self.video.setFocus()
            return
        if self.confirm.active:
            self.confirm.no_btn.setFocus()
            return
        w = self.stack.currentWidget()
        if w is self.dash:
            self.dash.focus_current()
        elif w is self.collection:
            for prompt in (self.collection.chooser, self.collection.prompt):
                if prompt.active:
                    prompt.setFocus()
                    return
            if self.collection.confirm.active:
                self.collection.confirm.no_btn.setFocus()
            else:
                self.collection.play_btn.setFocus()
        elif w is self.page:
            self.page.focus_play()
        elif w is self.perf_page:
            self.perf_page.setFocus()
        elif w is self.weather_page:
            self.weather_page.setFocus()
        elif w is self.friend_page:
            self.friend_page.setFocus()
        elif w is self.iptv_page:
            self.iptv_page.board.setFocus()
        elif w is self.booklet_page:
            self.booklet_page.setFocus()
        elif w is self.videos_page:
            self.videos_page.setFocus()
        else:
            for prompt in (self.settings_view.text_prompt, self.settings_view.capture, self.settings_view.confirm):
                if prompt.active:
                    prompt.setFocus() if prompt is not self.settings_view.confirm else prompt.no_btn.setFocus()
                    return
            self.settings_view.setFocus()

    def show_launch(self, game: Game):
        """Un gioco sta partendo: via testi e pulsanti, restano sfondo e logo del gioco col caricamento."""
        if not self.ctl.settings.launch_screen or not self.isVisible() or self.video.isVisible():
            return
        self.launch_screen.start(game)

    def ask_quit(self):
        from PySide6.QtWidgets import QApplication
        s = self.ctl.session
        msg = "Qube verrà chiuso del tutto." + (f" «{s.game.name}» resterà aperto." if s is not None and s.active else "")
        self.confirm.ask("Chiudere Qube?", msg, "Chiudi Qube", self.ctl.quit_app, icon="power")

    def propose_art(self):
        """Immagini trovate online per un gioco: anteprima e scelta (Applica · Non chiedere più · Più tardi)."""
        store = self.ctl.store
        if self.confirm.active or not store.art_pending or getattr(self, "intro", None) is not None:
            return                                     # mai sopra il benvenuto o la configurazione iniziale
        s = self.ctl.session
        if s is not None and s.active and not s.suspended:
            return                                       # mai mentre si gioca: si chiede dopo
        gid = store.art_pending[0]
        g = store.find(gid)
        import storeart
        if g is None or not storeart.has_proposal(gid):
            store.answer_art(gid, "dopo")
            QTimer.singleShot(300, self.propose_art)
            return
        pm = self._art_preview(gid)

        def answer(a):
            store.answer_art(gid, a)
            if a == "applica":
                self.toast(f"{g.name}: immagini applicate")
            elif a == "mai":
                self.toast(f"{g.name}: non te lo chiederò più (Impostazioni › Giochi per cercarle di nuovo)")
            QTimer.singleShot(700, self.propose_art)
        self.confirm.ask(f"Immagini per «{g.name}»",
                         f"Le ho trovate nella vetrina di Steam. Le uso per «{g.name}»? Restano salvate sul PC.",
                         "Applica", lambda: answer("applica"), danger=False, icon="check",
                         on_no=lambda: answer("dopo"), no_label="Più tardi",
                         alt_label="Non chiedere più", on_alt=lambda: answer("mai"), image=pm, focus_yes=True)

    def _art_preview(self, gid: str) -> QPixmap:
        """Copertina orizzontale e verticale proposte, affiancate."""
        import storeart
        h = self.dash.px(300)
        parts = []
        for kind in ("header", "hero", "cover"):
            f = storeart.proposal(gid, kind)
            if f is None or (kind == "hero" and parts):
                continue
            img = QImage(str(f))
            if not img.isNull():
                parts.append(img.scaledToHeight(h, Qt.SmoothTransformation))
        if not parts:
            return QPixmap()
        gap = self.dash.px(14)
        w = sum(i.width() for i in parts) + gap * (len(parts) - 1)
        out = QPixmap(w, h)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        x = 0
        from PySide6.QtGui import QPainterPath
        for img in parts:
            path = QPainterPath()
            path.addRoundedRect(x, 0, img.width(), h, self.dash.px(10), self.dash.px(10))
            p.setClipPath(path)
            p.drawImage(x, 0, img)
            x += img.width() + gap
        p.end()
        return out

    def toast(self, msg: str):
        if self.launch_screen.isVisible():
            self.launch_screen.set_status(msg)         # «Avvio di Steam…»: sulla schermata di avvio
            return
        self.ctl.note(msg)                             # notifica a cubo (in alto nella NXE, in basso altrove)

    def go_home(self):
        if self.intro is not None:
            self.intro.finish()
            return
        if getattr(self, "pad_setup", None) is not None:          # configurazione di un controller nuovo
            return
        if self.video.isVisible():
            self.video.close_video()
        if self.confirm.active:
            self.confirm.reject()
        sv = self.settings_view
        if sv.text_prompt.active:
            sv.text_prompt.close_prompt()
        if sv.confirm.active:
            sv.confirm.reject()
        col = self.collection
        for prompt in (col.chooser, col.prompt):
            if prompt.active:
                prompt.close_prompt()
        if col.confirm.active:
            col.confirm.reject()
        self.show_dashboard()
        self.dash.set_tab(HOME)

    # --- aggiornamenti dal Controller
    def session_changed(self):
        """Il gioco in corso è cambiato (avviato, in pausa, ripreso, chiuso)."""
        if not self.isActiveWindow() and self._away_now():
            self._away = True                         # il gioco è partito mentre qView era già dietro
        self.dash.rebuild()
        if self.page.game is not None:
            self.page.set_running(self.ctl.game_running(self.page.game))
        if self.stack.currentWidget() is self.settings_view:
            self.settings_view.refresh()
        self._update_hints()

    def settings_changed(self):
        if self.stack.currentWidget() is self.settings_view:
            self.settings_view.refresh()
        self.dash.rebuild()
        self._update_hints()

    # --- navigazione
    def _store_updated(self, game):
        if self.page.game is game:
            self.page.refresh()

    def _update_hints(self, *_):
        def _set(hints, *a, **kw):
            if getattr(self.dash, "nxe", None) is not None and not self.dash.nxe_active:
                hints = [h for h in hints if h[1] != "sezione"]     # app dai canali: LB/RB non cambiano scheda
            if icons.KEYBOARD and not any(h[0] == "Guide" for h in hints):
                hints = list(hints) + [("Guide", "guida")]         # senza controller: G apre la guida
            self.hints.set_hints(hints, *a, **kw)
        pad = ("controller collegato" if self.ctl.gamepad.connected else "nessun controller: tastiera · frecce per muoversi") \
            + "   ·   esci: Impostazioni › Sistema › Chiudi Qube"
        w = self.stack.currentWidget()
        tab = TAB_KEYS[self.dash.tab]
        running = self.ctl.session is not None and self.ctl.session.active
        if w is self.dash and self.dash.nxe_active:
            _set([("A", "apri"), ("↑ ↓", "canale"), ("◀ ▶", "scorri"), ("B", "primo canale")], pad)
            return
        if w is self.dash and self.dash.home_edit:
            moving = self.dash.boards["home"].moving
            hints = [("A", "posa" if moving else "sposta"), ("X", "misura"), ("Y", "rimuovi"),
                     ("View", "aggiungi"), ("B", "posa" if moving else "fine")]
            _set(hints, pad)
            return
        if w is self.page and self.page._nxe_on():
            hints = [("A", "scegli"), ("B", "canali")]
        elif w is self.page:
            hints = [("A", "riprendi" if self.page.running else "gioca"), ("B", "indietro"),
                     ("LB", "scheda"), ("RB", "scheda")]
        elif w is self.settings_view:
            hints = [("A", "scegli"), ("◀ ▶", "cambia"), ("B", "indietro")]
        elif w is self.perf_page:
            hints = [("↑ ↓", "sessione"), ("B", "indietro")]
        elif w is self.weather_page:
            hints = [("◀ ▶", "ore"), ("X", "aggiorna"), ("B", "indietro")]
        elif w is self.iptv_page:
            hints = [("A", "guarda"), ("Y", "gruppo"), ("X", "aggiorna"), ("B", "TV")]
        elif w is self.booklet_page:
            hints = [("◀ ▶", "sfoglia"), ("A", "ingrandisci"), ("B", "disco")]
        elif w is self.friend_page:
            hints = [("↑ ↓", "scegli"), ("A", "conferma"), ("X", "aggiorna"), ("B", "amici")]
        elif tab == "friends":
            hints = [("A", "profilo"), ("X", "aggiorna"), ("B", "home"), ("LB", "sezione"), ("RB", "sezione")]
        elif w is self.videos_page:
            hints = [("A", "riproduci"), ("↑ ↓", "scorri"), ("◀ ▶", "pagina"), ("B", "indietro")]
        elif tab == "perf":
            hints = [("A", "dettagli"), ("View", "fissa"), ("B", "home"), ("LB", "sezione"), ("RB", "sezione")]
        elif w is self.collection:
            hints = [("A", "riproduci"), ("Y", "togli dalla playlist" if self.collection.pid else "aggiungi a playlist"),
                     ("X", "play/pausa"), ("LT", "prec."), ("RT", "succ."), ("B", "indietro")]
            if self.collection.pid:
                hints.insert(2, ("LB/RB", "sposta"))
        elif tab == "music":
            hints = [("A", "apri / riproduci"), ("Y", "album · playlist · brani · disco"), ("View", "fissa"),
                     ("X", "play/pausa"),
                     ("LT", "prec."), ("RT", "succ."), ("B", "indietro")]
        elif tab == "tv":
            hints = [("A", "apri"), ("Y", "chiudi app"), ("View", "fissa"), ("B", "home"), ("LB", "sezione"),
                     ("RB", "sezione")]
        elif tab == "library":
            hints = [("A", "apri"), ("Y", "filtro"), ("View", "fissa"), ("B", "home"), ("LB", "sezione"),
                     ("RB", "sezione")]
            if getattr(self.dash, "_solo", None) is not None:
                hints.remove(("Y", "filtro"))         # Minecraft da solo: non ci sono altri filtri
        elif self.dash.tab == HOME:
            hints = [("A", "apri"), ("View", "personalizza"), ("LB", "sezione"), ("RB", "sezione"), ("X", "musica")]
        else:
            hints = [("A", "apri"), ("B", "home"), ("LB", "sezione"), ("RB", "sezione")]
        if running and w is not self.settings_view:
            hints.append(("Guide", "torna al gioco"))
        if w is not self.settings_view:
            hints.append(("Start", "menu"))
        _set(hints, pad)

    def open_game(self, game: Game):
        sounds.play("enter")
        if not self.ctl.settings.confirm_launch:
            self._play(game)
            return
        nxe = getattr(self.dash, "nxe", None) is not None
        self.page.set_nxe(nxe, background=(lambda p, r: self.dash.paint_background(p, r)) if nxe else None)
        self.page.set_game(game, running=self.ctl.game_running(game))
        self.stack.setCurrentWidget(self.page)
        fx.fade_in(self.page, 320)
        self.page.focus_play()
        self._update_hints()

    def _play(self, game: Game):
        """Gioca / Riprendi: se è in corso un altro gioco chiede prima di chiuderlo."""
        if self.ctl.game_running(game):
            self._resume()
            return
        other = self.ctl.other_game_running(game)
        if other is not None:
            self.page._launch_timer.stop()
            self.page._launch_done()
            self.confirm.ask("Chiudere il gioco in corso?",
                             f"«{other.name}» verrà chiuso per avviare «{game.name}». "
                             "I progressi non salvati andranno persi.",
                             "Chiudi e gioca", lambda: self._launch(game), icon="play")
            return
        self._launch(game)

    def _launch(self, game: Game):
        if self.stack.currentWidget() is not self.page:
            sounds.play("launch")
        self.ctl.launch(game)

    def _resume(self):
        sounds.play("enter")
        self.ctl.resume_game()

    def ask_steam_account(self, game, choices: list, cur, picked):
        """Con quale account Steam giocare (il gioco ce l'hanno più account, o è su «Chiedi ogni volta»)."""
        from qsettings import Row
        self.page._launch_timer.stop()
        self.page._launch_done()
        import steamaccounts
        own = {a.steamid64 for a in steamaccounts.owners(game.steam_appid, choices)}
        rows = []
        for a in choices:
            bits = [a.account] + (["account attivo"] if cur is not None and cur.steamid64 == a.steamid64 else []) + \
                   (["ha il gioco"] if a.steamid64 in own else [])
            rows.append(Row("action", a.persona or a.account, "  ·  ".join(bits), icon="users",
                            run=lambda n=a.account: picked(n, False)))
        rows.append(Row("header", "Ricorda la scelta per questo gioco"))
        for a in choices:
            rows.append(Row("action", f"Sempre con {a.persona or a.account}", "Si cambia in Impostazioni › Giochi",
                            icon="check", run=lambda n=a.account: picked(n, True)))
        sounds.play("enter")
        self.options.ask(f"Con quale account Steam?  ·  {game.name}", rows)

    def _ask_close(self, game: Game):
        if not self.ctl.game_running(game):
            return
        self.confirm.ask("Chiudere il gioco?",
                         f"«{game.name}» verrà chiuso subito. I progressi non salvati andranno persi.",
                         "Chiudi gioco", self.ctl.close_game, icon="close")

    def _ask_close_running(self):
        s = self.ctl.session
        if s is not None and s.active:
            self._ask_close(s.game)

    def open_settings(self, section: str, sound: bool = True):
        if sound:
            sounds.play("enter")
        self.settings_view.open_section(section)
        self.stack.setCurrentWidget(self.settings_view)
        if sound:                          # riaperta dopo un cambio d'aspetto: subito, senza dissolvenza
            fx.fade_in(self.settings_view, 260)
        else:
            self.settings_view.animate = False
            QTimer.singleShot(400, lambda: setattr(self.settings_view, "animate", True))
        self.settings_view.setFocus()
        self._update_hints()

    def _settings_closed(self):
        self.show_dashboard()
        board = self.dash.boards.get("settings")
        if board is not None and self.settings_view.section:
            board.select_key(self.settings_view.section)

    def _weather_updated(self, _data=None):
        board = self.dash.boards.get("home")
        if board is not None:
            board.update()                       # il riquadro Meteo legge i dati nuovi

    def open_weather(self):
        sounds.play("enter")
        self.weather_page.hour0 = 0
        self.stack.setCurrentWidget(self.weather_page)
        fx.fade_in(self.weather_page, 300)
        self.weather_page.setFocus()
        self._update_hints()
        if not self.ctl.weather.data or time.time() - self.ctl.weather.data.get("time", 0) > 600:
            self.ctl.weather.refresh()

    def open_social(self):
        """La scheda Amici (prima della Home)."""
        self.show_dashboard()
        self.dash.set_tab(TAB_KEYS.index("friends"))
        self._update_hints()

    def open_booklet(self, title: str, pages: list):
        self.booklet_page.open(title, pages)
        self.stack.setCurrentWidget(self.booklet_page)
        fx.fade_in(self.booklet_page, 240)
        self.booklet_page.setFocus()
        self._update_hints()

    def _close_booklet(self):
        self.show_dashboard()
        self.dash.set_tab(TAB_KEYS.index("music"), sound=False)
        self.dash.music_panel.set_view_key("cd")

    def open_iptv(self):
        """Riquadro IPTV: i canali in qView (VLC) o, se scelto, Kodi col suo client IPTV."""
        s = self.ctl.settings
        if not s.iptv_source:
            sounds.play("enter")
            self.open_settings("tv")
            self.toast("Aggiungi la tua lista IPTV (M3U)")
            return
        import tvapps
        if s.iptv_player == "kodi" and tvapps.find_native("kodi") is not None:
            import iptv
            iptv.write_kodi_settings(s.iptv_source)
            kodi = next(a for a in tvapps.NATIVE if a.key == "kodi")
            self.open_tv_app(kodi)
            return
        sounds.play("enter")
        self.stack.setCurrentWidget(self.iptv_page)
        fx.fade_in(self.iptv_page, 260)
        self.iptv_page.board.setFocus()
        self._update_hints()

    def play_channel(self, ch, chans: list):
        """Un canale IPTV a schermo intero: VLC integrato se c'è, altrimenti il lettore di Qt. Su/giù cambiano
        canale."""
        import vlcbackend
        if self.ctl.music.playing:
            self.ctl.music.toggle()
        vol = max(0.3, self.ctl.settings.music_volume)
        if vlcbackend.available():
            err = self.video.open_vlc(ch.url, ch.name, "16:9", vol)
            if err:
                self.toast(err)
                return
        else:
            self.video.open(ch.url, ch.name, "16:9", [], volume=vol)
        idx = next((i for i, c in enumerate(chans) if c is ch), 0)
        self.video.zap = lambda step, i=idx: self.play_channel(chans[(i + step) % len(chans)], chans)
        self.video.zap_title = ch.name

    def open_friend(self, f):
        sounds.play("enter")
        self.friend_page.show_friend(f)
        self.stack.setCurrentWidget(self.friend_page)
        fx.fade_in(self.friend_page, 260)
        self.friend_page.setFocus()
        self._update_hints()

    def open_local_videos(self):
        sounds.play("enter")
        self.stack.setCurrentWidget(self.videos_page)
        fx.fade_in(self.videos_page, 300)
        self.videos_page.setFocus()
        self._update_hints()

    def open_perf(self, game):
        sounds.play("enter")
        self.perf_page.show_game(game)
        self.stack.setCurrentWidget(self.perf_page)
        fx.fade_in(self.perf_page, 300)
        self.perf_page.setFocus()
        self._update_hints()

    # --- scheda TV
    def _tv_refresh(self):
        """Ricostruisce la scheda TV solo se è cambiato qualcosa (DVD, lettura, app aperte, video)."""
        board = self.dash.boards.get("tv")
        if board is None:
            return
        d = self.ctl.discs.video_disc()
        state = (d.disc_id if d else None, bool(self.ctl.discs.reading), len(self.ctl.videos.videos),
                 tuple(k for k in list(self.ctl.tv.running) if self.ctl.tv.is_running(k)),
                 getattr(d, "cover", "") if d else "", getattr(d, "title", "") if d else "")
        cd = self.ctl.discs.music_disc()
        home_key = (state[0], getattr(d, "cover", "") if d else "", cd.disc_id if cd else None,
                    getattr(cd, "cover", "") if cd else "", getattr(cd, "title", "") if cd else "")
        if home_key != getattr(self, "_home_dvd", None):
            self._home_dvd = home_key              # disco inserito o tolto, o arrivate copertina e titolo
            home = self.dash.boards.get("home")
            if home is not None:
                home.set_builder(self.dash._builder("home"))
        if state != self._tv_state:
            self._tv_state = state
            board.set_builder(self.dash._builder("tv"))

    def open_tv(self):
        self.show_dashboard()
        self.dash.set_tab(TAB_KEYS.index("tv"))

    def open_tv_app(self, app):
        sounds.play("enter")
        if self.ctl.music.playing:
            self.ctl.music.toggle()                  # la musica si ferma mentre guardi
        err = self.ctl.tv.launch(app, self.ctl.qview_screen(), accent=theme.ACCENT)
        if err:
            import dialogs
            dialogs.message(app.name, err, "warning", parent=self)
        else:
            self.toast(f"Apertura di {app.name}…  ·  Guide per tornare a Qube")
            QTimer.singleShot(1500, self._tv_refresh)

    def play_dvd(self, disc, title):
        import discs
        import vlcbackend
        if title.main and vlcbackend.available():
            self.play_dvd_protected(disc)        # VLC integrato: il DVD intero, con i suoi menu
            return
        self._play_video(discs.title_url(disc, title), f"{disc.title}" + ("" if title.main else f" · {title.label}"),
                         title.aspect, title.langs, dvd=True)

    def open_disc_music(self, disc):
        """Riquadro del CD nella home: Musica › Disco e si comincia ad ascoltare."""
        sounds.play("enter")
        self.show_dashboard()
        self.dash.set_tab(TAB_KEYS.index("music"))
        self.dash.music_panel.set_view_key("cd")
        tracks = disc.to_tracks() if getattr(disc, "kind", "audio") == "audio" else list(disc.tracks)
        if tracks:
            self.ctl.music.play_queue(list(tracks), 0)

    def play_dvd_protected(self, disc):
        """DVD (anche protetto da CSS) con VLC integrato nella pagina video: menu del DVD, lingue, capitoli."""
        import vlcbackend
        if not vlcbackend.available():
            if getattr(self, "_vlc_downloading", False):
                self.toast("Sto ancora scaricando VLC…")
                return
            self.confirm.ask("Scaricare VLC per i DVD?",
                             "Per questo DVD serve VLC (gratuito, open source). Qube scarica da videolan.org la "
                             "versione portatile (circa 45 MB) e la usa dentro qView, senza installare niente.",
                             "Scarica", lambda: self._download_vlc(disc), danger=False, icon="film")
            return
        sounds.play("enter")
        if self.ctl.music.playing:
            self.ctl.music.toggle()
        main = disc.titles[0] if getattr(disc, "titles", None) else None
        err = self.video.open_vlc(f"dvd:///{disc.drive.rstrip(chr(92))}/", disc.title,
                                  main.aspect if main is not None else "16:9",
                                  max(0.3, self.ctl.settings.music_volume))
        if err:
            self.toast(f"VLC non disponibile: {err}")

    def _download_vlc(self, disc):
        import threading
        import vlcbackend
        if getattr(self, "_vlc_downloading", False):
            return
        self._vlc_downloading = True
        self._vlc_disc = disc
        try:
            self.vlc_progress.disconnect()
            self.vlc_done.disconnect()
        except (RuntimeError, TypeError):
            pass
        self.vlc_progress.connect(lambda f: self.toast(f"Download di VLC… {int(f * 100)}%"))
        self.vlc_done.connect(self._vlc_downloaded)
        self.toast("Download di VLC…")
        threading.Thread(target=lambda: self.vlc_done.emit(vlcbackend.download(self.vlc_progress.emit)),
                         daemon=True).start()

    def _vlc_downloaded(self, err: str):
        self._vlc_downloading = False
        if err:
            self.toast(f"Download di VLC non riuscito: {err}")
            return
        self.toast("VLC pronto")
        disc = getattr(self, "_vlc_disc", None)
        if disc is not None and self.ctl.discs.video_disc() is not None:
            self.play_dvd_protected(disc)

    def play_file(self, path: str, title: str):
        from PySide6.QtCore import QUrl
        self._play_video(QUrl.fromLocalFile(path).toString(), title, "", [])

    def _play_video(self, url: str, title: str, aspect: str, langs: list, dvd: bool = False):
        sounds.play("enter")
        if self.ctl.music.playing:
            self.ctl.music.toggle()
        self.video.open(url, title, aspect, langs, volume=max(0.3, self.ctl.settings.music_volume), dvd=dvd)

    def _video_closed(self):
        sounds.play("back")
        self._restore_focus()

    def perf_changed(self):
        """Una sessione di gioco è stata salvata: si aggiornano la scheda e la pagina."""
        board = self.dash.boards.get("perf")
        if board is not None:
            board.set_builder(self.dash._builder("perf"))
        if self.stack.currentWidget() is self.perf_page:
            self.perf_page.reload()

    def perf_live(self):
        board = self.dash.boards.get("perf")
        if board is None:
            return
        if not any(t.kind == "perflive" for t in board.tiles) and self.ctl.recorder is not None:
            board.set_builder(self.dash._builder("perf"))
        elif TAB_KEYS[self.dash.tab] == "perf" and self.stack.currentWidget() is self.dash:
            board.update()

    def open_album(self, album):
        sounds.play("enter")
        self.collection.show_album(album)
        self._show_collection()

    def open_playlist(self, pid: str):
        sounds.play("enter")
        self.collection.show_playlist(pid)
        self._show_collection()

    def _show_collection(self):
        self.stack.setCurrentWidget(self.collection)
        fx.fade_in(self.collection, 300)
        self.collection._focus_start()
        self._update_hints()

    def show_dashboard(self, animate: bool = True):
        coming_back = self.stack.currentWidget() is not self.dash
        self.stack.setCurrentWidget(self.dash)
        if animate and coming_back:
            fx.fade_in(self.dash, 280)
        self.dash.focus_current()
        self._update_hints()

    def _toggle_music(self):
        sounds.play("toggle")
        self.player.ensure_loaded(self.ctl.music_folder())
        self.player.toggle()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_MediaTogglePlayPause, Qt.Key_MediaPlay, Qt.Key_MediaPause):
            self._toggle_music()
        elif k == Qt.Key_MediaNext:
            sounds.play("toggle")
            self.player.next()
        elif k == Qt.Key_MediaPrevious:
            sounds.play("toggle")
            self.player.previous()
        elif k == Qt.Key_F11:
            self.close()
        else:
            super().keyPressEvent(e)

    def _update_ambient(self):
        """Sottofondo: Store se si è nello Store, dashboard altrove; zitto con la musica, durante un gioco,
        con qView nascosta o se spento nelle impostazioni (Audio)."""
        st = self.ctl.settings
        want = None
        s = self.ctl.session
        playing = False
        try:
            playing = bool(self.player.playing)
        except Exception:                            # noqa: BLE001
            pass
        in_game = s is not None and s.active and not s.suspended
        if not self.isVisible() or self.isMinimized():
            why = "silenzio: qView nascosta o ridotta a icona"
        elif self.intro is not None:
            why = "silenzio: schermata di benvenuto"
        elif playing:
            why = "silenzio: c'è musica in riproduzione"
        elif in_game:
            why = "silenzio: gioco in corso"
        else:
            on_dash = self.stack.currentWidget() is self.dash      # con la guida aperta il sottofondo continua
            nxe_on = getattr(self.dash, "nxe_active", False)
            key = TAB_KEYS[self.dash.tab]
            in_store = on_dash and not nxe_on and key == "store" \
                and getattr(self.dash, "_store_mode", "store") == "store"
            # il sottofondo della dashboard suona solo nella dashboard (i canali NXE, o le schede Home, Libreria,
            # Amici, TV, Impostazioni della dashboard classica) e nella pagina di un gioco; cambiando schermata
            # (la musica, un'app dai canali, le impostazioni a tutto schermo…) si ferma e riparte al ritorno
            page = type(self.stack.currentWidget()).__name__
            home = on_dash and (nxe_on if getattr(self.dash, "nxe", None) is not None
                                else key in ("friends", "home", "library", "tv", "settings"))
            game_page = self.stack.currentWidget() is self.page
            if in_store:
                want = "amb_store" if st.ambient_store else None
                why = "sei nello Store" if want else "nello Store, ma il sottofondo dello Store è spento (Audio)"
            elif home or game_page:
                want = "amb_dash" if st.ambient_dashboard else None
                where = "pagina del gioco" if game_page else ("canali NXE" if nxe_on else f"scheda «{key}»")
                why = f"sei nella dashboard ({where})" if want else \
                    "nella dashboard, ma il sottofondo della dashboard è spento (Audio)"
            elif not on_dash:
                why = f"silenzio: è aperta un'altra schermata ({page})"
            else:
                why = f"silenzio: è aperta un'app ({key}{', Aspetto' if key == 'store' else ''})"
        sounds.ambient(want, why)

    def hideEvent(self, e):
        sounds.ambient(None, "silenzio: qView nascosta")
        super().hideEvent(e)

    def closeEvent(self, e):
        self.keeper.stop()
        self.player.stop()
        self.exited.emit()
        super().closeEvent(e)
