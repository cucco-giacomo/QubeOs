"""Lavoro in parallelo: Qube tiene libera l'interfaccia e sposta il lavoro pesante su altri thread.

- run(fn, done, fail): esegue fn in un gruppo di thread (pool) e chiama done/fail nel thread dell'interfaccia;
- post(fn): esegue fn nel thread dell'interfaccia (da qualsiasi thread);
- monitor(): un solo thread che legge i processi in esecuzione (nome, percorso, riga di comando di Java) e ne
  tiene l'ultima fotografia. Sessioni di gioco e app della TV la leggono senza chiamate di sistema: prima
  ognuno elencava da sé tutti i processi, più volte al secondo e nel thread dell'interfaccia.
"""
from __future__ import annotations

import concurrent.futures
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

import log

_pool: concurrent.futures.ThreadPoolExecutor | None = None
_bridge = None


class _Bridge(QObject):
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._run)

    @staticmethod
    def _run(fn):
        try:
            fn()
        except Exception as e:
            log.warning("Lavoro in background: %s", e)


def init() -> None:
    """Da chiamare nel thread dell'interfaccia, dopo aver creato QApplication."""
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()


def pool() -> concurrent.futures.ThreadPoolExecutor:
    global _pool
    if _pool is None:
        n = max(2, min(6, (os.cpu_count() or 4) - 1))
        _pool = concurrent.futures.ThreadPoolExecutor(max_workers=n, thread_name_prefix="qube")
    return _pool


def ready() -> bool:
    """True se i risultati dei thread possono tornare all'interfaccia (init() già chiamato)."""
    return _bridge is not None


_closing = False


def post(fn) -> None:
    """Esegue fn nel thread dell'interfaccia."""
    if _closing:
        return                      # Qube si sta chiudendo: i risultati non servono più
    if _bridge is None:
        fn()
    else:
        _bridge.call.emit(fn)


def run(fn, done=None, fail=None):
    """fn in background; done(risultato) o fail(errore) tornano nel thread dell'interfaccia."""
    def job():
        try:
            res = fn()
        except Exception as e:
            log.warning("Lavoro in background non riuscito: %s", e)
            if fail is not None:
                post(lambda err=e: fail(err))
            return
        if done is not None:
            post(lambda: done(res))
    return pool().submit(job)


def shutdown() -> None:
    global _closing
    _closing = True
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
    if _monitor is not None:
        _monitor.stop()


# --------------------------------------------------------------------------- processi

JAVA = {"java", "javaw"}


class ProcessMonitor:
    """Fotografia dei processi aggiornata da un thread: ogni 1,5 s quando qualcuno la sta usando (gioco
    in corso, app della TV aperte), ogni 5 s altrimenti. Percorsi e righe di comando si leggono una
    volta sola per processo."""

    def __init__(self):
        self._lock = threading.Lock()
        self._procs: list[tuple[int, str, str, str]] = []      # pid, nome, percorso, riga di comando (Java)
        self._paths: dict = {}
        self._cmds: dict = {}
        self._interest = 0
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None
        self.stamp = 0.0
        self._listeners: list = []

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="qube-processi", daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def want(self, on: bool) -> None:
        """Qualcuno ha bisogno di dati freschi (sessione di gioco, app della TV)."""
        with self._lock:
            self._interest = max(0, self._interest + (1 if on else -1))
        if on:
            self.wake()

    def wake(self) -> None:
        self.start()
        self._wake.set()

    def listen(self, fn) -> None:
        """fn() viene chiamata nel thread dell'interfaccia a ogni nuova fotografia."""
        self._listeners.append(fn)

    def unlisten(self, fn) -> None:
        if fn in self._listeners:
            self._listeners.remove(fn)

    def processes(self) -> list[tuple[int, str, str, str]]:
        self.start()
        with self._lock:
            return list(self._procs)

    def pids_named(self, exe_name: str) -> set[int]:
        name = exe_name.lower()
        return {p[0] for p in self.processes() if p[1] == name}

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._scan()
                post(self._notify)
            except Exception as e:
                log.warning("Elenco dei processi non riuscito: %s", e)
            with self._lock:
                wait = 1.5 if self._interest else 5.0
            self._wake.wait(wait)
            self._wake.clear()

    def _scan(self):
        import steamaccounts
        import winctl
        from session import command_line
        out, alive = [], set()
        for pid, exe in steamaccounts._processes():
            key = (pid, exe)
            alive.add(key)
            path = self._paths.get(key)
            if path is None:
                path = self._paths[key] = winctl._process_path(pid).lower()
            low = exe.lower()
            cmd = ""
            if low in JAVA:
                cmd = self._cmds.get(key)
                if cmd is None:
                    cmd = self._cmds[key] = command_line(pid).lower()
            out.append((pid, low, path, cmd))
        for cache in (self._paths, self._cmds):
            for k in [k for k in cache if k not in alive]:
                del cache[k]
        with self._lock:
            self._procs = out
            self.stamp = time.monotonic()

    def _notify(self):
        for fn in list(self._listeners):
            try:
                fn()
            except Exception as e:
                log.warning("Aggiornamento dai processi: %s", e)


_monitor: ProcessMonitor | None = None


def monitor() -> ProcessMonitor:
    global _monitor
    if _monitor is None:
        _monitor = ProcessMonitor()
    return _monitor
