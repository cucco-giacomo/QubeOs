"""Scatti dell'interfaccia: dove si ferma Qube quando, su un certo PC, lo scorrimento si blocca per un istante.

Con qView in primo piano il controllo dei blocchi di main.py (install_hang_watch) batte ogni BEAT ms invece che
ogni 2 secondi: se il thread dell'interfaccia resta fermo più di LIMIT secondi, faulthandler (scritto in C:
funziona anche mentre il thread fermo tiene il lock di Python) scrive in blocchi.log dove si trovava ogni thread,
e qube.log riporta quanto è durato. Al massimo MAX_DUMPS stack per sessione, così il file resta piccolo.
Con qView chiusa o dietro un gioco resta solo il controllo dei blocchi lunghi (20 s, in crash.log).
"""
from __future__ import annotations

import time

import log

LIMIT = 0.5          # secondi: oltre, uno scatto si vede bene
BEAT = 200           # ms tra un controllo e l'altro mentre si sorveglia
MAX_DUMPS = 10
MAX_BYTES = 256 * 1024

watching = None      # funzione: True quando sorvegliare (qView visibile e in primo piano)
_file = None
_last = 0.0
_short = False       # l'ultimo armamento era quello breve (blocchi.log)
_dumps = 0


def open_file(folder, version: str) -> None:
    global _file
    if _file is not None:
        return
    path = folder / "blocchi.log"
    try:
        big = path.exists() and path.stat().st_size > MAX_BYTES
        _file = open(path, "w" if big else "a", encoding="utf-8")
        _file.write(f"\n--- Qube {version} · {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n")
        _file.flush()
    except OSError:
        _file = None


def active() -> bool:
    if watching is None or _file is None or _dumps >= MAX_DUMPS:
        return False
    try:
        return bool(watching())
    except Exception:                            # noqa: BLE001
        return False


def beat(crash_file) -> int:
    """Chiamata dal timer del controllo dei blocchi. Riarma faulthandler e restituisce il prossimo intervallo."""
    global _last, _short, _dumps
    import faulthandler
    now = time.monotonic()
    gap = now - _last if _last else 0.0
    _last = now
    if _short and gap >= LIMIT + 0.05:
        _dumps += 1
        ms = int(gap * 1000)
        log.warning("Interfaccia ferma per %d ms (dove si trovava: blocchi.log)", ms)
        try:
            _file.write(f"--- qui sopra: interfaccia ferma per {ms} ms, alle {time.strftime('%H:%M:%S')} ---\n")
            _file.flush()
        except (OSError, AttributeError, ValueError):
            pass
    _short = active()
    try:
        if _short:
            faulthandler.dump_traceback_later(LIMIT, repeat=False, file=_file, exit=False)
        elif crash_file is not None:
            faulthandler.dump_traceback_later(20, repeat=False, file=crash_file, exit=False)
    except Exception:                            # noqa: BLE001
        _short = False
    return BEAT if _short else 2000
