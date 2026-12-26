"""Lingua dell'interfaccia.

I testi di Qube sono scritti in italiano direttamente nel codice. Per le altre lingue non si tocca il codice:
i testi si traducono nel momento in cui arrivano a Qt (etichette, pulsanti, testo disegnato, suggerimenti,
titoli, finestre di dialogo), usando il catalogo assets/lang/<lingua>.json:

    "Testo in italiano": "Translation"
    "Avvio di «{}»…": "Starting “{}”…"          ({} = parte variabile, tradotta a sua volta se serve;
                                                    {0} {1}… per cambiarne l'ordine)

Quello che il catalogo non conosce resta com'è. Per aggiornarlo: python tools/extract_strings.py --missing
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

LANGUAGES = [("it", "Italiano"), ("en", "English"), ("de", "Deutsch"), ("fr", "Français"), ("es", "Español"),
             ("pl", "Polski"), ("ru", "Русский")]
# lingue col catalogo parziale: quello che manca si prende dall'inglese (non resta in italiano)
FALLBACK = {"de": "en", "fr": "en", "es": "en", "pl": "en", "ru": "en"}

_lang = "it"
_exact: dict[str, str] = {}
_upper: dict[str, str] = {}
_templates: list[tuple[str, "re.Pattern", str]] = []    # (pezzo fisso più lungo, regex, traduzione)
_formats: dict[str, str] = {}      # modello -> traduzione, per trf() (anche quelli "=…": solo espliciti)
_cache: dict[str, str] = {}
_installed = False
_LETTER = re.compile(r"[^\W\d_]")
# separatori, dal più forte: prima le righe, poi i "·" e le frecce, poi i grandi spazi dei suggerimenti
_SPLITS = (re.compile(r"(\n+)"),
           re.compile(r"(\s{3,}[·—–›]\s{3,})"), re.compile(r"(\s{2,}[·—–›]\s{2,})"), re.compile(r"(\s+[·—–›]\s+)"),
           re.compile(r"(\s{3,})"),
           re.compile(r"(?<=[.!?…])(\s+)(?=[A-ZÀ-Ý«])"),          # frasi una dopo l'altra
           re.compile(r"(:\s+)"))                                  # "Etichetta: valore"
_NUM = re.compile(r"^([+-]?\d[\d.,:]*%?)(\s+)(\S.*)$")
_NUM_AFTER = re.compile(r"^(.*?[^\W\d_].*?)(\s+)([+-]?\d[\d.,:]*\s*%?)$")
_EDGE_L = re.compile(r"^([‹›·•–—:\-]+\s*)(\S.*)$", re.S)
_EDGE_R = re.compile(r"^(.*?\S)(\s*[›·•–—:]+)$", re.S)
_HTML_TEXT = re.compile(r"(^|>)([^<>]+)(?=<|$)")
_ENTITIES = re.compile(r"^((?:&\w+;|\s)*)(.*?)((?:&\w+;|\s)*)$", re.S)

# parole che seguono un numero ("3 giochi"): (singolare, plurale) nella lingua scelta
NUMBER_WORDS = {
    "en": {
        "gioco": ("game", "games"), "giochi": ("game", "games"), "brano": ("track", "tracks"),
        "brani": ("track", "tracks"), "album": ("album", "albums"), "avvio": ("launch", "launches"),
        "avvii": ("launch", "launches"), "sessione": ("session", "sessions"), "sessioni": ("session", "sessions"),
        "mod": ("mod", "mods"), "video": ("video", "videos"), "profilo": ("profile", "profiles"),
        "profili": ("profile", "profiles"), "traccia": ("track", "tracks"), "tracce": ("track", "tracks"),
        "file": ("file", "files"), "artista": ("artist", "artists"), "artisti": ("artist", "artists"),
        "playlist": ("playlist", "playlists"), "minuto": ("minute", "minutes"), "minuti": ("minute", "minutes"),
        "ora": ("hour", "hours"), "ore": ("hour", "hours"), "giorno": ("day", "days"), "giorni": ("day", "days"),
        "secondo": ("second", "seconds"), "secondi": ("second", "seconds"), "settimana": ("week", "weeks"),
        "settimane": ("week", "weeks"), "mese": ("month", "months"), "mesi": ("month", "months"),
        "anno": ("year", "years"), "anni": ("year", "years"), "account": ("account", "accounts"),
        "pacchetto": ("pack", "packs"), "pacchetti": ("pack", "packs"), "disco": ("disc", "discs"),
        "dischi": ("disc", "discs"), "app": ("app", "apps"), "dispositivo": ("device", "devices"),
        "dispositivi": ("device", "devices"), "rete": ("network", "networks"), "reti": ("network", "networks"),
        "capitolo": ("chapter", "chapters"), "capitoli": ("chapter", "chapters"), "titolo": ("title", "titles"),
        "titoli": ("title", "titles"), "risultato": ("result", "results"), "risultati": ("result", "results"),
        "elemento": ("item", "items"), "elementi": ("item", "items"), "riquadro": ("tile", "tiles"),
        "riquadri": ("tile", "tiles"), "core": ("core", "cores"),
    },
}


# --------------------------------------------------------------------------- catalogo

def _catalog_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "lang"


def language() -> str:
    return _lang


def resolve(code: str) -> str:
    """Lingua da usare per l'impostazione `code` ("" = quella del sistema: italiano o, altrimenti, inglese)."""
    if code in dict(LANGUAGES):
        return code
    try:
        from PySide6.QtCore import QLocale
        lang = QLocale.system().language()
        return {QLocale.Italian: "it", QLocale.German: "de", QLocale.French: "fr", QLocale.Spanish: "es",
                QLocale.Polish: "pl", QLocale.Russian: "ru"}.get(lang, "en")
    except Exception:
        return "it"


