"""Schermata di benvenuto di qView (al posto del vecchio video di avvio).

Tre tempi, sempre uguali:
  1. benvenuto, esattamente WELCOME_MS (7 s): il logo di Qube con «qube™» a fianco, «Benvenuto <nome>» (il nome
     scelto nella prima configurazione, Impostazioni › Profilo) e il saluto dell'ora, sullo sfondo dello stile in
     uso, con i suoi colori e i suoi caratteri; parte il suono d'avvio (`boot`);
  2. caricamento velocissimo: una rotellina che fa esattamente tre quarti di giro (SPIN_MS);
  3. compare la dashboard (le tessere entrano) con il suono `home`, mentre il velo sfuma (REVEAL_MS).
Tutto è disegnato dal vivo a ogni fotogramma (niente video né immagini pronte). I tempi si misurano
sull'orologio, non sui fotogrammi: un rallentamento non allunga il benvenuto.
Non si salta: dura sempre 7 secondi.
"""
import math
import time
from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

import log
import sounds
import theme

WELCOME_MS = 7000        # schermata di benvenuto: esattamente 7 secondi
SPIN_MS = 620            # caricamento: tre quarti di giro della rotellina
SPIN_TURN = 270.0        # gradi
REVEAL_MS = 520          # dissolvenza verso la dashboard

DAYS = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
MONTHS = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre",
          "ottobre", "novembre", "dicembre")


def _ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _ease_in_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def _span(t: float, start: float, dur: float) -> float:
    """Avanzamento 0..1 di un'animazione che parte a `start` ms e dura `dur` ms."""
    return min(1.0, max(0.0, (t - start) / dur))


def greeting(now: datetime | None = None) -> str:
    now = now or datetime.now()
    h = now.hour
    if 5 <= h < 13:
        hello = "Buongiorno"
    elif 13 <= h < 18:
        hello = "Buon pomeriggio"
    elif h >= 18:
        hello = "Buonasera"
    else:
        hello = "Buonanotte"
    return f"{hello}  ·  {DAYS[now.weekday()]} {now.day} {MONTHS[now.month - 1]}"


