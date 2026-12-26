"""Icone vettoriali disegnate con QPainter (nessun file esterno, nitide a qualsiasi DPI)."""
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

import theme


def asset(name: str) -> Path:
    """Percorso di un file in assets/, sia da sorgente sia dentro l'exe PyInstaller."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / name


# pacchetti di icone (Aspetto › Icone): stesso disegno, tratto diverso, o dentro un bollino lucido
PACKS = {"linee": "Linee", "sottili": "Sottili", "marcate": "Marcate", "squadrate": "Squadrate",
         "bollini": "Bollini lucidi"}
PACK = "linee"


DIR_PACK = None                  # pacchetto strutturato (packs.Pack) con icone proprie in icone/<nome>.png|svg


def set_pack(pack: str):
    """Pacchetto di icone: uno dei disegni di Qube, o "dir:<cartella>" (le icone del pacchetto sostituiscono
    quelle disegnate; quelle che mancano restano disegnate con il tratto «Linee»)."""
    global PACK, DIR_PACK
    DIR_PACK = None
    if pack and pack.startswith("dir:"):
        import packs
        DIR_PACK = packs.by_key(pack)
        pack = "linee"
    PACK = pack if pack in PACKS else "linee"
    _PIXMAPS.clear()


def _render_file(path, color, size: int, dpr: float, tint: bool) -> QPixmap | None:
    """Icona da file (SVG o PNG) del pacchetto; tint: colorata come le icone di Qube (per icone monocrome)."""
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    target = QRectF(0, 0, size, size)
    try:
        if str(path).lower().endswith(".svg"):
            from PySide6.QtSvg import QSvgRenderer
            r = QSvgRenderer(str(path))
            if not r.isValid():
                p.end()
                return None
            r.render(p, target)
        else:
            from PySide6.QtGui import QImage
            img = QImage(str(path))
            if img.isNull():
                p.end()
                return None
            p.drawImage(target, img.scaled(int(size * dpr), int(size * dpr), Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation))
        if tint:
            p.setCompositionMode(QPainter.CompositionMode_SourceIn)
            p.fillRect(target, QColor(color))
    except Exception:                                # noqa: BLE001
        p.end()
        return None
    p.end()
    return pm


def _poly(*pts) -> QPolygonF:
    return QPolygonF([QPointF(x, y) for x, y in pts])


def _draw(name: str, p: QPainter, color: QColor) -> None:
    """Disegna l'icona `name` in un sistema di coordinate 24x24 (angoli sempre come disegnati)."""
    import theme
    with theme.unscaled():
        _draw_icon(name, p, color)


