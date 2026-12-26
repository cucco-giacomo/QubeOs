"""Il carattere di ogni stile (Impostazioni › Aspetto): come si disegnano tessere, selezione, righe delle
impostazioni, schede e sfondo. theme.py dice *quali* colori e caratteri; qui si decide *come* si disegna.

Stili (theme.SKIN["tile"]):
  glass   Console premium   vetro scuro, angoli morbidi, la tessera scelta si solleva
  print   Editoriale        come una rivista: immagini al vivo, didascalie su fascia piena, titoli con grazie
  chrome  Retro-futuristico cromature, angoli tagliati, righe di scansione, neon
  flat    Minimal tecnico   linee sottili, carattere monospaziato, niente ombre
  gloss   Metro (Xbox 360)  tessere piene in rilievo (luce morbida, niente vetro), nastri di luce sullo sfondo
"""
import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen,
                           QPixmap, QRadialGradient)

import theme

BG_KIND = ""          # sfondo scelto ("" = quello dello stile)
BG_TINT = False       # lo sfondo prende la tonalità del colore principale
BG_GAME = True        # sui giochi e sulle app: la loro immagine


def configure(kind: str = "", tint: bool = False, mode: str = "gioco") -> None:
    global BG_KIND, BG_TINT, BG_GAME
    BG_KIND = kind if kind in BACKDROPS else ""
    BG_TINT = bool(tint)
    BG_GAME = mode != "stile"
    _cache.clear()


def kind() -> str:
    return theme.SKIN.get("tile", "glass")


def case(text: str) -> str:
    c = theme.SKIN.get("case", "")
    return text.upper() if c == "upper" else text.lower() if c == "lower" else text


def nxe() -> bool:
    """Stile NXE: come Metro, ma lucido a due toni (il vetro qui è voluto, era così nel 2008)."""
    return theme.SKIN.get("variant") == "nxe"


def light() -> bool:
    return not theme.DARK


def _a(color, alpha: int) -> QColor:
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def tracked(font: QFont, spacing: float = 1.5) -> QFont:
    f = QFont(font)
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    return f


# --------------------------------------------------------------------------- tessere

def tile_under(p: QPainter, r: QRectF, radius: float, lp: float) -> None:
    """Prima del contenuto: ombre e rilievo sotto la tessera."""
    k = kind()
    p.setPen(Qt.NoPen)
    if k == "glass":
        soft_shadow(p, r, radius, lp, 0.8)
    elif k == "gloss":
        soft_shadow(p, r, radius, lp)
    elif k == "chrome":
        soft_shadow(p, r, radius, lp, 1.1)


_SHADOWS: dict = {}


def _shadow_pixmap(w: int, h: int, radius: float, blur: float, alpha: int) -> tuple[QImage, float]:
    """Ombra vera (sfocata) di un rettangolo arrotondato w×h, preparata una volta e riusata. Si disegna in
    piccolo e si ingrandisce due volte con il filtro morbido: esce una sfumatura gaussiana, senza gradini."""
    key = (w, h, int(radius), int(blur), alpha)
    img = _SHADOWS.get(key)
    if img is not None:
        return img, blur * 2
    m = blur * 2
    sc = max(0.12, min(0.5, 6.0 / max(1.0, blur)))          # più sfocata, più piccola la si disegna
    sw, sh = max(4, int((w + 2 * m) * sc)), max(4, int((h + 2 * m) * sc))
    small = QImage(sw, sh, QImage.Format_ARGB32_Premultiplied)
    small.fill(Qt.transparent)
    q = QPainter(small)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)
    q.setBrush(QColor(0, 0, 0, alpha))
    q.drawRoundedRect(QRectF(m * sc, m * sc, w * sc, h * sc), radius * sc, radius * sc)
    q.end()
    mid = small.scaled(max(2, sw // 2), max(2, sh // 2), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    img = mid.scaled(int(w + 2 * m), int(h + 2 * m), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    if len(_SHADOWS) > 300:
        _SHADOWS.clear()
    _SHADOWS[key] = img
    return img, m


def drop_shadow(p: QPainter, r: QRectF, radius: float, blur: float, dy: float = 0.0, alpha: int = 90,
                outside_only: bool = True) -> None:
    """Ombra sfumata sotto un rettangolo arrotondato (tessere, pannelli, guida): la stessa in tutta l'app."""
    if r.width() < 2 or r.height() < 2:
        return
    img, m = _shadow_pixmap(int(r.width()), int(r.height()), radius, max(2.0, blur), alpha)
    p.save()
    if outside_only:
        out = QPainterPath()
        out.addRect(r.adjusted(-m * 2, -m * 2, m * 2, m * 2 + dy))
        inner = QPainterPath()
        inner.addRoundedRect(r, radius, radius)
        p.setClipPath(out.subtracted(inner), Qt.IntersectClip)
    p.drawImage(QRectF(r.x() - m, r.y() - m + dy, img.width(), img.height()), img)
    p.restore()


def shadow_extent(lp: float) -> float:
    """Quanto spazio serve attorno a una tessera per la sua ombra (chi ridisegna a pezzi deve comprenderlo,
    altrimenti l'ombra resta tagliata a squadra)."""
    return lp * 2.2 + 2


def soft_shadow(p: QPainter, r: QRectF, radius: float, lp: float, strength: float = 1.0) -> None:
    """Ombra delle tessere: leggera e sfumata tutt'intorno, appena più giù, solo fuori dalla tessera."""
    drop_shadow(p, r, radius, lp * 0.55, lp * 0.25, int((42 if light() else 80) * strength))


def icon_fill(p: QPainter, r: QRectF, accent: bool) -> tuple[str, QColor]:
    """Fondo delle tessere senza immagine (azioni, musica…). Restituisce (colore icona, colore testo)."""
    k = kind()
    acc = QColor(theme.ACCENT)
    if k == "gloss" and nxe():
        # NXE: le tessere senza immagine sono verde lime lucido, icona e testo bianchi
        base = acc if acc.hsvSaturation() > 60 else QColor("#7ab929")
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, base.lighter(118 if not accent else 110))      # pieno, senza riflessi
        g.setColorAt(1.0, base.darker(118))
        p.fillRect(r, g)
        return "#ffffff", QColor("#ffffff")
    if k == "gloss":
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        if accent:
            g.setColorAt(0.0, acc.lighter(108))
            g.setColorAt(1.0, acc.darker(118))
            p.fillRect(r, g)
            return "#ffffff", QColor("#ffffff")
        if light():
            g.setColorAt(0.0, QColor("#fbfcfc"))
            g.setColorAt(1.0, QColor("#e3e8ec"))
            p.fillRect(r, g)
            return theme.ACCENT, QColor("#20262c")
        g.setColorAt(0.0, QColor("#3a3f45"))
        g.setColorAt(1.0, QColor("#23272b"))
        p.fillRect(r, g)
        return theme.ACCENT_HOVER, QColor("#ffffff")
    if k == "print":
        p.fillRect(r, QColor(theme.ACCENT) if accent else QColor(theme.SURFACE))
        return (theme.ACCENT_TEXT, QColor(theme.ACCENT_TEXT)) if accent else (theme.ACCENT, QColor(theme.TEXT))
    if k == "chrome":
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        if accent:
            g.setColorAt(0.0, acc)
            g.setColorAt(1.0, QColor("#ff2bd6"))
        else:
            g.setColorAt(0.0, QColor(theme.SURFACE_3))
            g.setColorAt(1.0, QColor(theme.BG))
        p.fillRect(r, g)
        return ("#ffffff", QColor("#ffffff")) if accent else (theme.ACCENT, QColor(theme.TEXT))
    if k == "flat":
        p.fillRect(r, QColor(theme.ACCENT) if accent else QColor(theme.SURFACE))
        return (theme.ACCENT_TEXT, QColor(theme.ACCENT_TEXT)) if accent else (theme.ACCENT, QColor(theme.TEXT))
    # glass
    if accent:
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, acc)
        g.setColorAt(1, acc.darker(190))
        p.fillRect(r, g)
        return "#ffffff", QColor("#ffffff")
    p.fillRect(r, theme.qcolor(theme.SURFACE_2, 165))
    sheen = QLinearGradient(r.topLeft(), r.bottomLeft())
    sheen.setColorAt(0.0, QColor(255, 255, 255, 26))
    sheen.setColorAt(0.45, QColor(255, 255, 255, 6))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    p.fillRect(r, sheen)
    return theme.ACCENT_HOVER, QColor(theme.TEXT)


