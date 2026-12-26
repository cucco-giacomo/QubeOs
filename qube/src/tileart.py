"""Illustrazioni delle tessere senza immagine (impostazioni, Store, app): un disegno che racconta il sottomenu
nascosto dietro la tessera, nei colori dello stile. Sulla tessera scelta si anima (tavolozza che gira,
equalizzatore, onde del Wi-Fi, grafico che scorre…); sulle altre resta ferma, così non costa nulla.

paint(p, r, tile, ink, t): r è la tessera intera, ink il colore delle icone dello stile, t il tempo in secondi
(None = fermo). Il disegno sta nella metà alta a destra, lontano dal titolo in basso a sinistra."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen

import theme

# icona della tessera -> motivo
MOTIFS = {
    "palette": "palette", "font": "font", "image": "picture", "monitor": "display", "volume": "audio",
    "music": "audio", "play": "audio", "gamepad": "controller", "sliders": "sliders", "wifi": "wifi",
    "bluetooth": "wifi", "bolt": "graph", "info": "rings", "power": "power", "library": "grid",
    "rocket": "rocket", "cube": "blocks", "tv": "screen", "film": "screen", "sun": "weather", "store": "bag",
    "gear": "gear", "users": "rings", "globe": "rings",
}


def _a(c, alpha: int) -> QColor:
    c = QColor(c)
    c.setAlpha(max(0, min(255, alpha)))
    return c


KEYS = {"appearance": "canvas", "look:all": "canvas"}     # motivi per voce precisa, prima di quelli per icona


def animated(tile) -> bool:
    return tile.kind == "action" and (tile.key in KEYS or (tile.icon or "") in MOTIFS)


def paint(p: QPainter, r: QRectF, tile, ink, t: float | None) -> None:
    motif = KEYS.get(tile.key) or MOTIFS.get(tile.icon or "")
    if motif is None:
        return
    import skin
    ink = QColor(ink)
    acc = QColor(theme.ACCENT)
    k = skin.kind()
    live = t is not None
    t = t or 0.0
    # zona del disegno: in alto a destra, quadrata
    s = min(r.height() * 0.62, r.width() * 0.5)
    box = QRectF(r.right() - s - r.height() * 0.08, r.y() + r.height() * 0.08, s, s)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    base = 120 if live else 80                 # sulla tessera scelta un po' più acceso
    if k == "print":
        base = int(base * 0.8)
    globals()["_" + motif](p, box, ink, acc, t, base, k)
    p.restore()


def _pen(c, w, cap=Qt.RoundCap):
    return QPen(c, w, Qt.SolidLine, cap, Qt.RoundJoin)


# --------------------------------------------------------------------------- motivi
def _palette(p, b, ink, acc, t, a, k):
    """Campioni di colore che girano attorno a un centro, nei toni del colore principale."""
    c = b.center()
    rad = b.width() * 0.3
    for i in range(6):
        ang = t * 0.6 + i * math.pi / 3
        hue = (acc.hsvHue() + i * 50) % 360 if acc.hsvHue() >= 0 else i * 60
        col = QColor.fromHsv(hue, 150 if k != "print" else 40, 255)
        col.setAlpha(a + 40)
        d = b.width() * (0.17 + 0.03 * math.sin(t * 2 + i))
        p.setPen(_pen(_a(ink, a), max(1.0, b.width() / 90)))
        p.setBrush(col)
        p.drawEllipse(QPointF(c.x() + math.cos(ang) * rad, c.y() + math.sin(ang) * rad), d / 2, d / 2)


def _canvas(p, b, ink, acc, t, a, k):
    """Aspetto: una tela sul cavalletto, solo linee nel colore delle icone dello stile; un segno di
    pennello ci si disegna sopra e ricomincia."""
    w = max(1.2, b.width() / 40)
    tela = QRectF(b.x() + b.width() * 0.2, b.y() + b.height() * 0.06, b.width() * 0.6, b.height() * 0.5)
    p.setPen(_pen(_a(ink, a + 30), w))
    p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(tela.left() + tela.width() * 0.22, tela.bottom()), QPointF(b.x() + b.width() * 0.26, b.bottom()))
    p.drawLine(QPointF(tela.right() - tela.width() * 0.22, tela.bottom()), QPointF(b.right() - b.width() * 0.26, b.bottom()))
    p.drawRect(tela)
    inner = tela.adjusted(tela.width() * 0.16, tela.height() * 0.3, -tela.width() * 0.16, -tela.height() * 0.3)
    prog = min(1.0, (t % 4.0) / 2.6) if t else 1.0
    path = QPainterPath(QPointF(inner.left(), inner.center().y()))
    n = 24
    for j in range(1, int(n * prog) + 1):
        x = inner.left() + inner.width() * j / n
        path.lineTo(x, inner.center().y() - math.sin(j / n * 2 * math.pi) * inner.height() * 0.5)
    p.setPen(_pen(_a(ink, a + 70), w * 1.6))
    p.drawPath(path)


def _font(p, b, ink, acc, t, a, k):
    f = theme.font_px(int(b.height() * 0.62))
    f.setFamily(theme.TITLE_FAMILY)
    p.setFont(f)
    p.setPen(_a(ink, a))
    dy = math.sin(t * 1.5) * b.height() * 0.04
    p.drawText(b.translated(0, dy), Qt.AlignCenter, "Aa")


def _picture(p, b, ink, acc, t, a, k):
    """Paesaggio: colline e sole che sorge."""
    fr = b.adjusted(b.width() * 0.05, b.height() * 0.15, -b.width() * 0.05, -b.height() * 0.15)
    p.setPen(_pen(_a(ink, a), max(1.0, b.width() / 60)))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(fr, theme.radius(b.width() * 0.05), theme.radius(b.width() * 0.05))
    p.setClipRect(fr)
    sun_y = fr.bottom() - fr.height() * (0.35 + 0.2 * (0.5 + 0.5 * math.sin(t * 0.8)))
    p.setPen(Qt.NoPen)
    p.setBrush(_a(ink, a))
    p.drawEllipse(QPointF(fr.x() + fr.width() * 0.7, sun_y), fr.height() * 0.12, fr.height() * 0.12)
    hill = QPainterPath(QPointF(fr.left(), fr.bottom()))
    for i in range(21):
        x = fr.left() + fr.width() * i / 20
        hill.lineTo(x, fr.bottom() - fr.height() * (0.25 + 0.12 * math.sin(i * 0.6 + t * 0.4)))
    hill.lineTo(fr.right(), fr.bottom())
    p.setBrush(_a(ink, a - 30))
    p.drawPath(hill)


def _display(p, b, ink, acc, t, a, k):
    """Monitor con una riga di luce che scorre."""
    sc = QRectF(b.x() + b.width() * 0.08, b.y() + b.height() * 0.14, b.width() * 0.84, b.height() * 0.54)
    w = max(1.0, b.width() / 45)
    p.setPen(_pen(_a(ink, a), w))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(sc, theme.radius(w * 2), theme.radius(w * 2))
    p.drawLine(QPointF(b.center().x(), sc.bottom()), QPointF(b.center().x(), sc.bottom() + b.height() * 0.12))
    p.drawLine(QPointF(b.center().x() - b.width() * 0.18, sc.bottom() + b.height() * 0.12),
               QPointF(b.center().x() + b.width() * 0.18, sc.bottom() + b.height() * 0.12))
    y = sc.top() + sc.height() * ((t * 0.5) % 1.0)
    g = QLinearGradient(0, y - sc.height() * 0.25, 0, y)
    g.setColorAt(0, _a(ink, 0))
    g.setColorAt(1, _a(ink, a // 2))
    p.save()
    p.setClipRect(sc.adjusted(w, w, -w, -w))
    p.fillRect(QRectF(sc.x(), y - sc.height() * 0.25, sc.width(), sc.height() * 0.25), g)
    p.restore()


def _audio(p, b, ink, acc, t, a, k):
    """Equalizzatore."""
    n = 7
    bw = b.width() / (n * 1.6)
    p.setPen(Qt.NoPen)
    for i in range(n):
        v = 0.25 + 0.75 * abs(math.sin(t * (1.6 + i * 0.37) + i * 1.3)) if t else 0.3 + 0.6 * abs(math.sin(i * 1.1))
        h = b.height() * 0.8 * v
        x = b.x() + b.width() * 0.08 + i * bw * 1.6
        p.setBrush(_a(ink, a))
        p.drawRoundedRect(QRectF(x, b.bottom() - b.height() * 0.1 - h, bw, h),
                          theme.radius(bw / 2), theme.radius(bw / 2))


def _controller(p, b, ink, acc, t, a, k):
    """Controller con i quattro tasti che si accendono a turno."""
    import icons
    s = b.width() * 0.95
    body = QRectF(b.center().x() - s / 2, b.center().y() - s * 0.3, s, s * 0.6)
    path = QPainterPath()
    path.addRoundedRect(body, s * 0.22, s * 0.22)
    p.setPen(_pen(_a(ink, a), max(1.0, s / 50)))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    # croce
    cx, cy = body.x() + s * 0.27, body.center().y()
    arm = s * 0.08
    p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
    p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
    lit = int(t * 2.2) % 4 if t else -1
    bx, by, d = body.right() - s * 0.27, body.center().y(), s * 0.075
    for i, (dx, dy, letter) in enumerate(((0, 1, "A"), (1, 0, "B"), (-1, 0, "X"), (0, -1, "Y"))):
        col = QColor(icons.FACE[letter])
        col.setAlpha(255 if i == lit else a + 40)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        rr = d * (1.25 if i == lit else 1.0)
        p.drawEllipse(QPointF(bx + dx * d * 1.6, by + dy * d * 1.6), rr * 0.6, rr * 0.6)


def _sliders(p, b, ink, acc, t, a, k):
    p.setPen(_pen(_a(ink, a), max(1.0, b.width() / 50)))
    for i in range(3):
        y = b.y() + b.height() * (0.25 + i * 0.25)
        p.drawLine(QPointF(b.x() + b.width() * 0.1, y), QPointF(b.right() - b.width() * 0.1, y))
        x = b.x() + b.width() * (0.5 + 0.32 * math.sin(t * (0.9 + i * 0.4) + i * 2))
        p.setBrush(_a(ink, a + 60))
        p.drawEllipse(QPointF(x, y), b.width() * 0.06, b.width() * 0.06)


def _wifi(p, b, ink, acc, t, a, k):
    """Archi del Wi-Fi che si accendono dal centro verso l'esterno."""
    c = QPointF(b.center().x(), b.bottom() - b.height() * 0.15)
    w = max(1.5, b.width() / 22)
    p.setBrush(_a(ink, a + 40))
    p.setPen(Qt.NoPen)
    p.drawEllipse(c, w, w)
    p.setBrush(Qt.NoBrush)
    for i in range(1, 4):
        phase = (t * 1.2 - i * 0.25) % 1.0 if t else 1.0
        alpha = int(a * (0.35 + 0.65 * (1 - phase))) if t else a
        rr = b.width() * 0.16 * i
        p.setPen(_pen(_a(ink, alpha), w))
        p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr), 45 * 16, 90 * 16)


