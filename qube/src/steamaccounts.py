"""Account Steam per gioco: prima dell'avvio Qube passa da solo all'account scelto, senza schermate di login.

Funziona come i comuni "account switcher": chiude Steam, imposta l'accesso automatico all'account
(~/.steam/registry.vdf: AutoLoginUser; config/loginusers.vdf: MostRecent/AllowAutoLogin) e lo riapre.
Serve che su questo PC si sia già entrati almeno una volta con quell'account spuntando «Ricordami»:
Steam conserva il token di accesso e non chiede la password.
"""
import re
import time
from dataclasses import dataclass
from pathlib import Path

import log
import steam

STEAMID64_BASE = 76561197960265728


@dataclass
class SteamAccount:
    steamid64: str
    account: str          # nome di accesso (AccountName)
    persona: str          # nome visibile (PersonaName)
    remember: bool        # «Ricordami» attivo: si può accedere senza password
    most_recent: bool

    @property
    def id32(self) -> int:
        return int(self.steamid64) - STEAMID64_BASE

    @property
    def label(self) -> str:
        return f"{self.persona} ({self.account})" if self.persona and self.persona != self.account else self.account


# --------------------------------------------------------------------------- VDF (formato di testo di Steam)

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|//[^\n]*')


def vdf_parse(text: str) -> dict:
    """Converte un file VDF in dizionari annidati (le stringhe restano come nel file, escape compresi)."""
    root: dict = {}
    stack = [root]
    key = None
    for m in _TOKEN.finditer(text):
        s, brace = m.group(1), m.group(2)
        if s is None and brace is None:
            continue                     # commento
        if brace == "{":
            new: dict = {}
            stack[-1][key] = new
            stack.append(new)
            key = None
        elif brace == "}":
            stack.pop()
            key = None
        elif key is None:
            key = s
        else:
            stack[-1][key] = s
            key = None
    return root


def vdf_dump(d: dict, indent: int = 0) -> str:
    out = []
    tabs = "\t" * indent
    for k, v in d.items():
        if isinstance(v, dict):
            out.append(f'{tabs}"{k}"\n{tabs}{{\n{vdf_dump(v, indent + 1)}{tabs}}}\n')
        else:
            out.append(f'{tabs}"{k}"\t\t"{v}"\n')
    return "".join(out)


# --------------------------------------------------------------------------- lettura

def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\\\", "\\")


def _loginusers_path() -> Path | None:
    root = steam.steam_root()
    return root / "config" / "loginusers.vdf" if root else None


def accounts() -> list[SteamAccount]:
    """Account Steam che hanno effettuato l'accesso su questo PC."""
    path = _loginusers_path()
    if not path or not path.is_file():
        return []
    users = vdf_parse(path.read_text(encoding="utf-8", errors="ignore")).get("users", {})
    out = []
    for sid, u in users.items():
        if not isinstance(u, dict) or not sid.isdigit():
            continue
        out.append(SteamAccount(sid, _unescape(u.get("AccountName", "")), _unescape(u.get("PersonaName", "")),
                                u.get("RememberPassword", "0") == "1", u.get("MostRecent", "0") == "1"))
    return sorted(out, key=lambda a: a.label.casefold())


def find(account_name: str) -> SteamAccount | None:
    return next((a for a in accounts() if a.account.casefold() == account_name.casefold()), None)


def _reg_node(data: dict, path: str, create: bool = False):
    node = data.setdefault("Registry", {}) if create else data.get("Registry", {})
    for part in ["HKCU"] + path.split("\\"):
        if not isinstance(node, dict):
            return None
        nxt = next((k for k in node if k.casefold() == part.casefold()), None)
        if nxt is None:
            if not create:
                return None
            node[part] = {}
            nxt = part
        node = node[nxt]
    return node if isinstance(node, dict) else None


def _reg(path: str, name: str):
    """Un valore del «registro» di Steam per Linux (~/.steam/registry.vdf), es. Software\\Valve\\Steam."""
    p = steam.registry_path()
    if p is None:
        return None
    try:
        node = _reg_node(vdf_parse(p.read_text(encoding="utf-8", errors="ignore")), path)
    except OSError:
        return None
    if not node:
        return None
    return next((v for k, v in node.items() if k.casefold() == name.casefold()), None)


