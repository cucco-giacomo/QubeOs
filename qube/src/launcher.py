"""Avvio di giochi e script su Qube OS.

- Steam: steam -applaunch (Steam stesso usa Proton per i giochi Windows).
- Heroic, Lutris, RetroArch: stores.launch; Minecraft: minecraft.launch.
- Giochi aggiunti a mano: un programma per Linux (anche .sh, AppImage, .desktop) parte così com'è; un .exe
  di Windows parte con Proton tramite umu-run (UMU), come farebbe Steam.
Ai giochi arrivano le mappature personali dei controller (SDL_GAMECONTROLLERCONFIG) e, se servono,
il registro dei fotogrammi e il contatore FPS di MangoHud.
"""
import os
import shlex
import shutil
import subprocess
from pathlib import Path

import log
from library import Game

WINDOWS_EXT = (".exe", ".bat", ".msi", ".lnk")


def is_admin() -> bool:
    """Compatibilità: su Qube OS Qube gira sempre come utente normale."""
    return False


def game_env(settings) -> dict:
    """Variabili per i programmi avviati da Qube: mappature dei controller e MangoHud."""
    env = {}
    try:
        import mapper
        env.update(mapper.sdl_env(settings))
    except Exception as e:                                # noqa: BLE001
        log.warning("Mappature dei controller non passate ai giochi: %s", e)
    try:
        import presentmon
        env.update(presentmon.config_env(bool(getattr(settings, "perf_enabled", False)),
                                         bool(getattr(settings, "fps_ingame", False))))
    except Exception as e:                                # noqa: BLE001
        log.warning("MangoHud non configurato: %s", e)
    return env


def run_script(path: str) -> None:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Script non trovato: {path}")
    ext = p.suffix.lower()
    if ext == ".py":
        cmd = ["python3", str(p)]
    elif ext in (".sh", ""):
        cmd = ["bash", str(p)]
    else:
        cmd = [str(p)]
    subprocess.run(cmd, cwd=p.parent, check=False)


def proton_command(exe: Path, args: list[str]) -> list[str]:
    """Un programma Windows con Proton (umu-run). Errore se umu non c'è."""
    umu = shutil.which("umu-run")
    if umu is None:
        raise RuntimeError("Per i giochi Windows aggiunti a mano serve umu-launcher (incluso in Qube OS).")
    return [umu, str(exe), *args]


def steam_account_for(game: Game, account: str | None = None) -> str:
    """Account Steam con cui avviare il gioco ("" = quello attivo, nessun cambio).
    `account`: scelto adesso dall'utente. Altrimenti quello del gioco; con «Automatico», se il gioco
    risulta di un solo account e non di quello attivo, si passa a quello che ce l'ha."""
    if game.platform not in ("steam", "manual"):
        return ""
    name = account if account is not None else game.steam_account
    if name and name != "?":
        return name
    if game.platform != "steam" or not game.steam_appid:
        return ""
    import steamaccounts
    try:
        accs = [a for a in steamaccounts.accounts() if a.remember]
        own = steamaccounts.owners(game.steam_appid, accs)
        cur = steamaccounts.current()
    except Exception as e:
        log.warning("Steam: proprietari di %s non letti: %s", game.steam_appid, e)
        return ""
    if len(own) == 1 and (cur is None or cur.steamid64 != own[0].steamid64):
        log.info("Steam: «%s» risulta solo dell'account %s: passo a quello", game.name, own[0].label)
        return own[0].account
    return ""


def launch(game: Game, progress=lambda msg: None, account: str | None = None) -> list[Path]:
    """Avvia il gioco (gira in un thread). Restituisce le cartelle del gioco, usate per riconoscerne
    le finestre e spostarle sullo schermo di Qube. `account`: account Steam scelto all'avvio."""
    if game.pre_script:
        progress("Script pre-avvio…")
        run_script(game.pre_script)

    acc = steam_account_for(game, account)
    log.info("Avvio di %r (piattaforma=%s, appid=%s, account del gioco=%r, account usato=%r)", game.name,
             game.platform, game.steam_appid, game.steam_account, acc)
    if acc:
        import steamaccounts
        # prima Steam entra con l'account giusto (verificato), solo dopo parte il gioco
        steamaccounts.ensure_account(acc, progress, start_steam=True)

    if game.platform == "steam" and game.steam_appid:
        import steam
        import steamaccounts
        args = shlex.split(game.args) if game.args else []
        if not steamaccounts.run_steam("-applaunch", game.steam_appid, *args):
            import spawn
            spawn.open_with_shell(f"steam://rungameid/{game.steam_appid}")
        log.info("Steam: richiesto l'avvio dell'app %s", game.steam_appid)
        folder = steam.install_dir(game.steam_appid)
        return [folder] if folder else []

    import stores
    if game.platform in stores.STORE_NAMES and game.platform != "minecraft":
        return stores.launch(game)
    if game.platform == "minecraft":
        import minecraft
        return minecraft.launch(game)

    exe = Path(game.exe)
    if not exe.exists():
        raise FileNotFoundError(f"Programma non trovato: {game.exe}")
    args = shlex.split(game.args) if game.args else []
    env = {"GAMEID": "umu-default", "STORE": "none"}
    if exe.suffix.lower() in WINDOWS_EXT:
        cmd = proton_command(exe, args)
        env["WINEPREFIX"] = str(Path.home() / "Giochi" / "prefissi" / (game.id[:12] or "qube"))
        Path(env["WINEPREFIX"]).mkdir(parents=True, exist_ok=True)
    elif exe.suffix.lower() == ".desktop":
        cmd = ["gio", "launch", str(exe), *args]
    else:
        if not os.access(exe, os.X_OK):
            cmd = ["bash", str(exe), *args] if exe.suffix.lower() == ".sh" else [str(exe), *args]
        else:
            cmd = [str(exe), *args]
    import spawn
    if not spawn.run(cmd, cwd=str(exe.parent), env=env):
        raise RuntimeError(f"Impossibile avviare {exe.name}")
    return [exe.parent]
