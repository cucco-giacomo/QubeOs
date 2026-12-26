"""Avvio di programmi e indirizzi da Qube.

- run(): un programma staccato da Qube (nuova sessione: se Qube si chiude, il gioco resta aperto), con
  l'ambiente pulito di procs.child_env().
- open_with_shell(): un indirizzo o un file con l'app predefinita (xdg-open): steam://, https://, cartelle.
"""
import os
import shutil
import subprocess

import log

GAME_ENV: dict = {}         # per giochi e launcher (mappature dei controller, MangoHud): launcher.game_env


def run(argv: list[str], cwd: str | None = None, env: dict | None = None) -> bool:
    """Avvia `argv` staccato da Qube. `env`: variabili d'ambiente in più. False se non parte."""
    import procs
    try:
        subprocess.Popen(argv, cwd=cwd or None, env=procs.child_env({**os.environ, **GAME_ENV, **(env or {})}),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
        log.info("Avviato: %s", " ".join(argv))
        return True
    except OSError as e:
        log.warning("Avvio non riuscito (%s): %s", argv[0] if argv else "?", e)
        return False


def open_with_shell(target: str) -> bool:
    """Apre un indirizzo (steam://…, https://…) o un file con l'app predefinita del sistema."""
    opener = shutil.which("xdg-open") or shutil.which("gio")
    if opener is None:
        log.warning("Nessun programma per aprire %s", target)
        return False
    argv = [opener, target] if opener.endswith("xdg-open") else [opener, "open", target]
    return run(argv)
