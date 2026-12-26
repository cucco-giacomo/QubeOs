"""Scheda Musica di qView: album in riquadri con il mix consigliato, playlist, elenco dei brani, CD audio,
visualizzatore multibanda e barra "in riproduzione".

Viste (Y o clic per cambiare): Album (riquadro grande "consigliati per te" + un riquadro per album),
Playlist (le tue playlist + "Nuova playlist"), Brani (tutta la libreria), CD (riproduzione e importazione).
A su un album o una playlist la apre a schermo intero (collection.CollectionPage).
"""
import threading
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QHBoxLayout, QStyledItemDelegate, QLabel, QListWidget, QListWidgetItem, QStackedWidget, QVBoxLayout, QWidget,
)

import fx
import icons
import music
import musiclib
import sounds
import theme
from musiclib import placeholder
from tiles import Tile, TileBoard
from visualizer import Visualizer
from widgets import Button, PivotBar
from i18n import trf

VIEWS = [("albums", "Album"), ("artists", "Artisti"), ("playlists", "Playlist"), ("songs", "Brani"), ("cd", "Disco")]

# grandezza delle copertine (altezza minima, massima della tessera in px a 1080p, righe al massimo) e densità
# (spazio tra le copertine, testo): Impostazioni › Audio oppure View sulla scheda Musica
COVER_SIZES = {"small": (112, 168, 4), "medium": (150, 240, 3), "large": (205, 320, 2)}
DENSITIES = {"compact": (7, 14), "normal": (18, 16), "airy": (32, 17)}
SORTS = [("artist", "Artista"), ("title", "Titolo"), ("year", "Anno"), ("added", "Aggiunti di recente")]
SIZE_LABELS = [("small", "Piccole"), ("medium", "Medie"), ("large", "Grandi")]
DENSITY_LABELS = [("compact", "Compatta"), ("normal", "Normale"), ("airy", "Ariosa")]


def _initial(text: str) -> str:
    """Lettera del gruppo (A–Z, oppure # per numeri e simboli), senza accenti."""
    import unicodedata
    for ch in text.strip():
        if ch.isalnum():
            base = unicodedata.normalize("NFKD", ch)[0].upper()
            return base if "A" <= base <= "Z" else "#"
    return "#"


def _n_artists(n: int) -> str:
    return "1 artista" if n == 1 else trf("{} artisti", n)


def album_group(a, sort: str, now: float) -> str:
    """Gruppo dell'album nell'ordinamento scelto (le tessere-intestazione della griglia)."""
    if sort == "artist":
        return _initial(a.artist)
    if sort == "title":
        return _initial(a.title)
    if sort == "year":
        y = str(a.year or "")[:4]
        return trf("Anni {}", int(y) // 10 * 10) if y.isdigit() else "Senza anno"
    added = max((t.added for t in a.tracks), default=0.0)
    days = (now - added) / 86400 if added else 10 ** 6
    return "Ultima settimana" if days < 7 else "Ultimo mese" if days < 31 else \
        "Quest'anno" if days < 365 else "Prima"


def group_flow(tiles: list, rows: int, start_col: int = 0) -> None:
    """Dispone per colonne; ogni gruppo comincia in cima a una colonna nuova, con la sua tessera-titolo
    (come le sezioni delle app Metro): si legge un gruppo alla volta, da sinistra a destra."""
    col, row = start_col, 0
    for t in tiles:
        if t.kind == "group" and row != 0:
            col, row = col + 1, 0
        if row >= rows:
            col, row = col + 1, 0
        t.col, t.row, t.cs, t.rs = col, row, 1, 1
        row += 1


def _fold(text: str) -> str:
    """Per ordinare: senza accenti e maiuscole (Ånima sta con la A, non dopo la Z)."""
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)).casefold()


def sort_albums(albums: list, sort: str) -> list:
    if sort == "title":
        return sorted(albums, key=lambda a: (a.title == "Senza album", _initial(a.title) != "#" and 1,
                                             _fold(a.title), _fold(a.artist)))
    if sort == "year":
        return sorted(albums, key=lambda a: (-(int(str(a.year)[:4]) if str(a.year)[:4].isdigit() else -1),
                                             _fold(a.artist), _fold(a.title)))
    if sort == "added":
        return sorted(albums, key=lambda a: -max((t.added for t in a.tracks), default=0.0))
    return sorted(albums, key=lambda a: (a.title == "Senza album", not a.artist, _initial(a.artist) != "#" and 1,
                                         _fold(a.artist), str(a.year or ""), _fold(a.title)))


def album_matches(a, q: str) -> bool:
    if q in a.title.casefold() or q in a.artist.casefold():
        return True
    return any(q in t.title.casefold() or q in t.display_artist.casefold() for t in a.tracks)


def fmt_time(ms: int) -> str:
    s = max(0, int(ms) // 1000)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def rounded_cover(path: str, title: str, artist: str, size: int, radius: float, dpr: float = 1.0) -> QPixmap:
    px = int(size * dpr)
    img = musiclib.cover_image(path, px) if path else None
    if img is None or img.isNull():
        img = placeholder(title, artist, px)
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), radius * dpr, radius * dpr)
    p.setClipPath(clip)
    p.drawImage(QRectF(0, 0, px, px), img)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


# --------------------------------------------------------------------------- barra di avanzamento

class _Adjust(QWidget):
    """Controllo "da regolare" del lettore (posizione nel brano, volume).
    Col controller: selezionato, A entra nella regolazione (sinistra/destra cambiano il valore),
    A o B esce. Col mouse: clic o trascinamento; con la rotellina: a passi."""

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.editing = False
        self._drag = False
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)

    # da ridefinire
    def fraction(self) -> float: return 0.0
    def set_fraction(self, f: float): pass
    def step(self, direction: int, fast: bool): pass

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.editing = not self.editing
            sounds.play("enter" if self.editing else "back")
            self.update()
        elif self.editing and k in (Qt.Key_Left, Qt.Key_Right):
            self.step(-1 if k == Qt.Key_Left else 1, e.isAutoRepeat())
            self.update()
        elif self.editing and k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.editing = False
            sounds.play("back")
            self.update()
        else:
            e.ignore()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        self.editing = False
        super().focusOutEvent(e)
        self.update()

    def _track_rect(self) -> QRectF:
        return QRectF(0, 0, self.width(), self.height())

    def _set_from_x(self, x: float):
        r = self._track_rect()
        self.set_fraction(max(0.0, min(1.0, (x - r.left()) / max(1.0, r.width()))))
        self.update()

    def mousePressEvent(self, e):
        self._drag = True
        self._set_from_x(e.position().x())

    def mouseMoveEvent(self, e):
        if self._drag:
            self._set_from_x(e.position().x())

    def mouseReleaseEvent(self, e):
        self._drag = False

    def wheelEvent(self, e):
        d = e.angleDelta().y() or e.angleDelta().x()
        if d:
            self.step(1 if d > 0 else -1, False)
            self.update()

    def _paint_track(self, p: QPainter, r: QRectF, frac: float):
        """Barra arrotondata con la parte piena e il pomello; più grande quando selezionata o in regolazione."""
        focus = self.hasFocus()
        h = max(3.0, (8 if self.editing else 6 if focus else 5) * self.k)
        y = r.center().y() - h / 2
        bar = QRectF(r.left(), y, r.width(), h)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.qcolor(theme.TEXT, 50))
        p.drawRoundedRect(bar, h / 2, h / 2)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(QRectF(bar.left(), y, bar.width() * frac, h), h / 2, h / 2)
        if focus or self._drag or self.underMouse():
            kr = (9 if self.editing else 7) * self.k
            cx = bar.left() + bar.width() * frac
            if self.editing:
                p.setBrush(theme.qcolor(theme.ACCENT, 70))
                p.drawEllipse(QPointF(cx, r.center().y()), kr * 1.9, kr * 1.9)
            p.setBrush(QColor(theme.TEXT))
            p.drawEllipse(QPointF(cx, r.center().y()), kr, kr)


class ProgressBar(_Adjust):
    """Posizione nel brano: si può andare avanti e indietro (A, poi sinistra/destra: 10 s, tenuto 20 s)."""

    def __init__(self, player: music.MusicPlayer, k: float, parent=None):
        super().__init__(k, parent)
        self.player = player
        self.pos = self.dur = 0
        self.setFixedHeight(int(40 * k))

    def set_position(self, pos: int, dur: int):
        if self._drag:
            return
        self.pos, self.dur = pos, dur
        self.update()

    def fraction(self):
        return min(1.0, self.pos / self.dur) if self.dur > 0 else 0.0

    def set_fraction(self, f):
        if self.dur > 0:
            self.pos = int(self.dur * f)
            self.player.seek(self.pos)

    def step(self, direction, fast):
        if self.dur > 0:
            self.pos = max(0, min(self.dur - 500, self.pos + direction * (20_000 if fast else 10_000)))
            self.player.seek(self.pos)

    def _track_rect(self):
        return QRectF(8 * self.k, 0, self.width() - 16 * self.k, 18 * self.k)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._track_rect()
        self._paint_track(p, r, self.fraction())
        p.setFont(theme.font_px(int(14 * self.k)))
        p.setPen(QColor(theme.MUTED))
        tr = QRectF(r.left(), r.bottom() + 2 * self.k, r.width(), self.height() - r.bottom())
        p.drawText(tr, Qt.AlignLeft | Qt.AlignTop, fmt_time(self.pos))
        p.drawText(tr, Qt.AlignRight | Qt.AlignTop, fmt_time(self.dur))
        if self.hasFocus():
            p.setPen(QColor(theme.TEXT if self.editing else theme.MUTED))
            p.drawText(tr, Qt.AlignHCenter | Qt.AlignTop,
                       "← →  10 s   ·   A  fatto" if self.editing else "A  per spostarti nel brano")