def set_language(code: str) -> None:
    """Sceglie la lingua (da chiamare prima di creare le finestre: quelle aperte vanno ricostruite)."""
    global _lang
    code = code if code in dict(LANGUAGES) else "it"
    _exact.clear()
    _upper.clear()
    _templates.clear()
    _formats.clear()
    _cache.clear()
    _lang = code
    if code != "it":
        data = {}
        for c in ([FALLBACK[code]] if code in FALLBACK else []) + [code]:
            try:
                data.update(json.loads((_catalog_dir() / f"{c}.json").read_text(encoding="utf-8")))
            except (OSError, ValueError) as e:
                import log
                log.warning("Lingua %s non disponibile: %s", c, e)
        for k, v in data.items():
            if not isinstance(v, str) or not v:
                continue
            if k.startswith("="):
                _formats[k[1:]] = v        # modello troppo generico per riconoscerlo da solo: solo con trf()
                continue
            if "{" in k and re.search(r"\{\d*\}", k):
                _formats[k] = v
                _add_template(k, v)
            else:
                _exact[k] = v
                if k.upper() != k:
                    _upper.setdefault(k.upper(), v.upper())
                # "·  premi A…" vale anche senza il separatore davanti, "Adesso limita:" anche senza i due punti
                bare = k.lstrip("·•–- ").strip()
                if bare and bare != k:
                    _exact.setdefault(bare, v.lstrip("·•–- ").strip())
                if k.endswith(":") and len(k) > 2:
                    _exact.setdefault(k[:-1].rstrip(), v.rstrip(":").rstrip())
        _templates.sort(key=lambda t: -len(t[0]))
    try:
        from PySide6.QtCore import QLocale
        QLocale.setDefault(locale())
    except Exception:
        pass
    if code != "it":
        install()
        import os
        path = os.environ.get("QUBE_I18N_MISSES")
        if path:
            global MISSES
            MISSES = set()
            import atexit
            atexit.register(lambda: Path(path).write_text("\n".join(sorted(MISSES)), encoding="utf-8"))


def _add_template(key: str, value: str) -> None:
    parts = re.split(r"\{\d*\}", key.replace("{{", "\x01").replace("}}", "\x02"))
    parts = [p.replace("\x01", "{").replace("\x02", "}") for p in parts]
    pattern = "(.+?)".join(re.escape(p) for p in parts)
    try:
        rx = re.compile("^" + pattern + "$", re.S)
    except re.error:
        return
    _templates.append((max(parts, key=len), rx, value))


def locale():
    """QLocale della lingua scelta (date, nomi dei giorni e dei mesi)."""
    from PySide6.QtCore import QLocale
    return {"en": QLocale(QLocale.English, QLocale.UnitedKingdom), "de": QLocale(QLocale.German, QLocale.Germany),
            "fr": QLocale(QLocale.French, QLocale.France), "es": QLocale(QLocale.Spanish, QLocale.Spain),
            "pl": QLocale(QLocale.Polish, QLocale.Poland), "ru": QLocale(QLocale.Russian, QLocale.Russia)
            }.get(_lang, QLocale(QLocale.Italian, QLocale.Italy))


# --------------------------------------------------------------------------- traduzione

