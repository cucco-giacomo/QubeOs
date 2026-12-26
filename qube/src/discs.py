"""Dischi con file: MP3 CD, DVD dati con musica, DVD video.

- Musica: i file audio del disco (mp3, flac, m4a…) letti coi loro tag e raggruppati in album, come la
  libreria; si ascoltano direttamente dal disco e si possono copiare nella libreria.
- DVD video (cartella VIDEO_TS): i titoli del disco (il più lungo è il film), con formato 16:9 / 4:3 e
  lingue dell'audio lette dagli IFO. I VOB di un titolo si riproducono come un unico film (discserve).
  I DVD commerciali protetti da CSS non si possono decifrare: Qube li riconosce e lo dice.
"""
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import log

DVD_MIN_TITLE = 20 * 1024 * 1024          # titoli più piccoli: menu e brevi animazioni, non elencati
LANGS = {"it": "italiano", "en": "inglese", "fr": "francese", "de": "tedesco", "es": "spagnolo",
         "pt": "portoghese", "nl": "olandese", "ja": "giapponese", "ru": "russo", "pl": "polacco",
         "sv": "svedese", "da": "danese", "fi": "finlandese", "no": "norvegese", "zh": "cinese",
         "ko": "coreano", "cs": "ceco", "hu": "ungherese", "el": "greco", "tr": "turco"}


@dataclass
class DvdTitle:
    number: int                       # numero del title set (VTS_nn)
    files: list                       # VOB del titolo, in ordine
    size: int
    aspect: str = "16:9"              # "16:9" o "4:3"
    standard: str = ""                # "PAL" / "NTSC"
    langs: list = field(default_factory=list)
    main: bool = False

    @property
    def label(self) -> str:
        return "Film principale" if self.main else f"Titolo {self.number}"


@dataclass
class DataDisc:
    drive: str                        # "/dev/sr0"
    label: str                        # etichetta del volume
    serial: int
    kind: str                         # "music" | "video"
    dvd: bool = False                 # DVD (più di 900 MB) o CD
    tracks: list = field(default_factory=list)       # musiclib.Track
    albums: list = field(default_factory=list)       # musiclib.Album
    titles: list = field(default_factory=list)       # DvdTitle
    protected: bool = False           # DVD video protetto da CSS
    online_title: str = ""            # da internet (mediainfo): titolo vero, anno, genere, trama, locandina
    year: str = ""
    genre: str = ""
    overview: str = ""
    poster: str = ""                  # locandina (DVD video) da internet

    @property
    def disc_id(self) -> str:
        return disc_key(self.drive, (self.label, self.serial))

    @property
    def title(self) -> str:
        if self.online_title:
            return self.online_title
        if self.label:
            return self.label.replace("_", " ").strip().title() if self.label.isupper() else self.label
        return "DVD video" if self.kind == "video" else ("DVD" if self.dvd else "MP3 CD")

    @property
    def kind_label(self) -> str:
        if self.kind == "video":
            return "DVD video"
        return "DVD musicale" if self.dvd else "MP3 CD"

    @property
    def cover(self) -> str:
        """Locandina del film (DVD video) o copertina del primo album (MP3 CD / DVD musicale)."""
        return self.poster or next((a.cover for a in self.albums if a.cover), "")

    @property
    def artist(self) -> str:
        names = {a.artist for a in self.albums if a.artist}
        return names.pop() if len(names) == 1 else ("Artisti vari" if names else "")


def disc_key(drive: str, vol) -> str:
    return f"vol:{drive}:{vol[1]:08X}:{vol[0]}"


# --------------------------------------------------------------------------- volume

