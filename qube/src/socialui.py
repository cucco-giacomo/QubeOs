"""Amici di Steam: la scheda Amici di qView (prima della Home) e la pagina di un amico.

Scheda: tutti gli amici in gruppi (In gioco, In linea, Non in linea), ognuno con la sua foto profilo grande.
Pagina dell'amico: foto, stato, gioco in corso (con la sua immagine), profilo pubblico (riassunto, membro dal,
giochi più giocati) e le azioni, tutte col controller: unisciti alla partita, gioca allo stesso gioco (se è
nella libreria di Qube), scrivi un messaggio (tastiera a schermo di Qube), chat e profilo in Steam.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, \
    QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

import sounds
import steamfriends
import theme
import tiles
from tiles import Tile
from i18n import trf

GREEN = "#5cc85c"           # in linea
BLUE = "#57b6ff"            # in gioco
GREY = "#7a7f8c"            # non in linea / sconosciuto

_avatars: dict = {}


def avatar(path: str, size: int, name: str = "") -> QPixmap:
    """Avatar rotondo (dalla cache di Steam), o l'iniziale su un cerchio colorato."""
    key = (path, size, name[:1])
    pm = _avatars.get(key)
    if pm is not None:
        return pm
    if len(_avatars) > 400:
        _avatars.clear()
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addEllipse(QRectF(0, 0, size, size))
    p.setClipPath(clip)
    src = QPixmap(path) if path else QPixmap()
    if not src.isNull():
        p.drawPixmap(QRectF(0, 0, size, size), src, QRectF(src.rect()))
    else:
        hue = sum(map(ord, name or "?")) * 37 % 360
        p.fillRect(QRectF(0, 0, size, size), QColor.fromHsv(hue, 120, 150))
        p.setPen(QColor("#ffffff"))
        p.setFont(theme.font_px(max(8, int(size * 0.45)), QFont.Bold))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    _avatars[key] = pm
    return pm


def state_color(f) -> str:
    return BLUE if f.appid else GREEN if f.online else GREY


def _ring(p: QPainter, r: QRectF, color: str, width: float):
    from PySide6.QtGui import QPen
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(color), width))
    p.drawEllipse(r)


# --------------------------------------------------------------------------- tessera di un amico

def paint_friend(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    f = tile.data
    p.fillRect(r, QColor(255, 255, 255, 30 if hovered else 18))        # vetro
    color = state_color(f) if f.state != -1 else None
    if color:
        bar = QColor(color)
        bar.setAlpha(210)
        p.fillRect(QRectF(r.x(), r.y(), lp * 0.28, r.height()), bar)
    m = lp * 0.9
    size = min(r.height() - 2 * m, lp * 4.4)
    ar = QRectF(r.x() + m + lp * 0.3, r.y() + (r.height() - size) / 2, size, size)
    px = int(size * dpr)
    p.drawPixmap(ar, avatar(f.avatar, px, f.display), QRectF(0, 0, px, px))
    if color:
        _ring(p, ar.adjusted(-1.5, -1.5, 1.5, 1.5), color, max(2.0, lp * 0.16))
    tx = ar.right() + m
    tw = r.right() - m - tx
    nf = theme.font_px(int(lp * 1.05), QFont.Bold)
    sf = theme.font_px(int(lp * 0.85))
    nh, sh = QFontMetrics(nf).height(), QFontMetrics(sf).height()
    top = r.y() + (r.height() - nh - sh) / 2
    p.setFont(nf)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(tx, top, tw, nh), Qt.AlignLeft | Qt.AlignVCenter,
               QFontMetrics(nf).elidedText(f.display, Qt.ElideRight, int(tw)))
    p.setFont(sf)
    p.setPen(QColor(BLUE) if f.appid else QColor(255, 255, 255, 170))
    p.drawText(QRectF(tx, top + nh, tw, sh), Qt.AlignLeft | Qt.AlignVCenter,
               QFontMetrics(sf).elidedText(f.status or "Amico", Qt.ElideRight, int(tw)))


tiles.PAINTERS["friend"] = paint_friend


# --------------------------------------------------------------------------- scheda Amici
_squares: dict = {}


