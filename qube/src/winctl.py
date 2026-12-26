"""Finestre su Qube OS: Qube, giochi e overlay dentro gamescope (o sul desktop Plasma).

In gamescope (la sessione di Qube OS) le finestre sono tutte a schermo intero e gamescope sceglie quale
mostrare. Qube glielo dice con le proprietà X11 che gamescope legge (come fa Steam):
- STEAM_GAME sulla finestra: il numero dell'app a cui appartiene (Qube = QUBE_APPID, ogni gioco il suo);
- GAMESCOPECTRL_BASELAYER_APPID sulla radice: quale app sta davanti;
- STEAM_OVERLAY / STEAM_INPUT_FOCUS sulla finestra dell'overlay: disegnata sopra il gioco, con l'input.
Sul desktop (modalità desktop) si usano le richieste EWMH (_NET_ACTIVE_WINDOW).
Senza python-xlib o senza X11 le funzioni non fanno nulla e restituiscono valori neutri.
Gli identificativi delle finestre sono quelli X11 (QWidget.winId() con la piattaforma xcb).
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

import log
import linuxsys

IS_WINDOWS = False
QUBE_APPID = 7_690_000              # numero dell'app di Qube per gamescope (fuori dagli appid di Steam)
frozen_pids: set = set()            # processi in pausa (overlay)

NOT_GAMES = {
    "steam", "steamwebhelper", "plasmashell", "kwin_wayland", "kwin_x11", "xwayland", "gamescope",
    "gamescope-wl", "firefox", "chrome", "chromium", "brave", "vivaldi", "discord", "obs", "vlc", "kodi",
    "heroic", "lutris", "prismlauncher", "konsole", "dolphin", "systemsettings", "python3", "bash",
}

_disp = None
_atoms: dict = {}
_failed = False
_overlay_xid = 0                    # overlay di Qube sopra il gioco (in gamescope conta come «davanti»)


def _display():
    global _disp, _failed
    if _disp is not None or _failed:
        return _disp
    try:
        from Xlib import display as xdisplay
        _disp = xdisplay.Display()
    except Exception as e:                       # noqa: BLE001
        _failed = True
        log.info("Finestre: X11 non disponibile (%s)", e)
    return _disp


def _atom(name: str):
    d = _display()
    if d is None:
        return None
    if name not in _atoms:
        _atoms[name] = d.intern_atom(name)
    return _atoms[name]


def _window(xid: int):
    d = _display()
    return d.create_resource_object("window", int(xid)) if d is not None and xid else None


def _get_card(win, name: str) -> list[int]:
    try:
        from Xlib import Xatom
        p = win.get_full_property(_atom(name), Xatom.CARDINAL)
        if p is None:
            p = win.get_full_property(_atom(name), 0)
        return list(p.value) if p is not None else []
    except Exception:                            # noqa: BLE001
        return []


def _set_card(win, name: str, values: list[int]) -> bool:
    try:
        from Xlib import Xatom
        win.change_property(_atom(name), Xatom.CARDINAL, 32, [int(v) & 0xFFFFFFFF for v in values])
        _display().flush()
        return True
    except Exception as e:                       # noqa: BLE001
        log.info("Finestre: %s non impostato (%s)", name, e)
        return False


def _root():
    d = _display()
    return d.screen().root if d is not None else None


def in_gamescope() -> bool:
    return linuxsys.in_gamescope()


# --------------------------------------------------------------------------- informazioni

def _pid_of(xid) -> int:
    w = _window(xid)
    v = _get_card(w, "_NET_WM_PID") if w is not None else []
    return v[0] if v else 0


def window_title(xid) -> str:
    w = _window(xid)
    if w is None:
        return ""
    try:
        p = w.get_full_property(_atom("_NET_WM_NAME"), _atom("UTF8_STRING"))
        if p is not None:
            return p.value.decode("utf-8", "ignore").strip() if isinstance(p.value, bytes) else str(p.value)
        return (w.get_wm_name() or "").strip()
    except Exception:                            # noqa: BLE001
        return ""


def _process_path(pid: int) -> str:
    return linuxsys.game_path(pid) if pid else ""


process_path = _process_path


def _top_windows() -> list:
    root = _root()
    if root is None:
        return []
    clients = _get_card(root, "_NET_CLIENT_LIST")
    if clients:
        return clients
    try:
        return [c.id for c in root.query_tree().children]
    except Exception:                            # noqa: BLE001
        return []


def foreground_window():
    """(finestra, pid, percorso del programma) di quella davanti, o None."""
    global _overlay_xid
    root = _root()
    if root is None:
        return None
    if _overlay_xid:
        try:
            if _window(_overlay_xid).get_attributes().map_state == 2:
                return _overlay_xid, os.getpid(), _process_path(os.getpid())
        except Exception:                        # noqa: BLE001
            pass
        _overlay_xid = 0
    v = _get_card(root, "GAMESCOPE_FOCUSED_WINDOW") or _get_card(root, "_NET_ACTIVE_WINDOW")
    if not v or not v[0]:
        return None
    pid = _pid_of(v[0])
    return v[0], pid, _process_path(pid)


def foreground_window_pid() -> tuple[int, int]:
    fg = foreground_window()
    return (fg[0], fg[1]) if fg else (0, 0)


def foreground_pid() -> int:
    return foreground_window_pid()[1]


def windows_of(pids: set[int]) -> list[int]:
    """Finestre visibili dei processi indicati, dalla più grande alla più piccola."""
    if not pids or _display() is None:
        return []
    found = []
    for xid in _top_windows():
        if _pid_of(xid) not in pids:
            continue
        try:
            w = _window(xid)
            if w.get_attributes().map_state != 2:          # IsViewable
                continue
            g = w.get_geometry()
            if g.width * g.height > 200 * 150:
                found.append((g.width * g.height, xid))
        except Exception:                                  # noqa: BLE001
            continue
    return [x for _, x in sorted(found, reverse=True)]


def is_fullscreen(xid) -> bool:
    return bool(xid) and (in_gamescope() or _covers_screen(xid))


def _covers_screen(xid) -> bool:
    try:
        w, d = _window(xid), _display()
        g = w.get_geometry()
        s = d.screen()
        return g.width >= s.width_in_pixels and g.height >= s.height_in_pixels
    except Exception:                                      # noqa: BLE001
        return False


covers_monitor = is_fullscreen


# --------------------------------------------------------------------------- chi sta davanti

def mark_app(xid: int, appid: int = QUBE_APPID) -> bool:
    """Dice a gamescope a quale app appartiene la finestra (Qube, o il gioco avviato da Qube)."""
    w = _window(xid)
    return w is not None and _set_card(w, "STEAM_GAME", [appid])


def tag_game_windows(pids: set[int], appid: int) -> int:
    """Le finestre del gioco ricevono il suo numero d'app: così Qube può riportarle davanti."""
    n = 0
    for xid in windows_of(pids):
        if mark_app(xid, appid):
            n += 1
    return n


