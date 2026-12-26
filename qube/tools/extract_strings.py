"""Estrae i testi dell'interfaccia (in italiano) dai sorgenti di Qube.

    python tools/extract_strings.py            -> elenco dei testi in tools/strings.txt
    python tools/extract_strings.py --missing  -> solo quelli senza traduzione in assets/lang/en.json

Si prendono le stringhe costanti e i modelli delle f-string ({} al posto delle parti variabili); si saltano
messaggi del log, chiavi, percorsi, indirizzi, fogli di stile e simili.
"""
from __future__ import annotations

import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
LANG = ROOT / "assets" / "lang"
OUT = ROOT / "tools" / "strings.txt"

SKIP_FILES = {"i18n.py", "vlc.py"}
SKIP_CALLS = {"debug", "info", "warning", "error", "exception", "critical", "getLogger", "startswith", "endswith",
              "get", "pop", "setdefault", "setObjectName", "setProperty", "property", "environ", "getenv", "join",
              "split", "rsplit", "replace", "strip", "lstrip", "rstrip", "encode", "decode", "open", "glob", "rglob",
              "Path", "joinpath", "with_suffix", "sub", "search", "match", "findall", "fullmatch", "compile",
              "finditer", "strftime", "strptime", "QColor", "icon", "pixmap", "font_px",
              "setStyleSheet", "_run", "Popen", "check_output", "call", "QUrl", "fromLocalFile", "hasattr",
              "getattr", "setattr", "isinstance", "QKeySequence", "QShortcut", "load", "dumps", "loads", "play",
              "index", "count", "find", "rfind", "format", "update_settings", "_toggle_key",
              "QFont", "setFamily", "fromString", "toString", "QLocale", "QTime", "QDate", "QDateTime",
              "RegOpenKeyEx", "QueryValueEx", "OpenKey", "QSettings", "struct", "pack", "unpack", "Signal",
              "QFileInfo", "QImage", "QPixmap", "QIcon", "save", "scaled", "setText_", "lower", "upper"}
STYLE_HINT = re.compile(r"[{};]\s*$|^\s*[#.]?[A-Za-z]+\s*\{|:\s*(?:hover|pressed|disabled)|rgba?\(|px;|^#[0-9a-fA-F]{3,8}$")
ITALIAN_HINT = re.compile(r"[àèéìòùÀÈÉÌÒÙ«»…·]|\b(il|lo|la|gli|le|un|una|di|da|del|della|dei|delle|che|non|per|con|su|"
                          r"nel|nella|alla|al|ai|è|sono|giochi|gioco|musica|impostazioni|apri|chiudi|nessun|nessuna|"
                          r"tutti|tutte|ancora|qui|scegli|attivo|spento|acceso|avvia|riprendi|esci|indietro|"
                          r"cerca|aggiungi|elimina|rimuovi|salva|annulla|ok|sì|no|oggi|ieri|ore|minuti|secondi|"
                          r"brano|brani|album|artista|artisti|cartella|file|schermo|audio|rete|controller|tasto|"
                          r"tasti|pagina|voce|voci|volume|prestazioni|meteo|disco|video|app|sistema|giorno)\b", re.I)


def looks_ui(s: str) -> bool:
    t = s.strip()
    if len(t) < 2 or not re.search(r"[A-Za-zÀ-ÿ]", t):
        return False
    if " " not in t and ("\\" in t or re.fullmatch(r"[A-Z][a-z0-9]+(?:[A-Z][A-Za-z0-9]*)+|[A-Za-z]+\d+", t)):
        return False                                    # chiavi del registro, NomiInCamelCase, Data1
    if re.fullmatch(r"[a-z0-9_.\-:/\\]+", t):          # chiavi, nomi di file, identificatori
        return False
    if re.match(r"^(https?|file|steam|com\.epicgames|uplay|origin2?|goggalaxy|riotclient|mailto)://", t) or "://" in t:
        return False
    if re.match(r"^[A-Za-z]:\\\\|^/|^\\\\|%[A-Z]+%", t):
        return False
    if STYLE_HINT.search(t) and "{" in t:
        return False
    if re.fullmatch(r"[A-Z_][A-Z0-9_]+", t):              # COSTANTI
        return False
    if re.match(r"^Q[A-Z]\w+(#|\[|$)|^OrderedDict\[|^PySide6|^HTTP/|^[A-Z][a-z]+(-[A-Z][a-z]+)+$", t):
        return False                                    # classi di Qt, tipi, intestazioni HTTP
    if re.fullmatch(r"[\w.]+\.(exe|json|dll|png|jpg|svg|ico|txt|log|cfg|ini|py|bat|lnk|ttf|wav|mp3|flac|zip)", t, re.I):
        return False
    if " " in t and re.search(r"[a-zà-ù]{2,}", t) and not re.search(r"[=;]|\$\w|\w\(|--\w", t):
        return True                                     # frasi (anche in minuscolo: "solo utilizzo")
    return bool(ITALIAN_HINT.search(t)) or t[:1].isupper()