def _graph(p, b, ink, acc, t, a, k):
    """Grafico delle prestazioni che scorre."""
    p.setPen(_pen(_a(ink, a // 2), max(1.0, b.width() / 120)))
    for i in range(4):
        y = b.y() + b.height() * (0.2 + i * 0.2)
        p.drawLine(QPointF(b.x(), y), QPointF(b.right(), y))
    path = QPainterPath()
    n = 24
    for i in range(n + 1):
        x = b.x() + b.width() * i / n
        v = 0.5 + 0.3 * math.sin(i * 0.7 + t * 2.0) + 0.12 * math.sin(i * 1.9 - t * 3.1)
        pt = QPointF(x, b.y() + b.height() * (0.85 - v * 0.7))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    p.setPen(_pen(_a(ink, a + 40), max(1.5, b.width() / 40)))
    p.drawPath(path)


def _rings(p, b, ink, acc, t, a, k):
    c = b.center()
    for i in range(3):
        rr = b.width() * (0.15 + i * 0.13)
        p.setPen(_pen(_a(ink, a - i * 20), max(1.0, b.width() / 45)))
        start = int((t * (40 + i * 25) * (1 if i % 2 else -1)) * 16)
        p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr), start, 250 * 16)


def _power(p, b, ink, acc, t, a, k):
    c = b.center()
    rr = b.width() * 0.32
    w = max(1.5, b.width() / 22)
    p.setPen(_pen(_a(ink, a), w))
    p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr), 120 * 16, 300 * 16)
    p.drawLine(QPointF(c.x(), c.y() - rr * 1.15), QPointF(c.x(), c.y() - rr * 0.1))
    if t:
        glow = 0.5 + 0.5 * math.sin(t * 2.5)
        p.setPen(_pen(_a(ink, int(a * glow)), w * 0.6))
        r2 = rr * 1.35
        p.drawEllipse(c, r2, r2)


