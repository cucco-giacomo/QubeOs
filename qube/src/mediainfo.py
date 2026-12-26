"""Informazioni e copertine da internet per i dischi inseriti.

CD audio (dopo MusicBrainz, in cdaudio.lookup):
- gnudb.org (l'erede di freedb/CDDB): titolo, artista, anno e titoli delle tracce dal TOC del disco;
- copertina: Cover Art Archive (se c'è la release MusicBrainz), altrimenti la ricerca album di iTunes.

DVD video (dall'etichetta del disco, es. "THE_MATRIX_D1" -> "The Matrix"):
- ricerca film di iTunes (locandina grande, anno, genere, trama, in italiano);
- se non trova niente, Wikipedia (italiana, poi inglese): immagine della voce e descrizione.

Tutto senza chiavi o account; risultati in cache (cartella dati di Qube) e nessun errore se manca la rete.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import log

UA = "Qube/2.10 ( media center; https://github.com/ )"
ITUNES = "https://itunes.apple.com/search?"
GNUDB = "https://gnudb.gnudb.org/~cddb/cddb.cgi?"
RETRY_S = 24 * 3600                       # un risultato vuoto si riprova dopo un giorno


def _get(url: str, timeout: float = 12.0, accept: str = "application/json") -> bytes:
    import net
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with net.urlopen(req, timeout=timeout) as r:
        return r.read()


def _json(url: str, timeout: float = 12.0):
    return json.loads(_get(url, timeout).decode("utf-8", "replace"))


def _cache_dir() -> Path:
    from library import data_dir
    d = data_dir() / "media_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache(key: str) -> Path:
    return _cache_dir() / (re.sub(r"[^A-Za-z0-9._-]", "_", key)[:120] + ".json")


def _save_image(key: str, data: bytes) -> str:
    import musiclib
    return musiclib._save_cover(key, data)


def _big_artwork(url: str) -> str:
    """Gli indirizzi delle immagini di iTunes finiscono con 100x100bb.jpg: si chiede la versione grande."""
    return re.sub(r"/\d+x\d+(bb)?\.(jpg|png)$", r"/1000x1000bb.\2", url)


# --------------------------------------------------------------------------- CD audio

def cddb_id(tracks: list, leadout: int) -> tuple[str, list[int], int]:
    """Disc ID di freedb/CDDB: (id esadecimale, offset dei brani in frame, durata in secondi)."""
    offsets = [t.lba + 150 for t in tracks]

    def digits(n):
        return sum(int(c) for c in str(n))
    n = sum(digits(o // 75) for o in offsets)
    total = (leadout + 150) // 75 - offsets[0] // 75
    did = ((n % 0xFF) << 24) | (total << 8) | len(tracks)
    return f"{did:08x}", offsets, (leadout + 150) // 75


def gnudb_lookup(tracks: list, leadout: int) -> dict | None:
    """{title, artist, year, titles{n: titolo}} da gnudb, o None."""
    did, offsets, secs = cddb_id(tracks, leadout)
    hello = urllib.parse.quote("qube localhost Qube 2.10")
    q = f"cmd=cddb+query+{did}+{len(offsets)}+{'+'.join(map(str, offsets))}+{secs}&hello={hello}&proto=6"
    text = _get(GNUDB + q, accept="text/plain").decode("utf-8", "replace")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return None
    code = lines[0][:3]
    if code == "200":
        parts = lines[0].split(" ", 3)
        cat, rid = parts[1], parts[2]
    elif code in ("210", "211") and len(lines) > 1 and lines[1] != ".":
        parts = lines[1].split(" ", 2)
        cat, rid = parts[0], parts[1]
    else:
        return None
    text = _get(GNUDB + f"cmd=cddb+read+{cat}+{rid}&hello={hello}&proto=6", accept="text/plain") \
        .decode("utf-8", "replace")
    fields: dict = {}
    for ln in text.splitlines():
        if "=" in ln and not ln.startswith("#"):
            k, v = ln.split("=", 1)
            fields[k.strip()] = fields.get(k.strip(), "") + v.rstrip("\r")
    dtitle = fields.get("DTITLE", "")
    artist, _, album = dtitle.partition(" / ")
    if not album:
        artist, album = "", dtitle
    out = {"title": album.strip(), "artist": artist.strip(), "year": fields.get("DYEAR", "").strip(), "titles": {}}
    for i, t in enumerate(tracks):
        name = fields.get(f"TTITLE{i}", "").strip()
        if name:
            out["titles"][t.number] = name
    return out if out["title"] else None


def album_cover(artist: str, album: str) -> bytes | None:
    """Copertina dell'album dalla ricerca di iTunes (la più somigliante per artista e titolo)."""
    if not album:
        return None
    term = urllib.parse.quote(f"{artist} {album}".strip())
    data = _json(f"{ITUNES}term={term}&entity=album&limit=10&country=IT")
    best, best_score = None, -1
    for r in data.get("results") or []:
        score = _similar(album, r.get("collectionName", "")) * 2 + _similar(artist, r.get("artistName", ""))
        if score > best_score and r.get("artworkUrl100"):
            best, best_score = r, score
    if best is None or best_score < 1.2:
        return None
    return _get(_big_artwork(best["artworkUrl100"]), timeout=20, accept="image/*")


def _norm(s: str) -> str:
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s.lower())
    return re.sub(r"[^a-z0-9àèéìòù]+", " ", s).strip()


def _similar(a: str, b: str) -> float:
    """0..1: quante parole di a ci sono in b."""
    wa, wb = set(_norm(a).split()), set(_norm(b).split())
    if not wa:
        return 0.0
    return len(wa & wb) / len(wa)


