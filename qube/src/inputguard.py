"""Il controller è di Qube: Steam non deve prenderne gli input fuori dai giochi.

- Steam: in config/config.vdf (InstallConfigStore › Software › Valve › Steam)
  SteamController_XBoxSupport = "0" ("Steam Input per i controller Xbox" disattivato: niente mouse/tastiera
  emulati dal controller fuori dai giochi) e ogni opzione "Guide button focuses Steam" a "0".
  Steam legge il file all'avvio e lo riscrive all'uscita: la modifica si fa a Steam chiuso, una volta sola.
- Steam Input per gioco: alcuni giochi (es. vari giochi Source) lo forzano anche con l'opzione generale
  spenta; allora Steam aggiunge un suo controller virtuale e il gioco riceve ogni input due volte.
  Per i giochi Steam della libreria di Qube si imposta "Steam Input: disattivato" (userdata/<account>/
  config/localconfig.vdf › apps › <appid> › UseSteamControllerConfig = "0"), con la stessa regola.
I valori originali vengono salvati nelle impostazioni e ripristinati se l'opzione viene disattivata.
"""
import shutil
from pathlib import Path

import log
import steam
from steamaccounts import close_steam, steam_running, vdf_dump, vdf_parse

XBOX_KEY = "SteamController_XBoxSupport"

enabled = True          # impostato dal Controller all'avvio e quando cambiano le impostazioni
_restarted = False      # Steam riavviato una volta in questa sessione: mai di più (niente riavvii a ripetizione)
_settings = None        # Settings: per ricordare i valori originali
steam_appids: set = set()   # giochi Steam della libreria di Qube (impostati dal Controller)
STEAM_INPUT_KEY = "UseSteamControllerConfig"


def configure(settings) -> None:
    global enabled, _settings
    enabled = bool(settings.controller_exclusive)
    _settings = settings


def apply_gamebar() -> None:
    """Compatibilità: su Qube OS non c'è nessuna barra di gioco di sistema da disattivare."""


# --------------------------------------------------------------------------- Steam

def _config_path() -> Path | None:
    root = steam.steam_root()
    p = root / "config" / "config.vdf" if root else None
    return p if p and p.is_file() else None


def _steam_node(data: dict) -> dict | None:
    """Sezione InstallConfigStore › Software › Valve › Steam (nomi senza distinzione di maiuscole)."""
    node = data
    for name in ("InstallConfigStore", "Software", "Valve", "Steam"):
        if not isinstance(node, dict):
            return None
        key = next((k for k in node if k.lower() == name.lower()), None)
        if key is None:
            return None
        node = node[key]
    return node if isinstance(node, dict) else None


def _guide_keys(node: dict) -> list[str]:
    return [k for k, v in node.items() if isinstance(v, str) and "guide" in k.lower() and "focus" in k.lower()]


def _desired(node: dict) -> dict[str, str]:
    """Valori che il file deve avere con l'opzione attuale."""
    if enabled:
        want = {XBOX_KEY: "0"}
        want.update({k: "0" for k in _guide_keys(node)})
        return want
    return dict(_settings.steam_prev) if _settings and _settings.steam_prev else {}


# --------------------------------------------------------------------------- Steam Input per gioco

def _localconfigs() -> list[Path]:
    root = steam.steam_root()
    if not root:
        return []
    return sorted(p for p in (root / "userdata").glob("*/config/localconfig.vdf") if p.is_file())


def _child(node, name: str):
    if not isinstance(node, dict):
        return None
    key = next((k for k in node if k.lower() == name.lower()), None)
    return node[key] if key is not None else None


def _apps_node(data: dict) -> dict | None:
    node = data
    for name in ("UserLocalConfigStore", "apps"):
        if not isinstance(node, dict):
            return None
        key = next((k for k in node if k.lower() == name.lower()), None)
        if key is None:
            if name == "apps":
                node[name] = {}
                return node[name]
            return None
        node = node[key]
    return node if isinstance(node, dict) else None


