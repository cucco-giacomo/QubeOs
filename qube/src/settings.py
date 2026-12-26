"""Impostazioni dell'utente (JSON in ~/.local/share/qube/settings.json)."""
import json
from dataclasses import asdict, dataclass, field, fields

from library import data_dir

SETTINGS_FILE = data_dir() / "settings.json"


@dataclass
class Settings:
    accent: str = ""                   # colore principale ("" = quello dello stile)
    boot_menu: str = "auto"            # menu d'avvio di Qube OS: auto (solo con altri sistemi) · always · never
    look_version: int = 2              # 2.19: colore e fondo seguono lo stile se non scelti apposta
    # aspetto (Impostazioni › Aspetto): "" = come vuole lo stile
    ui_style: str = "console"          # console · editoriale · retro · minimal · metro
    ui_palette: str = ""               # nero · grafite · notte · chiaro · argento ("" = come lo stile)
    ui_font: str = ""                  # sistema · outfit · varela · orbitron (+ quelli dello Store)
    ui_shape: str = ""                 # netti · smussati · arrotondati
    ui_selection: str = ""             # bordo · solleva · barra · riempimento
    ui_motion: str = "morbide"         # morbide · rapide · stile
    bg_mode: str = "gioco"             # gioco: sui giochi la loro immagine · stile: sempre lo sfondo scelto
    bg_animation: str = ""             # sfondo scelto ("" = quello dello stile; altri dallo Store)
    profile_name: str = ""             # nome del giocatore (prima configurazione, Impostazioni › Profilo)
    setup_done: bool = False           # configurazione iniziale fatta (al primo avvio di Qube)
    profile_picture: str = "steam"     # immagine del giocatore nella guida: steam · qube · percorso di un file
    icon_pack: str = ""                # pacchetto di icone (icons.PACKS); "" = quello dello stile
    art_scan: bool = True              # copertine online per i giochi che non le hanno (chiede prima)
    store_installed: list = field(default_factory=list)   # chiavi degli elementi installati dallo Store
    dialog_style: str = ""             # finestre di dialogo: "" come lo stile · moderne · nxe
    dashboard_layout: str = ""         # "" come lo stile · schede (griglia a riquadri) · canali (NXE)
    nxe_channels: list = field(default_factory=list)   # vista NXE: canali in ordine ([] = tutti)
    nxe_card_size: str = "medie"       # vista NXE: piccole · medie · grandi
    guide_style: str = ""              # menu del tasto Guide: "" come lo stile · laterale · xbox (guida Xbox 360)
    ui_sound_pack: str = ""            # pacchetto di suoni dell'interfaccia ("" = quelli di Qube)
    store_url: str = ""                # catalogo dello Store aggiuntivo (un tuo server)
    bg_tint: bool = False              # lo sfondo animato prende la tonalità del colore principale
    language: str = ""                 # lingua dell'interfaccia: "" = quella del sistema, "it", "en"
    home_social_added: bool = False
    home_social_moved: bool = False    # 2.17: gli amici sono una scheda, il riquadro è stato tolto dalla Home
    disc_slot: str = "w:music"
    iptv_source: str = ""              # lista IPTV (M3U): indirizzo web o file
    iptv_player: str = "qube"          # "qube" (VLC dentro qView) o "kodi"
    retroarch_import: bool = True      # giochi delle playlist di RetroArch nella libreria         # Home: il disco inserito prende il posto di questo riquadro
    home_density: str = "normal"       # Home: compact / normal / airy    # il riquadro Amici è già stato aggiunto (una volta) alle Home personalizzate
    gpu: bool = True                   # accelerazione hardware (presentazione via GPU con vsync)
    same_display: bool = True          # i giochi si aprono sullo schermo dove si trova Qube
    game_primary: bool = True          # mentre giochi lo schermo di Qube diventa il principale
    restore_primary: str = ""          # schermo principale da rimettere a fine gioco (anche dopo un crash)
    confirm_launch: bool = True        # mostra la pagina del gioco prima di avviarlo
    start_big_picture: bool = False    # apre Qube direttamente in Big Picture
    ui_sounds: bool = True             # suoni dell'interfaccia
    ambient_dashboard: bool = True     # sottofondo in loop sulla dashboard di qView
    ambient_store: bool = True         # sottofondo in loop nello Store
    audio_debug: bool = False          # pannello in sovraimpressione: quali suoni suonano e perché
    ui_volume: float = 0.6
    boot_animation: bool = True        # schermata di benvenuto (7 s) quando si apre qView
    controller_exclusive: bool = True  # Steam non prende gli input del controller
    gamebar_prev: int = -1             # valore originale di Game Bar (-1 = non modificato)
    steam_prev: dict = field(default_factory=dict)   # valori originali di Steam (config.vdf)
    steam_input_prev: dict = field(default_factory=dict)  # "account/appid" -> Steam Input per gioco originale
    home_button: bool = True           # il tasto Home del controller porta Big Picture in primo piano
    music_folder: str = ""             # cartella del lettore musicale ("" = Musica dell'utente)
    music_volume: float = 0.7
    launch_screen: bool = True         # qView: all'avvio di un gioco restano solo sfondo e logo, col caricamento
    suspend_on_guide: bool = True      # il tasto Guide mette in pausa il gioco e apre l'overlay
    hide_game_popups: bool = True      # gli avvisi dei giochi con il solo «OK» si chiudono da soli
    controller_type: str = "xbox"     # xbox · playstation · nintendo · generico (simboli dei tasti in Qube)
    swap_ab: bool = False              # in Qube A e B invertiti (conferma col tasto a destra)
    swap_xy: bool = False              # in Qube X e Y invertiti
    swap_ui: bool = False              # con i tasti invertiti anche i suggerimenti a schermo mostrano il tasto premuto
    known_pads: list = field(default_factory=list)   # controller già configurati (GUID SDL): un controller nuovo ripropone la configurazione
    mapping_enabled: bool = False      # mapping integrato: controller virtuale Xbox 360 (ViGEmBus)
    mapping_hide: bool = True          # (non usato su Qube OS: nessun controller virtuale)
    mapping_deadzone: float = 0.12     # zona morta delle levette
    mapping_profiles: dict = field(default_factory=dict)  # guid SDL -> {name, enabled, map}
    mapping_hidden: list = field(default_factory=list)    # dispositivi nascosti da Qube (da ripristinare)
    weather_enabled: bool = True       # indicatore del meteo in alto a destra in qView
    weather_city: str = ""             # città del meteo ("" = posizione dall'IP, solo se weather_ip è attivo)
    weather_ip: bool = False           # consenso: posizione approssimativa dall'IP (ipapi.co / ipwho.is)
    weather_fahrenheit: bool = False
    music_rip_format: str = "flac"     # importazione dei CD: flac | mp3 (320 kbps) | wav
    music_notify: bool = True          # notifica in alto a destra quando parte un brano
    music_sort: str = "artist"         # album: artist | title | year | added
    music_cover_size: str = "medium"   # copertine degli album: small | medium | large
    music_density: str = "normal"      # spazio tra le copertine: compact | normal | airy
    disc_notify: bool = True           # notifica quando viene inserito un CD o un DVD
    qview_display: str = ""            # schermo di qView ("\\.\DISPLAY2"); "" = quello della finestra principale
    audio_output: str = ""             # uscita audio scelta (id del dispositivo); "" = predefinita del sistema
    disc_takeover: bool = True         # CD e DVD li riproduce Qube quando si inseriscono
    autoplay_prev: dict = field(default_factory=dict)   # (non usato su Qube OS)
    cd_verify: bool = True             # (vecchia opzione, ora cd_mode)
    cd_mode: str = "vlc"               # CD: "vlc" (VLC integrato), "verified" (più letture a maggioranza),
                                       # "direct" (una lettura, niente correzioni)
    cd_speed: int = 1                  # velocità dell'unità durante l'ascolto dei CD: 1, 2, 4 (0 = massima)
    video_folder: str = ""             # video della scheda TV ("" = cartella Video)
    tv_hidden_apps: list = field(default_factory=list)   # app del catalogo nascoste dalla scheda TV
    tv_custom_apps: list = field(default_factory=list)   # app aggiunte: {"key", "name", "url", "color"}
    tv_installed_apps: list = field(default_factory=list)   # app della TV installate dallo Store (nessuna di serie)
    perf_enabled: bool = True          # registra FPS e utilizzo dei componenti dei giochi avviati da Qube
    fps_overlay: bool = False          # contatore FPS sopra il gioco (barra del tasto Guide o Impostazioni)
    fps_corner: str = "tl"             # angolo del contatore: tl, tr, bl, br
    home_layout: list | None = None    # Home personalizzata: [{"ref", "size"}] (None = predefinita)
    deps_notified: str = ""            # librerie mancanti già segnalate (per non ripeterlo a ogni avvio)
    prism_path: str = ""               # Prism Launcher scelto a mano ("" = trovato da solo)
    steam_webapi_key: str = ""         # chiave personale della Steam Web API (amici e stato nella tessera Social)
    steamgriddb_key: str = ""          # chiave API personale di SteamGridDB per copertine, sfondi e loghi
    curseforge_key: str = ""           # chiave API di CurseForge (gratuita) per cercare anche lì mod e modpack
    minecraft_sync: bool = True        # le istanze di Prism compaiono da sole nella libreria
    steam_input_skip: dict = field(default_factory=dict)   # localconfig.vdf non modificabili: {percorso: mtime}
    installer_done: bool = False       # lingua e controller scelti nell'installer: la prima configurazione li salta
    install_stamp: str = ""            # scelte dell'installer (install.ini) già applicate: data dell'installazione