def image_shade(p: QPainter, r: QRectF, feature: bool) -> None:
    """Sopra le immagini dei giochi: la sfumatura che rende leggibile la didascalia."""
    k = kind()
    if k == "print":
        return                                      # la didascalia sta su una fascia piena
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    if k == "flat":
        g.setColorAt(0.62, QColor(0, 0, 0, 0))
        g.setColorAt(0.63, QColor(0, 0, 0, 150))
        g.setColorAt(1.0, QColor(0, 0, 0, 175))
    else:
        g.setColorAt(0.4 if feature else 0.55, QColor(0, 0, 0, 0))
        g.setColorAt(1.0, QColor(0, 0, 0, 215 if feature else 190))
    p.fillRect(r, g)


_scan = {}


def _scanlines(h: int) -> QImage:
    img = _scan.get(h)
    if img is None:
        img = QImage(4, max(3, h), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        q = QPainter(img)
        for y in range(0, img.height(), 3):
            q.fillRect(0, y, 4, 1, QColor(0, 0, 0, 46))
        q.end()
        _scan[h] = img
    return img


def tile_over(p: QPainter, r: QRectF, radius: float, lp: float) -> None:
    """Dopo il contenuto, dentro la sagoma della tessera: riflessi, righe di scansione, rilievo."""
    k = kind()
    if k == "gloss" and nxe():
        # NXE: niente riflessi né metà lucida; solo un velo scuro in basso perché il testo si legga
        b = QLinearGradient(r.topLeft(), r.bottomLeft())
        b.setColorAt(0.55, QColor(0, 0, 0, 0))
        b.setColorAt(1.0, QColor(0, 0, 0, 60))
        p.fillRect(r, b)
    elif k == "gloss":
        # niente vetro né riflessi: materia piena con luce morbida dall'alto e ombra in basso,
        # come le tessere della dashboard Metro della Xbox 360
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, QColor(255, 255, 255, 34))
        g.setColorAt(0.3, QColor(255, 255, 255, 0))
        g.setColorAt(0.7, QColor(0, 0, 0, 0))
        g.setColorAt(1.0, QColor(0, 0, 0, 46))
        p.fillRect(r, g)
        p.setPen(QPen(QColor(255, 255, 255, 90), max(1.0, lp / 14)))
        p.drawLine(QPointF(r.x() + radius * 0.6, r.y() + 1), QPointF(r.right() - radius * 0.6, r.y() + 1))
    elif k == "chrome":
        sl = _scanlines(int(r.height()) + 4)
        p.save()
        p.setOpacity(0.7)
        p.drawTiledPixmap(r, QPixmap.fromImage(sl))
        p.restore()
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.0, QColor(255, 255, 255, 70))
        g.setColorAt(0.08, QColor(255, 255, 255, 0))
        p.fillRect(r, g)
        h = max(2.0, lp / 6)
        neon = QLinearGradient(r.bottomLeft(), r.bottomRight())
        neon.setColorAt(0, QColor(theme.ACCENT))
        neon.setColorAt(1, QColor("#ff2bd6"))
        p.fillRect(QRectF(r.x(), r.bottom() - h, r.width(), h), neon)


