"""Tema di Qube: scuro, angoli arrotondati, colore principale personalizzabile.

I colori sono variabili di modulo lette al momento di disegnare (theme.ACCENT, theme.TEXT, ...).
"""
import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication

FONT_FAMILY = "Inter"

DEFAULT_ACCENT = "#6d7cff"
ACCENTS = [
    ("Verde Xbox", "#5dc21e"), ("Qube", DEFAULT_ACCENT), ("Ciano", "#16d9f5"), ("Vermiglio", "#e2412b"),
    ("Segnale", "#ff5a1f"), ("Magenta", "#ff0097"), ("Viola", "#a200ff"), ("Ottanio", "#00aba9"),
    ("Lime", "#8cbf26"), ("Marrone", "#a05000"), ("Rosa", "#e671b8"), ("Arancione", "#f09609"),
    ("Blu", "#1ba1e2"), ("Rosso", "#e51400"), ("Verde", "#339933"), ("Cobalto", "#0050ef"),
    ("Indaco", "#6a00ff"), ("Cremisi", "#a20025"), ("Ambra", "#f0a30a"), ("Acciaio", "#647687"),
]

RADIUS = 8
DARK = True
BG, TEXT, MUTED, DISABLED = "#0e1016", "#e8eaf0", "#8b91a3", "#555b6b"
SURFACE, SURFACE_2, SURFACE_3 = "#151821", "#1c202b", "#232838"
BORDER, BORDER_HOVER = "#262b38", "#3a4152"
DANGER = "#ff5d6c"
SUCCESS = "#3ccf91"
WARNING = "#f5b14c"
ACCENT = ACCENT_HOVER = ACCENT_PRESSED = ACCENT_TEXT = ""


def rgba(color: str, alpha: int) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def qcolor(color: str, alpha: int = 255) -> QColor:
    c = QColor(color)
    c.setAlpha(alpha)
    return c


def _luminance(c: QColor) -> float:
    return 0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF()


# --------------------------------------------------------------------------- stili, palette, caratteri, forme

# Ogni stile ha i suoi valori di partenza (carattere, forme, selezione, ritmo, colore, fondo) e soprattutto
# il suo modo di disegnare tessere, schede, righe e sfondo (skin.py). L'utente può cambiare ogni valore
# in Impostazioni › Aspetto; "" = come lo stile.
#   tile:  glass (vetro) · print (rivista) · chrome (cromature) · flat (linee) · gloss (lucido, Xbox 360)
#   pivot: underline · numbered · chrome · bracket · nxe
#   case:  "" · upper · lower      (etichette di schede e didascalie)
STYLES = {
    "console":   {"icons": "linee", "name": "Console premium", "font": "outfit", "shape": "arrotondati", "selection": "solleva",
                  "motion": "morbide", "accent": "#6d7cff", "palette": "nero", "tile": "glass",
                  "pivot": "underline", "case": "", "backdrop": "luce"},
    "editoriale": {"icons": "sottili", "name": "Editoriale", "font": "dmserif", "shape": "netti", "selection": "barra",
                   "motion": "morbide", "accent": "#e2412b", "palette": "chiaro", "tile": "print",
                   "pivot": "numbered", "case": "upper", "backdrop": "carta"},
    "retro":     {"icons": "marcate", "name": "Retro-futuristico", "font": "orbitron", "shape": "tagliati", "selection": "bordo",
                  "motion": "rapide", "accent": "#16d9f5", "palette": "notte", "tile": "chrome",
                  "pivot": "chrome", "case": "upper", "backdrop": "griglia"},
    "minimal":   {"icons": "sottili", "name": "Minimal tecnico", "font": "mono", "shape": "netti", "selection": "barra",
                  "motion": "rapide", "accent": "#ff5a1f", "palette": "grafite", "tile": "flat",
                  "pivot": "bracket", "case": "upper", "backdrop": "punti"},
    "metro":     {"icons": "bollini", "name": "Riquadri", "font": "sistema", "shape": "smussati", "selection": "alone",
                  "motion": "morbide", "accent": "#5dc21e", "palette": "argento", "tile": "gloss",
                  "pivot": "nxe", "case": "lower", "backdrop": "nastri"},
    # NXE (2008): la dashboard prima di Metro, lucida davvero: schede a due toni, carattere tondo,
    # fondo bianco luminoso con un pavimento riflettente
    "nxe":       {"icons": "bollini", "name": "Canali", "font": "sottile", "shape": "netti", "selection": "alone",
                  "motion": "morbide", "accent": "#62b51f", "palette": "argento", "tile": "gloss",
                  "variant": "nxe", "pivot": "nxe", "case": "lower", "backdrop": "nxe"},
}

