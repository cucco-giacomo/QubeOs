"""Giochi installati dagli altri negozi, su Qube OS.

Qube fa solo il catalogo: i negozi sono app che si scaricano dallo Store di Qube (Flatpak) e qui se ne leggono
gli elenchi dei giochi installati (niente accessi, niente password). L'avvio passa dall'app del negozio:
- Heroic (Epic Games, GOG, Amazon Prime Gaming): heroic://launch/<runner>/<app>
- Lutris (EA app, Ubisoft Connect, Battle.net e tutti i giochi installati con Lutris): lutris:rungameid/<id>
- RetroArch: il gioco con il suo emulatore (core)
Steam ha il suo modulo (steam.py). Tutte le funzioni restituiscono [] se il negozio non c'è.
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
from pathlib import Path

import log
from library import Game

HOME = Path.home()
HEROIC_ID, LUTRIS_ID, RETROARCH_ID = "com.heroicgameslauncher.hgl", "net.lutris.Lutris", "org.libretro.RetroArch"

STORE_NAMES = {"epic": "Epic Games", "gog": "GOG", "amazon": "Amazon Games", "lutris": "Lutris",
               "ea": "EA app", "ubisoft": "Ubisoft Connect", "battlenet": "Battle.net",
               "minecraft": "Minecraft", "retroarch": "RetroArch"}
URI_STORES = {"epic", "gog", "amazon", "lutris", "ea", "ubisoft", "battlenet"}
HEROIC_RUNNERS = {"epic": "legendary", "gog": "gog", "amazon": "nile"}
# giochi di Lutris che passano da un altro negozio (riconosciuti dal nome del programma installato)
LUTRIS_SERVICES = (("ea", ("ea app", "ea-app", "origin")), ("ubisoft", ("ubisoft", "uplay")),
                   ("battlenet", ("battle.net", "battlenet", "blizzard")))


def uninstall_entries() -> list[dict]:
    """Compatibilità: su Linux non c'è un elenco dei programmi installati da leggere."""
    return []


def _first(*paths: Path) -> Path | None:
    return next((p for p in paths if p.exists()), None)


def _read_json(p: Path | None):
    if p is None:
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- Heroic

def heroic_dir() -> Path | None:
    return _first(HOME / ".var/app" / HEROIC_ID / "config/heroic", HOME / ".config/heroic")


def _heroic_titles(base: Path, store_dir: str) -> dict:
    data = _read_json(base / store_dir / "library.json") or {}
    games = data.get("games") if isinstance(data, dict) else data
    out = {}
    for g in games or []:
        if isinstance(g, dict):
            out[str(g.get("app_name") or g.get("appName") or "")] = g.get("title") or ""
    return out


def heroic_games(base: Path | None = None) -> dict[str, list[Game]]:
    base = base or heroic_dir()
    out = {"epic": [], "gog": [], "amazon": []}
    if base is None:
        return out
    epic = _read_json(base / "legendaryConfig/legendary/installed.json") or {}
    for app, g in epic.items() if isinstance(epic, dict) else []:
        if not isinstance(g, dict) or g.get("is_dlc"):
            continue
        out["epic"].append(Game(name=g.get("title") or app, platform="epic", store_id=app,
                                install_dir=g.get("install_path", ""), launch_uri=f"heroic://launch/legendary/{app}"))
    gog = _read_json(base / "gog_store/installed.json") or {}
    titles = _heroic_titles(base, "gog_store")
    for g in gog.get("installed", []) if isinstance(gog, dict) else []:
        app = str(g.get("appName", ""))
        if not app or g.get("is_dlc"):
            continue
        name = titles.get(app) or Path(g.get("install_path", app)).name
        out["gog"].append(Game(name=name, platform="gog", store_id=app, install_dir=g.get("install_path", ""),
                               launch_uri=f"heroic://launch/gog/{app}"))
    nile = _read_json(base / "nile_config/nile/installed.json") or []
    titles = _heroic_titles(base, "nile_config/nile")
    for g in nile if isinstance(nile, list) else []:
        app = str(g.get("id", ""))
        if app:
            out["amazon"].append(Game(name=titles.get(app) or Path(g.get("path", app)).name, platform="amazon",
                                      store_id=app, install_dir=g.get("path", ""),
                                      launch_uri=f"heroic://launch/nile/{app}"))
    return out


# --------------------------------------------------------------------------- Lutris

def lutris_db() -> Path | None:
    return _first(HOME / ".var/app" / LUTRIS_ID / "data/lutris/pga.db", HOME / ".local/share/lutris/pga.db")


def lutris_games(db: Path | None = None) -> dict[str, list[Game]]:
    db = db or lutris_db()
    out = {"lutris": [], "ea": [], "ubisoft": [], "battlenet": []}
    if db is None:
        return out
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=3)
        rows = con.execute("SELECT id, name, slug, directory FROM games WHERE installed = 1").fetchall()
        con.close()
    except sqlite3.Error as e:
        log.warning("Lutris: elenco dei giochi non leggibile: %s", e)
        return out
    for gid, name, slug, directory in rows:
        key = "lutris"
        low = f"{name} {slug}".lower()
        for k, words in LUTRIS_SERVICES:
            if any(w in low for w in words):
                key = k
                break
        out[key].append(Game(name=name or slug, platform=key, store_id=str(gid), install_dir=directory or "",
                             launch_uri=f"lutris:rungameid/{gid}"))
    return out


