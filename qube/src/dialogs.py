"""Finestre di Qube dentro Qube: messaggi d'errore, domande e scelta di file o cartelle.

Niente finestre del desktop (QMessageBox, la finestra "Apri"…): tutto compare dentro la finestra di
Qube che si sta usando (qView, il menu laterale o la finestra normale), con lo stesso stile e comandabile
col controller: su/giù scelgono, A conferma, B annulla (o torna alla cartella di prima).

- message(): un avviso con «OK» (non blocca);
- ask(): una domanda con più risposte; restituisce l'indice scelto (aspetta la risposta, come le finestre
  di Windows che sostituisce);
- pick_folder() / pick_file(): esplora le cartelle (posti rapidi, unità, cartelle e file).
Se nessuna finestra di Qube è visibile (per esempio durante un gioco) il messaggio aspetta e compare
appena si torna su Qube.
"""
import os
import re
import string
from pathlib import Path

from PySide6.QtCore import QEventLoop, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel

import i18n
import icons
import log
import sounds
import theme
from qsettings import Prompt, Row, RowList

_ctl = None
_pending: list = []                  # messaggi arrivati senza una finestra di Qube visibile
_open: set = set()                   # avvisi aperti adesso (per non impilarne di uguali)


def install(ctl) -> None:
    """Chiamata dal Controller: serve a trovare qView e la finestra normale."""
    global _ctl
    _ctl = ctl
    app = QApplication.instance()
    if app is not None:
        app.applicationStateChanged.connect(lambda st: QTimer.singleShot(400, flush)
                                            if st == Qt.ApplicationActive else None)


def host_window():
    """La finestra di Qube in cui far comparire il pannello."""
    ctl = _ctl
    big = getattr(ctl, "big", None)
    ov = getattr(ctl, "overlay", None)
    for w in (ov, big):
        try:
            if w is not None and w.isVisible() and w.isActiveWindow():
                return w
        except RuntimeError:
            pass
    try:
        if big is not None and big.isVisible():
            return big
    except RuntimeError:
        pass
    w = QApplication.activeWindow()
    if w is not None and w.isVisible():
        return w
    main = getattr(ctl, "main", None)
    try:
        if main is not None and main.isVisible() and not main.isMinimized():
            return main
    except RuntimeError:
        pass
    return None


def _k(win) -> float:
    k = getattr(win, "k", None)
    if isinstance(k, (int, float)) and k > 0:
        return float(k)
    return max(0.6, min(1.4, win.height() / 1080)) if win is not None else 1.0


def _badge(kind: str, size: int) -> QPixmap:
    """Cerchio colorato col simbolo del tipo di messaggio."""
    color = {"error": theme.DANGER, "warning": "#e0a526", "question": theme.ACCENT}.get(kind, theme.ACCENT)
    glyph = {"error": "!", "warning": "!", "question": "?"}.get(kind, "i")
    dpr = QApplication.instance().devicePixelRatio() if QApplication.instance() else 1.0
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(0, 0, size, size))
    p.setPen(QColor("#ffffff"))
    p.setFont(theme.font_px(int(size * 0.6), QFont.Bold))
    p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, glyph)
    p.end()
    return pm