MISSES: set | None = None          # QUBE_I18N_MISSES=file: testi rimasti in italiano (per completare il catalogo)
_ITALIAN = re.compile(r"[àèéìòù]|\b(il|lo|la|gli|le|un|una|di|da|del|della|dei|che|non|per|con|nel|nella|sono|"
                      r"gioco|giochi|brani|brano|scegli|premi|apri|chiudi|nessun|nessuna|ancora|tutti|tutte|"
                      r"impostazioni|musica|libreria|adesso|ieri|oggi|fa|ore|minuti|cartella|schermo|avvia|"
                      r"avviato|aggiungi|rimuovi|cerca|indietro|torna|riproduci|disco|traccia|tracce|pacchetti|"
                      r"pacchetto|attivo|attiva|spento|acceso|predefinit[oa]|scarica|installa|mai|tempo)\b", re.I)


def tr(s):
    """Traduce un testo dell'interfaccia (in italiano: lo restituisce com'è)."""
    if _lang == "it" or type(s) is not str or not s:
        return s
    hit = _cache.get(s)
    if hit is not None:
        return hit
    out = _translate(s, 0)
    if len(_cache) > 40_000:
        _cache.clear()
    _cache[s] = out
    if MISSES is not None and out == s and _ITALIAN.search(s):
        MISSES.add(s)
    return out


def _translate(s: str, depth: int) -> str:
    if depth > 4 or not _LETTER.search(s):
        return s
    core = s.strip()
    if core != s:
        if not core:
            return s
        i = s.index(core[0])
        return s[:i] + _translate(core, depth) + s[i + len(core):]
    v = _exact.get(s)
    if v is not None:
        return v
    if s.isupper():
        v = _upper.get(s)
        if v is not None:
            return v
    if "<" in s and ">" in s:
        def node(m):
            pre, text, post = _ENTITIES.match(m.group(2)).groups()
            return m.group(1) + pre + (_translate(text, depth + 1) if text else "") + post
        return _HTML_TEXT.sub(node, s)
    m = _EDGE_L.match(s)                       # "‹  Impostazioni", "·  ha il gioco"
    if m is not None:
        return m.group(1) + _translate(m.group(2), depth + 1)
    m = _EDGE_R.match(s)                       # "in corso  ·"
    if m is not None:
        return _translate(m.group(1), depth + 1) + m.group(2)
    if s[:1].isupper():                        # prima dei modelli: «il tuo colore» (stile NXE) è «Il tuo colore»
        v = _exact.get(s[0].lower() + s[1:])
        if v is not None:
            return v[:1].upper() + v[1:]
    elif s[:1].islower():
        v = _exact.get(s[0].upper() + s[1:])
        if v is not None:
            return v[:1].lower() + v[1:]
    for fixed, rx, value in _templates:
        if fixed and fixed not in s:
            continue
        m = rx.match(s)
        if m is not None:
            args = [_translate(g, depth + 1) for g in m.groups()]
            try:
                if re.search(r"\{\d\}", value):
                    return value.format(*args)
                return value.replace("{}", "\x00").replace("{", "{{").replace("}", "}}") \
                    .replace("\x00", "{}").format(*args)
            except (IndexError, ValueError, KeyError):
                return s
    for rx in _SPLITS:
        parts = rx.split(s)
        if len(parts) > 1:
            return "".join(p if i % 2 else _translate(p, depth + 1) for i, p in enumerate(parts))
    m = _NUM.match(s)
    if m is not None:
        num, sp, rest = m.groups()
        words = NUMBER_WORDS.get(_lang) or NUMBER_WORDS.get(FALLBACK.get(_lang, ""), {})
        w = words.get(rest.lower())
        if w is not None:
            one = num.strip("+-") in ("1", "1,0", "1.0")
            return num + sp + (w[0] if one else w[1])
        t = _translate(rest, depth + 1)
        if t != rest:
            return num + sp + t
    m = _NUM_AFTER.match(s)                    # "Limite FPS / VSync 12%"
    if m is not None:
        text, sp, num = m.groups()
        t = _translate(text, depth + 1)
        if t != text:
            return t + sp + num
    return s


def trf(template: str, *args) -> str:
    """Modello con parti variabili tradotto esplicitamente: per i modelli troppo generici ("Con {}") che
    riconosciuti da soli toccherebbero anche nomi di album o giochi."""
    t = _formats.get(template, template) if _lang != "it" else template
    try:
        if re.search(r"\{\d\}", t):
            return t.format(*args)
        return t.replace("{}", "\x00").replace("{", "{{").replace("}", "}}").replace("\x00", "{}").format(*args)
    except (IndexError, ValueError, KeyError):
        return template.format(*args)