def _draw_icon(name: str, p: QPainter, color: QColor) -> None:
    width = {"sottili": 1.25, "marcate": 2.6, "squadrate": 2.1}.get(PACK, 1.9)
    square = PACK == "squadrate"
    pen = QPen(color, width, Qt.SolidLine, Qt.SquareCap if square else Qt.RoundCap,
               Qt.MiterJoin if square else Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)

    if name == "play":
        path = QPainterPath()
        path.addPolygon(_poly((8, 5.5), (18.5, 12), (8, 18.5)))
        path.closeSubpath()
        p.setBrush(color)
        p.drawPath(path)
    elif name == "plus":
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif name == "refresh":
        path = QPainterPath()
        path.arcMoveTo(QRectF(5, 5, 14, 14), 60)
        path.arcTo(QRectF(5, 5, 14, 14), 60, 280)
        p.drawPath(path)
        p.setBrush(color)
        p.drawPolygon(_poly((15.2, 3.4), (19.6, 6.4), (14.8, 8.6)))
    elif name == "search":
        p.drawEllipse(QPointF(10.5, 10.5), 6, 6)
        p.drawLine(QPointF(15, 15), QPointF(20, 20))
    elif name == "folder":
        path = QPainterPath()
        path.moveTo(3.5, 7)
        path.lineTo(3.5, 17.5)
        path.quadTo(3.5, 19, 5, 19)
        path.lineTo(19, 19)
        path.quadTo(20.5, 19, 20.5, 17.5)
        path.lineTo(20.5, 9.5)
        path.quadTo(20.5, 8, 19, 8)
        path.lineTo(11.5, 8)
        path.lineTo(9.5, 5.5)
        path.lineTo(5, 5.5)
        path.quadTo(3.5, 5.5, 3.5, 7)
        p.drawPath(path)
    elif name == "edit":
        path = QPainterPath()
        path.addPolygon(_poly((4.5, 19.5), (5, 15.5), (15.5, 5), (19, 8.5), (8.5, 19)))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(13, 7.5), QPointF(16.5, 11))
    elif name == "trash":
        p.drawLine(QPointF(4.5, 7), QPointF(19.5, 7))
        p.drawPolyline(_poly((9.5, 7), (9.5, 4.5), (14.5, 4.5), (14.5, 7)))
        p.drawPolyline(_poly((6.5, 7), (7.5, 19.5), (16.5, 19.5), (17.5, 7)))
        p.drawLine(QPointF(10.5, 10.5), QPointF(10.5, 16))
        p.drawLine(QPointF(13.5, 10.5), QPointF(13.5, 16))
    elif name == "clock":
        p.drawEllipse(QPointF(12, 12), 8, 8)
        p.drawPolyline(_poly((12, 7.5), (12, 12), (15, 14)))
    elif name == "library":
        for x, y in ((4, 4), (13, 4), (4, 13), (13, 13)):
            p.drawRoundedRect(QRectF(x, y, 7, 7), 1.8, 1.8)
    elif name == "gamepad":
        path = QPainterPath()
        path.addRoundedRect(QRectF(2.5, 7, 19, 11), 5.5, 5.5)
        p.drawPath(path)
        p.drawLine(QPointF(7.5, 10.5), QPointF(7.5, 14.5))
        p.drawLine(QPointF(5.5, 12.5), QPointF(9.5, 12.5))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(15.5, 11.2), 1.2, 1.2)
        p.drawEllipse(QPointF(17.8, 13.8), 1.2, 1.2)
    elif name == "monitor":
        p.drawRoundedRect(QRectF(3, 4.5, 18, 12), 2, 2)
        p.drawLine(QPointF(12, 16.5), QPointF(12, 19.5))
        p.drawLine(QPointF(8.5, 19.5), QPointF(15.5, 19.5))
    elif name == "image":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 14), 2, 2)
        p.drawPolyline(_poly((3.5, 16.5), (9, 11.5), (13, 15), (15.5, 13), (20.5, 17)))
        p.drawEllipse(QPointF(15.5, 9.5), 1.4, 1.4)
    elif name == "shield":
        path = QPainterPath()
        path.moveTo(12, 3.5)
        path.lineTo(19, 6)
        path.lineTo(19, 11.5)
        path.cubicTo(19, 16, 15.5, 19, 12, 20.5)
        path.cubicTo(8.5, 19, 5, 16, 5, 11.5)
        path.lineTo(5, 6)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "cube":
        _draw_cube(p, QRectF(0, 0, 24, 24))
    elif name == "back":
        p.drawLine(QPointF(19, 12), QPointF(5.5, 12))
        p.drawPolyline(_poly((11, 6), (5, 12), (11, 18)))
    elif name == "check":
        p.drawPolyline(_poly((5, 12.5), (10, 17), (19, 7.5)))
    elif name == "close":
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif name == "gear":
        import math
        for i in range(8):
            a = math.radians(i * 45 + 22.5)
            p.drawLine(QPointF(12 + 6.6 * math.cos(a), 12 + 6.6 * math.sin(a)),
                       QPointF(12 + 9.2 * math.cos(a), 12 + 9.2 * math.sin(a)))
        p.drawEllipse(QPointF(12, 12), 6.2, 6.2)
        p.drawEllipse(QPointF(12, 12), 2.4, 2.4)
    elif name == "disc":
        p.drawEllipse(QPointF(12, 12), 9, 9)
        p.drawEllipse(QPointF(12, 12), 2.6, 2.6)
        p.drawArc(QRectF(6.2, 6.2, 11.6, 11.6), 100 * 16, 60 * 16)
    elif name == "film":
        p.drawRoundedRect(QRectF(3.5, 4.5, 17, 15), 2, 2)
        p.drawLine(QPointF(7.5, 4.5), QPointF(7.5, 19.5))
        p.drawLine(QPointF(16.5, 4.5), QPointF(16.5, 19.5))
        for y in (8.5, 12, 15.5):
            p.drawLine(QPointF(3.5, y), QPointF(7.5, y))
            p.drawLine(QPointF(16.5, y), QPointF(20.5, y))
    elif name == "tv":
        p.drawRoundedRect(QRectF(2.5, 4.5, 19, 12.5), 2, 2)
        p.drawLine(QPointF(8, 20), QPointF(16, 20))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawPolygon(_poly((10.2, 8), (14.6, 10.75), (10.2, 13.5)))
    elif name == "trophy":
        path = QPainterPath()
        path.moveTo(7, 4)
        path.lineTo(17, 4)
        path.lineTo(17, 9)
        path.cubicTo(17, 12, 15, 14, 12, 14)
        path.cubicTo(9, 14, 7, 12, 7, 9)
        path.closeSubpath()
        p.drawPath(path)
        p.drawPolyline(_poly((7, 6), (4.5, 6), (4.5, 7.5)))
        p.drawArc(QRectF(4.5, 4.5, 5, 6), 180 * 16, 90 * 16)
        p.drawPolyline(_poly((17, 6), (19.5, 6), (19.5, 7.5)))
        p.drawArc(QRectF(14.5, 4.5, 5, 6), 270 * 16, 90 * 16)
        p.drawLine(QPointF(12, 14), QPointF(12, 17.5))
        p.drawPolyline(_poly((8.5, 20), (9.5, 17.5), (14.5, 17.5), (15.5, 20), (8.5, 20)))
    elif name == "users":
        p.drawEllipse(QPointF(9, 8.5), 3.2, 3.2)
        path = QPainterPath()
        path.moveTo(3.5, 19.5)
        path.cubicTo(3.5, 15.5, 6, 13.8, 9, 13.8)
        path.cubicTo(12, 13.8, 14.5, 15.5, 14.5, 19.5)
        p.drawPath(path)
        p.drawEllipse(QPointF(16.5, 9), 2.6, 2.6)
        path = QPainterPath()
        path.moveTo(16, 13.8)
        path.cubicTo(18.8, 13.8, 20.5, 15.3, 20.5, 18.5)
        p.drawPath(path)
    elif name == "info":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawLine(QPointF(12, 11), QPointF(12, 16.5))
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(12, 7.8), 1.2, 1.2)
    elif name == "music":
        p.drawLine(QPointF(9, 17), QPointF(9, 5.5))
        p.drawLine(QPointF(19, 15), QPointF(19, 3.5))
        p.drawLine(QPointF(9, 5.5), QPointF(19, 3.5))
        p.setBrush(color)
        p.drawEllipse(QPointF(6.6, 17.2), 2.6, 2.1)
        p.drawEllipse(QPointF(16.6, 15.2), 2.6, 2.1)
    elif name == "pause":
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(6.5, 5, 4, 14), 1, 1)
        p.drawRoundedRect(QRectF(13.5, 5, 4, 14), 1, 1)
    elif name in ("next", "prev"):
        if name == "prev":
            p.translate(24, 0)
            p.scale(-1, 1)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawPolygon(_poly((5.5, 5.5), (15, 12), (5.5, 18.5)))
        p.drawRoundedRect(QRectF(15.5, 5.5, 3, 13), 1, 1)
    elif name == "home":
        p.drawPolyline(_poly((3.5, 11.5), (12, 4), (20.5, 11.5)))
        p.drawPolyline(_poly((6, 9.5), (6, 20), (18, 20), (18, 9.5)))
        p.drawRect(QRectF(10, 14, 4, 6))
    elif name == "store":
        p.drawPolyline(_poly((4.5, 8), (19.5, 8), (18.5, 20.5), (5.5, 20.5), (4.5, 8)))
        path = QPainterPath()
        path.moveTo(8.5, 10.5)
        path.lineTo(8.5, 7)
        path.arcTo(QRectF(8.5, 3.5, 7, 7), 180, -180)
        path.lineTo(15.5, 10.5)
        p.drawPath(path)
    elif name == "download":
        p.drawLine(QPointF(12, 3.5), QPointF(12, 15))
        p.drawPolyline(_poly((7, 10.5), (12, 15.5), (17, 10.5)))
        p.drawPolyline(_poly((4, 15.5), (4, 20), (20, 20), (20, 15.5)))
    elif name == "font":
        p.drawPolyline(_poly((4, 20), (10, 4), (16, 20)))
        p.drawLine(QPointF(6.3, 14), QPointF(13.7, 14))
        p.drawLine(QPointF(17, 20), QPointF(21, 20))
    elif name == "power":
        path = QPainterPath()
        path.arcMoveTo(QRectF(4.5, 4.5, 15, 15), 120)
        path.arcTo(QRectF(4.5, 4.5, 15, 15), 120, 300)
        p.drawPath(path)
        p.drawLine(QPointF(12, 3), QPointF(12, 11))
    elif name == "sun":
        p.drawEllipse(QPointF(12, 12), 4.2, 4.2)
        import math
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(QPointF(12 + math.cos(a) * 7, 12 + math.sin(a) * 7),
                       QPointF(12 + math.cos(a) * 9.3, 12 + math.sin(a) * 9.3))
    elif name == "palette":
        path = QPainterPath()
        path.moveTo(12, 3.5)
        path.cubicTo(6.5, 3.5, 3.5, 7.5, 3.5, 12)
        path.cubicTo(3.5, 16.8, 7.2, 20.5, 11.5, 20.5)
        path.cubicTo(13.2, 20.5, 13.6, 19.2, 12.8, 18.2)
        path.cubicTo(12, 17.2, 12.6, 15.8, 14, 15.8)
        path.lineTo(16.5, 15.8)
        path.cubicTo(18.8, 15.8, 20.5, 14, 20.5, 11.6)
        path.cubicTo(20.5, 7, 16.6, 3.5, 12, 3.5)
        p.drawPath(path)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        for x, y in ((8, 11), (10.5, 7.4), (14.6, 7.4), (16.8, 11)):
            p.drawEllipse(QPointF(x, y), 1.35, 1.35)
    elif name == "mute":
        path = QPainterPath()
        path.addPolygon(_poly((4, 9.5), (8, 9.5), (12.5, 5.5), (12.5, 18.5), (8, 14.5), (4, 14.5)))
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(15.5, 9.5), QPointF(20.5, 14.5))
        p.drawLine(QPointF(20.5, 9.5), QPointF(15.5, 14.5))
    elif name == "volume":
        path = QPainterPath()
        path.addPolygon(_poly((4, 9.5), (8, 9.5), (12.5, 5.5), (12.5, 18.5), (8, 14.5), (4, 14.5)))
        path.closeSubpath()
        p.drawPath(path)
        arc = QPainterPath()
        arc.arcMoveTo(QRectF(10, 8, 7, 8), -50)
        arc.arcTo(QRectF(10, 8, 7, 8), -50, 100)
        arc.arcMoveTo(QRectF(10, 5, 10, 14), -55)
        arc.arcTo(QRectF(10, 5, 10, 14), -55, 110)
        p.drawPath(arc)
    elif name == "bolt":
        path = QPainterPath()
        path.addPolygon(_poly((13.5, 3), (5.5, 13.5), (11.5, 13.5), (10.5, 21), (18.5, 10.5), (12.5, 10.5)))
        path.closeSubpath()
        p.drawPath(path)
    elif name == "sliders":
        for y, x in ((7, 15), (12, 8.5), (17, 13)):
            p.drawLine(QPointF(4, y), QPointF(20, y))
            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 2.1, 2.1)
            p.setBrush(Qt.NoBrush)
    elif name == "rocket":
        path = QPainterPath()
        path.moveTo(12, 3)
        path.cubicTo(15.5, 6, 16, 10, 15, 15)
        path.lineTo(9, 15)
        path.cubicTo(8, 10, 8.5, 6, 12, 3)
        path.closeSubpath()
        p.drawPath(path)
        p.drawEllipse(QPointF(12, 9), 1.5, 1.5)
        p.drawLine(QPointF(9, 12.5), QPointF(6.5, 16))
        p.drawLine(QPointF(15, 12.5), QPointF(17.5, 16))
        p.drawLine(QPointF(10.5, 17.5), QPointF(10.5, 20))
        p.drawLine(QPointF(13.5, 17.5), QPointF(13.5, 20))
    elif name == "keyboard":
        p.drawRoundedRect(QRectF(3, 6.5, 18, 11), 2, 2)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        for y in (9.5, 12.2):
            for x in (6, 9, 12, 15, 18):
                p.drawRect(QRectF(x - 0.8, y - 0.7, 1.6, 1.4))
        p.drawRect(QRectF(8, 14.6, 8, 1.4))

    elif name == "wifi":
        for r in (4.0, 8.0, 12.0):                 # tre archi sopra un punto
            p.drawArc(QRectF(12 - r, 19 - r, 2 * r, 2 * r), 45 * 16, 90 * 16)
        p.setBrush(color)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(12, 18.5), 1.6, 1.6)
    elif name == "globe":
        p.drawEllipse(QPointF(12, 12), 8.5, 8.5)
        p.drawEllipse(QPointF(12, 12), 3.6, 8.5)
        p.drawLine(QPointF(3.5, 12), QPointF(20.5, 12))
        path = QPainterPath()
        path.moveTo(5, 7.5)
        path.quadTo(12, 9.5, 19, 7.5)
        path.moveTo(5, 16.5)
        path.quadTo(12, 14.5, 19, 16.5)
        p.drawPath(path)
    elif name == "bluetooth":
        path = QPainterPath()
        path.moveTo(7, 8)
        path.lineTo(17, 16)
        path.lineTo(12, 20.5)
        path.lineTo(12, 3.5)
        path.lineTo(17, 8)
        path.lineTo(7, 16)
        p.drawPath(path)