def tile_border(p: QPainter, r: QRectF, radius: float, lp: float, hovered: bool) -> None:
    """Bordo delle tessere non scelte."""
    k = kind()
    p.setBrush(Qt.NoBrush)
    if k == "gloss":
        p.setPen(QPen(QColor(0, 0, 0, 70 if light() else 140), 1))
        p.drawRoundedRect(r.adjusted(-0.5, -0.5, 0.5, 0.5), radius + 0.5, radius + 0.5)
        p.setPen(QPen(QColor(255, 255, 255, 110 if hovered else 70), 1))
        p.drawRoundedRect(r.adjusted(1, 1, -1, -1), max(0.0, radius - 1), max(0.0, radius - 1))
    elif k == "print":
        p.setPen(QPen(theme.qcolor(theme.TEXT, 70 if hovered else 34), 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    elif k == "chrome":
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QColor(255, 255, 255, 170))
        g.setColorAt(0.5, QColor(150, 160, 180, 60))
        g.setColorAt(1, QColor(255, 255, 255, 120))
        p.setPen(QPen(g, max(1.5, lp / 9)))
        p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)
    elif k == "flat":
        p.setPen(QPen(theme.qcolor(theme.TEXT, 90 if hovered else 40), 1))
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    else:
        p.setPen(QPen(QColor(255, 255, 255, 40 if hovered else 16), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)


def caption(p: QPainter, r: QRectF, text: str, lp: float, fg: QColor, sub: str = "", m: float = 0) -> None:
    """Didascalia in basso di una tessera con immagine (nome del gioco…)."""
    k = kind()
    m = m or lp * 0.8
    if k == "print":
        f = tracked(theme.font_px(int(lp * 0.78), QFont.Bold), lp * 0.09)
        fh = QFontMetrics(f).height()
        band = QRectF(r.x(), r.bottom() - fh - m * 1.2, r.width(), fh + m * 1.2)
        p.fillRect(band, QColor(theme.BG))
        p.fillRect(QRectF(band.x() + m, band.y(), lp * 1.6, max(2.0, lp / 6)), QColor(theme.ACCENT))
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(band.adjusted(m, 0, -m, 0), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f).elidedText(text.upper(), Qt.ElideRight, int(band.width() - 2 * m)))
        return
    if k == "flat":
        f = theme.font_px(int(lp * 0.8), QFont.Medium)
        f = tracked(f, lp * 0.04)
        text = text.upper()
    elif k == "chrome":
        f = tracked(theme.font_px(int(lp * 0.78), QFont.Bold), lp * 0.06)
        f.setFamily(theme.TITLE_FAMILY)
        text = text.upper()
    else:
        f = theme.font_px(int(lp * 0.95), QFont.DemiBold)
    fh = QFontMetrics(f).height()
    tr = QRectF(r.x() + m, r.bottom() - m * 0.85 - fh, r.width() - 2 * m, fh)
    shown = QFontMetrics(f).elidedText(text, Qt.ElideRight, int(max(10, tr.width())))
    p.setFont(f)
    if k == "gloss":
        p.setPen(QColor(0, 0, 0, 150))
        p.drawText(tr.translated(0, max(1.0, lp / 14)), Qt.AlignLeft | Qt.AlignVCenter, shown)
    p.setPen(fg)
    p.drawText(tr, Qt.AlignLeft | Qt.AlignVCenter, shown)


def title_font(px: float) -> QFont:
    """Titolo grande di una tessera (azioni, impostazioni): nello stile Editoriale con le grazie."""
    k = kind()
    f = theme.font_px(int(px), QFont.Bold)
    if k == "print":
        f = theme.font_px(int(px * 1.25), QFont.Normal)
        f.setFamily(theme.TITLE_FAMILY)
    elif k == "chrome":
        f.setFamily(theme.TITLE_FAMILY)
        f = tracked(f, px * 0.04)
    elif k == "gloss":
        f = theme.font_px(int(px * 1.08), QFont.DemiBold)
    elif k == "flat":
        f = theme.font_px(int(px * 0.92), QFont.Medium)
    return f


def chip(p: QPainter, rect: QRectF, text: str, lp: float) -> None:
    """Etichetta (ULTIMO GIOCO, SUGGERITO…) nello stile corrente."""
    k = kind()
    p.setPen(Qt.NoPen)
    if k == "gloss" and nxe():                   # NXE: etichetta piena e squadrata
        p.setBrush(QColor(theme.ACCENT))
        p.drawRect(rect)
        p.setPen(QColor("#ffffff"))
    elif k == "gloss":
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        acc = QColor(theme.ACCENT)
        g.setColorAt(0, acc.lighter(140))
        g.setColorAt(0.5, acc)
        g.setColorAt(1, acc.darker(130))
        p.setBrush(g)
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(QColor("#ffffff"))
    elif k == "print":
        p.setBrush(QColor(theme.BG))
        p.drawRect(rect)
        p.setPen(QColor(theme.ACCENT))
    elif k == "flat":
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.ACCENT), 1))
        p.drawRect(rect.adjusted(0.5, 0.5, -0.5, -0.5))
        p.setPen(QColor(theme.ACCENT))
    else:
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(rect, lp * 0.4, lp * 0.4)
        p.setPen(QColor(theme.ACCENT_TEXT))
    p.drawText(rect, Qt.AlignCenter, text)


# --------------------------------------------------------------------------- selezione