def load() -> Settings:
    s = _load()
    try:
        _apply_installer(s)
    except Exception:
        pass
    return s


INSTALL_FILE = "/var/lib/qube/install-user.json"
# scelte dell'installer di Qube OS che valgono anche per Qube: la prima configurazione riprende da lì
INSTALL_KEYS = ("language", "controller_type", "swap_ab", "swap_xy", "swap_ui", "profile_name", "boot_menu",
                "mapping_profiles")


def _apply_installer(s: Settings) -> None:
    """Scelte fatte nell'installer di Qube OS (lingua, controller, nome…), copiate per l'utente dal primo
    avvio (qube-firstboot): si applicano una volta per installazione; dopo valgono quelle delle Impostazioni."""
    from pathlib import Path
    f = Path.home() / ".config" / "qube" / "install.json"
    if not f.is_file():
        return
    try:
        q = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    stamp = str(q.get("stamp", ""))
    if not stamp or stamp == s.install_stamp:
        return
    s.install_stamp = stamp
    known = {f.name for f in fields(Settings)}
    for k in INSTALL_KEYS:
        if k in q and k in known:
            setattr(s, k, q[k])
    s.installer_done = True
    save(s)


def _load() -> Settings:
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return Settings()
    if not isinstance(raw, dict):
        return Settings()
    known = {f.name for f in fields(Settings)}
    if raw.get("look_version", 1) < 2:
        # fino alla 2.18 il colore viola di Qube e il fondo nero erano scritti anche se mai scelti:
        # ora seguono lo stile (Metro verde e argento, Editoriale rosso su carta…)
        if raw.get("accent", "").lower() == "#6d7cff":
            raw["accent"] = ""
        if raw.get("ui_palette") == "nero":
            raw["ui_palette"] = ""
        if raw.get("bg_mode") == "animato":
            raw["bg_mode"] = "gioco"
        if raw.get("bg_animation") == "aurora":
            raw["bg_animation"] = ""
        raw["look_version"] = 2
    if raw.get("ui_sound_pack") == "personale":      # 2.27.8: niente più suoni personali da Qube (si fa un pacchetto)
        raw["ui_sound_pack"] = ""
    if "setup_done" not in raw and str(raw.get("profile_name") or "").strip():
        raw["setup_done"] = True                     # 2.28.8: chi ha già scelto il nome non rifà la configurazione
    return Settings(**{k: v for k, v in raw.items() if k in known})


_blocked = False


def block_saves() -> None:
    """Ripristino di fabbrica in corso: nessun salvataggio deve più rimettere le impostazioni vecchie."""
    global _blocked
    _blocked = True


def delete_files() -> None:
    """Cancella le impostazioni (e i loro file temporanei): al prossimo avvio tutto torna come di fabbrica."""
    block_saves()
    for p in [SETTINGS_FILE, *SETTINGS_FILE.parent.glob("settings.*.tmp"), SETTINGS_FILE.with_suffix(".tmp")]:
        try:
            p.unlink()
        except FileNotFoundError:
            pass


def save(s: Settings) -> None:
    """Salva le impostazioni. Si può chiamare da più thread insieme: i salvataggi si mettono in fila, e un file
    tenuto aperto da altri per un attimo (antivirus, un'altra copia di Qube) non fa fallire il salvataggio."""
    if _blocked:
        return
    import safefile
    for attempt in range(3):
        try:
            text = json.dumps(asdict(s), indent=2)
            break
        except RuntimeError:                 # un altro thread sta cambiando una lista o un dizionario proprio ora
            if attempt == 2:
                raise OSError("impostazioni in modifica, salvataggio rimandato")
    safefile.write_text(SETTINGS_FILE, text)
