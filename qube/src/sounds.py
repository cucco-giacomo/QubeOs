"""Suoni dell'interfaccia (assets/packs/qube, in MP3: lo spostamento e alcuni altri generati da tools/make_sounds.py,
indietro, conferma, scheda e avvio forniti come file).

Uso: sounds.play("move"). Si attivano e regolano dalle impostazioni; se QtMultimedia
non è disponibile tutto funziona in silenzio.
"""
import collections
import sys
import random
import time

from PySide6.QtCore import QUrl

import icons

# move: navigazione · enter: entrata in un menu · tab: cambio di scheda · launch: avvio di un gioco o tema applicato
# guide: apertura della guida · blade: cambio di lama nella guida · boot: benvenuto di qView
# home: comparsa della dashboard (dopo il benvenuto e tornando a qView da un gioco o da un'app)
NAMES = ("move", "back", "tab", "toggle", "launch", "error", "enter", "guide", "blade", "edge", "blocked",
         "boot", "home")
# quelli che i pacchetti sintetizzati dello Store ridisegnano (gli altri restano quelli di Qube)
SYNTH_NAMES = ("move", "back", "tab", "toggle", "launch", "error", "edge", "blocked")
AMBIENT = ("amb_dash", "amb_store")   # sottofondi in loop (dashboard, Store)
# volume relativo di ogni suono (lo spostamento è frequente: più discreto)
# (indietro, conferma, scheda e avvio sono file forniti, più bassi di quelli generati: volume più alto)
LEVELS = {"move": 0.42, "back": 0.95, "tab": 1.0, "toggle": 0.7, "launch": 0.9, "error": 0.8,
          "enter": 0.75, "guide": 0.8, "blade": 0.55,
          "edge": 0.55, "blocked": 0.55, "boot": 0.9, "home": 0.75}
AMBIENT_LEVEL = 0.35
# a cosa serve ogni suono (per la modalità di debug audio)
DESC = {"move": "navigazione", "back": "indietro", "tab": "cambio di scheda",
        "toggle": "interruttore", "launch": "avvio di un gioco / tema applicato", "error": "errore",
        "edge": "fine del menu (prima/ultima voce, bordo)", "blocked": "riquadro con cui non si può interagire",
        "enter": "conferma ed entrata (A su una voce, in un menu)",
        "guide": "apertura della guida", "blade": "cambio di lama",
        "boot": "avvio (schermata di benvenuto)", "home": "comparsa della dashboard (anche tornando da giochi e app)",
        "amb_dash": "sottofondo della dashboard", "amb_store": "sottofondo dello Store"}

# --------------------------------------------------------------------------- debug audio
events: collections.deque = collections.deque(maxlen=16)   # (ora, suono, chi lo ha chiesto, esito)
_amb_why = ""


def _caller() -> str:
    """Chi ha chiesto il suono: la prima funzione fuori da questo file (modulo.funzione:riga)."""
    try:
        f = sys._getframe(2)
        while f is not None and f.f_code.co_filename == __file__:
            f = f.f_back
        if f is None:
            return "?"
        mod = f.f_globals.get("__name__", "?")
        fn = f.f_code.co_name
        if fn == "<lambda>":
            fn = "lambda"
        return f"{mod}.{fn}:{f.f_lineno}"
    except Exception:                                        # noqa: BLE001
        return "?"


def _log(name: str, why: str, outcome: str) -> None:
    events.append((time.monotonic(), name, why, outcome))


def debug_state() -> dict:
    """Quello che sta suonando adesso, per il pannello di debug audio."""
    voices = []
    try:
        import mixer
        names = mixer.get().active() if mixer._mixer is not None else []
    except ImportError:
        names = []
    for name in dict.fromkeys(names):
        voices.append((name, names.count(name)))
    amb_on = _amb is not None and _amb.isPlaying()
    muted = False
    if muted_by is not None:
        try:
            muted = bool(muted_by())
        except Exception:                                    # noqa: BLE001
            pass
    return {"enabled": _enabled, "volume": _volume, "pack": _pack or "Qube", "muted_by_music": muted,
            "ambient": _amb_name, "ambient_playing": amb_on, "ambient_why": _amb_why, "voices": voices,
            "events": list(events)}

_effects: dict = {}
_loaded = False                 # già provato a leggere i suoni del pacchetto (anche se non ce n'erano)
_warned: list = []
_last_variant: dict = {}
_enabled = True
_volume = 0.6
_last: dict[str, float] = {}
_pack = ""                      # pacchetto di suoni dello Store ("" = quelli di Qube)
muted_by = None                 # funzione: True quando i suoni vanno zittiti (es. musica in riproduzione)


