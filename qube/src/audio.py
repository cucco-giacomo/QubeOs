"""Uscita audio di Qube (Impostazioni › Audio).

- outputs(): le uscite audio (casse, cuffie, TV via HDMI…), con quella predefinita del sistema.
- choose(id): Qube usa quell'uscita (musica, video, suoni) e la rende anche la predefinita di
  PipeWire (pactl), così anche i giochi e le app della TV suonano lì.
- track(output): le QAudioOutput/QSoundEffect create da Qube seguono l'uscita scelta, anche quando
  si collega/scollega un dispositivo o cambia la predefinita del sistema.
"""
from __future__ import annotations

import sys
import weakref

import log

_wanted = ""                     # id del dispositivo scelto ("" = predefinita del sistema)
_tracked: list = []              # weakref a QAudioOutput / QSoundEffect
_devices = None                  # QMediaDevices (tenuto in vita per il segnale)


def _qt():
    try:
        from PySide6.QtMultimedia import QMediaDevices
        return QMediaDevices
    except ImportError:
        return None


def _id(dev) -> str:
    raw = bytes(dev.id())
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.hex()


def outputs() -> list[dict]:
    """[{id, name, default}] delle uscite audio."""
    QMediaDevices = _qt()
    if QMediaDevices is None:
        return []
    default = QMediaDevices.defaultAudioOutput()
    did = _id(default) if not default.isNull() else ""
    return [{"id": _id(d), "name": d.description(), "default": _id(d) == did}
            for d in QMediaDevices.audioOutputs()]


_last = None                     # (quando, dispositivo): il mixer lo chiede a ogni suono


def device(fresh: bool = False):
    """QAudioDevice da usare (quello scelto se collegato, altrimenti la predefinita). Ricordato per un paio di
    secondi: i suoni dell'interfaccia lo chiedono a ogni spostamento, e su Windows elencare le uscite costa;
    quando cambiano i dispositivi (o l'uscita scelta) si rilegge subito."""
    global _last
    import time
    QMediaDevices = _qt()
    if QMediaDevices is None:
        return None
    now = time.monotonic()
    if not fresh and _last is not None and now - _last[0] < 2.0:
        return _last[1]
    dev = None
    if _wanted:
        for d in QMediaDevices.audioOutputs():
            if _id(d) == _wanted:
                dev = d
                break
    if dev is None:
        dev = QMediaDevices.defaultAudioOutput()
    _last = (now, dev)
    return dev


def _watch():
    global _devices
    if _devices is not None:
        return
    QMediaDevices = _qt()
    if QMediaDevices is None:
        return
    try:
        _devices = QMediaDevices()
        _devices.audioOutputsChanged.connect(apply)
    except Exception as e:                       # noqa: BLE001
        log.warning("Audio: impossibile seguire i dispositivi: %s", e)


def track(output) -> None:
    """Fa seguire a `output` (QAudioOutput o QSoundEffect) l'uscita scelta."""
    _watch()
    _tracked.append(weakref.ref(output))
    _set(output, device())


def _set(output, dev) -> None:
    if dev is None or dev.isNull():
        return
    try:
        if hasattr(output, "setDevice"):
            if output.device() != dev:
                output.setDevice(dev)
        else:
            if output.audioDevice() != dev:
                output.setAudioDevice(dev)
    except RuntimeError:                         # oggetto Qt già distrutto
        pass


def apply() -> None:
    dev = device(fresh=True)
    alive = []
    for ref in _tracked:
        out = ref()
        if out is not None:
            _set(out, dev)
            alive.append(ref)
    _tracked[:] = alive


def configure(wanted: str) -> None:
    """All'avvio, dalle impostazioni (senza toccare il sistema)."""
    global _wanted
    _wanted = wanted or ""
    _watch()                                     # dispositivi collegati o scollegati: si rilegge subito
    apply()


def choose(wanted: str) -> str:
    """Sceglie l'uscita. Restituisce un messaggio per l'utente."""
    global _wanted
    _wanted = wanted or ""
    msg = ""
    if wanted:
        if set_system_default(wanted):
            msg = "Uscita audio cambiata (per tutto il sistema)"
        else:
            msg = "Uscita audio cambiata per Qube (il sistema non ha permesso di cambiare la sua)"
    apply()
    return msg


# --- uscita e volume del sistema (PipeWire) ---------------------------------------------------

def _run(argv: list[str]) -> str | None:
    import subprocess
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def set_system_default(qt_id: str) -> bool:
    """Rende l'uscita la predefinita del sistema: su PipeWire l'id di Qt è il nome del sink di PulseAudio."""
    name = qt_id.decode() if isinstance(qt_id, (bytes, bytearray)) else str(qt_id)
    ok = _run(["pactl", "set-default-sink", name]) is not None
    log.info("Audio: uscita predefinita %s -> %s", name, "ok" if ok else "non riuscita")
    return ok


def system_volume():
    """Volume dell'uscita predefinita (0..1), o None senza PipeWire."""
    out = _run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"])
    if not out:
        return None
    try:
        return max(0.0, min(1.0, float(out.split()[1])))
    except (IndexError, ValueError):
        return None


def set_system_volume(v: float) -> bool:
    return _run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", f"{max(0.0, min(1.0, v)):.2f}"]) is not None
