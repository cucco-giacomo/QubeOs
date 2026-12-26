"""Qube – launcher di giochi."""
import os
import sys
import threading
import time
from pathlib import Path

def _startup_failed(text: str) -> None:
    """Qube non riesce a partire: l'errore finisce in crash.log e si vede in una finestra (senza, dai sorgenti
    il terminale si chiudeva e basta). Prima di Qt si usa zenity, se c'è."""
    try:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "qube"
        base.mkdir(parents=True, exist_ok=True)
        with open(base / "crash.log", "a", encoding="utf-8") as f:
            f.write(f"\n--- avvio non riuscito {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
        where = str(base / "crash.log")
    except OSError:
        where = ""
    try:
        sys.__stderr__.write(text + "\n")
    except Exception:
        pass
    try:                       # sessione di Qube OS: il messaggio d'errore lo mostra la sessione (zenity)
        import shutil
        import subprocess
        if shutil.which("zenity"):
            short = "\n".join([ln for ln in text.strip().splitlines() if ln.strip()][-12:])
            subprocess.Popen(["zenity", "--error", "--title=Qube", "--no-wrap",
                              "--text=Qube non è riuscito ad avviarsi.\n\n" + short +
                              (f"\n\nTutto l'errore è in {where}" if where else "")])
    except Exception:
        pass


def _early_hook(exc_type, exc, tb):
    import traceback
    if exc_type in (KeyboardInterrupt, SystemExit):
        return sys.__excepthook__(exc_type, exc, tb)
    _startup_failed("".join(traceback.format_exception(exc_type, exc, tb)))


if __name__ == "__main__":
    sys.excepthook = _early_hook   # errori durante gli import (prima del registro): visibili, non più una finestra che sparisce
    import deps as _deps
    _deps.ensure_core()          # Python e PySide6 prima di importare Qt (senza, lo dice e propone pip)

from PySide6.QtCore import QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut, QSurfaceFormat
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu,
    QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

import covers
import icons
import launcher
import log
import settings as settings_mod
import sounds
import steam
import theme
from library import Game
from store import GameStore
from gamepad import Gamepad
from widgets import (
    GAME_ROLE, SECTIONS, ComboBox, DetailPanel, EmptyState, GameDialog, GameGrid, NavButton, filter_games,
    matches_section,
)

APP_VERSION = "1.0.0"                 # numerica: serve all'installer e agli aggiornamenti
APP_RELEASE = "Release 1.0"           # il nome mostrato
LAUNCH_EXT = (".sh", ".AppImage", ".x86_64", ".desktop", ".exe")


class Controller(QObject):
    """Tiene insieme libreria, impostazioni, controller, musica e finestre (normale / qView)."""
    deps_checked = Signal(object)    # [deps.Dep] dal controllo in background
    notice = Signal(str)             # messaggio da mostrare, anche da un thread
    _mc_found = Signal(object)       # istanze di Prism lette in un thread
    _watch_accounts = Signal(object) # account Steam che c'erano prima di «Aggiungi un account»

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = settings_mod.load()
        if not self.settings.home_social_moved:
            # 2.17: gli amici sono una scheda prima della Home: il riquadro esce dalla Home e i riquadri dopo di
            # lui si riavvicinano (niente buco al suo posto)
            lay = self.settings.home_layout
            if isinstance(lay, list) and any(isinstance(e, dict) and e.get("ref") == "w:social" for e in lay):
                import homegrid
                kept = [e for e in lay if not (isinstance(e, dict) and e.get("ref") == "w:social")]
                self.settings.home_layout = homegrid.compact(homegrid.layout(type("S", (), {"home_layout": kept})()),
                                                             3)
            self.settings.home_social_added = True
            self.settings.home_social_moved = True
            settings_mod.save(self.settings)
        import i18n
        i18n.set_language(i18n.resolve(self.settings.language))   # prima di creare qualsiasi finestra
        self.store = GameStore(self)
        self.store.drop_duplicates()          # pulisce i doppioni rimasti dalle versioni precedenti
        self.store.art_found.connect(self._art_found)
        self.store.error.connect(self._error)
        self.store.progress.connect(self._progress)
        self.store.launched.connect(self._launched)
        self.main: "MainWindow | None" = None
        self.big = None
        self.deps = None             # stato di librerie e componenti (deps.check), dopo l'avvio
        self.deps_checked.connect(self._deps_checked)
        import workers
        workers.init()                   # lavoro pesante nei thread, risultati nel thread dell'interfaccia
        self.notice.connect(lambda msg: self._progress(msg))
        self._mc_found.connect(self.store.sync_minecraft)
        self._mc_watch = None
        self._mc_timer = QTimer(self, singleShot=True, interval=2000, timeout=self.sync_minecraft)
        import minecraft
        minecraft.configure(self.settings)
        import storeart
        storeart.configure(self.settings)
        import steamfriends
        steamfriends.configure(self.settings)
        self._watch_accounts.connect(self._start_account_watch)
        self.store.import_done.connect(lambda summary: self._progress(self.store.import_message(summary)))
        self.session = None          # gioco avviato da Qube (processi, sospensione, chiusura)
        self.recorder = None         # registrazione delle prestazioni del gioco in corso
        self.overlay = None          # overlay del tasto Guide durante il gioco
        self.fps = None              # contatore FPS sopra il gioco
        from discmonitor import DiscMonitor
        self.discs = DiscMonitor(self)   # CD, MP3 CD e DVD nelle unità (per Musica, TV e la notifica)
        self.discs.inserted.connect(self._disc_inserted)
        import tvapps
        import tvui
        self.tv = tvapps.TvApps()        # app della scheda TV aperte da Qube
        self.videos = tvui.VideoLibrary(self)
        self.reload_videos()
        self.mapper = None
        self.capturing = False       # cattura dei tasti per il mapping: il controller non comanda Qube
        self._music = None
        self._apply_theme()
        from weather import Weather
        self.weather = Weather(self)
        self._configure_weather()

        # controller sempre in ascolto: i tasti vanno solo a qView/overlay, il tasto Home funziona sempre
        self.gamepad = Gamepad(self)
        self.gamepad.keys_enabled = self._keys_enabled
        self.gamepad.homePressed.connect(self.summon)
        QTimer.singleShot(1500, self.sync_audio_debug)    # debug audio acceso dall'ultima volta
        self.gamepad.connectedChanged.connect(
            lambda on: self.note("Controller collegato" if on else "Controller scollegato", "gamepad")
            if (self.big is not None and self.big.isVisible()) else None)
        self.gamepad.startPressed.connect(self.start_button)
        import kbdinput
        self.keyboard = kbdinput.KeyboardInput(self)        # senza controller: tutto anche da tastiera
        self.gamepad.connectedChanged.connect(self._input_mode)
        self._input_mode(self.gamepad.connected)
        sounds.muted_by = lambda: self._music is not None and self._music.playing   # niente suoni sopra la musica
        self.gamepad.app_mode = lambda: self.tv.foreground_mode()   # app della TV: controller come mouse
        self.gamepad.start()
        # puntatore nascosto in qView e nel menu laterale: ricompare se muovi il mouse, poi sparisce di nuovo
        self._cursor_hidden = False
        self._cursor_pos = None
        self._cursor_moved = 0.0
        QTimer(self, interval=250, timeout=self._cursor_tick).start()
        self._popups_seen: set = set()
        QTimer(self, interval=1000, timeout=self._game_popups).start()     # avvisi dei giochi (disco lento…)
        self._batt_warned = False
        QTimer(self, interval=60000, timeout=self._battery_check).start()  # controller quasi scarico
        self.configure_mapper()
        self._apply_input_guard(allow_restart=False)

    def _configure_weather(self):
        s = self.settings
        import weather as _weather
        ip_changed = _weather.ALLOW_IP != s.weather_ip
        _weather.ALLOW_IP = s.weather_ip
        self.weather.configure(s.weather_enabled, s.weather_city, s.weather_fahrenheit)
        if ip_changed and s.weather_enabled and not s.weather_city.strip():
            self.weather.refresh()

    def _apply_input_guard(self, allow_restart: bool):
        """Il controller è di Qube: le opzioni di Steam si applicano quando è chiuso (o riavviandolo, se permesso)."""
        import inputguard
        inputguard.configure(self.settings)
        inputguard.steam_appids = {g.steam_appid for g in self.store.games if g.platform == "steam" and g.steam_appid}
        inputguard.apply_gamebar()
        self._save_settings()

        settings = self.settings

        def work():
            inputguard.apply_steam(self.store.progress.emit, allow_restart)
            try:
                settings_mod.save(settings)        # ricorda i valori originali di Steam
            except OSError:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _apply_theme(self):
        s = self.settings
        import qstore
        qstore.register_installed()                 # caratteri scaricati dallo Store
        theme.configure_look(s.ui_style, s.ui_palette, s.ui_font, s.ui_shape, s.ui_selection, s.ui_motion)
        theme.configure(s.accent)
        import skin
        skin.configure(s.bg_animation, s.bg_tint, s.bg_mode)
        self.store.art_scan = s.art_scan
        covers.clear_cache()
        theme.apply(self.app)
        sounds.set_pack(s.ui_sound_pack)
        import icons
        icons.set_pack(s.icon_pack or theme.SKIN.get("icons", "linee"))      # "" = le icone dello stile
        theme.DIALOG = s.dialog_style if s.dialog_style in ("moderne", "nxe") else \
            ("nxe" if theme.STYLE in ("nxe", "metro") else "moderne")
        sounds.configure(s.ui_sounds, s.ui_volume)
        import audio
        audio.configure(s.audio_output)             # uscita audio scelta (Impostazioni › Audio)
        sounds.preload()
        sounds.prewarm()
        import gamepad
        gamepad.configure_buttons(s.swap_ab, s.swap_xy)          # tasti invertiti (configurazione iniziale)
        icons.configure_pad(s.controller_type, s.swap_ab and s.swap_ui, s.swap_xy and s.swap_ui)                            # sottofondi decodificati da un thread, prima che servano

    # --- musica (creata solo quando serve: QtMultimedia è pesante)
    @property
    def music(self):
        if self._music is None:
            import music
            self._music = music.MusicPlayer(self)
            self._music.volume = self.settings.music_volume
            self._music.cd_speed = lambda: self.settings.cd_speed
            self._music.cd_mode = lambda: (self.settings.cd_mode if self.settings.cd_mode in ("vlc", "direct", "verified")
                                           else "vlc")
            self._music.trackChanged.connect(self._track_started)
        return self._music

    def sync_audio_debug(self):
        """Pannello di debug audio acceso o spento come nelle impostazioni."""
        on = getattr(self.settings, "audio_debug", False)
        panel = getattr(self, "_audio_debug", None)
        if on and panel is None:
            from audiodebug import AudioDebug
            panel = self._audio_debug = AudioDebug(self)
        if panel is not None:
            panel.start() if on else panel.stop()

    def toggle_audio_debug(self):
        self.update_settings(audio_debug=not getattr(self.settings, "audio_debug", False))

    def cube_toast(self):
        """Notifiche che non chiedono niente: il cubo che si srotola (in alto nella vista NXE, in basso altrove)."""
        if getattr(self, "_toast", None) is None:
            from notify import CubeToast
            self._toast = CubeToast()
        return self._toast

    def note(self, text: str, icon: str = ""):
        big = self.big is not None and self.big.isVisible()
        window = self.big if big else self.main
        screen = window.screen() if window is not None else None
        area = None
        if big:                                       # centrata su qView (che occupa lo schermo)
            from PySide6.QtCore import QRect
            area = QRect(self.big.mapToGlobal(self.big.rect().topLeft()), self.big.size())
        self.cube_toast().show_note(text, icon, screen, area)

    def _track_started(self, _index: int):
        """Notifica "In riproduzione" in alto a destra."""
        if not self.settings.music_notify or self._music is None:
            return
        p = self._music
        if p.current() is None:
            return
        window = self.big or self.main
        screen = window.screen() if window is not None else None
        self.cube_toast().show_track(p.title(), p.artist(), p.album(), p.cover(), screen)

    def _disc_takeover(self, info):
        if not self.settings.disc_takeover:
            return
        s = self.session
        if s is not None and s.active:
            return                              # mentre giochi solo la notifica
        kind = getattr(info, "kind", "audio")
        if kind == "video" and getattr(info, "protected", False):
            return
        if self.big is None:
            self.open_big_picture(intro=False)
        big = self.big
        if big is None:
            return
        big.bring_to_front()
        if kind == "audio" or kind == "music":
            from bigpicture import TAB_KEYS
            big.show_dashboard()
            big.dash.set_tab(TAB_KEYS.index("music"))
            panel = big.dash.music_panel
            panel.set_view_key("cd")            # Musica › Disco
            tracks = info.to_tracks() if kind == "audio" else info.tracks
            self.music.play_queue(list(tracks), 0)
            log.info("Dischi: riproduzione automatica di «%s»", info.title)
        else:
            big.open_tv()
            big.play_dvd(info, info.titles[0])
            log.info("Dischi: riproduzione automatica del DVD «%s»", info.title)

    def reload_videos(self):
        import tvui
        self.videos.folder = ""
        self.videos.load(self.settings.video_folder or tvui.default_video_folder())

    def _disc_inserted(self, info):
        """Disco inserito: con "Qube riproduce i dischi" lo riproduce (se non stai
        giocando), poi la notifica in alto a destra."""
        try:
            self._disc_takeover(info)
        except Exception as e:
            log.warning("Dischi: riproduzione automatica non riuscita: %s", e)
        if not self.settings.disc_notify:
            return
        from PySide6.QtGui import QImage
        kind = getattr(info, "kind", "audio")
        if kind == "audio":
            header, icon = "CD AUDIO INSERITO", "disc"
            title = info.title or "CD audio"
            sub = "  ·  ".join(x for x in (info.artist, f"{len(info.tracks)} tracce") if x)
            hint = "Musica › Disco"
        elif kind == "video":
            header, icon = "DVD VIDEO INSERITO", "film"
            title = info.title
            sub = "Protetto da copia: non riproducibile" if info.protected else f"{len(info.titles)} titoli"
            hint = "TV"
        else:
            header, icon = f"{info.kind_label.upper()} INSERITO", "disc"
            title = info.title
            sub = f"{len(info.tracks)} brani in {len(info.albums)} album"
            hint = "Musica › Disco"
        cover = QImage(info.cover) if getattr(info, "cover", "") else QImage()
        window = self.big or self.main
        screen = window.screen() if window is not None else None
        self.cube_toast().show_message(header, icon, title, f"{sub}  ·  {hint}" if sub else hint, cover, screen)
        log.info("Dischi: notifica %s «%s»", header.lower(), title)

    def music_folder(self) -> str:
        import music
        return self.settings.music_folder or music.default_folder()

    def set_music_folder(self, path: str):
        self.settings.music_folder = path
        self._save_settings()

    def _save_settings(self):
        """Salva le impostazioni. Se il file è bloccato (antivirus, un'altra copia di Qube…) si riprova da soli
        poco dopo: mai una finestra d'errore che blocca qView (prima ne usciva una a ogni salvataggio)."""
        try:
            settings_mod.save(self.settings)
        except OSError as e:
            self._save_failures = getattr(self, "_save_failures", 0) + 1
            log.warning("Impostazioni non salvate (tentativo %d): %s", self._save_failures, e)
            if not getattr(self, "_save_retry", False):
                self._save_retry = True
                QTimer.singleShot(min(30_000, 2000 * self._save_failures), self._retry_save)
            if self._save_failures == 3:          # un solo avviso, che non chiede niente
                try:
                    self.note("Non riesco a salvare le impostazioni: riprovo da solo", "info")
                except Exception:                 # noqa: BLE001
                    pass
            return
        if getattr(self, "_save_failures", 0):
            log.info("Impostazioni salvate dopo %d tentativi non riusciti", self._save_failures)
        self._save_failures = 0

    def _retry_save(self):
        self._save_retry = False
        self._save_settings()

    # --- finestre
    def start(self):
        if getattr(self.settings, "restore_primary", ""):
            QTimer.singleShot(0, self.restore_primary)    # Qube si era chiuso a gioco in corso
        import dialogs
        dialogs.install(self)                 # errori e domande dentro Qube, mai finestre del desktop
        import firstrun
        if self.settings.start_big_picture or "--qview" in sys.argv or "--session" in sys.argv or \
                getattr(self, "installer", False) or firstrun.needed(self.settings):
            # al primo avvio (e dopo il ripristino di fabbrica) qView si apre con la configurazione iniziale
            self.open_big_picture()
        else:
            self.show_main()

    def show_main(self):
        if self.main is None:
            self.main = MainWindow(self)
        self.main.show()
        self.main.raise_()
        self.main.activateWindow()

    def apply_settings(self, new: settings_mod.Settings, reopen_section: str | None = None):
        """Salva e applica le impostazioni. Se cambia l'aspetto le finestre vengono ricostruite;
        se qView è aperta si riapre (senza intro) sulla sezione indicata."""
        look = ("accent", "language", "ui_style", "ui_palette", "ui_font", "ui_shape", "ui_selection", "ui_motion",
                "bg_mode", "bg_animation", "bg_tint",
                "nxe_channels", "nxe_card_size", "dashboard_layout", "icon_pack", "dialog_style")
        if new.ui_style != self.settings.ui_style:
            # cambiando stile cambiano anche icone e suoni (i suoni: per ora quelli di Qube per tutti gli stili),
            # a meno che nello stesso momento non siano stati scelti a mano
            from dataclasses import replace as _replace
            if new.icon_pack == self.settings.icon_pack:
                new = _replace(new, icon_pack="")
            if new.ui_sound_pack == self.settings.ui_sound_pack:
                new = _replace(new, ui_sound_pack="")
        rebuild = any(getattr(new, f) != getattr(self.settings, f) for f in look) or \
            getattr(self, "_force_rebuild", False)      # fine configurazione con schermo o risoluzione cambiati
        if new.language != self.settings.language:
            import i18n
            i18n.set_language(i18n.resolve(new.language))      # le finestre si ricostruiscono qui sotto
        music_view = any(getattr(new, f) != getattr(self.settings, f)
                         for f in ("music_sort", "music_cover_size", "music_density"))
        boot = any(getattr(new, f) != getattr(self.settings, f) for f in ("boot_menu", "accent", "ui_style", "ui_palette"))
        self.settings = new
        if music_view and not rebuild and self.big is not None:
            mp = getattr(self.big.dash, "music_panel", None)
            if mp is not None and mp.flow is not None:
                mp.apply_view_prefs()
        self._save_settings()
        self._apply_theme()
        if boot:
            self.sync_boot_menu()
        sounds.configure(new.ui_sounds, new.ui_volume)
        self._apply_input_guard(allow_restart=False)
        self.configure_mapper()
        self._configure_weather()
        self._sync_fps()
        self.sync_audio_debug()
        import minecraft
        minecraft.configure(new)
        import autoplay
        if autoplay.apply(self.settings):
            self._save_settings()
        if not rebuild:
            if self.big is not None:
                self.big.settings_changed()
            return
        old = self.main
        state = old.page_state() if old is not None else None
        self.main = MainWindow(self)          # ricostruita col nuovo colore
        if old is not None:
            self.main.restoreGeometry(old.saveGeometry())
            if state is not None:
                self.main.restore_page_state(state)
        if self.big is None:
            self.main.show()
        if old is not None:
            old.close()
        if self.big is not None:
            old_big, self.big = self.big, None
            old_big.exited.disconnect(self._big_closed)
            welcome = getattr(self, "_setup_welcome", False)   # fine della configurazione iniziale: benvenuto
            # la voce su cui si era (non si torna in cima al menu)
            row = None
            sv = getattr(old_big, "settings_view", None)
            if not welcome and reopen_section and sv is not None and sv.pages:
                row = (sv.pages[-1].key, sv.list.current)
            # la qView nuova si apre sopra la vecchia, che si chiude dopo: niente schermo vuoto né chiusura visibile
            self.open_big_picture(intro=welcome, section=None if welcome else reopen_section)
            if row is not None and self.big is not None:
                nv = getattr(self.big, "settings_view", None)
                if nv is not None and nv.pages and nv.pages[-1].key == row[0]:
                    nv._positions[-1] = row[1]
                    nv._render(row[1])
                    nv.list._ensure_visible(animate=False)
            QTimer.singleShot(0, old_big.close)

    # --- copertine trovate online: si chiede in qView, con l'anteprima
    def _art_found(self, gid: str):
        QTimer.singleShot(400, self.propose_art)

    def propose_art(self):
        big = self.big
        if big is None or not self.store.art_pending or not big.isVisible():
            return                                    # si chiede alla prossima apertura di qView
        if hasattr(big, "propose_art"):
            big.propose_art()

    def finish_setup(self, changes: dict):
        """Fine della configurazione iniziale: le scelte tutte insieme (tema, colore, lingua…), setup_done.
        Se l'aspetto cambia qView si ricostruisce e si riapre col benvenuto."""
        self._setup_welcome = True
        self.tutorial_pending = True                 # dopo il benvenuto: breve giro della dashboard
        # schermo o risoluzione cambiati nella configurazione: qView si ricostruisce comunque (misure giuste)
        self._force_rebuild = "qview_display" in changes or getattr(self, "_rescreen_after_setup", False)
        self._rescreen_after_setup = False
        try:
            self.update_settings(**changes, setup_done=True)
        finally:
            self._setup_welcome = False
            self._force_rebuild = False

    def update_settings(self, reopen_section: str | None = None, **changes):
        """Modifica alcune impostazioni (usato dalle impostazioni di qView)."""
        from dataclasses import replace
        self.apply_settings(replace(self.settings, **changes), reopen_section)

    def quit_app(self):
        """«Chiudi Qube» (qView, impostazioni): la chiusura è sorvegliata fin dal primo istante, così un
        blocco mentre si chiudono le finestre finisce in crash.log e Qube si chiude comunque."""
        log.info("Chiusura di Qube richiesta")
        arm_exit_watch()
        # exit() e non quit(): con Qt 6 quit() prima prova a chiudere le finestre e una che rifiuta (qView, una
        # pagina che chiede conferma) annulla la chiusura senza dire niente: Qube restava aperto (exe 2.28.2)
        QTimer.singleShot(0, lambda: QApplication.exit(0))

    def check_new_systems(self):
        """Qube OS ha trovato un altro sistema (Windows, un altro Linux) sul PC: lo si dice una volta."""
        import firstrun
        import qubeos
        if firstrun.needed(self.settings) or getattr(self, "installer", False):
            return
        new = qubeos.boot_info().get("new") or []
        if not new:
            return
        import dialogs
        names = ", ".join(new)
        mode = self.settings.boot_menu
        when = {"never": "Il menu d'avvio resta nascosto (lo hai scelto tu): tieni premuto Esc all'accensione "
                         "per vederlo.",
                "always": "Il menu d'avvio compare a ogni accensione."}.get(
                    mode, "Da adesso all'accensione compare il menu d'avvio per scegliere quale usare.")
        dialogs.message("Un altro sistema sul PC", f"Ho trovato {names}. {when} Puoi cambiarlo in Impostazioni › "
                        "Sistema › Menu d'avvio.", "info")
        import workers
        workers.run(qubeos.ack_new_systems, lambda _r: None, lambda _e: None)

    def sync_boot_menu(self):
        """Il menu d'avvio segue il tema di Qube (colori, stile) e la scelta di quando mostrarlo."""
        import qubeos
        import workers
        mode, colors = self.settings.boot_menu, qubeos.boot_theme(self.settings)
        workers.run(lambda: qubeos.set_boot(mode, colors), lambda r: log.info("Menu d'avvio: %s", r),
                    lambda e: log.warning("Menu d'avvio: %s", e))

    def any_game_running(self) -> bool:
        return self.session is not None and self.session.running

    def desktop_mode(self, parent=None):
        """Modalità desktop (Plasma) dalla Guida o dalle Impostazioni: solo senza giochi in corso, perché
        cambiando sessione il gioco si chiuderebbe senza salvare."""
        import dialogs
        import linuxsys
        if self.any_game_running():
            sounds.play("blocked")
            dialogs.message("Modalità desktop", "Chiudi prima il gioco: passando al desktop si chiuderebbe "
                            "senza salvare.", "info")
            return
        i = dialogs.ask("Modalità desktop", "Qube si chiude e si apre il desktop (mouse e tastiera). Per tornare, "
                        "usa «Torna a Qube» sul desktop.", ["Passa al desktop", "Annulla"], default=0, cancel=1,
                        parent=parent)
        if i != 0:
            return
        log.info("Passo alla modalità desktop")
        if linuxsys.desktop_mode():
            self.quit_app()

    def power(self, parent=None):
        """Spegni, riavvia o sospendi (dalla Guida e dalle Impostazioni)."""
        import dialogs
        import linuxsys
        choices = ["Spegni", "Riavvia", "Sospendi", "Annulla"]
        warn = " Il gioco in corso si chiude." if self.any_game_running() else ""
        i = dialogs.ask("Spegnimento", "Cosa vuoi fare?" + warn, choices, default=0, cancel=3, parent=parent)
        action = {0: "poweroff", 1: "reboot", 2: "suspend"}.get(i)
        if action:
            log.info("Alimentazione: %s", action)
            linuxsys.power(action)

    def factory_reset(self):
        """Impostazioni di fabbrica: Qube si chiude come sempre (controller nascosti di nuovo visibili, gioco
        ripreso…), svuota tutta la cartella ~/.local/share/qube (libreria, immagini, musica, temi, registri…) e si riapre come
        appena installato, con la configurazione iniziale."""
        global _RESTART, _FACTORY_RESET
        in_qview = self.big is not None and self.big.isVisible()
        log.info("Ripristino delle impostazioni di fabbrica richiesto (%s)", "da qView" if in_qview else "dal desktop")
        _FACTORY_RESET = True
        _RESTART = ["--qview"] if in_qview else []
        self.quit_app()

    def shutdown(self):
        """Uscita da Qube: mai lasciare un gioco congelato o controller nascosti. Ogni passo è
        indipendente: se uno non riesce, gli altri (soprattutto rimettere visibili i controller) si fanno."""
        try:
            self.restore_primary()             # se un gioco era in corso: lo schermo principale torna com'era
        except Exception as e:                 # noqa: BLE001
            log.warning("Schermo principale non rimesso: %s", e)
        arm_exit_watch()
        log.info("Chiusura di Qube: pulizia")
        import mapper
        import steamfriends
        import workers

        def music_cd():
            if self._music is not None:
                self._music.release_cd()     # ferma le copie dal CD e cancella i file temporanei

        steps = [
            ("gioco", lambda: self.session.resume() if self.session is not None and self.session.running else None),
            ("libreria", self.store.flush),                   # la libreria si salva subito
            ("app della TV", self.tv.close_all),               # fanno parte di Qube: si chiudono con lui
            ("amici di Steam", lambda: steamfriends._service.close() if steamfriends._service is not None else None),
            ("lavori in background", workers.shutdown),
            ("prestazioni", lambda: self.recorder.stop() if self.recorder is not None else None),
            ("mapping", lambda: self.mapper.stop() if self.mapper is not None else None),
            ("CD", music_cd),
            ("FPS", lambda: self.fps.close() if self.fps is not None else None),
            ("dischi", self.discs.stop),
            ("impostazioni", self._save_settings),
        ]
        for name, step in steps:
            try:
                step()
            except Exception as e:
                log.warning("Chiusura: %s non riuscito: %s", name, e)
        if _FACTORY_RESET:
            settings_mod.block_saves()            # da qui niente rimette le impostazioni vecchie
        log.info("Chiusura di Qube: pulizia completata")

    def configure_mapper(self):
        """Avvia o aggiorna la lettura dei controller (SDL): su Qube OS è sempre attiva, serve a Qube per
        muoversi e per il tasto Guida. mapping_enabled decide solo se le mappature personali vanno ai giochi."""
        s = self.settings
        if self.mapper is None:
            from mapper import Mapper
            self.mapper = Mapper(self)
            self.mapper.message.connect(self._progress)
            self.mapper.profilesChanged.connect(self._save_settings)
            self.mapper.devicesChanged.connect(lambda: QTimer.singleShot(700, self.check_new_pads))
        self.mapper.configure(s)
        self.mapper.start()
        self.gamepad.provider = self.mapper
        self.gamepad.start()
        import launcher
        import spawn
        spawn.GAME_ENV = launcher.game_env(s)

    def open_big_picture(self, intro: bool = True, section: str | None = None):
        if self.big is not None:
            self.big.bring_to_front()
            return
        from bigpicture import BigPicture
        import firstrun
        if firstrun.needed(self.settings):
            intro, section = True, None  # configurazione iniziale non finita (qView chiusa a metà): si rifà da capo
        if section is None and not getattr(self, "_welcomed", False):
            intro = True                 # il benvenuto c'è sempre alla prima apertura di qView (anche da Guide › Home)
        if intro:
            self._welcomed = True
        screen = self.qview_screen()
        self.big = BigPicture(self, screen, intro=intro, section=section)
        self.big.exited.connect(self._big_closed)
        self._apply_input_guard(allow_restart=True)   # in Big Picture il controller deve essere solo di Qube
        import display
        import screenfit
        log.info("qView: schermo %s", display.describe(screen))
        screenfit.show_fullscreen_on(self.big, screen)
        self._watch_qview_screen(screen)
        self.big.activateWindow()
        if self.main:
            self.main.hide()
        QTimer.singleShot(250, lambda: self.big and self.big.bring_to_front())
        QTimer.singleShot(4000, self.propose_art)          # copertine trovate mentre qView era chiusa
        QTimer.singleShot(1500, self.check_new_pads)       # controller nuovo collegato mentre qView era chiusa

    def _battery_check(self):
        """Avviso (una volta) quando la batteria del controller senza fili è quasi scarica."""
        import gamepad
        try:
            st = gamepad.battery_status()
        except Exception:                                    # noqa: BLE001
            return
        if not st or st["kind"] != "batteria":
            self._batt_warned = False
            return
        pct = st.get("percent")
        low = pct <= 15 if pct is not None else st["level"] == 0
        if low and not self._batt_warned:
            self._batt_warned = True
            self.note(f"Batteria del controller quasi scarica ({pct}%)" if pct is not None
                      else "Batteria del controller quasi scarica")
        elif not low and (pct is None or pct > 30):
            self._batt_warned = False

    def check_new_pads(self):
        """Controller mai collegato prima: in qView si apre la sua configurazione (tipo, tasti, prova). Durante un
        gioco, la configurazione iniziale o con qView chiusa si aspetta: si riprova alla prossima occasione."""
        s, m = self.settings, self.mapper
        if m is None or not s.setup_done:
            return
        try:
            devs = m.device_list()
        except Exception:                                    # noqa: BLE001
            return
        known = list(s.known_pads or [])
        new = [d for d in devs if d["guid"] not in known]
        if not new:
            return
        if not known:                                        # prima volta con questa versione: nessuna domanda
            self.update_settings(known_pads=["-"] + [d["guid"] for d in devs])
            return
        big = self.big
        if big is None or not big.isVisible() or getattr(big, "intro", None) is not None \
                or getattr(big, "pad_setup", None) is not None \
                or (self.session is not None and self.session.running):
            return
        import oobe
        log.info("Controller nuovo: %s", ", ".join(d["name"] for d in new))
        big.pad_setup = oobe.PadSetup(big, new)
        big.pad_setup.closed.connect(lambda: (setattr(big, "pad_setup", None), big.setFocus()))
        big.pad_setup.start()

    def qview_screen(self):
        """Lo schermo scelto per qView (Impostazioni › Schermo), altrimenti quello della finestra principale."""
        want = self.settings.qview_display
        for sc in QGuiApplication.screens():
            if want and sc.name() == want:
                return sc
        if self.big is not None and self.big.isVisible():
            return self.big.screen()             # dove qView è adesso
        if self.main is not None:
            return self.main.screen()
        return QGuiApplication.primaryScreen()

    def _watch_qview_screen(self, screen):
        """Se cambia risoluzione o scala dello schermo di qView, qView si riapre con le misure nuove."""
        old = getattr(self, "_watched_screen", None)
        if old is not None and old is not screen:
            for sig in (old.geometryChanged, old.logicalDotsPerInchChanged):
                try:
                    sig.disconnect(self._qview_screen_changed)
                except (RuntimeError, TypeError):
                    pass
        if old is not screen:
            screen.geometryChanged.connect(self._qview_screen_changed)
            screen.logicalDotsPerInchChanged.connect(self._qview_screen_changed)
        self._watched_screen = screen

    def _qview_screen_changed(self, *_):
        if getattr(self, "_rescreen_timer", None) is None:
            self._rescreen_timer = QTimer(self)
            self._rescreen_timer.setSingleShot(True)
            self._rescreen_timer.timeout.connect(self._rescreen)
        self._rescreen_timer.start(700)            # Windows manda più avvisi di fila

    def _rescreen(self):
        """Riapre qView con le misure nuove; mentre si gioca (molti giochi cambiano risoluzione) aspetta:
        ricostruire qView a ogni cambio rubava CPU al gioco, e lo schermo cambia di nuovo all'uscita."""
        s = self.session
        gaming = s is not None and s.running and self.overlay is None and \
            not (self.big is not None and self.big.isActiveWindow())
        if gaming:
            if not getattr(self, "_rescreen_deferred", False):
                self._rescreen_deferred = True
                log.info("qView: schermo cambiato durante il gioco, lo riapro quando torni a qView")
            self._rescreen_timer.start(1500)
            return
        self._rescreen_deferred = False
        big = self.big
        if big is not None and not self.settings.setup_done and getattr(big, "intro", None) is not None:
            # prima configurazione (es. risoluzione scelta lì): niente ricostruzione, che la ricomincerebbe;
            # qView si adatta alle misure nuove e si riapre giusta alla fine
            big.setGeometry(big.screen().geometry())
            self._rescreen_after_setup = True
            return
        self.move_qview(force=True)

    def move_qview(self, force: bool = False):
        """Sposta qView sullo schermo scelto: si richiude e riapre lì (con le dimensioni giuste).
        force: si riapre anche sullo stesso schermo (è cambiata la risoluzione o la scala)."""
        big = self.big
        if big is None or (big.screen() is self.qview_screen() and not force):
            return
        if force and big.screen().geometry() == big.geometry() and \
                abs(big.k - __import__("bigpicture").scale_for(big.screen())) < 0.01:
            return                                   # già della misura giusta
        log.info("qView: %s %s", "riapro su" if force else "sposto su", self.qview_screen().name())
        tab = big.dash.tab
        section = None
        try:
            if big.stack.currentWidget() is big.settings_view and big.settings_view.pages:
                from qsettings import SECTION_INFO
                keys = [pg.key for pg in big.settings_view.pages if pg.key in SECTION_INFO]
                section = keys[-1] if keys else None          # si torna nella stessa sezione
        except (AttributeError, RuntimeError):
            pass
        big.exited.disconnect(self._big_closed)
        big.close()
        big.deleteLater()
        self.big = None
        self.open_big_picture(intro=False, section=section)
        if self.big is not None and section is None:
            self.big.dash.set_tab(tab, animate=False)
        if self.big is not None and self.pending_mode:
            QTimer.singleShot(500, self.big.settings_view.ask_mode)

    # --- cambio di risoluzione con conferma (Impostazioni › Schermo)
    pending_mode = None

    def begin_mode_change(self, dev: str, before: tuple, new: tuple):
        import time
        if getattr(self, "_mode_timer", None) is None:
            self._mode_timer = QTimer(self)
            self._mode_timer.setSingleShot(True)
            self._mode_timer.timeout.connect(self.revert_mode)
        self.pending_mode = {"dev": dev, "before": before, "new": new, "deadline": time.monotonic() + 15}
        self._mode_timer.start(15_000)

    def keep_mode(self):
        self.pending_mode = None
        if getattr(self, "_mode_timer", None) is not None:
            self._mode_timer.stop()
        self._refresh_settings_view()

    def revert_mode(self):
        p, self.pending_mode = self.pending_mode, None
        if getattr(self, "_mode_timer", None) is not None:
            self._mode_timer.stop()
        if not p:
            return
        import display
        display.set_mode(p["dev"], *p["before"])
        if self.big is not None:
            try:
                if self.big.settings_view.confirm.isVisible():
                    self.big.settings_view.confirm._close()
            except RuntimeError:
                pass
        self._progress("Tornato alla modalità di prima")
        self._refresh_settings_view()

    def _refresh_settings_view(self):
        def go():
            try:
                if self.big is not None:
                    self.big.settings_view.refresh()
            except RuntimeError:
                pass
        QTimer.singleShot(600, go)

    def _keys_enabled(self) -> bool:
        if self.capturing:
            return False
        return (self.big is not None and self.big.isActiveWindow()) or \
            (self.overlay is not None and self.overlay.isActiveWindow())

    def summon(self):
        """Tasto Home (Guide) del controller: apre SEMPRE il menu laterale (mai la home di qView di colpo).
        - menu laterale aperto: lo chiude (e torna al gioco se era aperto sopra il gioco);
        - un gioco è davanti, o è in corso (anche dietro a qView): menu laterale del gioco, in pausa;
        - altrimenti (qView, un'app della TV, il desktop): menu laterale; da lì «Home» porta a qView."""
        if not self.settings.home_button or self.capturing:
            return
        if self.overlay is not None:
            self.close_overlay(resume=self.overlay.in_game)
            return
        if self.big is not None and self.big.intro is not None:
            if self.big.intro._can_skip():
                self.big.intro.finish("saltata col tasto Guide")
            return
        if self.big is not None and getattr(self.big, "pad_setup", None) is not None and self.big.isVisible():
            return                                   # configurazione di un controller nuovo: si finisce prima
        s = self._game_in_front() if self.app.activeWindow() is None else None
        if s is None and self.session is not None and self.session.running:
            s = self.session
        try:
            import winctl
            fg = winctl.foreground_window()
            log.info("Guide: premuto · davanti %s · gioco %s · schermo intero esclusivo %s",
                     Path(fg[2]).name if fg and fg[2] else "?", s.game.name if s is not None else "nessuno",
                     winctl.d3d_fullscreen())
        except Exception:
            pass
        if s is not None:
            self.open_overlay(s)
        else:
            self.open_menu()
        ov = self.overlay
        QTimer.singleShot(900, lambda: self._log_front(ov))

    def _log_front(self, ov):
        """Diagnosi: il menu è davvero davanti? (finisce nel registro, per capire i casi in cui non si vede)"""
        if ov is None or ov is not self.overlay:
            return
        try:
            import winctl
            hwnd = int(ov.winId())
            fg = winctl.foreground_window()
            front = winctl.foreground_window_pid()[0] == hwnd
            log.info("Menu laterale: in primo piano %s · visibile %s · davanti c'è %s · esclusivo %s",
                     front, ov.isVisible(), Path(fg[2]).name if fg and fg[2] else "?", winctl.d3d_fullscreen())
        except Exception as e:
            log.info("Menu laterale: diagnosi non riuscita (%s)", e)

    def _cursor_tick(self):
        import time
        from PySide6.QtGui import QCursor
        active = (self.big is not None and self.big.isVisible()) or self.overlay is not None
        pos = QCursor.pos()
        now = time.monotonic()
        if pos != self._cursor_pos:
            self._cursor_pos, self._cursor_moved = pos, now
        hide = active and now - self._cursor_moved > 2.0
        if hide and not self._cursor_hidden:
            QApplication.setOverrideCursor(Qt.BlankCursor)
            self._cursor_hidden = True
        elif not hide and self._cursor_hidden:
            QApplication.restoreOverrideCursor()
            self._cursor_hidden = False

    def _game_popups(self):
        """Gli avvisi dei giochi con un solo pulsante si chiudono da soli (restano nel registro)."""
        s = self.session
        if s is None or not self.settings.hide_game_popups or not s.running:
            return
        try:
            import gamepopups
            gamepopups.dismiss_simple(set(s.pids), self._popups_seen)
        except Exception as e:
            log.warning("Avvisi del gioco: %s", e)

    def _input_mode(self, connected: bool):
        """Senza controller i suggerimenti mostrano i tasti della tastiera (Invio, Esc, Q/E, G…)."""
        icons.KEYBOARD = not connected
        app = QApplication.instance()
        for w in app.topLevelWidgets() if app is not None else []:
            if w.isVisible():
                w.update()
                for c in w.findChildren(QWidget):
                    c.update()

    def start_button(self):
        """Start: apre (o chiude) il menu laterale. Non fa mai da «A»/conferma, tranne dove serve (testo da
        scrivere: Start conferma)."""
        tut = getattr(self.big, "tutorial", None) if self.big is not None else None
        if tut is not None and tut.active and tut.skip_held():
            return                                   # View+Start: si sta saltando il giro guidato
        w = self.app.focusWidget()
        while w is not None:
            if callable(getattr(w, "on_start", None)) and w.isVisible():
                w.on_start()
                return
            w = w.parentWidget()
        if self.overlay is not None:
            self.close_overlay(resume=False if not self.overlay.in_game else True)
            return
        big = self.big
        if big is not None and (big.intro is not None or getattr(big, "pad_setup", None) is not None):
            return
        self.open_menu()

    def _game_in_front(self):
        """Sessione del gioco in primo piano. Se Qube non lo conosce (avviato da Steam, dal desktop, o
        Qube non ne ha trovato i processi) lo "adotta": così il menu laterale funziona con tutti i giochi."""
        import winctl
        fg = winctl.foreground_window()
        if fg is None:
            return None
        hwnd, pid, path = fg
        if not pid or pid == os.getpid() or not path:
            return None
        if self.tv.owns(pid):
            return None                       # un'app della TV (YouTube…): non è un gioco
        s = self.session
        if s is not None and pid in s.pids:
            return s
        exe = Path(path).name.lower()
        if exe in winctl.NOT_GAMES:
            return None
        game, folder = self._identify_game(path)
        if game is None and not winctl.is_fullscreen(hwnd):
            return None                       # una finestra qualsiasi (non a schermo intero, non in libreria)
        if game is None:
            from library import Game
            title = winctl.window_title(hwnd) or Path(path).stem
            game = Game(name=title, exe=path)
            game.id = "adopted-" + Path(path).stem.lower()
        from session import GameSession
        log.info("Guide: gioco in primo piano non seguito da Qube, lo adotto: %r (%s)", game.name, path)
        old = self.session
        if old is not None:
            try:
                old.ended.disconnect(self._session_ended)
            except (RuntimeError, TypeError):
                pass
            if self.recorder is not None and self.recorder.session is old:
                self.recorder.stop()
            old.deleteLater()
        s = GameSession(game, [folder], self)
        s.ended.connect(self._session_ended)
        s.changed.connect(self._session_changed)
        s.refresh()
        if pid not in s.pids:                  # sicurezza: almeno il processo in primo piano
            s.pids = {**s.pids, pid: path.lower()}
            s._seen = True
        self.session = s
        self._start_recorder(s)
        self._session_changed()
        return s

    def _identify_game(self, exe_path: str):
        """(gioco della libreria, cartella del gioco) per un eseguibile; gioco None se non è in libreria."""
        p = Path(exe_path)
        low = str(p).lower()
        for g in self.store.games:
            folder = None
            if g.platform == "steam" and g.steam_appid:
                d = steam.install_dir(g.steam_appid)
                folder = Path(d) if d else None
            elif g.install_dir:
                folder = Path(g.install_dir)            # Epic, Riot, GOG, Ubisoft, EA
            elif g.exe:
                folder = Path(g.exe).parent
            if folder is not None and low.startswith(str(folder).lower().rstrip("\\/") + "\\"):
                return g, folder
        parts = p.parts
        lower = [x.lower() for x in parts]
        if "steamapps" in lower:               # ...\steamapps\common\<Gioco>\...
            i = lower.index("steamapps")
            if i + 2 < len(parts) and lower[i + 1] == "common":
                return None, Path(*parts[:i + 3])
        folder = p.parent
        for _ in range(3):                     # Binaries\Win64, bin\x64…: la cartella del gioco è più su
            if folder.name.lower() in ("bin", "bin64", "binaries", "win64", "win32", "x64", "x86", "retail",
                                       "shipping", "game") and folder.parent != folder:
                folder = folder.parent
            else:
                break
        return None, folder

    # --- gioco in corso: sessione, overlay, chiusura forzata
    def _session_changed(self, *_):
        if self.big is not None:
            self.big.session_changed()
        if self.main is not None:
            self.main.session_changed()

    def _game_primary(self):
        """In gamescope i giochi si aprono sempre sullo schermo di Qube: niente da cambiare."""
        return
        import display
        window = self.big if self.big is not None else self.main
        dev = display.device_for(window.screen()) if window is not None else ""
        cur = display.primary_device()
        if not dev or not cur or dev == cur:
            return
        err = display.make_primary(dev)
        if err:
            log.warning("Schermo principale per il gioco non cambiato: %s", err)
            return
        if not self.settings.restore_primary:
            self.settings.restore_primary = cur
            self._save_settings()

    def restore_primary(self):
        """Rimette lo schermo principale di prima (fine del gioco, chiusura di Qube, avvio dopo un crash)."""
        prev = getattr(self.settings, "restore_primary", "")
        if not prev:
            return
        import display
        err = display.make_primary(prev)
        if err:
            log.warning("Schermo principale non rimesso (%s): %s", prev, err)
        self.settings.restore_primary = ""
        self._save_settings()

    def _session_ended(self):
        if self.sender() is not self.session:
            return
        self.session = None
        QTimer.singleShot(800, self.restore_primary)
        if self.overlay is not None:
            self.close_overlay(resume=False)
        self._sync_fps()
        self._session_changed()

    def game_running(self, game) -> bool:
        s = self.session
        return s is not None and s.active and s.game.id == game.id

    def other_game_running(self, game):
        """Il gioco in corso, se è diverso da `game` (serve per chiedere conferma prima di chiuderlo)."""
        s = self.session
        return s.game if s is not None and s.active and s.game.id != game.id else None

    def launch(self, game, account: str | None = None) -> bool:
        """Avvia un gioco; se ne è in corso un altro lo chiude prima (la conferma la chiede l'interfaccia).
        Se il gioco ce l'hanno più account Steam (o è su «Chiedi ogni volta») prima chiede quale usare:
        in quel caso restituisce False e il gioco parte dopo la scelta."""
        if self.game_running(game):
            self.resume_game()
            return True
        if account is None:
            choices = self.account_choices(game)
            if choices:
                self._ask_account(game, choices)
                return False
        if self.other_game_running(game) is not None:
            self.close_game()
        ok = self.store.launch(game, account=account)
        if ok and self.big is not None:
            self.big.show_launch(game)
        return ok

    def account_choices(self, game) -> list:
        """Account Steam tra cui scegliere all'avvio ([] = nessuna domanda)."""
        if game.platform != "steam" or (game.steam_account and game.steam_account != "?"):
            return []
        try:
            import steamaccounts
            accs = [a for a in steamaccounts.accounts() if a.remember]
            own = steamaccounts.owners(game.steam_appid, accs)
        except Exception as e:
            log.warning("Steam: account non letti: %s", e)
            return []
        if game.steam_account == "?":
            ids = {a.steamid64 for a in own}
            return own + [a for a in accs if a.steamid64 not in ids] if len(accs) > 1 else []
        return own if len(own) > 1 else []

    # --- account Steam (Impostazioni › Giochi › Account Steam)
    def switch_steam_account(self, name: str):
        import steamaccounts

        def work():
            try:
                if steamaccounts.ensure_account(name, self.notice.emit, start_steam=True):
                    self.notice.emit(f"Steam è entrato con «{name}»")
                else:
                    self.notice.emit(f"«{name}» era già l'account attivo")
            except Exception as e:
                log.warning("Steam: cambio account non riuscito: %s", e)
                self.notice.emit(str(e).split("\n")[0])
        threading.Thread(target=work, daemon=True).start()

    def add_steam_account(self):
        import steamaccounts

        def work():
            try:
                before = steamaccounts.begin_add_account(self.notice.emit)
            except Exception as e:
                log.warning("Steam: aggiunta account non riuscita: %s", e)
                self.notice.emit(str(e).split("\n")[0])
                return
            self._watch_accounts.emit(before)
        threading.Thread(target=work, daemon=True).start()

    def _start_account_watch(self, before: set):
        """Controlla ogni 3 s (per 10 minuti) se in Steam è comparso un account nuovo."""
        import steamaccounts
        t0 = time.monotonic()
        timer = QTimer(self)

        def tick():
            new = [a for a in steamaccounts.accounts() if a.steamid64 not in before]
            if new or time.monotonic() - t0 > 600:
                timer.stop()
                timer.deleteLater()
            if new:
                names = ", ".join(a.label for a in new)
                log.info("Steam: nuovo account salvato: %s", names)
                self._progress(f"Account Steam aggiunto: {names}")
                self.store.changed.emit("")              # le impostazioni si aggiornano
        timer.timeout.connect(tick)
        timer.start(3000)

    def _ask_account(self, game, choices: list):
        """Chiede con quale account Steam giocare (qView se è aperto, altrimenti la finestra desktop)."""
        import steamaccounts
        cur = steamaccounts.current()

        def picked(name: str, remember: bool):
            g = self.store.find(game.id) or game
            if remember and g.steam_account != name:
                from dataclasses import replace
                g = replace(g, steam_account=name)
                self.store.update(g)
                log.info("Steam: «%s» userà sempre l'account %s", g.name, name)
            self.launch(g, account=name)
        log.info("Steam: «%s» chiede l'account (%s)", game.name, ", ".join(a.label for a in choices))
        if self.big is not None and self.big.isVisible():
            self.big.ask_steam_account(game, choices, cur, picked)
        elif self.main is not None:
            if not self.main.isVisible():
                self.main.show()
            self.main.raise_()
            self.main.activateWindow()
            self.main.ask_steam_account(game, choices, cur, picked)
        else:
            picked((cur or choices[0]).account, False)

    def resume_game(self):
        s = self.session
        if s is None:
            return
        s.resume()
        # il gioco torna davanti (ripristinato se Windows l'aveva ridotto a icona); un secondo tentativo
        # per i giochi a schermo intero che ci mettono un attimo a ridisegnarsi
        QTimer.singleShot(60, s.focus)
        QTimer.singleShot(600, lambda: s.focus() if s is self.session and not s.is_foreground() else None)
        QTimer.singleShot(900, lambda: self._refit_game(s))

    def _refit_game(self, s):
        """Il gioco era a schermo intero prima della Guida e ora è rimasto piccolo in un angolo (risoluzione
        diversa da quella di Windows): lo si riduce a icona e ripristina perché riprenda lo schermo."""
        import winctl
        hwnd = getattr(s, "full_hwnd", 0)
        s.full_hwnd = 0
        if s is not self.session or not hwnd or self.overlay is not None:
            return
        try:
            if not winctl.covers_monitor(hwnd):
                log.info("Ripresa: %r non occupa più lo schermo, lo rimetto a schermo intero", s.game.name)
                winctl.refit_fullscreen(hwnd)
        except Exception as e:                        # noqa: BLE001
            log.warning("Ripresa: schermo intero non ripristinato: %s", e)

    def close_game(self):
        s = self.session
        if s is not None:
            s.kill()
            self.session = None
            self._session_changed()

    def open_menu(self):
        """Menu laterale aperto da qView (tasto Start): niente pausa, B lo richiude e si resta in qView."""
        from overlay import GuideOverlay
        if self.overlay is not None:
            return
        s = self.session if self.session is not None and self.session.active else None
        screen = self._real_screen(self.big) if self.big is not None and self.big.isVisible() else self.qview_screen()
        log.info("Menu laterale da qView (gioco: %s) su %s", s.game.name if s else "nessuno", screen.name())
        front = self.tv.front_app() if s is None else None       # YouTube & co. davanti: si può chiudere da qui
        # niente istantanea dello schermo: la finestra è trasparente e sotto tutto continua a muoversi
        self.overlay = GuideOverlay(self, s, screen, in_game=False, tv_front=front)
        self.overlay.showFullScreen()
        if self.big is not None:
            self.big._update_ambient()                # con la guida aperta il sottofondo tace
        ov = self.overlay
        self._pin_to_screen(ov, screen)
        ov.follow_screen(screen)
        import winctl

        def activate():
            if self.overlay is ov and not winctl.bring_to_front(int(ov.winId()), topmost=True):
                ov.activateWindow()
        QTimer.singleShot(50, activate)

    def open_overlay(self, s=None):
        from overlay import GuideOverlay
        import winctl
        s = s or self.session
        screen = self._game_screen(s)
        exclusive = winctl.d3d_fullscreen()
        try:                                          # a schermo intero adesso? Alla ripresa deve tornarci
            wins = winctl.windows_of(set(s.pids))
            s.full_hwnd = wins[0] if wins and winctl.covers_monitor(wins[0]) else 0
        except Exception:                             # noqa: BLE001
            s.full_hwnd = 0
        log.info("Overlay: apertura (gioco %r%s)", s.game.name, ", schermo intero esclusivo" if exclusive else "")
        self.overlay = GuideOverlay(self, s, screen, in_game=True)
        self.overlay.showFullScreen()
        ov = self.overlay
        self._pin_to_screen(ov, screen)
        ov.follow_screen(screen)          # il gioco che lascia lo schermo esclusivo cambia la risoluzione

        # prima l'overlay davanti (col gioco ancora attivo), POI la pausa: agganciarsi alla finestra
        # di un gioco già congelato per prenderne il posto bloccava Qube
        def activate():
            if self.overlay is not ov:
                return
            if not winctl.bring_to_front(int(ov.winId()), topmost=True):
                ov.activateWindow()
            wait_front(0)

        held = [exclusive]

        def wait_front(tries):
            # la pausa solo quando il menu è davvero davanti E il gioco ha lasciato lo schermo intero
            # esclusivo: un gioco congelato mentre lo tiene lascia il menu invisibile (si sente solo il
            # suono). Succede coi giochi che usano la stessa GPU dello schermo.
            if self.overlay is not ov:
                return
            front = winctl.foreground_window_pid()[0] == int(ov.winId())
            excl = winctl.d3d_fullscreen()
            if excl and tries in (5, 15):
                # il gioco non molla lo schermo da solo: ridotto a icona lo lascia (alla ripresa torna)
                for h in winctl.windows_of(set(s.pids)):
                    winctl.minimize_async(h)
                log.info("Overlay: il gioco tiene lo schermo intero esclusivo, lo riduco a icona")
            if held[0] and not excl:
                held[0] = False
                log.info("Overlay: schermo intero esclusivo lasciato dopo %d ms", tries * 100)
                winctl.bring_to_front(int(ov.winId()), topmost=True)
            if (excl and tries < 40) or (not front and tries < 12):
                if tries % 3 == 2:
                    winctl.bring_to_front(int(ov.winId()), topmost=True)
                QTimer.singleShot(100, lambda: wait_front(tries + 1))
                return
            if excl:
                log.info("Overlay: lo schermo intero esclusivo non si libera: il gioco resta attivo (niente pausa)")
                return
            if not front:
                log.info("Overlay: il gioco non cede il primo piano, pausa comunque")
            QTimer.singleShot(320, suspend)           # dopo l'animazione: il gioco si ferma a menu aperto

        def suspend():
            if self.overlay is ov and self.settings.suspend_on_guide and s.running:
                s.suspend()
                ov.update()
        QTimer.singleShot(50, activate)

    def _real_screen(self, widget):
        """Lo schermo dove la finestra è davvero (chiesto a Windows: QWidget.screen() a volte sbaglia)."""
        import display
        import winctl
        sc = display.screen_for(winctl.monitor_name(int(widget.winId())))
        return sc if sc is not None else widget.screen()

    def _pin_to_screen(self, win, screen):
        """Il menu laterale occupa esattamente lo schermo voluto (anche se Qt lo ha aperto altrove)."""
        import display
        import winctl
        dev = display.device_for(screen)
        if dev and winctl.monitor_name(int(win.winId())) != dev:
            winctl.move_to_monitor(int(win.winId()), dev)
            log.info("Menu laterale spostato su %s", dev)

    def _game_screen(self, s):
        """Lo schermo su cui si trova il gioco (il menu laterale si apre lì)."""
        import winctl
        wins = winctl.windows_of(set(s.pids)) if s is not None else []
        name = winctl.monitor_name(wins[0]) if wins else ""
        import display
        sc = display.screen_for(name)
        if sc is not None:
            return sc
        window = self.big or self.main
        return window.screen() if window is not None else QGuiApplication.primaryScreen()

    def overlay_home(self):
        """Dal menu laterale: home di qView, che passa davanti (anche sopra un'app della TV o al desktop)."""
        if self.overlay is not None:
            self.overlay._front_timer.stop()
        if self.big is None:
            self.open_big_picture(intro=False)
            if self.big is not None:
                self.big.home_sound("home di qView dal menu laterale", force=True)
        else:
            self.big.go_home()
            self.big.bring_to_front()
        QTimer.singleShot(120, lambda: self.close_overlay(resume=False))

    def overlay_tv_close(self, key: str):
        """Dal menu laterale: chiude un'app della TV e torna a qView."""
        r = self.tv.running.get(key)
        name = r.app.name if r is not None else ""
        self.tv.close(key)
        if self.big is not None:
            self.big.bring_to_front()
        self.close_overlay(resume=False)
        if name and self.big is not None:
            import i18n
            self.big.toast(i18n.trf("{} chiusa", name))
        if self.big is not None:
            self.big.dash.rebuild()

    def overlay_tv_focus(self, key: str):
        """Dal menu laterale: torna all'app della TV."""
        if self.overlay is not None:
            self.overlay._front_timer.stop()
        self.close_overlay(resume=False)
        QTimer.singleShot(80, lambda: self.tv.focus(key))

    def overlay_settings(self):
        self.close_overlay(resume=False)
        if self.big is None:
            self.open_big_picture(intro=False)
        if self.big is not None:
            from bigpicture import TAB_KEYS
            self.big.go_home()
            nxe = getattr(self.big.dash, "nxe", None)
            if nxe is not None:                       # vista NXE: l'app Impostazioni completa, non il canale
                self.big.dash.leave_nxe("settings")
            else:
                self.big.dash.set_tab(TAB_KEYS.index("settings"))
            self.big.bring_to_front()

    def overlay_section(self, key: str):
        """Guida › Impostazioni: apre una sezione in qView (Aspetto nella sua vista a riquadri)."""
        self.close_overlay(resume=False)
        if self.big is None:
            self.open_big_picture(intro=False)
        if self.big is not None:
            self.big.go_home()
            if key == "appearance":
                self.big.dash.open_look()
            else:
                self.big.open_settings(key)
            self.big.bring_to_front()

    def overlay_minecraft(self):
        """Guida › Minecraft: le istanze, nella Libreria di qView."""
        self.close_overlay(resume=False)
        if self.big is None:
            self.open_big_picture(intro=False)
        if self.big is not None:
            self.big.go_home()
            self.big.dash.open_minecraft()
            self.big.bring_to_front()

    def overlay_music(self):
        """Guida › Musica › La mia musica: la scheda Musica di qView."""
        self.close_overlay(resume=False)
        if self.big is None:
            self.open_big_picture(intro=False)
        if self.big is not None:
            from bigpicture import TAB_KEYS
            self.big.go_home()
            self.big.dash.set_tab(TAB_KEYS.index("music"))
            self.big.bring_to_front()

    def overlay_friends(self, f=None):
        """Dal menu laterale: la scheda Amici di qView (o la pagina di un amico), che passa davanti.
        Un gioco in corso resta in pausa, come col menu principale."""
        if self.overlay is not None:
            self.overlay._front_timer.stop()
        if self.big is None:
            self.open_big_picture(intro=False)
        big = self.big
        if big is not None:
            big.go_home()
            big.open_social()
            if f is not None:
                big.open_friend(f)
            big.bring_to_front()
        QTimer.singleShot(120, lambda: self.close_overlay(resume=False))

    def overlay_launch(self, game):
        self.close_overlay(resume=False)
        QTimer.singleShot(150, lambda: self.launch(game))

    def close_overlay(self, resume: bool):
        ov, self.overlay = self.overlay, None
        if ov is not None:
            ov.dismiss()                              # esce scivolando e dissolvendosi
        if self.big is not None:
            QTimer.singleShot(0, self.big._update_ambient)
        if resume:
            sounds.play("back")
            self.resume_game()

    def overlay_main_menu(self):
        """Dall'overlay al menu principale di qView: il gioco resta in pausa.
        qView passa davanti PRIMA di chiudere l'overlay, così il primo piano resta sempre a Qube
        e non torna (nemmeno per un attimo) alla finestra del gioco in pausa."""
        if self.overlay is not None:
            self.overlay._front_timer.stop()     # qView passa davanti: il menu non deve riprendersi il primo piano
        if self.big is None:
            self.open_big_picture(intro=False)
            if self.big is not None:
                self.big.home_sound("home di qView dal menu laterale", force=True)
        else:
            self.big.go_home()
            self.big.bring_to_front()
        QTimer.singleShot(120, lambda: self.close_overlay(resume=False))

    def overlay_close_game(self):
        self.close_game()
        self.overlay_main_menu()

    def overlay_switch_game(self, game):
        self.close_game()
        self.overlay_main_menu()
        QTimer.singleShot(300, lambda: self.launch(game))

    def _big_closed(self):
        self.big = None
        if self._music is not None:
            self.settings.music_volume = self._music.volume
        self.show_main()

    # --- Minecraft: le istanze di Prism Launcher sono giochi della libreria
    def sync_minecraft(self):
        if not self.settings.minecraft_sync:
            return
        import minecraft

        def work():
            try:
                # istanze di Prism (nessuna se Prism non è installato) e client installati: senza un launcher
                # Minecraft sparisce dalla libreria
                games = minecraft.library_games()
            except Exception as e:
                log.warning("Minecraft: istanze di Prism non lette: %s", e)
                return
            self._mc_found.emit(games)
        threading.Thread(target=work, daemon=True).start()
        self._watch_minecraft()

    def _watch_minecraft(self):
        """Quando in Prism si crea o si cancella un'istanza, la libreria si aggiorna da sola."""
        import minecraft
        from PySide6.QtCore import QFileSystemWatcher
        d = minecraft.instances_dir() if minecraft.prism_exe() is not None else None
        if d is None or not d.is_dir():
            return
        if self._mc_watch is None:
            self._mc_watch = QFileSystemWatcher(self)
            self._mc_watch.directoryChanged.connect(lambda _p: self._mc_timer.start())
        if str(d) not in self._mc_watch.directories():
            for old in self._mc_watch.directories():
                self._mc_watch.removePath(old)
            self._mc_watch.addPath(str(d))

    def preload_music(self):
        """Analisi della libreria musicale in background (solo l'indice: niente lettore finché non serve)."""
        if self._music is not None and self._music.folder:
            return
        import musiclib
        folder = self.music_folder()
        if folder and Path(folder).is_dir():
            threading.Thread(target=musiclib.preload, args=(folder,), daemon=True).start()

    # --- dipendenze (Impostazioni › Sistema › Informazioni › Componenti)
    def check_deps(self):
        import deps

        def work():
            try:
                found = deps.check()
            except Exception as e:                       # il controllo non deve mai fermare Qube
                log.warning("Dipendenze: controllo non riuscito: %s", e)
                return
            self.deps_checked.emit(found)
        threading.Thread(target=work, daemon=True).start()

    def _deps_checked(self, found):
        import deps
        first = self.deps is None
        self.deps = found
        log.info("Dipendenze: %s", deps.summary(found))
        for d in found:
            if d.external:
                log.info("Componente %s: %s", d.name, d.detail)
        bad = deps.missing(found)
        key = ",".join(sorted(d.name for d in bad))
        if first and bad and key != self.settings.deps_notified:
            self.settings.deps_notified = key            # lo si dice una volta sola per ogni elenco
            self._save_settings()
            names = ", ".join(d.name for d in bad)
            QTimer.singleShot(4000, lambda: self._progress(
                f"Mancano alcune librerie ({names}): Impostazioni › Sistema › Informazioni › Componenti"))
        elif not bad and self.settings.deps_notified:
            self.settings.deps_notified = ""
            self._save_settings()

    def _progress(self, msg: str):
        if self.big is not None:
            self.big.toast(msg)
        elif self.main is not None:
            self.main.notify(msg, 8000)

    def _launched(self, game, folders: list):
        """Gioco avviato: ne segue i processi (sessione) e ne sposta le finestre sullo schermo di Qube."""
        if folders:
            from session import GameSession
            if self.session is not None and self.session.game.id != game.id:
                self.session.deleteLater()
            if self.session is None or self.session.game.id != game.id:
                hints = {}
                if game.platform == "minecraft":
                    import minecraft
                    hints = minecraft.session_hints(game)       # Minecraft è Java: si riconosce dalla riga di comando
                self.session = GameSession(game, folders, self, **hints)
                self.session.ended.connect(self._session_ended)
                self.session.changed.connect(self._session_changed)
                self._start_recorder(self.session)
                self._session_changed()
        if not self.settings.same_display or not folders:
            return
        self._game_primary()
        import winctl
        window = self.big if self.big is not None else self.main
        if window is None:
            return
        mover = winctl.GameWindowMover(folders, int(window.winId()), self)
        mover.stayed.connect(lambda: self._progress("Il gioco è a schermo intero sull'altro schermo: per giocare "
                                                    "su questo, sceglilo nelle opzioni video del gioco"))
        mover.start()

    def _start_recorder(self, session):
        """Registra FPS e utilizzo dei componenti per la scheda Prestazioni (e per il contatore FPS)."""
        if not (self.settings.perf_enabled or self.settings.fps_overlay):
            return
        import perf
        window = self.big or self.main
        refresh = window.screen().refreshRate() if window is not None else 0.0
        if self.recorder is not None:
            self.recorder.stop()
        self.recorder = perf.Recorder(session, refresh, self, save=self.settings.perf_enabled)
        self.recorder.finished.connect(self._perf_saved)
        self.recorder.updated.connect(self._perf_live)
        self._sync_fps()

    def _perf_saved(self, game_id: str):
        if self.recorder is not None and self.recorder.game.id == game_id and self.recorder._stop.is_set():
            self.recorder = None
        if self.big is not None:
            self.big.perf_changed()

    # --- contatore FPS sopra il gioco
    def set_fps_overlay(self, on: bool):
        self.update_settings(fps_overlay=bool(on))

    def _sync_fps(self):
        """Crea o chiude il contatore secondo impostazione e gioco in corso (la visibilità la decide lui)."""
        s = self.session
        want = self.settings.fps_overlay and s is not None and s.active
        if want and self.recorder is None:
            self._start_recorder(s)                   # serve la misurazione anche se la registrazione è spenta
            return                                    # _start_recorder richiama _sync_fps (con recorder pronto)
        if want and self.fps is None:
            try:
                from fpsoverlay import FpsCounter
                self.fps = FpsCounter(self)
                log.info("Contatore FPS: attivo")
            except Exception as e:
                log.error("Contatore FPS non disponibile: %s", e)
                self.fps = None
        elif not want and self.fps is not None:
            self.fps.close()
            self.fps.deleteLater()
            self.fps = None

    def _perf_live(self):
        if self.big is not None:
            self.big.perf_live()

    def _error(self, title: str, msg: str):
        import dialogs
        dialogs.message(title, msg, "error")          # dentro Qube, col controller (niente finestre del desktop)


class MainWindow(QMainWindow):
    scan_done = Signal(list, bool)

    def __init__(self, ctl: Controller):
        super().__init__()
        self.ctl = ctl
        self.store = ctl.store
        self.admin = launcher.is_admin()
        self.detail: DetailPanel | None = None
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowTitle("Qube")
        self.setWindowIcon(icons.app_icon())
        self.resize(1220, 780)
        self.setMinimumSize(940, 640)
        self.setAcceptDrops(True)

        self.section = "all"
        self.search_text = ""
        self.sort_mode = "name"
        self.visible: list[Game] = []

        self.grid = GameGrid()
        self.grid.selectionModel().currentChanged.connect(lambda *_: self._update_detail())
        self.grid.customContextMenuRequested.connect(
            lambda pos: (idx := self.grid.indexAt(pos)).isValid() and self._context_menu(
                idx.data(GAME_ROLE), self.grid.viewport().mapToGlobal(pos)))

        self.setCentralWidget(self._build_modern())
        self.statusBar().setSizeGripEnabled(False)

        self.store.changed.connect(self._store_changed)
        self.store.updated.connect(self._store_updated)
        self.store.import_done.connect(self._scan_finished)
        self._shortcuts()
        self.reload()
        self.grid.setFocus()

    # ------------------------------------------------------------------ layout Moderno

    def _build_modern(self) -> QWidget:
        w = QWidget()
        root = QHBoxLayout(w)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_sidebar())
        # contenuto: libreria, oppure le pagine che prima c'erano solo in qView (Prestazioni, Impostazioni)
        self.pages = QStackedWidget()
        library = QWidget()
        lib_lay = QHBoxLayout(library)
        lib_lay.setContentsMargins(0, 0, 0, 0)
        lib_lay.setSpacing(0)
        self.library_page = library
        self.perf_page = None
        self.settings_page = None
        self.pages.addWidget(library)
        root.addWidget(self.pages, 1)
        lib_lay.addWidget(self._build_modern_content(), 1)
        self.detail = DetailPanel()
        self.detail.play.connect(lambda: self.launch_now(self.detail.game))
        self.detail.close_game.connect(lambda: self.force_close(self.detail.game))
        self.detail.edit.connect(lambda: self.edit_game(self.detail.game))
        self.detail.open_folder.connect(lambda: self.open_folder(self.detail.game))
        self.detail.remove.connect(lambda: self.remove_game(self.detail.game))
        lib_lay.addWidget(self.detail)
        return w

    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(232)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(16, 20, 16, 16)
        lay.setSpacing(4)

        brand = QHBoxLayout()
        brand.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(icons.pixmap("cube", size=30))
        name = QLabel("Qube")
        name.setObjectName("Logo")
        brand.addWidget(logo)
        brand.addWidget(name)
        brand.addStretch(1)
        lay.addLayout(brand)
        lay.addSpacing(24)

        cap = QLabel("LIBRERIA")
        cap.setObjectName("Caption")
        cap.setContentsMargins(12, 0, 0, 4)
        lay.addWidget(cap)

        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.nav_buttons: dict[str, NavButton] = {}
        for key, (label, icon_name, _) in SECTIONS.items():
            b = NavButton(label, icon_name)
            b.clicked.connect(lambda _=False, k=key: self.set_section(k))
            self.nav.addButton(b)
            self.nav_buttons[key] = b
            lay.addWidget(b)
        self.nav_buttons["all"].setChecked(True)
        lay.addSpacing(18)
        cap2 = QLabel("STRUMENTI")
        cap2.setObjectName("Caption")
        cap2.setContentsMargins(12, 0, 0, 4)
        lay.addWidget(cap2)
        from desktopui import SectionButton
        self.tool_buttons: dict[str, NavButton] = {}
        for key, label, icon_name, tip in (
                ("perf", "Prestazioni", "bolt", "FPS, CPU, GPU e memoria dei giochi che hai avviato"),
                ("controller", "Controller", "gamepad", "Mappatura del controller, Steam Input, pulsante Guide"),
                ("minecraft", "Minecraft", "cube", "Pacchetti di Prism Launcher, mod di Modrinth e CurseForge, client"),
                ("settings", "Impostazioni", "gear", "Tutte le impostazioni (Ctrl+,)")):
            b = SectionButton(label, icon_name)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self.show_tool(k))
            self.nav.addButton(b)
            self.tool_buttons[key] = b
            lay.addWidget(b)
        lay.addStretch(1)

        self.add_btn = QPushButton("  Aggiungi gioco")
        self.add_btn.setObjectName("Primary")
        self.add_btn.setIcon(icons.icon("plus", theme.ACCENT_TEXT, 18))
        self.add_btn.setToolTip("Aggiungi un gioco (Ctrl+N) – puoi anche trascinare un programma nella finestra")
        self.add_btn.clicked.connect(lambda: self.add_game())
        lay.addWidget(self.add_btn)
        lay.addSpacing(4)

        self.scan_btn = QPushButton("  Importa giochi")
        self.scan_btn.setIcon(icons.icon("refresh", theme.TEXT, 18))
        self.scan_btn.setToolTip("Cerca i giochi installati da Steam, Epic Games, Riot Games, GOG, "
                                 "Ubisoft Connect ed EA app (F5)")
        self.scan_btn.clicked.connect(self.scan_steam)
        lay.addWidget(self.scan_btn)
        lay.addSpacing(4)

        bp_btn = QPushButton("  qView")
        bp_btn.setIcon(icons.icon("tv", theme.TEXT, 18))
        bp_btn.setToolTip("Modalità a schermo intero per TV e controller (F11, o tasto Home del controller)")
        bp_btn.clicked.connect(self.ctl.open_big_picture)
        bp_btn.setCursor(Qt.PointingHandCursor)
        lay.addWidget(bp_btn)
        lay.addSpacing(4)

        for b in (self.add_btn, self.scan_btn):
            b.setCursor(Qt.PointingHandCursor)
        lay.addSpacing(12)

        color = theme.SUCCESS if self.admin else theme.WARNING
        badge = QLabel(f'<span style="color:{color}">●</span>&nbsp; '
                       + ("Amministratore" if self.admin else "Utente standard"))
        badge.setObjectName("AdminBadge")
        badge.setToolTip(self._admin_tip())
        lay.addWidget(badge)
        return side

    def _build_modern_content(self) -> QWidget:
        content = QWidget()
        content.setObjectName("Content")
        lay = QVBoxLayout(content)
        lay.setContentsMargins(30, 24, 18, 0)
        lay.setSpacing(16)

        top = QHBoxLayout()
        top.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel()
        self.title.setObjectName("Title")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("Muted")
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        top.addLayout(titles)
        top.addStretch(1)

        self.search = self._make_search(280)
        top.addWidget(self.search, 0, Qt.AlignVCenter)

        self.sort = ComboBox()
        self.sort.addItem("Nome A–Z", "name")
        self.sort.addItem("Ultimo avvio", "recent")
        self.sort.setFixedWidth(150)
        self.sort.currentIndexChanged.connect(lambda _: self._apply_filter(sort_mode=self.sort.currentData()))
        top.addWidget(self.sort, 0, Qt.AlignVCenter)
        lay.addLayout(top)
        lay.addWidget(self._build_grid_stack(), 1)
        return content

    # ------------------------------------------------------------------ parti comuni

    def notify(self, msg: str, ms: int = 0):
        if msg:
            self.statusBar().showMessage(msg, ms)
        else:
            self.statusBar().clearMessage()

    def _admin_tip(self) -> str:
        return ("Il launcher e i giochi avviati hanno i permessi di amministratore" if self.admin
                else "Permessi di amministratore NON attivi: i giochi partono come utente normale")

    def _make_search(self, width: int) -> QLineEdit:
        s = QLineEdit()
        s.setObjectName("Search")
        s.setPlaceholderText("Cerca nella libreria…  (Ctrl+F)")
        s.setClearButtonEnabled(True)
        s.addAction(icons.icon("search", theme.MUTED, 18),
                    QLineEdit.LeadingPosition)
        s.setFixedWidth(width)
        s.textChanged.connect(lambda t: self._apply_filter(text=t))
        return s

    def _build_grid_stack(self) -> QStackedWidget:
        def action(text, icon_name, slot, primary=False):
            b = QPushButton("  " + text)
            if primary:
                b.setObjectName("Primary")
            b.setIcon(icons.icon(icon_name, theme.ACCENT_TEXT if primary else theme.TEXT, 18))
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(slot)
            return b

        self.empty = EmptyState(
            "La tua libreria è vuota",
            "Aggiungi un gioco, importa quelli installati (Steam, Epic Games, Riot Games, GOG, Ubisoft, EA)\n"
            "oppure trascina un programma in questa finestra.",
            [action("Aggiungi gioco", "plus", lambda: self.add_game(), True),
             action("Importa giochi", "refresh", self.scan_steam)])
        self.no_results = EmptyState("Nessun gioco trovato", "")
        self.grid_stack = QStackedWidget()
        for w in (self.grid, self.empty, self.no_results):
            self.grid_stack.addWidget(w)
        return self.grid_stack

    def _shortcuts(self):
        def bind(keys, parent, slot, context=Qt.WindowShortcut):
            sc = QShortcut(QKeySequence(keys), parent)
            sc.setContext(context)
            sc.activated.connect(slot)

        bind(QKeySequence.Find, self, lambda: (self.search.setFocus(), self.search.selectAll()))
        bind(QKeySequence.New, self, lambda: self.add_game())
        bind("F5", self, self.scan_steam)
        bind("Ctrl+E", self, lambda: self.edit_game(self._selected()))
        bind("Ctrl+,", self, self.open_settings)
        bind(QKeySequence.Delete, self.grid, lambda: self.remove_game(self._selected()), Qt.WidgetShortcut)
        bind("Escape", self.search, self.search.clear, Qt.WidgetShortcut)
        bind("F11", self, self.ctl.open_big_picture)

    # ------------------------------------------------------------------ stato

    def _store_changed(self, select_id: str):
        self.reload(select_id or None)

    def _store_updated(self, game: Game):
        self.grid.game_changed(game)
        self._update_detail()
        self.nav_buttons["recent"].set_count(sum(g.last_played > 0 for g in self.store.games))

    def reload(self, select_id: str | None = None):
        from widgets import ALWAYS_SHOWN
        for key, b in self.nav_buttons.items():
            n = sum(matches_section(g, key) for g in self.store.games)
            b.set_count(n)
            b.setVisible(key in ALWAYS_SHOWN or n > 0)      # Epic, Riot, GOG… solo se ci sono giochi
        if not self.nav_buttons[self.section].isVisible():
            self.section = "all"
            self.nav_buttons["all"].setChecked(True)
        self._refresh_view(select_id)

    def _apply_filter(self, section=None, text=None, sort_mode=None):
        if section is not None:
            self.section = section
        if text is not None:
            self.search_text = text
        if sort_mode is not None:
            self.sort_mode = sort_mode
        self._refresh_view()

    def set_section(self, key: str):
        if key != self.section or self.pages.currentWidget() is not self.library_page:
            sounds.play("tab")
        self.pages.setCurrentWidget(self.library_page)
        self.nav_buttons[key].setChecked(True)
        self.sort.setEnabled(key != "recent")
        self._apply_filter(section=key)

    def _refresh_view(self, select_id: str | None = None):
        if select_id is None and (g := self._selected()):
            select_id = g.id
        section = self.section
        self.visible = filter_games(self.store.games, section, self.search_text, self.sort_mode)
        n = len(self.visible)
        self.title.setText(SECTIONS[section][0])
        self.subtitle.setText(f"{n} {'gioco' if n == 1 else 'giochi'}")

        if self.detail:
            self.detail.setVisible(bool(self.store.games))
        if not self.store.games:
            self.grid_stack.setCurrentWidget(self.empty)
        elif n == 0:
            if self.search_text.strip():
                msg = f"Nessun risultato per «{self.search_text.strip()}»."
            elif section == "recent":
                msg = "Non hai ancora avviato nessun gioco da Qube."
            else:
                msg = "Non ci sono giochi in questa sezione."
            self.no_results.text.setText(msg)
            self.grid_stack.setCurrentWidget(self.no_results)
        else:
            self.grid_stack.setCurrentWidget(self.grid)

        self.grid.set_games(self.visible, select_id)
        self._update_detail()

    def _selected(self) -> Game | None:
        return self.grid.current_game()

    def _update_detail(self):
        if self.detail:
            g = self._selected()
            self.detail.set_game(g, running=g is not None and self.ctl.game_running(g))

    def session_changed(self):
        """Gioco avviato / chiuso: aggiorna il pannello (Gioca ↔ Riprendi, Chiudi gioco)."""
        self._update_detail()

    # ------------------------------------------------------------------ avvio

    def launch_now(self, game: Game | None):
        """Nella finestra normale i giochi partono subito dal pannello laterale (la pagina di conferma
        c'è solo in qView). Se è già in corso un altro gioco avviato da Qube, chiede se chiuderlo."""
        if game is None:
            return
        if self.ctl.game_running(game):
            self.ctl.resume_game()
            return
        other = self.ctl.other_game_running(game)
        if other is not None:
            import dialogs
            if dialogs.ask("Gioco in corso", f"«{other.name}» è ancora aperto. Chiuderlo per avviare «{game.name}»? "
                           "I progressi non salvati andranno persi.", ["Chiudi e gioca", "Annulla"],
                           default=1, cancel=1, kind="warning", parent=self) != 0:
                return
        if self.ctl.launch(game):
            sounds.play("launch")
            self.notify(f"Avvio di «{game.name}»…", 5000)

    def ask_steam_account(self, game: Game, choices: list, cur, picked):
        """Con quale account Steam giocare: un pulsante per account e «Ricorda la scelta»."""
        import steamaccounts
        own = {a.steamid64 for a in steamaccounts.owners(game.steam_appid, choices)}
        import dialogs
        labels, names = [], []
        for a in choices:
            label = a.persona or a.account
            extra = [x for x, on in (("attivo", cur is not None and cur.steamid64 == a.steamid64),
                                     ("ha il gioco", a.steamid64 in own)) if on]
            labels.append(label + (f"  ({', '.join(extra)})" if extra else ""))
            names.append(a.account)
        i = dialogs.ask("Account Steam", f"«{game.name}» si può avviare con più account Steam. Con quale vuoi giocare?",
                        labels + ["Annulla"], default=0, cancel=len(labels), parent=self)
        if 0 <= i < len(names):
            remember = dialogs.ask("Ricordare la scelta?", f"Usare sempre questo account per «{game.name}»?",
                                   ["Sì, ricorda", "Solo questa volta"], default=1, cancel=1, parent=self) == 0
            picked(names[i], remember)

    def force_close(self, game: Game | None):
        """Chiusura forzata del gioco in corso (con conferma)."""
        if game is None or not self.ctl.game_running(game):
            return
        import dialogs
        if dialogs.ask("Chiudi gioco", f"Chiudere subito «{game.name}»? I progressi non salvati andranno persi.",
                       ["Chiudi gioco", "Annulla"], default=1, cancel=1, kind="warning", parent=self) == 0:
            self.ctl.close_game()
            self.notify(f"«{game.name}» chiuso", 4000)

    # ------------------------------------------------------------------ azioni

    def add_game(self, exe: str = ""):
        dlg = GameDialog(self, exe=exe)
        if dlg.exec():
            game = dlg.game()
            self.store.add(game)
            self.notify(f"«{game.name}» aggiunto alla libreria", 4000)

    def edit_game(self, game: Game | None):
        if game is None:
            return
        dlg = GameDialog(self, game=game)
        if dlg.exec():
            self.store.update(dlg.game())

    def remove_game(self, game: Game | None):
        if game is None:
            return
        import dialogs
        if dialogs.ask("Rimuovi gioco", f"Rimuovere «{game.name}» dalla libreria? I file del gioco non verranno toccati.",
                       ["Rimuovi", "Annulla"], default=1, cancel=1, kind="warning", parent=self) != 0:
            return
        visible = [g.id for g in self.visible]
        pos = visible.index(game.id) if game.id in visible else -1
        nxt = visible[pos + 1] if 0 <= pos < len(visible) - 1 else (visible[pos - 1] if pos > 0 else "")
        self.store.remove(game, nxt)
        self.notify(f"«{game.name}» rimosso", 4000)

    def open_folder(self, game: Game | None):
        from widgets import game_folder
        folder = game_folder(game)
        if folder is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def open_settings(self, section: str = ""):
        self.show_tool("settings", section)

    def show_tool(self, key: str, section: str = ""):
        """Prestazioni, Controller, Impostazioni: nella finestra, senza aprire qView."""
        import desktopui
        sounds.play("tab")
        self.tool_buttons[key].setChecked(True)
        if key == "perf":
            if self.perf_page is None:
                self.perf_page = desktopui.DesktopPerf(self.ctl, lambda s: self.show_tool("settings", s))
                self.pages.addWidget(self.perf_page)
            self.pages.setCurrentWidget(self.perf_page)        # subito: niente dissolvenze tra le pagine
            return
        if self.settings_page is None:
            self.settings_page = desktopui.DesktopSettings(self.ctl)
            self.pages.addWidget(self.settings_page)
        sec = section or {"controller": "mapping", "minecraft": "minecraft"}.get(key, "")
        self.pages.setCurrentWidget(self.settings_page)
        if sec:
            self.settings_page.open(sec)
        elif not self.settings_page.view.pages:
            self.settings_page.open("games")
        tool = {"controller": "controller", "mapping": "controller", "minecraft": "minecraft"}.get(sec, "settings")
        self.tool_buttons[tool].setChecked(True)

    def toast(self, msg: str):
        """Messaggi delle pagine di qView (impostazioni) mostrate nella finestra desktop."""
        self.notify(msg, 6000)

    def page_state(self) -> tuple:
        if self.settings_page is not None and self.pages.currentWidget() is self.settings_page:
            return ("settings", self.settings_page.current_section())
        if self.perf_page is not None and self.pages.currentWidget() is self.perf_page:
            return ("perf", "")
        return ("library", self.section)

    def restore_page_state(self, state: tuple):
        kind, value = state
        if kind == "settings":
            self.show_tool("settings", value)
        elif kind == "perf":
            self.show_tool("perf")
        elif value in self.nav_buttons:
            self.set_section(value)

    def scan_steam(self):
        """Importa i giochi installati da tutti i negozi (Steam, Epic, Riot, GOG, Ubisoft, EA)."""
        if not self.store.import_installed():
            return
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("  Ricerca in corso…")
        self.notify("Ricerca dei giochi installati…")

    def _scan_finished(self, summary: dict):
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("  Importa giochi")

    def _context_menu(self, game: Game, global_pos):
        menu = QMenu(self)
        ic = (lambda name, color=None: icons.icon(name, color or theme.TEXT, 16))
        running = self.ctl.game_running(game)
        menu.addAction(ic("play"), "Riprendi" if running else "Gioca", lambda: self.launch_now(game))
        if running:
            menu.addAction(ic("close", theme.DANGER), "Forza chiusura", lambda: self.force_close(game))
        menu.addSeparator()
        menu.addAction(ic("edit"), "Modifica…", lambda: self.edit_game(game))
        a = menu.addAction(ic("folder"), "Apri cartella", lambda: self.open_folder(game))
        from widgets import game_folder
        a.setEnabled(game_folder(game) is not None)
        menu.addSeparator()
        menu.addAction(ic("trash", theme.DANGER), "Rimuovi", lambda: self.remove_game(game))
        menu.exec(global_pos)

    # ------------------------------------------------------------------ drag & drop

    @staticmethod
    def _dropped_files(event) -> list[str]:
        md = event.mimeData()
        if not md.hasUrls():
            return []
        return [u.toLocalFile() for u in md.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(LAUNCH_EXT)]

    def dragEnterEvent(self, e):
        if self._dropped_files(e):
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = self._dropped_files(e)
        if len(files) == 1:
            QTimer.singleShot(0, lambda: self.add_game(str(Path(files[0]))))
        elif files:
            self.store.add(*[Game(name=Path(f).stem, exe=str(Path(f))) for f in files])
            self.notify(f"{len(files)} giochi aggiunti", 4000)