def avatar_square(path: str, size: int, name: str = "", radius: float = 0.0) -> QPixmap:
    """Foto profilo quadrata (angoli arrotondati), o l'iniziale su un colore."""
    key = (path, size, name[:1], int(radius))
    pm = _squares.get(key)
    if pm is not None:
        return pm
    if len(_squares) > 300:
        _squares.clear()
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(clip)
    src = QPixmap(path) if path else QPixmap()
    if not src.isNull():
        p.drawPixmap(QRectF(0, 0, size, size), src, QRectF(src.rect()))
    else:
        hue = sum(map(ord, name or "?")) * 37 % 360
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0, QColor.fromHsv(hue, 120, 170))
        g.setColorAt(1, QColor.fromHsv((hue + 40) % 360, 140, 110))
        p.fillRect(QRectF(0, 0, size, size), g)
        p.setPen(QColor("#ffffff"))
        p.setFont(theme.font_px(max(8, int(size * 0.42)), QFont.Bold))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, (name[:1] or "?").upper())
    p.end()
    _squares[key] = pm
    return pm


def best_avatar(f) -> str:
    """Immagine grande scaricata dal profilo, altrimenti quella della cache di Steam."""
    prof = steamfriends._profiles.get(f.steamid64)
    return (prof.avatar if prof is not None and prof.avatar else "") or f.avatar


def paint_friend_card(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    """Tessera verticale: foto profilo grande in alto, nome e stato sotto (colore dello stato)."""
    f = tile.data
    p.fillRect(r, QColor(255, 255, 255, 30 if hovered else 16))                # vetro
    color = state_color(f) if f.state != -1 else None
    m = lp * 0.7
    side = min(r.width() - 2 * m, r.height() - lp * 4.6)
    ar = QRectF(r.x() + (r.width() - side) / 2, r.y() + m, side, side)
    px = int(side * dpr)
    p.save()
    if f.state == steamfriends.OFFLINE:
        p.setOpacity(0.55)
    p.drawPixmap(ar, avatar_square(best_avatar(f), px, f.display, lp * 0.6 * dpr), QRectF(0, 0, px, px))
    p.restore()
    if color:
        # pallino dello stato nell'angolo della foto, con un bordo scuro
        d = lp * 1.25
        dot = QRectF(ar.right() - d * 0.85, ar.bottom() - d * 0.85, d, d)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(15, 18, 26))
        p.drawEllipse(dot.adjusted(-lp * 0.18, -lp * 0.18, lp * 0.18, lp * 0.18))
        p.setBrush(QColor(color))
        p.drawEllipse(dot)
    nf = theme.font_px(int(lp * 1.05), QFont.Bold)
    sf = theme.font_px(int(lp * 0.82))
    tw = r.width() - 2 * m
    y = ar.bottom() + lp * 0.55
    p.setFont(nf)
    p.setPen(QColor("#ffffff"))
    nh = QFontMetrics(nf).height()
    p.drawText(QRectF(r.x() + m, y, tw, nh), Qt.AlignHCenter | Qt.AlignVCenter,
               QFontMetrics(nf).elidedText(f.display, Qt.ElideRight, int(tw)))
    p.setFont(sf)
    p.setPen(QColor(BLUE) if f.appid else QColor(255, 255, 255, 165))
    status = f.game if f.game else (f.status or "Amico")
    p.drawText(QRectF(r.x() + m, y + nh, tw, QFontMetrics(sf).height() * 1.2), Qt.AlignHCenter | Qt.AlignTop,
               QFontMetrics(sf).elidedText(status, Qt.ElideRight, int(tw)))


tiles.PAINTERS["friendcard"] = paint_friend_card


def friend_groups(snap) -> list:
    """Gruppi per stato (anche per il menu laterale e il conteggio)."""
    friends = snap.friends
    return [("In gioco", [f for f in friends if f.appid]),
            ("In linea", [f for f in friends if f.online and not f.appid]),
            ("Non in linea", [f for f in friends if f.state == OFFLINE_STATE]),
            ("Amici", [f for f in friends if f.state == -1])]