class VolumeBar(_Adjust):
    """Volume della musica: icona, barra e percentuale (A, poi sinistra/destra: 5%)."""

    def __init__(self, player: music.MusicPlayer, k: float, parent=None):
        super().__init__(k, parent)
        self.player = player
        self.setFixedSize(int(170 * k), int(44 * k))
        self.setToolTip("Volume")

    def fraction(self):
        return self.player.volume

    def set_fraction(self, f):
        self.player.volume = round(f * 100) / 100

    def step(self, direction, fast):
        self.player.volume = max(0.0, min(1.0, round(self.player.volume * 20 + direction * (2 if fast else 1)) / 20))
        sounds.play("move")

    def _track_rect(self):
        return QRectF(40 * self.k, self.height() / 2 - 9 * self.k, self.width() - 52 * self.k, 18 * self.k)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.TEXT), max(2.0, 3 * k)))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1.5 * k, 1.5 * k, -1.5 * k, -1.5 * k),
                              self.height() / 2, self.height() / 2)
        v = self.player.volume
        icon = "volume" if v > 0 else "mute"
        s = int(22 * k)
        p.drawPixmap(int(12 * k), int((self.height() - s) / 2), icons.pixmap(icon, theme.TEXT, s, self.devicePixelRatioF()))
        self._paint_track(p, self._track_rect(), v)
        if self.editing:
            p.setFont(theme.font_px(int(13 * k), QFont.Bold))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(0, 0, self.width() - 10 * k, self.height() * 0.42), Qt.AlignRight | Qt.AlignVCenter,
                       f"{round(v * 100)}%")


# --------------------------------------------------------------------------- in riproduzione

class EqBars(QWidget):
    """Tre barrette nel colore d'accento che "ballano" mentre la musica suona (ferme e basse in pausa).
    Leggerissimo: 12 aggiornamenti al secondo di un riquadro minuscolo, solo quando suona."""

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.setFixedSize(int(20 * k), int(18 * k))
        self.t = 0.0
        self.level = 0.0                       # 0 = ferme, 1 = ballano (passaggio morbido)
        self.playing = False
        self._timer = QTimer(self, interval=80, timeout=self._tick)

    def set_playing(self, p: bool):
        self.playing = p
        if not self._timer.isActive():
            self._timer.start()

    def _tick(self):
        self.t += 0.08
        self.level += ((1.0 if self.playing else 0.0) - self.level) * 0.25
        if not self.playing and self.level < 0.02:
            self.level = 0.0
            self._timer.stop()
        if self.isVisible():
            self.update()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not self.playing:
            self._timer.stop()

    def paintEvent(self, e):
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        w, h = self.width(), self.height()
        bw = w / 5
        for i, (speed, phase) in enumerate(((7.0, 0.0), (9.5, 1.7), (6.0, 3.1))):
            wave = 0.5 + 0.5 * math.sin(self.t * speed + phase) * math.sin(self.t * speed * 0.37 + phase * 2)
            bh = h * (0.22 + 0.78 * wave * self.level)
            p.drawRoundedRect(QRectF(i * 2 * bw, h - bh, bw * 1.2, bh), bw / 2, bw / 2)


class NowPlaying(QWidget):
    def __init__(self, player: music.MusicPlayer, k: float, parent=None):
        super().__init__(parent)
        self.player = player
        self.k = k
        px = lambda n: max(1, int(round(n * k)))
        self.setFixedHeight(px(112))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(80), px(10), px(80), px(6))
        lay.setSpacing(px(18))
        self.art = QLabel()
        self.art.setFixedSize(px(76), px(76))
        lay.addWidget(self.art)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel()
        self.title.setFont(theme.font_px(px(22), QFont.Bold))
        self.sub = QLabel()
        self.sub.setFont(theme.font_px(px(16)))
        self.sub.setStyleSheet(f"color: {theme.MUTED};")
        col.addStretch(1)
        self.caption = QLabel("")             # "IN RIPRODUZIONE" / "IN PAUSA": chiaro a colpo d'occhio
        cf = theme.font_px(px(12), QFont.Bold)
        cf.setLetterSpacing(QFont.AbsoluteSpacing, px(1.5))
        self.caption.setFont(cf)
        self.caption.setStyleSheet(f"color: {theme.ACCENT_HOVER};")
        col.addWidget(self.caption)
        trow = QHBoxLayout()
        trow.setSpacing(px(10))
        self.eq = EqBars(k)                       # tre barrette che ballano mentre la musica suona
        trow.addWidget(self.eq, 0, Qt.AlignVCenter)
        trow.addWidget(self.title, 1)
        col.addLayout(trow)
        col.addWidget(self.sub)
        col.addStretch(1)
        self.text_w = px(460)
        holder = QWidget()
        holder.setFixedWidth(self.text_w)
        holder.setLayout(col)
        lay.addWidget(holder)
        self.progress = ProgressBar(player, k)
        lay.addWidget(self.progress, 1, Qt.AlignVCenter)
        lay.addSpacing(px(10))
        self.prev_btn = self._round("prev", px(50), lambda: (sounds.play("toggle"), player.previous()),
                                    "Brano precedente (LT)")
        self.play_btn = self._round("play", px(62), self._toggle, "Play / pausa (X)", primary=True)
        self.next_btn = self._round("next", px(50), lambda: (sounds.play("toggle"), player.next()),
                                    "Brano successivo (RT)")
        for b in (self.prev_btn, self.play_btn, self.next_btn):
            lay.addWidget(b, 0, Qt.AlignVCenter)
        lay.addSpacing(px(8))
        self.volume = VolumeBar(player, k)
        lay.addWidget(self.volume, 0, Qt.AlignVCenter)
        player.trackChanged.connect(self._on_track)
        player.metaChanged.connect(self.refresh)
        player.stateChanged.connect(self._state)
        player.positionChanged.connect(self.progress.set_position)
        self.refresh()

    def _round(self, icon_name, size, slot, tip, primary=False) -> Button:
        b = Button()
        b.setFixedSize(size, size)
        b.setIcon(icons.icon(icon_name, theme.ACCENT_TEXT if primary else theme.TEXT, int(size * 0.42)))
        b.setIconSize(QSize(int(size * 0.42), int(size * 0.42)))
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        if primary:
            b.setObjectName("Primary")
        b.setStyleSheet(f"QPushButton {{ border-radius: {size // 2}px; padding: 0; }}"
                        f"QPushButton:focus {{ border: {max(2, int(3 * self.k))}px solid {theme.TEXT}; }}")
        b.clicked.connect(slot)
        return b

    @property
    def buttons(self) -> list:
        return [self.progress, self.prev_btn, self.play_btn, self.next_btn, self.volume]

    def _toggle(self):
        sounds.play("toggle")
        self.player.toggle()

    def _state(self, playing: bool):
        s = self.play_btn.width()
        self.play_btn.setIcon(icons.icon("pause" if playing else "play", theme.ACCENT_TEXT, int(s * 0.42)))
        self.eq.set_playing(playing)
        self._playing = playing
        self._caption()

    def _caption(self):
        t = self.player.current()
        if t is None:
            self.caption.setText("")
            return
        src = "CD" if t.cd else ""
        state = "IN RIPRODUZIONE" if getattr(self, "_playing", False) else "IN PAUSA"
        q = self.player.queue if hasattr(self.player, "queue") else []
        idx = getattr(self.player, "index", -1)
        pos = f"  ·  {idx + 1} DI {len(q)}" if isinstance(q, list) and len(q) > 1 and 0 <= idx < len(q) else ""
        self.caption.setText(state + (f"  ·  {src}" if src else "") + pos)

    def _on_track(self, _index=None):
        """Metodo (non lambda): Qt scollega da solo il segnale quando la pagina viene chiusa."""
        self.refresh()

    def refresh(self):
        pl = self.player
        t = pl.current()
        s = self.art.width()
        dpr = self.devicePixelRatioF()
        if t is None:
            self.art.setPixmap(rounded_cover("", "", "", s, 10 * self.k, dpr))
            self.title.setText("Nessun brano")
            self.sub.setText(icons.keys_text("Scegli un album e premi A, oppure X per riprodurre tutto"))
        else:
            img = pl.cover()
            if not img.isNull():
                pm = QPixmap.fromImage(img.scaled(int(s * dpr), int(s * dpr), Qt.KeepAspectRatioByExpanding,
                                                  Qt.SmoothTransformation))
                pm.setDevicePixelRatio(dpr)
                out = QPixmap(int(s * dpr), int(s * dpr))
                out.fill(Qt.transparent)
                p = QPainter(out)
                p.setRenderHint(QPainter.Antialiasing)
                clip = QPainterPath()
                clip.addRoundedRect(QRectF(0, 0, s * dpr, s * dpr), 10 * self.k * dpr, 10 * self.k * dpr)
                p.setClipPath(clip)
                p.drawPixmap(0, 0, pm)
                p.end()
                out.setDevicePixelRatio(dpr)
                self.art.setPixmap(out)
            else:
                self.art.setPixmap(rounded_cover("", t.album or t.title, t.display_artist, s, 10 * self.k, dpr))
            fm = self.title.fontMetrics()
            self.title.setText(fm.elidedText(pl.title(), Qt.ElideRight, self.text_w))
            sub = "  ·  ".join(x for x in (pl.artist(), pl.album()) if x)
            self.sub.setText(self.sub.fontMetrics().elidedText(sub, Qt.ElideRight, self.text_w))
        self._state(pl.playing)