def _draw_cube(p: QPainter, r: QRectF, accent: str | None = None) -> None:
    """Logo: cubo isometrico con tre facce nei toni dell'accento."""
    s = r.width() / 24
    ox, oy = r.x(), r.y()

    def pt(x, y):
        return QPointF(ox + x * s, oy + y * s)

    top = QPolygonF([pt(12, 2.5), pt(20.5, 7.2), pt(12, 12), pt(3.5, 7.2)])
    left = QPolygonF([pt(3.5, 7.2), pt(12, 12), pt(12, 21.5), pt(3.5, 16.8)])
    right = QPolygonF([pt(12, 12), pt(20.5, 7.2), pt(20.5, 16.8), pt(12, 21.5)])
    p.setPen(Qt.NoPen)
    base = QColor(theme.ACCENT) if accent is None else QColor(accent)
    p.setBrush(base.lighter(145))
    p.drawPolygon(top)
    p.setBrush(base)
    p.drawPolygon(left)
    p.setBrush(base.darker(135))
    p.drawPolygon(right)


_PIXMAPS: dict = {}


WEATHER = {"sun": "partly"}     # icone del meteo: sempre i disegni del meteo, mai quelli del pacchetto


def pixmap(name: str, color: str | None = None, size: int = 20, dpr: float = 2.0) -> QPixmap:
    """Icona disegnata (in memoria: le righe e le tessere la chiedevano a ogni ridisegno)."""
    if name in WEATHER:
        import weather
        key = ("meteo", name, int(size), float(dpr))
        pm = _PIXMAPS.get(key)
        if pm is None:
            pm = _PIXMAPS[key] = weather.icon_pixmap(WEATHER[name], int(size), True, dpr)
        return pm
    color = color or theme.TEXT
    key = (name, str(color), int(size), float(dpr), PACK, id(DIR_PACK))
    pm = _PIXMAPS.get(key)
    if pm is None:
        if len(_PIXMAPS) > 600:
            _PIXMAPS.clear()
        pm = None
        if DIR_PACK is not None:
            f = DIR_PACK.icon(name)
            if f is not None:
                pm = _render_file(f, color, size, dpr, bool(DIR_PACK.meta.get("icons_tint", True)))
        pm = _PIXMAPS[key] = pm or _render(name, color, size, dpr)
    return pm


