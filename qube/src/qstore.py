"""Store di qView: temi completi, caratteri, sfondi e pacchetti di suoni.

- Temi: combinazioni pronte di stile, fondo, colore, carattere, forme, selezione e sfondo.
- Caratteri: alcuni inclusi in Qube, altri si scaricano da Google Fonts (licenza OFL) in
  ~/.local/share/qube/store/fonts e restano disponibili anche senza rete.
- Sfondi: quelli disegnati da skin.py, più "copertina del gioco".
- Suoni: pacchetti generati da Qube stesso (nessun file da scaricare) in ~/.local/share/qube/store/sounds/<pacchetto>.

Il catalogo è qui sotto; con `store_url` nelle impostazioni si può aggiungere un catalogo JSON remoto
(stessa forma di FONTS_REMOTE) per altri caratteri.
"""
from __future__ import annotations

import json
import math
import random
import struct
import wave
from dataclasses import dataclass, field
from pathlib import Path

import log
import skin
import theme

CATEGORIES = [("themes", "Temi completi", "palette"), ("fonts", "Caratteri", "font"),
              ("backgrounds", "Sfondi", "monitor"), ("sounds", "Suoni", "volume"), ("icons", "Icone", "image")]
# solo nello Store (non in Impostazioni › Aspetto): le app della TV e i giochi
STORE_CATEGORIES = [("games", "Negozi ed emulatori", "gamepad"), ("apps", "Applicazioni", "tv")]
_RESET = dict(ui_palette="", accent="", ui_font="", ui_shape="", ui_selection="", bg_animation="",
              bg_mode="gioco", bg_tint=False, icon_pack="", ui_sound_pack="")   # icone dello stile, suoni di Qube


@dataclass
class Item:
    key: str
    category: str
    name: str
    desc: str
    settings: dict = field(default_factory=dict)   # cosa cambia quando lo si applica
    url: str = ""                                    # caratteri da scaricare: indirizzi dei file (separati da spazio)
    files: str = ""                                  # nomi dei file salvati
    body: str | None = None                          # caratteri solo per i titoli: il carattere dei testi
    preview: dict = field(default_factory=dict)      # tema: aspetto da mostrare nell'anteprima


# --------------------------------------------------------------------------- temi
def _theme(key, name, desc, style, **over):
    s = {**_RESET, "ui_style": style, **over}
    st = theme.STYLES[style]
    pv = {"style": style, "palette": s["ui_palette"] or st["palette"], "accent": s["accent"] or st["accent"],
          "backdrop": s["bg_animation"] or st["backdrop"], "font": s["ui_font"] or st["font"]}
    return Item(key, "themes", name, desc, s, preview=pv)


THEMES = [
    _theme("t:xbox", "Riquadri", "Argento, verde e nastri di luce", "metro"),
    _theme("t:nxe", "Canali", "Lucido a due toni, carattere tondo, pavimento riflettente", "nxe"),
    _theme("t:console", "Console", "Vetro scuro, angoli morbidi, si solleva", "console"),
    _theme("t:rivista", "Rivista", "Carta, titoli con grazie, didascalie piene", "editoriale"),
    _theme("t:neon", "Neon 1985", "Cromature, righe di scansione e griglia", "retro"),
    _theme("t:terminale", "Terminale", "Monospaziato, linee sottili, niente ombre", "minimal"),
    _theme("t:aurora", "Aurora boreale", "Blu notte con luci verdi in cielo", "console",
           ui_palette="notte", accent="#38d9a9", bg_animation="aurora", bg_mode="stile"),
    _theme("t:tramonto", "Tramonto", "Grafite calda e cielo arancione", "console",
           ui_palette="grafite", accent="#ff7a59", bg_animation="tramonto", bg_mode="stile", ui_font="varela"),
    _theme("t:oceano", "Oceano", "Riquadri scuri con onde blu", "metro",
           ui_palette="nero", accent="#2aa8ff", bg_animation="onde"),
    _theme("t:carbonio", "Carbonio", "Minimal su nero con oro", "minimal",
           ui_palette="nero", accent="#f2c14e", ui_selection="bordo"),
]

