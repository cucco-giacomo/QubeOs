"""Libreria musicale: tag e copertine dei file audio (mutagen), raggruppati per album.

La prima analisi di una cartella grande può richiedere un po'; i risultati restano in
~/.local/share/qube/music_index.json e le copertine in ~/.local/share/qube/music_covers/, quindi
le volte successive si rileggono solo i file nuovi o modificati.
Senza mutagen si usano i nomi di file e cartelle (Artista\\Album\\01 - Titolo.mp3).
"""
import hashlib
import json
import os
import re
from collections import Counter, OrderedDict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter

import log
from library import data_dir

AUDIO_EXT = {".mp3", ".flac", ".wav", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wma", ".aiff", ".aif"}
MAX_TRACKS = 20000
INDEX_VERSION = 2
FOLDER_COVERS = ("cover", "folder", "front", "album", "albumart", "albumartsmall")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_NUM_PREFIX = re.compile(r"^\s*(?:(\d{1,2})[-.](\d{1,3})|(\d{1,3}))\s*[-._)\]]*\s*")


def index_file() -> Path:
    return data_dir() / "music_index.json"


def covers_dir() -> Path:
    d = data_dir() / "music_covers"
    d.mkdir(parents=True, exist_ok=True)
    return d


@dataclass(eq=False)
class Track:
    path: str
    title: str
    artist: str = ""
    album: str = ""
    album_artist: str = ""
    number: int = 0
    disc: int = 0
    year: str = ""
    duration: float = 0.0           # secondi
    cover: str = ""                 # immagine in cache ("" = nessuna)
    added: float = 0.0              # data di modifica del file (per "aggiunti di recente")
    cd: tuple | None = field(default=None, repr=False)   # (unità, traccia) per i brani di un CD audio

    @property
    def album_key(self) -> str:
        folder = str(Path(self.path).parent).casefold()
        if self.album_artist:
            return f"{self.album_artist.casefold()}\0{self.album.casefold()}"
        return f"{self.album.casefold()}\0{folder}"

    @property
    def display_artist(self) -> str:
        return self.artist or self.album_artist


@dataclass(eq=False)
class Album:
    key: str
    title: str
    artist: str
    year: str
    tracks: list
    cover: str = ""

    @property
    def duration(self) -> float:
        return sum(t.duration for t in self.tracks)

    @property
    def added(self) -> float:
        return max((t.added for t in self.tracks), default=0.0)


# --------------------------------------------------------------------------- lettura dei tag

def _first(v) -> str:
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    return str(v).strip() if v is not None else ""


def _num(v) -> int:
    m = re.match(r"\s*(\d+)", _first(v))
    return int(m.group(1)) if m else 0


def guess_from_path(path: Path, root: Path | None = None) -> dict:
    """Tag ricavati da nomi di file e cartelle: Artista\\Album\\01 - Titolo.ext."""
    stem = path.stem
    number = disc = 0
    m = _NUM_PREFIX.match(stem)
    if m and len(stem) > m.end():
        if m.group(3):
            number = int(m.group(3))
        else:
            disc, number = int(m.group(1)), int(m.group(2))
        stem = stem[m.end():]
    artist = ""
    if " - " in stem:
        a, b = stem.split(" - ", 1)
        if a.strip() and b.strip():
            artist, stem = a.strip(), b.strip()
    parent = path.parent
    album = parent.name if root is None or parent != root else ""
    if not artist and root is not None and parent != root and parent.parent != root and parent.parent != parent:
        artist = parent.parent.name
    return {"title": stem.strip() or path.stem, "artist": artist, "album": album, "number": number, "disc": disc}


def _picture_bytes(audio) -> bytes | None:
    """Copertina incorporata nel file (ID3 APIC, FLAC/Ogg picture, MP4 covr, ASF)."""
    try:
        tags = audio.tags
        pics = getattr(audio, "pictures", None)          # FLAC
        if pics:
            front = [p for p in pics if getattr(p, "type", 0) == 3] or list(pics)
            return front[0].data
        if tags is None:
            return None
        if hasattr(tags, "getall"):                       # ID3 (mp3, wav, aiff)
            apic = tags.getall("APIC")
            if apic:
                front = [p for p in apic if getattr(p, "type", 0) == 3] or apic
                return front[0].data
        if "covr" in tags:                                # MP4 / m4a
            return bytes(tags["covr"][0])
        for key in ("metadata_block_picture", "METADATA_BLOCK_PICTURE"):   # Ogg Vorbis / Opus
            if key in tags:
                import base64
                from mutagen.flac import Picture
                return Picture(base64.b64decode(tags[key][0])).data
        if "WM/Picture" in tags:                          # wma
            raw = tags["WM/Picture"][0].value
            # formato: tipo(1) dimensione(4) mime(utf16 \0\0) descrizione(utf16 \0\0) dati
            i = 5
            for _ in range(2):
                while raw[i:i + 2] != b"\0\0":
                    i += 2
                i += 2
            return raw[i:]
    except Exception:
        return None
    return None


def read_tags(path: Path, root: Path | None = None) -> tuple[dict, bytes | None]:
    """(tag, copertina incorporata). Con mutagen se disponibile, altrimenti dai nomi."""
    guess = guess_from_path(path, root)
    try:
        import mutagen
    except ImportError:
        return guess, None
    try:
        audio = mutagen.File(str(path))
        easy = mutagen.File(str(path), easy=True)
    except Exception as e:
        log.warning("Musica: tag illeggibili in %s: %s", path, e)
        return guess, None
    if audio is None:
        return guess, None
    tags = {}
    if easy is not None and easy.tags is not None:
        t = easy.tags
        tags = {
            "title": _first(t.get("title")), "artist": _first(t.get("artist")), "album": _first(t.get("album")),
            "album_artist": _first(t.get("albumartist") or t.get("album artist") or t.get("albumartistsort")),
            "number": _num(t.get("tracknumber")), "disc": _num(t.get("discnumber")),
            "year": _first(t.get("date") or t.get("year"))[:4],
        }
    out = dict(guess, album_artist="", year="")
    for k, v in tags.items():
        if v:
            out[k] = v
    try:
        out["duration"] = float(audio.info.length or 0)
    except AttributeError:
        out["duration"] = 0.0
    return out, _picture_bytes(audio)


def folder_cover(folder: Path) -> str:
    """cover.jpg, folder.jpg… nella cartella dell'album (o la prima immagine se è l'unica)."""
    try:
        images = [p for p in folder.iterdir() if p.suffix.lower() in IMAGE_EXT and p.is_file()]
    except OSError:
        return ""
    for name in FOLDER_COVERS:
        for p in images:
            if p.stem.casefold() == name or p.stem.casefold().startswith(name + "_"):
                return str(p)
    return str(images[0]) if len(images) == 1 else ""


def _save_cover(key: str, data: bytes) -> str:
    dest = covers_dir() / (hashlib.sha1(key.encode("utf-8")).hexdigest()[:20] + ".img")
    if not dest.exists():
        try:
            dest.write_bytes(data)
        except OSError:
            return ""
    return str(dest)


# --------------------------------------------------------------------------- analisi della cartella

def list_audio(folder: str) -> list[Path]:
    out: list[Path] = []
    root = Path(folder)
    if not root.is_dir():
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort(key=str.casefold)
        if len(Path(dirpath).relative_to(root).parts) >= 6:
            dirnames.clear()
        for f in sorted(filenames, key=str.casefold):
            if Path(f).suffix.lower() in AUDIO_EXT:
                out.append(Path(dirpath) / f)
                if len(out) >= MAX_TRACKS:
                    return out
    return out


def _load_index() -> dict:
    try:
        raw = json.loads(index_file().read_text(encoding="utf-8"))
        if raw.get("version") == INDEX_VERSION:
            return raw.get("files", {})
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _save_index(files: dict) -> None:
    try:
        import safefile
        safefile.write_text(index_file(), json.dumps({"version": INDEX_VERSION, "files": files}, ensure_ascii=False))
    except OSError as e:
        log.warning("Musica: indice non salvato: %s", e)


import threading as _threading
import time as _time

_preload_lock = _threading.Lock()
_preloaded: dict = {}          # cartella -> (quando, brani): analisi fatta in anticipo dopo l'avvio


def preload(folder: str) -> None:
    """Analizza la libreria in background subito dopo l'avvio: aprendo Musica è già pronta."""
    with _preload_lock:
        if folder in _preloaded:
            return
        t = _time.perf_counter()
        try:
            tracks = scan(folder)
        except Exception as e:
            log.warning("Musica: analisi anticipata di %s non riuscita: %s", folder, e)
            return
        _preloaded[folder] = (_time.monotonic(), tracks)
        log.info("Musica: libreria pronta in anticipo (%d brani in %.1f s)", len(tracks), _time.perf_counter() - t)


def take_preloaded(folder: str, max_age: float = 600.0):
    """I brani analizzati in anticipo (aspetta se l'analisi è ancora in corso), o None."""
    with _preload_lock:
        entry = _preloaded.pop(folder, None)
    if entry is None or _time.monotonic() - entry[0] > max_age:
        return None
    return entry[1]


def scan(folder: str, progress=None, cancelled=lambda: False, use_index: bool = True) -> list[Track]:
    """Tutti i brani della cartella con i loro tag. `progress(fatti, totale)` durante l'analisi.
    use_index=False (dischi): non legge né aggiorna l'indice della libreria."""
    root = Path(folder)
    paths = list_audio(folder)
    old = _load_index() if use_index else {}
    files: dict = {}
    tracks: list[Track] = []
    album_covers: dict[str, str] = {}
    folder_covers: dict[str, str] = {}
    changed = False
    import time
    for i, p in enumerate(paths):
        if cancelled():
            return []
        if progress and i % 25 == 0:
            progress(i, len(paths))
        if i % 8 == 0:
            time.sleep(0)          # cede il passo all'interfaccia (lettura dei tag: tutto Python, nel thread)
        sp = str(p)
        try:
            st = p.stat()
        except OSError:
            continue
        sig = [int(st.st_mtime), st.st_size]
        entry = old.get(sp)
        if entry and entry[0] == sig and (not entry[1].get("cover") or Path(entry[1]["cover"]).exists()):
            tags = entry[1]
        else:
            changed = True
            tags, pic = read_tags(p, root)
            t = Track(sp, **{k: v for k, v in tags.items() if k in Track.__dataclass_fields__})
            key = t.album_key
            if key not in album_covers:
                cover = _save_cover(key, pic) if pic else ""
                if not cover:
                    d = str(p.parent)
                    if d not in folder_covers:
                        folder_covers[d] = folder_cover(p.parent) if p.parent != root else ""
                    cover = folder_covers[d]
                album_covers[key] = cover
            tags["cover"] = album_covers[key]
        files[sp] = [sig, tags]
        t = Track(sp, **{k: v for k, v in tags.items() if k in Track.__dataclass_fields__})
        t.added = float(sig[0])
        tracks.append(t)
    if use_index and (changed or len(files) != len(old)):
        _save_index({**{k: v for k, v in old.items() if not k.startswith(str(root))}, **files})
    if progress:
        progress(len(paths), len(paths))
    return tracks


def group(tracks: list[Track]) -> list[Album]:
    """Brani -> album, ordinati per artista e titolo; dentro l'album per disco e numero."""
    by_key: "OrderedDict[str, list[Track]]" = OrderedDict()
    for t in tracks:
        by_key.setdefault(t.album_key, []).append(t)
    albums = []
    for key, items in by_key.items():
        items.sort(key=lambda t: (t.disc or 1, t.number or 9999, t.title.casefold()))
        first = items[0]
        title = first.album or "Senza album"
        artist = first.album_artist
        if not artist:
            names = Counter(t.artist for t in items if t.artist)
            if len(names) > 2 and names.most_common(1)[0][1] < len(items) * 0.6:
                artist = "Artisti vari"
            else:
                artist = names.most_common(1)[0][0] if names else ""
        cover = next((t.cover for t in items if t.cover), "")
        year = next((t.year for t in items if t.year), "")
        albums.append(Album(key, title, artist, year, items, cover))
    albums.sort(key=lambda a: (a.title == "Senza album", a.artist.casefold() or "￿", a.year, a.title.casefold()))
    return albums


# --------------------------------------------------------------------------- copertine

def placeholder(title: str, artist: str, size: int, label: bool = True) -> QImage:
    """Copertina generata per gli album senza immagine: colore dal nome, nota musicale e titolo."""
    import icons
    import theme
    h = int(hashlib.md5((artist + title).encode("utf-8")).hexdigest()[:6], 16)
    c1 = QColor.fromHsv(h % 360, 120, 150)
    c2 = QColor.fromHsv((h % 360 + 40) % 360, 160, 70)
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
    g = QLinearGradient(0, 0, size, size)
    g.setColorAt(0, c1)
    g.setColorAt(1, c2)
    p.fillRect(img.rect(), g)
    s = size * 0.34
    p.setOpacity(0.85)
    p.drawPixmap(QRectF((size - s) / 2, size * 0.2 if label else (size - s) / 2 - size * 0.06, s, s).toRect(),
                 icons.pixmap("music", "#ffffff", int(s)))
    p.setOpacity(1)
    if not label:
        p.end()
        return img
    f = QFont(theme.font_px(max(8, int(size * 0.075)), QFont.Bold))
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 235))
    m = size * 0.08
    p.drawText(QRectF(m, size * 0.62, size - 2 * m, size * 0.2), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
               QFontMetrics(f).elidedText(title, Qt.ElideRight, int((size - 2 * m) * 1.8)))
    p.end()
    return img