PALETTES = {
    #            BG         SURFACE    SURFACE_2  SURFACE_3  BORDER     BORDER_H   TEXT       MUTED      DISABLED
    "nero":    ("#050507", "#0d0e12", "#15171c", "#1e2027", "#23262e", "#383c48", "#eceef3", "#8b909d", "#50545f"),
    "grafite": ("#14120f", "#1c1915", "#25211c", "#2e2923", "#352f28", "#4c443a", "#f2ece4", "#a59a8b", "#635a50"),
    "notte":   ("#070b16", "#0d1322", "#131b2e", "#1a243b", "#1f2a42", "#2f3d5c", "#e6ecf8", "#8796b3", "#4d5a73"),
    "chiaro":  ("#f1f0ec", "#ffffff", "#e9e7e2", "#dedbd4", "#d5d1c8", "#bab5ab", "#16171a", "#5d6069", "#a3a29d"),
    "argento": ("#d6dce1", "#f5f7f9", "#e8ecef", "#d9dfe4", "#c2c9d0", "#a3adb7", "#1c2126", "#56606a", "#98a1aa"),
}
PALETTE_NAMES = {"nero": "Nero profondo", "grafite": "Grafite calda", "notte": "Blu notte", "chiaro": "Carta",
                 "argento": "Argento"}

# chiave -> (nome, file in assets/fonts o "" per i caratteri del sistema, famiglia, carattere dei testi lunghi)
FONTS = {
    "sistema":  ("Sistema (Inter)", "", "Inter", None),
    "outfit":   ("Outfit", "Outfit-Regular.ttf Outfit-Medium.ttf Outfit-SemiBold.ttf Outfit-Bold.ttf", "Outfit", None),
    "sottile":  ("Inter Light", "", "Inter", None),
    "varela":   ("Varela Round", "VarelaRound-Regular.ttf", "Varela Round", None),
    "orbitron": ("Orbitron", "Orbitron-Medium.ttf Orbitron-Bold.ttf", "Orbitron", "outfit"),   # solo titoli
    "dmserif":  ("DM Serif Display", "DMSerifDisplay-Regular.ttf", "DM Serif Display", "outfit"),  # solo titoli
    "mono":     ("JetBrains Mono", "JetBrainsMono.ttf", "JetBrains Mono", None),
}
FONT_SCALE = {"Orbitron": 0.86, "JetBrains Mono": 0.9}   # caratteri molto larghi: un po' più piccoli


def register_font(key: str, name: str, files: str, body: str | None = None) -> None:
    """Carattere arrivato dallo Store (file in ~/.local/share/qube/store/fonts)."""
    if key not in FONTS:
        FONTS[key] = (name, files, name, body)


SHAPES = {"netti": 0.0, "smussati": 0.45, "arrotondati": 1.5, "tagliati": 1.0}
SHAPE_NAMES = {"netti": "Angoli netti", "smussati": "Appena smussati", "arrotondati": "Molto arrotondati",
               "tagliati": "Angoli tagliati"}
SELECTIONS = {"bordo": "Bordo luminoso", "solleva": "Si solleva", "barra": "Barra sotto",
              "riempimento": "Colore pieno", "alone": "Alone bianco (Xbox 360)"}
MOTIONS = {"morbide": "Morbide", "rapide": "Rapide e secche", "stile": "Come lo stile"}

STYLE = "console"
SKIN = STYLES["console"]
PALETTE = "nero"
TITLE_FAMILY = BODY_FAMILY = FONT_FAMILY
SHAPE = "arrotondati"
SHAPE_K = 1.5
SELECTION = "solleva"
MOTION = "morbide"
LIGHT = False           # carattere «sottile»: spessori ridotti di un gradino
DIALOG = "moderne"      # finestre di dialogo: moderne · nxe (come le finestre della Xbox 360)
_loaded_fonts: dict = {}


def style_value(key: str, chosen: str) -> str:
    """Il valore scelto dall'utente, oppure quello dello stile."""
    return chosen or STYLES.get(STYLE, STYLES["console"])[key]


