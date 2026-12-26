"""Marchio di Qube disegnato dal vivo (nessuna immagine pronta): il cubo isometrico e la scritta «qube™»,
nei colori e nel carattere del tema in uso. Lo usano la schermata di benvenuto e la prima configurazione."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPolygonF

import theme

WORDMARK = "qube"


def player_name(settings=None) -> str:
    """Il nome scelto nella prima configurazione (Impostazioni › Profilo); se manca, quello di Steam o dell'account."""
    if settings is None:
        try:
            import settings as settings_mod
            settings = settings_mod.load()
        except Exception:                                 # noqa: BLE001
            settings = None
    name = (getattr(settings, "profile_name", "") or "").strip()
    return name or suggested_name()


def suggested_name() -> str:
    try:
        import steamaccounts
        acc = steamaccounts.current()
        if acc is not None and (acc.persona or acc.account):
            return acc.persona or acc.account
    except Exception:                                     # noqa: BLE001
        pass
    import os
    return os.environ.get("USERNAME") or os.environ.get("USER") or ""


def paint_cube(p: QPainter, center: QPointF, size: float, accent: QColor | None = None, alpha: float = 1.0):
    """Il cubo del logo (tre facce) nel colore d'accento: sopra più chiaro, a destra più scuro."""
    acc = QColor(accent or theme.ACCENT or theme.DEFAULT_ACCENT)
    r = size / 2
    cx, cy = center.x(), center.y()
    dx, dy = r * 0.866, r * 0.5
    top = QPointF(cx, cy - r)
    ul, ur = QPointF(cx - dx, cy - dy), QPointF(cx + dx, cy - dy)
    mid = QPointF(cx, cy)
    ll, lr = QPointF(cx - dx, cy + dy), QPointF(cx + dx, cy + dy)
    bottom = QPointF(cx, cy + r)
    faces = ((QPolygonF([top, ur, mid, ul]), acc.lighter(138)),
             (QPolygonF([ul, mid, bottom, ll]), acc),
             (QPolygonF([mid, ur, lr, bottom]), acc.darker(128)))
    p.save()
    p.setPen(Qt.NoPen)
    for poly, col in faces:
        c = QColor(col)
        c.setAlphaF(c.alphaF() * alpha)
        p.setBrush(c)
        p.drawPolygon(poly)
    p.restore()


def wordmark_font(px: float) -> QFont:
    f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
    f.setPixelSize(max(8, int(px)))
    f.setWeight(QFont.DemiBold)
    f.setLetterSpacing(QFont.PercentageSpacing, 98)
    return f


def lockup_width(px: float) -> float:
    """Larghezza del marchio completo (cubo, spazio, «qube», ™) con la scritta alta `px`."""
    fm = QFontMetricsF(wordmark_font(px))
    tm = QFontMetricsF(wordmark_font(px * 0.34))
    return px * 1.1 + px * 0.32 + fm.horizontalAdvance(WORDMARK) + tm.horizontalAdvance("™") + px * 0.04


def paint_lockup(p: QPainter, center: QPointF, px: float, text: QColor, accent: QColor | None = None,
                 alpha: float = 1.0) -> QRectF:
    """Logo di Qube con «qube™» a fianco, centrato in `center`; px = altezza della scritta. Restituisce l'area."""
    w = lockup_width(px)
    x0 = center.x() - w / 2
    cube = px * 1.1
    paint_cube(p, QPointF(x0 + cube / 2, center.y()), cube, accent, alpha)
    f = wordmark_font(px)
    fm = QFontMetricsF(f)
    tx = x0 + cube + px * 0.32
    base = center.y() + (fm.ascent() - fm.descent()) / 2 - px * 0.04
    p.save()
    c = QColor(text)
    c.setAlphaF(c.alphaF() * alpha)
    p.setPen(c)
    p.setFont(f)
    p.drawText(QPointF(tx, base), WORDMARK)
    tf = wordmark_font(px * 0.34)
    p.setFont(tf)
    p.drawText(QPointF(tx + fm.horizontalAdvance(WORDMARK) + px * 0.04, base - fm.ascent() * 0.62), "™")
    p.restore()
    return QRectF(x0, center.y() - cube / 2, w, cube)


def text_colors() -> tuple[QColor, QColor]:
    """Testo e testo secondario sopra lo sfondo dello stile (sul cielo della NXE: bianco, come l'orologio)."""
    import skin
    if skin.nxe():
        return QColor(255, 255, 255), QColor(255, 255, 255, 205)
    return QColor(theme.TEXT), QColor(theme.MUTED)