# --------------------------------------------------------------------------- caratteri
_GF = "https://raw.githubusercontent.com/google/fonts/main/ofl/"
FONTS_REMOTE = [
    # chiave, nome, file (relativi a google/fonts/ofl), solo titoli (carattere dei testi) o None
    ("rajdhani", "Rajdhani", "rajdhani/Rajdhani-SemiBold.ttf rajdhani/Rajdhani-Bold.ttf", "outfit"),
    ("sora", "Sora", "sora/Sora%5Bwght%5D.ttf", None),
    ("montserrat", "Montserrat", "montserrat/Montserrat%5Bwght%5D.ttf", None),
    ("playfair", "Playfair Display", "playfairdisplay/PlayfairDisplay%5Bwght%5D.ttf", "outfit"),
    ("chakra", "Chakra Petch", "chakrapetch/ChakraPetch-SemiBold.ttf", "outfit"),
    ("nunito", "Nunito", "nunito/Nunito%5Bwght%5D.ttf", None),
    ("spacegrotesk", "Space Grotesk", "spacegrotesk/SpaceGrotesk%5Bwght%5D.ttf", None),
]
FONT_DESC = {"sistema": "Il carattere del sistema (Inter)", "outfit": "Geometrico e pulito (Console)",
             "varela": "Tondo e amichevole", "orbitron": "Fantascienza, solo per i titoli",
             "dmserif": "Con grazie, da rivista (solo titoli)", "mono": "Monospaziato da terminale",
             "rajdhani": "Squadrato, da cruscotto (solo titoli)", "sora": "Moderno e largo",
             "montserrat": "Classico geometrico", "playfair": "Elegante con grazie (solo titoli)",
             "chakra": "Tecnico ad angoli tagliati (solo titoli)", "nunito": "Morbido e leggibile",
             "spacegrotesk": "Grottesco con carattere"}


def _local_name(rel: str) -> str:
    return rel.split("/")[-1].replace("%5B", "[").replace("%5D", "]")


def fonts_dir() -> Path:
    import library
    return library.data_dir() / "store" / "fonts"


def _font_items() -> list[Item]:
    items = [Item("f:" + k, "fonts", v[0], FONT_DESC.get(k, ""), {"ui_font": k}) for k, v in theme.FONTS.items()
             if k not in {r[0] for r in FONTS_REMOTE}]
    for k, name, files, body in FONTS_REMOTE + _remote_catalog():
        rels = files.split()
        items.append(Item("f:" + k, "fonts", name, FONT_DESC.get(k, "Da Google Fonts"), {"ui_font": k},
                          url=" ".join(_GF + r if not r.startswith("http") else r for r in rels),
                          files=" ".join(_local_name(r) for r in rels), body=body))
    return items


def font_installed(item: Item) -> bool:
    """Scaricato davvero (le anteprime non contano)."""
    if not item.url:
        return True
    return all((fonts_dir() / f).is_file() for f in item.files.split())


def register_installed() -> None:
    """All'avvio: i caratteri già scaricati diventano scelte normali in Impostazioni › Aspetto."""
    for it in _font_items():
        if it.url and font_installed(it):
            theme.register_font(it.settings["ui_font"], it.name, it.files, it.body)


def preview_dir() -> Path:
    """Caratteri scaricati solo per l'anteprima nello Store (non ancora scelti)."""
    return fonts_dir() / "anteprime"


def _fetch(item: Item, dest: Path) -> None:
    import shutil
    import urllib.request
    dest.mkdir(parents=True, exist_ok=True)
    for url, name in zip(item.url.split(), item.files.split()):
        cached = preview_dir() / name
        if dest != preview_dir() and cached.is_file():
            shutil.copyfile(cached, dest / name)          # già scaricato per l'anteprima: niente rete
            continue
        with urllib.request.urlopen(url, timeout=30) as r:
            data = r.read()
        if len(data) < 1000 or data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            raise ValueError("il file scaricato non è un carattere")
        tmp = dest / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest / name)


def download_font(item: Item, done) -> None:
    """Scarica i file del carattere in un thread; done(ok, messaggio) viene chiamata nel thread dell'interfaccia."""
    def fail(e):
        log.warning("Store: download di %s non riuscito: %s", item.name, e)
        done(False, str(e))

    import workers
    workers.run(lambda: _fetch(item, fonts_dir()), lambda _r: done(True, ""), fail)