def focus(p: QPainter, r: QRectF, radius: float, lp: float, inset: bool = False, mode: str = "") -> None:
    """L'elemento scelto col controller, nel modo scelto in Impostazioni › Aspetto › Selezione.
    inset=True: tutto dentro il rettangolo (righe degli elenchi, che non hanno spazio intorno)."""
    mode = mode or theme.SELECTION
    acc = QColor(theme.ACCENT)
    p.save()
    p.setBrush(Qt.NoBrush)
    if mode == "alone":
        # Xbox 360: alone bianco che si irradia, bordo bianco pieno, filo del colore principale dentro
        if inset:
            clip = QPainterPath()
            clip.addRoundedRect(r, radius, radius)
            p.setClipPath(clip)
            glow = QLinearGradient(r.topLeft(), r.bottomLeft())
            glow.setColorAt(0, QColor(255, 255, 255, 90))
            glow.setColorAt(0.5, QColor(255, 255, 255, 28))
            glow.setColorAt(1, QColor(255, 255, 255, 60))
            p.fillRect(r, glow)
            p.fillRect(r, _a(acc, 40))
            p.setClipping(False)
            w = max(2.5, lp / 5)
            p.setPen(QPen(QColor("#ffffff"), w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), max(0.0, radius - w / 2),
                              max(0.0, radius - w / 2))
        else:
            # alone sfumato: tanti anelli sottili e leggeri (tre anelli spessi facevano strisce)
            halo = QColor("#ffffff") if theme.DARK else acc.lighter(115)
            n = 12
            top = 70 if theme.DARK else 95
            for i in range(n):
                g = lp * 1.1 * (n - i) / n
                p.setPen(QPen(_a(halo, int(top * ((i + 1) / n) ** 1.6 / 3)), lp * 0.12))
                p.drawRoundedRect(r.adjusted(-g, -g, g, g), radius + g, radius + g)
            w = max(2.5, lp / 5)
            p.setPen(QPen(QColor("#ffffff"), w))
            p.drawRoundedRect(r.adjusted(-w / 2, -w / 2, w / 2, w / 2), radius + w / 2, radius + w / 2)
            p.setPen(QPen(_a(acc, 230), max(1.5, lp / 10)))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), max(0.0, radius - 1), max(0.0, radius - 1))
    elif mode == "solleva":
        if not inset:
            p.save()                     # ombra solo fuori dalla tessera: sopra la scurirebbe
            outside = QPainterPath()
            outside.addRect(r.adjusted(-lp * 4, -lp * 4, lp * 4, lp * 6))
            inner = QPainterPath()
            inner.addRoundedRect(r, radius, radius)
            p.setClipPath(outside.subtracted(inner), Qt.IntersectClip)
            drop_shadow(p, r, radius, lp * 0.8, lp * 0.45, 85)
            p.restore()
            p.setBrush(Qt.NoBrush)
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        p.setClipPath(clip)
        if inset:
            p.fillRect(r, _a(theme.SURFACE_3, 200))
        sheen = QLinearGradient(r.topLeft(), QPointF(r.x() + r.width() * 0.55, r.y() + r.height() * 0.7))
        sheen.setColorAt(0, QColor(255, 255, 255, 64))
        sheen.setColorAt(0.45, QColor(255, 255, 255, 10))
        sheen.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(r, sheen)
        p.setClipping(False)
        p.setPen(QPen(QColor(255, 255, 255, 150), max(1.5, lp / 10)))
        p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)
        o = -max(2.0, lp / 6) if inset else max(2.0, lp / 6)
        p.setPen(QPen(_a(acc, 210), max(2.0, lp / 7)))
        p.drawRoundedRect(r.adjusted(-o, -o, o, o), max(0.0, radius + o), max(0.0, radius + o))
    elif mode == "barra":
        h = max(4.0, lp / 3.2)
        if inset:
            p.fillRect(r, _a(acc, 30))
            bar = QRectF(r.x(), r.bottom() - h, r.width(), h)
            p.fillRect(bar, acc)
            p.fillRect(QRectF(r.x(), r.y(), max(3.0, lp / 5), r.height()), acc)
        else:
            gap = max(3.0, lp / 4)
            bar = QRectF(r.x(), r.bottom() + gap, r.width(), h)
            p.setPen(Qt.NoPen)
            p.setBrush(_a(acc, 60))
            p.drawRoundedRect(bar.adjusted(-2, -2, 2, 2), h, h)
            p.setBrush(acc)
            p.drawRoundedRect(bar, h / 2, h / 2)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(theme.qcolor(theme.TEXT, 110), 1.2))
            p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        # tacche agli angoli: precise, da strumento (si vedono bene da lontano)
        t = lp * 0.9
        p.setPen(QPen(theme.qcolor(theme.TEXT, 230), max(2.0, lp / 8)))
        for cx, cy, sx, sy in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1)):
            p.drawLine(QPointF(cx, cy), QPointF(cx + sx * t, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + sy * t))
    elif mode == "riempimento":
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        p.setClipPath(clip)
        p.fillRect(r, _a(acc, 110 if inset else 70))
        p.setClipping(False)
        w = max(3.0, lp / 4)
        p.setPen(QPen(acc, w))
        p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), max(0.0, radius - w / 2),
                          max(0.0, radius - w / 2))
    else:  # bordo luminoso
        w = max(2.5, lp / 5)
        if inset:
            p.setPen(Qt.NoPen)
            p.setBrush(_a(acc, 58))
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), radius, radius)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(acc, w))
            p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), max(0.0, radius - w / 2),
                              max(0.0, radius - w / 2))
        else:
            o = w / 2 + max(2.0, lp / 6)
            p.setPen(QPen(_a(acc, 70), w * 3.2))
            g = o + w * 1.2
            p.drawRoundedRect(r.adjusted(-g, -g, g, g), radius + g, radius + g)
            p.setPen(QPen(acc, w))
            p.drawRoundedRect(r.adjusted(-o, -o, o, o), radius + o, radius + o)
            p.setPen(QPen(QColor(255, 255, 255, 120), 1))
            p.drawRoundedRect(r.adjusted(-o + w / 2 + 0.5, -o + w / 2 + 0.5, o - w / 2 - 0.5, o - w / 2 - 0.5),
                              radius + o - w / 2, radius + o - w / 2)
    p.restore()


def focus_margin(lp: float) -> float:
    """Spazio che la selezione occupa fuori dalla tessera (per non farla tagliare dai bordi)."""
    mode = theme.SELECTION
    if mode == "solleva":
        return lp * 2.4
    if mode == "alone":
        return lp * 1.15
    if mode == "barra":
        return lp / 4 + lp / 3.2 + 4
    if mode == "riempimento":
        return 2.0
    w = max(2.5, lp / 5)
    return w / 2 + max(2.0, lp / 6) + w * 2.8


# --------------------------------------------------------------------------- righe degli elenchi

def row(p: QPainter, r: QRectF, radius: float, lp: float, selected: bool, hovered: bool, info: bool = False):
    """Fondo di una riga delle impostazioni (e degli altri elenchi di qView)."""
    k = kind()
    p.save()
    if selected:
        if k == "gloss":
            _gloss_bar(p, r, radius, True)
        focus(p, r, radius, lp, inset=True)
        p.restore()
        return
    if k == "gloss":
        _gloss_bar(p, r, radius, False, hovered)
    elif k == "print":
        p.setPen(QPen(theme.qcolor(theme.TEXT, 60 if hovered else 30), 1))
        p.drawLine(QPointF(r.x(), r.bottom() - 0.5), QPointF(r.right(), r.bottom() - 0.5))
        if hovered:
            p.fillRect(r, theme.qcolor(theme.TEXT, 8))
    elif k == "flat":
        p.setPen(QPen(theme.qcolor(theme.TEXT, 60 if hovered else 26), 1))
        p.setBrush(theme.qcolor(theme.SURFACE, 120) if info else Qt.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    elif k == "chrome":
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, theme.qcolor(theme.SURFACE_3, 200))
        g.setColorAt(1, theme.qcolor(theme.SURFACE, 200))
        p.setBrush(g)
        p.setPen(QPen(QColor(255, 255, 255, 60 if hovered else 34), 1))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    elif info:
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor(theme.SURFACE, 150))
        p.drawRoundedRect(r, radius, radius)
    else:
        p.setPen(QPen(theme.qcolor(theme.TEXT, 30 if hovered else 18), 1))
        p.setBrush(theme.qcolor(theme.SURFACE_2, 160 if hovered else 120))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    p.restore()


