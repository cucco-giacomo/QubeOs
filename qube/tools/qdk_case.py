"""Qube Developer Kit · Custodia: la copertina stampabile di una custodia DVD con la grafica di Qube.

Il foglio è quello delle custodie DVD standard (Amaray): retro + dorso + fronte, alti 183 mm, con 3 mm di
abbondanza tutto intorno. Si parte da «Crea layout» (titolo, immagini, descrizione: il resto lo impagina Qube),
poi si ritocca tutto a mano: ogni immagine, testo e fascia si sposta, si ridimensiona e si modifica.
L'interno custodia è un secondo foglio delle stesse misure (documento["inside"]), stampato sul retro del primo:
nelle custodie trasparenti si vede quando la custodia è aperta.
Si esporta in PDF (A4 orizzontale con crocini e pieghe, oppure al formato esatto) o in PNG a 300 dpi.

Le misure degli elementi sono in millimetri, con l'origine nell'angolo in alto a sinistra dell'abbondanza.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSize, QSizeF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPageLayout, QPageSize, QPainter,
                           QPainterPath, QPdfWriter, QPen, QTextOption)
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QPlainTextEdit, QPushButton,
                               QScrollArea, QSlider, QSpinBox, QSplitter, QVBoxLayout, QWidget, QFrame, QApplication)

import badges

BLEED = 3.0           # abbondanza (mm)
FACE_W = 129.5        # fronte e retro (mm): 129,5 + 14 + 129,5 = 273 mm, come le custodie DVD standard
HEIGHT = 183.0
DISC = 120.0          # diametro del disco (mm)
SAFE = 5.0            # margine di sicurezza dentro il taglio: i testi stanno qui dentro
SPINES = [(14.0, "14 mm · DVD standard"), (9.0, "9 mm · slim"), (7.0, "7 mm · slim sottile"), (27.0, "27 mm · doppia")]
# valutazioni: i loghi PEGI ed ESRB stanno in assets/ratings (sistema-valore.svg, col «+» scritto «plus»)
RATING_SYSTEMS = [("pegi", "PEGI (Europa)"), ("esrb", "ESRB (America)"), ("qube", "Riquadro semplice")]
RATINGS = {
    "pegi": [(x, f"PEGI {x}") for x in ("3", "7", "12", "16", "18")],
    "esrb": [("E", "E · Everyone"), ("E10+", "E10+ · Everyone 10+"), ("T", "T · Teen"), ("M", "M · Mature 17+"),
             ("AO", "AO · Adults Only 18+"), ("RP", "RP · Rating Pending")],
    "qube": [(x, x) for x in ("3+", "7+", "12+", "16+", "18+")],
}
PT = 0.3528           # 1 punto tipografico in mm

STYLES = {   # sfondo, testo, testo secondario, riquadri, fascia chiara
    "dark": ("#15171c", "#f3f5f6", "#a9b0ba", "#232730", False),
    "light": ("#eef0f3", "#1f2329", "#5b636e", "#ffffff", True),
    "violet": ("#2a2f7a", "#ffffff", "#c9cdf7", "#3a40a0", False),
}
STYLE_NAMES = [("dark", "Qube scuro"), ("light", "Qube chiaro"), ("violet", "Qube viola")]


# lingua della custodia: le scritte fisse e la lingua in cui si chiedono i testi a Steam
CASE_LANGS = [("it", "Italiano", "italian"), ("en", "English", "english"), ("de", "Deutsch", "german"),
              ("fr", "Français", "french"), ("es", "Español", "spanish"), ("pl", "Polski", "polish"),
              ("ru", "Русский", "russian"), ("ja", "日本語", "japanese")]
WORDS = {
    "it": {"genre": "Genere", "modes": "Modalità", "dev": "Sviluppatore", "rel": "Uscita", "langs": "Lingue",
           "age": "ETÀ", "title": "Titolo del gioco",
           "desc": "Scrivi qui la descrizione del gioco: di cosa parla, cosa si fa, perché giocarci."},
    "en": {"genre": "Genre", "modes": "Modes", "dev": "Developer", "rel": "Release", "langs": "Languages",
           "age": "AGE", "title": "Game title", "desc": "Write the game description here."},
    "de": {"genre": "Genre", "modes": "Modi", "dev": "Entwickler", "rel": "Erscheinung", "langs": "Sprachen",
           "age": "ALTER", "title": "Spieltitel", "desc": "Beschreibe hier das Spiel."},
    "fr": {"genre": "Genre", "modes": "Modes", "dev": "Développeur", "rel": "Sortie", "langs": "Langues",
           "age": "ÂGE", "title": "Titre du jeu", "desc": "Écris ici la description du jeu."},
    "es": {"genre": "Género", "modes": "Modos", "dev": "Desarrollador", "rel": "Lanzamiento", "langs": "Idiomas",
           "age": "EDAD", "title": "Título del juego", "desc": "Escribe aquí la descripción del juego."},
    "pl": {"genre": "Gatunek", "modes": "Tryby", "dev": "Producent", "rel": "Premiera", "langs": "Języki",
           "age": "WIEK", "title": "Tytuł gry", "desc": "Tutaj wpisz opis gry."},
    "ru": {"genre": "Жанр", "modes": "Режимы", "dev": "Разработчик", "rel": "Выход", "langs": "Языки",
           "age": "ВОЗР.", "title": "Название игры", "desc": "Напиши здесь описание игры."},
    "ja": {"genre": "ジャンル", "modes": "モード", "dev": "開発", "rel": "発売日", "langs": "言語",
           "age": "年齢", "title": "ゲームタイトル", "desc": "ここにゲームの説明を書いてください。"},
}
_LANG_KEYS = ("genre", "modes", "dev", "rel", "langs")


def word(lang: str, key: str) -> str:
    return WORDS.get(lang, WORDS["it"]).get(key) or WORDS["it"][key]


def relabel(line: str, lang: str) -> str:
    """«Genere: Indie» → «Genre: Indie»: cambia l'etichetta di una riga dei dettagli nella lingua scelta."""
    head, sep, rest = line.partition(":")
    if sep:
        for k in _LANG_KEYS:
            if any(head.strip() == w[k] for w in WORDS.values()):
                return f"{word(lang, k)}:{rest}"
    return line


def auto_lang(languages: list[str]) -> str:
    """Lingua della custodia secondo le lingue del gioco (nomi inglesi di Steam): l'italiano se c'è, se no inglese."""
    names = {x.strip().lower() for x in languages}
    return "it" if names & {"italian", "italiano"} or not names else "en"


def sheet_size(spine: float) -> QSizeF:
    return QSizeF(2 * FACE_W + spine + 2 * BLEED, HEIGHT + 2 * BLEED)


def panels(spine: float) -> dict[str, QRectF]:
    """Le tre facce, al taglio (senza abbondanza)."""
    b = BLEED
    return {"back": QRectF(b, b, FACE_W, HEIGHT), "spine": QRectF(b + FACE_W, b, spine, HEIGHT),
            "front": QRectF(b + FACE_W + spine, b, FACE_W, HEIGHT)}


def panel_bleed(spine: float, name: str) -> QRectF:
    """La faccia allargata fino al bordo dell'abbondanza (dove serve)."""
    r = QRectF(panels(spine)[name])
    r.adjust(0, -BLEED, 0, BLEED)
    if name == "back":
        r.adjust(-BLEED, 0, 0, 0)
    if name == "front":
        r.adjust(0, 0, BLEED, 0)
    return r


# ---------------------------------------------------------------- codice a barre (EAN-13)

BARCODE_W, BARCODE_H = 30.0, 20.0     # mm: circa l'80% della misura standard, il minimo che i lettori leggono bene
_EAN_L = ("0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011")
_EAN_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")


def ean13(code: str) -> str:
    """Le 13 cifre del codice: la tredicesima è di controllo e si ricalcola sempre. "" se le cifre non sono 12 o 13."""
    d = "".join(c for c in code if c in "0123456789")
    if len(d) not in (12, 13):
        return ""
    d = d[:12]
    return d + str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(d)) % 10)


def ean13_for(title: str) -> str:
    """Un codice inventato ma valido, sempre lo stesso per lo stesso titolo. Comincia per 2: sono i numeri riservati
    all'uso interno, che non appartengono a nessun prodotto in vendita."""
    import hashlib
    n = int(hashlib.sha1(title.strip().lower().encode("utf-8")).hexdigest(), 16)
    return ean13(f"2{n % 10 ** 11:011d}")


def ean13_bars(code: str) -> str:
    """I 95 moduli del codice (1 = barra) da 13 cifre."""
    left = ""
    for c, par in zip(code[1:7], _EAN_PARITY[int(code[0])]):
        bits = _EAN_L[int(c)]
        left += bits if par == "L" else "".join("10"[int(b)] for b in reversed(bits))
    right = "".join("".join("10"[int(b)] for b in _EAN_L[int(c)]) for c in code[7:])
    return "101" + left + "01010" + right + "101"


def _draw_barcode(p: QPainter, r: QRectF, it: dict) -> None:
    """Il codice su fondo bianco, coi margini vuoti che servono ai lettori (11 moduli a sinistra e 7 a destra)."""
    p.fillRect(r, QColor("#ffffff"))
    code = ean13(it.get("text", ""))
    p.scale(0.1, 0.1)
    rr = QRectF(r.x() * 10, r.y() * 10, r.width() * 10, r.height() * 10)
    f = QFont(_family())
    f.setWeight(QFont.DemiBold)
    p.setPen(QColor("#000000"))
    if not code:
        f.setPixelSize(22)
        p.setFont(f)
        p.drawText(rr, Qt.AlignCenter | Qt.TextWordWrap, "servono\n12 o 13 cifre")
        return
    m = rr.width() / 113
    x0, top = rr.x() + 11 * m, rr.y() + rr.height() * 0.07
    digits = min(rr.height() * 0.17, 10 * m)
    low = rr.bottom() - rr.height() * 0.05 - digits    # fin qui le barre normali; quelle di guardia scendono di più
    p.setRenderHint(QPainter.Antialiasing, False)      # barre nette: i bordi sfumati confondono i lettori
    bars = ean13_bars(code)
    i = 0
    while i < 95:
        j = i
        while j < 95 and bars[j] == bars[i]:
            j += 1
        if bars[i] == "1":
            guard = i < 3 or 45 <= i < 50 or i >= 92
            p.fillRect(QRectF(x0 + i * m, top, (j - i) * m, low + (digits * 0.5 if guard else 0) - top), QColor("#000000"))
        i = j
    p.setRenderHint(QPainter.Antialiasing)
    f.setPixelSize(max(1, round(digits)))
    p.setFont(f)
    box = digits * 1.3
    p.drawText(QRectF(rr.x(), low, 10 * m, box), Qt.AlignCenter, code[0])
    for start, part in ((3, code[1:7]), (50, code[7:])):
        for n, c in enumerate(part):
            p.drawText(QRectF(x0 + (start + 7 * n) * m, low, 7 * m, box), Qt.AlignCenter, c)


def _clear(c: str) -> str:
    q = QColor(c)
    q.setAlpha(0)
    return q.name(QColor.HexArgb)


def _family() -> str:
    return badges.badge_family()


# ---------------------------------------------------------------- disegno

_img_cache: dict = {}


def load_image(path: str, preview: bool) -> QImage | None:
    if not path:
        return None
    try:
        mt = Path(path).stat().st_mtime
    except OSError:
        return None
    key = (path, preview, mt)
    img = _img_cache.get(key)
    if img is None:
        img = QImage(path)
        if img.isNull():
            return None
        if preview and max(img.width(), img.height()) > 1800:
            img = img.scaled(1800, 1800, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        if len(_img_cache) > 40:
            _img_cache.clear()
        _img_cache[key] = img
    return img


def item_rect(it: dict) -> QRectF:
    return QRectF(it["x"], it["y"], it["w"], it["h"])


def image_extent(it: dict) -> QRectF | None:
    """Dove sta l'immagine intera (anche la parte fuori dal riquadro), in millimetri. Solo orizzontale."""
    img = load_image(it.get("path", ""), True)
    if img is None or int(it.get("rot", 0)) % 360:
        return None
    r = item_rect(it)
    iw, ih = img.width(), img.height()
    sc = (max if it.get("fit", "cover") == "cover" else min)(r.width() / iw, r.height() / ih) * float(it.get("zoom", 1.0))
    dw, dh = iw * sc, ih * sc
    cx = r.center().x() + float(it.get("ox", 0)) * r.width()
    cy = r.center().y() + float(it.get("oy", 0)) * r.height()
    return QRectF(cx - dw / 2, cy - dh / 2, dw, dh)


def _local(p: QPainter, it: dict) -> QRectF:
    """Ruota il pittore attorno al riquadro dell'elemento; restituisce il riquadro locale (già ruotato)."""
    r = item_rect(it)
    rot = int(it.get("rot", 0)) % 360
    if rot in (90, 270):
        c = r.center()
        p.translate(c)
        p.rotate(rot)
        return QRectF(-r.height() / 2, -r.width() / 2, r.height(), r.width())
    return r


def draw_item(p: QPainter, it: dict, preview: bool = True) -> None:
    p.save()
    p.setOpacity(float(it.get("opacity", 1.0)))
    r = _local(p, it)
    t = it["type"]
    if t == "rect":
        if it.get("fill2"):
            g = QLinearGradient(0, r.top(), 0, r.bottom())
            if it.get("horizontal"):
                g = QLinearGradient(r.left(), 0, r.right(), 0)
            g.setColorAt(0, QColor(it.get("fill", "#000000")))
            if it.get("hold"):                         # fin qui (0-1) resta il primo colore, poi sfuma
                g.setColorAt(float(it["hold"]), QColor(it.get("fill", "#000000")))
            g.setColorAt(1, QColor(it["fill2"]))
            p.fillRect(r, g)
        else:
            p.fillRect(r, QColor(it.get("fill", "#000000")))
    elif t == "image":
        img = load_image(it.get("path", ""), preview)
        if img is None:
            p.fillRect(r, QColor(128, 128, 128, 60))
            p.setPen(QPen(QColor(160, 160, 160), 0.4, Qt.DashLine))
            p.drawRect(r)
            f = QFont(_family())
            f.setPixelSize(4)
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter | Qt.TextWordWrap, "immagine\n(trascinala qui)")
        else:
            p.save()
            p.setClipRect(r, Qt.IntersectClip)
            iw, ih = img.width(), img.height()
            fit = it.get("fit", "cover")
            sc = (max if fit == "cover" else min)(r.width() / iw, r.height() / ih) * float(it.get("zoom", 1.0))
            dw, dh = iw * sc, ih * sc
            cx = r.center().x() + float(it.get("ox", 0)) * r.width()
            cy = r.center().y() + float(it.get("oy", 0)) * r.height()
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawImage(QRectF(cx - dw / 2, cy - dh / 2, dw, dh), img)
            p.restore()
        if it.get("border"):
            p.setPen(QPen(QColor(it["border"]), 0.5))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r.adjusted(0.25, 0.25, -0.25, -0.25))
    elif t == "text":
        _draw_text(p, r, it)
    elif t == "qube":
        _draw_band(p, r, it)
    elif t == "age":
        _draw_age(p, r, it)
    elif t == "barcode":
        _draw_barcode(p, r, it)
    p.restore()


def _font(it: dict) -> QFont:
    f = QFont(_family())
    f.setPixelSize(max(1, round(float(it.get("size", 10)) * PT * 10)))   # in decimi di millimetro
    f.setWeight(QFont.Bold if it.get("bold") else QFont.Normal)
    f.setItalic(bool(it.get("italic")))
    if it.get("spacing"):
        f.setLetterSpacing(QFont.PercentageSpacing, float(it["spacing"]))
    return f


def text_height(text: str, size: float, width: float, bold: bool = False) -> float:
    """Altezza (mm) che occupa un testo a capo largo `width` mm."""
    fm = QFontMetricsF(_font({"size": size, "bold": bold}))
    r = fm.boundingRect(QRectF(0, 0, width * 10, 100000), int(Qt.AlignLeft | Qt.TextWordWrap), text)
    return r.height() / 10


def _draw_text(p: QPainter, r: QRectF, it: dict) -> None:
    text = it.get("text", "")
    if it.get("upper"):
        text = text.upper()
    p.scale(0.1, 0.1)                                   # i caratteri lavorano in decimi di millimetro
    rr = QRectF(r.x() * 10, r.y() * 10, r.width() * 10, r.height() * 10)
    f = _font(it)
    p.setFont(f)
    opt = QTextOption()
    opt.setWrapMode(QTextOption.WordWrap)
    al = {"left": Qt.AlignLeft, "center": Qt.AlignHCenter, "right": Qt.AlignRight}.get(it.get("align", "left"), Qt.AlignLeft)
    va = {"top": Qt.AlignTop, "middle": Qt.AlignVCenter, "bottom": Qt.AlignBottom}.get(it.get("valign", "top"), Qt.AlignTop)
    opt.setAlignment(al)
    if it.get("shadow"):
        p.setPen(QColor(0, 0, 0, 150))
        _text_block(p, rr.translated(4, 5), text, f, opt, va)
    p.setPen(QColor(it.get("color", "#ffffff")))
    _text_block(p, rr, text, f, opt, va)