# --------------------------------------------------------------------------- RetroArch

def retroarch_dir() -> Path | None:
    return _first(HOME / ".var/app" / RETROARCH_ID / "config/retroarch", HOME / ".config/retroarch")


def retroarch_games() -> list[Game]:
    """Giochi delle playlist di RetroArch (JSON), ognuno col suo emulatore ("core"); copertine dalle miniature."""
    root = retroarch_dir()
    if root is None:
        return []
    pl_dir = root / "playlists"
    try:
        cfg = (root / "retroarch.cfg").read_text(encoding="utf-8", errors="ignore")
        m = re.search(r'^playlist_directory\s*=\s*"([^"]*)"', cfg, re.M)
        if m and m.group(1) and m.group(1) != "default":
            pl_dir = Path(m.group(1).replace("~", str(HOME), 1))
    except OSError:
        pass
    out = []
    for lpl in sorted(pl_dir.glob("*.lpl")) if pl_dir.is_dir() else []:
        data = _read_json(lpl)
        if not isinstance(data, dict):
            continue
        default_core = data.get("default_core_path") or ""
        thumbs = root / "thumbnails" / lpl.stem / "Named_Boxarts"
        for it in data.get("items") or []:
            rom = it.get("path") or ""
            core = it.get("core_path") or ""
            if not core or core.upper() == "DETECT":
                core = default_core
            if not rom or not core or core.upper() == "DETECT":
                continue
            label = it.get("label") or Path(rom.split("#", 1)[0]).stem
            cover = thumbs / (re.sub(r'[&*/:`<>?\\|"]', "_", label) + ".png")
            out.append(Game(name=label, platform="retroarch", store_id=rom, launch_uri=core,
                            install_dir=str(Path(rom.split("#", 1)[0]).parent),
                            cover=str(cover) if cover.is_file() else ""))
    return out


# --------------------------------------------------------------------------- tutti insieme

def installed_games() -> dict[str, list[Game]]:
    """{negozio: giochi} per tutti i negozi diversi da Steam (quelli assenti restano vuoti)."""
    out: dict[str, list[Game]] = {}
    for fn in (heroic_games, lutris_games):
        try:
            out.update(fn())
        except Exception as e:                          # un negozio che non si legge non ferma gli altri
            log.warning("Importazione non riuscita (%s): %s", fn.__name__, e)
    for key, fn in (("minecraft", _minecraft), ("retroarch", retroarch_games)):
        try:
            out[key] = fn()
        except Exception as e:
            log.warning("Importazione da %s non riuscita: %s", STORE_NAMES[key], e)
            out[key] = []
    return out


def _minecraft() -> list[Game]:
    import minecraft
    return minecraft.library_games()


def identity(g: Game) -> tuple:
    """Chiave per non importare due volte lo stesso gioco."""
    if g.platform == "steam":
        return ("steam", g.steam_appid)
    if g.platform in STORE_NAMES:
        return (g.platform, g.store_id.casefold())
    return ("manual", str(Path(g.exe)).casefold() if g.exe else g.name.casefold())


def app_command(flatpak_id: str, native: str) -> list[str] | None:
    """Il comando di un'app: Flatpak se c'è, altrimenti il programma nativo."""
    import linuxsys
    if linuxsys.flatpak_installed(flatpak_id):
        return ["flatpak", "run", flatpak_id]
    exe = shutil.which(native)
    return [exe] if exe else None


def launch(game: Game) -> list[Path]:
    """Avvia un gioco di un altro negozio. Restituisce le cartelle del gioco."""
    import spawn
    folder = Path(game.install_dir) if game.install_dir and Path(game.install_dir).is_dir() else None
    if game.platform in ("epic", "gog", "amazon"):
        cmd = app_command(HEROIC_ID, "heroic")
        if cmd is None:
            raise RuntimeError("Per i giochi Epic, GOG e Amazon serve Heroic: scaricalo dallo Store di Qube.")
        uri = game.launch_uri or f"heroic://launch/{HEROIC_RUNNERS[game.platform]}/{game.store_id}"
        log.info("Heroic: %s", uri)
        spawn.run([*cmd, "--no-gui", uri])
    elif game.platform in ("lutris", "ea", "ubisoft", "battlenet"):
        cmd = app_command(LUTRIS_ID, "lutris")
        if cmd is None:
            raise RuntimeError("Per questo gioco serve Lutris: scaricalo dallo Store di Qube.")
        uri = game.launch_uri or f"lutris:rungameid/{game.store_id}"
        log.info("Lutris: %s", uri)
        spawn.run([*cmd, uri])
    elif game.platform == "retroarch":
        cmd = app_command(RETROARCH_ID, "retroarch")
        if cmd is None:
            raise RuntimeError("RetroArch non è installato: scaricalo dallo Store di Qube.")
        full = [*cmd, "-f", "-L", game.launch_uri, game.store_id]
        log.info("RetroArch: %s", " ".join(full))
        spawn.run(full)
    else:
        raise RuntimeError(f"Piattaforma sconosciuta: {game.platform}")
    return [folder] if folder is not None else []
