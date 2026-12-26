"""Sorveglia le unità CD/DVD: sa sempre che disco c'è dentro e avvisa quando ne viene inserito uno.

Un thread controlla le unità ogni pochi secondi (lettura dell'indice per i CD audio, etichetta e numero
di serie per i dischi con file: operazioni rapide che non fanno girare il disco a vuoto). Quando
trova un disco nuovo lo identifica del tutto (titoli da MusicBrainz, album di un MP3 CD, titoli di un
DVD video) e poi avvisa: `changed` per aggiornare Musica e TV, `inserted` per la notifica.
I dischi già presenti all'avvio di Qube non generano notifiche.
"""
import threading
import time

from PySide6.QtCore import QObject, Signal

import log

POLL_S = 2.5
_UNSEEN = object()


class DiscMonitor(QObject):
    changed = Signal()               # dischi o stato di lettura cambiati
    inserted = Signal(object)        # disco appena inserito e identificato (cdaudio.DiscInfo | discs.DataDisc)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.discs: dict = {}        # unità -> disco identificato
        self.reading: dict = {}      # unità -> messaggio ("Lettura del disco…") mentre lo identifica
        self.drives: list = []
        self._keys: dict = {}        # unità -> chiave rapida dell'ultimo disco visto
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._first = True
        self._thread = threading.Thread(target=self._run, name="qube-discs", daemon=True)
        self._thread.start()

    # --- per l'interfaccia
    def music_disc(self):
        """Primo disco con musica (CD audio, MP3 CD, DVD con musica)."""
        return next((d for d in self.discs.values() if getattr(d, "kind", "audio") != "video"), None)

    def video_disc(self):
        return next((d for d in self.discs.values() if getattr(d, "kind", "") == "video"), None)

    def status(self) -> str:
        if self.reading:
            return next(iter(self.reading.values()))
        if not self.drives:
            return "Nessuna unità CD/DVD su questo PC"
        return "Inserisci un CD audio, un MP3 CD o un DVD"

    def refresh(self):
        """Ricontrolla subito (es. dopo un'importazione o quando si apre la vista Disco)."""
        self._keys.clear()
        self._wake.set()

    def stop(self):
        self._stop.set()
        self._wake.set()

    # --- thread
    def _run(self):
        while not self._stop.is_set():
            try:
                self._scan()
            except Exception as e:
                log.warning("Dischi: controllo delle unità non riuscito: %s", e)
            self._first = False
            self._wake.wait(POLL_S)
            self._wake.clear()

    def _quick_key(self, drive: str):
        """Chiave che cambia quando cambia il disco: ("audio", disc ID, info) o ("data", chiave, vol)."""
        import cdaudio
        import discs
        audio = cdaudio.read_disc(drive, online=False)
        if audio is not None:
            return audio.disc_id, ("audio", audio)
        vol = discs.volume_info(drive)
        if vol is not None:
            return discs.disc_key(drive, vol), ("data", vol)
        return None, None

    def _scan(self):
        import cdaudio
        import discs
        drives = cdaudio.cd_drives()
        if drives != self.drives:
            self.drives = drives
            self.changed.emit()
        for d in list(self.discs):
            if d not in drives:
                self._remove(d)
        for d in drives:
            key, what = self._quick_key(d)
            prev = self._keys.get(d, _UNSEEN)
            if key == prev and (key is None or d in self.discs):
                continue
            self._keys[d] = key
            if key is None:
                self._remove(d)
                continue
            first = self._first
            self.reading = {**self.reading, d: "Lettura del disco…"}
            self.changed.emit()
            t0 = time.monotonic()
            info = None
            try:
                if what[0] == "audio":
                    info = cdaudio.read_disc(d, online=True) or what[1]
                else:
                    last = [0.0]

                    def progress(i, n):
                        now = time.monotonic()
                        if now - last[0] > 0.5 and n:
                            last[0] = now
                            self.reading = {**self.reading, d: f"Lettura del disco…  {i} di {n} file"}
                            self.changed.emit()
                    info = discs.probe(d, what[1], progress=progress)
                    if info is not None and getattr(info, "kind", "") == "video":
                        try:                       # titolo vero, trama e locandina da internet
                            import mediainfo
                            mediainfo.enrich_dvd(info)
                        except Exception as e:     # noqa: BLE001
                            log.info("DVD: informazioni da internet non disponibili: %s", e)
            except Exception as e:
                log.warning("Dischi: %s non identificato: %s", d, e)
            reading = dict(self.reading)
            reading.pop(d, None)
            self.reading = reading
            if info is not None:
                self.discs = {**self.discs, d: info}
                log.info("Dischi: %s pronto in %.1f s", d, time.monotonic() - t0)
            else:
                self.discs = {k: v for k, v in self.discs.items() if k != d}
            self.changed.emit()
            if info is not None and not first:
                self.inserted.emit(info)

    def _remove(self, drive: str):
        self._keys.pop(drive, None)
        if drive in self.discs or drive in self.reading:
            self.discs = {k: v for k, v in self.discs.items() if k != drive}
            self.reading = {k: v for k, v in self.reading.items() if k != drive}
            log.info("Dischi: %s espulso", drive)
            self.changed.emit()
