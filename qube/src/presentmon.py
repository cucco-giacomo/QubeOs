"""Tempi dei fotogrammi dei giochi con MangoHud (al posto di PresentMon, che è solo per Windows).

Qube avvia i giochi con MANGOHUD=1 e una configurazione che scrive il registro dei fotogrammi in una
cartella di Qube (config_env). PresentMonRun legge in coda il CSV più recente e chiama on_frame per ogni
fotogramma, con le stesse chiavi di prima ("frame" in millisecondi, "gpu_busy"…).
Il nome del modulo resta per compatibilità con perf.py, perfui.py e qsettings.py.
"""
from __future__ import annotations

import csv
import os
import shutil
import threading
import time
from pathlib import Path

import log


def tools_dir() -> Path:
    from library import data_dir
    d = data_dir() / "perf" / "mangohud"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_exe() -> Path | None:
    exe = shutil.which("mangohud")
    return Path(exe) if exe else None


def download(progress=lambda msg: None) -> Path | None:
    """Su Qube OS MangoHud fa parte del sistema: niente da scaricare."""
    return find_exe()


def config_env(log_frames: bool, show_fps: bool) -> dict:
    """Variabili per il gioco: registro dei fotogrammi (prestazioni) e/o contatore FPS dentro il gioco."""
    if not (log_frames or show_fps) or find_exe() is None:
        return {}
    opts = ["no_display" if not show_fps else "fps_only", "position=top-right"]
    if log_frames:
        opts += [f"output_folder={tools_dir()}", "autostart_log=1", "log_interval=0", "log_duration=0"]
    return {"MANGOHUD": "1", "MANGOHUD_CONFIG": ",".join(opts)}


class PresentMonRun:
    """Legge il registro di MangoHud del gioco in corso (dal suo thread)."""

    def __init__(self, exe: Path, pid: int, on_frame):
        self.pid = pid
        self._stop = threading.Event()
        self._started = time.time()
        self.thread = threading.Thread(target=self._read, args=(on_frame,), daemon=True)
        self.thread.start()

    @property
    def running(self) -> bool:
        return not self._stop.is_set() and self.thread.is_alive()

    def _newest(self) -> Path | None:
        files = [p for p in tools_dir().glob("*.csv") if p.stat().st_mtime >= self._started - 2]
        return max(files, key=lambda p: p.stat().st_mtime) if files else None

    def _read(self, on_frame):
        path = None
        while not self._stop.is_set() and path is None:
            path = self._newest()
            if path is None:
                time.sleep(1.0)
        if path is None:
            return
        n = 0
        cols = None
        with open(path, encoding="utf-8", errors="ignore") as f:
            while not self._stop.is_set():
                line = f.readline()
                if not line:
                    time.sleep(0.25)
                    continue
                row = next(csv.reader([line]), [])
                if not row:
                    continue
                if cols is None:
                    if "frametime" in row:
                        cols = {name: i for i, name in enumerate(row)}
                    continue
                try:
                    fr = {"frame": float(row[cols["frametime"]])}
                    if "gpu_load" in cols:
                        fr["gpu_busy"] = fr["frame"] * float(row[cols["gpu_load"]]) / 100
                except (ValueError, IndexError):
                    continue
                if 0.05 < fr["frame"] < 5000:
                    n += 1
                    on_frame(fr)
        log.info("MangoHud: letti %d fotogrammi da %s", n, path.name)

    def stop(self):
        self._stop.set()
