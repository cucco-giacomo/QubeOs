"""Controllo delle dipendenze su Qube OS.

Su Qube OS tutto quello che serve è già nell'immagine del sistema (pacchetti Fedora): qui si controlla
soltanto che ci sia, e si scrive nel registro e in Impostazioni › Informazioni cosa manca e a cosa serve.
- ensure_core(): prima di importare Qt. Senza Python 3.10+ o PySide6 6.8+ Qube non parte e lo dice.
- check(): librerie facoltative e programmi esterni (gamescope, MangoHud, umu-run, Flatpak…).
"""
from __future__ import annotations

import importlib.util
import shutil
import sys
import threading
from dataclasses import dataclass

MIN_PYTHON = (3, 10)
MIN_PYSIDE = "6.8"

# modulo, pacchetto (Fedora), versione minima, a cosa serve
OPTIONAL = [
    ("numpy", "python3-numpy", "1.26", "visualizzatore musicale e importazione dei CD"),
    ("soundfile", "python3-soundfile", "0.13", "suoni e musiche di Qube (MP3) e importazione dei CD"),
    ("mutagen", "python3-mutagen", "1.47", "tag e copertine della libreria musicale"),
    ("pygame", "python3-pygame-ce", "2.5", "controller (lettura con SDL)"),
    ("evdev", "python3-evdev", "", "controller come mouse nelle app della TV"),
    ("Xlib", "python3-xlib", "", "finestre di giochi e overlay in gamescope"),
    ("certifi", "python3-certifi", "", "certificati HTTPS (meteo, copertine, download)"),
    ("PySide6.QtWebEngineWidgets", "python3-pyside6", "", "browser della TV"),
]
# programma, pacchetto, a cosa serve
PROGRAMS = [
    ("gamescope", "gamescope", "sessione di Qube a schermo intero"),
    ("mangohud", "mangohud", "FPS e tempi dei fotogrammi dei giochi"),
    ("umu-run", "umu-launcher", "giochi Windows aggiunti a mano (Proton)"),
    ("flatpak", "flatpak", "Store di Qube: app e launcher"),
    ("nmcli", "NetworkManager", "rete e Wi-Fi"),
    ("bluetoothctl", "bluez", "controller e cuffie Bluetooth"),
    ("cd-paranoia", "libcdio-paranoia", "importazione dei CD audio"),
]


@dataclass
class Dep:
    name: str           # come lo vede l'utente
    feature: str        # a cosa serve
    ok: bool
    detail: str = ""    # versione trovata, o cosa manca
    pip: str = ""       # compatibilità: su Qube OS non si installa niente con pip
    external: bool = False


def frozen() -> bool:
    """Compatibilità: su Qube OS Qube gira dai sorgenti installati nell'immagine."""
    return True


def _vtuple(v: str) -> tuple:
    out = []
    for part in v.replace("-", ".").split("."):
        digits = "".join(c for c in part if c.isdigit())
        if not digits:
            break
        out.append(int(digits))
    return tuple(out)


def _version(dist: str) -> str:
    try:
        from importlib.metadata import version
        return version(dist)
    except Exception:                                  # noqa: BLE001
        return ""


def _has(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def ensure_core() -> None:
    """Python e PySide6: senza, Qube non parte. Va chiamata prima di qualsiasi import di Qt."""
    problems = []
    if sys.version_info < MIN_PYTHON:
        problems.append(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} o più recente (questo è {sys.version.split()[0]})")
    if not _has("PySide6"):
        problems.append(f"PySide6 {MIN_PYSIDE} o più recente (non installato)")
    else:
        v = _version("PySide6") or _version("PySide6-Essentials")
        if v and _vtuple(v) < _vtuple(MIN_PYSIDE):
            problems.append(f"PySide6 {MIN_PYSIDE} o più recente (installato: {v})")
    if not problems:
        return
    text = "Per avviare Qube serve:\n" + "\n".join(f"  - {p}" for p in problems) + \
        "\nAggiorna Qube OS (Impostazioni › Sistema › Aggiornamenti) o reinstallalo."
    sys.stderr.write(text + "\n")
    if shutil.which("zenity"):
        import subprocess
        subprocess.run(["zenity", "--error", "--title=Qube", "--text=" + text])
    sys.exit(1)


def check() -> list[Dep]:
    """Stato di librerie facoltative e programmi esterni. Veloce: non importa niente di pesante."""
    importlib.invalidate_caches()
    out: list[Dep] = []
    for module, pkg, minimum, feature in OPTIONAL:
        name = module if module != "PySide6.QtWebEngineWidgets" else "Qt WebEngine"
        if not _has(module):
            out.append(Dep(name, feature, False, f"manca il pacchetto {pkg}"))
            continue
        v = _version(module) or _version(module.replace("pygame", "pygame-ce"))
        if v and minimum and _vtuple(v) < _vtuple(minimum):
            out.append(Dep(name, feature, False, f"versione {v}, serve {minimum}+"))
        else:
            out.append(Dep(name, feature, True, v))
    out += _external()
    return out


def _external() -> list[Dep]:
    out = []
    for prog, pkg, feature in PROGRAMS:
        ok = shutil.which(prog) is not None
        out.append(Dep(prog, feature, ok, "presente" if ok else f"manca il pacchetto {pkg}", external=True))
    try:
        import vlcbackend
        ok = vlcbackend.available()
        out.append(Dep("VLC", "CD audio e DVD", ok, "presente" if ok else "manca il pacchetto vlc-libs",
                       external=True))
    except Exception as e:                             # noqa: BLE001
        out.append(Dep("VLC", "CD audio e DVD", False, str(e), external=True))
    return out


def missing(deps: list[Dep]) -> list[Dep]:
    return [d for d in deps if not d.ok and not d.external]


def summary(deps: list[Dep]) -> str:
    bad = [d for d in deps if not d.ok]
    return "tutte presenti" if not bad else ", ".join(f"{d.name} ({d.detail}: {d.feature})" for d in bad)


def install(deps: list[Dep], on_done) -> None:
    """Su Qube OS le librerie arrivano con gli aggiornamenti del sistema: niente da installare qui."""
    threading.Thread(target=lambda: on_done(False), daemon=True).start()
