"""Fasce dei giochi: come le console contrassegnano i giochi di un'altra piattaforma (una fascia in cima alla
copertina con il nome), sulle tessere dei giochi c'è una fascia con il loro negozio: STEAM, PC (aggiunti a mano),
EPIC GAMES…

Il testo non si taglia mai: si prova la scritta intera, poi rimpicciolita fino a un minimo, poi la forma breve
(«short»), poi solo il colore della fascia. Le fasce di serie sono segnaposto: si cambiano (testo, colori,
un'immagine PNG al posto del disegno, oppure spente) nel Qube Developer Kit, scheda «Fasce dei giochi», che scrive
~/.local/share/qube/badges.json.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPixmap

import theme

# segnaposto di serie: {piattaforma: {label, short, color, text, image}}
DEFAULTS = {
    "steam": {"label": "STEAM", "short": "STM", "color": "#1b2838", "color2": "#2a475e", "text": "#c7d5e0"},
    # giochi importati in Qube: la fascia «notifica» disegnata dal vivo (style "qube"), bianca sui temi scuri e
    # viola su quelli chiari; label è la scritta a destra
    "manual": {"label": "IMPORTED", "short": "", "color": "#2b3138", "color2": "#4a5560", "text": "#ffffff",
               "style": "qube"},
    "epic": {"label": "EPIC GAMES", "short": "EPIC", "color": "#202020", "color2": "#3a3a3a", "text": "#ffffff"},
    "gog": {"label": "GOG", "short": "GOG", "color": "#5c2a87", "color2": "#86328a", "text": "#ffffff"},
    "ubisoft": {"label": "UBISOFT CONNECT", "short": "UBISOFT", "color": "#0b3a75", "color2": "#1460b8",
                "text": "#ffffff"},
    "ea": {"label": "EA APP", "short": "EA", "color": "#c4122f", "color2": "#ff4747", "text": "#ffffff"},
    "riot": {"label": "RIOT GAMES", "short": "RIOT", "color": "#b31b1b", "color2": "#eb0029", "text": "#ffffff"},
}
KINDS = ("wide", "small", "tall")                  # formati di tessera: ognuno può avere la sua immagine
FIELDS = ("label", "short", "color", "color2", "text", "image", "style") + tuple(f"image_{k}" for k in KINDS)
MIN_PX = 9

_conf: dict | None = None
_conf_t = 0.0
_imgs: dict = {}


def config_file() -> Path:
    from library import data_dir
    return data_dir() / "badges.json"


def config() -> dict:
    """{"enabled": bool, "platforms": {piattaforma: {...}}}: segnaposto + modifiche del Developer Kit."""
    global _conf, _conf_t
    now = time.monotonic()
    if _conf is not None and now - _conf_t < 5:
        return _conf
    raw = {}
    try:
        raw = json.loads(config_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    plats = {k: dict(v) for k, v in DEFAULTS.items()}
    for k, v in (raw.get("platforms") or {}).items():
        if isinstance(v, dict):
            plats.setdefault(k, {}).update({f: v[f] for f in FIELDS if f in v})
    pack = _pack_badges()                            # il pacchetto scelto vince sulle modifiche locali
    for k, v in (pack.get("platforms") or {}).items():
        if isinstance(v, dict):
            plats.setdefault(k, {}).update({f: v[f] for f in FIELDS if f in v})
    for key in ("enabled", "size"):
        if key in pack:
            raw[key] = pack[key]
    _conf = {"enabled": raw.get("enabled", True), "size": float(raw.get("size", 12)), "platforms": plats}
    _conf_t = now
    return _conf


def _pack_badges() -> dict:
    """fasce/fasce.json del pacchetto scelto in Impostazioni (quello dei suoni), con le immagini in percorsi pieni."""
    try:
        import packs
        import settings
        pk = packs.by_key(settings.load().ui_sound_pack)
        if pk is None:
            return {}
        d = pk.path / packs.BADGES_DIR
        data = json.loads((d / "fasce.json").read_text(encoding="utf-8"))
    except Exception:                                 # noqa: BLE001  (niente pacchetto o file rovinato)
        return {}
    for st in (data.get("platforms") or {}).values():
        if isinstance(st, dict):
            for f in list(st):
                if f.startswith("image") and st[f]:
                    st[f] = str(d / st[f])
    return data


def save(conf: dict) -> None:
    """Dal Developer Kit: salva solo ciò che è diverso dai segnaposto."""
    global _conf
    out = {"enabled": bool(conf.get("enabled", True)), "size": float(conf.get("size", 12)), "platforms": {}}
    for k, v in (conf.get("platforms") or {}).items():
        diff = {f: v[f] for f in FIELDS if f in v and v[f] != DEFAULTS.get(k, {}).get(f, "")}
        if diff:
            out["platforms"][k] = diff
    config_file().write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    _conf = None


def style_for(game) -> dict | None:
    if game is None:
        return None
    c = config()
    if not c["enabled"]:
        return None
    # Minecraft (la voce unica) è disegnato come un gioco importato in Qube
    st = c["platforms"].get("manual" if getattr(game, "qube_group", "") == "minecraft" else game.platform)
    if not st or not (st.get("label") or st.get("image") or st.get("style") == "qube"):
        return None
    return st


def height(r: QRectF) -> float:
    """Altezza della fascia: «size» per cento dell'altezza della tessera (Developer Kit), entro 14–64 px."""
    pct = max(5.0, min(30.0, float(config().get("size", 12))))
    top = 120.0 if r.height() > r.width() else 64.0  # verticali: la griglia è calcolata sulla percentuale
    return max(14.0, min(top, r.height() * pct / 100))