def _gloss_bar(p: QPainter, r: QRectF, radius: float, selected: bool, hovered: bool = False):
    """Voce di elenco Metro: piena, luce morbida dall'alto (niente vetro), verde se scelta."""
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    if selected and nxe():                   # NXE: barra verde piena (niente riflessi)
        acc = QColor(theme.ACCENT)
        g.setColorAt(0, acc.lighter(112))
        g.setColorAt(1, acc.darker(112))
    elif selected:
        acc = QColor(theme.ACCENT)
        g.setColorAt(0, acc.lighter(110))
        g.setColorAt(1, acc.darker(115))
    elif light():
        g.setColorAt(0, QColor(255, 255, 255, 235 if hovered else 220))
        g.setColorAt(1, QColor(232, 236, 240, 225 if hovered else 210))
    else:
        g.setColorAt(0, QColor(62, 67, 74, 215))
        g.setColorAt(1, QColor(38, 42, 47, 220))
    p.setPen(QPen(QColor(0, 0, 0, 40 if light() else 110), 1))
    p.setBrush(g)
    p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    if not nxe():
        p.setPen(QPen(QColor(255, 255, 255, 120 if light() or selected else 40), 1))
        p.drawLine(QPointF(r.x() + radius, r.y() + 1.5), QPointF(r.right() - radius, r.y() + 1.5))


def row_text(selected: bool) -> QColor:
    """Colore del titolo di una riga (sulla barra verde del Metro il testo è bianco)."""
    if selected and kind() == "gloss":
        return QColor("#ffffff")
    if selected and theme.SELECTION == "riempimento" and QColor(theme.ACCENT).lightness() < 150:
        return QColor("#ffffff")
    return QColor(theme.TEXT)


def header(p: QPainter, r: QRectF, text: str, px: float) -> None:
    """Intestazione di un gruppo di righe."""
    k = kind()
    if k == "print":
        f = theme.font_px(int(px * 1.7), QFont.Normal)
        f.setFamily(theme.TITLE_FAMILY)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT))
        p.drawText(r, Qt.AlignLeft | Qt.AlignBottom, text)
        p.fillRect(QRectF(r.x(), r.bottom() + 2, px * 3, max(2.0, px / 6)), QColor(theme.ACCENT))
        return
    if k == "gloss":
        f = theme.font_px(int(px * 1.55), QFont.Light)
        p.setFont(f)
        p.setPen(theme.qcolor(theme.TEXT, 200))
        p.drawText(r, Qt.AlignLeft | Qt.AlignBottom, text.lower())
        return
    if k == "flat":
        f = tracked(theme.font_px(int(px * 0.95), QFont.Medium), px * 0.12)
        p.setFont(f)
        p.setPen(QColor(theme.ACCENT))
        p.drawText(r, Qt.AlignLeft | Qt.AlignBottom, "// " + text.upper())
        return
    f = theme.font_px(int(px), QFont.Bold)
    if k == "chrome":
        f.setFamily(theme.TITLE_FAMILY)
        f = tracked(f, px * 0.1)
    p.setFont(f)
    p.setPen(QColor(theme.ACCENT_HOVER))
    p.drawText(r, Qt.AlignLeft | Qt.AlignBottom, text.upper())


# --------------------------------------------------------------------------- schede (Home, Libreria…)

def pivot_label(i: int, text: str) -> str:
    piv = theme.SKIN.get("pivot", "underline")
    if piv == "numbered":
        return f"{i + 1:02d}  {text.upper()}"
    if piv == "nxe":
        return text.lower()
    if piv in ("chrome", "bracket"):
        return text.upper()
    return text


def pivot_font(px: int) -> QFont:
    piv = theme.SKIN.get("pivot", "underline")
    if piv == "nxe":
        return theme.font_px(int(px * 1.3), QFont.Light)
    if piv == "numbered":
        return tracked(theme.font_px(int(px * 0.72), QFont.Bold), px * 0.1)
    if piv == "chrome":
        f = tracked(theme.font_px(int(px * 0.74), QFont.Bold), px * 0.08)
        f.setFamily(theme.TITLE_FAMILY)
        return f
    if piv == "bracket":
        return tracked(theme.font_px(int(px * 0.78), QFont.Medium), px * 0.06)
    return theme.font_px(px, QFont.DemiBold)