class WelcomeIntro(QWidget):
    """Copre tutta la finestra di qView: benvenuto (7 s), rotellina (¾ di giro), poi sfuma nella dashboard."""
    revealing = Signal()     # inizia la dissolvenza: è il momento di animare la dashboard
    done = Signal()

    spin_ms, spin_turn = SPIN_MS, SPIN_TURN

    def __init__(self, parent: QWidget, name: str | None = None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.BlankCursor)
        import brand
        self.name = brand.player_name() if name is None else name
        self.greeting = greeting()
        self.accent = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
        self.text, self.muted = brand.text_colors()
        self._t0 = 0.0
        self._phase = "welcome"
        self._finished = False
        self._timer = QTimer(self, interval=15, timeout=self._tick)
        self._timer.setTimerType(Qt.PreciseTimer)
        QTimer.singleShot(30_000, lambda: self.finish("tempo scaduto"))     # sicurezza: mai bloccati qui

    # --- tempi
    def elapsed(self) -> float:
        return (time.monotonic() - self._t0) * 1000 if self._t0 else 0.0

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._t0 = time.monotonic()
        sounds.play("boot", "benvenuto di qView")
        self._timer.start()
        log.info("Benvenuto: %s", self.name or "(senza nome)")

    def _tick(self):
        t = self.elapsed()
        if self._phase == "welcome" and t >= WELCOME_MS:
            self._phase = "spin"
        if self._phase == "spin" and t >= WELCOME_MS + self.spin_ms:
            self._reveal()
        if self._phase == "reveal" and t >= WELCOME_MS + self.spin_ms + REVEAL_MS:
            self._cleanup()
            return
        self.update()

    def _reveal(self):
        self._phase = "reveal"
        sounds.play("home", "comparsa della dashboard dopo il benvenuto")
        self.revealing.emit()

    def finish(self, reason: str = ""):
        """Solo per sicurezza (es. tempo scaduto): il benvenuto non si salta."""
        if self._finished or not reason:
            return
        log.info("Benvenuto: chiuso (%s) dopo %.1f s", reason, self.elapsed() / 1000)
        if self._phase != "reveal":
            self._reveal()
        self._cleanup()

    def _cleanup(self):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        self.hide()
        self.done.emit()
        self.deleteLater()

    def _can_skip(self) -> bool:
        return False

    # --- input: fermo per tutto il benvenuto (i tasti non passano alla dashboard)
    def keyPressEvent(self, e):
        e.accept()

    def mousePressEvent(self, e):
        e.accept()

    # --- disegno
    def paintEvent(self, e):
        t = self.elapsed()
        w, h = self.width(), self.height()
        k = min(w / 1920, h / 1080)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        veil = 1.0
        if self._phase == "reveal":
            veil = 1 - _ease_in_out(_span(t, WELCOME_MS + self.spin_ms, REVEAL_MS))
        p.setOpacity(veil)
        import skin
        p.drawImage(0, 0, skin.backdrop(w, h))          # lo sfondo dello stile in uso (lo stesso della dashboard)
        self._paint_glow(p, t, w, h, k, veil)
        if t < WELCOME_MS:
            self._paint_welcome(p, t, w, h, k, veil)
        else:
            self._paint_spinner(p, t - WELCOME_MS, w, h, k, veil)

    def _paint_glow(self, p: QPainter, t: float, w: int, h: int, k: float, veil: float):
        """Bagliore nel colore d'accento che respira piano dietro al logo (più tenue sugli stili chiari)."""
        a = _ease_out(_span(t, 0, 1400)) * (0.55 if not theme.DARK else 1.0)
        breathe = 0.5 + 0.5 * math.sin(t / 1000 * 2 * math.pi / 5.0)
        cx = w / 2 + math.sin(t / 3100) * 60 * k
        cy = h * 0.42 + math.cos(t / 3700) * 30 * k
        r = max(w, h) * (0.42 + 0.04 * breathe)
        g = QRadialGradient(QPointF(cx, cy), r)
        c = QColor(self.accent)
        c.setAlpha(int((58 + 22 * breathe) * a))
        g.setColorAt(0.0, c)
        c2 = QColor(self.accent)
        c2.setAlpha(int(14 * a))
        g.setColorAt(0.55, c2)
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), g)

    def _paint_welcome(self, p: QPainter, t: float, w: int, h: int, k: float, veil: float):
        import brand
        out = 1 - _ease_in_out(_span(t, WELCOME_MS - 650, 650))      # ultimi 0,65 s: tutto sfuma
        cx = w / 2
        # logo di Qube con «qube™» a fianco: entra ingrandendosi appena
        a_logo = _ease_out(_span(t, 200, 900)) * out
        grow = 0.94 + 0.06 * _ease_out(_span(t, 200, 1200))
        brand.paint_lockup(p, QPointF(cx, h * 0.36), 74 * k * grow, self.text, self.accent, veil * a_logo)
        # «Benvenuto <nome>»: il nome nel colore d'accento
        a_title = _ease_out(_span(t, 800, 900)) * out
        rise = (1 - _ease_out(_span(t, 800, 1000))) * 24 * k
        import skin
        f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        f.setPixelSize(max(12, int(60 * k)))
        f.setWeight(QFont.Light)
        fn = QFont(f)
        fn.setWeight(QFont.DemiBold)
        first = skin.case("Benvenuto") + (" " if self.name else "")
        fm1, fm2 = QFontMetricsF(f), QFontMetricsF(fn)
        total = fm1.horizontalAdvance(first) + (fm2.horizontalAdvance(self.name) if self.name else 0)
        base = h * 0.36 + 120 * k + rise + fm1.ascent()
        x = cx - total / 2
        p.setOpacity(veil * a_title)
        p.setFont(f)
        p.setPen(self.text)
        p.drawText(QPointF(x, base), first)
        if self.name:
            p.setFont(fn)
            name_col = QColor(self.accent).lighter(135) if theme.DARK or skin.nxe() else QColor(self.accent)
            if skin.nxe():
                name_col = QColor(255, 255, 255)
            p.setPen(name_col)
            p.drawText(QPointF(x + fm1.horizontalAdvance(first), base), self.name)
        # saluto e data
        a_sub = _ease_out(_span(t, 1300, 900)) * out
        f3 = QFont(theme.FONT_FAMILY)
        f3.setPixelSize(max(9, int(22 * k)))
        p.setFont(f3)
        p.setOpacity(veil * a_sub)
        p.setPen(self.muted)
        sub_top = base + fm1.descent() + 18 * k
        sub_h = QFontMetricsF(f3).height()
        p.drawText(QRectF(0, sub_top, w, sub_h + 4 * k), Qt.AlignHCenter | Qt.AlignTop, self.greeting)
        # linea sottile che si riempie nei 7 secondi: sempre SOTTO il saluto (prima sulla NXE stava a una quota
        # fissa e attraversava la scritta «Buon pomeriggio · …»)
        line = _span(t, 0, WELCOME_MS)
        lw = 220 * k
        p.setOpacity(veil * a_sub * 0.9)
        p.setPen(Qt.NoPen)
        track = QColor(self.text)
        track.setAlpha(40)
        p.setBrush(track)
        below = sub_top + sub_h + 40 * k
        bar_y = below if skin.nxe() else max(h * 0.80, below)          # NXE: subito sotto, ancora sul cielo
        bar = QRectF(cx - lw / 2, bar_y, lw, max(2.0, 3 * k))
        p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        if line > 0:
            p.setBrush(QColor(255, 255, 255) if skin.nxe() else QColor(self.accent))
            p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(bar.height(), lw * line), bar.height()),
                              bar.height() / 2, bar.height() / 2)

    def _paint_spinner(self, p: QPainter, ts: float, w: int, h: int, k: float, veil: float):
        """Rotellina: un arco che fa esattamente tre quarti di giro, accelerando e frenando."""
        prog = _ease_in_out(_span(ts, 0, self.spin_ms))
        appear = _ease_out(_span(ts, 0, 140))
        vanish = 1 - _ease_in_out(_span(ts, self.spin_ms - 160, 200))
        r = 40 * k
        c = QPointF(w / 2, h / 2)
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        p.setOpacity(veil * appear * vanish)
        track = QColor(self.text)
        track.setAlpha(45)
        p.setPen(QPen(track, max(2.0, 6 * k)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(rect)
        import skin
        pen = QPen(QColor(255, 255, 255) if skin.nxe() else QColor(self.accent).lighter(115 if theme.DARK else 100),
                   max(2.0, 6 * k))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        start = 90 - self.spin_turn * prog                # in senso orario, partendo dall'alto
        length = 70 + 40 * math.sin(math.pi * prog)  # l'arco si allunga un poco a metà giro
        p.drawArc(rect, int(start * 16), int(-length * 16))


STORE_SPIN_MS = 1500      # Store: un caricamento un po' più lungo (un giro e tre quarti)
STORE_SPIN_TURN = 630.0


class StoreIntro(WelcomeIntro):
    """Apertura dello Store: il suono dell'avvio di un gioco, la stessa rotellina breve della dashboard
    (¾ di giro), poi lo Store compare sfumando. Circa un secondo."""

    def __init__(self, parent: QWidget):
        super().__init__(parent, name="")
        self.spin_ms, self.spin_turn = STORE_SPIN_MS, STORE_SPIN_TURN

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._t0 = time.monotonic() - WELCOME_MS / 1000     # si parte direttamente dalla rotellina
        self._phase = "spin"
        sounds.play("launch", "apertura dello Store")
        self._timer.start()

    def _reveal(self):
        self._phase = "reveal"
        self.revealing.emit()