def portrait_aspect(base: float = 2 / 3) -> float:
    """Proporzioni delle tessere verticali con la fascia: più alte della copertina quanto la fascia, così la
    copertina (2:3) ci sta intera sotto la fascia."""
    c = config()
    if not c.get("enabled", True):
        return base
    pct = max(5.0, min(30.0, float(c.get("size", 12)))) / 100
    return base * (1 - pct)


def badge_family() -> str:
    """Le fasce usano sempre il carattere del tema di serie di Qube (Outfit), qualunque tema sia attivo."""
    try:
        return theme._family("outfit") or theme.FONT_FAMILY
    except Exception:                                 # noqa: BLE001
        return theme.FONT_FAMILY


def kind(r: QRectF) -> str:
    """Formato della tessera: verticale, larga (la grande) o piccola."""
    if r.height() > r.width() * 1.05:
        return "tall"
    return "wide" if r.width() >= 250 else "small"


def _image(path: str) -> QPixmap | None:
    try:                                             # la chiave tiene la data del file: rifatta, si ricarica
        key = (path, Path(path).stat().st_mtime_ns)
    except OSError:
        return None
    if key not in _imgs:
        pm = QPixmap(path)
        _imgs[key] = None if pm.isNull() else pm
    return _imgs[key]


def fit_text(label: str, short: str, width: float, size: float, family: str) -> tuple[str, QFont | None]:
    """La scritta che sta intera in `width`: intera, rimpicciolita fino a MIN_PX, poi quella breve. ("", None) se
    nemmeno quella ci sta: allora la fascia resta senza testo (meglio che tagliata)."""
    for text in (label, short):
        if not text:
            continue
        s = size
        while s >= MIN_PX:
            f = QFont(family)
            f.setPixelSize(int(s))
            f.setWeight(QFont.Bold)
            f.setLetterSpacing(QFont.PercentageSpacing, 108)
            if QFontMetricsF(f).horizontalAdvance(text) <= width:
                return text, f
            s -= 1
    return "", None


