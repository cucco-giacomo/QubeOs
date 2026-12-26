"""Amici di Steam per la tessera Social.

Due fonti, la prima che funziona:

1. La Steam Web API ufficiale (GetFriendList e GetPlayerSummaries), con la chiave personale dell'utente
   (steamcommunity.com/dev/apikey, in Impostazioni › Giochi): stato, gioco in corso e nomi aggiornati.
   Qube non usa le interfacce interne del client di Steam.
2. I file locali di Steam (userdata/<id>/config/localconfig.vdf): nomi degli amici, senza stato.

Gli avatar vengono dalla cache di Steam (config/avatarcache/<steamid64>.png) o dalla Web API.
"""
from __future__ import annotations

import json
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import log

STEAMID64_BASE = 76561197960265728

# EPersonaState
OFFLINE, ONLINE, BUSY, AWAY, SNOOZE, TRADE, LOOKING = range(7)
STATE_TEXT = {ONLINE: "In linea", BUSY: "Occupato", AWAY: "Assente", SNOOZE: "Inattivo",
              TRADE: "In linea", LOOKING: "Cerca una partita", OFFLINE: "Non in linea"}
STATE_TEXT_EN = {ONLINE: "Online", BUSY: "Busy", AWAY: "Away", SNOOZE: "Snooze", TRADE: "Online",
                 LOOKING: "Looking to play", OFFLINE: "Offline"}


@dataclass
class Friend:
    steamid64: str
    name: str
    state: int = -1                 # -1 = sconosciuto (solo file locali)
    appid: int = 0                  # gioco in corso (0 = nessuno)
    game: str = ""                  # nome del gioco in corso
    avatar: str = ""                # percorso dell'immagine nella cache di Steam ("" = nessuna)
    nickname: str = ""              # soprannome dato da te
    lobby: int = 0                  # lobby della partita (per «unisciti»)
    server: str = ""                # ip:porta del server della partita, se c'è

    @property
    def online(self) -> bool:
        return self.state not in (-1, OFFLINE)

    @property
    def display(self) -> str:
        return self.nickname or self.name

    @property
    def status(self) -> str:
        import i18n
        if self.game:
            return i18n.trf("In gioco: {}", self.game)
        if self.appid:
            return "In gioco"
        if i18n.language() == "en":           # «Assente» altrove vuol dire «mancante»: qui si traduce a parte
            return STATE_TEXT_EN.get(self.state, "")
        return STATE_TEXT.get(self.state, "")

    def order(self) -> tuple:
        # prima chi gioca, poi chi è in linea, poi gli altri; a parità per nome
        rank = 0 if self.appid else 1 if self.online else 2 if self.state == -1 else 3
        return rank, self.display.casefold()


@dataclass
class Snapshot:
    friends: list = field(default_factory=list)
    source: str = ""                # "webapi" | "local" | ""
    error: str = ""
    when: float = 0.0

    @property
    def online(self) -> list:
        return [f for f in self.friends if f.online]

    @property
    def playing(self) -> list:
        return [f for f in self.friends if f.appid]


# --------------------------------------------------------------------------- avatar e nomi dei giochi

def avatar_path(steamid64: str) -> str:
    import steam
    root = steam.steam_root()
    if root is None:
        return ""
    p = root / "config" / "avatarcache" / f"{steamid64}.png"
    return str(p) if p.is_file() else ""


_NAMES_FILE = "steam_appnames.json"
_names: dict | None = None
_names_lock = threading.Lock()


def _names_path() -> Path:
    import library
    return library.data_dir() / _NAMES_FILE