def friends_builder(open_friend):
    """Tessere della scheda Amici (gruppi e amici), per TileBoard.set_builder."""
    def build(rows: int) -> list:
        snap = steamfriends.service().snapshot
        out = []
        # niente tessere-titolo dei gruppi (lasciavano spazi vuoti): l'ordine è già per stato (prima chi gioca,
        # poi chi è in linea, poi gli altri) e il pallino colorato lo dice
        for _label, people in friend_groups(snap):
            for f in people:
                out.append(Tile(f"friend-{f.steamid64}", "friendcard", title=f.display, data=f,
                                action=lambda f=f: open_friend(f)))
        if not out:
            if snap.when:
                msg = ("Steam non è aperto" if "aperto" in (snap.error or "") else
                       "Nessun amico da mostrare: apri Steam ed entra col tuo account")
            else:
                msg = "Lettura degli amici di Steam…"
            out.append(Tile("friends-empty", "action", title=msg, subtitle="X aggiorna", icon="users",
                            action=lambda: None, cs=2))
        return _flow(out, rows)
    return build


def _flow(items: list, rows: int) -> list:
    """Colonna dopo colonna, senza buchi."""
    for i, t in enumerate(items):
        t.col, t.row = divmod(i, max(1, rows))
    return items


def friends_status(snap) -> str:
    if snap.source == "webapi":
        n_on = len(snap.online)
        upd = time.strftime("%H:%M", time.localtime(snap.when)) if snap.when else ""
        return f"{n_on} in linea  ·  {len(snap.friends)} amici  ·  aggiornato alle {upd}"
    if snap.source == "local":
        return "Solo i nomi dagli archivi di Steam: per chi è in linea serve la chiave della Steam Web API"
    if snap.when:
        return f"Amici non disponibili ({snap.error or 'Steam non trovato'})"
    return "Lettura degli amici di Steam…"


def open_steam(url: str) -> None:
    """steam://…: lo apre Esplora risorse come utente normale (Qube è amministratore, Steam no)."""
    import spawn
    if not spawn.open_with_shell(url):
        QDesktopServices.openUrl(QUrl(url))


def join_url(f) -> str:
    return (f"steam://joinlobby/{f.appid}/{f.lobby}/{f.steamid64}" if f.appid and f.lobby else
            f"steam://connect/{f.server}" if f.server else "")


# --------------------------------------------------------------------------- messaggio senza mouse
class QuickMessage:
    """Messaggio a un amico scritto con la tastiera a schermo di Qube: Qube apre la sua chat di Steam e, quando
    la finestra della chat è davanti (processo di Steam, titolo col nome dell'amico), incolla e invia. Se la
    finestra giusta non arriva, non scrive da nessuna parte: il messaggio resta negli appunti."""

    def __init__(self, f, text: str, on_result):
        from PySide6.QtGui import QGuiApplication
        self.f, self.text, self.on_result = f, text, on_result
        QGuiApplication.clipboard().setText(text)
        open_steam(f"steam://friends/message/{f.steamid64}")
        self.tries = 0
        self.timer = QTimer(interval=250, timeout=self._poll)
        self.timer.start()

    def _poll(self):
        import winctl
        self.tries += 1
        fg = winctl.foreground_window()
        ok = False
        if fg is not None:
            exe = (fg[2] or "").replace("\\", "/").rsplit("/", 1)[-1].lower()
            title = winctl.window_title(fg[0]).casefold()
            names = {n.casefold() for n in (self.f.name, self.f.display, self.f.nickname) if n}
            ok = exe in ("steamwebhelper.exe", "steam.exe") and any(n in title for n in names)
        if ok:
            self.timer.stop()
            QTimer.singleShot(350, self._send)
        elif self.tries > 32:                      # 8 secondi
            self.timer.stop()
            self.on_result(False)

    def _send(self):
        import appinput
        appinput.press_keys([0x11, 0x56])          # Ctrl+V
        QTimer.singleShot(150, lambda: (appinput.press_keys([0x0D]), self.on_result(True)))   # Invio