def bring_to_front(xid: int, topmost: bool = False) -> bool:
    """Porta davanti la finestra. In gamescope: l'app a cui appartiene diventa lo strato di base."""
    w, root = _window(xid), _root()
    if w is None or root is None:
        return False
    if in_gamescope() and topmost:
        return set_overlay(xid, True)
    if in_gamescope():
        app = _get_card(w, "STEAM_GAME")
        if app:
            return _set_card(root, "GAMESCOPECTRL_BASELAYER_APPID", [app[0]])
        return _set_card(root, "GAMESCOPECTRL_BASELAYER_WINDOW", [xid])
    try:
        from Xlib import X
        from Xlib.protocol import event
        ev = event.ClientMessage(window=w, client_type=_atom("_NET_ACTIVE_WINDOW"),
                                 data=(32, [2, int(time.time()) & 0xFFFFFFFF, 0, 0, 0]))
        root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
        _display().flush()
        return True
    except Exception as e:                                 # noqa: BLE001
        log.info("Finestre: attivazione non riuscita (%s)", e)
        return False


def set_overlay(xid: int, on: bool = True, input_focus: bool = True) -> bool:
    """La finestra sopra il gioco: gamescope la compone sopra e, con input_focus, le dà controller e tastiera
    (il menu della Guida). Senza input_focus (contatore FPS, notifiche) il gioco continua a ricevere tutto."""
    global _overlay_xid
    w = _window(xid)
    if w is None:
        return False
    if input_focus:
        _overlay_xid = int(xid) if on else 0
    ok = _set_card(w, "STEAM_OVERLAY", [1 if on else 0])
    return _set_card(w, "STEAM_INPUT_FOCUS", [1 if on and input_focus else 0]) and ok


def keep_topmost(xid: int) -> None:
    """Sopra il gioco senza prendere l'input (notifiche, contatori)."""
    if in_gamescope():
        set_overlay(xid, True, input_focus=False)


def minimize_async(xid: int) -> None:
    """In gamescope non si riduce a icona: basta mettere davanti un'altra app."""


def refit_fullscreen(xid) -> None:
    """In gamescope ogni finestra è già a schermo intero."""


def d3d_fullscreen() -> bool:
    """Compatibilità: su Qube OS nessun gioco prende lo schermo in esclusiva (lo compone gamescope)."""
    return False


def fso_disabled(exe: str) -> bool:
    return False


def enable_fso(exe: str) -> bool:
    return True


# --------------------------------------------------------------------------- schermi

def monitor_name(xid) -> str:
    """Il nome dello schermo: in gamescope ce n'è uno solo."""
    return ""


def monitors() -> list:
    return []


def monitor_rect(device: str):
    return None


def move_to_monitor(xid, name: str) -> bool:
    return False


class ZOrderKeeper(QObject):
    """Compatibilità: in gamescope l'ordine delle finestre lo decide lo strato di base."""

    def __init__(self, widget, interval_ms: int = 600):
        super().__init__(widget)

    def start(self):
        pass

    def stop(self):
        pass

    def tick(self):
        pass


class GameWindowMover(QObject):
    """Compatibilità: in gamescope i giochi compaiono sempre sullo schermo di Qube."""

    stayed = Signal()

    def __init__(self, folders: list[Path], target_xid: int, parent=None, wait_s: float = 300,
                 follow_s: float = 90):
        super().__init__(parent)

    def start(self):
        self.deleteLater()
