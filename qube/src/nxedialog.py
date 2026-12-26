"""Finestre di dialogo come quelle della Xbox 360 (NXE): titolo con l'icona e ora sopra, su fondo scuro;
corpo grigio ardesia con i lati appena curvi verso l'interno; i tasti in fondo, fuori dal corpo."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTime
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen

import theme

HEAD = 62       # altezza della riga del titolo (a 1080p)
FOOT = 58       # altezza della riga dei tasti
SLATE_TOP, SLATE_BOT = QColor(66, 77, 91), QColor(50, 59, 71)
BUTTON_QSS = ("QPushButton {{ text-align: left; font-size: {fs}px; border-radius: {r}px; padding: 0 {pad}px;"
              " font-family: '{fam}'; background: transparent; border: 1px solid transparent; color: #f3f5f7; }}"
              "QPushButton:hover {{ background: rgba(255, 255, 255, 16); }}"
              "QPushButton:focus {{ color: #ffffff; border: 1px solid #2f6e0c;"
              " background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #8fd14f, stop:0.48 #6dbb2c,"
              " stop:0.5 #4f9f16, stop:1 #3c860e); }}")


def font(px: float, weight=QFont.Normal) -> QFont:
    f = QFont(theme.nxe_family())
    f.setPixelSize(max(6, int(px)))
    theme.weighted(f, weight)
    return f


def button_qss(k: float) -> str:
    return BUTTON_QSS.format(fs=int(25 * k), r=max(2, int(4 * k)), pad=int(16 * k), fam=theme.nxe_family())


def concave(r: QRectF, k: float) -> QPainterPath:
    c, b = 6 * k, 7 * k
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


def _key(p: QPainter, center: QPointF, rad: float, letter: str, color: QColor, k: float):
    import icons                                # disegnato come il pacchetto di icone scelto
    icons.paint_button(p, QRectF(center.x() - rad, center.y() - rad, 2 * rad, 2 * rad), letter, "#ffffff",
                       font(rad * 1.2, QFont.Bold))


KEYS = {"A": QColor(98, 181, 31), "B": QColor(214, 48, 39), "X": QColor(38, 106, 214), "Y": QColor(236, 178, 22)}


def paint(p: QPainter, r: QRectF, title: str, k: float, hints=(("B", "Annulla"),), icon: str = "!"):
    """Disegna la finestra nel rettangolo r (titolo, corpo e tasti compresi)."""
    p.setRenderHint(QPainter.Antialiasing)
    head, foot = HEAD * k, FOOT * k
    # titolo: bollino arancione col punto esclamativo, testo bianco, ora a destra
    if icon:
        _key(p, QPointF(r.left() + 16 * k, r.top() + head / 2), 13 * k, icon, QColor(240, 160, 20), k)
    p.setPen(QColor(255, 255, 255))
    p.setFont(font(27 * k))
    p.drawText(QRectF(r.left() + (38 if icon else 4) * k, r.top(), r.width() - 160 * k, head),
               Qt.AlignVCenter | Qt.AlignLeft, title)
    p.setFont(font(23 * k))
    p.drawText(QRectF(r.right() - 150 * k, r.top(), 146 * k, head), Qt.AlignVCenter | Qt.AlignRight,
               QTime.currentTime().toString("HH:mm"))
    # corpo
    body = QRectF(r.left(), r.top() + head, r.width(), r.height() - head - foot)
    path = concave(body, k)
    g = QLinearGradient(body.topLeft(), body.bottomLeft())
    g.setColorAt(0, SLATE_TOP)
    g.setColorAt(1, SLATE_BOT)
    p.setPen(QPen(QColor(18, 22, 27), max(1.0, 1.2 * k)))
    p.setBrush(g)
    p.drawPath(path)
    p.setPen(QPen(QColor(255, 255, 255, 30), 1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(concave(body.adjusted(1.5, 1.5, -1.5, -1.5), k))
    # tasti, fuori dal corpo
    x = r.left() + 4 * k
    cy = r.bottom() - foot / 2 + 4 * k
    p.setFont(font(22 * k))
    for key, label in hints:
        _key(p, QPointF(x + 12 * k, cy), 12 * k, key, KEYS.get(key, QColor(120, 120, 120)), k)
        p.setPen(QColor(255, 255, 255))
        p.setFont(font(22 * k))
        tw = p.fontMetrics().horizontalAdvance(label)
        p.drawText(QRectF(x + 30 * k, cy - 16 * k, tw + 4 * k, 32 * k), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, label)
        x += 30 * k + tw + 34 * k