# --------------------------------------------------------------------------- CD

class SpeedSwitch(QWidget):
    """Selettore a più posizioni in stile interruttore (come un toggle, ma con più velocità):
    una "pillola" nel colore di Qube con un pomello chiaro che scorre sulla posizione scelta e ne porta
    il nome. Sinistra/destra o A per cambiare; col mouse un clic sulla posizione."""
    changed = Signal(object)

    def __init__(self, options: list, k: float, parent=None):
        super().__init__(parent)
        self.options = options                 # [(valore, etichetta)]
        self.k = k
        self.index = 0
        self.selected = False
        self._pos = 0.0                        # posizione animata del pomello (in "posizioni")
        self.setFixedHeight(int(58 * k))
        self.setCursor(Qt.PointingHandCursor)
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        self._anim = QVariantAnimation(self, duration=260)
        self._anim.setEasingCurve(QEasingCurve.OutBack)
        self._anim.valueChanged.connect(self._moved)

    def _moved(self, v):
        self._pos = float(v)
        self.update()

    def set_value(self, value, animate: bool = False):
        values = [v for v, _ in self.options]
        i = values.index(value) if value in values else 0
        if i == self.index and not animate:
            self._pos = float(i)
            self.update()
            return
        self.index = i
        if animate:
            self._anim.stop()
            self._anim.setStartValue(self._pos)
            self._anim.setEndValue(float(i))
            self._anim.start()
        else:
            self._pos = float(i)
            self.update()

    def step(self, d: int, wrap: bool = False):
        n = len(self.options)
        i = (self.index + d) % n if wrap else max(0, min(n - 1, self.index + d))
        if i != self.index:
            sounds.play("move")
            self.set_value(self.options[i][0], animate=True)
            self.changed.emit(self.options[i][0])

    def mousePressEvent(self, e):
        n = len(self.options)
        i = max(0, min(n - 1, int(e.position().x() / max(1, self.width()) * n)))
        if i != self.index:
            self.step(i - self.index)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        r = QRectF(self.rect()).adjusted(3 * k, 3 * k, -3 * k, -3 * k)
        n = len(self.options)
        rad = r.height() / 2
        # binario: colore di Qube, più scuro
        track = QColor(theme.ACCENT).darker(170)
        p.setPen(QPen(QColor(theme.TEXT), max(2.0, 3 * k)) if self.selected else Qt.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(r, rad, rad)
        seg = r.width() / n
        p.setFont(theme.font_px(int(16 * k), QFont.DemiBold))
        for i, (_, label) in enumerate(self.options):
            p.setPen(theme.qcolor(theme.TEXT, 150))
            p.drawText(QRectF(r.left() + seg * i, r.top(), seg, r.height()), Qt.AlignCenter, label)
        # pomello chiaro con il nome della posizione scelta (con un'ombra leggera)
        m = 4 * k
        kw, kh = seg - 2 * m + 6 * k, r.height() - 2 * m
        kx = r.left() + seg * self._pos + (seg - kw) / 2
        kx = max(r.left() + m, min(r.right() - m - kw, kx))
        knob = QRectF(kx, r.top() + m, kw, kh)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 60))
        p.drawRoundedRect(knob.translated(0, 2 * k), kh / 2, kh / 2)
        p.setBrush(QColor("#f4f4f6"))
        p.setPen(QPen(QColor(0, 0, 0, 40), 1))
        p.drawRoundedRect(knob, kh / 2, kh / 2)
        p.setPen(QColor("#15171c"))
        p.setFont(theme.font_px(int(17 * k), QFont.Bold))
        p.drawText(knob, Qt.AlignCenter, self.options[self.index][1])


class CdAction(QWidget):
    """Pulsante della colonna sinistra della pagina del disco (disegnato; la selezione la gestisce CdView)."""
    clicked = Signal()

    def __init__(self, icon: str, text: str, k: float, primary: bool = False, parent=None):
        super().__init__(parent)
        self.icon, self.text, self.desc, self.k, self.primary = icon, text, "", k, primary
        self.selected = False
        self.setFixedHeight(int((76 if primary else 66) * k))
        self.setCursor(Qt.PointingHandCursor)

    def set_text(self, text: str, desc: str = ""):
        self.text, self.desc = text, desc
        self.update()

    def mousePressEvent(self, e):
        self.clicked.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = self.k
        r = QRectF(self.rect()).adjusted(2 * k, 2 * k, -2 * k, -2 * k)
        rad = r.height() / 2
        if self.primary:
            p.setBrush(QColor(theme.ACCENT_HOVER if self.selected else theme.ACCENT))
        else:
            p.setBrush(theme.qcolor(theme.TEXT, 34 if self.selected else 16))
        p.setPen(QPen(QColor(theme.TEXT), max(2.0, 3 * k)) if self.selected else Qt.NoPen)
        p.drawRoundedRect(r, rad, rad)
        fg = theme.ACCENT_TEXT if self.primary else theme.TEXT
        s = int(22 * k)
        p.drawPixmap(int(r.left() + 22 * k), int(r.center().y() - s / 2), icons.pixmap(self.icon, fg, s, self.devicePixelRatioF()))
        tx = r.left() + 58 * k
        p.setPen(QColor(fg))
        p.setFont(theme.font_px(int((19 if self.primary else 17) * k), QFont.Bold))
        if self.desc:
            p.drawText(QRectF(tx, r.top() + 4 * k, r.right() - tx - 14 * k, r.height() / 2), Qt.AlignLeft | Qt.AlignBottom,
                       self.text)
            p.setFont(theme.font_px(int(13 * k)))
            p.setPen(QColor(fg) if self.primary else QColor(theme.MUTED))
            p.drawText(QRectF(tx, r.center().y() + 1 * k, r.right() - tx - 14 * k, r.height() / 2 - 4 * k),
                       Qt.AlignLeft | Qt.AlignTop, p.fontMetrics().elidedText(self.desc, Qt.ElideRight, int(r.right() - tx - 14 * k)))
        else:
            p.drawText(QRectF(tx, r.top(), r.right() - tx - 14 * k, r.height()), Qt.AlignLeft | Qt.AlignVCenter, self.text)


QUALITIES = [("flac", "FLAC"), ("mp3", "MP3 320"), ("wav", "WAV")]     # come cdaudio.FORMATS


PLAYING_TAG = "In riproduzione"
PLAYING_ROLE = Qt.UserRole + 7


class PlayingDelegate(QStyledItemDelegate):
    """Elenco dei brani: la riga in riproduzione ha uno sfondo tenue e una barretta d'accento a sinistra."""

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k

    def paint(self, p, option, index):
        if index.data(PLAYING_ROLE):
            k = self.k
            r = QRectF(option.rect).adjusted(1, 1, -1, -1)
            p.save()
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.ACCENT, 40))
            p.drawRoundedRect(r, 10 * k, 10 * k)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(r.x() + 3 * k, r.y() + r.height() * 0.22, 4 * k, r.height() * 0.56), 2 * k, 2 * k)
            p.restore()
        super().paint(p, option, index)