_preview_fams: dict = {}
_preview_pending: set = set()


def preview_family(item: Item, on_ready=None) -> str:
    """Famiglia del carattere da usare nell'anteprima. Se non c'è ancora la scarica in background
    (solo il primo file, in una cartella a parte) e chiama on_ready quando è pronta; intanto "" ."""
    if item.key in _preview_fams:
        return _preview_fams[item.key]
    first = item.files.split()[0]
    path = next((d / first for d in (fonts_dir(), preview_dir()) if (d / first).is_file()), None)
    if path is not None:
        from PySide6.QtGui import QFontDatabase
        fid = QFontDatabase.addApplicationFont(str(path))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        _preview_fams[item.key] = fams[0] if fams else ""
        return _preview_fams[item.key]
    if item.key not in _preview_pending:
        _preview_pending.add(item.key)
        one = Item(item.key, item.category, item.name, item.desc, url=item.url.split()[0], files=first)

        def ok(_r):
            _preview_pending.discard(item.key)
            if on_ready is not None:
                on_ready()

        def fail(e):
            log.warning("Store: anteprima di %s non scaricata: %s", item.name, e)   # resta l'icona

        import workers
        workers.run(lambda: _fetch(one, preview_dir()), ok, fail)
    return ""


def _remote_catalog() -> list:
    """Catalogo aggiuntivo (impostazione store_url): {"fonts": [[chiave, nome, "url ...", corpo|null], ...]}."""
    path = fonts_dir().parent / "catalog.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [tuple(x) for x in data.get("fonts", []) if len(x) == 4]
    except (OSError, ValueError, TypeError):
        return []


# --------------------------------------------------------------------------- sfondi
BG_NAMES = {"luce": "Luce soffusa", "carta": "Carta", "griglia": "Griglia al neon", "punti": "Puntinato",
            "nastri": "Nastri di luce", "nxe": "Canali", "aurora": "Aurora", "onde": "Onde", "tramonto": "Tramonto"}


def _bg_items() -> list[Item]:
    items = [Item("b:", "backgrounds", "Come lo stile", "Lo sfondo pensato per lo stile scelto",
                  {"bg_animation": ""}),
             Item("b:gioco", "backgrounds", "Copertina del gioco", "Sui giochi la loro immagine, altrove lo sfondo",
                  {"bg_mode": "gioco"}),
             Item("b:sempre", "backgrounds", "Sempre lo sfondo", "Anche sui giochi resta lo sfondo scelto",
                  {"bg_mode": "stile"})]
    for k in skin.BACKDROPS:
        items.append(Item("b:" + k, "backgrounds", BG_NAMES.get(k, k.capitalize()),
                          "Sfondo disegnato da Qube", {"bg_animation": k}))
    items.append(Item("b:tinta", "backgrounds", "Tinta del colore principale",
                      "Lo sfondo prende la tonalità del colore scelto", {"bg_tint": None}))
    return items


# --------------------------------------------------------------------------- suoni
SOUND_PACKS = [("", "Qube", "I suoni originali di Qube"),
               ("blade", "Lame", "Clic morbidi e fruscii, come le vecchie dashboard"),
               ("arcade", "Arcade", "Onde quadre a 8 bit"),
               ("cristallo", "Cristallo", "Campanelli limpidi e lunghi"),
               ("legno", "Legno", "Colpi secchi e caldi, discreti"),
               ("nxe", "Xbox 360 NXE (ispirato)", "Bolle d'aria morbide e fruscii, nello spirito della dashboard del 2008")]
# i suoni tuoi: un pacchetto fatto con il Qube Developer Kit, nella cartella «pacchetti» (vedi packs.py)
SYNTH_PACKS = ("blade", "arcade", "cristallo", "legno", "nxe")


def sounds_dir(pack: str) -> Path:
    import library
    return library.data_dir() / "store" / "sounds" / pack


def _sound_items() -> list[Item]:
    import packs
    own = [Item("s:" + pk.key, "sounds", pk.name, pk.meta.get("description") or "Pacchetto nella cartella «pacchetti»",
                {"ui_sound_pack": pk.key}) for pk in packs.discover() if pk.has_sounds()]
    return [Item("s:" + k, "sounds", n, d, {"ui_sound_pack": k}) for k, n, d in SOUND_PACKS] + own