def enrich_cd(info, leadout: int) -> bool:
    """Completa un DiscInfo che MusicBrainz non conosce (gnudb) e trova la copertina se manca (iTunes).
    Restituisce True se ha aggiunto qualcosa."""
    changed = False
    if not info.title:
        try:
            g = gnudb_lookup(info.tracks, leadout)
        except Exception as e:                     # noqa: BLE001
            log.info("CD: gnudb non disponibile: %s", e)
            g = None
        if g:
            info.title, info.artist, info.year = g["title"], g["artist"], info.year or g["year"]
            info.titles.update({k: v for k, v in g["titles"].items() if not info.titles.get(k)})
            log.info("CD %s: gnudb «%s – %s»", info.disc_id, info.artist, info.title)
            changed = True
    if info.title and not (info.cover and Path(info.cover).exists()):
        try:
            img = album_cover(info.artist, info.title)
        except Exception as e:                     # noqa: BLE001
            log.info("CD: copertina da iTunes non disponibile: %s", e)
            img = None
        if img:
            info.cover = _save_image(f"cd-itunes:{info.artist}|{info.title}", img)
            log.info("CD %s: copertina trovata (iTunes)", info.disc_id)
            changed = True
    return changed


# --------------------------------------------------------------------------- DVD video

NOISE = re.compile(r"\b(disc|disco|dvd|d\d|cd\d?|side [ab]|pal|ntsc|ws|fs|16x9|4x3|widescreen|fullscreen|"
                   r"special edition|edizione speciale|se|ita|eng|r2|r1)\b", re.I)


def clean_label(label: str) -> str:
    """"THE_MATRIX_D1" -> "The Matrix"."""
    s = re.sub(r"[_.\-]+", " ", label or "")
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)             # TheMatrix -> The Matrix
    s = NOISE.sub(" ", s)
    s = re.sub(r"\s+\d{1,2}$", "", s.strip())               # "Film 2" del cofanetto: si tiene, ma "… 1" no
    s = re.sub(r"\s+", " ", s).strip()
    return s.title() if s.isupper() or s.islower() else s


def movie_lookup(label: str) -> dict | None:
    """{title, year, genre, overview, poster(bytes)} per l'etichetta di un DVD, o None."""
    q = clean_label(label)
    if len(q) < 2:
        return None
    try:
        data = _json(f"{ITUNES}term={urllib.parse.quote(q)}&media=movie&entity=movie&limit=8&country=IT&lang=it_it")
        best, score = None, 0.0
        for r in data.get("results") or []:
            sc = _similar(q, r.get("trackName", ""))
            if sc > score:
                best, score = r, sc
        if best is not None and score >= 0.6:
            poster = None
            if best.get("artworkUrl100"):
                try:
                    poster = _get(_big_artwork(best["artworkUrl100"]), timeout=20, accept="image/*")
                except Exception:                  # noqa: BLE001
                    poster = None
            return {"title": best.get("trackName", q), "year": (best.get("releaseDate") or "")[:4],
                    "genre": best.get("primaryGenreName", ""),
                    "overview": best.get("longDescription") or best.get("shortDescription") or "",
                    "poster": poster}
    except Exception as e:                         # noqa: BLE001
        log.info("DVD: ricerca iTunes non riuscita: %s", e)
    for lang in ("it", "en"):
        try:
            api = (f"https://{lang}.wikipedia.org/w/api.php?action=query&format=json&generator=search"
                   f"&gsrsearch={urllib.parse.quote(q + ' film')}&gsrlimit=1&prop=pageimages|description"
                   f"&piprop=original&redirects=1")
            pages = (_json(api).get("query") or {}).get("pages") or {}
            for p in pages.values():
                if _similar(q, p.get("title", "")) < 0.5:
                    continue
                poster = None
                src = (p.get("original") or {}).get("source")
                if src:
                    try:
                        poster = _get(src, timeout=20, accept="image/*")
                    except Exception:              # noqa: BLE001
                        poster = None
                m = re.search(r"(19|20)\d\d", p.get("description", ""))
                return {"title": re.sub(r"\s*\((film|\d{4}).*?\)$", "", p.get("title", q)),
                        "year": m.group(0) if m else "", "genre": "", "overview": p.get("description", ""),
                        "poster": poster}
        except Exception as e:                     # noqa: BLE001
            log.info("DVD: Wikipedia (%s) non disponibile: %s", lang, e)
    return None


def enrich_dvd(disc) -> bool:
    """Titolo vero, anno, trama e locandina di un DVD video (DataDisc), con cache. True se trovati."""
    if not getattr(disc, "label", ""):
        return False
    cache = _cache("dvd-" + disc.disc_id)
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        if c.get("title") or time.time() - c.get("checked", 0) < RETRY_S:
            _apply_dvd(disc, c)
            return bool(c.get("title"))
    except (OSError, ValueError):
        pass
    found = movie_lookup(disc.label)
    c = {"checked": time.time()}
    if found:
        c.update({k: found[k] for k in ("title", "year", "genre", "overview")})
        if found.get("poster"):
            c["cover"] = _save_image("dvd:" + disc.disc_id, found["poster"])
        log.info("DVD %s: «%s» (%s)%s", disc.label, c["title"], c.get("year") or "?",
                 " con locandina" if c.get("cover") else "")
    else:
        log.info("DVD %s: nessuna informazione trovata", disc.label)
    try:
        cache.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    _apply_dvd(disc, c)
    return bool(found)


def _apply_dvd(disc, c: dict):
    disc.online_title = c.get("title", "")
    disc.year = c.get("year", "")
    disc.genre = c.get("genre", "")
    disc.overview = c.get("overview", "")
    cover = c.get("cover", "")
    disc.poster = cover if cover and Path(cover).exists() else ""