def configure(enabled: bool, volume: float) -> None:
    global _enabled, _volume
    _enabled = bool(enabled)
    _volume = max(0.0, min(1.0, float(volume)))
    if _amb is not None:
        _amb.setVolume(ambient_volume(_amb_name))
    if not _enabled:
        ambient(None)


def reload() -> None:
    """Rilegge i file dei suoni (es. dopo aver installato un pacchetto)."""
    global _loaded
    _loaded = False
    _effects.clear()
    _last_variant.clear()
    _pack_cache.clear()


_pack_cache: dict = {}


def _dir_pack():
    """Il pacchetto a cartella scelto (con i volumi e i sottofondi del Developer Kit), letto una volta sola."""
    if _pack and not _pack.startswith("dir:"):
        return None                     # pacchetti sintetizzati dello Store: niente volumi
    if _pack not in _pack_cache:
        _pack_cache.clear()
        import packs
        _pack_cache[_pack] = packs.by_key(_pack) if _pack else packs.builtin()   # "" = quello di serie
    return _pack_cache[_pack]


def pack_volume(name: str) -> float:
    """Volume del suono o del sottofondo scelto nel pacchetto (1 = quello di serie)."""
    pk = _dir_pack()
    return pk.volume(name) if pk is not None else 1.0


def music_enabled(name: str) -> bool:
    pk = _dir_pack()
    return pk.music_enabled(name) if pk is not None else True


def ambient_volume(name: str | None) -> float:
    return _volume * AMBIENT_LEVEL * (pack_volume(name) if name else 1.0)


def set_pack(pack: str) -> None:
    """Pacchetto di suoni scelto nello Store: i suoni si ricaricano al prossimo uso."""
    global _pack, _loaded
    if pack != _pack:
        _pack = pack
        _loaded = False
        try:
            import mixer
            if mixer._mixer is not None:
                mixer.get().stop_all()  # i suoni del pacchetto vecchio non devono continuare
        except ImportError:
            pass
        _effects.clear()
        _pack_cache.clear()
        want = _amb_name
        ambient(None)
        ambient(want)




def _load():
    """Decodifica una volta tutti i suoni del pacchetto in memoria (li suona il mixer, vedi mixer.py)."""
    global _loaded
    if _effects or _loaded:
        return
    try:
        import mixer
    except ImportError:
        return
    # una volta sola anche se non si trova niente: prima, senza suoni (l'exe che li cercava nel posto
    # sbagliato), ogni spostamento li ricercava tutti sul disco e lo scorrimento scattava
    _loaded = True
    for name in NAMES:
        datas = [d for d in (mixer.load(p) for p in sound_paths(name)) if d is not None]
        if datas:
            _effects[name] = datas
    if not _effects and not _warned:
        _warned.append(True)
        import log
        import packs
        log.warning("Suoni: nessun file trovato (pacchetto %s, quello di serie in %s, presente=%s)",
                    _pack or "di serie", packs.builtin_dir(), packs.builtin_dir().is_dir())


def preload() -> None:
    """Carica i suoni in anticipo (il caricamento è asincrono: così il primo suono non va perso)."""
    if _enabled:
        _load()


def play(name: str, why: str = "") -> None:
    why = why or _caller()
    if not _enabled:
        _log(name, why, "suoni spenti")
        return
    if muted_by is not None:
        try:
            if muted_by():
                _log(name, why, "zittito: c'è musica")
                return          # c'è musica: i suoni dell'interfaccia non la coprono
        except Exception:
            pass
    _load()
    effs = _effects.get(name)
    if not effs:
        _log(name, why, "file mancante")
        return
    now = time.monotonic()
    if now - _last.get(name, 0) < 0.035:      # niente raffiche (es. tasto tenuto premuto)
        _log(name, why, "saltato: raffica")
        return
    _last[name] = now
    i = 0
    if len(effs) > 1:                         # varianti: una a caso, mai la stessa due volte di fila
        i = random.choice([k for k in range(len(effs)) if k != _last_variant.get(name)])
        _last_variant[name] = i
    import mixer
    mixer.get().play(effs[i], _volume * LEVELS.get(name, 0.7) * pack_volume(name), name)   # voce nuova: parte dal primo campione
    _log(name, why, "suona" if len(effs) == 1 else f"suona (variante {i + 1} di {len(effs)})")


# --------------------------------------------------------------------------- sottofondi
_amb = None
_amb_name = None
_amb_loading = None             # sottofondo che un thread sta ancora decodificando
_fading: list = []