def _render(name: str, color, size: int, dpr: float) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 24, size / 24)
    # «Bollini»: il bollino lucido è solo per i tasti del controller (paint_button). Le icone dell'interfaccia
    # (play, pausa, cartelle…) restano disegni puliti nel colore del testo: non devono sembrare tasti da premere.
    _draw(name, p, QColor(color))
    p.end()
    return pm


def icon(name: str, color: str | None = None, size: int = 20) -> QIcon:
    color = color or theme.TEXT
    ic = QIcon()
    ic.addPixmap(pixmap(name, color, size), QIcon.Normal)
    ic.addPixmap(pixmap(name, theme.DISABLED, size), QIcon.Disabled)
    return ic


def app_icon() -> QIcon:
    ico = asset("qube.png")
    if ico.exists():
        return QIcon(str(ico))
    ic = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        ic.addPixmap(pixmap("cube", size=s, dpr=1.0))
    return ic


# --------------------------------------------------------------------------- tasti del controller
FACE = {"A": "#3fa34d", "B": "#d64541", "X": "#2f6fd6", "Y": "#e0a526"}
# senza controller collegato i suggerimenti mostrano i tasti della tastiera (main.py li accende e li spegne;
# main.KeyboardInput traduce questi tasti negli stessi comandi del controller)
KEYBOARD = False
KEY_LABELS = {"A": "Invio", "B": "Esc", "X": "X", "Y": "Y", "LB": "Q", "RB": "E", "LT": ",", "RT": ".",
              "View": "O", "Start": "M", "Guide": "G", "LS": "F", "RS": "R"}


# controller scelto nella configurazione iniziale (Impostazioni › Controller): xbox · playstation · nintendo ·
# generico. Con A/B o X/Y invertiti i suggerimenti mostrano il tasto da premere davvero (SWAP: "A" -> "B")
PAD = "xbox"
SWAP: dict = {}


def configure_pad(kind: str, swap_ab: bool, swap_xy: bool) -> None:
    global PAD
    PAD = kind if kind in ("xbox", "xbox360", "playstation", "nintendo", "generico") else "xbox"
    SWAP.clear()
    if swap_ab:
        SWAP.update(A="B", B="A")
    if swap_xy:
        SWAP.update(X="Y", Y="X")


# come si chiamano i tasti su ogni controller (quelli che non sono A B X Y)
PAD_NAMES = {
    "xbox": {"View": "View", "Start": "Menu", "Guide": "Guida"},
    "xbox360": {"View": "Back", "Start": "Start", "Guide": "Guide"},
    "playstation": {"View": "SHARE", "Start": "OPTIONS", "Guide": "Home", "LB": "L1", "RB": "R1", "LT": "L2",
                    "RT": "R2", "LS": "L3", "RS": "R3"},
    "nintendo": {"View": "−", "Start": "+", "Guide": "Home", "LB": "L", "RB": "R", "LT": "ZL", "RT": "ZR"},
    "generico": {"View": "Select", "Start": "Start", "Guide": "Home"},
}


def button_name(g: str) -> str:
    """Il nome del tasto g sul controller in uso («Start» → «Options» su PlayStation, «+» su Switch)."""
    if KEYBOARD:
        return KEY_LABELS.get(g, g)
    return PAD_NAMES.get(PAD, {}).get(g, g)