def _family(key: str) -> str:
    name, file, family, _ = FONTS.get(key, FONTS["sistema"])
    if file and key not in _loaded_fonts:
        from PySide6.QtGui import QFontDatabase
        import icons
        fams = []
        for one in file.split():                                   # un file per ogni spessore
            path = icons.asset("fonts/" + one)
            if not path.is_file():                                 # caratteri scaricati dallo Store
                import library
                path = library.data_dir() / "store" / "fonts" / one
            fid = QFontDatabase.addApplicationFont(str(path)) if path.is_file() else -1
            fams += QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _loaded_fonts[key] = fams[0] if fams else ""
    if file:
        return _loaded_fonts.get(key) or FONTS["sistema"][2]
    return family


def configure_look(style: str = "console", palette: str = "nero", font_key: str = "", shape: str = "",
                   selection: str = "", motion: str = "morbide") -> None:
    """Stile, palette, carattere, forme, selezione e animazioni (Impostazioni › Aspetto)."""
    global STYLE, PALETTE, DARK, BG, SURFACE, SURFACE_2, SURFACE_3, BORDER, BORDER_HOVER, TEXT, MUTED, DISABLED
    global TITLE_FAMILY, BODY_FAMILY, FONT_FAMILY, SHAPE, SHAPE_K, SELECTION, MOTION, SKIN
    STYLE = style if style in STYLES else "console"
    SKIN = STYLES[STYLE]
    PALETTE = palette if palette in PALETTES else SKIN["palette"]
    BG, SURFACE, SURFACE_2, SURFACE_3, BORDER, BORDER_HOVER, TEXT, MUTED, DISABLED = PALETTES[PALETTE]
    DARK = PALETTE not in ("chiaro", "argento")
    fk = style_value("font", font_key)
    if fk not in FONTS:
        fk = "sistema"
    global LIGHT
    LIGHT = fk == "sottile"
    TITLE_FAMILY = _family(fk)
    body = FONTS[fk][3]
    BODY_FAMILY = _family(body) if body else TITLE_FAMILY
    FONT_FAMILY = BODY_FAMILY
    SHAPE = style_value("shape", shape) if style_value("shape", shape) in SHAPES else "smussati"
    SHAPE_K = SHAPES[SHAPE]
    SELECTION = style_value("selection", selection)
    if SELECTION not in SELECTIONS:
        SELECTION = SKIN["selection"]
    MOTION = STYLES[STYLE]["motion"] if motion == "stile" else (motion if motion in ("morbide", "rapide")
                                                                 else "morbide")


def radius(r: float, w: float = 0, h: float = 0) -> float:
    """Raggio degli angoli secondo la forma scelta (mai oltre metà del lato più corto)."""
    k = r * SHAPE_K
    if w and h:
        k = min(k, min(w, h) / 2)
    return k


def motion_ms(ms: int) -> int:
    return int(ms * (1.12 if MOTION == "morbide" else 0.62))


def selection_grow() -> float:
    """Quanto cresce la tessera scelta (rispetto al valore della tavola)."""
    return {"solleva": 1.9, "bordo": 1.0, "barra": 0.5, "riempimento": 0.0, "alone": 1.4}.get(SELECTION, 1.0)


_raw_draw_rr = _raw_path_rr = None
_unscaled = 0


class unscaled:
    """Dentro questo blocco gli angoli non seguono la forma scelta (icone, simboli)."""
    def __enter__(self):
        global _unscaled
        _unscaled += 1

    def __exit__(self, *a):
        global _unscaled
        _unscaled -= 1


def _scaled_args(args):
    a = list(args)
    if a and isinstance(a[0], (QRect, QRectF)):
        i, w, h = 1, a[0].width(), a[0].height()
    elif len(a) >= 6:
        i, w, h = 4, a[2], a[3]
    else:
        return a
    if len(a) > i + 1 and not (len(a) > i + 2 and a[i + 2] == 1):      # 1 = Qt.RelativeSize: si lascia
        a[i] = radius(float(a[i]), w, h)
        a[i + 1] = radius(float(a[i + 1]), w, h)
    return a