RATE = 44100


def _env(t, attack, decay):
    return min(1.0, t / attack) * math.exp(-t / decay) if attack > 0 else math.exp(-t / decay)


def _tone(kind: str, f: float, t: float) -> float:
    ph = (f * t) % 1.0
    if kind == "square":
        return 1.0 if ph < 0.5 else -1.0
    if kind == "tri":
        return 4 * abs(ph - 0.5) - 1
    return math.sin(2 * math.pi * f * t)


def _synth(pack: str, name: str) -> list[float]:
    """Genera un suono del pacchetto: note (frequenza, inizio, durata) con timbro e inviluppo propri."""
    rnd = random.Random(f"{pack}:{name}")
    if pack == "nxe":
        return _synth_nxe(name, rnd)
    timbre = {"blade": "sine", "arcade": "square", "cristallo": "sine", "legno": "tri"}[pack]
    decay = {"blade": 0.05, "arcade": 0.06, "cristallo": 0.35, "legno": 0.03}[pack]
    base = {"blade": 880, "arcade": 660, "cristallo": 1320, "legno": 440}[pack]
    notes = {
        "move": [(1.0, 0, 0.05)],
        "enter": [(1.0, 0, 0.08), (1.5, 0.06, 0.12)],          # conferma (prima «select»)
        "back": [(1.2, 0, 0.08), (0.8, 0.06, 0.12)],
        "tab": [(1.0, 0, 0.06), (1.25, 0.04, 0.08)],
        "toggle": [(1.33, 0, 0.05)],
        "launch": [(1.0, 0, 0.12), (1.25, 0.09, 0.12), (1.5, 0.18, 0.14), (2.0, 0.27, 0.35)],
        "error": [(0.5, 0, 0.12), (0.47, 0.13, 0.2)],
        "edge": [(0.33, 0, 0.04)],                              # fine del menu: un colpo solo, basso e corto
        "blocked": [(0.6, 0, 0.03), (0.6, 0.075, 0.03)],        # riquadro bloccato: due colpetti uguali
    }[name]
    length = 0.5 if pack == "cristallo" or name == "launch" else 0.28
    out = [0.0] * int(RATE * length)
    for mul, start, dur in notes:
        f = base * mul * (0.5 if name == "move" and pack == "legno" else 1)
        d = decay * (1.6 if name in ("launch", "enter") else 1) * (dur / 0.08 if pack == "cristallo" else 1)
        s0 = int(start * RATE)
        for i in range(int(min(len(out) - s0, RATE * (dur + d * 4)))):
            t = i / RATE
            v = _tone(timbre, f, t) * _env(t, 0.002, d)
            if pack == "cristallo":
                v += 0.35 * math.sin(2 * math.pi * f * 2.76 * t) * _env(t, 0.001, d * 0.5)
            elif pack == "blade":
                v += 0.25 * math.sin(2 * math.pi * f * 2 * t) * _env(t, 0.001, d * 0.4)
            out[s0 + i] += v * (0.25 if timbre == "square" else 0.45)
    if name == "tab":
        lp = 0.0
        n = int(RATE * 0.16)
        for i in range(n):                                  # rumore filtrato che sale e scende
            x = i / n
            a = 0.02 + 0.25 * math.sin(math.pi * x) ** 2
            lp += (rnd.uniform(-1, 1) - lp) * (0.05 + 0.25 * x)
            out[i] += lp * a * 0.4
    peak = max(1e-6, max(abs(v) for v in out))
    k = min(1.0, 0.8 / peak)
    fade = int(RATE * 0.01)
    for i in range(fade):
        out[-1 - i] *= i / fade
    return [v * k for v in out]


