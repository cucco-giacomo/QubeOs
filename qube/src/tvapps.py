"""App della scheda TV (YouTube, Netflix, Prime Video…), tutte in "versione TV" e col controller come
telecomando: niente puntatore, la croce passa da un elemento all'altro (tvweb.py), A apre, B torna indietro.

Motore: il browser di Qube (tvbrowser.py, QtWebEngine) ogni volta che può. Edge non si usa MAI.
Il browser di Qube non ha la protezione dei contenuti (Widevine) né i codec H.264/AAC (licenze): Netflix,
Prime Video, Disney+, DAZN, Mediaset, RaiPlay e Twitch lì non riproducono i video. Per quelle Qube usa un
altro Chromium installato (Chrome, Brave, Vivaldi, Opera) in modalità chiosco, senza barre, con lo stesso
aspetto da TV iniettato dal protocollo DevTools; se non ce n'è nessuno lo dice dentro qView.
Ogni app ha un profilo suo in ~/.local/share/qube/tvapps/<app> (gli accessi restano salvati) e parte come
utente normale (Qube gira da amministratore).

- YouTube: la sua versione per TV (youtube.com/tv), il browser di Qube si presenta come una console.
- Twitch: il sito ufficiale (niente client alternativi).
- Le altre: il sito, ingrandito per la distanza e navigabile con la croce (navigazione spaziale).
Il tasto Guide apre il menu laterale; dalla scheda TV si torna all'app (A) o la si chiude (Y).
"""
import os
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import log
from library import data_dir

# Le app di terzi (YouTube, Netflix…) si aprono come sono: niente script nelle loro pagine e niente user agent
# finti, i loro termini d'uso non lo permettono. La croce del controller usa la navigazione spaziale del
# browser. Lo script "versione TV" di Qube resta per i siti aggiunti dall'utente.


@dataclass
class TvApp:
    key: str
    name: str
    url: str
    color: str                       # colore della tessera
    mode: str = "web"                # controller come telecomando: "keys" (B = Esc) o "web" (B = indietro)
    user_agent: str = ""
    custom: bool = False
    engine: str = "qube"             # "qube": browser di Qube; "chromium": Chrome/Brave/Vivaldi/Opera (mai Edge)
    header_ua: str = ""              # user agent delle richieste (se diverso da quello della pagina)
    tv_native: bool = False          # il sito è già fatto per la TV (niente ingrandimento né bordo di focus)
    needs: str = ""                  # "drm" / "h264": il browser di Qube non riproduce i video


CATALOG = [
    TvApp("youtube", "YouTube", "https://www.youtube.com", "#c4302b"),
    TvApp("netflix", "Netflix", "https://www.netflix.com/browse", "#b20710", needs="drm"),
    TvApp("prime", "Prime Video", "https://www.primevideo.com", "#0f79af", needs="drm"),
    TvApp("disney", "Disney+", "https://www.disneyplus.com", "#0e3b8f", needs="drm"),
    TvApp("dazn", "DAZN", "https://www.dazn.com", "#2a2a2a", needs="drm"),
    TvApp("raiplay", "RaiPlay", "https://www.raiplay.it", "#0b5fa8", needs="h264"),
    TvApp("mediaset", "Mediaset Infinity", "https://mediasetinfinity.mediaset.it", "#1b3a73", needs="drm"),
    TvApp("twitch", "Twitch", "https://www.twitch.tv", "#6441a5", needs="h264"),
]


def find_browser() -> tuple[str, Path] | None:
    """Browser esterno per le app coi video protetti: Chrome, Brave, Vivaldi o Opera. Mai Edge."""
    import tvweb
    return tvweb.find_chromium()


# programmi veri (non siti): si comandano da soli col controller, Qube non manda tasti
NATIVE = [
    TvApp("kodi", "Kodi", "", "#1a7fb4", mode="native", engine="native"),
    TvApp("retroarch", "RetroArch", "", "#3a3a52", mode="native", engine="native"),
]
NATIVE_ARGS = {"kodi": ["-fs"], "retroarch": ["-f"]}


NATIVE_FLATPAK = {"kodi": "tv.kodi.Kodi", "retroarch": "org.libretro.RetroArch"}
NATIVE_BIN = {"kodi": "kodi", "retroarch": "retroarch"}