def _text_block(p: QPainter, rr: QRectF, text: str, f: QFont, opt: QTextOption, va) -> None:
    if va == Qt.AlignTop:
        p.drawText(rr, text, opt)
        return
    fm = QFontMetricsF(f)
    br = fm.boundingRect(rr, int(opt.alignment()) | Qt.TextWordWrap, text)
    h = br.height()
    y = rr.top() + (rr.height() - h) / (2 if va == Qt.AlignVCenter else 1)
    p.drawText(QRectF(rr.left(), y, rr.width(), h + 2), text, opt)


def _draw_band(p: QPainter, r: QRectF, it: dict) -> None:
    """La fascia di Qube (come sulle tessere dei giochi importati). `ext_top` mm: prolunga nell'abbondanza."""
    light = bool(it.get("light"))
    ext = float(it.get("ext_top", 0))
    p.scale(0.1, 0.1)
    rr = QRectF(r.x() * 10, r.y() * 10, r.width() * 10, r.height() * 10)
    if ext > 0:   # l'abbondanza sopra: gli stessi colori della fascia, senza deformare la faccia del cubo
        panel = QColor("#5a68f0") if light else QColor("#f3f5f6")
        face = QColor("#2a2f7a").lighter(112) if light else QColor(badges.QUBE_VIOLET).lighter(112)
        top = QRectF(rr.x(), rr.y() - ext * 10, rr.width(), ext * 10 + 1)
        p.fillRect(top, panel)
        p.fillRect(QRectF(rr.x(), top.y(), min(rr.height(), rr.width()), top.height()), face)
    p.setClipRect(rr.adjusted(0, -ext * 10 - 1, 0, 0), Qt.IntersectClip)   # la piega non esce dal riquadro
    badges.paint_qube(p, rr, it.get("label", ""), light)


_ratings: dict = {}


def rating_logo(system: str, value: str):
    """Il logo vettoriale (QSvgRenderer) di una valutazione PEGI o ESRB, None se non c'è."""
    if (system, value) not in _ratings:
        from PySide6.QtSvg import QSvgRenderer
        import icons
        f = icons.asset(f"ratings/{system}-{value.replace('+', 'plus')}.svg")
        logo = QSvgRenderer(str(f)) if value and Path(f).is_file() else None
        _ratings[system, value] = logo if logo is not None and logo.isValid() else None
    return _ratings[system, value]


def rating_width(system: str, value: str, h: float) -> float:
    """Larghezza (mm) del logo alto `h`: i loghi non si deformano mai."""
    logo = rating_logo(system, value)
    return h * logo.viewBoxF().width() / logo.viewBoxF().height() if logo is not None else h * 0.8


def _draw_age(p: QPainter, r: QRectF, it: dict) -> None:
    """La valutazione: il logo PEGI o ESRB, oppure un riquadro generico con l'età consigliata."""
    logo = rating_logo(it.get("system", ""), it.get("text", ""))
    if logo is not None:
        w = min(r.width(), rating_width(it["system"], it["text"], r.height()))
        h = w / rating_width(it["system"], it["text"], 1.0)
        p.setRenderHint(QPainter.Antialiasing)
        logo.render(p, QRectF(r.center().x() - w / 2, r.center().y() - h / 2, w, h))
        return
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(r, 1.2, 1.2)
    p.fillPath(path, QColor(it.get("fill", "#ffffff")))
    p.scale(0.1, 0.1)
    rr = QRectF(r.x() * 10, r.y() * 10, r.width() * 10, r.height() * 10)
    f = QFont(_family())
    f.setWeight(QFont.Bold)
    f.setPixelSize(int(rr.height() * 0.5))
    p.setFont(f)
    p.setPen(QColor(it.get("color", "#15171c")))
    p.drawText(rr.adjusted(0, 0, 0, -rr.height() * 0.18), Qt.AlignCenter, it.get("text", ""))
    f.setPixelSize(max(1, int(rr.height() * 0.16)))
    f.setWeight(QFont.DemiBold)
    p.setFont(f)
    p.drawText(rr.adjusted(0, rr.height() * 0.62, 0, 0), Qt.AlignHCenter | Qt.AlignTop, it.get("label", "ETÀ"))


def draw_sheet(p: QPainter, doc: dict, preview: bool = True) -> None:
    """Disegna il foglio intero (in millimetri: chi chiama ha già scalato il pittore)."""
    sz = sheet_size(doc["spine"])
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setClipRect(QRectF(0, 0, sz.width(), sz.height()), Qt.IntersectClip)
    p.fillRect(QRectF(0, 0, sz.width(), sz.height()), QColor(doc.get("bg", "#15171c")))
    for it in doc["items"]:
        if not it.get("hidden"):
            draw_item(p, it, preview)
    p.restore()


def draw_guides(p: QPainter, doc: dict, k: float) -> None:
    """Abbondanza, taglio, pieghe e margine di sicurezza (solo a schermo). `k`: pixel per millimetro."""
    s = doc["spine"]
    sz = sheet_size(s)
    trim = QRectF(BLEED, BLEED, sz.width() - 2 * BLEED, HEIGHT)
    p.save()
    shade = QPainterPath()
    shade.addRect(QRectF(0, 0, sz.width(), sz.height()))
    inner = QPainterPath()
    inner.addRect(trim)
    p.fillPath(shade.subtracted(inner), QColor(255, 255, 255, 70))
    p.setPen(QPen(QColor("#ff4d6d"), 1.2 / k))
    p.drawRect(trim)
    p.setPen(QPen(QColor("#ffd43b"), 1.0 / k, Qt.DashLine))
    pn = panels(s)
    for x in (pn["spine"].left(), pn["spine"].right()):
        p.drawLine(QPointF(x, 0), QPointF(x, sz.height()))
    p.setPen(QPen(QColor("#4dabf7"), 1.0 / k, Qt.DotLine))
    for name in ("back", "front"):
        p.drawRect(pn[name].adjusted(SAFE, SAFE, -SAFE, -SAFE))
    if doc.get("side") == "inside":                    # dove sta il disco (circa: cambia un po' da custodia a custodia)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(pn["front"].center(), DISC / 2, DISC / 2)
    p.restore()


def snap_lines(doc: dict) -> tuple[list[float], list[float]]:
    s = doc["spine"]
    sz = sheet_size(s)
    pn = panels(s)
    xs = [0, BLEED, sz.width() - BLEED, sz.width(), pn["spine"].left(), pn["spine"].right(), pn["spine"].center().x(),
          pn["back"].center().x(), pn["front"].center().x(), pn["back"].left() + SAFE, pn["back"].right() - SAFE,
          pn["front"].left() + SAFE, pn["front"].right() - SAFE]
    ys = [0, BLEED, BLEED + HEIGHT, sz.height(), BLEED + SAFE, BLEED + HEIGHT - SAFE, BLEED + HEIGHT / 2]
    return xs, ys


def barcode_box(spine: float) -> dict:
    """Il posto del codice a barre: sul retro in basso a destra, al centro della riga in fondo."""
    r = panels(spine)["back"]
    return {"x": r.right() - SAFE - 3 - BARCODE_W, "y": r.bottom() - 13 - BARCODE_H / 2, "w": BARCODE_W, "h": BARCODE_H}


# ---------------------------------------------------------------- layout guidato