def _set_reg(path: str, values: dict) -> None:
    p = steam.registry_path()
    if p is None:
        p = Path.home() / ".steam" / "registry.vdf"
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {}
    else:
        data = vdf_parse(p.read_text(encoding="utf-8", errors="ignore"))
    node = _reg_node(data, path, create=True)
    for k, v in values.items():
        node[k] = str(v)
    tmp = p.with_suffix(".qube-tmp")
    tmp.write_text(vdf_dump(data), encoding="utf-8")
    tmp.replace(p)


def steam_command() -> list[str] | None:
    """Il comando che avvia Steam: nativo (steam) o Flatpak. None se Steam non è installato."""
    import shutil
    if steam.is_flatpak() or (shutil.which("steam") is None and shutil.which("flatpak")):
        import linuxsys
        return ["flatpak", "run", steam.FLATPAK_ID] if linuxsys.flatpak_installed(steam.FLATPAK_ID) else None
    exe = shutil.which("steam")
    return [exe] if exe else None


def steam_exe() -> Path | None:
    """Compatibilità: il primo elemento del comando di Steam."""
    cmd = steam_command()
    return Path(cmd[0]) if cmd else None


# --------------------------------------------------------------------------- processi

STEAM_PROCESSES = {"steam", "steamwebhelper", "steam-runtime-l", "steam.sh"}


def _processes() -> list[tuple[int, str]]:
    import linuxsys
    return linuxsys.processes()


def steam_pids(names=("steam", "steamwebhelper")) -> list[int]:
    names = {n.lower() for n in names}
    return [pid for pid, exe in _processes() if exe.lower() in names]


def steam_running() -> bool:
    return bool(steam_pids(("steam",)))


def _steam_game_running() -> str:
    """Nome di un gioco Steam aperto (programma in steamapps/common), "" se nessuno."""
    import linuxsys
    for pid, exe in _processes():
        if exe.lower() in STEAM_PROCESSES:
            continue
        path = linuxsys.process_path(pid) + " " + " ".join(linuxsys.process_cmdline(pid)[:2])
        if "/steamapps/common/" in path:
            return exe
    return ""


def _terminate(pid: int) -> None:
    import linuxsys
    linuxsys.terminate(pid, force=True)


def active_user32() -> int:
    """SteamID32 dell'account con cui Steam ha fatto l'accesso (0 = nessuno o sconosciuto)."""
    return int(_reg(r"Software\Valve\Steam\ActiveProcess", "ActiveUser") or 0)


# --------------------------------------------------------------------------- cambio account

def _set_autologin(acc: SteamAccount) -> None:
    _set_reg(r"Software\Valve\Steam", {"AutoLoginUser": acc.account, "RememberPassword": "1"})
    patch_loginusers(_loginusers_path(), acc.steamid64)
    # verifica: rileggi quello che Steam troverà all'avvio
    check = _reg(r"Software\Valve\Steam", "AutoLoginUser")
    users = vdf_parse(_loginusers_path().read_text(encoding="utf-8", errors="ignore")).get("users", {})
    recent = [u.get("AccountName") for u in users.values() if isinstance(u, dict) and u.get("MostRecent") == "1"]
    log.info("Steam: AutoLoginUser=%r, MostRecent=%r", check, recent)


def patch_loginusers(path: Path, steamid64: str) -> None:
    """Rende `steamid64` l'account più recente con accesso automatico (gli altri restano salvati)."""
    data = vdf_parse(path.read_text(encoding="utf-8", errors="ignore"))
    for sid, u in data.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        target = sid == steamid64
        u["MostRecent"] = "1" if target else "0"
        if target:
            u["RememberPassword"] = "1"
            u["AllowAutoLogin"] = "1"
            u["WantsOfflineMode"] = "0"
            u["SkipOfflineModeWarning"] = "0"
            u["Timestamp"] = str(int(time.time()))
    tmp = path.with_suffix(".qube-tmp")
    tmp.write_text(vdf_dump(data), encoding="utf-8")
    tmp.replace(path)


