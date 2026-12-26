"""Funzioni di sistema di Qube OS (Linux): processi, cartelle, Flatpak, alimentazione, sessione.

Qube OS è un'immagine Fedora Atomic: Qube parte nella sessione "qube" (gamescope), la modalità desktop è
una sessione Plasma. Il cambio fra le due lo fa qube-session-select (vedi os/files/usr/bin).
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

HOME = Path.home()


# --------------------------------------------------------------------------- cartelle (XDG)

def xdg(name: str, default: str) -> Path:
    return Path(os.environ.get(name) or (HOME / default))


def data_home() -> Path:
    return xdg("XDG_DATA_HOME", ".local/share")


def config_home() -> Path:
    return xdg("XDG_CONFIG_HOME", ".config")


def user_dir(kind: str) -> Path:
    """Cartelle dell'utente (MUSIC, VIDEOS, PICTURES, DOWNLOAD, DOCUMENTS) da user-dirs.dirs."""
    f = config_home() / "user-dirs.dirs"
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.startswith(f"XDG_{kind}_DIR="):
                return Path(line.split("=", 1)[1].strip('"').replace("$HOME", str(HOME)))
    except OSError:
        pass
    return HOME / {"MUSIC": "Musica", "VIDEOS": "Video", "PICTURES": "Immagini", "DOWNLOAD": "Scaricati",
                   "DOCUMENTS": "Documenti"}.get(kind, kind.title())


# --------------------------------------------------------------------------- processi (/proc)

def processes() -> list[tuple[int, str]]:
    """(pid, nome del programma) di tutti i processi."""
    out = []
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            with open(f"/proc/{d}/comm", encoding="utf-8", errors="ignore") as f:
                out.append((int(d), f.read().strip()))
        except OSError:
            continue
    return out


def process_path(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return ""


def game_path(pid: int) -> str:
    """Il programma di un processo; per i giochi Windows (Wine/Proton) il percorso del .exe, non di Wine."""
    exe = process_path(pid)
    name = os.path.basename(exe).lower()
    if "wine" in name or "preloader" in name or name.startswith("proton"):
        for a in process_cmdline(pid):
            if a.lower().endswith(".exe"):
                a = a.replace("\\", "/")
                if len(a) > 2 and a[1] == ":":                 # Z:/home/... (unità Z: = tutto il disco)
                    a = a[2:] if a[0].upper() == "Z" else a
                return a
    return exe


def process_cmdline(pid: int) -> list[str]:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return [a.decode(errors="ignore") for a in f.read().split(b"\0") if a]
    except OSError:
        return []


def process_cwd(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""


def children(pid: int) -> list[int]:
    """Tutti i discendenti di pid."""
    parent = {}
    for d in os.listdir("/proc"):
        if d.isdigit():
            try:
                with open(f"/proc/{d}/stat", encoding="utf-8", errors="ignore") as f:
                    parent[int(d)] = int(f.read().rsplit(")", 1)[1].split()[1])
            except (OSError, IndexError, ValueError):
                continue
    out, todo = [], [pid]
    while todo:
        p = todo.pop()
        for c, pp in parent.items():
            if pp == p:
                out.append(c)
                todo.append(c)
    return out


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def terminate(pid: int, force: bool = False) -> None:
    try:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
    except OSError:
        pass


def suspend(pid: int, on: bool) -> None:
    """Sospende (SIGSTOP) o riprende (SIGCONT) un processo e i suoi figli."""
    for p in [pid] + children(pid):
        try:
            os.kill(p, signal.SIGSTOP if on else signal.SIGCONT)
        except OSError:
            pass


def memory_mb(pid: int) -> float:
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except (OSError, ValueError):
        pass
    return 0.0


# --------------------------------------------------------------------------- comandi

def run(argv: list[str], timeout: float = 20) -> tuple[int, str]:
    """Esegue un comando e aspetta: (codice, uscita). (-1, errore) se non c'è."""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return -1, str(e)


def have(cmd: str) -> bool:
    return shutil.which(cmd) is not None


# --------------------------------------------------------------------------- Flatpak

def flatpak_installed(app_id: str) -> bool:
    if not have("flatpak"):
        return False
    code, _ = run(["flatpak", "info", app_id], 10)
    return code == 0


def flatpak_data(app_id: str) -> Path:
    """Cartella home di un'app Flatpak (~/.var/app/<id>)."""
    return HOME / ".var" / "app" / app_id


def flatpak_install_argv(app_id: str) -> list[str]:
    return ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", app_id]


# --------------------------------------------------------------------------- alimentazione e sessione

def power(action: str) -> bool:
    """action: poweroff, reboot, suspend."""
    import spawn
    return spawn.run(["systemctl", action])


def desktop_mode() -> bool:
    """Passa alla modalità desktop (Plasma). Qube si chiude e la sessione cambia."""
    import spawn
    return spawn.run(["qube-session-select", "desktop"])


def in_gamescope() -> bool:
    return bool(os.environ.get("GAMESCOPE_WAYLAND_DISPLAY") or os.environ.get("QUBE_SESSION") == "gamescope")


_inhibitors: dict = {}


def inhibit_sleep(why: str, on: bool) -> None:
    """Niente sospensione né salvaschermo (film, musica): systemd-inhibit tiene il blocco finché vive."""
    p = _inhibitors.pop(why, None)
    if p is not None and p.poll() is None:
        p.terminate()
    if on and have("systemd-inhibit"):
        try:
            _inhibitors[why] = subprocess.Popen(
                ["systemd-inhibit", "--what=idle:sleep", "--who=Qube", f"--why={why}", "--mode=block",
                 "sleep", "infinity"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            pass