def pad_text(text: str) -> str:
    """Un testo che nomina i tasti (LB, RB, View, Start, Guide…) con i nomi del controller in uso."""
    if KEYBOARD:
        return keys_text_safe(text)
    names = PAD_NAMES.get(PAD, {})
    import re
    if SWAP:                                   # A/B invertiti: il testo dice il tasto da premere davvero
        text = re.sub(r"(?<![\w/])([ABXY])(?![\w/'’])", lambda m: SWAP.get(m.group(1), m.group(1)), text)
    return re.sub(r"(?<![\w/])(LB|RB|LT|RT|View|Start|Guide)(?![\w/])", lambda m: names.get(m.group(1), m.group(1)),
                  text)


def glyph(g: str) -> str:
    """La sigla da mostrare per il tasto g del controller (con la tastiera: il tasto corrispondente; anche le
    coppie come «LB RB» → «Q E»)."""
    if not KEYBOARD:
        if PAD == "playstation" and g in ("View", "Start"):
            return "\u2002\u2002" + PAD_NAMES["playstation"][g]   # spazio per la pillola, poi il nome
        return SWAP.get(g, g)
    if g in KEY_LABELS:
        return KEY_LABELS[g]
    sep = "/" if "/" in g else " "
    parts = g.split(sep)
    return sep.join(KEY_LABELS.get(x, x) for x in parts) if any(x in KEY_LABELS for x in parts) else g


key_label = glyph


def keys_text_safe(text: str) -> str:
    """Come keys_text, ma per testi in italiano qualsiasi: le lettere sole (A B X Y) si cambiano solo in «premi A»
    o «A per …» (non in «A ogni avvio»); le sigle lunghe (LB, RB, View…) sempre."""
    if not KEYBOARD:
        return text
    import re
    text = re.sub(r"(?<![\w/])(LB ?/ ?RB|LB RB|LT RT|LB|RB|LT|RT|View|Start|Guide)(?![\w/])",
                  lambda m: keys_text(m.group(0)), text)
    text = re.sub(r"\b(premi|Premi|tasto) ([ABXY])\b", lambda m: f"{m.group(1)} {KEY_LABELS[m.group(2)]}", text)
    return re.sub(r"(?<![\w])([ABXY]) (per|su) ", lambda m: f"{KEY_LABELS[m.group(1)]} {m.group(2)} ", text)


def keys_text(text: str) -> str:
    """Un testo di aiuto con i tasti del controller («A sceglie · B annulla», «LB RB 1 min») con i tasti della
    tastiera al loro posto quando il controller non c'è («Invio sceglie · Esc annulla», «Q E 1 min»)."""
    if not KEYBOARD:
        if SWAP:                       # A e B (o X e Y) invertiti: il testo dice il tasto da premere davvero
            import re
            return re.sub(r"(?<![\w/])([ABXY])(?![\w/])", lambda m: SWAP.get(m.group(1), m.group(1)), text)
        return text
    import re

    def sub(m):
        t = m.group(0)
        if "/" in t:
            return "/".join(KEY_LABELS.get(x.strip(), x) for x in t.split("/"))
        return " ".join(KEY_LABELS.get(x, x) for x in t.split(" "))
    return re.sub(r"(?<![\w/])(LB ?/ ?RB|LT ?/ ?RT|LB RB|LT RT|LB|RB|LT|RT|View|Start|Guide|[ABXY])(?![\w/])", sub, text)


def is_keycap(g: str) -> bool:
    """Il tasto g va disegnato come un tasto della tastiera (rettangolo con la sigla, non un bottone colorato)."""
    return KEYBOARD and (g in KEY_LABELS or any(x in KEY_LABELS for x in g.replace("/", " ").split(" ")))


def _ps_symbol(p, r, glyph: str, outline: bool) -> None:
    """Controller con i simboli al posto delle lettere: Qube non disegna i simboli dei produttori (marchi
    registrati) ma la posizione del tasto, quattro punti a rombo con quello da premere pieno."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPen
    pos = {"A": (0, 1), "B": (1, 0), "X": (-1, 0), "Y": (0, -1)}.get(glyph, (0, 1))
    h = r.height()
    c = r.center()
    d = h * 0.2
    dot = h * 0.085
    col = QColor("#ffffff")
    for dx, dy in ((0, 1), (1, 0), (-1, 0), (0, -1)):
        q = QPointF(c.x() + dx * d, c.y() + dy * d)
        if (dx, dy) == pos:
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawEllipse(q, dot * 1.35, dot * 1.35)
        else:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(col, max(1.0, h * 0.05)))
            p.drawEllipse(q, dot, dot)


def paint_button(p, r, glyph: str, ink=None, font=None) -> None:
    """Tasto del controller (A B X Y colorati, LB RB Start View… con la sigla) nello stile del pacchetto di
    icone: Linee (cerchio pieno, cornice), Sottili (solo contorno), Marcate (pieni e spessi), Squadrate
    (quadrati, angoli vivi), Bollini (lucidi come i tasti della Xbox 360)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPen
    import theme
    with theme.unscaled():              # i tasti hanno la forma del pacchetto, non quella scelta per le tessere
        _paint_button(p, r, glyph, ink, font)


