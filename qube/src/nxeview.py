"""Vista NXE (stile "Canali"): niente griglia di riquadri. I canali stanno uno sopra l'altro come
in uno schedario (su/giù li fa girare); il canale aperto mostra le sue schede in fila, la prima grande e
di fronte, le altre dritte e più piccole in fila verso destra.

I canali e il loro ordine si scelgono in Impostazioni › Sistema › Aspetto › Canali della dashboard
(settings.nxe_channels); la misura delle schede in "Schede della dashboard" (settings.nxe_card_size).
"""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QPen, QColor, QFont, QFontMetricsF, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QWidget

import math
import skin
import sounds
import theme
from tiles import Tile, paint_tile

CHANNELS = {  # chiave: nome del canale (minuscolo, come sulla NXE); niente "home": i canali sono già la home
    "library": "i miei giochi", "music": "musica", "tv": "le mie app",
    "perf": "prestazioni", "settings": "impostazioni",
}
DEFAULT = ["library", "music", "tv", "perf", "settings"]
SIZES = {"piccole": 0.34, "medie": 0.42, "grandi": 0.5}
ASPECT = {"friends": 0.8}


def channels(settings) -> list[str]:
    chosen = [k for k in (getattr(settings, "nxe_channels", None) or DEFAULT) if k in CHANNELS]
    return chosen or ["library"]


def enabled(settings) -> bool:
    """Dashboard a canali: scelta a parte dal tema (Aspetto › Dashboard), "come lo stile" = solo con NXE."""
    lay = getattr(settings, "dashboard_layout", "")
    return lay == "canali" or (lay not in ("canali", "schede") and theme.STYLE == "nxe")