def build(spec: dict) -> dict:
    """Impagina la custodia da una descrizione: titolo, immagini, testi. Restituisce il documento modificabile."""
    s = float(spec.get("spine", 14.0))
    style = spec.get("style", "dark")
    lg = spec.get("case_lang", "it")
    spec = dict(spec)
    if not spec.get("title") or spec["title"] in [w["title"] for w in WORDS.values()]:
        spec["title"] = word(lg, "title")
    bg, ink, ink2, boxc, light = STYLES.get(style, STYLES["dark"])
    pn = panels(s)
    sz = sheet_size(s)
    items: list[dict] = []
    band_h = s if 12 <= s <= 18 else 15.0          # col dorso standard il cubo del dorso è quadrato e alto quanto la fascia
    label = spec.get("label", "") or "IMPORTED"

    def add(**kw):
        kw.setdefault("name", kw["type"])
        items.append(kw)
        return kw

    # ---- fronte: copertina a tutta pagina, fascia Qube in alto, titolo (o logo) in basso
    fb = panel_bleed(s, "front")
    img_top = pn["front"].top() + band_h
    add(type="image", name="Copertina", path=spec.get("cover", ""), x=fb.x(), y=img_top, w=fb.width(),
        h=fb.bottom() - img_top, fit="cover")
    rate = {"system": spec.get("rating_system", "qube"), "text": spec.get("age", "")}
    front_h = 14.0 if rate["system"] == "qube" else 18.0
    front_w = rating_width(rate["system"], rate["text"], front_h)
    ins = front_w + 2 if spec.get("age") else 0.0   # spazio per l'età in basso a sinistra
    if spec.get("title_on_front", True):
        add(type="rect", name="Sfumatura del titolo", fill="#00000000", fill2="#d0000000", x=fb.x(), y=fb.bottom() - 62,
            w=fb.width(), h=62)
        if spec.get("logo"):
            add(type="image", name="Logo", path=spec["logo"], fit="contain", x=pn["front"].x() + 14,
                y=pn["front"].bottom() - 46, w=FACE_W - 28, h=32)
        else:
            add(type="text", name="Titolo", text=spec["title"], size=30, bold=True,
                color="#ffffff", align="center", valign="bottom", shadow=True,
                x=pn["front"].x() + SAFE + 2 + ins, y=pn["front"].bottom() - 52, w=FACE_W - 2 * SAFE - 4 - 2 * ins, h=34)
        if spec.get("subtitle"):
            add(type="text", name="Sottotitolo", text=spec["subtitle"], size=10, color="#e6e8ec", align="center",
                spacing=115, upper=True, x=pn["front"].x() + SAFE + ins, y=pn["front"].bottom() - 16,
                w=FACE_W - 2 * SAFE - 2 * ins, h=8)
    if spec.get("age"):   # l'età consigliata anche sul fronte, in basso a sinistra
        add(type="age", name="Valutazione (fronte)", **rate, label=word(lg, "age"), fill="#ffffff", color="#15171c",
            x=pn["front"].x() + SAFE + 1, y=pn["front"].bottom() - SAFE - front_h, w=front_w, h=front_h)
    # ---- dorso: cubo in alto, titolo in verticale (dal basso verso l'alto), «qube» in fondo
    sb = panel_bleed(s, "spine")
    add(type="rect", name="Fondo del dorso", fill=bg, fill2=QColor(bg).darker(125).name(), x=sb.x(), y=sb.y(),
        w=sb.width(), h=sb.height())
    if s >= 9:
        add(type="text", name="Titolo del dorso", text=spec["title"], size=min(16, s * 0.95),
            bold=True, color=ink, align="center", valign="middle", rot=270,
            x=pn["spine"].x() + 1, y=pn["spine"].y() + band_h + 6, w=s - 2, h=HEIGHT - band_h - 30)
        add(type="text", name="qube (dorso)", text="qube", size=min(11, s * 0.7), bold=True, color=ink2,
            align="center", valign="middle", rot=270, x=pn["spine"].x() + 1, y=pn["spine"].bottom() - 20,
            w=s - 2, h=16)

    # fascia del fronte col suo cubo; sul dorso solo il cubo
    cube = min(s, band_h)
    if cube < band_h:   # dorso stretto: sotto il cubo la stessa faccia, così le due fasce finiscono alla stessa altezza
        add(type="rect", name="Sotto il cubo del dorso", fill="#232766" if light else "#4a56d8",
            x=pn["spine"].x(), y=pn["spine"].y() + cube - 0.1, w=s, h=band_h - cube + 0.1)
    add(type="qube", name="Cubo del dorso", label="", light=light, ext_top=BLEED, x=pn["spine"].x(),
        y=pn["spine"].y(), w=s, h=cube)
    add(type="qube", name="Fascia Qube (fronte)", label=label, light=light, ext_top=BLEED,
        x=pn["front"].x(), y=pn["front"].y(), w=FACE_W + BLEED, h=band_h)
    # ---- retro: niente grafica di Qube. Una locandina: sfondo grande al vivo, titolo sopra, una riga d'accento,
    #      la descrizione, le schermate in fila, i dettagli e le note in fondo
    bb = panel_bleed(s, "back")
    x0 = pn["back"].x() + SAFE + 3
    cw = FACE_W - 2 * (SAFE + 3)
    add(type="rect", name="Fondo del retro", fill=bg, x=bb.x(), y=bb.y(), w=bb.width(), h=bb.height())
    hero_h = 74.0
    if spec.get("background"):
        add(type="image", name="Sfondo del retro", path=spec["background"], fit="cover",
            x=bb.x(), y=bb.y(), w=bb.width(), h=hero_h + BLEED)
        add(type="rect", name="Sfumatura dello sfondo", fill=_clear(bg), fill2=bg,
            x=bb.x(), y=bb.y() + hero_h * 0.45, w=bb.width(), h=hero_h * 0.55 + BLEED + 0.5)
        y = pn["back"].y() + hero_h - 26
    else:
        y = pn["back"].y() + SAFE + 6
    add(type="text", name="Titolo (retro)", text=spec["title"], size=21, bold=True, color=ink,
        shadow=style != "light", valign="bottom", x=x0, y=y, w=cw, h=20)
    y += 22
    add(type="rect", name="Riga d'accento", fill="#ffffff" if style == "violet" else "#5a68f0", x=x0, y=y, w=22, h=1.2)
    y += 5
    desc = spec.get("desc", "") or word(lg, "desc")
    dh = text_height(desc, 8.6, cw) + 2                # alta quanto il testo: lo spazio che avanza va alle schermate
    add(type="text", name="Descrizione", text=desc, size=8.6, color=ink, x=x0, y=y, w=cw, h=max(8.0, dh))
    y += max(8.0, dh) + 4
    shots = [x for x in spec.get("shots", []) if x][:3]
    if shots:   # una grande a sinistra e due impilate a destra; ogni riquadro nelle proporzioni dell'immagine
        gap = 2.5
        asp = []
        for pth in shots:
            im = load_image(pth, True)
            asp.append(im.width() / im.height() if im is not None and im.height() else 16 / 9)
        det_ = [d.strip() for d in spec.get("details", []) if d.strip()]
        det_h = text_height("\n".join(det_[:(len(det_) + 1) // 2]), 7.2, cw / 2 - 2) + 6 if det_ else 0
        room = (pn["back"].bottom() - SAFE - 21) - y - 4           # fino alla riga in fondo
        room -= (12 if spec.get("languages") else 0) + det_h
        room = max(14.0, room)
        boxes = []
        if len(shots) == 3:
            inv = 1 / asp[1] + 1 / asp[2]
            H = (cw - gap + gap / inv) / (asp[0] + 1 / inv)
            k_ = min(1.0, room / H)                    # non c'è posto: tutto più piccolo, centrato
            H *= k_
            ws = (H - gap) / inv
            wb = H * asp[0]
            x1 = x0 + (cw - (wb + gap + ws)) / 2
            boxes = [(x1, y, wb, H), (x1 + wb + gap, y, ws, ws / asp[1]),
                     (x1 + wb + gap, y + ws / asp[1] + gap, ws, ws / asp[2])]
            h = H
        else:
            H = (cw - gap * (len(shots) - 1)) / sum(asp)
            H = min(H, room, 48.0)
            tot = sum(a_ * H for a_ in asp) + gap * (len(shots) - 1)
            xx = x0 + (cw - tot) / 2
            for a_ in asp:
                boxes.append((xx, y, a_ * H, H))
                xx += a_ * H + gap
            h = H
        for i, (bx, by, bw, bh) in enumerate(boxes):
            add(type="image", name=f"Schermata {i + 1}", path=shots[i], fit="contain", border=ink2,
                x=bx, y=by, w=bw, h=bh)
        y += h + 6
    details = [d.strip() for d in spec.get("details", []) if d.strip()]
    if details:
        half = (len(details) + 1) // 2
        dh_ = max(6.0, text_height("\n".join(details[:half]), 7.2, cw / 2 - 2) + 1)
        add(type="text", name="Dettagli", text="\n".join(details[:half]), size=7.2, color=ink2,
            x=x0, y=y, w=cw / 2 - 2, h=dh_)
        if details[half:]:
            add(type="text", name="Dettagli (2)", text="\n".join(details[half:]), size=7.2,
                color=ink2, x=x0 + cw / 2 + 2, y=y, w=cw / 2 - 2, h=dh_)
    bottom = pn["back"].bottom() - SAFE - 3          # la riga in fondo, con «qube» a destra
    strip_y = bottom - 15
    if spec.get("languages"):   # le lingue, sopra la riga in fondo
        add(type="text", name="Lingue", text=word(lg, "langs") + ": " + spec["languages"], size=7, color=ink2, valign="bottom",
            x=x0, y=strip_y - 16, w=cw, h=11)
    add(type="rect", name="Riga in fondo", fill=boxc, opacity=0.9 if style == "light" else 0.6,
        x=bb.x(), y=strip_y - 3, w=bb.width(), h=bb.bottom() - strip_y + 3)
    tx = x0
    if spec.get("age"):
        back_w = rating_width(rate["system"], rate["text"], 15.0)
        add(type="age", name="Valutazione", **rate, label=word(lg, "age"), fill=ink, color=bg,
            x=x0, y=strip_y, w=back_w, h=15)
        tx += back_w + 4
    qx = x0 + cw                                       # dove finisce «qube»: a destra, o accanto al codice a barre
    if spec.get("barcode_on", True):
        add(type="barcode", name="Codice a barre", text=ean13(spec.get("barcode", "")) or ean13_for(spec["title"]),
            **barcode_box(s))
        qx -= BARCODE_W + 4
    if spec.get("footer"):   # note in fondo solo se le scrivi tu
        add(type="text", name="Note in fondo", text=spec["footer"], size=6, color=ink2, valign="middle",
            x=tx, y=strip_y, w=qx - tx - 17, h=15)
    add(type="text", name="qube (retro)", text="qube", size=16, bold=True, color=ink, align="right",
        valign="middle", x=qx - 28, y=strip_y, w=28, h=15)
    on = bool(spec.get("inside_on", True))
    return {"spine": s, "bg": bg, "style": style, "items": items, "spec": spec, "inside_on": on,
            "inside": build_inside(spec) if on else None}


# ---------------------------------------------------------------- interno custodia

def inside_of(doc: dict) -> dict | None:
    """L'interno da stampare insieme alla copertina, se c'è e non è spento."""
    return doc.get("inside") if doc.get("inside_on") else None


def inside_art(spec: dict) -> str:
    """L'illustrazione dell'interno: quella scelta, se no lo sfondo del retro, una schermata o la copertina."""
    for path in (spec.get("inside_image"), spec.get("background"), *spec.get("shots", []), spec.get("cover")):
        if path and load_image(path, True) is not None:
            return path
    return ""


def build_inside(spec: dict) -> dict:
    """Impagina l'interno: un'illustrazione su tutto il foglio, col titolo e il testo a sinistra.

    Il foglio si guarda dal suo retro, quindi le facce sono specchiate: a sinistra (il riquadro «back» di `panels`)
    c'è il rovescio del fronte, a destra (il riquadro «front») il rovescio del retro, che sta dietro al disco."""
    s = float(spec.get("spine", 14.0))
    style = spec.get("style", "dark")
    lg = spec.get("case_lang", "it")
    bg, ink, ink2, _boxc, _light = STYLES.get(style, STYLES["dark"])
    left = panels(s)["back"]
    sz = sheet_size(s)
    items: list[dict] = [{"type": "rect", "name": "Fondo dell'interno", "fill": bg, "fill2": QColor(bg).darker(125).name(),
                          "x": 0, "y": 0, "w": sz.width(), "h": sz.height()}]
    art = inside_art(spec)
    if art:
        items.append({"type": "image", "name": "Illustrazione dell'interno", "path": art, "fit": "cover",
                      "x": 0, "y": 0, "w": sz.width(), "h": sz.height()})
    text = spec.get("inside_text", "").strip()
    title = spec.get("inside_title", True)
    if title or text:
        x0, cw = left.x() + SAFE + 3, FACE_W - 2 * (SAFE + 3)
        top, bottom = left.y() + SAFE + 6, left.bottom() - SAFE - 6
        if art:                                        # velo sotto le scritte, che sfuma verso il disco
            veil = QColor(bg)
            veil.setAlpha(225)
            items.append({"type": "rect", "name": "Velo sotto le scritte", "fill": veil.name(QColor.HexArgb),
                          "fill2": _clear(bg), "horizontal": True, "x": 0, "y": 0, "w": BLEED + FACE_W + s,
                          "h": sz.height(),            # col testo (o le scritte scure) resta pieno fino al loro bordo
                          "hold": (x0 + cw) / (BLEED + FACE_W + s) if text or style == "light" else 0})
        logo = load_image(spec.get("logo", ""), True) if style != "light" else None   # i loghi sono quasi sempre bianchi
        head = None
        if title and logo is not None:
            k = min(cw / logo.width(), 26 / logo.height())
            head = {"type": "image", "name": "Logo (interno)", "path": spec["logo"], "fit": "contain",
                    "w": logo.width() * k, "h": logo.height() * k}
        elif title:
            name = spec.get("title") or word(lg, "title")
            head = {"type": "text", "name": "Titolo (interno)", "text": name, "size": 24, "bold": True, "color": ink,
                    "shadow": style != "light", "w": cw, "h": min(60.0, text_height(name, 24, cw, True) + 2)}
        head_h = head["h"] + 10 if head else 0.0       # il titolo, poi la riga d'accento
        size, th = 9.0, 0.0
        if text:                                       # un testo lungo si rimpicciolisce finché ci sta
            room = bottom - top - head_h
            while (th := text_height(text, size, cw) + 2) > room and size > 6:
                size -= 0.5
            th = min(th, room)
        y = top if text else left.center().y() - head_h / 2
        if head:
            items.append({**head, "x": x0, "y": y})
            y += head["h"] + 4
            items.append({"type": "rect", "name": "Riga d'accento (interno)", "x": x0, "y": y, "w": 22, "h": 1.2,
                          "fill": "#ffffff" if style == "violet" else "#5a68f0"})
            y += 6
        if text:
            items.append({"type": "text", "name": "Testo dell'interno", "text": text, "size": size, "color": ink,
                          "x": x0, "y": y, "w": cw, "h": th})
    return {"side": "inside", "spine": s, "bg": bg, "style": style, "items": items}


def image_dpi(it: dict) -> float:
    """A quanti punti per pollice esce in stampa un'immagine nel suo riquadro."""
    img = QImage(it.get("path", ""))
    if img.isNull():
        return 0.0
    fit = max if it.get("fit", "cover") == "cover" else min
    return 25.4 / (fit(it["w"] / img.width(), it["h"] / img.height()) * float(it.get("zoom", 1.0)))


# ---------------------------------------------------------------- esportazione

def render_image(doc: dict, dpi: int = 300) -> QImage:
    """Il foglio a `dpi` punti per pollice (sfumature e trasparenze identiche a quelle a schermo)."""
    sz = sheet_size(doc["spine"])
    k = dpi / 25.4
    img = QImage(round(sz.width() * k), round(sz.height() * k), QImage.Format_RGB32)
    img.setDotsPerMeterX(round(dpi / 0.0254))
    img.setDotsPerMeterY(round(dpi / 0.0254))
    img.fill(QColor(doc.get("bg", "#000000")))
    p = QPainter(img)
    p.scale(k, k)
    draw_sheet(p, doc, preview=False)
    p.end()
    return img


def a4_page(sheet: QImage, spine: float, dpi: int = 300, side: str = "") -> QImage:
    """Pagina A4 orizzontale pronta da stampare al 100%: il foglio al centro, nelle sue misure vere, con crocini
    di taglio, segni delle pieghe e la riga di istruzioni."""
    sz = sheet_size(spine)
    k = dpi / 25.4
    page = QImage(round(297 * k), round(210 * k), QImage.Format_RGB32)
    page.setDotsPerMeterX(round(dpi / 0.0254))
    page.setDotsPerMeterY(round(dpi / 0.0254))
    page.fill(QColor("#ffffff"))
    p = QPainter(page)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.scale(k, k)
    p.translate((297 - sz.width()) / 2, (210 - sz.height()) / 2)
    p.drawImage(QRectF(0, 0, sz.width(), sz.height()), sheet)
    _marks(p, {"spine": spine, "side": side})
    p.end()
    return page


def export_png(doc: dict, path: str, dpi: int = 300, a4: bool = True) -> list[str]:
    """PNG a 300 dpi: di serie la pagina A4 da stampare (come il PDF), oppure il solo foglio con l'abbondanza.
    L'interno va in un secondo file, «nome-interno.png». Restituisce i file scritti."""
    f = Path(path)
    out = []
    for side, dest in ((doc, f), (inside_of(doc), f.with_name(f"{f.stem}-interno{f.suffix or '.png'}"))):
        if side is None:
            continue
        img = render_image(side, dpi)
        if (a4_page(img, side["spine"], dpi, side.get("side", "")) if a4 else img).save(str(dest)):
            out.append(str(dest))
    return out


def export_pdf(doc: dict, path: str, a4: bool = True) -> None:
    """PDF da stampare al 100% (senza «adatta alla pagina»). A4 orizzontale: crocini di taglio e segni delle pieghe.
    L'interno è la seconda pagina: i due fogli sono centrati, quindi in fronte-retro (lato corto) combaciano."""
    s = doc["spine"]
    sz = sheet_size(s)
    w = QPdfWriter(path)
    w.setTitle("Custodia Qube")
    w.setCreator("Qube Developer Kit")
    w.setResolution(300)
    page = QSizeF(297, 210) if a4 else sz
    w.setPageLayout(QPageLayout(QPageSize(page, QPageSize.Millimeter, "Custodia"), QPageLayout.Portrait,
                                QMarginsF(0, 0, 0, 0)))
    p = QPainter(w)
    k = 300 / 25.4
    p.scale(k, k)
    ox, oy = ((page.width() - sz.width()) / 2, (page.height() - sz.height()) / 2) if a4 else (0, 0)
    p.translate(ox, oy)
    inside = inside_of(doc)
    for side in (doc, inside) if inside else (doc,):
        if side is inside:
            w.newPage()
        # il foglio va nel PDF come immagine a 300 dpi: le sfumature trasparenti nei PDF non escono uguali ovunque
        p.drawImage(QRectF(0, 0, sz.width(), sz.height()), render_image(side, 300))
        if a4:
            _marks(p, side)
    p.end()


def _marks(p: QPainter, doc: dict) -> None:
    s = doc["spine"]
    sz = sheet_size(s)
    pen = QPen(QColor("#000000"), 0.15)
    p.setPen(pen)
    L0, L1 = BLEED + 1.0, BLEED + 6.0                  # i crocini partono fuori dall'abbondanza
    top, bot = BLEED, BLEED + HEIGHT
    left, right = BLEED, sz.width() - BLEED
    for x in (left, right):
        for y, d in ((top, -1), (bot, 1)):
            p.drawLine(QPointF(x, y + d * L0), QPointF(x, y + d * L1))
    for y in (top, bot):
        p.drawLine(QPointF(left - L0, y), QPointF(left - L1, y))
        p.drawLine(QPointF(right + L0, y), QPointF(right + L1, y))
    pn = panels(s)
    p.setPen(QPen(QColor("#000000"), 0.15, Qt.DashLine))     # pieghe del dorso
    for x in (pn["spine"].left(), pn["spine"].right()):
        p.drawLine(QPointF(x, top - L0), QPointF(x, top - L1))
        p.drawLine(QPointF(x, bot + L0), QPointF(x, bot + L1))
    f = QFont(_family())
    f.setPixelSize(25)
    p.save()
    p.scale(0.1, 0.1)
    p.setFont(f)
    p.setPen(QColor("#555555"))
    tw = sz.width() - 2 * BLEED
    if doc.get("side") == "inside":
        line = (f"Qube · INTERNO custodia {tw:.1f} × {HEIGHT:.0f} mm · va sul retro della copertina: stampa al 100% in "
                "fronte-retro, capovolgi sul lato corto · per custodie trasparenti")
    else:
        line = (f"Qube · custodia DVD {tw:.1f} × {HEIGHT:.0f} mm · dorso {s:g} mm · abbondanza {BLEED:g} mm · "
                "stampa al 100% (dimensioni reali), poi taglia sui crocini e piega sulle linee tratteggiate")
    p.drawText(QPointF(left * 10, (bot + L1 + 3) * 10), line)
    p.restore()


# ---------------------------------------------------------------- editor

class CaseCanvas(QWidget):
    """Il foglio a schermo: clic seleziona, trascina sposta (con calamita su pieghe, taglio e margini), la maniglia
    in basso a destra ridimensiona, Maiusc+trascina sposta l'immagine dentro il suo riquadro, la rotellina la
    ingrandisce. Si possono trascinare qui le immagini (finiscono nella faccia dove le lasci)."""
    selected = Signal(int)
    changed = Signal()
    dropped = Signal(str, QPointF)
    crop_changed = Signal(bool)
    multi_changed = Signal()

    def __init__(self, doc: dict):
        super().__init__()
        self.doc = doc
        self.sel = -1
        self.guides = True
        self.mode = "sheet"           # sheet | closed (la custodia chiusa vista da davanti) | open (aperta, col disco)
        self._drag = None
        self.crop = -1                # immagine in «inquadra»: si vede intera, si sposta e si ingrandisce
        self.multi: set = set()       # elementi scelti insieme (Ctrl+clic, rettangolo sul vuoto, elenco)
        self.snapping = True          # aggancio a pieghe, margini e altri elementi
        self.grid = 0.0               # passo della griglia in mm (0 = spenta)
        self.snap_hits: list = []     # linee d'aggancio da mostrare mentre si trascina
        self._band = None
        self.setMinimumSize(360, 260)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    # geometria: millimetri <-> pixel
    def _view(self) -> tuple[float, QPointF]:
        sz = sheet_size(self.doc["spine"])
        if self.mode == "closed":
            r = panels(self.doc["spine"])["front"]
            extra = self.doc["spine"] * 0.45 + 4
            k = min((self.width() - 60) / (r.width() + extra), (self.height() - 50) / (r.height() + 6))
            off = QPointF((self.width() - (r.width() - extra) * k) / 2 - r.x() * k,
                          (self.height() - r.height() * k) / 2 - r.y() * k)
            return k, off
        k = min((self.width() - 30) / sz.width(), (self.height() - 46) / sz.height())
        return k, QPointF((self.width() - sz.width() * k) / 2, 30 + (self.height() - 46 - sz.height() * k) / 2)

    def to_mm(self, pos) -> QPointF:
        k, off = self._view()
        return QPointF((pos.x() - off.x()) / k, (pos.y() - off.y()) / k)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#2b2f36"))
        k, off = self._view()
        s = self.doc["spine"]
        if self.mode == "closed":
            self._paint_closed(p, k, off)
            return
        if self.mode == "open":
            self._paint_open(p, k, off)
            return
        p.save()
        p.translate(off)
        p.scale(k, k)
        sz = sheet_size(s)
        p.fillRect(QRectF(1.2, 1.6, sz.width(), sz.height()), QColor(0, 0, 0, 90))
        draw_sheet(p, self.doc)
        if self.grid:                                  # griglia
            p.setPen(QPen(QColor(255, 255, 255, 34), 1 / k))
            gx = 0.0
            while gx <= sz.width():
                p.drawLine(QPointF(gx, 0), QPointF(gx, sz.height()))
                gx += self.grid
            gy = 0.0
            while gy <= sz.height():
                p.drawLine(QPointF(0, gy), QPointF(sz.width(), gy))
                gy += self.grid
        if self.guides:
            draw_guides(p, self.doc, k)
        if self.snap_hits:                             # linee d'aggancio, come in OBS
            p.setPen(QPen(QColor("#ff3dd6"), 1.4 / k))
            for axis, v in self.snap_hits:
                if axis == "x":
                    p.drawLine(QPointF(v, -4), QPointF(v, sz.height() + 4))
                else:
                    p.drawLine(QPointF(-4, v), QPointF(sz.width() + 4, v))
        ext = self._crop_extent()
        if ext is not None:                            # inquadra: l'immagine intera, velata fuori dal riquadro
            it = self.doc["items"][self.crop]
            img = load_image(it.get("path", ""), True)
            p.save()
            p.setOpacity(0.38)
            p.drawImage(ext, img)
            p.restore()
            draw_item(p, it)
            p.setPen(QPen(QColor("#ffa94d"), 1.5 / k, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRect(ext)
            p.setPen(QPen(QColor("#ffa94d"), 2 / k))
            p.drawRect(item_rect(it))
            hs = 9 / k
            for c in (ext.topLeft(), ext.topRight(), ext.bottomLeft(), ext.bottomRight()):
                p.fillRect(QRectF(c.x() - hs / 2, c.y() - hs / 2, hs, hs), QColor("#ffa94d"))
        elif len(self.multi) > 1:                      # più elementi: tutti contornati, nessuna maniglia
            p.setPen(QPen(QColor("#6cc72a"), 2 / k))
            p.setBrush(Qt.NoBrush)
            for i in self.multi:
                if 0 <= i < len(self.doc["items"]):
                    p.drawRect(item_rect(self.doc["items"][i]))
            p.setPen(QPen(QColor("#6cc72a"), 1 / k, Qt.DashLine))
            p.drawRect(self._group_rect())
        elif 0 <= self.sel < len(self.doc["items"]):
            r = item_rect(self.doc["items"][self.sel])
            p.setPen(QPen(QColor("#6cc72a"), 2 / k))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            hs = 8 / k
            p.fillRect(QRectF(r.right() - hs / 2, r.bottom() - hs / 2, hs, hs), QColor("#6cc72a"))
        if self._band is not None:                     # rettangolo di selezione
            a, b = self._band
            p.setPen(QPen(QColor("#4dabf7"), 1 / k, Qt.DashLine))
            p.setBrush(QColor(77, 171, 247, 40))
            p.drawRect(QRectF(a, b).normalized())
        p.restore()
        f = QFont(_family())
        f.setPixelSize(12)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(QColor("#c5ccd6"))
        labels = ("DIETRO IL FRONTE", "DORSO", "LATO DISCO") if self.doc.get("side") == "inside" else (
            "RETRO", "DORSO", "FRONTE")
        for name, lab in zip(("back", "spine", "front"), labels):
            r = panels(s)[name]
            x = off.x() + r.center().x() * k
            p.drawText(QRectF(x - 60, off.y() - 24, 120, 18), Qt.AlignCenter, lab)

    def _paint_closed(self, p: QPainter, k: float, off: QPointF):
        """Anteprima: la custodia chiusa vista un po' di lato, col dorso in scorcio a sinistra e la plastica lucida."""
        s = self.doc["spine"]
        pn = panels(s)
        front, spine = pn["front"], pn["spine"]
        squeeze = 0.45                                  # il dorso in scorcio
        sw = spine.width() * squeeze
        p.setRenderHint(QPainter.Antialiasing)
        fx, fy = off.x() + front.x() * k, off.y() + front.y() * k
        case = QRectF(fx - sw * k - 1.5 * k, fy - 2.5 * k, (front.width() + sw + 3.5) * k, (front.height() + 5) * k)
        sh = QPainterPath()
        sh.addRoundedRect(case.translated(7, 10), 3 * k, 3 * k)
        p.fillPath(sh, QColor(0, 0, 0, 110))
        body = QPainterPath()
        body.addRoundedRect(case, 3 * k, 3 * k)
        p.fillPath(body, QColor("#101215"))
        p.save()                                        # il fronte
        p.translate(off)
        p.scale(k, k)
        p.setClipRect(front)
        draw_sheet(p, self.doc)
        p.restore()
        p.save()                                        # il dorso, schiacciato
        p.translate(fx - sw * k, off.y())
        p.scale(k * squeeze, k)
        p.translate(-spine.x(), 0)
        p.setClipRect(spine)
        draw_sheet(p, self.doc)
        p.restore()
        sp = QRectF(fx - sw * k, fy, sw * k, front.height() * k)
        g = QLinearGradient(sp.left(), 0, sp.right(), 0)
        g.setColorAt(0, QColor(0, 0, 0, 120))
        g.setColorAt(1, QColor(0, 0, 0, 30))
        p.fillRect(sp, g)
        gl = QLinearGradient(case.topLeft(), case.bottomRight())   # riflesso della plastica
        gl.setColorAt(0, QColor(255, 255, 255, 46))
        gl.setColorAt(0.35, QColor(255, 255, 255, 8))
        gl.setColorAt(0.36, QColor(255, 255, 255, 0))
        gl.setColorAt(1, QColor(255, 255, 255, 18))
        p.fillPath(body, gl)

    def _paint_open(self, p: QPainter, k: float, off: QPointF):
        """Anteprima: la custodia trasparente aperta. L'interno si vede attraverso la plastica, a destra c'è il
        vassoio col perno del disco."""
        s = self.doc["spine"]
        pn = panels(s)
        p.setRenderHint(QPainter.Antialiasing)
        p.save()
        p.translate(off)
        p.scale(k, k)
        trim = QRectF(BLEED, BLEED, 2 * FACE_W + s, HEIGHT)
        case = trim.adjusted(-2.5, -2.5, 2.5, 2.5)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(case.translated(1.5, 2.2), 3, 3)
        p.setBrush(QColor("#c9ced6"))
        p.drawRoundedRect(case, 3, 3)
        p.save()
        p.setClipRect(trim)
        draw_sheet(p, self.doc)
        p.restore()
        for x, a, b in ((pn["spine"].left(), 90, 0), (pn["spine"].right(), 0, 90)):   # le cerniere
            g = QLinearGradient(x - 2, 0, x + 2, 0)
            g.setColorAt(0, QColor(0, 0, 0, a))
            g.setColorAt(1, QColor(0, 0, 0, b))
            p.fillRect(QRectF(x - 2, trim.top(), 4, trim.height()), g)
        c = pn["front"].center()                       # il vassoio
        p.setBrush(QColor(255, 255, 255, 22))
        p.setPen(QPen(QColor(255, 255, 255, 120), 0.5))
        p.drawEllipse(c, DISC / 2 + 1.5, DISC / 2 + 1.5)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 70), 0.4))
        p.drawEllipse(c, 22, 22)
        p.setBrush(QColor(235, 238, 242, 200))
        p.setPen(QPen(QColor(0, 0, 0, 90), 0.4))
        p.drawEllipse(c, 7.5, 7.5)
        p.setPen(Qt.NoPen)
        for face in (pn["back"], pn["front"]):         # riflesso della plastica
            gl = QLinearGradient(face.topLeft(), face.bottomRight())
            gl.setColorAt(0, QColor(255, 255, 255, 40))
            gl.setColorAt(0.35, QColor(255, 255, 255, 8))
            gl.setColorAt(0.36, QColor(255, 255, 255, 0))
            gl.setColorAt(1, QColor(255, 255, 255, 16))
            p.fillRect(face, gl)
        p.restore()

    # mouse
    def _hit(self, mm: QPointF) -> int:
        items = self.doc["items"]
        if 0 <= self.sel < len(items) and item_rect(items[self.sel]).contains(mm):
            return self.sel                            # quello già scelto resta in mano (anche se sotto altri)
        for i in range(len(items) - 1, -1, -1):
            if not items[i].get("hidden") and not items[i].get("locked") and item_rect(items[i]).contains(mm):
                return i
        return -1

    def _crop_extent(self) -> QRectF | None:
        items = self.doc["items"]
        if not (0 <= self.crop < len(items)) or items[self.crop]["type"] != "image":
            self.crop = -1
            return None
        return image_extent(items[self.crop])

    def set_crop(self, i: int):
        self.crop = i if 0 <= i < len(self.doc["items"]) and self.doc["items"][i]["type"] == "image" else -1
        if self.crop >= 0:
            self.select(self.crop)
        self.update()
        self.crop_changed.emit(self.crop >= 0)

    def mouseDoubleClickEvent(self, e):
        if self.mode != "sheet":
            return
        if self.crop >= 0:
            self.set_crop(-1)
            return
        i = self._hit(self.to_mm(e.position()))
        if i >= 0 and self.doc["items"][i]["type"] == "image":
            self.set_crop(i)

    def mousePressEvent(self, e):
        if self.mode != "sheet":
            return
        mm = self.to_mm(e.position())
        k, _ = self._view()
        items = self.doc["items"]
        ext = self._crop_extent()
        if ext is not None:
            it = items[self.crop]
            for c in (ext.topLeft(), ext.topRight(), ext.bottomLeft(), ext.bottomRight()):
                if abs(mm.x() - c.x()) * k < 10 and abs(mm.y() - c.y()) * k < 10:
                    self._drag = ("zoom", mm, copy.deepcopy(it), ext.center())
                    return
            if ext.contains(mm) or item_rect(it).contains(mm):
                self._drag = ("pan", mm, copy.deepcopy(it))
                return
            self.set_crop(-1)                          # clic fuori: si esce da «inquadra»
        if 0 <= self.sel < len(items):
            r = item_rect(items[self.sel])
            if abs(mm.x() - r.right()) * k < 9 and abs(mm.y() - r.bottom()) * k < 9:
                self._drag = ("size", mm, copy.deepcopy(items[self.sel]))
                return
        i = self._hit_any(mm) if self.multi else self._hit(mm)
        if e.modifiers() & Qt.ControlModifier:         # Ctrl: rettangolo (anche sopra gli sfondi) o clic singolo
            self._band = (mm, mm)
            self._band_click = i
            return
        if False:
            if i in self.multi and len(self.multi) > 1:
                self.multi.discard(i)
                self.sel = max(self.multi)
            else:
                self.multi.add(i)
                self.sel = i
            self.update()
            self.selected.emit(self.sel)
            self.multi_changed.emit()
            return
        if i >= 0 and i in self.multi and len(self.multi) > 1:   # trascina tutto il gruppo
            self._drag = ("group", mm, {j: (items[j]["x"], items[j]["y"]) for j in self.multi})
            return
        if i < 0:                                      # sul vuoto: rettangolo di selezione
            self.select(-1)
            self._band = (mm, mm)
            return
        self.select(i)
        pan = bool(e.modifiers() & Qt.ShiftModifier) and items[i]["type"] == "image"
        self._drag = ("pan" if pan else "move", mm, copy.deepcopy(items[i]))

    def _hit_any(self, mm: QPointF) -> int:
        """Con più elementi scelti, un clic dentro uno di loro prende il gruppo (anche se sotto altri)."""
        for i in sorted(self.multi, reverse=True):
            if 0 <= i < len(self.doc["items"]) and item_rect(self.doc["items"][i]).contains(mm):
                return i
        return self._hit(mm)

    def _group_rect(self) -> QRectF:
        r = QRectF()
        for i in self.multi:
            if 0 <= i < len(self.doc["items"]):
                r = r.united(item_rect(self.doc["items"][i])) if not r.isNull() else item_rect(self.doc["items"][i])
        return r

    def mouseMoveEvent(self, e):
        mm = self.to_mm(e.position())
        if self._band is not None:
            self._band = (self._band[0], mm)
            self.update()
            return
        if self._drag is not None and self._drag[0] == "group":
            start, orig = self._drag[1], self._drag[2]
            dx, dy = mm.x() - start.x(), mm.y() - start.y()
            if not e.modifiers() & Qt.AltModifier:     # calamita sul riquadro del gruppo
                g0 = QRectF()
                for j, (x, y) in orig.items():
                    it = self.doc["items"][j]
                    rr = QRectF(x, y, it["w"], it["h"])
                    g0 = g0.united(rr) if not g0.isNull() else rr
                probe = {"x": g0.x() + dx, "y": g0.y() + dy, "w": g0.width(), "h": g0.height()}
                self._snap(probe)
                dx, dy = probe["x"] - g0.x(), probe["y"] - g0.y()
            for j, (x, y) in orig.items():
                self.doc["items"][j]["x"], self.doc["items"][j]["y"] = x + dx, y + dy
            self.update()
            self.changed.emit()
            return
        if self._drag is None and self.crop >= 0:
            self.setCursor(Qt.SizeAllCursor)
            return
        if self._drag is None or not (0 <= self.sel < len(self.doc["items"])):
            if 0 <= self.sel < len(self.doc["items"]):
                k, _ = self._view()
                r = item_rect(self.doc["items"][self.sel])
                near = abs(mm.x() - r.right()) * k < 9 and abs(mm.y() - r.bottom()) * k < 9
                self.setCursor(Qt.SizeFDiagCursor if near else Qt.ArrowCursor)
            return
        kind, start, orig = self._drag[:3]
        it = self.doc["items"][self.sel]
        dx, dy = mm.x() - start.x(), mm.y() - start.y()
        free = bool(e.modifiers() & Qt.AltModifier)         # Alt: senza calamita
        self.snap_hits = []
        if kind == "move":
            it["x"], it["y"] = orig["x"] + dx, orig["y"] + dy
            if not free:
                self._snap(it)
        elif kind == "size":
            it["w"], it["h"] = max(2.0, orig["w"] + dx), max(2.0, orig["h"] + dy)
            if e.modifiers() & Qt.ControlModifier and orig["h"] > 0:   # Ctrl: mantiene le proporzioni
                it["h"] = it["w"] * orig["h"] / orig["w"]
            if not free:
                self._snap(it, size=True)
        elif kind == "pan":
            it["ox"] = orig.get("ox", 0) + dx / max(1.0, it["w"])
            it["oy"] = orig.get("oy", 0) + dy / max(1.0, it["h"])
        elif kind == "zoom":                           # dall'angolo: ingrandisce attorno al centro dell'immagine
            c = self._drag[3]
            d0 = max(0.5, ((start.x() - c.x()) ** 2 + (start.y() - c.y()) ** 2) ** 0.5)
            d1 = ((mm.x() - c.x()) ** 2 + (mm.y() - c.y()) ** 2) ** 0.5
            it["zoom"] = max(0.1, min(12.0, float(orig.get("zoom", 1.0)) * d1 / d0))
        self.update()
        self.changed.emit()

    def _snap_targets(self) -> tuple[list[float], list[float]]:
        """Pieghe, taglio, margini, centri delle facce e bordi e centri degli altri elementi (come in OBS)."""
        xs, ys = snap_lines(self.doc)
        moving = self.multi or {self.sel}
        sz = sheet_size(self.doc["spine"])
        for j, o in enumerate(self.doc["items"]):
            if j in moving or o.get("hidden"):
                continue
            if o["w"] >= sz.width() - 0.5 and o["h"] >= sz.height() - 0.5:   # i fondi a tutto foglio no
                continue
            xs += [o["x"], o["x"] + o["w"] / 2, o["x"] + o["w"]]
            ys += [o["y"], o["y"] + o["h"] / 2, o["y"] + o["h"]]
        return xs, ys

    def _snap(self, it: dict, size: bool = False):
        """Aggancia il riquadro alla linea più vicina (bordi o centro); le linee usate si vedono mentre trascini."""
        self.snap_hits = []
        if not self.snapping:
            return
        xs, ys = self._snap_targets()
        k, _ = self._view()
        tol = 7 / k

        def best(values, cands):
            out = None
            for off_, pos in cands:
                for v in values:
                    d = abs(pos - v)
                    if d < tol and (out is None or d < out[0]):
                        out = (d, v, off_)
            return out
        if size:
            hx = best(xs, [(0, it["x"] + it["w"])])
            hy = best(ys, [(0, it["y"] + it["h"])])
            if hx:
                it["w"] = hx[1] - it["x"]
                self.snap_hits.append(("x", hx[1]))
            elif self.grid:
                it["w"] = round((it["x"] + it["w"]) / self.grid) * self.grid - it["x"]
            if hy:
                it["h"] = hy[1] - it["y"]
                self.snap_hits.append(("y", hy[1]))
            elif self.grid:
                it["h"] = round((it["y"] + it["h"]) / self.grid) * self.grid - it["y"]
            return
        hx = best(xs, [(e * it["w"], it["x"] + e * it["w"]) for e in (0, 0.5, 1)])
        hy = best(ys, [(e * it["h"], it["y"] + e * it["h"]) for e in (0, 0.5, 1)])
        if hx:
            it["x"] = hx[1] - hx[2]
            self.snap_hits.append(("x", hx[1]))
        elif self.grid:
            it["x"] = round(it["x"] / self.grid) * self.grid
        if hy:
            it["y"] = hy[1] - hy[2]
            self.snap_hits.append(("y", hy[1]))
        elif self.grid:
            it["y"] = round(it["y"] / self.grid) * self.grid

    def mouseReleaseEvent(self, _e):
        self._drag = None
        if self.snap_hits:
            self.snap_hits = []
            self.update()
        if self._band is not None:                     # sceglie gli elementi tutti dentro al rettangolo
            area = QRectF(*self._band).normalized()
            self._band = None
            k, _ = self._view()
            click = getattr(self, "_band_click", None)
            self._band_click = None
            if click is not None and area.width() * k < 4 and area.height() * k < 4:   # Ctrl+clic
                if click >= 0:
                    if click in self.multi and len(self.multi) > 1:
                        self.multi.discard(click)
                        self.sel = max(self.multi)
                    else:
                        self.multi.add(click)
                        self.sel = click
                    self.selected.emit(self.sel)
                    self.multi_changed.emit()
                self.update()
                return
            if click is not None:                      # Ctrl+rettangolo: si aggiunge a quelli già scelti
                base = set(self.multi)
            else:
                base = set()
            hit = {i for i, it in enumerate(self.doc["items"])
                   if not it.get("hidden") and not it.get("locked") and area.contains(item_rect(it))}
            hit |= base
            if hit:
                self.multi = hit
                self.sel = max(hit)
                self.selected.emit(self.sel)
                self.multi_changed.emit()
            self.update()

    def wheelEvent(self, e):
        if 0 <= self.sel < len(self.doc["items"]) and self.doc["items"][self.sel]["type"] == "image":
            it = self.doc["items"][self.sel]
            it["zoom"] = max(0.2, min(8.0, float(it.get("zoom", 1.0)) * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1)))
            self.update()
            self.changed.emit()

    def keyPressEvent(self, e):
        items = self.doc["items"]
        if e.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter) and self.crop >= 0:
            self.set_crop(-1)
            return
        if not (0 <= self.sel < len(items)):
            return
        step = 2.0 if e.modifiers() & Qt.ShiftModifier else 0.5
        moves = {Qt.Key_Left: (-step, 0), Qt.Key_Right: (step, 0), Qt.Key_Up: (0, -step), Qt.Key_Down: (0, step)}
        if e.key() in moves:
            for j in (self.multi or {self.sel}):
                if 0 <= j < len(items):
                    items[j]["x"] += moves[e.key()][0]
                    items[j]["y"] += moves[e.key()][1]
            self.update()
            self.changed.emit()

    def select(self, i: int):
        if i != self.crop and self.crop >= 0:
            self.crop = -1
            self.crop_changed.emit(False)
        self.multi = {i} if i >= 0 else set()
        self.sel = i
        self.update()
        self.selected.emit(i)

    # trascinamento di file
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        mm = self.to_mm(e.position())
        md = e.mimeData()
        if md.hasUrls():
            for u in md.urls():
                if u.isLocalFile():
                    self.dropped.emit(u.toLocalFile(), mm)
                    break
                if u.scheme() in ("http", "https"):     # trascinata dal browser (Google Immagini…): si scarica
                    url = u.toString()
                    dest = getattr(self, "work", Path.home()) / "custodia-grafiche" / "web"

                    def done(path, err, mm=mm):
                        if path:
                            self.dropped.emit(path, mm)
                    run_bg(lambda: download(url, dest), done)
                    break
        elif md.hasImage():                            # l'immagine stessa (copiata da un'altra app)
            import time
            img = QImage(md.imageData())
            if not img.isNull():
                d = getattr(self, "work", Path.home())
                d.mkdir(parents=True, exist_ok=True)
                f = d / f"incollata-{int(time.time() * 1000)}.png"
                img.save(str(f))
                self.dropped.emit(str(f), mm)
        e.acceptProposedAction()