def _paint_button(p, r, glyph, ink, font) -> None:
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPen
    import theme
    ink = QColor(ink or theme.TEXT)
    keycap = is_keycap(glyph)
    if keycap:
        glyph = key_label(glyph)
    else:
        glyph = SWAP.get(glyph, glyph)        # A/B o X/Y invertiti nella configurazione
    face = glyph in FACE and not keycap
    h = r.height()
    if not keycap and (glyph == "Guide" or glyph in ("View", "Back", "Start", "Menu") and PAD != "generico"):
        _paint_system(p, r, "View" if glyph == "Back" else "Start" if glyph == "Menu" else glyph, ink)
        return
    if glyph.startswith("D:"):                 # croce direzionale intera, illuminati solo i lati da premere
        _paint_dpad(p, r, set(glyph[2:].split(",")))
        return
    if not keycap and glyph in ("LB", "RB", "LT", "RT"):
        _paint_shoulder(p, r, glyph, ink, font)      # dorsali e grilletti: la loro forma, non un tondo
        return
    if not keycap and not face:                # LB → L1 su PlayStation, L su Switch
        glyph = PAD_NAMES.get(PAD, {}).get(glyph, glyph)
    p.save()
    p.setRenderHint(p.RenderHint.Antialiasing)
    p.setFont(font or theme.font_px(max(7, int(h * (0.55 if face else 0.5))), QFont.Bold))
    if keycap or (not face and len(glyph) > 2):   # la sigla deve stare nel riquadro (es. «Invio», «Start»)
        from PySide6.QtGui import QFontMetricsF
        f = QFont(p.font())
        size = f.pixelSize() if f.pixelSize() > 0 else max(7, int(h * 0.5))
        while size > 6 and QFontMetricsF(f).horizontalAdvance(glyph) > r.width() - h * 0.3:
            size -= 1
            f.setPixelSize(size)
        p.setFont(f)
    rad = h / 2 if face else h * 0.24
    if PACK == "squadrate" and not face:     # A B X Y restano tondi come sul controller: si squadrano solo i tasti
        rad = 0.0                            # che sull'hardware sono rettangolari
    shape = QRectF(r)
    if face:
        col = QColor(FACE[glyph])
        text = QColor("#ffffff")
        if PAD in ("nintendo", "playstation"):  # Switch e PlayStation: tasti scuri (su PS il simbolo è colorato)
            col = QColor("#3a3d42")
        elif PAD == "xbox":                    # Xbox One / Series: tasti neri lucidi con la lettera colorata
            text = QColor(col).lighter(125)
            col = QColor("#24272b")
        glossy = PACK == "bollini" or PAD == "xbox"
        if PACK == "sottili" and PAD != "xbox":
            p.setPen(QPen(col, max(1.2, h * 0.07)))
            p.setBrush(Qt.NoBrush)
            text = col
            shape = r.adjusted(h * 0.04, h * 0.04, -h * 0.04, -h * 0.04)
        elif PACK == "marcate":
            p.setPen(QPen(col.darker(150), max(1.5, h * 0.1)))
            p.setBrush(col)
        elif glossy:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, col.lighter(145 if PAD != "xbox" else 190))
            g.setColorAt(0.5, col)
            g.setColorAt(1, col.darker(135))
            p.setPen(QPen(col.darker(170), max(1.0, h * 0.04)))
            p.setBrush(g)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(col)
        p.drawRoundedRect(shape, rad, rad)
        if glossy:                             # riflesso in alto, come sul controller
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 70))
            p.drawEllipse(QRectF(r.x() + h * 0.2, r.y() + h * 0.08, h * 0.6, h * 0.34))
        if PAD == "playstation":
            _ps_symbol(p, r, glyph, True)
        else:
            p.setPen(text)
            p.drawText(r, Qt.AlignCenter, glyph)
        p.restore()
        return
    if PACK in ("marcate", "bollini"):         # pieni: sigla nel colore del fondo
        if PACK == "bollini":
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor("#e9edf0"))
            g.setColorAt(1, QColor("#9aa3ab"))
            p.setBrush(g)
            p.setPen(QPen(QColor("#5d666e"), 1))
            text = QColor("#1d2226")
            rad = h / 2
        else:
            p.setBrush(ink)
            p.setPen(Qt.NoPen)
            text = QColor(theme.BG) if ink == QColor(theme.TEXT) else QColor("#000000")
        p.drawRoundedRect(r, rad, rad)
        p.setPen(text)
    else:
        p.setPen(QPen(ink, max(1.0, h * (0.05 if PACK == "sottili" else 0.08))))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), rad, rad)
        p.setPen(ink)
    p.drawText(r, Qt.AlignCenter, glyph)
    p.restore()


