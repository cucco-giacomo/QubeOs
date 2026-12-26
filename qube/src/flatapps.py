"""App da Flathub per Qube OS: negozi di giochi, emulatori e app della TV.

Lo Store di Qube le elenca (qstore: categorie «Giochi» e «Applicazioni») e le installa per l'utente con
Flatpak, in background. Qube fa solo il catalogo dei giochi: i negozi sono le loro app ufficiali.

Accesso ai negozi:
- dall'interfaccia di Qube quando l'app si usa col controller (Steam ha la sua schermata di accesso;
  RetroArch, Kodi e gli emulatori non ne hanno bisogno): la si apre davanti, dentro gamescope;
- «Accedi da desktop» per le altre (Heroic, Lutris, Prism…, che chiedono mouse e tastiera per il login):
  Qube passa alla modalità desktop con l'app già aperta, e quando la si chiude torna a Qube.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import log


@dataclass
class FlatApp:
    key: str
    app_id: str                 # Flathub
    name: str
    desc: str
    category: str               # "games" (negozi ed emulatori) o "apps"
    color: str = "#3b4252"
    proc: str = ""              # nome del processo (per sapere se è aperta)
    login: str = ""             # "qube": si accede dall'interfaccia di Qube · "desktop": serve il desktop · "": niente
    stores: tuple = ()          # negozi i cui giochi arrivano in libreria con quest'app


CATALOG = [
    FlatApp("steam", "com.valvesoftware.Steam", "Steam", "Il negozio di Valve, con Proton per i giochi Windows",
            "games", "#1b2838", "steam", "qube", ("steam",)),
    FlatApp("heroic", "com.heroicgameslauncher.hgl", "Heroic Games Launcher",
            "Epic Games, GOG e Amazon Prime Gaming", "games", "#0f1724", "heroic", "desktop", ("epic", "gog", "amazon")),
    FlatApp("lutris", "net.lutris.Lutris", "Lutris", "EA app, Ubisoft Connect, Battle.net e altri installatori",
            "games", "#ff9900", "lutris", "desktop", ("lutris", "ea", "ubisoft", "battlenet")),
    FlatApp("prism", "org.prismlauncher.PrismLauncher", "Prism Launcher", "Minecraft: Java Edition con le mod",
            "games", "#3e6b2f", "prismlauncher", "desktop", ("minecraft",)),
    FlatApp("bottles", "com.usebottles.bottles", "Bottles", "Programmi e giochi Windows in ambienti separati",
            "games", "#2e3440", "bottles", "desktop"),
    FlatApp("protonup", "net.davidotek.pupgui2", "ProtonUp-Qt", "Versioni di Proton-GE e Wine-GE per i giochi",
            "games", "#4a4a8a", "pupgui2", "desktop"),
    FlatApp("retroarch", "org.libretro.RetroArch", "RetroArch", "Emulatori di console: le sue playlist diventano giochi",
            "games", "#3a3a52", "retroarch", "", ("retroarch",)),
    FlatApp("dolphin", "org.DolphinEmu.dolphin-emu", "Dolphin", "Emulatore di GameCube e Wii", "games", "#2b7de9",
            "dolphin-emu"),
    FlatApp("pcsx2", "net.pcsx2.PCSX2", "PCSX2", "Emulatore di PlayStation 2", "games", "#2a4bd7", "pcsx2-qt"),
    FlatApp("duckstation", "org.duckstation.DuckStation", "DuckStation", "Emulatore di PlayStation", "games",
            "#444444", "duckstation-qt"),
    FlatApp("ppsspp", "org.ppsspp.PPSSPP", "PPSSPP", "Emulatore di PSP", "games", "#1d5fa8", "PPSSPPSDL"),
    FlatApp("rpcs3", "net.rpcs3.RPCS3", "RPCS3", "Emulatore di PlayStation 3", "games", "#2c2c54", "rpcs3"),
    FlatApp("cemu", "info.cemu.Cemu", "Cemu", "Emulatore di Wii U", "games", "#1e90c8", "Cemu"),
    FlatApp("xemu", "app.xemu.xemu", "xemu", "Emulatore della prima Xbox", "games", "#2f8f2f", "xemu"),
    FlatApp("melonds", "net.kuribo64.melonDS", "melonDS", "Emulatore di Nintendo DS", "games", "#6a6a6a", "melonDS"),
    FlatApp("azahar", "org.azahar_emu.Azahar", "Azahar", "Emulatore di Nintendo 3DS", "games", "#b52a2a", "azahar"),
    FlatApp("kodi", "tv.kodi.Kodi", "Kodi", "Media center con i suoi componenti aggiuntivi", "apps", "#1a7fb4", "kodi"),
    FlatApp("vlc", "org.videolan.VLC", "VLC media player", "Video, DVD, CD audio e canali IPTV", "apps", "#e85e00", "vlc"),
    FlatApp("chrome", "com.google.Chrome", "Google Chrome",
            "Serve alle app della TV con video protetti (Netflix, Prime Video, Disney+…)", "apps", "#4285f4", "chrome"),
    FlatApp("discord", "com.discordapp.Discord", "Discord", "Chat vocale e testuale per giocare insieme", "apps",
            "#5865f2", "Discord", "desktop"),
]
BY_KEY = {a.key: a for a in CATALOG}
BY_ID = {a.app_id: a for a in CATALOG}
_busy: set = set()


def bin_path(app_id: str) -> Path | None:
    """Il programma che Flatpak esporta per l'app (~/.local/share/flatpak/exports/bin/<id>)."""
    for base in (Path.home() / ".local/share/flatpak/exports/bin", Path("/var/lib/flatpak/exports/bin")):
        p = base / app_id
        if p.exists():
            return p
    return None