class Case3D(QWidget):
    """La custodia in 3D simulata: trascina per girarla, rotellina per avvicinarla, doppio clic per rimetterla
    di fronte. La copertina è quella del foglio, avvolta su retro, dorso e fronte come nella custodia vera."""

    def __init__(self, doc: dict):
        super().__init__()
        import math
        self._math = math
        self.doc = doc
        self.yaw, self.pitch, self.zoom = 28.0, 8.0, 1.0
        self.spin = False
        self._last = None
        self._tex = None
        self._tex_key = None
        from PySide6.QtCore import QTimer
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.setMinimumSize(360, 260)
        self.setCursor(Qt.OpenHandCursor)

    def set_view(self, yaw: float, pitch: float = 8.0):
        self.yaw, self.pitch = yaw, pitch
        self.update()

    def set_spin(self, on: bool):
        self.spin = on
        self._timer.start() if on else self._timer.stop()

    def _tick(self):
        self.yaw = (self.yaw + 0.6) % 360
        self.update()

    def invalidate(self):
        self._tex_key = None
        self.update()

    def _texture(self) -> QImage:
        key = json.dumps(self.doc, sort_keys=True, default=str)
        if self._tex is None or key != self._tex_key:
            self._tex = render_image(self.doc, 110)
            self._tex_key = key
        return self._tex

    # proiezione
    def _proj(self, pt, k: float, c: QPointF) -> tuple[QPointF, float]:
        m = self._math
        x, y, z = pt
        a, b = m.radians(self.yaw), m.radians(self.pitch)
        x, z = x * m.cos(a) + z * m.sin(a), -x * m.sin(a) + z * m.cos(a)
        y, z = y * m.cos(b) - z * m.sin(b), y * m.sin(b) + z * m.cos(b)
        dist = 520.0
        f = dist / (dist - z)
        return QPointF(c.x() + x * f * k, c.y() + y * f * k), z

    def _rot(self, n):
        m = self._math
        x, y, z = n
        a, b = m.radians(self.yaw), m.radians(self.pitch)
        x, z = x * m.cos(a) + z * m.sin(a), -x * m.sin(a) + z * m.cos(a)
        y, z = y * m.cos(b) - z * m.sin(b), y * m.sin(b) + z * m.cos(b)
        return x, y, z

    def paintEvent(self, _e):
        from PySide6.QtGui import QPolygonF, QTransform, QRadialGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        bgg = QRadialGradient(self.width() / 2, self.height() * 0.45, max(self.width(), self.height()) * 0.7)
        bgg.setColorAt(0, QColor("#3a3f48"))
        bgg.setColorAt(1, QColor("#1c1f24"))
        p.fillRect(self.rect(), bgg)
        s = self.doc["spine"]
        tex = self._texture()
        tk = tex.width() / sheet_size(s).width()          # pixel della trama per millimetro
        mg = 2.5                                         # la plastica sporge dalla copertina
        W, H, D = FACE_W + mg * 2, HEIGHT + mg * 2, s
        w2, h2, d2 = W / 2, H / 2, D / 2
        k = min(self.width() / (W * 1.9), self.height() / (H * 1.35)) * self.zoom
        c = QPointF(self.width() / 2, self.height() / 2 - 6)
        # ombra a terra
        sh = QRadialGradient(c.x(), c.y() + h2 * k * 1.02, W * k * 0.75)
        sh.setColorAt(0, QColor(0, 0, 0, 120))
        sh.setColorAt(1, QColor(0, 0, 0, 0))
        p.save()
        p.translate(c.x(), c.y() + h2 * k * 1.02)
        p.scale(1, 0.12)
        p.translate(-c.x(), -(c.y() + h2 * k * 1.02))
        p.fillRect(QRectF(c.x() - W * k, c.y() + h2 * k * 1.02 - W * k, 2 * W * k, 2 * W * k), sh)
        p.restore()
        b = BLEED
        # facce: angoli 3D (in alto a sinistra, in alto a destra, in basso a destra, in basso a sinistra come
        # si vedono da fuori), normale, rettangolo della trama (u0, u1) sul foglio
        u_back0, u_back1 = b, b + FACE_W
        u_sp1 = b + FACE_W + s
        u_fr1 = u_sp1 + FACE_W
        faces = [
            ("front", [(-w2, -h2, d2), (w2, -h2, d2), (w2, h2, d2), (-w2, h2, d2)], (0, 0, 1), (u_sp1, u_fr1)),
            ("back", [(w2, -h2, -d2), (-w2, -h2, -d2), (-w2, h2, -d2), (w2, h2, -d2)], (0, 0, -1), (u_back0, u_back1)),
            ("spine", [(-w2, -h2, -d2), (-w2, -h2, d2), (-w2, h2, d2), (-w2, h2, -d2)], (-1, 0, 0), (u_back1, u_sp1)),
            ("edge", [(w2, -h2, d2), (w2, -h2, -d2), (w2, h2, -d2), (w2, h2, d2)], (1, 0, 0), None),
            ("top", [(-w2, -h2, -d2), (w2, -h2, -d2), (w2, -h2, d2), (-w2, -h2, d2)], (0, -1, 0), None),
            ("bottom", [(-w2, h2, d2), (w2, h2, d2), (w2, h2, -d2), (-w2, h2, -d2)], (0, 1, 0), None),
        ]
        light = (-0.35, -0.45, 0.82)
        for name, pts, n, uv in faces:
            rn = self._rot(n)
            if rn[2] <= 0.001:
                continue
            quad = QPolygonF([self._proj(q, k, c)[0] for q in pts])
            shade = 0.5 + 0.5 * max(0.0, rn[0] * light[0] + rn[1] * light[1] + rn[2] * light[2])
            path = QPainterPath()
            path.addPolygon(quad)
            path.closeSubpath()
            p.fillPath(path, QColor("#0f1114"))
            if uv is not None:                          # la copertina sotto la plastica, un poco rientrata
                def lerp(a, bb, t):
                    return tuple(a[i] + (bb[i] - a[i]) * t for i in range(3))
                inset_x = mg / W if name != "spine" else 0.0
                inset_y = mg / H
                tl, tr, br, bl = pts
                def at(sx, sy):
                    top = lerp(tl, tr, sx)
                    bot = lerp(bl, br, sx)
                    return lerp(top, bot, sy)
                corners = [at(inset_x, inset_y), at(1 - inset_x, inset_y), at(1 - inset_x, 1 - inset_y),
                           at(inset_x, 1 - inset_y)]
                dst = QPolygonF([self._proj(q, k, c)[0] for q in corners])
                u0, u1 = uv
                src = QPolygonF([QPointF(u0 * tk, b * tk), QPointF(u1 * tk, b * tk),
                                 QPointF(u1 * tk, (b + HEIGHT) * tk), QPointF(u0 * tk, (b + HEIGHT) * tk)])
                t = QTransform()
                if QTransform.quadToQuad(src, dst, t):
                    p.save()
                    clip = QPainterPath()
                    clip.addPolygon(dst)
                    p.setClipPath(clip)
                    p.setTransform(t)
                    p.drawImage(QRectF(u0 * tk, b * tk, (u1 - u0) * tk, HEIGHT * tk), tex,
                                QRectF(u0 * tk, b * tk, (u1 - u0) * tk, HEIGHT * tk))
                    p.restore()
            p.fillPath(path, QColor(0, 0, 0, int(255 * (1 - shade) * 0.9)))
            if name in ("front", "back"):                # riflesso della pellicola trasparente
                r = quad.boundingRect()
                gl = QLinearGradient(r.topLeft(), r.bottomRight())
                gl.setColorAt(0, QColor(255, 255, 255, int(70 * rn[2])))
                gl.setColorAt(0.38, QColor(255, 255, 255, int(10 * rn[2])))
                gl.setColorAt(0.4, QColor(255, 255, 255, 0))
                gl.setColorAt(1, QColor(255, 255, 255, int(22 * rn[2])))
                p.fillPath(path, gl)
            p.setPen(QPen(QColor(255, 255, 255, 28), 1))
            p.drawPath(path)
        p.setPen(QColor("#8d97a3"))
        f = QFont(_family())
        f.setPixelSize(12)
        p.setFont(f)
        p.drawText(QRectF(0, self.height() - 22, self.width(), 18), Qt.AlignCenter,
                   "trascina per girarla · rotellina per avvicinarla · doppio clic: di fronte")

    def mousePressEvent(self, e):
        self._last = e.position()
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._last is None:
            return
        d = e.position() - self._last
        self._last = e.position()
        self.yaw = (self.yaw + d.x() * 0.5) % 360
        self.pitch = max(-60.0, min(60.0, self.pitch + d.y() * 0.4))
        self.update()

    def mouseReleaseEvent(self, _e):
        self._last = None
        self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, _e):
        self.set_view(0.0, 0.0)

    def wheelEvent(self, e):
        self.zoom = max(0.5, min(2.5, self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1)))
        self.update()