def setup_gpu(enabled: bool) -> None:
    """Accelerazione hardware: le finestre vengono presentate dalla GPU (QRhi) a ogni refresh dello
    schermo (vsync), invece di essere copiate dalla CPU. Animazioni fluide e senza tearing.
    Va chiamata prima di creare QApplication. QUBE_NO_GPU=1 la disattiva in caso di problemi coi driver."""
    if not enabled or os.environ.get("QUBE_NO_GPU") == "1":
        return
    import procs                              # solo per Qube: i programmi avviati non le ricevono
    procs.set_env("QT_WIDGETS_RHI", "1")
    fmt = QSurfaceFormat.defaultFormat()
    fmt.setSwapInterval(1)                    # sincronizzazione verticale
    QSurfaceFormat.setDefaultFormat(fmt)
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)


def install_crash_log() -> None:
    """Errori e crash finiscono nel registro: eccezioni Python in qube.log, crash nativi in crash.log
    (con lo stack Python di tutti i thread), così si può capire cosa è successo."""
    import faulthandler
    from library import data_dir

    def hook(exc_type, exc, tb):
        import traceback
        log.error("Errore non gestito:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
    sys.excepthook = hook

    def thread_hook(args):                       # eccezioni nei thread secondari (CD, prestazioni, rete…)
        if args.exc_type is SystemExit:
            return
        import traceback
        name = args.thread.name if args.thread is not None else "?"
        log.error("Errore non gestito nel thread %s:\n%s", name,
                  "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))
    threading.excepthook = thread_hook
    try:
        global _CRASH_FILE
        _CRASH_FILE = open(data_dir() / "crash.log", "a", encoding="utf-8")
        _CRASH_FILE.write(f"\n--- Qube {APP_RELEASE} ({APP_VERSION}) ---\n")
        _CRASH_FILE.flush()
        faulthandler.enable(_CRASH_FILE, all_threads=True)
    except OSError:
        pass


def install_hang_watch(app) -> None:
    """Se l'interfaccia resta bloccata per 20 secondi, lo stack di tutti i thread finisce in crash.log
    (serve a capire i blocchi che sembrano crash). Non chiude Qube: è solo un registro."""
    import stalls
    from library import data_dir
    if _CRASH_FILE is None:
        return
    # con qView in primo piano anche gli scatti brevi (mezzo secondo): dove si fermava finisce in blocchi.log
    stalls.open_file(data_dir(), APP_VERSION)

    def beat():
        try:
            ms = stalls.beat(_CRASH_FILE)
        except Exception:                        # noqa: BLE001
            ms = 2000
        t = getattr(app, "_hang_timer", None)
        if t is not None and t.interval() != ms:
            t.setInterval(ms)
    app._hang_timer = QTimer(app, interval=2000, timeout=beat)
    app._hang_timer.start()
    beat()
    app.aboutToQuit.connect(arm_exit_watch)       # da qui in poi sorveglia la chiusura (vedi sotto)


EXIT_TIMEOUT = 15


def arm_exit_watch() -> None:
    """Sorveglianza della chiusura: se Qube non si è chiuso entro EXIT_TIMEOUT secondi (finestre che non
    si chiudono, thread bloccati in rete o sul CD, librerie native), lo stack di tutti i thread va in
    crash.log e il processo termina, invece di restare una finestra bloccata che sembra un crash."""
    import faulthandler
    app = QApplication.instance()
    t = getattr(app, "_hang_timer", None)
    if t is not None:
        t.stop()                                  # il controllo dei blocchi non deve riarmare il suo timer
    if _CRASH_FILE is None or getattr(arm_exit_watch, "armed", False):
        return
    arm_exit_watch.armed = True
    try:
        faulthandler.dump_traceback_later(EXIT_TIMEOUT, repeat=False, file=_CRASH_FILE, exit=True)
    except Exception:
        pass


_RESTART = None            # argomenti con cui riaprire Qube appena chiuso (ripristino di fabbrica)
_FACTORY_RESET = False


def restart_command(extra: list) -> list:
    """Riga di comando per riaprire Qube: Python con main.py."""
    return [sys.executable, str(Path(__file__).resolve()), *extra]


def _wait_previous() -> None:
    """--wait-pid N (riavvio): aspetta che la copia di Qube che si sta chiudendo sia finita davvero, così le due
    non si contendono il controller e i file."""
    if "--wait-pid" not in sys.argv:
        return
    i = sys.argv.index("--wait-pid")
    try:
        pid = int(sys.argv[i + 1])
        del sys.argv[i:i + 2]
    except (IndexError, ValueError):
        del sys.argv[i:i + 1]
        return
    import linuxsys
    end = time.monotonic() + 20
    while linuxsys.alive(pid) and time.monotonic() < end:
        time.sleep(0.1)


def hard_exit(code: int) -> None:
    """Fine del processo dopo la pulizia di Qube. Si salta la chiusura normale dell'interprete: aspetterebbe
    i thread ancora al lavoro (download, letture dal CD…) e distruggerebbe gli oggetti Qt e SDL da thread
    diversi, che a volte blocca o fa crashare Qube proprio mentre si chiude."""
    import atexit
    import logging
    try:
        atexit._run_exitfuncs()
    except Exception:
        pass
    if _FACTORY_RESET:
        try:
            settings_mod.delete_files()
            log.info("Impostazioni di fabbrica: settings.json cancellato, ora si svuota la cartella dei dati")
        except Exception as e:
            log.warning("Impostazioni di fabbrica: %s", e)
    if _RESTART is not None:
        try:
            import subprocess
            cmd = restart_command([*_RESTART, "--wait-pid", str(os.getpid())])
            subprocess.Popen(cmd, cwd=str(Path(cmd[1]).parent), start_new_session=True)
            log.info("Riavvio di Qube: %s", " ".join(cmd))
        except Exception as e:
            log.warning("Riavvio di Qube non riuscito: %s", e)
    try:
        log.info("Qube chiuso (codice %s)", code)
        logging.shutdown()
    except Exception:
        pass
    try:
        if _CRASH_FILE is not None:
            _CRASH_FILE.flush()
        sys.stdout and sys.stdout.flush()
        sys.stderr and sys.stderr.flush()
    except Exception:
        pass
    if _FACTORY_RESET:
        _wipe_data_dir()          # il registro è già chiuso; la copia riavviata aspetta che questa sia finita
    os._exit(code)


def _wipe_data_dir() -> None:
    """Ripristino di fabbrica: svuota del tutto ~/.local/share/qube (libreria, copertine, musica, temi, registri…).
    Si salta solo Qube stesso, se fosse installato lì dentro. Un file bloccato da un altro programma resta."""
    import shutil
    global _CRASH_FILE
    try:
        if _CRASH_FILE is not None:
            _CRASH_FILE.close()
            _CRASH_FILE = None
    except Exception:
        pass
    from library import data_dir
    base = data_dir()
    if not base.is_dir() or base.parent == base:
        return
    own = {Path(sys.executable).resolve(), Path(__file__).resolve()}

    def holds_qube(p: Path) -> bool:
        return any(o == p or p in o.parents for o in own)

    for p in list(base.iterdir()):
        try:
            p = p.resolve() if not p.is_symlink() else p
            if holds_qube(p):
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink()
        except OSError:
            pass


_CRASH_FILE = None


def main():
    if "--tv-browser" in sys.argv:          # browser della TV: processo separato, da utente normale
        import tvbrowser
        sys.exit(tvbrowser.main(sys.argv))
    try:
        _main()
    except SystemExit:
        raise
    except BaseException:
        import traceback
        text = traceback.format_exc()
        try:
            log.error("Avvio non riuscito:\n%s", text)
        except Exception:
            pass
        _startup_failed(text)
        sys.exit(1)


def _main():
    _wait_previous()          # riavvio (ripristino di fabbrica): la copia vecchia deve essersi chiusa
    install_crash_log()
    import procs
    procs.install()          # ambiente pulito per i programmi avviati; i programmi di supporto si chiudono con Qube
    # il lettore (FFmpeg) segue http_proxy: la lettura locale dei dischi (127.0.0.1) non deve mai passarci
    for var in ("no_proxy", "NO_PROXY"):
        cur = os.environ.get(var, "")
        if "127.0.0.1" not in cur:
            os.environ[var] = ",".join(x for x in (cur, "127.0.0.1", "localhost") if x)
    import log
    import linuxsys
    log.info("Qube %s (%s) avviato (sessione %s)", APP_RELEASE, APP_VERSION,
             "gamescope" if linuxsys.in_gamescope() else os.environ.get("XDG_SESSION_TYPE", "?"))
    try:
        import PySide6
        log.info("Python %s, PySide6 %s", sys.version.split()[0], PySide6.__version__)
    except Exception:
        pass
    try:                      # file temporanei rimasti da salvataggi interrotti
        import safefile
        from library import data_dir
        for stem in ("settings", "library"):
            safefile.cleanup(data_dir(), stem)
    except Exception:
        pass
    import time as _time
    t_start = _time.perf_counter()
    setup_gpu(settings_mod.load().gpu)
    app = QApplication(sys.argv)
    app.setDesktopFileName("qube")
    app.setApplicationName("Qube")
    app.setApplicationVersion(APP_VERSION)
    app.setProperty("qube_release", APP_RELEASE)
    app.setWindowIcon(icons.app_icon())
    install_hang_watch(app)
    t_qt = _time.perf_counter()
    ctl = Controller(app)
    app.aboutToQuit.connect(ctl.shutdown)
    import stalls
    stalls.watching = lambda: ctl.big is not None and ctl.big.isVisible() and ctl.big.isActiveWindow()
    import firstrun
    import notify
    _boot = time.monotonic()
    # niente notifiche nei primi 10 secondi né durante la configurazione iniziale (scartate, non rimandate)
    notify.MUTED = lambda: time.monotonic() - _boot < 10 or firstrun.needed(ctl.settings)
    if "--first-run" in sys.argv:
        ctl.settings.setup_done = False      # la prima configurazione si rifà alla prossima apertura di qView
    ctl.installer = "--installer" in sys.argv     # ISO live di Qube OS: qView si apre con l'installer
    if ctl.installer:
        ctl.settings.setup_done = False
    ctl.start()
    log.info("Avvio: pronto in %.2f s (Qt %.2f s, Qube %.2f s)", _time.perf_counter() - t_start, t_qt - t_start,
             _time.perf_counter() - t_qt)
    QTimer.singleShot(2500, ctl.check_deps)          # librerie e componenti, in background
    QTimer.singleShot(12000, ctl.check_new_systems)  # Qube OS: un altro sistema sul PC (menu d'avvio)
    QTimer.singleShot(6000, ctl.preload_music)       # la libreria musicale pronta prima di aprire Musica
    QTimer.singleShot(9000, ctl.store.fetch_art)     # immagini dei giochi Epic, GOG… che non le hanno ancora
    QTimer.singleShot(4000, ctl.sync_minecraft)      # istanze di Prism Launcher nella libreria
    code = app.exec()
    hard_exit(code)


if __name__ == "__main__":
    main()
