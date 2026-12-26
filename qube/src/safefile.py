"""Scrittura sicura dei file di Qube (impostazioni, libreria, indici della musica…).

Il file nuovo si scrive accanto con un nome tutto suo (processo e thread: due salvataggi insieme non si
pestano mai i piedi) e poi prende il posto di quello vecchio in un colpo solo. Su Windows lo scambio può
fallire per un istante con «il file è usato da un altro processo» (WinError 32): un antivirus che controlla
il file appena scritto, l'indicizzazione, un'altra copia di Qube che lo sta leggendo. Allora si riprova per
qualche decimo di secondo e, se proprio non va, si scrive direttamente sul file. Così le impostazioni si
salvano sempre, senza finestre d'errore.
"""
import os
import threading
import time
from pathlib import Path

_locks: dict = {}
_locks_guard = threading.Lock()
RETRY_DELAYS = (0.02, 0.05, 0.1, 0.15, 0.25, 0.4, 0.6)      # circa 1,6 secondi in tutto


def _lock_for(path: Path) -> threading.Lock:
    key = os.path.normcase(str(path))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.Lock()
        return lock


def _busy(e: OSError) -> bool:
    """Errori passeggeri di Windows: file in uso (32, 33) o accesso negato mentre un altro lo tiene aperto (5)."""
    return isinstance(e, PermissionError) or getattr(e, "winerror", None) in (5, 32, 33)


def write_text(path, text: str, encoding: str = "utf-8") -> None:
    """Scrive `text` in `path` sostituendo il file in un colpo solo. Solleva OSError solo se è impossibile."""
    path = Path(path)
    with _lock_for(path):
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            try:
                tmp.write_text(text, encoding=encoding)
            except FileNotFoundError:            # cartella cancellata mentre Qube era aperto: si ricrea
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(text, encoding=encoding)
        except OSError:
            _drop(tmp)
            raise
        last = None
        for delay in (0.0, *RETRY_DELAYS):
            if delay:
                time.sleep(delay)
            try:
                os.replace(tmp, path)
                if last is not None:
                    import log
                    log.info("Salvataggio di %s riuscito al nuovo tentativo (%s)", path.name, last)
                return
            except OSError as e:
                if not _busy(e):
                    _drop(tmp)
                    raise
                last = e
        # lo scambio non riesce (qualcuno tiene il file aperto senza permettere di sostituirlo): si scrive dentro
        try:
            with open(path, "w", encoding=encoding) as f:
                f.write(text)
            import log
            log.warning("Salvataggio di %s: sostituzione impossibile (%s), scritto direttamente", path.name, last)
        finally:
            _drop(tmp)


def _drop(tmp: Path) -> None:
    try:
        tmp.unlink()
    except OSError:
        pass


def cleanup(folder, stem: str) -> None:
    """Toglie i file temporanei rimasti da salvataggi interrotti (Qube chiuso a metà)."""
    try:
        for p in Path(folder).glob(f"{stem}.*.tmp"):
            if time.time() - p.stat().st_mtime > 60:
                _drop(p)
        old = Path(folder) / f"{stem}.tmp"              # nome usato fino alla 2.28.7
        if old.exists() and time.time() - old.stat().st_mtime > 60:
            _drop(old)
    except OSError:
        pass
