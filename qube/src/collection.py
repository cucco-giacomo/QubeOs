"""Pagina a schermo intero di un album o di una playlist (come la pagina dei giochi in qView).

Sfondo ricavato dalla copertina, copertina grande, titolo e informazioni, pulsanti
(Riproduci, Casuale, Aggiungi a playlist / Rinomina, Elimina) ed elenco dei brani.
Col controller: su/giù tra pulsanti ed elenco, A riproduce, Y aggiunge il brano a una playlist
(nelle playlist: lo toglie), LB/RB spostano il brano nella playlist, B torna indietro.
"""
import random

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

import icons
import musiclib
import sounds
import theme
from confirm import ConfirmPanel
from qsettings import Prompt, Row, RowList, TextPrompt
from visualizer import Visualizer
from widgets import Button


def fmt_time(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def fmt_total(sec: float) -> str:
    if sec < 60:
        return f"{int(sec)} s"
    m = int(round(sec / 60))
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def cover_pixmap(path: str, title: str, artist: str, size: int, radius: float, dpr: float) -> QPixmap:
    px = max(1, int(size * dpr))
    img = musiclib.cover_image(path, px) if path else QImage()
    if img.isNull():
        img = musiclib.placeholder(title, artist, px)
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


def collage_pixmap(covers: list, size: int, radius: float, dpr: float) -> QPixmap:
    """Copertina di una playlist: fino a 4 copertine dei suoi album."""
    px = max(1, int(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, px, px), radius * dpr, radius * dpr)
    p.setClipPath(clip)
    if not covers:
        g = QLinearGradient(0, 0, px, px)
        g.setColorAt(0, QColor(theme.ACCENT))
        g.setColorAt(1, QColor(theme.ACCENT).darker(220))
        p.fillRect(QRectF(0, 0, px, px), g)
        s = px * 0.36
        p.drawPixmap(QRectF((px - s) / 2, (px - s) / 2, s, s).toRect(), icons.pixmap("music", "#ffffff", int(s), dpr=1))
    else:
        cells = 1 if len(covers) < 2 else 2
        cs = px / cells
        order = [0, 1, 1, 0] if len(covers) == 2 else [0, 1, 2, 0] if len(covers) == 3 else [0, 1, 2, 3]
        for i in range(cells * cells):
            path, title, artist = covers[order[i] if cells == 2 else 0]
            img = musiclib.cover_image(path, int(cs)) if path else QImage()
            if img.isNull():
                img = musiclib.placeholder(title, artist, int(cs), label=False)
            p.drawImage(QRectF((i % cells) * cs, (i // cells) * cs, cs, cs), img)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


# --------------------------------------------------------------------------- elenco dei brani

class TrackList(QWidget):
    activated = Signal(int)          # A: riproduci da qui
    extra = Signal(int)              # Y: aggiungi a playlist / togli dalla playlist
    moved = Signal(int, int)         # LB/RB nelle playlist: sposta il brano
    leave_left = Signal()            # sinistra: si torna ai pulsanti (stanno a sinistra dell'elenco)
    leave_down = Signal()            # giù dall'ultimo brano: barra del lettore

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.tracks: list = []
        self.row = 0
        self.playing_path = ""
        self.show_album = False      # nelle playlist: anche artista e album
        self.reorder = False
        self._scroll = 0
        self._hover = -1
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)

    def set_tracks(self, tracks: list, keep: bool = False):
        self.tracks = list(tracks)
        if not keep:
            self.row, self._scroll = 0, 0
        self.row = max(0, min(self.row, len(self.tracks) - 1))
        self._ensure_visible()
        self.update()

    def rh(self) -> float:
        return (64 if self.show_album else 54) * self.k

    def visible_rows(self) -> int:
        return max(1, int(self.height() // self.rh()))

    def _ensure_visible(self):
        n = self.visible_rows()
        if self.row < self._scroll:
            self._scroll = self.row
        elif self.row >= self._scroll + n:
            self._scroll = self.row - n + 1
        self._scroll = max(0, min(self._scroll, max(0, len(self.tracks) - n)))

    def set_row(self, i: int, sound: bool = True):
        i = max(0, min(len(self.tracks) - 1, i))
        if i != self.row and sound:
            sounds.play("move")
        self.row = i
        self._ensure_visible()
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Left:
            self.leave_left.emit()
            return
        if not self.tracks:
            e.ignore()
            return
        if k == Qt.Key_Up:
            self.set_row(self.row - 1)
        elif k == Qt.Key_Down:
            if self.row >= len(self.tracks) - 1:
                self.leave_down.emit()
            else:
                self.set_row(self.row + 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            sounds.play("enter")
            self.activated.emit(self.row)
        elif k == Qt.Key_Y:
            self.extra.emit(self.row)
        elif self.reorder and k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E):
            self.moved.emit(self.row, -1 if k in (Qt.Key_PageUp, Qt.Key_Q) else 1)
        else:
            e.ignore()

    def _row_at(self, y: float) -> int:
        i = self._scroll + int(y // self.rh())
        return i if 0 <= i < len(self.tracks) else -1

    def mouseMoveEvent(self, e):
        h = self._row_at(e.position().y())
        if h != self._hover:
            self._hover = h
            self.setCursor(Qt.PointingHandCursor if h >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        self.setFocus()
        i = self._row_at(e.position().y())
        if i < 0:
            return
        self.set_row(i, sound=False)
        if e.button() == Qt.RightButton:
            self.extra.emit(i)

    def mouseDoubleClickEvent(self, e):
        i = self._row_at(e.position().y())
        if i >= 0:
            sounds.play("enter")
            self.activated.emit(i)

    def wheelEvent(self, e):
        n = self.visible_rows()
        notches = e.angleDelta().y() / 120
        step = -max(1, round(abs(notches))) if notches > 0 else max(1, round(abs(notches)))
        self._scroll = max(0, min(max(0, len(self.tracks) - n), self._scroll + step))
        self.update()

    def paintEvent(self, e):
        k = self.k
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if not self.tracks:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(int(20 * k)))
            p.drawText(QRectF(self.rect()).adjusted(20 * k, 0, 0, 0), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       "Ancora nessun brano.\nApri un album e premi Y su un brano (o «Aggiungi a playlist»).")
            return
        rh = self.rh()
        nf = theme.font_px(int(16 * k), QFont.DemiBold)
        tf = theme.font_px(int(19 * k))
        tfb = theme.font_px(int(19 * k), QFont.Bold)
        sf = theme.font_px(int(14 * k))
        w = self.width()
        for j in range(self.visible_rows() + 1):
            i = self._scroll + j
            if i >= len(self.tracks):
                break
            t = self.tracks[i]
            y = j * rh
            r = QRectF(0, y + 2 * k, w - 10 * k, rh - 4 * k)
            sel = i == self.row and self.hasFocus()
            playing = t.path == self.playing_path
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(r, 10 * k, 10 * k)
            elif i == self._hover or (i == self.row and not self.hasFocus()):
                p.setPen(Qt.NoPen)
                p.setBrush(theme.qcolor(theme.TEXT, 16))
                p.drawRoundedRect(r, 10 * k, 10 * k)
            if playing and not sel:
                p.setPen(Qt.NoPen)
                p.setBrush(theme.qcolor(theme.ACCENT, 46))
                p.drawRoundedRect(r, 10 * k, 10 * k)
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(QRectF(r.x(), r.y() + r.height() * 0.2, 4 * k, r.height() * 0.6), 2 * k, 2 * k)
            fg = QColor(theme.ACCENT_TEXT if sel else theme.TEXT)
            muted = QColor(theme.ACCENT_TEXT if sel else theme.MUTED)
            if not sel:
                muted.setAlpha(255)
            num = "▶" if playing else str(t.number if (t.number and not self.show_album) else i + 1)
            p.setFont(nf)
            p.setPen(QColor(theme.ACCENT_HOVER) if playing and not sel else muted)
            p.drawText(QRectF(r.x() + 16 * k, r.y(), 40 * k, r.height()), Qt.AlignLeft | Qt.AlignVCenter, num)
            dur = fmt_time(t.duration) if t.duration else ""
            dw = QFontMetrics(nf).horizontalAdvance(dur) + 16 * k
            x = r.x() + 62 * k
            tw = r.right() - x - dw - 12 * k
            font = tfb if playing else tf
            p.setFont(font)
            p.setPen(fg)
            if self.show_album:
                th = QFontMetrics(font).height()
                sh = QFontMetrics(sf).height()
                top = r.center().y() - (th + sh) / 2
                p.drawText(QRectF(x, top, tw, th), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(font).elidedText(t.title, Qt.ElideRight, int(tw)))
                p.setFont(sf)
                p.setPen(muted)
                sub = "  ·  ".join(v for v in (t.display_artist, t.album) if v)
                p.drawText(QRectF(x, top + th, tw, sh), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(sf).elidedText(sub, Qt.ElideRight, int(tw)))
            else:
                name = t.title
                p.drawText(QRectF(x, r.y(), tw, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                           QFontMetrics(font).elidedText(name, Qt.ElideRight, int(tw)))
            p.setFont(nf)
            p.setPen(muted)
            p.drawText(QRectF(r.right() - dw - 12 * k, r.y(), dw, r.height()), Qt.AlignRight | Qt.AlignVCenter, dur)
        n = self.visible_rows()
        if len(self.tracks) > n:
            frac = self._scroll / max(1, len(self.tracks) - n)
            th = max(30 * k, self.height() * n / len(self.tracks))
            ty = (self.height() - th) * frac
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.TEXT, 50))
            p.drawRoundedRect(QRectF(w - 4 * k, ty, 3 * k, th), 1.5 * k, 1.5 * k)


# --------------------------------------------------------------------------- scelta della playlist

class PlaylistChooser(Prompt):
    """"Aggiungi a playlist": elenco delle playlist + "Nuova playlist…"."""

    def __init__(self, parent, k):
        super().__init__(parent, k)
        self.title = self.label(26, bold=True)
        self.list = RowList(k)
        self.list.pad_hints = True                 # A e frecce disegnate sulla riga scelta
        self.list.setMinimumSize(int(820 * k), int(420 * k))
        self.list.clicked.connect(lambda i, f: self._click(self.list.rows[i], f))
        self.body.addWidget(self.title)
        self.body.addWidget(self.list)
        self.hint = self.label(17, muted=True)
        self.hint.setText(icons.keys_text("A sceglie  ·  B annulla"))
        self.body.addWidget(self.hint)

    def ask(self, title: str, rows: list):
        self.title.setText(title)
        self.list.set_rows(rows, 0)
        choices = any(r.kind in ("choice", "toggle") for r in rows)
        self.hint.setText(icons.keys_text("A sceglie  ·  ← → cambia  ·  B chiude" if choices else "A sceglie  ·  B annulla"))
        self.open()

    def _run(self, row):
        if row.kind in ("choice", "toggle"):
            self._step(row, 1)                  # A su una scelta: valore successivo (il pannello resta aperto)
            return
        if row.run:
            self.close_prompt()
            row.run()

    def _click(self, row, frac):
        if row.kind == "choice" and frac is not None and frac >= 0:
            self._step(row, -1 if frac < 0.5 else 1)     # clic a sinistra o a destra del valore
        else:
            self._run(row)

    def _step(self, row, step: int):
        """Scelte e interruttori si cambiano qui dentro, con sinistra/destra o A."""
        if row.kind == "toggle":
            sounds.play("toggle")
            row.set(not row.get())
        elif row.kind == "choice" and row.options:
            values = [v for v, _ in row.options]
            cur = row.get()
            i = values.index(cur) if cur in values else 0
            sounds.play("move")
            row.set(values[(i + step) % len(values)])
        else:
            return
        self.list.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Up:
            self.list.move(-1)
        elif k == Qt.Key_Down:
            self.list.move(1)
        elif k in (Qt.Key_Left, Qt.Key_Right) and self.list.row() is not None:
            self._step(self.list.row(), -1 if k == Qt.Key_Left else 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter) and self.list.row() is not None:
            sounds.play("enter")
            self._run(self.list.row())
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self.close_prompt()


# --------------------------------------------------------------------------- pagina

class CollectionPage(QWidget):
    back = Signal()

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.player = ctl.music
        self.k = k
        self.album = None
        self.pid = ""
        self._bg = None
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        px = self.px

        root = QVBoxLayout(self)
        root.setContentsMargins(px(80), px(34), px(80), px(10))
        root.setSpacing(0)
        top = QHBoxLayout()
        self.back_btn = Button()
        self.back_btn.setObjectName("Ghost")
        self.back_btn.setFocusPolicy(Qt.NoFocus)
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setIcon(icons.icon("back", theme.TEXT, px(20)))
        self.back_btn.setIconSize(QSize(px(20), px(20)))
        self.back_btn.setText("  Musica")
        self.back_btn.clicked.connect(self._go_back)
        top.addWidget(self.back_btn)
        top.addStretch(1)
        root.addLayout(top)
        root.addSpacing(px(18))

        body = QHBoxLayout()
        body.setSpacing(px(56))
        left = QVBoxLayout()
        left.setSpacing(0)
        self.cover_size = px(400)               # si rimpicciolisce se lo schermo è basso (_fit_cover)
        self.cover = QLabel()
        self.cover.setFixedSize(self.cover_size, self.cover_size)
        left.addWidget(self.cover)
        self._left = left
        left.addSpacing(px(22))
        self.kind = QLabel()
        self.kind.setFont(theme.font_px(px(14), QFont.Bold))
        self.kind.setStyleSheet(f"color: {theme.ACCENT_HOVER};")
        self.title = QLabel()
        self.title.setFont(theme.font_px(px(36), QFont.Bold))
        self.title.setWordWrap(True)
        self.title.setFixedWidth(px(400))
        self.title.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self.artist = QLabel()
        self.artist.setFont(theme.font_px(px(21), QFont.DemiBold))
        self.artist.setFixedWidth(px(400))
        self.meta = QLabel()
        self.meta.setFont(theme.font_px(px(16)))
        self.meta.setStyleSheet(f"color: {theme.MUTED};")
        for w in (self.kind, self.title, self.artist, self.meta):
            left.addWidget(w)
            left.addSpacing(px(4))
        left.addSpacing(px(18))
        self.buttons_row = QHBoxLayout()
        self.buttons_row.setSpacing(px(10))
        self.play_btn = self._button("  Riproduci", "play", self.play_all, primary=True)
        self.shuffle_btn = self._button("  Casuale", "refresh", self.play_shuffle)
        self.add_btn = self._button("", "plus", self.add_all_to_playlist, tip="Aggiungi tutto a una playlist")
        self.rename_btn = self._button("", "edit", self.rename, tip="Rinomina la playlist")
        self.delete_btn = self._button("", "trash", self.delete, tip="Elimina la playlist")
        for b in (self.play_btn, self.shuffle_btn, self.add_btn, self.rename_btn, self.delete_btn):
            self.buttons_row.addWidget(b)
        self.buttons_row.addStretch(1)
        left.addLayout(self.buttons_row)
        left.addStretch(1)
        body.addLayout(left)

        right = QVBoxLayout()
        right.setSpacing(px(8))
        self.list_head = QLabel()
        self.list_head.setFont(theme.font_px(px(15), QFont.Bold))
        self.list_head.setStyleSheet(f"color: {theme.MUTED};")
        right.addWidget(self.list_head)
        self.tracks = TrackList(k)
        self.tracks.activated.connect(self.play_from)
        self.tracks.extra.connect(self._track_extra)
        self.tracks.moved.connect(self._move_track)
        self.tracks.leave_left.connect(self._focus_buttons)
        self.tracks.leave_down.connect(self._focus_now)
        right.addWidget(self.tracks, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.viz = Visualizer(self.player, k)
        self.viz.setFixedHeight(px(70))
        root.addSpacing(px(8))
        root.addWidget(self.viz)

        # barra del lettore (brano, posizione, comandi, volume) sotto il visualizzatore, come nella
        # scheda Musica
        from musicui import NowPlaying
        self.now = NowPlaying(self.player, k)
        m = self.now.layout().contentsMargins()
        self.now.layout().setContentsMargins(0, m.top(), 0, m.bottom())
        root.addWidget(self.now)
        for w in self.now.buttons:
            w.installEventFilter(self)

        self.chooser = PlaylistChooser(self, k)
        self.prompt = TextPrompt(self, k)
        self.confirm = ConfirmPanel(self, k)
        self.player.trackChanged.connect(self._on_track_marked)
        self.player.playlistsChanged.connect(self._playlists_changed)
        self.player.libraryChanged.connect(self._library_changed)

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    # --- misure: su schermi bassi la copertina si rimpicciolisce, la pagina non esce dallo schermo
    def minimumSizeHint(self):
        return QSize(self.px(600), self.px(300))

    def _fit_cover(self):
        px = self.px
        others = self.layout().sizeHint().height() - self.cover.height()
        side = max(px(120), min(px(400), self.height() - others))
        if side != self.cover_size:
            self.cover_size = side
            self.cover.setFixedSize(side, side)
            if self.album is not None or self.pid:
                self._fill_header()

    def _button(self, text, icon_name, slot, primary=False, tip="") -> Button:
        px = self.px
        b = Button(text)
        b.setCursor(Qt.PointingHandCursor)
        b.setIcon(icons.icon(icon_name, theme.ACCENT_TEXT if primary else theme.TEXT, px(20)))
        b.setIconSize(QSize(px(20), px(20)))
        b.setMinimumHeight(px(56))
        if not text:
            b.setFixedWidth(px(56))
        if tip:
            b.setToolTip(tip)
        if primary:
            b.setObjectName("Primary")
        sel = "QPushButton#Primary" if primary else "QPushButton"
        b.setStyleSheet(f"{sel} {{ font-size: {px(18)}px; font-weight: 600; border-radius: {px(12)}px;"
                        f" padding: 0 {px(20) if text else 0}px; }}"
                        f"{sel}:focus {{ border: {px(3)}px solid {theme.TEXT}; }}")
        b.clicked.connect(slot)
        b.installEventFilter(self)
        return b

    def _visible_buttons(self) -> list:
        return [b for b in (self.play_btn, self.shuffle_btn, self.add_btn, self.rename_btn, self.delete_btn)
                if not b.isHidden()]

    # --- contenuto
    def show_album(self, album):
        self.album, self.pid = album, ""
        self.kind.setText("ALBUM")
        self.add_btn.show()
        self.rename_btn.hide()
        self.delete_btn.hide()
        self.tracks.show_album = False
        self.tracks.reorder = False
        self.tracks.set_tracks(album.tracks)
        self._fill_header()
        self._focus_start()

    def show_playlist(self, pid: str):
        self.album, self.pid = None, pid
        self.kind.setText("PLAYLIST")
        self.add_btn.hide()
        self.rename_btn.show()
        self.delete_btn.show()
        self.tracks.show_album = True
        self.tracks.reorder = True
        self.tracks.set_tracks(self._playlist_tracks())
        self._fill_header()
        self._focus_start()

    def _playlist_tracks(self) -> list:
        return self.player.playlists.resolve(self.pid, self.player.library)

    def _focus_start(self):
        self._mark_playing()
        self._last_button = self.play_btn
        (self.play_btn if self.tracks.tracks else self.tracks).setFocus()

    def current_tracks(self) -> list:
        return self.tracks.tracks

    def _fill_header(self):
        dpr = self.devicePixelRatioF()
        tr = self.current_tracks()
        n = len(tr)
        total = sum(t.duration for t in tr)
        if self.album is not None:
            a = self.album
            self.cover.setPixmap(cover_pixmap(a.cover, a.title, a.artist, self.cover_size, self.px(16), dpr))
            self.title.setText(a.title)
            self.artist.setText(a.artist)
            self.artist.show()
            self.meta.setText("  ·  ".join(x for x in (a.year, f"{n} {'brano' if n == 1 else 'brani'}",
                                                      fmt_total(total) if total else "") if x))
            self.list_head.setText("BRANI  ·  A riproduce  ·  Y aggiunge a una playlist  ·  ← pulsanti")
            bg_path, bg_title, bg_artist = a.cover, a.title, a.artist
        else:
            pl = self.player.playlists.get(self.pid) or {"name": "Playlist", "tracks": []}
            covers = []
            for t in tr:
                c = (t.cover, t.album, t.display_artist)
                if c not in covers:
                    covers.append(c)
            self.cover.setPixmap(collage_pixmap(covers[:4], self.cover_size, self.px(16), dpr))
            self.title.setText(pl["name"])
            self.artist.hide()
            missing = len(pl["tracks"]) - n
            self.meta.setText("  ·  ".join(x for x in (f"{n} {'brano' if n == 1 else 'brani'}",
                                                      fmt_total(total) if total else "",
                                                      f"{missing} non trovati" if missing > 0 else "") if x))
            self.list_head.setText("BRANI  ·  A riproduce  ·  Y toglie dalla playlist  ·  LB/RB sposta  ·  ← pulsanti")
            bg_path, bg_title, bg_artist = (covers[0] if covers else ("", pl["name"], ""))
        self.play_btn.setEnabled(n > 0)
        self.shuffle_btn.setEnabled(n > 1)
        self._make_background(bg_path, bg_title, bg_artist)

    def _make_background(self, path, title, artist):
        """Sfondo: la copertina ingrandita e sfocata (riduzione + ingrandimento), scurita."""
        w, h = max(1, self.width()), max(1, self.height())
        img = musiclib.cover_image(path, 64) if path else QImage()
        if img.isNull():
            img = musiclib.placeholder(title, artist, 64, label=False)
        small = img.scaled(24, 24, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        blurred = small.scaled(w, w, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        pm = QPixmap(w, h)
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        p.drawImage(QRectF(0, (h - w) / 2, w, w), blurred)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0.0, theme.qcolor(theme.BG, 70))
        g.setColorAt(0.55, theme.qcolor(theme.BG, 150))
        g.setColorAt(1.0, theme.qcolor(theme.BG, 245))
        p.fillRect(pm.rect(), g)
        hg = QLinearGradient(0, 0, w, 0)
        hg.setColorAt(0.0, theme.qcolor(theme.BG, 150))
        hg.setColorAt(0.5, theme.qcolor(theme.BG, 110))
        hg.setColorAt(1.0, theme.qcolor(theme.BG, 30))
        p.fillRect(pm.rect(), hg)
        p.end()
        self._bg = pm
        self._bg_src = (path, title, artist)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit_cover()
        if getattr(self, "_bg_src", None):
            self._make_background(*self._bg_src)
        for w in (self.chooser, self.prompt, self.confirm):
            if w.isVisible():
                w.setGeometry(self.rect())

    def paintEvent(self, e):
        p = QPainter(self)
        if self._bg is None:
            p.fillRect(e.rect(), QColor(theme.BG))
        else:
            p.drawPixmap(e.rect(), self._bg, e.rect())

    def _on_track_marked(self, _index=None):
        """Metodo (non lambda): Qt scollega da solo il segnale quando la pagina viene chiusa."""
        self._mark_playing()

    def _mark_playing(self):
        cur = self.player.current()
        self.tracks.playing_path = cur.path if cur else ""
        self.tracks.update()

    def _library_changed(self):
        if self.isVisible() and self.pid:
            self.tracks.set_tracks(self._playlist_tracks(), keep=True)
            self._fill_header()

    def _playlists_changed(self):
        if self.isVisible() and self.pid:
            if self.player.playlists.get(self.pid) is None:
                return
            self.tracks.set_tracks(self._playlist_tracks(), keep=True)
            self._fill_header()

    # --- riproduzione
    def play_all(self):
        if self.current_tracks():
            sounds.play("enter")
            self.player.play_queue(self.current_tracks(), 0)

    def play_shuffle(self):
        tr = list(self.current_tracks())
        if tr:
            sounds.play("enter")
            random.shuffle(tr)
            self.player.play_queue(tr, 0)

    def play_from(self, i: int):
        if 0 <= i < len(self.current_tracks()):
            self.player.play_queue(self.current_tracks(), i)

    # --- playlist
    def _chooser_rows(self, paths: list[str], label: str) -> list:
        pls = self.player.playlists
        rows = [Row("action", "Nuova playlist…", f"Crea una playlist con {label}", icon="plus",
                    run=lambda: self._new_playlist(paths))]
        for p in sorted(pls.items, key=lambda p: p["name"].casefold()):
            n = len(p["tracks"])
            rows.append(Row("action", p["name"], f"{n} {'brano' if n == 1 else 'brani'}", icon="music",
                            run=lambda pid=p["id"]: self._add_to(pid, paths)))
        return rows

    def add_all_to_playlist(self):
        tr = self.current_tracks()
        if tr:
            self.chooser.ask("Aggiungi l'album a una playlist",
                             self._chooser_rows([t.path for t in tr if not t.cd], "tutto l'album"))

    def _track_extra(self, i: int):
        tr = self.current_tracks()
        if not (0 <= i < len(tr)):
            return
        t = tr[i]
        if self.pid:
            self._remove_from_playlist(i)
            return
        if t.cd:
            return
        self.chooser.ask(f"Aggiungi «{t.title}» a una playlist", self._chooser_rows([t.path], f"«{t.title}»"))

    def _new_playlist(self, paths: list[str]):
        pls = self.player.playlists
        default = f"Playlist {len(pls.items) + 1}"

        def done(name: str):
            p = pls.create(name or default, paths)
            self.player.playlistsChanged.emit()
            self.ctl._progress(f"Playlist «{p['name']}» creata ({len(p['tracks'])} brani)")
        self.prompt.ask("Nome della nuova playlist", default, done, select=True)

    def _add_to(self, pid: str, paths: list[str]):
        pls = self.player.playlists
        n = pls.add(pid, paths)
        self.player.playlistsChanged.emit()
        name = (pls.get(pid) or {}).get("name", "")
        if n == 0:
            msg = f"Già presenti in «{name}»"
        elif n == 1:
            msg = f"Aggiunto 1 brano a «{name}»"
        else:
            msg = f"Aggiunti {n} brani a «{name}»"
        self.ctl._progress(msg)

    def _remove_from_playlist(self, i: int):
        pls = self.player.playlists
        p = pls.get(self.pid)
        if p is None:
            return
        t = self.current_tracks()[i]
        # indice nella playlist (alcuni brani potrebbero mancare dalla libreria)
        try:
            idx = p["tracks"].index(t.path)
        except ValueError:
            return
        pls.remove_at(self.pid, idx)
        sounds.play("back")
        self.player.playlistsChanged.emit()
        self.ctl._progress(f"«{t.title}» tolto dalla playlist")

    def _move_track(self, i: int, step: int):
        pls = self.player.playlists
        p = pls.get(self.pid)
        tr = self.current_tracks()
        if p is None or not (0 <= i < len(tr)) or not (0 <= i + step < len(tr)):
            return
        a, b = p["tracks"].index(tr[i].path), p["tracks"].index(tr[i + step].path)
        p["tracks"][a], p["tracks"][b] = p["tracks"][b], p["tracks"][a]
        pls.save()
        sounds.play("move")
        self.tracks.row = i + step
        self.player.playlistsChanged.emit()

    def rename(self):
        p = self.player.playlists.get(self.pid)
        if p is None:
            return

        def done(name: str):
            if name:
                self.player.playlists.rename(self.pid, name)
                self.player.playlistsChanged.emit()
        self.prompt.ask("Nuovo nome della playlist", p["name"], done)

    def delete(self):
        p = self.player.playlists.get(self.pid)
        if p is None:
            return

        def yes():
            self.player.playlists.delete(self.pid)
            self.player.playlistsChanged.emit()
            self.ctl._progress(f"Playlist «{p['name']}» eliminata")
            self.back.emit()
        self.confirm.ask("Eliminare la playlist?", f"«{p['name']}» verrà eliminata. I brani restano nella libreria.",
                         "Elimina", yes, icon="trash")

    # --- tasti
    def _go_back(self):
        sounds.play("back")
        self.back.emit()

    def _focus_now(self):
        sounds.play("move")
        self._before_now = self.focusWidget()
        self.now.play_btn.setFocus()

    def _now_key(self, obj, k) -> bool:
        """Tasti sulla barra del lettore: sinistra/destra tra i comandi, su torna dov'eri."""
        now = self.now.buttons
        if getattr(obj, "editing", False):
            return False                         # posizione/volume in modifica: le frecce sono loro
        i = now.index(obj)
        if k == Qt.Key_Left:
            if i > 0:
                sounds.play("move")
                now[i - 1].setFocus()
            return True
        if k == Qt.Key_Right:
            if i < len(now) - 1:
                sounds.play("move")
                now[i + 1].setFocus()
            return True
        if k == Qt.Key_Up:
            back = getattr(self, "_before_now", None)
            if back is None or not back.isVisible():
                back = self.tracks if self.tracks.tracks else (self._visible_buttons() or [None])[0]
            if back is not None:
                sounds.play("move")
                back.setFocus()
            return True
        if k == Qt.Key_Down:
            return True
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            self._go_back()
            return True
        return False

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.KeyPress and obj in self.now.buttons:
            return self._now_key(obj, e.key())
        if e.type() != QEvent.KeyPress or obj not in self._visible_buttons():
            return False
        k = e.key()
        btns = self._visible_buttons()
        i = btns.index(obj)
        if k == Qt.Key_Left and i > 0:
            sounds.play("move")
            btns[i - 1].setFocus()
            return True
        if k == Qt.Key_Right:
            enabled = [b for b in btns[i + 1:] if b.isEnabled()]
            if enabled:
                sounds.play("move")
                enabled[0].setFocus()
            elif self.tracks.tracks:              # l'elenco dei brani sta a destra dei pulsanti
                sounds.play("move")
                self._last_button = obj
                self.tracks.setFocus()
            return True
        if k == Qt.Key_Down:
            self._focus_now()
            return True
        if k == Qt.Key_Up:
            return True
        return False

    def _focus_buttons(self):
        b = getattr(self, "_last_button", None)
        btns = [x for x in self._visible_buttons() if x.isEnabled()]
        if b not in btns:
            b = btns[0] if btns else None
        if b is not None:
            sounds.play("move")
            b.setFocus()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_Backspace):
            self._go_back()
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt: bool) -> bool:
        return False

    def wheelEvent(self, e):
        self.tracks.wheelEvent(e)            # anche col focus sui pulsanti si scorrono i brani

    @property
    def prompt_active(self) -> bool:
        return self.chooser.active or self.prompt.active or self.confirm.active