def installed(key: str) -> bool:
    a = BY_KEY.get(key)
    return a is not None and bin_path(a.app_id) is not None


def busy(key: str) -> bool:
    return key in _busy


def command(key: str) -> list[str] | None:
    a = BY_KEY.get(key)
    p = bin_path(a.app_id) if a else None
    return [str(p)] if p else None


def install(key: str, done, remove: bool = False) -> bool:
    """Installa (o toglie) l'app in background; done(ok, messaggio) nel thread dell'interfaccia."""
    a = BY_KEY.get(key)
    if a is None or key in _busy:
        return False
    import subprocess
    import workers
    _busy.add(key)

    def job():
        cmd = (["flatpak", "uninstall", "--user", "-y", "--noninteractive", a.app_id] if remove else
               ["flatpak", "install", "--user", "-y", "--noninteractive", "flathub", a.app_id])
        log.info("Flatpak: %s", " ".join(cmd))
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=3600)
        except (OSError, subprocess.TimeoutExpired) as e:
            return False, str(e)[:120]
        out = (r.stdout or "") + (r.stderr or "")
        log.info("Flatpak %s: codice %s\n%s", a.app_id, r.returncode, out[-1500:])
        if r.returncode == 0:
            return True, ""
        last = next((ln.strip() for ln in reversed(out.splitlines()) if ln.strip()), "")
        return False, (last or f"codice {r.returncode}")[:120]

    def finish(res):
        _busy.discard(key)
        done(*res)

    def fail(e):
        _busy.discard(key)
        done(False, str(e)[:120])
    workers.run(job, finish, fail)
    return True


def open_app(key: str, args: list[str] | None = None) -> bool:
    """Apre l'app davanti (dentro gamescope, o sul desktop se si è lì)."""
    cmd = command(key)
    if cmd is None:
        return False
    import spawn
    return spawn.run([*cmd, *(args or [])])


def login_on_desktop(key: str) -> bool:
    """«Accedi da desktop»: modalità desktop con l'app aperta; chiusa l'app, si torna a Qube.
    La sessione desktop di Qube OS legge ~/.config/qube/desktop-once (vedi os/files/usr/bin/qube-desktop-once)."""
    a = BY_KEY.get(key)
    cmd = command(key)
    if a is None or cmd is None:
        return False
    f = Path.home() / ".config" / "qube" / "desktop-once"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(" ".join(cmd) + "\n", encoding="utf-8")
    log.info("Accesso da desktop: %s", a.name)
    import linuxsys
    return linuxsys.desktop_mode()


def for_store(store: str) -> FlatApp | None:
    """L'app che porta in libreria i giochi di un negozio (epic -> Heroic…)."""
    return next((a for a in CATALOG if store in a.stores), None)