def _chamfer(args):
    """Angoli tagliati in diagonale (in alto a sinistra e in basso a destra): look tecnico/retro."""
    from PySide6.QtGui import QPainterPath, QPolygonF
    from PySide6.QtCore import QPointF
    a = list(args)
    if a and isinstance(a[0], (QRect, QRectF)):
        r = QRectF(a[0])
        rad = float(a[1]) if len(a) > 1 else 0.0
        rel = len(a) > 3 and a[3] == 1
    elif len(a) >= 6:
        r = QRectF(*a[:4])
        rad = float(a[4])
        rel = len(a) > 6 and a[6] == 1
    else:
        return None
    if rel:
        return None
    c = min(rad * 1.4, r.width() / 3, r.height() / 3)
    if c < 1.5:
        return None
    poly = QPolygonF([QPointF(r.left() + c, r.top()), QPointF(r.right(), r.top()),
                      QPointF(r.right(), r.bottom() - c), QPointF(r.right() - c, r.bottom()),
                      QPointF(r.left(), r.bottom()), QPointF(r.left(), r.top() + c)])
    path = QPainterPath()
    path.addPolygon(poly)
    path.closeSubpath()
    return path


def _install_shapes() -> None:
    """Tutti gli angoli arrotondati disegnati da Qube seguono la forma scelta, senza toccare ogni pittore."""
    global _raw_draw_rr, _raw_path_rr
    if _raw_draw_rr is not None:
        return
    from PySide6.QtGui import QPainter, QPainterPath
    _raw_draw_rr, _raw_path_rr = QPainter.drawRoundedRect, QPainterPath.addRoundedRect

    def draw_rr(self, *args):
        if SHAPE == "tagliati" and not _unscaled:
            path = _chamfer(args)
            if path is not None:
                return self.drawPath(path)
        return _raw_draw_rr(self, *(args if _unscaled else _scaled_args(args)))

    def path_rr(self, *args):
        if SHAPE == "tagliati" and not _unscaled:
            path = _chamfer(args)
            if path is not None:
                return self.addPath(path)
        return _raw_path_rr(self, *(args if _unscaled else _scaled_args(args)))
    QPainter.drawRoundedRect = draw_rr
    QPainterPath.addRoundedRect = path_rr
    from PySide6.QtCore import QEasingCurve, QVariantAnimation
    raw_dur, raw_ease = QVariantAnimation.setDuration, QVariantAnimation.setEasingCurve

    def set_duration(self, ms):
        return raw_dur(self, motion_ms(int(ms)))

    def set_easing(self, curve):
        t = curve.type() if isinstance(curve, QEasingCurve) else curve
        if t == QEasingCurve.OutCubic:
            prop = bytes(self.propertyName()).decode() if hasattr(self, "propertyName") else ""
            if MOTION == "morbide" and prop in ("pos", "geometry", "size", "scroll", "offset"):
                c = QEasingCurve(QEasingCurve.OutBack)
                c.setOvershoot(0.9)                           # un filo di rimbalzo
                return raw_ease(self, c)
            if MOTION == "morbide":
                return raw_ease(self, QEasingCurve(QEasingCurve.OutCubic))
            return raw_ease(self, QEasingCurve(QEasingCurve.OutQuart))
        return raw_ease(self, curve)
    QVariantAnimation.setDuration = set_duration
    QVariantAnimation.setEasingCurve = set_easing


def configure(accent: str = "") -> None:
    """Imposta il colore principale ("" = quello dello stile; lo stile si sceglie con configure_look)."""
    global ACCENT, ACCENT_HOVER, ACCENT_PRESSED, ACCENT_TEXT
    acc = QColor(accent or SKIN["accent"])
    if not acc.isValid():
        acc = QColor(SKIN["accent"])
    ACCENT = acc.name()
    ACCENT_HOVER = acc.lighter(115).name()
    ACCENT_PRESSED = acc.darker(118).name()
    ACCENT_TEXT = "#000000" if _luminance(acc) > 0.72 else "#ffffff"


def _pick(size: float, weight) -> str:
    """Titoli (grandi e in grassetto) col carattere dei titoli, il resto con quello dei testi."""
    w = weight.value if hasattr(weight, "value") else int(weight)
    return TITLE_FAMILY if (size >= 22 and w >= 600) or size >= 34 else BODY_FAMILY


# «Inter Light»: lo stesso Inter, ma ogni spessore un gradino più sottile
_LIGHTER = {100: 100, 200: 200, 300: 200, 400: 300, 500: 300, 600: 400, 700: 600, 800: 700, 900: 800}