class ColorPick(QPushButton):
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setFixedSize(54, 24)
        self.value = "#000000"
        self.clicked.connect(self._pick)

    def set_value(self, v: str):
        self.value = v or "#000000"
        self.setStyleSheet(f"background: {QColor(self.value).name()}; border: 1px solid #5a6370; border-radius: 4px;")

    def _pick(self):
        for i, c in enumerate(("#5a68f0", "#2a2f7a", "#f3f5f6", "#15171c", "#6cc72a", "#ffffff", "#000000", "#a9b0ba")):
            QColorDialog.setCustomColor(i, QColor(c))
        c = QColorDialog.getColor(QColor(self.value), self, "Scegli il colore", QColorDialog.ShowAlphaChannel)
        if c.isValid():
            self.set_value(c.name(QColor.HexArgb) if c.alpha() < 255 else c.name())
            self.changed.emit(self.value)


# ---------------------------------------------------------------- grafiche dal web

def fetch_steam_art(title: str, dest: Path, lang: str = "auto") -> dict:
    """Cerca il gioco nella vetrina di Steam e scarica copertina verticale, sfondo, logo, tre schermate e le
    informazioni (descrizione, generi, lingue). Restituisce i campi trovati per «Crea layout» ({} se niente)."""
    import storeart
    appid, name, score = storeart.lookup(title)
    if not appid or score < 0.6:
        return {}
    dest = dest / appid
    dest.mkdir(parents=True, exist_ok=True)
    out = {"appid": appid, "found_name": name}
    urls = storeart._asset_urls(appid)
    for kind, key in (("cover", "cover"), ("hero", "background"), ("logo", "logo")):
        for url in urls.get(kind, []):
            try:
                data = storeart._get(url)
            except Exception:                           # noqa: BLE001
                continue
            if storeart._valid_image(data):
                f = dest / (kind + (".png" if kind == "logo" else ".jpg"))
                f.write_bytes(data)
                out[key] = str(f)
                break
    def details(steam_lang: str) -> dict:
        try:
            d = json.loads(storeart._get(f"https://store.steampowered.com/api/appdetails?appids={appid}"
                                         f"&l={steam_lang}&cc=US"))
            return (d.get(appid) or {}).get("data") or {}
        except Exception:                               # noqa: BLE001
            return {}
    if lang == "auto":                                  # la lingua della custodia segue quelle del gioco
        en = details("english")
        lang = auto_lang(storeart._languages(en.get("supported_languages", "")))
        d = en if lang == "en" else details("italian")
    else:
        d = details(dict((c, sl) for c, _n, sl in CASE_LANGS).get(lang, "english"))
    out["case_lang"] = lang
    shots = []
    for sh in (d.get("screenshots") or [])[:3]:
        try:
            data = storeart._get(sh.get("path_full", ""))
        except Exception:                               # noqa: BLE001
            continue
        if storeart._valid_image(data):
            f = dest / f"schermata-{len(shots) + 1}.jpg"
            f.write_bytes(data)
            shots.append(str(f))
    if shots:
        out["shots"] = shots
    if d:
        out["ratings"] = steam_ratings(d)
        out["desc"] = storeart._plain(d.get("short_description", ""))
        det = []
        if d.get("genres"):
            det.append(word(lang, "genre") + ": " + ", ".join(g.get("description", "") for g in d["genres"][:3]))
        if d.get("developers"):
            det.append(word(lang, "dev") + ": " + ", ".join(d["developers"][:2]))
        rel = (d.get("release_date") or {}).get("date", "")
        if rel:
            det.append(word(lang, "rel") + ": " + rel)
        out["details"] = det
        out["languages"] = ", ".join(storeart._languages(d.get("supported_languages", "")))
    return out


def steam_ratings(data: dict) -> dict:
    """Le valutazioni ufficiali del gioco dalla sua pagina Steam: {"pegi": "12", "esrb": "T"} (solo quelle che ci sono)."""
    out = {}
    raw = data.get("ratings")
    for system in ("pegi", "esrb"):
        got = (raw.get(system) or {}) if isinstance(raw, dict) else {}
        v = str(got.get("rating", "") if isinstance(got, dict) else "").strip().upper()
        v = {"E10": "E10+", "EC": "E"}.get(v, v)
        if v in dict(RATINGS[system]):
            out[system] = v
    return out


def steam_images(title: str, limit: int = 4) -> list[dict]:
    """Copertine, sfondi e loghi ufficiali dalla vetrina di Steam per i giochi col nome più vicino."""
    import storeart
    out = []
    for r in storeart.search(title, limit=limit):
        if r["score"] < 0.45:
            continue
        urls = storeart._asset_urls(r["appid"])
        for kind, lab in (("cover", "copertina"), ("hero", "sfondo"), ("logo", "logo"), ("header", "orizzontale")):
            u = next(iter(urls.get(kind) or []), "")
            if u:
                out.append({"image": u, "thumbnail": u, "title": f"{r['name']} · {lab} (Steam)", "width": "", "height": ""})
    return out


def _sgdb_images(query: str) -> list[dict]:
    """Copertine, sfondi e loghi da SteamGridDB (API ufficiale, chiave in Impostazioni › Giochi di Qube)."""
    import storeart
    import settings
    storeart.configure(settings.load())
    if not storeart.sgdb_enabled():
        raise RuntimeError("manca la chiave di SteamGridDB (Impostazioni › Giochi)")
    out = []
    for kind, lab in (("cover", "Copertina"), ("hero", "Sfondo"), ("logo", "Logo"), ("header", "Orizzontale")):
        for r in storeart.sgdb_images(query, kind, 10):
            out.append({"image": r["image"], "thumbnail": r["thumb"], "title": f"{r['title']} · {lab} (SteamGridDB)",
                        "width": r["width"], "height": r["height"]})
    return out


LAST_ERRORS: list[str] = []


def web_images(query: str, limit: int = 40, title: str = "") -> list[dict]:
    """Ricerca immagini: prima le immagini ufficiali di Steam del gioco, poi SteamGridDB.
    [{image, thumbnail, width, height, title}]. Una fonte che non risponde non ferma le altre."""
    import storeart
    LAST_ERRORS.clear()
    out, seen = [], set()
    sources = [("Steam", lambda: steam_images(title))] if title else []
    sources += [("SteamGridDB", lambda: _sgdb_images(title or query))]
    for name, fn in sources:
        try:
            for r in fn():
                if r.get("image") and r["image"] not in seen:
                    seen.add(r["image"])
                    out.append(r)
        except Exception as e:                          # noqa: BLE001
            LAST_ERRORS.append(f"{name}: {e}")
            try:
                import log
                log.info("Custodia: ricerca immagini su %s non riuscita: %s", name, e)
            except Exception:                           # noqa: BLE001
                pass
    return out[:limit]


def download(url: str, dest: Path) -> str:
    import hashlib
    import storeart
    data = storeart._get_h(url, {})
    if not storeart._valid_image(data):
        raise ValueError("non è un'immagine")
    img = QImage()
    img.loadFromData(data)
    dest.mkdir(parents=True, exist_ok=True)
    f = dest / (hashlib.sha1(url.encode()).hexdigest()[:16] + (".png" if img.hasAlphaChannel() else ".jpg"))
    f.write_bytes(data)
    return str(f)


from PySide6.QtCore import QObject   # noqa: E402


class _Bus(QObject):
    """Porta i risultati dei lavori in sottofondo nel thread dell'interfaccia."""
    done = Signal(object, object)


_alive: set = set()


def run_bg(work, done):
    import threading
    bus = _Bus()
    _alive.add(bus)                                     # resta vivo finché il lavoro non ha finito

    def finish(res, err):
        _alive.discard(bus)
        done(res, err)
    bus.done.connect(finish)

    def job():
        try:
            res, err = work(), None
        except Exception as e:                          # noqa: BLE001
            res, err = None, e
        bus.done.emit(res, err)
    threading.Thread(target=job, daemon=True).start()