def _synth_nxe(name: str, rnd) -> list[float]:
    """Pacchetto ispirato alla NXE (sintetizzato, nessun file originale): «bolle» morbide di seno con la
    nota che scivola un poco, un filo d'aria filtrata sotto, e fruscii larghi per schede e apertura."""
    def bubble(out, start, f0, f1, dur, amp):
        s0 = int(start * RATE)
        n = int(dur * RATE)
        ph = 0.0
        for i in range(min(n, len(out) - s0)):
            t = i / RATE
            x = i / n
            f = f0 + (f1 - f0) * (1 - (1 - x) ** 2)          # la nota scivola, prima veloce poi piano
            ph += f / RATE
            env = min(1.0, t / 0.004) * (1 - x) ** 2.2
            out[s0 + i] += amp * env * (math.sin(2 * math.pi * ph) + 0.18 * math.sin(4 * math.pi * ph))

    def air(out, start, dur, amp, rise=True):
        s0 = int(start * RATE)
        n = int(dur * RATE)
        lp = bp = 0.0
        for i in range(min(n, len(out) - s0)):
            x = i / n
            a = math.sin(math.pi * (x if rise else 1 - x * 0.5)) ** 2
            lp += (rnd.uniform(-1, 1) - lp) * (0.08 + 0.3 * x)
            bp += (lp - bp) * 0.35
            out[s0 + i] += (lp - bp) * a * amp

    length = {"launch": 0.9, "tab": 0.35, "error": 0.4}.get(name, 0.25)
    out = [0.0] * int(RATE * length)
    if name == "move":
        bubble(out, 0, 1250, 1500, 0.07, 0.5)
    elif name == "enter":
        bubble(out, 0, 900, 1350, 0.09, 0.55)
        bubble(out, 0.055, 1350, 1800, 0.12, 0.45)
    elif name == "back":
        bubble(out, 0, 1300, 900, 0.1, 0.55)
        bubble(out, 0.06, 900, 650, 0.13, 0.4)
    elif name == "tab":
        air(out, 0, 0.3, 1.4)
        bubble(out, 0.02, 700, 1050, 0.12, 0.3)
    elif name == "toggle":
        bubble(out, 0, 1500, 1700, 0.06, 0.5)
    elif name == "launch":
        air(out, 0, 0.75, 1.2)
        for j, f in enumerate((660, 880, 1100, 1320)):
            bubble(out, 0.08 + j * 0.09, f, f * 1.15, 0.28, 0.32)
    elif name == "error":
        bubble(out, 0, 420, 380, 0.14, 0.6)
        bubble(out, 0.15, 400, 340, 0.2, 0.55)
    elif name == "edge":                                    # fine del menu: bolla bassa che cade
        bubble(out, 0, 520, 380, 0.06, 0.5)
    elif name == "blocked":                                 # riquadro bloccato: due bolle uguali e corte
        bubble(out, 0, 760, 700, 0.045, 0.45)
        bubble(out, 0.075, 760, 700, 0.045, 0.45)
    peak = max(1e-6, max(abs(v) for v in out))
    k = min(1.0, 0.8 / peak)
    fade = int(RATE * 0.01)
    for i in range(fade):
        out[-1 - i] *= i / fade
    return [v * k for v in out]