def pivot_paint(p: QPainter, rects, labels, index: int, hover: int, ul_x: float, ul_w: float, height: float,
                px: int) -> None:
    piv = theme.SKIN.get("pivot", "underline")
    for i, (text, r) in enumerate(zip(labels, rects)):
        active = i == index
        if piv == "nxe":
            p.setPen(theme.qcolor(theme.TEXT, 255 if active else 190 if i == hover else (150 if light() else 110)))
        elif piv == "chrome" and active:
            pill = r.adjusted(-px * 0.5, -px * 0.12, px * 0.5, px * 0.12)
            g = QLinearGradient(pill.topLeft(), pill.bottomLeft())
            acc = QColor(theme.ACCENT)
            g.setColorAt(0, acc.lighter(150))
            g.setColorAt(0.5, acc)
            g.setColorAt(1, acc.darker(160))
            p.setPen(Qt.NoPen)
            p.setBrush(_a(acc, 70))
            p.drawRoundedRect(pill.adjusted(-3, -3, 3, 3), px * 0.3, px * 0.3)
            p.setBrush(g)
            p.drawRoundedRect(pill, px * 0.25, px * 0.25)
            p.setPen(QColor("#ffffff"))
        elif piv == "numbered":
            p.setPen(QColor(theme.ACCENT) if active else theme.qcolor(theme.TEXT, 200 if i == hover else 140))
        else:
            p.setPen(QColor(theme.TEXT if active or i == hover else theme.MUTED))
        # TextDontClip: con alcuni caratteri (grassetti, quelli variabili dello Store, schermi al 125 %) la misura
        # esce un pixel più corta del disegno e l'ultima lettera veniva tagliata («Temi complet|i»)
        if piv == "bracket" and active:
            p.drawText(r.adjusted(-px * 0.9, 0, px * 0.9, 0), Qt.AlignCenter | Qt.TextDontClip, f"[ {text} ]")
        else:
            p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter | Qt.TextDontClip, text)
    p.setPen(Qt.NoPen)
    if piv == "underline":
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(ul_x, height - 4, ul_w, 3), 1.5, 1.5)
    elif piv == "numbered":
        p.setBrush(QColor(theme.ACCENT))
        p.drawRect(QRectF(ul_x, height - 4, ul_w, 3))
    elif piv == "bracket":
        p.setBrush(QColor(theme.ACCENT))
        p.drawRect(QRectF(ul_x + ul_w / 2 - px * 0.2, height - 4, px * 0.4, 3))
    elif piv == "nxe":
        # puntino luminoso sotto la scheda attiva, come la guida Xbox 360
        g = QRadialGradient(QPointF(ul_x + ul_w / 2, height - 4), px * 0.8)
        g.setColorAt(0, _a(theme.ACCENT, 220))
        g.setColorAt(1, _a(theme.ACCENT, 0))
        p.setBrush(g)
        p.drawEllipse(QPointF(ul_x + ul_w / 2, height - 4), px * 0.8, px * 0.35)


# --------------------------------------------------------------------------- sfondi

def _base(p: QPainter, w: int, h: int):
    p.fillRect(0, 0, w, h, QColor(theme.BG))


def _bg_luce(p, w, h, acc):
    _base(p, w, h)
    g = QRadialGradient(QPointF(w * 0.8, -h * 0.1), w * 0.75)
    g.setColorAt(0, _a(acc, 80))
    g.setColorAt(1, _a(acc, 0))
    p.fillRect(0, 0, w, h, g)
    c2 = QColor.fromHsv((acc.hsvHue() + 40) % 360, max(60, acc.hsvSaturation()), acc.value())
    g = QRadialGradient(QPointF(w * 0.05, h * 1.1), w * 0.6)
    g.setColorAt(0, _a(c2, 45))
    g.setColorAt(1, _a(c2, 0))
    p.fillRect(0, 0, w, h, g)


_GRAIN: dict = {}


def _grain(p, w, h, alpha):
    tile = _GRAIN.get(alpha)
    if tile is None:                  # la grana si genera una volta (2600 puntini: 25 ms ogni volta)
        rnd = random.Random(7)
        img = QImage(160, 160, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        q = QPainter(img)
        for _ in range(2600):
            v = rnd.randint(0, 255)
            q.fillRect(rnd.randint(0, 159), rnd.randint(0, 159), 1, 1, QColor(v, v, v, alpha))
        q.end()
        tile = _GRAIN[alpha] = QPixmap.fromImage(img)
    p.drawTiledPixmap(QRectF(0, 0, w, h), tile)


def _bg_carta(p, w, h, acc):
    _base(p, w, h)
    _grain(p, w, h, 26 if light() else 18)
    pen = QPen(theme.qcolor(theme.TEXT, 10), 1)
    p.setPen(pen)
    for i in range(1, 12):
        x = w * i / 12
        p.drawLine(QPointF(x, 0), QPointF(x, h))
    # una grande "Q" con le grazie in filigrana, in basso a destra
    f = QFont(theme.TITLE_FAMILY)
    f.setPixelSize(int(h * 0.9))
    p.setFont(f)
    p.setPen(theme.qcolor(theme.TEXT, 9 if light() else 7))
    p.drawText(QRectF(w * 0.5, h * 0.05, w * 0.55, h * 1.1), Qt.AlignRight | Qt.AlignBottom, "Q")


def _bg_griglia(p, w, h, acc):
    hz = h * 0.6
    g = QLinearGradient(0, 0, 0, h)
    base = QColor(theme.BG)
    g.setColorAt(0, base.darker(130))
    mid = QColor(acc)
    mid = QColor.fromRgbF(base.redF() * 0.75 + mid.redF() * 0.25, base.greenF() * 0.75 + mid.greenF() * 0.25,
                          base.blueF() * 0.75 + mid.blueF() * 0.25)
    g.setColorAt(hz / h, mid)
    g.setColorAt(1, base.darker(160))
    p.fillRect(0, 0, w, h, g)
    rnd = random.Random(3)
    for _ in range(int(w * h / 9000)):
        x, y = rnd.random() * w, rnd.random() * hz * 0.9
        a = rnd.randint(30, 120)
        p.fillRect(QRectF(x, y, 1.5, 1.5), QColor(255, 255, 255, a))
    sun = QRadialGradient(QPointF(w * 0.5, hz), h * 0.45)
    sun.setColorAt(0, QColor(255, 43, 214, 90))
    sun.setColorAt(0.4, _a(acc, 40))
    sun.setColorAt(1, _a(acc, 0))
    p.fillRect(0, 0, w, h, sun)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(_a(acc, 110), max(1.0, h / 900)))
    p.drawLine(QPointF(0, hz), QPointF(w, hz))
    for i in range(1, 16):                        # linee orizzontali che si infittiscono verso l'orizzonte
        t = (i / 16) ** 2.2
        y = hz + (h - hz) * t
        p.setPen(QPen(_a(acc, 40 + 80 * t), max(1.0, h / 1080 * (0.6 + t * 1.6))))
        p.drawLine(QPointF(0, y), QPointF(w, y))
    vx = w * 0.5
    for i in range(-24, 25):                      # linee che convergono nel punto di fuga
        x = vx + i * w * 0.09
        p.setPen(QPen(_a(acc, 70), max(1.0, h / 1080)))
        p.drawLine(QPointF(vx + i * w * 0.012, hz), QPointF(x, h))
    top = QLinearGradient(0, 0, 0, h)
    top.setColorAt(0, _a(theme.BG, 150))
    top.setColorAt(0.35, _a(theme.BG, 30))
    top.setColorAt(0.85, _a(theme.BG, 60))
    top.setColorAt(1, _a(theme.BG, 200))
    p.fillRect(0, 0, w, h, top)


