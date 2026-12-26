"""Giro guidato della dashboard alla fine della prima configurazione (come il tutorial della Xbox 360).
Un pannello in basso, un passo alla volta: i passi pratici aspettano che tu faccia davvero la cosa
(cambiare scheda, aprire la guida…), quelli informativi vanno avanti con A.
Tenendo premuti View e Start (o Esc sulla tastiera) per 3 secondi si salta tutto.
Il giro cambia a seconda della dashboard: a schede (LB/RB), Metro, o a canali (NXE, su e giù)."""

import math
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

import brand
import icons
import sounds
import theme

SKIP_HOLD = 3.0
ARROWS = (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down)
SHOULDERS = (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E)   # LB / RB
BACK, START = 0x0020, 0x0010

STYLE_NAMES = {"metro": "Riquadri", "nxe": "Canali", "editoriale": "Rivista", "retro": "Retro", "minimal": "Minimal",
               "console": "Console"}


def _ease(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def steps_for(style: str, channels: bool) -> list[dict]:
    """I passi del giro. kind: info (A per andare avanti) · tab · home · arrows · ends · ch · chhome · guide."""
    first = {"keys": ("cube",), "kind": "info", "title": "Questa è la dashboard {}",
             "arg": STYLE_NAMES.get(style, "Qube"),
             "text": "Ti faccio vedere come muoverti: fai quello che ti chiedo e andiamo avanti insieme."}
    guide = {"keys": ("Guide",), "kind": "guide", "title": "Apri la guida",
             "text": "Premi il tasto Guide: si apre la Guida, da qualsiasi schermata e anche mentre giochi. "
                     "Poi chiudila con B."}
    last = {"keys": ("cube",), "kind": "info", "title": "Tutto pronto",
            "text": "Tema, dashboard, controller e schermo si cambiano nelle impostazioni. Buon divertimento!"}
    if channels:                 # NXE: canali uno sopra l'altro
        mid = [
            {"keys": ("D:down",), "kind": "ch", "title": "Scendi di un canale",
             "text": "Qui i canali sono uno sopra l'altro: premi giù (o muovi lo stick) per passare al prossimo."},
            {"keys": ("D:left,right",), "kind": "arrows", "title": "Scorri le schede del canale",
             "text": "Con sinistra e destra scorri le schede di questo canale. Provalo."},
            {"keys": ("LB", "RB"), "kind": "ends", "title": "Salta all'inizio o alla fine",
             "text": "RB ti porta all'ultima scheda del canale, LB alla prima. Provane uno."},
            {"keys": ("B",), "kind": "chhome", "title": "Torna al canale principale",
             "text": "Premi B (o su) per tornare in cima, al canale principale."},
        ]
    elif style == "metro":       # Metro: schede in fila, tessere grandi
        mid = [
            {"keys": ("RB",), "kind": "tab", "title": "Passa alla scheda dopo",
             "text": "Nella vista a riquadri le schede sono in fila: premi RB per andare a destra, LB per tornare a sinistra."},
            {"keys": ("D:left,right",), "kind": "arrows", "title": "Muoviti tra le tessere",
             "text": "Usa le frecce o lo stick per spostarti tra le tessere della scheda."},
            {"keys": ("LB",), "kind": "home", "title": "Torna alla home",
             "text": "Premi LB finché non torni alla scheda home."},
        ]
    else:                        # a schede: Console, Rivista, Retro, Minimal
        rivista = style == "editoriale"
        mid = [
            {"keys": ("LB", "RB"), "kind": "tab", "title": "Cambia sezione" if rivista else "Cambia scheda",
             "text": ("Con LB e RB sfogli le sezioni, come le pagine di una rivista. Provane una." if rivista else
                      "Con LB e RB passi da una scheda all'altra: home, libreria, musica e le altre. Provane una.")},
            {"keys": ("D:left,right",), "kind": "arrows", "title": "Muoviti tra i riquadri",
             "text": "Usa le frecce o lo stick per spostarti tra i riquadri."},
            {"keys": ("LB", "RB"), "kind": "home", "title": "Torna alla home",
             "text": "Ora torna alla home con LB o RB."},
        ]
    return [first] + mid + [guide, last]


class _Filter(QObject):
    """Vede i tasti diretti alla dashboard: conta frecce, misura Esc tenuto, e prende A nei passi informativi."""

    def __init__(self, tut):
        super().__init__(tut)
        self.tut = tut

    def eventFilter(self, obj, e):
        t = e.type()
        if t in (QEvent.KeyPress, QEvent.KeyRelease) and isinstance(obj, QWidget):
            try:
                if obj.window() is not self.tut.big.window():
                    return False
            except RuntimeError:
                return False
            return self.tut._key(e, t == QEvent.KeyPress)
        return False


class Tutorial(QWidget):
    closed = Signal()

    def __init__(self, big: QWidget):
        super().__init__(big)
        self.big = big
        self.ctl = getattr(big, "ctl", None)
        self.dash = getattr(big, "dash", None)
        self.channels = getattr(self.dash, "nxe", None) is not None
        self.steps = steps_for(theme.STYLE, self.channels)
        self.step = 0
        self._t0 = self._ts = 0.0
        self._out = 0.0
        self._done_at = 0.0           # passo fatto: un attimo di «✓» prima del prossimo
        self._tabs = 0
        self._arrows = 0
        self._shoulders = 0
        self._guide_seen = False
        self._skip_from = 0.0
        self._esc_from = 0.0
        self._last_ev = None
        self.setFocusPolicy(Qt.NoFocus)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)   # la dashboard sotto resta usabile
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self._filter = _Filter(self)
        if self.dash is not None and hasattr(self.dash, "tabChanged"):
            self.dash.tabChanged.connect(self._tab_changed)

    def px(self, n: float) -> float:
        return n * min(self.width() / 1920, self.height() / 1080)

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._t0 = time.monotonic()
        self._timer.start()
        QApplication.instance().installEventFilter(self._filter)
        sounds.play("enter")
        hints = getattr(self.big, "hints", None)
        if hints is not None:
            hints.hide()                  # i comandi del giro sono nel pannello
        self._begin_step()

    @property
    def active(self) -> bool:
        return not self._out

    def skip_held(self) -> bool:
        """View tenuto: Start non apre il menu (si sta saltando il giro)."""
        return bool(self._buttons() & BACK)

    # ------------------------------------------------------------------ logica
    def _buttons(self) -> int:
        try:
            import gamepad
            cur = gamepad.CURRENT
            raw = getattr(cur, "raw", None) if cur is not None else None
            return int(raw[0]) if raw else 0
        except Exception:                 # noqa: BLE001
            return 0

    def _cur(self) -> dict:
        return self.steps[self.step]

    def _begin_step(self):
        self._ts = time.monotonic()
        self._done_at = 0.0
        self._tabs = self._arrows = self._shoulders = 0
        self._guide_seen = False

    def _tab_changed(self, *_):
        if self.active:
            self._tabs += 1

    def _home_index(self):
        try:
            import bigpicture
            return bigpicture.HOME
        except Exception:                 # noqa: BLE001
            return 0

    def _key(self, e, press: bool) -> bool:
        """True = tasto consumato (non arriva alla dashboard)."""
        if not self.active:
            return False
        k = e.key()
        ev = (e.type(), k, e.timestamp(), e.isAutoRepeat())
        dup = ev == self._last_ev           # lo stesso tasto risale dal figlio al genitore
        self._last_ev = ev
        if k == Qt.Key_Escape and not e.isAutoRepeat() and not dup:
            self._esc_from = time.monotonic() if press else 0.0     # tastiera: Esc tenuto 3 s salta
        if k == Qt.Key_Menu and self._buttons() & START:
            return True                     # View con Start: si sta saltando, niente menu del riquadro
        if press and k in ARROWS and not dup:
            self._arrows += 1
        if press and k in SHOULDERS and not dup:
            self._shoulders += 1
        if self._cur()["kind"] == "info" and k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if press and not e.isAutoRepeat() and not self._done_at:
                self._complete()
            return True                     # A va al giro, non al riquadro sotto
        return False

    def _check(self) -> bool:
        kind = self._cur()["kind"]
        nxe = getattr(self.dash, "nxe", None)
        tab = getattr(self.dash, "tab", None)
        if kind == "tab":
            return self._tabs > 0
        if kind == "home":
            return tab == self._home_index()        # già sulla home: passo fatto subito
        if kind == "arrows":
            return self._arrows >= 2
        if kind == "ends":
            return self._shoulders > 0
        if kind == "ch":
            return nxe is not None and nxe.ch != nxe.home
        if kind == "chhome":
            return nxe is not None and nxe.ch == nxe.home
        if kind == "guide":
            opened = self.ctl is not None and getattr(self.ctl, "overlay", None) is not None
            if opened:
                self._guide_seen = True
            return self._guide_seen and not opened
        return False

    def _complete(self):
        self._done_at = time.monotonic()
        sounds.play("enter" if self.step + 1 >= len(self.steps) else "move")

    def _tick(self):
        now = time.monotonic()
        if self._out:
            if now - self._out > 0.35:
                self._finish()
            else:
                self.update()
            return
        held = (self._buttons() & (BACK | START)) == (BACK | START) or \
            (self._esc_from and now - self._esc_from > 0.3)
        if held:
            if not self._skip_from:
                self._skip_from = now
            elif now - self._skip_from >= SKIP_HOLD:
                self._skip()
                return
        else:
            self._skip_from = 0.0
        if not self._done_at and self._cur()["kind"] != "info" and now - self._ts > 0.5 and self._check():
            self._complete()
        if self._done_at and now - self._done_at > (0.25 if self._cur()["kind"] == "info" else 0.9):
            if self.step + 1 >= len(self.steps):
                self._close()
            else:
                self.step += 1
                self._begin_step()
        self.raise_()
        self.update()

    def _skip(self):
        sounds.play("back")
        if self.ctl is not None and getattr(self.ctl, "overlay", None) is not None:
            try:
                self.ctl.close_overlay(resume=False)    # Start ha aperto il menu mentre lo tenevi
            except Exception:                 # noqa: BLE001
                pass
        self._out = time.monotonic()

    def _close(self):
        if not self._out:
            self._out = time.monotonic()

    def _finish(self):
        self._timer.stop()
        QApplication.instance().removeEventFilter(self._filter)
        self.hide()
        hints = getattr(self.big, "hints", None)
        if hints is not None:
            hints.show()
        self.closed.emit()
        self.deleteLater()

    # ------------------------------------------------------------------ disegno
    def paintEvent(self, e):
        import i18n
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        px = self.px
        now = time.monotonic()
        a = _ease((now - self._t0) / 0.45)
        if self._out:
            a *= 1 - _ease((now - self._out) / 0.35)
        sh = QLinearGradient(0, h - px(420), 0, h)          # solo un'ombra in basso: la dashboard resta in vista
        sh.setColorAt(0, QColor(0, 0, 0, 0))
        sh.setColorAt(1, QColor(0, 0, 0, int(150 * a)))
        p.fillRect(QRectF(0, h - px(420), w, px(420)), sh)
        acc = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
        pw, ph = min(w - px(160), px(1120)), px(250)
        r = QRectF((w - pw) / 2, h - ph - px(40) + px(60) * (1 - a), pw, ph)
        p.setOpacity(a)
        path = QPainterPath()
        path.addRoundedRect(r, px(14), px(14))
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(theme.SURFACE_3))       # pannello nei colori del tema (scuro sui temi scuri)
        g.setColorAt(1, QColor(theme.SURFACE_2))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(theme.BORDER), max(1.0, px(1.5))))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        band = QRectF(r.x(), r.y(), r.width(), px(48))
        p.save()
        p.setClipPath(path)
        bg = QLinearGradient(band.topLeft(), band.bottomLeft())
        bg.setColorAt(0, acc.lighter(125))
        bg.setColorAt(1, acc)
        p.fillRect(band, bg)
        p.restore()
        st = self._cur()
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(9, int(px(21))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(band.adjusted(px(26), 0, -px(26), 0), Qt.AlignLeft | Qt.AlignVCenter, i18n.tr("Guida rapida"))
        p.drawText(band.adjusted(px(26), 0, -px(26), 0), Qt.AlignRight | Qt.AlignVCenter,
                   f"{self.step + 1} / {len(self.steps)}")
        sa = _ease((now - self._ts) / 0.35)
        dx = px(40) * (1 - sa)
        body = QRectF(r.x() + px(26), band.bottom() + px(16), r.width() - px(52), r.height() - band.height() - px(66))
        p.setOpacity(a * sa)
        ib = QRectF(body.x() + dx, body.y(), px(190), body.height())
        if self._done_at:
            self._paint_check(p, ib, acc, now)
        else:
            self._paint_keys(p, ib, st["keys"], acc, now)
        tb = QRectF(ib.right() + px(26) + dx, body.y(), body.right() - ib.right() - px(26), body.height())
        ft = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        ft.setPixelSize(max(12, int(px(34))))
        ft.setWeight(QFont.Bold)
        p.setFont(ft)
        p.setPen(QColor(theme.TEXT))
        title = i18n.tr(st["title"])
        if "arg" in st:
            title = title.replace("{}", st["arg"])
        p.drawText(QRectF(tb.x(), tb.y(), tb.width(), px(46)), Qt.AlignLeft | Qt.AlignVCenter, icons.pad_text(title))
        fb = QFont(theme.FONT_FAMILY)
        fb.setPixelSize(max(9, int(px(22))))
        p.setFont(fb)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(tb.x(), tb.y() + px(52), tb.width(), tb.height() - px(52)),
                   Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, icons.pad_text(i18n.tr(st["text"])))
        p.setOpacity(a)
        fy = r.bottom() - px(40)
        for i in range(len(self.steps)):
            c = QColor(acc) if i <= self.step else QColor(theme.MUTED)
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            d = px(11) if i == self.step else px(8)
            p.drawEllipse(QRectF(r.x() + px(32) + i * px(22) - d / 2 + px(5), fy - d / 2 + px(10), d, d))
        fh = QFont(theme.FONT_FAMILY)
        fh.setPixelSize(max(9, int(px(19))))
        fh.setWeight(QFont.DemiBold)
        p.setFont(fh)
        fm = p.fontMetrics()
        x = r.right() - px(26)
        if st["kind"] == "info" and not self._done_at:
            label = i18n.tr("Fine") if self.step + 1 == len(self.steps) else i18n.tr("Avanti")
            tw = fm.horizontalAdvance(label)
            x -= tw
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(x, fy - px(6), tw + 2, px(32)), Qt.AlignLeft | Qt.AlignVCenter, label)
            x -= px(36)
            icons.paint_button(p, QRectF(x, fy - px(4), px(28), px(28)), "A")
            x -= px(30)
        label = i18n.tr("Tieni premuti 3 secondi per saltare")
        tw = fm.horizontalAdvance(label)
        x -= tw
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(x, fy - px(6), tw + 2, px(32)), Qt.AlignLeft | Qt.AlignVCenter, label)
        if self._skip_from:                              # la barra si riempie mentre li tieni
            frac = min(1.0, (now - self._skip_from) / SKIP_HOLD)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SURFACE_3).lighter(130))
            p.drawRoundedRect(QRectF(x, fy + px(26), tw, px(5)), px(2.5), px(2.5))
            p.setBrush(acc)
            p.drawRoundedRect(QRectF(x, fy + px(26), tw * frac, px(5)), px(2.5), px(2.5))
        for key in (("B",) if icons.KEYBOARD else ("Start", "View")):     # tastiera: Esc
            if icons.PAD == "playstation" and not icons.KEYBOARD:       # pillole uguali: col nome accanto
                name = icons.button_name(key)
                nw = fm.horizontalAdvance(name)
                x -= px(14) + nw
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(x, fy - px(6), nw + 2, px(32)), Qt.AlignLeft | Qt.AlignVCenter, name)
                x += px(14) - px(4)
            x -= px(10) + px(30)
            icons.paint_button(p, QRectF(x, fy - px(4), px(30), px(30)), key, ink=QColor(theme.TEXT))
        p.setOpacity(1.0)

    def _paint_check(self, p, r: QRectF, acc: QColor, now: float):
        k = _ease((now - self._done_at) / 0.3)
        c = r.center()
        s = self.px(96) * (0.7 + 0.3 * k)
        p.setPen(Qt.NoPen)
        p.setBrush(acc)
        p.drawEllipse(QRectF(c.x() - s / 2, c.y() - s / 2, s, s))
        p.setPen(QPen(QColor(255, 255, 255), s * 0.09, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        q = s / 96
        path = QPainterPath(QPointF(c.x() - 22 * q, c.y() + 2 * q))
        path.lineTo(QPointF(c.x() - 6 * q, c.y() + 18 * q))
        path.lineTo(QPointF(c.x() + 24 * q, c.y() - 16 * q))
        p.drawPath(path)

    def _paint_keys(self, p, r: QRectF, keys: tuple, acc: QColor, now: float):
        px = self.px
        c = r.center()
        if keys == ("cube",):
            s = px(110)
            pm = brand.cube_pixmap(int(s)) if hasattr(brand, "cube_pixmap") else None
            if pm is None or pm.isNull():
                pm = icons.pixmap("cube", acc.name(), int(s))
            p.drawPixmap(QRectF(c.x() - s / 2, c.y() - s / 2, s, s).toRect(), pm)
            return
        n = len(keys)
        s = px(80) if n == 1 else px(66)
        gap = px(16)
        x = c.x() - (n * s + (n - 1) * gap) / 2
        for i, k in enumerate(keys):
            pulse = 1 + 0.06 * max(0.0, math.sin((now * 3.2) - i * 1.4))   # «premimi»
            ss = s * pulse
            rr = QRectF(x + i * (s + gap) + (s - ss) / 2, c.y() - ss / 2, ss, ss)
            icons.paint_button(p, rr, k, ink=QColor(theme.TEXT))
