"""Configurazione iniziale di Qube (out of box experience): al primo avvio, prima del benvenuto.

1. «Assemblaggio»: 27 cubetti arrivano da ogni parte e si montano nel cubo di Qube, le fessure si chiudono,
   un'onda nel colore d'accento, poi «qube™» e un saluto in più lingue. «Premi A per iniziare».
2. Sei passi, tutti col controller (o la tastiera), fatti con le stesse righe delle impostazioni di qView:
   Controller (Qube lo riconosce e lo mappa da solo; che controller è, A/B e X/Y invertiti, opzioni avanzate),
   Grafica, Audio, Utente, Libreria (giochi installati e ricerca delle immagini online), Tema.
   B torna al passo precedente. Le scelte sull'aspetto (tema, colore, animazioni, lingua…) restano in sospeso
   e si applicano tutte insieme alla fine, così qView non si ricostruisce a ogni passo.
3. Fine: le impostazioni si salvano (setup_done) e parte la schermata di benvenuto. Solo «Fine» la segna come
   fatta: chiudendo Qube (o qView) a metà, alla prossima apertura si ricomincia da capo.

Si rifà dopo il ripristino delle impostazioni di fabbrica (o avviando Qube con `--first-run`).
"""
import math
import random
import threading
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QLabel, QWidget

import brand
import icons
import log
import sounds
import theme

MAX_NAME = 24
GREETINGS = ("Ciao", "Hello", "Hola", "Bonjour", "Hallo", "Olá", "こんにちは", "Привет", "Ciao")
INTRO_MS = 4600                 # fine dell'animazione: da qui «Premi A per iniziare»
PADS = [("xbox", "Xbox"), ("xbox360", "Xbox 360"), ("playstation", "PlayStation"), ("nintendo", "Nintendo"), ("generico", "Altro")]
XBOX360_PIDS = {0x028E, 0x028F, 0x0291, 0x02A1, 0x0719}        # Microsoft: controller della Xbox 360
VENDORS = {0x054C: "playstation", 0x057E: "nintendo", 0x045E: "xbox"}