def _bg_punti(p, w, h, acc):
    _base(p, w, h)
    step = max(18, int(h / 38))
    c = theme.qcolor(theme.TEXT, 26)
    for y in range(step, h, step):
        for x in range(step, w, step):
            p.fillRect(QRectF(x, y, 1.6, 1.6), c)
    p.setPen(QPen(theme.qcolor(theme.TEXT, 60), 1))
    s = step * 0.45
    for y in range(step * 6, h, step * 6):
        for x in range(step * 8, w, step * 8):
            p.drawLine(QPointF(x - s, y), QPointF(x + s, y))
            p.drawLine(QPointF(x, y - s), QPointF(x, y + s))
    g = QLinearGradient(0, 0, w, 0)
    g.setColorAt(0, _a(acc, 0))
    g.setColorAt(1, _a(acc, 22))
    p.fillRect(0, 0, w, h, g)


def _ribbon(p, w, h, y0, amp, thick, color, alpha, phase):
    path = QPainterPath()
    path.moveTo(-w * 0.1, y0)
    path.cubicTo(QPointF(w * 0.25, y0 - amp + phase), QPointF(w * 0.55, y0 + amp), QPointF(w * 1.1, y0 - amp * 0.4))
    path.lineTo(w * 1.1, y0 - amp * 0.4 + thick)
    path.cubicTo(QPointF(w * 0.55, y0 + amp + thick * 1.6), QPointF(w * 0.25, y0 - amp + phase + thick),
                 QPointF(-w * 0.1, y0 + thick * 0.6))
    path.closeSubpath()
    g = QLinearGradient(0, y0 - amp, 0, y0 + amp + thick)
    g.setColorAt(0, _a(color, 0))
    g.setColorAt(0.45, _a(color, alpha))
    g.setColorAt(0.55, _a(color, int(alpha * 0.7)))
    g.setColorAt(1, _a(color, 0))
    p.fillPath(path, g)


def _bg_nastri(p, w, h, acc):
    """Xbox 360 (2010): fondo argento con la luce al centro, nastri verdi e bianchi che attraversano lo
    schermo, un "pavimento" luminoso in basso."""
    base = QColor(theme.BG)
    g = QRadialGradient(QPointF(w * 0.42, h * 0.32), max(w, h) * 0.8)
    if light():
        g.setColorAt(0, QColor("#ffffff"))
        g.setColorAt(0.55, base.lighter(104))
        g.setColorAt(1, base.darker(118))
    else:
        g.setColorAt(0, base.lighter(260))
        g.setColorAt(0.6, base.lighter(130))
        g.setColorAt(1, base)
    p.fillRect(0, 0, w, h, g)
    p.setRenderHint(QPainter.Antialiasing)
    white = QColor("#ffffff")
    _ribbon(p, w, h, h * 0.70, h * 0.16, h * 0.22, acc, 120 if light() else 150, 0)
    _ribbon(p, w, h, h * 0.62, h * 0.22, h * 0.10, white, 150 if light() else 60, h * 0.05)
    _ribbon(p, w, h, h * 0.78, h * 0.10, h * 0.08, acc.lighter(130), 110, -h * 0.03)
    _ribbon(p, w, h, h * 0.30, h * 0.12, h * 0.06, white, 110 if light() else 35, h * 0.02)
    floor = QLinearGradient(0, h * 0.82, 0, h)
    floor.setColorAt(0, _a(white, 0))
    floor.setColorAt(0.4, _a(white, 90 if light() else 22))
    floor.setColorAt(1, _a(base.darker(130), 150))
    p.fillRect(QRectF(0, h * 0.82, w, h * 0.18), floor)
    glow = QRadialGradient(QPointF(w * 0.5, h * 0.72), w * 0.35)
    glow.setColorAt(0, _a(acc.lighter(150), 90))
    glow.setColorAt(1, _a(acc, 0))
    p.fillRect(0, 0, w, h, glow)


