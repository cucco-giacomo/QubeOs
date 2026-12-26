"""Schermata di avvio di un gioco in qView.

Quando parte un gioco, testi, tessere e pulsanti di qView si dissolvono e resta solo lo sfondo del gioco
con il suo logo al centro; sotto, una barra di caricamento e lo stato dell'avvio («Avvio di Steam…»).
La schermata se ne va da sola quando la finestra del gioco passa davanti (o qView resta dietro a lungo),
se l'avvio fallisce, dopo un minuto, oppure con B (il gioco continua ad avviarsi).

Leggera: la dissolvenza iniziale usa un'istantanea di qView presa una volta; poi si ridisegna solo la
striscia della barra di caricamento.
"""
import time

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

import covers
import theme

MAX_SECONDS = 60          # oltre, la schermata si toglie comunque (il gioco può metterci di più)


def _ease(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


class LaunchScreen(QWidget):
    finished = Signal()

    def __init__(self, ctl, k: float, parent):
        super().__init__(parent)
        self.ctl = ctl
        self.k = k
        self.game = None
        self.status = ""
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.StrongFocus)
        self._snap: QPixmap | None = None        # qView com'era: da qui si dissolve verso lo sfondo
        self._bg: QPixmap | None = None
        self._bg_wait = False
        self._logo = QPixmap()
        self._t = 0.0                            # entrata (0 → 1) e uscita (1 → 0)
        self._leaving = False
        self._sweep = 0.0                        # posizione della luce che scorre nella barra (0 → 1)
        self._t0 = 0.0
        self._away = None                        # da quando qView non è più la finestra attiva
        self._return_focus = None
        self._fade = QVariantAnimation(self)
        self._fade.valueChanged.connect(self._set_t)
        self._fade.finished.connect(self._fade_done)
        self._loop = QVariantAnimation(self, duration=1400, startValue=0.0, endValue=1.0, loopCount=-1)
        self._loop.setEasingCurve(QEasingCurve.InOutSine)
        self._loop.valueChanged.connect(self._set_sweep)
        self._poll = QTimer(self, interval=400, timeout=self._check)
        covers.events().changed.connect(self._bg_arrived)
        self.hide()

    def px(self, n: float) -> float:
        return n * self.k

    # ------------------------------------------------------------------ avvio e fine
    def start(self, game) -> None:
        if self.isVisible() and not self._leaving and self.game is not None and self.game.id == game.id:
            return
        parent = self.parentWidget()
        self.game = game
        self.status = "Avvio in corso…"
        self._t0 = time.monotonic()
        self._away = None
        self._leaving = False
        if not self.isVisible():
            self._return_focus = QApplication.focusWidget()
            self._snap = parent.grab()                  # una volta: la dissolvenza non ridisegna qView
        self.setGeometry(parent.rect())
        self._compose()
        self._logo = covers.logo_for(game, dark_background=True)
        self.show()
        self.raise_()
        self.setFocus()
        self._fade.stop()
        self._fade.setDuration(560)
        self._fade.setEasingCurve(QEasingCurve.Linear)
        self._fade.setStartValue(self._t if self._t < 1.0 else 0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._loop.start()
        self._poll.start()

    def set_status(self, msg: str) -> None:
        self.status = msg
        self.update(self._status_rect().toAlignedRect())

    def finish(self, animate: bool = True) -> None:
        """Toglie la schermata (il gioco intanto continua il suo avvio)."""
        if not self.isVisible() or self._leaving:
            return
        self._poll.stop()
        if not animate or not self.window().isVisible():
            self._done()
            return
        self._leaving = True
        # istantanea di qView sotto la schermata: l'uscita è la stessa dissolvenza al contrario
        self.hide()
        self._snap = self.parentWidget().grab()
        self.show()
        self.raise_()
        self._fade.stop()
        self._fade.setDuration(320)
        self._fade.setEasingCurve(QEasingCurve.Linear)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _done(self) -> None:
        self._fade.stop()
        self._loop.stop()
        self._poll.stop()
        self._leaving = False
        self._snap = None
        self._t = 0.0
        had_focus = self.hasFocus()
        self.hide()
        if had_focus and self._return_focus is not None:
            try:
                if self._return_focus.isVisible():
                    self._return_focus.setFocus()
            except RuntimeError:
                pass
        self._return_focus = None
        self.finished.emit()

    def _fade_done(self) -> None:
        if self._leaving:
            self._done()
        else:
            self._snap = None                          # entrata finita: l'istantanea non serve più
            self.update()

    def _check(self) -> None:
        """Il gioco è davanti? Allora la schermata ha finito il suo lavoro."""
        now = time.monotonic()
        if now - self._t0 > MAX_SECONDS:
            self.finish()
            return
        s = self.ctl.session
        mine = s is not None and self.game is not None and s.game.id == self.game.id
        if mine and s.running and s.is_foreground():
            QTimer.singleShot(700, lambda: self.finish(animate=False))
            self._poll.stop()
            return
        if self.window().isActiveWindow():
            self._away = None
        elif self._away is None:
            self._away = now
        elif now - self._away > (3.0 if mine and s.running else 15.0):
            # qView è dietro da un po' (il gioco è davanti anche se Qube non ne ha trovato i processi)
            self.finish(animate=False)

    # ------------------------------------------------------------------ disegno
    def _bg_arrived(self) -> None:
        if self._bg_wait and self.isVisible():
            self._compose()
            self.update()

    def _compose(self) -> None:
        """Sfondo del gioco a tutto schermo, scurito al centro e in basso perché logo e barra si leggano."""
        w, h = max(1, self.width()), max(1, self.height())
        bg = covers.render_background(self.game, w, h, wait=False) if self.game is not None else None
        self._bg_wait = bg is covers.PENDING
        pm = QPixmap(w, h)
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        if isinstance(bg, QPixmap) and not bg.isNull():
            p.drawPixmap(0, 0, bg)
        else:
            g = QRadialGradient(QPointF(w * 0.5, h * 0.42), max(w, h) * 0.7)
            g.setColorAt(0, theme.qcolor(theme.ACCENT, 110))
            g.setColorAt(1, theme.qcolor(theme.ACCENT, 0))
            p.fillRect(pm.rect(), g)
        vg = QRadialGradient(QPointF(w * 0.5, h * 0.45), max(w, h) * 0.75)
        vg.setColorAt(0.0, QColor(0, 0, 0, 70))
        vg.setColorAt(0.6, QColor(0, 0, 0, 120))
        vg.setColorAt(1.0, QColor(0, 0, 0, 210))
        p.fillRect(pm.rect(), vg)
        low = QLinearGradient(0, h * 0.55, 0, h)
        low.setColorAt(0.0, QColor(0, 0, 0, 0))
        low.setColorAt(1.0, QColor(8, 10, 14, 230))      # sempre scuro: i testi sono chiari
        p.fillRect(pm.rect(), low)
        p.end()
        self._bg = pm

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self._compose()

    def _set_t(self, v) -> None:
        self._t = float(v)
        self.update()

    def _set_sweep(self, v) -> None:
        self._sweep = float(v)
        if self._snap is None:
            self.update(self._bar_rect().adjusted(-4, -4, 4, 4).toAlignedRect())

    def _logo_rect(self, scale: float = 1.0) -> QRectF:
        w, h = self.width(), self.height()
        box_w, box_h = w * 0.42, h * 0.26
        if not self._logo.isNull():
            lw, lh = self._logo.width(), self._logo.height()
            f = min(box_w / lw, box_h / lh)
            lw, lh = lw * f, lh * f
        else:
            lw, lh = box_w, box_h
        lw, lh = lw * scale, lh * scale
        return QRectF((w - lw) / 2, h * 0.43 - lh / 2, lw, lh)

    def _bar_rect(self) -> QRectF:
        w = min(self.width() * 0.26, self.px(500))
        y = self._logo_rect().bottom() + self.px(64)
        return QRectF((self.width() - w) / 2, y, w, max(4.0, self.px(6)))

    def _status_rect(self) -> QRectF:
        b = self._bar_rect()
        return QRectF(0, b.bottom() + self.px(18), self.width(), self.px(40))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        t = self._t
        # 1) qView si dissolve: resta lo sfondo del gioco
        a_bg = _ease(t / 0.75)
        if self._snap is not None and a_bg < 1.0:
            p.drawPixmap(0, 0, self._snap)
            p.setOpacity(a_bg)
        if self._bg is not None:
            p.drawPixmap(e.rect(), self._bg, e.rect())
        else:
            p.fillRect(e.rect(), QColor(theme.BG))
        # 2) il logo compare un poco dopo, crescendo leggermente
        a_logo = _ease((t - 0.3) / 0.7)
        if a_logo > 0:
            p.setOpacity(a_logo)
            r = self._logo_rect(0.92 + 0.08 * a_logo)
            r.translate(0, self.px(18) * (1 - a_logo))
            if not self._logo.isNull():
                p.drawPixmap(r, self._logo, QRectF(self._logo.rect()))
            elif self.game is not None:
                # niente logo: il nome, grande, con un'ombra morbida
                p.setFont(theme.font_px(int(self.px(92)), QFont.Bold))
                for d, a in ((self.px(6), 60), (self.px(3), 90)):
                    p.setPen(QColor(0, 0, 0, a))
                    p.drawText(r.translated(0, d), Qt.AlignCenter | Qt.TextWordWrap, self.game.name)
                p.setPen(QColor("#f4f6fa"))
                p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, self.game.name)
        # 3) barra di caricamento con una luce che scorre, e lo stato dell'avvio
        a_bar = _ease((t - 0.55) / 0.45)
        if a_bar > 0:
            p.setOpacity(a_bar)
            b = self._bar_rect()
            rad = b.height() / 2
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 46))
            p.drawRoundedRect(b, rad, rad)
            seg = b.width() * 0.34
            x = b.x() - seg + (b.width() + seg) * self._sweep
            lit = QRectF(max(b.x(), x), b.y(), min(b.right(), x + seg) - max(b.x(), x), b.height())
            if lit.width() > 0:
                g = QLinearGradient(x, 0, x + seg, 0)
                g.setColorAt(0.0, theme.qcolor(theme.ACCENT, 0))
                g.setColorAt(0.5, QColor(theme.ACCENT_HOVER))
                g.setColorAt(1.0, theme.qcolor(theme.ACCENT, 0))
                p.setBrush(g)
                p.drawRoundedRect(lit, rad, rad)
            p.setPen(QColor(255, 255, 255, 200))
            p.setFont(theme.font_px(int(self.px(26)), QFont.DemiBold))
            p.drawText(self._status_rect(), Qt.AlignHCenter | Qt.AlignTop, self.status)
            # B per nascondere (in basso a destra, come nella barra dei suggerimenti)
            from qsettings import _pad_chip
            d = self.px(36)
            m = self.px(48)
            import i18n
            label = i18n.tr("nascondi")
            p.setFont(theme.font_px(int(self.px(21)), QFont.DemiBold))
            tw = p.fontMetrics().horizontalAdvance(label)
            cx = self.width() - m - tw - self.px(10) - d
            cy = self.height() - m - d
            _pad_chip(p, QRectF(cx, cy, d, d), "B")
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(QRectF(cx + d + self.px(10), cy, tw + 4, d), Qt.AlignVCenter | Qt.AlignLeft, label)

    # ------------------------------------------------------------------ comandi
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_Backspace):
            import sounds
            sounds.play("back")
            self.finish()
        e.accept()                                     # il resto non passa a qView sotto

    def mousePressEvent(self, e):
        e.accept()