def _grid(p, b, ink, acc, t, a, k):
    """Libreria: copertine in griglia che si accendono a onda."""
    n = 3
    g = b.width() * 0.06
    cw = (b.width() - g * (n - 1)) / n
    ch = (b.height() * 0.9 - g * (n - 1)) / n
    p.setPen(Qt.NoPen)
    for i in range(n * n):
        x, y = i % n, i // n
        lit = 0.5 + 0.5 * math.sin(t * 2.4 - (x + y) * 0.9) if t else 0.4
        p.setBrush(_a(ink, int(a * (0.45 + 0.55 * lit))))
        p.drawRoundedRect(QRectF(b.x() + x * (cw + g), b.y() + y * (ch + g), cw, ch),
                          theme.radius(cw * 0.1), theme.radius(cw * 0.1))


def _rocket(p, b, ink, acc, t, a, k):
    c = b.center()
    dy = math.sin(t * 3) * b.height() * 0.04
    s = b.width() * 0.5
    body = QPainterPath()
    body.moveTo(c.x(), c.y() - s * 0.75 + dy)
    body.cubicTo(c.x() + s * 0.32, c.y() - s * 0.4 + dy, c.x() + s * 0.26, c.y() + s * 0.25 + dy,
                 c.x() + s * 0.18, c.y() + s * 0.4 + dy)
    body.lineTo(c.x() - s * 0.18, c.y() + s * 0.4 + dy)
    body.cubicTo(c.x() - s * 0.26, c.y() + s * 0.25 + dy, c.x() - s * 0.32, c.y() - s * 0.4 + dy,
                 c.x(), c.y() - s * 0.75 + dy)
    p.setPen(_pen(_a(ink, a + 30), max(1.0, s / 25)))
    p.setBrush(Qt.NoBrush)
    p.drawPath(body)
    p.drawEllipse(QPointF(c.x(), c.y() - s * 0.2 + dy), s * 0.1, s * 0.1)
    for i in range(4):                         # scia
        ph = (t * 2 + i * 0.25) % 1.0 if t else i * 0.25
        p.setPen(Qt.NoPen)
        p.setBrush(_a(ink, int(a * (1 - ph))))
        p.drawEllipse(QPointF(c.x() + math.sin(i * 2.1) * s * 0.08, c.y() + s * (0.5 + ph * 0.5) + dy),
                      s * 0.08 * (1 - ph * 0.5), s * 0.08 * (1 - ph * 0.5))