def _bg_nxe(p, w, h, acc):
    """NXE (2008): cielo verde lime che sfuma in chiaro, cerchi concentrici appena accennati e luci sfocate;
    in basso il pavimento grigio argento con l'orizzonte luminoso (il logo animato lo disegna la vista NXE)."""
    lime = QColor(acc) if acc.hsvSaturation() > 60 else QColor("#7ab929")
    hz = h * 0.66
    sky = QLinearGradient(0, 0, 0, hz)
    sky.setColorAt(0.0, lime.darker(118))
    sky.setColorAt(0.45, lime)
    sky.setColorAt(1.0, lime.lighter(150))
    p.fillRect(QRectF(0, 0, w, hz + 1), sky)
    p.setRenderHint(QPainter.Antialiasing)
    # luce morbida al centro-destra, come il sole dietro i canali
    sun = QRadialGradient(QPointF(w * 0.62, hz * 0.55), w * 0.5)
    sun.setColorAt(0, QColor(255, 255, 255, 120))
    sun.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(0, 0, w, hz), sun)
    rnd = random.Random(2008)
    # cerchi concentrici sparsi (il motivo del tema della NXE)
    p.setBrush(Qt.NoBrush)
    for _ in range(22):
        x, y = rnd.random() * w, rnd.random() * hz
        r0 = (0.01 + rnd.random() * 0.05) * h
        for k in range(rnd.randint(2, 4)):
            p.setPen(QPen(QColor(255, 255, 255, 26 - k * 5), max(1.0, h / 700)))
            p.drawEllipse(QPointF(x, y), r0 * (1 + k * 0.55), r0 * (1 + k * 0.55))
    for _ in range(16):                       # bolle sfocate
        x, y = rnd.random() * w, rnd.random() * hz
        rr = (0.01 + rnd.random() * 0.035) * h
        rg = QRadialGradient(QPointF(x, y), rr)
        rg.setColorAt(0, QColor(255, 255, 255, 55))
        rg.setColorAt(1, QColor(255, 255, 255, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(rg)
        p.drawEllipse(QPointF(x, y), rr, rr)
    # pavimento argento
    floor = QLinearGradient(0, hz, 0, h)
    floor.setColorAt(0.0, QColor("#e9ecef"))
    floor.setColorAt(0.12, QColor("#c3c8cd"))
    floor.setColorAt(1.0, QColor("#8f969d"))
    p.fillRect(QRectF(0, hz, w, h - hz), floor)
    glow = QLinearGradient(0, hz - h * 0.05, 0, hz + h * 0.04)
    glow.setColorAt(0, QColor(255, 255, 255, 0))
    glow.setColorAt(0.55, QColor(255, 255, 255, 170))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(0, hz - h * 0.05, w, h * 0.09), glow)

def _bg_aurora(p, w, h, acc):
    _base(p, w, h)
    for i, (x, y, rr, hue, a) in enumerate(((0.2, 0.3, 0.6, 0, 90), (0.7, 0.15, 0.5, 60, 70),
                                             (0.55, 0.8, 0.55, -50, 60))):
        c = QColor.fromHsv((acc.hsvHue() + hue) % 360, max(120, acc.hsvSaturation()), 255)
        g = QRadialGradient(QPointF(w * x, h * y), w * rr)
        g.setColorAt(0, _a(c, a))
        g.setColorAt(1, _a(c, 0))
        p.fillRect(0, 0, w, h, g)
    v = QLinearGradient(0, 0, 0, h)
    v.setColorAt(0, _a(theme.BG, 60))
    v.setColorAt(1, _a(theme.BG, 200))
    p.fillRect(0, 0, w, h, v)


def _bg_onde(p, w, h, acc):
    """Onde sottili che attraversano lo schermo, come il menu delle console di metà anni 2000."""
    base = QColor(theme.BG)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, base)
    g.setColorAt(1, QColor.fromRgbF(base.redF() * 0.7 + acc.redF() * 0.3, base.greenF() * 0.7 + acc.greenF() * 0.3,
                                    base.blueF() * 0.7 + acc.blueF() * 0.3))
    p.fillRect(0, 0, w, h, g)
    p.setRenderHint(QPainter.Antialiasing)
    for i in range(26):
        path = QPainterPath()
        y0 = h * (0.52 + 0.006 * i)
        amp = h * (0.08 + 0.004 * i)
        ph = i * 0.21
        path.moveTo(0, y0)
        steps = 48
        for s in range(1, steps + 1):
            x = w * s / steps
            y = y0 + amp * math.sin(x / w * math.pi * 2 + ph) * math.cos(x / w * math.pi * 0.7 - ph * 0.5)
            path.lineTo(x, y)
        p.setPen(QPen(QColor(255, 255, 255, 14 + i * 2), max(1.0, h / 1080)))
        p.drawPath(path)


def _bg_tramonto(p, w, h, acc):
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor("#1a1036"))
    g.setColorAt(0.55, QColor("#c2407a"))
    g.setColorAt(0.75, QColor("#f39a4c"))
    g.setColorAt(1, QColor("#2b1230"))
    p.fillRect(0, 0, w, h, g)
    sun = QRadialGradient(QPointF(w * 0.68, h * 0.7), h * 0.35)
    sun.setColorAt(0, QColor(255, 220, 160, 200))
    sun.setColorAt(0.3, QColor(255, 170, 110, 90))
    sun.setColorAt(1, QColor(255, 120, 80, 0))
    p.fillRect(0, 0, w, h, sun)
    v = QLinearGradient(0, 0, 0, h)
    v.setColorAt(0, QColor(0, 0, 0, 120))
    v.setColorAt(0.5, QColor(0, 0, 0, 40))
    v.setColorAt(1, QColor(0, 0, 0, 170))
    p.fillRect(0, 0, w, h, v)


# chiave -> (nome, funzione, descrizione)   (quelli degli stili più gli altri dello Store)
BACKDROPS = {
    "luce":     ("Luce soffusa", _bg_luce, "Il colore principale che filtra dall'alto"),
    "carta":    ("Carta", _bg_carta, "Grana di carta, colonne d'impaginazione e una Q in filigrana"),
    "griglia":  ("Griglia al neon", _bg_griglia, "Orizzonte anni '80 con la griglia in prospettiva"),
    "punti":    ("Reticolo", _bg_punti, "Punti e mirini, come un foglio millimetrato"),
    "nastri":   ("Nastri (Xbox 360)", _bg_nastri, "Argento luminoso con nastri di luce colorati"),
    "nxe":      ("Canali", _bg_nxe, "Bianco luminoso, luci sfocate e pavimento lucido"),
    "aurora":   ("Aurora", _bg_aurora, "Tre luci morbide nei toni del colore principale"),
    "onde":     ("Onde", _bg_onde, "Fili di luce che ondeggiano, come i menu delle console di una volta"),
    "tramonto": ("Tramonto", _bg_tramonto, "Viola, rosa e arancio con il sole basso"),
}

_cache: dict = {}


def backdrop_kind() -> str:
    return BG_KIND or theme.SKIN.get("backdrop", "luce")


_previews: dict = {}


def backdrop(w: int, h: int, which: str = "") -> QImage:
    """Sfondo dello stile per una finestra w×h (composto una volta, poi riusato)."""
    which = which or backdrop_kind()
    key = (which, w, h, theme.BG, theme.ACCENT, theme.STYLE, BG_TINT)
    # le anteprime piccole (Store, Impostazioni) hanno una cache loro: prima, sfogliando gli sfondi, facevano
    # uscire dalla cache quello a tutto schermo, che poi si ricomponeva fermando l'interfaccia
    small = w * h <= 640 * 400
    store = _previews if small else _cache
    img = store.get(key)
    if img is not None:
        return img
    if len(store) > (48 if small else 6):
        store.clear()
    img = QImage(max(1, w), max(1, h), QImage.Format_RGB32)
    p = QPainter(img)
    BACKDROPS.get(which, BACKDROPS["luce"])[1](p, img.width(), img.height(), QColor(theme.ACCENT))
    if BG_TINT:
        p.setCompositionMode(QPainter.CompositionMode_Overlay)
        p.fillRect(img.rect(), _a(theme.ACCENT, 90))
    p.end()
    store[key] = img
    return img


def preview(which: str, w: int, h: int) -> QImage:
    """Anteprima piccola di uno sfondo (Store, Impostazioni)."""
    return backdrop(w, h, which)