def find_native(key: str) -> Path | None:
    """Kodi o RetroArch installati: l'app di Flathub (lo Store di Qube la installa) o il programma di sistema."""
    import shutil
    import flatapps
    p = flatapps.bin_path(NATIVE_FLATPAK[key]) if key in NATIVE_FLATPAK else None
    if p is None and key in NATIVE_BIN:
        w = shutil.which(NATIVE_BIN[key])
        p = Path(w) if w else None
    return p


def flatpak_install(key: str, done) -> bool:
    """Installa Kodi o RetroArch da Flathub, in background; done(ok, messaggio)."""
    import flatapps
    return flatapps.install(key, done)


def _pname(exe: Path) -> str:
    """Il nome del processo vero: il lanciatore di Flatpak si chiama come l'app (tv.kodi.Kodi), il processo no."""
    import flatapps
    import tvweb
    a = flatapps.BY_ID.get(exe.name)
    if a is not None and a.proc:
        return a.proc
    return tvweb.FLATPAK_PROCS.get(exe.name, exe.name)


def apps(settings) -> list[TvApp]:
    """App da mostrare: quelle installate dallo Store e non nascoste, Kodi e RetroArch se installati, poi
    quelle aggiunte dall'utente."""
    hidden = set(settings.tv_hidden_apps)
    mine = set(settings.tv_installed_apps or [])     # nessuna app di serie: si installano dallo Store
    out = [a for a in CATALOG if a.key in mine and a.key not in hidden]
    out += [a for a in NATIVE if a.key not in hidden and find_native(a.key) is not None]
    for c in settings.tv_custom_apps:
        out.append(TvApp(c["key"], c["name"], c["url"], c.get("color", "#3b4252"), "web", custom=True))
    return out


def new_custom(name: str, url: str) -> dict:
    url = url.strip()
    if url and "://" not in url:
        url = "https://" + url
    palette = ["#2e7d6b", "#7b3fa0", "#a0522d", "#2f5d9e", "#8a2a4a", "#4a6b2a"]
    return {"key": "app-" + uuid.uuid4().hex[:8], "name": name.strip() or url, "url": url,
            "color": palette[abs(hash(name)) % len(palette)]}


def _webengine_available() -> bool:
    """Qt WebEngine c'è (pip install PySide6 lo include; un exe compilato senza no)."""
    import importlib.util
    try:
        return importlib.util.find_spec("PySide6.QtWebEngineWidgets") is not None
    except (ImportError, ValueError):
        return False


def _screen_rect(screen):
    """Rettangolo dello schermo in pixel di Windows (x, y, larghezza, altezza), o None."""
    if screen is None or sys.platform != "win32":
        return None
    import winctl
    import display
    r = winctl.monitor_rect(display.device_for(screen))
    if r is None:
        return None
    left, top, right, bottom = r
    return left, top, right - left, bottom - top


def _fresh_pids(exe_name: str) -> set:
    """Processi del browser adesso (istantanea diretta: serve all'avvio di un'app, per sapere cosa c'era prima)."""
    import steamaccounts
    me, name = os.getpid(), exe_name.lower()
    return {pid for pid, exe in steamaccounts._processes() if exe.lower() == name and pid != me}


def _browser_pids(exe_name: str) -> set:
    """Processi del browser dell'app: dalla fotografia dei processi (thread di workers), senza elencarli qui."""
    import workers
    me = os.getpid()                                    # il browser di Qube è lo stesso eseguibile di Qube
    return workers.monitor().pids_named(exe_name) - {me}


def park_cursor(screen=None) -> None:
    """Il puntatore va nell'angolo in basso a destra dello schermo dell'app (là le pagine lo nascondono e
    non apre anteprime passandoci sopra)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        rect = _screen_rect(screen)
        if rect is None:
            w, h = ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
            rect = (0, 0, w, h)
        x, y, w, h = rect
        ctypes.windll.user32.SetCursorPos(x + w - 1, y + h - 1)
    except Exception:
        pass


class Running:
    """Un'app aperta: i processi del browser nati col suo avvio e le loro finestre."""

    def __init__(self, app: TvApp, exe: Path, before: set):
        self.injector = None
        self.app = app
        self.exe = exe
        self.before = before
        self.pids: set = set()
        self.started = time.monotonic()

    def refresh(self):
        now = _browser_pids(_pname(self.exe))
        if time.monotonic() - self.started < 15:       # i processi nuovi dopo l'avvio sono dell'app
            self.pids |= now - self.before
        self.pids &= now

    def windows(self) -> list:
        import winctl
        return winctl.windows_of(self.pids) if self.pids else []

    @property
    def alive(self) -> bool:
        return bool(self.pids) or time.monotonic() - self.started < 15


