"""Rilevamento giochi Steam installati e delle loro copertine (Steam nativo o Flatpak)."""
import re
from functools import lru_cache
from pathlib import Path

from library import Game

_SKIP = ("Steamworks Common", "Steam Linux Runtime", "Proton")


FLATPAK_ID = "com.valvesoftware.Steam"
ROOTS = (Path.home() / ".local/share/Steam", Path.home() / ".steam/steam",
         Path.home() / ".var/app" / FLATPAK_ID / ".local/share/Steam",
         Path.home() / ".var/app" / FLATPAK_ID / ".steam/steam")


@lru_cache(maxsize=1)
def steam_root() -> Path | None:
    for p in ROOTS:
        if (p / "steamapps").is_dir() or (p / "config").is_dir():
            return p.resolve()
    return None


def is_flatpak() -> bool:
    root = steam_root()
    return bool(root and "/.var/app/" in str(root))


def registry_path() -> Path | None:
    """~/.steam/registry.vdf: il «registro» di Steam su Linux (AutoLoginUser, ActiveUser…)."""
    for base in (Path.home(), Path.home() / ".var/app" / FLATPAK_ID):
        p = base / ".steam" / "registry.vdf"
        if p.is_file():
            return p
    return None


def _library_dirs(root: Path) -> list[Path]:
    dirs = [root / "steamapps"]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.exists():
        text = vdf.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'"path"\s+"([^"]+)"', text):
            p = Path(m.group(1)) / "steamapps"
            if p not in dirs:
                dirs.append(p)
    return dirs


def install_dir(appid: str) -> Path | None:
    """Cartella d'installazione di un gioco Steam (steamapps/common/<installdir>)."""
    root = steam_root()
    if not root or not appid:
        return None
    for d in _library_dirs(root):
        acf = d / f"appmanifest_{appid}.acf"
        if acf.is_file():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="ignore"))
            if m:
                return d / "common" / m.group(1)
    return None


def installed_games() -> list[Game]:
    root = steam_root()
    if not root:
        return []
    out, seen = [], set()
    for d in _library_dirs(root):
        for acf in d.glob("appmanifest_*.acf"):
            text = acf.read_text(encoding="utf-8", errors="ignore")
            appid = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            if not appid or not name or appid.group(1) in seen:
                continue
            if name.group(1).startswith(_SKIP):
                continue
            seen.add(appid.group(1))
            inst = re.search(r'"installdir"\s+"([^"]+)"', text)
            out.append(Game(name=name.group(1), platform="steam", steam_appid=appid.group(1),
                            install_dir=str(d / "common" / inst.group(1)) if inst else ""))
    return out


def manifest_owner(appid: str) -> str:
    """SteamID64 dell'account che ha installato il gioco (LastOwner nell'appmanifest), "" se sconosciuto."""
    root = steam_root()
    if not root or not appid:
        return ""
    for d in _library_dirs(root):
        acf = d / f"appmanifest_{appid}.acf"
        if acf.is_file():
            m = re.search(r'"LastOwner"\s+"(\d+)"', acf.read_text(encoding="utf-8", errors="ignore"))
            return m.group(1) if m and m.group(1) != "0" else ""
    return ""


@lru_cache(maxsize=4096)
def _cached_image(appid: str, names: tuple[str, ...]) -> Path | None:
    """Cerca un'immagine nella cache locale di Steam. Gestisce sia il vecchio layout
    (librarycache/<appid>_<nome>) sia quello nuovo (librarycache/<appid>/.../<nome>)."""
    root = steam_root()
    if not root or not appid:
        return None
    cache = root / "appcache" / "librarycache"
    sub = cache / appid
    for name in names:
        flat = cache / f"{appid}_{name}"
        if flat.is_file():
            return flat
        if sub.is_dir():
            direct = sub / name
            if direct.is_file():
                return direct
            hit = next(sub.rglob(name), None)
            if hit:
                return hit
    return None


def cover_path(appid: str) -> Path | None:
    """Copertina verticale 600x900."""
    return _cached_image(appid, ("library_600x900.jpg", "library_600x900_2x.jpg"))


def header_path(appid: str) -> Path | None:
    """Immagine orizzontale 460x215 (ideale per le tessere orizzontali)."""
    return _cached_image(appid, ("header.jpg", "library_header.jpg"))


def hero_path(appid: str) -> Path | None:
    """Immagine di sfondo grande (3840x1240) mostrata nella pagina del gioco."""
    return _cached_image(appid, ("library_hero.jpg", "library_hero_blur.jpg"))


def logo_path(appid: str) -> Path | None:
    """Logo trasparente con il titolo del gioco."""
    return _cached_image(appid, ("logo.png",))