SUFFIXES = (" cover art", " box art", " key art wallpaper", " logo png transparent", " gameplay screenshot")
ROLES = [("cover", "Copertina"), ("background", "Sfondo del retro"), ("logo", "Logo"), ("shot", "Schermata"),
         ("inside", "Interno custodia"), ("sheet", "Foglio intero (fronte, dorso e retro)")]


class WebPicker(QWidget):
    """Finestra con le immagini trovate sul web: scegli una figura e a cosa serve."""
    chosen = Signal(str, str)        # percorso scaricato, ruolo

    def __init__(self, query: str, dest: Path, parent=None):
        super().__init__(parent, Qt.Window)
        from PySide6.QtWidgets import QListView
        self.setWindowTitle("Cerca immagini sul web")
        self.resize(900, 620)
        self.dest = dest
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.q = QLineEdit(query)
        self.q.returnPressed.connect(self.search)
        go = QPushButton("Cerca")
        go.clicked.connect(self.search)
        row.addWidget(self.q, 1)
        row.addWidget(go)
        v.addLayout(row)
        quick = QHBoxLayout()
        base = query.split(" cover")[0].strip()
        for lab, suffix in (("Copertine", " cover art"), ("Box art", " box art"), ("Key art", " key art wallpaper"),
                            ("Logo", " logo png transparent"), ("Schermate", " gameplay screenshot")):
            b = QPushButton(lab)
            b.clicked.connect(lambda _=False, sx=suffix: (self.q.setText(base + sx), self.search()))
            quick.addWidget(b)
        quick.addStretch(1)
        g = QPushButton("Apri su Google Immagini")
        g.setToolTip("Apre la ricerca nel browser: trascina l'immagine che ti piace direttamente sul foglio della custodia")
        g.clicked.connect(self._google)
        quick.addWidget(g)
        v.addLayout(quick)
        self.grid = QListWidget()
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setIconSize(QSize(200, 140))
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setSpacing(6)
        self.grid.itemDoubleClicked.connect(lambda _it: self._use("cover"))
        v.addWidget(self.grid, 1)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #8d97a3;")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        use = QHBoxLayout()
        use.addWidget(QLabel("Usa come:"))
        for key, lab in ROLES:
            b = QPushButton(lab)
            b.clicked.connect(lambda _=False, k=key: self._use(k))
            use.addWidget(b)
        use.addStretch(1)
        v.addLayout(use)
        self._results = []
        self.search()

    def _google(self):
        import urllib.parse
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        q = self.q.text().strip()
        QDesktopServices.openUrl(QUrl("https://www.google.com/search?tbm=isch&q=" + urllib.parse.quote(q)))
        self.status.setText("Ricerca aperta nel browser: trascina l'immagine scelta sul foglio della custodia "
                            "(sopra un'immagine la sostituisce, su uno spazio vuoto riempie quella faccia).")

    def search(self):
        q = self.q.text().strip()
        if not q:
            return
        self.grid.clear()
        self.status.setText(f"Ricerca di «{q}» in corso…")
        base = q
        for sx in SUFFIXES:                            # Steam si cerca col solo titolo
            if base.lower().endswith(sx):
                base = base[: -len(sx)].strip()
        run_bg(lambda: web_images(q, title=base), self._got)

    def _got(self, res, err):
        if err is not None or not res:
            why = "; ".join(LAST_ERRORS) or (str(err) if err else "")
            self.status.setText("Nessuna immagine trovata. Prova un'altra ricerca" +
                                (f" (dettagli: {why})" if why else "") + ".")
            return
        self._results = res
        self.status.setText(f"{len(res)} immagini. Sceglila e premi a cosa serve (doppio clic: copertina). "
                            "Le immagini trovate sul web sono di chi le ha fatte: usale solo per la tua custodia.")
        from PySide6.QtWidgets import QListWidgetItem
        for i, r in enumerate(res):
            lab = f"{r['width']}×{r['height']}" if r.get("width") else (r.get("title") or "")[:34]
            it = QListWidgetItem(lab)
            it.setToolTip(r.get("title") or r["image"])
            it.setData(Qt.UserRole, i)
            it.setSizeHint(QSize(210, 170))
            self.grid.addItem(it)
            run_bg(lambda u=r.get("thumbnail") or r["image"]: _thumb(u), lambda img, _e, item=it: self._thumb(item, img))

    def _thumb(self, item, img):
        if img is not None and not img.isNull():
            from PySide6.QtGui import QIcon, QPixmap
            try:
                item.setIcon(QIcon(QPixmap.fromImage(img.scaled(200, 140, Qt.KeepAspectRatio, Qt.SmoothTransformation))))
            except RuntimeError:                        # la finestra è già chiusa
                pass

    def _use(self, role: str):
        it = self.grid.currentItem()
        if it is None:
            self.status.setText("Prima scegli un'immagine.")
            return
        r = self._results[it.data(Qt.UserRole)]
        self.status.setText("Scarico l'immagine…")

        def done(path, err):
            if err is not None or not path:
                self.status.setText("Questa immagine non si scarica: provane un'altra.")
                return
            self.status.setText(f"Aggiunta come {dict(ROLES)[role].lower()}.")
            self.chosen.emit(path, role)
        run_bg(lambda: download(r["image"], self.dest), done)


def _thumb(url: str) -> QImage:
    import storeart
    img = QImage()
    img.loadFromData(storeart._get_h(url, {}, timeout=8))
    return img


TYPE_NAMES = {"image": "Immagine", "text": "Testo", "qube": "Fascia Qube", "rect": "Riquadro", "age": "Valutazione",
              "barcode": "Codice a barre"}


V_SHEET, V_INSIDE, V_CLOSED, V_OPEN, V_3D = range(5)      # le viste, nell'ordine del menu


