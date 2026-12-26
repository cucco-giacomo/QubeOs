"""Lettura e scrittura dei file audio dei pacchetti (suoni dell'interfaccia e sottofondi).

I pacchetti usano MP3 (molto più leggeri dei WAV); si accettano anche OGG, FLAC e WAV. La decodifica passa da
soundfile (libsndfile 1.1+ con mpg123: rispetta l'intestazione LAME, quindi niente silenzio aggiunto
dall'encoder all'inizio o alla fine e i punti di loop restano esatti al campione). Senza soundfile si leggono
solo i WAV PCM. Ogni file viene decodificato una volta e tenuto in memoria finché non cambia.
"""
from __future__ import annotations

import logging
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("qube.audiofile")

EXTS = (".mp3", ".ogg", ".flac", ".wav")          # in ordine di preferenza quando ce n'è più d'uno
FILTER = "Audio (*.mp3 *.ogg *.flac *.wav)"
MP3_KBPS_SOUND = 192
MP3_KBPS_MUSIC = 160

_cache: dict[tuple[str, float, int], tuple[np.ndarray, int]] = {}
# i sottofondi (minuti di musica) si tengono solo già pronti per il lettore: PCM a 16 bit, la metà della memoria
# dei campioni float, e la conversione (decine di ms) non si rifà a ogni ripartenza
_pcm_cache: dict[tuple[str, float, int], tuple[bytes, int, int]] = {}
_info_cache: dict[tuple[str, float, int], tuple[int, int, int]] = {}
LONG_FRAMES = 48000 * 20                         # oltre ~20 s: i campioni float non restano in memoria


def _key(path: Path) -> tuple[str, float, int]:
    st = Path(path).stat()
    return str(path), st.st_mtime, st.st_size


def find(folder: Path, name: str) -> Path | None:
    """folder/name.mp3 (o .ogg, .flac, .wav), il primo che esiste."""
    for ext in EXTS:
        p = folder / f"{name}{ext}"
        if p.is_file():
            return p
    return None


def _read_wave(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sw, ch, rate, n = w.getsampwidth(), w.getnchannels(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw == 1:
        x = (np.frombuffer(raw, np.uint8).astype(np.float32) - 128) / 128
    elif sw == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float32) / 32768
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v).astype(np.float32) / (1 << 23)
    elif sw == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float32) / 2147483648
    else:
        raise ValueError(f"WAV a {sw * 8} bit non supportato")
    return x[: len(x) - len(x) % ch].reshape(-1, ch), rate


def read(path: Path, keep: bool = True) -> tuple[np.ndarray, int]:
    """(campioni float32 di forma (fotogrammi, canali), frequenza). OSError/ValueError se non si legge.
    keep=False: non resta in memoria (file lunghi letti una volta sola). Si può chiamare da un altro thread."""
    path = Path(path)
    key = _key(path)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    try:
        import soundfile as sf
    except ImportError:
        if path.suffix.lower() != ".wav":
            raise ValueError("per leggere MP3/OGG/FLAC serve soundfile (pip install soundfile)")
        x, rate = _read_wave(path)
    else:
        try:
            x, rate = sf.read(str(path), dtype="float32", always_2d=True)
        except Exception as e:                                     # sf.LibsndfileError e simili
            if path.suffix.lower() != ".wav":
                raise ValueError(str(e)) from e
            x, rate = _read_wave(path)
    if len(x) == 0:
        raise ValueError("file vuoto")
    if x.shape[1] > 2:
        x = x[:, :2]
    x = np.ascontiguousarray(x, dtype=np.float32)
    _info_cache[key] = (int(rate), x.shape[1], len(x))
    if keep:
        if len(_cache) > 64:
            _cache.clear()
        _cache[key] = (x, int(rate))
    return x, int(rate)


def info(path: Path) -> tuple[int, int, int]:
    """(frequenza, canali, fotogrammi) dei campioni decodificati: gli stessi su cui si misurano i loop."""
    hit = _info_cache.get(_key(path))
    if hit is not None:
        return hit
    x, rate = read(path)
    return rate, x.shape[1], len(x)


def pcm16(path: Path) -> tuple[bytes, int, int]:
    """(PCM 16 bit interleaved, frequenza, canali) per il lettore dei sottofondi (anche da un altro thread)."""
    key = _key(path)
    hit = _pcm_cache.get(key)
    if hit is not None:
        return hit
    long_file = (_info_cache.get(key) or (0, 0, LONG_FRAMES + 1))[2] > LONG_FRAMES
    x, rate = read(path, keep=key in _cache or not long_file)
    out = ((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes(), rate, x.shape[1])
    if len(_pcm_cache) > 4:
        _pcm_cache.clear()
    _pcm_cache[key] = out
    return out


def pcm_ready(path: Path) -> bool:
    """True se pcm16(path) è già in memoria (risponde subito)."""
    try:
        return _key(path) in _pcm_cache
    except OSError:
        return False


def write_mp3(path: Path, samples: np.ndarray, rate: int, kbps: int = MP3_KBPS_MUSIC):
    """Scrive un MP3 a bitrate costante (con intestazione LAME: la lunghezza esatta torna identica)."""
    import soundfile as sf
    # compression_level di libsndfile per MP3 CBR: 0 = 320 kbps … 1 = 32 kbps (lineare)
    level = min(1.0, max(0.0, (320 - kbps) / 288))
    sf.write(str(path), samples, rate, format="MP3", bitrate_mode="CONSTANT", compression_level=level)


def to_mp3(src: Path, dest: Path, kbps: int = MP3_KBPS_MUSIC) -> Path:
    """Copia src in dest (.mp3): se è già MP3 lo copia così com'è, altrimenti lo converte."""
    import shutil
    dest = dest.with_suffix(".mp3")
    if src.suffix.lower() == ".mp3":
        shutil.copy2(src, dest)
    else:
        x, rate = read(src)
        write_mp3(dest, x, rate, kbps)
    return dest


def convert_tree(root: Path) -> list[Path]:
    """Converte in MP3 tutti i .wav sotto root (suoni a MP3_KBPS_SOUND, musica/ a MP3_KBPS_MUSIC) e cancella i
    WAV. I loop.json restano validi: l'MP3 decodificato ha gli stessi fotogrammi del WAV."""
    out = []
    for wav in sorted(Path(root).rglob("*.wav")):
        kbps = MP3_KBPS_MUSIC if "musica" in wav.parts else MP3_KBPS_SOUND
        out.append(to_mp3(wav, wav, kbps))
        wav.unlink()
    return out