def _wait(cond, timeout: float, step: float = 0.5) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return cond()


def run_steam(*args: str) -> bool:
    """Avvia Steam con gli argomenti (-silent, -applaunch <id>, -shutdown…)."""
    cmd = steam_command()
    if cmd is None:
        return False
    import spawn
    return spawn.run([*cmd, *args])


def close_steam(progress=lambda msg: None) -> None:
    """Chiude Steam del tutto (anche steamwebhelper), così non riscrive la configurazione dopo di noi."""
    if not steam_pids():
        return
    game = _steam_game_running()
    if game:
        raise RuntimeError(f"Per cambiare account bisogna chiudere Steam, ma è aperto un gioco Steam ({game}).\n"
                           "Chiudi il gioco e riprova.")
    log.info("Steam: chiusura (processi %s)", steam_pids())
    run_steam("-shutdown")
    if not _wait(lambda: not steam_pids(), 25):
        log.warning("Steam: non si è chiuso da solo, chiusura forzata di %s", steam_pids())
        progress("Chiusura forzata di Steam…")
        for pid in steam_pids():
            _terminate(pid)
        if not _wait(lambda: not steam_pids(), 10):
            raise RuntimeError("Non riesco a chiudere Steam per cambiare account.")
    time.sleep(1.0)       # Steam finisce di scrivere la configurazione
    log.info("Steam: chiuso")


def ensure_account(account_name: str, progress=lambda msg: None, start_steam: bool = True) -> bool:
    """Fa sì che Steam usi `account_name`. Restituisce True se ha dovuto cambiare account.
    Con start_steam=False Steam resta chiuso: lo riaprirà il comando di avvio del gioco."""
    acc = find(account_name)
    log.info("Account Steam richiesto: %r -> %s", account_name,
             f"{acc.label} id32={acc.id32} ricordami={acc.remember}" if acc else "NON TROVATO")
    if acc is None:
        raise RuntimeError(f"L'account Steam «{account_name}» non è tra quelli salvati su questo PC.\n"
                           "Accedi una volta a Steam con quell'account spuntando «Ricordami».")
    if not acc.remember:
        raise RuntimeError(f"Per l'account Steam «{acc.label}» non è attivo «Ricordami»: Steam chiederebbe "
                           "la password.\nAccedi una volta con quell'account spuntando «Ricordami».")
    running, active = steam_running(), active_user32()
    log.info("Steam: in esecuzione=%s, ActiveUser=%s, AutoLoginUser=%r", running, active,
             _reg(r"Software\Valve\Steam", "AutoLoginUser"))
    if running and active == acc.id32:
        log.info("Steam: account già attivo, nessun cambio")
        return False
    if steam_command() is None:
        raise RuntimeError("Steam non è installato.")

    progress(f"Cambio account Steam: {acc.persona or acc.account}…")
    close_steam(progress)
    try:
        import inputguard
        inputguard.patch_steam_config()       # Steam è chiuso: si applicano anche le opzioni del controller
    except Exception as e:
        log.warning("Opzioni controller non applicate: %s", e)
    _set_autologin(acc)
    if start_steam:
        progress(f"Accesso a Steam come {acc.persona or acc.account}…")
        run_steam("-silent")
        wait_login(acc, progress)
    return True


def wait_login(acc: SteamAccount, progress=lambda msg: None, timeout: float = 90) -> None:
    """Aspetta che Steam abbia fatto l'accesso con `acc`; errore se entra con un altro account."""
    _wait(lambda: active_user32() != 0, timeout)
    active = active_user32()
    log.info("Steam: accesso completato, ActiveUser=%s (atteso %s)", active, acc.id32)
    if active == 0:
        raise RuntimeError("Steam non ha completato l'accesso in tempo (forse chiede la password?).")
    if active != acc.id32:
        other = next((a.label for a in accounts() if a.id32 == active), str(active))
        raise RuntimeError(f"Steam ha fatto l'accesso con «{other}» invece che con «{acc.label}».\n"
                           "Steam potrebbe aver dimenticato l'accesso automatico per questo account: "
                           "entra una volta a mano con «Ricordami» e riprova.")