def nxe_family() -> str:
    """Carattere della guida e delle finestre NXE: l'Inter sottile se scelto (tema NXE), altrimenti il tondo."""
    return BODY_FAMILY if LIGHT else _family("varela")


def css_weight(w: int) -> int:
    return _LIGHTER.get(w, w) if LIGHT else w


def weighted(f: QFont, weight) -> QFont:
    """Spessore anche per i caratteri variabili dello Store (Montserrat, Sora…), che altrimenti
    restano al loro spessore di partenza, spesso il più sottile."""
    if LIGHT:
        w = int(weight.value if hasattr(weight, "value") else weight)
        weight = QFont.Weight(_LIGHTER.get(w, w))
    f.setWeight(weight)
    try:
        f.setVariableAxis(QFont.Tag("wght"), float(int(weight.value if hasattr(weight, "value") else weight)))
    except (AttributeError, TypeError, ValueError):
        pass                                    # Qt < 6.7: niente assi variabili
    return f


def font(pt: float = 10, weight=QFont.Normal) -> QFont:
    fam = _pick(pt * 1.33, weight)
    f = QFont(fam)
    f.setPointSizeF(pt * FONT_SCALE.get(fam, 1.0))
    return weighted(f, weight)


def font_px(px: int, weight=QFont.Normal) -> QFont:
    fam = _pick(px, weight)
    f = QFont(fam)
    f.setPixelSize(max(6, int(px * FONT_SCALE.get(fam, 1.0))))
    return weighted(f, weight)


# --------------------------------------------------------------------------- fogli di stile

def _check_image(color: str) -> str:
    """Spunta per le checkbox, salvata come PNG temporaneo (il QSS vuole un file)."""
    import icons
    d = Path(tempfile.gettempdir()) / "qube-theme"
    d.mkdir(exist_ok=True)
    name = QColor(color).name()[1:]
    f = d / f"check_{name}.png"
    icons.pixmap("check", color, 16, dpr=1.0).save(str(f))
    icons.pixmap("check", color, 16, dpr=2.0).save(str(d / f"check_{name}@2x.png"))
    return f.as_posix()