def paint(p: QPainter, r: QRectF, game) -> float:
    """Disegna la fascia in cima alla tessera; restituisce la sua altezza (0 se non c'è), così le etichette
    della tessera vanno sotto."""
    st = style_for(game)
    if st is None:
        return 0.0
    bh = height(r)
    band = QRectF(r.x(), r.y(), r.width(), bh)
    p.save()
    p.setClipRect(r)
    path = st.get(f"image_{kind(r)}") or st.get("image") or ""
    img = _image(path) if path else None
    if img is not None:                              # immagine del Developer Kit: intera in ogni tessera, centrata
        sc = min(band.width() / max(1, img.width()), bh / max(1, img.height()))   # intera, solo ridimensionata
        sw, sh = img.width() * sc, img.height() * sc
        g = QLinearGradient(band.topLeft(), band.topRight())   # dietro l'immagine il gradiente della fascia
        g.setColorAt(0, QColor(st.get("color", "#222222")))
        g.setColorAt(1, QColor(st.get("color2", st.get("color", "#444444"))))
        p.fillRect(band, g)
        p.drawPixmap(QRectF(band.center().x() - sw / 2, band.center().y() - sh / 2, sw, sh), img, QRectF(img.rect()))
        p.restore()
        return bh
    if st.get("style") == "qube":
        paint_qube(p, band, st.get("label", ""))
        p.restore()
        return bh
    g = QLinearGradient(band.topLeft(), band.topRight())
    g.setColorAt(0, QColor(st.get("color", "#222222")))
    g.setColorAt(1, QColor(st.get("color2", st.get("color", "#444444"))))
    p.fillRect(band, g)
    p.fillRect(QRectF(band.x(), band.bottom() - 1, band.width(), 1), QColor(255, 255, 255, 60))
    pad = bh * 0.45
    text, font = fit_text(st.get("label", ""), st.get("short", ""), band.width() - 2 * pad, max(MIN_PX, bh * 0.6),
                          badge_family())
    if font is not None:
        p.setFont(font)
        p.setPen(QColor(st.get("text", "#ffffff")))
        p.drawText(band.adjusted(pad, 0, -pad, 0), Qt.AlignVCenter | Qt.AlignLeft, text)
    p.restore()
    return bh


QUBE_VIOLET = "#6d7cff"
PREVIEW_LIGHT: bool | None = None                  # il Developer Kit la forza per mostrare tutte e due


def paint_qube(p: QPainter, band: QRectF, label: str = "IMPORTED", light: bool | None = None) -> None:
    """La fascia dei giochi importati, come una notifica di Qube già aperta: a sinistra la faccia frontale del
    cubo (quadrata, col cubo bianco), poi la faccia di destra srotolata con «qube» e, se c'è posto, `label`.
    Temi scuri: faccia srotolata bianca; temi chiari: viola."""
    import brand
    from PySide6.QtCore import QPointF
    if light is None:
        light = PREVIEW_LIGHT if PREVIEW_LIGHT is not None else not getattr(theme, "DARK", True)
    if light:
        panel, ink, f1, f2, hinge = QColor("#5a68f0"), QColor("#ffffff"), QColor("#2a2f7a"), QColor("#1d2160"), 90
    else:
        panel, ink, f1, f2, hinge = QColor("#f3f5f6"), QColor("#2b3036"), QColor(QUBE_VIOLET), QColor("#4a56d8"), 60
    x, y, w, h = band.x(), band.y(), band.width(), band.height()
    p.fillRect(band, panel)
    sh = QLinearGradient(x + h, 0, x + h * 1.5, 0)   # piega: dove la faccia si è aperta
    sh.setColorAt(0, QColor(0, 0, 0, hinge))
    sh.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(QRectF(x + h, y, h * 0.5, h), sh)
    g = QLinearGradient(0, y, 0, y + h)
    g.setColorAt(0, f1.lighter(112))
    g.setColorAt(1, f2)
    p.fillRect(QRectF(x, y, h, h), g)
    brand.paint_cube(p, QPointF(x + h / 2, y + h / 2), h * 0.56, QColor("#ffffff"))
    if w / h <= 2.2:
        return
    f = QFont(badge_family())
    f.setPixelSize(max(MIN_PX, int(h * 0.44)))
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    p.setPen(ink)
    tx = x + h + h * 0.32
    p.drawText(QRectF(tx, y, w, h), Qt.AlignVCenter | Qt.AlignLeft, "qube")
    used = tx + QFontMetricsF(f).horizontalAdvance("qube") + h * 0.6
    if label and w / h > 5:                          # la scritta a destra solo se ci sta leggibile
        lf = QFont(badge_family())
        lf.setPixelSize(int(h * 0.26))
        lf.setWeight(QFont.Bold)
        lf.setLetterSpacing(QFont.PercentageSpacing, 130)
        if lf.pixelSize() >= MIN_PX and QFontMetricsF(lf).horizontalAdvance(label) <= x + w - h * 0.4 - used:
            c = QColor(ink)
            c.setAlpha(150)
            p.setFont(lf)
            p.setPen(c)
            p.drawText(QRectF(x, y, w - h * 0.4, h), Qt.AlignVCenter | Qt.AlignRight, label)