def _args(a: tuple) -> tuple:
    return tuple(tr(x) if type(x) is str else x for x in a)


# --------------------------------------------------------------------------- aggancio a Qt

def install() -> None:
    """Fa passare da tr() i testi che arrivano a Qt. Si fa una volta sola (e solo se serve: in italiano
    non c'è niente da tradurre e Qube resta veloce come prima)."""
    global _installed
    if _installed:
        return
    _installed = True
    from PySide6 import QtGui, QtWidgets

    def wrap_all(cls, name):
        orig = getattr(cls, name, None)
        if orig is None:
            return

        def f(self, *a, **k):
            return orig(self, *_args(a), **k)
        f.__name__ = name
        setattr(cls, name, f)

    def wrap_static(cls, name):
        orig = getattr(cls, name, None)
        if orig is None:
            return

        def f(*a, **k):
            return orig(*_args(a), **{key: tr(v) if type(v) is str else v for key, v in k.items()})
        setattr(cls, name, staticmethod(f))

    W, G = QtWidgets, QtGui
    # testo disegnato e misure (le misure devono vedere lo stesso testo che verrà disegnato)
    wrap_all(G.QPainter, "drawText")
    for fm in (G.QFontMetrics, G.QFontMetricsF):
        for name in ("elidedText", "horizontalAdvance", "boundingRect", "size", "tightBoundingRect"):
            wrap_all(fm, name)
    wrap_all(G.QStaticText, "setText")
    wrap_all(G.QTextLayout, "setText")
    # widget e azioni
    for cls in (W.QLabel, W.QAbstractButton, G.QAction, W.QListWidgetItem, G.QStandardItem):
        wrap_all(cls, "setText")
    for cls, names in ((W.QWidget, ("setToolTip", "setWindowTitle", "setStatusTip", "setWhatsThis")),
                       (W.QLineEdit, ("setPlaceholderText",)), (W.QTextEdit, ("setPlaceholderText",)),
                       (W.QPlainTextEdit, ("setPlaceholderText",)), (W.QGroupBox, ("setTitle",)),
                       (W.QMenu, ("addAction", "addMenu", "setTitle", "addSection")),
                       (G.QAction, ("setToolTip", "setIconText")),
                       (W.QComboBox, ("addItem", "addItems", "insertItem", "insertItems", "setItemText",
                                      "setPlaceholderText")),
                       (W.QListWidget, ("addItem", "addItems", "insertItem", "insertItems")),
                       (W.QTabWidget, ("addTab", "insertTab", "setTabText", "setTabToolTip")),
                       (W.QTabBar, ("addTab", "insertTab", "setTabText", "setTabToolTip")),
                       (W.QStatusBar, ("showMessage",)), (W.QToolBar, ("addAction",)),
                       (W.QMessageBox, ("setText", "setInformativeText", "setDetailedText", "addButton",
                                        "setButtonText")),
                       (W.QCheckBox, ()), (W.QSystemTrayIcon, ("showMessage", "setToolTip")),
                       (W.QProgressDialog, ("setLabelText", "setCancelButtonText")),
                       (W.QListWidgetItem, ("setToolTip",)), (W.QTreeWidgetItem, ("setText", "setToolTip"))):
        for n in names:
            wrap_all(cls, n)
    # testi passati al costruttore: QLabel("Ciao"), QPushButton("Apri"), QAction("Esci", parent)…
    for cls in (W.QLabel, W.QPushButton, W.QCheckBox, W.QRadioButton, W.QToolButton, W.QGroupBox, W.QMenu,
                G.QAction, W.QListWidgetItem, G.QStandardItem, W.QMessageBox, W.QCommandLinkButton):
        wrap_all(cls, "__init__")
    # finestre di dialogo statiche
    for name in ("question", "information", "warning", "critical", "about"):
        wrap_static(W.QMessageBox, name)
    for name in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory",
                 "getOpenFileUrl", "getExistingDirectoryUrl"):
        wrap_static(W.QFileDialog, name)
    for name in ("getText", "getItem", "getInt", "getDouble", "getMultiLineText"):
        wrap_static(W.QInputDialog, name)
    wrap_static(W.QColorDialog, "getColor")
    wrap_static(W.QToolTip, "showText")


def date_text(d, fmt: str) -> str:
    """Data nel formato dato, coi nomi di giorni e mesi nella lingua scelta."""
    return locale().toString(d, fmt)