def _qss() -> str:
    check = _check_image(ACCENT_TEXT)
    accent_soft = rgba(ACCENT, 38)
    R8, R10 = int(radius(8)), int(radius(10))
    return f"""
* {{ color: {TEXT}; outline: none; }}
QMainWindow, QDialog, QMessageBox {{ background: {BG}; }}
QWidget#Content {{ background: {BG}; }}

QFrame#Sidebar {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QLabel#Logo {{ font-size: 16pt; font-weight: 700; }}
QLabel#Caption {{ color: {MUTED}; font-size: 8pt; font-weight: 700; }}
QPushButton#NavButton {{
    text-align: left; padding: 9px 12px; border: none; border-radius: {R8}px;
    background: transparent; color: {MUTED};
}}
QPushButton#NavButton:hover {{ background: {SURFACE_2}; color: {TEXT}; }}
QPushButton#NavButton:checked {{ background: {accent_soft}; color: {TEXT}; font-weight: 600; }}
QLabel#AdminBadge {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {R8}px;
    padding: 7px 10px; color: {MUTED}; font-size: 9pt;
}}

QPushButton {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {R8}px; padding: 8px 14px;
}}
QPushButton:hover {{ background: {SURFACE_3}; border-color: {BORDER_HOVER}; }}
QPushButton:pressed {{ background: {SURFACE}; }}
QPushButton:disabled {{ color: {DISABLED}; border-color: {BORDER}; background: {SURFACE}; }}
QPushButton#Primary {{ background: {ACCENT}; border: 1px solid {ACCENT}; color: {ACCENT_TEXT}; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#Primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#Primary:disabled {{ background: {SURFACE_2}; border-color: {BORDER}; color: {DISABLED}; }}
QPushButton[play="true"] {{ font-size: 12pt; padding: 12px; border-radius: {R10}px; }}
QPushButton#Danger:hover {{ border-color: {DANGER}; color: {DANGER}; }}
QPushButton#Browse {{ padding: 7px; }}
QPushButton#Ghost {{ background: {rgba(BG, 150)}; border: 1px solid {rgba(TEXT, 40)}; }}
QPushButton#Ghost:hover {{ background: {rgba(BG, 210)}; border-color: {rgba(TEXT, 90)}; }}

QLineEdit, QComboBox {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; border-radius: {R8}px;
    padding: 7px 10px; selection-background-color: {ACCENT}; selection-color: {ACCENT_TEXT};
}}
QLineEdit:hover, QComboBox:hover {{ border-color: {BORDER_HOVER}; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit:read-only {{ color: {MUTED}; background: {SURFACE}; }}
QLineEdit#Search {{ padding-left: 6px; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{
    background: {SURFACE_2}; border: 1px solid {BORDER}; padding: 4px;
    selection-background-color: {ACCENT}; selection-color: {ACCENT_TEXT};
}}

QCheckBox, QRadioButton {{ spacing: 10px; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 18px; height: 18px; border: 1px solid {BORDER_HOVER}; background: {SURFACE_2};
}}
QCheckBox::indicator {{ border-radius: 5px; }}
QRadioButton::indicator {{ border-radius: {R10}px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{check}"); }}
QRadioButton::indicator:checked {{
    border-color: {ACCENT};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                stop:0 {ACCENT}, stop:0.45 {ACCENT}, stop:0.55 {SURFACE_2}, stop:1 {SURFACE_2});
}}
QCheckBox:disabled, QRadioButton:disabled {{ color: {DISABLED}; }}

QListView#Grid {{ background: transparent; border: none; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: #2c3242; border-radius: 3px; min-height: 36px; }}
QScrollBar::handle:vertical:hover {{ background: #3b4358; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QScrollBar:horizontal {{ height: 0; }}

QFrame#DetailPanel {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
QFrame#TabPanel {{ background: {rgba(SURFACE, 200)}; border: 1px solid {rgba(TEXT, 18)}; border-radius: 14px; }}
QLabel#Title {{ font-size: 19pt; font-weight: 700; }}
QLabel#GameTitle {{ font-size: 15pt; font-weight: 700; }}
QLabel#Muted {{ color: {MUTED}; }}
QLabel#Value {{ color: {TEXT}; }}
QLabel#Chip {{
    background: {accent_soft}; color: {ACCENT_HOVER};
    border-radius: 6px; padding: 3px 8px; font-size: 8pt; font-weight: 700;
}}
QLabel#EmptyTitle {{ font-size: 16pt; font-weight: 700; }}
QLabel#Error {{ color: {DANGER}; }}
QLabel#DialogTitle {{ font-size: 14pt; font-weight: 700; }}
QLabel#Section {{ font-size: 10.5pt; font-weight: 700; }}

QStatusBar {{ background: {SURFACE}; border-top: 1px solid {BORDER}; color: {MUTED}; }}
QStatusBar::item {{ border: none; }}
QToolTip {{
    background: {SURFACE_3}; color: {TEXT}; border: 1px solid {BORDER_HOVER};
    border-radius: 6px; padding: 4px 8px;
}}
QMenu {{ background: {SURFACE_2}; border: 1px solid {BORDER_HOVER}; border-radius: {R8}px; padding: 5px; }}
QMenu::item {{ padding: 7px 22px 7px 10px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT}; color: {ACCENT_TEXT}; }}
QMenu::item:disabled {{ color: {DISABLED}; }}
QMenu::icon {{ padding-left: 6px; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMessageBox QPushButton {{ min-width: 80px; }}
"""


def apply(app: QApplication) -> None:
    _install_shapes()
    app.setStyle("Fusion")
    f = QFont(FONT_FAMILY, 10)
    f.setHintingPreference(QFont.PreferNoHinting)
    app.setFont(f)

    pal = QPalette()
    roles = {
        QPalette.Window: BG, QPalette.WindowText: TEXT, QPalette.Base: SURFACE_2,
        QPalette.AlternateBase: SURFACE, QPalette.Text: TEXT, QPalette.Button: SURFACE_2,
        QPalette.ButtonText: TEXT, QPalette.Highlight: ACCENT, QPalette.HighlightedText: ACCENT_TEXT,
        QPalette.ToolTipBase: SURFACE_3, QPalette.ToolTipText: TEXT, QPalette.PlaceholderText: MUTED, QPalette.Link: ACCENT, QPalette.Mid: BORDER, QPalette.Dark: BG,
        QPalette.Light: SURFACE_3,
    }
    for role, color in roles.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(DISABLED))
    app.setPalette(pal)
    app.setStyleSheet(_qss())


configure()