class CaseTab(QWidget):
    """Scheda «Custodia» del devkit. `case` è la custodia intera, `doc` il foglio che si sta modificando: la copertina
    (la custodia stessa) oppure il suo interno."""

    def __init__(self, work: Path | None = None):
        super().__init__()
        self.work = work or Path.home()
        self.spec = {"title": "", "style": "dark", "spine": 14.0, "shots": [], "label": "IMPORTED"}
        self.case = self.doc = build(self.spec)
        self._loading = False
        self.path = ""
        root = QHBoxLayout(self)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.view_mode = QComboBox()
        self.view_mode.addItems(["Copertina da stampare", "Interno da stampare", "Custodia chiusa (anteprima)",
                                 "Custodia aperta (anteprima)", "Custodia in 3D"])
        self.view_mode.currentIndexChanged.connect(self._mode)
        self.view_mode.setMinimumWidth(80)
        self.show_guides = QCheckBox("Guide (taglio, pieghe, margini)")
        self.show_guides.setChecked(True)
        self.show_guides.toggled.connect(self._guides)
        bar.addWidget(self.view_mode)
        bar.addWidget(self.show_guides)
        self.snap_box = QCheckBox("Aggancio")
        self.snap_box.setToolTip("Si aggancia a pieghe, margini, centri e agli altri elementi (Alt mentre trascini: libero)")
        self.snap_box.setChecked(True)
        self.snap_box.toggled.connect(lambda on: setattr(self.canvas, "snapping", on))
        self.grid_box = QComboBox()
        for v, lab in ((0.0, "Griglia: no"), (1.0, "Griglia 1 mm"), (2.5, "Griglia 2,5 mm"), (5.0, "Griglia 5 mm"),
                       (10.0, "Griglia 10 mm")):
            self.grid_box.addItem(lab, v)
        self.grid_box.setMinimumWidth(60)
        self.grid_box.currentIndexChanged.connect(lambda _i: (setattr(self.canvas, "grid", self.grid_box.currentData()),
                                                               self.canvas.update()))
        bar.addWidget(self.snap_box)
        bar.addWidget(self.grid_box)
        bar.addStretch(1)
        lv.addLayout(bar)
        bar = QHBoxLayout()                            # i tasti su una seconda riga: la scheda si può stringere
        for text, slot, prim in (("Apri…", self._open, False), ("Salva…", self._save, False),
                                 ("Esporta PNG…", self._png, False), ("Esporta PDF da stampare…", self._pdf, True)):
            b = QPushButton(text)
            if prim:
                b.setObjectName("primary")
            b.clicked.connect(slot)
            b.setMinimumWidth(40)
            bar.addWidget(b)
        bar.addStretch(1)
        lv.addLayout(bar)
        from PySide6.QtWidgets import QStackedWidget
        self.stack = QStackedWidget()
        self.view3d = Case3D(self.doc)
        self.bar3d = QHBoxLayout()
        for text, yaw, pitch in (("Fronte", 0, 0), ("Tre quarti", 28, 8), ("Dorso", 90, 0), ("Retro", 180, 0)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, y=yaw, pt=pitch: (self.spin3d.setChecked(False), self.view3d.set_view(y, pt)))
            self.bar3d.addWidget(b)
        self.spin3d = QCheckBox("Gira da sola")
        self.spin3d.toggled.connect(self.view3d.set_spin)
        self.bar3d.addWidget(self.spin3d)
        self.bar3d.addStretch(1)
        w3 = QWidget()
        v3 = QVBoxLayout(w3)
        v3.setContentsMargins(0, 0, 0, 0)
        v3.addLayout(self.bar3d)
        v3.addWidget(self.view3d, 1)
        self.canvas = CaseCanvas(self.doc)
        self.canvas.selected.connect(self._on_select)
        self.canvas.changed.connect(self._on_canvas_change)
        self.canvas.dropped.connect(self._on_drop)
        self.canvas.work = self.work
        self.canvas.crop_changed.connect(lambda on: self.p_crop.setChecked(on))
        self.canvas.multi_changed.connect(self._multi_to_list)
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(w3)
        lv.addWidget(self.stack, 1)
        hint = QLabel("Clic: scegli · trascina: sposta (si aggancia a pieghe e margini, Alt per muovere libero) · "
                      "Ctrl+clic o Ctrl+trascina: scegli più elementi e spostali insieme · "
                      "maniglia verde: ridimensiona il riquadro (Ctrl: proporzioni) · doppio clic su un'immagine: "
                      "«inquadra», la vedi intera e la trascini, gli angoli arancioni (o la rotellina) la "
                      "ingrandiscono, Invio o doppio clic per finire · frecce: sposta di 0,5 mm · trascina qui un'immagine "
                      "per aggiungerla. Linea rossa: taglio · gialla: pieghe del dorso · blu: margine di sicurezza.")
        hint.setWordWrap(True)
        hint.setMinimumWidth(0)
        hint.setStyleSheet("color: #8d97a3;")
        lv.addWidget(hint)
        split.addWidget(left)
        split.addWidget(self._side())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setChildrenCollapsible(False)
        split.setSizes([800, 440])
        self._split = split
        root.addWidget(split)
        self._fill_list()

    # ---------------- pannello laterale
    def _side(self) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setMinimumWidth(340)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # niente campi tagliati a destra
        w = QWidget()
        v = QVBoxLayout(w)
        g = QGroupBox("Crea il layout")
        f = QFormLayout(g)
        f.setRowWrapPolicy(QFormLayout.WrapLongRows)       # stretto: l'etichetta va sopra il campo, niente tagli
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.game_pick = QComboBox()
        self.game_pick.addItem("— scegli un gioco di Qube —", None)
        self._games = []
        try:
            import library
            self._games = sorted(library.load(), key=lambda x: x.name.lower())
        except Exception:                               # noqa: BLE001
            self._games = []
        for gm in self._games:
            self.game_pick.addItem(gm.name, gm.id)
        self.game_pick.activated.connect(self._from_game)
        f.addRow("Dal gioco", self.game_pick)
        self.g_title, self.g_sub, self.g_label = QLineEdit(), QLineEdit(), QLineEdit("IMPORTED")
        self.g_title.setPlaceholderText("Titolo del gioco")
        self.g_sub.setPlaceholderText("facoltativo (es. Edizione completa)")
        f.addRow("Titolo", self.g_title)
        f.addRow("Sottotitolo", self.g_sub)
        f.addRow("Scritta della fascia", self.g_label)
        self.g_desc = QPlainTextEdit()
        self.g_desc.setPlaceholderText("Descrizione sul retro")
        self.g_desc.setFixedHeight(90)
        f.addRow("Descrizione", self.g_desc)
        self.g_details = QPlainTextEdit()
        self.g_details.setPlaceholderText("Uno per riga: Genere: Avventura · Giocatori: 1 · Sviluppatore: …")
        self.g_details.setFixedHeight(64)
        f.addRow("Dettagli", self.g_details)
        self.g_lang = QLineEdit()
        self.g_lang.setPlaceholderText("es. Italiano, Inglese (audio), Francese")
        f.addRow("Lingue", self.g_lang)
        self.g_footer = QPlainTextEdit()
        self.g_footer.setPlaceholderText("Cosa scrivere nella riga in fondo al retro (vuoto: niente)")
        self.g_footer.setFixedHeight(48)
        f.addRow("Note in fondo", self.g_footer)
        self.g_case_lang = QComboBox()
        self.g_case_lang.addItem("Automatica (secondo le lingue del gioco)", "auto")
        for code, name, _sl in CASE_LANGS:
            self.g_case_lang.addItem(name, code)
        self.g_case_lang.currentIndexChanged.connect(self._case_lang_changed)
        f.addRow("Lingua della custodia", self.g_case_lang)
        self.g_style = QComboBox()
        for k, n in STYLE_NAMES:
            self.g_style.addItem(n, k)
        f.addRow("Stile", self.g_style)
        self.g_spine = QComboBox()
        for mm, n in SPINES:
            self.g_spine.addItem(n, mm)
        f.addRow("Dorso", self.g_spine)
        self.g_age = QComboBox()
        self.g_rating_sys = QComboBox()
        for k, n in RATING_SYSTEMS:
            self.g_rating_sys.addItem(n, k)
        self._found_ratings = {}                       # quelle vere del gioco trovate su Steam: {"pegi": "12", …}
        self._fill_ages()
        self.g_rating_sys.currentIndexChanged.connect(lambda _i: self._fill_ages())
        f.addRow("Classificazione", self.g_rating_sys)
        f.addRow("Valutazione", self.g_age)
        self.g_barcode_on = QCheckBox("Codice a barre sul retro")
        self.g_barcode_on.setChecked(True)
        f.addRow("", self.g_barcode_on)
        self.g_barcode = QLineEdit()
        self.g_barcode.setPlaceholderText("vuoto: automatico dal titolo")
        self.g_barcode.setToolTip("12 o 13 cifre (EAN-13): l'ultima, di controllo, la calcola Qube. Quello automatico è "
                                  "valido ma inventato, per uso interno: non è registrato e non vale per la vendita")
        f.addRow("Numero del codice", self.g_barcode)
        self.g_files = {}
        for key, lab in (("cover", "Copertina (fronte)"), ("background", "Sfondo del retro"), ("logo", "Logo del titolo")):
            row = QHBoxLayout()
            ed = QLineEdit()
            ed.setPlaceholderText("nessuna")
            b = QPushButton("Scegli…")
            b.clicked.connect(lambda _=False, e=ed: self._pick_file(e))
            row.addWidget(ed, 1)
            row.addWidget(b)
            self.g_files[key] = ed
            f.addRow(lab, row)
        row = QHBoxLayout()
        ed = QLineEdit()
        ed.setPlaceholderText("come lo sfondo del retro")
        b = QPushButton("Scegli…")
        b.clicked.connect(lambda _=False, e=ed: self._pick_file(e))
        row.addWidget(ed, 1)
        row.addWidget(b)
        self.g_files["inside_image"] = ed
        inside_row = row
        self.g_shots = QListWidget()
        self.g_shots.setFixedHeight(58)
        srow = QHBoxLayout()
        b1, b2 = QPushButton("Aggiungi…"), QPushButton("Togli")
        b1.clicked.connect(self._add_shots)
        b2.clicked.connect(lambda: self.g_shots.takeItem(self.g_shots.currentRow()))
        srow.addWidget(b1)
        srow.addWidget(b2)
        f.addRow("Schermate (max 3)", self.g_shots)
        f.addRow("", srow)
        self.g_logo_front = QCheckBox("Titolo sul fronte")
        self.g_logo_front.setChecked(True)
        f.addRow("", self.g_logo_front)
        self.g_inside = QCheckBox("Stampa anche l'interno custodia")
        self.g_inside.setToolTip("Una seconda pagina, da stampare sul retro della copertina: si vede aprendo le custodie "
                                 "trasparenti (in quelle nere no)")
        self.g_inside.setChecked(True)
        self.g_inside.toggled.connect(self._inside_toggled)
        f.addRow("", self.g_inside)
        f.addRow("Immagine dell'interno", inside_row)
        self.g_inside_title = QCheckBox("Titolo (o logo) nell'interno")
        self.g_inside_title.setChecked(True)
        f.addRow("", self.g_inside_title)
        self.g_inside_text = QPlainTextEdit()
        self.g_inside_text.setPlaceholderText("facoltativo: comandi, trama, ringraziamenti…")
        self.g_inside_text.setFixedHeight(64)
        f.addRow("Testo dell'interno", self.g_inside_text)
        net_row = QHBoxLayout()
        self.b_auto = QPushButton("Cerca le grafiche del gioco")
        self.b_auto.setToolTip("Dalla vetrina di Steam: copertina verticale, sfondo, logo, schermate, descrizione e lingue")
        self.b_auto.clicked.connect(self._auto_art)
        b_web = QPushButton("Immagini dal web…")
        b_web.setToolTip("Cerca copertine, box art, sfondi e loghi sul web e scegli tu quali usare")
        b_web.clicked.connect(self._web_pick)
        net_row.addWidget(self.b_auto)
        net_row.addWidget(b_web)
        f.addRow("Online", net_row)
        self.net_status = QLabel("")
        self.net_status.setStyleSheet("color: #8d97a3;")
        self.net_status.setWordWrap(True)
        f.addRow(self.net_status)
        go = QPushButton("Crea layout")
        go.setObjectName("primary")
        go.clicked.connect(self._generate)
        f.addRow("", go)
        self.b_inside = QPushButton("Crea solo l'interno")
        self.b_inside.setToolTip("Rifà l'interno con questi dati e lascia la copertina com'è")
        self.b_inside.clicked.connect(self._generate_inside)
        f.addRow("", self.b_inside)
        note = QLabel("«Crea layout» rifà copertina e interno da capo con questi dati: le modifiche a mano si perdono. "
                      "«Crea solo l'interno» non tocca la copertina.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8d97a3;")
        f.addRow(note)
        v.addWidget(g)

        g2 = QGroupBox("Elementi")
        v2 = QVBoxLayout(g2)
        self.list = QListWidget()
        self.list.setFixedHeight(170)
        from PySide6.QtWidgets import QAbstractItemView
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)   # Ctrl/Maiusc: più elementi
        self.list.itemSelectionChanged.connect(self._list_multi)
        self.list.currentRowChanged.connect(lambda r: self.canvas.select(self._row_to_index(r)) if not self._loading else None)
        v2.addWidget(self.list)
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout()                           # tre per riga: stanno anche nel pannello stretto
        for n, (text, slot) in enumerate((("+ Testo", self._add_text), ("+ Immagine", self._add_image),
                                          ("+ Fascia Qube", self._add_band), ("+ Riquadro", self._add_rect),
                                          ("Duplica", self._dup), ("Elimina", self._delete),
                                          ("Avanti", lambda: self._order(1)), ("Dietro", lambda: self._order(-1)),
                                          ("+ Foglio intero", self._add_sheet),
                                          ("+ Codice a barre", self._add_barcode))):
            b = QPushButton(text)
            b.setMinimumWidth(40)
            b.clicked.connect(slot)
            grid.addWidget(b, n // 3, n % 3)
        v2.addLayout(grid)
        v.addWidget(g2)

        g3 = QGroupBox("Proprietà")
        self.props = QFormLayout(g3)
        self.props.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.props.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.p_text = QPlainTextEdit()
        self.p_text.setFixedHeight(70)
        self.p_text.textChanged.connect(lambda: self._set("text", self.p_text.toPlainText()))
        self.p_size = QDoubleSpinBox()
        self.p_size.setRange(3, 120)
        self.p_size.setSuffix(" pt")
        self.p_size.setDecimals(1)
        self.p_size.valueChanged.connect(lambda x: self._set("size", x))
        self.p_color = ColorPick()
        self.p_color.changed.connect(lambda c: self._set("color", c))
        self.p_fill = ColorPick()
        self.p_fill.changed.connect(lambda c: self._set("fill", c))
        self.p_fill2 = ColorPick()
        self.p_fill2.changed.connect(lambda c: self._set("fill2", c))
        self.p_bold = QCheckBox("Grassetto")
        self.p_bold.toggled.connect(lambda x: self._set("bold", x))
        self.p_upper = QCheckBox("Maiuscolo")
        self.p_upper.toggled.connect(lambda x: self._set("upper", x))
        self.p_shadow = QCheckBox("Ombra")
        self.p_shadow.toggled.connect(lambda x: self._set("shadow", x))
        self.p_light = QCheckBox("Fascia per temi chiari (viola)")
        self.p_light.toggled.connect(lambda x: self._set("light", x))
        self.p_rating = QComboBox()
        for sys_, _n in RATING_SYSTEMS:
            for val, n in RATINGS[sys_]:
                self.p_rating.addItem(n if sys_ == "pegi" else f"{'ESRB' if sys_ == 'esrb' else 'Riquadro'} {n}", (sys_, val))
        self.p_rating.currentIndexChanged.connect(self._set_rating)
        self.p_align = QComboBox()
        for k, n in (("left", "Sinistra"), ("center", "Centro"), ("right", "Destra")):
            self.p_align.addItem(n, k)
        self.p_align.currentIndexChanged.connect(lambda _i: self._set("align", self.p_align.currentData()))
        self.p_valign = QComboBox()
        for k, n in (("top", "In alto"), ("middle", "Al centro"), ("bottom", "In basso")):
            self.p_valign.addItem(n, k)
        self.p_valign.currentIndexChanged.connect(lambda _i: self._set("valign", self.p_valign.currentData()))
        self.p_rot = QComboBox()
        for k, n in ((0, "Orizzontale"), (270, "Verticale, dal basso"), (90, "Verticale, dall'alto")):
            self.p_rot.addItem(n, k)
        self.p_rot.currentIndexChanged.connect(lambda _i: self._set("rot", self.p_rot.currentData()))
        self.p_fit = QComboBox()
        self.p_fit.addItem("Riempi il riquadro", "cover")
        self.p_fit.addItem("Intera nel riquadro", "contain")
        self.p_fit.currentIndexChanged.connect(lambda _i: self._set("fit", self.p_fit.currentData()))
        self.p_img = QPushButton("Cambia immagine…")
        self.p_img.clicked.connect(self._change_image)
        self.p_crop = QPushButton("Inquadra l'immagine (doppio clic)")
        self.p_crop.setCheckable(True)
        self.p_crop.clicked.connect(lambda on: self.canvas.set_crop(self.canvas.sel if on else -1))
        self.p_reset = QPushButton("Rimetti al centro")
        self.p_reset.clicked.connect(lambda: (self._set("ox", 0), self._set("oy", 0), self._set("zoom", 1.0)))
        self.p_opacity = QSlider(Qt.Horizontal)
        self.p_opacity.setRange(5, 100)
        self.p_opacity.valueChanged.connect(lambda x: self._set("opacity", x / 100))
        self.p_geo = {}
        from PySide6.QtWidgets import QGridLayout
        geo = QGridLayout()
        for n, k in enumerate(("x", "y", "w", "h")):
            sp = QDoubleSpinBox()
            sp.setRange(-50, 400)
            sp.setDecimals(1)
            sp.setSingleStep(0.5)
            sp.setPrefix(k.upper() + " ")
            sp.valueChanged.connect(lambda val, k=k: self._set(k, val))
            self.p_geo[k] = sp
            geo.addWidget(sp, n // 2, n % 2)
        self.p_name = QLineEdit()
        self.p_name.editingFinished.connect(lambda: (self._set("name", self.p_name.text()), self._fill_list()))
        self._rows = {}
        for lab, wdg in (("Nome", self.p_name), ("Valutazione", self.p_rating), ("Testo", self.p_text), ("Dimensione", self.p_size),
                         ("Colore", self.p_color), ("Allineamento", self.p_align), ("In verticale", self.p_valign),
                         ("Direzione", self.p_rot), ("", self.p_bold), (" ", self.p_upper), ("  ", self.p_shadow),
                         ("Immagine", self.p_img), ("Inquadra", self.p_crop), ("Adattamento", self.p_fit), ("Inquadratura", self.p_reset),
                         ("Colore 1", self.p_fill), ("Colore 2 (sfumatura)", self.p_fill2), ("Fascia", self.p_light),
                         ("Opacità", self.p_opacity)):
            self.props.addRow(lab, wdg)
            self._rows[wdg] = lab
        self.props.addRow("Posizione (mm)", geo)
        v.addWidget(g3)
        v.addStretch(1)
        for wdg in w.findChildren(QWidget):              # i campi si stringono col pannello
            if isinstance(wdg, (QLineEdit, QComboBox, QPlainTextEdit, QListWidget)):
                wdg.setMinimumWidth(60)
                if isinstance(wdg, QComboBox):
                    wdg.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                    wdg.setMinimumContentsLength(8)
        for lab in w.findChildren(QLabel):
            lab.setWordWrap(True)
        geo_w = w.findChildren(QDoubleSpinBox)
        for sp in geo_w:
            sp.setMinimumWidth(50)
        sc.setWidget(w)
        self._show_props(-1)
        self._side_sc, self._side_w = sc, w
        self._fit_side()
        return sc

    def _fill_ages(self, value: str = ""):
        """Le valutazioni del sistema scelto. Da un sistema all'altro non si convertono (sono giudizi diversi): si
        rimette quella vera del gioco, se Steam la dà."""
        system = self.g_rating_sys.currentData()
        self.g_age.clear()
        self.g_age.addItem("nessuna", "")
        for v, n in RATINGS[system]:
            self.g_age.addItem(n, v)
        self.g_age.setCurrentIndex(max(0, self.g_age.findData(value or self._found_ratings.get(system, ""))))

    def _fit_side(self):
        """Il pannello è sempre largo quanto serve ai suoi campi (con i caratteri del sistema, i temi…): niente tagli."""
        sc, w = self._side_sc, self._side_w
        w.adjustSize()
        need = max(400, w.minimumSizeHint().width() + sc.verticalScrollBar().sizeHint().width() + 6)
        sc.setMinimumWidth(need)

    def showEvent(self, e):
        super().showEvent(e)
        self._fit_side()
        sizes = self._split.sizes()
        if len(sizes) == 2 and sizes[1] < self._side_sc.minimumWidth():
            tot = sum(sizes)
            self._split.setSizes([max(360, tot - self._side_sc.minimumWidth()), self._side_sc.minimumWidth()])

    # ---------------- elenco degli elementi (in cima quelli davanti)
    def _row_to_index(self, r: int) -> int:
        return len(self.doc["items"]) - 1 - r if r >= 0 else -1

    def _fill_list(self):
        self._loading = True
        self.list.clear()
        for it in reversed(self.doc["items"]):
            self.list.addItem(f"{it.get('name') or TYPE_NAMES.get(it['type'], it['type'])}  ·  {TYPE_NAMES.get(it['type'], '')}")
        sel = self.canvas.sel
        if sel >= 0:
            self.list.setCurrentRow(len(self.doc["items"]) - 1 - sel)
        self._loading = False

    def _on_select(self, i: int):
        self._loading = True
        self.list.setCurrentRow(len(self.doc["items"]) - 1 - i if i >= 0 else -1)
        self._loading = False
        self._show_props(i)

    def _show_props(self, i: int):
        it = self.doc["items"][i] if 0 <= i < len(self.doc["items"]) else None
        t = it["type"] if it else ""
        logo = t == "age" and it.get("system", "qube") != "qube"      # nei loghi non c'è niente da colorare o scrivere
        vis = {
            self.p_name: bool(it), self.p_rating: t == "age",
            self.p_text: t in ("text", "age", "qube", "barcode") and not logo, self.p_size: t == "text",
            self.p_color: t in ("text", "age") and not logo, self.p_align: t == "text", self.p_valign: t == "text",
            self.p_rot: t in ("text", "image", "qube"), self.p_bold: t == "text", self.p_upper: t == "text",
            self.p_shadow: t == "text", self.p_img: t == "image", self.p_crop: t == "image", self.p_fit: t == "image",
            self.p_reset: t == "image", self.p_fill: t in ("rect", "age") and not logo, self.p_fill2: t == "rect",
            self.p_light: t == "qube", self.p_opacity: bool(it),
        }
        for wdg, on in vis.items():
            wdg.setVisible(on)
            lab = self.props.labelForField(wdg)
            if lab is not None:
                lab.setVisible(on)
        for sp in self.p_geo.values():
            sp.setEnabled(bool(it))
        if not it:
            return
        self._loading = True
        self.p_name.setText(it.get("name", ""))
        self.p_text.setPlainText(it.get("label", "") if t == "qube" else it.get("text", ""))
        if t == "age":
            want = (it.get("system", "qube"), it.get("text", ""))
            self.p_rating.setCurrentIndex(next((n for n in range(self.p_rating.count())
                                                if tuple(self.p_rating.itemData(n)) == want), -1))
        self.p_size.setValue(float(it.get("size", 10)))
        self.p_color.set_value(it.get("color", "#ffffff"))
        self.p_fill.set_value(it.get("fill", "#000000"))
        self.p_fill2.set_value(it.get("fill2", "") or it.get("fill", "#000000"))
        self.p_bold.setChecked(bool(it.get("bold")))
        self.p_upper.setChecked(bool(it.get("upper")))
        self.p_shadow.setChecked(bool(it.get("shadow")))
        self.p_light.setChecked(bool(it.get("light")))
        self.p_align.setCurrentIndex(max(0, self.p_align.findData(it.get("align", "left"))))
        self.p_valign.setCurrentIndex(max(0, self.p_valign.findData(it.get("valign", "top"))))
        self.p_rot.setCurrentIndex(max(0, self.p_rot.findData(int(it.get("rot", 0)))))
        self.p_fit.setCurrentIndex(max(0, self.p_fit.findData(it.get("fit", "cover"))))
        self.p_opacity.setValue(round(float(it.get("opacity", 1.0)) * 100))
        for k, sp in self.p_geo.items():
            sp.setValue(float(it[k]))
        self._loading = False

    def _set(self, key: str, val):
        if self._loading:
            return
        i = self.canvas.sel
        if not (0 <= i < len(self.doc["items"])):
            return
        it = self.doc["items"][i]
        if key == "text" and it["type"] == "qube":
            key = "label"
        it[key] = val
        self.canvas.update()

    def _set_rating(self, i: int):
        """Cambia la valutazione scelta sul foglio: stessa altezza e stesso angolo, larghezza secondo il logo."""
        items = self.doc["items"]
        if self._loading or i < 0 or not (0 <= self.canvas.sel < len(items)):
            return
        it = items[self.canvas.sel]
        if it["type"] != "age":
            return
        it["system"], it["text"] = self.p_rating.itemData(i)
        it["w"] = rating_width(it["system"], it["text"], it["h"])
        self._show_props(self.canvas.sel)
        self.canvas.update()

    def _on_canvas_change(self):
        i = self.canvas.sel
        if 0 <= i < len(self.doc["items"]):
            self._loading = True
            for k, sp in self.p_geo.items():
                sp.setValue(float(self.doc["items"][i][k]))
            self._loading = False

    # ---------------- elementi
    def _panel_at(self, mm: QPointF) -> str:
        s = self.doc["spine"]
        for name in ("back", "spine", "front"):
            if panel_bleed(s, name).contains(mm):
                return name
        return "front"

    def _insert(self, it: dict):
        self.doc["items"].append(it)
        self._fill_list()
        self.canvas.select(len(self.doc["items"]) - 1)

    def _center_box(self, w: float, h: float, panel: str = "front") -> dict:
        r = panels(self.doc["spine"])[panel]
        return {"x": r.center().x() - w / 2, "y": r.center().y() - h / 2, "w": w, "h": h}

    def _add_text(self):
        st = STYLES.get(self.doc.get("style", "dark"), STYLES["dark"])
        self._insert({"type": "text", "name": "Testo", "text": "Testo", "size": 14, "color": st[1], "align": "center",
                      "valign": "middle", **self._center_box(90, 14)})

    def _add_image(self, path: str = ""):
        path = path or QFileDialog.getOpenFileName(self, "Scegli un'immagine", "", "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)")[0]
        if path:
            img = QImage(path)                         # riquadro nelle proporzioni dell'immagine: niente tagli
            h = 80 * img.height() / img.width() if not img.isNull() and img.width() else 60
            if h > 120:
                h = 120
            w = h * img.width() / img.height() if not img.isNull() and img.height() else 80
            self._insert({"type": "image", "name": Path(path).stem, "path": path, "fit": "contain",
                          **self._center_box(w, h)})

    def _add_band(self):
        st = STYLES.get(self.doc.get("style", "dark"), STYLES["dark"])
        r = panels(self.doc["spine"])["front"]
        self._insert({"type": "qube", "name": "Fascia Qube", "label": "IMPORTED", "light": st[4], "x": r.x(),
                      "y": r.center().y(), "w": r.width(), "h": 15})

    def _add_rect(self):
        self._insert({"type": "rect", "name": "Riquadro", "fill": "#5a68f0", **self._center_box(60, 30)})

    def _add_barcode(self):
        """Sul retro della copertina, in basso a destra; se lì c'è la scritta «qube» le fa posto."""
        if self.doc is not self.case:
            self.view_mode.setCurrentIndex(V_SHEET)
        box = barcode_box(self.doc["spine"])
        for it in self.doc["items"]:
            if it.get("name") == "qube (retro)" and item_rect(it).intersects(QRectF(*box.values())):
                it["x"] = box["x"] - 4 - it["w"]
        code = ean13(self.g_barcode.text()) or ean13_for(self.g_title.text() or word(self._lang(), "title"))
        self._insert({"type": "barcode", "name": "Codice a barre", "text": code, **box})

    def _dup(self):
        i = self.canvas.sel
        if 0 <= i < len(self.doc["items"]):
            it = copy.deepcopy(self.doc["items"][i])
            it["x"] += 3
            it["y"] += 3
            self._insert(it)

    def _order(self, d: int):
        items = self.doc["items"]
        i = self.canvas.sel
        j = i + d
        if 0 <= i < len(items) and 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            self.canvas.sel = j
            self._fill_list()
            self.canvas.update()

    def _list_multi(self):
        if self._loading:
            return
        rows = [self.list.row(x) for x in self.list.selectedItems()]
        idx = {self._row_to_index(r) for r in rows}
        if len(idx) > 1:
            self.canvas.multi = idx
            self.canvas.update()

    def _multi_to_list(self):
        self._loading = True
        self.list.clearSelection()
        for i in self.canvas.multi:
            item = self.list.item(len(self.doc["items"]) - 1 - i)
            if item is not None:
                item.setSelected(True)
        self._loading = False

    def _delete(self):
        multi = sorted(self.canvas.multi, reverse=True)
        if len(multi) > 1:
            for i in multi:
                if 0 <= i < len(self.doc["items"]):
                    del self.doc["items"][i]
            self.canvas.select(-1)
            self._fill_list()
            self._show_props(-1)
            self.canvas.update()
            return
        i = self.canvas.sel
        if 0 <= i < len(self.doc["items"]):
            del self.doc["items"][i]
            self.canvas.sel = -1
            self._fill_list()
            self._show_props(-1)
            self.canvas.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Delete and self.canvas.hasFocus():
            self._delete()
        elif e.matches(__import__("PySide6.QtGui", fromlist=["QKeySequence"]).QKeySequence.Paste):
            self._paste()
        else:
            super().keyPressEvent(e)

    def _paste(self):
        img = QApplication.clipboard().image()
        if img.isNull():
            return
        import time
        out = self.work / f"incollata-{int(time.time() * 1000)}.png"
        img.save(str(out))
        self._add_image(str(out))

    def _on_drop(self, path: str, mm: QPointF):
        if QImage(path).isNull():
            return
        panel = self._panel_at(mm)
        i = self.canvas._hit(mm)
        if i >= 0 and self.doc["items"][i]["type"] == "image":     # sopra un'immagine: la sostituisce
            self.doc["items"][i]["path"] = path
            self.canvas.select(i)
            self.canvas.update()
            return
        r = panel_bleed(self.doc["spine"], panel)
        self._insert({"type": "image", "name": Path(path).stem, "path": path, "fit": "cover",
                      "x": r.x(), "y": r.y(), "w": r.width(), "h": r.height()})

    def _change_image(self):
        path = QFileDialog.getOpenFileName(self, "Scegli un'immagine", "", "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)")[0]
        if path:
            self._set("path", path)

    # ---------------- creazione guidata
    def _pick_file(self, ed: QLineEdit):
        path = QFileDialog.getOpenFileName(self, "Scegli un'immagine", "", "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)")[0]
        if path:
            ed.setText(path)

    def _add_shots(self):
        paths = QFileDialog.getOpenFileNames(self, "Scegli le schermate", "", "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)")[0]
        for pth in paths:
            if self.g_shots.count() < 3:
                self.g_shots.addItem(pth)

    def _from_game(self, idx: int):
        gid = self.game_pick.itemData(idx)
        g = next((x for x in self._games if x.id == gid), None)
        if g is None:
            return
        self.fill_from_game(g)

    def fill_from_game(self, g):
        """Titolo, immagini e descrizione presi da Qube (quelle già scaricate o scelte per il gioco)."""
        import covers
        import storeart
        from widgets import PLATFORM_NAME
        self.g_title.setText(g.name)
        self._found_ratings = {}
        self._fill_ages()
        self.g_barcode.clear()                         # numero e interno del gioco di prima
        self.g_files["inside_image"].clear()
        self.g_inside_text.clear()
        self.g_files["cover"].setText(str(covers.card_source(g) or ""))
        self.g_files["background"].setText(str(covers.background_source(g) or covers.tile_source(g) or ""))
        logo = covers._file(g.logo) or covers._steam(g, "logo_path")
        self.g_files["logo"].setText(str(logo or ""))
        self.g_label.setText("IMPORTED" if g.platform == "manual" else PLATFORM_NAME.get(g.platform, g.platform).upper())
        try:
            info = json.loads((storeart.art_dir(g.id) / "info.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            info = {}
        self.g_desc.setPlainText(info.get("desc", ""))
        det = []
        if info.get("genres"):
            det.append("Genere: " + ", ".join(info["genres"][:3]))
        if info.get("modes"):
            det.append("Modalità: " + ", ".join(info["modes"][:2]))
        if info.get("developer"):
            det.append("Sviluppatore: " + info["developer"])
        if info.get("released"):
            det.append("Uscita: " + info["released"])
        lg = self._lang()
        self.g_details.setPlainText("\n".join(relabel(x, lg) for x in det))
        self.g_lang.setText(", ".join(info.get("languages", [])))
        self.g_shots.clear()

    def _add_sheet(self, path: str = ""):
        """Un'immagine su tutto il foglio (una copertina già fatta, un poster…): copre tutto tranne le grafiche di
        Qube (fasce, cubi, età). Gli altri elementi restano nell'elenco: si nascondono o si eliminano a mano."""
        path = path or QFileDialog.getOpenFileName(self, "Immagine per tutto il foglio", "",
                                                   "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)")[0]
        if not path:
            return
        sz = sheet_size(self.doc["spine"])
        items = self.doc["items"]
        if self.doc.get("side") == "inside":           # nell'interno restano sopra anche il velo e le scritte
            def above(it):
                return it["w"] < sz.width() - 0.5 or it["h"] < sz.height() - 0.5
        else:
            def above(it):
                return it["type"] in ("qube", "age")   # le grafiche di Qube restano sopra
        keep = [it for it in items if above(it)]
        rest = [it for it in items if not above(it)]
        items[:] = rest + [{"type": "image", "name": "Foglio intero", "path": path, "fit": "cover",
                            "x": 0, "y": 0, "w": sz.width(), "h": sz.height()}] + keep
        at = len(rest)
        self._fill_list()
        self.canvas.set_crop(at)                       # subito da inquadrare

    def _auto_art(self):
        title = self.g_title.text().strip()
        if not title:
            self.net_status.setText("Scrivi prima il titolo del gioco.")
            return
        self.b_auto.setEnabled(False)
        self.net_status.setText(f"Cerco «{title}» nella vetrina di Steam…")
        dest = self.work / "custodia-grafiche"

        def done(res, err):
            self.b_auto.setEnabled(True)
            if err is not None:
                self.net_status.setText("Ricerca non riuscita: controlla la connessione.")
                return
            if not res:
                self.net_status.setText(f"«{title}» non è su Steam (o ha un altro nome). Prova «Immagini dal web…».")
                return
            for k in ("cover", "background", "logo"):
                if res.get(k):
                    self.g_files[k].setText(res[k])
            if res.get("shots"):
                self.g_shots.clear()
                for pth in res["shots"]:
                    self.g_shots.addItem(pth)
            if res.get("desc"):                        # nella lingua della custodia
                self.g_desc.setPlainText(res["desc"])
            if res.get("details"):
                self.g_details.setPlainText("\n".join(res["details"]))
            if res.get("languages"):
                self.g_lang.setText(res["languages"])
            before, value = self._found_ratings.get(self.g_rating_sys.currentData()), self.g_age.currentData()
            self._found_ratings = res.get("ratings") or {}
            if self.g_rating_sys.currentData() in self._found_ratings or value == before:
                self._fill_ages()                      # anche per togliere quella trovata per il gioco di prima
            self._found_lang = res.get("case_lang", "")
            got = [n for k, n in (("cover", "copertina"), ("background", "sfondo"), ("logo", "logo")) if res.get(k)]
            if res.get("shots"):
                got.append(f"{len(res['shots'])} schermate")
            got += [f"{k.upper()} {v}" for k, v in self._found_ratings.items()]
            system = self.g_rating_sys.currentData()
            miss = ("" if system == "qube" or system in self._found_ratings else
                    f" Steam non dà la valutazione {system.upper()}: controllala e sceglila tu.")
            self.net_status.setText(f"Trovato «{res.get('found_name', title)}» su Steam: " + (", ".join(got) or "solo i testi") +
                                    "." + miss + " Premi «Crea layout».")
        want = self.g_case_lang.currentData()
        run_bg(lambda: fetch_steam_art(title, dest, want), done)

    def _web_pick(self):
        title = self.g_title.text().strip() or "videogioco"
        self._picker = WebPicker(title + " cover art", self.work / "custodia-grafiche" / "web", self)
        self._picker.chosen.connect(self._web_chosen)
        self._picker.show()

    def _web_chosen(self, path: str, role: str):
        if role in ("cover", "background", "logo", "inside"):
            self.g_files["inside_image" if role == "inside" else role].setText(path)
            self.net_status.setText("Immagine messa nei campi: premi «Crea layout», oppure trascinala sul foglio.")
        elif role == "shot":
            if self.g_shots.count() >= 3:
                self.g_shots.takeItem(0)
            self.g_shots.addItem(path)
        elif role == "sheet":
            self.view_mode.setCurrentIndex(V_SHEET)    # fronte, dorso e retro: mai sull'interno
            self._add_sheet(path)

    def _lang(self) -> str:
        code = self.g_case_lang.currentData()
        if code == "auto":
            names = [x.replace("(audio)", "").strip() for x in self.g_lang.text().split(",") if x.strip()]
            code = auto_lang(names)
        return code

    def _case_lang_changed(self, _i: int):
        lg = self._lang()
        self.g_details.setPlainText("\n".join(relabel(x, lg) for x in self.g_details.toPlainText().splitlines()))
        self.net_status.setText("Etichette cambiate. Per descrizione e generi in questa lingua premi "
                                "«Cerca le grafiche del gioco», poi «Crea layout».")

    def _spec(self) -> dict:
        return {"title": self.g_title.text().strip(), "subtitle": self.g_sub.text().strip(),
                "label": self.g_label.text().strip(), "desc": self.g_desc.toPlainText().strip(),
                "details": self.g_details.toPlainText().splitlines(), "style": self.g_style.currentData(),
                "languages": self.g_lang.text().strip(), "case_lang": self._lang(),
                "footer": self.g_footer.toPlainText().strip(),
                "spine": self.g_spine.currentData(), "age": self.g_age.currentData() or "",
                "rating_system": self.g_rating_sys.currentData(),
                "cover": self.g_files["cover"].text().strip(), "background": self.g_files["background"].text().strip(),
                "logo": self.g_files["logo"].text().strip(), "title_on_front": self.g_logo_front.isChecked(),
                "barcode_on": self.g_barcode_on.isChecked(), "barcode": self.g_barcode.text().strip(),
                "inside_on": self.g_inside.isChecked(), "inside_image": self.g_files["inside_image"].text().strip(),
                "inside_title": self.g_inside_title.isChecked(), "inside_text": self.g_inside_text.toPlainText().strip(),
                "shots": [self.g_shots.item(i).text() for i in range(self.g_shots.count())]}

    def _spec_to_form(self, sp: dict):
        if not sp:
            return
        self.g_title.setText(sp.get("title", ""))
        self.g_sub.setText(sp.get("subtitle", ""))
        self.g_label.setText(sp.get("label", ""))
        self.g_desc.setPlainText(sp.get("desc", ""))
        self.g_details.setPlainText("\n".join(sp.get("details", [])))
        self.g_lang.setText(sp.get("languages", ""))
        self.g_footer.setPlainText(sp.get("footer", ""))
        self.g_case_lang.blockSignals(True)
        self.g_case_lang.setCurrentIndex(max(0, self.g_case_lang.findData(sp.get("case_lang", "auto"))))
        self.g_case_lang.blockSignals(False)
        self.g_style.setCurrentIndex(max(0, self.g_style.findData(sp.get("style", "dark"))))
        self.g_spine.setCurrentIndex(max(0, self.g_spine.findData(float(sp.get("spine", 14.0)))))
        self._found_ratings = {}
        system = sp.get("rating_system") or ("qube" if sp.get("age") else "pegi")   # prima c'era solo il riquadro
        self.g_rating_sys.setCurrentIndex(max(0, self.g_rating_sys.findData(system)))
        self._fill_ages(sp.get("age", ""))
        for k, ed in self.g_files.items():
            ed.setText(sp.get(k, ""))
        self.g_shots.clear()
        for pth in sp.get("shots", [])[:3]:
            self.g_shots.addItem(pth)
        self.g_logo_front.setChecked(sp.get("title_on_front", True))
        self.g_barcode_on.setChecked(sp.get("barcode_on", True))
        self.g_barcode.setText(sp.get("barcode", ""))
        self.g_inside_title.setChecked(sp.get("inside_title", True))
        self.g_inside_text.setPlainText(sp.get("inside_text", ""))

    def _generate(self):
        self.set_doc(build(self._spec()))
        self._check_inside()

    def _generate_inside(self):
        """Rifà solo l'interno, col dorso della copertina che c'è già."""
        spec = {**self._spec(), "inside_on": True, "spine": self.case["spine"]}
        self.case["inside"] = build_inside(spec)
        self.case["inside_on"] = True
        self.case["spec"] = {**(self.case.get("spec") or {}), "inside_on": True,
                             **{k: spec[k] for k in ("inside_image", "inside_title", "inside_text")}}
        self._sync_inside_box()
        if self.view_mode.currentIndex() in (V_INSIDE, V_OPEN):
            self._mode(self.view_mode.currentIndex())
        else:
            self.view_mode.setCurrentIndex(V_INSIDE)
        self._check_inside()

    def _check_inside(self):
        """Avvisa se l'illustrazione dell'interno, larga quanto tutto il foglio, in stampa verrebbe sgranata."""
        inside = inside_of(self.case)
        dpi = [image_dpi(it) for it in (inside or {}).get("items", []) if it["type"] == "image" and it["x"] <= 0]
        if dpi and 0 < dpi[0] < 100:
            self.net_status.setText(f"L'immagine dell'interno è piccola per tutto il foglio ({dpi[0]:.0f} dpi): in stampa "
                                    "può venire sgranata. Se puoi, scegline una larga almeno 1700 pixel.")

    def _sync_inside_box(self):
        self.g_inside.blockSignals(True)
        self.g_inside.setChecked(inside_of(self.case) is not None)
        self.g_inside.blockSignals(False)

    def _inside_toggled(self, on: bool):
        """Spento, l'interno non si stampa ma resta nella custodia: riacceso, ritorna con le sue modifiche."""
        if on and not self.case.get("inside"):
            self.case["inside"] = build_inside({**self._spec(), "spine": self.case["spine"]})
        self.case["inside_on"] = on
        if not on and self.view_mode.currentIndex() in (V_INSIDE, V_OPEN):
            self.view_mode.setCurrentIndex(V_SHEET)

    def set_doc(self, doc: dict):
        self._spec_to_form(doc.get("spec") or {})
        self.case = doc
        self._sync_inside_box()
        self.view3d.doc = doc
        if inside_of(doc) is None and self.view_mode.currentIndex() in (V_INSIDE, V_OPEN):
            self.view_mode.setCurrentIndex(V_SHEET)
        self._mode(self.view_mode.currentIndex())

    def _edit(self, side: dict):
        """Mette sul foglio la copertina o l'interno."""
        if side is self.doc and side is self.canvas.doc:
            return
        self.canvas.set_crop(-1)
        self.doc = self.canvas.doc = side
        self.canvas.select(-1)
        self._fill_list()

    # ---------------- vista
    def _mode(self, i: int):
        if i in (V_INSIDE, V_OPEN) and inside_of(self.case) is None:
            self.g_inside.setChecked(True)             # guardarlo lo accende (nelle custodie di prima non c'era)
        self._edit(self.case["inside"] if i in (V_INSIDE, V_OPEN) else self.case)
        self.canvas.mode = {V_CLOSED: "closed", V_OPEN: "open"}.get(i, "sheet")
        self.stack.setCurrentIndex(1 if i == V_3D else 0)
        if i != V_3D:
            self.spin3d.setChecked(False)
        self.view3d.invalidate()
        self.canvas.update()

    def _guides(self, on: bool):
        self.canvas.guides = on
        self.canvas.update()

    # ---------------- file
    def _save(self):
        path = QFileDialog.getSaveFileName(self, "Salva la custodia", self.path or "custodia.qcase.json",
                                           "Custodia Qube (*.qcase.json *.json)")[0]
        if path:
            Path(path).write_text(json.dumps(self.case, ensure_ascii=False, indent=1), encoding="utf-8")
            self.path = path

    def _open(self):
        path = QFileDialog.getOpenFileName(self, "Apri una custodia", "", "Custodia Qube (*.qcase.json *.json)")[0]
        if path:
            try:
                doc = json.loads(Path(path).read_text(encoding="utf-8"))
                assert "items" in doc and "spine" in doc
            except (OSError, ValueError, AssertionError):
                return
            self.path = path
            self.set_doc(doc)

    def _png(self):
        path, flt = QFileDialog.getSaveFileName(self, "Esporta PNG (300 dpi)", "custodia.png",
                                                "PNG A4 da stampare, con crocini (*.png);;PNG del solo foglio, con abbondanza (*.png)")
        if path:
            export_png(self.case, path, a4="solo foglio" not in flt)

    def _pdf(self):
        path = QFileDialog.getSaveFileName(self, "Esporta PDF da stampare", "custodia.pdf",
                                           "PDF A4 con crocini (*.pdf);;PDF al formato esatto, con abbondanza (*.pdf)")
        if path[0]:
            export_pdf(self.case, path[0], a4="esatto" not in path[1])
