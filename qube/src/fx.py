"""Piccole animazioni dell'interfaccia: dissolvenze tra pagine e "onda" di avvio del gioco."""
from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

import theme


class _Curtain(QWidget):
    """Velo del colore di fondo che si dissolve sopra una pagina appena mostrata.
    Costa come un normale ridisegno: QGraphicsOpacityEffect invece ridisegna tutta la pagina in un'immagine
    a parte a ogni fotogramma (pesante sulle pagine a schermo intero, soprattutto con la GPU)."""

    def __init__(self, widget: QWidget, ms: int):
        super().__init__(widget)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.alpha = 255
        self.setGeometry(widget.rect())
        self.raise_()
        self.show()
        self.anim = QVariantAnimation(self, duration=ms, startValue=255, endValue=0)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._step)
        self.anim.finished.connect(self.deleteLater)
        self.anim.start()

    def _step(self, v):
        self.alpha = int(v)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        c = QColor(theme.BG)
        c.setAlpha(self.alpha)
        p.fillRect(e.rect(), c)


BIG_AREA = 360_000            # oltre (circa 600×600 px) si usa il velo invece dell'effetto di opacità


def fade_in(widget: QWidget, ms: int = 260) -> None:
    """Fa apparire un widget in dissolvenza. Le pagine grandi con uno sfondo pieno usano un velo che si
    dissolve (leggero); i widget piccoli o trasparenti (avvisi, pannelli) l'effetto di opacità."""
    if widget.width() * widget.height() >= BIG_AREA and widget.testAttribute(Qt.WA_OpaquePaintEvent) \
            or getattr(widget, "fade_with_curtain", False):
        for old in widget.findChildren(_Curtain):
            old.deleteLater()
        _Curtain(widget, ms)
        return
    eff = QGraphicsOpacityEffect(widget)
    eff.setOpacity(0.0)
    widget.setGraphicsEffect(eff)
    a = QPropertyAnimation(eff, b"opacity", widget)
    a.setDuration(ms)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.OutCubic)

    def done():
        if widget.graphicsEffect() is eff:
            widget.setGraphicsEffect(None)
    a.finished.connect(done)
    a.start(QPropertyAnimation.DeleteWhenStopped)


class LaunchRipple(QWidget):
    """Onda nel colore d'accento che parte dal pulsante Gioca e attraversa la pagina."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()
        self.center = QPointF()
        self.t = 0.0
        self.anim = QVariantAnimation(self)
        self.anim.setDuration(900)
        self.anim.setStartValue(0.0)
        self.anim.setEndValue(1.0)
        self.anim.setEasingCurve(QEasingCurve.OutCubic)
        self.anim.valueChanged.connect(self._step)
        self.anim.finished.connect(self.hide)

    def play(self, center: QPointF):
        self.center = QPointF(center)
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.anim.stop()
        self.anim.start()

    def _step(self, v):
        self.t = float(v)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        t = self.t
        diag = (self.width() ** 2 + self.height() ** 2) ** 0.5
        r = 20 + diag * t
        acc = QColor(theme.ACCENT)
        g = QRadialGradient(self.center, max(1.0, r))
        c0 = QColor(acc)
        c0.setAlpha(int(90 * (1 - t)))
        c1 = QColor(acc)
        c1.setAlpha(0)
        g.setColorAt(0.0, c1)
        g.setColorAt(0.82, c0)
        g.setColorAt(1.0, c1)
        p.setPen(Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(self.center, r, r)
        ring = QColor(acc)
        ring.setAlpha(int(200 * (1 - t) ** 2))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(ring, 3 + 6 * (1 - t)))
        p.drawEllipse(self.center, r * 0.6, r * 0.6)
