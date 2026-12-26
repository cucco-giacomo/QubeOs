"""CD audio su Qube OS: lettura dell'indice (TOC), riproduzione diretta e importazione nella libreria.

- Le tracce si leggono in digitale (IOCTL_CDROM_RAW_READ, settori da 2352 byte: PCM 44,1 kHz 16 bit stereo).
- Le tracce si leggono con le richieste del driver CD di Linux (/dev/sr0: CDROMREADTOCENTRY, CDROMREADAUDIO).
- Titoli, artista e copertina arrivano da MusicBrainz / Cover Art Archive tramite il disc ID del CD;
  senza connessione le tracce si chiamano "Traccia 1, 2…".
- L'importazione salva le tracce in FLAC (o WAV) con i tag in Musica/Artista/Album/.
"""
import base64
import hashlib
import json
import re
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import log
import net
from library import data_dir

SECTOR = 2352                      # byte per settore audio
FRAMES_PER_SEC = 75                # settori al secondo
CHUNK = 20                         # settori per lettura (< 64 KB, il limite di molte unità)
DATA_TRACK = 0x04
SESSION_GAP = 11400                # settori tra la sessione audio e quella dati (CD Extra)
USER_AGENT = "Qube/2.6 ( game launcher with music player )"
MB_URL = "https://musicbrainz.org/ws/2/discid/"
CAA_URL = "https://coverartarchive.org/release/{}/front-500"


# --------------------------------------------------------------------------- indice del disco

@dataclass
class TocTrack:
    number: int
    lba: int                       # primo settore
    sectors: int
    audio: bool = True

    @property
    def seconds(self) -> float:
        return self.sectors / FRAMES_PER_SEC


@dataclass
class DiscInfo:
    drive: str                     # "/dev/sr0"
    disc_id: str
    tracks: list                   # TocTrack, solo audio
    title: str = ""
    artist: str = ""
    year: str = ""
    titles: dict = field(default_factory=dict)      # numero -> titolo
    artists: dict = field(default_factory=dict)     # numero -> artista (compilation)
    cover: str = ""
    release_id: str = ""
    booklet: list = field(default_factory=list)      # pagine del libretto (indirizzi del Cover Art Archive)

    @property
    def label(self) -> str:
        return self.title or "CD audio"

    def track_title(self, n: int) -> str:
        return self.titles.get(n) or self.titles.get(str(n)) or f"Traccia {n}"

    def to_tracks(self):
        """Brani per il lettore (musiclib.Track con cd=(unità, numero))."""
        from musiclib import Track
        out = []
        for t in self.tracks:
            out.append(Track(path=f"cd://{self.drive}/{t.number}", title=self.track_title(t.number),
                             artist=self.artists.get(t.number) or self.artists.get(str(t.number)) or self.artist,
                             album=self.label, album_artist=self.artist, number=t.number, year=self.year,
                             duration=t.seconds, cover=self.cover, cd=(self.drive, t.number)))
        return out


def disc_id(first: int, last: int, leadout: int, offsets: list[int]) -> str:
    """Disc ID di MusicBrainz (offset in settori, già comprensivi dei 150 iniziali)."""
    sha = hashlib.sha1()
    sha.update(b"%02X" % first)
    sha.update(b"%02X" % last)
    sha.update(b"%08X" % leadout)
    for i in range(99):
        sha.update(b"%08X" % (offsets[i] if i < len(offsets) else 0))
    return base64.b64encode(sha.digest()).decode().translate(str.maketrans("+/=", "._-"))


def toc_from_entries(entries: list[tuple[int, int, bool]], leadout_lba: int) -> tuple[list[TocTrack], str, str]:
    """(tracce audio, disc ID, stringa toc per MusicBrainz) da [(numero, lba, audio)] e lead-out."""
    audio = [e for e in entries if e[2]]
    if not audio:
        return [], "", ""
    tracks = []
    for i, (n, lba, is_audio) in enumerate(entries):
        end = entries[i + 1][1] if i + 1 < len(entries) else leadout_lba
        if is_audio and i + 1 < len(entries) and not entries[i + 1][2]:
            end -= SESSION_GAP                    # CD Extra: fine dell'ultima traccia audio
        if is_audio:
            tracks.append(TocTrack(n, lba, max(0, end - lba)))
    first, last = audio[0][0], audio[-1][0]
    lead = tracks[-1].lba + tracks[-1].sectors + 150
    offsets = [t.lba + 150 for t in tracks]
    did = disc_id(first, last, lead, offsets)
    toc = " ".join(str(x) for x in [first, last, lead] + offsets)
    return tracks, did, toc


