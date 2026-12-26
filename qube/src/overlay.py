"""Menu laterale (tasto Guide / Start): un pannello di vetro che galleggia sopra il gioco, qView o un'app.

Dalla barra: riprendi, chiudi il gioco (con conferma), torna al menu principale di qView,
attiva o spegni il contatore FPS sopra il gioco, oppure avvia un altro gioco (chiudendo quello attuale, con conferma). Guide o B: torna al gioco.
La finestra è trasparente: sotto si vede lo schermo vero, che continua a muoversi (niente istantanea
dello schermo, che costava un attimo di blocco all'apertura e fermava l'immagine). La dissolvenza è
quella della finestra (la fa Windows, senza ridisegnare), il pannello scivola dentro e fuori.
"""
from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, QSize, Qt, QTime, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QStackedWidget, QVBoxLayout, QWidget

import covers
import icons
import sounds
import theme
from confirm import ConfirmPanel

import sys as _sys
# dissolvenza della finestra intera fatta da Windows (DWM): costa niente. Altrove (test) si disegna.
_NATIVE_FADE = False
from widgets import Button, relative_time


def _frost(pm: QPixmap, size: QSize):
    """Sfocatura morbida e pulita (a cascata: rimpicciolisce a metà più volte, poi riingrandisce a passi),
    senza i blocchetti di un'unica riduzione. None se l'immagine è nera (cattura non riuscita)."""
    from PySide6.QtGui import QImage
    img = pm.toImage().convertToFormat(QImage.Format_RGB32)
    if img.isNull():
        return None
    avg = img.scaled(1, 1, Qt.IgnoreAspectRatio, Qt.SmoothTransformation).pixelColor(0, 0)
    if avg.lightness() < 3:
        return None
    w0, h0 = img.width(), img.height()
    small = img
    while small.width() > max(24, w0 // 24):
        small = small.scaled(max(1, small.width() // 2), max(1, small.height() // 2), Qt.IgnoreAspectRatio,
                             Qt.SmoothTransformation)
    while small.width() * 2 <= w0:
        small = small.scaled(small.width() * 2, small.height() * 2, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    out = small.scaled(w0, h0, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    res = QPixmap.fromImage(out)
    res.setDevicePixelRatio(pm.devicePixelRatio())
    return res


_GRAIN = None


def _grain() -> QPixmap:
    """Grana finissima del vetro (toglie l'effetto "plastica" della sola velatura)."""
    global _GRAIN
    if _GRAIN is None:
        import random
        from PySide6.QtGui import QImage
        rnd = random.Random(7)
        img = QImage(96, 96, QImage.Format_ARGB32)
        for y in range(96):
            for x in range(96):
                v = rnd.randint(0, 255)
                img.setPixelColor(x, y, QColor(v, v, v, 7))
        _GRAIN = QPixmap.fromImage(img)
    return _GRAIN


class HintStrip(QWidget):
    """Suggerimenti in fondo al menu: tasti disegnati (A verde, B rosso…) e cosa fanno. Vanno a capo da soli
    se la riga non ci sta (mai tagliati)."""

    def __init__(self, k: float, lines: list):
        super().__init__()
        self.k = k
        self.lines = lines
        self._h = 0
        self.setMinimumHeight(int(44 * k))

    def _fonts(self):
        return _fpx(int(14 * self.k)), _fpx(int(12 * self.k), QFont.Bold)

    def _layout(self, width: float) -> list:
        """[(x, y, tasto, larghezza del tasto, testo, larghezza del testo)] e altezza totale."""
        import i18n
        k = self.k
        f, fk = self._fonts()
        fm, fmk = QFontMetrics(f), QFontMetrics(fk)
        d, gap, row_h = 22 * k, 20 * k, 30 * k
        out = []
        y = 12 * k
        for line in self.lines:
            x = 6 * k
            for key, label in line:
                kw = (d if key in ("A", "B", "X", "Y") and not icons.is_keycap(key)
                      else fmk.horizontalAdvance(icons.glyph(key)) + 12 * k)
                text = i18n.tr(label)
                tw = fm.horizontalAdvance(text)
                need = kw + 7 * k + tw
                if x > 6 * k and x + need > width - 6 * k:
                    x, y = 6 * k, y + row_h
                out.append((x, y, key, kw, text, tw))
                x += need + gap
            y += row_h
        if getattr(self, "center", False) and out:      # guida NXE: suggerimenti centrati sotto il pannello
            rows: dict = {}
            for it in out:
                rows.setdefault(it[1], []).append(it)
            centered = []
            for yy, items in rows.items():
                right = max(it[0] + it[3] + 7 * k + it[5] for it in items)
                dx = (width - right - items[0][0]) / 2
                centered += [(it[0] + dx,) + it[1:] for it in items]
            out = centered
        return out, y

    def resizeEvent(self, e):
        _, h = self._layout(self.width())
        if int(h) != self._h:
            self._h = int(h)
            self.setFixedHeight(self._h)
        super().resizeEvent(e)

    def paintEvent(self, e):
        from qsettings import _pad_chip
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        if getattr(self, "line", True):           # sotto la guida NXE niente riga: i tasti stanno sul fondo
            p.setPen(QPen(theme.qcolor(pal.TEXT, 30), 1))
            p.drawLine(QPoint(int(6 * k), 1), QPoint(self.width() - int(6 * k), 1))
        f, fk = self._fonts()
        d = 22 * k
        items, _ = self._layout(self.width())
        for x, y, key, kw, text, tw in items:
            r = QRectF(x, y + (26 * k - d) / 2, kw, d)
            if key in ("A", "B", "X", "Y") and not icons.is_keycap(key):
                _pad_chip(p, r, key)
            else:
                icons.paint_button(p, r, key, theme.qcolor(pal.TEXT, 200), fk)
            p.setFont(f)
            p.setPen(theme.qcolor(pal.TEXT, 165))
            p.drawText(QRectF(x + kw + 7 * k, y, tw + 4, 26 * k), Qt.AlignVCenter | Qt.AlignLeft, text)


class BladeBar(QWidget):
    """Schede della guida Xbox 360 (LB/RB): nomi in fila, quella aperta piena e sottolineata."""

    def __init__(self, k: float):
        super().__init__()
        self.k = k
        self.titles: list[str] = []
        self.index = 0
        self.setFixedHeight(int(58 * k))

    def set_index(self, i: int):
        self.index = i
        self.update()

    def paintEvent(self, e):
        import skin
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        if pal.over:                         # guida NXE: il nome della lama al centro, LB e RB ai lati
            f = _fpx(int(28 * k), QFont.Bold)
            p.setFont(f)
            p.setPen(QColor(pal.TEXT))
            title = self.titles[self.index] if self.titles else ""
            p.drawText(QRectF(0, 0, self.width(), self.height() - 6 * k), Qt.AlignCenter, title)
            small = _fpx(int(13 * k), QFont.Bold)
            p.setFont(small)
            for side, label in ((0, "‹  LB"), (1, "RB  ›")):
                p.setPen(theme.qcolor(pal.TEXT, 140))
                p.drawText(QRectF(8 * k, 0, self.width() - 16 * k, self.height() - 6 * k),
                           Qt.AlignVCenter | (Qt.AlignLeft if side == 0 else Qt.AlignRight), label)
            p.setPen(QPen(theme.qcolor(pal.TEXT, 40), 1))
            p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
            return
        p.fillRect(self.rect(), theme.qcolor(pal.TEXT, 10))
        p.setPen(QPen(theme.qcolor(pal.TEXT, 30), 1))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        f = _fpx(int(22 * k), QFont.DemiBold)
        fm = QFontMetrics(f)
        small = _fpx(int(12 * k), QFont.Bold)
        # LB e RB ai lati, come sul controller
        x = 16 * k
        for side, label in ((0, "LB"), (1, "RB")):
            p.setFont(small)
            w = QFontMetrics(small).horizontalAdvance(label) + 12 * k
            r = QRectF(x if side == 0 else self.width() - 16 * k - w, (self.height() - 22 * k) / 2, w, 22 * k)
            p.setPen(QPen(theme.qcolor(pal.TEXT, 120), max(1.0, 1.2 * k)))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r, 5 * k, 5 * k)
            p.drawText(r, Qt.AlignCenter, label)
        x = 16 * k + 48 * k
        p.setFont(f)
        for i, t in enumerate(self.titles):
            text = skin.case(t)
            w = fm.horizontalAdvance(text)
            active = i == self.index
            p.setPen(theme.qcolor(pal.TEXT, 255 if active else 125))
            p.drawText(QRectF(x, 0, w + 2, self.height() - 6 * k), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, text)
            if active:
                p.fillRect(QRectF(x, self.height() - 5 * k, w, 4 * k), QColor(pal.ACCENT))
            x += w + 34 * k


class _Pal:
    """Colori del menu: quelli del tema, oppure quelli fissi della guida NXE (pannello chiaro, testo scuro),
    senza toccare il tema che qView sotto continua a usare."""
    over: dict = {}

    def __getattr__(self, name):
        return self.over.get(name, getattr(theme, name))


pal = _Pal()
_ROUND = {"on": False}


def _fpx(px, weight=QFont.Normal):
    f = theme.font_px(px, weight)
    if _ROUND["on"]:                         # guida NXE: carattere tondo
        fam = theme.nxe_family()
        if fam:
            f.setFamily(fam)
    return f


NXE = {"TEXT": "#f3f5f7", "MUTED": "#aab4bf", "SURFACE": "#343d49", "ACCENT": "#62b51f",
       "ACCENT_HOVER": "#74c72e", "ACCENT_TEXT": "#ffffff"}
# guida NXE: misure (a 1080p) prese dalla guida della Xbox 360 del 2008
NXE_STRIP = 62          # striscia scura a sinistra, con l'anello e il nome in verticale
NXE_W, NXE_H = 690, 450  # pannello aperto, largo e basso
NXE_BLADE = 36          # quanto sporge ogni lama dietro


def _safe_disconnect(signal, slot):
    try:
        signal.disconnect(slot)
    except (RuntimeError, TypeError):
        pass


def user_name() -> str:
    """Nome dell'utente: quello completo dell'account (GECOS) se c'è, altrimenti il nome di accesso."""
    import getpass
    try:
        import pwd
        full = pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0].strip()
        if full:
            return full
    except (ImportError, KeyError):
        pass
    try:
        return getpass.getuser()
    except Exception:
        return "giocatore"



class VolumeRow(QWidget):
    """Riga di volume del menu laterale: icona, nome, barra e percentuale. Selezionata, sinistra/destra
    cambiano il volume del 5% (non serve premere A); col mouse clic o trascinamento sulla barra."""

    def __init__(self, title: str, get, set_, k: float, icon_name: str = "volume", parent=None):
        super().__init__(parent)
        self.title, self.get, self.set_, self.k = title, get, set_, k
        self.icon_name = icon_name
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(int(58 * k))
        self.setCursor(Qt.PointingHandCursor)
        self._value = None
        self.editing = False          # guida NXE: A per regolare (sinistra/destra lì cambiano lama)

    def value(self):
        if self._value is None:
            try:
                self._value = self.get()
            except Exception:                    # noqa: BLE001
                self._value = None
        return self._value

    def refresh(self):
        self._value = None
        self.update()

    def step(self, direction: int):
        v = self.value()
        if v is None:
            return
        v = max(0.0, min(1.0, round(v * 20 + direction) / 20))
        self._apply(v)
        sounds.play("move")

    def _apply(self, v: float):
        try:
            self.set_(v)
        except Exception:                        # noqa: BLE001
            pass
        self._value = v
        self.update()

    def _bar(self) -> QRectF:
        k = self.k
        return QRectF(self.width() * 0.42, self.height() / 2 - 4 * k, self.width() * 0.42, 8 * k)

    def mousePressEvent(self, e):
        self.setFocus()
        self._drag(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._drag(e.position().x())

    def _drag(self, x: float):
        r = self._bar()
        if r.width() > 0 and r.left() - 10 <= x <= r.right() + 10:
            self._apply(max(0.0, min(1.0, (x - r.left()) / r.width())))

    def wheelEvent(self, e):
        self.step(1 if e.angleDelta().y() > 0 else -1)

    def keyPressEvent(self, e):
        # sinistra/destra cambiano il volume; il resto (su/giù, B, X…) lo gestisce il menu: senza questo i
        # tasti finivano all'area che scorre e il cursore restava bloccato qui
        if e.key() in (Qt.Key_Left, Qt.Key_Right):
            self.step(-1 if e.key() == Qt.Key_Left else 1)
            return
        menu = self.window()
        if menu is not self:
            menu.keyPressEvent(e)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        r = QRectF(self.rect()).adjusted(1.5 * k, 1.5 * k, -1.5 * k, -1.5 * k)
        if self.hasFocus() and pal.over:      # guida NXE: barra verde lucida; regolando, bordo bianco
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            for at, c in ((0, "#9ddb5c"), (0.48, "#74c232"), (0.5, "#55a619"), (1, "#3f8c10")):
                g.setColorAt(at, QColor(c))
            p.setPen(QPen(QColor("#ffffff") if self.editing else QColor("#3d7f12"), max(1.0, (3 if self.editing else 1) * k)))
            p.setBrush(g)
            p.drawRoundedRect(r, 10 * k, 10 * k)
        elif self.hasFocus():
            p.setPen(QPen(QColor(pal.TEXT), max(2.0, 3 * k)))
            p.setBrush(theme.qcolor(pal.TEXT, 16))
            p.drawRoundedRect(r, 12 * k, 12 * k)
        ic = icons.pixmap(self.icon_name, pal.TEXT, int(22 * k))
        p.drawPixmap(int(16 * k), int((self.height() - 22 * k) / 2), ic)
        p.setPen(QColor(pal.TEXT))
        p.setFont(_fpx(int(17 * k)))
        p.drawText(QRectF(50 * k, 0, self.width() * 0.42 - 56 * k, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                   self.title)
        v = self.value()
        bar = self._bar()
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor(pal.TEXT, 40))
        p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        if v is not None:
            p.setBrush(QColor(pal.ACCENT))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(bar.height(), bar.width() * v), bar.height()),
                              bar.height() / 2, bar.height() / 2)
        p.setPen(QColor(pal.MUTED))
        p.setFont(_fpx(int(15 * k), QFont.Bold))
        p.drawText(QRectF(bar.right(), 0, self.width() - bar.right() - 8 * k, self.height()),
                   Qt.AlignVCenter | Qt.AlignRight, "—" if v is None else f"{round(v * 100)}%")


class NXERow(Button):
    """Riga della guida NXE: testo a sinistra (accorciato con «…» se serve), valore e piccola icona a destra
    (come «Amici  0 👥»). Il testo lo disegna la riga: così non finisce mai sotto il valore."""
    right_text = ""
    right_icon = ""
    bold = False

    def __init__(self, text: str = ""):
        super().__init__("")
        self._label = text

    def setText(self, text: str):
        self._label = text
        self.update()

    def text(self) -> str:
        return self._label

    def paintEvent(self, e):
        super().paintEvent(e)                       # fondo, barra verde e icona dal foglio di stile
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        h = self.height()
        k = h / 44
        right = self.width() - 14 * k
        if self.right_icon:
            s = int(22 * k)
            ic = icons.pixmap(self.right_icon, "#ffffff", s)
            right -= s
            p.drawPixmap(QRectF(right, (h - s) / 2, s, s), ic, QRectF(ic.rect()))
            right -= 10 * k
        if self.right_text:
            f = _fpx(int(21 * k))
            p.setFont(f)
            p.setPen(QColor("#ffffff") if self.hasFocus() else QColor("#cfd6dd"))
            tw = QFontMetrics(f).horizontalAdvance(self.right_text)
            p.drawText(QRectF(right - tw, 0, tw + 2, h), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, self.right_text)
            right -= tw + 18 * k
        left = 14 * k
        if not self.icon().isNull():
            left += self.iconSize().width() + 12 * k
        f = _fpx(int(24 * k), QFont.DemiBold if self.bold else QFont.Normal)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        text = QFontMetrics(f).elidedText(self._label.strip(), Qt.ElideRight, int(max(10, right - left)))
        p.drawText(QRectF(left, 0, right - left, h), Qt.AlignVCenter | Qt.AlignLeft, text)


class GuideOverlay(QWidget):
    def __init__(self, ctl, session, screen, backdrop: QPixmap | None = None, in_game: bool = True,
                 tv_front: str | None = None):
        super().__init__(None, Qt.Window | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ctl = ctl
        self.session = session              # None: nessun gioco in corso (menu aperto da qView)
        self.in_game = in_game              # aperto sopra il gioco (B torna al gioco) o da qView (B chiude)
        self.tv_front = tv_front            # app della TV che era davanti all'apertura (YouTube…)
        self.setWindowTitle("Qube – Guida")
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_TranslucentBackground)     # sotto: lo schermo vero, che non si ferma
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._closing = False
        self._t = 0.0                                     # apertura: 0 chiuso … 1 aperto
        self.setScreen(screen)              # senza, showFullScreen può finire sullo schermo principale
        self.setGeometry(screen.geometry())
        self.k = max(0.6, min(2.2, screen.geometry().height() / 1080))
        px = self.px
        # guida Xbox 360 (pannello al centro con le schede) o pannello laterale; "" = come lo stile
        gs = getattr(ctl.settings, "guide_style", "") or ("xbox" if theme.STYLE in ("metro", "nxe") else "laterale")
        self.xbox = gs == "xbox"
        self._pages: list = []              # guida Xbox: (titolo, pagina, layout)
        pal.over = dict(NXE) if self.xbox else {}       # guida NXE: pannello chiaro, testo scuro, verde
        _ROUND["on"] = self.xbox

        # pannello che "galleggia" sopra il gioco: staccato dai bordi, angoli arrotondati, ombra;
        # il contenuto scorre (segue da solo la voce selezionata) se non ci sta tutto
        self.sidebar = QFrame(self)
        self.sidebar.setObjectName("GuideBar")
        self.radius = px(26)
        self.bar_w = px(470)
        self.margin = px(40)
        if self.xbox:
            self.radius = px(5)
            self.bar_w = px(NXE_W)
        # vetro acrilico, come i pannelli di Windows 11: sotto il pannello c'è quello che c'era sullo schermo,
        # sfocato bene (una sola istantanea della striscia sotto il pannello, presa prima di comparire), poi una
        # velatura del colore di Qube, una grana finissima e un filo di luce sul bordo. Se l'istantanea non
        # c'è (gioco a schermo intero esclusivo) il pannello è pieno: mai una trasparenza "sporca".
        self._glass = None if self.xbox else self._capture_glass(screen)
        self._grain = _grain()
        a_top, a_bot = (176, 158) if self._glass is not None else (242, 236)
        c = theme.qcolor(pal.SURFACE)
        if self.xbox:                       # la lama la disegna paintEvent (forma, bordo cavo, lame accanto)
            self.sidebar.setStyleSheet("QFrame#GuideBar { background: transparent; border: none; }")
        else:
          self.sidebar.setStyleSheet(
            "QFrame#GuideBar { background: qlineargradient(x1:0, y1:0, x2:0, y2:1,"
            f" stop:0 rgba({c.red()}, {c.green()}, {c.blue()}, {a_top}),"
            f" stop:1 rgba({c.red()}, {c.green()}, {c.blue()}, {a_bot}));"
            f" border: 1px solid {theme.rgba(pal.TEXT, 44)}; border-radius: {self.radius}px; }}")
        outer = QVBoxLayout(self.sidebar)
        outer.setContentsMargins(px(30), px(26), px(16), px(20))
        if self.xbox:
            outer.setContentsMargins(px(NXE_STRIP + 22), px(18), px(22), px(16))
        outer.setSpacing(px(8))
        lay = outer

        self.head_w = QWidget()
        head = QHBoxLayout(self.head_w)
        head.setContentsMargins(px(4), 0, px(4), 0)
        logo = QLabel()
        logo.setPixmap(icons.pixmap("cube", size=px(30)))
        name = QLabel(user_name() if self.xbox else "Qube")        # NXE: la striscia scura col nome
        name.setFont(_fpx(px(24), QFont.Bold))
        head.addWidget(logo)
        head.addSpacing(px(6))
        head.addWidget(name)
        head.addStretch(1)
        self.clock = QLabel()
        self.clock.setFont(_fpx(px(22), QFont.Bold))
        head.addWidget(self.clock)
        if self.xbox:
            self.sidebar.setStyleSheet(self.sidebar.styleSheet() +
                                       f" QLabel {{ font-family: '{theme.nxe_family()}'; }}")
            self.head_w.setFixedHeight(px(62))
            for w in (name, self.clock):
                w.setStyleSheet("color: #ffffff; background: transparent;")
            self.head_w.hide()              # nome, immagine e ora stanno fuori dal pannello, come sulla Xbox
        lay.addWidget(self.head_w)
        if not self.xbox:
            lay.addSpacing(px(14))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # scorre da solo seguendo la voce scelta
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setStyleSheet(
            "QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }"
            f"QScrollBar:vertical {{ background: transparent; width: {px(6)}px; margin: 0; }}"
            f"QScrollBar::handle:vertical {{ background: {theme.rgba(pal.TEXT, 60)}; border-radius: {px(3)}px;"
            f" min-height: {px(30)}px; }}"
            "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page"
            " { background: none; height: 0; }")
        body = QWidget()
        body.setMinimumWidth(0)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, px(14), px(6))
        lay.setSpacing(px(8))
        self.scroll.setWidget(body)
        self.body = body
        self._body_lay = lay
        self._btn_game: dict = {}           # pulsante -> gioco (anteprima grande nella guida Xbox)
        if self.xbox:
            self.blades = BladeBar(self.k)
            self.stack = QStackedWidget()
            lay.addWidget(self.stack, 1)
            outer.addWidget(self.blades)
            self.blades.hide()              # il nome della lama aperta è nella striscia scura
        outer.addWidget(self.scroll, 1)

        # intestazione fissa (non scorre): logo e ora sopra, poi gioco (copertina e nome) o benvenuto e stato
        game = session.game if session is not None else None
        card_w, card_h = (px(200), px(112)) if self.xbox else (self.bar_w - px(74), px(200))
        fixed = QVBoxLayout()
        fixed.setContentsMargins(0, 0, px(14), 0)
        fixed.setSpacing(px(8))
        cover = QLabel()
        self._thumbs = []                    # (etichetta o pulsante, gioco, w, h, raggio): copertine in arrivo
        if game is not None and not self.xbox:      # guida Xbox: niente copertina, solo il nome (meno spazio)
            self._thumbs.append((cover, game, card_w, card_h, px(14)))
            fixed.addWidget(cover)
            fixed.addSpacing(px(6))
        title = QLabel(game.name if game is not None else f"Benvenuto, {user_name()}")
        title.setFont(_fpx(px(26), QFont.Bold))
        title.setWordWrap(True)
        if self.xbox:
            title.setStyleSheet(f"color: {pal.TEXT};")
            if game is None:
                title.setText("")            # il nome c'è già nella striscia scura
                title.hide()
        fixed.addWidget(title)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setFont(_fpx(px(16)))
        self.state.setStyleSheet(f"color: {pal.MUTED};")
        fixed.addWidget(self.state)
        fixed.addSpacing(px(10))
        if self.xbox:                       # guida Xbox: copertina a sinistra, nome e stato accanto
            row = QHBoxLayout()
            row.setSpacing(px(18))
            col = QVBoxLayout()
            col.setSpacing(px(6))
            fixed.removeWidget(title)
            fixed.removeWidget(self.state)
            col.addWidget(title)
            col.addWidget(self.state)
            col.addStretch(1)
            row.addLayout(col, 1)
            fixed = QVBoxLayout()
            fixed.addLayout(row)
            fixed.addSpacing(px(8))
            outer.insertLayout(outer.indexOf(self.blades), fixed)
        else:
            outer.insertLayout(outer.indexOf(self.scroll), fixed)

        self.buttons: list[Button] = []
        main = []
        import i18n
        tv = getattr(ctl, "tv", None)
        apps = tv.open_apps() if tv is not None else []
        front = next((r for r in apps if r.app.key == tv_front), None)
        if front is not None and game is None:
            # aperto sopra un'app della TV: tornarci o chiuderla sono le prime due voci
            self.resume_btn = self._button(i18n.trf("Torna a {}", front.app.name), "play",
                                           lambda _=False, k=front.app.key: self.ctl.overlay_tv_focus(k), primary=True)
            main += [self.resume_btn,
                     self._button(i18n.trf("Chiudi {}", front.app.name), "close",
                                  lambda _=False, k=front.app.key: self.ctl.overlay_tv_close(k))]
            title.setText(front.app.name)
        if game is not None:
            self.resume_btn = self._button("Riprendi" if in_game else "Torna al gioco", "play",
                                           lambda: self.ctl.close_overlay(resume=True), primary=True)
            self.close_btn = self._button("Chiudi gioco", "power", self._ask_close)
            main += [self.resume_btn, self.close_btn]
        if in_game:
            self.home_btn = self._button("Menu principale", "home", self.ctl.overlay_main_menu)
        else:
            self.home_btn = self._button("Home", "home", self.ctl.overlay_home, primary=game is None and front is None)
        main.append(self.home_btn)
        if game is None and front is None:
            self.resume_btn = self.home_btn
        if game is None and front is None and not getattr(self.ctl, "any_game_running", lambda: False)():
            # nessun gioco in corso: si può passare al desktop
            main.append(self._button("Modalità desktop", "monitor",
                                     lambda _=False: (self.ctl.close_overlay(resume=False), self.ctl.desktop_mode())))
        main.append(self._button("Spegnimento", "power",
                                 lambda _=False: (self.ctl.close_overlay(resume=False), self.ctl.power())))
        settings_btn = self._button("Impostazioni", "sliders", self.ctl.overlay_settings)
        self.fps_btn = self._button(self._fps_text(), "bolt", self._toggle_fps)
        if not self.xbox:
            main += [settings_btn, self.fps_btn]
        lay = self._page(game.name if game is not None else (front.app.name if front is not None else "Home"))
        for b in main:
            lay.addWidget(b)
        if self.xbox:
            # impostazioni di base, che si cambiano lì (niente pulsanti che aprono altri menu)
            lay = self._page("Impostazioni")
            lay.addWidget(self.fps_btn)
            self._fps_right()
            # e un tasto che apre le impostazioni complete di qView
            lay.addWidget(settings_btn)
            settings_btn.setText("  " + i18n.tr("Apri impostazioni"))

        # amici di Steam in linea (prima chi gioca): A apre la sua pagina in qView
        import steamfriends
        snap = steamfriends.service().snapshot
        online = sorted(snap.online, key=lambda f: f.order())
        if self.xbox and not snap.friends:
            lay = self._page("Amici")
            empty = QLabel("Nessun amico collegato. Collega Steam per vedere chi è in linea.")
            empty.setWordWrap(True)
            empty.setFont(_fpx(px(20)))
            empty.setStyleSheet(f"color: {pal.MUTED}; padding: {px(8)}px {px(14)}px;")
            lay.addWidget(empty)
        if snap.friends:
            lay = self._page("Amici")
            if not self.xbox:
                lay.addSpacing(px(12))
                lay.addWidget(self._section("Amici"))
            import socialui
            for f in online[:5]:
                if self.xbox:                # NXE: nome a sinistra, gioco o stato a destra
                    b = self._button(f.display, None, lambda _=False, ff=f: self.ctl.overlay_friends(ff), small=True)
                    b.right_text = f.game or f.status
                    lay.addWidget(b)
                    continue
                b = self._button(f"{f.display}  ·  {f.game or f.status}", None,
                                 lambda _=False, ff=f: self.ctl.overlay_friends(ff), small=True, icon_w=px(30))
                dpr = self.devicePixelRatioF()
                pm = QPixmap(socialui.avatar(socialui.best_avatar(f), int(px(30) * dpr), f.display))
                pm.setDevicePixelRatio(dpr)
                b.setIcon(pm)
                b.setIconSize(QSize(px(30), px(30)))
                lay.addWidget(b)
            label = i18n.trf("Tutti gli amici ({} in linea)", len(online)) if snap.source == "webapi" else \
                "Tutti gli amici"
            allb = self._button(label, "users", lambda: self.ctl.overlay_friends(), small=True)
            if self.xbox:
                allb.setText("  Tutti gli amici")
                allb.right_text, allb.right_icon = str(len(online)), "users"
            lay.addWidget(allb)

        # le altre app della TV aperte (YouTube, Netflix…): si possono riprendere o chiudere da qui
        others_apps = [r for r in apps if r is not front]
        if others_apps:
            lay = self._page("App")
            if not self.xbox:
                lay.addSpacing(px(12))
                lay.addWidget(self._section("App aperte"))
            for r in others_apps:
                row = QHBoxLayout()
                row.setSpacing(px(8))
                go = self._button(r.app.name, "tv", lambda _=False, k=r.app.key: self.ctl.overlay_tv_focus(k),
                                  small=True, share=0.5)
                shut = self._button(i18n.trf("Chiudi {}", r.app.name), "close",
                                    lambda _=False, k=r.app.key: self.ctl.overlay_tv_close(k), small=True, share=0.5)
                row.addWidget(go, 1)
                row.addWidget(shut, 1)
                lay.addLayout(row)

        # volume generale (quello di Windows: vale per tutto, giochi compresi)
        import audio
        if audio.system_volume() is not None:
            lay = self._page("Sistema")
            lay.addSpacing(px(8))
            self.win_volume = VolumeRow("Volume", audio.system_volume, audio.set_system_volume, self.k)
            lay.addWidget(self.win_volume)

        # musica: brano attuale e comandi (anche con X, LT e RT del controller); la sezione c'è solo
        # quando c'è musica in coda
        self.player = ctl.music if getattr(ctl.music, "available", False) else None
        if self.player is not None:
            lay = self._page("Musica")
            self.music_box = QWidget()
            outer_lay, lay = lay, QVBoxLayout(self.music_box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(px(8))
            outer_lay.addWidget(self.music_box)
            lay.addSpacing(px(12))
            sec = QLabel("Musica")
            sec.setFont(_fpx(px(15), QFont.Bold))
            sec.setStyleSheet(f"color: {pal.MUTED};")
            lay.addWidget(sec)
            self.track = QLabel()
            self.track.setFont(_fpx(px(16)))
            self.track.setWordWrap(True)
            lay.addWidget(self.track)
            row = QHBoxLayout()
            row.setSpacing(px(8))
            self.music_btns = []
            for name, slot in (("prev", self.player.previous), ("play", self._play_pause), ("next", self.player.next)):
                b = Button()
                b.setIcon(icons.icon(name, pal.TEXT, px(22)))
                b.setIconSize(QSize(px(22), px(22)))
                b.setMinimumHeight(px(52))
                b.setCursor(Qt.PointingHandCursor)
                b.setStyleSheet(
                    f"QPushButton {{ border-radius: {px(12)}px; background: {theme.rgba(pal.TEXT, 14)};"
                    f" border-color: transparent; }}"
                    f"QPushButton:hover {{ background: {theme.rgba(pal.TEXT, 28)}; }}"
                    f"QPushButton:focus {{ border: {px(3)}px solid {pal.TEXT}; }}")
                b.clicked.connect(lambda _=False, f=slot: (sounds.play("toggle"), f()))
                self.buttons.append(b)
                self.music_btns.append(b)
                row.addWidget(b, 1)
            self.play_music_btn = self.music_btns[1]
            lay.addLayout(row)
            pl = self.player
            self.music_volume = VolumeRow("Musica", lambda: pl.volume, lambda v: setattr(pl, "volume", v), self.k,
                                          "music")
            lay.addWidget(self.music_volume)
            lay = outer_lay
            if self.xbox:
                # la scheda non resta mai vuota: senza brani in coda c'è comunque da dove aprire la musica
                lay.addWidget(self._button("La mia musica", "music", lambda: self.ctl.overlay_music(), small=True))
                # e qualche brano a caso dalla libreria: A lo fa partire (poi continua con il resto dell'album)
                import random
                pool = [(al, i) for al in (self.player.albums or []) for i in range(len(al.tracks))]
                if pool:
                    sep = QLabel("da ascoltare")
                    sep.setFont(_fpx(self.px(15)))
                    sep.setStyleSheet("color: rgba(255,255,255,140); padding: 6px 14px 0 14px;")
                    lay.addWidget(sep)
                    for al, i in random.sample(pool, min(5, len(pool))):
                        tr = al.tracks[i]
                        name = getattr(tr, "title", "") or "Brano"
                        b = self._button(name, "music", lambda _=False, a=al, j=i: self._play_random(a, j), small=True)
                        b.right_text = getattr(tr, "artist", "") or al.artist
                        lay.addWidget(b)
            for sig in (self.player.trackChanged, self.player.stateChanged, self.player.metaChanged):
                sig.connect(self._music_changed)
            self._music_changed()

        from widgets import group_minecraft, is_group
        others = [g for g in group_minecraft(sorted(ctl.store.games, key=lambda g: -g.last_played))
                  if game is None or g.id != game.id or is_group(g)][:6]
        if others:
            lay = self._page("Giochi" if game is not None else
                             (front.app.name if front is not None else "Home"))
            if not self.xbox:
                lay.addSpacing(px(16))
                lay.addWidget(self._section("Altri giochi" if game is not None else "Gioca"))
            else:                            # NXE: una riga sottile separa le voci di sistema dai giochi
                sep = QLabel("giochi recenti")
                sep.setFont(_fpx(px(17)))
                sep.setStyleSheet(f"color: {pal.MUTED}; padding: {px(10)}px {px(12)}px {px(2)}px {px(12)}px;"
                                  " border-top: 1px solid rgba(255, 255, 255, 30);")
                lay.addWidget(sep)
            for g in others:
                slot = (lambda _=False, gg=g: self._ask_switch(gg)) if game is not None else \
                    (lambda _=False, gg=g: self.ctl.overlay_launch(gg))
                if is_group(g):              # Minecraft: una voce, le istanze si scelgono in qView
                    slot = lambda _=False: self.ctl.overlay_minecraft()
                if self.xbox:                # NXE: niente copertine, a destra quando ci hai giocato
                    b = self._button(g.name, None, slot, small=True)
                    self._btn_game[b] = g
                    if g.last_played:
                        from widgets import relative_time
                        rt = relative_time(g.last_played)
                        b.right_text = rt[len("Avviato "):] if rt.startswith("Avviato ") else rt
                    b.right_icon = "gamepad"
                    lay.addWidget(b)
                    continue
                b = self._button(g.name, None, slot, small=True, icon_w=px(64))
                self._btn_game[b] = g
                b.setIconSize(QSize(px(64), px(36)))
                self._thumbs.append((b, g, px(64), px(36), px(5)))
                lay.addWidget(b)
        if self.xbox:
            for _t, _w, pl in self._pages:
                pl.addStretch(1)
            self.blades.titles = [t for t, _w, _l in self._pages]
            if "Musica" in self.blades.titles and getattr(self, "player", None) is None:
                ml = self._page("Musica")
                none = QLabel("La musica non è disponibile.")
                none.setFont(_fpx(px(20)))
                none.setStyleSheet(f"color: {pal.MUTED}; padding: {px(8)}px {px(14)}px;")
                ml.insertWidget(0, none)
            self.stack.setCurrentIndex(self.GUIDE_TABS.index("Giochi"))   # si apre su Giochi, come sulla Xbox
        else:
            lay.addStretch(1)
        lay = outer
        first = [("A", "seleziona"), ("B", "riprendi" if in_game else "chiudi"),
                 ("Guide", "torna al gioco" if in_game else "chiudi")]
        if self.xbox:
            first.insert(1, ("LB RB", "scheda"))
        if self.xbox:                       # i tasti stanno sotto il pannello, su una riga
            self.hint_strip = HintStrip(self.k, [[("A", "seleziona"), ("B", "indietro"), ("X", "play/pausa"),
                                                  ("LB RB", "scheda")]])
            self.hint_strip.line = False
            self.hint_strip.setParent(self)
            self.hint_strip.setAttribute(Qt.WA_TransparentForMouseEvents)
        else:
            lay.addWidget(HintStrip(self.k, [first, [("X", "play/pausa"), ("LT RT", "brano"), ("← →", "volume")]]))

        self.confirm = ConfirmPanel(self, self.k)
        # un'unica animazione per entrata e uscita: la finestra si dissolve (lo fa Windows, senza
        # ridisegnare lo schermo) e il pannello scivola da sinistra
        self._slide = QVariantAnimation(self)
        self._slide.valueChanged.connect(self._float_in)
        self._slide.finished.connect(self._slide_done)
        self._dim = 1.0
        self._paint_thumbs()
        covers.events().changed.connect(self._paint_thumbs)

        if self.session is not None:
            self.session.changed.connect(self._update_state)
        QTimer(self, interval=10_000, timeout=self._tick).start()
        # sempre in primo piano, a ogni costo: se qualcosa lo copre (un gioco, Steam, una notifica…)
        # torna davanti da solo finché è aperto
        self._front_timer = QTimer(self, interval=250, timeout=self._stay_on_top)
        self._tick()
        self._update_state()
        # le frecce le gestisce sempre il menu: i pulsanti di Qt (e l'area che scorre) altrimenti
        # spostano il cursore a modo loro, per esempio su/giù dentro la riga dei comandi della musica
        for w in self.buttons + [x for x in (getattr(self, "music_volume", None), getattr(self, "win_volume", None))
                                 if x is not None]:
            w.installEventFilter(self)

    NAV_KEYS = (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right, Qt.Key_Escape, Qt.Key_Backspace,
                Qt.Key_PageUp, Qt.Key_PageDown,
                Qt.Key_MediaTogglePlayPause, Qt.Key_MediaPlay, Qt.Key_MediaPrevious, Qt.Key_MediaNext)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.KeyPress and e.key() in self.NAV_KEYS and not self.confirm.isVisible():
            self.keyPressEvent(e)
            return True
        return False

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    GUIDE_TABS = ("Amici", "Giochi", "Musica", "Impostazioni")   # guida NXE: sempre queste, in quest'ordine

    def _page(self, title: str):
        """Dove va una sezione: nel pannello laterale tutto in colonna, nella guida Xbox una delle quattro
        schede fisse (il gioco in corso, la Home e le app aperte stanno in Giochi; il sistema in Impostazioni)."""
        if not self.xbox:
            return self._body_lay
        if not self._pages:
            for t in self.GUIDE_TABS:
                self._new_page(t)
        title = {"Sistema": "Impostazioni"}.get(title, title)
        if title not in self.GUIDE_TABS:
            title = "Giochi"
        return next(lay for t, _w, lay in self._pages if t == title)

    def _new_page(self, title: str):
        for t, _w, lay in self._pages:
            if t == title:
                return lay
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, self.px(10), 0, 0)
        lay.setSpacing(self.px(8))
        self.stack.addWidget(w)
        self._pages.append((title, w, lay))
        return lay

    def _switch_tab(self, step: int) -> bool:
        if not self.xbox or len(self._pages) < 2:
            return False
        i = self.stack.currentIndex() + step
        if not 0 <= i < len(self._pages):            # niente giro infinito: alle estremità ci si ferma
            sounds.play("edge")
            return True
        old = self.stack.currentIndex()
        self.stack.setCurrentIndex(i)
        self.blades.set_index(i)
        # le lame scivolano: quella nuova rientra sotto il pannello, quella lasciata ne esce dall'altro lato
        from PySide6.QtCore import QVariantAnimation
        start = getattr(self, "_blade_pos", float(old))
        anim = getattr(self, "_blade_anim", None)
        if anim is None:
            anim = self._blade_anim = QVariantAnimation(self, duration=theme.motion_ms(280))
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.valueChanged.connect(lambda v: (setattr(self, "_blade_pos", float(v)), self.update()))
        anim.stop()
        anim.setStartValue(float(start))
        anim.setEndValue(float(i))
        anim.start()
        self.update()
        items = [w for w in self._focusables() if self._pages[i][1].isAncestorOf(w)]
        if items:
            items[0].setFocus()
        else:
            self.setFocus()                           # niente da scegliere: le frecce restano alla guida
        self.scroll.verticalScrollBar().setValue(0)
        sounds.play("blade")
        return True

    def _section(self, text: str) -> QLabel:
        """Titolo di sezione: maiuscoletto spaziato, discreto."""
        sec = QLabel(text)
        f = _fpx(self.px(13), QFont.Bold)
        f.setCapitalization(QFont.AllUppercase)
        f.setLetterSpacing(QFont.AbsoluteSpacing, self.px(1.6))
        sec.setFont(f)
        sec.setStyleSheet(f"color: {theme.rgba(pal.TEXT, 120)}; padding: {self.px(6)}px {self.px(6)}px 0 {self.px(6)}px;")
        return sec

    def _capture_glass(self, screen):
        """Istantanea sfocata della striscia di schermo sotto il pannello (None se non disponibile)."""
        try:
            import winctl
            if winctl.d3d_fullscreen():
                return None                         # il gioco tiene lo schermo: l'istantanea sarebbe nera
            g = screen.geometry()
            w = min(g.width(), self.margin + self.bar_w + self.px(12))
            pm = screen.grabWindow(0, 0, 0, w, g.height())
            if pm.isNull():
                return None
            return _frost(pm, QSize(w, g.height()))
        except Exception as e:
            import log
            log.info("Menu laterale: vetro senza sfocatura (%s)", e)
            return None

    def _button(self, text, icon_name, slot, primary=False, small=False, icon_w: int = 0,
                share: float = 1.0) -> Button:
        px = self.px
        size = px(17 if small else 19)
        # nomi lunghi (giochi, app): prima il testo si rimpicciolisce un poco, poi si accorcia con «…»;
        # mai tagliato a metà lettera dal bordo del pulsante
        import i18n
        full = i18n.tr(text)
        icon = icon_w or (px(22) if icon_name else 0)
        room = (self.bar_w - px(74)) * share - 2 * px(16) - (icon + px(10) if icon else px(4)) - px(12)
        fm = lambda s: QFontMetrics(_fpx(s, QFont.DemiBold))       # misura larga: mai sotto stima
        while size > px(14) and fm(size).horizontalAdvance("   " + full) > room:
            size -= 1
        shown = fm(size).elidedText(full, Qt.ElideRight, int(room - fm(size).horizontalAdvance("   ")))
        b = (NXERow if self.xbox else Button)(("  " if icon_name else "   ") + shown)
        if shown != full:
            b.setToolTip(full)
        if icon_name:
            b.setIcon(icons.icon(icon_name, pal.ACCENT_TEXT if primary and not self.xbox else pal.TEXT, px(22)))
            b.setIconSize(QSize(px(22), px(22)))
        b.setMinimumHeight(px(48 if small else 60))
        b.setCursor(Qt.PointingHandCursor)
        if primary:
            b.setObjectName("Primary")
        sel = "QPushButton#Primary" if primary else "QPushButton"
        bg = "" if primary else "background: transparent; border: 1px solid transparent;"
        # scelta: una pastiglia chiara con un bordo bianco netto (si vede da lontano, senza pesare)
        ring = theme.rgba(pal.TEXT, 230)
        focus = (f"border: {px(2)}px solid {ring};" if primary else
                 f"background: {theme.rgba(pal.TEXT, 26)}; border: {px(2)}px solid {pal.ACCENT if not theme.DARK else ring};")
        if self.xbox:
            # guida NXE: solo testo bianco, grande e tondo; la scelta è la barra verde lucida a due toni
            # le voci di sistema hanno l'icona e il testo più marcato; i giochi solo il nome
            b.setText(full)                          # la riga accorcia da sé, lasciando posto al valore
            b.bold = bool(icon_name)
            if icon_name:
                b.setIcon(icons.icon(icon_name, "#ffffff", px(24)))
                b.setIconSize(QSize(px(24), px(24)))
            else:
                b.setIcon(QIcon())
            b.setMinimumHeight(px(44))
            b.setMaximumHeight(px(44))
            b.setStyleSheet(
                f"{sel} {{ text-align: left; font-size: {px(24)}px; border-radius: {px(theme.SHAPE_K and 3)}px; padding: 0 {px(12)}px;"
                f" font-weight: {theme.css_weight(600 if icon_name else 400)};"
                f" font-family: '{theme.nxe_family()}';"
                f" background: transparent; border: 1px solid transparent; color: #f3f5f7; }}"
                f"{sel}:hover {{ background: rgba(255, 255, 255, 16); }}"
                f"{sel}:focus {{ color: #ffffff; border: 1px solid #2f6e0c;"
                " background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #6fbf2c, stop:1 #4f9f16); }")
            b.clicked.connect(slot)
            self.buttons.append(b)
            return b
        b.setStyleSheet(
            f"{sel} {{ text-align: left; font-size: {size}px; border-radius: {px(14)}px;"
            f" padding: 0 {px(16)}px; {bg} }}"
            f"{sel}:hover {{ background: {theme.rgba(pal.TEXT, 18) if not primary else pal.ACCENT_HOVER}; }}"
            f"{sel}:focus {{ {focus} }}")
        b.clicked.connect(slot)
        self.buttons.append(b)
        return b

    def _play_pause(self):
        """Play/pausa; se non è stato scelto niente parte il mix consigliato (o tutta la libreria)."""
        pl = self.player
        if pl.index < 0 and not pl.queue and not pl.library:
            if not pl.scanning:                       # libreria non ancora letta: si legge e poi parte da sola
                pl.load_folder(self.ctl.music_folder())
            pl._autoplay = True
            self.track.setText("Lettura della libreria musicale…")
            return
        if pl.index < 0 and not pl.queue and pl.library:
            rec = pl.recommendation()
            pl.play_queue(list(rec.tracks) if rec is not None and rec.tracks else list(pl.library), 0)
        else:
            pl.toggle()

    def _music_changed(self, *_):
        pl = self.player
        if pl is None:
            return
        st = pl.status()
        if st:
            title, artist = st[0], st[1]
            self.track.setText(title + (f"  ·  {artist}" if artist else ""))
        else:
            self.track.setText("Nessun brano: premi play per la tua musica")
        self.track.setStyleSheet(f"color: {pal.TEXT if st else pal.MUTED};")
        self.play_music_btn.setIcon(icons.icon("pause" if pl.playing else "play", pal.TEXT, self.px(22)))
        has = bool(st) or pl.current() is not None
        if self.music_box.isHidden() == has:
            if not has and self.music_box.isAncestorOf(self.focusWidget()):
                self.resume_btn.setFocus()          # la sezione sparisce: il cursore torna in cima
            self.music_box.setVisible(has)

    def _fps_text(self) -> str:
        fps = getattr(self.ctl, "fps", None)
        on = self.ctl.settings.fps_overlay
        via = on and fps is not None and fps.rtss.active
        return "Contatore FPS: " + ("attivo (RivaTuner)" if via else "attivo" if on else "spento")

    def _fix_fso(self, exe: str):
        """Riaccende le ottimizzazioni a schermo intero del gioco (vale dal prossimo avvio)."""
        import winctl
        ok = winctl.enable_fso(exe)
        sounds.play("enter" if ok else "error")
        self.fso_btn.setText("  " + ("Fatto: dal prossimo avvio" if ok else "Serve Qube come amministratore"))
        self.fso_btn.setEnabled(not ok)

    def _play_random(self, album, i: int):
        self.player.play_queue(list(album.tracks), i)
        sounds.play("enter")
        self._music_changed()

    def _fps_right(self):
        """Guida NXE: «Contatore FPS» a sinistra, lo stato a destra."""
        if self.xbox and hasattr(self, "fps_btn"):
            text = self._fps_text()
            self.fps_btn.setText("  Contatore FPS")
            self.fps_btn.right_text = text.split(": ", 1)[-1]
            self.fps_btn.right_icon = "bolt"
            self.fps_btn.update()

    def _toggle_fps(self):
        """Mostra o nasconde il contatore FPS: compare sopra il gioco quando si riprende a giocare."""
        sounds.play("enter")
        self.ctl.set_fps_overlay(not self.ctl.settings.fps_overlay)
        self.fps_btn.setText("  " + self._fps_text())
        self._fps_right()

    def _tick(self):
        for w in (getattr(self, "music_volume", None), getattr(self, "win_volume", None)):
            if w is not None and not w.hasFocus():
                w.refresh()                       # cambiato da fuori (tastiera, Windows, altre app)
        self.clock.setText(QTime.currentTime().toString("HH:mm"))

    def _update_state(self):
        s = self.session
        if s is None:
            self.state.setText("App della TV aperta · puoi tornarci o chiuderla" if self.tv_front else
                               "Nessun gioco in corso · scegline uno o torna alla home")
            self.state.setVisible(not self.xbox)       # NXE: niente frase, solo le voci
            return
        if s.suspended:
            txt = "In pausa"
        elif s.running:
            txt = "In esecuzione"
        else:
            txt = "Chiuso"
        self.state.setText(f"{txt}   ·   {relative_time(s.game.last_played)}")

    def _paint_thumbs(self, *_):
        """Copertine senza aspettare il disco: quelle non ancora pronte arrivano da un thread."""
        if self._closing:
            return
        dpr = self.devicePixelRatioF()
        left = []
        for w, g, cw, ch, rad in self._thumbs:
            pm, ok = covers.render_tile(g, cw, ch, dpr, wait=False)
            pm = covers.rounded(pm, rad)
            if isinstance(w, QLabel):
                w.setPixmap(pm)
            else:
                w.setIcon(pm)
            if not ok and covers.tile_pending(g):
                left.append((w, g, cw, ch, rad))
        self._thumbs = left

    # --- azioni con conferma
    def _ask_close(self):
        self.confirm.ask("Chiudere il gioco?", f"«{self.session.game.name}» verrà chiuso subito: "
                         "i progressi non salvati andranno persi.", "Chiudi gioco", self.ctl.overlay_close_game)

    def _ask_switch(self, game):
        self.confirm.ask(f"Avviare «{game.name}»?",
                         f"Prima verrà chiuso «{self.session.game.name}»: i progressi non salvati andranno persi.",
                         "Chiudi e avvia", lambda: self.ctl.overlay_switch_game(game), icon="play")

    # --- finestra
    def _panel_rect(self):
        """Posizione del pannello: in alto a sinistra, staccato dai bordi, alto quanto serve (al massimo
        lo schermo meno i margini; oltre, il contenuto scorre)."""
        m = self.margin
        if self.xbox:                       # guida Xbox: al centro dello schermo, misura fissa
            w = self.bar_w
            h = min(self.height() - 2 * m, self.px(NXE_H))
            return (self.width() - w) // 2, (self.height() - h) // 2 + self.px(10), w, h
        want = self.sidebar.layout().sizeHint().height() + self.body.sizeHint().height() - \
            self.scroll.sizeHint().height() + self.px(10)
        h = max(self.px(360), min(self.height() - 2 * m, want))
        return m, m, self.bar_w, h

    def _float_in(self, v):
        """Entrata e uscita: il pannello scivola da sinistra mentre la finestra si dissolve. Si ridisegna
        solo la striscia del pannello (prima: tutto lo schermo a ogni fotogramma, con l'istantanea)."""
        x, y, w, h = self._panel_rect()
        v = max(0.0, min(1.0, float(v)))
        self._t = v
        if self.xbox:                       # la guida sale dal basso
            self.sidebar.setGeometry(x, int(y + self.px(48) * (1 - v)), w, h)
            hs = getattr(self, "hint_strip", None)
            if hs is not None:
                hs.center = True
                hs.setGeometry(x, int(y + h + self.px(10) + self.px(48) * (1 - v)), w, self.px(44))
                hs.raise_()
            self.update()
        else:
            self.sidebar.setGeometry(int(x - self.px(64) * (1 - v)), y, w, h)
        if _NATIVE_FADE:
            self.setWindowOpacity(v)
        else:
            self._dim = v
            self.update()

    def follow_screen(self, screen):
        """Se la risoluzione cambia (un gioco che lascia lo schermo intero esclusivo) il menu la segue."""
        def fit(g):
            if not self._closing and self.isVisible() and g != self.geometry():
                self.setGeometry(g)
        screen.geometryChanged.connect(fit)
        self.destroyed.connect(lambda *_: _safe_disconnect(screen.geometryChanged, fit))

    def _slide_done(self):
        if self._closing:
            self._really_close()

    def dismiss(self):
        """Chiusura animata (la finestra intanto non accetta più comandi)."""
        if self._closing:
            return
        self._closing = True
        self._front_timer.stop()
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        if not self.isVisible():
            self._really_close()
            return
        self._slide.stop()
        self._slide.setDuration(170)
        self._slide.setEasingCurve(QEasingCurve.InCubic)
        self._slide.setStartValue(self._t)
        self._slide.setEndValue(0.0)
        self._slide.start()

    def _really_close(self):
        self._closing = True
        QWidget.close(self)

    def _show_preview(self, w=None):
        """(Guida NXE: niente anteprima, come l'originale.)"""
        if True:
            return
        g = self._btn_game.get(w) or (self.session.game if self.session is not None else None)
        if g is None:
            self.preview.setPixmap(icons.pixmap("cube", size=self.px(150)))
            self.preview_cap.setText("Qube")
            return
        pm, ok = covers.render_tile(g, self.preview_w, self.preview_h, self.devicePixelRatioF(), wait=False)
        self.preview.setPixmap(covers.rounded(pm, self.px(12)))
        self.preview_cap.setText(g.name)
        if not ok:
            QTimer.singleShot(300, lambda: self._show_preview(self.focusWidget()))

    def _follow_focus(self, _old, new):
        """La voce selezionata resta sempre visibile: il pannello scorre da solo."""
        if isinstance(_old, VolumeRow) and _old.editing:
            _old.editing = False
            _old.update()
        self._show_preview(new)
        if new is not None and self.body.isAncestorOf(new):
            self.scroll.ensureWidgetVisible(new, 0, self.px(28))

    def showEvent(self, e):
        super().showEvent(e)
        from PySide6.QtWidgets import QApplication
        QApplication.instance().focusChanged.connect(self._follow_focus)
        self._float_in(0.0)
        self._slide.setDuration(300)
        self._slide.setEasingCurve(QEasingCurve.OutCubic)
        self._slide.setStartValue(0.0)
        self._slide.setEndValue(1.0)
        self._slide.start()
        self.resume_btn.setFocus()
        self._show_preview(self.resume_btn)
        sounds.play("guide")
        self._front_timer.start()

    def _stay_on_top(self):
        import os
        import winctl
        if not self.isVisible():
            return
        hwnd = int(self.winId())
        winctl.keep_topmost(hwnd)
        if not winctl.IS_WINDOWS:
            return
        fg = winctl.user32.GetForegroundWindow()
        if not fg or fg == hwnd or getattr(self, "_reclaiming", False):
            return
        # davanti c'è un'altra finestra: il gioco, un'app, ma anche qView stesso (stesso processo).
        # Il menu se la riprende, restando "sempre in primo piano" (non si aggancia a finestre congelate).
        if winctl._pid_of(fg) == os.getpid() and fg != int(self.ctl.big.winId() if self.ctl.big else 0) \
                and fg != int(self.ctl.main.winId() if getattr(self.ctl, "main", None) else 0):
            return                                      # un'altra finestra di Qube (es. una conferma): si lascia
        self._reclaiming = True
        try:
            winctl.bring_to_front(hwnd, topmost=True)
            self.raise_()
            self.activateWindow()
        finally:
            self._reclaiming = False

    def closeEvent(self, e):
        self._closing = True
        self._front_timer.stop()
        try:
            covers.events().changed.disconnect(self._paint_thumbs)
        except (RuntimeError, TypeError):
            pass
        try:
            from PySide6.QtWidgets import QApplication
            QApplication.instance().focusChanged.disconnect(self._follow_focus)
        except (RuntimeError, TypeError):
            pass
        super().closeEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._slide.state() != QVariantAnimation.Running:
            self.sidebar.setGeometry(*self._panel_rect())
        if self.confirm.isVisible():
            self.confirm.setGeometry(self.rect())

    def keyPressEvent(self, e):
        if self._closing:
            return
        k = e.key()
        if self.xbox and isinstance(self.focusWidget(), VolumeRow) and (
                k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) or
                (self.focusWidget().editing and k in (Qt.Key_Escape, Qt.Key_Backspace, Qt.Key_Up, Qt.Key_Down))):
            vr = self.focusWidget()                   # A: si regola il volume, A o B (o su/giù): si smette
            vr.editing = not vr.editing and k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space)
            vr.update()
            sounds.play("enter" if vr.editing else "back")
            if k in (Qt.Key_Up, Qt.Key_Down) and self._move_focus(k):
                sounds.play("move")
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.ctl.close_overlay(resume=self.in_game)
        elif k in (Qt.Key_Left, Qt.Key_Right) and isinstance(self.focusWidget(), VolumeRow) and (
                not self.xbox or self.focusWidget().editing):
            self.focusWidget().step(-1 if k == Qt.Key_Left else 1)
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E) and self.xbox:
            self._switch_tab(-1 if k in (Qt.Key_PageUp, Qt.Key_Q) else 1)        # LB / RB
        elif k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
            if self._move_focus(k):
                sounds.play("move")
            elif k in (Qt.Key_Left, Qt.Key_Right):
                self._switch_tab(-1 if k == Qt.Key_Left else 1)    # dal bordo si passa alla scheda vicina
        elif self.player is not None and k in (Qt.Key_MediaTogglePlayPause, Qt.Key_MediaPlay):
            sounds.play("toggle")
            self._play_pause()                        # X: play/pausa
        elif self.player is not None and k == Qt.Key_MediaPrevious:
            sounds.play("toggle")
            self.player.previous()                    # LT
        elif self.player is not None and k == Qt.Key_MediaNext:
            sounds.play("toggle")
            self.player.next()                        # RT
        else:
            super().keyPressEvent(e)

    def _focusables(self) -> list:
        out = [b for b in self.buttons if b.isVisible() and b.isEnabled()]
        out += [w for w in (getattr(self, "music_volume", None), getattr(self, "win_volume", None))
                if w is not None and w.isVisible()]
        return out

    def _move_focus(self, key) -> bool:
        """Come sullo schermo: su/giù passano alla riga sopra/sotto, sinistra/destra dentro la riga
        (i comandi della musica stanno su una riga sola)."""
        cur = self.focusWidget()
        items = self._focusables()
        if cur not in items:
            if items:
                items[0].setFocus()
                return True
            return False

        def center(w):
            c = w.mapTo(self.sidebar, QPoint(w.width() // 2, w.height() // 2))
            return c.x(), c.y()
        cx, cy = center(cur)
        tol = max(4, cur.height() // 2)
        best, best_d = None, None
        for w in items:
            if w is cur:
                continue
            x, y = center(w)
            same_row = abs(y - cy) < tol
            if key in (Qt.Key_Left, Qt.Key_Right):
                if not same_row or (x - cx) * (1 if key == Qt.Key_Right else -1) <= 0:
                    continue
                d = abs(x - cx)
            else:
                if same_row or (y - cy) * (1 if key == Qt.Key_Down else -1) <= 0:
                    continue
                d = abs(y - cy) * 10 + abs(x - cx)       # prima la riga più vicina, poi la colonna
            if best_d is None or d < best_d:
                best, best_d = w, d
        if best is None:
            return False
        best.setFocus()
        return True

    def _paint_blades(self, p: QPainter, a: float):
        """Guida NXE come sulla Xbox 360: il pannello aperto scuro (striscia a sinistra con l'anello del
        giocatore e il nome in verticale), dietro le lame bianche delle altre schede, che sporgono a destra e a
        sinistra con i bordi bombati e il nome in verticale; sopra l'immagine del giocatore e l'ora."""
        from PySide6.QtGui import QPainterPath
        px = self.px
        sr = QRectF(self.sidebar.geometry())
        p.setRenderHint(QPainter.Antialiasing)
        n = len(self._pages)
        cur = self.stack.currentIndex() if n else 0
        titles = [t for t, _w, _l in self._pages]
        step = px(NXE_BLADE)
        anim = getattr(self, "_blade_anim", None)
        pos = getattr(self, "_blade_pos", float(cur)) if anim is not None and anim.state() else float(cur)
        blades = sorted(((abs(idx - pos), idx) for idx in range(n) if 0.02 < abs(idx - pos) <= 3.2), reverse=True)
        placed = []
        for d, idx in blades:                         # prima le più lontane; durante il cambio scivolano
            side = 1 if idx > pos else -1             # a sinistra le schede prima, a destra quelle dopo
            h = sr.height() - px(16) * d              # un po' più basse del pannello, e sempre più verso l'esterno
            w = step + px(30)
            cx = (sr.right() + step * d - w + px(6)) if side > 0 else (sr.left() - step * d - px(6))
            placed.append((QRectF(cx, sr.center().y() - h / 2, w, h), idx, side, d))
        for i, (br, idx, side, d) in enumerate(placed):
            # la parte coperta dal pannello e dalle lame davanti non si disegna: dai bordi curvi e dalle zone
            # trasparenti non traspare la lama di sotto, si vede lo sfondo
            hidden = QPainterPath()
            hidden.setFillRule(Qt.WindingFill)
            hidden.addPath(self._concave(sr))         # fino al bordo curvo del pannello: nessuna fessura
            for br2, _i, _s, _d in placed[i + 1:]:
                hidden.addPath(self._concave(br2, 7.0))
            visible = QPainterPath()
            visible.addRect(QRectF(self.rect()))
            visible = visible.subtracted(hidden.simplified())
            p.save()
            p.setClipPath(visible)
            self._paint_blade(p, br, titles[idx], side, a, max(1, round(d)))
            p.restore()
        # ombra del pannello aperto
        import skin
        body = self._concave(sr)
        p.save()                                      # l'ombra solo fuori dal pannello: nei bordi curvi non fa
        out = QPainterPath()                          # una banda grigia, si vede lo sfondo com'è
        out.addRect(QRectF(self.rect()))
        p.setClipPath(out.subtracted(body))
        # ombra con la stessa forma del pannello (lati curvi): niente bordo dritto nei rientri
        p.setPen(Qt.NoPen)
        steps = 16
        for i in range(steps, 0, -1):
            grow = px(1.4) * i
            p.setBrush(QColor(0, 0, 0, int(9 * a)))
            p.drawPath(self._concave(sr.adjusted(-grow, -grow + px(6), grow, grow + px(6))))
        p.restore()
        g = QLinearGradient(sr.topLeft(), sr.bottomLeft())
        g.setColorAt(0, QColor(60, 70, 84, int(255 * a)))
        g.setColorAt(1, QColor(44, 52, 63, int(255 * a)))
        p.fillPath(body, g)
        # striscia scura a sinistra
        strip = QRectF(sr.x(), sr.y(), px(NXE_STRIP), sr.height())
        p.save()
        p.setClipPath(body)
        p.fillRect(strip, QColor(34, 40, 49, int(255 * a)))
        p.fillRect(QRectF(strip.right() - 1, strip.y(), 1, strip.height()), QColor(255, 255, 255, int(18 * a)))
        p.restore()
        # anello del giocatore (quattro spicchi, il primo acceso in verde)
        rc = QRectF(strip.center().x() - px(13), strip.y() + px(16), px(26), px(26))
        for q in range(4):
            p.setPen(QPen(QColor(98, 190, 40, int(255 * a)) if q == 0 else QColor(150, 158, 168, int(200 * a)),
                          px(4), Qt.SolidLine, Qt.FlatCap))
            p.drawArc(rc, (90 + 8 - q * 90) * 16, -74 * 16)
        # nome della lama aperta (sulla Home il nome del giocatore), in verticale
        name = titles[cur] if titles else ""
        p.save()
        p.translate(strip.center().x(), rc.bottom() + px(18))
        p.rotate(90)
        p.setFont(_fpx(px(21)))
        p.setPen(QColor(236, 240, 244, int(255 * a)))
        p.drawText(QRectF(0, -px(14), sr.height() - px(80), px(28)), Qt.AlignLeft | Qt.AlignVCenter, name.lower())
        p.restore()
        p.setPen(QPen(QColor(0, 0, 0, int(110 * a)), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(body)
        p.setPen(QPen(QColor(255, 255, 255, int(26 * a)), 1))
        p.drawPath(self._concave(sr.adjusted(1.5, 1.5, -1.5, -1.5)))
        # sopra il pannello: immagine del giocatore al centro e ora a destra
        av = QRectF(sr.center().x() - px(30), sr.y() - px(66), px(60), px(60))
        p.setPen(QPen(QColor(255, 255, 255, int(220 * a)), px(2)))
        ag = QLinearGradient(av.topLeft(), av.bottomLeft())
        ag.setColorAt(0, QColor(70, 80, 94, int(255 * a)))
        ag.setColorAt(1, QColor(30, 36, 44, int(255 * a)))
        p.setBrush(ag)
        p.drawRoundedRect(av, px(4), px(4))
        p.setOpacity(a)
        pic = self._profile_pixmap(int(av.width() * self.devicePixelRatioF()))
        if pic is not None:                          # immagine di Steam o scelta dall'utente
            from PySide6.QtGui import QPainterPath as _PP
            clip = _PP()
            clip.addRoundedRect(av.adjusted(1, 1, -1, -1), px(3), px(3))
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(av.adjusted(1, 1, -1, -1), pic, QRectF(pic.rect()))
            p.restore()
        else:
            logo = icons.pixmap("cube", size=int(px(36)))
            p.drawPixmap(QRectF(av.center().x() - px(18), av.center().y() - px(18), px(36), px(36)), logo,
                         QRectF(logo.rect()))
        p.setOpacity(1.0)
        p.setFont(_fpx(px(19)))
        p.setPen(QColor(255, 255, 255, int(235 * a)))
        p.drawText(QRectF(sr.right() - px(214), sr.y() - px(40), px(200), px(32)), Qt.AlignRight | Qt.AlignVCenter,
                   self.clock.text())
        # a destra, simmetrico a batteria e controller: il meteo accanto all'ora
        wd = getattr(getattr(self.ctl, "weather", None), "data", None)
        if wd and getattr(self.ctl.settings, "weather_enabled", True):
            import weather
            from PySide6.QtGui import QFontMetricsF
            fm = QFontMetricsF(_fpx(px(19)))
            right = sr.right() - px(14) - fm.horizontalAdvance(self.clock.text()) - px(18)
            temp = f"{wd['temp']}°"
            tw = fm.horizontalAdvance(temp)
            p.drawText(QRectF(right - tw, sr.y() - px(40), tw, px(32)), Qt.AlignRight | Qt.AlignVCenter | Qt.TextDontClip, temp)
            p.setOpacity(a)
            weather.paint_icon(p, QRectF(right - tw - px(34), sr.y() - px(39), px(30), px(30)), wd["icon"],
                               wd.get("day", True))
            p.setOpacity(1.0)
        # a sinistra, come sulla Xbox: senza fili la batteria e il controller; col cavo il controller e il cavo
        bx, by = sr.left() + px(14), sr.y() - px(33)   # stesso margine dell'ora a destra: simmetrico
        white = QColor(255, 255, 255, int(230 * a))
        if not hasattr(self, "_batt"):
            import gamepad
            self._batt = gamepad.battery()
        kind, level = self._batt if self._batt else ("", 0)
        pad = icons.pixmap("gamepad", "#ffffff", int(px(26)))
        p.setOpacity(a if self._batt else a * 0.45)
        if kind == "cavo":
            p.drawPixmap(QRectF(bx, by - px(4), px(26), px(26)), pad, QRectF(pad.rect()))
            self._paint_cable(p, QRectF(bx + px(36), by - px(3), px(24), px(24)), white)
        else:
            p.setPen(QPen(white, max(1.0, px(1.6))))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(bx, by, px(34), px(18)), px(2), px(2))
            p.fillRect(QRectF(bx + px(34), by + px(5), px(3), px(8)), white)
            bars = level if self._batt else 0
            for i in range(bars):
                p.fillRect(QRectF(bx + px(4) + i * px(10), by + px(4), px(7), px(10)),
                           QColor(230, 70, 50) if bars == 1 else white)
            p.drawPixmap(QRectF(bx + px(48), by - px(4), px(26), px(26)), pad, QRectF(pad.rect()))
        p.setOpacity(1.0)

    def _concave(self, r: QRectF, depth: float = 7.0):
        """Profilo del pannello NXE: angoli appena arrotondati e i lati sinistro e destro curvi verso
        l'interno, come le finestre della Xbox 360."""
        from PySide6.QtGui import QPainterPath
        c = self.px(6)                                # raggio degli angoli
        b = self.px(depth)                            # quanto rientrano i lati a metà altezza
        path = QPainterPath()
        path.moveTo(r.left() + c, r.top())
        path.lineTo(r.right() - c, r.top())
        path.quadTo(r.right(), r.top(), r.right(), r.top() + c)
        path.quadTo(r.right() - 2 * b, r.center().y(), r.right(), r.bottom() - c)
        path.quadTo(r.right(), r.bottom(), r.right() - c, r.bottom())
        path.lineTo(r.left() + c, r.bottom())
        path.quadTo(r.left(), r.bottom(), r.left(), r.bottom() - c)
        path.quadTo(r.left() + 2 * b, r.center().y(), r.left(), r.top() + c)
        path.quadTo(r.left(), r.top(), r.left() + c, r.top())
        path.closeSubpath()
        return path

    def _paint_cable(self, p: QPainter, r: QRectF, color: QColor):
        """Iconcina del cavo USB: spina con i due contatti e il filo che scende ricurvo."""
        from PySide6.QtGui import QPainterPath
        k = r.width() / 24
        p.save()
        p.translate(r.topLeft())
        p.setPen(QPen(color, 1.8 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(7 * k, 2 * k, 10 * k, 9 * k), 1.5 * k, 1.5 * k)
        p.drawLine(QPointF(10 * k, 2 * k), QPointF(10 * k, 0))
        p.drawLine(QPointF(14 * k, 2 * k), QPointF(14 * k, 0))
        path = QPainterPath()
        path.moveTo(12 * k, 11 * k)
        path.cubicTo(12 * k, 18 * k, 4 * k, 15 * k, 5 * k, 22 * k)
        p.drawPath(path)
        p.restore()

    def _profile_pixmap(self, size: int):
        """Immagine del giocatore: quella scelta nelle impostazioni, o quella dell'account Steam attivo
        (dalla cache di Steam), altrimenti None (il cubo di Qube). Letta una volta per apertura."""
        if hasattr(self, "_pic"):
            return self._pic
        self._pic = None
        choice = getattr(self.ctl.settings, "profile_picture", "steam") or "steam"
        path = ""
        try:
            if choice == "steam":
                import steamaccounts
                acc = steamaccounts.current()
                av = steamaccounts.avatar(acc) if acc is not None else None
                path = str(av) if av else ""
            elif choice != "qube":
                path = choice
        except Exception as e:                       # noqa: BLE001
            import log
            log.info("Guida: immagine del giocatore non letta: %s", e)
        if path:
            pm = QPixmap(path)
            if not pm.isNull():
                side = min(pm.width(), pm.height())
                pm = pm.copy((pm.width() - side) // 2, (pm.height() - side) // 2, side, side)
                self._pic = pm.scaled(size, size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        return self._pic

    def _paint_blade(self, p: QPainter, br: QRectF, title: str, side: int, a: float, d: int = 1):
        """Una lama bianca dietro il pannello, con la stessa forma del pannello, ombreggiata come un cilindro."""
        from PySide6.QtGui import QPainterPath
        px = self.px
        # stessa linea del pannello (lati curvi verso l'interno, come la 360 Slim): niente bombature
        path = self._concave(br, 7.0)                 # tutte con la curva del pannello: bordi paralleli
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, int(34 * a)))
        p.drawPath(path.translated(side * px(2), 0))
        # l'ombreggiatura a cilindro sulla parte che sporge (quella sotto il pannello non si vede)
        vis_l = br.right() - px(NXE_BLADE) - px(8) if side > 0 else br.left()
        vis_r = br.right() if side > 0 else br.left() + px(NXE_BLADE) + px(8)
        g = QLinearGradient(QPointF(vis_l, br.top()), QPointF(vis_r, br.top()))
        g.setColorAt(0.0, QColor(196, 200, 205, int(255 * a)))
        g.setColorAt(0.28, QColor(250, 251, 252, int(255 * a)))
        g.setColorAt(0.62, QColor(240, 242, 244, int(255 * a)))
        g.setColorAt(1.0, QColor(186, 191, 197, int(255 * a)))
        p.setBrush(g)
        p.setPen(QPen(QColor(120, 126, 134, int(160 * a)), 1))
        p.drawPath(path)
        # nome in verticale, dall'alto, sulla parte che sporge
        if side > 0:                                 # a destra si legge dall'alto, a sinistra dal basso
            p.translate(br.right() - px(NXE_BLADE) / 2, br.top() + px(34))
            p.rotate(90)
        else:
            p.translate(br.left() + px(NXE_BLADE) / 2, br.bottom() - px(34))
            p.rotate(-90)
        p.setFont(_fpx(px(19)))
        p.setPen(QColor(62, 68, 76, int(240 * a)))
        p.drawText(QRectF(0, -px(14), br.height() - px(60), px(28)), Qt.AlignLeft | Qt.AlignVCenter, title)
        p.restore()

    def mousePressEvent(self, e):
        if self._closing:
            return
        if not self.sidebar.geometry().contains(e.position().toPoint()):   # clic fuori: chiude (e torna al gioco)
            self.ctl.close_overlay(resume=self.in_game)

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        a = self._dim
        # velo scuro più forte a sinistra (dietro il pannello), quasi niente a destra: si vede il gioco
        g = QLinearGradient(0, 0, r.width(), 0)
        g.setColorAt(0.0, QColor(0, 0, 0, int((140 if self.xbox else 175) * a)))
        g.setColorAt(0.5, QColor(0, 0, 0, int((140 if self.xbox else 105) * a)))
        g.setColorAt(1.0, QColor(0, 0, 0, int((140 if self.xbox else 70) * a)))
        p.fillRect(e.rect(), g)
        if self.xbox and self.sidebar.isVisible():
            self._paint_blades(p, a)
            return
        # ombra morbida sotto il pannello, poi il vetro (sfocatura + grana + riflesso) dentro il suo profilo
        if self.sidebar.isVisible():
            from PySide6.QtGui import QPainterPath
            sr0 = QRectF(self.sidebar.geometry())
            clip = QPainterPath()
            clip.addRoundedRect(sr0, self.radius, self.radius)
            sr = QRectF(self.sidebar.geometry())
            p.setRenderHint(QPainter.Antialiasing)
            import skin
            p.setOpacity(a)
            skin.drop_shadow(p, sr, self.radius, self.px(24), self.px(8), 150)
            p.setOpacity(1.0)
            p.save()
            p.setClipPath(clip)
            if self._glass is not None:
                # il vetro resta fermo rispetto allo schermo (come un vetro vero) mentre il pannello scivola
                p.setOpacity(a)
                p.drawPixmap(QRectF(0, 0, self._glass.width() / self._glass.devicePixelRatio(),
                                    self._glass.height() / self._glass.devicePixelRatio()), self._glass,
                             QRectF(self._glass.rect()))
                p.setOpacity(1.0)
            p.drawTiledPixmap(sr0, self._grain)
            shine = QLinearGradient(sr0.topLeft(), sr0.bottomLeft())
            shine.setColorAt(0.0, QColor(255, 255, 255, 22))
            shine.setColorAt(0.25, QColor(255, 255, 255, 4))
            shine.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillRect(sr0, shine)
            p.restore()