def sound_paths(name: str) -> list:
    """Il suono e le sue varianti, dallo stesso pacchetto di sound_path()."""
    import packs
    main = sound_path(name)
    if main is None:
        return []
    return packs.variants(main, name)


def sound_path(name: str):
    """File di un suono dell'interfaccia: dal pacchetto scelto (cartella strutturata o uno di quelli
    sintetizzati dello Store), altrimenti quello del pacchetto di serie di Qube."""
    import packs
    path = None
    if _pack.startswith("dir:"):
        pk = packs.by_key(_pack)
        path = pk.sound(name) if pk is not None else None
    elif _pack:
        import qstore
        folder = qstore.ensure_sound_pack(_pack)
        import audiofile
        path = audiofile.find(folder, name) if folder is not None else None
    return path or packs.builtin().sound(name)


def music_path(name: str):
    """File di un sottofondo (con i suoi punti di loop accanto, in loop.json)."""
    import packs
    path = None
    if _pack.startswith("dir:"):
        pk = packs.by_key(_pack)
        path = pk.music(name) if pk is not None else None
    return path or packs.builtin().music(name)


def _file(name: str):
    return music_path(name) if name in AMBIENT else sound_path(name)


AMB_FADE_IN = 1500        # il sottofondo entra piano (ms)…
AMB_FADE_OUT = 900        # …ed esce piano


def ambient(name: str | None, why: str = "") -> None:
    """Sottofondo in loop: "amb_dash" (dashboard), "amb_store" (Store) o None (silenzio). Cambia solo se serve.
    why: il motivo (per il debug audio)."""
    global _amb, _amb_name, _amb_why, _amb_loading
    if why:
        _amb_why = why
    if name is not None and name in AMBIENT and not music_enabled(name):
        _amb_why = f"silenzio: {name} è spento nel pacchetto (Developer Kit)"
        name = None
    if name is not None and (not _enabled or name not in AMBIENT):
        name = None
    if name == _amb_name and (name is None or _amb is not None or _amb_loading == name):
        return                      # già in corso (anche mentre il file si sta ancora caricando)
    _log(name or (_amb_name or "sottofondo"), _amb_why or _caller(), "sottofondo avviato" if name else "sottofondo fermato")
    if _amb is not None:
        _fading[:] = [f for f in _fading if f.isPlaying()]
        _fading.append(_amb)        # resta vivo finché la sfumatura non è finita
        _amb.stop(AMB_FADE_OUT)
        _amb = None
    _amb_name = name
    if name is None:
        return
    path = music_path(name)
    if path is None:
        return
    try:
        import audiofile
        import workers
    except ImportError:
        return
    if audiofile.pcm_ready(path) or not workers.ready():
        _start_ambient(name, path)
        return
    # prima volta: il file (minuti di musica) lo decodifica un thread. Prima lo faceva l'interfaccia, che si
    # fermava per qualche decimo di secondo tornando alla dashboard o entrando e uscendo dallo Store
    _amb_loading = name

    def ready(_res, name=name, path=path):
        global _amb_loading
        if _amb_loading == name:
            _amb_loading = None
        if _amb_name == name and _amb is None:
            _start_ambient(name, path)

    workers.run(lambda: _decode_ambient(path), done=ready, fail=lambda e: ready(None))


def _decode_ambient(path) -> None:
    """Nel thread: campioni e punti di loop in memoria (soundfile e numpy lasciano libero il lock di Python)."""
    import audiofile
    import packs
    audiofile.pcm16(path)
    packs.read_loop(path)


def _start_ambient(name: str, path) -> None:
    global _amb
    try:
        import looper
        import packs
    except ImportError:
        return
    lp = packs.read_loop(path)                 # intro una volta, poi da loop_start a loop_end, senza giunture
    pl = looper.LoopPlayer()
    pl.setVolume(ambient_volume(name))
    if not pl.play(path, lp.start_frame, lp.end_frame, tail_end=lp.tail_end_frame, fade_in_ms=AMB_FADE_IN):   # con la coda sovrapposta
        return
    _amb = pl


def prewarm() -> None:
    """Decodifica in anticipo i sottofondi (durante il benvenuto), così partono subito e senza scatti."""
    if not _enabled:
        return
    try:
        import audiofile
        import workers
    except ImportError:
        return
    if not workers.ready():
        return
    for name in AMBIENT:
        path = music_path(name) if music_enabled(name) else None
        if path is not None and not audiofile.pcm_ready(path):
            workers.run(lambda path=path: _decode_ambient(path))
