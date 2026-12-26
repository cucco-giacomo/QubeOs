"""Pacchetti strutturati di suoni, musiche e icone (formato 1).

Una cartella per pacchetto:

    <Nome del pacchetto>/
        pack.json                     nome, autore, versione, descrizione (vedi PACK_JSON); facoltativi
                                      "volumes": {"move": 1.2, "amb_dash": 0.8, …} (volume di ogni suono e
                                      sottofondo rispetto a quello di serie di Qube, da 0 a 2) e
                                      "music_disabled": ["amb_store", …] (sottofondi spenti dal pacchetto)
        LEGGIMI.txt
        suoni/<nome>/<nome>.mp3       un suono dell'interfaccia per cartella (move, select, back, …)
        musica/<nome>/<nome>.mp3      i sottofondi (amb_dash, amb_store); vanno bene anche .ogg .flac .wav
        musica/<nome>/loop.json       punti di loop: {"loop_start": s, "loop_end": s, "sample_rate": hz,
                                      "loop_start_frame": n, "loop_end_frame": n}; prima di loop_start c'è
                                      l'intro, suonata una volta sola; poi si ripete [loop_start, loop_end).
                                      Facoltativi: "tail": true, "tail_end_frame": n (coda sovrapposta:
                                      quello che c'è dopo loop_end suona sopra l'inizio del giro dopo, es.
                                      il riverbero finale) e "bpm", "beats_per_bar", "bar_offset_frame"
        icone/<nome>.png | .svg       icone che sostituiscono quelle disegnate da Qube (gamepad, music, …)
        fasce/fasce.json              fasce dei giochi (come ~/.local/share/qube/badges.json, immagini accanto con
                                      nomi relativi): valgono quando il pacchetto è quello scelto

Dove li cerca Qube: assets/packs/qube (quello di serie), la cartella «pacchetti» accanto a Qube e
~/.local/share/qube/pacchetti. Un file che manca in un pacchetto resta quello di Qube. Il Qube Developer Kit
(tools/qdk.py) li crea, li prova e li esporta.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import audiofile

FORMAT = 1
SOUNDS_DIR, MUSIC_DIR, ICONS_DIR, BADGES_DIR = "suoni", "musica", "icone", "fasce"
PACK_JSON = {"format": FORMAT, "name": "", "author": "", "version": "1.0", "description": ""}
VOLUME_MAX = 2.0           # volume di un suono del pacchetto: 1 = come in Qube, fino al doppio

SOUND_NAMES = ("move", "back", "tab", "toggle", "launch", "error", "enter", "guide", "blade", "edge",
               "blocked", "boot", "home")
MUSIC_NAMES = ("amb_dash", "amb_store")


def root_dir() -> Path:
    """La cartella di Qube: quella del progetto, o quella di Qube.exe (dove l'utente mette «pacchetti»)."""
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent


def builtin_dir() -> Path:
    """Il pacchetto di serie, tra i file di Qube: nell'exe sta tra i file interni (sys._MEIPASS), non accanto a
    Qube.exe. Fino alla 2.28.7 lo si cercava accanto all'exe: l'exe compilato restava senza suoni."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "assets" / "packs" / "qube"


def user_dirs() -> list[Path]:
    """Cartelle con i pacchetti dell'utente: «pacchetti» accanto a Qube e ~/.local/share/qube/pacchetti."""
    out = [root_dir() / "pacchetti"]
    from library import data_dir
    out.append(data_dir() / "pacchetti")
    return out


@dataclass
class Loop:
    start: float = 0.0          # secondi
    end: float = 0.0            # secondi (0 = fine del file)
    start_frame: int = 0
    end_frame: int = 0
    rate: int = 44100
    tail_end_frame: int = 0     # coda sovrapposta: quello che c'è tra end e qui suona sopra il giro successivo

    def to_json(self) -> dict:
        d = {"loop_start": round(self.start, 6), "loop_end": round(self.end, 6), "sample_rate": self.rate,
             "loop_start_frame": int(self.start_frame), "loop_end_frame": int(self.end_frame)}
        if self.tail_end_frame > self.end_frame:
            d.update(tail=True, tail_end=round(self.tail_end_frame / self.rate, 6),
                     tail_end_frame=int(self.tail_end_frame))
        return d


@dataclass
class Pack:
    path: Path
    meta: dict = field(default_factory=dict)

    @property
    def key(self) -> str:
        return "dir:" + self.path.name

    @property
    def name(self) -> str:
        return self.meta.get("name") or self.path.name

    def sound(self, name: str) -> Path | None:
        return audiofile.find(self.path / SOUNDS_DIR / name, name) or audiofile.find(self.path, name)  # anche piatti

    def sound_variants(self, name: str) -> list[Path]:
        """Il suono e le sue varianti (vedi variants())."""
        main = self.sound(name)
        return variants(main, name) if main is not None else []

    def music(self, name: str) -> Path | None:
        return audiofile.find(self.path / MUSIC_DIR / name, name) or audiofile.find(self.path, name)

    def volume(self, name: str) -> float:
        """Volume del suono o del sottofondo `name` scelto nel Developer Kit (1 = quello di serie di Qube)."""
        return clamp_volume((self.meta.get("volumes") or {}).get(name, 1.0))

    def music_enabled(self, name: str) -> bool:
        """False se il pacchetto spegne questo sottofondo (Developer Kit › Musica › «Sottofondo attivo»)."""
        return name not in (self.meta.get("music_disabled") or [])

    def icon(self, name: str) -> Path | None:
        for ext in (".svg", ".png"):
            p = self.path / ICONS_DIR / f"{name}{ext}"
            if p.is_file():
                return p
        return None

    def has_icons(self) -> bool:
        d = self.path / ICONS_DIR
        return d.is_dir() and (any(d.glob("*.png")) or any(d.glob("*.svg")))

    def has_sounds(self) -> bool:
        return any(self.sound(n) for n in SOUND_NAMES) or any(self.music(n) for n in MUSIC_NAMES)


def variants(main: Path, name: str) -> list[Path]:
    """main e le sue varianti (Qube ne sceglie una a caso a ogni play, così non è monotono): nella cartella
    suoni/<nome>/ ogni altro file audio il cui nome comincia con <nome> (move_2.mp3, move-forte.ogg, …); in una
    cartella piatta <nome>_2.mp3, <nome>_3.mp3, … accanto a <nome>.mp3."""
    out = [main]
    own = main.parent.name == name
    try:
        files = sorted(main.parent.iterdir())
    except OSError:
        return out
    for p in files:
        if p == main or not p.is_file() or p.suffix.lower() not in audiofile.EXTS:
            continue
        stem = p.stem.lower()
        if not stem.startswith(name) or stem == name or stem[len(name)] not in "_ -(":
            continue
        rest = stem[len(name):].lstrip("_ -(")
        if own or rest[:1].isdigit():
            out.append(p)
    return out


def clamp_volume(v) -> float:
    try:
        return max(0.0, min(VOLUME_MAX, float(v)))
    except (TypeError, ValueError):
        return 1.0


def load(path: Path) -> Pack:
    meta = dict(PACK_JSON)
    try:
        meta.update(json.loads((path / "pack.json").read_text(encoding="utf-8")))
    except (OSError, ValueError):
        meta["name"] = path.name
    return Pack(path, meta)


def discover() -> list[Pack]:
    """I pacchetti dell'utente (una cartella con pack.json, o almeno suoni/ musica/ icone/)."""
    out, seen = [], set()
    for d in user_dirs():
        if not d.is_dir():
            continue
        for sub in sorted(d.iterdir()):
            if not sub.is_dir() or sub.name in seen:
                continue
            if (sub / "pack.json").is_file() or any((sub / x).is_dir() for x in (SOUNDS_DIR, MUSIC_DIR, ICONS_DIR, BADGES_DIR)):
                seen.add(sub.name)
                out.append(load(sub))
    return out


def by_key(key: str) -> Pack | None:
    if not key or not key.startswith("dir:"):
        return None
    name = key[4:]
    for d in user_dirs():
        p = d / name
        if p.is_dir():
            return load(p)
    return None


def builtin() -> Pack:
    return load(builtin_dir())


# --------------------------------------------------------------------------- loop
def wav_info(path: Path) -> tuple[int, int, int]:
    """(frequenza, canali, fotogrammi) dei campioni decodificati (MP3, OGG, FLAC o WAV)."""
    return audiofile.info(path)


def loop_file(music_wav: Path) -> Path:
    return music_wav.parent / "loop.json"


def read_loop(music_wav: Path) -> Loop:
    """Punti di loop della musica (senza loop.json: tutto il file si ripete)."""
    try:
        rate, _ch, frames = wav_info(music_wav)
    except (OSError, ValueError, EOFError):
        return Loop()
    lp = Loop(0.0, frames / rate, 0, frames, rate)
    try:
        data = json.loads(loop_file(music_wav).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return lp
    if "loop_start_frame" in data and int(data.get("sample_rate", rate)) == rate:
        s, e = int(data["loop_start_frame"]), int(data.get("loop_end_frame") or frames)
    else:
        s = int(round(float(data.get("loop_start", 0.0)) * rate))
        e = int(round(float(data.get("loop_end", 0.0) or frames / rate) * rate))
    s = max(0, min(frames - 1, s))
    e = max(s + 1, min(frames, e))
    t = 0
    if data.get("tail"):
        t = int(data.get("tail_end_frame") or round(float(data.get("tail_end", 0) or 0) * rate) or frames)
        t = min(frames, t) if t > e else 0
    return Loop(s / rate, e / rate, s, e, rate, t)


def read_tempo(music_wav: Path) -> tuple[float, int, int] | None:
    """(bpm, movimenti per battuta, fotogramma della prima battuta) da loop.json, se c'è."""
    try:
        data = json.loads(loop_file(music_wav).read_text(encoding="utf-8"))
        if float(data.get("bpm", 0)) > 0:
            return float(data["bpm"]), int(data.get("beats_per_bar", 4)), int(data.get("bar_offset_frame", 0))
    except (OSError, ValueError, TypeError):
        pass
    return None


def write_loop(music_wav: Path, start_frame: int, end_frame: int,
               tempo: tuple[float, int, int] | None = None, tail_end: int = 0) -> Loop:
    """Scrive loop.json; tempo (bpm, movimenti per battuta, prima battuta) per la griglia del Developer Kit."""
    rate, _ch, frames = wav_info(music_wav)
    s = max(0, min(frames - 1, int(start_frame)))
    e = max(s + 1, min(frames, int(end_frame)))
    lp = Loop(s / rate, e / rate, s, e, rate, min(frames, tail_end) if tail_end > e else 0)
    data = lp.to_json()
    if tempo and tempo[0] > 0:
        bpm, bpb, off = tempo
        bar = 60.0 / bpm * bpb * rate
        data.update(bpm=round(float(bpm), 3), beats_per_bar=int(bpb), bar_offset_frame=int(off),
                    loop_bars=round((e - s) / bar, 3))
    loop_file(music_wav).write_text(json.dumps(data, indent=2), encoding="utf-8")
    return lp


README = """Pacchetto di Qube (formato {fmt})

suoni/<nome>/<nome>.mp3     suoni dell'interfaccia: {sounds}
                            (<nome>_2.mp3, <nome>_3.mp3, …: varianti, Qube ne sceglie una a caso)
musica/<nome>/<nome>.mp3    sottofondi: {music} (vanno bene anche .ogg .flac .wav)
musica/<nome>/loop.json     punti di loop (secondi e fotogrammi; bpm e griglia delle battute; tail: la coda
                            dopo loop_end, fino a tail_end, suona sopra l'inizio del giro successivo): prima di loop_start c'è l'intro, suonata una
                            volta; poi si ripete da loop_start a loop_end
icone/<nome>.png|.svg       icone che sostituiscono quelle di Qube
pack.json                   nome, autore, versione, descrizione; "volumes": volume di ogni suono e sottofondo
                            (1 = come Qube, da 0 a 2); "music_disabled": i sottofondi spenti

Per usarlo: copia questa cartella in «pacchetti» accanto a Qube (o in ~/.local/share/qube/pacchetti) e sceglilo in
Impostazioni › Aspetto › Suoni (e › Icone se contiene icone). Un file che manca resta quello di Qube.
Crealo, provalo ed esportalo con il Qube Developer Kit.
"""


def write_readme(folder: Path) -> None:
    (folder / "LEGGIMI.txt").write_text(README.format(fmt=FORMAT, sounds=", ".join(SOUND_NAMES),
                                                      music=", ".join(MUSIC_NAMES)), encoding="utf-8")