_image_cache: "OrderedDict[tuple, QImage]" = OrderedDict()
_image_bytes = 0
IMAGE_BUDGET = 48 << 20            # memoria massima per le copertine (prima: 400 immagini a piena risoluzione)


def _read_cover(path: str, size: int) -> QImage:
    """Legge la copertina già ridotta (le foto da 3000 px si decodificano a una frazione del costo)."""
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QImageReader
    r = QImageReader(path)
    r.setAutoTransform(True)
    s = r.size()
    if s.isValid() and s.width() > 0 and s.height() > 0:
        limit = size * 2 if size else 1600
        short = min(s.width(), s.height()) if size else max(s.width(), s.height())
        if short > limit:
            k = limit / short
            r.setScaledSize(QSize(max(1, round(s.width() * k)), max(1, round(s.height() * k))))
    return r.read()


def cover_image(path: str, size: int = 0) -> QImage:
    """Copertina (eventualmente ridotta a `size` px); QImage nulla se manca."""
    global _image_bytes
    if not path:
        return QImage()
    key = (path, size)
    img = _image_cache.get(key)
    if img is not None:
        _image_cache.move_to_end(key)
        return img
    img = _read_cover(path, size)
    if not img.isNull() and size:
        img = img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        if img.width() != img.height():
            s = min(img.width(), img.height())
            img = img.copy((img.width() - s) // 2, (img.height() - s) // 2, s, s)
    _image_cache[key] = img
    _image_bytes += img.sizeInBytes()
    while len(_image_cache) > 1 and (len(_image_cache) > 400 or _image_bytes > IMAGE_BUDGET):
        _, old = _image_cache.popitem(last=False)
        _image_bytes -= old.sizeInBytes()
    return img


# --------------------------------------------------------------------------- ascolti e consigli

def stats_file() -> Path:
    return data_dir() / "music_stats.json"


class Stats:
    """Quante volte e quando è stato ascoltato ogni brano (percorso -> [ascolti, ultimo])."""

    def __init__(self):
        try:
            self.data = json.loads(stats_file().read_text(encoding="utf-8"))
            if not isinstance(self.data, dict):
                self.data = {}
        except (OSError, ValueError):
            self.data = {}

    def record(self, t: Track, when: float) -> None:
        if t.cd:
            return
        plays, _ = self.data.get(t.path, [0, 0])
        self.data[t.path] = [plays + 1, when]
        try:
            import safefile
            safefile.write_text(stats_file(), json.dumps(self.data, ensure_ascii=False))
        except OSError:
            pass

    def plays(self, t: Track) -> int:
        return self.data.get(t.path, [0, 0])[0]

    def last(self, t: Track) -> float:
        return self.data.get(t.path, [0, 0])[1]


@dataclass
class Recommendation:
    albums: list            # album consigliati, dal più adatto
    reasons: dict           # album.key -> motivo
    tracks: list            # scaletta del mix
    title: str
    subtitle: str


def recommend(albums: list, stats: Stats, now: float, rng=None, size: int = 30) -> Recommendation | None:
    """Mix dalla libreria: artisti che ascolti di più, album nuovi, album non ascoltati da un po',
    e un po' di casualità (senza ascolti registrati è soprattutto casuale)."""
    import math
    import random
    rng = rng or random.Random()
    albums = [a for a in albums if a.tracks]
    if not albums:
        return None
    artist_plays: Counter = Counter()
    for a in albums:
        for t in a.tracks:
            artist_plays[(t.artist or a.artist).casefold()] += stats.plays(t)
    top_artist = max(artist_plays.values(), default=0) or 1
    newest = max(a.added for a in albums) or now
    scored = []
    for a in albums:
        plays = sum(stats.plays(t) for t in a.tracks)
        last = max((stats.last(t) for t in a.tracks), default=0)
        affinity = artist_plays[a.artist.casefold()] / top_artist if a.artist else 0.0
        fresh = math.exp(-max(0.0, newest - a.added) / (30 * 86400)) if a.added else 0.0
        days = (now - last) / 86400 if last else None
        score = rng.random() * 0.9
        reason = "Da scoprire"
        candidates = []
        if affinity > 0 and plays < 50:
            candidates.append((1.2 * affinity, f"Perché ascolti {a.artist}"))
        if plays == 0 and fresh > 0.2:
            candidates.append((0.9 * fresh, "Aggiunto di recente"))
        if days is not None and days > 14:
            candidates.append((0.7, "Non lo ascolti da un po'"))
        if plays == 0 and not candidates:
            candidates.append((0.35, "Da scoprire"))
        if candidates:
            bonus, reason = max(candidates)
            score += bonus
        if days is not None and days < 1:
            score -= 1.0                             # appena ascoltato: meglio altro
        scored.append((score, a, reason))
    scored.sort(key=lambda x: -x[0])
    chosen = [a for _, a, _ in scored[:8]]
    reasons = {a.key: r for _, a, r in scored}
    # scaletta: qualche brano da ciascun album scelto, alternati
    pools = []
    for a in chosen:
        tr = list(a.tracks)
        rng.shuffle(tr)
        pools.append(tr[:max(2, size // max(1, len(chosen)))])
    tracks = []
    while any(pools) and len(tracks) < size:
        for pool in pools:
            if pool and len(tracks) < size:
                tracks.append(pool.pop())
    artists = []
    for a in chosen:
        if a.artist and a.artist not in artists and a.artist != "Artisti vari":
            artists.append(a.artist)
    if not any(stats.plays(t) for a in albums for t in a.tracks):
        title, subtitle = "Mix a sorpresa", "Brani scelti a caso dalla tua libreria"
    else:
        title = "Mix per te"
        import i18n
        names = ", ".join(artists[:3])
        subtitle = (i18n.trf("Con {} e altri", names) if len(artists) > 3 else i18n.trf("Con {}", names)) \
            if artists else reasons.get(chosen[0].key, "")
    return Recommendation(chosen, reasons, tracks, title, subtitle)


# --------------------------------------------------------------------------- playlist

def playlists_file() -> Path:
    return data_dir() / "playlists.json"


class Playlists:
    """Playlist dell'utente: [{id, name, tracks: [percorsi], created}] in playlists.json."""

    def __init__(self):
        try:
            data = json.loads(playlists_file().read_text(encoding="utf-8"))
            self.items = [p for p in data if isinstance(p, dict) and p.get("id")] if isinstance(data, list) else []
        except (OSError, ValueError):
            self.items = []

    def save(self) -> None:
        try:
            import safefile
            safefile.write_text(playlists_file(), json.dumps(self.items, ensure_ascii=False, indent=1))
        except OSError as e:
            log.warning("Playlist non salvate: %s", e)

    def get(self, pid: str) -> dict | None:
        return next((p for p in self.items if p["id"] == pid), None)

    def create(self, name: str, paths: list[str] | None = None) -> dict:
        import time
        import uuid
        p = {"id": uuid.uuid4().hex[:12], "name": name.strip() or "Nuova playlist", "tracks": list(paths or []),
             "created": time.time()}
        self.items.append(p)
        self.save()
        return p

    def add(self, pid: str, paths: list[str]) -> int:
        """Aggiunge i brani (senza doppioni). Restituisce quanti ne sono stati aggiunti."""
        p = self.get(pid)
        if p is None:
            return 0
        new = [x for x in paths if x not in p["tracks"]]
        p["tracks"].extend(new)
        self.save()
        return len(new)

    def remove_at(self, pid: str, index: int) -> None:
        p = self.get(pid)
        if p is not None and 0 <= index < len(p["tracks"]):
            del p["tracks"][index]
            self.save()

    def move(self, pid: str, index: int, step: int) -> int:
        p = self.get(pid)
        if p is None:
            return index
        j = index + step
        if 0 <= index < len(p["tracks"]) and 0 <= j < len(p["tracks"]):
            t = p["tracks"]
            t[index], t[j] = t[j], t[index]
            self.save()
            return j
        return index

    def rename(self, pid: str, name: str) -> None:
        p = self.get(pid)
        if p is not None and name.strip():
            p["name"] = name.strip()
            self.save()

    def delete(self, pid: str) -> None:
        self.items = [p for p in self.items if p["id"] != pid]
        self.save()

    def resolve(self, pid: str, library: list[Track]) -> list[Track]:
        """Brani della playlist presenti nella libreria (nell'ordine della playlist)."""
        p = self.get(pid)
        if p is None:
            return []
        by_path = {t.path: t for t in library}
        return [by_path[x] for x in p["tracks"] if x in by_path]


def to_dict(t: Track) -> dict:
    d = asdict(t)
    d.pop("cd", None)
    return d