def _input_changes(path: Path, data: dict) -> dict:
    """{appid: valore voluto} per un localconfig.vdf ("" = togliere la chiave)."""
    apps = _apps_node(data)
    if apps is None:
        return {}
    account = path.parent.parent.name
    out = {}
    prev = _settings.steam_input_prev if _settings is not None else {}
    if enabled:
        for appid in steam_appids:
            app = apps.get(appid) if isinstance(apps.get(appid), dict) else {}
            if app.get(STEAM_INPUT_KEY) != "0":
                out[appid] = "0"
    else:
        for key, value in prev.items():
            acc, _, appid = key.partition("/")
            if acc != account:
                continue
            app = apps.get(appid) if isinstance(apps.get(appid), dict) else {}
            if app.get(STEAM_INPUT_KEY, "") != value:
                out[appid] = value
    return out


def _add_apps_block(raw: bytes) -> bytes | None:
    """Aggiunge un blocco "apps" vuoto prima della "}" finale di UserLocalConfigStore (None se non si può)."""
    head = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    if not head.lower().startswith(b'"userlocalconfigstore"'):
        return None
    close = raw.rstrip().rfind(b"}")
    if close <= 0:
        return None
    nl = b"\r\n" if b"\r\n" in raw[:4096] else b"\n"
    s, e, block = _insert_lines_before(raw, close, b'\t"apps"' + nl + b"\t{" + nl + b"\t}" + nl, nl)
    return raw[:s] + block + raw[e:]


def _remember_failure(path: Path) -> None:
    """Un file che non si riesce a modificare non deve far riavviare Steam a ogni avvio di Qube:
    lo si salta finché Steam non lo riscrive (cambia la data di modifica)."""
    if _settings is None:
        return
    try:
        _settings.steam_input_skip[str(path)] = path.stat().st_mtime_ns
    except OSError:
        pass


def _skipped(path: Path) -> bool:
    if _settings is None:
        return False
    want = _settings.steam_input_skip.get(str(path))
    if want is None:
        return False
    try:
        return path.stat().st_mtime_ns == want
    except OSError:
        return False


