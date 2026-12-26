"""Lettore musicale di qView (QtMultimedia): libreria per album, coda di riproduzione, CD audio."""
import random
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QStandardPaths, QUrl, Signal
from PySide6.QtGui import QImage

import log
import musiclib
from musiclib import Album, Track

AUDIO_EXT = musiclib.AUDIO_EXT

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaMetaData, QMediaPlayer
    AVAILABLE = True
except ImportError:        # QtMultimedia mancante: qView funziona comunque, senza musica
    AVAILABLE = False


def default_folder() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.MusicLocation) or str(Path.home() / "Music")


def scan(folder: str) -> list[Path]:
    """Solo i percorsi (compatibilità)."""
    return musiclib.list_audio(folder)


class MusicPlayer(QObject):
    playlistChanged = Signal()           # la coda è cambiata
    libraryChanged = Signal()            # brani e album della cartella
    scanProgress = Signal(int, int)      # analisi della cartella: fatti, totale
    trackChanged = Signal(int)
    stateChanged = Signal(bool)          # True = in riproduzione
    positionChanged = Signal(int, int)   # posizione, durata (ms)
    metaChanged = Signal()
    error = Signal(str)
    pcmBuffer = Signal(object)           # blocchi audio (QAudioBuffer) che non passano da QMediaPlayer (CD con VLC)
    playlistsChanged = Signal()          # playlist dell'utente create, modificate o eliminate
    _scanned = Signal(str, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.library: list[Track] = []
        self.albums: list[Album] = []
        self.queue: list[Track] = []
        self.index = -1
        self.folder = ""
        self.scanning = False
        self.shuffle = False
        self.available = AVAILABLE
        self._scan_id = 0
        self.cd_loading = None           # (compatibilità) i CD non si copiano più
        self.cd_speed = lambda: 1        # velocità dell'unità durante l'ascolto (la imposta il Controller)
        self.cd_mode = lambda: "vlc"        # "vlc" | "verified" | "direct" (lo imposta il Controller)
        self.native = None               # CD letto da VLC integrato (cdvlc), creato quando serve
        self._autoplay = False           # play premuto mentre la libreria si sta ancora leggendo
        self.stats = musiclib.Stats()
        self.playlists = musiclib.Playlists()
        self._counted = True             # l'ascolto del brano attuale è già stato contato
        self._recommendation = None
        self._buffer_out = None
        self.visualizer_error = ""
        self._scanned.connect(self._scan_done)
        if not AVAILABLE:
            return
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        import audio as audiodev
        audiodev.track(self.audio)          # uscita scelta in Impostazioni › Audio
        self.audio.setVolume(0.7)
        self.player.positionChanged.connect(self._position)
        self.player.durationChanged.connect(lambda d: self.positionChanged.emit(self.player.position(), self.duration()))
        self.player.playbackStateChanged.connect(lambda _: self.stateChanged.emit(self.playing))
        self.player.mediaStatusChanged.connect(self._status)
        self.player.metaDataChanged.connect(self.metaChanged)
        self.player.errorOccurred.connect(self._error)

    def _position(self, pos: int):
        dur = self.duration()
        self.positionChanged.emit(pos, dur)
        if not self._counted and dur > 0 and pos >= min(30_000, dur * 0.5):
            self._counted = True
            t = self.current()
            if t is not None:
                self.stats.record(t, time.time())

    def attach_visualizer(self, callback) -> bool:
        """Riceve i blocchi audio decodificati mentre suona (QAudioBufferOutput, Qt 6.8+)."""
        if not self.available:
            self.visualizer_error = "QtMultimedia non disponibile"
            return False
        if self._buffer_out is None:
            try:
                from PySide6.QtMultimedia import QAudioBufferOutput
            except ImportError:
                import PySide6
                self.visualizer_error = (f"serve PySide6 6.8 o successivo (installato: {PySide6.__version__}). "
                                         "Aggiorna con: python -m pip install -U PySide6")
                log.warning("Visualizzatore non disponibile: %s", self.visualizer_error)
                return False
            self._buffer_out = QAudioBufferOutput(self)
            self.player.setAudioBufferOutput(self._buffer_out)
        self._buffer_out.audioBufferReceived.connect(callback)
        self.pcmBuffer.connect(callback)          # CD con VLC: l'audio arriva da cdvlc
        return True

    # --- consigli
    def recommendation(self, refresh: bool = False):
        if refresh or self._recommendation is None:
            self._recommendation = musiclib.recommend(self.albums, self.stats, time.time())
        return self._recommendation

    # --- compatibilità con il codice precedente
    @property
    def tracks(self) -> list[Track]:
        return self.queue

    # --- libreria
    def load_folder(self, folder: str) -> None:
        """Analizza la cartella in background (tag, album, copertine)."""
        first = self.folder is None or self.folder == ""
        self.folder = folder
        self._scan_id += 1
        sid = self._scan_id
        self.scanning = True
        self.libraryChanged.emit()

        def work():
            t0 = time.perf_counter()
            try:
                tracks = musiclib.take_preloaded(folder) if first else None
                if tracks is None:
                    tracks = musiclib.scan(folder, lambda a, b: self.scanProgress.emit(a, b),
                                           cancelled=lambda: sid != self._scan_id)
                self._scan_secs = time.perf_counter() - t0
            except Exception as e:
                log.error("Musica: analisi di %s fallita: %s", folder, e)
                tracks = []
            if sid == self._scan_id:
                self._scanned.emit(folder, tracks)
        threading.Thread(target=work, daemon=True).start()

    def ensure_loaded(self, folder: str) -> None:
        if folder != self.folder:
            self.load_folder(folder)

    def rescan(self) -> None:
        if self.folder:
            self.load_folder(self.folder)

    def _scan_done(self, folder: str, tracks: list):
        self.scanning = False
        self.albums = musiclib.group(tracks)
        self._recommendation = None
        self.library = [t for a in self.albums for t in a.tracks]
        log.info("Musica: %d brani, %d album in %s (%.1f s)", len(self.library), len(self.albums), folder,
                 getattr(self, "_scan_secs", 0.0))
        if not self.queue or all(not t.cd and t.path not in {x.path for x in self.library} for t in self.queue):
            cur = self.current()
            self.queue = list(self.library)
            self.index = next((i for i, t in enumerate(self.queue) if cur and t.path == cur.path), -1)
            self.playlistChanged.emit()
        self.libraryChanged.emit()
        if self._autoplay:
            self._autoplay = False
            if self.index < 0 and self.queue:
                self.play_index(0)

    def current(self) -> Track | None:
        return self.queue[self.index] if 0 <= self.index < len(self.queue) else None

    def current_path(self) -> Path | None:
        t = self.current()
        return Path(t.path) if t and not t.cd else None

    # --- comandi
    @property
    def native_on(self) -> bool:
        return self.native is not None and self.native.active

    @property
    def playing(self) -> bool:
        if self.native_on:
            return self.native.playing
        return self.available and self.player.playbackState() == QMediaPlayer.PlayingState

    @property
    def cd_active(self) -> bool:
        """Il brano attuale è una traccia di un CD audio."""
        t = self.current()
        return t is not None and bool(t.cd)

    def play_queue(self, tracks: list[Track], start: int = 0) -> None:
        """Sostituisce la coda (es. un album o un CD) e parte dal brano `start`."""
        self.queue = list(tracks)
        self.playlistChanged.emit()
        self.play_index(start)

    def play_album(self, album: Album, start: int = 0) -> None:
        self.play_queue(album.tracks, start)

    def play_index(self, i: int) -> None:
        if not self.available or not self.queue:
            return
        self.index = i % len(self.queue)
        t = self.queue[self.index]
        self._counted = False
        if t.cd:
            self._play_cd(t)
        else:
            if self.native_on:
                self.native.stop()
            self.player.setSource(QUrl.fromLocalFile(t.path))
            self.player.play()
        self.trackChanged.emit(self.index)

    # --- CD audio: li legge Qube stesso dall'unità (discserve), alla velocità scelta, senza copie
    def _play_cd(self, t: Track):
        import discserve
        speed = self.cd_speed() if callable(getattr(self, "cd_speed", None)) else 1
        mode = self.cd_mode() if callable(getattr(self, "cd_mode", None)) else "verified"
        if mode not in ("verified", "direct"):            # VLC (anche per i vecchi valori "native"/"windows")
            self._play_cd_vlc(t)
            return
        if self.native_on:
            self.native.stop()
        self.player.setSource(QUrl(discserve.cd_track_url(t.cd[0], t.cd[1], speed, mode)))
        self.player.play()
        self.metaChanged.emit()

    def _play_cd_vlc(self, t: Track):
        """Il CD lo legge VLC integrato (cdvlc); l'audio passa comunque da Qube (uscita scelta e
        visualizzatore)."""
        self.player.stop()
        self.player.setSource(QUrl())
        if self.native is None:
            import cdvlc
            try:
                self.native = cdvlc.VlcCd(self)
            except Exception as e:                # noqa: BLE001
                self.error.emit(f"{e}: scaricalo da Impostazioni › Audio › Ascolto dei CD")
                return
            self.native.positionChanged.connect(self._position)
            self.native.stateChanged.connect(lambda _p: self.stateChanged.emit(self.playing))
            self.native.finished.connect(self.next)
            self.native.error.connect(self.error.emit)
            self.native.pcm.connect(self.pcmBuffer.emit)
            self.native.set_volume(self.volume)
        self.native.play_number(t.cd[0], t.cd[1])
        self.metaChanged.emit()

    def release_cd(self):
        """All'uscita: ferma il CD e cancella eventuali copie lasciate dalle versioni precedenti."""
        if self.native is not None:
            self.native.close()
        if self.available and self.cd_active:
            self.player.stop()
            self.player.setSource(QUrl())
        import cdaudio
        import discserve
        cdaudio.clear_temp()
        discserve.stop()

    def toggle(self) -> None:
        if not self.available:
            return
        if self.index < 0:
            if self.queue:
                self.play_index(random.randrange(len(self.queue)) if self.shuffle else 0)
            elif self.scanning:
                self._autoplay = True
        elif self.native_on:
            self.native.toggle()
        elif self.playing:
            self.player.pause()
        else:
            self.player.play()

    def next(self) -> None:
        if self.queue:
            if self.shuffle and len(self.queue) > 1:
                self.play_index(random.choice([i for i in range(len(self.queue)) if i != self.index]))
            else:
                self.play_index(self.index + 1)

    def previous(self) -> None:
        if not self.queue:
            return
        if self.native_on and self.native.position() > 3000:
            self.native.seek(0)
        elif self.available and not self.native_on and self.player.position() > 3000:
            self.player.setPosition(0)
        else:
            self.play_index(self.index - 1)

    def seek(self, ms: int) -> None:
        if self.native_on:
            self.native.seek(ms)
        elif self.available:
            self.player.setPosition(max(0, ms))

    def stop(self) -> None:
        if self.native_on:
            self.native.stop()
        if self.available:
            self.player.stop()

    def duration(self) -> int:
        d = self.player.duration() if self.available and not self.native_on else 0
        t = self.current()
        return d or (int(t.duration * 1000) if t else 0)

    @property
    def volume(self) -> float:
        return self.audio.volume() if self.available else 0.0

    @volume.setter
    def volume(self, v: float) -> None:
        if self.available:
            self.audio.setVolume(max(0.0, min(1.0, v)))
        if self.native is not None:
            self.native.set_volume(v)

    # --- informazioni sul brano (prima i tag letti dalla libreria, poi quelli di QtMultimedia)
    def _meta(self, key):
        if not self.available or self.index < 0:
            return None
        v = self.player.metaData().value(key)
        return v if v not in ("", None, []) else None

    def title(self) -> str:
        t = self.current()
        if t is None:
            return ""
        return t.title or str(self._meta(QMediaMetaData.Title) or Path(t.path).stem)

    def artist(self) -> str:
        t = self.current()
        if t is None or not self.available:
            return ""
        if t.display_artist:
            return t.display_artist
        v = self._meta(QMediaMetaData.ContributingArtist) or self._meta(QMediaMetaData.AlbumArtist)
        if isinstance(v, (list, tuple)):
            v = ", ".join(map(str, v))
        return str(v or "")

    def album(self) -> str:
        t = self.current()
        if t is None:
            return ""
        return t.album or (str(self._meta(QMediaMetaData.AlbumTitle) or "") if self.available else "")

    def cover(self) -> QImage:
        t = self.current()
        if t is not None and t.cover:
            img = musiclib.cover_image(t.cover)
            if not img.isNull():
                return img
        if not self.available:
            return QImage()
        for key in (QMediaMetaData.CoverArtImage, QMediaMetaData.ThumbnailImage):
            v = self._meta(key)
            if isinstance(v, QImage) and not v.isNull():
                return v
        return QImage()

    def status(self) -> tuple | None:
        """(titolo, artista, in_riproduzione) per le tessere, None se non c'è un brano."""
        if self.index < 0:
            return None
        return self.title(), self.artist(), self.playing

    # --- interni
    def _status(self, status):
        if status == QMediaPlayer.EndOfMedia:
            self.next()

    def _error(self, err, msg):
        if err == QMediaPlayer.NoError:
            return
        if self.cd_active:
            log.warning("CD: lettura non riuscita: %s", msg)
            self.error.emit("Impossibile leggere la traccia del CD" + (f": {msg}" if msg else ""))
            return
        self.error.emit(msg or "Impossibile riprodurre il brano.")
