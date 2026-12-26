"""Programmi avviati da Qube.

- set_env(): variabili d'ambiente che servono solo a Qube (Qt, SDL, VLC): i programmi avviati non le vedono.
- child_env(): l'ambiente pulito per giochi, launcher e app.
- install(): ogni subprocess riceve l'ambiente pulito; i programmi di supporto (quelli che Qube usa e poi
  aspetta, come nmcli o bluetoothctl) ricevono SIGTERM quando Qube si chiude, anche se si chiude male.
  Giochi e launcher partono con spawn.run() in una sessione loro e restano aperti.
"""
import ctypes
import os
import signal
import subprocess
import sys

QUBE_VARS: set = set()
HELPERS = {"nmcli", "bluetoothctl", "pactl", "wpctl", "udisksctl", "lsblk", "lspci", "lsusb", "cd-info",
           "cdparanoia", "flatpak", "systemctl", "loginctl", "mangohud", "nvidia-smi", "rpm-ostree", "bootc"}
_installed = False


def set_env(name: str, value: str, default: bool = True) -> None:
    """default=True: come os.environ.setdefault (non cambia un valore scelto dall'utente)."""
    if default and name in os.environ:
        return
    os.environ[name] = value
    QUBE_VARS.add(name)


def child_env(env=None) -> dict:
    out = dict(os.environ if env is None else env)
    for name in QUBE_VARS:
        if env is None or out.get(name) == os.environ.get(name):
            out.pop(name, None)
    return out


def _exe_name(args) -> str:
    first = args if isinstance(args, (str, bytes)) else (args[0] if args else "")
    if isinstance(first, bytes):
        first = first.decode(errors="ignore")
    return os.path.basename(str(first).split(" ")[0])


def is_helper(args) -> bool:
    return _exe_name(args) in HELPERS


def _die_with_parent():
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)    # PR_SET_PDEATHSIG
    except OSError:
        pass


def install() -> None:
    """Da chiamare subito all'avvio di Qube."""
    global _installed
    if _installed or not sys.platform.startswith("linux"):
        return
    _installed = True
    orig_init = subprocess.Popen.__init__

    def __init__(self, args, *a, **kw):
        if len(a) < 10:
            try:
                kw["env"] = child_env(kw.get("env"))
            except Exception:                            # noqa: BLE001
                pass
        if is_helper(args) and not kw.get("start_new_session") and kw.get("preexec_fn") is None:
            kw["preexec_fn"] = _die_with_parent
        orig_init(self, args, *a, **kw)

    subprocess.Popen.__init__ = __init__