def ensure_sound_pack(pack: str) -> Path | None:
    """Crea (una volta) i file del pacchetto sintetizzato; None per i suoni originali."""
    if not pack or pack not in {k for k, _, _ in SOUND_PACKS}:
        return None
    folder = sounds_dir(pack)
    import sounds
    if all((folder / f"{n}.wav").is_file() for n in sounds.SYNTH_NAMES):
        return folder
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for n in sounds.SYNTH_NAMES:
            data = _synth(pack, n)
            with wave.open(str(folder / f"{n}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(RATE)
                w.writeframes(b"".join(struct.pack("<h", int(max(-1, min(1, v)) * 32000)) for v in data))
    except OSError as e:
        log.warning("Store: pacchetto di suoni %s non creato: %s", pack, e)
        return None
    return folder


# --------------------------------------------------------------------------- icone
ICON_DESC = {"linee": "Le icone di Qube, tratto medio", "sottili": "Tratto fine ed elegante",
             "marcate": "Tratto spesso, si leggono da lontano", "squadrate": "Angoli vivi, aria da terminale",
             "bollini": "Ogni icona dentro un bollino pieno, come i pulsanti della 360"}


def _icon_items() -> list[Item]:
    import icons
    return [Item("i:", "icons", "Come lo stile", "Le icone pensate per lo stile scelto", {"icon_pack": ""})] + \
        [Item("i:" + k, "icons", n, ICON_DESC.get(k, ""), {"icon_pack": k}) for k, n in icons.PACKS.items()] + \
        [Item("i:" + pk.key, "icons", pk.name, pk.meta.get("description") or "Icone dalla cartella «pacchetti»",
              {"icon_pack": pk.key}) for pk in __import__("packs").discover() if pk.has_icons()]


# --------------------------------------------------------------------------- applicazioni e giochi
# Nessuna app è preinstallata. Le app della TV (siti ufficiali) si «installano» dallo Store e compaiono nella
# scheda TV; negozi di giochi, emulatori, Kodi, VLC e Chrome sono app di Flathub (flatapps.py).
# Logo e screenshot non sono inclusi (marchi altrui): li scarica appsart.py la prima volta, da Wikipedia.
APP_DESC = {
    "youtube": "Video, musica e dirette",
    "netflix": "Film e serie TV (con Chrome per i video protetti)",
    "prime": "Film, serie e sport di Amazon (con Chrome)",
    "disney": "Disney, Pixar, Marvel, Star Wars e National Geographic",
    "dazn": "Sport in diretta e on demand (con Chrome)",
    "raiplay": "Canali Rai in diretta e programmi on demand",
    "mediaset": "Canali Mediaset, film e serie",
    "twitch": "Dirette di giochi e creatori",
}


def _flat_items(category: str) -> list[Item]:
    import flatapps
    return [Item("a:" + a.key, category, a.name, a.desc, {"color": a.color, "flatpak": a.key, "login": a.login})
            for a in flatapps.CATALOG if a.category == category]


def _app_items() -> list[Item]:
    import tvapps
    out = [Item("a:" + a.key, "apps", a.name, APP_DESC.get(a.key, "App per la TV"), {"color": a.color})
           for a in tvapps.CATALOG]
    return out + _flat_items("apps")


def _game_items() -> list[Item]:
    """Negozi di giochi ed emulatori: i loro giochi compaiono nella libreria di Qube."""
    return _flat_items("games")


def app_installed(key: str, s) -> bool:
    import flatapps
    if key in flatapps.BY_KEY:
        return flatapps.installed(key)
    return key in (s.tv_installed_apps or [])


# --------------------------------------------------------------------------- catalogo
def items(category: str) -> list[Item]:
    return {"themes": lambda: THEMES, "fonts": _font_items, "backgrounds": _bg_items,
            "sounds": _sound_items, "icons": _icon_items, "apps": _app_items,
            "games": _game_items}.get(category, lambda: [])()


def store_items(category: str, s) -> list[Item]:
    """Lo Store mostra prima quello da scaricare, poi (in fondo) quello già installato."""
    its = items(category)
    return [it for it in its if not installed(it, s)] + [it for it in its if installed(it, s)]


# già presenti in Qube: tutto il resto si installa dallo Store e poi si sceglie in Impostazioni › Aspetto
BUILTIN = {"t:xbox", "t:nxe", "t:console", "t:rivista", "t:neon", "t:terminale",
           "b:", "b:gioco", "b:sempre", "b:tinta", "b:luce", "b:carta", "b:griglia", "b:punti", "b:nastri", "b:nxe",
           "s:", "i:", "i:linee"}


def installed(item: Item, s) -> bool:
    if item.category in ("apps", "games"):
        return app_installed(item.key[2:], s)
    if item.key in BUILTIN or item.key in (s.store_installed or []) or item.key[2:].startswith("dir:"):
        return True                              # i pacchetti nella cartella «pacchetti» sono già sul disco
    if item.category == "fonts":
        return font_installed(item)
    return in_use(item, s)                       # scelto prima che esistesse l'installazione


def installed_items(category: str, s) -> list[Item]:
    return [it for it in items(category) if installed(it, s)]


def in_use(item: Item, s) -> bool:
    if item.category == "themes":
        return all(getattr(s, k) == v for k, v in item.settings.items())
    if item.key == "b:tinta":
        return bool(s.bg_tint)
    return all(getattr(s, k) == v for k, v in item.settings.items())


def changes(item: Item, s) -> dict:
    """Le impostazioni da cambiare applicando l'elemento (la tinta si accende e si spegne)."""
    if item.key == "b:tinta":
        return {"bg_tint": not s.bg_tint}
    return dict(item.settings)