class CdView(QWidget):
    """Disco inserito: CD audio, MP3 CD o DVD con musica.
    A sinistra copertina e informazioni, sotto Riproduci, il selettore della velocità di lettura e Importa;
    a destra le tracce (o, dopo Importa, il menu che chiede come salvarlo: formato, cartella, dettagli,
    copertina). Il disco lo conosce il DiscMonitor del Controller: la vista si aggiorna da sola."""
    import_progress = Signal(int, int, float)
    import_done = Signal(list, bool)

    def __init__(self, player, k: float, ctl, parent=None):
        super().__init__(parent)
        from qsettings import RowList
        self.player, self.k, self.ctl = player, k, ctl
        self.info = None
        self.state = "Ricerca del disco…"
        self._importing = False
        self._cancel = False
        self._progress = ""
        self.mode = "tracks"                   # "tracks" | "import" (menu d'importazione a destra)
        self.edit = None                       # copia del disco con i dettagli modificati per l'importazione
        self.col = "left"                      # colonna selezionata: "left" | "list"
        self.left_i = 0
        self.ask_text = None                   # tastiera a schermo (la imposta la scheda Musica)
        px = lambda n: max(1, int(round(n * k)))
        self.setFocusPolicy(Qt.StrongFocus)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(px(80), px(10), px(80), px(10))
        lay.setSpacing(px(50))
        left = QVBoxLayout()
        left.setSpacing(px(10))
        self.cover = QLabel()
        self._cover_side = px(300)              # si rimpicciolisce se lo schermo è basso (vedi _fit_cover)
        self.cover.setFixedSize(self._cover_side, self._cover_side)
        left.addWidget(self.cover)
        self._left = left
        left.addSpacing(px(4))
        self.title = QLabel()
        self.title.setFont(theme.font_px(px(28), QFont.Bold))
        self.title.setWordWrap(True)
        self.title.setFixedWidth(px(300))
        self.sub = QLabel()
        self.sub.setFont(theme.font_px(px(17)))
        self.sub.setStyleSheet(f"color: {theme.MUTED};")
        self.sub.setWordWrap(True)
        self.sub.setFixedWidth(px(300))
        from PySide6.QtWidgets import QSizePolicy
        for lab in (self.title, self.sub):
            lab.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
            lab.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        left.addWidget(self.title)
        left.addWidget(self.sub)
        left.addSpacing(px(8))
        self.play_btn = CdAction("play", "Riproduci il CD", k, primary=True)
        self.speed_label = QLabel("Qualità dell'importazione")
        self.speed_label.setFont(theme.font_px(px(14), QFont.Bold))
        self.speed_label.setStyleSheet(f"color: {theme.MUTED};")
        self.speed = SpeedSwitch(QUALITIES, k)          # formato in cui Importa salva il CD
        self.import_btn = CdAction("folder", "Importa…", k)
        self.booklet_btn = CdAction("image", "Leggi booklet", k)       # se il libretto è stato trovato
        for w in (self.play_btn, self.speed, self.import_btn, self.booklet_btn):
            w.setFixedWidth(px(300))
        left.addWidget(self.play_btn)
        left.addWidget(self.booklet_btn)
        left.addSpacing(px(4))
        left.addWidget(self.speed_label)
        left.addWidget(self.speed)
        left.addSpacing(px(4))
        left.addWidget(self.import_btn)
        left.addStretch(1)
        lay.addLayout(left)
        self.play_btn.clicked.connect(lambda: (self._select("left", 0), self._play(0)))
        self.import_btn.clicked.connect(lambda: (self._select("left", 2), self._import_clicked()))
        self.booklet_btn.clicked.connect(lambda: (self._select("left", 3), self._open_booklet()))
        self.speed.changed.connect(self._speed_changed)
        self.list = RowList(k)
        self.list.clicked.connect(lambda i, f: (self._select("list"), self._activate(self.list.rows[i])))
        lay.addWidget(self.list, 1)
        self.import_progress.connect(self._on_progress)
        self.import_done.connect(self._on_done)
        player.trackChanged.connect(self._on_player_track)
        self._shown_key = None
        mon = getattr(ctl, "discs", None)
        if mon is not None:
            mon.changed.connect(self._sync)
        self._sync()

    # --- disco (dal DiscMonitor)
    def _sync(self):
        mon = getattr(self.ctl, "discs", None)
        if mon is None:
            info, state = None, "Lettura dei dischi non disponibile"
        else:
            info = mon.music_disc()
            state = mon.status()
            if info is None and mon.video_disc() is not None:
                state = "Nel lettore c'è un DVD video: lo trovi nella scheda TV"
        key = (getattr(info, "disc_id", None), getattr(info, "title", None), getattr(info, "cover", None), state,
               len(getattr(info, "booklet", None) or []))
        if key == self._shown_key:
            return
        if getattr(info, "disc_id", None) != getattr(self.info, "disc_id", None):
            self.mode, self.edit = "tracks", None          # disco nuovo: si torna alle tracce
        self._shown_key = key
        self.info, self.state = info, state
        self._render()

    @property
    def data_disc(self) -> bool:
        return self.info is not None and hasattr(self.info, "albums")

    def _left_items(self) -> list:
        items = [self.play_btn]
        if self.booklet_btn.isVisible():
            items.append(self.booklet_btn)
        if self.speed.isVisible():
            items.append(self.speed)
        items.append(self.import_btn)
        return items

    # --- misure: tutto deve stare nell'altezza disponibile (schermi bassi, es. 1366×768)
    def minimumSizeHint(self):
        px = lambda n: max(1, int(round(n * self.k)))
        return QSize(px(300), px(200))         # la copertina si adatta: non obbliga la finestra a crescere

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_cover()

    def _fit_cover(self):
        px = lambda n: max(1, int(round(n * self.k)))
        m = self.layout().contentsMargins()
        others = self._left.sizeHint().height() - self.cover.height()
        side = max(px(90), min(px(300), self.height() - m.top() - m.bottom() - others))
        self.cover.setVisible(side > px(90) or self.height() - m.top() - m.bottom() - others >= px(90))
        if side != self._cover_side:
            self._cover_side = side
            self.cover.setFixedSize(side, side)
            self._render_left()

    # --- colonna sinistra
    def _render_left(self):
        px = lambda n: max(1, int(round(n * self.k)))
        info = self.edit or self.info
        dpr = self.devicePixelRatioF()
        has = self.info is not None
        audio = has and not self.data_disc
        for w in (self.play_btn, self.import_btn):
            w.setVisible(has)
        pages = list(getattr(self.info, "booklet", None) or []) if has else []
        self.booklet_btn.setVisible(bool(pages))
        if pages:
            self.booklet_btn.set_text("Leggi booklet", f"{len(pages)} pagine")
        self.speed.setVisible(audio)
        self.speed_label.setVisible(audio)
        if info is None:
            self.cover.setPixmap(icons.pixmap("disc", theme.MUTED, int(self._cover_side * 0.47)))
            self.cover.setAlignment(Qt.AlignCenter)
            self.title.setText("Disco")
            self.sub.setText(self.state)
            return
        if self.data_disc:
            self.cover.setPixmap(rounded_cover(info.cover, info.title, info.artist, self._cover_side, px(12), dpr))
            self.title.setText(info.title)
            mins = int(sum(t.duration for t in info.tracks) // 60)
            self.sub.setText("  ·  ".join(x for x in (info.kind_label, info.artist, f"{len(info.albums)} album",
                                                      f"{mins} min", f"unità {info.drive}") if x))
            self.play_btn.set_text("Riproduci tutto", f"{len(info.tracks)} brani")
        else:
            self.cover.setPixmap(rounded_cover(info.cover, info.label, info.artist, self._cover_side, px(12), dpr))
            self.title.setText(info.label)
            mins = int(sum(t.seconds for t in info.tracks) // 60)
            self.sub.setText("  ·  ".join(x for x in (info.artist or "Artista sconosciuto", info.year,
                                                      f"{mins} min", f"unità {info.drive}") if x))
            self.play_btn.set_text("Riproduci il CD", f"{len(info.tracks)} tracce")
            self.speed.set_value(self.ctl.settings.music_rip_format if self.ctl else "flac")
        if self._importing:
            self.import_btn.set_text("Annulla l'importazione", self._progress)
        elif self.mode == "import":
            self.import_btn.set_text("Torna alle tracce", "Chiude il menu d'importazione")
        else:
            self.import_btn.set_text("Copia nella libreria…" if self.data_disc else "Importa…",
                                     "Scegli come salvarlo")
        self._paint_selection()

    def _paint_selection(self):
        items = self._left_items()
        self.left_i = max(0, min(self.left_i, len(items) - 1))
        focus = self.hasFocus()
        for i, w in enumerate((self.play_btn, self.speed, self.import_btn, self.booklet_btn)):
            sel = focus and self.col == "left" and w in items and items.index(w) == self.left_i
            if w.selected != sel:
                w.selected = sel
                w.update()
        active = self.col == "list" or self.info is None
        if getattr(self.list, "active", True) != active:
            self.list.active = active          # la riga evidenziata solo quando la colonna destra è quella attiva
            self.list.update()

    def _select(self, col: str, i: int | None = None):
        self.col = col
        if i is not None:
            item = (self.play_btn, self.speed, self.import_btn, self.booklet_btn)[i]
            items = self._left_items()
            self.left_i = items.index(item) if item in items else 0
        self.setFocus()
        self._paint_selection()

    def _open_booklet(self):
        """Libretto del CD a schermo intero (pagine sfogliabili col controller)."""
        pages = list(getattr(self.info, "booklet", None) or [])
        if not pages:
            return
        sounds.play("enter")
        win = self.window()
        if hasattr(win, "open_booklet"):
            win.open_booklet(self.info.label, pages)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self._safe_paint()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._safe_paint()

    def _safe_paint(self):
        try:
            self._paint_selection()
        except RuntimeError:
            pass                                       # Qube si sta chiudendo: i controlli non ci sono più

    def _speed_changed(self, v):
        """Qualità dell'importazione scelta col selettore (la stessa del menu Importa)."""
        if self.ctl is not None:
            self.ctl.update_settings(music_rip_format=v)
        if self.mode == "import":
            self._render()

    # --- colonna destra: tracce o menu d'importazione
    def _rows(self):
        from qsettings import Row
        if self.info is None:
            rows = [Row("info", self.state, "CD audio, MP3 CD e DVD con musica si leggono direttamente dall'unità",
                        icon="disc")]
            mon = getattr(self.ctl, "discs", None)
            if mon is not None and mon.video_disc() is not None and self.ctl.big is not None:
                rows.append(Row("action", "Apri la scheda TV", "Per guardare il DVD", icon="tv",
                                run=self.ctl.big.open_tv))
            return rows
        if self.mode == "import":
            return self._import_rows()
        info = self.info
        cur_no, cur_path = self._playing_ref()
        if self.data_disc:
            rows, i = [], 0
            for album in info.albums:
                rows.append(Row("header", f"{album.title}" + (f"  ·  {album.artist}" if album.artist else "")))
                for t in album.tracks:
                    on = cur_path and t.path == cur_path
                    rows.append(Row("action", f"{t.number}.  {t.title}" if t.number else t.title,
                                    t.artist if t.artist and t.artist != album.artist else "",
                                    value=PLAYING_TAG if on else fmt_time(int(t.duration * 1000)),
                                    icon="volume" if on else "", active=bool(on), run=lambda i=i: self._play(i)))
                    i += 1
            return rows
        rows = [Row("header", f"Tracce · {len(info.tracks)}")]
        for i, t in enumerate(info.tracks):
            on = t.number == cur_no
            rows.append(Row("action", f"{t.number}.  {info.track_title(t.number)}",
                            info.artists.get(t.number, ""),
                            value=PLAYING_TAG if on else fmt_time(int(t.seconds * 1000)),
                            icon="volume" if on else "", active=bool(on), run=lambda i=i: self._play(i)))
        return rows

    def _playing_ref(self):
        """(numero traccia CD, percorso) del brano in riproduzione, se viene da questo disco."""
        cur = self.player.current()
        if cur is None or self.info is None:
            return 0, ""
        if cur.cd:
            return (cur.cd[1] if cur.cd[0] == getattr(self.info, "drive", None) else 0), ""
        return 0, cur.path or ""

    def _on_player_track(self, _index=None):
        if self.info is not None and self.mode == "tracks" and not self._importing:
            self._render()

    def _import_rows(self):
        from qsettings import Row
        import cdaudio
        e = self.edit
        root = self._import_root()
        if self.data_disc:
            return [
                Row("header", "Copia nella libreria"),
                Row("action", "Cartella", root, value=Path(root).name, icon="folder", run=self._pick_root),
                Row("action", "Copia ora", f"{len(self.info.tracks)} brani in Artista › Album", icon="play",
                    run=self._start_import),
                Row("action", "Annulla", icon="close", run=self._close_import),
            ]
        fmt = self.ctl.settings.music_rip_format if self.ctl else "flac"
        rows = [
            Row("header", "Come salvarlo"),
            Row("choice", "Formato", "FLAC: qualità del CD · MP3 320: file piccoli · WAV: senza compressione",
                get=lambda: self.ctl.settings.music_rip_format,
                set=lambda v: (self.ctl.update_settings(music_rip_format=v), self._render()),
                options=list(cdaudio.FORMATS), icon="sliders"),
            Row("action", "Cartella", str(cdaudio.album_folder(e, root)), value=Path(root).name, icon="folder",
                run=self._pick_root),
            Row("header", "Dettagli"),
            Row("action", "Album", value=e.title or "—", icon="music", run=lambda: self._ask("Album", "title")),
            Row("action", "Artista", value=e.artist or "—", icon="music",
                run=lambda: self._ask("Artista", "artist")),
            Row("action", "Anno", value=e.year or "—", icon="sliders",
                run=lambda: self._ask("Anno", "year")),
            Row("action", "Copertina", "Un'immagine dal PC (jpg, png)" if not e.cover else e.cover,
                value="Cambia", icon="folder", run=self._pick_cover),
        ]
        if e.cover:
            rows.append(Row("action", "Togli la copertina", icon="close", run=self._remove_cover))
        rows.append(Row("header", f"Titoli delle tracce · {len(e.tracks)}"))
        for t in e.tracks:
            rows.append(Row("action", f"{t.number}.  {e.track_title(t.number)}", value="Modifica",
                            run=lambda n=t.number: self._ask(f"Titolo della traccia {n}", ("track", n))))
        rows.append(Row("header", ""))
        rows.append(Row("action", f"Importa ora · {cdaudio.format_label(fmt)}", f"{len(e.tracks)} tracce con tag e copertina",
                        icon="play", run=self._start_import))
        rows.append(Row("action", "Annulla", icon="close", run=self._close_import))
        return rows

    def _render(self):
        self._render_left()
        keep = self.list.current
        self.list.set_rows(self._rows(), keep if keep >= 0 else 0)
        self._paint_selection()

    # --- azioni
    def _play(self, i: int):
        if self.info is None:
            return
        sounds.play("enter")
        tracks = self.info.tracks if self.data_disc else self.info.to_tracks()
        self.player.play_queue(list(tracks), i)

    def _import_root(self) -> str:
        if getattr(self, "_root", None):
            return self._root
        return self.ctl.music_folder() if self.ctl else music.default_folder()

    def _import_clicked(self):
        if self.info is None:
            return
        if self._importing:
            self._cancel = True
            return
        if self.mode == "import":
            self._close_import()
            return
        import copy
        sounds.play("enter")
        self.edit = None if self.data_disc else copy.deepcopy(self.info)
        self.mode = "import"
        self._render()
        self.list.current = 1
        self._select("list")
        self.list.update()

    def _close_import(self):
        sounds.play("back")
        self.mode, self.edit = "tracks", None
        self._render()
        self._select("left", 2)

    def _ask(self, label: str, field):
        if self.ask_text is None or self.edit is None:
            return
        e = self.edit
        cur = e.track_title(field[1]) if isinstance(field, tuple) else getattr(e, field)

        def done(text):
            text = text.strip()
            if isinstance(field, tuple):
                e.titles[field[1]] = text
            else:
                setattr(e, field, text)
            self._render()
            self.setFocus()
        self.ask_text(label, cur, done)

    def _pick_root(self):
        import dialogs
        path = dialogs.pick_folder("Dove salvare la musica", self._import_root(), parent=self)
        self.window().activateWindow()
        self.setFocus()
        if path:
            self._root = path
            self._render()

    def _pick_cover(self):
        import dialogs
        path = dialogs.pick_file("Copertina", str(Path.home() / "Pictures"),
                                 "Immagini (*.jpg *.jpeg *.png *.webp *.bmp)", parent=self)
        self.window().activateWindow()
        self.setFocus()
        if path and self.edit is not None:
            self.edit.cover = path
            self._render()

    def _remove_cover(self):
        if self.edit is not None:
            self.edit.cover = ""
            self._render()

    def _start_import(self):
        if self.info is None or self._importing:
            return
        import cdaudio
        info = self.edit if self.edit is not None else self.info
        root = self._import_root()
        fmt = self.ctl.settings.music_rip_format if self.ctl else "flac"
        self._importing, self._cancel = True, False
        self._progress = "Preparazione…"
        self.mode = "tracks"
        self._render()
        self._select("left", 2)
        sounds.play("enter")
        data = self.data_disc

        def work():
            try:
                progress = lambda i, n, f: self.import_progress.emit(i, n, f)
                if data:
                    import discs
                    done = discs.import_music(info, root, progress=progress, cancelled=lambda: self._cancel)
                else:
                    done = cdaudio.import_disc(info, root, fmt, progress=progress, cancelled=lambda: self._cancel)
                self.import_done.emit([str(p) for p in done], not self._cancel)
            except Exception as e:
                import log
                log.error("Disco: importazione fallita: %s", e)
                self.import_done.emit([], False)
        threading.Thread(target=work, daemon=True).start()

    def _on_progress(self, i: int, n: int, frac: float):
        total = (i + frac) / max(1, n)
        self._progress = f"{round(total * 100)}%  ·  " + (f"brano {min(i + 1, n)} di {n}" if self.data_disc
                                                          else f"traccia {min(i + 1, n)} di {n}")
        self.import_btn.set_text("Annulla l'importazione", self._progress)

    def _on_done(self, paths: list, complete: bool):
        self._importing = False
        self._progress = ""
        self.edit = None
        n = len(paths)
        msg = (f"Disco importato: {n} brani nella libreria" if complete else
               f"Importazione interrotta ({n} brani copiati)")
        if self.ctl is not None:
            self.ctl._progress(msg)
        sounds.play("enter" if complete else "back")
        self.player.rescan()
        self._render()

    def _activate(self, row):
        self.setFocus()
        if row.kind == "action" and row.run:
            row.run()
        elif row.kind == "choice":
            self._adjust(row, 1)

    def _adjust(self, row, step):
        if row.kind == "choice":
            values = [v for v, _ in row.options]
            cur = row.get()
            i = values.index(cur) if cur in values else 0
            sounds.play("move")
            row.set(values[(i + step) % len(values)])

    def wheelEvent(self, e):
        self.list.wheelEvent(e)

    def keyPressEvent(self, e):
        k = e.key()
        if self.info is None:
            self.col = "list"
        if self.col == "left":
            items = self._left_items()
            cur = items[self.left_i] if items else None
            if k == Qt.Key_Up:
                if self.left_i > 0:
                    self.left_i -= 1
                    sounds.play("move")
                    self._paint_selection()
                else:
                    e.ignore()                         # in cima: passa alle viste
            elif k == Qt.Key_Down:
                if self.left_i < len(items) - 1:
                    self.left_i += 1
                    sounds.play("move")
                    self._paint_selection()
                else:
                    e.ignore()                         # in fondo: passa ai comandi di riproduzione
            elif cur is self.speed and k in (Qt.Key_Left, Qt.Key_Right):
                self.speed.step(-1 if k == Qt.Key_Left else 1)
            elif k == Qt.Key_Right:
                sounds.play("move")
                self._select("list")
            elif k in (Qt.Key_Return, Qt.Key_Enter):
                if cur is self.play_btn:
                    self._play(0)
                elif cur is self.speed:
                    self.speed.step(1, wrap=True)
                elif cur is self.import_btn:
                    self._import_clicked()
                elif cur is self.booklet_btn:
                    self._open_booklet()
            else:
                e.ignore()
            return
        row = self.list.row()
        if k == Qt.Key_Up:
            if not self.list.move(-1):
                e.ignore()
        elif k == Qt.Key_Down:
            if not self.list.move(1):
                e.ignore()
        elif k in (Qt.Key_Left, Qt.Key_Right) and row is not None and row.kind == "choice":
            self._adjust(row, -1 if k == Qt.Key_Left else 1)
        elif k == Qt.Key_Left and self.info is not None:
            sounds.play("move")
            self._select("left")
        elif k in (Qt.Key_Escape, Qt.Key_Backspace) and self.mode == "import":
            self._close_import()
        elif k in (Qt.Key_Return, Qt.Key_Enter) and row is not None:
            self._activate(row)
        else:
            e.ignore()


# --------------------------------------------------------------------------- scheda Musica

class MusicPanel(QWidget):
    tabStep = Signal(int)            # LB/RB: cambio di scheda della dashboard
    openAlbum = Signal(object)       # album da aprire a schermo intero
    openPlaylist = Signal(str)       # playlist da aprire a schermo intero
    edgeStep = Signal(int)           # destra/sinistra oltre il bordo: scheda vicina della dashboard

    def __init__(self, player: music.MusicPlayer, k: float, get_folder, set_folder, ctl=None, parent=None):
        super().__init__(parent)
        self.player = player
        self.k = k
        self.ctl = ctl
        self.get_folder, self.set_folder = get_folder, set_folder
        self.view = 0                           # posizione nella barra delle viste (vedi self.order)
        self.order = [key for key, _ in VIEWS if key != "cd"]     # viste mostrate, in ordine
        self.query = ""                         # ricerca in corso ("" = nessuna)
        self.artist_filter: str | None = None   # album di un solo artista (scelto dalla vista Artisti)
        self._song_tracks: list = []            # brani mostrati nella vista Brani (filtrati dalla ricerca)
        px = self.px
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        if not player.available:
            lab = QLabel("Il lettore audio non è disponibile su questo sistema.")
            lab.setFont(theme.font_px(px(24), QFont.Light))
            lab.setContentsMargins(px(80), 0, 0, 0)
            root.addWidget(lab, 0, Qt.AlignTop)
            self.flow = None
            return

        top = QHBoxLayout()
        top.setContentsMargins(px(80), 0, px(80), px(6))
        self.views = PivotBar([label for _, label in VIEWS], px(18), focusable=True)
        self.views.currentChanged.connect(lambda i: self.set_view(i, focus=not self.views.hasFocus()))
        top.addWidget(self.views, 0, Qt.AlignVCenter)
        top.addSpacing(px(24))
        self.status = QLabel()
        self.status.setFont(theme.font_px(px(15)))
        self.status.setStyleSheet(f"color: {theme.MUTED};")
        top.addWidget(self.status, 0, Qt.AlignVCenter)
        top.addStretch(1)
        self.search_btn = Button("  Cerca")
        self.search_btn.setIcon(icons.icon("search", theme.TEXT, px(18)))
        self.search_btn.setIconSize(QSize(px(18), px(18)))
        self.search_btn.setToolTip("Cerca album, artisti e brani (Ctrl+F)")
        self.search_btn.setStyleSheet(f"QPushButton {{ border-radius: {px(10)}px; padding: {px(6)}px {px(14)}px; }}"
                                      f"QPushButton:focus {{ border: {px(3)}px solid {theme.TEXT}; }}")
        self.search_btn.clicked.connect(self.ask_search)
        top.addWidget(self.search_btn, 0, Qt.AlignVCenter)
        top.addSpacing(px(8))
        self.folder_btn = Button("  Cartella")
        self.folder_btn.setIcon(icons.icon("folder", theme.TEXT, px(18)))
        self.folder_btn.setIconSize(QSize(px(18), px(18)))
        self.folder_btn.setToolTip("Scegli la cartella con la tua musica")
        self.folder_btn.setStyleSheet(f"QPushButton {{ border-radius: {px(10)}px; padding: {px(6)}px {px(14)}px; }}"
                                      f"QPushButton:focus {{ border: {px(3)}px solid {theme.TEXT}; }}")
        self.folder_btn.clicked.connect(self._choose_folder)
        top.addWidget(self.folder_btn, 0, Qt.AlignVCenter)
        root.addLayout(top)

        self.stack = QStackedWidget()
        self.board = TileBoard(aspect=1.0, min_unit_h=px(150), max_unit_h=px(240), max_rows=3, pad=px(80),
                               gap=px(18), top_pad=px(10), label_px=px(16), grow=px(6))
        self.board.empty_text = "Analisi della musica…"
        self.board.activated.connect(self._tile_activated)
        self.flow = self.board                 # compatibilità: "c'è la vista album"
        self._rec_stale = False
        self.stack.addWidget(self._padded(self.board))

        self.ar_board = TileBoard(aspect=1.0, min_unit_h=px(150), max_unit_h=px(240), max_rows=3, pad=px(80),
                                  gap=px(18), top_pad=px(10), label_px=px(16), grow=px(6))
        self.ar_board.empty_text = "Nessun artista"
        self.ar_board.activated.connect(self._artist_activated)
        self.stack.addWidget(self._padded(self.ar_board))

        self.pl_board = TileBoard(aspect=1.0, min_unit_h=px(150), max_unit_h=px(240), max_rows=3, pad=px(80),
                                  gap=px(18), top_pad=px(10), label_px=px(16), grow=px(6))
        self.pl_board.activated.connect(self._playlist_activated)
        self.stack.addWidget(self._padded(self.pl_board))
        from qsettings import TextPrompt
        self.prompt = TextPrompt(self, k)

        songs = QWidget()
        sl = QVBoxLayout(songs)
        sl.setContentsMargins(px(80), px(6), px(80), px(6))
        from widgets import SmoothList
        self.songs = SmoothList()
        self.songs.setFont(theme.font_px(px(19)))
        self.songs.setUniformItemSizes(True)
        self.songs.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        self.songs.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.songs.setStyleSheet(
            f"QListWidget {{ background: transparent; border: none; }}"
            f"QListWidget::item {{ padding: {px(9)}px {px(14)}px; border-radius: {px(10)}px; color: {theme.TEXT}; }}"
            f"QListWidget::item:hover {{ background: {theme.rgba(theme.TEXT, 22)}; }}"
            f"QListWidget::item:selected {{ background: {theme.rgba(theme.ACCENT, 200)}; color: {theme.ACCENT_TEXT}; }}")
        self.songs.setItemDelegate(PlayingDelegate(k, self.songs))
        self.songs.activated.connect(self._play_song)
        self.songs.currentRowChanged.connect(lambda _: self.songs.hasFocus() and sounds.play("move"))
        sl.addWidget(self.songs)
        self.stack.addWidget(songs)
        self.cd = CdView(player, k, ctl)
        self.cd.ask_text = lambda title, value, done: self.prompt.ask(title, value, done)
        self.stack.addWidget(self.cd)
        root.addWidget(self.stack, 1)

        self.viz = Visualizer(player, k)
        self.viz.setFixedHeight(px(96))
        viz_row = QHBoxLayout()
        viz_row.setContentsMargins(px(80), px(6), px(80), 0)
        viz_row.addWidget(self.viz)
        root.addLayout(viz_row)
        
        self.now = NowPlaying(player, k)
        root.addWidget(self.now)

        for w in (self.board, self.ar_board, self.pl_board, self.songs, self.cd, self.views, self.search_btn,
                  self.folder_btn, *self.now.buttons):
            w.installEventFilter(self)
        self.apply_view_prefs(rebuild=False)
        player.playlistsChanged.connect(self._rebuild_playlists)
        player.libraryChanged.connect(self._library_changed)
        player.scanProgress.connect(self._scan_progress)
        player.trackChanged.connect(self._on_track_marked)
        self._library_changed()
        mon = getattr(ctl, "discs", None)
        if mon is not None:
            mon.changed.connect(self._sync_disc_tab)
        self._sync_disc_tab()

    def _view_count(self) -> int:
        """Viste mostrate: "Disco" (per prima) solo quando c'è un CD (o lo si sta importando)."""
        return len(self.order)

    def view_key(self) -> str:
        return self.order[self.view] if 0 <= self.view < len(self.order) else "albums"

    def _sync_disc_tab(self, *_):
        mon = getattr(self.ctl, "discs", None)
        has = (mon is not None and mon.music_disc() is not None) or getattr(self.cd, "_importing", False)
        order = (["cd"] if has else []) + [key for key, _ in VIEWS if key != "cd"]
        if order == self.order:
            return
        cur = self.view_key()
        inserted = has and "cd" not in self.order
        self.order = order
        labels = dict(VIEWS)
        self.views.items = [labels[k] for k in order]
        self.views.updateGeometry()
        self.views.update()
        if inserted and not (self.isVisible() and self.window().isActiveWindow()):
            cur = "cd"                              # disco appena inserito: si apre lì
        if cur not in order:                        # disco tolto mentre lo guardavi: si torna agli album
            cur = "albums"
        self.set_view_key(cur, sound=False, focus=self.isVisible() and self.cd.hasFocus())

    def set_view_key(self, key: str, sound: bool = True, focus: bool = True):
        if key == "cd" and "cd" not in self.order:
            self._sync_disc_tab()                   # appena inserito: la scheda compare subito
        if key in self.order:
            self.set_view(self.order.index(key), sound=sound, focus=focus)

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    # --- viste
    def set_view(self, i: int, sound: bool = True, focus: bool = True):
        """i: posizione nella barra delle viste (l'ordine cambia quando c'è un disco)."""
        i %= self._view_count()
        if sound:
            sounds.play("tab")
        self.view = i
        self.views.set_index(i, emit=False)
        self.stack.setCurrentIndex([key for key, _ in VIEWS].index(self.order[i]))
        fx.fade_in(self.stack.currentWidget(), 220)
        if focus:
            self._focus_view()

    def _focus_view(self):
        if self.flow is None:
            return
        key = self.view_key()
        if key == "albums":
            self.board.setFocus()
        elif key == "artists":
            self.ar_board.setFocus()
        elif key == "playlists":
            self.pl_board.setFocus()
        elif key == "songs":
            self.songs.setFocus()
            if self.songs.currentRow() < 0 and self.songs.count():
                cur = self.player.current()
                paths = [t.path for t in self._song_tracks]
                self.songs.setCurrentRow(paths.index(cur.path) if cur and cur.path in paths else 0)
        else:
            self.cd.setFocus()

    def current_board(self):
        """La griglia visibile (album o playlist), se c'è: per l'animazione d'entrata della scheda."""
        if self.flow is None:
            return None
        return {"albums": self.board, "artists": self.ar_board, "playlists": self.pl_board}.get(self.view_key())

    def activate(self):
        """Chiamata quando si apre la scheda."""
        if self.flow is None:
            return
        self.player.ensure_loaded(self.get_folder())
        if self._rec_stale and not self.player.scanning:
            self._rec_stale = False
            self.player.recommendation(refresh=True)
            self._rebuild_board()
        self._focus_view()

    # --- libreria
    def _scan_progress(self, done: int, total: int):
        if total:
            self.status.setText(f"Analisi della musica…  {round(done * 100 / total)}%")

    def _library_changed(self):
        pl = self.player
        if pl.scanning:
            self.board.empty_text = "Analisi della musica…"
        else:
            folder = pl.folder or self.get_folder()
            self.board.empty_text = f"Nessun brano in «{folder}». Scegli la cartella con il pulsante Cartella."
        self._update_status()
        self._rebuild_board()
        self._rebuild_artists()
        self._rebuild_playlists()
        self._fill_songs()

    def _setting(self, name: str, default: str) -> str:
        return getattr(self.ctl.settings, name, default) if self.ctl is not None else default

    def _update_status(self):
        pl = self.player
        if pl.scanning:
            self.status.setText("Analisi della musica…")
            return
        albums = self._visible_albums()
        if self.query:
            nt = len(self._song_tracks)
            self.status.setText(f"Ricerca «{self.query}»  ·  {len(albums)} album  ·  {nt} "
                                f"{'brano' if nt == 1 else 'brani'}  ·  " + icons.keys_text("B annulla"))
        elif self.artist_filter is not None:
            self.status.setText(f"{self.artist_filter}  ·  {len(albums)} album  ·  B torna agli artisti")
        else:
            na, nb = len(pl.albums), len(pl.library)
            self.status.setText(f"{na} album  ·  {nb} {'brano' if nb == 1 else 'brani'}")

    def _visible_albums(self) -> list:
        albums = list(self.player.albums)
        if self.artist_filter is not None:
            albums = [a for a in albums if a.artist == self.artist_filter]
        if self.query:
            q = self.query.casefold()
            albums = [a for a in albums if album_matches(a, q)]
        return sort_albums(albums, self._setting("music_sort", "artist"))

    def _album_builder(self):
        """Griglia degli album: mix consigliato in grande, poi gli album nell'ordine scelto, con una tessera
        per ogni gruppo (lettera, decennio…) che apre l'elenco dei gruppi per saltare subito lì."""
        import time
        pl = self.player
        albums = self._visible_albums()
        filtered = bool(self.query) or self.artist_filter is not None
        rec = pl.recommendation() if pl.albums and not filtered else None
        cur = pl.current()
        playing_key = cur.album_key if cur and not cur.cd else ""
        sort = self._setting("music_sort", "artist")
        now = time.time()
        groups = len({album_group(a, sort, now) for a in albums}) > 1 and len(albums) > 8

        def build(rows: int) -> list:
            from tiles import flow
            tiles, last = [], None
            for a in albums:
                if groups:
                    g = album_group(a, sort, now)
                    if g != last:
                        n = sum(1 for x in albums if album_group(x, sort, now) == g)
                        sub = "1 album" if n == 1 else trf("{} album", n)
                        tiles.append(Tile(f"grp-{g}", "group", title=g, subtitle=sub,
                                          action=self._jump_menu))
                        last = g
                sub = a.artist + (f"  ·  {a.year}" if a.year else "")
                tiles.append(Tile(a.key, "album", title=a.title, subtitle=sub, image=a.cover, data=a,
                                  badge="In riproduzione" if a.key == playing_key else ""))
            occ: set = set()
            out = []
            if rec is not None:
                mix = Tile("mix", "mix", title=rec.title, subtitle=rec.subtitle,
                           images=tuple((a.cover, a.title, a.artist) for a in rec.albums[:4]), data=rec)
                # con i gruppi il mix occupa tutta l'altezza (i gruppi partono dalla colonna dopo)
                mix.col, mix.row, mix.cs, mix.rs = 0, 0, 2, (rows if groups else min(2, rows))
                occ = {(c, r) for c in range(2) for r in range(mix.rs)}
                out.append(mix)
            if groups:
                group_flow(tiles, rows, 2 if rec is not None else 0)
            else:
                flow(tiles, rows, occ)           # tutti gli album, anche l'ultima colonna a metà
            return out + tiles
        return build

    def _rebuild_board(self):
        self.board.set_builder(self._album_builder())

    def _jump_menu(self):
        """Tessera di un gruppo: elenco di tutti i gruppi, per saltare a uno (librerie grandi col controller)."""
        from qsettings import Row
        heads = [t for t in self.board.tiles if t.kind == "group"]
        if not heads:
            return
        rows = [Row("action", t.title, t.subtitle, icon="music",
                    run=lambda k=t.key: (self.board.select_key(k), self.board.setFocus())) for t in heads]
        win = self.window()
        if hasattr(win, "options"):
            win.options.ask("Vai a", rows)
            cur = self.board.current_tile()
            idx = next((i for i, t in enumerate(heads) if cur is not None and t.key == cur.key), 0)
            win.options.list.current = idx
            win.options.list.update()

    # --- artisti
    def _artist_builder(self):
        pl = self.player
        by: dict = {}
        for a in pl.albums:
            if a.title == "Senza album" and not a.artist:
                continue
            by.setdefault(a.artist or "Artista sconosciuto", []).append(a)
        q = self.query.casefold()
        names = sorted((n for n in by if not q or q in n.casefold()
                        or any(album_matches(a, q) for a in by[n])), key=lambda n: (_initial(n) != "#", _fold(n)))

        def build(rows: int) -> list:
            from tiles import flow
            tiles, last = [], None
            for name in names:
                g = _initial(name)
                if g != last and len(names) > 12:
                    tiles.append(Tile(f"grp-{g}", "group", title=g,
                                      subtitle=_n_artists(sum(1 for n in names if _initial(n) == g)),
                                      action=self._jump_artists))
                    last = g
                albums = by[name]
                n_tracks = sum(len(a.tracks) for a in albums)
                tiles.append(Tile(f"artist-{name}", "artist", title=name,
                                  subtitle=f"{len(albums)} album  ·  {n_tracks} {'brano' if n_tracks == 1 else 'brani'}",
                                  images=tuple((a.cover, a.title, a.artist) for a in albums[:4]), data=name))
            if any(t.kind == "group" for t in tiles):
                group_flow(tiles, rows)
            else:
                flow(tiles, rows, set())
            return tiles
        return build

    def _rebuild_artists(self):
        if self.flow is not None:
            self.ar_board.set_builder(self._artist_builder())

    def _jump_artists(self):
        from qsettings import Row
        heads = [t for t in self.ar_board.tiles if t.kind == "group"]
        rows = [Row("action", t.title, t.subtitle, icon="users",
                    run=lambda k=t.key: (self.ar_board.select_key(k), self.ar_board.setFocus())) for t in heads]
        win = self.window()
        if rows and hasattr(win, "options"):
            win.options.ask("Vai a", rows)

    def _artist_activated(self, tile):
        if tile.kind == "artist":
            self.show_artist(tile.data)
        elif tile.action:
            tile.action()

    def show_artist(self, name: str | None):
        """Album di un solo artista (None = tutti), nella vista Album."""
        self.artist_filter = name
        self._update_status()
        self.board.set_builder(self._album_builder(), reset_scroll=True)
        if name is not None:
            sounds.play("enter")
            self.set_view_key("albums", sound=False)
            self.board.play_intro(1, duration=360, stagger=40)

    # --- ricerca
    def ask_search(self):
        sounds.play("enter")
        self.prompt.ask("Cerca nella musica (album, artisti, brani)", self.query, self.set_query, select=True)

    def set_query(self, text: str):
        self.query = (text or "").strip()
        self._fill_songs()
        self._update_status()
        self.board.set_builder(self._album_builder(), reset_scroll=True)
        self._rebuild_artists()
        if self.query:
            # si mostra dove ci sono risultati: album, altrimenti brani
            key = "albums" if self._visible_albums() else "songs" if self._song_tracks else self.view_key()
            self.set_view_key(key, sound=False)
            cur = self.board if key == "albums" else None
            if cur is not None:
                cur.play_intro(1, duration=360, stagger=40)

    def clear_filters(self) -> bool:
        """B con una ricerca o un artista attivi: si torna a tutto. True se c'era qualcosa da togliere."""
        if self.query:
            self.set_query("")
            sounds.play("back")
            return True
        if self.artist_filter is not None:
            self.show_artist(None)
            sounds.play("back")
            self.set_view_key("artists", sound=False)
            return True
        return False

    # --- grandezza e densità delle copertine
    def apply_view_prefs(self, rebuild: bool = True):
        lo, hi, rows = COVER_SIZES.get(self._setting("music_cover_size", "medium"), COVER_SIZES["medium"])
        gap, lp = DENSITIES.get(self._setting("music_density", "normal"), DENSITIES["normal"])
        for b in (self.board, self.ar_board, self.pl_board):
            b.min_uh, b.max_uh, b.max_rows = self.px(lo), self.px(hi), rows
            b.gap, b.label_px = self.px(gap), self.px(lp)
        if rebuild:
            self._update_status()
            self._rebuild_board()
            self._rebuild_artists()
            self._rebuild_playlists()
            b = self.current_board()
            if b is not None:
                b.play_intro(1, duration=360, stagger=35)

    def view_option_rows(self) -> list:
        """Righe per le opzioni della scheda Musica (View): ordine, copertine, densità, ricerca."""
        from qsettings import Row
        ctl = self.ctl

        def setter(name):
            return lambda v: ctl.update_settings(**{name: v})
        rows = [Row("action", "Cerca", "Album, artisti e brani", icon="search", run=self.ask_search)]
        if self.query or self.artist_filter is not None:
            rows.append(Row("action", "Mostra tutto", "Toglie la ricerca o l'artista scelto", icon="close",
                            run=self.clear_filters))
        rows += [Row("choice", "Ordina gli album", "Le tessere dei gruppi portano subito a una lettera o a un anno",
                     get=lambda: ctl.settings.music_sort, set=setter("music_sort"), options=SORTS, icon="library"),
                 Row("choice", "Copertine", "Grandezza degli album nella griglia",
                     get=lambda: ctl.settings.music_cover_size, set=setter("music_cover_size"),
                     options=SIZE_LABELS, icon="library"),
                 Row("choice", "Densità", "Spazio tra le copertine",
                     get=lambda: ctl.settings.music_density, set=setter("music_density"),
                     options=DENSITY_LABELS, icon="sliders")]
        return rows

    # --- brani
    def _fill_songs(self):
        pl = self.player
        q = self.query.casefold()
        tracks = [t for t in pl.library if not q or q in t.title.casefold() or q in t.display_artist.casefold()
                  or q in t.album.casefold()]
        self._song_tracks = tracks
        self.songs.clear()
        for t in tracks:
            item = QListWidgetItem(t.title + (f"   ·   {t.display_artist}" if t.display_artist else ""))
            item.setToolTip(f"{t.album}\n{t.path}")
            self.songs.addItem(item)
        self._mark_playing()

    def _tile_activated(self, tile):
        if tile.kind == "mix" and tile.data is not None:
            rec = tile.data
            if rec.tracks:
                self.player.play_queue(rec.tracks, 0)
                self._rec_stale = True          # la prossima volta un mix nuovo
        elif tile.kind == "album" and tile.data is not None:
            self.openAlbum.emit(tile.data)
        elif tile.action:
            tile.action()                       # tessera di un gruppo: elenco per saltare

    # --- playlist
    def _padded(self, w: QWidget) -> QWidget:
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        return holder

    def _playlist_builder(self):
        pl = self.player
        lib = {t.path: t for t in pl.library}
        items = sorted(pl.playlists.items, key=lambda p: p["name"].casefold())

        def build(rows: int) -> list:
            tiles = [Tile("new", "action", title="Nuova playlist", subtitle="Crea una playlist vuota", icon="plus",
                          action=self._new_playlist)]
            for p in items:
                covers = []
                for path in p["tracks"]:
                    t = lib.get(path)
                    if t is not None:
                        c = (t.cover, t.album, t.display_artist)
                        if c not in covers:
                            covers.append(c)
                    if len(covers) >= 4:
                        break
                n = len(p["tracks"])
                tiles.append(Tile(p["id"], "playlist", title=p["name"], subtitle=f"{n} {'brano' if n == 1 else 'brani'}",
                                  images=tuple(covers[:4]), data=p["id"]))
            from tiles import flow
            flow(tiles, rows, set())
            return tiles
        return build

    def _rebuild_playlists(self):
        if self.flow is not None:
            self.pl_board.set_builder(self._playlist_builder())

    def _playlist_activated(self, tile):
        if tile.kind == "playlist":
            self.openPlaylist.emit(tile.data)
        elif tile.action:
            tile.action()

    def _new_playlist(self):
        pls = self.player.playlists
        default = f"Playlist {len(pls.items) + 1}"

        def done(name: str):
            p = pls.create(name or default)
            self.player.playlistsChanged.emit()
            self.pl_board.select_key(p["id"])
            if self.ctl is not None:
                self.ctl._progress(f"Playlist «{p['name']}» creata: aggiungi brani dagli album (Y su un brano)")
        self.prompt.ask("Nome della nuova playlist", default, done, select=True)

    def _on_track_marked(self, _index=None):
        self._mark_playing()

    def _mark_playing(self):
        if self.flow is None:
            return
        cur = self.player.current()
        key = cur.album_key if cur and not cur.cd else ""
        if any(t.kind == "album" and (t.badge != "") != (t.key == key) for t in self.board.tiles):
            self._rebuild_board()
        path = cur.path if cur else ""
        for i, t in enumerate(self._song_tracks):
            item = self.songs.item(i)
            if item is None:
                break
            on = bool(path) and t.path == path
            if bool(item.data(PLAYING_ROLE)) == on and item.data(PLAYING_ROLE) is not None:
                continue
            base = t.title + (f"   ·   {t.display_artist}" if t.display_artist else "")
            item.setText(("▶   " + base) if on else base)
            item.setData(PLAYING_ROLE, on)
            f = item.font()
            f.setBold(on)
            item.setFont(f)

    # --- album
    def _play_song(self, idx):
        sounds.play("enter")
        self.player.play_queue(list(self._song_tracks), idx.row())

    def _choose_folder(self):
        import dialogs
        path = dialogs.pick_folder("Cartella della musica", self.get_folder(), parent=self)
        if path:
            self.set_folder(path)
            self.player.load_folder(path)
            self._focus_view()

    # --- tasti comuni a tutte le viste
    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() != QEvent.KeyPress:
            return False
        k = e.key()
        if k == Qt.Key_F and e.modifiers() & Qt.ControlModifier:
            self.ask_search()
            return True
        if k in (Qt.Key_Escape, Qt.Key_Backspace) and obj in (self.board, self.ar_board, self.songs) \
                and self.clear_filters():
            return True
        if k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E, Qt.Key_Tab, Qt.Key_Backtab):
            self.tabStep.emit(-1 if k in (Qt.Key_PageUp, Qt.Key_Q, Qt.Key_Backtab) else 1)
            return True
        if k == Qt.Key_Y:
            self.set_view(self.view + 1)
            return True
        return self._zone_nav(obj, k)

    # --- zone: in alto viste + Cartella, al centro la vista, in basso i comandi di riproduzione
    def _view_widget(self):
        return {"albums": self.board, "artists": self.ar_board, "playlists": self.pl_board, "songs": self.songs,
                "cd": self.cd}[self.view_key()]

    def _to(self, w):
        sounds.play("move")
        w.setFocus()
        return True

    def _zone_nav(self, obj, k) -> bool:
        now = self.now.buttons
        if obj is self.views:
            if k == Qt.Key_Down:
                sounds.play("move")
                self._focus_view()
                return True
            if k == Qt.Key_Right and self.views.index == self._view_count() - 1:
                return self._to(self.search_btn)
            return False
        if obj is self.search_btn:
            if k == Qt.Key_Left:
                return self._to(self.views)
            if k == Qt.Key_Right:
                return self._to(self.folder_btn)
            if k == Qt.Key_Down:
                self._focus_view()
                return True
            return k == Qt.Key_Up
        if obj is self.folder_btn:
            if k == Qt.Key_Left:
                return self._to(self.search_btn)
            if k == Qt.Key_Down:
                self._focus_view()
                return True
            return k in (Qt.Key_Up, Qt.Key_Right)
        if obj in now and getattr(obj, "editing", False):
            return False                       # in regolazione: sinistra/destra le usa il controllo
        if obj in now:
            i = now.index(obj)
            if k == Qt.Key_Left:
                return self._to(now[i - 1]) if i > 0 else True
            if k == Qt.Key_Right:
                return self._to(now[i + 1]) if i < len(now) - 1 else True
            if k == Qt.Key_Up:
                self._focus_view()
                return True
            return k == Qt.Key_Down
        # dalla vista: su/giù oltre il bordo passano alle zone sopra e sotto
        if obj is self.songs and k in (Qt.Key_Left, Qt.Key_Right):
            self.edgeStep.emit(-1 if k == Qt.Key_Left else 1)
            return True
        if obj is self.songs:
            row, n = self.songs.currentRow(), self.songs.count()
            if k == Qt.Key_Up and row <= 0:
                return self._to(self.views)
            if k == Qt.Key_Down and row >= n - 1:
                return self._to(self.now.play_btn)
        return False

    def keyPressEvent(self, e):
        """Tasti non usati dalla vista (es. su/giù oltre il bordo della griglia)."""
        k = e.key()
        if k in (Qt.Key_Left, Qt.Key_Right):
            self.edgeStep.emit(-1 if k == Qt.Key_Left else 1)
        elif k == Qt.Key_Up:
            self._to(self.views)
        elif k == Qt.Key_Down:
            self._to(self.now.play_btn)
        else:
            super().keyPressEvent(e)