# --------------------------------------------------------------------------- pagina di un amico
class FriendPage(QWidget):
    """Un amico: foto grande, stato, gioco in corso, profilo pubblico e azioni (su/giù, A, B indietro)."""
    back = Signal()

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QHBoxLayout
        from qsettings import RowList, TextPrompt
        self.ctl = ctl
        self.k = k
        self.f = None
        self.prof = None
        self._art = QPixmap()
        self._art_for = 0
        px = lambda n: int(n * k)
        root = QHBoxLayout(self)
        root.setContentsMargins(px(110), px(90), px(110), px(70))
        root.setSpacing(px(70))
        left = QVBoxLayout()
        left.setSpacing(px(10))
        self.photo = QLabel()
        self.photo.setFixedSize(px(380), px(380))
        left.addWidget(self.photo)
        left.addSpacing(px(14))
        self.name = QLabel()
        self.name.setFont(theme.font_px(px(50), QFont.Bold))
        self.name.setWordWrap(True)
        self.name.setStyleSheet(f"color: {theme.TEXT};")
        self.name.setMaximumWidth(px(560))
        left.addWidget(self.name)
        self.real = QLabel()
        self.real.setFont(theme.font_px(px(20)))
        self.real.setStyleSheet(f"color: {theme.MUTED};")
        left.addWidget(self.real)
        self.state = QLabel()
        self.state.setFont(theme.font_px(px(22), QFont.DemiBold))
        self.state.setWordWrap(True)
        self.state.setMaximumWidth(px(560))
        left.addWidget(self.state)
        left.addStretch(1)
        root.addLayout(left)
        right = QVBoxLayout()
        right.setSpacing(px(12))
        self.actions = RowList(k)
        self.actions.pad_hints = True
        self.actions.clicked.connect(lambda i, _f: self._run(i))
        right.addWidget(self.actions)
        right.addSpacing(px(18))
        self.about_title = QLabel("Profilo")
        f = theme.font_px(px(14), QFont.Bold)
        f.setCapitalization(QFont.AllUppercase)
        f.setLetterSpacing(QFont.AbsoluteSpacing, px(1.6))
        self.about_title.setFont(f)
        self.about_title.setStyleSheet(f"color: {theme.MUTED};")
        right.addWidget(self.about_title)
        self.about = QLabel()
        self.about.setWordWrap(True)
        self.about.setFont(theme.font_px(px(18)))
        self.about.setStyleSheet(f"color: {theme.TEXT};")
        self.about.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        right.addWidget(self.about, 1)
        root.addLayout(right, 1)
        self.prompt = TextPrompt(self, k)
        self.setFocusPolicy(Qt.StrongFocus)

    # --- contenuto
    def show_friend(self, f):
        self.f = f
        self.prof = steamfriends.profile(f.steamid64, self._got_profile)
        self._art = QPixmap()
        self._art_for = f.appid
        if f.appid:
            path = steamfriends.game_art(f.appid, self._got_art)
            if path:
                self._art = QPixmap(path)
        self._fill()
        rows = self._rows()
        self.actions.set_rows(rows, 0)
        self.actions.setFixedHeight(int(len(rows) * 108 * self.k + 16 * self.k))
        self.setFocus()

    def _got_profile(self, prof):
        if self.f is not None and prof.steamid64 == self.f.steamid64:
            self.prof = prof
            self._fill()

    def _got_art(self, path):
        if path and self.f is not None and self.f.appid == self._art_for:
            self._art = QPixmap(path)
            self.update()

    def _fill(self):
        f, prof = self.f, self.prof
        px = lambda n: int(n * self.k)
        path = (prof.avatar if prof is not None and prof.avatar else "") or f.avatar
        dpr = self.devicePixelRatioF()
        pm = QPixmap(avatar_square(path, int(px(380) * dpr), f.display, px(34) * dpr))
        pm.setDevicePixelRatio(dpr)
        self.photo.setPixmap(pm)
        self.name.setText(f.display)
        real = [x for x in ((prof.name if prof is not None and prof.name and prof.name != f.display else ""),
                            (prof.real if prof is not None else "")) if x]
        self.real.setText("  ·  ".join(real))
        self.real.setVisible(bool(real))
        color = state_color(f) if f.state != -1 else theme.MUTED
        self.state.setText(f.status or "Amico")
        self.state.setStyleSheet(f"color: {color};")
        lines = []
        if prof is None:
            lines.append("Lettura del profilo…")
        elif prof.error:
            lines.append("Profilo non disponibile adesso")
        else:
            if prof.private:
                lines.append("Profilo privato: si vedono solo nome e foto")
            facts = [x for x in ((f"Membro dal {prof.since}" if prof.since else ""), prof.location) if x]
            if facts:
                lines.append("  ·  ".join(facts))
            if prof.summary:
                lines.append(prof.summary)
            if prof.games:
                lines.append("<b>Giochi più giocati</b>")
                for name, recent, total in prof.games:
                    h = f"{total:.0f} ore in tutto" if total else ""
                    r = f"{recent:.1f} nelle ultime 2 settimane".replace(".", ",") if recent else ""
                    lines.append(f"{name}  <span style='color:{theme.MUTED}'>{'  ·  '.join(x for x in (h, r) if x)}</span>")
        import html
        self.about.setText("<br>".join(x if x.startswith(("<b>",)) or "<span" in x else html.escape(x).replace("\n", "<br>")
                                       for x in lines))
        self.update()

    def _rows(self) -> list:
        from qsettings import Row
        f = self.f
        rows = []
        url = join_url(f)
        if url:
            rows.append(Row("action", "Unisciti alla partita", f.game or f.status, icon="play",
                            run=lambda: self._steam(url, "Mi unisco alla partita…")))
        game = self._library_game(f.appid)
        if game is not None:
            rows.append(Row("action", trf("Gioca a {}", game.name), "Dalla tua libreria, con Qube", icon="gamepad",
                            run=lambda: self.ctl.launch(game)))
        rows.append(Row("action", "Scrivi un messaggio", "Con la tastiera di Qube: lo invia la chat di Steam",
                        icon="users", run=self._write))
        rows.append(Row("action", "Apri la chat in Steam", "Nella finestra di Steam", icon="users",
                        run=lambda: self._steam(f"steam://friends/message/{f.steamid64}", "Apro la chat…")))
        rows.append(Row("action", "Profilo completo in Steam", "Commenti, giochi, schermate", icon="info",
                        run=lambda: self._steam(f"steam://url/SteamIDPage/{f.steamid64}", "Apro Steam…")))
        return rows

    def _library_game(self, appid: int):
        if not appid:
            return None
        return next((g for g in self.ctl.store.games if getattr(g, "platform", "") == "steam" and
                     str(getattr(g, "appid", "")) == str(appid)), None)

    def _steam(self, url: str, msg: str):
        open_steam(url)
        win = self.window()
        if hasattr(win, "toast"):
            win.toast(msg)

    def _write(self):
        f = self.f
        self.prompt.ask(trf("Messaggio per {}", f.display), "", self._send)

    def _send(self, text: str):
        text = text.strip()
        if not text:
            return
        win = self.window()

        def result(ok: bool):
            import winctl
            if win is not None:
                winctl.bring_to_front(int(win.winId()))
                if hasattr(win, "toast"):
                    win.toast(trf("Messaggio inviato a {}", self.f.display) if ok else
                              "Chat aperta: il messaggio è negli appunti (Ctrl+V)")
        self._msg = QuickMessage(self.f, text, result)

    def _run(self, i: int):
        if 0 <= i < len(self.actions.rows) and self.actions.rows[i].run:
            sounds.play("enter")
            self.actions.rows[i].run()

    # --- comandi e disegno
    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self.back.emit()
        elif k == Qt.Key_Up:
            self.actions.move(-1)
        elif k == Qt.Key_Down:
            self.actions.move(1)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._run(self.actions.current)
        elif k in (Qt.Key_X, Qt.Key_F5):
            sounds.play("enter")
            steamfriends._profiles.pop(self.f.steamid64, None)
            self.show_friend(self.f)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.BG))
        if not self._art.isNull():
            # immagine del gioco in corso, a tutto schermo e velata
            src = self._art.rect()
            scale = max(w / src.width(), h / src.height())
            tw, th = src.width() * scale, src.height() * scale
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setOpacity(0.55)
            p.drawPixmap(QRectF((w - tw) / 2, (h - th) / 2, tw, th), self._art, QRectF(src))
            p.setOpacity(1.0)
        # velo del colore di fondo del tema: sui temi chiari è chiaro, così testi e righe (colori del tema) si
        # leggono sempre (prima era sempre scuro e sui temi chiari il nome spariva)
        veil = QColor(theme.BG) if not theme.DARK else QColor(10, 12, 18)
        g = QLinearGradient(0, 0, w, 0)
        for at, a in ((0.0, 235), (0.55, 205), (1.0, 175)):
            c = QColor(veil)
            c.setAlpha(a)
            g.setColorAt(at, c)
        p.fillRect(self.rect(), g)
        if self._art.isNull():
            glow = QLinearGradient(0, 0, w, h)
            c1 = QColor(23, 36, 52, 200) if theme.DARK else theme.qcolor(theme.BG, 120)
            c2 = QColor(theme.ACCENT)
            c2.setAlpha(60)
            glow.setColorAt(0.0, c1)
            glow.setColorAt(1.0, c2)
            p.fillRect(self.rect(), glow)


OFFLINE_STATE = steamfriends.OFFLINE