def _lsblk(drive: str) -> dict:
    import json
    import subprocess
    try:
        r = subprocess.run(["lsblk", "-J", "-o", "LABEL,UUID,MOUNTPOINT,FSTYPE", drive], capture_output=True,
                           text=True, timeout=5)
        dev = (json.loads(r.stdout or "{}").get("blockdevices") or [{}])[0]
        return dev or {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def mountpoint(drive: str) -> str:
    """Dove è montato il disco dell'unità; se ha file e non è montato, lo monta (udisks, come il desktop)."""
    info = _lsblk(drive)
    if info.get("mountpoint"):
        return info["mountpoint"]
    if not info.get("fstype"):
        return ""
    import subprocess
    try:
        subprocess.run(["udisksctl", "mount", "--no-user-interaction", "-b", drive], capture_output=True,
                       timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return _lsblk(drive).get("mountpoint") or ""


def volume_info(drive: str):
    """(etichetta, numero di serie) del disco nell'unità, None se non c'è un disco con file."""
    info = _lsblk(drive)
    if not info.get("fstype"):
        return None
    uuid = (info.get("uuid") or "").replace("-", "")
    try:
        serial = int(uuid[-8:], 16) if uuid else 0
    except ValueError:
        serial = 0
    return info.get("label") or "", serial


def _root(drive: str) -> Path:
    return Path(mountpoint(drive) or drive)


def _disc_size(root: Path) -> int:
    try:
        return shutil.disk_usage(root).total
    except OSError:
        return 0


# --------------------------------------------------------------------------- lettura del disco

def probe(drive: str, vol, progress=None) -> DataDisc | None:
    """Contenuto del disco: video (VIDEO_TS) o musica. `progress(fatti, totale)` durante i tag."""
    root = _root(drive)
    label, serial = vol
    dvd = _disc_size(root) > 900 * 1024 * 1024
    video_ts = next((p for p in _safe_iter(root) if p.name.upper() == "VIDEO_TS" and p.is_dir()), None)
    if video_ts is not None:
        titles = dvd_titles(video_ts)
        if titles:
            disc = DataDisc(drive, label, serial, "video", dvd=True, titles=titles)
            disc.protected = is_protected(titles[0])
            log.info("Disco %s: DVD video «%s», %d titoli%s", drive, label, len(titles),
                     " (protetto da CSS)" if disc.protected else "")
            return disc
    import musiclib
    tracks = musiclib.scan(str(root), progress=progress, use_index=False)
    if not tracks:
        log.info("Disco %s: «%s» senza musica né video", drive, label)
        return None
    disc = DataDisc(drive, label, serial, "music", dvd=dvd, tracks=tracks, albums=musiclib.group(tracks))
    log.info("Disco %s: %s «%s», %d brani in %d album", drive, disc.kind_label, label, len(tracks), len(disc.albums))
    return disc


def _safe_iter(folder: Path):
    try:
        return list(folder.iterdir())
    except OSError:
        return []


# --------------------------------------------------------------------------- DVD video

def _ifo_info(ifo: Path) -> tuple[str, str, list]:
    """(formato, standard, lingue dell'audio) dagli attributi del title set (VTS_nn_0.IFO)."""
    try:
        with open(ifo, "rb") as f:
            data = f.read(0x300)
    except OSError:
        return "16:9", "", []
    if len(data) < 0x260 or not data.startswith(b"DVDVIDEO-VTS"):
        return "16:9", "", []
    v = data[0x200]
    aspect = "16:9" if (v >> 2) & 3 == 3 else "4:3"
    standard = ("NTSC", "PAL")[(v >> 4) & 1]
    langs = []
    count = min(8, int.from_bytes(data[0x202:0x204], "big"))
    for i in range(count):
        a = data[0x204 + 8 * i:0x204 + 8 * i + 8]
        code = a[2:4].decode("ascii", "ignore").lower() if (a[0] >> 2) & 3 == 1 else ""
        name = LANGS.get(code, code) if code else ""
        if name and name not in langs:
            langs.append(name)
    return aspect, standard, langs


def dvd_titles(video_ts: Path) -> list[DvdTitle]:
    """Titoli del DVD (title set con i loro VOB, esclusi i menu VTS_nn_0.VOB), il più grande per primo."""
    sets: dict[int, list] = {}
    ifos: dict[int, Path] = {}
    for p in _safe_iter(video_ts):
        m = re.fullmatch(r"VTS_(\d\d)_(\d)\.(VOB|IFO)", p.name.upper())
        if not m:
            continue
        n, part, ext = int(m.group(1)), int(m.group(2)), m.group(3)
        if ext == "IFO":
            ifos[n] = p
        elif part >= 1:
            sets.setdefault(n, []).append((part, p))
    titles = []
    for n, parts in sets.items():
        files = [p for _, p in sorted(parts)]
        try:
            size = sum(p.stat().st_size for p in files)
        except OSError:
            continue
        if size < DVD_MIN_TITLE:
            continue
        aspect, standard, langs = _ifo_info(ifos[n]) if n in ifos else ("16:9", "", [])
        titles.append(DvdTitle(n, files, size, aspect, standard, langs))
    titles.sort(key=lambda t: -t.size)
    if titles:
        titles[0].main = True
    return titles


def _scrambled(sector: bytes) -> bool | None:
    """True se il pacchetto MPEG del settore è cifrato (CSS), None se non si capisce."""
    if len(sector) < 32 or sector[:4] != b"\x00\x00\x01\xba":
        return None
    i = 14 + (sector[13] & 7)                       # dopo l'intestazione del pack (e il riempimento)
    if sector[i:i + 3] != b"\x00\x00\x01" or i + 7 > len(sector):
        return None
    if sector[i + 3] in (0xBB, 0xBE, 0xBF):          # intestazione di sistema, riempimento, navigazione
        return None
    return bool((sector[i + 6] >> 4) & 3)           # PES_scrambling_control


def is_protected(title: DvdTitle) -> bool:
    """Prova a leggere qualche settore del film: errore di lettura o dati cifrati = protetto da CSS."""
    f0 = title.files[0]
    try:
        # come farà la riproduzione: blocchi da 64 KB dall'inizio e in qualche punto del film
        for f in title.files[:2]:
            sz = f.stat().st_size
            with open(f, "rb", buffering=0) as fh:
                for frac in (0.0, 0.2, 0.5, 0.8):
                    fh.seek(int(sz * frac) // 2048 * 2048)
                    fh.read(65536)
        size = f0.stat().st_size
        found = 0
        with open(f0, "rb") as f:
            for frac in (0.1, 0.3, 0.5, 0.7):
                f.seek(int(size * frac) // 2048 * 2048)
                for _ in range(16):                  # il primo settore audio/video vicino a quel punto
                    s = _scrambled(f.read(2048))
                    if s is None:
                        continue
                    if s:
                        return True
                    found += 1
                    break
        return False
    except OSError as e:
        log.info("DVD: lettura protetta (%s): probabilmente CSS", e)
        return True


def title_url(disc: DataDisc, t: DvdTitle) -> str:
    import discserve
    return discserve.files_url(f"dvd{disc.serial:08X}{t.number:02d}", t.files, f"titolo-{t.number:02d}.vob")


# --------------------------------------------------------------------------- importazione della musica

def _safe(name: str, fallback: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name or "").strip().rstrip(". ")
    return name[:120] or fallback


def import_music(disc: DataDisc, root: str, progress=None, cancelled=lambda: False) -> list[Path]:
    """Copia i brani del disco in `root`\\Artista\\Album\\ (file originali, tag compresi)."""
    done: list[Path] = []
    total = len(disc.tracks)
    for i, album in enumerate(disc.albums):
        folder = Path(root) / _safe(album.artist, "Artisti vari") / _safe(album.title, disc.title)
        folder.mkdir(parents=True, exist_ok=True)
        src_folders = {Path(t.path).parent for t in album.tracks}
        for t in album.tracks:
            if cancelled():
                return done
            if progress:
                progress(len(done), total, 0.0)
            src = Path(t.path)
            dest = folder / src.name
            try:
                if not dest.exists() or dest.stat().st_size != src.stat().st_size:
                    shutil.copy2(src, dest)
                done.append(dest)
            except OSError as e:
                log.warning("Disco: copia di %s non riuscita: %s", src, e)
        for d in src_folders:                        # copertina della cartella (cover.jpg…), se c'è
            import musiclib
            c = musiclib.folder_cover(d)
            if c and not (folder / Path(c).name).exists():
                try:
                    shutil.copy2(c, folder / Path(c).name)
                except OSError:
                    pass
    if progress:
        progress(total, total, 0.0)
    log.info("Disco: %d brani copiati in %s", len(done), root)
    return done