# --------------------------------------------------------------------------- accesso all'unità (Linux)

import ctypes
import fcntl
import os

CDROMREADTOCHDR, CDROMREADTOCENTRY, CDROMREADAUDIO, CDROM_SELECT_SPEED = 0x5305, 0x5306, 0x530E, 0x5322
CDROM_LBA, CDROM_LEADOUT = 0x01, 0xAA


class _TocHdr(ctypes.Structure):
    _fields_ = [("start", ctypes.c_ubyte), ("end", ctypes.c_ubyte)]


class _TocEntry(ctypes.Structure):
    _fields_ = [("track", ctypes.c_ubyte), ("adr_ctrl", ctypes.c_ubyte), ("format", ctypes.c_ubyte),
                ("_pad", ctypes.c_ubyte), ("lba", ctypes.c_int), ("datamode", ctypes.c_ubyte)]


class _ReadAudio(ctypes.Structure):
    _fields_ = [("lba", ctypes.c_int), ("addr_format", ctypes.c_ubyte), ("nframes", ctypes.c_int),
                ("buf", ctypes.c_void_p)]


def cd_drives() -> list[str]:
    """Unità CD/DVD ("/dev/sr0")."""
    return sorted(str(p) for p in Path("/dev").glob("sr[0-9]*"))


_MAX_READ: dict = {}                      # unità -> settori per lettura accettati
_LAYOUT: dict = {}                        # unità -> byte per settore restituiti (2352, o 2368 col sottocodice)


