"""IPTV: canali da una lista M3U (indirizzo o file), guardati dentro qView col VLC di Qube.

La lista si sceglie in Impostazioni › TV (indirizzo web o file .m3u/.m3u8). Qube la legge, la tiene in
~/.local/share/qube/iptv.m3u (così i canali si vedono anche se il sito non risponde) e la rilegge ogni 6 ore.
Per ogni canale: nome, gruppo (group-title), logo (tvg-logo, scaricato in ~/.local/share/qube/iptv_logos).
Chi preferisce Kodi (per i suoi componenti aggiuntivi) può passare la stessa lista al client «PVR IPTV
Simple Client» di Kodi con write_kodi_settings().
"""
from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path

import log

REFRESH_S = 6 * 3600


@dataclass
class Channel:
    name: str
    url: str
    group: str = ""
    logo: str = ""                   # indirizzo del logo


def parse_m3u(text: str) -> list[Channel]:
    out: list[Channel] = []
    info = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("﻿")
        if not line:
            continue
        if line.upper().startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = line.rsplit(",", 1)[-1].strip() if "," in line else ""
            info = Channel(name or attrs.get("tvg-name", ""), "", attrs.get("group-title", ""), attrs.get("tvg-logo", ""))
        elif line.startswith("#"):
            continue
        else:
            ch = info or Channel(Path(line).stem or line, "")
            ch.url = line
            if not ch.name:
                ch.name = line
            out.append(ch)
            info = None
    return out


def _data() -> Path:
    import library
    return library.data_dir()


def cache_file() -> Path:
    return _data() / "iptv.m3u"


def load(source: str, force: bool = False) -> tuple[list[Channel], str]:
    """(canali, errore). Va chiamata in background (può scaricare)."""
    if not source:
        return [], ""
    cache = cache_file()
    err = ""
    text = ""
    if re.match(r"^https?://", source, re.I):
        fresh = cache.is_file() and time.time() - cache.stat().st_mtime < REFRESH_S and \
            cache.with_suffix(".src").is_file() and cache.with_suffix(".src").read_text(errors="ignore") == source
        if fresh and not force:
            text = cache.read_text(encoding="utf-8", errors="ignore")
        else:
            try:
                import urllib.request
                req = urllib.request.Request(source, headers={"User-Agent": "Qube/IPTV"})
                with urllib.request.urlopen(req, timeout=20) as r:
                    text = r.read().decode("utf-8", errors="ignore")
                cache.write_text(text, encoding="utf-8")
                cache.with_suffix(".src").write_text(source, encoding="utf-8")
            except Exception as e:
                err = f"lista non scaricata ({e})"
                log.warning("IPTV: %s", err)
                if cache.is_file():
                    text = cache.read_text(encoding="utf-8", errors="ignore")
    else:
        try:
            text = Path(source).read_text(encoding="utf-8", errors="ignore")
        except OSError as e:
            err = f"file non leggibile ({e})"
    chans = parse_m3u(text)
    if text and not chans and not err:
        err = "nessun canale nella lista"
    return chans, err


def logo_path(url: str) -> Path:
    d = _data() / "iptv_logos"
    d.mkdir(parents=True, exist_ok=True)
    ext = ".png" if ".png" in url.lower() else ".jpg"
    return d / (hashlib.sha1(url.encode()).hexdigest()[:16] + ext)


def fetch_logo(url: str) -> str:
    """Logo del canale in locale (scaricato una volta). Da chiamare in background."""
    if not url:
        return ""
    p = logo_path(url)
    if p.is_file():
        return str(p)
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "Qube/IPTV"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read()
        if len(data) > 100:
            p.write_bytes(data)
            return str(p)
    except Exception:
        pass
    return ""


def groups(chans: list[Channel]) -> list[str]:
    seen = []
    for c in chans:
        if c.group and c.group not in seen:
            seen.append(c.group)
    return seen


def write_kodi_settings(source: str) -> str:
    """Passa la lista al «PVR IPTV Simple Client» di Kodi (Kodi 20 e successivi, istanza 1). Restituisce "" o
    l'errore. Il client va attivato una volta in Kodi: Componenti aggiuntivi › Client PVR."""
    import os
    if not source:
        return "manca la lista"
    kodi = Path.home() / ".var" / "app" / "tv.kodi.Kodi" / "data"          # Kodi da Flatpak
    if not kodi.is_dir():
        kodi = Path.home() / ".kodi"
    d = kodi / "userdata" / "addon_data" / "pvr.iptvsimple"
    try:
        d.mkdir(parents=True, exist_ok=True)
        remote = bool(re.match(r"^https?://", source, re.I))
        from xml.sax.saxutils import escape
        xml = ('<settings version="2">\n'
               '    <setting id="kodi_addon_instance_name">Qube</setting>\n'
               '    <setting id="kodi_addon_instance_enabled">true</setting>\n'
               f'    <setting id="m3uPathType">{1 if remote else 0}</setting>\n'
               f'    <setting id="m3uUrl">{escape(source) if remote else ""}</setting>\n'
               f'    <setting id="m3uPath">{"" if remote else escape(source)}</setting>\n'
               '    <setting id="m3uCache">true</setting>\n'
               '</settings>\n')
        (d / "instance-settings-1.xml").write_text(xml, encoding="utf-8")
        (d / "settings.xml").write_text(xml, encoding="utf-8")         # Kodi 19 (stessi nomi, senza istanze)
        log.info("IPTV: lista passata a Kodi (%s)", d)
        return ""
    except OSError as e:
        return str(e)