def _blocks(p, b, ink, acc, t, a, k):
    """Cubetti isometrici che rimbalzano (Minecraft)."""
    s = b.width() * 0.26
    for i, (ox, oy) in enumerate(((0, 0.18), (-0.62, 0.52), (0.62, 0.52), (0, 0.86))):
        bob = math.sin(t * 2.2 + i * 1.4) * s * 0.12 if t else 0
        cx, cy = b.center().x() + ox * s, b.y() + oy * b.height() * 0.8 + bob
        top = QPainterPath()
        top.moveTo(cx, cy - s * 0.5)
        top.lineTo(cx + s * 0.55, cy - s * 0.22)
        top.lineTo(cx, cy + s * 0.06)
        top.lineTo(cx - s * 0.55, cy - s * 0.22)
        top.closeSubpath()
        side = QPainterPath()
        side.moveTo(cx - s * 0.55, cy - s * 0.22)
        side.lineTo(cx, cy + s * 0.06)
        side.lineTo(cx, cy + s * 0.6)
        side.lineTo(cx - s * 0.55, cy + s * 0.32)
        side.closeSubpath()
        p.setPen(_pen(_a(ink, a), max(1.0, s / 25)))
        p.setBrush(_a(ink, a // 2))
        p.drawPath(top)
        p.setBrush(_a(ink, a // 4))
        p.drawPath(side)
        p.drawPath(QPainterPath(side).translated(0, 0).toReversed())


def _screen(p, b, ink, acc, t, a, k):
    sc = QRectF(b.x() + b.width() * 0.05, b.y() + b.height() * 0.12, b.width() * 0.9, b.height() * 0.62)
    w = max(1.0, b.width() / 45)
    p.setPen(_pen(_a(ink, a), w))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(sc, theme.radius(w * 3), theme.radius(w * 3))
    pulse = 1 + 0.12 * math.sin(t * 3) if t else 1
    s = sc.height() * 0.32 * pulse
    c = sc.center()
    tri = QPainterPath()
    tri.moveTo(c.x() - s * 0.4, c.y() - s * 0.5)
    tri.lineTo(c.x() + s * 0.55, c.y())
    tri.lineTo(c.x() - s * 0.4, c.y() + s * 0.5)
    tri.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(_a(ink, a + 40))
    p.drawPath(tri)
    p.setPen(_pen(_a(ink, a), w))
    p.drawLine(QPointF(b.x() + b.width() * 0.3, sc.bottom() + b.height() * 0.12),
               QPointF(b.right() - b.width() * 0.3, sc.bottom() + b.height() * 0.12))


def _weather(p, b, ink, acc, t, a, k):
    dx = math.sin(t * 0.7) * b.width() * 0.08
    cl = QPainterPath()
    cl.setFillRule(Qt.WindingFill)                 # i tre cerchi si uniscono, non si bucano a vicenda
    cx, cy, cw = b.x() + b.width() * 0.6 + dx, b.y() + b.height() * 0.68, b.width() * 0.5
    cl.addEllipse(QRectF(cx - cw * 0.5, cy - cw * 0.12, cw * 0.45, cw * 0.32))
    cl.addEllipse(QRectF(cx - cw * 0.25, cy - cw * 0.3, cw * 0.5, cw * 0.48))
    cl.addEllipse(QRectF(cx + cw * 0.05, cy - cw * 0.12, cw * 0.45, cw * 0.32))
    cl = cl.simplified()
    c = QPointF(b.x() + b.width() * 0.42, b.y() + b.height() * 0.4)
    rr = b.width() * 0.16
    p.save()                                       # il sole sta dietro la nuvola: non traspare
    outside = QPainterPath()
    outside.addRect(b.adjusted(-b.width(), -b.height(), b.width(), b.height()))
    p.setClipPath(outside.subtracted(cl), Qt.IntersectClip)
    p.setPen(_pen(_a(ink, a), max(1.0, b.width() / 40)))
    p.setBrush(_a(ink, a // 2))
    p.drawEllipse(c, rr, rr)
    for i in range(8):
        ang = t * 0.5 + i * math.pi / 4
        p.drawLine(QPointF(c.x() + math.cos(ang) * rr * 1.4, c.y() + math.sin(ang) * rr * 1.4),
                   QPointF(c.x() + math.cos(ang) * rr * 1.85, c.y() + math.sin(ang) * rr * 1.85))
    p.restore()
    p.setPen(_pen(_a(ink, a), max(1.0, b.width() / 40)))
    p.setBrush(_a(ink, a + 30))
    p.drawPath(cl)


def _bag(p, b, ink, acc, t, a, k):
    """Borsa dello Store che saltella, con le scintille."""
    hop = abs(math.sin(t * 2.2)) * b.height() * 0.08 if t else 0
    s = b.width() * 0.55
    body = QRectF(b.center().x() - s / 2, b.center().y() - s * 0.25 - hop, s, s * 0.75)
    w = max(1.5, s / 18)
    p.setPen(_pen(_a(ink, a + 30), w))
    p.setBrush(_a(ink, a // 3))
    p.drawRoundedRect(body, theme.radius(s * 0.08), theme.radius(s * 0.08))
    p.setBrush(Qt.NoBrush)
    p.drawArc(QRectF(body.center().x() - s * 0.22, body.top() - s * 0.25, s * 0.44, s * 0.5), 0, 180 * 16)
    for i in range(3):
        ph = (t * 0.9 + i / 3) % 1.0 if t else i / 3
        ang = i * 2.1
        d = s * (0.55 + ph * 0.25)
        pt = QPointF(body.center().x() + math.cos(ang) * d, body.center().y() - abs(math.sin(ang)) * d * 0.8)
        z = s * 0.07 * (1 - ph)
        p.setPen(_pen(_a(ink, int((a + 40) * (1 - ph))), w * 0.7))
        p.drawLine(QPointF(pt.x() - z, pt.y()), QPointF(pt.x() + z, pt.y()))
        p.drawLine(QPointF(pt.x(), pt.y() - z), QPointF(pt.x(), pt.y() + z))


def _gear(p, b, ink, acc, t, a, k):
    c = b.center()
    rr = b.width() * 0.3
    p.save()
    p.translate(c)
    p.rotate(t * 25)
    path = QPainterPath()
    teeth = 10
    for i in range(teeth * 2):
        ang = i * math.pi / teeth
        r_ = rr * (1.0 if i % 2 == 0 else 0.8)
        pt = QPointF(math.cos(ang) * r_, math.sin(ang) * r_)
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    p.setPen(_pen(_a(ink, a + 20), max(1.0, b.width() / 45)))
    p.setBrush(_a(ink, a // 3))
    p.drawPath(path)
    p.drawEllipse(QPointF(0, 0), rr * 0.32, rr * 0.32)
    p.restore()


def nxe_rings(p: QPainter, r: QRectF, seed: str, white: bool) -> None:
    """Fronzoli della NXE sulle tessere senza disegno animato: cerchi concentrici appena accennati e una
    luce sfocata (bianchi sulle tessere verdi, verdi su quelle bianche), sempre nello stesso posto per tessera."""
    import random
    from PySide6.QtGui import QRadialGradient
    rnd = random.Random(seed)
    col = QColor("#ffffff") if white else QColor(theme.ACCENT)
    base = 46 if white else 70
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setClipRect(r)
    p.setBrush(Qt.NoBrush)
    for _ in range(3):
        c = QPointF(r.x() + r.width() * rnd.uniform(0.35, 1.0), r.y() + r.height() * rnd.uniform(0.0, 0.9))
        r0 = r.height() * rnd.uniform(0.12, 0.3)
        for k in range(rnd.randint(2, 3)):
            p.setPen(QPen(_a(col, base - k * 12), max(1.0, r.height() / 160)))
            p.drawEllipse(c, r0 * (1 + k * 0.5), r0 * (1 + k * 0.5))
    c = QPointF(r.x() + r.width() * rnd.uniform(0.4, 0.9), r.y() + r.height() * rnd.uniform(0.15, 0.5))
    rr = r.height() * 0.1
    g = QRadialGradient(c, rr)
    g.setColorAt(0, _a(col, base + 20))
    g.setColorAt(1, _a(col, 0))
    p.setPen(Qt.NoPen)
    p.setBrush(g)
    p.drawEllipse(c, rr, rr)
    p.restore()