def call_name(node) -> str:
    f = node.func
    if isinstance(f, ast.Attribute):
        return f.attr
    if isinstance(f, ast.Name):
        return f.id
    return ""


def template(node: ast.JoinedStr) -> str | None:
    parts = []
    for v in node.values:
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            parts.append(v.value.replace("{", "{{").replace("}", "}}"))
        elif isinstance(v, ast.FormattedValue):
            parts.append("{}")
        else:
            return None
    t = "".join(parts)
    fixed = re.sub(r"\{\}", "", t)
    return t if re.search(r"[A-Za-zÀ-ÿ]{2}", fixed) else None


class Collector(ast.NodeVisitor):
    def __init__(self):
        self.found: dict[str, str] = {}
        self.stack: list[ast.AST] = []

    def generic_visit(self, node):
        self.stack.append(node)
        super().generic_visit(node)
        self.stack.pop()

    def _skipped(self) -> bool:
        self.stack.append(None)
        try:
            return self._skipped_inner()
        finally:
            self.stack.pop()

    def _skipped_inner(self) -> bool:
        path = self.stack
        for i in range(len(path) - 2, -1, -1):
            anc, child = path[i], path[i + 1]
            # {…}.get(chiave): il dizionario sta nella funzione chiamata, non tra gli argomenti
            if isinstance(anc, ast.Call) and call_name(anc) in SKIP_CALLS and child is not anc.func:
                return True
            if isinstance(anc, ast.Subscript):
                return True
            if isinstance(anc, (ast.Compare,)):
                return True
            if isinstance(anc, ast.Expr) and isinstance(getattr(anc, "value", None), ast.Constant):
                return True                                 # docstring
            if isinstance(anc, (ast.FunctionDef, ast.ClassDef, ast.Module)):
                break
        return False

    def visit_Constant(self, node):
        self.stack.append(node)
        skipped = self._skipped_inner()
        self.stack.pop()
        if isinstance(node.value, str) and looks_ui(node.value) and not skipped:
            self.found.setdefault(node.value.strip(), "")     # spazi e a capo ai lati li rimette i18n
        self.generic_visit(node)

    def visit_JoinedStr(self, node):
        if not self._skipped():
            t = template(node)
            if t is not None and looks_ui(re.sub(r"\{\}", "x", t)):
                self.found.setdefault(t.strip(), "f")
        # le parti costanti delle f-string non sono testi a sé
        self.stack.append(node)
        for v in node.values:
            if isinstance(v, ast.FormattedValue):
                self.visit(v)
        self.stack.pop()

    def visit_Dict(self, node):
        # le chiavi dei dizionari sono identificatori: si guardano solo i valori
        self.stack.append(node)
        for v in node.values:
            self.visit(v)
        self.stack.pop()


def extract() -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted(SRC.glob("*.py")):
        if f.name in SKIP_FILES:
            continue
        tree = ast.parse(f.read_text(encoding="utf-8"), filename=str(f))
        c = Collector()
        c.visit(tree)
        for k, v in c.found.items():
            out.setdefault(k, v)
    return out


def main():
    found = extract()
    if "--missing" in sys.argv:
        have = json.loads((LANG / "en.json").read_text(encoding="utf-8")) if (LANG / "en.json").exists() else {}
        found = {k: v for k, v in found.items() if k not in have}
    lines = [json.dumps(k, ensure_ascii=False) for k in found]
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(len(found), "testi")


if __name__ == "__main__":
    main()