class CdReader:
    """Accesso in lettura a un'unità CD (/dev/srN)."""

    def __init__(self, drive: str):
        self.drive = drive
        self.handle = None
        self.handle = os.open(drive, os.O_RDONLY | os.O_NONBLOCK)
        self._lock = threading.Lock()

    def close(self):
        if self.handle is not None:
            os.close(self.handle)
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def set_speed(self, x: int) -> bool:
        """Velocità di lettura: x volte quella del CD audio, 0 = massima (più lenta = più silenziosa)."""
        try:
            fcntl.ioctl(self.handle, CDROM_SELECT_SPEED, int(x))
            log.info("CD %s: velocità %s", self.drive, f"{x}x" if x > 0 else "massima")
            return True
        except OSError as e:
            log.info("CD %s: velocità non cambiata (%s)", self.drive, e)
            return False

    def toc(self) -> tuple[list[tuple[int, int, bool]], int]:
        hdr = _TocHdr()
        try:
            fcntl.ioctl(self.handle, CDROMREADTOCHDR, hdr)
        except OSError as e:
            raise OSError(e.errno, "Nessun disco") from e
        entries, leadout = [], 0
        for n in list(range(hdr.start, hdr.end + 1)) + [CDROM_LEADOUT]:
            e = _TocEntry(track=n, format=CDROM_LBA)
            fcntl.ioctl(self.handle, CDROMREADTOCENTRY, e)
            if n == CDROM_LEADOUT:
                leadout = e.lba
            else:
                ctrl = e.adr_ctrl >> 4
                entries.append((n, e.lba, not (ctrl & DATA_TRACK)))
        return entries, leadout

    def read_once(self, lba: int, count: int):
        """Una sola lettura di `count` settori audio, senza tentativi. None se fallisce."""
        buf = ctypes.create_string_buffer(count * SECTOR)
        req = _ReadAudio(lba=lba, addr_format=CDROM_LBA, nframes=count, buf=ctypes.addressof(buf))
        with self._lock:
            try:
                fcntl.ioctl(self.handle, CDROMREADAUDIO, req)
            except OSError:
                return None
        return buf.raw

    def max_read(self, lba: int) -> int:
        """Quanti settori si possono chiedere in un colpo solo (meno comandi = meno giunture)."""
        if getattr(self, "_max_read", 0):
            return self._max_read
        if self.drive in _MAX_READ:               # già provato (ogni brano apre l'unità di nuovo)
            self._max_read = _MAX_READ[self.drive]
            return self._max_read
        self._max_read = CHUNK
        for n in (54, 40, 27):                  # 127 KB, 94 KB, 63 KB
            try:
                if self.read_once(lba, n) is not None:
                    self._max_read = n
                    break
            except Exception:                   # noqa: BLE001
                pass
        log.info("CD %s: letture da %d settori", self.drive, self._max_read)
        _MAX_READ[self.drive] = self._max_read
        return self._max_read

    # --- unità che aggiungono il sottocodice
    # Alcune unità (firmware difettoso) a ogni settore audio attaccano i 16 byte del sottocodice Q, anche
    # se si chiedono solo i 2352 byte dell'audio: i dati arrivano come record da 2368 byte. Letti come
    # settori da 2352 si sente un "clic" ogni settore (4 campioni di sottocodice) e alla fine di ogni
    # lettura manca un pezzo di audio. Si riconoscono perché nei 16 byte c'è la posizione sul disco.
    QSIZE = 16

    def _q_matches(self, q: bytes, lba: int) -> bool:
        def bcd(b):
            return (b >> 4) * 10 + (b & 15) if (b >> 4) < 10 and (b & 15) < 10 else -1
        if len(q) < 10:
            return False
        want = lba + 150
        for conv in (bcd, lambda b: b):
            m, sec, f = conv(q[7]), conv(q[8]), conv(q[9])
            if m < 0 or sec < 0 or f < 0 or sec >= 60 or f >= 75:
                continue
            if abs((m * 60 + sec) * 75 + f - want) <= 2:
                return True
        return False

    def layout(self, lba: int) -> int:
        """Byte per settore che l'unità restituisce davvero: 2352, o 2368 con il sottocodice Q."""
        if getattr(self, "_layout", 0):
            return self._layout
        if self.drive in _LAYOUT:
            self._layout = _LAYOUT[self.drive]
            return self._layout
        self._layout = SECTOR
        try:
            raw = self.read_once(lba, 4)
            if raw is not None and all(self._q_matches(raw[k * 2368 + SECTOR:(k + 1) * 2368], lba + k)
                                       for k in range(3)):
                self._layout = SECTOR + self.QSIZE
                log.info("CD %s: l'unità aggiunge il sottocodice a ogni settore audio: lo tolgo", self.drive)
        except Exception as e:                    # noqa: BLE001
            log.info("CD %s: formato dei settori non verificato: %s", self.drive, e)
        _LAYOUT[self.drive] = self._layout
        return self._layout

    def read(self, lba: int, count: int) -> bytes:
        """`count` settori audio a partire da `lba` (con tre tentativi per blocco)."""
        if self.layout(lba) != SECTOR:
            return self._read_records(lba, count)
        out = bytearray()
        pos, left = lba, count
        while left > 0:
            n = min(getattr(self, "_max_read", 0) or CHUNK, left)
            data = self._raw(pos, n)
            out += data + bytes(n * SECTOR - len(data))
            pos += n
            left -= n
        return bytes(out)

    def _raw(self, pos: int, n: int) -> bytes:
        for attempt in range(3):
            data = self.read_once(pos, n)
            if data is not None:
                return data
        log.warning("CD %s: settori %d-%d illeggibili, sostituiti da silenzio", self.drive, pos, pos + n)
        return b""

    def _read_records(self, lba: int, count: int) -> bytes:
        """Lettura delle unità a record da 2368 byte: si chiede qualche settore in più (i record sono più
        lunghi dei settori) e da ogni record si tiene solo l'audio."""
        rec = SECTOR + self.QSIZE
        limit = getattr(self, "_max_read", 0) or CHUNK
        out = bytearray()
        pos, left = lba, count
        while left > 0:
            n = max(1, min(left, (limit * SECTOR) // rec - 1))       # record interi che stanno nella lettura
            m = -(-(n * rec) // SECTOR)                               # settori da chiedere
            data = self._raw(pos, m)
            got = 0
            for k in range(n):
                piece = data[k * rec:k * rec + SECTOR]
                if len(piece) < SECTOR:
                    break
                out += piece
                got += 1
            if got < n:                                # fine del disco o errore: silenzio
                out += bytes((n - got) * SECTOR)
            pos += n
            left -= n
        return bytes(out)


# --------------------------------------------------------------------------- metadati (MusicBrainz)

def _cache_file(did: str) -> Path:
    d = data_dir() / "cd_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d / (re.sub(r"[^A-Za-z0-9._-]", "_", did) + ".json")


def _get(url: str, timeout=10.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with net.urlopen(req, timeout=timeout) as r:
        return r.read()


def _credit(ac) -> str:
    return "".join(f"{c.get('name', '')}{c.get('joinphrase', '')}" for c in (ac or [])).strip()


def apply_release(info: DiscInfo, data: dict) -> bool:
    """Riempie titolo, artista e titoli delle tracce da una risposta di MusicBrainz."""
    releases = data.get("releases") or []
    if not releases:
        return False
    best, medium = None, None
    for rel in releases:
        for med in rel.get("media") or []:
            if any(d.get("id") == info.disc_id for d in med.get("discs") or []):
                best, medium = rel, med
                break
        if best:
            break
    if best is None:                               # ricerca per TOC: il primo con lo stesso numero di tracce
        for rel in releases:
            for med in rel.get("media") or []:
                if len(med.get("tracks") or []) == len(info.tracks):
                    best, medium = rel, med
                    break
            if best:
                break
    if best is None:
        return False
    info.title = best.get("title", "")
    info.artist = _credit(best.get("artist-credit"))
    info.year = (best.get("date") or "")[:4]
    info.release_id = best.get("id", "")
    numbers = [t.number for t in info.tracks]
    for i, tr in enumerate((medium or {}).get("tracks") or []):
        if i >= len(numbers):
            break
        info.titles[numbers[i]] = tr.get("title") or (tr.get("recording") or {}).get("title", "")
        a = _credit(tr.get("artist-credit"))
        if a and a != info.artist:
            info.artists[numbers[i]] = a
    return True


def lookup(info: DiscInfo, toc: str) -> None:
    """Metadati e copertina (con cache su disco). Errori di rete: si resta con "Traccia N"."""
    cache = _cache_file(info.disc_id)
    try:
        c = json.loads(cache.read_text(encoding="utf-8"))
        for k in ("title", "artist", "year", "release_id", "cover"):
            setattr(info, k, c.get(k, ""))
        info.titles = {int(k): v for k, v in c.get("titles", {}).items()}
        info.artists = {int(k): v for k, v in c.get("artists", {}).items()}
        info.booklet = list(c.get("booklet") or [])
        complete = info.title and info.cover and Path(info.cover).exists()
        # trovato tutto, oppure cercato da poco senza risultati: si usa la cache (altrimenti si riprova)
        if complete or time.time() - c.get("checked", 0) < 24 * 3600:
            if info.release_id and "booklet" not in c:      # dischi letti prima che Qube cercasse il libretto
                info.booklet = booklet_pages(info.release_id)
                c["booklet"] = info.booklet
                try:
                    cache.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
            return
    except (OSError, ValueError):
        pass
    try:
        q = urllib.parse.urlencode({"toc": toc, "inc": "artist-credits recordings", "fmt": "json"})
        data = json.loads(_get(f"{MB_URL}{info.disc_id}?{q}"))
        found = apply_release(info, data)
        log.info("CD %s: MusicBrainz %s", info.disc_id, f"«{info.artist} – {info.title}»" if found else "nessun risultato")
    except Exception as e:
        log.warning("CD: MusicBrainz non disponibile: %s", e)
    if info.release_id:
        info.booklet = booklet_pages(info.release_id)
        try:
            import musiclib
            img = _get(CAA_URL.format(info.release_id), timeout=15)
            info.cover = musiclib._save_cover("cd:" + info.release_id, img)
        except Exception as e:
            log.info("CD: copertina non disponibile: %s", e)
    try:                                           # non in MusicBrainz o senza copertina: gnudb e iTunes
        import mediainfo
        leadout = int(toc.split()[2]) - 150
        mediainfo.enrich_cd(info, leadout)
    except Exception as e:                         # noqa: BLE001
        log.info("CD: altre fonti non disponibili: %s", e)
    try:
        cache.write_text(json.dumps({"title": info.title, "artist": info.artist, "year": info.year,
                                     "release_id": info.release_id, "cover": info.cover, "booklet": info.booklet,
                                     "titles": info.titles, "artists": info.artists,
                                     "checked": time.time()}, ensure_ascii=False),
                         encoding="utf-8")
    except OSError:
        pass


# ordine delle pagine del libretto: copertina, libretto, retro, interno della custodia, disco…
_PAGE_ORDER = ["Front", "Booklet", "Liner", "Back", "Tray", "Medium", "Spine", "Obi", "Poster", "Sticker"]


def booklet_pages(release_id: str) -> list[str]:
    """Scansioni della confezione del disco dal Cover Art Archive (MusicBrainz): copertina, pagine del
    libretto, retro… Solo se oltre alla copertina c'è almeno un'altra immagine (altrimenti non è un libretto).
    Immagini a 1200 px (gli originali possono essere scansioni enormi)."""
    try:
        data = json.loads(_get(f"https://coverartarchive.org/release/{release_id}", timeout=12))
    except Exception as e:
        log.info("CD: libretto non disponibile (%s)", e)
        return []
    pages = []
    for i, img in enumerate(data.get("images") or []):
        types = img.get("types") or []
        rank = min((_PAGE_ORDER.index(t) for t in types if t in _PAGE_ORDER), default=len(_PAGE_ORDER))
        th = img.get("thumbnails") or {}
        url = th.get("1200") or th.get("large") or img.get("image") or ""
        if url:
            pages.append((rank, i, url.replace("http://", "https://")))
    pages.sort()
    urls = [u for _, _, u in pages]
    if len(urls) < 2:
        return []
    log.info("CD %s: libretto di %d pagine", release_id, len(urls))
    return urls


_seen: dict = {}                   # unità -> ultimo disc ID registrato nel log


def read_disc(drive: str, online: bool = True) -> DiscInfo | None:
    """Indice e metadati del CD audio nell'unità; None se non c'è un CD audio."""
    try:
        with CdReader(drive) as r:
            entries, leadout = r.toc()
    except OSError:
        _seen.pop(drive, None)
        return None
    tracks, did, toc = toc_from_entries(entries, leadout)
    if not tracks:
        return None
    if _seen.get(drive) != did:                    # nel log una volta per disco, non a ogni controllo
        _seen[drive] = did
        log.info("CD %s: %d tracce audio, disc ID %s", drive, len(tracks), did)
    info = DiscInfo(drive, did, tracks)
    if online:
        lookup(info, toc)
    return info


def find_disc(online: bool = True) -> DiscInfo | None:
    for d in cd_drives():
        info = read_disc(d, online)
        if info is not None:
            return info
    return None


# --------------------------------------------------------------------------- riproduzione

def wav_header(data_len: int) -> bytes:
    import struct
    return (b"RIFF" + struct.pack("<I", 36 + data_len) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 2, 44100, 44100 * 4, 4, 16) + b"data" + struct.pack("<I", data_len))


def temp_dir() -> Path:
    return Path(tempfile.gettempdir()) / "Qube"


def clear_temp() -> None:
    """Elimina le copie temporanee delle tracce lasciate dalle versioni precedenti di Qube."""
    try:
        for f in temp_dir().glob("cd_*"):
            f.unlink(missing_ok=True)
    except OSError:
        pass


# --------------------------------------------------------------------------- importazione

def _safe(name: str, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip().rstrip(". ")
    return name[:120] or fallback


_flac = None


def flac_available() -> bool:
    """FLAC disponibile (numpy + soundfile con libsndfile); verificato una volta sola."""
    global _flac
    if _flac is None:
        try:
            __import__("numpy")
            import soundfile
            _flac = "FLAC" in soundfile.available_formats()
        except Exception as e:
            log.info("CD: FLAC non disponibile (%s), si usa il WAV", e)
            _flac = False
    return _flac


_mp3 = None


def mp3_available() -> bool:
    """MP3 a 320 kbps disponibile (libsndfile con l'encoder LAME, soundfile 0.13+); verificato una volta."""
    global _mp3
    if _mp3 is None:
        try:
            import inspect
            __import__("numpy")
            import soundfile
            _mp3 = "MP3" in soundfile.available_formats() and \
                "compression_level" in inspect.signature(soundfile.SoundFile.__init__).parameters
        except Exception as e:
            log.info("CD: MP3 non disponibile (%s)", e)
            _mp3 = False
    return _mp3


def format_label(fmt: str) -> str:
    """Etichetta del formato d'importazione, con l'eventuale ripiego sul WAV."""
    if fmt == "mp3":
        return "MP3 320 kbps" if mp3_available() else "WAV (MP3 non disponibile)"
    if fmt == "flac":
        return "FLAC" if flac_available() else "WAV (FLAC non disponibile)"
    return "WAV"


FORMATS = [("flac", "FLAC"), ("mp3", "MP3 320"), ("wav", "WAV")]


def write_audio(dest: Path, pcm: bytes, fmt: str) -> Path:
    if fmt == "mp3" and mp3_available():
        import numpy as np
        import soundfile as sf
        dest = dest.with_suffix(".mp3")
        # bitrate costante al massimo: compression_level 0 = 320 kbps
        with sf.SoundFile(str(dest), "w", 44100, 2, format="MP3", subtype="MPEG_LAYER_III",
                          compression_level=0.0, bitrate_mode="CONSTANT") as f:
            f.write(np.frombuffer(pcm, dtype="<i2").reshape(-1, 2))
    elif fmt == "flac" and flac_available():
        import numpy as np
        import soundfile as sf
        dest = dest.with_suffix(".flac")
        sf.write(str(dest), np.frombuffer(pcm, dtype="<i2").reshape(-1, 2), 44100, format="FLAC", subtype="PCM_16")
    else:
        dest = dest.with_suffix(".wav")
        dest.write_bytes(wav_header(len(pcm)) + pcm)
    return dest


def write_tags(path: Path, info: DiscInfo, number: int, cover: bytes | None) -> None:
    import importlib.util
    if importlib.util.find_spec("mutagen") is None:
        return
    title, artist = info.track_title(number), info.artists.get(number) or info.artist
    total = len(info.tracks)
    try:
        if path.suffix == ".flac":
            from mutagen.flac import FLAC, Picture
            f = FLAC(str(path))
            f["title"], f["album"], f["tracknumber"] = title, info.label, f"{number}/{total}"
            if artist:
                f["artist"] = artist
            if info.artist:
                f["albumartist"] = info.artist
            if info.year:
                f["date"] = info.year
            if info.release_id:
                f["musicbrainz_albumid"] = info.release_id
            if cover:
                pic = Picture()
                pic.type, pic.mime, pic.data = 3, "image/jpeg", cover
                f.add_picture(pic)
            f.save()
        else:
            from mutagen.id3 import APIC, TALB, TDRC, TIT2, TPE1, TPE2, TRCK
            if path.suffix == ".mp3":
                from mutagen.mp3 import MP3 as Kind
            else:
                from mutagen.wave import WAVE as Kind
            f = Kind(str(path))
            if f.tags is None:
                f.add_tags()
            t = f.tags
            t.add(TIT2(encoding=3, text=title))
            t.add(TALB(encoding=3, text=info.label))
            t.add(TRCK(encoding=3, text=f"{number}/{total}"))
            if artist:
                t.add(TPE1(encoding=3, text=artist))
            if info.artist:
                t.add(TPE2(encoding=3, text=info.artist))
            if info.year:
                t.add(TDRC(encoding=3, text=info.year))
            if cover:
                t.add(APIC(encoding=3, mime="image/jpeg", type=3, desc="Cover", data=cover))
            f.save()
    except Exception as e:
        log.warning("CD: tag non scritti in %s: %s", path, e)


def album_folder(info: DiscInfo, music_root: str) -> Path:
    return Path(music_root) / _safe(info.artist, "Artista sconosciuto") / _safe(info.label, f"CD {info.disc_id[:8]}")


def _cover_jpeg(path: str) -> bytes:
    """La copertina come JPEG (anche se è un PNG o un WebP scelto dal PC), al massimo 1200 pixel."""
    data = Path(path).read_bytes()
    if Path(path).suffix.lower() in (".jpg", ".jpeg") and len(data) < 3_000_000:
        return data
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt
    from PySide6.QtGui import QImage
    img = QImage()
    if not img.loadFromData(data):
        raise OSError("immagine non leggibile")
    if max(img.width(), img.height()) > 1200:
        img = img.scaled(1200, 1200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if img.hasAlphaChannel():
        img = img.convertToFormat(QImage.Format_RGB888)
    out = QByteArray()
    buf = QBuffer(out)
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "JPG", 92)
    buf.close()
    return bytes(out.data())


def import_disc(info: DiscInfo, music_root: str, fmt: str = "flac", numbers: list[int] | None = None,
                progress=lambda i, n, frac: None, cancelled=lambda: False) -> list[Path]:
    """Copia le tracce nella cartella della musica (Artista\\Album\\NN - Titolo.flac) con tag e copertina."""
    folder = album_folder(info, music_root)
    folder.mkdir(parents=True, exist_ok=True)
    cover = None
    if info.cover and Path(info.cover).exists():
        try:
            cover = _cover_jpeg(info.cover)
            (folder / "cover.jpg").write_bytes(cover)
        except Exception as e:
            log.warning("CD: copertina non usata (%s): %s", info.cover, e)
    todo = [t for t in info.tracks if numbers is None or t.number in numbers]
    done: list[Path] = []
    with CdReader(info.drive) as r:
        try:
            r.set_speed(0)                     # l'importazione va alla velocità massima
        except Exception as e:
            log.warning("CD %s: velocità non impostata: %s", info.drive, e)
        for i, t in enumerate(todo):
            if cancelled():
                break
            pcm = bytearray()
            pos = 0
            from discserve import WindowReader
            block = r.max_read(t.lba)
            if r.layout(t.lba) != SECTOR:
                block = max(1, (block * SECTOR) // r.layout(t.lba) - 1)
            jr = WindowReader(r, t.lba, 0, t.sectors, block=block)   # finestre lette più volte, a maggioranza
            while pos < t.sectors:
                if cancelled():
                    return done
                n = min(CHUNK * 10, t.sectors - pos)
                pcm += jr.read(n)
                pos += n
                progress(i, len(todo), pos / t.sectors)
            try:                                      # clic delle unità che leggono male: riparati
                import declick
                import numpy as np
                arr, clicks = declick.repair_array(np.frombuffer(bytes(pcm), dtype="<i2").reshape(-1, 2))
                pcm = bytearray(arr.tobytes())
                log.info("CD: traccia %d · giunture corrette %d, non ritrovate %d · campioni corretti a "
                         "maggioranza %d · clic riparati %d", t.number, jr.fixed, jr.lost, jr.voted, clicks)
            except Exception as e:                    # noqa: BLE001
                log.warning("CD: riparazione dei clic non riuscita: %s", e)
            name = f"{t.number:02d} - {_safe(info.track_title(t.number), f'Traccia {t.number}')}"
            path = write_audio(folder / name, bytes(pcm), fmt)
            write_tags(path, info, t.number, cover)
            done.append(path)
            log.info("CD: importata %s", path)
    progress(len(todo), len(todo), 1.0)
    return done