def _paint_system(p, r, glyph: str, ink) -> None:
    """View / Start / Guide disegnati come sul controller in uso: Xbox Series (due finestre, tre righe, logo),
    Xbox 360 (frecce Back e Start, anello Guide), PlayStation (Share, Options, tasto PS), Switch (−, +, casetta)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainterPath, QPen, QPolygonF
    import theme
    h = min(r.width(), r.height())
    c = r.center()
    p.save()
    p.setRenderHint(p.RenderHint.Antialiasing)
    dark = QColor(ink) if ink is not None else QColor(theme.TEXT)
    # fondo: tondo (o pillola su PlayStation per Share e Options)
    pill = PAD == "playstation" and glyph in ("View", "Start")
    label = ""
    if pill and r.width() > r.height() * 1.3:  # spazio largo (barre dei comandi): pillola e nome accanto
        h = r.height()
        c = QPointF(r.x() + h * 0.25, r.center().y())
        label = PAD_NAMES["playstation"][glyph]
    if pill:                                   # Share e Options: pillola verticale nera, senza simboli
        body = QRectF(c.x() - h * 0.2, c.y() - h * 0.46, h * 0.4, h * 0.92)
    else:
        body = QRectF(c.x() - h / 2, c.y() - h / 2, h, h)
    g = QLinearGradient(body.topLeft(), body.bottomLeft())
    if glyph == "Guide" or pill:               # Guide (il cubo) e Share/Options: sempre neri
        g.setColorAt(0, QColor("#4a4e55"))
        g.setColorAt(1, QColor("#16181b"))
    elif PAD in ("xbox", "xbox360"):
        g.setColorAt(0, QColor("#f2f4f5"))
        g.setColorAt(1, QColor("#c3c8cc"))
    else:
        g.setColorAt(0, QColor("#4a4e55"))
        g.setColorAt(1, QColor("#26292d"))
    p.setPen(QPen(QColor(0, 0, 0, 110), max(1.0, h * 0.04)))
    p.setBrush(g)
    rad = body.width() / 2
    p.drawRoundedRect(body, rad, rad)
    light = PAD in ("xbox", "xbox360")
    fg = QColor("#2a2e33") if light else QColor("#f2f2f2")
    lw = max(1.2, h * 0.075)
    pen = QPen(fg, lw, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    u = h / 100
    if glyph == "Guide":                       # il tasto Guide (Xbox, PS, Home…) è il cubo di Qube
        import brand
        brand.paint_cube(p, QPointF(c.x(), c.y() + 2 * u), h * 0.56)
        p.restore()
        return
    if PAD == "xbox":
        if glyph == "View":                    # due finestre sovrapposte
            p.drawRoundedRect(QRectF(c.x() - 24 * u, c.y() - 20 * u, 30 * u, 24 * u), 4 * u, 4 * u)
            p.setBrush(QColor("#e9ecee"))
            p.drawRoundedRect(QRectF(c.x() - 6 * u, c.y() - 4 * u, 30 * u, 24 * u), 4 * u, 4 * u)
        elif glyph == "Start":                 # tre righe
            for dy in (-14, 0, 14):
                p.drawLine(QPointF(c.x() - 20 * u, c.y() + dy * u), QPointF(c.x() + 20 * u, c.y() + dy * u))
        else:                                  # logo: sfera con la X
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#2a2e33"))
            p.drawEllipse(c, 36 * u, 36 * u)
            p.setPen(QPen(QColor("#f2f4f5"), max(1.2, h * 0.1), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c.x() - 20 * u, c.y() - 22 * u), QPointF(c.x() + 20 * u, c.y() + 22 * u))
            p.drawLine(QPointF(c.x() + 20 * u, c.y() - 22 * u), QPointF(c.x() - 20 * u, c.y() + 22 * u))
    elif PAD == "xbox360":
        if glyph in ("View", "Start"):         # Back ◀ e Start ▶
            p.setPen(Qt.NoPen)
            p.setBrush(fg)
            sx = -1 if glyph == "View" else 1
            p.drawPolygon(QPolygonF([QPointF(c.x() + sx * 22 * u, c.y()), QPointF(c.x() - sx * 14 * u, c.y() - 20 * u),
                                     QPointF(c.x() - sx * 14 * u, c.y() + 20 * u)]))
        else:                                  # Guide: anello verde con la X lucida
            p.setPen(QPen(QColor("#5dc21e"), max(1.5, h * 0.1)))
            p.setBrush(QColor("#d9dee2"))
            p.drawEllipse(c, 38 * u, 38 * u)
            p.setPen(QPen(QColor("#3c4248"), max(1.2, h * 0.09), Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(c.x() - 18 * u, c.y() - 18 * u), QPointF(c.x() + 18 * u, c.y() + 18 * u))
            p.drawLine(QPointF(c.x() + 18 * u, c.y() - 18 * u), QPointF(c.x() - 18 * u, c.y() + 18 * u))
    elif PAD == "playstation":
        p.setPen(Qt.NoPen)                     # riflesso sulla pillola, come sul controller
        p.setBrush(QColor(255, 255, 255, 45))
        p.drawRoundedRect(QRectF(body.x() + body.width() * 0.2, body.y() + body.height() * 0.06,
                                 body.width() * 0.6, body.height() * 0.3), body.width() * 0.3, body.width() * 0.3)
        if label:
            from PySide6.QtGui import QFontMetricsF
            f = theme.font_px(max(6, int(h * 0.42)), QFont.Bold)
            tr = QRectF(body.right() + h * 0.18, r.y(), r.right() - body.right() - h * 0.18, r.height())
            size = f.pixelSize()
            while size > 6 and QFontMetricsF(f).horizontalAdvance(label) > tr.width() + 1:
                size -= 1
                f.setPixelSize(size)
            p.setFont(f)
            p.setPen(QColor(ink) if ink is not None else QColor(theme.TEXT))
            p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, label)
    else:                                      # Switch
        if glyph in ("View", "Start"):         # − e +
            p.drawLine(QPointF(c.x() - 22 * u, c.y()), QPointF(c.x() + 22 * u, c.y()))
            if glyph == "Start":
                p.drawLine(QPointF(c.x(), c.y() - 22 * u), QPointF(c.x(), c.y() + 22 * u))
        else:                                  # Home: casetta
            path = QPainterPath(QPointF(c.x() - 22 * u, c.y() - 2 * u))
            path.lineTo(QPointF(c.x(), c.y() - 24 * u))
            path.lineTo(QPointF(c.x() + 22 * u, c.y() - 2 * u))
            path.moveTo(QPointF(c.x() - 15 * u, c.y() - 8 * u))
            path.lineTo(QPointF(c.x() - 15 * u, c.y() + 20 * u))
            path.lineTo(QPointF(c.x() + 15 * u, c.y() + 20 * u))
            path.lineTo(QPointF(c.x() + 15 * u, c.y() - 8 * u))
            p.drawPath(path)
    p.restore()


def _paint_shoulder(p, r, glyph: str, ink, font) -> None:
    """LB/RB: dorsale largo e basso, smussato verso l'esterno. LT/RT: grilletto alto con la cima arrotondata.
    Sigla del controller in uso (L1, ZR…)."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainterPath, QPen
    import theme
    label = PAD_NAMES.get(PAD, {}).get(glyph, glyph)
    h = r.height()
    c = r.center()
    left = glyph in ("LB", "LT")
    if glyph in ("LB", "RB"):
        w, hh = min(r.width(), h * 1.25), h * 0.62
        body = QRectF(c.x() - w / 2, c.y() - hh / 2, w, hh)
        big, small = hh * 0.62, hh * 0.18
        path = QPainterPath()
        x0, y0, x1, y1 = body.left(), body.top(), body.right(), body.bottom()
        # angolo alto esterno molto arrotondato (la spalla del controller), gli altri appena
        tl, tr = (big, small) if left else (small, big)
        path.moveTo(x0 + tl, y0)
        path.lineTo(x1 - tr, y0)
        path.quadTo(x1, y0, x1, y0 + tr)
        path.lineTo(x1, y1 - small)
        path.quadTo(x1, y1, x1 - small, y1)
        path.lineTo(x0 + small, y1)
        path.quadTo(x0, y1, x0, y1 - small)
        path.lineTo(x0, y0 + tl)
        path.quadTo(x0, y0, x0 + tl, y0)
    else:
        w, hh = h * 0.74, h * 0.96
        body = QRectF(c.x() - w / 2, c.y() - hh / 2, w, hh)
        x0, y0, x1, y1 = body.left(), body.top(), body.right(), body.bottom()
        small = w * 0.16
        path = QPainterPath()
        path.moveTo(x0, y1 - small)
        path.lineTo(x0, y0 + w * 0.45)
        path.cubicTo(x0, y0 - w * 0.05, x1, y0 - w * 0.05, x1, y0 + w * 0.45)   # cima tonda del grilletto
        path.lineTo(x1, y1 - small)
        path.quadTo(x1, y1, x1 - small, y1)
        path.lineTo(x0 + small, y1)
        path.quadTo(x0, y1, x0, y1 - small)
    p.save()
    p.setRenderHint(p.RenderHint.Antialiasing)
    ink = QColor(ink or theme.TEXT)
    if PACK in ("bollini", "marcate"):
        if PACK == "bollini":
            g = QLinearGradient(body.topLeft(), body.bottomLeft())
            dark = PAD in ("xbox", "playstation", "nintendo")
            g.setColorAt(0, QColor("#5a5f66") if dark else QColor("#eef1f3"))
            g.setColorAt(1, QColor("#1f2226") if dark else QColor("#9aa3ab"))
            p.setBrush(g)
            p.setPen(QPen(QColor("#15171a") if dark else QColor("#5d666e"), max(1.0, h * 0.03)))
            text = QColor("#f2f4f5") if dark else QColor("#1d2226")
        else:
            p.setBrush(ink)
            p.setPen(Qt.NoPen)
            text = QColor(theme.BG) if ink == QColor(theme.TEXT) else QColor("#000000")
        p.drawPath(path)
        if PACK == "bollini":                  # riflesso
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 55))
            p.drawRoundedRect(QRectF(body.x() + body.width() * 0.14, body.y() + body.height() * 0.08,
                                     body.width() * 0.72, body.height() * 0.3), body.height() * 0.15,
                              body.height() * 0.15)
    else:
        p.setPen(QPen(ink, max(1.0, h * (0.05 if PACK == "sottili" else 0.08))))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        text = ink
    f = QFont(font) if font is not None else theme.font_px(max(6, int(h * 0.36)), QFont.Bold)
    size = f.pixelSize() if f.pixelSize() > 0 else max(6, int(h * 0.36))
    while size > 6 and QFontMetricsF(f).horizontalAdvance(label) > body.width() - h * 0.12:
        size -= 1
        f.setPixelSize(size)
    p.setFont(f)
    p.setPen(text)
    tr = QRectF(body)
    if glyph in ("LT", "RT"):
        tr.adjust(0, body.height() * 0.18, 0, 0)
    p.drawText(tr, Qt.AlignCenter, label)
    p.restore()