def game_name(appid: int, network: bool = True) -> str:
    """Nome del gioco: giochi installati, poi la cache di Qube, poi il negozio di Steam (una volta sola)."""
    global _names
    if not appid:
        return ""
    with _names_lock:
        if _names is None:
            try:
                _names = json.loads(_names_path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                _names = {}
            try:
                import steam
                for g in steam.installed_games():
                    if g.steam_appid:
                        _names.setdefault(str(g.steam_appid), g.name)
            except Exception:
                pass
        hit = _names.get(str(appid))
    if hit is not None or not network:
        return hit or ""
    name = ""
    try:
        import net
        url = f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic"
        with net.urlopen(url, timeout=6) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
        info = data.get(str(appid)) or {}
        if info.get("success"):
            name = (info.get("data") or {}).get("name", "")
    except Exception as e:
        log.info("Steam: nome del gioco %s non disponibile: %s", appid, e)
        return ""
    with _names_lock:
        _names[str(appid)] = name
        try:
            _names_path().write_text(json.dumps(_names, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return name


# --------------------------------------------------------------------------- fonte 2: file locali

def local_friends() -> list[Friend]:
    """Amici dai file di Steam dell'account attivo (nomi e avatar, senza stato)."""
    import steam
    import steamaccounts
    root = steam.steam_root()
    acc = steamaccounts.current()
    if root is None or acc is None:
        return []
    cfg = root / "userdata" / str(acc.id32) / "config" / "localconfig.vdf"
    try:
        data = steamaccounts.vdf_parse(cfg.read_text(encoding="utf-8", errors="ignore"))
    except OSError:
        return []
    store = next(iter(data.values()), {}) if data else {}
    block = store.get("friends") if isinstance(store, dict) else None
    out = []
    if isinstance(block, dict):
        for key, val in block.items():
            if not key.isdigit() or not isinstance(val, dict):
                continue
            sid = str(STEAMID64_BASE + int(key))
            name = val.get("name") or val.get("NameHistory", {}).get("0", "") if isinstance(val, dict) else ""
            if not name or sid == acc.steamid64:
                continue
            out.append(Friend(sid, steamaccounts._unescape(name), avatar=avatar_path(sid)))
    return out


# --------------------------------------------------------------------------- fonte 1: Steam Web API
WEBAPI = "https://api.steampowered.com"
webapi_key = ""


def configure(settings) -> None:
    global webapi_key
    webapi_key = (getattr(settings, "steam_webapi_key", "") or "").strip()


def _api(path: str, **params) -> dict:
    import urllib.parse
    import urllib.request
    q = urllib.parse.urlencode({"key": webapi_key, "format": "json", **params})
    req = urllib.request.Request(f"{WEBAPI}/{path}/?{q}", headers={"User-Agent": "Qube"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())


def webapi_friends() -> list[Friend]:
    """Amici dell'account attivo dalla Web API ufficiale. Vuota senza chiave o senza account."""
    import steamaccounts
    acc = steamaccounts.current()
    if not webapi_key or acc is None:
        return []
    ids = [f["steamid"] for f in (_api("ISteamUser/GetFriendList/v1", steamid=acc.steamid64, relationship="friend")
                                  .get("friendslist", {}).get("friends") or [])]
    out = []
    for i in range(0, len(ids), 100):
        players = _api("ISteamUser/GetPlayerSummaries/v2", steamids=",".join(ids[i:i + 100])) \
            .get("response", {}).get("players") or []
        for p in players:
            sid = str(p.get("steamid", ""))
            av = avatar_path(sid)
            if not av and p.get("avatarfull"):
                av = _download(p["avatarfull"], _friends_dir() / f"{sid}_avatar.jpg")
            out.append(Friend(sid, p.get("personaname", sid), state=int(p.get("personastate", 0)),
                              appid=int(p.get("gameid") or 0), game=p.get("gameextrainfo", ""), avatar=av,
                              server=p.get("gameserverip", "")))
    return out


class FriendsService:
    """Legge gli amici in un thread; `snapshot` è sempre l'ultima lettura riuscita."""

    def __init__(self):
        self.snapshot = Snapshot()
        self._busy = False

    def refresh(self, done=None):
        """Nuova lettura in background; done(snapshot) nel thread dell'interfaccia. Tutte le chiamate a Steam
        passano dallo stesso thread (il collegamento a Steam non va usato da thread diversi)."""
        if self._busy:
            return
        self._busy = True
        import workers
        from concurrent.futures import ThreadPoolExecutor
        if getattr(self, "_exec", None) is None:
            self._exec = ThreadPoolExecutor(max_workers=1, thread_name_prefix="qube-steamfriends")

        def finish(snap):
            self._busy = False
            if snap is not None:
                self.snapshot = snap
            if done is not None:
                done(self.snapshot)

        def job():
            try:
                snap = self._read()
            except Exception as e:
                snap = Snapshot(error=str(e), when=time.time())
            workers.post(lambda: finish(snap))
        self._exec.submit(job)

    def _read(self) -> Snapshot:
        friends, source, error = [], "", ""
        if webapi_key:
            try:
                friends = webapi_friends()
                source = "webapi" if friends else ""
            except Exception as e:
                error = str(e)
                log.warning("Steam: amici dalla Web API non disponibili: %s", e)
        if not source:
            friends = local_friends()
            source = "local" if friends else ""
        for f in friends:
            if f.appid and not f.game:
                f.game = game_name(f.appid)
        friends.sort(key=Friend.order)
        if error:
            log.info("Steam: amici da %s (%s)", source or "nessuna fonte", error)
        return Snapshot(friends, source, error if not friends else "", time.time())

    def close(self):
        pass


_service: FriendsService | None = None


def service() -> FriendsService:
    global _service
    if _service is None:
        _service = FriendsService()
    return _service


def short_name(text: str, limit: int = 18) -> str:
    return text if len(text) <= limit else re.sub(r"\s+\S*$", "", text[:limit]) + "…"


# --------------------------------------------------------------------------- profilo pubblico (senza chiavi)
@dataclass
class Profile:
    steamid64: str
    name: str = ""
    real: str = ""
    summary: str = ""
    since: str = ""
    location: str = ""
    avatar: str = ""                # immagine grande salvata in locale
    private: bool = False
    games: list = field(default_factory=list)      # [(nome, ore nelle ultime 2 settimane, ore totali)]
    when: float = 0.0
    error: str = ""


_profiles: dict = {}


def _friends_dir() -> Path:
    import library
    d = library.data_dir() / "friends"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _download(url: str, path: Path, max_age: float = 86400) -> str:
    """Scarica (se manca o è vecchia) e restituisce il percorso, o "" se non si può."""
    try:
        if path.is_file() and time.time() - path.stat().st_mtime < max_age:
            return str(path)
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "Qube"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
        if len(data) < 200:
            return str(path) if path.is_file() else ""
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(path)
        return str(path)
    except Exception as e:
        log.info("Amici: download non riuscito (%s): %s", url, e)
        return str(path) if path.is_file() else ""


def _fetch_profile(steamid64: str) -> Profile:
    """Profilo pubblico dalla Comunità di Steam (formato XML, nessuna chiave): nome, riassunto, membro dal,
    luogo, immagine grande e giochi più giocati (se il profilo è pubblico)."""
    import html
    import urllib.request
    import xml.etree.ElementTree as ET
    prof = Profile(steamid64, when=time.time())
    try:
        req = urllib.request.Request(f"https://steamcommunity.com/profiles/{steamid64}/?xml=1",
                                     headers={"User-Agent": "Qube"})
        with urllib.request.urlopen(req, timeout=10) as r:
            root = ET.fromstring(r.read())
    except Exception as e:
        prof.error = str(e)
        return prof

    def txt(tag: str) -> str:
        el = root.find(tag)
        return (el.text or "").strip() if el is not None and el.text else ""

    def clean(s: str) -> str:
        s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
        s = re.sub(r"<[^>]+>", " ", s)
        s = html.unescape(s)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", s)).strip()
    prof.name = txt("steamID")
    prof.real = txt("realname")
    prof.summary = clean(txt("summary"))[:600]
    prof.since = txt("memberSince")
    prof.location = txt("location")
    prof.private = txt("privacyState") not in ("", "public")
    url = txt("avatarFull")
    if url:
        prof.avatar = _download(url, _friends_dir() / f"{steamid64}.jpg")
    for g in root.findall("mostPlayedGames/mostPlayedGame")[:5]:
        name = (g.findtext("gameName") or "").strip()
        if not name:
            continue

        def hours(tag):
            try:
                return float((g.findtext(tag) or "0").replace(",", ""))
            except ValueError:
                return 0.0
        prof.games.append((name, hours("hoursPlayed"), hours("hoursOnRecord")))
    return prof


def profile(steamid64: str, done) -> Profile | None:
    """Profilo dalla memoria (se recente) o letto in background; done(profilo) nel thread dell'interfaccia."""
    p = _profiles.get(steamid64)
    if p is not None and time.time() - p.when < 600:
        return p
    import workers

    def got(prof):
        _profiles[steamid64] = prof
        done(prof)
    workers.run(lambda: _fetch_profile(steamid64), done=got)
    return p


def game_art(appid: int, done) -> str:
    """Immagine grande del gioco (prima la cache di Steam, poi il suo CDN in background)."""
    if not appid:
        return ""
    import steam
    local = steam.hero_path(str(appid)) or steam.header_path(str(appid))
    if local:
        return str(local)
    path = _friends_dir() / f"hero_{appid}.jpg"
    if path.is_file():
        return str(path)
    import workers
    workers.run(lambda: _download(f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/library_hero.jpg",
                                  path, max_age=30 * 86400), done=done)
    return ""