class TvApps:
    """App aperte da Qube (una per tipo): avvio, ritorno all'app, chiusura, modalità del controller."""

    def __init__(self):
        self.running: dict = {}           # key -> Running
        self._fg_cache = (0.0, None)

    def _interest(self):
        """Con app della TV aperte la fotografia dei processi si aggiorna più spesso."""
        import workers
        want = bool(self.running)
        if want != getattr(self, "_wanting", False):
            self._wanting = want
            workers.monitor().want(want)

    def is_running(self, key: str) -> bool:
        r = self.running.get(key)
        if r is None:
            return False
        r.refresh()
        if not r.alive:
            self.running.pop(key, None)
            self._interest()
            return False
        return True

    def engine_for(self, app: TvApp) -> str:
        """"qube", "chromium" o "native" (o "" se non c'è modo di aprirla)."""
        if app.engine == "native":
            return "native" if find_native(app.key) is not None else ""
        if app.needs:
            return "chromium" if find_browser() is not None else ""
        if _webengine_available():
            return "qube"
        return "chromium" if find_browser() is not None else ""

    def launch(self, app: TvApp, screen=None, accent: str = "#6a00ff") -> str:
        """Apre l'app (o la riporta davanti se è già aperta) sullo schermo `screen` (QScreen di qView).
        Restituisce un messaggio d'errore o ""."""
        if self.is_running(app.key) and self.focus(app.key):
            return ""
        engine = self.engine_for(app)
        if engine == "qube":
            return self._launch_qube(app, screen, accent)
        if engine == "native":
            return self._launch_native(app, screen)
        if engine == "":
            if app.needs:
                return (f"{app.name} ha video protetti: il browser di Qube non li riproduce. "
                        "Serve Google Chrome, Brave o Vivaldi installato (Edge non viene usato)")
            return "Per le app della TV serve il browser di Qube (Qt WebEngine) o Google Chrome"
        import tvweb
        name, exe = find_browser()
        profile = data_dir() / "tvapps" / app.key
        profile.mkdir(parents=True, exist_ok=True)
        rect = _screen_rect(screen)
        scale = 1.0 if app.tv_native else tvweb.tv_scale(rect[2] if rect else 0)
        argv = tvweb.chromium_args(exe, profile, app.url, rect, scale)
        if app.user_agent:
            argv.append(f"--user-agent={app.user_agent}")
        before = _fresh_pids(_pname(exe))
        import spawn
        log.info("TV: apro %s con %s (versione TV, ingrandimento %.2f)", app.name, name, scale)
        if not spawn.run(argv):
            return f"Impossibile aprire {name}"
        r = Running(app, exe, before)
        if app.custom:                                  # solo i siti dell'utente ricevono lo script di Qube
            r.injector = tvweb.CdpInjector(profile, tvweb.script(accent, app.tv_native)).start()
        self.running[app.key] = r
        self._interest()
        park_cursor(screen)
        return ""

    def _launch_native(self, app: TvApp, screen) -> str:
        """Kodi / RetroArch: a schermo intero, da utente normale; il controller lo leggono loro."""
        import spawn
        exe = find_native(app.key)
        if exe is None:
            return f"{app.name} non è installato"
        argv = [str(exe)] + NATIVE_ARGS.get(app.key, [])
        before = _fresh_pids(_pname(exe))
        log.info("TV: apro %s (%s)", app.name, exe)
        if not spawn.run(argv, cwd=str(exe.parent)):
            return f"Impossibile aprire {app.name}"
        self.running[app.key] = Running(app, exe, before)
        self._interest()
        park_cursor(screen)
        return ""

    def _launch_qube(self, app: TvApp, screen, accent: str = "#6a00ff") -> str:
        """Browser di Qube (tvbrowser.py) come processo separato, da utente normale."""
        import spawn
        exe = Path(sys.executable)
        env = None
        argv = [str(exe)] if getattr(sys, "frozen", False) else [str(exe), str(Path(__file__).with_name("main.py"))]
        argv += ["--tv-browser", "--url", app.url, "--key", app.key]
        if screen is not None:
            argv += ["--screen", screen.name()]
        if app.user_agent:
            argv += ["--ua", app.user_agent]
        if app.header_ua:
            argv += ["--header-ua", app.header_ua]
        argv += ["--accent", accent]
        if app.tv_native:
            argv.append("--tv-native")
        if not app.custom:
            argv.append("--plain")
        before = _fresh_pids(_pname(exe))
        log.info("TV: apro %s col browser di Qube", app.name)
        if not spawn.run(argv, env=env):
            return f"Impossibile aprire {app.name}"
        self.running[app.key] = Running(app, exe, before)
        self._interest()
        park_cursor(screen)
        return ""

    def focus(self, key: str) -> bool:
        import winctl
        r = self.running.get(key)
        wins = r.windows() if r is not None else []
        ok = bool(wins) and winctl.bring_to_front(wins[0])
        if ok and sys.platform == "win32":
            try:                                        # puntatore nell'angolo dell'app, nascosto
                import ctypes
                from ctypes import wintypes
                rc = wintypes.RECT()
                if ctypes.windll.user32.GetWindowRect(wins[0], ctypes.byref(rc)):
                    ctypes.windll.user32.SetCursorPos(rc.right - 1, rc.bottom - 1)
            except Exception:
                pass
        return ok

    def close(self, key: str):
        """Chiude l'app: prima con garbo (WM_CLOSE), dopo 3 secondi a forza quello che resta."""
        r = self.running.pop(key, None)
        self._interest()
        if r is not None and getattr(r, "injector", None) is not None:
            r.injector.stop()
        if r is None or sys.platform != "win32":
            return
        import ctypes
        for hwnd in r.windows():
            ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)     # WM_CLOSE
        log.info("TV: chiudo %s", r.app.name)
        import threading

        def later():
            time.sleep(3)
            import session
            for pid in r.pids & _browser_pids(_pname(r.exe)):
                session.terminate(pid)
        threading.Thread(target=later, daemon=True).start()

    def close_all(self):
        for key in list(self.running):
            self.close(key)

    def open_apps(self) -> list:
        """App della TV ancora aperte (le chiuse a mano spariscono dall'elenco)."""
        return [self.running[k] for k in list(self.running) if self.is_running(k)]

    def owner(self, pid: int) -> str | None:
        """Chiave dell'app della TV a cui appartiene il processo (None se non è di un'app)."""
        for key, r in list(self.running.items()):
            if pid in r.pids:
                return key
        return None

    def front_app(self) -> str | None:
        """L'app della TV che sta davanti adesso, se ce n'è una."""
        try:
            import winctl
            fg = winctl.foreground_window()
        except Exception:
            return None
        return self.owner(fg[1]) if fg else None

    def owns(self, pid: int) -> bool:
        """Il processo è di un'app della TV aperta da Qube?"""
        for r in list(self.running.values()):
            if pid in r.pids:
                return True
            if time.monotonic() - r.started < 15:
                r.refresh()
                if pid in r.pids:
                    return True
        return False

    def foreground_mode(self) -> str | None:
        """Modalità del controller se davanti c'è un'app della TV ("keys" / "mouse"), altrimenti None.
        Chiamata dal controller molte volte al secondo: il risultato vale 0,3 secondi."""
        now = time.monotonic()
        if now - self._fg_cache[0] < 0.3:
            return self._fg_cache[1]
        mode = None
        if self.running:
            import winctl
            if now - getattr(self, "_refreshed", 0.0) > 2.0:
                self._refreshed = now
                for r in self.running.values():
                    r.refresh()
            pid = winctl.foreground_pid()
            for r in self.running.values():
                if pid in r.pids:
                    mode = r.app.mode
                    break
        self._fg_cache = (now, mode)
        return mode
