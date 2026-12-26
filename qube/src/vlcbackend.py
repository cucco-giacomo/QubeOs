"""VLC dentro Qube (libvlc): DVD (anche protetti) disegnati nella pagina video di qView, senza altre finestre.

libvlc decodifica e Qube riceve i fotogrammi in memoria (callback video di libvlc), li disegna nel suo
widget insieme ai comandi. L'audio lo emette libvlc stesso.

libvlc è quella del sistema (pacchetto vlc-libs dell'immagine di Qube OS, con i codec di RPM Fusion).
"""
from __future__ import annotations

import ctypes
import os
import re
import sys
import threading
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage

import log

_vlc = None                       # modulo python-vlc caricato
_instance = None


def lib_dir() -> Path | None:
    """libvlc la dà il sistema (vlc-libs, nell'immagine di Qube OS): nessuna cartella da cercare."""
    return None


def available() -> bool:
    """VLC si può usare davvero (libvlc trovata e caricata)."""
    return _load() is not None


def _load():
    """Il modulo python-vlc, caricato con la libvlc di sistema. None se non c'è."""
    global _vlc
    if _vlc is not None:
        return _vlc
    sys.modules.pop("vlc", None)
    try:
        import vlc                              # python-vlc (vlc.py, incluso in Qube)
        vlc.libvlc_get_version()
    except BaseException as e:                  # noqa: BLE001 - python-vlc può chiamare sys.exit
        log.warning("VLC: libvlc non caricabile: %s", e)
        sys.modules.pop("vlc", None)
        return None
    _vlc = vlc
    log.info("VLC: libvlc di sistema")
    return vlc


def instance():
    global _instance
    vlc = _load()
    if vlc is None:
        return None
    if _instance is None:
        args = ["--no-video-title-show", "--quiet"]
        if sys.platform.startswith("linux"):
            args.append("--no-xlib")
        _instance = vlc.Instance(args)
        log.info("VLC: libvlc %s", vlc.libvlc_get_version().decode(errors="replace"))
    return _instance


def download(progress=None) -> str:
    """Su Qube OS libvlc è nel sistema: niente da scaricare. Restituisce l'errore ("" se c'è)."""
    return "" if available() else "VLC non è installato nel sistema"


class VlcPlayer(QObject):
    """Un film (DVD o file) con libvlc; i fotogrammi arrivano come QImage."""
    frame = Signal(QImage)
    ended = Signal()
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        vlc = _load()
        inst = instance()
        if vlc is None or inst is None:
            raise RuntimeError("VLC non disponibile")
        self.vlc = vlc
        self.inst = inst
        self.mp = inst.media_player_new()
        self.w, self.h = 1280, 720
        self._buf = None
        self._lock = threading.Lock()
        # callback C: vanno tenute in vita finché c'è il lettore
        self._cb_lock = vlc.CallbackDecorators.VideoLockCb(self._on_lock)
        self._cb_unlock = vlc.CallbackDecorators.VideoUnlockCb(self._on_unlock)
        self._cb_display = vlc.CallbackDecorators.VideoDisplayCb(self._on_display)
        ev = self.mp.event_manager()
        ev.event_attach(vlc.EventType.MediaPlayerEndReached, lambda _e: self.ended.emit())
        ev.event_attach(vlc.EventType.MediaPlayerEncounteredError,
                        lambda _e: self.failed.emit("VLC non riesce a leggere il disco"))

    # --- fotogrammi in memoria (RV32 = BGRA, lo stesso di QImage.Format_RGB32)
    def _setup(self, aspect: float):
        self.h = 720
        self.w = int(round(self.h * (aspect or 16 / 9) / 2)) * 2
        self._buf = (ctypes.c_ubyte * (self.w * self.h * 4))()
        self.mp.video_set_callbacks(self._cb_lock, self._cb_unlock, self._cb_display, None)
        self.mp.video_set_format("RV32", self.w, self.h, self.w * 4)

    def _on_lock(self, opaque, planes):
        self._lock.acquire()
        planes[0] = ctypes.cast(self._buf, ctypes.c_void_p).value
        return None

    def _on_unlock(self, opaque, picture, planes):
        self._lock.release()

    def _on_display(self, opaque, picture):
        with self._lock:
            img = QImage(bytes(self._buf), self.w, self.h, self.w * 4, QImage.Format_RGB32).copy()
        self.frame.emit(img)

    # --- comandi
    def open(self, mrl: str, aspect: float = 16 / 9, volume: float = 0.8):
        self._setup(aspect)
        media = self.inst.media_new(mrl)
        self.mp.set_media(media)
        self.set_volume(volume)
        if self.mp.play() < 0:
            self.failed.emit("VLC non riesce ad aprire il disco")

    def stop(self):
        try:
            self.mp.stop()
        except Exception:                         # noqa: BLE001
            pass

    def release(self):
        self.stop()
        try:
            self.mp.release()
        except Exception:                         # noqa: BLE001
            pass

    @property
    def playing(self) -> bool:
        return bool(self.mp.is_playing())

    def toggle(self):
        self.mp.pause() if self.playing else self.mp.play()

    def position(self) -> int:
        return max(0, self.mp.get_time())

    def duration(self) -> int:
        return max(0, self.mp.get_length())

    def seek(self, ms: int):
        if self.mp.is_seekable():
            self.mp.set_time(max(0, int(ms)))

    def set_volume(self, v: float):
        self.mp.audio_set_volume(int(round(max(0.0, min(1.0, v)) * 100)))

    def next_chapter(self):
        self.mp.next_chapter()

    def previous_chapter(self):
        self.mp.previous_chapter()

    def audio_tracks(self) -> list:
        out = []
        for tid, name in self.mp.audio_get_track_description() or []:
            if tid >= 0:
                out.append((tid, name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)))
        return out

    def next_audio(self) -> str:
        tracks = self.audio_tracks()
        if len(tracks) < 2:
            return ""
        cur = self.mp.audio_get_track()
        ids = [t for t, _ in tracks]
        i = (ids.index(cur) + 1) % len(ids) if cur in ids else 0
        self.mp.audio_set_track(ids[i])
        return tracks[i][1]

    # --- menu del DVD
    def in_menu(self) -> bool:
        """Il DVD sta mostrando un menu (le frecce scelgono le voci invece di andare avanti/indietro)?"""
        try:
            titles = list(self.mp.get_full_title_descriptions() or [])
            t = self.mp.get_title()
            if 0 <= t < len(titles) and titles[t].flags & 0x3:   # libvlc_title_menu | libvlc_title_interactive
                return True
            # dvdnav: i menu stanno nel titolo 0, senza durata
            return t == 0 and len(titles) > 1 and self.mp.get_length() <= 0
        except Exception:                         # noqa: BLE001
            pass
        return False

    def navigate(self, what: str):
        modes = {"activate": 0, "up": 1, "down": 2, "left": 3, "right": 4, "menu": 5}
        self.mp.navigate(modes[what])
