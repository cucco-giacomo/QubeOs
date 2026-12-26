"""Screenshot dei giochi per la pagina del gioco NXE.

Prima quelli fatti dall'utente con Steam (F12): Steam\\userdata\\<account>\\760\\remote\\<appid>\\screenshots\\,
i più recenti per primi. Poi quelli della vetrina di Steam (store.steampowered.com/api/appdetails, nessun
account), scaricati una volta sola in ~/.local/share/qube/art/<id del gioco>\\screenshot\\. Per i giochi non Steam
si cerca il nome nella vetrina, come per le copertine (storeart). Niente rete se l'opzione delle immagini
online è spenta.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import log

MAX_LOCAL = 12
MAX_STORE = 8
_RETRY = 3 * 24 * 3600                  # vetrina senza screenshot o rete giù: si riprova dopo tre giorni
_busy: set[str] = set()


def _store_dir(game) -> Path:
    import storeart
    return storeart.art_dir(game.id) / "screenshot"


def local(game) -> list[Path]:
    """Screenshot fatti con Steam per questo gioco (anche dei giochi non Steam aggiunti a Steam no: serve l'appid)."""
    import steam
    root = steam.steam_root()
    if not root or not getattr(game, "steam_appid", ""):
        return []
    shots: list[Path] = []
    for d in (root / "userdata").glob(f"*/760/remote/{game.steam_appid}/screenshots"):
        shots += [p for p in d.glob("*.jpg") if p.is_file()]
    shots.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return shots[:MAX_LOCAL]


def store(game) -> list[Path]:
    d = _store_dir(game)
    return sorted(d.glob("ss_*.jpg")) if d.is_dir() else []


def all_for(game) -> list[Path]:
    return local(game) + store(game)


def _online_allowed() -> bool:
    try:
        import settings
        return bool(getattr(settings.load(), "art_scan", True))
    except Exception:
        return True


def request(game, done=None) -> None:
    """Scarica (in un thread) gli screenshot della vetrina se non ci sono ancora; done() quando arrivano."""
    if game is None or game.platform in ("minecraft", "retroarch") or game.id in _busy or store(game):
        return
    if not _online_allowed():
        return
    mark = _store_dir(game) / ".tentativo"
    if mark.is_file() and time.time() - mark.stat().st_mtime < _RETRY:
        return
    import workers
    if not workers.ready():
        return
    _busy.add(game.id)

    def finish(n):
        _busy.discard(game.id)
        if n and done:
            done()

    def fail(e):
        _busy.discard(game.id)
        log.info("Screenshot di «%s»: non scaricati (%s)", game.name, e)

    workers.run(lambda: fetch(game), done=finish, fail=fail)


def urls(appid: str) -> list[str]:
    import storeart
    data = json.loads(storeart._get(
        f"https://store.steampowered.com/api/appdetails?appids={appid}&filters=screenshots&l=english"))
    entry = data.get(str(appid)) or {}
    shots = (entry.get("data") or {}).get("screenshots") or [] if entry.get("success") else []
    return [s.get("path_full", "").split("?")[0] for s in shots if s.get("path_full")][:MAX_STORE]


def fetch(game) -> int:
    """Scarica gli screenshot della vetrina. Restituisce quanti ne ha salvati."""
    import storeart
    d = _store_dir(game)
    d.mkdir(parents=True, exist_ok=True)
    (d / ".tentativo").write_text(str(int(time.time())))
    appid = game.steam_appid if game.platform == "steam" and game.steam_appid else storeart.steam_appid_for(game.name)
    if not appid:
        return 0
    got = 0
    for i, url in enumerate(urls(appid)):
        try:
            data = storeart._get(url)
        except Exception:
            continue
        if storeart._valid_image(data):
            (d / f"ss_{i:02d}.jpg").write_bytes(data)
            got += 1
    log.info("Screenshot di «%s» (Steam %s): %d scaricati", game.name, appid, got)
    return got
