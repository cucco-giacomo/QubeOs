"""Logo e screenshot delle app dello Store (YouTube, Netflix, Kodi, VLC…). Sono marchi e immagini di altri:
non stanno dentro Qube, si scaricano la prima volta da Wikipedia (logo: l'immagine della voce; screenshot:
la prima immagine della voce che sia uno screenshot) e restano in ~/.local/share/qube/art/_apps/<app>/."""
from __future__ import annotations

import json
import threading
import urllib.parse
from pathlib import Path

import log
from library import data_dir

# voce di Wikipedia di ogni app: (lingua, titolo)
ARTICLES = {
    "youtube": ("en", "YouTube"), "netflix": ("en", "Netflix"), "prime": ("en", "Amazon Prime Video"),
    "disney": ("en", "Disney+"), "dazn": ("en", "DAZN"), "raiplay": ("it", "RaiPlay"),
    "mediaset": ("it", "Mediaset Infinity"), "twitch": ("en", "Twitch (service)"),
    "kodi": ("en", "Kodi (software)"), "retroarch": ("en", "RetroArch"), "vlc": ("en", "VLC media player"),
}
_running = False


def folder(key: str) -> Path:
    return data_dir() / "art" / "_apps" / key


def path(key: str, kind: str) -> Path | None:
    """kind: "logo" o "shot". None se non c'è (ancora)."""
    p = folder(key) / ("logo.png" if kind == "logo" else "shot.jpg")
    return p if p.is_file() else None


def _tried(key: str) -> bool:
    return (folder(key) / "done").is_file()


def _get(url: str) -> bytes:
    import storeart
    return storeart._get_h(url, {"Referer": "https://www.wikipedia.org/"})


def _fetch_one(key: str) -> bool:
    import storeart
    lang, title = ARTICLES[key]
    base = f"https://{lang}.wikipedia.org/api/rest_v1/page/"
    t = urllib.parse.quote(title.replace(" ", "_"), safe="")
    got = False
    d = folder(key)
    d.mkdir(parents=True, exist_ok=True)
    try:
        summ = json.loads(_get(base + "summary/" + t))
        logo = (summ.get("thumbnail") or {}).get("source", "")
        if logo:                                    # le voci dei servizi hanno il logo come immagine
            logo = logo.replace("/320px-", "/640px-")
            data = _get(logo)
            if storeart._valid_image(data):
                (d / "logo.png").write_bytes(data)
                got = True
    except Exception as e:                          # noqa: BLE001
        log.info("Store: logo di %s non scaricato (%s)", key, e)
    try:
        media = json.loads(_get(base + "media-list/" + t))
        for it in media.get("items") or []:
            name = str(it.get("title", "")).lower()
            if it.get("type") != "image" or name.endswith(".svg") or "logo" in name or "icon" in name:
                continue
            srcs = it.get("srcset") or []
            if not srcs:
                continue
            src = srcs[-1].get("src", "")
            if src.startswith("//"):
                src = "https:" + src
            data = _get(src)
            if storeart._valid_image(data):
                (d / "shot.jpg").write_bytes(data)
                got = True
                break
    except Exception as e:                          # noqa: BLE001
        log.info("Store: screenshot di %s non scaricato (%s)", key, e)
    if got or storeart._online():
        (d / "done").write_text("")                 # cercate (anche se non trovate): non si riprova a ogni avvio
    return got


def fetch_all(done=None) -> None:
    """Scarica (in un thread) logo e screenshot delle app che non li hanno; done() se è arrivato qualcosa."""
    global _running
    todo = [k for k in ARTICLES if not _tried(k)]
    if _running or not todo:
        return
    _running = True

    def work():
        global _running
        got = False
        try:
            for k in todo:
                got = _fetch_one(k) or got
        finally:
            _running = False
        if got and done is not None:
            done()
    threading.Thread(target=work, daemon=True).start()