def _input_needs_patch() -> bool:
    for path in _localconfigs():
        if _skipped(path):
            continue
        try:
            data = vdf_parse(path.read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            continue
        if _input_changes(path, data):
            return True
    return False


_BTOKEN = None


def _vdf_blocks(raw: bytes):
    """Posizioni nel file (byte) del blocco UserLocalConfigStore › apps e dei blocchi dei singoli giochi.
    Restituisce (apri_apps, chiudi_apps, {appid: (apri, chiudi, (inizio_valore, fine_valore) | None)})."""
    import re
    global _BTOKEN
    if _BTOKEN is None:
        _BTOKEN = re.compile(rb'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*')
    path: list = []            # chiavi aperte
    pending = None             # ultima stringa letta come chiave
    key_tok = None
    apps_open = apps_close = None
    games: dict = {}
    open_pos: list = []
    for m in _BTOKEN.finditer(raw):
        if m.group(1) is not None:
            if pending is None:
                pending, key_tok = m.group(1), m
            else:                                          # coppia chiave-valore
                if len(path) == 3 and path[0].lower() == b"userlocalconfigstore" and path[1].lower() == b"apps" \
                        and pending.lower() == STEAM_INPUT_KEY.lower().encode():
                    appid = path[2].decode("utf-8", "ignore")
                    if appid in games:
                        games[appid][2] = (m.start(1), m.end(1), key_tok.start(), m.end())
                pending = None
        elif m.group(2) == b"{":
            path.append(pending or b"")
            open_pos.append(m.end())
            if len(path) == 3 and path[0].lower() == b"userlocalconfigstore" and path[1].lower() == b"apps":
                games.setdefault(path[2].decode("utf-8", "ignore"),
                                 [m.end(), None, None, key_tok.start() if pending is not None else m.start()])
            pending = None
        elif m.group(2) == b"}":
            if not path:
                return None
            if len(path) == 3 and path[0].lower() == b"userlocalconfigstore" and path[1].lower() == b"apps":
                g = games.get(path[2].decode("utf-8", "ignore"))
                if g is not None and g[1] is None:
                    g[1] = m.start()
            if len(path) == 2 and path[0].lower() == b"userlocalconfigstore" and path[1].lower() == b"apps":
                apps_open, apps_close = open_pos[-1], m.start()
            path.pop()
            open_pos.pop()
            pending = None
    if path:
        return None                                        # parentesi non bilanciate: file da non toccare
    return apps_open, apps_close, games


def _remove_pair(raw: bytes, g, ls: int, le: int, nl: bytes):
    """Toglie la coppia chiave-valore; se il blocco del gioco resta vuoto (l'aveva creato Qube) toglie
    anche il blocco. Se la coppia ha una riga tutta sua si toglie la riga, altrimenti solo la coppia."""
    open_end, close = g[0], g[1]
    if raw[open_end:ls].strip() == b"" and raw[le:close].strip() == b"":
        start = raw.rfind(b"\n", 0, g[3]) + 1
        if raw[start:g[3]].strip() != b"":
            start = g[3]
        end = raw.find(b"\n", close)
        end = len(raw) if end < 0 else end + 1
        if raw[close + 1:end].strip() != b"":
            end = close + 1
        return start, end, b""
    line_s = raw.rfind(b"\n", 0, ls) + 1
    line_e = raw.find(b"\n", le)
    line_e = len(raw) if line_e < 0 else line_e + 1
    if raw[line_s:ls].strip() == b"" and raw[le:line_e].strip() == b"":
        return line_s, line_e, b""
    s = ls
    while s > 0 and raw[s - 1:s] in (b" ", b"\t"):
        s -= 1
    return s, le, b""


def _insert_lines_before(raw: bytes, close: int, block: bytes, nl: bytes):
    """Inserisce righe intere prima della "}" in `close` (o, se la "}" non è a inizio riga, subito prima)."""
    line_s = raw.rfind(b"\n", 0, close) + 1
    if raw[line_s:close].strip() == b"":
        return line_s, line_s, block
    return close, close, nl + block


def _insert_before_close(raw: bytes, close: int, kv: bytes, nl: bytes):
    """Nuova coppia chiave-valore in fondo a un blocco, con lo stesso rientro delle altre righe."""
    line_s = raw.rfind(b"\n", 0, close) + 1
    if raw[line_s:close].strip() == b"":
        return line_s, line_s, _indent_before(raw, close) + b"\t" + kv + nl
    return close, close, b" " + kv + b" "


def _indent_before(raw: bytes, pos: int) -> bytes:
    """Rientro della riga che contiene `pos` (le tabulazioni all'inizio della riga)."""
    start = raw.rfind(b"\n", 0, pos) + 1
    i = start
    while i < len(raw) and raw[i:i + 1] in (b"\t", b" "):
        i += 1
    return raw[start:i]


def patch_steam_input() -> None:
    """Steam Input per i giochi della libreria (disattivato, o ripristinato). Da chiamare SOLO a Steam chiuso.
    Il file non viene riscritto: si cambiano solo le righe di UseSteamControllerConfig (il resto resta
    identico byte per byte, anche con chiavi doppie o caratteri insoliti)."""
    for path in _localconfigs():
        if _skipped(path):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        data = vdf_parse(raw.decode("utf-8", errors="ignore"))
        changes = _input_changes(path, data)
        if not changes:
            continue
        found = _vdf_blocks(raw)
        if found is not None and found[0] is None:
            # nessun blocco "apps" (account che non ha mai cambiato Steam Input): lo si crea vuoto in fondo
            # a UserLocalConfigStore, poi si procede come al solito
            raw2 = _add_apps_block(raw)
            if raw2 is not None:
                raw, found = raw2, _vdf_blocks(raw2)
        if found is None or found[0] is None:
            log.warning("Steam Input per gioco: %s non modificato (struttura inattesa)", path)
            _remember_failure(path)
            continue
        apps_open, apps_close, games = found
        account = path.parent.parent.name
        apps = _apps_node(data) or {}
        edits = []                                         # (inizio, fine, nuovi byte)
        new_blocks = []
        nl = b"\r\n" if b"\r\n" in raw[:4096] else b"\n"
        for appid, value in changes.items():
            key = f"{account}/{appid}"
            app = apps.get(appid) if isinstance(apps.get(appid), dict) else {}
            if enabled and _settings is not None:
                _settings.steam_input_prev.setdefault(key, app.get(STEAM_INPUT_KEY, ""))
            g = games.get(appid)
            k = STEAM_INPUT_KEY.encode()
            if g is not None and g[2] is not None:         # riga già presente: cambia il valore o la toglie
                vs, ve, ls, le = g[2]
                if value:
                    edits.append((vs, ve, value.encode()))
                else:
                    edits.append(_remove_pair(raw, g, ls, le, nl))
            elif g is not None and value:                  # gioco presente: nuova riga in fondo al blocco
                edits.append(_insert_before_close(raw, g[1], b'"' + k + b'"\t\t"' + value.encode() + b'"', nl))
            elif value:                                    # gioco mai aperto: nuovo blocco
                new_blocks.append((appid.encode(), b'"' + k + b'"\t\t"' + value.encode() + b'"'))
            if not enabled and _settings is not None:
                _settings.steam_input_prev.pop(key, None)
        for appid_b, kv in new_blocks:
            ind = _indent_before(raw, apps_close) if raw[raw.rfind(b"\n", 0, apps_close) + 1:apps_close].strip() == b"" \
                else b""
            block = (ind + b"\t" + b'"' + appid_b + b'"' + nl + ind + b"\t{" + nl + ind + b"\t\t" + kv + nl
                     + ind + b"\t}" + nl)
            edits.append(_insert_lines_before(raw, apps_close, block, nl))
        out = raw
        for s, e, b in sorted(edits, key=lambda x: -x[0]):
            out = out[:s] + b + out[e:]
        # controllo: il risultato deve rileggersi con i valori voluti
        check = _apps_node(vdf_parse(out.decode("utf-8", errors="ignore"))) or {}
        if any((check.get(a, {}) or {}).get(STEAM_INPUT_KEY, "") != v for a, v in changes.items()
               if isinstance(check.get(a, {}), dict)):
            log.warning("Steam Input per gioco: %s non modificato (verifica non riuscita)", path)
            _remember_failure(path)
            continue
        backup = path.with_name("localconfig.vdf.qube-backup")
        if not backup.exists():
            shutil.copy2(path, backup)
        tmp = path.with_suffix(".qube-tmp")
        tmp.write_bytes(out)
        tmp.replace(path)
        log.info("Steam Input per gioco (%s): %s", account, changes)


def steam_needs_patch() -> bool:
    if _input_needs_patch():
        return True
    path = _config_path()
    if path is None:
        return False
    node = _steam_node(vdf_parse(path.read_text(encoding="utf-8", errors="ignore")))
    if node is None:
        return False
    return any(node.get(k) != v for k, v in _desired(node).items())


def patch_steam_config() -> None:
    """Scrive le opzioni in config.vdf. Da chiamare SOLO a Steam chiuso."""
    path = _config_path()
    if path is None:
        return
    data = vdf_parse(path.read_text(encoding="utf-8", errors="ignore"))
    node = _steam_node(data)
    if node is None:
        log.warning("Steam: sezione delle impostazioni non trovata in config.vdf")
        return
    want = _desired(node)
    changes = {k: v for k, v in want.items() if node.get(k) != v}
    if not changes:
        return
    if enabled and _settings is not None:
        for k in changes:                                    # ricorda gli originali una volta sola
            _settings.steam_prev.setdefault(k, node.get(k, "1"))
    backup = path.with_name("config.vdf.qube-backup")
    if not backup.exists():
        shutil.copy2(path, backup)
    node.update(changes)
    tmp = path.with_suffix(".qube-tmp")
    tmp.write_text(vdf_dump(data), encoding="utf-8")
    tmp.replace(path)
    if not enabled and _settings is not None:
        _settings.steam_prev = {}
    log.info("Steam: config.vdf aggiornato %s (chiavi guida trovate: %s)", changes, _guide_keys(node) or "nessuna")


def apply_steam(progress=lambda msg: None, allow_restart: bool = True) -> None:
    """Applica le opzioni a Steam: subito se è chiuso; se è aperto lo riavvia (solo se allow_restart
    e nessun gioco Steam è aperto). Gira in un thread."""
    try:
        if not steam_needs_patch():
            return
        if not steam_running():
            patch_steam_config()
            patch_steam_input()
            return
        global _restarted
        if not allow_restart or _restarted:
            log.info("Steam: opzioni del controller da applicare al prossimo riavvio di Steam")
            return
        _restarted = True
        progress("Riavvio di Steam per liberare il controller…")
        close_steam(progress)
        patch_steam_config()
        patch_steam_input()
        from steamaccounts import run_steam
        run_steam("-silent")
    except Exception as e:                       # mai bloccare Qube per questo
        log.warning("Steam: impossibile applicare le opzioni del controller: %s", e)