class Dialog(Prompt):
    """Avviso o domanda: titolo, testo e le risposte in colonna (A sceglie, B annulla)."""

    def __init__(self, parent, k: float):
        super().__init__(parent, k)
        px = lambda n: int(n * k)
        head = QHBoxLayout()
        head.setSpacing(px(16))
        self.badge = QLabel()
        self.title = self.label(28, bold=True)
        head.addWidget(self.badge, 0, Qt.AlignTop)
        head.addWidget(self.title, 1)
        self.body.addLayout(head)
        self.text = self.label(19, muted=True)
        self.text.setTextInteractionFlags(Qt.NoTextInteraction)
        self.text.setMaximumWidth(px(900))
        self.body.addWidget(self.text)
        self.body.addSpacing(px(6))
        self.list = RowList(k)
        self.list.pad_hints = True
        self.list.clicked.connect(lambda i, f: self._choose(i))
        self.body.addWidget(self.list)
        self.hint = self.label(16, muted=True)
        self.body.addWidget(self.hint)
        self.card.setMinimumWidth(px(760))
        self._done = None
        self._cancel = -1
        self._closing = False
        self.key = None

    def ask(self, title: str, text: str, buttons: list, default: int = 0, cancel: int = -1,
            kind: str = "info", done=None):
        k = self.k
        self.badge.setPixmap(_badge(kind, int(44 * k)))
        self.title.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))
        icons_for = {0: "check"} if len(buttons) == 1 else {}
        rows = [Row("action", b, icon=icons_for.get(i, "back" if i == cancel else ""),
                    danger=(kind == "warning" and i == default and i != cancel)) for i, b in enumerate(buttons)]
        self.list.set_rows(rows, max(0, min(default, len(rows) - 1)))
        self.list.setFixedHeight(int(len(rows) * 74 * k + 12 * k))
        self._done = done
        self._cancel = cancel
        self.hint.setText(icons.keys_text("A sceglie  ·  B annulla" if cancel >= 0 and len(buttons) > 1 else "A conferma"))
        sounds.play("error" if kind == "error" else "enter")
        self.open()

    def _choose(self, i: int):
        cb, self._done = self._done, None
        self._closing = True
        _open.discard(self)
        self.close_prompt()
        self.deleteLater()
        if cb is not None:
            cb(i)

    def focusOutEvent(self, e):
        # la finestra resta in attesa della risposta: se qualcosa sotto (la dashboard dopo il benvenuto, una lista
        # che si aggiorna…) le prende il focus, A e Invio finirebbero lì e l'OK sembrerebbe non funzionare
        super().focusOutEvent(e)
        if self.isVisible() and not self._closing:
            QTimer.singleShot(0, self._keep_focus)

    def _keep_focus(self):
        try:
            if self._closing or not self.isVisible():
                return
            fw = QApplication.focusWidget()
            w = fw
            while w is not None:                  # il focus è qui dentro o in un altro pannello aperto sopra
                if w is self or (isinstance(w, Prompt) and w.isVisible()):
                    return
                w = w.parentWidget()
            self.raise_()
            self.setFocus()
        except RuntimeError:
            pass

    def keyPressEvent(self, e):
        key = e.key()
        if key == Qt.Key_Up:
            self.list.move(-1)
        elif key == Qt.Key_Down:
            self.list.move(1)
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            sounds.play("enter")
            self._choose(self.list.current)
        elif key in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            n = len(self.list.rows)
            self._choose(self._cancel if self._cancel >= 0 else (0 if n == 1 else self.list.current))
        e.accept()


def message(title: str, text: str = "", kind: str = "error", parent=None, done=None) -> None:
    """Avviso con «OK», dentro Qube. Non aspetta la risposta."""
    win = parent.window() if parent is not None else host_window()
    log.info("Messaggio: %s%s", title, f" — {text}" if text else "")
    if win is None:
        _pending.append((title, text, kind))
        return
    key = (title, text)
    for other in list(_open):                    # lo stesso avviso già aperto: non se ne impila un altro uguale
        try:
            if other.key == key and other.isVisible():
                return
        except RuntimeError:
            _open.discard(other)
    d = Dialog(win, _k(win))
    d.key = key
    _open.add(d)
    d.ask(title, text, ["OK"], 0, 0, kind, done=lambda i: done() if done else None)


def flush() -> None:
    """Mostra i messaggi arrivati mentre Qube non era visibile."""
    while _pending and host_window() is not None:
        title, text, kind = _pending.pop(0)
        message(title, text, kind)


def ask(title: str, text: str, buttons: list, default: int = 0, cancel: int = -1, kind: str = "question",
        parent=None) -> int:
    """Domanda dentro Qube: restituisce l'indice della risposta (cancel se si annulla)."""
    win = parent.window() if parent is not None else host_window()
    if win is None:
        log.info("Domanda senza finestra di Qube visibile: %s (risposta: annulla)", title)
        return cancel
    loop = QEventLoop()
    result = [cancel]

    def done(i):
        result[0] = i
        loop.quit()
    d = Dialog(win, _k(win))
    d.ask(title, text, buttons, default, cancel, kind, done=done)
    d.destroyed.connect(loop.quit)
    loop.exec()
    return result[0]


# --------------------------------------------------------------------------- file e cartelle
def _places() -> list:
    home = Path.home()
    out = []
    for name, rel in (("Musica", "Music"), ("Video", "Videos"), ("Immagini", "Pictures"), ("Documenti", "Documents"),
                      ("Download", "Downloads"), ("Desktop", "Desktop")):
        p = home / rel
        if p.is_dir():
            out.append((name, p))
    out.append(("Cartella personale", home))
    out.append(("Dischi e chiavette", Path("/run/media") / os.environ.get("USER", "")))
    out.append(("Radice", Path("/")))
    return out


def _drives() -> list:
    """La radice e i dischi collegati (montati in /run/media/<utente>)."""
    media = Path("/run/media") / os.environ.get("USER", "")
    try:
        extra = sorted(p for p in media.iterdir() if p.is_dir()) if media.is_dir() else []
    except OSError:
        extra = []
    return [Path("/"), *extra]