def _smooth(t: float) -> float:
    """Curva morbida 0..1 (smoothstep), fuori dall'intervallo resta ferma ai bordi."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class NXELogo(QWidget):
    """Il cubo di Qube in basso a destra, dove sulla NXE c'era la sfera Xbox. Attorno gli girano piano dei
    cubetti su un'orbita inclinata (davanti e dietro al cubo); mentre Qube carica qualcosa (copertine,
    importazione, immagini online) il cubo saltella; mentre suona la musica il cubo diventa una nota.
    Sta sopra tutta qView (con i canali non sparisce mai, in nessuna sezione). Senza timer quando è nascosto."""
    N = 7
    PERIOD = 16.0           # secondi per un giro dei cubetti

    def __init__(self, host, dash):
        super().__init__(host)
        self.host = host
        self.dash = dash
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        from PySide6.QtCore import QElapsedTimer, QTimer
        self._t = QElapsedTimer()
        self._t.start()
        self._timer = QTimer(self, interval=33, timeout=self.update)
        self._hop = 0.0         # fase del salto (0 = fermo a terra)
        self._last = 0.0

    def px(self, n):
        return self.dash.px(n)

    def place(self):
        win = self.host
        w, h = self.px(330), self.px(230)
        cx = win.width() * 0.905
        cy = win.height() * 0.80 - self.px(46)
        self.setGeometry(int(cx - w / 2), int(cy - h * 0.6), w, h)
        self.raise_()

    def showEvent(self, e):
        self._timer.start()
        self.place()

    def hideEvent(self, e):
        self._timer.stop()

    def loading(self) -> bool:
        import covers
        st = self.dash.ctl.store
        return bool(covers.pending() or getattr(st, "_art_running", False) or getattr(st, "importing", False))

    def _music(self) -> bool:
        try:
            return bool(self.dash.ctl.music.playing)
        except Exception:                        # noqa: BLE001  (lettore non ancora pronto)
            return False

    def _note(self, size: int, dpr: float):
        """Nota musicale piena, verde come il cubo, con la stessa luce dall'alto."""
        from PySide6.QtGui import QPixmap, QPainterPath, QLinearGradient
        key = (size, dpr, theme.ACCENT)
        if getattr(self, "_note_key", None) == key:
            return self._note_pm
        pm = QPixmap(int(size * dpr), int(size * dpr))
        pm.fill(Qt.transparent)
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        s = float(size)
        path = QPainterPath()
        path.addEllipse(QRectF(s * 0.12, s * 0.64, s * 0.34, s * 0.26))       # testa sinistra
        path.addEllipse(QRectF(s * 0.56, s * 0.56, s * 0.34, s * 0.26))       # testa destra
        stems = QPainterPath()
        stems.addRect(QRectF(s * 0.38, s * 0.14, s * 0.08, s * 0.64))
        stems.addRect(QRectF(s * 0.82, s * 0.06, s * 0.08, s * 0.64))
        beam = QPainterPath()
        beam.moveTo(s * 0.38, s * 0.14)
        beam.lineTo(s * 0.90, s * 0.06)
        beam.lineTo(s * 0.90, s * 0.22)
        beam.lineTo(s * 0.38, s * 0.30)
        beam.closeSubpath()
        shape = path.united(stems).united(beam)
        acc = QColor(theme.ACCENT) if QColor(theme.ACCENT).hsvSaturation() > 60 else QColor("#7ab929")
        g = QLinearGradient(0, 0, 0, s)
        g.setColorAt(0, acc.lighter(135))
        g.setColorAt(1, acc.darker(125))
        p.setPen(QPen(acc.darker(160), max(1.0, s / 40)))
        p.setBrush(g)
        p.drawPath(shape)
        p.end()
        self._note_key, self._note_pm = key, pm
        return pm

    lent = False            # il cubo e i cubetti sono «prestati» alla pagina del gioco (diventano il banner)

    def center(self) -> QPointF:
        """Centro del cubo, in coordinate globali (da qui parte il cubo che diventa il banner del gioco)."""
        return QPointF(self.mapToGlobal(QPointF(self.width() / 2, self.height() * 0.6).toPoint()))

    def cube_size(self) -> float:
        return self.px(74)

    def paintEvent(self, e):
        import math
        import icons
        from PySide6.QtGui import QRadialGradient
        if self.lent:
            self._back_t = self._t.elapsed() / 1000.0
            return
        t = self._t.elapsed() / 1000.0
        dt, self._last = t - self._last, t
        # salto: continua finché carica, poi finisce il salto in corso e si ferma a terra
        if self.loading() or 0.0 < self._hop < 1.0:
            self._hop = (self._hop + dt / 0.62) % 1.0 if self.loading() else min(1.0, self._hop + dt / 0.62)
            if not self.loading() and self._hop >= 1.0:
                self._hop = 0.0
        lift = math.sin(math.pi * self._hop) if self._hop else 0.0
        squash = 1.0 - 0.12 * max(0.0, 1.0 - self._hop * 8) if self._hop else 1.0   # schiacciato allo stacco
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        dpr = self.devicePixelRatioF()
        W, H = self.width(), self.height()
        s = self.px(74)
        cx, ground = W / 2, H * 0.6 + s * 0.42
        rx, ry = s * 1.75, s * 0.42
        # ombra sul pavimento: si stringe quando il cubo sale
        sh = QRadialGradient(QPointF(cx, ground), s * 0.7)
        sh.setColorAt(0, QColor(40, 46, 52, int(90 * (1 - 0.6 * lift))))
        sh.setColorAt(1, QColor(40, 46, 52, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(sh)
        k = 1 - 0.35 * lift
        p.drawEllipse(QPointF(cx, ground), s * 0.75 * k, s * 0.2 * k)
        orbit = []
        for i in range(self.N):
            a = 2 * math.pi * (i / self.N + t / self.PERIOD)
            depth = math.sin(a)                       # -1 dietro, +1 davanti
            x = cx + math.cos(a) * rx
            y = H * 0.6 + depth * ry - s * 0.05 + math.sin(t * 1.7 + i) * s * 0.06
            orbit.append((depth, x, y, i))
        def cubelet(depth, x, y, i):
            size = s * (0.26 + 0.14 * (depth + 1) / 2) * (1.0 if i % 3 else 0.75)
            p.setOpacity(0.45 + 0.55 * (depth + 1) / 2)
            pm = icons.pixmap("cube", size=max(4, int(size)), dpr=dpr)
            p.drawPixmap(QRectF(x - size / 2, y - size / 2, size, size), pm, QRectF(pm.rect()))
            p.setOpacity(1.0)
        for o in sorted(orbit):
            if o[0] < 0:
                cubelet(*o)
        # il cubo (una nota mentre suona la musica)
        cs = s
        top = H * 0.6 - cs / 2 - lift * s * 0.55
        pm = self._note(int(cs), dpr) if self._music() else icons.pixmap("cube", size=int(cs), dpr=dpr)
        p.drawPixmap(QRectF(cx - cs / 2 / squash ** 0.5, top + cs * (1 - squash), cs / squash ** 0.5, cs * squash),
                     pm, QRectF(pm.rect()))
        for o in sorted(orbit):
            if o[0] >= 0:
                cubelet(*o)


# schede che non cambiano una volta disegnate con la loro immagine (le altre mostrano dati dal vivo)
STATIC_KINDS = {"game", "feature", "album", "mix", "playlist", "artist", "action", "storeitem", "group"}


class NXEView(QWidget):
    def __init__(self, dash):
        super().__init__(dash)
        self.dash = dash
        self.k = dash.k
        self.keys = channels(dash.ctl.settings)
        self.home = 0
        self.ch = self.home
        self.idx: dict[str, int] = {}
        self.cards: dict[str, list[Tile]] = {}
        self._cache: dict = {}
        self._ch_f = float(self.ch)
        self._idx_f = 0.0
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        # un solo orologio: canale e scheda inseguono l'obiettivo da dove sono, anche se cambia a metà
        from PySide6.QtCore import QElapsedTimer, QTimer
        self._clock = QElapsedTimer()
        self._motion = QTimer(self, interval=15, timerType=Qt.PreciseTimer, timeout=self._motion_step)
        import covers
        covers.events().changed.connect(self._art_arrived)
        self._art_timer = QTimer(self, interval=40, timeout=self._art_tick)   # disegno animato della scheda scelta
        self._art_timer.start()

    def _art_tick(self):
        if not self.isVisible():
            return
        import tileart
        cards = self.cards.get(self.keys[self.ch]) if self.keys else None
        i = self.idx.get(self.keys[self.ch], 0) if self.keys else 0
        if cards and 0 <= i < len(cards) and tileart.animated(cards[i]):
            self.update()

    def _art_arrived(self, *_):
        # le schede di giochi e album disegnate col segnaposto non sono in cache (vedi _pixmap): restano quelle
        # complete. Prima a ogni copertina arrivata si buttavano e ridisegnavano tutte, anche mentre si scorreva.
        # Quelle con dati dal vivo (meteo, amici, musica…) si ridisegnano come prima
        for ck in [c for c in self._cache if c[-1]]:
            self._cache.pop(ck, None)
        if self.isVisible():
            self.update()

    def _kick(self):
        if not self._motion.isActive():
            self._clock.start()
            self._motion.start()

    def _motion_step(self):
        import math
        dt = min(0.05, max(0.001, self._clock.restart() / 1000.0))
        k = 1 - math.exp(-dt / (0.075 * (1.15 if theme.MOTION == "morbide" else 0.6)))
        busy = False
        for name, target in (("_ch_f", float(self.ch)), ("_idx_f", float(self.idx.get(self.keys[self.ch], 0)))):
            v = getattr(self, name)
            if abs(target - v) < 0.002:
                setattr(self, name, target)
            else:
                setattr(self, name, v + (target - v) * k)
                busy = True
        self.update()
        if not busy:
            self._motion.stop()

    def px(self, n: float) -> float:
        return n * self.k

    # ------------------------------------------------------------------ contenuto dei canali
    def _build(self, key: str) -> list[Tile]:
        d = self.dash
        if key == "music":
            out = [Tile("m:open", "action", title="La mia musica", subtitle="Album, artisti, playlist e dischi",
                        icon="music", action=lambda: d.leave_nxe("music")),
                   Tile("m:play", "action", title="Riproduci / pausa", subtitle="Tutta la libreria, in ordine casuale",
                        icon="play", action=lambda: d.window()._toggle_music())]
            return out
        if key == "settings":
            # poche voci, le più usate; tutto il resto in «Tutte le impostazioni» (la scheda completa)
            import hubui
            order = ["profile", "appearance", "display", "audio", "controller"]
            out = [hubui._item_tile(d, it) for it in order if it in hubui.SECTION_INFO]
            out.append(Tile("set:all", "action", title="Tutte le impostazioni",
                            subtitle="Rete, giochi, avvio, TV, meteo, sistema…", icon="sliders",
                            action=lambda: d.leave_nxe("settings")))
            return out
        if key == "store":
            import qstore
            out = [Tile("si:" + it.key, "storeitem", title=it.name, subtitle=it.desc, data=it)
                   for it in qstore.items("themes")]
            for cat, title, icon in qstore.STORE_CATEGORIES + qstore.CATEGORIES[1:]:
                out.append(Tile("sc:" + cat, "action", title=title, subtitle="Apri lo Store", icon=icon,
                                action=lambda c=cat: d.open_store(c)))
            return out
        try:
            # i miei giochi: sempre tutti, con Minecraft in una voce sola (anche se la Libreria è filtrata)
            tiles = d._builder(key, "all")(2) if key == "library" else d._builder(key)(2)
        except Exception as e:                       # noqa: BLE001
            import log
            log.warning("Vista NXE: canale %s non costruito: %s", key, e)
            return []
        out = sorted((t for t in tiles if t.kind not in ("navrow",)), key=lambda t: (t.col, t.row))
        if key == "library":
            out = self._library_channel(out)
        return out

    RECENT = 5

    def _library_channel(self, tiles: list[Tile]) -> list[Tile]:
        """I miei giochi (la «home» della vista NXE): l'ultimo gioco grande, poi i 5 più recenti, poi la
        libreria completa. Mai giocato niente: i giochi aggiunti per ultimi."""
        feature = next((t for t in tiles if t.kind == "feature"), None)
        games = [t for t in tiles if t.kind == "game" and t.game is not None]
        if feature is None and games:
            feature = games.pop(0)
        rest = [t for t in games if feature is None or t.game is not feature.game]
        played = sorted((t for t in rest if t.game.last_played > 0), key=lambda t: -t.game.last_played)
        others = sorted((t for t in rest if t.game.last_played <= 0), key=lambda t: -(t.game.added or 0))
        out = ([feature] if feature is not None else []) + (played + others)[:self.RECENT]
        count = len(rest) + (1 if feature is not None else 0)
        out.append(Tile("lib:all", "action", title="Libreria completa",
                        subtitle=f"Tutti i giochi · {count}" if count else "Aggiungi i tuoi giochi",
                        icon="library", action=lambda: self.dash.leave_nxe("library")))
        return out

    def channel_tiles(self, key: str) -> list[Tile]:
        if key not in self.cards:
            self.cards[key] = self._build(key)
        return self.cards[key]

    def reload(self, key: str | None = None):
        for k in ([key] if key else list(self.cards)):
            self.cards.pop(k, None)
        self._cache.clear()
        self.update()

    def current(self) -> Tile | None:
        key = self.keys[self.ch]
        tiles = self.channel_tiles(key)
        i = self.idx.get(key, 0)
        return tiles[i] if 0 <= i < len(tiles) else None

    def announce(self):
        """Nome e dettagli in basso, sfondo del gioco: come quando si sceglie un riquadro."""
        self.dash._current_changed(self.current())

    # ------------------------------------------------------------------ comandi
    def keyPressEvent(self, e):
        k = e.key()
        key = self.keys[self.ch]
        n = len(self.channel_tiles(key))
        if k in (Qt.Key_Up, Qt.Key_Down):
            self.go_channel(self.ch + (-1 if k == Qt.Key_Up else 1))
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E):
            # LB/RB: alla prima / all'ultima scheda del canale (i canali si cambiano con su e giù)
            i = 0 if k in (Qt.Key_PageUp, Qt.Key_Q) else n - 1
            if n and i != self.idx.get(key, 0):
                self._move_card(key, i)
            else:
                sounds.play("edge")
        elif k in (Qt.Key_Left, Qt.Key_Right):
            i = self.idx.get(key, 0) + (-1 if k == Qt.Key_Left else 1)
            if 0 <= i < n:
                self._move_card(key, i)
            else:
                sounds.play("edge")                  # prima o ultima tessera del canale
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            t = self.current()
            if t is not None:
                if not self.dash._can_activate(t):
                    sounds.play("blocked")          # tessera solo da guardare
                    return
                if not t.key.startswith("sc:"):
                    sounds.play("enter")            # anche lo Store: niente suono di apertura suo
                self.dash._activate(t)
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            if self.ch != self.home:
                sounds.play("back")
                self.go_channel(self.home)
            elif self.idx.get(key, 0):
                sounds.play("back")
                self._move_card(key, 0)
        else:
            super().keyPressEvent(e)

    def go_channel(self, c: int):
        if not (0 <= c < len(self.keys)) or c == self.ch:
            if c != self.ch:
                sounds.play("edge")                  # primo o ultimo canale
            return
        sounds.play("move")                      # NXE: niente suono di cambio scheda tra i canali
        self.ch = c
        self._idx_f = float(self.idx.get(self.keys[c], 0))
        self._kick()
        self.announce()

    def _move_card(self, key: str, i: int):
        sounds.play("move")
        self.idx[key] = i
        self._kick()
        self.announce()

    def wheelEvent(self, e):
        dy = e.angleDelta().y()
        if dy:
            self.go_channel(self.ch + (-1 if dy > 0 else 1))

    # ------------------------------------------------------------------ disegno
    def _card_size(self, key: str) -> tuple[float, float]:
        f = SIZES.get(getattr(self.dash.ctl.settings, "nxe_card_size", "medie"), SIZES["medie"])
        h = self.height() * f
        w = h * ASPECT.get(key, 16 / 9)
        if w > self.width() * 0.42:
            w = self.width() * 0.42
            h = w / ASPECT.get(key, 16 / 9)
        return w, h

    def _pixmap(self, key: str, t: Tile, w: float, h: float, sel: bool) -> QPixmap:
        import covers
        dpr = self.devicePixelRatioF()
        if self.__dict__.get("_cache_gen") != covers.generation():     # immagini cambiate (scelte, scaricate…)
            self._cache.clear()
            self._cache_gen = covers.generation()
        ck = (key, t.key, int(w), int(h), sel, dpr, t.kind not in STATIC_KINDS)     # ultimo: dati dal vivo
        pm = self._cache.get(ck)
        if pm is None:
            misses = covers.misses()
            m = self._margin(h)                   # spazio per l'alone della selezione: mai tagliato a squadra
            pm = QPixmap(int((w + 2 * m) * dpr) + 2, int((h + 2 * m) * dpr) + 2)
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            lp = max(11, int(h * 0.075))
            music = self.dash.boards["home"].music if key == "home" else None
            q.setRenderHint(QPainter.Antialiasing)
            paint_tile(q, QRectF(m, m, w, h), t, False, sel, lp, dpr, music)
            q.end()
            if len(self._cache) > 160:
                self._cache.clear()
            import tileart
            # la scheda scelta col disegno animato si ridisegna sempre; quella disegnata col segnaposto
            # (copertina ancora in arrivo da un thread) si ridisegna quando arriva
            if not (sel and tileart.animated(t)) and covers.misses() == misses:
                self._cache[ck] = pm
        return pm

    def _margin(self, h: float) -> float:
        import skin
        return max(self.px(14), h * 0.07, skin.shadow_extent(max(11, int(h * 0.075))))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        H = self.height()
        w, h = self._card_size(self.keys[self.ch])
        cy = self.px(70) + self.px(64) + h / 2           # centro delle schede del canale aperto
        # gli altri canali sono solo nomi, sopra e sotto, come uno schedario che gira
        top = cy - h / 2 - self.px(36) - self.px(64)     # linea del titolo grande
        below = cy + h / 2 + self.px(80)                  # primo nome sotto le schede
        step = self.px(50)
        for c, key in enumerate(self.keys):
            rel = c - self._ch_f
            if abs(rel) < 0.5 or abs(rel) > 3.4:
                continue
            if rel < 0:
                if rel < -1.4:
                    continue
                y = top - self.px(16) + (rel + 1) * self.px(60)
            else:
                y = below + (rel - 1) * step
            a = max(0.0, 1.0 - (abs(rel) - 0.5) / 3.0)
            # il canale che esce dal centro non compare di colpo: il nome si accende mentre si allontana
            a *= _smooth((abs(rel) - 0.5) / 0.35)
            if c == self.ch:
                a *= 1.0 - _smooth((1.0 - abs(rel)) / 0.2)
            p.save()
            p.setOpacity(0.5 * a)
            f = self._title_font(self.px(34), False)
            p.setFont(f)
            fm = QFontMetricsF(f)
            if rel < 0:                                  # il nome sopra non esce mai dal bordo in alto
                y = max(y, fm.ascent() + self.px(6))
            p.setPen(self._ink(rel < 0))
            p.drawText(QPointF(self.px(80), y), CHANNELS[key])
            # solo il canale sopra e quello sotto: le sue schede in miniatura accanto al nome, centrate sulle
            # lettere; entrano una dopo l'altra scivolando e sfumando, ed escono allo stesso modo
            show = _smooth((abs(rel) - 0.6) / 0.4) * _smooth((1.6 - abs(rel)) / 0.4)
            if c == self.ch:                             # il canale che arriva al centro diventa le schede grandi:
                show *= 1.0 - _smooth((1.0 - abs(rel)) / 0.2)   # nome e miniature sfumano subito
            if show > 0.01:
                cw, ch = self._card_size(key)
                th = fm.capHeight() * 2.1
                tw = th * cw / ch
                mid = y - fm.capHeight() / 2
                x = self.px(80) + fm.horizontalAdvance(CHANNELS[key]) + self.px(30)
                gap = self.px(12)
                for n, t in enumerate(self.channel_tiles(key)[:10]):
                    if x + tw > self.width() - self.px(40):
                        break
                    k = _smooth(show * 1.6 - n * 0.12)   # a cascata, da sinistra
                    if k > 0.01:
                        pm = self._pixmap(key, t, cw, ch, False)
                        m, dpr = self._margin(ch), pm.devicePixelRatio()
                        r = QRectF(x - (1 - k) * self.px(24), mid - th / 2, tw, th)
                        p.setOpacity(0.85 * k * min(1.0, a * 1.4))
                        p.drawPixmap(r, pm, QRectF(m * dpr, m * dpr, cw * dpr, ch * dpr))
                    x += tw + gap
            p.restore()
        cur_rel = self.ch - self._ch_f
        self._paint_channel(p, self.keys[self.ch], cy + cur_rel * h * 0.35, 1.0 - min(1.0, abs(cur_rel)) * 0.6)

    def _ink(self, on_sky: bool) -> QColor:
        """Colore dei nomi: bianco sul cielo verde della NXE, il colore del tema altrove."""
        return QColor("#ffffff") if on_sky and skin.nxe() else QColor(theme.TEXT)

    def _title_font(self, size: float, bold: bool) -> QFont:
        f = theme.font_px(int(size), QFont.DemiBold if bold else QFont.Light)
        f.setFamily(theme.TITLE_FAMILY)
        return f

    def _paint_neighbor(self, p: QPainter, key: str, y: float, rel: float):
        a = max(0.0, 1.0 - (abs(rel) - 0.5) / 1.9)
        s = 0.42
        w, h = self._card_size(key)
        w, h = w * s, h * s
        x0 = self.px(80)
        p.save()
        p.setOpacity(0.55 * a)
        p.setFont(self._title_font(self.px(30), False))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QPointF(x0, y - h / 2 - self.px(10)), CHANNELS[key])
        x = x0
        for t in self.channel_tiles(key)[:8]:
            if x > self.width():
                break
            p.drawPixmap(QRectF(x, y - h / 2, w, h).toRect(), self._pixmap(key, t, w, h, False))
            x += w + self.px(14)
        p.restore()

    def _tile_w(self, t, w: float, h: float) -> float:
        """Larghezza della scheda: per i giochi quella dell'immagine (proporzioni tra 4:3 e 2,2:1)."""
        if t.kind not in ("game", "feature") or t.game is None:
            return w
        import badges
        import covers
        a = covers.tile_aspect(t.game)
        if badges.style_for(t.game) is not None:
            # con la fascia sopra la tessera resta alta uguale e si stringe: la copertina, sotto la fascia,
            # tiene le sue proporzioni e non perde niente (16:9 con la fascia al 21% diventa circa 4:3)
            from PySide6.QtCore import QRectF
            img_h = h - badges.height(QRectF(0, 0, w, h))
            return max(h * 0.9, min(img_h * (max(4 / 3, min(2.2, a)) if a else w / h), self.width() * 0.5))
        if not a:
            return w
        a = max(4 / 3, min(2.2, a))
        return min(h * a, self.width() * 0.5)

    def _paint_channel(self, p: QPainter, key: str, y: float, alpha: float):
        tiles = self.channel_tiles(key)
        w, h = self._card_size(key)
        x0 = self.px(80)
        # nome del canale, grande e sottile, sopra le schede
        p.save()
        p.setOpacity(alpha)
        f = self._title_font(self.px(58), False)
        p.setFont(f)
        if skin.nxe():                                   # ombra leggera sotto il bianco, come sulla NXE
            p.setPen(QColor(0, 0, 0, 60))
            p.drawText(QPointF(x0 - self.px(4) + self.px(2), y - h / 2 - self.px(36) + self.px(2)), CHANNELS[key])
        p.setPen(self._ink(True))
        p.drawText(QPointF(x0 - self.px(4), y - h / 2 - self.px(36)), CHANNELS[key])
        if not tiles:
            p.setFont(theme.font_px(int(self.px(20))))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QPointF(x0, y), "Ancora niente qui")
            p.restore()
            return
        cur = self.idx.get(key, 0)
        fi = self._idx_f if key == self.keys[self.ch] else float(cur)
        small = 0.6                                      # le schede dopo la prima: dritte, più piccole, in fila
        g = self.px(22)
        floor_y = y + h / 2
        # ogni scheda di un gioco prende le proporzioni della sua immagine (mai tagliata), tra 4:3 e 2,2:1
        ws = [self._tile_w(t, w, h) for t in tiles]

        def layout(c: int) -> list:
            out = [None] * len(tiles)
            x = x0
            for i in range(c, len(tiles)):
                sc = 1.0 if i == c else small
                out[i] = (x, sc)
                x += ws[i] * sc + g
            x = x0
            for i in range(c - 1, -1, -1):                # le passate: a sinistra, piccole
                x -= ws[i] * small + g
                out[i] = (x, small)
            return out
        c0 = max(0, min(len(tiles) - 1, int(math.floor(fi))))
        c1 = min(len(tiles) - 1, c0 + 1)
        frac = max(0.0, min(1.0, fi - c0))
        la, lb = layout(c0), layout(c1)
        for i, t in enumerate(tiles):
            d = i - fi
            left = la[i][0] + (lb[i][0] - la[i][0]) * frac
            sc = la[i][1] + (lb[i][1] - la[i][1]) * frac
            wi = ws[i]
            if d < -1.5 or left > self.width() + wi:
                continue
            op = 1.0 if d >= -0.05 else (1.0 + d * 0.45 if d >= -1 else max(0.0, 0.55 * (1 + (d + 1) * 2)))
            sel = i == cur and abs(d) < 0.5
            pm = self._pixmap(key, t, wi, h, sel)
            m = self._margin(h) * sc
            r = QRectF(left - m, floor_y - h * sc - m, wi * sc + 2 * m, h * sc + 2 * m)
            p.save()
            p.setOpacity(alpha * op)
            p.drawPixmap(r, pm, QRectF(0, 0, pm.width() - 2, pm.height() - 2))
            p.restore()
        p.restore()