def _paint_dpad(p, r, lit: set) -> None:
    """Croce direzionale: i bracci in lit (up, down, left, right) nel colore d'accento, gli altri scuri."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QLinearGradient, QPainterPath, QPen, QPolygonF
    import theme
    h = min(r.width(), r.height())
    c = r.center()
    arm = h * 0.34                     # larghezza di un braccio
    half = h / 2
    acc = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
    p.save()
    p.setRenderHint(p.RenderHint.Antialiasing)
    cross = QPainterPath()
    cross.setFillRule(Qt.WindingFill)          # i due bracci si sommano (niente buco al centro)
    cross.addRoundedRect(QRectF(c.x() - arm / 2, c.y() - half, arm, h), arm * 0.22, arm * 0.22)
    cross.addRoundedRect(QRectF(c.x() - half, c.y() - arm / 2, h, arm), arm * 0.22, arm * 0.22)
    cross = cross.simplified()
    g = QLinearGradient(QPointF(c.x(), c.y() - half), QPointF(c.x(), c.y() + half))
    g.setColorAt(0, QColor("#5a5f66"))
    g.setColorAt(1, QColor("#1f2226"))
    p.setPen(QPen(QColor("#15171a"), max(1.0, h * 0.025)))
    p.setBrush(g)
    p.drawPath(cross)
    arms = {"up": QRectF(c.x() - arm / 2, c.y() - half, arm, half - arm / 2),
            "down": QRectF(c.x() - arm / 2, c.y() + arm / 2, arm, half - arm / 2),
            "left": QRectF(c.x() - half, c.y() - arm / 2, half - arm / 2, arm),
            "right": QRectF(c.x() + arm / 2, c.y() - arm / 2, half - arm / 2, arm)}
    for name, ar in arms.items():
        on = name in lit
        if on:                          # braccio illuminato
            p.save()
            p.setClipPath(cross)
            lg = QLinearGradient(ar.topLeft(), ar.bottomLeft())
            lg.setColorAt(0, acc.lighter(140))
            lg.setColorAt(1, acc.darker(110))
            p.fillRect(ar.adjusted(-1, -1, 1, 1), lg)
            p.restore()
        # freccina su ogni braccio
        ac = ar.center()
        t = arm * 0.2
        pts = {"up": [(0, -t), (-t, t * 0.6), (t, t * 0.6)], "down": [(0, t), (-t, -t * 0.6), (t, -t * 0.6)],
               "left": [(-t, 0), (t * 0.6, -t), (t * 0.6, t)], "right": [(t, 0), (-t * 0.6, -t), (-t * 0.6, t)]}[name]
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff") if on else QColor(255, 255, 255, 90))
        p.drawPolygon(QPolygonF([QPointF(ac.x() + x, ac.y() + y) for x, y in pts]))
    p.setPen(Qt.NoPen)                  # riflesso
    p.setBrush(QColor(255, 255, 255, 35))
    p.drawRoundedRect(QRectF(c.x() - arm / 2 + arm * 0.12, c.y() - half + h * 0.04, arm * 0.76, h * 0.18),
                      arm * 0.15, arm * 0.15)
    p.restore()
