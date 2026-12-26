"""Pagina del gioco nello stile della dashboard NXE (Xbox 360, 2008), disegno originale di Qube.

Sullo sfondo del gioco (hero di Steam o quello scelto; senza immagini quello della dashboard): il nome del gioco in alto a sinistra nel carattere
sottile della NXE, sotto la scatola del gioco con la cornice bianca; al centro il pannello ardesia con i lati
appena curvi verso l'interno (come i dialoghi NXE) con le voci — Gioca/Riprendi, Chiudi gioco — e le
informazioni; a destra gli screenshot del gioco (quelli fatti con Steam, poi quelli della vetrina di Steam) che si
alternano in dissolvenza; senza screenshot l'immagine grande del gioco. Le voci si scelgono con su/giù e A, B torna ai canali.
Usata da GamePage quando la dashboard è a canali NXE.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QVBoxLayout, QWidget

import math
import time

import covers
import screens
import nxedialog
import sounds
import theme
from widgets import PLATFORM_NAME, Button, relative_time


class NxeGameView(QWidget):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.k = page.k / 1.3                       # la pagina è già ingrandita per la vista classica
        self.background = None                       # funzione (painter, rect) che disegna lo sfondo NXE
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._box = QWidget(self)                    # le voci, dentro il pannello ardesia
        lay = QVBoxLayout(self._box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(int(6 * self.k))
        self.play_btn = self._item("Gioca", self._play)
        self.kill_btn = self._item("Chiudi gioco", lambda: page.game and page.close_game.emit(page.game))
        self.back_btn = self._item("Torna ai canali", page.back.emit)
        for b in (self.play_btn, self.kill_btn, self.back_btn):
            lay.addWidget(b)
        lay.addStretch(1)
        covers.events().changed.connect(self.update)
        self._clock = QTimer(self, interval=30000, timeout=self.update)
        self._clock.start()
        self._shots: list = []                     # percorsi degli screenshot del gioco mostrato
        self._shot_game = None
        self._cur = 0
        self._fade = 1.0                           # 0→1 durante la dissolvenza dallo screenshot precedente
        self._scaled: dict = {}                    # (percorso, w, h) -> pixmap già ritagliata
        self._slide = QTimer(self, interval=6000, timeout=self._next_shot)
        self._intro_timer = QTimer(self, interval=16, timeout=self._intro_tick)
        self._intro_t0 = 0.0
        self._intro_game = None
        self._intro_from = QPointF()
        self._intro_size = 0.0
        self._anim = QTimer(self, interval=16, timeout=self._fade_step)

    def px(self, n: float) -> float:
        return n * self.k

    def _item(self, text: str, slot) -> Button:
        b = Button(text)
        b.setStyleSheet(nxedialog.button_qss(self.k))
        b.setFixedHeight(int(self.px(52)))
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(slot)
        return b

    def _play(self):
        self.page._on_play()
        self.sync()

    # ------------------------------------------------------------------ dati
    def _load_shots(self, fetch: bool = True):
        game = self.page.game
        self._shot_game = game.id if game else None
        self._shots = screens.all_for(game) if game else []
        self._cur, self._fade = 0, 1.0
        self._scaled.clear()
        if len(self._shots) > 1:
            self._slide.start()
        else:
            self._slide.stop()
        if fetch and game is not None and not screens.store(game):
            gid = game.id
            screens.request(game, done=lambda: self._shots_arrived(gid))
        self.update()

    def _shots_arrived(self, gid):
        if self.page.game is not None and self.page.game.id == gid:
            self._load_shots(fetch=False)

    def _next_shot(self):
        if len(self._shots) < 2 or not self.isVisible():
            return
        self._prev = self._cur
        self._cur = (self._cur + 1) % len(self._shots)
        self._fade = 0.0
        self._anim.start()

    def _fade_step(self):
        self._fade = min(1.0, self._fade + 16 / 700)
        if self._fade >= 1.0:
            self._anim.stop()
        self.update(self._rects()[2].adjusted(-4, -4, 4, 4).toAlignedRect())

    def _shot(self, i: int, w: int, h: int):
        """Screenshot i ritagliato a w×h (None se non è ancora stato letto)."""
        if not self._shots:
            return None
        path = self._shots[i % len(self._shots)]
        key = (str(path), w, h)
        pm = self._scaled.get(key)
        if pm is not None:
            return pm
        src = covers._load(path, wait=False)
        if src is covers.PENDING or src is None or src.isNull():
            return None
        pm = src.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        pm = pm.copy((pm.width() - w) // 2, (pm.height() - h) // 2, w, h)
        if len(self._scaled) > 6:
            self._scaled.clear()
        self._scaled[key] = pm
        return pm

    def _paint_background(self, p: QPainter, game):
        """Sfondo del gioco a tutto schermo, scurito appena perché testo e pannelli si leggano."""
        W, H = self.width(), self.height()
        bg = covers.render_background(game, W, H, wait=False) if game is not None else None
        if bg is None or bg is covers.PENDING or bg.isNull():
            if self.background is not None:
                self.background(p, self.rect())
            else:
                p.fillRect(self.rect(), QColor(theme.BG))
            return
        p.drawPixmap(0, 0, bg)
        v = QLinearGradient(0, 0, 0, H)
        v.setColorAt(0.0, QColor(0, 0, 0, 120))
        v.setColorAt(0.35, QColor(0, 0, 0, 60))
        v.setColorAt(0.75, QColor(0, 0, 0, 110))
        v.setColorAt(1.0, QColor(0, 0, 0, 200))
        p.fillRect(self.rect(), v)
        hg = QLinearGradient(0, 0, W, 0)
        hg.setColorAt(0.0, QColor(0, 0, 0, 90))
        hg.setColorAt(0.6, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), hg)

    def hideEvent(self, e):
        self._slide.stop()
        self._anim.stop()
        self._intro_timer.stop()
        self._lend(False)                            # il cubo torna al suo posto in basso a destra
        self._intro_game = None
        super().hideEvent(e)

    def showEvent(self, e):
        super().showEvent(e)
        if len(self._shots) > 1:
            self._slide.start()

    # ------------------------------------------------------------------ il cubo che diventa il banner
    # Entrando nella pagina il cubo di Qube (in basso a destra) vola dall'altra parte e si apre come una
    # notifica nel banner «Il gioco»; i cubetti che gli girano attorno volano sulle etichette dei generi e
    # sul voto della critica e diventano quelle. INTRO secondi in tutto; uscendo il cubo torna al suo posto.
    INTRO = 2.2
    DELAY = 0.3                                      # la pagina finisce di comparire, poi parte il cubo

    def _logo(self):
        return getattr(self.window(), "nxe_logo", None)

    def _lend(self, on: bool):
        logo = self._logo()
        if logo is not None and logo.lent != on:
            logo.lent = on
            logo.update()

    def _start_intro(self, game):
        logo = self._logo()
        if logo is None or not logo.isVisible() or not self.isVisible():
            self._intro_t0 = 0.0                     # niente cubo (stile senza canali): banner subito
            return
        self._intro_game = game.id
        c = logo.center()
        self._intro_from = QPointF(self.mapFromGlobal(c.toPoint()))
        self._intro_size = logo.cube_size()
        self._intro_t0 = time.monotonic() + self.DELAY
        self._lend(True)
        self._intro_timer.start()

    def _intro_tick(self):
        if time.monotonic() - self._intro_t0 > self.INTRO - self.DELAY:
            self._intro_timer.stop()
        self.update()

    def _intro_time(self) -> float:
        return time.monotonic() - self._intro_t0 if self._intro_t0 else 99.0

    def sync(self):
        """Allinea le voci alla pagina (Gioca/Riprendi/Avvio in corso, Chiudi gioco solo col gioco aperto)."""
        pb = self.page.play_btn
        self.play_btn.setText(pb.text().strip().capitalize() if pb.text().strip() else "Gioca")
        self.play_btn.setEnabled(pb.isEnabled())
        self.kill_btn.setVisible(self.page.running)
        game = self.page.game
        if (game.id if game else None) != self._shot_game:
            self._load_shots()
            if game is not None:                     # descrizione, generi, sviluppatore (una volta per gioco)
                import storeart
                storeart.fetch_info(game, done=covers.events().changed.emit)
        self.update()

    def focus_first(self):
        (self.play_btn if self.play_btn.isEnabled() else self.back_btn).setFocus()

    def _items(self) -> list:
        return [b for b in (self.play_btn, self.kill_btn, self.back_btn) if b.isVisible() and b.isEnabled()]

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Up, Qt.Key_Down):
            items = self._items()
            cur = next((i for i, b in enumerate(items) if b.hasFocus()), -1)
            nxt = cur + (-1 if k == Qt.Key_Up else 1)
            if 0 <= nxt < len(items):
                sounds.play("move")
                items[nxt].setFocus()
            else:
                sounds.play("edge")
            return
        if k in (Qt.Key_Left, Qt.Key_Right):
            sounds.play("edge")
            return
        e.ignore()                                    # B/Esc e gli altri: li gestisce la pagina

    # ------------------------------------------------------------------ disegno
    def _rects(self):
        W, H = self.width(), self.height()
        k = min(W / 1920, H / 1080)
        self.k = k
        top = 210 * k
        box = QRectF(110 * k, top, 340 * k, 476 * k)                     # scatola del gioco (3:4 circa)
        panel = QRectF(box.right() + 46 * k, top, 640 * k, 476 * k)      # pannello ardesia
        art = QRectF(panel.right() + 46 * k, top, W - panel.right() - 46 * k - 110 * k, 0)
        art.setHeight(art.width() * 9 / 16)
        return box, panel, art

    def resizeEvent(self, e):
        box, panel, _art = self._rects()
        k = self.k
        self._box.setGeometry(int(panel.x() + 22 * k), int(panel.y() + 22 * k), int(panel.width() - 44 * k),
                              int(3 * 58 * k))
        for b in (self.play_btn, self.kill_btn, self.back_btn):
            b.setStyleSheet(nxedialog.button_qss(k))
            b.setFixedHeight(int(52 * k))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        game = self.page.game
        self._paint_background(p, game)
        if game is None:
            return
        box, panel, art = self._rects()
        k = self.k
        dpr = self.devicePixelRatioF()
        white = QColor(255, 255, 255)
        # titolo e sottotitolo, in alto a sinistra (come i nomi dei canali)
        p.setFont(nxedialog.font(60 * k, QFont.Light))
        self._text(p, QRectF(box.x(), 70 * k, self.width() - box.x() * 2, 80 * k), game.name, white, shadow=True)
        parts = [PLATFORM_NAME.get(game.platform, game.platform), relative_time(game.last_played)]
        if game.play_count:
            parts.append(f"{game.play_count} {'avvio' if game.play_count == 1 else 'avvii'}")
        p.setFont(nxedialog.font(24 * k))
        self._text(p, QRectF(box.x() + 3 * k, 146 * k, self.width(), 40 * k), "   ·   ".join(parts),
                   QColor(255, 255, 255, 220), shadow=True)
        # scatola del gioco: copertina verticale con la cornice bianca e l'ombra
        self._shadow(p, box, k)
        import badges
        bh = badges.height(box) if badges.style_for(game) is not None else 0.0   # fascia del launcher, come sulle tessere
        cr = box.adjusted(0, bh, 0, 0)
        cover = covers.render(game, int(cr.width()), max(1, int(cr.height())), dpr, wait=False)
        clip = QPainterPath()
        clip.addRoundedRect(box, 4 * k, 4 * k)
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(cr, cover, QRectF(cover.rect()))
        if bh:
            badges.paint(p, box, game)
        p.restore()
        p.setPen(QPen(white, max(2.0, 4 * k)))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(box, 4 * k, 4 * k)
        # pannello ardesia con i lati concavi (come i dialoghi NXE)
        self._shadow(p, panel, k)
        path = nxedialog.concave(panel, k)
        g = QLinearGradient(panel.topLeft(), panel.bottomLeft())
        g.setColorAt(0, nxedialog.SLATE_TOP)
        g.setColorAt(1, nxedialog.SLATE_BOT)
        p.setPen(QPen(QColor(18, 22, 27), max(1.0, 1.2 * k)))
        p.setBrush(g)
        p.drawPath(path)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(nxedialog.concave(panel.adjusted(1.5, 1.5, -1.5, -1.5), k))
        # informazioni, sotto le voci
        n = sum(1 for b in (self.play_btn, self.kill_btn, self.back_btn) if not b.isHidden())
        y = panel.y() + 22 * k + n * 58 * k + 10 * k
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawLine(QPointF(panel.x() + 34 * k, y), QPointF(panel.right() - 34 * k, y))
        y += 18 * k
        import storeart
        info = storeart.game_info(game) or {}
        rows = [("Sviluppatore", info.get("developer", "")),
                ("Uscita", info.get("released", "")),
                ("Modalità", ", ".join(info.get("modes") or [])),
                ("Ultimo avvio", relative_time(game.last_played, prefix=False)),
                ("Nella libreria dal", datetime.fromtimestamp(game.added).strftime("%d/%m/%Y") if game.added else "")]
        rows = [(a, b) for a, b in rows if b]
        fk, fv = nxedialog.font(20 * k), nxedialog.font(22 * k)
        for label, value in rows:
            if y + 34 * k > panel.bottom() - 16 * k:
                break
            p.setFont(fk)
            p.setPen(QColor(190, 200, 212))
            p.drawText(QRectF(panel.x() + 38 * k, y, 200 * k, 34 * k), Qt.AlignVCenter | Qt.AlignLeft, label)
            p.setFont(fv)
            p.setPen(white)
            fm = p.fontMetrics()
            w = panel.width() - 38 * k - 230 * k - 30 * k
            p.drawText(QRectF(panel.x() + 230 * k, y, w, 34 * k), Qt.AlignVCenter | Qt.AlignLeft,
                       fm.elidedText(value, Qt.ElideRight, int(w)))
            y += 38 * k
        self._paint_about(p, game, info, box, art, k)
        # immagine grande del gioco, a destra
        if art.width() > 160 * k:
            self._shadow(p, art, k)
            aw, ah = int(art.width() * dpr), int(art.height() * dpr)
            cur = self._shot(self._cur, aw, ah)
            clip = QPainterPath()
            clip.addRoundedRect(art, 4 * k, 4 * k)
            p.save()
            p.setClipPath(clip)
            if cur is None:                           # nessuno screenshot (o non ancora letto): l'immagine del gioco
                pm, _has = covers.render_tile(game, int(art.width()), int(art.height()), dpr, wait=False)
                p.drawPixmap(art, pm, QRectF(pm.rect()))
            else:
                prev = self._shot(getattr(self, "_prev", 0), aw, ah) if self._fade < 1.0 else None
                if prev is not None:
                    p.drawPixmap(art, prev, QRectF(prev.rect()))
                    p.setOpacity(self._fade)
                p.drawPixmap(art, cur, QRectF(cur.rect()))
                p.setOpacity(1.0)
            p.restore()
            p.setPen(QPen(white, max(2.0, 4 * k)))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(art, 4 * k, 4 * k)
            if self.page.running:                     # gioco aperto: fascetta verde «in corso»
                tag = QRectF(art.x() + 16 * k, art.y() + 16 * k, 0, 34 * k)
                p.setFont(nxedialog.font(20 * k, QFont.Bold))
                tag.setWidth(p.fontMetrics().horizontalAdvance("IN CORSO") + 28 * k)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT) if QColor(theme.ACCENT).hsvSaturation() > 60 else QColor("#6dbb2c"))
                p.drawRoundedRect(tag, 4 * k, 4 * k)
                p.setPen(white)
                p.drawText(tag, Qt.AlignCenter, "IN CORSO")

    def _paint_about(self, p: QPainter, game, info: dict, box: QRectF, art: QRectF, k: float):
        """Sotto: il gioco in due righe (dalla vetrina), i generi come etichette e il voto della critica.
        La prima volta il banner nasce dal cubo di Qube e le etichette dai cubetti (vedi _start_intro)."""
        desc = (info.get("desc") or "").strip()
        genres = [g for g in info.get("genres") or [] if g]
        if not desc and not genres:
            return
        card = QRectF(box.x(), box.bottom() + 30 * k, art.right() - box.x(), 0)
        card.setBottom(min(self.height() - 96 * k, card.y() + 230 * k))
        if card.height() < 90 * k:
            return
        if self._intro_game != game.id:
            self._start_intro(game)
        T = self._intro_time()
        inner = card.adjusted(34 * k, 22 * k, -34 * k, -22 * k)
        # etichette: posizioni finali
        chips, score_r, chips_w = [], None, 0.0
        chip_font = nxedialog.font(20 * k)
        p.setFont(chip_font)
        fm = p.fontMetrics()
        if genres:
            chips_w = min(inner.width() * 0.32, 420 * k)
            col_x = inner.right() - chips_w
            x, cy = col_x, inner.y()
            for g in genres:
                tw = fm.horizontalAdvance(g) + 28 * k
                if x + tw > inner.right():
                    x, cy = col_x, cy + 44 * k
                if cy + 36 * k > inner.bottom():
                    break
                chips.append((QRectF(x, cy, min(tw, chips_w), 36 * k), g))
                x += tw + 10 * k
            score = int(info.get("metacritic") or 0)
            if score and cy + 44 * k + 44 * k <= inner.bottom() + 1:
                score_r = (QRectF(col_x, cy + 52 * k, 44 * k, 44 * k), score)
            chips_w += 34 * k
        # --- il cubo: volo (0–0.6 s), poi si apre in larghezza come una notifica (0.55–1.0), poi in altezza
        S = 64 * k
        fly = _ease_io(_seg(T, 0.0, 0.6))
        unroll = _ease_out(_seg(T, 0.55, 1.0))
        flap = _ease_out(_seg(T, 0.95, 1.3))
        text_in = _seg(T, 1.2, 1.55)
        accent = QColor(theme.ACCENT) if QColor(theme.ACCENT).hsvSaturation() > 60 else QColor("#6dbb2c")
        if fly < 1.0:
            a0, a1 = self._intro_from, QPointF(card.x() + S / 2, card.y() + S / 2)
            ctrl = QPointF((a0.x() + a1.x()) / 2, min(a0.y(), a1.y()) - 220 * k)     # arco sopra la pagina
            u = fly
            pos = QPointF((1 - u) ** 2 * a0.x() + 2 * (1 - u) * u * ctrl.x() + u * u * a1.x(),
                          (1 - u) ** 2 * a0.y() + 2 * (1 - u) * u * ctrl.y() + u * u * a1.y())
            size = self._intro_size + (S - self._intro_size) * u
            import icons
            pm = icons.pixmap("cube", size=max(4, int(size * 1.2)), dpr=self.devicePixelRatioF())
            p.save()
            p.translate(pos)
            p.rotate(360 * _ease_io(u))
            p.drawPixmap(QRectF(-size * 0.6, -size * 0.6, size * 1.2, size * 1.2), pm, QRectF(pm.rect()))
            p.restore()
        else:
            w = S + (card.width() - S) * unroll
            h = S + (card.height() - S) * flap
            r = QRectF(card.x(), card.y(), w, h)
            self._shadow(p, r, k)
            panel = QColor(18, 24, 31, 205)
            face = _mix(accent, panel, min(1.0, unroll * 0.6 + flap * 0.4))
            p.setPen(QPen(QColor(255, 255, 255, int(30 * flap)), 1))
            p.setBrush(face)
            p.drawRoundedRect(r, 6 * k, 6 * k)
            if unroll < 1.0:                          # la faccia del cubo, a sinistra, finché si srotola
                fr = QRectF(card.x(), card.y(), S, S)
                p.setPen(Qt.NoPen)
                g = QLinearGradient(fr.topLeft(), fr.bottomLeft())
                g.setColorAt(0, accent.lighter(112))
                g.setColorAt(1, accent.darker(110))
                p.setOpacity(1 - unroll)
                p.setBrush(g)
                p.drawRect(fr)
                p.setOpacity(1.0)
        # --- i cubetti: volano sulle etichette e ci si trasformano
        targets = [(r, t, False) for r, t in chips] + ([(score_r[0], str(score_r[1]), True)] if score_r else [])
        import icons
        for i, (r, text, is_score) in enumerate(targets):
            t0 = 0.25 + 0.09 * i
            f = _ease_io(_seg(T, t0, t0 + 0.55))
            morph = _ease_out(_seg(T, t0 + 0.55, t0 + 0.8))
            if f <= 0.0:
                continue
            if morph <= 0.0:                          # in volo dall'orbita del cubo
                ang = 2 * math.pi * i / max(1, len(targets))
                a0 = self._intro_from + QPointF(math.cos(ang) * self._intro_size * 1.6,
                                                math.sin(ang) * self._intro_size * 0.4)
                a1 = r.center()
                ctrl = QPointF((a0.x() + a1.x()) / 2, min(a0.y(), a1.y()) - 120 * k)
                pos = QPointF((1 - f) ** 2 * a0.x() + 2 * (1 - f) * f * ctrl.x() + f * f * a1.x(),
                              (1 - f) ** 2 * a0.y() + 2 * (1 - f) * f * ctrl.y() + f * f * a1.y())
                sz = 22 * k
                pm = icons.pixmap("cube", size=max(4, int(sz)), dpr=self.devicePixelRatioF())
                p.drawPixmap(QRectF(pos.x() - sz / 2, pos.y() - sz / 2, sz, sz), pm, QRectF(pm.rect()))
                continue
            sq = r.height()                           # da quadratino a etichetta, dal centro
            cur = QRectF(0, 0, sq + (r.width() - sq) * morph, r.height())
            cur.moveCenter(r.center())
            p.setPen(Qt.NoPen)
            if is_score:
                sc = int(text)
                fill = QColor("#66cc33") if sc >= 75 else QColor("#ffcc33") if sc >= 50 else QColor("#ff0000")
                p.setBrush(_mix(accent, fill, morph))
                p.drawRoundedRect(cur, 6 * k, 6 * k)
                if morph >= 1.0:
                    p.setFont(nxedialog.font(22 * k, QFont.Bold))
                    p.setPen(QColor(255, 255, 255))
                    p.drawText(r, Qt.AlignCenter, text)
                    p.setOpacity(text_in if T < 1.55 else 1.0)
                    p.setFont(chip_font)
                    p.setPen(QColor(200, 210, 220))
                    p.drawText(QRectF(r.right() + 12 * k, r.y(), chips_w - 90 * k, r.height()),
                               Qt.AlignVCenter | Qt.AlignLeft, "voto della critica")
                    p.setOpacity(1.0)
            else:
                p.setBrush(_mix(accent, QColor(255, 255, 255, 34), morph))
                p.drawRoundedRect(cur, 18 * k * morph + 3 * k, 18 * k * morph + 3 * k)
                if morph >= 1.0:
                    p.setFont(chip_font)
                    p.setPen(QColor(235, 240, 245))
                    p.drawText(r, Qt.AlignCenter, fm.elidedText(text, Qt.ElideRight, int(r.width() - 20 * k)))
        if text_in <= 0.0:
            return
        p.setOpacity(text_in)
        tr = QRectF(inner.x(), inner.y(), inner.width() - chips_w, inner.height())
        p.setFont(nxedialog.font(22 * k, QFont.DemiBold))
        p.setPen(QColor(255, 255, 255))
        p.drawText(QRectF(tr.x() + (1 - text_in) * 8 * k, tr.y(), tr.width(), 32 * k),
                   Qt.AlignLeft | Qt.AlignVCenter, "Il gioco")
        if desc:
            p.setFont(nxedialog.font(21 * k))
            dfm = p.fontMetrics()
            body = QRectF(tr.x(), tr.y() + 40 * k, tr.width(), tr.height() - 40 * k)
            lines = max(1, int(body.height() // dfm.lineSpacing()))
            p.setPen(QColor(220, 228, 236))
            p.drawText(body, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, _fit_lines(dfm, desc, body.width(), lines))
        p.setOpacity(1.0)

    @staticmethod
    def _shadow(p: QPainter, r: QRectF, k: float):
        p.save()
        p.setPen(Qt.NoPen)
        for i in range(10, 0, -1):
            p.setBrush(QColor(0, 0, 0, 7))
            d = i * 1.6 * k
            p.drawRoundedRect(r.adjusted(-d * 0.6, -d * 0.2, d * 0.6, d), 6 * k + d, 6 * k + d)
        p.restore()

    @staticmethod
    def _text(p: QPainter, r: QRectF, text: str, color: QColor, shadow: bool = False):
        fm = p.fontMetrics()
        text = fm.elidedText(text, Qt.ElideRight, int(r.width()))
        if shadow:
            p.setPen(QColor(0, 0, 0, 70))
            p.drawText(r.translated(0, 2), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setPen(color)
        p.drawText(r, Qt.AlignLeft | Qt.AlignVCenter, text)


def _fit_lines(fm, text: str, width: float, lines: int) -> str:
    """Il testo che sta in `lines` righe a capo automatico, chiuso con «…» alla fine di una frase o parola."""
    words, out, cur = text.replace("\n", " ").split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if fm.horizontalAdvance(t) <= width:
            cur = t
            continue
        out.append(cur)
        cur = w
        if len(out) == lines:
            break
    else:
        out.append(cur)
        return "\n".join(x for x in out if x)
    last = out[-1]
    while last and fm.horizontalAdvance(last + "…") > width:
        last = last.rsplit(" ", 1)[0] if " " in last else last[:-1]
    out[-1] = last.rstrip(",;:") + "…"
    return "\n".join(out)


def _seg(t: float, a: float, b: float) -> float:
    return max(0.0, min(1.0, (t - a) / (b - a)))


def _ease_out(x: float) -> float:
    return 1 - (1 - x) ** 3


def _ease_io(x: float) -> float:
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def _mix(a: QColor, b: QColor, f: float) -> QColor:
    f = max(0.0, min(1.0, f))
    return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                  int(a.blue() + (b.blue() - a.blue()) * f), int(a.alpha() + (b.alpha() - a.alpha()) * f))