_LAST_DIR: dict = {}         # ultima cartella usata per tipo di file (così si riparte da lì, es. X:\\Giochi)


def _patterns(flt: str) -> list:
    """Da «Immagini (*.png *.jpg)» a ['png', 'jpg'] (vuoto: tutti i file)."""
    exts = re.findall(r"\*\.([A-Za-z0-9]+)", flt or "")
    return [e.lower() for e in exts]


class FilePicker(Prompt):
    """Esplora le cartelle col controller: A apre una cartella (o sceglie il file), B torna su, LB/RB cambiano
    unità. Con più file (mode "files"): X aggiunge il file alla scelta e si resta qui, A lo aggiunge e finisce."""

    def __init__(self, parent, k: float):
        super().__init__(parent, k)
        self.title = self.label(26, bold=True)
        self.path = self.label(16, muted=True)
        self.list = RowList(k)
        self.list.pad_hints = True
        self.list.setMinimumSize(int(900 * k), int(520 * k))
        self.list.clicked.connect(lambda i, f: self._run(self.list.rows[i]))
        self.hint = self.label(16, muted=True)
        for w in (self.title, self.path, self.list, self.hint):
            self.body.addWidget(w)
        from qsettings import PadHints
        self.pad_hints = PadHints(k, ())           # col controller: i comandi in una riga sotto la finestra
        self.below.addWidget(self.pad_hints)
        self._cur: Path | None = None
        self._history: list = []            # cartelle da cui si è arrivati (B ci torna; vuota: B annulla)
        self._done = None
        self._mode = "dir"
        self._exts: list = []
        self._picked: list = []             # più file: quelli già aggiunti con X

    def start(self, title: str, start: str, mode: str, flt: str, done):
        self.title.setText(title)
        self._mode, self._exts, self._done = mode, _patterns(flt), done
        self._picked = []
        self._key = flt or mode
        if not start and _LAST_DIR.get(self._key):
            start = _LAST_DIR[self._key]
        p = Path(start) if start else None
        if p is not None and p.is_file():
            p = p.parent
        self._history = []
        self._load(p if p is not None and p.is_dir() else None)
        self.open()

    def _go(self, path: Path | None):
        """Entra in una cartella (B poi torna qui)."""
        self._history.append(self._cur)
        self._load(path)

    def _load(self, path: Path | None, select: str = ""):
        self._cur = path
        rows = []
        if path is None:
            self.path.setText("Posti")
            for name, p in _places():
                rows.append(Row("action", name, str(p), icon="folder", run=lambda p=p: self._go(p)))
        else:
            self.path.setText(str(path))
            if self._mode == "dir":
                rows.append(Row("action", "Usa questa cartella", path.name or str(path), icon="check",
                                run=lambda p=path: self._finish(str(p))))
            rows.append(Row("action", "Cartella superiore", str(path.parent) if path.parent != path else "Posti",
                            icon="back", run=lambda p=path: self._go(None if p.parent == p else p.parent)))
            dirs, files = [], []
            try:
                for entry in os.scandir(path):
                    name = entry.name
                    if name.startswith((".", "$")) or name in ("System Volume Information", "desktop.ini"):
                        continue
                    try:
                        if entry.is_dir():
                            dirs.append(name)
                        elif self._mode in ("file", "files") and (not self._exts or
                                                       name.rsplit(".", 1)[-1].lower() in self._exts):
                            files.append(name)
                    except OSError:
                        continue
                    if len(dirs) + len(files) > 3000:
                        break
            except OSError as e:
                rows.append(Row("info", "Cartella non leggibile", str(e)))
            for name in sorted(dirs, key=str.lower):
                rows.append(Row("action", name, icon="folder", run=lambda p=path / name: self._go(p)))
            for name in sorted(files, key=str.lower):
                fp = str(path / name)
                rows.append(Row("action", name, icon="image" if self._exts and set(self._exts) & {"png", "jpg", "jpeg", "webp"}
                                else "play", value="✓ aggiunto" if fp in self._picked else "",
                                run=lambda p=fp: self._finish(p)))
                rows[-1].file = fp
            if not dirs and not files:
                rows.append(Row("info", "Cartella vuota" if self._mode == "dir" else "Nessun file adatto qui"))
        idx = next((i for i, r in enumerate(rows) if select and r.title == select), 0)
        self.list.set_rows(rows, idx)
        self._update_hint()
        try:
            self.list.enter(1)
        except AttributeError:
            pass

    def _update_hint(self):
        pad = [("A", "Apri")]
        if self._mode == "files":
            pad.append(("X", "Aggiungi e resta qui"))
        pad += [("LB", "Unità precedente"), ("RB", "Unità successiva")]
        if self._history:
            pad.append(("B", "Indietro"))
        else:
            pad.append(("B", i18n.trf("Fine ({} aggiunti)", len(self._picked)) if self._picked else "Annulla"))
        self.pad_hints.hints = tuple(pad)
        self.pad_hints.setVisible(not icons.KEYBOARD)
        self.hint.setVisible(bool(icons.KEYBOARD))
        self.pad_hints.updateGeometry()
        self.pad_hints.update()
        parts = ["A apre"]
        if self._mode == "files":
            parts.append("X aggiunge e resta qui")
        parts.append("LB RB cambiano unità")
        if self._history:
            parts.append("B torna alla cartella di prima")
        else:
            parts.append(f"B finisce ({len(self._picked)} aggiunti)" if self._picked else "B annulla")
        self.hint.setText(icons.keys_text("  ·  ".join(parts)))

    def _drive_step(self, step: int):
        """LB/RB: unità precedente/successiva (da «Posti» la prima o l'ultima)."""
        drives = _drives()
        if not drives:
            return
        cur = self._cur.anchor.upper() if self._cur is not None else ""
        names = [d.anchor.upper() for d in drives]
        if cur in names:
            i = (names.index(cur) + step) % len(drives)
        else:
            i = 0 if step > 0 else len(drives) - 1
        sounds.play("move")
        self._go(drives[i])

    def _toggle_pick(self):
        """X (più file): aggiunge il file selezionato alla scelta, o lo toglie; si resta nella cartella."""
        row = self.list.row()
        fp = getattr(row, "file", "") if row is not None else ""
        if self._mode != "files" or not fp:
            sounds.play("blocked")
            return
        if fp in self._picked:
            self._picked.remove(fp)
            row.value = ""
            sounds.play("back")
        else:
            self._picked.append(fp)
            row.value = "✓ aggiunto"
            sounds.play("toggle")
        self.list.update()
        self._update_hint()

    def _back(self):
        """B: la cartella da cui si era arrivati; all'inizio annulla (o finisce, con dei file già aggiunti)."""
        if not self._history:
            self._finish("")
            return
        cur = self._cur
        self._load(self._history.pop(), select=(cur.name or str(cur)) if cur is not None else "")

    def _run(self, row):
        if row.run:
            sounds.play("enter")
            row.run()

    def _finish(self, path: str):
        if self._cur is not None and (path or self._picked):
            _LAST_DIR[self._key] = str(Path(path).parent if path else self._cur)
        if self._mode == "files":                  # più file: quelli aggiunti con X più quello scelto con A
            picked = list(self._picked)
            if path and path not in picked:
                picked.append(path)
            path = picked
        cb, self._done = self._done, None
        self.close_prompt()
        self.deleteLater()
        if cb is not None:
            cb(path)

    def keyPressEvent(self, e):
        key = e.key()
        if key == Qt.Key_Up:
            self.list.move(-1)
        elif key == Qt.Key_Down:
            self.list.move(1)
        elif key in (Qt.Key_PageUp, Qt.Key_PageDown):         # LB / RB: unità precedente / successiva
            self._drive_step(-1 if key == Qt.Key_PageUp else 1)
        elif key == Qt.Key_MediaTogglePlayPause or (key == Qt.Key_Space and self._mode == "files"):
            self._toggle_pick()
        elif key in (Qt.Key_Return, Qt.Key_Enter) and self.list.row() is not None:
            self._run(self.list.row())
        elif key in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self._back()
        e.accept()


def _pick(title: str, start: str, mode: str, flt: str, parent) -> str:
    win = parent.window() if parent is not None else host_window()
    if win is None:
        return ""
    loop = QEventLoop()
    result = [""]

    def done(p):
        result[0] = p
        loop.quit()
    fp = FilePicker(win, _k(win))
    fp.start(title, start, mode, flt, done)
    fp.destroyed.connect(loop.quit)
    loop.exec()
    return result[0]


def pick_folder(title: str, start: str = "", parent=None) -> str:
    """Cartella scelta (stringa vuota se si annulla)."""
    return _pick(title, start, "dir", "", parent)


def pick_files(title: str, start: str = "", flt: str = "", parent=None) -> list:
    """Più file: X li aggiunge restando nella cartella, A aggiunge quello selezionato e finisce, B finisce
    (o annulla se non se n'è aggiunto nessuno). Lista vuota se si annulla."""
    res = _pick(title, start, "files", flt, parent)
    return res if isinstance(res, list) else ([res] if res else [])


def pick_file(title: str, start: str = "", flt: str = "", parent=None) -> str:
    """File scelto (stringa vuota se si annulla). flt come quello di Qt: «Immagini (*.png *.jpg)»."""
    return _pick(title, start, "file", flt, parent)
