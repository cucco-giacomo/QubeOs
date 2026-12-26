"""Sessione di gioco: tiene traccia dei processi del gioco avviato da Qube.

Serve per sospenderlo quando si preme il tasto Guida (overlay), riprenderlo, riportarlo davanti
e chiuderlo a forza. I processi del gioco sono quelli il cui programma sta nelle cartelle del gioco
(per Steam: steamapps/common/<gioco>; per gli altri: la cartella del programma). Per i giochi Windows
(Proton/Wine) conta il percorso del .exe, non quello di Wine (linuxsys.game_path).
"""
import os
import signal
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

import linuxsys
import log

START_TIMEOUT = 240          # secondi di attesa del primo processo (Steam può metterci un po')
STEAM_EXES = {"steam", "steamwebhelper", "reaper", "steamerrorreporter", "pressure-vessel", "srt-bwrap",
              "wineserver", "steam-runtime-l"}


def _signal(pid: int, sig) -> bool:
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


def terminate(pid: int) -> bool:
    return _signal(pid, signal.SIGKILL)


def command_line(pid: int) -> str:
    """Riga di comando di un altro processo (/proc/<pid>/cmdline)."""
    return " ".join(linuxsys.process_cmdline(pid))


JAVA_EXES = {"java", "javaw"}


def game_processes(folders: list[str], cmd_keys=(), exclude=()) -> dict[int, str]:
    """{pid: percorso} dei processi il cui eseguibile sta in una delle cartelle; con `cmd_keys` anche i
    processi Java la cui riga di comando contiene una di quelle parole (Minecraft da Prism, Lunar…).
    Legge la fotografia dei processi del thread di workers: nessuna chiamata di sistema qui."""
    if not (folders or cmd_keys):
        return {}
    import workers
    me = os.getpid()
    out = {}
    skip = STEAM_EXES | {x.lower() for x in exclude}
    for pid, exe, path, cmd in workers.monitor().processes():
        if pid == me or exe in skip:
            continue
        if path and any(path.startswith(f) for f in folders):
            out[pid] = path
        elif cmd_keys and cmd and any(k in cmd for k in cmd_keys):
            out[pid] = path or exe
    return out


class GameSession(QObject):
    changed = Signal()      # avviato / sospeso / ripreso
    ended = Signal()

    def __init__(self, game, folders: list[Path], parent=None, cmd_keys=(), exclude=(), timeout: float = START_TIMEOUT):
        super().__init__(parent)
        self.game = game
        self.folders = [str(Path(f)).lower().rstrip("/") + "/" for f in folders if f]
        self.cmd_keys = [k.replace("\\", "/").lower() for k in cmd_keys]
        self.exclude = set(exclude)
        self.timeout = timeout
        import workers
        workers.monitor().want(True)          # fotografie dei processi ogni 1,5 s finché il gioco è aperto
        workers.monitor().listen(self.refresh)
        self.pids: dict[int, str] = {}
        self.suspended = False
        self._frozen: list[int] = []         # processi effettivamente messi in pausa
        self._seen = False
        self._started = time.monotonic()
        self._timer = QTimer(self)             # di riserva: di solito aggiorna la fotografia dei processi
        self._timer.setInterval(5000)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()
        log.info("Sessione: %r, cartelle %s%s", game.name, self.folders,
                 f", Java con {self.cmd_keys}" if self.cmd_keys else "")

    @property
    def running(self) -> bool:
        return bool(self.pids)

    @property
    def active(self) -> bool:
        """Il gioco è (o sta per essere) in esecuzione."""
        return self.running or not self._seen

    def refresh(self):
        pids = game_processes(self.folders, self.cmd_keys, self.exclude)
        if pids:
            if not self._seen:
                log.info("Sessione: %r avviato, processi %s", self.game.name, sorted(pids))
            self._seen = True
            if set(pids) != set(self.pids):
                self.pids = pids
                self.changed.emit()
            else:
                self.pids = pids
        elif self._seen or time.monotonic() - self._started > self.timeout:
            self._end()

    def _end(self):
        self._timer.stop()
        import workers
        if not getattr(self, "_released", False):
            self._released = True
            workers.monitor().want(False)
            workers.monitor().unlisten(self.refresh)
        if self.suspended:
            self.resume()
        self.pids = {}
        self.suspended = False
        log.info("Sessione: %r terminata", self.game.name)
        self.ended.emit()

    def suspend(self) -> bool:
        """Mette in pausa solo i processi del gioco che hanno una finestra: launcher, anti-cheat e gestori
        dei crash (frequenti nei giochi Steam) restano attivi, altrimenti il gioco o Steam possono bloccarsi."""
        if not self.pids or self.suspended:
            return False
        import winctl
        windowed = {winctl._pid_of(h) for h in winctl.windows_of(set(self.pids))}
        targets = [pid for pid in self.pids if pid in windowed] or list(self.pids)
        skipped = [pid for pid in self.pids if pid not in targets]
        winctl.frozen_pids.update(targets)
        ok = [pid for pid in targets if _signal(pid, signal.SIGSTOP)]
        self._frozen = ok
        if not ok:
            winctl.frozen_pids.difference_update(targets)
        self.suspended = bool(ok)
        log.info("Sessione: %r sospeso %s (lasciati attivi: %s)", self.game.name,
                 [self.pids.get(p, p) for p in ok], [self.pids.get(p, p) for p in skipped] or "nessuno")
        self.changed.emit()
        return self.suspended

    def resume(self) -> None:
        if not self.suspended:
            return
        import winctl
        for pid in self._frozen:
            _signal(pid, signal.SIGCONT)
        winctl.frozen_pids.difference_update(self._frozen)
        self._frozen = []
        self.suspended = False
        log.info("Sessione: %r ripreso", self.game.name)
        self.changed.emit()

    def focus(self) -> bool:
        """Porta davanti la finestra principale del gioco."""
        import winctl
        wins = winctl.windows_of(set(self.pids))
        return bool(wins) and winctl.bring_to_front(wins[0])

    def kill(self) -> None:
        """Chiusura forzata di tutti i processi del gioco."""
        pids = list(self.pids) or list(game_processes(self.folders, self.cmd_keys, self.exclude))
        log.info("Sessione: chiusura forzata di %r, processi %s", self.game.name, pids)
        for pid in pids:
            terminate(pid)
        self._end()

    def is_foreground(self) -> bool:
        import winctl
        return winctl.foreground_pid() in self.pids