# --------------------------------------------------------------------------- più account: chi ha quale gioco

_owned_cache: dict = {}          # percorso -> (mtime, set di appid)


def _apps_in(path: Path, root_key: str) -> set[str]:
    """AppID elencati in <root_key> › Software › Valve › Steam › apps di un file VDF (con cache)."""
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return set()
    hit = _owned_cache.get(str(path))
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        node = vdf_parse(path.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return set()
    for name in (root_key, "Software", "Valve", "Steam", "apps"):
        if not isinstance(node, dict):
            node = {}
            break
        node = next((v for k, v in node.items() if k.lower() == name.lower()), {})
    apps = {k for k, v in node.items() if k.isdigit() and isinstance(v, dict)} if isinstance(node, dict) else set()
    _owned_cache[str(path)] = (mtime, apps)
    return apps


def known_apps(acc: SteamAccount) -> set[str]:
    """Giochi che l'account ha usato su questo PC o ha in raccolte (localconfig.vdf, sharedconfig.vdf)."""
    root = steam.steam_root()
    if not root:
        return set()
    base = root / "userdata" / str(acc.id32)
    return (_apps_in(base / "config" / "localconfig.vdf", "UserLocalConfigStore")
            | _apps_in(base / "7" / "remote" / "sharedconfig.vdf", "UserRoamingConfigStore"))


def owners(appid: str, accs: list[SteamAccount] | None = None) -> list[SteamAccount]:
    """Account salvati che risultano avere il gioco: chi l'ha installato (LastOwner) e chi l'ha già usato
    o messo in una raccolta. Può mancare un account che lo possiede ma non l'ha mai aperto su questo PC:
    per quello si sceglie l'account a mano nelle impostazioni del gioco."""
    accs = accounts() if accs is None else accs
    if not appid:
        return []
    owner = steam.manifest_owner(appid)
    return [a for a in accs if a.steamid64 == owner or appid in known_apps(a)]


def current() -> SteamAccount | None:
    """L'account con cui Steam è entrato (o entrerà al prossimo avvio, se è chiuso)."""
    accs = accounts()
    active = active_user32() if steam_running() else 0
    if active:
        hit = next((a for a in accs if a.id32 == active), None)
        if hit:
            return hit
    auto = _reg(r"Software\Valve\Steam", "AutoLoginUser") or ""
    return next((a for a in accs if a.account.casefold() == str(auto).casefold()), None) or \
        next((a for a in accs if a.most_recent), None)


def avatar(acc: SteamAccount) -> Path | None:
    root = steam.steam_root()
    p = root / "config" / "avatarcache" / f"{acc.steamid64}.png" if root else None
    return p if p and p.is_file() else None


def begin_add_account(progress=lambda msg: None) -> set[str]:
    """Chiude Steam e lo riapre sulla scelta dell'account («Aggiungi un account»). Restituisce gli account
    che c'erano prima: quello nuovo compare in loginusers.vdf quando si accede spuntando «Ricordami»."""
    before = {a.steamid64 for a in accounts()}
    if steam_command() is None:
        raise RuntimeError("Steam non è installato.")
    progress("Chiusura di Steam…")
    close_steam(progress)
    _set_reg(r"Software\Valve\Steam", {"AutoLoginUser": ""})       # niente accesso automatico
    path = _loginusers_path()
    if path and path.is_file():
        data = vdf_parse(path.read_text(encoding="utf-8", errors="ignore"))
        for u in data.get("users", {}).values():
            if isinstance(u, dict):
                u["MostRecent"] = "0"
        tmp = path.with_suffix(".qube-tmp")
        tmp.write_text(vdf_dump(data), encoding="utf-8")
        tmp.replace(path)
    progress("Steam si apre sulla scelta dell'account: premi «Aggiungi un account» e spunta «Ricordami»")
    run_steam()
    log.info("Steam: aperto per aggiungere un account (account già salvati: %d)", len(before))
    return before
