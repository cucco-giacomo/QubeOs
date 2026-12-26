"""Prima configurazione di Qube: la prima volta che si apre qView (non al primo avvio di Qube), prima del benvenuto.

Chiede il nome del giocatore, quello che la schermata di benvenuto saluta («Benvenuto <nome>»), con la tastiera
o col controller (tastiera a schermo: frecce + A, X cancella, Y conferma). Si cambia poi in Impostazioni ›
Profilo. È disegnata dal vivo nello stile in uso: il suo sfondo, il colore d'accento, i caratteri.
Si rifà dopo il ripristino delle impostazioni di fabbrica (o avviando Qube con `--first-run`).
"""
import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QRadialGradient
from PySide6.QtWidgets import QWidget

import brand
import log
import theme

MAX_NAME = 24


def needed(settings) -> bool:
    """La prima configurazione non è ancora stata fatta (settings.setup_done)."""
    return not getattr(settings, "setup_done", True)


def _ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _make_prompt(parent: QWidget, k: float, fallback: str):
    from qsettings import TextPrompt

    class NamePrompt(TextPrompt):
        """La richiesta del nome. Senza velo (sotto c'è già lo sfondo della prima configurazione) e B non
        annulla: tiene il nome scritto, o quello proposto."""

        def __init__(self):
            super().__init__(parent, k)
            self.edit.setMaxLength(MAX_NAME)
            self.edit.setAlignment(Qt.AlignCenter)

        # col velo su tutta la finestra: titolo e suggerimenti della configurazione dietro quasi spariscono

        def keyPressEvent(self, e):
            if e.key() == Qt.Key_Escape:
                if not self.edit.text().strip():
                    self.edit.setText(fallback)
                self._accept()
                return
            super().keyPressEvent(e)

    return NamePrompt()


class QViewSetup(QWidget):
    """Copre qView come il benvenuto: logo, «Prima configurazione» e la richiesta del nome. Poi parte il benvenuto.
    Ha la stessa interfaccia di WelcomeIntro (finish, _can_skip) così qView la tratta allo stesso modo: niente
    guida, niente menu, niente suoni della dashboard finché non è finita."""
    done = Signal()

    def __init__(self, big: QWidget):
        super().__init__(big)
        self.big = big
        self.ctl = big.ctl
        self.setFocusPolicy(Qt.StrongFocus)
        self.accent = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
        self.text, self.muted = brand.text_colors()
        self.suggested = " ".join(brand.suggested_name().split())[:MAX_NAME]
        self.area = QWidget(self)                    # qui sotto il logo compare la richiesta del nome
        self.prompt = None
        self._t0 = 0.0
        self._out_t0 = 0.0
        self._finished = False
        self._timer = QTimer(self, interval=16, timeout=self._tick)

    # --- come WelcomeIntro
    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self._layout()
        self.show()
        self.raise_()
        self.setFocus()
        self._t0 = time.monotonic()
        self._timer.start()
        log.info("Prima configurazione: nome proposto «%s»", self.suggested)
        QTimer.singleShot(650, self._ask)

    def finish(self, reason: str = ""):
        """Non si salta: senza nome il benvenuto non saprebbe chi salutare."""
        return

    def _can_skip(self) -> bool:
        return False

    def _tick(self):
        if time.monotonic() - self._t0 > 2.0 and not self._out_t0:
            self._timer.setInterval(100)              # entrata finita: basta ridisegnare il bagliore piano
        self.update()

    # --- passi
    def _k(self) -> float:
        k = getattr(self.big, "k", None)
        return float(k) if isinstance(k, (int, float)) and k > 0 else max(0.6, min(2.0, self.height() / 1080))

    def _layout(self):
        w, h = self.width(), self.height()
        top = int(h * 0.24)
        self.area.setGeometry(0, top, w, max(1, h - top))
        if self.prompt is not None and self.prompt.isVisible():
            self.prompt.setGeometry(self.area.rect())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._layout()

    def _ask(self):
        if self._finished:
            return
        if self.prompt is None:
            self.prompt = _make_prompt(self.area, self._k(), self.suggested)
        self.prompt.ask("Come ti chiami?", self.suggested, self._named, select=True)

    def _named(self, text: str):
        name = " ".join((text or "").split())[:MAX_NAME] or self.suggested
        s = self.ctl.settings
        s.profile_name = name
        s.setup_done = True
        self.ctl._save_settings()
        log.info("Prima configurazione: nome del giocatore «%s»", name)
        self._out_t0 = time.monotonic()
        self._timer.setInterval(16)
        QTimer.singleShot(320, self._finish)

    def _finish(self):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        self.done.emit()
        self.hide()
        self.deleteLater()

    # --- input: tutto va alla richiesta del nome, niente passa alla dashboard
    def focusInEvent(self, e):
        super().focusInEvent(e)
        if self.prompt is not None and self.prompt.isVisible():
            self.prompt.setFocus()

    def keyPressEvent(self, e):
        e.accept()

    def mousePressEvent(self, e):
        e.accept()

    # --- disegno
    def paintEvent(self, e):
        import skin
        w, h = self.width(), self.height()
        k = min(w / 1920, h / 1080)
        now = time.monotonic()
        t = (now - self._t0) * 1000 if self._t0 else 0.0
        out = 1.0 - (_ease_out((now - self._out_t0) / 0.3) if self._out_t0 else 0.0)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(0, 0, skin.backdrop(w, h))          # lo sfondo dello stile in uso (quello del benvenuto)
        # bagliore nel colore d'accento dietro al logo
        a = _ease_out(t / 1200) * (0.55 if not theme.DARK else 1.0)
        breathe = 0.5 + 0.5 * math.sin(t / 1000 * 2 * math.pi / 5.0)
        g = QRadialGradient(QPointF(w / 2, h * 0.14), max(w, h) * 0.38)
        c = QColor(self.accent)
        c.setAlpha(int((52 + 20 * breathe) * a))
        g.setColorAt(0.0, c)
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), g)
        # logo, «Prima configurazione» e due parole su cosa serve
        brand.paint_lockup(p, QPointF(w / 2, h * 0.075), 44 * k, self.text, self.accent, _ease_out(t / 700) * out)
        f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        f.setPixelSize(max(12, int(32 * k)))
        f.setWeight(QFont.Light)
        p.setOpacity(_ease_out((t - 150) / 700) * out)
        p.setFont(f)
        p.setPen(self.text)
        y = h * 0.075 + 44 * k
        fh = QFontMetricsF(f).height()
        p.drawText(QRectF(0, y, w, fh + 4), Qt.AlignHCenter | Qt.AlignTop, skin.case("Prima configurazione"))
        f2 = QFont(theme.FONT_FAMILY)
        f2.setPixelSize(max(9, int(18 * k)))
        p.setFont(f2)
        p.setPen(self.muted)
        p.drawText(QRectF(0, y + fh + 6 * k, w, QFontMetricsF(f2).height() + 4), Qt.AlignHCenter | Qt.AlignTop,
                   "Il tuo nome comparirà nella schermata di benvenuto. Potrai cambiarlo in Impostazioni › Profilo.")
