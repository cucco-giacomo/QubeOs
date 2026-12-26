"""Finestre di Qube a schermo intero sullo schermo giusto.

In gamescope c'è un solo schermo e ogni finestra lo copre; sul desktop (KDE Plasma, Wayland o X11) Qt e
il compositore mettono già la finestra a schermo intero sul monitor indicato.
"""
from __future__ import annotations


def fits(win, screen) -> bool:
    return True


def show_fullscreen_on(win, screen) -> None:
    if screen is not None:
        win.setScreen(screen)
        win.setGeometry(screen.geometry())
        win.winId()
        handle = win.windowHandle()
        if handle is not None:
            handle.setScreen(screen)
    win.showFullScreen()


def keep_fitted(win, screen) -> None:
    pass