def _ease_out(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return 1 - (1 - x) ** 3


def _ease_back(x: float) -> float:
    x = min(1.0, max(0.0, x))
    c = 1.45
    return 1 + (c + 1) * (x - 1) ** 3 + c * (x - 1) ** 2


def pad_kind(dev: dict) -> str:
    """Tipo di controller dal produttore (VID): Sony, Nintendo, Microsoft; XInput senza VID = Xbox."""
    if dev.get("xinput"):
        name = str(dev.get("name") or "").lower()
        if int(dev.get("pid") or 0) in XBOX360_PIDS or ("360" in name and "one" not in name):
            return "xbox360"
        return "xbox"
    return VENDORS.get(int(dev.get("vid") or 0), "generico")


# --------------------------------------------------------------------------- animazione di prima apertura
class _Cubelet:
    __slots__ = ("i", "j", "k", "dx", "dy", "delay", "spin")

    def __init__(self, i, j, k, rnd: random.Random):
        self.i, self.j, self.k = i, j, k
        a = rnd.uniform(0, 2 * math.pi)
        d = rnd.uniform(0.55, 0.9)
        self.dx, self.dy = math.cos(a) * d, math.sin(a) * d      # da dove arriva (frazione dello schermo)
        # prima il fondo, poi su a strati; dentro lo strato un po' a caso
        self.delay = k * 340 + (i + j) * 60 + rnd.uniform(0, 140)
        self.spin = rnd.choice((-1, 1)) * rnd.uniform(0.6, 1.4)


class FirstBoot(QWidget):
    """Copre qView come il benvenuto (stessa interfaccia: done, start, finish, _can_skip): animazione, poi i passi
    della configurazione. Niente guida, niente menu, niente suoni della dashboard finché non è finita."""
    done = Signal()

    def __init__(self, big: QWidget, installer: bool = False):
        super().__init__(big)
        self.big = big
        self.installer = installer            # ISO live: l'installer di Qube OS (stessa grafica, altri passi)
        self.ctl = big.ctl
        self.setFocusPolicy(Qt.StrongFocus)
        self.accent = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
        self.text, self.muted = brand.text_colors()
        rnd = random.Random(27)
        cubes = [_Cubelet(i, j, k, rnd) for k in range(3) for j in range(3) for i in range(3)]
        cubes.sort(key=lambda c: (c.i + c.j + c.k, c.k))       # dal fondo verso chi guarda
        self.cubes = cubes
        self.view: Wizard | None = None
        self._t0 = 0.0
        self._skip = 0.0              # A durante l'animazione: si salta alla fine
        self._out_t0 = 0.0            # passaggio ai passi della configurazione
        self._finished = False
        self.found: list = []         # controller riconosciuti (mostrati sotto «Premi A»)
        self.non_xinput = False
        self.pad_chosen = False
        self._timer = QTimer(self, interval=16, timeout=self.update)

    # --- come WelcomeIntro
    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._t0 = time.monotonic()
        self._timer.start()
        QTimer.singleShot(120, lambda: sounds.play("boot", "configurazione iniziale"))
        log.info("Configurazione iniziale: inizio")
        QTimer.singleShot(0, self._auto_map)       # il controller si cerca già durante l'animazione
        if not self.installer and self.ctl.settings.installer_done:
            # il cubo si è già montato nell'installer: la configurazione riprende subito dal punto dov'era
            self._skip = INTRO_MS
            QTimer.singleShot(600, self._press)

    # --- controller: riconosciuto e mappato mentre il cubo si monta, così tutta la configurazione va col pad
    def _auto_map(self):
        """Accende il mapping (lettura SDL, profilo automatico per ogni controller); i controller Xbox (XInput)
        non ne hanno bisogno e restano come sono."""
        import mapper as mp
        try:
            missing = mp.missing_packages()
        except Exception:                                   # noqa: BLE001
            missing = ["pygame"]
        if missing:
            log.info("Configurazione iniziale: mapping automatico non disponibile (%s)", ", ".join(missing))
            return
        if not self.ctl.settings.mapping_enabled:
            self.ctl.update_settings(mapping_enabled=True)
        m = self.ctl.mapper
        if m is not None:
            m.devicesChanged.connect(lambda: QTimer.singleShot(600, self.settle_map))
        QTimer.singleShot(1200, self.settle_map)

    def settle_map(self):
        m = self.ctl.mapper
        if m is None or self._finished:
            return
        try:
            devs = m.device_list()
        except Exception:                                   # noqa: BLE001
            return
        for d in devs:
            if d.get("xinput"):
                if self.ctl.settings.mapping_profiles.get(d["guid"], {}).get("enabled", True):
                    m.set_profile_enabled(d["guid"], False)   # Xbox: già un controller XInput, niente doppione
            else:
                self.non_xinput = True
        if devs and not self.pad_chosen:
            kind = pad_kind(devs[0])
            if kind != self.ctl.settings.controller_type:
                self.ctl.update_settings(controller_type=kind)
        names = [d["name"] for d in devs]
        if names != self.found:
            self.found = names
            log.info("Configurazione iniziale: controller %s",
                     ", ".join(f"{d['name']} ({pad_kind(d)}{', mappato' if d['mapped'] else ''})" for d in devs)
                     or "nessuno")
        if self.view is not None:
            self.view.update()

    def has_pad(self) -> bool:
        return bool(self.found) or bool(getattr(self.ctl.gamepad, "connected", False))

    def finish(self, reason: str = ""):
        """Non si salta (tasto Guide compreso): le scelte servono a tutto il resto."""
        return

    def _can_skip(self) -> bool:
        return False

    def _ms(self) -> float:
        return (time.monotonic() - self._t0) * 1000 + self._skip if self._t0 else 0.0

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.view is not None:
            self.view.setGeometry(self.rect())

    # --- input
    def keyPressEvent(self, e):
        e.accept()
        if self.view is not None or self._out_t0:
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._press()

    def mousePressEvent(self, e):
        e.accept()
        if self.view is None and not self._out_t0:
            self._press()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if self.view is not None:
            self.view.setFocus()

    def _press(self):
        t = self._ms()
        if t < INTRO_MS:
            self._skip += INTRO_MS - t          # prima pressione: animazione completa subito
            return
        sounds.play("enter")
        self._out_t0 = time.monotonic()
        QTimer.singleShot(380, self._open_steps)

    def _open_steps(self):
        if self.installer:
            from installer import InstallerWizard
            self.view = InstallerWizard(self)
        else:
            self.view = Wizard(self)
        self.view.setGeometry(self.rect())
        self.view.show()
        self.view.setFocus()
        self._timer.stop()
        self.update()

    # --- fine
    def complete(self, changes: dict):
        """Ultimo passo: tutte le scelte insieme, poi il benvenuto (se qView si ricostruisce per il nuovo aspetto,
        il benvenuto parte nella qView nuova)."""
        if self._finished:
            return
        self._finished = True
        big = self.big
        log.info("Configurazione iniziale completata: %s", ", ".join(sorted(changes)) or "nessuna modifica")
        QTimer.singleShot(0, lambda: self._apply(big, changes))

    def _apply(self, big, changes: dict):
        self.ctl.finish_setup(changes)
        if self.ctl.big is big:                  # niente da ricostruire: il benvenuto qui
            self.done.emit()
            self.hide()
            self.deleteLater()

    # --- disegno dell'animazione
    def paintEvent(self, e):
        if self.view is not None:
            return                                # i passi disegnano il loro sfondo
        import skin
        w, h = self.width(), self.height()
        k = min(w / 1920, h / 1080)
        t = self._ms()
        out = 1.0 - (_ease_out((time.monotonic() - self._out_t0) / 0.36) if self._out_t0 else 0.0)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.drawImage(0, 0, skin.backdrop(w, h))
        # buio all'inizio: il fondo dello stile si accende piano
        dark = 1.0 - _ease_out((t - 200) / 1600)
        if dark > 0:
            p.fillRect(self.rect(), QColor(0, 0, 0, int(235 * dark)))
        p.setOpacity(out)
        cx, cy = w / 2, h * 0.43
        e_ = 64 * k                                # spigolo di un cubetto
        merge = _ease_out((t - 2500) / 520)        # le fessure si chiudono
        # bagliore che cresce mentre il cubo si monta
        glow = _ease_out((t - 600) / 2200) * (0.8 + 0.2 * math.sin(t / 900))
        g = QRadialGradient(QPointF(cx, cy), e_ * 7)
        c = QColor(self.accent)
        c.setAlpha(int(90 * glow))
        g.setColorAt(0.0, c)
        g.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(QRectF(0, 0, w, h), g)
        # 27 cubetti
        gap = 0.80 + 0.20 * merge
        for cb in self.cubes:
            f = (t - 300 - cb.delay) / 900
            if f <= 0:
                continue
            a = _ease_back(f)
            fx = cx + (cb.i - cb.j) * e_ * 0.866
            fy = cy + (cb.i + cb.j - 2) * e_ * 0.5 - (cb.k - 1) * e_
            x = fx + cb.dx * w * (1 - a)
            y = fy + cb.dy * h * (1 - a)
            scale = 0.4 + 0.6 * min(1.0, a)
            p.save()
            p.translate(x, y)
            p.rotate(cb.spin * 90 * (1 - min(1.0, a)))
            brand.paint_cube(p, QPointF(0, 0), 2 * e_ * gap * scale, self.accent, min(1.0, f * 2.2))
            p.restore()
        # onda d'urto nel colore d'accento quando il cubo si chiude
        sw = (t - 2900) / 900
        if 0 < sw < 1:
            pen = QPen(QColor(self.accent), max(1.5, 6 * k * (1 - sw)))
            col = QColor(self.accent)
            col.setAlphaF(0.85 * (1 - sw))
            pen.setColor(col)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            r = e_ * (2.2 + 9 * _ease_out(sw))
            p.drawEllipse(QPointF(cx, cy), r, r * 0.92)
        # lampo di luce che attraversa il cubo
        lf = (t - 2950) / 650
        if 0 < lf < 1:
            lc = QColor(255, 255, 255, int(120 * math.sin(lf * math.pi)))
            p.setPen(Qt.NoPen)
            p.setBrush(lc)
            p.drawEllipse(QPointF(cx, cy), e_ * 2.7, e_ * 2.7)
        # «qube™», il saluto e «Premi A»
        wa = _ease_out((t - 3200) / 700)
        if wa > 0:
            f = brand.wordmark_font(96 * k)
            fm = QFontMetricsF(f)
            y0 = cy + e_ * 2.6 + 30 * k
            p.setFont(f)
            tc = QColor(self.text)
            tc.setAlphaF(wa)
            p.setPen(tc)
            tw = fm.horizontalAdvance(brand.WORDMARK)
            base = y0 + fm.ascent() + 20 * k * (1 - wa)
            p.drawText(QPointF(cx - tw / 2, base), brand.WORDMARK)
            tf = brand.wordmark_font(96 * k * 0.34)
            p.setFont(tf)
            p.drawText(QPointF(cx + tw / 2 + 4 * k, base - fm.ascent() * 0.62), "™")
            # saluti che si alternano
            gt = max(0.0, t - 3500)
            idx = int(gt // 1400) % len(GREETINGS)
            ph = (gt % 1400) / 1400
            ga = min(1.0, ph / 0.18, (1 - ph) / 0.18) * wa
            f2 = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
            f2.setPixelSize(max(12, int(34 * k)))
            f2.setWeight(QFont.Light)
            p.setFont(f2)
            mc = QColor(self.muted)
            mc.setAlphaF(max(0.0, ga))
            p.setPen(mc)
            gy = base + fm.descent() + 26 * k
            p.drawText(QRectF(0, gy, w, QFontMetricsF(f2).height() + 4), Qt.AlignHCenter | Qt.AlignTop,
                       GREETINGS[idx])
        pa = _ease_out((t - INTRO_MS) / 500)
        if pa > 0:
            pulse = 0.55 + 0.45 * (0.5 + 0.5 * math.sin((t - INTRO_MS) / 1000 * 2 * math.pi / 1.8))
            f3 = QFont(theme.FONT_FAMILY)
            f3.setPixelSize(max(10, int(22 * k)))
            f3.setWeight(QFont.DemiBold)
            p.setFont(f3)
            pc = QColor(self.text)
            pc.setAlphaF(pa * pulse)
            p.setPen(pc)
            # controller riconosciuto: «Premi A»; altrimenti si collega o si va avanti con la tastiera
            msg = "Premi A per iniziare" if self.has_pad() else "Collega un controller o premi Invio"
            p.drawText(QRectF(0, h * 0.86, w, 40 * k), Qt.AlignHCenter | Qt.AlignTop, msg)
        p.end()


# --------------------------------------------------------------------------- i passi
ORDER = ("language", "pad", "swap_ab", "swap_xy", "swap_ui", "pad_ready", "test", "pad_done", "display", "resolution", "refresh",
         "mode_ok", "motion", "gpu", "bg_mode", "output",
         "ui_volume", "ambient", "music_volume", "name", "picture", "standalone", "library", "art_search", "art_review",
         "games_check", "games_fix", "games_pick", "theme", "dashboard", "accent", "done", "finishing")
SECTIONS = ("Lingua", "Controller", "Prova", "Grafica", "Audio", "Utente", "Libreria", "Tema")
GREET = {"": "", "it": "Ciao", "en": "Hello", "de": "Hallo", "fr": "Bonjour", "es": "Hola", "pl": "Cześć",
         "ru": "Привет"}


class Opt:
    __slots__ = ("value", "label", "sub", "icon", "swatch", "image")

    def __init__(self, value, label, sub="", icon="", swatch="", image=None):
        self.value, self.label, self.sub, self.icon, self.swatch, self.image = value, label, sub, icon, swatch, image


class Screen:
    """Una domanda: kind = cards (scelta tra riquadri) · slider · test (prova del controller) · scan (libreria)."""

    def __init__(self, key, section, title, sub="", kind="cards", options=None, get=None, choose=None,
                 lo=0.0, hi=1.0, step=0.05, fmt=None, wide=False, live=False):
        self.key, self.section, self.title, self.sub, self.kind = key, section, title, sub, kind
        self.options: list[Opt] = options or []
        self.get, self.choose = get, choose
        self.lo, self.hi, self.step, self.fmt = lo, hi, step, fmt
        self.wide = wide                  # riquadri larghi con un'immagine (temi)
        self.live = live                  # la scelta si applica già spostandosi sul riquadro (tipo di controller)
        self.hover = None                 # anteprima dal vivo spostandosi sul riquadro (tema, colore)


TEST_BUTTONS = ("A", "B", "X", "Y")
TEST_BITS = {"UP": 0x0001, "DOWN": 0x0002, "LEFT": 0x0004, "RIGHT": 0x0008, "START": 0x0010, "BACK": 0x0020,
             "LS": 0x0040, "RS": 0x0080, "LB": 0x0100, "RB": 0x0200, "GUIDE": 0x0400,
             "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000}
TEST_ALL = ("A", "B", "X", "Y", "UP", "DOWN", "LEFT", "RIGHT", "LB", "RB", "LT", "RT", "LSM", "LS", "RSM", "RS",
            "BACK", "START", "GUIDE")
TEST_NAMES = {"A": "A", "B": "B", "X": "X", "Y": "Y", "UP": "croce su", "DOWN": "croce giù", "LEFT": "croce sinistra",
              "RIGHT": "croce destra", "LB": "LB", "RB": "RB", "LT": "LT", "RT": "RT",
              "LSM": "levetta sinistra", "LS": "levetta sinistra premuta", "RSM": "levetta destra",
              "RS": "levetta destra premuta", "BACK": "View", "START": "Start", "GUIDE": "Home"}
GENERIC_EXE = {"game", "launcher", "start", "play", "main", "app", "client", "run", "setup", "bin", "win64",
               "win32", "x64", "x86", "binaries", "shipping", "games", "giochi", "program files",
               "program files (x86)", "common", "steamapps", "programmi", "desktop", "downloads", "download"}


def _version_titles(path: str) -> list[str]:
    """Il nome scritto dentro il collegamento (.desktop: Name=); per gli altri programmi nessuno."""
    if not path.endswith(".desktop"):
        return []
    try:
        for ln in open(path, encoding="utf-8", errors="replace"):
            if ln.startswith("Name="):
                v = ln[5:].strip()
                return [v] if v else []
    except OSError:
        pass
    return []


def exe_candidates(path: str) -> list[str]:
    """Nomi possibili del gioco: informazioni di versione, nome del file, cartelle (salta i nomi generici)."""
    import re
    from pathlib import Path
    pp = Path(path)

    def clean(t: str) -> str:
        t = re.sub(r"(?i)[-_ ](win64|win32|x64|x86|shipping|dx11|dx12|vulkan|launcher)\b", " ", t)
        t = re.sub(r"[_.]+", " ", t)
        t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t)            # NomeGioco -> Nome Gioco
        t = " ".join(t.split())
        return t.title() if t.islower() else t
    out = []
    # prima le cartelle (da quella dell'eseguibile in su), poi le informazioni di versione, ultimo il nome del file
    for c in [x.name for x in list(pp.parents)[:3]] + _version_titles(path) + [pp.stem]:
        c = clean(c)
        if c and c.casefold() not in GENERIC_EXE and c.casefold() not in [o.casefold() for o in out] \
                and len(c) > 1 and not c.endswith(":"):
            out.append(c)
    return out[:6] or [pp.stem]


def file_title(path: str) -> str:
    """Il nome del file, ripulito («hollow_knight.exe» → «Hollow Knight»)."""
    import re
    from pathlib import Path
    t = re.sub(r"[_.]+", " ", Path(path).stem)
    t = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t)
    t = " ".join(t.split())
    return t.title() if t.islower() else t


def identify_exe(path: str) -> tuple[str, str]:
    """(nome del gioco, appid di Steam o ""): cerca nella vetrina di Steam il nome delle cartelle dell'eseguibile
    (poi le informazioni di versione); il primo che corrisponde vince. Se non trova nulla: il nome del file."""
    import storeart
    for c in exe_candidates(path):
        try:
            appid, name, score = storeart.lookup(c)
        except Exception as e:                          # noqa: BLE001
            log.info("Gioco aggiunto: ricerca di «%s» non riuscita (%s)", c, e)
            break
        if appid and score >= 0.85:
            return name, appid
    return file_title(path), ""


# --------------------------------------------------------------------------- i passi
class Wizard(QWidget):
    ui_call = Signal(object)          # funzione da eseguire nel thread dell'interfaccia (da un thread)
    SECTION_NAMES = SECTIONS
    """La configurazione a domande: una schermata per volta, scelte grandi, animate, col controller.
    ←/→ scelgono, A conferma e va avanti, B torna alla domanda precedente."""

    def __init__(self, owner: QWidget, pad_only: bool = False):
        super().__init__(owner)
        self.owner = owner
        self.pad_only = pad_only          # controller nuovo: solo controller e prova
        self.ctl = owner.ctl
        self.store = self.ctl.store
        self.setFocusPolicy(Qt.StrongFocus)
        self.pending: dict = {}           # aspetto (tema, colore, animazioni, lingua): si applica alla fine
        self.theme_key = ""
        self.history: list[str] = []
        self.key = ""
        self.screen: Screen | None = None
        self.sel = 0
        self._sel_f = 0.0                 # posizione animata della selezione (carosello)
        self._t_in = 0.0
        self._dir = 1
        self._pressed: set = set()        # prova del controller: tasti già provati
        self._lit: dict = {}              # tasto -> istante dell'ultima pressione
        self._test_prev: set = set()
        self._test_state = None
        self._done_at = 0.0
        self._start_held = 0.0
        self._imported = False
        self._extra = None                # opzioni avanzate (impostazioni del mapping) sopra la configurazione
        self._prompt = None
        self._timer = QTimer(self, interval=16, timeout=self._tick)
        self.store.art_found.connect(self._art_arrived)
        self.store.import_done.connect(self._imported_games)
        self._art_mode = "auto"
        self._added: list[str] = []
        self._identifying = 0
        self._note = ""
        self._art_started = False
        self._art_done = 0
        self._art_ok: list[str] = []
        self._thumbs: dict = {}
        self.store._art.connect(self._art_result)
        self.store._art_end.connect(self._art_refresh)
        self.ui_call.connect(lambda f: f())
        self._go("pad" if pad_only else self._flow()[0], 1, record=False)

    # ------------------------------------------------------------------ percorso
    def _flow(self) -> list[str]:
        s = self.ctl.settings
        out = ["language", "pad", "swap_ab", "swap_xy"]
        if s.swap_ab or s.swap_xy:
            out.append("swap_ui")
        if self.pad_only:
            return out[1:] + ["pad_ready", "test", "pad_done"]
        out += ["pad_ready", "test"]
        if s.installer_done:
            # lingua e controller li ha già chiesti l'installer di Qube OS: si continua da dove era arrivato
            out = []
        out += self._display_flow() + ["motion", "gpu", "bg_mode"]
        try:
            import audio
            if len(audio.outputs()) > 1:
                out.append("output")
        except Exception:                                   # noqa: BLE001
            pass
        out += ["ui_volume", "ambient", "music_volume"] + ([] if s.installer_done and s.profile_name else ["name"]) + [
            "picture", "standalone", "library"] + \
            (["art_search"] if self._art_mode != "off" and self._art_started else []) + \
            (["art_review"] if self._art_mode == "ask" and self._art_started and self.store.art_pending else []) + \
            (["games_check"] if self._check_games() else []) + ["theme",
                "dashboard", "accent", "done"]
        return out

    def _go(self, key: str, direction: int, record: bool = True):
        if record and self.key:
            self.history.append(self.key)
        self.key = key
        self.screen = getattr(self, f"_s_{key}")()
        self._dir = direction
        sc = self.screen
        self.sel = 0
        if sc.get is not None and sc.kind == "cards":
            cur = sc.get()
            self.sel = next((i for i, o in enumerate(sc.options) if o.value == cur), 0)
        self._sel_f = float(self.sel)
        self._t_in = time.monotonic()
        if key == "test":
            self._pressed.clear()
            self._lit.clear()
            self._test_prev = set(TEST_BITS) | {"LT", "RT", "LSM", "RSM"}   # tasti già premuti entrando: non contano
            self._test_state = None
            self._done_at = 0.0
            self._start_held = 0.0
        if key in ("standalone", "library"):
            self._start_import()               # i giochi dei negozi si cercano intanto che aggiungi i tuoi
        self._kick()

    def _next(self):
        flow = self._flow()
        if self.key in flow:
            later = flow[flow.index(self.key) + 1:]
        else:                                  # schermata facoltativa appena uscita dal percorso (es. revisione finita)
            here = ORDER.index(self.key) if self.key in ORDER else -1
            later = [k for k in flow if k in ORDER and ORDER.index(k) > here]
        if later:
            sounds.play("enter")
            self._go(later[0], 1)

    def _back(self):
        if self.key == "mode_ok" and self.ctl.pending_mode:    # B sulla conferma: torna la modalità di prima
            self._mode_timer.stop()
            self.ctl.revert_mode()
        if not self.history:
            sounds.play("edge")
            return
        sounds.play("back")
        self._go(self.history.pop(), -1, record=False)

    def _kick(self):
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick(self):
        target = float(self.sel)
        self._sel_f += (target - self._sel_f) * 0.22
        if abs(target - self._sel_f) < 0.002:
            self._sel_f = target
        busy = time.monotonic() - self._t_in < 0.9 or self._sel_f != target or self.screen is not None
        # le anteprime dei riquadri sono animate: si ridisegna sempre (30 al secondo basta, a parte i movimenti)
        self._timer.setInterval(16 if (time.monotonic() - self._t_in < 0.9 or self._sel_f != target or
                                       (self.screen is not None and self.screen.kind in ("test", "artscan"))) else 33)
        self.update()
        if not busy:
            self._timer.stop()

    # ------------------------------------------------------------------ input
    def keyPressEvent(self, e):
        e.accept()
        if self._extra is not None or (self._prompt is not None and self._prompt.active):
            return
        sc = self.screen
        k = e.key()
        if sc is None or time.monotonic() - self._t_in < 0.18:
            return
        if sc.kind == "test":
            self._test_key(k, e.spontaneous())
            return
        if sc.kind == "stages":                            # caricamento finale: si aspetta
            return
        hook = getattr(self, f"_key_kind_{sc.kind}", None)
        if hook is not None and hook(k):
            return
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            self._back()
        elif k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            step = -1 if k in (Qt.Key_Left, Qt.Key_Up) else 1
            if sc.kind == "slider":
                v = max(sc.lo, min(sc.hi, round(float(sc.get()) + step * sc.step, 4)))
                if v == sc.get():
                    sounds.play("edge")
                else:
                    sc.choose(v)
                    sounds.play("move")
                self._kick()
            elif sc.options:
                n = self.sel + step
                if 0 <= n < len(sc.options):
                    self.sel = n
                    sounds.play("move")
                    if sc.hover is not None:
                        sc.hover(sc.options[n].value)      # anteprima dal vivo (tema, colore)
                    elif sc.live and sc.choose is not None:
                        sc.choose(sc.options[n].value)     # i tasti rispondono subito come quel controller
                    self._kick()
                else:
                    sounds.play("edge")
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            if sc.kind == "slider":
                self._next()
            elif sc.options:
                opt = sc.options[self.sel]
                if sc.choose is not None and sc.choose(opt.value) is False:
                    return                                 # la scelta apre qualcosa (nome, opzioni avanzate)
                self._next()

    def mousePressEvent(self, e):
        e.accept()
        self.setFocus()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if self._extra is not None:
            self._extra.setFocus()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._extra is not None:
            self._extra.setGeometry(self.rect())

    # ------------------------------------------------------------------ helper
    def _set(self, **changes):
        self.ctl.update_settings(**changes)              # nessuna di queste ricostruisce qView

    def _later(self, field):
        def get():
            return self.pending.get(field, getattr(self.ctl.settings, field))

        def choose(v):
            if v == getattr(self.ctl.settings, field):
                self.pending.pop(field, None)
            else:
                self.pending[field] = v
        return get, choose

    def _yesno(self, key, section, title, sub, field, yes="Sì", no="No", icon="check", invert=False):
        def get():
            v = bool(getattr(self.ctl.settings, field))
            return not v if invert else v

        def choose(v):
            self._set(**{field: (not v) if invert else bool(v)})
        return Screen(key, section, title, sub, options=[Opt(True, yes, icon="check"), Opt(False, no, icon="close")],
                      get=get, choose=choose)

    # ------------------------------------------------------------------ controller
    def _s_pad(self):
        def choose(v):
            changes = {"controller_type": v}
            s = self.ctl.settings
            self.owner.pad_chosen = True
            if v == "nintendo" and s.controller_type != "nintendo":
                changes.update(swap_ab=True, swap_xy=True)       # conferma col tasto a destra, come su Switch
            elif s.controller_type == "nintendo" and v != "nintendo":
                changes.update(swap_ab=False, swap_xy=False)
            self._set(**changes)
        sub = "L'ho riconosciuto e configurato da solo" if self.owner.has_pad() else \
            "Collegalo quando vuoi: Qube lo configura da solo"
        return Screen("pad", 1, "Che controller usi?", sub,
                      options=[Opt("xbox", "Xbox One / Series", icon="gamepad"), Opt("xbox360", "Xbox 360", icon="gamepad"),
                               Opt("playstation", "PlayStation", icon="gamepad"),
                               Opt("nintendo", "Nintendo", icon="gamepad"), Opt("generico", "Altro", icon="gamepad")],
                      get=lambda: self.ctl.settings.controller_type, choose=choose, live=True)

    def _s_swap_ab(self):
        return self._yesno("swap_ab", 1, "Invertire A e B?", "Per confermare col tasto a destra", "swap_ab",
                           yes="Sì, inverti", no="No")

    def _s_swap_xy(self):
        return self._yesno("swap_xy", 1, "Invertire X e Y?", "", "swap_xy", yes="Sì, inverti", no="No")

    def _s_swap_ui(self):
        return Screen("swap_ui", 1, "Anche i simboli sullo schermo?",
                      "Quando Qube chiede di premere A, quale lettera deve mostrare?",
                      options=[Opt(False, "Lascia A", "La lettera di Qube", icon="gamepad"),
                               Opt(True, "Mostra quella del tasto", "La lettera stampata sul controller",
                                   icon="gamepad")],
                      get=lambda: self.ctl.settings.swap_ui, choose=lambda v: self._set(swap_ui=bool(v)))

    def _s_pad_ready(self):
        def choose(v):
            if v == "adv":
                self._open_advanced()
                return False
        return Screen("pad_ready", 1, "Controller pronto", "Adesso lo proviamo",
                      options=[Opt("ok", "Continua", icon="play"), Opt("adv", "Opzioni avanzate", "Mapping tasto per "
                                                                        "tasto", icon="sliders")],
                      get=lambda: "ok", choose=choose)

    def _s_pad_done(self):
        def choose(_v):
            sounds.play("enter")
            self.owner.complete({})
            return False
        return Screen("pad_done", 2, "Controller configurato", "Potrai cambiarlo nelle impostazioni in futuro",
                      options=[Opt("go", "Fatto", icon="check")], get=lambda: "go", choose=choose)

    def _open_advanced(self):
        from qsettings import SettingsView
        k = getattr(self.owner.big, "k", 1.0)
        v = SettingsView(self.ctl, float(k) if isinstance(k, (int, float)) and k > 0 else 1.0, self)
        v.setGeometry(self.rect())
        v.open_section("mapping")
        v.pages, v._positions = v.pages[-1:], v._positions[-1:]      # B dalla pagina del mapping torna qui
        v._render(0)
        v.closed.connect(self._close_advanced)
        v.show()
        v.setFocus()
        self._extra = v
        sounds.play("enter")

    def _close_advanced(self):
        v, self._extra = self._extra, None
        if v is not None:
            v.hide()
            v.deleteLater()
        self.setFocus()
        self._kick()

    # --- prova del controller
    def _s_test(self):
        sub = "Prova tutti i comandi: tasti, croce, dorsali, grilletti, levette (anche premute), View, Start e Home" \
            if self.owner.has_pad() else \
            "Nessun controller collegato: premi Invio per continuare"
        return Screen("test", 2, "Proviamo il controller", sub, kind="test")

    def _test_controls(self) -> list[str]:
        """I comandi da provare. Il tasto Home c'è sempre (SDL lo legge su tutti i controller)."""
        pad = self.ctl.gamepad
        out = list(TEST_ALL)
        provider = pad.provider is not None and getattr(pad.provider, "active", False)
        if not (getattr(pad, "reads_guide", False) or provider):
            out.remove("GUIDE")
        return out

    def _test_key(self, k, keyboard=True):
        """Con il controller la prova legge lo stato direttamente (_test_poll); qui solo la tastiera: Invio salta
        la prova. I tasti del controller arrivano come eventi finti (non spontanei) e non la saltano."""
        if (keyboard or not self.owner.has_pad()) and k in (Qt.Key_Return, Qt.Key_Enter):
            self._next()

    def _test_poll(self):
        raw = getattr(self.ctl.gamepad, "raw", None)
        if raw is None:
            return
        b, lx, ly, lt, rt, rx, ry = raw
        now = time.monotonic()
        self._test_state = raw
        on = {name for name, bit in TEST_BITS.items() if b & bit}
        if lt > 200:
            on.add("LT")
        if rt > 200:
            on.add("RT")
        if math.hypot(lx, ly) > 22000:
            on.add("LSM")
        if math.hypot(rx, ry) > 22000:
            on.add("RSM")
        prev = self._test_prev
        self._test_prev = on
        done = all(c in self._pressed for c in self._test_controls())
        if done and "A" in on and "A" not in prev and now - self._done_at > 0.4:
            self._next()
            return
        for c in on:
            self._lit[c] = now
            if c not in self._pressed:
                self._pressed.add(c)
                sounds.play("toggle")
                if all(x in self._pressed for x in self._test_controls()):
                    self._done_at = now
                    sounds.play("enter")
        # Start tenuto 2 secondi: si salta la prova (un tasto rotto non deve bloccare la configurazione)
        if "START" in on:
            self._start_held = self._start_held or now
            if now - self._start_held > 2.0:
                self._start_held = 0.0
                self._next()
        else:
            self._start_held = 0.0

    # ------------------------------------------------------------------ grafica
    def _s_motion(self):
        g, c = self._later("ui_motion")
        return Screen("motion", 3, "Come vuoi le animazioni?", "",
                      options=[Opt(k, v, icon="play") for k, v in theme.MOTIONS.items()], get=g, choose=c)

    def _s_gpu(self):
        return self._yesno("gpu", 3, "Accelerazione hardware?", "Animazioni più fluide con la scheda video",
                           "gpu", yes="Sì", no="No")

    def _s_bg_mode(self):
        g, c = self._later("bg_mode")
        return Screen("bg_mode", 3, "Dietro un gioco selezionato…", "",
                      options=[Opt("gioco", "La sua copertina", icon="image"),
                               Opt("stile", "Lo sfondo del tema", icon="palette")], get=g, choose=c)

    # ------------------------------------------------------------------ schermo (uscita video)
    def _display_flow(self) -> list[str]:
        out = []
        try:
            import display
            if len(display.screens()) > 1:
                out.append("display")
            if display.current(self._dev()) is not None:
                out += ["resolution", "refresh"]
        except Exception:                                   # noqa: BLE001
            pass
        return out

    def _dev(self) -> str:
        import display
        return display.device_for(self.ctl.qview_screen())

    def _s_display(self):
        import display

        def choose(v):
            if v != self.ctl.settings.qview_display:
                self._set(qview_display=v)
                self._move_to_screen()
        opts = [Opt("", "Automatico", "Quello della finestra di Qube", icon="monitor")] + \
            [Opt(x["name"], display.label(x), icon="monitor") for x in display.screens()]
        return Screen("display", 3, "Su quale schermo?", "Qube si sposta lì appena lo scegli",
                      options=opts, get=lambda: self.ctl.settings.qview_display, choose=choose)

    def _move_to_screen(self):
        """La configurazione passa subito sul monitor scelto (senza ricostruire qView: ricomincerebbe)."""
        big = self.owner.big
        scr = self.ctl.qview_screen()
        if scr is None or big.screen() is scr:
            return
        try:
            import screenfit
            screenfit.show_fullscreen_on(big, scr)
            self.ctl._watch_qview_screen(scr)
            self.ctl._rescreen_after_setup = True         # alla fine qView si riapre con le misure giuste
            big.activateWindow()
            self.setFocus()
            log.info("Configurazione iniziale: spostata sullo schermo %s", scr.name())
        except Exception as e:                              # noqa: BLE001
            log.warning("Configurazione iniziale: spostamento sullo schermo non riuscito: %s", e)

    def _s_resolution(self):
        import display
        dev = self._dev()
        w, h, _hz = display.current(dev)
        res = display.resolutions(dev) or [(w, h)]
        res = sorted(set(res), key=lambda r: -(r[0] * r[1]))[:6]
        if (w, h) not in res:
            res.append((w, h))

        def choose(v):
            return self._mode_change("resolution", *map(int, v.split("x")), None)
        return Screen("resolution", 3, "Risoluzione", "Se l'immagine sparisce, dopo 15 secondi torna com'era",
                      options=[Opt(f"{rw}x{rh}", f"{rw} × {rh}", "Attuale" if (rw, rh) == (w, h) else "",
                                   icon="monitor") for rw, rh in res],
                      get=lambda: "{}x{}".format(*display.current(dev)[:2]), choose=choose)

    def _s_refresh(self):
        import display
        dev = self._dev()
        w, h, hz = display.current(dev)
        rates = sorted(set(display.rates(dev, w, h) or [hz]), reverse=True)[:6]

        def choose(v):
            return self._mode_change("refresh", w, h, int(v))
        return Screen("refresh", 3, "Frequenza di aggiornamento", "Più alta: movimento più fluido",
                      options=[Opt(r, f"{r} Hz", "Attuale" if r == hz else "", icon="bolt") for r in rates],
                      get=lambda: display.current(dev)[2], choose=choose)

    def _mode_change(self, origin: str, w: int, h: int, hz):
        """Cambia modalità subito e chiede conferma (15 secondi, poi torna com'era). False: niente «avanti»."""
        import display
        dev = self._dev()
        before = display.current(dev)
        if before is None:
            return None
        if hz is None:
            rates = display.rates(dev, w, h)
            hz = min(rates, key=lambda r: abs(r - before[2])) if rates else before[2]
        if (w, h, hz) == tuple(before):
            return None                                     # già così: avanti
        err = display.set_mode(dev, w, h, hz)
        if err:
            self._note = f"Impossibile cambiare modalità: {err}"
            sounds.play("blocked")
            return False
        self.ctl.begin_mode_change(dev, before, (w, h, hz))
        self._mode_from = origin
        self._go("mode_ok", 1)
        if getattr(self, "_mode_timer", None) is None:
            self._mode_timer = QTimer(self, interval=500, timeout=self._mode_tick)
        self._mode_timer.start()
        return False

    def _mode_tick(self):
        if self.key != "mode_ok":
            self._mode_timer.stop()
            return
        if not self.ctl.pending_mode:                       # scaduto: è tornata la modalità di prima
            self._mode_timer.stop()
            sounds.play("back")
            self._go(self._mode_from, -1, record=False)
            return
        self.screen.sub = self._mode_sub()
        self.update()

    def _mode_sub(self) -> str:
        import i18n
        p = self.ctl.pending_mode
        left = max(0, int(p["deadline"] - time.monotonic())) if p else 0
        return i18n.trf("Se non confermi, fra {} secondi torna com'era", left)

    def _s_mode_ok(self):
        def choose(v):
            if self._mode_timer is not None:
                self._mode_timer.stop()
            if v == "keep":
                self.ctl.keep_mode()
                self.key = self._mode_from                  # avanti dalla schermata da cui si era partiti
                self._next()
            else:
                self.ctl.revert_mode()
                sounds.play("back")
                self._go(self._mode_from, -1, record=False)
            return False
        p = self.ctl.pending_mode
        w, h, hz = p["new"] if p else (0, 0, 0)
        import i18n
        return Screen("mode_ok", 3, i18n.trf("Si vede bene a {}?", f"{w} × {h}, {hz} Hz"), self._mode_sub(),
                      options=[Opt("keep", "Sì, tienila", icon="check"), Opt("back", "Torna com'era", icon="close")],
                      get=lambda: "keep", choose=choose)

    # ------------------------------------------------------------------ audio
    def _s_output(self):
        import audio
        outs = audio.outputs()

        def choose(v):
            self._set(audio_output=v)
            msg = audio.choose(v)
            if msg:
                log.info("Configurazione iniziale: %s", msg)
        opts = [Opt("", "Predefinita", icon="volume")] + [Opt(o["id"], o["name"], icon="volume") for o in outs[:5]]
        return Screen("output", 4, "Dove vuoi sentire Qube?", "", options=opts,
                      get=lambda: self.ctl.settings.audio_output, choose=choose)

    def _s_ui_volume(self):
        def choose(v):
            self._set(ui_volume=round(v, 2), ui_sounds=v > 0)
        return Screen("ui_volume", 4, "Volume dei suoni", "←/→ per regolare, A per continuare", kind="slider",
                      get=lambda: self.ctl.settings.ui_volume if self.ctl.settings.ui_sounds else 0.0, choose=choose,
                      fmt=lambda v: f"{round(v * 100)}%" if v > 0 else "Spenti")

    def _s_ambient(self):
        def choose(v):
            self._set(ambient_dashboard=bool(v), ambient_store=bool(v))
        return Screen("ambient", 4, "Musica d'atmosfera?", "Leggera, in sottofondo nei menu",
                      options=[Opt(True, "Sì", icon="music"), Opt(False, "No", icon="close")],
                      get=lambda: bool(self.ctl.settings.ambient_dashboard), choose=choose)

    def _s_music_volume(self):
        def get():
            pl = self.ctl._music
            return pl.volume if pl is not None else self.ctl.settings.music_volume

        def choose(v):
            v = round(v, 2)
            if self.ctl._music is not None:
                self.ctl._music.volume = v
            self.ctl.settings.music_volume = v
            self.ctl._save_settings()
        return Screen("music_volume", 4, "Volume della musica", "←/→ per regolare, A per continuare", kind="slider",
                      get=get, choose=choose, fmt=lambda v: f"{round(v * 100)}%")

    # ------------------------------------------------------------------ utente
    def _name(self) -> str:
        s = self.ctl.settings
        return (s.profile_name or "").strip() or " ".join(brand.suggested_name().split())[:MAX_NAME]

    def _s_name(self):
        name = self._name()

        def choose(v):
            if v == "edit" or not name:
                self._ask_name()
                return False
            self._set(profile_name=name)
        opts = ([Opt("ok", f"Sono {name}", icon="check")] if name else []) + \
            [Opt("edit", "Scrivi il tuo nome" if not name else "Cambia nome", icon="edit")]
        return Screen("name", 5, "Come ti chiami?", "Ti saluterà la schermata di benvenuto", options=opts,
                      get=lambda: "ok", choose=choose)

    def _ask_name(self):
        from firstrun import _make_prompt
        if self._prompt is None:
            self._prompt = _make_prompt(self, self.owner._k() if hasattr(self.owner, "_k") else
                                        max(0.6, self.height() / 1080), self._name())

        def done(t):
            t = " ".join((t or "").split())[:MAX_NAME]
            if t:
                self._set(profile_name=t)
            self.setFocus()
            self._next()
        self._prompt.ask("Come ti chiami?", self._name(), done, select=True)

    def _s_picture(self):
        return Screen("picture", 5, "La tua immagine", "",
                      options=[Opt("steam", "Quella di Steam", icon="users"), Opt("qube", "Il cubo di Qube",
                                                                                icon="cube")],
                      get=lambda: self.ctl.settings.profile_picture or "steam",
                      choose=lambda v: self._set(profile_picture=v))

    def _s_language(self):
        """Per prima cosa la lingua: spostandosi sui riquadri tutta la configurazione cambia subito lingua."""
        import i18n
        start = self.ctl.settings.language

        def choose(v):
            if v == start:
                self.pending.pop("language", None)
            else:
                self.pending["language"] = v
            i18n.set_language(i18n.resolve(v))
            self.update()
        return Screen("language", 0, "Che lingua parli?", "",
                      options=[Opt("", "Automatica", icon="globe")] + [Opt(k, n) for k, n in i18n.LANGUAGES],
                      get=lambda: self.pending.get("language", start), choose=choose, live=True)

    # ------------------------------------------------------------------ libreria
    def _s_library(self):
        def choose(v):
            self._art_mode = v
            self._set(art_scan=v != "off")
            self._art_ok += [g for g in self.store.art_pending if g not in self._art_ok]   # trovate prima
            for g in self.store.games:                 # si ricerca subito (anche chi non aveva trovato niente)
                if not g.art_never:
                    g.art_checked = 0.0
            if v == "auto":
                for gid in list(self.store.art_pending):
                    self.store.answer_art(gid, "applica")
            self._art_started = True
            if v != "off":
                self.store.art_scan = True
                self.store.fetch_art()         # tutti i giochi: dei negozi e quelli aggiunti a mano
        return Screen("library", 6, "La tua libreria", "Copertine e informazioni di tutti i giochi le cerco online",
                      kind="scan", options=[Opt("auto", "Usa le immagini trovate", icon="image"),
                                            Opt("ask", "Fammele vedere prima", icon="image"),
                                            Opt("off", "Non cercarle", icon="close")],
                      get=lambda: self._art_mode, choose=choose)

    def _start_import(self):
        if self._imported:
            return
        self._imported = True
        if self.store.import_installed():
            log.info("Configurazione iniziale: ricerca dei giochi installati")

    def _imported_games(self, *_):
        if self.owner._finished:
            return
        if self._art_started and self.ctl.settings.art_scan:
            self.store.art_scan = True
            self.store.fetch_art()             # giochi dei negozi arrivati dopo la scelta delle immagini
        self.update()

    def _art_arrived(self, gid: str):
        if self.owner._finished:
            return
        if gid not in self._art_ok:
            self._art_ok.append(gid)               # per l'avanzamento («trovate le immagini di N giochi»)
        if self._art_started and self._art_mode == "auto" and gid in self.store.art_pending:
            self.store.answer_art(gid, "applica")
        self.update()

    # --- giochi fuori dai negozi: si sceglie l'eseguibile con l'esplora file di Qube, il resto lo cerca Qube
    def _s_standalone(self):
        def choose(v):
            if v == "add":
                QTimer.singleShot(0, self._add_exe)
                return False
        added = [g for g in self._added]
        if added:
            sub = "Aggiunti: " + ", ".join(added[-4:]) + ("…" if len(added) > 4 else "")
        else:
            sub = "Giochi che non vengono da Steam o da altri negozi"
        if self._identifying:
            sub = "Cerco le informazioni del gioco…"
        elif self._note:
            sub = self._note
        opts = [Opt("add", "Sì, aggiungine uno" if not added else "Aggiungine un altro", icon="folder"),
                Opt("no", "No" if not added else "Continua", icon="close" if not added else "play")]
        return Screen("standalone", 6, "Hai altri giochi da aggiungere?", sub, options=opts,
                      get=lambda: "no", choose=choose)

    def _add_exe(self):
        import dialogs
        paths = dialogs.pick_files("Scegli gli eseguibili dei giochi", "", "Programmi (*.sh *.AppImage *.x86_64 *.desktop *.exe *)",
                                   parent=self)
        self.window().activateWindow()
        self.setFocus()
        notes = []
        for path in paths:                           # X nell'explorer: più giochi in una volta
            n = self._add_one(path)
            if n:
                notes.append(n)
        self._note = notes[-1] if notes else ""
        self._refresh_screen()

    def _add_one(self, path: str) -> str:
        """Aggiunge un eseguibile e ne cerca il nome in un thread; il messaggio per l'utente se era un doppione."""
        from pathlib import Path
        from library import Game
        dup = self.store.find_by_exe(path)
        if dup is not None:                         # già in libreria (a mano o da un negozio): niente doppione
            sounds.play("blocked")
            return f"«{dup.name}» è già nella libreria"
        game = Game(name=file_title(path), exe=path, install_dir=str(Path(path).parent))
        self.store.add(game)
        self._identifying += 1
        self._added.append(game.name)
        log.info("Configurazione iniziale: aggiunto «%s» (%s)", game.name, path)

        def work():
            name, appid = identify_exe(path)
            self.ui_call.emit(lambda: self._identified(game.id, name, appid))
        import threading
        threading.Thread(target=work, daemon=True).start()
        return ""

    def _identified(self, gid: str, name: str, appid: str):
        self._identifying = max(0, self._identifying - 1)
        g = self.store.find(gid)
        if g is not None:
            old = g.name
            if name and name != old:
                g.name = name
                self._added = [name if x == old else x for x in self._added]
            g.art_checked, g.art_never = 0.0, False
            if appid:
                g.steam_appid = appid
            self.store.update(g)
            gone = self.store.drop_duplicates()          # era già in libreria da Steam: resta quello di Steam
            if g.name in gone or old in gone:
                self._added = [x for x in self._added if x not in (old, g.name)]
                self._note = f"«{g.name}» era già nella libreria"
            log.info("Configurazione iniziale: «%s» riconosciuto come «%s» (Steam %s)", old, g.name, appid or "-")
            # copertine e informazioni si cercano nel passo dopo, «La tua libreria», con tutti i giochi insieme
            if self._art_started and self.ctl.settings.art_scan:
                self.store.fetch_art()
        self._refresh_screen()

    def _refresh_screen(self):
        if self.key == "standalone":
            sel = self.sel
            self.screen = self._s_standalone()
            self.sel = min(sel, len(self.screen.options) - 1)
            self._sel_f = float(self.sel)
            self._kick()

    # --- ricerca delle immagini (avanzamento) e revisione una per una
    def _art_result(self, gid: str, res: str):
        if self.owner._finished or not self._art_started:
            return
        self._art_done += 1
        self._art_refresh()

    def _art_refresh(self, *_):
        if self.key in ("art_search", "art_review"):
            sel = self.sel
            self.screen = getattr(self, f"_s_{self.key}")()
            self.sel = min(sel, max(0, len(self.screen.options) - 1))
            self._sel_f = float(self.sel)
        self._kick()

    def _art_busy(self) -> bool:
        return bool(self.store.importing or getattr(self.store, "_art_running", False))

    def _art_left(self) -> int:
        try:
            pend = set(self.store.art_pending)
            return len([g for g in self.store.art_candidates() if g.id not in pend]) if self._art_busy() else 0
        except Exception:                               # noqa: BLE001
            return 0

    def _s_art_search(self):
        busy = self._art_busy()
        opts = [Opt("bg", "Continua", "La ricerca finisce da sola", icon="play")] if busy else \
            [Opt("go", "Continua", icon="play")]
        return Screen("art_search", 6, "Cerco copertine e informazioni", "", kind="artscan", options=opts,
                      get=lambda: opts[0].value)

    def _s_art_review(self):
        def choose(v):
            pend = list(self.store.art_pending)
            if not pend:
                return None
            if v == "all":
                for gid in pend:
                    self.store.answer_art(gid, "applica")
            else:
                self.store.answer_art(pend[0], "applica" if v == "yes" else "dopo")
            if self.store.art_pending:
                sounds.play("toggle")
                self._art_refresh()
                self._t_in = time.monotonic()
                return False                       # la prossima
            return None
        n = len(self.store.art_pending)
        g = self.store.find(self.store.art_pending[0]) if n else None
        return Screen("art_review", 6, g.name if g else "", f"Immagini trovate online · ancora {n}" if n else "",
                      kind="review", options=[Opt("yes", "Usa queste", icon="check"), Opt("no", "Salta", icon="close"),
                                              Opt("all", "Usa tutte", icon="image")],
                      get=lambda: "yes", choose=choose)

    # --- i giochi trovati sono giusti? Se no: importazione assistita (cerca il nome, scegli dalle figure)
    def _check_games(self) -> list:
        # solo quelli trovati da Qube (exe, altri launcher, aggiunti a mano): i giochi di Steam hanno già nome e
        # immagini giusti da Steam, non serve chiederlo; senza altri giochi la schermata non compare
        return [g for g in self.store.games if g.platform not in ("minecraft", "steam")]

    def _s_games_check(self):
        def choose(v):
            if v == "fix":
                sounds.play("enter")
                self._go("games_fix", 1)
                return False
        n = len(self._check_games())
        return Screen("games_check", 6, "Sono i tuoi giochi?",
                      f"Ho trovato {n} giochi: nomi e immagini sono giusti?" if n != 1 else
                      "Ho trovato un gioco: nome e immagini sono giusti?", kind="gamecheck",
                      options=[Opt("ok", "Sì, sono giusti", icon="check"),
                               Opt("fix", "No, sistemiamoli", "Importazione assistita", icon="search")],
                      get=lambda: "ok", choose=choose)

    def _game_image(self, g, w, h):
        import covers
        try:
            return covers.render_tile(g, w, h, wait=False)[0].toImage()
        except Exception:                                   # noqa: BLE001
            return None

    def _s_games_fix(self):
        games = self._check_games()

        def choose(v):
            if v == "done":
                return None                                  # avanti: il tema
            g = self.store.find(v)
            if g is None:
                return False
            self._ask_game_name(g)
            return False
        opts = [Opt(g.id, g.name, "Riconosciuto male? Scegli", image=lambda w, h, g=g: self._game_image(g, w, h))
                for g in games] + [Opt("done", "Ho finito", "Gli altri sono giusti", icon="check")]
        return Screen("games_fix", 6, "Quale gioco è sbagliato?", "Scrivi il nome giusto e scegli dalle immagini",
                      options=opts, get=lambda: getattr(self, "_fix_gid", ""), choose=choose, wide=True)

    def _ask_game_name(self, g):
        from firstrun import _make_prompt
        if self._prompt is None:
            self._prompt = _make_prompt(self, self.owner._k() if hasattr(self.owner, "_k") else
                                        max(0.6, self.height() / 1080), g.name)
        self._fix_gid = g.id

        def done(text):
            self.setFocus()
            text = " ".join((text or "").split())
            if not text:
                return
            self._fix_query = text
            self._fix_results = None
            self.update()

            def work():
                import storeart
                try:
                    res = storeart.search(text)
                    storeart.search_thumbs(res)
                except Exception as e:                       # noqa: BLE001
                    log.info("Importazione assistita: ricerca non riuscita (%s)", e)
                    res = []
                self.ui_call.emit(lambda: self._fix_found(res))
            threading.Thread(target=work, daemon=True).start()
        self._prompt.ask("Che gioco è?", g.name, done, select=True, busy="Ricerca in corso")

    def _fix_found(self, res):
        if self._prompt is not None:
            self._prompt.end_busy()                  # la tastiera era diventata «Ricerca in corso»
        if self.owner._finished or self.key != "games_fix":
            return
        self._note = ""
        self._fix_results = res
        sounds.play("enter")
        self._go("games_pick", 1)

    def _s_games_pick(self):
        res = getattr(self, "_fix_results", None) or []
        q = getattr(self, "_fix_query", "")

        def image(path):
            def f(w, h):
                from PySide6.QtGui import QImage
                img = QImage(path) if path else QImage()
                return img if not img.isNull() else None
            return f

        def choose(v):
            name, appid = (q, "") if v == "asis" else next(((r["name"], r["appid"]) for r in res if r["appid"] == v),
                                                           (q, ""))
            self._fix_apply(getattr(self, "_fix_gid", ""), name, appid)
            self.history and self.history.pop()             # B da «quale gioco» non torna ai risultati
            self._go("games_fix", -1, record=False)
            return False
        opts = [Opt(r["appid"], r["name"], f"Steam · somiglianza {int(r['score'] * 100)}%",
                    image=image(r.get("thumb", ""))) for r in res] + \
            [Opt("asis", f"Usa «{q}»", "Cerco le immagini sul web", icon="edit")]
        return Screen("games_pick", 6, "Scegli il gioco giusto", f"Risultati per «{q}»" if res else
                      "Nessun gioco trovato su Steam", options=opts, get=lambda: opts[0].value, choose=choose, wide=True)

    def _fix_apply(self, gid: str, name: str, appid: str):
        from dataclasses import replace
        g = self.store.find(gid)
        if g is None:
            return
        game = replace(g, name=name, steam_appid=appid if g.platform == "manual" else g.steam_appid)
        self.store.update(game)
        log.info("Importazione assistita: «%s» → «%s» (%s)", g.name, name, appid or "senza Steam")

        def work():
            import storeart
            try:
                storeart.fetch_chosen(game, appid)
            except Exception as e:                           # noqa: BLE001
                log.info("Importazione assistita: immagini non scaricate (%s)", e)

            def done():
                import covers
                covers.clear_cache()
                self.store.changed.emit(gid)
                self.update()
            self.ui_call.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _paint_gamecheck(self, p, w, h, a, acc, text, muted):
        """I giochi trovati, come tessere con il nome sotto (fino a 10)."""
        import covers
        px = self._px
        games = self._check_games()
        show = games[:10]
        cols = min(5, max(1, len(show)))
        tw, gap = px(250), px(22)
        th = tw * 9 / 16
        x0 = (w - (cols * tw + (cols - 1) * gap)) / 2
        y0 = h * 0.335
        p.setOpacity(a)
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(10, int(px(18))))
        p.setFont(f)
        from PySide6.QtGui import QFontMetrics, QPainterPath
        fm = QFontMetrics(f)
        for i, g in enumerate(show):
            r = QRectF(x0 + (i % cols) * (tw + gap), y0 + (i // cols) * (th + px(44)), tw, th)
            pm = covers.render_tile(g, int(tw), int(th), wait=False)[0]
            path = QPainterPath()
            path.addRoundedRect(r, px(8), px(8))
            p.save()
            p.setClipPath(path)
            p.drawPixmap(r, pm, QRectF(pm.rect()))
            p.restore()
            p.setPen(text)
            p.drawText(QRectF(r.x(), r.bottom() + px(6), tw, px(28)), Qt.AlignHCenter | Qt.AlignTop,
                       fm.elidedText(g.name, Qt.ElideRight, int(tw)))
        if len(games) > len(show):
            p.setPen(muted)
            p.drawText(QRectF(0, y0 + 2 * (th + px(44)) - px(8), w, px(28)), Qt.AlignHCenter,
                       f"e altri {len(games) - len(show)}")
        p.setOpacity(1.0)

    def _thumb(self, gid: str, kind: str = "cover"):
        key = (gid, kind)
        if key not in self._thumbs:
            import storeart
            from PySide6.QtGui import QImage
            path = None
            for k in ((kind, "header", "hero") if kind == "cover" else (kind, "hero", "cover")):
                path = storeart.proposal(gid, k) or storeart.cached(gid, k)
                if path:
                    break
            img = QImage(str(path)) if path else QImage()
            self._thumbs[key] = img if not img.isNull() else None
        return self._thumbs[key]

    def _paint_artscan(self, p, w, h, a, acc, text, muted):
        px = self._px
        busy = self._art_busy()
        p.setOpacity(a)
        f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        f.setPixelSize(max(12, int(px(40))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(text)
        found = len(self._art_ok)
        if busy:
            total = self._art_done + self._art_left()
            msg = f"{self._art_done} / {total}" if total else "…"
        else:
            msg = f"Trovate le immagini di {found} giochi" if found else "Nessuna immagine nuova da cercare"
        y = h * 0.33
        p.drawText(QRectF(0, y, w, px(56)), Qt.AlignHCenter | Qt.AlignVCenter, msg)
        # barra
        bw, bh = px(700), px(8)
        bx, by = (w - bw) / 2, y + px(70)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SURFACE_3))
        p.drawRoundedRect(QRectF(bx, by, bw, bh), bh / 2, bh / 2)
        if busy:
            total = max(1, self._art_done + self._art_left())
            frac = self._art_done / total
            if frac <= 0:                                  # ancora niente: barra che scorre
                ph = (time.monotonic() * 0.7) % 1.0
                p.setBrush(acc)
                p.drawRoundedRect(QRectF(bx + (bw - bw * 0.2) * ph, by, bw * 0.2, bh), bh / 2, bh / 2)
            else:
                p.setBrush(acc)
                p.drawRoundedRect(QRectF(bx, by, max(bh, bw * frac), bh), bh / 2, bh / 2)
        else:
            p.setBrush(acc)
            p.drawRoundedRect(QRectF(bx, by, bw, bh), bh / 2, bh / 2)
        # le ultime copertine trovate, che entrano una dopo l'altra
        shown = self._art_ok[-7:]
        cw, ch, gap = px(92), px(138), px(16)
        x = (w - (len(shown) * cw + max(0, len(shown) - 1) * gap)) / 2
        ty = by + px(34)
        for gid in shown:
            img = self._thumb(gid)
            r = QRectF(x, ty, cw, ch)
            from PySide6.QtGui import QPainterPath
            path = QPainterPath()
            path.addRoundedRect(r, px(8), px(8))
            p.save()
            p.setClipPath(path)
            if img is not None:
                sc_ = max(cw / img.width(), ch / img.height())
                iw, ih = img.width() * sc_, img.height() * sc_
                p.drawImage(QRectF(r.center().x() - iw / 2, r.center().y() - ih / 2, iw, ih), img)
            else:
                p.fillRect(r, QColor(theme.SURFACE_3))
            p.restore()
            x += cw + gap
        p.setOpacity(1.0)

    def _paint_review(self, p, w, h, a, acc, text, muted):
        px = self._px
        pend = self.store.art_pending
        if not pend:
            return
        gid = pend[0]
        img = self._thumb(gid, "hero") or self._thumb(gid, "header")
        cov = self._thumb(gid, "cover")
        p.setOpacity(a)
        from PySide6.QtGui import QPainterPath
        r = QRectF(w / 2 - px(520), h * 0.33, px(1040), px(340))
        path = QPainterPath()
        path.addRoundedRect(r, px(14), px(14))
        p.save()
        p.setClipPath(path)
        if img is not None:
            sc_ = max(r.width() / img.width(), r.height() / img.height())
            iw, ih = img.width() * sc_, img.height() * sc_
            p.drawImage(QRectF(r.center().x() - iw / 2, r.center().y() - ih / 2, iw, ih), img)
        else:
            p.fillRect(r, QColor(theme.SURFACE_3))
        p.restore()
        if cov is not None:                                   # la copertina davanti, a sinistra
            cr = QRectF(r.x() + px(30), r.y() + px(30), px(187), px(280))
            p.setPen(QPen(QColor(255, 255, 255, 60), px(2)))
            path2 = QPainterPath()
            path2.addRoundedRect(cr, px(8), px(8))
            p.save()
            p.setClipPath(path2)
            p.drawImage(cr, cov)
            p.restore()
        p.setOpacity(1.0)

    # ------------------------------------------------------------------ tema
    def _s_theme(self):
        import qstore
        items = qstore.installed_items("themes", self.ctl.settings)

        items = [it for it in items if it.key != "t:console"]     # «Console» è proprio il tema predefinito
        self.pending.pop("dashboard_layout", None)   # la dashboard si sceglie dopo: parte da quella del tema

        def choose(v):
            if v == "shop":                                   # riquadro finto: solo un rimando allo shop
                sounds.play("blocked")
                return False
            self.theme_key = v
            self._look_preview()

        def hover(v):
            if v != "shop":
                self._look_preview(v)                         # la configurazione prende subito quel tema
        opts = [Opt("", "Qube", "Il tema predefinito", image=lambda w, h: self._preview(None, w, h))] + \
            [Opt(it.key, it.name, it.desc, image=lambda w, h, it=it: self._preview(it, w, h)) for it in items] + \
            [Opt("shop", "Altri temi", "Li troverai nello Store, a configurazione finita", image=self._shop_preview)]
        sc = Screen("theme", 7, "Scegli il tema", "Potrai cambiarlo nelle impostazioni in futuro", options=opts,
                    get=lambda: self.theme_key, choose=choose, wide=True)
        sc.hover = hover
        return sc

    # --- tipo di dashboard (dopo il tema): Metro a schede, NXE a canali…
    # --- tipo di dashboard (dopo il tema): cambia solo la disposizione, mai i colori del tema
    DASHBOARDS = (("schede", "Riquadri", "Schede in orizzontale, tessere grandi"),
                  ("canali", "Canali", "Canali in verticale con le schede in prospettiva"))

    def _s_dashboard(self):
        def get():
            ch = self._look_changes()
            lay = ch.get("dashboard_layout", self.ctl.settings.dashboard_layout)
            if lay in ("schede", "canali"):
                return lay
            return "canali" if ch.get("ui_style", self.ctl.settings.ui_style) == "nxe" else "schede"

        def choose(v):
            self.pending["dashboard_layout"] = v
        opts = [Opt(k, n, d, image=lambda w, h, k=k: self._dash_preview(k, w, h)) for k, n, d in self.DASHBOARDS]
        sc = Screen("dashboard", 7, "Che dashboard vuoi?", "Il tema resta quello scelto: cambia la disposizione",
                    options=opts, get=get, choose=choose, wide=True)
        sc.hover = choose
        return sc

    def _dash_preview(self, layout: str, w, h):
        """Anteprima: il tema scelto, a schede o a canali (NXE)."""
        import qstore
        it = next((x for x in qstore.installed_items("themes", self.ctl.settings) if x.key == self.theme_key), None)
        img = self._preview(it, w, h)
        if layout != "canali" or img is None:
            return img
        key = (self.theme_key, w, h)
        cache = self.__dict__.setdefault("_nxe_pv", {})
        if key not in cache:
            cache.clear()
            acc = QColor((it.preview.get("accent") if it is not None else "") or theme.ACCENT or "#5dc21e")
            cache[key] = self._nxe_preview(img, w, h, acc)
        return cache[key]

    @staticmethod
    def _nxe_preview(base, w, h, acc: QColor):
        """NXE: al posto di schede e riquadri, i canali uno sopra l'altro con le schede in prospettiva."""
        from PySide6.QtGui import QImage, QLinearGradient
        img = QImage(base).convertToFormat(QImage.Format_ARGB32_Premultiplied)
        top, bot = QColor(img.pixel(2, 2)), QColor(img.pixel(2, h - 3))
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, top)
        g.setColorAt(1, bot)
        p.fillRect(QRectF(0, 0, w, h), g)
        dark = top.lightness() > 150
        ink = QColor(30, 34, 38) if dark else QColor(255, 255, 255)
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(8, int(h * 0.12)))
        p.setFont(f)
        p.setPen(ink)
        p.drawText(QRectF(w * 0.06, h * 0.05, w, h * 0.16), Qt.AlignLeft | Qt.AlignVCenter, __import__("i18n").tr("i miei giochi"))
        # schede del canale: quella al centro grande, le altre più piccole ai lati
        cy = h * 0.47
        for dx, s, a in ((-0.36, 0.62, 110), (0.36, 0.62, 110), (0.0, 1.0, 255)):
            cw, ch = w * 0.34 * s, h * 0.42 * s
            r = QRectF(w * 0.5 + w * dx - cw / 2, cy - ch / 2, cw, ch)
            cg = QLinearGradient(r.topLeft(), r.bottomLeft())
            c1, c2 = QColor(acc.lighter(135)), QColor(acc.darker(115))
            if dx:
                c1, c2 = QColor(245, 247, 249, a), QColor(205, 210, 216, a)
            cg.setColorAt(0, c1)
            cg.setColorAt(1, c2)
            p.setPen(QPen(QColor(0, 0, 0, 50), 1))
            p.setBrush(cg)
            p.drawRoundedRect(r, h * 0.02, h * 0.02)
        # i canali sotto, uno sopra l'altro, sempre più tenui
        f.setPixelSize(max(7, int(h * 0.075)))
        p.setFont(f)
        for i, name in enumerate(("musica", "le mie app", "impostazioni")):
            c = QColor(ink)
            c.setAlpha(200 - i * 60)
            p.setPen(c)
            p.drawText(QRectF(w * 0.06, h * (0.72 + i * 0.09), w, h * 0.09), Qt.AlignLeft | Qt.AlignVCenter,
                       __import__("i18n").tr(name))
        p.end()
        return img

    def _look_changes(self, theme_key=None) -> dict:
        """Le impostazioni d'aspetto scelte finora (tema e poi le altre scelte in sospeso)."""
        import qstore
        s = self.ctl.settings
        key = self.theme_key if theme_key is None else theme_key
        changes: dict = {}
        if key:
            it = next((x for x in qstore.installed_items("themes", s) if x.key == key), None)
            if it is not None:
                changes.update(qstore.changes(it, s))
        changes.update({k: v for k, v in self.pending.items() if hasattr(s, k)})
        return changes

    def _look_preview(self, theme_key=None):
        """Applica tema e colore alla configurazione stessa (poco dopo l'ultimo spostamento: scorrendo veloce
        non si ricalcola tutto a ogni riquadro), senza salvarli: si salvano alla fine."""
        self._look_key = theme_key
        if getattr(self, "_look_timer", None) is None:
            self._look_timer = QTimer(self, singleShot=True, interval=160, timeout=lambda: self._look_apply(
                self._look_key))
        self._look_timer.start()

    def _look_apply(self, theme_key=None):
        from dataclasses import replace
        ctl = self.ctl
        real = ctl.settings
        try:
            ctl.settings = replace(real, **self._look_changes(theme_key))
            ctl._apply_theme()
        except Exception as e:                              # noqa: BLE001
            log.warning("Configurazione iniziale: anteprima del tema non riuscita: %s", e)
        finally:
            ctl.settings = real
        self._kick()

    def _shop_preview(self, w, h):
        """Anteprima del riquadro «Altri temi»: sagome di temi sfumate e una borsa dello Store al centro."""
        from PySide6.QtGui import QImage, QLinearGradient
        cache = self.__dict__.setdefault("_shop_img", {})
        if (w, h) in cache:
            return cache[(w, h)]
        img = cache[(w, h)] = QImage(int(w), int(h), QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0, QColor(40, 44, 70))
        g.setColorAt(1, QColor(22, 20, 36))
        p.fillRect(QRectF(0, 0, w, h), g)
        acc = QColor(theme.ACCENT)
        p.setPen(Qt.NoPen)
        for i, (fx, fy) in enumerate(((0.08, 0.2), (0.62, 0.14), (0.14, 0.62), (0.66, 0.6))):
            c = QColor(acc)
            c.setAlpha(28 + 10 * i)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(w * fx, h * fy, w * 0.28, h * 0.26), h * 0.04, h * 0.04)
        bw, bh = h * 0.34, h * 0.3
        bx, by = w / 2 - bw / 2, h / 2 - bh / 2 + h * 0.04
        p.setBrush(acc)
        p.drawRoundedRect(QRectF(bx, by, bw, bh), h * 0.03, h * 0.03)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(acc, max(2.0, h * 0.025)))
        p.drawArc(QRectF(w / 2 - bw * 0.22, by - bh * 0.32, bw * 0.44, bh * 0.6), 0, 180 * 16)
        p.setPen(QPen(QColor(255, 255, 255), max(2.0, h * 0.03), Qt.SolidLine, Qt.RoundCap))
        cx, cy, r = w / 2, by + bh / 2, bh * 0.2
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))
        p.end()
        return img

    def _s_accent(self):
        def get():
            return self.pending.get("accent", "")

        def choose(v):
            if v:
                self.pending["accent"] = v
            else:
                self.pending.pop("accent", None)
        def hover(v):
            choose(v)
            self._look_preview()
        opts = [Opt("", "Come il tema", icon="palette")] + [Opt(c, n, swatch=c) for n, c in theme.ACCENTS]
        sc = Screen("accent", 7, "Il tuo colore", "", options=opts, get=get, choose=choose)
        sc.hover = hover
        return sc

    def _s_done(self):
        def choose(_v):
            self._go("finishing", 1)                       # piccolo caricamento, poi la dashboard
            return False
        return Screen("done", 7, "Tutto pronto", "Potrai cambiare tutto in Impostazioni",
                      options=[Opt("go", "Inizia", icon="play")], get=lambda: "go", choose=choose)

    # ------------------------------------------------------------------ caricamento finale
    STAGES = ("Scarico le copertine", "Applico le copertine", "Ricontrollo i dettagli", "Ammiro il risultato finale")
    STAGE_MIN = (1.6, 1.4, 1.4, 2.4)                    # secondi minimi per fase (si legge cosa succede)

    def _s_finishing(self):
        QTimer.singleShot(0, self._stages_start)
        return Screen("finishing", 7, "Quasi fatto…", "Preparo la tua dashboard", kind="stages")

    def _stages_start(self):
        self._stage = 0
        self._stage_t0 = time.monotonic()
        self._stage_began = time.monotonic()
        self._stage_covers = []
        if self._art_mode != "off" and not self._art_started:
            self._art_started = True
            self.store.fetch_art()                          # libreria importata dopo: si cercano adesso
        if getattr(self, "_stage_timer", None) is None:
            self._stage_timer = QTimer(self, interval=33, timeout=self._stage_tick)
        self._stage_timer.start()
        self._timer.start()

    def _stage_tick(self):
        if self.key != "finishing":
            self._stage_timer.stop()
            return
        now = time.monotonic()
        spent = now - self._stage_t0
        if spent < self.STAGE_MIN[self._stage]:
            self.update()
            return
        if self._stage == 0:                                # aspetta la ricerca delle immagini (al massimo 25 s)
            if getattr(self.store, "_art_running", False) and now - self._stage_began < 25:
                self.update()
                return
        elif self._stage == 1:
            if self._art_mode == "auto":
                for gid in list(self.store.art_pending):
                    self.store.answer_art(gid, "applica")
            import covers
            covers.clear_cache()
        elif self._stage == 2:
            self.store.drop_duplicates()
            self.store.save()
            import storeart
            # solo i giochi con una copertina vera (niente istanze di Minecraft né riquadri generati)
            self._stage_covers = [g for g in self.store.games if g.platform != "minecraft" and (
                g.cover or storeart.cached(g.id, "cover") or (g.platform == "steam" and g.steam_appid))][:7]
        elif self._stage == 3:
            self._stage_timer.stop()
            self._stage = 4
            self._finish()
            return
        self._stage += 1
        self._stage_t0 = now
        sounds.play("toggle")
        self.update()

    def _paint_stages(self, p, w, h, a, acc, text, muted):
        px = self._px
        t = time.monotonic()
        stage = getattr(self, "_stage", 0)
        x0, y0 = w / 2 - px(260), h * 0.40
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(10, int(px(28))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        import i18n
        for i, name in enumerate(self.STAGES):
            if i > stage:
                break                                       # le fasi compaiono una alla volta: effetto sorpresa
            y = y0 + i * px(62)
            r = QRectF(x0, y, px(34), px(34))
            k_in = _ease_out((t - getattr(self, "_stage_t0", t)) / 0.4) if i == stage else 1.0
            p.setOpacity(a * k_in)
            r.translate(-px(30) * (1 - k_in), 0)
            if i < stage:                                   # fatta: spunta
                p.setPen(Qt.NoPen)
                p.setBrush(acc)
                p.drawEllipse(r)
                p.setPen(QPen(QColor("#ffffff"), px(3.4), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.drawPolyline([QPointF(r.x() + r.width() * 0.27, r.center().y()),
                                QPointF(r.x() + r.width() * 0.45, r.y() + r.height() * 0.68),
                                QPointF(r.x() + r.width() * 0.75, r.y() + r.height() * 0.32)])
            elif i == stage:                                # in corso: arco che gira
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(muted), px(3.4)))
                p.drawEllipse(r.adjusted(px(2), px(2), -px(2), -px(2)))
                p.setPen(QPen(acc, px(3.4), Qt.SolidLine, Qt.RoundCap))
                p.drawArc(r.adjusted(px(2), px(2), -px(2), -px(2)), int(-t * 360 * 16) % (360 * 16), 100 * 16)
            else:
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(muted), px(2.4)))
                p.drawEllipse(r.adjusted(px(4), px(4), -px(4), -px(4)))
            p.setPen(text)
            p.drawText(QRectF(r.x() + px(56), y - px(4), px(700), px(42)), Qt.AlignLeft | Qt.AlignVCenter,
                       i18n.tr(name) + ("…" if i == stage else ""))
        # barra complessiva
        frac = min(1.0, (stage + min(1.0, (t - getattr(self, "_stage_t0", t)) / self.STAGE_MIN[min(stage, 3)]))
                   / len(self.STAGES))
        bar = QRectF(w / 2 - px(300), y0 - px(46), px(600), px(8))        # sopra le fasi: niente incroci
        p.setOpacity(a)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(muted))
        p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        p.setBrush(acc)
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * frac, bar.height()), bar.height() / 2,
                          bar.height() / 2)
        # ultima fase: le copertine della libreria entrano una dopo l'altra
        if stage >= 3 and self._stage_covers:
            import covers
            n = len(self._stage_covers)
            cw, ch = px(130), px(195)
            gap = px(18)
            sx = w / 2 - (n * cw + (n - 1) * gap) / 2
            for i, g in enumerate(self._stage_covers):
                k = _ease_out((t - self._stage_t0 - i * 0.12) / 0.5)
                if k <= 0:
                    continue
                pm = covers.render(g, int(cw), int(ch), 1.0, wait=False)
                p.setOpacity(a * k)
                rr = QRectF(sx + i * (cw + gap), y0 + px(4 * 62 + 40) + px(30) * (1 - k), cw, ch)
                if pm is not None and not pm.isNull():
                    p.drawPixmap(rr.toRect(), pm)
        p.setOpacity(1.0)

    def _preview(self, it, w, h):
        import qstore
        import storeui
        s = self.ctl.settings
        if it is None:
            st = theme.STYLES.get(s.ui_style, theme.STYLES["console"])
            pv = {"style": s.ui_style if s.ui_style in theme.STYLES else "console",
                  "palette": s.ui_palette or st["palette"], "accent": s.accent or st["accent"],
                  "backdrop": s.bg_animation or st["backdrop"], "font": s.ui_font or st["font"]}
            key = "oobe:current"
        else:
            pv, key = dict(it.preview), it.key
        try:
            return storeui._theme_preview(qstore.Item(key, "themes", "", "", {}, preview=pv), w, h)
        except Exception as e:                              # noqa: BLE001
            log.warning("Configurazione iniziale: anteprima del tema non riuscita: %s", e)
            return None

    def _finish(self):
        sounds.play("enter")
        s = self.ctl.settings
        changes: dict = {}
        if self.theme_key:
            import qstore
            it = next((x for x in qstore.installed_items("themes", s) if x.key == self.theme_key), None)
            if it is not None:
                changes.update(qstore.changes(it, s))
        changes.update(self.pending)
        if not (s.profile_name or "").strip() and self._name():
            changes["profile_name"] = self._name()
        # il mapping resta acceso anche con i soli Xbox/PlayStation (non li rimappa): serve a riconoscere i
        # controller nuovi. Quelli collegati adesso sono già configurati
        try:
            guids = [d["guid"] for d in self.ctl.mapper.device_list()] if self.ctl.mapper is not None else []
        except Exception:                                   # noqa: BLE001
            guids = []
        changes["known_pads"] = sorted(set(s.known_pads or []) | set(guids) | {"-"})   # «-»: configurazione fatta
        self.owner.complete(changes)

    # ------------------------------------------------------------------ disegno
    def _px(self, n: float) -> float:
        return n * min(self.width() / 1920, self.height() / 1080)

    def paintEvent(self, e):
        import skin
        w, h = self.width(), self.height()
        px = self._px
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(0, 0, skin.backdrop(w, h))
        sc = self.screen
        if sc is None:
            return
        text, muted = brand.text_colors()
        acc = QColor(theme.ACCENT or theme.DEFAULT_ACCENT)
        t = time.monotonic() - self._t_in
        a_in = _ease_out(t / 0.45)
        # leggibilità: un velo morbido dietro tappe, titolo e sottotitolo (scuro sotto il testo chiaro, chiaro
        # sotto quello scuro), così si leggono anche sugli sfondi accesi come il verde di Metro
        from PySide6.QtGui import QLinearGradient
        light_text = QColor(text).lightness() > 128
        base = QColor(0, 0, 0) if light_text else QColor(255, 255, 255)
        veil = QLinearGradient(0, 0, 0, h * 0.36)
        c0, c1 = QColor(base), QColor(base)
        c0.setAlpha(95 if light_text else 120)
        c1.setAlpha(0)
        veil.setColorAt(0, c0)
        veil.setColorAt(0.7, QColor(c0.red(), c0.green(), c0.blue(), int(c0.alpha() * 0.6)))
        veil.setColorAt(1, c1)
        p.fillRect(QRectF(0, 0, w, h * 0.36), veil)
        foot = QLinearGradient(0, h * 0.84, 0, h)              # e dietro i comandi in basso
        cf = QColor(base)
        cf.setAlpha(150)
        foot.setColorAt(0, c1)
        foot.setColorAt(0.6, cf)
        foot.setColorAt(1, cf)
        p.fillRect(QRectF(0, h * 0.84, w, h * 0.16), foot)
        muted = QColor(text)                       # sottotitolo e tappe: il colore del testo, appena più tenue
        muted.setAlphaF(0.82)
        # in alto: le tappe
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(9, int(px(18))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        fm = QFontMetricsF(f)
        gap = px(46)
        names = SECTIONS[1:3] if self.pad_only else self.SECTION_NAMES
        first = 1 if self.pad_only else 0
        total = sum(fm.horizontalAdvance(n) for n in names) + gap * (len(names) - 1)
        x = (w - total) / 2
        y = px(70)
        for i, n in enumerate(names, first):
            tw = fm.horizontalAdvance(n)
            col = QColor(text if i <= sc.section else muted)      # quella attuale: sottolineata nel colore
            if i > sc.section:
                col.setAlphaF(0.6)
            p.setPen(col)
            p.drawText(QPointF(x, y), n)
            if i == sc.section:
                p.fillRect(QRectF(x, y + px(10), tw, px(3)), acc)
            x += tw + gap
        # titolo e sottotitolo, scivolano dentro
        off = px(70) * (1 - a_in) * self._dir
        p.setOpacity(a_in)
        ft = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        ft.setPixelSize(max(14, int(px(58))))
        ft.setWeight(QFont.DemiBold)
        p.setFont(ft)
        p.setPen(text)
        ty = h * 0.20
        p.drawText(QRectF(off, ty, w, px(80)), Qt.AlignHCenter | Qt.AlignTop, skin.case(sc.title))
        if sc.sub:
            fs = QFont(theme.FONT_FAMILY)
            fs.setPixelSize(max(10, int(px(24))))
            p.setFont(fs)
            p.setPen(muted)
            p.drawText(QRectF(off, ty + px(82), w, px(40)), Qt.AlignHCenter | Qt.AlignTop, sc.sub)
        p.setOpacity(1.0)
        if sc.kind == "slider":
            self._paint_slider(p, sc, w, h, off, a_in, acc, text, muted)
        elif sc.kind == "test":
            self._paint_test(p, w, h, a_in, acc, text, muted)
        else:
            top = h * 0.40
            if sc.kind == "artscan":
                self._paint_artscan(p, w, h, a_in, acc, text, muted)
                top = h * 0.66
            elif sc.kind == "review":
                self._paint_review(p, w, h, a_in, acc, text, muted)
                top = h * 0.68
            if sc.kind == "scan":
                self._paint_scan(p, w, h, a_in, acc, text, muted)
                top = h * 0.55
            if sc.kind == "gamecheck":
                self._paint_gamecheck(p, w, h, a_in, acc, text, muted)
                top = h * 0.70
            if sc.kind == "stages":
                self._paint_stages(p, w, h, a_in, acc, text, muted)
                return
            hook = getattr(self, f"_paint_kind_{sc.kind}", None)     # schermate dell'installer (testo, avanzamento)
            if hook is not None:
                top = hook(p, w, h, a_in, acc, text, muted)
                if top is None:
                    return
            self._paint_cards(p, sc, w, h, top, t, acc, text, muted)
        if not (self._prompt is not None and self._prompt.active):     # la tastiera ha i suoi comandi
            self._paint_hints(p, sc, w, h, text, muted)

    def _paint_cards(self, p, sc, w, h, top, t, acc, text, muted):
        px = self._px
        # dentro i riquadri (colore delle superfici del tema) i testi del tema: sui temi chiari scuri,
        # non quelli chiari pensati per lo sfondo (bianco su grigio chiaro non si leggeva)
        text, muted = QColor(theme.TEXT), QColor(theme.MUTED)
        n = len(sc.options)
        if sc.wide:
            cw, ch = px(400), px(300)
        elif sc.options and sc.options[0].swatch or any(o.swatch for o in sc.options):
            cw, ch = px(190), px(190)
        else:
            cw, ch = px(300), px(220)
        gap = px(34)
        span = n * cw + (n - 1) * gap
        if span <= w - px(160):
            x0 = (w - span) / 2                         # stanno tutti: fermi e centrati
        else:
            x0 = w / 2 - cw / 2 - self._sel_f * (cw + gap)   # carosello: la scelta resta al centro
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(10, int(px(26))))
        f.setWeight(QFont.DemiBold)
        fs = QFont(theme.FONT_FAMILY)
        fs.setPixelSize(max(9, int(px(18))))
        r_ = px(theme.RADIUS * 2)
        for i, o in enumerate(sc.options):
            a = _ease_out((t - 0.05 * i) / 0.4)
            if a <= 0:
                continue
            x = x0 + i * (cw + gap)
            if x + cw < -px(40) or x > w + px(40):
                continue
            selected = i == self.sel
            grow = 1.0 + 0.06 * max(0.0, 1 - abs(self._sel_f - i))
            y = top + px(40) * (1 - a)
            rect = QRectF(x, y, cw, ch)
            rect = QRectF(rect.center().x() - cw * grow / 2, rect.center().y() - ch * grow / 2, cw * grow, ch * grow)
            p.setOpacity(a * (1.0 if selected else 0.78))
            bg = QColor(theme.SURFACE_2)
            bg.setAlpha(225)
            p.setPen(QPen(acc, px(4)) if selected else QPen(QColor(theme.BORDER), px(1.5)))
            p.setBrush(bg)
            p.drawRoundedRect(rect, r_, r_)
            inner = rect.adjusted(px(14), px(14), -px(14), -px(14))
            label_h = px(36) + (px(26) if o.sub else 0)
            art = QRectF(inner.x(), inner.y(), inner.width(), inner.height() - label_h - px(8))
            if self._anim(p, art, sc.key, o, selected, acc, text, muted):
                pass
            elif o.image is not None:
                img = o.image(int(art.width()), int(art.height()))
                if img is not None:
                    from PySide6.QtGui import QPainterPath
                    path = QPainterPath()
                    path.addRoundedRect(art, px(8), px(8))
                    p.save()
                    p.setClipPath(path)
                    p.drawImage(art, img)
                    if selected:                       # riflesso che scorre sull'anteprima scelta
                        from PySide6.QtGui import QLinearGradient
                        ph = (time.monotonic() * 0.45) % 1.6 - 0.3
                        gx = art.x() + art.width() * ph
                        lg = QLinearGradient(gx - art.width() * 0.25, art.y(), gx + art.width() * 0.25, art.bottom())
                        lg.setColorAt(0.0, QColor(255, 255, 255, 0))
                        lg.setColorAt(0.5, QColor(255, 255, 255, 60))
                        lg.setColorAt(1.0, QColor(255, 255, 255, 0))
                        p.fillRect(art, lg)
                    p.restore()
            elif o.swatch:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(o.swatch))
                d = min(art.width(), art.height()) * 0.8
                p.drawEllipse(art.center(), d / 2, d / 2)
            elif o.icon:
                s = int(min(art.width(), art.height()) * 0.62)
                pm = icons.pixmap(o.icon, (acc if selected else QColor(text)).name(), s)
                p.drawPixmap(QRectF(art.center().x() - s / 2, art.center().y() - s / 2, s, s), pm,
                             QRectF(pm.rect()))
            p.setFont(f)
            p.setPen(text)
            ly = inner.bottom() - label_h
            fmw = QFontMetricsF(f)
            p.drawText(QRectF(inner.x(), ly, inner.width(), px(36)), Qt.AlignHCenter | Qt.AlignVCenter,
                       fmw.elidedText(o.label, Qt.ElideRight, inner.width()))
            if o.sub:
                p.setFont(fs)
                p.setPen(muted)
                p.drawText(QRectF(inner.x(), ly + px(36), inner.width(), px(26)), Qt.AlignHCenter | Qt.AlignVCenter,
                           QFontMetricsF(fs).elidedText(o.sub, Qt.ElideRight, inner.width()))
        p.setOpacity(1.0)

    # --- anteprime animate dei riquadri: mostrano cosa cambia scegliendo
    def _anim(self, p, r, key, o, sel, acc, text, muted) -> bool:
        from PySide6.QtGui import QPainterPath
        t = time.monotonic()
        v = o.value
        u = min(r.width(), r.height()) / 100            # unità: un centesimo del lato corto
        c = r.center()
        dim = QColor(text)
        dim.setAlphaF(0.35)
        p.save()
        p.setOpacity(p.opacity() * (1.0 if sel else 0.85))
        try:
            if key == "motion":
                # mini dashboard: schede in alto e riquadri; la selezione passa da un riquadro all'altro col ritmo
                # dell'opzione (morbide: scivola piano · rapide: scatta · come lo stile: via di mezzo)
                dur = {"morbide": 0.6, "rapide": 0.12}.get(v, 0.3)
                step_t = 1.1
                n_t = 5
                k_ = int(t / step_t)
                f = min(1.0, (t - k_ * step_t) / dur)
                if v == "morbide":
                    e = f * f * (3 - 2 * f)
                elif v == "rapide":
                    e = 1 - (1 - f) ** 4
                else:
                    e = 1 - (1 - f) ** 3
                cur, prev = k_ % n_t, (k_ - 1) % n_t
                if cur == 0 and prev == n_t - 1:
                    pos = prev * (1 - e)                       # torna all'inizio scorrendo
                else:
                    pos = prev + (cur - prev) * e
                scr = QRectF(r.x() + 2 * u, r.y() + 2 * u, r.width() - 4 * u, r.height() - 4 * u)
                path = QPainterPath()
                path.addRoundedRect(scr, 6 * u, 6 * u)
                p.setClipPath(path)
                p.fillPath(path, QColor(theme.BG))
                # schede
                tab = int(k_ / n_t) % 3
                tw = scr.width() * 0.16
                for i in range(3):
                    tr = QRectF(scr.x() + 8 * u + i * (tw + 5 * u), scr.y() + 7 * u, tw, 5 * u)
                    p.fillRect(tr, QColor(text) if i == tab else dim)
                # riquadri che scorrono con la selezione
                tile_w, gap = scr.width() * 0.26, scr.width() * 0.04
                x0 = scr.x() + scr.width() * 0.12 - max(0.0, pos - 1.2) * (tile_w + gap)
                ty, th = scr.y() + scr.height() * 0.34, scr.height() * 0.5
                cols = ["#c0392b", "#2e86de", "#27ae60", "#8e44ad", "#d35400"]
                for i in range(n_t):
                    x = x0 + i * (tile_w + gap)
                    d = max(0.0, 1 - abs(pos - i))
                    grow = 1 + 0.12 * d
                    rr = QRectF(x + tile_w / 2 - tile_w * grow / 2, ty + th / 2 - th * grow / 2, tile_w * grow,
                                th * grow)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(cols[i]).darker(110 + int(60 * (1 - d))))
                    p.drawRoundedRect(rr, 4 * u, 4 * u)
                # cornice della selezione (si muove col ritmo scelto)
                sx = x0 + pos * (tile_w + gap)
                sel_r = QRectF(sx + tile_w / 2 - tile_w * 0.56, ty + th / 2 - th * 0.56, tile_w * 1.12, th * 1.12)
                p.setPen(QPen(acc, 2.5 * u))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(sel_r, 5 * u, 5 * u)
                return True
            if key == "gpu":
                ang = t * 2.4
                if not v:
                    ang = math.floor(ang * 10 / 2.4) * 2.4 / 10 * 1.0   # pochi fotogrammi: a scatti
                    ang = math.floor(t * 8) / 8 * 2.4
                p.setPen(QPen(dim, 2 * u))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 30 * u, 30 * u)
                p.setPen(Qt.NoPen)
                p.setBrush(acc if v else QColor(muted))
                p.drawEllipse(QPointF(c.x() + math.cos(ang) * 30 * u, c.y() + math.sin(ang) * 30 * u), 9 * u, 9 * u)
                if v:
                    for k_ in range(1, 6):                    # scia fluida
                        a2 = ang - k_ * 0.12
                        col = QColor(acc)
                        col.setAlphaF(0.5 - k_ * 0.09)
                        p.setBrush(col)
                        p.drawEllipse(QPointF(c.x() + math.cos(a2) * 30 * u, c.y() + math.sin(a2) * 30 * u),
                                      (9 - k_) * u, (9 - k_) * u)
                return True
            if key == "bg_mode":
                scr = QRectF(r.x() + 4 * u, r.y() + 4 * u, r.width() - 8 * u, r.height() - 8 * u)
                idx = int(t / 1.1) % 3
                cols = [QColor("#c0392b"), QColor("#2e86de"), QColor("#27ae60")]
                bg = QColor(cols[idx]).darker(160) if v == "gioco" else QColor(acc).darker(260)
                path = QPainterPath()
                path.addRoundedRect(scr, 6 * u, 6 * u)
                p.fillPath(path, bg)
                tw = scr.width() * 0.26
                for i in range(3):
                    tr = QRectF(scr.x() + scr.width() * 0.08 + i * (tw + scr.width() * 0.05), scr.bottom() - tw * 0.9,
                                tw, tw * 0.6)
                    p.setPen(QPen(QColor(255, 255, 255), 2 * u) if i == idx else Qt.NoPen)
                    p.setBrush(cols[i])
                    p.drawRoundedRect(tr, 3 * u, 3 * u)
                return True
            if key == "pad":
                body = QPainterPath()
                body.addRoundedRect(QRectF(c.x() - 44 * u, c.y() - 20 * u, 88 * u, 34 * u), 16 * u, 16 * u)
                for sx in (-1, 1):
                    g = QPainterPath()
                    g.addEllipse(QPointF(c.x() + sx * 30 * u, c.y() + 14 * u), 16 * u, 22 * u)
                    body = body.united(g)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.SURFACE_3))
                p.drawPath(body.simplified())
                fc = QPointF(c.x() + 26 * u, c.y() - 4 * u)
                lit = int(t / 0.5) % 4
                labels = {"xbox": "ABXY", "xbox360": "ABXY", "nintendo": "BAYX", "generico": "1234", "playstation": "ABXY"}[v]
                saved = (icons.PAD, icons.KEYBOARD, dict(icons.SWAP))
                icons.PAD, icons.KEYBOARD = (v if v in ("playstation", "xbox360") else "xbox"), False
                icons.SWAP.clear()
                for i, (dx, dy) in enumerate(((0, 1), (1, 0), (-1, 0), (0, -1))):
                    br = QRectF(fc.x() + dx * 10 * u - 6 * u, fc.y() + dy * 10 * u - 6 * u, 12 * u, 12 * u)
                    if i == lit:
                        p.setPen(Qt.NoPen)
                        p.setBrush(acc)
                        p.drawEllipse(br.center(), 9 * u, 9 * u)
                    if v in ("xbox", "xbox360", "playstation"):
                        icons.paint_button(p, br, "ABXY"[i])
                    else:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(theme.SURFACE_2).lighter(150))
                        p.drawEllipse(br)
                        f = QFont(theme.FONT_FAMILY)
                        f.setPixelSize(max(6, int(8 * u)))
                        f.setBold(True)
                        p.setFont(f)
                        p.setPen(text)
                        p.drawText(br, Qt.AlignCenter, labels[i])
                icons.PAD, icons.KEYBOARD = saved[0], saved[1]
                icons.SWAP.clear()
                icons.SWAP.update(saved[2])
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.SURFACE_2).lighter(140))
                p.drawEllipse(QPointF(c.x() - 26 * u, c.y() - 4 * u), 8 * u, 8 * u)
                return True
            if key in ("swap_ab", "swap_xy", "swap_ui"):
                pair = ("X", "Y") if key == "swap_xy" else ("A", "B")
                swap = bool(v)
                saved = (icons.KEYBOARD, dict(icons.SWAP))
                icons.KEYBOARD = False
                icons.SWAP.clear()
                s_ = 26 * u
                left = QRectF(c.x() - 30 * u - s_ / 2, c.y() - 8 * u - s_ / 2, s_, s_)      # in basso / a sinistra
                right = QRectF(c.x() + 30 * u - s_ / 2, c.y() - 8 * u - s_ / 2, s_, s_)
                if key == "swap_ui":
                    # la scritta a schermo: «A Conferma» o la lettera del tasto premuto davvero
                    ph = (t % 2.0) / 2.0
                    br = QRectF(c.x() - 34 * u, c.y() - 13 * u, s_, s_)
                    icons.paint_button(p, br, "B" if swap else "A")
                    f = QFont(theme.FONT_FAMILY)
                    f.setPixelSize(max(7, int(13 * u)))
                    p.setFont(f)
                    p.setPen(text)
                    p.drawText(QRectF(br.right() + 6 * u, br.y(), 50 * u, s_), Qt.AlignVCenter | Qt.AlignLeft,
                               "Conferma")
                    if ph < 0.3:
                        col = QColor(acc)
                        col.setAlphaF(1 - ph / 0.3)
                        p.setPen(QPen(col, 2 * u))
                        p.setBrush(Qt.NoBrush)
                        p.drawEllipse(br.center(), s_ * (0.6 + ph * 1.5), s_ * (0.6 + ph * 1.5))
                else:
                    # il tasto che conferma pulsa (a destra se invertiti)
                    conf = right if swap else left
                    ph = (t % 1.4) / 1.4
                    col = QColor(acc)
                    col.setAlphaF(max(0.0, 1 - ph))
                    p.setPen(QPen(col, 2.5 * u))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(conf.center(), s_ * (0.55 + ph * 0.6), s_ * (0.55 + ph * 0.6))
                    icons.paint_button(p, left, pair[0])
                    icons.paint_button(p, right, pair[1])
                    if key == "swap_ab":
                        f = QFont(theme.FONT_FAMILY)
                        f.setPixelSize(max(7, int(11 * u)))
                        p.setFont(f)
                        p.setPen(acc)
                        p.drawText(QRectF(conf.x() - 20 * u, conf.bottom() + 4 * u, conf.width() + 40 * u, 16 * u),
                                   Qt.AlignHCenter | Qt.AlignTop, "conferma")
                icons.KEYBOARD = saved[0]
                icons.SWAP.clear()
                icons.SWAP.update(saved[1])
                return True
            if key in ("ambient", "output"):
                n = 7
                bw = 7 * u
                x0 = c.x() - (n * bw + (n - 1) * 4 * u) / 2
                for i in range(n):
                    lvl = 0.15 if v is False else 0.35 + 0.65 * abs(math.sin(t * (2.1 + i * 0.37) + i))
                    hgt = 50 * u * lvl
                    p.setPen(Qt.NoPen)
                    p.setBrush(acc if v is not False else QColor(muted))
                    p.drawRoundedRect(QRectF(x0 + i * (bw + 4 * u), c.y() + 25 * u - hgt, bw, hgt), 2 * u, 2 * u)
                return True
            if key == "picture":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.SURFACE_3))
                p.drawEllipse(c, 36 * u, 36 * u)
                bob = math.sin(t * 2.2) * 3 * u
                if v == "qube":
                    brand.paint_cube(p, QPointF(c.x(), c.y() + bob), 40 * u, acc)
                else:
                    pm = icons.pixmap("users", QColor(text).name(), int(40 * u))
                    p.drawPixmap(QRectF(c.x() - 20 * u, c.y() - 20 * u + bob, 40 * u, 40 * u), pm, QRectF(pm.rect()))
                return True
            if key == "language":
                words = [GREET[v]] if GREET.get(v) else [w_ for w_ in GREET.values() if w_]
                i = int(t / 1.4) % len(words)
                ph = (t % 1.4) / 1.4
                a = min(1.0, ph / 0.2, (1 - ph) / 0.2) if len(words) > 1 else 1.0
                f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
                f.setPixelSize(max(9, int(26 * u)))
                f.setWeight(QFont.DemiBold)
                p.setFont(f)
                col = QColor(acc if sel else text)
                col.setAlphaF(a)
                p.setPen(col)
                p.drawText(r, Qt.AlignCenter, words[i])
                return True
            if key in ("library", "standalone"):
                tile = QRectF(c.x() - 26 * u, c.y() - 34 * u, 52 * u, 68 * u)
                p.setPen(QPen(dim, 1.5 * u))
                p.setBrush(QColor(theme.SURFACE_3))
                p.drawRoundedRect(tile, 5 * u, 5 * u)
                ph = (t % 2.4) / 2.4
                if v in ("auto", "add"):
                    from PySide6.QtGui import QLinearGradient
                    fill = min(1.0, ph * 1.6)
                    lg = QLinearGradient(tile.topLeft(), tile.bottomRight())
                    lg.setColorAt(0, QColor(acc).lighter(130))
                    lg.setColorAt(1, QColor(acc).darker(200))
                    path = QPainterPath()
                    path.addRoundedRect(tile, 5 * u, 5 * u)
                    p.save()
                    p.setClipPath(path)
                    p.fillRect(QRectF(tile.x(), tile.y(), tile.width(), tile.height() * fill), lg)
                    p.restore()
                    if v == "add":                       # il file .exe che entra nella libreria
                        f = QFont(theme.FONT_FAMILY)
                        f.setPixelSize(max(6, int(10 * u)))
                        f.setBold(True)
                        p.setFont(f)
                        p.setPen(text)
                        p.drawText(tile, Qt.AlignCenter, ".exe" if fill < 1 else "✓")
                elif v == "ask":
                    f = QFont(theme.FONT_FAMILY)
                    f.setPixelSize(max(8, int((24 + 4 * math.sin(t * 4)) * u)))
                    f.setBold(True)
                    p.setFont(f)
                    p.setPen(acc)
                    p.drawText(tile, Qt.AlignCenter, "?")
                elif v == "no":
                    p.setPen(text)
                    f = QFont(theme.FONT_FAMILY)
                    f.setPixelSize(max(8, int(22 * u)))
                    p.setFont(f)
                    p.drawText(tile, Qt.AlignCenter, "→")
                return True
            if key == "accent" and o.swatch:
                d = 34 * u * (1 + (0.08 * math.sin(t * 3) if sel else 0))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(o.swatch))
                p.drawEllipse(c, d, d)
                if sel:
                    ph = (t % 1.2) / 1.2
                    col = QColor(o.swatch)
                    col.setAlphaF(1 - ph)
                    p.setPen(QPen(col, 2 * u))
                    p.setBrush(Qt.NoBrush)
                    p.drawEllipse(c, d * (1 + ph * 0.5), d * (1 + ph * 0.5))
                return True
            if key in ("done", "pad_ready", "pad_done", "name"):
                bob = math.sin(t * 2) * 3 * u
                spin = 1 + 0.04 * math.sin(t * 3)
                if key == "pad_ready" and v == "adv":
                    pm = icons.pixmap("sliders", (acc if sel else QColor(text)).name(), int(50 * u))
                    p.drawPixmap(QRectF(c.x() - 25 * u, c.y() - 25 * u + bob, 50 * u, 50 * u), pm, QRectF(pm.rect()))
                elif key == "name" and v == "edit":
                    f = QFont(theme.FONT_FAMILY)
                    f.setPixelSize(max(8, int(24 * u)))
                    p.setFont(f)
                    p.setPen(text)
                    cur = "_" if int(t * 2) % 2 else " "
                    p.drawText(r, Qt.AlignCenter, "Abc" + cur)
                else:
                    brand.paint_cube(p, QPointF(c.x(), c.y() + bob), 56 * u * spin, acc)
                return True
            return False
        finally:
            p.restore()

    def _paint_slider(self, p, sc, w, h, off, a, acc, text, muted):
        px = self._px
        v = float(sc.get())
        frac = (v - sc.lo) / (sc.hi - sc.lo) if sc.hi > sc.lo else 0
        bw, bh = px(900), px(18)
        x, y = (w - bw) / 2 + off, h * 0.52
        p.setOpacity(a)
        p.setPen(Qt.NoPen)
        tr = QColor(theme.SURFACE_3)
        p.setBrush(tr)
        p.drawRoundedRect(QRectF(x, y, bw, bh), bh / 2, bh / 2)
        p.setBrush(acc)
        p.drawRoundedRect(QRectF(x, y, max(bh, bw * frac), bh), bh / 2, bh / 2)
        p.setBrush(QColor(255, 255, 255))
        p.drawEllipse(QPointF(x + bw * frac, y + bh / 2), px(22), px(22))
        f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        f.setPixelSize(max(12, int(px(64))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(text)
        p.drawText(QRectF(0, y + px(60), w, px(90)), Qt.AlignHCenter | Qt.AlignTop,
                   sc.fmt(v) if sc.fmt else f"{v:.2f}")
        p.setOpacity(1.0)

    def _paint_scan(self, p, w, h, a, acc, text, muted):
        px = self._px
        st = self.store
        n = len(st.games)
        cy = h * 0.43
        p.setOpacity(a)
        if st.importing:
            ang = (time.monotonic() * 360) % 360
            pen = QPen(acc, px(6))
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            r = px(26)
            p.drawArc(QRectF(w / 2 - px(220) - r, cy - r, 2 * r, 2 * r), int(-ang * 16), 270 * 16)
        f = QFont(theme.TITLE_FAMILY or theme.FONT_FAMILY)
        f.setPixelSize(max(12, int(px(44))))
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.setPen(text)
        msg = ("Cerco i tuoi giochi…  " + (str(n) if n else "")) if st.importing else \
            (f"{n} {'gioco trovato' if n == 1 else 'giochi trovati'}" if n else "Nessun gioco trovato, per ora")
        p.drawText(QRectF(0, cy - px(30), w, px(60)), Qt.AlignHCenter | Qt.AlignVCenter, msg)
        p.setOpacity(1.0)

    def _paint_test(self, p, w, h, a, acc, text, muted):
        from PySide6.QtGui import QLinearGradient, QPainterPath
        if self.key == "test":
            self._test_poll()
            if self.key != "test":
                return
        u = self._px(1.0)
        now = time.monotonic()
        cx, cy = w / 2, h * 0.63
        raw = self._test_state or (0, 0, 0, 0, 0, 0, 0)
        _b, lx, ly, lt, rt, rx, ry = raw
        p.setOpacity(a)
        A = QColor(acc)

        def P(x, y):
            return QPointF(cx + x * u, cy + y * u)

        def lit(name):
            t = self._lit.get(name)
            return 0.0 if t is None else max(0.0, 1 - (now - t) / 0.45)

        def tested(name):
            return name in self._pressed

        def mix(c1, c2, k):
            return QColor(int(c1.red() + (c2.red() - c1.red()) * k), int(c1.green() + (c2.green() - c1.green()) * k),
                          int(c1.blue() + (c2.blue() - c1.blue()) * k))

        base = QColor(theme.SURFACE_3).lighter(115)
        part = QColor(theme.SURFACE_2).lighter(125)
        done_c = mix(part, A, 0.35)

        def part_col(name, held=False):
            if held or lit(name) > 0:
                return mix(done_c, A, max(lit(name), 1.0 if held else 0.0))
            return done_c if tested(name) else part

        def mirrored(pts):
            """Contorno simmetrico: metà destra (curve) + la stessa rovesciata a sinistra."""
            path = QPainterPath(P(*pts[0]))
            segs = pts[1:]
            for i in range(0, len(segs), 3):
                path.cubicTo(P(*segs[i]), P(*segs[i + 1]), P(*segs[i + 2]))
            allp = [pts[0]] + segs
            rev = [(-x, y) for x, y in reversed(allp)]
            for i in range(1, len(rev), 3):
                path.cubicTo(P(*rev[i]), P(*rev[i + 1]), P(*rev[i + 2]))
            path.closeSubpath()
            return path

        # --- grilletti (analogici): dietro alle spalle, si riempiono quanto li premi
        fsm = QFont(theme.FONT_FAMILY)
        fsm.setPixelSize(max(7, int(15 * u)))
        fsm.setWeight(QFont.DemiBold)
        for name, sx, val in (("LT", -1, lt), ("RT", 1, rt)):
            tp = QPainterPath(P(sx * 175, -168))
            tp.cubicTo(P(sx * 178, -215), P(sx * 200, -248), P(sx * 255, -250))
            tp.cubicTo(P(sx * 310, -252), P(sx * 345, -225), P(sx * 350, -160))
            tp.closeSubpath()
            g = QLinearGradient(P(0, -250), P(0, -160))
            g.setColorAt(0, part.lighter(120))
            g.setColorAt(1, part.darker(120))
            p.setPen(QPen(QColor(0, 0, 0, 90), 1.5 * u))
            p.setBrush(g)
            p.drawPath(tp)
            lev = max(0.0, min(1.0, val / 255))
            if lev > 0.02 or tested(name):
                p.save()
                p.setClipPath(tp)
                top = -160 - 92 * (lev if lev > 0.02 else 1.0)
                fill = QColor(A) if lev > 0.02 else done_c
                p.fillRect(QRectF(P(sx * 360 if sx < 0 else 160, top), P(sx * 160 if sx < 0 else 360, -150))
                           .normalized(), fill)
                p.restore()
            p.setFont(fsm)
            p.setPen(text)
            p.drawText(QRectF(P(sx * 255 - 40, -238), P(sx * 255 + 40, -210)).normalized(), Qt.AlignCenter,
                       name + (f"  {round(lev * 100)}%" if lev > 0.02 else ""))
        # --- ombra e corpo
        right = [(0, -150), (90, -154), (170, -172), (250, -170), (330, -168), (388, -132), (408, -62),
                 (432, 20), (432, 122), (398, 200), (372, 252), (292, 266), (250, 228), (214, 194), (200, 122),
                 (160, 96), (112, 66), (60, 64), (0, 64)]
        body = mirrored(right)
        p.save()
        p.translate(0, 14 * u)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawPath(body)
        p.restore()
        g = QLinearGradient(P(0, -170), P(0, 260))
        g.setColorAt(0.0, base.lighter(118))
        g.setColorAt(0.45, base)
        g.setColorAt(1.0, base.darker(135))
        p.setPen(QPen(QColor(255, 255, 255, 28), 1.5 * u))
        p.setBrush(g)
        p.drawPath(body)
        # --- dorsali: fasce sottili lungo il bordo alto
        for name, sx in (("LB", -1), ("RB", 1)):
            bp = QPainterPath(P(sx * 170, -176))
            bp.cubicTo(P(sx * 250, -186), P(sx * 330, -180), P(sx * 384, -134))
            pen = QPen(QColor(0, 0, 0, 110), 26 * u)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawPath(bp)
            pen = QPen(part_col(name), 22 * u)
            pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen)
            p.drawPath(bp)
            p.setFont(fsm)
            p.setPen(text)
            p.drawText(QRectF(P(sx * 275 - 30, -194), P(sx * 275 + 30, -166)).normalized(), Qt.AlignCenter, name)

        # --- levette: pozzetto, cappuccio che segue la levetta, si accende premuta
        def stick(move, click, x, y, vx, vy, letter):
            c = P(x, y)
            p.setPen(QPen(QColor(0, 0, 0, 120), 2 * u))
            wg = QRadialGradient(c, 52 * u)
            wg.setColorAt(0, QColor(theme.BG).darker(130))
            wg.setColorAt(1, base.darker(150))
            p.setBrush(wg)
            p.drawEllipse(c, 52 * u, 52 * u)
            if tested(move):
                p.setPen(QPen(mix(base, A, 0.5), 2.5 * u))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(c, 48 * u, 48 * u)
            off = QPointF(vx / 32768 * 20 * u, -vy / 32768 * 20 * u)
            cc = c + off
            held = bool(self._test_state) and lit(click) > 0.8
            cap = part_col(click, held)
            cg = QRadialGradient(cc - QPointF(8 * u, 10 * u), 44 * u)
            cg.setColorAt(0, cap.lighter(135))
            cg.setColorAt(1, cap.darker(115))
            p.setPen(QPen(QColor(0, 0, 0, 120), 1.5 * u))
            p.setBrush(cg)
            p.drawEllipse(cc, 36 * u, 36 * u)
            p.setPen(QPen(QColor(0, 0, 0, 60), 2 * u))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(cc, 27 * u, 27 * u)
            p.setFont(fsm)
            p.setPen(text)
            ok = tested(move) and tested(click)
            p.drawText(QRectF(cc.x() - 20 * u, cc.y() - 12 * u, 40 * u, 24 * u), Qt.AlignCenter,
                       "✓" if ok else letter)
        stick("LSM", "LS", -230, -50, lx, ly, "L")
        stick("RSM", "RS", 118, 62, rx, ry, "R")
        # --- croce direzionale (un pezzo solo, si accende il braccio premuto)
        dc = P(-118, 62)
        arm, wid = 46 * u, 16 * u
        cross = QPainterPath()
        cross.addRoundedRect(QRectF(dc.x() - arm, dc.y() - wid, 2 * arm, 2 * wid), 5 * u, 5 * u)
        cross.addRoundedRect(QRectF(dc.x() - wid, dc.y() - arm, 2 * wid, 2 * arm), 5 * u, 5 * u)
        cross = cross.simplified()
        p.setPen(QPen(QColor(0, 0, 0, 110), 2 * u))
        p.setBrush(part)
        p.drawPath(cross)
        for name, dx, dy in (("UP", 0, -1), ("DOWN", 0, 1), ("LEFT", -1, 0), ("RIGHT", 1, 0)):
            seg = QRectF(dc.x() + (dx * (arm + wid) / 2 if dx else 0) - (wid if dy else (arm - wid) / 2),
                         dc.y() + (dy * (arm + wid) / 2 if dy else 0) - (wid if dx else (arm - wid) / 2),
                         2 * wid if dy else arm - wid, 2 * wid if dx else arm - wid)
            if lit(name) > 0 or tested(name):
                p.save()
                p.setClipPath(cross)
                p.fillRect(seg, part_col(name))
                p.restore()
            tri = seg.center() + QPointF(dx * 4 * u, dy * 4 * u)
            s_ = 6 * u
            from PySide6.QtGui import QPolygonF
            pts = [QPointF(tri.x() + dx * s_, tri.y() + dy * s_),
                   QPointF(tri.x() - dx * s_ + dy * s_, tri.y() - dy * s_ + dx * s_),
                   QPointF(tri.x() - dx * s_ - dy * s_, tri.y() - dy * s_ - dx * s_)]
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(text) if lit(name) > 0 else QColor(muted))
            p.drawPolygon(QPolygonF(pts))
        # --- View, Home, Start
        for name, x, kind in (("BACK", -72, "view"), ("START", 72, "menu")):
            r = QRectF(P(x - 17, -42), P(x + 17, -20))
            p.setPen(QPen(QColor(0, 0, 0, 110), 1.5 * u))
            p.setBrush(part_col(name))
            p.drawRoundedRect(r, 11 * u, 11 * u)
            p.setPen(QPen(text, 1.6 * u))
            p.setBrush(Qt.NoBrush)
            c = r.center()
            if kind == "view":                      # due finestrelle
                p.drawRect(QRectF(c.x() - 6 * u, c.y() - 4 * u, 8 * u, 6 * u))
                p.drawRect(QRectF(c.x() - 2 * u, c.y() - 1 * u, 8 * u, 6 * u))
            else:                                   # tre righe
                for k_ in (-3.5, 0, 3.5):
                    p.drawLine(QPointF(c.x() - 6 * u, c.y() + k_ * u), QPointF(c.x() + 6 * u, c.y() + k_ * u))
            p.setFont(fsm)
            p.setPen(muted)
            p.drawText(QRectF(r.x() - 20 * u, r.bottom() + 4 * u, r.width() + 40 * u, 20 * u), Qt.AlignHCenter,
                       "View" if kind == "view" else "Start")
        gc = P(0, -100)
        guide_ok = "GUIDE" in self._test_controls()
        gl = lit("GUIDE")
        if gl > 0 or tested("GUIDE"):
            halo = QRadialGradient(gc, 50 * u)
            hc = QColor(A)
            hc.setAlphaF(0.55 * max(gl, 0.4))
            halo.setColorAt(0, hc)
            halo.setColorAt(1, QColor(0, 0, 0, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(gc, 50 * u, 50 * u)
        p.setPen(QPen(QColor(255, 255, 255, 40) if not tested("GUIDE") else A, 2 * u))
        p.setBrush(part.darker(115))
        p.drawEllipse(gc, 27 * u, 27 * u)
        brand.paint_cube(p, gc, 30 * u, A if (tested("GUIDE") or gl > 0) else QColor(text),
                         1.0 if guide_ok else 0.35)
        p.setFont(fsm)
        p.setPen(muted)
        p.drawText(QRectF(gc.x() - 60 * u, gc.y() + 30 * u, 120 * u, 20 * u), Qt.AlignHCenter, "Home")
        # --- A B X Y in una conca
        fc = P(230, -50)
        p.setPen(Qt.NoPen)
        p.setBrush(base.darker(118))
        p.drawEllipse(fc, 84 * u, 84 * u)
        saved = icons.KEYBOARD
        icons.KEYBOARD = False                   # qui sempre i tasti del controller
        for name, dx, dy in (("A", 0, 1), ("B", 1, 0), ("X", -1, 0), ("Y", 0, -1)):
            r = QRectF(fc.x() + dx * 50 * u - 21 * u, fc.y() + dy * 50 * u - 21 * u, 42 * u, 42 * u)
            g_ = lit(name)
            if g_ > 0:
                c = QColor(A)
                c.setAlphaF(0.85 * g_)
                p.setPen(Qt.NoPen)
                p.setBrush(c)
                p.drawEllipse(r.center(), 30 * u, 30 * u)
            elif tested(name):
                p.setPen(QPen(mix(base, A, 0.6), 2.5 * u))
                p.setBrush(Qt.NoBrush)
                p.drawEllipse(r.center(), 25 * u, 25 * u)
            p.setOpacity(a * (1.0 if tested(name) or g_ > 0 else 0.6))
            icons.paint_button(p, r, name)
            p.setOpacity(a)
        icons.KEYBOARD = saved
        # cosa manca
        need = self._test_controls()
        left = [c for c in need if c not in self._pressed]
        fm_ = QFont(theme.FONT_FAMILY)
        fm_.setPixelSize(max(9, int(24 * u)))
        fm_.setWeight(QFont.DemiBold)
        p.setFont(fm_)
        y = cy + 285 * u
        if not self.owner.has_pad():
            msg, col = "", muted
        elif not left:
            msg, col = "Funziona tutto! Premi A per continuare", acc
        else:
            names = [TEST_NAMES[c] for c in left]
            msg = f"Da provare ({len(left)}): " + ", ".join(names[:5]) + ("…" if len(names) > 5 else "")
            col = muted
        p.setPen(col)
        p.drawText(QRectF(0, y, w, 34 * u), Qt.AlignHCenter | Qt.AlignTop, msg)
        if left and self.owner.has_pad() and now - self._t_in > 20:
            fs = QFont(theme.FONT_FAMILY)
            fs.setPixelSize(max(8, int(18 * u)))
            p.setFont(fs)
            p.setPen(muted)
            p.drawText(QRectF(0, y + 36 * u, w, 30 * u), Qt.AlignHCenter | Qt.AlignTop,
                       "Un tasto non risponde? Tieni premuto Start per 2 secondi o premi Invio sulla tastiera per andare avanti")
        p.setOpacity(1.0)

    def _paint_hints(self, p, sc, w, h, text, muted):
        px = self._px
        if sc.kind == "test":
            items = []
        elif sc.kind == "slider":
            items = [("A", "Continua"), ("B", "Indietro")] if self.history else [("A", "Continua")]
        else:
            items = [("A", "Conferma")] + ([("B", "Indietro")] if self.history else [])
        if not items:
            return
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(9, int(px(22))))
        p.setFont(f)
        fm = QFontMetricsF(f)
        s = px(34)
        widths = [s + px(10) + fm.horizontalAdvance(t) for _, t in items]
        x = (w - sum(widths) - px(40) * (len(items) - 1)) / 2
        y = h - px(90)
        for (g, t), wd in zip(items, widths):
            icons.paint_button(p, QRectF(x, y, s, s), g)
            p.setPen(muted)
            p.drawText(QRectF(x + s + px(10), y, wd, s), Qt.AlignVCenter | Qt.AlignLeft, t)
            x += wd + px(40)


# --------------------------------------------------------------------------- controller nuovo
class PadSetup(QWidget):
    """Configurazione di un controller mai collegato prima: tipo, A↔B, X↔Y, prova. Copre qView finché non si
    preme «Fatto»; poi il controller è conosciuto e non si chiede più."""
    closed = Signal()

    def __init__(self, big: QWidget, devs: list[dict]):
        super().__init__(big)
        self.big = big
        self.ctl = big.ctl
        self.devs = devs
        self.setFocusPolicy(Qt.StrongFocus)
        self._finished = False
        self.found = [d["name"] for d in devs]
        self.non_xinput = any(not d.get("xinput") for d in devs)
        self.pad_chosen = False
        kind = pad_kind(devs[0]) if devs else ""
        if kind and kind != self.ctl.settings.controller_type:
            self.ctl.update_settings(controller_type=kind)
        self.view = Wizard(self, pad_only=True)

    def has_pad(self) -> bool:
        return True

    def start(self):
        self.setGeometry(self.parentWidget().rect())
        self.view.setGeometry(self.rect())
        self.show()
        self.raise_()
        self.view.show()
        self.view.setFocus()
        sounds.play("enter")
        log.info("Controller nuovo: configurazione di %s", ", ".join(self.found))

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.view.setFocus()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.view.setGeometry(self.rect())

    def complete(self, _changes: dict):
        if self._finished:
            return
        self._finished = True
        known = list(self.ctl.settings.known_pads or [])
        known += [d["guid"] for d in self.devs if d["guid"] not in known]
        self.ctl.update_settings(known_pads=known)
        log.info("Controller nuovo: configurazione completata")
        self.hide()
        self.closed.emit()
        self.deleteLater()
