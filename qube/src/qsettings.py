"""Impostazioni dentro qView, comandabili col controller.

La scheda "Impostazioni" della dashboard mostra un riquadro per sezione; ognuno apre qui una pagina
a righe (interruttori, scelte, cursori, azioni). Su/giù scelgono la riga, sinistra/destra cambiano
il valore, A attiva, B torna indietro. Le pagine possono aprirne altre (es. Giochi → un gioco).
"""
import threading
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEasingCurve, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

import covers
import icons
import log
import skin
import sounds
import theme
from confirm import ConfirmPanel
from library import Game
from tiles import _anim
from widgets import PLATFORM_NAME, relative_time

SECTIONS = [  # chiave, titolo, descrizione, icona (quelle in SYSTEM stanno dentro "Sistema")
    ("profile", "Profilo", "Il tuo nome e l'immagine del giocatore", "users"),
    ("games", "Giochi", "Gestione della libreria e dei dettagli dei giochi", "library"),
    ("appearance", "Aspetto", "Stile, colori, caratteri, forme e lingua", "palette"),
    ("launch", "Avvio dei giochi", "Conferme, schermo di destinazione e pulsante Guide", "rocket"),
    ("controller", "Controller", "Tasto Guida, Steam Input e mapping", "gamepad"),
    ("mapping", "Mappatura", "Assegnazione dei tasti per ogni controller", "sliders"),
    ("weather", "Meteo", "Località e unità di misura", "sun"),
    ("tv", "TV", "App di streaming, video locali e dischi", "tv"),
    ("minecraft", "Minecraft", "Pacchetti di Prism Launcher, mod di Modrinth e CurseForge, client", "cube"),
    ("system", "Sistema", "Aspetto, schermo, audio, controller, connettività e informazioni", "gear"),
    ("display", "Schermo", "Monitor di destinazione, risoluzione e frequenza di aggiornamento", "monitor"),
    ("audio", "Audio", "Dispositivo di uscita, effetti sonori, musica e CD", "volume"),
    ("network", "Wi-Fi e Bluetooth", "Reti wireless e dispositivi associati", "wifi"),
    ("performance", "Prestazioni", "Accelerazione hardware e statistiche di gioco", "bolt"),
    ("about", "Informazioni e ripristino", "Versione, registro, cartella dei dati e ripristino di fabbrica", "info"),
]
SYSTEM = ["profile", "appearance", "display", "audio", "controller", "network", "performance", "about"]   # dentro "Sistema"
PARENT = {**{k: "system" for k in SYSTEM}, "mapping": "controller"}   # sezione -> pagina che la contiene
SECTION_INFO = {k: (t, d, i) for k, t, d, i in SECTIONS}
def describe_code(code: int) -> str:
    import weather
    return weather.describe(code)[0]


IMAGE_FILTER = "Immagini (*.png *.jpg *.jpeg *.webp *.bmp)"


def _val(v):
    return v() if callable(v) else v


@dataclass(eq=False)
class Row:
    kind: str                       # header | info | toggle | choice | slider | action
    title: str | Callable = ""
    desc: str | Callable = ""
    get: Callable | None = None     # valore attuale (toggle, choice, slider)
    set: Callable | None = None     # nuovo valore
    options: list = field(default_factory=list)   # [(valore, etichetta)] per choice
    lo: float = 0.0
    hi: float = 1.0
    step: float = 0.05
    fmt: Callable | None = None     # testo del valore (slider)
    run: Callable | None = None     # azione
    value: str | Callable = ""      # testo a destra (action, info)
    icon: str = ""
    danger: bool = False
    swatch: bool = False            # le opzioni sono colori
    apply_on_enter: bool = False    # choice: sinistra/destra scelgono, A applica
    pending: object = None
    active: bool = False            # evidenziata in colore d'accento (es. il brano in riproduzione)
    image: str = ""                 # figura a sinistra al posto dell'icona (es. i giochi trovati)

    @property
    def selectable(self) -> bool:
        return self.kind not in ("header", "info")


@dataclass
class Page:
    key: str
    title: str
    subtitle: str
    rows: Callable[[], list]
    icon: str = "gear"
    side: Callable | None = None    # (w, h) -> QPixmap | None, immagine a destra


# --------------------------------------------------------------------------- elenco delle righe

class RowList(QWidget):
    clicked = Signal(int, float)    # riga, posizione orizzontale nell'area del valore (0..1, -1 = fuori)

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.rows: list[Row] = []
        self.current = -1
        self._hover = -1
        self._scroll = 0.0
        self._scroll_anim = _anim(self, 300, self._set_scroll)
        # l'evidenziatore della voce scelta scivola da una riga all'altra
        self._hl_from = -1
        self._hl_t = 1.0
        self._enter_t = 1.0                # entrata delle righe (una dopo l'altra) quando si apre una pagina
        self._enter_dir = 1
        self._enter_anim = None
        self._hl_anim = _anim(self, 200, self._set_hl)
        self.pad_hints = False            # qView: sulla riga scelta si disegna il tasto A (cosa fa A)
        self._last_move = 0.0             # spostamenti ravvicinati (tasto tenuto): animazioni più brevi
        self._last_sound = 0.0
        self._wheel_target: float | None = None
        self._layout_cache = None
        self._drag = None                 # (y del mouse, scorrimento) mentre si trascina la barra
        self._bar_active = False
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)

    def px(self, n: float) -> float:
        return n * self.k

    # --- dati
    def enter(self, direction: int = 1):
        """Le righe entrano scorrendo una dopo l'altra (da destra andando avanti, da sinistra tornando)."""
        if self._enter_anim is None:
            self._enter_anim = _anim(self, 420, self._set_enter)
        self._enter_dir = 1 if direction >= 0 else -1
        self._enter_anim.stop()
        self._enter_anim.setStartValue(0.0)
        self._enter_anim.setEndValue(1.0)
        self._enter_anim.setEasingCurve(QEasingCurve.Linear)
        self._set_enter(0.0)
        self._enter_anim.start()

    def _set_enter(self, v):
        self._enter_t = float(v)
        self.update()

    def _row_enter(self, k: int) -> float:
        """Avanzamento (0..1, già addolcito) della k-esima riga visibile."""
        if self._enter_t >= 1.0:
            return 1.0
        t = max(0.0, min(1.0, (self._enter_t - min(k, 10) * 0.05) / 0.5))
        return 1 - (1 - t) ** 3

    def set_rows(self, rows: list[Row], keep: int | None = None):
        self.rows = rows
        self._layout_cache = None
        i = self.current if keep is None else keep
        i = max(0, min(len(rows) - 1, i))
        if rows and not rows[i].selectable:
            i = self._next(i, 1) if self._next(i, 1) != i else self._next(i, -1)
        self.current = i if rows and rows[i].selectable else -1
        self._ensure_visible(animate=False)
        self.update()

    def row(self) -> Row | None:
        return self.rows[self.current] if 0 <= self.current < len(self.rows) else None

    def _next(self, i: int, step: int) -> int:
        j = i + step
        while 0 <= j < len(self.rows):
            if self.rows[j].selectable:
                return j
            j += step
        return i

    def move(self, step: int) -> bool:
        if self.current < 0:
            return False
        j = self.current
        for _ in range(abs(step)):
            j = self._next(j, 1 if step > 0 else -1)
        return self.jump(j)

    def jump(self, j: int) -> bool:
        """Seleziona la riga j. Se si va veloci (tasto tenuto, pagine) le animazioni si accorciano:
        prima ogni riga aspettava i 300 ms dello scorrimento precedente."""
        if j == self.current or not (0 <= j < len(self.rows)) or not self.rows[j].selectable:
            return False
        now = time.monotonic()
        fast = now - self._last_move < 0.2 or abs(j - self.current) > 2
        self._last_move = now
        self._hl_from = self.current
        self.current = j
        self._hl_anim.stop()
        self._hl_anim.setDuration(90 if fast else 200)
        self._hl_anim.setStartValue(0.0)
        self._hl_anim.setEndValue(1.0)
        self._hl_anim.start()
        if now - self._last_sound > 0.07:          # tenendo premuto: niente raffica di suoni
            sounds.play("move")
            self._last_sound = now
        self._ensure_visible(fast=fast)
        self.update()
        return True

    def page_rows(self) -> int:
        """Quante righe stanno in una schermata (LB/RB, PagSu/PagGiù saltano di tanto)."""
        return max(3, int(self.height() / self.px(84)) - 1)

    def move_page(self, direction: int) -> bool:
        return self.move(direction * self.page_rows())

    def move_end(self, last: bool) -> bool:
        """Prima o ultima voce (Home/Fine)."""
        if last:
            j = self._next(len(self.rows), -1)
        else:
            j = self._next(-1, 1)
        return self.jump(j) if 0 <= j < len(self.rows) else False

    def _set_hl(self, v):
        self._hl_t = float(v)
        self.update()

    # --- geometria
    def _height(self, r: Row) -> float:
        if r.kind == "header":
            return self.px(64)
        desc = _val(r.desc)
        if not desc:
            return self.px(74)
        # le descrizioni lunghe vanno a capo (fino a 3 righe) invece di essere tagliate
        w = self.width() - self.px(16) - self.px(8)
        x = self.px(24) + (self.px(46) if r.icon else 0)
        n = _desc_lines(self._desc_font(), str(desc), w - self._value_w() - self.px(22) - x - self.px(16))[1]
        return self.px(96) + (n - 1) * QFontMetrics(self._desc_font()).height()

    def _desc_font(self):
        return theme.font_px(int(self.px(15)))

    def _layout(self) -> list[tuple[float, float]]:
        # rifatto solo se cambiano le righe: prima si ricalcolava a ogni fotogramma delle animazioni (e
        # per ogni movimento del mouse), con centinaia di righe nelle pagine delle mod. Le descrizioni che
        # cambiano da sole (funzioni) possono cambiare l'altezza: con quelle si ricalcola sempre.
        key = (id(self.rows), len(self.rows), self.k, self.width())
        hit = self._layout_cache
        if hit is not None and hit[0] == key and hit[2]:
            return hit[1]
        y, out = 0.0, []
        static = True
        for r in self.rows:
            static = static and not callable(r.desc)
            h = self._height(r)
            out.append((y, h))
            y += h + self.px(8)
        self._layout_cache = (key, out, static)
        return out

    def _total(self) -> float:
        lay = self._layout()
        return lay[-1][0] + lay[-1][1] if lay else 0.0

    def _ensure_visible(self, animate: bool = True, fast: bool = False):
        if self.current < 0:
            return
        y, h = self._layout()[self.current]
        from PySide6.QtCore import QAbstractAnimation
        running = animate and self._scroll_anim.state() == QAbstractAnimation.Running
        # con uno scorrimento in corso conta dove arriverà, non dove si trova adesso
        top = float(self._scroll_anim.endValue()) if running else self._scroll
        view = self.height()
        margin = self.px(70)
        target = top
        if self.current == self._next(-1, 1):
            target = 0.0                 # prima riga: mostra anche le intestazioni sopra
        elif y - margin < top:
            target = y - margin
        elif y + h + margin > top + view:
            target = y + h + margin - view
        target = max(0.0, min(target, max(0.0, self._total() - view)))
        if abs(target - top) < 0.5:
            if not running:
                self._scroll_anim.stop()
            return
        self._wheel_target = None
        if animate:
            self._scroll_anim.stop()
            self._scroll_anim.setDuration(120 if fast else 300)
            self._scroll_anim.setStartValue(self._scroll)
            self._scroll_anim.setEndValue(target)
            self._scroll_anim.start()
        else:
            self._scroll_anim.stop()
            self._scroll = target

    def _set_scroll(self, v):
        self._scroll = float(v)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._ensure_visible(animate=False)

    def _value_w(self) -> float:
        return min(self.px(360), self.width() * 0.42)

    def _bar_w(self) -> float:
        return min(self.px(210), self._value_w() * 0.6)

    def _value_rect(self, r: QRectF) -> QRectF:
        w = self._value_w()
        return QRectF(r.right() - w - self.px(22), r.y(), w, r.height())

    def _row_at(self, pos) -> int:
        y = pos.y() + self._scroll
        for i, (ry, h) in enumerate(self._layout()):
            if ry <= y <= ry + h:
                return i
        return -1

    def _row_w(self) -> float:
        """Larghezza delle righe: con la barra di scorrimento le righe le lasciano spazio."""
        return self.width() - (self.px(16) if self._total() > self.height() + 1 else 0)

    # --- barra di scorrimento (sottile, a destra): si trascina per arrivare subito in fondo
    def _thumb(self) -> tuple[QRectF, QRectF] | None:
        total, view = self._total(), self.height()
        if total <= view + 1:
            return None
        tw = self.px(10 if self._bar_active else 6)
        track = QRectF(self.width() - tw - self.px(3), self.px(8), tw, view - self.px(16))
        th = max(self.px(48), track.height() * view / total)
        ty = track.y() + (track.height() - th) * (self._scroll / (total - view))
        return track, QRectF(track.x(), ty, tw, th)

    def _on_bar(self, pos) -> bool:
        return self._thumb() is not None and pos.x() >= self.width() - self.px(22)

    def _drag_to(self, y: float):
        bar = self._thumb()
        if bar is None:
            self._drag = None
            return
        track, thumb = bar
        y0, s0 = self._drag
        room = max(1.0, track.height() - thumb.height())
        top = max(0.0, self._total() - self.height())
        self._scroll = max(0.0, min(top, s0 + (y - y0) * top / room))
        self.update()

    # --- mouse
    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self._drag_to(e.position().y())
            return
        bar = self._on_bar(e.position())
        if bar != self._bar_active:
            self._bar_active = bar
            self.update()
        i = self._row_at(e.position())
        i = i if i >= 0 and self.rows[i].selectable else -1
        if i != self._hover:
            self._hover = i
            self.setCursor(Qt.PointingHandCursor if i >= 0 else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        if self._drag is None:
            self._bar_active = False
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self._bar_active = self._on_bar(e.position())
            self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self._on_bar(e.position()):
            track, thumb = self._thumb()
            y = e.position().y()
            self._scroll_anim.stop()
            self._wheel_target = None
            if not (thumb.top() <= y <= thumb.bottom()):
                # clic sulla guida: il cursore si centra lì e poi si trascina
                room = max(1.0, track.height() - thumb.height())
                top = max(0.0, self._total() - self.height())
                self._scroll = max(0.0, min(top, (y - track.y() - thumb.height() / 2) * top / room))
            self._drag = (y, self._scroll)
            self._bar_active = True
            self.update()
            return
        i = self._row_at(e.position())
        if i < 0 or not self.rows[i].selectable or e.button() != Qt.LeftButton:
            return
        if i != self.current:
            self.current = i
            sounds.play("move")
            self.update()
        y, h = self._layout()[i]
        vr = self._value_rect(QRectF(0, y - self._scroll, self._row_w(), h))
        x = e.position().x()
        frac = (x - vr.x()) / vr.width() if vr.left() <= x <= vr.right() else -1.0
        self.clicked.emit(i, frac)

    def wheelEvent(self, e):
        top = max(0.0, self._total() - self.height())
        pix = e.pixelDelta().y()
        if pix and not e.angleDelta().isNull() and e.phase() != Qt.NoScrollPhase:
            # touchpad: segue il dito, senza animazione
            self._scroll_anim.stop()
            self._wheel_target = None
            self._scroll = max(0.0, min(self._scroll - pix, top))
            self.update()
            return
        # rotellina (e levetta destra): circa due righe e mezza a scatto, con un breve scorrimento morbido;
        # gli scatti ravvicinati si sommano invece di ripartire da dove è arrivata l'animazione
        from PySide6.QtCore import QAbstractAnimation
        running = self._scroll_anim.state() == QAbstractAnimation.Running
        base = self._wheel_target if running and self._wheel_target is not None else self._scroll
        target = max(0.0, min(base - e.angleDelta().y() / 120 * self.px(200), top))
        if abs(target - self._scroll) < 0.5:
            return
        self._wheel_target = target
        self._scroll_anim.stop()
        self._scroll_anim.setDuration(170)
        self._scroll_anim.setStartValue(self._scroll)
        self._scroll_anim.setEndValue(target)
        self._scroll_anim.start()

    # --- disegno
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        px = self.px
        w = self._row_w()
        layout = self._layout()
        gliding = getattr(self, "active", True) and self._hl_t < 0.999 and 0 <= self._hl_from < len(layout) \
            and 0 <= self.current < len(layout)
        shown = 0
        for i, ((y, h), row) in enumerate(zip(layout, self.rows)):
            top = y - self._scroll
            if top + h < 0 or top > self.height():
                continue
            r = QRectF(px(4), top, w - px(8), h)
            entering = self._enter_t < 1.0
            if entering:
                et = self._row_enter(shown)
                shown += 1
                if et <= 0.0:
                    continue
                p.save()
                p.setOpacity(et)
                p.translate((1 - et) * px(70) * self._enter_dir, 0)
            if row.kind == "header":
                import skin
                skin.header(p, r.adjusted(px(24), 0, 0, -px(10)), str(_val(row.title)), px(15))
            else:
                self._paint_row(p, r, row, i == self.current and getattr(self, "active", True) and not gliding,
                                i == self._hover)
            if entering:
                p.restore()
        if gliding:                               # evidenziatore a metà strada tra la riga di prima e questa
            (fy, fh), (ty, th) = layout[self._hl_from], layout[self.current]
            t = self._hl_t
            y = fy + (ty - fy) * t - self._scroll
            h = fh + (th - fh) * t
            import skin
            skin.row(p, QRectF(px(4), y, w - px(8), h), px(14), px(17), True, False)
        if not self.rows:
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(int(px(18))))
            p.drawText(self.rect(), Qt.AlignCenter, "Niente da mostrare")
        bar = self._thumb()
        if bar is not None:
            track, thumb = bar
            p.setPen(Qt.NoPen)
            if self._bar_active:
                p.setBrush(theme.qcolor(theme.TEXT, 18))
                p.drawRoundedRect(track, track.width() / 2, track.width() / 2)
            p.setBrush(theme.qcolor(theme.TEXT, 120 if self._bar_active else 55))
            p.drawRoundedRect(thumb, thumb.width() / 2, thumb.width() / 2)

    def _paint_row(self, p: QPainter, r: QRectF, row: Row, selected: bool, hovered: bool):
        px = self.px
        radius = px(14)
        import skin
        skin.row(p, r, radius, px(17), selected, hovered, info=row.kind == "info")
        if row.active:
            if not selected:
                p.setPen(Qt.NoPen)
                p.setBrush(theme.qcolor(theme.ACCENT, 34))
                p.drawRoundedRect(r.adjusted(1, 1, -1, -1), radius, radius)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(r.x() + px(6), r.y() + r.height() * 0.22, px(5), r.height() * 0.56),
                              px(2.5), px(2.5))

        x = r.x() + px(24)
        if row.image:
            img = covers._load(Path(row.image), False)
            ih = r.height() - px(16)
            iw = ih * 460 / 215                      # proporzioni dell'immagine dei giochi di Steam
            ir = QRectF(x - px(10), r.center().y() - ih / 2, iw, ih)
            if img is covers.PENDING or img.isNull():
                p.setPen(Qt.NoPen)
                p.setBrush(theme.qcolor(theme.TEXT, 22))
                p.drawRoundedRect(ir, px(6), px(6))
                if img is covers.PENDING:
                    QTimer.singleShot(120, self.update)
            else:
                from PySide6.QtGui import QPainterPath
                path = QPainterPath()
                path.addRoundedRect(ir, px(6), px(6))
                p.save()
                p.setClipPath(path)
                sc = max(iw / img.width(), ih / img.height())
                p.drawPixmap(QRectF(ir.center().x() - img.width() * sc / 2, ir.center().y() - img.height() * sc / 2,
                                    img.width() * sc, img.height() * sc), img, QRectF(img.rect()))
                p.restore()
            x = ir.right() + px(18)
        elif row.icon:
            s = px(28)
            color = theme.DANGER if row.danger else (theme.ACCENT_HOVER if row.active else
                                                     theme.TEXT if selected else theme.MUTED)
            p.drawPixmap(QRectF(x, r.center().y() - s / 2, s, s).toRect(), icons.pixmap(row.icon, color, int(s)))
            x += s + px(18)
        vr = self._value_rect(r)
        text_w = vr.x() - x - px(16)
        title, desc = str(_val(row.title)), icons.keys_text_safe(str(_val(row.desc) or ""))
        tf = theme.font_px(int(px(21)), QFont.DemiBold)
        df = self._desc_font()
        th = QFontMetrics(tf).height()
        desc_text, n = _desc_lines(df, desc, text_w) if desc else ("", 0)
        dh = QFontMetrics(df).height() * n
        ty = r.center().y() - (th + dh + (px(4) if desc else 0)) / 2
        p.setFont(tf)
        p.setPen(QColor(theme.DANGER) if row.danger else skin.row_text(selected))
        p.drawText(QRectF(x, ty, text_w, th), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(tf).elidedText(title, Qt.ElideRight, int(text_w)))
        if desc:
            p.setFont(df)
            p.setPen(theme.qcolor(skin.row_text(True).name(), 215) if selected else QColor(theme.MUTED))
            p.drawText(QRectF(x, ty + th + px(4), text_w, dh + 2), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       desc_text)

        kind = row.kind
        vf = theme.font_px(int(px(18)), QFont.DemiBold)
        p.setFont(vf)
        cy = r.center().y()
        if kind == "toggle":
            on = bool(row.get())
            pw, ph = px(64), px(34)
            pill = QRectF(vr.right() - pw, cy - ph / 2, pw, ph)
            if selected and self.pad_hints:
                import i18n
                tw = QFontMetrics(vf).horizontalAdvance(i18n.tr("Attivo" if on else "Disattivato"))
                _pad_chip(p, QRectF(pill.x() - px(16) - tw - px(42), cy - px(15), px(30), px(30)), "A")
                p.setFont(vf)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT) if on else theme.qcolor(theme.TEXT, 40))
            with theme.unscaled():                   # interruttore: sempre a pillola, come un vero interruttore
                p.drawRoundedRect(pill, ph / 2, ph / 2)
            k = ph - px(8)
            kx = pill.right() - px(4) - k if on else pill.x() + px(4)
            p.setBrush(QColor("#ffffff") if on else QColor(theme.MUTED))
            p.drawEllipse(QRectF(kx, cy - k / 2, k, k))
            p.setPen(QColor(theme.TEXT if on else theme.MUTED))
            p.drawText(QRectF(vr.x(), r.y(), vr.width() - pw - px(16), r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       "Attivo" if on else "Disattivato")
        elif kind == "choice":
            value = row.pending if (row.apply_on_enter and row.pending is not None) else row.get()
            label = next((l for v, l in row.options if v == value), str(value))
            # menu a tendina: il valore in un campo con la freccia in giù (A o clic aprono l'elenco)
            box = QRectF(vr.x() + px(10), cy - px(23), vr.width() - px(10), px(46))
            p.setPen(QPen(theme.qcolor(theme.TEXT, 70 if selected else 36), 1))
            p.setBrush(theme.qcolor(theme.TEXT, 22 if selected else 10))
            p.drawRoundedRect(box, theme.radius(px(8)), theme.radius(px(8)))
            ch = QPointF(box.right() - px(22), cy)
            p.setPen(QPen(QColor(theme.TEXT if selected else theme.MUTED), px(2.2), Qt.SolidLine, Qt.RoundCap,
                          Qt.RoundJoin))
            p.drawPolyline([QPointF(ch.x() - px(6), ch.y() - px(3)), QPointF(ch.x(), ch.y() + px(3)),
                            QPointF(ch.x() + px(6), ch.y() - px(3))])
            p.setFont(vf)
            inner = QRectF(box.x() + px(16), r.y(), box.width() - px(56), r.height())
            fm = QFontMetrics(vf)
            label = fm.elidedText(label, Qt.ElideRight, int(inner.width() - (px(34) if row.swatch else 0)))
            if row.swatch and isinstance(value, str) and value.startswith("#"):
                tw = fm.horizontalAdvance(label)
                s = px(22)
                sx = inner.center().x() - (tw + s + px(10)) / 2
                p.setPen(QPen(theme.qcolor(theme.TEXT, 120), 1.5))
                p.setBrush(QColor(value))
                p.drawEllipse(QRectF(sx, cy - s / 2, s, s))
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(sx + s + px(10), r.y(), tw + 2, r.height()), Qt.AlignLeft | Qt.AlignVCenter, label)
            else:
                p.setPen(QColor(theme.TEXT))
                p.drawText(inner, Qt.AlignCenter, label)
            if row.apply_on_enter and row.pending is not None and row.pending != row.get():
                p.setFont(theme.font_px(int(px(13)), QFont.Bold))
                p.setPen(QColor(theme.ACCENT_HOVER))
                p.drawText(QRectF(inner.x(), r.bottom() - px(26), inner.width(), px(20)), Qt.AlignCenter,
                           "premi A per applicare")
        elif kind == "slider":
            v = float(row.get())
            frac = 0.0 if row.hi == row.lo else (v - row.lo) / (row.hi - row.lo)
            bw = self._bar_w()
            bar = QRectF(vr.right() - bw, cy - px(4), bw, px(8))
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.TEXT, 40))
            p.drawRoundedRect(bar, px(4), px(4))
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * frac, bar.height()), px(4), px(4))
            k = px(22)
            p.setBrush(QColor("#ffffff"))
            p.drawEllipse(QRectF(bar.x() + bar.width() * frac - k / 2, cy - k / 2, k, k))
            p.setPen(QColor(theme.TEXT))
            text = row.fmt(v) if row.fmt else f"{v:.2f}"
            p.drawText(QRectF(vr.x(), r.y(), vr.width() - bw - px(20), r.height()), Qt.AlignRight | Qt.AlignVCenter,
                       text)
        elif kind in ("action", "info"):
            value = str(_val(row.value) or "")
            right = vr.right() - (px(30) if kind == "action" else 0)
            if value:
                fm = QFontMetrics(vf)
                p.setPen(QColor(theme.ACCENT_HOVER if row.active else theme.MUTED if kind == "action" else theme.TEXT))
                p.drawText(QRectF(vr.x(), r.y(), right - vr.x() - px(8), r.height()), Qt.AlignRight | Qt.AlignVCenter,
                           fm.elidedText(value, Qt.ElideMiddle, int(right - vr.x() - px(8))))
            if kind == "action" and selected and self.pad_hints:
                _pad_chip(p, QRectF(right - px(2), cy - px(15), px(30), px(30)), "A")
            elif kind == "action":
                p.setFont(theme.font_px(int(px(28)), QFont.Bold))
                p.setPen(QColor(theme.TEXT if selected else theme.MUTED))
                p.drawText(QRectF(right, r.y(), px(30), r.height()), Qt.AlignCenter, "›")


def _desc_lines(font, text: str, width: float, max_lines: int = 3) -> tuple[str, int]:
    """Testo (già tradotto) che va a capo in `width`, e quante righe occupa (al massimo max_lines: oltre,
    l'ultima riga finisce con «…»)."""
    import i18n
    text = i18n.tr(text)
    fm = QFontMetrics(font)
    width = int(max(40, width))
    lines = max(1, round(fm.boundingRect(0, 0, width, 100000, Qt.TextWordWrap, text).height() / fm.height()))
    if lines <= max_lines:
        return text, lines
    words = text.split()
    lo, hi = 1, len(words)
    while lo < hi:                                     # quante parole stanno in max_lines righe (con «…»)
        mid = (lo + hi + 1) // 2
        t = " ".join(words[:mid]) + "…"
        if round(fm.boundingRect(0, 0, width, 100000, Qt.TextWordWrap, t).height() / fm.height()) <= max_lines:
            lo = mid
        else:
            hi = mid - 1
    return " ".join(words[:lo]) + "…", max_lines


def _pad_chip(p: QPainter, r: QRectF, letter: str):
    """Tasto del controller disegnato (cerchio colorato con la lettera), come nella barra dei suggerimenti."""
    import icons
    icons.paint_button(p, r, letter)


# --------------------------------------------------------------------------- tastiera a schermo

class PadHints(QWidget):
    """Una riga di comandi del controller (tasto disegnato + cosa fa), centrata."""

    def __init__(self, k: float, hints: tuple, parent=None):
        super().__init__(parent)
        self.k = k
        self.hints = hints
        self.setFocusPolicy(Qt.NoFocus)
        self._font = theme.font_px(int(18 * k), QFont.DemiBold)
        self.setFixedHeight(int(44 * k))

    def sizeHint(self):
        import i18n
        fm = QFontMetrics(self._font)
        d, gap = 30 * self.k, 26 * self.k
        w = sum(d + 8 * self.k + fm.horizontalAdvance(i18n.tr(t)) for _g, t in self.hints) + gap * (len(self.hints) - 1)
        return QSize(int(w + 4), int(44 * self.k))

    def paintEvent(self, e):
        import i18n
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self._font)
        fm = QFontMetrics(self._font)
        d, gap = 30 * self.k, 26 * self.k
        items = [(g, i18n.tr(t)) for g, t in self.hints]
        total = sum(d + 8 * self.k + fm.horizontalAdvance(t) for _g, t in items) + gap * (len(items) - 1)
        x = (self.width() - total) / 2
        cy = self.height() / 2
        for g, t in items:
            _pad_chip(p, QRectF(x, cy - d / 2, d, d), g)
            x += d + 8 * self.k
            p.setPen(QColor("#e9edf2"))
            tw = fm.horizontalAdvance(t)
            p.drawText(QRectF(x, 0, tw + 2, self.height()), Qt.AlignLeft | Qt.AlignVCenter, t)
            x += tw + gap


class Keyboard(QWidget):
    """Tastiera a schermo per scrivere col controller."""
    pressed = Signal(str)          # carattere, oppure "SHIFT" "SPACE" "BACK" "DONE"
    ROWS = ["1234567890", "qwertyuiop", "asdfghjkl'", "zxcvbnm,.-"]
    SPECIAL = [("SHIFT", "⇧ Maiusc", 2), ("SPACE", "Spazio", 4), ("BACK", "⌫ Cancella", 2), ("DONE", "Fatto", 2)]

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.shift = False
        self.caps = False              # blocco maiuscole (LT tenuto premuto)
        self.r, self.c = 1, 0
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(int(10 * 70 * k + 9 * 8 * k), int(5 * 62 * k + 4 * 8 * k))

    def _keys(self) -> list[list[tuple[str, str, float, float]]]:
        """Righe di (codice, etichetta, x, larghezza) in unità di tasto."""
        out = []
        for row in self.ROWS:
            up = self.shift or self.caps
            out.append([(ch, ch.upper() if up else ch, i, 1) for i, ch in enumerate(row)])
        x, special = 0, []
        for code, label, w in self.SPECIAL:
            special.append((code, label, x, w))
            x += w
        out.append(special)
        return out

    def _rect(self, x: float, w: float, row: int) -> QRectF:
        u, g, h = 70 * self.k, 8 * self.k, 62 * self.k
        return QRectF(x * (u + g), row * (h + g), w * u + (w - 1) * g, h)

    def move(self, dr: int, dc: int):
        keys = self._keys()
        if dr:
            cur = keys[self.r][self.c]
            cx = cur[2] + cur[3] / 2
            self.r = (self.r + dr) % len(keys)
            row = keys[self.r]
            self.c = min(range(len(row)), key=lambda i: abs(row[i][2] + row[i][3] / 2 - cx))
        else:
            self.c = (self.c + dc) % len(keys[self.r])
        sounds.play("move")
        self.update()

    def press(self):
        code = self._keys()[self.r][self.c][0]
        if code == "SHIFT":
            self.toggle_shift()
        self.pressed.emit(code)

    def toggle_shift(self):
        """Maiusc: la prossima lettera maiuscola; col blocco maiuscole attivo lo toglie."""
        if self.caps:
            self.caps = self.shift = False
        else:
            self.shift = not self.shift
        self.update()

    def lock_caps(self):
        self.caps, self.shift = True, False
        self.update()

    def mousePressEvent(self, e):
        for ri, row in enumerate(self._keys()):
            for ci, (code, label, x, w) in enumerate(row):
                if self._rect(x, w, ri).contains(e.position()):
                    self.r, self.c = ri, ci
                    self.press()
                    return

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        for ri, row in enumerate(self._keys()):
            for ci, (code, label, x, w) in enumerate(row):
                r = self._rect(x, w, ri)
                sel = (ri, ci) == (self.r, self.c)
                active = code == "SHIFT" and (self.shift or self.caps)
                p.setPen(QPen(QColor(theme.ACCENT), 2.5 * self.k) if sel else Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT) if code == "DONE" else
                           theme.qcolor(theme.ACCENT, 90) if (sel or active) else theme.qcolor(theme.SURFACE_3, 255))
                p.drawRoundedRect(r, 10 * self.k, 10 * self.k)
                p.setPen(QColor(theme.ACCENT_TEXT if code == "DONE" else theme.TEXT))
                p.setFont(theme.font_px(int((20 if len(label) == 1 else 16) * self.k), QFont.DemiBold))
                if code == "SHIFT" and self.caps:
                    label = "⇪ Bloc Maiusc"
                p.drawText(r, Qt.AlignCenter, label)


class Prompt(QWidget):
    """Pannello scuro sopra la pagina, con una scheda al centro (testo, cattura dei tasti)."""
    FOOT_HINTS = (("A", "Seleziona"), ("B", "Indietro"))      # piede della scheda in stile NXE
    VEIL = 150

    def __init__(self, parent: QWidget, k: float):
        super().__init__(parent)
        self.k = k
        self.hide()
        self._return_focus = None
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        h = QHBoxLayout()
        h.addStretch(1)
        self.card = QWidget()
        self.card.setObjectName("PromptCard")
        self.card.setAttribute(Qt.WA_StyledBackground)
        self.card.setStyleSheet(
            f"QWidget#PromptCard {{ background: {theme.rgba(theme.SURFACE, 228)};"
            f" border: 1px solid {theme.rgba(theme.TEXT, 44)}; border-radius: {int(18 * k)}px; }}")
        self.body = QVBoxLayout(self.card)
        m = int(36 * k)
        self.body.setContentsMargins(m, int(30 * k), m, int(28 * k))
        if theme.DIALOG == "nxe":           # finestra come quelle della Xbox 360 (ora sopra, tasti sotto)
            import nxedialog
            self.card.setStyleSheet("QWidget#PromptCard { background: transparent; border: none; }"
                                    " QLabel { color: #f3f5f7; }")
            self.body.setContentsMargins(m, int((nxedialog.HEAD + 24) * k), m, int((nxedialog.FOOT + 22) * k))

            def _paint(e, card=self.card):
                from PySide6.QtCore import QRectF
                pp = QPainter(card)
                nxedialog.paint(pp, QRectF(card.rect()), "", k, self.FOOT_HINTS, icon="")
            self.card.paintEvent = _paint
        self.body.setSpacing(int(12 * k))
        h.addWidget(self.card)
        h.addStretch(1)
        outer.addLayout(h)
        self.below = QHBoxLayout()          # sotto la scheda (es. i comandi della tastiera a schermo)
        self.below.setContentsMargins(0, int(16 * k), 0, 0)
        outer.addLayout(self.below)
        outer.addStretch(1)
        self._outer = outer
        self.setFocusPolicy(Qt.StrongFocus)
        # apertura: il velo scuro si accende e la scheda sale un poco (prima una dissolvenza di tutta la finestra,
        # costosa a 4K)
        self._t = 1.0
        self._open_anim = _anim(self, 220, self._set_t)

    def label(self, size: int, bold=False, muted=False) -> QLabel:
        lab = QLabel()
        lab.setFont(theme.font_px(int(size * self.k), QFont.Bold if bold else QFont.Normal))
        lab.setWordWrap(True)
        if muted:
            lab.setStyleSheet(f"color: {'#aab4bf' if theme.DIALOG == 'nxe' else theme.MUTED};")
        return lab

    def open(self):
        self._return_focus = self.window().focusWidget()
        self.setGeometry(self.parentWidget().rect())
        self._set_t(0.0)
        self.show()
        self.raise_()
        self._open_anim.stop()
        self._open_anim.setStartValue(0.0)
        self._open_anim.setEndValue(1.0)
        self._open_anim.start()
        self.setFocus()

    def _set_t(self, v):
        self._t = float(v)
        lift = int((1 - self._t) * 46 * self.k)
        self._outer.setContentsMargins(0, lift, 0, 0)
        eff = self.card.graphicsEffect()
        if self._t >= 1.0:
            if eff is not None:
                self.card.setGraphicsEffect(None)
        else:
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            if eff is None:
                eff = QGraphicsOpacityEffect(self.card)
                self.card.setGraphicsEffect(eff)
            eff.setOpacity(max(0.0, min(1.0, self._t)))
        self.update()

    def close_prompt(self):
        self.hide()
        if self._return_focus is not None:
            try:
                self._return_focus.setFocus()
            except RuntimeError:
                pass

    @property
    def active(self) -> bool:
        return self.isVisible()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, int(self.VEIL * self._t)))


class DropList(QWidget):
    """Menu a tendina delle scelte multiple: si apre sotto il valore della riga (A o clic), su/giù scorrono le
    voci, A sceglie, B chiude. Prende il posto delle frecce ‹ › da scorrere una alla volta."""
    VISIBLE = 8

    def __init__(self, parent: QWidget, k: float):
        super().__init__(parent)
        self.k = k
        self.hide()
        self.setFocusPolicy(Qt.StrongFocus)
        self.row: Row | None = None
        self.anchor = QRectF()
        self.index = 0
        self.top = 0
        self.on_pick = None
        self._return_focus = None
        self._t = 1.0
        self._anim = _anim(self, 160, self._set_t)

    def px(self, n: float) -> float:
        return n * self.k

    def _set_t(self, v):
        self._t = float(v)
        self.update()

    def open(self, row: Row, anchor: QRectF, on_pick):
        self.row, self.anchor, self.on_pick = row, QRectF(anchor), on_pick
        values = [v for v, _ in row.options]
        cur = row.pending if (row.apply_on_enter and row.pending is not None) else row.get()
        self.index = values.index(cur) if cur in values else 0
        self.top = max(0, min(self.index - self.VISIBLE // 2, len(values) - self.VISIBLE))
        self._return_focus = self.window().focusWidget()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._anim.stop()
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.start()
        sounds.play("enter")

    @property
    def active(self) -> bool:
        return self.isVisible()

    def close_list(self, sound: bool = True):
        if sound:
            sounds.play("back")
        self.hide()
        if self._return_focus is not None:
            try:
                self._return_focus.setFocus()
            except RuntimeError:
                pass

    def _item_h(self) -> float:
        return self.px(54)

    def _card(self) -> QRectF:
        n = min(self.VISIBLE, len(self.row.options)) if self.row else 0
        pad = self.px(8)
        h = n * self._item_h() + 2 * pad
        w = max(self.anchor.width(), self.px(300))
        x = min(self.anchor.right() - w, self.width() - w - self.px(12))
        y = self.anchor.bottom() - self.px(6)
        if y + h > self.height() - self.px(12):         # non c'è posto sotto: si apre sopra
            y = max(self.px(12), self.anchor.top() + self.px(6) - h)
        return QRectF(x, y, w, h)

    def _move(self, step: int):
        n = len(self.row.options)
        i = max(0, min(n - 1, self.index + step))
        if i == self.index:
            sounds.play("edge")                     # menu a tendina: prima o ultima scelta
        if i != self.index:
            self.index = i
            if i < self.top:
                self.top = i
            elif i >= self.top + self.VISIBLE:
                self.top = i - self.VISIBLE + 1
            sounds.play("move")
            self.update()

    def _pick(self):
        value = self.row.options[self.index][0]
        sounds.play("enter")
        self.close_list(sound=False)
        if self.on_pick:
            self.on_pick(self.row, value)

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Up:
            self._move(-1)
        elif k == Qt.Key_Down:
            self._move(1)
        elif k == Qt.Key_PageUp:
            self._move(-self.VISIBLE)
        elif k == Qt.Key_PageDown:
            self._move(self.VISIBLE)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self._pick()
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.close_list()
        # sinistra/destra: niente, il menu resta aperto

    def wheelEvent(self, e):
        self._move(-1 if e.angleDelta().y() > 0 else 1)

    def _item_at(self, pos) -> int:
        card = self._card()
        if not card.contains(pos):
            return -1
        i = self.top + int((pos.y() - card.y() - self.px(8)) // self._item_h())
        return i if 0 <= i < len(self.row.options) and i < self.top + self.VISIBLE else -1

    def mouseMoveEvent(self, e):
        i = self._item_at(e.position())
        if i >= 0 and i != self.index:
            self.index = i
            self.update()

    def mousePressEvent(self, e):
        i = self._item_at(e.position())
        if i < 0:
            self.close_list()
            return
        self.index = i
        self._pick()

    def paintEvent(self, e):
        if self.row is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(self._t)
        card = self._card()
        card.translate(0, (1 - self._t) * -self.px(12))   # scende un poco mentre si apre
        rad = theme.radius(self.px(12))
        skin.drop_shadow(p, card, rad, self.px(26), self.px(8), 120)
        p.setPen(QPen(theme.qcolor(theme.TEXT, 40), 1))
        p.setBrush(QColor(theme.SURFACE))
        p.drawRoundedRect(card, rad, rad)
        values = self.row.options
        cur = self.row.pending if (self.row.apply_on_enter and self.row.pending is not None) else self.row.get()
        ih = self._item_h()
        f = theme.font_px(int(self.px(20)))
        p.setFont(f)
        fm = QFontMetrics(f)
        for j in range(self.top, min(len(values), self.top + self.VISIBLE)):
            v, label = values[j]
            r = QRectF(card.x() + self.px(8), card.y() + self.px(8) + (j - self.top) * ih,
                       card.width() - self.px(16), ih)
            sel = j == self.index
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(r, theme.radius(self.px(8)), theme.radius(self.px(8)))
            ink = QColor("#ffffff") if sel else QColor(theme.TEXT)
            x = r.x() + self.px(16)
            if self.row.swatch and isinstance(v, str) and v.startswith("#"):
                s = self.px(22)
                p.setPen(QPen(theme.qcolor(theme.TEXT, 120) if not sel else QColor(255, 255, 255, 200), 1.5))
                p.setBrush(QColor(v))
                p.drawEllipse(QRectF(x, r.center().y() - s / 2, s, s))
                x += s + self.px(12)
            p.setPen(ink)
            p.drawText(QRectF(x, r.y(), r.right() - x - self.px(44), r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(str(label), Qt.ElideRight, int(r.right() - x - self.px(44))))
            if v == cur:                                 # il valore attuale: segno di spunta
                c = QPointF(r.right() - self.px(24), r.center().y())
                p.setPen(QPen(ink, self.px(2.6), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                p.setBrush(Qt.NoBrush)
                p.drawPolyline([QPointF(c.x() - self.px(8), c.y()), QPointF(c.x() - self.px(2), c.y() + self.px(6)),
                                QPointF(c.x() + self.px(9), c.y() - self.px(7))])
        n = len(values)
        if n > self.VISIBLE:                             # barra di scorrimento sottile
            track = QRectF(card.right() - self.px(5), card.y() + self.px(10), self.px(3), card.height() - self.px(20))
            th = track.height() * self.VISIBLE / n
            ty = track.y() + (track.height() - th) * self.top / max(1, n - self.VISIBLE)
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.TEXT, 90))
            p.drawRect(QRectF(track.x(), ty, track.width(), th))


def i18n_tr(text: str) -> str:
    try:
        import i18n
        return i18n.tr(text)
    except Exception:                                 # noqa: BLE001
        return text


class Spinner(QWidget):
    """Arco che gira nel colore d'accento: qualcosa sta lavorando (la tastiera diventa un caricamento)."""

    def __init__(self, k: float):
        super().__init__()
        self.setFixedSize(int(72 * k), int(72 * k))
        self._a = 0
        self._timer = QTimer(self, interval=16, timeout=self._step)

    def _step(self):
        self._a = (self._a + 7) % 360
        self.update()

    def showEvent(self, e):
        self._timer.start()

    def hideEvent(self, e):
        self._timer.stop()

    def paintEvent(self, e):
        from PySide6.QtCore import QRectF
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width() * 0.1
        r = QRectF(w, w, self.width() - 2 * w, self.height() - 2 * w)
        p.setPen(QPen(theme.qcolor(theme.TEXT, 40), w))
        p.drawEllipse(r)
        pen = QPen(QColor(theme.ACCENT), w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(r, -self._a * 16, 100 * 16)


class TextPrompt(Prompt):
    """Testo da scrivere: tastiera fisica o tastiera a schermo (frecce + A, X cancella, Y spazio, RT/Start fatto)."""
    FOOT_HINTS = ()                 # i comandi stanno tutti nella riga sotto la scheda
    VEIL = 215                      # la pagina dietro (e i suoi suggerimenti) quasi sparisce

    def __init__(self, parent, k):
        super().__init__(parent, k)
        from PySide6.QtWidgets import QLineEdit

        class CursorEdit(QLineEdit):
            """Il campo non prende mai il fuoco (i tasti li gestisce la scheda): il cursore lo disegna da sé,
            così si vede dove LB/RB lo hanno spostato."""

            def paintEvent(self, e):
                super().paintEvent(e)
                if self.hasFocus() or self.hasSelectedText():
                    return
                p = QPainter(self)
                r = self.cursorRect()
                p.fillRect(QRectF(r.center().x() - 1, r.top() + 2, 2, r.height() - 4), QColor(theme.ACCENT))

        self.title = self.label(28, bold=True)
        self.hint = self.label(15, muted=True)
        self.hint.setText("Scrivi con la tastiera e premi Invio")
        # col controller: tutti i comandi in una riga sola, sotto la finestra (nient'altro in giro)
        self.pad_hints = PadHints(k, (("A", "Inserisci"), ("X", "Cancella"), ("Y", "Spazio"), ("LB", "◀"), ("RB", "▶"),
                                      ("LT", "Maiuscola (tieni: blocco)"), ("RT", "Conferma"), ("B", "Annulla")))
        self.below.addWidget(self.pad_hints)            # prima nel layout: visibile senza genitore sarebbe una finestra
        self.pad_hints.setVisible(not icons.KEYBOARD)
        self.edit = CursorEdit()
        self.edit.setFocusPolicy(Qt.NoFocus)
        self.edit.setFont(theme.font_px(int(24 * k)))
        self.edit.setMinimumHeight(int(60 * k))
        self.kbd = Keyboard(k)
        self.kbd.pressed.connect(self._key)
        for w in (self.title, self.edit, self.kbd, self.hint):
            self.body.addWidget(w)
        self.hint.setVisible(bool(icons.KEYBOARD))
        self.body.setAlignment(self.kbd, Qt.AlignHCenter)
        self.spinner = Spinner(k)
        self.body.addWidget(self.spinner)
        self.body.setAlignment(self.spinner, Qt.AlignHCenter)
        self.spinner.hide()
        self._done = None
        self._busy_text = ""
        self.busy = False
        self._busy_timeout = QTimer(self, singleShot=True, interval=45_000, timeout=self.end_busy)

    def ask(self, title: str, value: str, on_done: Callable[[str], None], select: bool = False, busy: str = ""):
        """busy: dopo la conferma la scheda non si chiude ma diventa un caricamento con questa scritta (es. una
        ricerca); chi l'ha chiesta chiama end_busy() quando ha finito."""
        self._busy_text = busy
        self._set_busy(False)
        self.hint.setVisible(bool(icons.KEYBOARD))       # tastiera o controller: come si sta usando adesso
        self.pad_hints.setVisible(not icons.KEYBOARD)
        self.title.setText(title)
        self.edit.setText(value)
        if select:
            self.edit.selectAll()          # nome proposto: scrivendo lo si sostituisce
        else:
            self.edit.end(False)
        self._done = on_done
        self.kbd.r, self.kbd.c = 1, 0
        self.open()

    def _key(self, code: str):
        if code == "SHIFT":
            return
        if code == "SPACE":
            self.edit.insert(" ")
        elif code == "BACK":
            self.edit.backspace()
        elif code == "DONE":
            self._accept()
            return
        else:
            self.edit.insert(code.upper() if self.kbd.shift or self.kbd.caps else code)
            if self.kbd.shift:
                self.kbd.shift = False
                self.kbd.update()
        sounds.play("enter")

    def _lt_held(self):
        import gamepad
        g = gamepad.CURRENT
        raw = getattr(g, "raw", None) if g is not None else None
        if raw is not None and raw[3] > gamepad.TRIGGER_THRESHOLD and self.isVisible():
            self.kbd.lock_caps()
            sounds.play("toggle")

    def on_start(self):
        """Start del controller: conferma il testo."""
        self._accept()

    def _accept(self):
        if self.busy:
            return
        sounds.play("enter")
        done, self._done = self._done, None
        text = self.edit.text().strip()
        if self._busy_text and text:
            self._set_busy(True)                    # resta aperta: «Ricerca in corso» finché non arriva il risultato
        else:
            self.close_prompt()
        if done:
            done(text)

    def _set_busy(self, on: bool):
        self.busy = on
        for w in (self.edit, self.kbd):
            w.setVisible(not on)
        self.hint.setVisible(not on and bool(icons.KEYBOARD))
        self.pad_hints.setVisible(not on and not icons.KEYBOARD)
        self.spinner.setVisible(on)
        if on:
            self._title_before = self.title.text()
            self.title.setText(i18n_tr(self._busy_text))
            self.title.setAlignment(Qt.AlignHCenter)
            self._busy_timeout.start()
        else:
            self._busy_timeout.stop()
            if getattr(self, "_title_before", None) is not None:
                self.title.setText(self._title_before)
                self._title_before = None
            self.title.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)

    def end_busy(self):
        """Fine del caricamento: la scheda si chiude (il risultato si vede sotto)."""
        if self.busy:
            self._set_busy(False)
            self.close_prompt()

    def keyPressEvent(self, e):
        k, text = e.key(), e.text()
        if self.busy:                                 # durante la ricerca: B la nasconde, il resto non fa niente
            if k == Qt.Key_Escape:
                sounds.play("back")
                self._set_busy(False)
                self.close_prompt()
            return
        if k == Qt.Key_Escape:
            sounds.play("back")
            self._done = None
            self.close_prompt()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            if text:                  # Invio della tastiera vera
                self._accept()
            else:                     # tasto A del controller
                self.kbd.press()
        elif k == Qt.Key_Up:
            self.kbd.move(-1, 0)
        elif k == Qt.Key_Down:
            self.kbd.move(1, 0)
        elif k == Qt.Key_Left:
            self.kbd.move(0, -1)
        elif k == Qt.Key_Right:
            self.kbd.move(0, 1)
        elif k == Qt.Key_MediaTogglePlayPause or k == Qt.Key_Backspace:
            self.edit.backspace()
        elif k == Qt.Key_Y and not text:              # Y del controller: spazio
            self.edit.insert(" ")
            sounds.play("enter")
        elif k == Qt.Key_MediaNext:                   # RT: conferma (anche Start)
            self._accept()
        elif k == Qt.Key_MediaPrevious:               # LT: maiuscola; tenuto premuto, blocco maiuscole
            self.kbd.toggle_shift()
            sounds.play("toggle")
            QTimer.singleShot(550, self._lt_held)
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown) and not text:   # LB / RB: il cursore di una lettera
            if self.edit.hasSelectedText():
                self.edit.deselect()
            if k == Qt.Key_PageUp:
                self.edit.cursorBackward(False)
            else:
                self.edit.cursorForward(False)
            self.edit.update()
            sounds.play("move")
        elif k == Qt.Key_Delete:
            self.edit.del_()
        elif text and text.isprintable():
            self.edit.insert(text)
        # tutto il resto viene ignorato (non deve arrivare a qView)


class CapturePrompt(Prompt):
    """Cattura dei tasti del controller per il mapping (uno o tutti in sequenza)."""
    TIMEOUT = 8.0

    def __init__(self, parent, k, ctl):
        super().__init__(parent, k)
        self.ctl = ctl
        self.step = self.label(15, bold=True)
        self.step.setStyleSheet(f"color: {theme.ACCENT_HOVER};")
        self.head = self.label(20, muted=True)
        self.head.setText("Premi sul controller:")
        self.target = self.label(40, bold=True)
        self.hint = self.label(15, muted=True)
        self.result = self.label(18)
        for w in (self.step, self.head, self.target, self.result, self.hint):
            self.body.addWidget(w)
        self.card.setMinimumWidth(int(720 * k))
        self.queue: list[str] = []
        self.total = 0
        self.guid = ""
        self.on_finish = None
        self._deadline = 0.0
        self._tick = QTimer(self, interval=200, timeout=self._update_hint)
        self._next_timer = QTimer(self, singleShot=True, interval=650, timeout=self._next)

    def start(self, guid: str, targets: list[str], on_finish=None):
        m = self.ctl.mapper
        if m is None:
            return
        self.guid, self.queue, self.total = guid, list(targets), len(targets)
        self.on_finish = on_finish
        m.captured.connect(self._captured)
        self.ctl.capturing = True
        self.result.setText("")
        self.open()
        self._next()

    def _instruction(self, t: str) -> str:
        import mapper
        if t in ("LX", "RX"):
            return f"{'Levetta sinistra' if t == 'LX' else 'Levetta destra'} verso DESTRA"
        if t in ("LY", "RY"):
            return f"{'Levetta sinistra' if t == 'LY' else 'Levetta destra'} verso L'ALTO"
        return mapper.TARGET_LABEL.get(t, t)

    def _next(self):
        if not self.queue:
            self._finish()
            return
        t = self.queue[0]
        self.step.setText(f"PASSO {self.total - len(self.queue) + 1} DI {self.total}" if self.total > 1 else "")
        self.target.setText(self._instruction(t))
        self._deadline = time.monotonic() + self.TIMEOUT
        self._update_hint()
        self._tick.start()
        self.ctl.mapper.capture(self.guid, t, self.TIMEOUT)

    def _update_hint(self):
        left = max(0, int(self._deadline - time.monotonic() + 0.99))
        self.hint.setText(f"Se non premi nulla il tasto resta com'è (tra {left} s)   ·   Esc sulla tastiera: annulla")

    def _captured(self, target: str, spec: str):
        if not self.queue or target != self.queue[0]:
            return
        import mapper
        self._tick.stop()
        self.queue.pop(0)
        if spec:
            sounds.play("enter")
            self.result.setText(f"✓  {mapper.TARGET_LABEL.get(target, target)}  →  {mapper.describe(spec)}")
        else:
            self.result.setText(f"–  {mapper.TARGET_LABEL.get(target, target)}: non modificato")
        self._next_timer.start()

    def _finish(self):
        self._tick.stop()
        self._next_timer.stop()
        m = self.ctl.mapper
        if m is not None:
            m.cancel_capture()
            try:
                m.captured.disconnect(self._captured)
            except (RuntimeError, TypeError):
                pass
        QTimer.singleShot(300, lambda: setattr(self.ctl, "capturing", False))
        self.close_prompt()
        if self.on_finish:
            self.on_finish()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and e.text():     # solo la tastiera vera (il controller è in cattura)
            sounds.play("back")
            self.queue.clear()
            self._finish()


# --------------------------------------------------------------------------- vista delle impostazioni

class SettingsView(QWidget):
    closed = Signal()                 # B sulla prima pagina: si torna alla dashboard
    scan_done = Signal(list, bool)
    refresh_requested = Signal()
    ui_call = Signal(object)          # funzione da eseguire nel thread dell'interfaccia (da un thread)

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.store = ctl.store
        self.k = k
        self.pages: list[Page] = []
        self._positions: list[int] = []
        self.animate = True               # dissolvenze tra le pagine (la finestra desktop le spegne)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.StrongFocus)
        px = self.px

        root = QVBoxLayout(self)
        root.setContentsMargins(px(80), px(40), px(80), px(10))
        root.setSpacing(0)
        self.crumb = QLabel()
        self.crumb.setFont(theme.font_px(px(16), QFont.DemiBold))
        self.crumb.setStyleSheet(f"color: {theme.MUTED};")
        self.crumb.setCursor(Qt.PointingHandCursor)
        self.crumb.mousePressEvent = lambda e: self.back()
        self.title = QLabel()
        self.title.setFont(theme.font_px(px(44), QFont.Bold))
        self.subtitle = QLabel()
        self.subtitle.setFont(theme.font_px(px(17)))
        self.subtitle.setStyleSheet(f"color: {theme.MUTED};")
        root.addWidget(self.crumb)
        root.addSpacing(px(6))
        root.addWidget(self.title)
        root.addWidget(self.subtitle)
        root.addSpacing(px(26))

        body = QHBoxLayout()
        body.setSpacing(px(60))
        self.list = RowList(k)
        self.list.setMaximumWidth(px(1180))
        self.list.clicked.connect(self._clicked)
        body.addWidget(self.list, 3)
        body.addStretch(1)
        self.side = QLabel()
        self.side.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        self.side.setFixedWidth(px(420))
        body.addWidget(self.side, 0)
        root.addLayout(body, 1)

        self.text_prompt = TextPrompt(self, k)
        self.capture = CapturePrompt(self, k, ctl)
        self.confirm = ConfirmPanel(self, k)
        self.drop = DropList(self, k)

        self.store.changed.connect(self._external_change)
        self.store.updated.connect(self._external_change)
        self.store.import_done.connect(self._external_change)
        self.refresh_requested.connect(self.refresh)
        self.ui_call.connect(lambda f: f())
        self._net = {"wifi": None, "nets": [], "wifi_err": "", "bt": None, "found": [], "busy": set(),
                     "at": 0.0, "scanning": False}
        self._mapper_hooked = None
        self._hook_mapper()

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    # ------------------------------------------------------------------ pagine
    def open_section(self, key: str):
        builder = getattr(self, f"_page_{key}", None)
        if builder is None:
            return
        # solo la pagina chiesta: B torna a dove si era prima (la dashboard), mai a menu mai aperti
        self.pages, self._positions = [], []
        self._show(builder())

    def _show(self, page: Page, index: int = 0):
        self.pages.append(page)
        self._positions.append(index)
        self._render(index)
        if self.animate:
            self.list.enter(1)

    def push(self, page: Page):
        sounds.play("enter")
        self._positions[-1] = self.list.current
        self._show(page)

    def back(self):
        if self._prompt_active():
            return
        sounds.play("back")
        if len(self.pages) <= 1:
            self.closed.emit()
            return
        self.pages.pop()
        self._positions.pop()
        self._render(self._positions[-1])
        if self.animate:
            self.list.enter(-1)

    def pop(self):
        """Torna alla pagina precedente senza suoni (dopo una scelta fatta in una pagina di passaggio)."""
        if len(self.pages) > 1:
            self.pages.pop()
            self._positions.pop()
            self._render(self._positions[-1])

    def refresh(self):
        if self.pages:
            self._render(self.list.current)

    def _render(self, index: int):
        page = self.pages[-1]
        crumbs = ["Impostazioni"] + [p.title for p in self.pages[:-1]]
        self.crumb.setText("‹  " + "  ›  ".join(crumbs))
        self.title.setText(page.title)
        self.subtitle.setText(page.subtitle)
        rows = page.rows()
        if getattr(self, "_rendered", None) is page:      # stessa pagina: mantiene le scelte in sospeso
            pending = {str(_val(r.title)): r.pending for r in self.list.rows if r.pending is not None}
            for r in rows:
                r.pending = pending.get(str(_val(r.title)), r.pending)
        self._rendered = page
        self.list.set_rows(rows, index)
        self._update_side()

    def _update_side(self):
        page = self.pages[-1] if self.pages else None
        pm = page.side(self.px(400), self.px(600)) if page and page.side else None
        if pm is None and page is not None:
            c = QColor(theme.ACCENT)
            c.setAlpha(70)
            pm = icons.pixmap(page.icon, c.name(QColor.HexArgb), self.px(260))
        self.side.setPixmap(pm if pm is not None else covers.QPixmap())

    def _external_change(self, *_):
        if self.isVisible() and not self._prompt_active():
            QTimer.singleShot(0, self.refresh)

    def _prompt_active(self) -> bool:
        return self.text_prompt.active or self.capture.active or self.confirm.active or self.drop.active

    @property
    def section(self) -> str:
        return self.pages[0].key if self.pages else ""

    # ------------------------------------------------------------------ input
    def keyPressEvent(self, e):
        k = e.key()
        row = self.list.row()
        if k == Qt.Key_Up:
            if not self.list.move(-1):
                sounds.play("edge")                 # prima voce: fine del menu
        elif k == Qt.Key_Down:
            if not self.list.move(1):
                sounds.play("edge")                 # ultima voce: fine del menu
        elif k == Qt.Key_PageUp:
            self.list.move_page(-1)                 # LB: una schermata in su
        elif k == Qt.Key_PageDown:
            self.list.move_page(1)                  # RB: una schermata in giù
        elif k in (Qt.Key_Home, Qt.Key_End):
            self.list.move_end(k == Qt.Key_End)
        elif k in (Qt.Key_Left, Qt.Key_Right) and row is not None:
            self._adjust(row, -1 if k == Qt.Key_Left else 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space) and row is not None:
            self._activate(row)
        elif k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.back()
        else:
            super().keyPressEvent(e)

    def focusNextPrevChild(self, nxt: bool) -> bool:
        return False

    def wheelEvent(self, e):
        self.list.wheelEvent(e)              # levetta destra / rotellina: scorre le righe

    def _clicked(self, i: int, frac: float):
        row = self.list.rows[i]
        self.setFocus()
        if row.kind == "slider" and frac >= 0:
            bw = self.list._bar_w() / self.list._value_w()
            f = (frac - (1 - bw)) / bw
            if 0 <= f <= 1:
                v = row.lo + round(f * (row.hi - row.lo) / row.step) * row.step
                row.set(max(row.lo, min(row.hi, v)))
                self.list.update()
            return
        self._activate(row)

    def _adjust(self, row: Row, step: int):
        if row.kind == "toggle":
            want = step > 0
            if bool(row.get()) != want:
                sounds.play("toggle")
                row.set(want)
                self.refresh()
        elif row.kind == "choice" and row.options:
            values = [v for v, _ in row.options]
            cur = row.pending if (row.apply_on_enter and row.pending is not None) else row.get()
            i = values.index(cur) if cur in values else 0
            nv = values[(i + step) % len(values)]
            sounds.play("move")
            if row.apply_on_enter:
                row.pending = nv
                self.list.update()
            else:
                row.set(nv)
                self.refresh()
        elif row.kind == "slider":
            v = round(float(row.get()) + step * row.step, 4)
            v = max(row.lo, min(row.hi, v))
            if v == row.get():
                sounds.play("edge")                 # cursore già al minimo o al massimo
            if v != row.get():
                sounds.play("move")
                row.set(v)
                self.list.update()

    def _activate(self, row: Row):
        if row.kind == "toggle":
            sounds.play("toggle")
            row.set(not row.get())
            self.refresh()
        elif row.kind == "choice":
            if row.apply_on_enter and row.pending is not None and row.pending != row.get():
                sounds.play("enter")                # scelta con sinistra/destra: A la applica
                value, row.pending = row.pending, None
                QTimer.singleShot(0, lambda: row.set(value))
            elif row.options:
                self._open_drop(row)                 # menu a tendina con tutte le voci
        elif row.kind == "action" and row.run:
            row.run()

    def _open_drop(self, row: Row):
        lst = self.list
        try:
            i = lst.rows.index(row)
        except ValueError:
            return
        y, h = lst._layout()[i]
        vr = lst._value_rect(QRectF(lst.px(4), y - lst._scroll, lst._row_w() - lst.px(8), h))
        tl = lst.mapTo(self, vr.topLeft().toPoint())
        self.drop.open(row, QRectF(tl.x(), tl.y(), vr.width(), vr.height()), self._drop_pick)

    def _drop_pick(self, row: Row, value):
        row.pending = None
        if value == row.get():
            return
        if row.apply_on_enter:
            QTimer.singleShot(0, lambda: row.set(value))
        else:
            row.set(value)
            self.refresh()

    # ------------------------------------------------------------------ helper
    def _setting(self, name: str, **kw) -> tuple[Callable, Callable]:
        def get():
            return getattr(self.ctl.settings, name)

        def put(v):
            self.ctl.update_settings(**{name: v}, **kw)
        return get, put

    def _toggle(self, name: str, title: str, desc: str = "", icon: str = "") -> Row:
        g, s = self._setting(name)
        return Row("toggle", title, desc, get=g, set=s, icon=icon)

    def _ask(self, title: str, text: str, yes: str, on_yes, danger=True, icon="power"):
        self.confirm.ask(title, text, yes, on_yes, danger=danger, icon=icon)

    def _file(self, title: str, flt: str, start: str = "") -> str:
        import dialogs
        path = dialogs.pick_file(title, start, flt, parent=self)
        self.window().activateWindow()
        self.setFocus()
        return path

    # ------------------------------------------------------------------ sezione: giochi
    def _scan_art(self):
        for g in self.store.games:
            g.art_checked = 0.0
            g.art_never = False
        self.store.art_scan = True
        n = len(self.store.art_candidates())
        self.store.fetch_art()
        win = self.window()
        if hasattr(win, "toast"):
            win.toast(f"Cerco le immagini di {n} {'gioco' if n == 1 else 'giochi'}…" if n
                      else "Tutti i giochi hanno già le loro immagini")

    def _page_games(self) -> Page:
        def rows():
            games = sorted(self.store.games, key=lambda g: g.name.casefold())
            out = [
                Row("action", "Aggiungi un gioco", "Un programma per Linux, o uno per Windows (parte con Proton)", icon="plus", run=self._add_game),
                Row("action", "Importa i giochi installati",
                    "Steam, Epic Games, Riot Games, GOG, Ubisoft Connect ed EA app",
                    icon="refresh", value="Ricerca…" if self.store.importing else "", run=self._scan_steam),
                Row("action", "Account Steam", "Account salvati su questo PC, aggiunta di un account",
                    icon="users", value=self._accounts_value(), run=lambda: self.push(self._page_steam_accounts())),
                self._toggle("art_scan", "Cerca le copertine online",
                             "Per i giochi senza immagini: le cerca nella vetrina di Steam e chiede, con l'anteprima, "
                             "se usarle. Le immagini restano sul PC", icon="image"),
                Row("action", "Chiave della Steam Web API",
                    "Per vedere gli amici in linea e a cosa giocano. È gratuita: steamcommunity.com/dev/apikey",
                    icon="users", value="Impostata" if self.ctl.settings.steam_webapi_key else "Nessuna",
                    run=self._steam_api_key),
                Row("action", "Chiave di SteamGridDB",
                    "Per le immagini dei giochi che Steam non conosce. È gratuita: steamgriddb.com › Preferenze › API",
                    icon="image", value="Impostata" if self.ctl.settings.steamgriddb_key else "Nessuna",
                    run=self._sgdb_key),
                Row("action", "Cerca le copertine adesso",
                    "Anche per i giochi rimandati con «Più tardi» o esclusi con «Non chiedere più»",
                    icon="search", run=self._scan_art),
            ]
            s = self.ctl.session
            if s is not None and s.active:
                out.append(Row("header", "In esecuzione"))
                out.append(Row("action", s.game.name, "In pausa" if s.suspended else "In esecuzione",
                               icon="play", value="Gestisci",
                               run=lambda gid=s.game.id: self.push(self._page_game(gid))))
            out.append(Row("header", f"Libreria · {len(games)} {'gioco' if len(games) == 1 else 'giochi'}"))
            for g in games:
                desc = f"{PLATFORM_NAME.get(g.platform, g.platform)}  ·  {relative_time(g.last_played)}"
                out.append(Row("action", g.name, desc, icon="monitor" if g.platform == "manual" else "gamepad",
                               value="Modifica", run=lambda gid=g.id: self.push(self._page_game(gid))))
            if not games:
                out.append(Row("info", "La libreria è vuota", "Aggiungi un gioco manualmente o importa la libreria di Steam"))
            return out
        t, d, i = SECTION_INFO["games"]
        return Page("games", t, "Aggiungi, modifica e rimuovi i giochi della libreria", rows, icon=i)

    def _add_game(self):
        import dialogs
        paths = dialogs.pick_files("Scegli i giochi", "", "Giochi (*.exe *.sh *.AppImage *.x86_64 *.desktop *)", parent=self)
        self.window().activateWindow()
        self.setFocus()
        added = []
        for path in paths:                       # X nell'explorer: più giochi in una volta
            if self.store.find_by_exe(path) is not None:
                self.ctl._progress(f"«{Path(path).stem}» è già nella libreria")
                continue
            import oobe
            game = Game(name=oobe.file_title(path), exe=path, install_dir=str(Path(path).parent))
            self.store.add(game)
            added.append(game)
            self._identify_bg(game.id, path)
        if len(added) == 1:
            self.ctl._progress(f"«{added[0].name}» aggiunto alla libreria")
            self.push(self._page_game(added[0].id))
        elif added:
            self.ctl._progress(f"{len(added)} giochi aggiunti alla libreria")
            self.refresh()

    def _scan_steam(self):
        if self.store.import_installed():
            self.ctl._progress("Ricerca dei giochi installati…")
            self.refresh()

    def _identify_bg(self, gid: str, path: str):
        """Nome ufficiale del gioco (cartelle, informazioni dell'eseguibile, vetrina di Steam) in un thread."""
        def work(_progress):
            import oobe
            return oobe.identify_exe(path)

        def done(res):
            name, appid = res
            g = self.store.find(gid)
            if g is None:
                return
            changes = {}
            if name and name != g.name:
                changes["name"] = name
            if appid and not g.steam_appid:
                changes["steam_appid"] = appid
            if changes:
                self.store.update(replace(g, **changes))
                self.store.drop_duplicates()
                self.store.fetch_art()
                self.refresh()
        self._mc_bg(work, done, "Riconoscimento del gioco")

    # --- correzione assistita del riconoscimento
    def _fix_game(self, gid: str):
        import i18n
        g = self.store.find(gid)
        if g is None:
            return

        def asked(text):
            text = " ".join((text or "").split())
            if not text:
                return
            def work(_progress):
                import storeart
                res = storeart.search(text)
                storeart.search_thumbs(res)          # le figure dei giochi trovati
                return res

            def found(results):
                self.text_prompt.end_busy()
                self.push(self._page_fix_results(gid, text, results))
            self._mc_bg(work, found, "Ricerca del gioco")
        self.text_prompt.ask("Che gioco è?", g.name, asked, select=True, busy="Ricerca in corso")

    def _page_fix_results(self, gid: str, query: str, results: list) -> Page:
        import i18n

        def rows():
            out = [Row("header", i18n.trf("Risultati per «{}»", query))]
            for r in results:
                out.append(Row("action", r["name"], "Steam  ·  " + i18n.trf("somiglianza {}%", int(r["score"] * 100)),
                               icon="gamepad", value="Scegli", image=r.get("thumb", ""),
                               run=lambda r=r: self._fix_apply(gid, r["name"], r["appid"])))
            if not results:
                out.append(Row("info", "Nessun gioco trovato su Steam",
                               "Controlla il nome, oppure usalo così com'è"))
            out.append(Row("action", i18n.trf("Non è nessuno di questi: usa «{}»", query),
                           "Il nome resta questo; le immagini le cerco su Wikipedia e sul web", icon="edit",
                           run=lambda: self._fix_apply(gid, query, "")))
            out.append(Row("action", "Cerca un altro nome", icon="search", run=lambda: (self.pop(), self._fix_game(gid))))
            return out
        return Page("fix", "Scegli il gioco giusto", query, rows, icon="search")

    def _fix_apply(self, gid: str, name: str, appid: str):
        import i18n
        g = self.store.find(gid)
        if g is None:
            return
        sounds.play("enter")
        game = replace(g, name=name, steam_appid=appid if g.platform == "manual" else g.steam_appid)
        self.store.update(game)
        win = self.window()
        if hasattr(win, "toast"):
            win.toast(i18n.trf("Scarico le informazioni di «{}»…", name))

        def work(_progress):
            import storeart
            return storeart.fetch_chosen(game, appid)

        def done(res):
            covers.clear_cache()
            self.store.changed.emit(gid)
            self.ctl._progress({"ok": i18n.trf("«{}»: nome e immagini aggiornati", name),
                                "none": i18n.trf("«{}»: nome aggiornato, immagini non trovate", name)}
                               .get(res, "Immagini non scaricate: controlla la connessione"))
            self.refresh()
        self.pop()
        self._mc_bg(work, done, "Informazioni del gioco")

    def _update_game(self, gid: str, **changes):
        g = self.store.find(gid)
        if g is None:
            return
        new = replace(g, **changes)
        self.store.update(new)
        if any(k in changes for k in ("cover", "cover_wide", "background", "logo", "name")):
            covers.clear_cache()
        self.refresh()

    def _page_game(self, gid: str) -> Page:
        def game() -> Game | None:
            return self.store.find(gid)

        def rows():
            g = game()
            if g is None:
                return [Row("info", "Gioco non più presente nella libreria")]
            out = []
            if self.ctl.game_running(g):
                s = self.ctl.session
                out += [
                    Row("header", "In esecuzione"),
                    Row("action", "Riprendi il gioco", "In pausa" if s.suspended else "In esecuzione", icon="play",
                        run=self._resume),
                    Row("action", "Chiudi il gioco", "Chiusura forzata: i progressi non salvati andranno persi",
                        icon="close", danger=True, run=lambda: self._ask_close_game(g)),
                ]
            out += [
                Row("header", "Dettagli"),
                Row("action", "Nome", value=g.name, icon="edit",
                    run=lambda: self.text_prompt.ask("Nome del gioco", g.name,
                                                     lambda t: t and self._update_game(gid, name=t))),
            ]
            if g.platform != "steam":
                out.append(Row("action", "Gioco riconosciuto male?",
                               "Scrivi il nome giusto, scegli il gioco dall'elenco: Qube scarica nome e immagini",
                               icon="search", run=lambda: self._fix_game(gid)))
            if g.platform not in ("epic", "riot", "ubisoft", "ea", "minecraft"):
                out.append(Row("action", "Argomenti di avvio", "Parametri della riga di comando passati al gioco",
                               value=g.args or "nessuno", icon="keyboard",
                               run=lambda: self.text_prompt.ask("Argomenti di avvio", g.args,
                                                                lambda t: self._update_game(gid, args=t))))
            if g.platform == "steam":
                out.append(Row("info", "Steam AppID", value=g.steam_appid, icon="gamepad"))
            elif g.platform in ("epic", "riot", "ubisoft", "ea"):
                out.append(Row("info", PLATFORM_NAME.get(g.platform, g.platform),
                               "Si avvia dal suo negozio, come se lo aprissi da lì", value=g.store_id, icon="gamepad"))
            elif g.platform == "minecraft":
                import minecraft
                kind, _, key = g.store_id.partition(":")
                out.append(Row("action" if kind == "prism" else "info", "Minecraft", minecraft.describe(g),
                               value="Gestisci il pacchetto" if kind == "prism" else "", icon="cube",
                               run=(lambda k=key: self.push(self._page_mc_instance(k))) if kind == "prism" else None))
            else:
                out.append(Row("action", "Programma", g.exe, value=Path(g.exe).name if g.exe else "nessuno",
                               icon="folder", run=lambda: self._pick_exe(gid)))
            if g.platform in ("steam", "manual"):
                out.append(self._account_row(g))
            out.append(Row("action", "Script pre-avvio", "Eseguito prima dell'avvio del gioco (.sh, .py)",
                           value=Path(g.pre_script).name if g.pre_script else "nessuno", icon="rocket",
                           run=lambda: self._pick_script(gid)))
            if g.pre_script:
                out.append(Row("action", "Rimuovi lo script pre-avvio", icon="trash",
                               run=lambda: self._update_game(gid, pre_script="")))
            out.append(Row("header", "Immagini"))
            for attr, label, desc in (("cover", "Copertina verticale", "Libreria (formato 2:3)"),
                                      ("cover_wide", "Copertina orizzontale", "Tessere della home (16:9)"),
                                      ("background", "Sfondo", "Pagina del gioco e sfondo di qView"),
                                      ("logo", "Logo", "PNG trasparente con il titolo, al posto del nome")):
                cur = getattr(g, attr)
                out.append(Row("action", label, desc, value=Path(cur).name if cur else "automatica", icon="image",
                               run=lambda a=attr, lb=label: self._pick_image(gid, a, lb)))
            if any(getattr(g, a) for a in ("cover", "cover_wide", "background", "logo")):
                out.append(Row("action", "Ripristina le immagini automatiche", icon="refresh",
                               run=lambda: self._update_game(gid, cover="", cover_wide="", background="", logo="")))
            out += [
                Row("header", "Libreria"),
                Row("info", "Statistiche", value=f"{g.play_count} avvii  ·  {relative_time(g.last_played)}",
                    icon="clock"),
                Row("action", "Rimuovi dalla libreria", "Il gioco resta installato: vengono rimossi solo i dati di Qube", icon="trash",
                    danger=True, run=lambda: self._ask_remove(g)),
            ]
            return out

        g = game()

        def side(w, h):
            cur = game()
            return covers.render(cur, w, int(w * 1.5), self.devicePixelRatioF()) if cur else None
        return Page("game", g.name if g else "Gioco", PLATFORM_NAME.get(g.platform, g.platform) if g else "",
                    rows, icon="gamepad", side=side)

    def _account_row(self, g: Game) -> Row:
        opts = [("", "Automatico"), ("?", "Chiedi ogni volta")]
        own = set()
        try:
            import steamaccounts
            accs = steamaccounts.accounts()
            if g.platform == "steam":
                own = {a.steamid64 for a in steamaccounts.owners(g.steam_appid, accs)}
            for a in accs:
                opts.append((a.account, a.label + ("  ·  ha il gioco" if a.steamid64 in own else "")
                             + ("" if a.remember else "  ·  serve «Ricordami»")))
        except Exception:
            pass
        if g.steam_account and g.steam_account not in [v for v, _ in opts]:
            opts.append((g.steam_account, f"{g.steam_account} (non trovato)"))
        desc = {"": "Account attivo; se il gioco ce l'ha un solo account passa a quello, se più d'uno chiede",
                "?": "A ogni avvio scegli con quale account giocare"}.get(
            (self.store.find(g.id) or g).steam_account, "Qube passa da solo a questo account prima dell'avvio")
        return Row("choice", "Account Steam", desc,
                   get=lambda: (self.store.find(g.id) or g).steam_account,
                   set=lambda v: self._update_game(g.id, steam_account=v), options=opts, icon="users")

    # ------------------------------------------------------------------ account Steam
    def _accounts_value(self) -> str:
        try:
            import steamaccounts
            n = len(steamaccounts.accounts())
        except Exception:
            n = 0
        return {0: "nessuno", 1: "1 account"}.get(n, f"{n} account")

    def _page_steam_accounts(self) -> Page:
        def rows():
            import steamaccounts
            try:
                accs = steamaccounts.accounts()
                cur = steamaccounts.current()
            except Exception:
                accs, cur = [], None
            steam_games = [g for g in self.store.games if g.platform == "steam"]
            owned = {a.steamid64: 0 for a in accs}
            shared = 0
            for g in steam_games:
                who = steamaccounts.owners(g.steam_appid, accs)
                for a in who:
                    owned[a.steamid64] += 1
                shared += len(who) > 1
            out = [Row("header", f"Account salvati su questo PC · {len(accs)}")]
            for a in accs:
                active = cur is not None and cur.steamid64 == a.steamid64
                n = owned.get(a.steamid64, 0)
                bits = [a.account, f"{n} {'gioco' if n == 1 else 'giochi'} della libreria"]
                if not a.remember:
                    bits.append("serve «Ricordami» per entrare senza password")
                out.append(Row("action", a.persona or a.account, "  ·  ".join(bits),
                               value="Attivo" if active else "Usa ora", icon="users",
                               run=None if active else (lambda n=a.account, lb=a.label: self._switch_account(n, lb))))
            if not accs:
                out.append(Row("info", "Nessun account salvato", "Entra in Steam spuntando «Ricordami»", icon="info"))
            out += [
                Row("action", "Aggiungi un account Steam", "Steam si apre sulla scelta dell'account: entra con "
                    "l'altro account spuntando «Ricordami»", icon="plus", run=self._add_account),
                Row("header", "Come si sceglie l'account"),
                Row("info", "Giochi che hanno più account", value=str(shared), icon="gamepad",
                    run=None),
                Row("info", "Automatico (consigliato)", "Si usa l'account attivo; se il gioco ce l'ha solo un altro "
                    "account Qube passa a quello; se ce l'hanno più account te lo chiede all'avvio", icon="info"),
                Row("info", "Per ogni gioco", "Impostazioni › Giochi › il gioco › Account Steam: Automatico, "
                    "Chiedi ogni volta o un account fisso", icon="edit"),
            ]
            return out
        return Page("steam_accounts", "Account Steam", "Più account sullo stesso PC: Qube passa da uno all'altro "
                    "da solo, senza password", rows, icon="users")

    def _switch_account(self, name: str, label: str):
        def yes():
            self.ctl.switch_steam_account(name)
        self._ask("Passare a questo account?", f"Steam verrà chiuso e riaperto con «{label}».",
                  "Cambia account", yes, danger=False, icon="users")

    def _add_account(self):
        self._ask("Aggiungere un account Steam?",
                  "Steam verrà chiuso e riaperto sulla scelta dell'account. Premi «Aggiungi un account», entra "
                  "con l'altro account e spunta «Ricordami»: Qube lo vedrà da solo.",
                  "Apri Steam", self.ctl.add_steam_account, danger=False, icon="plus")

    def _pick_exe(self, gid):
        g = self.store.find(gid)
        path = self._file("Scegli il programma", "Giochi (*.exe *.sh *.AppImage *.x86_64 *.desktop *)",
                          str(Path(g.exe).parent) if g and g.exe else "")
        if path:
            self._update_game(gid, exe=path)

    def _pick_script(self, gid):
        path = self._file("Script pre-avvio", "Script (*.sh *.py *)")
        if path:
            self._update_game(gid, pre_script=path)

    def _pick_image(self, gid, attr, label):
        path = self._file(label, IMAGE_FILTER)
        if path:
            self._update_game(gid, **{attr: path})

    def _ask_remove(self, g: Game):
        def yes():
            self.store.remove(g)
            self.ctl._progress(f"«{g.name}» rimosso dalla libreria")
            if self.pages and self.pages[-1].key == "game":
                self.back()
        self._ask("Rimuovere il gioco?", f"«{g.name}» verrà tolto dalla libreria di Qube. "
                  "I file del gioco non verranno toccati.", "Rimuovi", yes, icon="trash")

    def _ask_close_game(self, g: Game):
        self._ask("Chiudere il gioco?", f"«{g.name}» verrà chiuso subito. I progressi non salvati andranno persi.",
                  "Chiudi gioco", lambda: (self.ctl.close_game(), self.refresh()), icon="close")

    def _resume(self):
        sounds.play("enter")
        self.ctl.resume_game()

    # ------------------------------------------------------------------ sezione: aspetto
    def _page_appearance(self) -> Page:
        def rows():
            row = Row("choice", "Colore principale", "Colore d'accento dell'interfaccia",
                      get=lambda: self.ctl.settings.accent,
                      set=lambda v: self.ctl.update_settings(reopen_section="appearance", accent=v),
                      options=[(c, n) for n, c in theme.ACCENTS], icon="palette", swatch=True, apply_on_enter=True)
            if self.ctl.settings.accent and self.ctl.settings.accent not in [c for _, c in theme.ACCENTS]:
                row.options.insert(0, (self.ctl.settings.accent, "Personalizzato"))
            row.options.insert(0, ("", "Come lo stile"))
            import i18n
            lang = Row("choice", "Lingua", "Lingua dell'interfaccia di Qube",
                       get=lambda: self.ctl.settings.language if self.ctl.settings.language in
                       dict(i18n.LANGUAGES) else "",
                       set=lambda v: self.ctl.update_settings(reopen_section="appearance", language=v),
                       options=[("", "Automatica (lingua del sistema)")] + list(i18n.LANGUAGES),
                       icon="globe", apply_on_enter=True)
            s = self.ctl.settings
            st = theme.STYLES.get(s.ui_style, theme.STYLES["console"])
            from qstore import BG_NAMES, SOUND_PACKS

            def look(field, title, desc, options, icon):
                return Row("choice", title, desc, get=lambda f=field: getattr(self.ctl.settings, f),
                           set=lambda v, f=field: self.ctl.update_settings(reopen_section="appearance", **{f: v}),
                           options=options, icon=icon, apply_on_enter=True)
            fonts = [(k, v[0]) for k, v in theme.FONTS.items()]
            import nxeview
            canali = nxeview.enabled(s)
            return [Row("header", "Tema"),
                    look("ui_style", "Stile", "Il carattere di tutta l'interfaccia: sinistra/destra per scegliere, "
                         "A per provarlo", [(k, v["name"]) for k, v in theme.STYLES.items()], "image"),
                    look("ui_palette", "Fondo", "I colori di base di pannelli e pagine",
                         [("", f"Come lo stile ({theme.PALETTE_NAMES[st['palette']]})")] +
                         list(theme.PALETTE_NAMES.items()), "palette"),
                    row,
                    Row("action", "Colore personalizzato…", "Scegli un colore qualsiasi col controller",
                        icon="palette", value=s.accent, run=self._custom_accent),
                    look("ui_font", "Carattere", "Orbitron vale per i titoli: i testi restano in Outfit",
                         [("", f"Come lo stile ({theme.FONTS[st['font']][0]})")] + fonts, "keyboard"),
                    look("ui_shape", "Forme", "Angoli di riquadri, pulsanti e pannelli",
                         [("", f"Come lo stile ({theme.SHAPE_NAMES[st['shape']]})")] +
                         list(theme.SHAPE_NAMES.items()), "cube"),
                    look("icon_pack", "Icone", "Pacchetto di icone di tutta l'interfaccia (cambia con lo stile)",
                         [("", f"Come lo stile ({__import__('icons').PACKS.get(st.get('icons', 'linee'))})")] +
                         list(__import__("icons").PACKS.items()), "image"),
                    look("dialog_style", "Finestre di dialogo", "Conferme e richieste: moderne o come la Xbox 360",
                         [("", "Come lo stile"), ("moderne", "Moderne"), ("nxe", "Xbox 360 (NXE)")], "info"),
                    Row("header", "Dashboard"),
                    look("dashboard_layout", "Disposizione", "Come è fatta la home di qView, con qualsiasi tema",
                         [("", "Come lo stile (" + ("canali NXE" if st.get("variant") == "nxe" else
                                                     "schede a riquadri") + ")"),
                          ("schede", "Schede a riquadri"), ("canali", "Canali NXE")], "home"),
                    *(self._nxe_rows(look) if canali else []),
                    look("ui_selection", "Selezione", "Come si vede l'elemento scelto col controller",
                         [("", f"Come lo stile ({theme.SELECTIONS[st['selection']]})")] +
                         list(theme.SELECTIONS.items()), "gamepad"),
                    look("ui_motion", "Animazioni", "Ritmo delle animazioni",
                         list(theme.MOTIONS.items()), "play"),
                    look("guide_style", "Menu del tasto Guide", "Pannello laterale o guida centrale a schede, "
                         "come sulla Xbox 360 (LB/RB cambiano scheda)",
                         [("", "Come lo stile"), ("laterale", "Pannello laterale"),
                          ("xbox", "Guida Xbox 360")], "gamepad"),
                    self._picture_row(look),
                    Row("action", "Scegli un'immagine del giocatore…", "Un'immagine qualsiasi dal PC (si ritaglia "
                        "quadrata)", icon="image", run=self._pick_profile_picture),
                    Row("header", "Sfondo"),
                    look("bg_animation", "Sfondo", "Lo sfondo dietro schede e pagine",
                         [("", f"Come lo stile ({BG_NAMES.get(st['backdrop'], st['backdrop'])})")] +
                         [(k, BG_NAMES.get(k, k)) for k in skin.BACKDROPS], "image"),
                    look("bg_mode", "Sui giochi", "Cosa si vede dietro un gioco o un'app selezionati",
                         [("gioco", "La copertina del gioco"), ("stile", "Sempre lo sfondo scelto")], "library"),
                    Row("toggle", "Tinta del colore principale", "Lo sfondo prende la tonalità del colore scelto",
                        get=lambda: self.ctl.settings.bg_tint,
                        set=lambda v: self.ctl.update_settings(reopen_section="appearance", bg_tint=bool(v)),
                        icon="palette"),
                    Row("header", "Suoni"),
                    look("ui_sound_pack", "Suoni dell'interfaccia", "Pacchetto di effetti sonori (i tuoi: creali con il "
                         "Qube Developer Kit e installali nella cartella «pacchetti»)",
                         [(k, n) for k, n, _ in SOUND_PACKS] + self._dir_sound_packs(), "volume"),
                    Row("header", "Store"),
                    Row("action", "Apri lo Store", "Temi completi, caratteri da scaricare, sfondi e suoni",
                        icon="store", run=lambda: self._open_store("themes")),
                    Row("action", "Altri caratteri…", "Rajdhani, Sora, Playfair, Chakra Petch e altri",
                        icon="font", run=lambda: self._open_store("fonts")),
                    Row("header", "Lingua"), lang]
        t, d, i = SECTION_INFO["appearance"]
        return Page("appearance", t, d, rows, icon=i)

    def _nxe_rows(self, look) -> list:
        """Dashboard NXE: misura delle schede e, per ogni canale, posizione nello schedario o nascosto."""
        import nxeview
        rows = [look("nxe_card_size", "Misura delle schede", "Quanto è grande la scheda in primo piano",
                     [(k, k.capitalize()) for k in nxeview.SIZES], "cube")]
        n = len(nxeview.CHANNELS)

        def get(key):
            cur = nxeview.channels(self.ctl.settings)
            return str(cur.index(key) + 1) if key in cur else "0"

        def put(key, v):
            cur = [k for k in nxeview.channels(self.ctl.settings) if k != key]
            if v == "0" and not cur:
                self.ctl._progress("Almeno un canale deve restare")
                return
            if v != "0":
                cur.insert(min(int(v) - 1, len(cur)), key)
            self.ctl.update_settings(reopen_section="appearance", nxe_channels=cur)
        for key, name in nxeview.CHANNELS.items():
            rows.append(Row("choice", f"Canale «{name}»", "Posizione nello schedario dei canali, o nascosto",
                            get=lambda k=key: get(k), set=lambda v, k=key: put(k, v),
                            options=[("0", "Nascosto")] + [(str(i), f"{i}°") for i in range(1, n + 1)],
                            icon="image", apply_on_enter=True))
        return rows

    def _picture_row(self, look):
        cur = self.ctl.settings.profile_picture
        opts = [("steam", "Quella di Steam"), ("qube", "Il cubo di Qube")]
        if cur not in ("steam", "qube", ""):
            from pathlib import Path
            opts.append((cur, f"Personalizzata ({Path(cur).name})"))
        return look("profile_picture", "Immagine del giocatore", "In alto nella guida Xbox 360", opts, "users")

    def _pick_profile_picture(self):
        path = self._file("Immagine del giocatore", IMAGE_FILTER)
        if path:
            here = self.pages[-1].key if self.pages and getattr(self.pages[-1], "key", "") == "profile" else "appearance"
            self.ctl.update_settings(reopen_section=here, profile_picture=path)

    @staticmethod
    def _dir_sound_packs() -> list:
        """I pacchetti con suoni nella cartella «pacchetti» (fatti con il Qube Developer Kit)."""
        import packs
        return [(pk.key, f"{pk.name} (pacchetto)") for pk in packs.discover() if pk.has_sounds()]

    def _open_store(self, category: str):
        big = self.ctl.big
        if big is not None:
            big.show_dashboard()
            big.dash.open_store(category)

    def _custom_accent(self):
        """Colore qualsiasi col controller: tonalità, saturazione e luminosità (niente finestre del desktop)."""
        c = QColor(self.ctl.settings.accent or theme.ACCENT)
        self._hsv = [max(0, c.hsvHue()), c.hsvSaturation(), c.value()]

        def cur() -> str:
            return QColor.fromHsv(*self._hsv).name()

        def slider(i, title, hi):
            return Row("slider", title, get=lambda: self._hsv[i], set=lambda v: self._hsv.__setitem__(i, int(v)),
                       lo=0, hi=hi, step=hi / 60, fmt=lambda v: str(int(v)), icon="palette")

        def rows():
            return [Row("info", "Anteprima", value=cur, icon="palette"),
                    slider(0, "Tonalità", 359), slider(1, "Saturazione", 255), slider(2, "Luminosità", 255),
                    Row("action", "Usa questo colore", lambda: cur(), icon="check",
                        run=lambda: QTimer.singleShot(0, lambda: self.ctl.update_settings(
                            reopen_section="appearance", accent=cur())))]
        self.push(Page("accent_custom", "Colore personalizzato", "Sinistra/destra cambiano il valore", rows,
                       icon="palette"))

    # ------------------------------------------------------------------ sezione: avvio
    def _page_launch(self) -> Page:
        def rows():
            return [
                Row("header", "Giochi"),
                self._toggle("confirm_launch", "Pagina del gioco prima dell'avvio",
                             "In qView mostra sfondo, informazioni e il pulsante Gioca", icon="info"),
                self._toggle("same_display", "Apri i giochi sullo schermo di Qube",
                             "Le finestre dei giochi vengono spostate sul monitor dove si trova Qube", icon="monitor"),
                self._toggle("game_primary", "Schermo di Qube come principale mentre giochi",
                             "I giochi a schermo intero partono lì senza difetti; a fine gioco torna com'era",
                             icon="monitor"),
                self._toggle("hide_game_popups", "Chiudi da soli gli avvisi dei giochi",
                             "Gli avvisi con il solo «OK» (es. «disco lento») spariscono; restano nel registro",
                             icon="shield"),
                self._toggle("launch_screen", "Schermata di caricamento dei giochi",
                             "In qView, all'avvio restano solo lo sfondo e il logo del gioco", icon="play"),
                self._toggle("suspend_on_guide", "Metti in pausa il gioco col tasto Guide",
                             "Spento: il gioco continua a muoversi dietro la Guida", icon="pause"),
                Row("header", "qView"),
                self._toggle("start_big_picture", "Apri Qube direttamente in qView", icon="tv"),
            ]
        t, d, i = SECTION_INFO["launch"]
        return Page("launch", t, d, rows, icon=i)

    # ------------------------------------------------------------------ sezione: controller
    def _page_controller(self) -> Page:
        def rows():
            pad = self.ctl.gamepad
            return [
                Row("info", "Stato", value="Controller collegato" if pad.connected else "Nessun controller",
                    icon="gamepad"),
                self._toggle("home_button", "Tasto Guida (Home)",
                             "Richiama qView e, durante il gioco, apre l'overlay", icon="home"),
                self._toggle("controller_exclusive", "Il controller è solo di Qube",
                             "Steam Input non prende gli input del controller fuori dai giochi", icon="shield"),
                Row("action", "Mapping del controller", "Tasti e levette di ogni controller, gioco per gioco", icon="sliders",
                    run=lambda: self.push(self._page_mapping())),
            ]
        t, d, i = SECTION_INFO["controller"]
        return Page("controller", t, d, rows, icon=i)

    # ------------------------------------------------------------------ sezione: mapping
    def _hook_mapper(self):
        m = self.ctl.mapper
        if m is not None and m is not self._mapper_hooked:
            m.devicesChanged.connect(self._external_change)
            self._mapper_hooked = m

    def _page_mapping(self) -> Page:
        import mapper as mp

        def rows():
            self._hook_mapper()
            s = self.ctl.settings
            m = self.ctl.mapper
            out = [
                Row("toggle", "Mapping del controller",
                    "I tasti cambiati qui valgono nei giochi avviati da Qube (SDL, lo usano quasi tutti i giochi)",
                    get=lambda: self.ctl.settings.mapping_enabled,
                    set=lambda v: self._set_mapping(v), icon="sliders"),
                Row("slider", "Zona morta delle levette", "Soglia sotto la quale i movimenti delle levette vengono ignorati",
                    get=lambda: self.ctl.settings.mapping_deadzone,
                    set=lambda v: self.ctl.update_settings(mapping_deadzone=round(v, 2)),
                    lo=0.0, hi=0.4, step=0.02, fmt=lambda v: f"{round(v * 100)}%", icon="gamepad"),
                Row("header", "Controller"),
            ]
            if not s.mapping_enabled or m is None:
                out.append(Row("info", "Attiva il mapping per configurare i controller", icon="info"))
                return out
            if m.sdl_ok is False:
                missing = mp.missing_packages()
                if missing and mp.can_install_packages():
                    out.append(Row("action", "Installa le librerie mancanti",
                                   f"{', '.join(missing)}  ·  con pip, nel Python che sta eseguendo Qube",
                                   icon="refresh", value="Installa", run=lambda: m.install_packages()))
                else:
                    out.append(Row("info", "Lettura dei controller non disponibile", m.error, icon="info"))
                return out
            devs = m.device_list()
            if not devs:
                out.append(Row("info", "Nessun controller collegato", "Collega un controller per configurarlo",
                               icon="gamepad"))
            for d in devs:
                state = "mappato" if d["mapped"] else "tasti originali"
                out.append(Row("action", d["name"], f"VID {d['vid']:04X} · PID {d['pid']:04X}  ·  {state}",
                               value="Configura", icon="gamepad",
                               run=lambda g=d["guid"], n=d["name"]: self.push(self._page_device(g, n))))
            return out
        t, d, i = SECTION_INFO["mapping"]
        return Page("mapping", t, d, rows, icon=i)

    def _set_mapping(self, on: bool):
        self.ctl.update_settings(mapping_enabled=on)
        self._hook_mapper()
        QTimer.singleShot(800, self.refresh)      # il mapper ha bisogno di un attimo per vedere i controller

    def _page_device(self, guid: str, name: str) -> Page:
        import mapper as mp

        def rows():
            m = self.ctl.mapper
            if m is None:
                return [Row("info", "Mapping disattivato")]
            dev = next((d for d in m.device_list() if d["guid"] == guid), None)
            if dev is not None and dev.get("native"):
                return [Row("info", "Questo controller non si rimappa",
                            "Xbox e PlayStation funzionano già così: Qube li legge direttamente, senza controller "
                            "virtuale")]
            prof = m.profile(guid)
            mapping = prof.get("map", {})
            out = [
                Row("toggle", "Usa questo controller", "Crea un controller virtuale Xbox 360 per questo dispositivo",
                    get=lambda: m.profile(guid).get("enabled", True),
                    set=lambda v: m.set_profile_enabled(guid, v), icon="gamepad"),
                Row("action", "Configura tutti i tasti", "Procedura guidata: premi i comandi richiesti uno alla volta",
                    icon="sliders", run=lambda: self.capture.start(guid, [t for t, _ in mp.TARGETS], self.refresh)),
                Row("action", "Ripristina la mappatura predefinita", "Torna alla mappatura rilevata automaticamente (SDL)",
                    icon="refresh", run=lambda: (m.reset_profile(guid), self.refresh())),
                Row("header", "Tasti  ·  premi A su un tasto per cambiarlo"),
            ]
            for t, label in mp.TARGETS:
                out.append(Row("action", label, value=mp.describe(mapping.get(t, "")),
                               run=lambda t=t: self.capture.start(guid, [t], self.refresh)))
            return out
        return Page("device", name, guid, rows, icon="gamepad")

    # ------------------------------------------------------------------ sezione: audio
    def _page_audio(self) -> Page:
        import musicui
        def rows():
            import music
            folder = self.ctl.music_folder()
            return self._audio_output_rows() + [
                self._toggle("ui_sounds", "Suoni dell'interfaccia", icon="volume"),
                self._toggle("ambient_dashboard", "Sottofondo della dashboard",
                             "Musica d'atmosfera leggera in qView (tace con la musica e durante i giochi)", icon="music"),
                self._toggle("ambient_store", "Sottofondo dello Store", "Musica d'atmosfera mentre sei nello Store",
                             icon="store"),
                self._toggle("audio_debug", "Debug audio",
                             "In sovraimpressione: quali suoni stanno suonando e perché (anche Ctrl+Maiusc+D)",
                             icon="info"),
                self._toggle("music_notify", "Notifica del brano", "Avviso all'inizio di ogni brano",
                             icon="music"),
                self._toggle("disc_notify", "Notifica dei dischi", "Avviso all'inserimento di un CD o di un DVD",
                             icon="disc"),
                self._toggle("disc_takeover", "Qube riproduce i dischi",
                             "CD audio e DVD inseriti li apre Qube", icon="disc"),
                Row("choice", "Ascolto dei CD", lambda: {
                        "verified": "Verificata: ogni pezzo letto più volte, vince la maggioranza",
                        "direct": "Diretta: una lettura sola, senza correzioni né riletture",
                        "vlc": "VLC: lo legge VLC integrato in Qube (consigliato)"}.get(self.ctl.settings.cd_mode,
                                                                                        "VLC integrato"),
                    get=lambda: self.ctl.settings.cd_mode if self.ctl.settings.cd_mode in ("vlc", "direct", "verified")
                    else "vlc",
                    set=self._set_cd_mode,
                    options=[("vlc", "VLC"), ("direct", "Diretta"), ("verified", "Verificata")],
                    icon="disc"),
                Row("slider", "Volume dei suoni", get=lambda: self.ctl.settings.ui_volume,
                    set=lambda v: (self.ctl.update_settings(ui_volume=round(v, 2)), sounds.play("move")),
                    lo=0.0, hi=1.0, step=0.05, fmt=lambda v: f"{round(v * 100)}%", icon="volume"),
                Row("header", "Musica"),
                Row("slider", "Volume della musica", get=lambda: self._music_volume(),
                    set=self._set_music_volume, lo=0.0, hi=1.0, step=0.05, fmt=lambda v: f"{round(v * 100)}%",
                    icon="music"),
                Row("action", "Cartella della musica", folder, value=Path(folder).name or folder, icon="folder",
                    run=self._pick_music_folder),
                Row("action", "Usa la cartella Musica", music.default_folder(), icon="refresh",
                    run=lambda: (self.ctl.set_music_folder(""), self.refresh())),
                Row("action", "Rianalizza la libreria", self._library_desc(), icon="library",
                    run=self._rescan_music),
                Row("header", "Libreria musicale"),
                Row("choice", "Ordina gli album", "Le tessere dei gruppi (lettere, anni) portano subito lì",
                    get=lambda: self.ctl.settings.music_sort,
                    set=lambda v: self.ctl.update_settings(music_sort=v), options=musicui.SORTS, icon="library"),
                Row("choice", "Copertine degli album", "Più piccole: più album per schermata",
                    get=lambda: self.ctl.settings.music_cover_size,
                    set=lambda v: self.ctl.update_settings(music_cover_size=v), options=musicui.SIZE_LABELS,
                    icon="music"),
                Row("choice", "Densità", "Spazio tra le copertine",
                    get=lambda: self.ctl.settings.music_density,
                    set=lambda v: self.ctl.update_settings(music_density=v), options=musicui.DENSITY_LABELS,
                    icon="sliders"),
                Row("info", "Si cambiano anche dalla scheda Musica: pulsante View", icon="info"),
                Row("header", "CD audio"),
                Row("choice", "Formato di importazione", "FLAC: qualità CD senza perdite · MP3 320 kbps: massima compatibilità · WAV: non compresso",
                    get=lambda: self.ctl.settings.music_rip_format,
                    set=lambda v: self.ctl.update_settings(music_rip_format=v),
                    options=list(__import__("cdaudio").FORMATS), icon="sliders"),
                Row("info", "I CD si leggono e si importano da qView › Musica › CD", icon="info"),
            ]
        t, d, i = SECTION_INFO["audio"]
        return Page("audio", t, d, rows, icon=i)

    def _set_cd_mode(self, v: str):
        self.ctl.update_settings(cd_mode=v)
        if v == "vlc":
            import vlcbackend
            if not vlcbackend.available():
                big = self.window()
                if hasattr(big, "_download_vlc"):
                    big._download_vlc(None)            # la prima volta: VLC portatile da videolan.org

    def _audio_output_rows(self) -> list:
        import audio
        outs = audio.outputs()
        if not outs:
            return []
        default = next((o["name"] for o in outs if o["default"]), "")
        want = self.ctl.settings.audio_output
        opts = [("", f"Predefinita del sistema ({default})" if default else "Predefinita del sistema")]
        opts += [(o["id"], o["name"]) for o in outs]
        if want and all(o["id"] != want for o in outs):
            opts.append((want, "Dispositivo scollegato"))

        def choose(v):
            self.ctl.update_settings(audio_output=v)
            msg = audio.choose(v)
            if msg:
                self.ctl._progress(msg)
            QTimer.singleShot(400, self.refresh)
        return [Row("choice", "Uscita audio", "Dispositivo usato per musica, video ed effetti sonori "
                    "(e anche giochi e app)",
                    get=lambda: self.ctl.settings.audio_output, set=choose, options=opts, icon="volume")]

    def _library_desc(self) -> str:
        p = self.ctl._music
        if p is None or not p.library:
            return "Legge tag e copertine dei file della cartella"
        return f"{len(p.albums)} album · {len(p.library)} brani"

    def _rescan_music(self):
        sounds.play("enter")
        p = self.ctl.music
        p.load_folder(self.ctl.music_folder())
        self.ctl._progress("Analisi della libreria musicale…")

    def _music_volume(self) -> float:
        p = self.ctl._music
        return p.volume if p is not None else self.ctl.settings.music_volume

    def _set_music_volume(self, v: float):
        v = round(v, 2)
        if self.ctl._music is not None:
            self.ctl._music.volume = v
        self.ctl.settings.music_volume = v
        self.ctl._save_settings()

    def _pick_music_folder(self):
        import dialogs
        path = dialogs.pick_folder("Cartella della musica", self.ctl.music_folder(), parent=self)
        self.window().activateWindow()
        self.setFocus()
        if path:
            self.ctl.set_music_folder(path)
            if self.ctl._music is not None:
                self.ctl._music.load_folder(path)
            self.refresh()

    # ------------------------------------------------------------------ sezione: meteo
    def _page_weather(self) -> Page:
        w = self.ctl.weather
        if not getattr(self, "_weather_hooked", False):
            w.updated.connect(self._external_change)
            self._weather_hooked = True

        def rows():
            s = self.ctl.settings
            d = w.data
            out = [
                self._toggle("weather_enabled", "Meteo in alto a destra", "Condizioni e temperatura nella barra superiore di qView",
                             icon="sun"),
                Row("action", "Città", "La città di cui mostrare il meteo",
                    value=s.weather_city or ("automatica" if s.weather_ip else "nessuna"), icon="edit",
                    run=lambda: self.text_prompt.ask("Città per il meteo", s.weather_city,
                                                     lambda t: self.ctl.update_settings(weather_city=t))),
                self._toggle("weather_ip", "Posizione automatica",
                             "Senza città, chiede la posizione approssimativa della connessione a ipapi.co o "
                             "ipwho.is: il tuo indirizzo IP viene inviato a loro", icon="globe"),
                Row("choice", "Unità", get=lambda: self.ctl.settings.weather_fahrenheit,
                    set=lambda v: self.ctl.update_settings(weather_fahrenheit=v),
                    options=[(False, "Celsius (°C)"), (True, "Fahrenheit (°F)")], icon="sliders"),
                Row("header", "Previsioni"),
            ]
            if not s.weather_enabled:
                out.append(Row("info", "Meteo disattivato", icon="info"))
            elif not d:
                out.append(Row("info", "Meteo non disponibile", w.error or "Caricamento…", icon="info"))
            else:
                out.append(Row("info", d["city"] or "Posizione attuale", d["label"] +
                               ("  ·  dati non aggiornati" if d.get("stale") else ""),
                               value=f"{d['temp']}{w.unit}", icon="sun"))
                for day in d.get("days", [])[1:5]:
                    out.append(Row("info", day["day"].capitalize(), describe_code(day["code"]),
                                   value=f"{day['max']}° / {day['min']}°", icon="clock"))
            out.append(Row("action", "Aggiorna adesso", "Fonte: Open-Meteo · aggiornamento automatico ogni 20 minuti",
                           icon="refresh", run=w.refresh))
            return out
        t, d, i = SECTION_INFO["weather"]
        return Page("weather", t, d, rows, icon=i)

    # ------------------------------------------------------------------ sezione: profilo
    def _page_profile(self) -> Page:
        def rows():
            import brand
            s = self.ctl.settings
            name = (s.profile_name or "").strip()

            def set_name(t: str):
                t = " ".join((t or "").split())[:24]
                if t:
                    self.ctl.update_settings(reopen_section="profile", profile_name=t)

            def look(field, title, desc, options, icon):
                return Row("choice", title, desc, get=lambda f=field: getattr(self.ctl.settings, f),
                           set=lambda v, f=field: self.ctl.update_settings(reopen_section="profile", **{f: v}),
                           options=options, icon=icon, apply_on_enter=True)
            return [
                Row("action", "Nome", "Quello che ti saluta nella schermata di benvenuto («Benvenuto " +
                    (name or brand.player_name(s)) + "»)", value=name or brand.player_name(s), icon="edit",
                    run=lambda: self.text_prompt.ask("Il tuo nome", name or brand.player_name(s), set_name,
                                                     select=True)),
                self._picture_row(look),
                Row("action", "Scegli un'immagine del giocatore…", "Un'immagine qualsiasi dal PC (si ritaglia "
                    "quadrata)", icon="image", run=self._pick_profile_picture),
            ]
        t, d, i = SECTION_INFO["profile"]
        return Page("profile", t, d, rows, icon=i)

    # ------------------------------------------------------------------ sezione: schermo
    def _display_device(self) -> str:
        import display
        return display.device_for(self.ctl.qview_screen())

    # ------------------------------------------------------------------ Wi-Fi e Bluetooth
    def _net_job(self, tag: str, work, done=None):
        """Esegue `work` in un thread; `done(risultato)` poi nel thread dell'interfaccia."""
        net = self._net
        if tag in net["busy"]:
            return
        net["busy"].add(tag)
        self.refresh()

        def run():
            try:
                res = work()
            except Exception as e:                       # noqa: BLE001
                log.warning("Rete: %s non riuscito: %s", tag, e)
                res = None

            def finish():
                net["busy"].discard(tag)
                if done is not None:
                    done(res)
                if self.pages and self.pages[-1].key == "network":
                    self.refresh()
            self.ui_call.emit(finish)
        threading.Thread(target=run, daemon=True).start()

    def _net_reload(self, force: bool = False):
        import network
        net = self._net
        if not force and time.monotonic() - net["at"] < 20:
            return
        net["at"] = time.monotonic()

        def wifi():
            return network.wifi_status(), network.wifi_networks()

        def wifi_done(res):
            if res:
                net["wifi"], (net["nets"], net["wifi_err"]) = res
        self._net_job("wifi", wifi, wifi_done)
        self._net_job("bt", network.bt_status, lambda r: net.__setitem__("bt", r))

    def _page_network(self) -> Page:
        import network

        def rows():
            net = self._net
            self._net_reload()
            busy = net["busy"]
            out = [Row("header", "Wi-Fi")]
            st = net["wifi"]
            if st is None:
                out.append(Row("info", "Ricerca delle reti…", icon="wifi"))
            elif not st["available"]:
                out.append(Row("info", "Nessuna scheda Wi-Fi", "Nessun adattatore wireless rilevato su questo PC",
                               icon="wifi"))
            else:
                if st["connected"]:
                    sig = f" · segnale {st['signal']}%" if st["signal"] is not None else ""
                    out.append(Row("action", f"Connesso a {st['ssid']}", "Premi per disconnetterti" + sig,
                                   value="Disconnetti", icon="wifi", run=self._wifi_disconnect))
                else:
                    out.append(Row("info", "Non connesso a nessuna rete Wi-Fi", icon="wifi"))
                for n in net["nets"][:14]:
                    if st["connected"] and n["ssid"] == st["ssid"]:
                        continue
                    bits = [f"Segnale {n['signal']}%", "protetta" if n["secured"] else "aperta"]
                    if n["saved"]:
                        bits.append("salvata")
                    out.append(Row("action", n["ssid"], " · ".join(bits),
                                   value="Connessione…" if f"wifi:{n['ssid']}" in busy else "Connetti",
                                   icon="wifi", run=lambda n=n: self._wifi_connect(n)))
            out.append(Row("action", "Aggiorna", "Nuova ricerca di reti e dispositivi",
                           value="…" if "wifi" in busy or "bt" in busy else "",
                           icon="refresh", run=lambda: self._net_reload(force=True)))

            out.append(Row("header", "Bluetooth"))
            bt = net["bt"]
            if bt is None:
                out.append(Row("info", "Lettura del Bluetooth…", icon="bluetooth"))
            elif not bt["available"]:
                out.append(Row("info", "Bluetooth non disponibile", "Nessun adattatore Bluetooth trovato, o spento dal tasto della modalità aereo",
                               icon="bluetooth"))
            else:
                out.append(Row("toggle", "Bluetooth", "Controller, cuffie e altoparlanti senza fili",
                               get=lambda: bool(self._net["bt"] and self._net["bt"]["on"]),
                               set=self._bt_radio, icon="bluetooth"))
                if bt["on"]:
                    for d in bt["devices"]:
                        out.append(Row("action", d["name"], "Connesso" if d.get("connected") else "Associato",
                                       value="Rimuovi", icon="bluetooth", run=lambda d=d: self._bt_unpair(d)))
                    scanning = "bt-scan" in busy
                    out.append(Row("action", "Cerca dispositivi",
                                   "Metti prima il dispositivo in modalità di associazione",
                                   value="Ricerca…" if scanning else "", icon="search", run=self._bt_scan))
                    for d in net["found"]:
                        tag = f"bt-pair:{d['id']}"
                        out.append(Row("action", d["name"], "Nuovo dispositivo", icon="plus",
                                       value="Associazione…" if tag in busy else "Associa",
                                       run=lambda d=d: self._bt_pair(d)))
            out.append(Row("action", "Impostazioni Bluetooth del desktop", "Per i dispositivi che chiedono un codice di "
                           "associazione: si apre la modalità desktop", icon="gear",
                           run=lambda: network.open_system_settings("bluetooth")))
            return out
        t, d, i = SECTION_INFO["network"]
        return Page("network", t, d, rows, icon=i)

    def _wifi_connect(self, n: dict):
        import network
        ssid = n["ssid"]

        def go(password):
            def work():
                err = network.wifi_connect(ssid, password, (self._net["wifi"] or {}).get("interface", ""))
                if not err and not network.wifi_wait_connected(ssid):
                    err = "password sbagliata o rete non raggiungibile"
                return err, network.wifi_status(), network.wifi_networks()

            def done(res):
                if not res:
                    return
                err, st, nets = res
                self._net["wifi"], (self._net["nets"], self._net["wifi_err"]) = st, nets
                self.ctl._progress(f"Connesso a {ssid}" if not err else f"{ssid}: {err}")
                if err and password is not None:
                    network.wifi_forget(ssid)            # niente profili con la password sbagliata
            self.ctl._progress(f"Connessione a {ssid}…")
            self._net_job(f"wifi:{ssid}", work, done)
        if n["saved"] or not n["secured"]:
            go(None if n["saved"] else "")
        else:
            self.text_prompt.ask(f"Password di «{ssid}»", "", lambda pw: go(pw) if pw else None)

    def _wifi_disconnect(self):
        import network

        def work():
            network.wifi_disconnect()
            import time as _t
            _t.sleep(1.0)
            return network.wifi_status(), network.wifi_networks()

        def done(res):
            if res:
                self._net["wifi"], (self._net["nets"], self._net["wifi_err"]) = res
        self._net_job("wifi", work, done)

    def _bt_radio(self, on: bool):
        import network

        def work():
            err = network.bt_set_radio(on)
            return err, network.bt_status()

        def done(res):
            if not res:
                return
            err, st = res
            self._net["bt"] = st
            if err:
                self.ctl._progress(f"Bluetooth: {err}")
        self._net_job("bt", work, done)

    def _bt_scan(self):
        import network

        def done(found):
            self._net["found"] = found or []
            self.ctl._progress(f"Trovati {len(self._net['found'])} dispositivi" if found else
                               "Nessun nuovo dispositivo: è in modalità di associazione?")
        self.ctl._progress("Ricerca dei dispositivi Bluetooth…")
        self._net_job("bt-scan", network.bt_scan, done)

    def _bt_pair(self, d: dict):
        import network

        def work():
            return network.bt_pair(d["id"]), network.bt_status()

        def done(res):
            if not res:
                return
            err, st = res
            self._net["bt"] = st
            if not err:
                self._net["found"] = [x for x in self._net["found"] if x["id"] != d["id"]]
            self.ctl._progress(f"{d['name']} associato" if not err else f"{d['name']}: {err}")
        self._net_job(f"bt-pair:{d['id']}", work, done)

    def _bt_unpair(self, d: dict):
        import network

        def unpair():
            def work():
                return network.bt_unpair(d["id"]), network.bt_status()

            def done(res):
                if not res:
                    return
                err, st = res
                self._net["bt"] = st
                self.ctl._progress(f"{d['name']} rimosso" if not err else f"{d['name']}: {err}")
            self._net_job(f"bt-unpair:{d['id']}", work, done)
        self._ask(f"Rimuovere {d['name']}?", "Per usarlo di nuovo andrà associato un'altra volta.", "Rimuovi",
                  unpair, icon="bluetooth")

    def _page_display(self) -> Page:
        import display

        def rows():
            scr = display.screens()
            dev = self._display_device()
            cur = display.current(dev)
            opts = [("", "Automatico (quello della finestra di Qube)")] + [(x["name"], display.label(x)) for x in scr]
            out = [Row("choice", "Schermo di Qube", "Monitor su cui vengono aperti qView e le app della TV",
                       get=lambda: self.ctl.settings.qview_display,
                       set=lambda v: (self.ctl.update_settings(qview_display=v), self.ctl.move_qview()),
                       options=opts, icon="monitor")]
            if cur is None:
                out.append(Row("info", "Risoluzione e frequenza", "Lo schermo non dice quali modalità supporta", icon="monitor"))
                return out
            w, h, hz = cur
            res = display.resolutions(dev)
            out.append(Row("choice", "Risoluzione", f"Schermo {dev.replace(chr(92) * 2 + '.' + chr(92), '')}"
                           " · vale dal prossimo avvio di Qube",
                           get=lambda: f"{display.current(dev)[0]}x{display.current(dev)[1]}",
                           set=lambda v: self._set_mode(dev, *map(int, v.split("x")), None),
                           options=[(f"{rw}x{rh}", f"{rw} × {rh}") for rw, rh in res] or [(f"{w}x{h}", f"{w} × {h}")],
                           icon="monitor"))
            rates = display.rates(dev, w, h) or [hz]
            out.append(Row("choice", "Frequenza di aggiornamento", "Valori più alti rendono il movimento più fluido",
                           get=lambda: display.current(dev)[2],
                           set=lambda v: self._set_mode(dev, w, h, int(v)),
                           options=[(r, f"{r} Hz") for r in rates], icon="bolt"))
            return out
        t, d, i = SECTION_INFO["display"]
        return Page("display", t, d, rows, icon=i)

    def _set_mode(self, dev: str, w: int, h: int, hz):
        """Cambia modalità; se entro 15 secondi non arriva la conferma si torna a quella di prima."""
        import display
        before = display.current(dev)
        if before is None:
            return
        if hz is None:                                       # nuova risoluzione: la frequenza più vicina
            rates = display.rates(dev, w, h)
            hz = min(rates, key=lambda r: abs(r - before[2])) if rates else before[2]
        if (w, h, hz) == before:
            return
        err = display.set_mode(dev, w, h, hz)
        if err == display.APPLY_LATER:
            self.ctl._progress(f"{w} × {h} a {hz} Hz: si applica al prossimo avvio di Qube")
            self.refresh()
            return
        if err:
            self.ctl._progress(f"Impossibile cambiare modalità: {err}")
            self.refresh()
            return
        # la conferma vive nel Controller: cambiando risoluzione qView si riapre (misure nuove) e
        # questa pagina viene ricreata; la nuova chiede di nuovo per il tempo che resta
        self.ctl.begin_mode_change(dev, before, (w, h, hz))
        QTimer.singleShot(700, self.ask_mode)

    def ask_mode(self):
        """Chiede se tenere la modalità appena scelta (se c'è un cambio in sospeso)."""
        p = getattr(self.ctl, "pending_mode", None)
        if not p:
            return
        left = max(1, int(p["deadline"] - time.monotonic()))
        w, h, hz = p["new"]
        self.confirm.ask(f"Mantenere {w} × {h} a {hz} Hz?",
                         f"Se non confermi, fra {left} secondi torna la modalità di prima.",
                         "Mantieni", self.ctl.keep_mode, danger=False, icon="monitor",
                         on_no=self.ctl.revert_mode, no_label="Torna indietro")

    # ------------------------------------------------------------------ sezione: TV
    # ------------------------------------------------------------------ sezione: Minecraft
    def _mc_state(self) -> dict:
        if not hasattr(self, "_mc"):
            self._mc = {"external": None, "clients": None, "loading": False}
        return self._mc

    def _mc_load(self):
        """Profili degli altri launcher e client installati: si cercano in un thread."""
        st = self._mc_state()
        if st["loading"]:
            return
        st["loading"] = True

        def work():
            import minecraft as mc
            try:
                ext, cl = mc.external_profiles(), mc.clients()
            except Exception as e:
                log.warning("Minecraft: ricerca dei profili non riuscita: %s", e)
                ext, cl = [], []

            def done():
                st.update(external=ext, clients=cl, loading=False)
                self.refresh()
            self.ui_call.emit(done)
        threading.Thread(target=work, daemon=True).start()

    def _page_minecraft(self) -> Page:
        st = self._mc_state()
        st["external"] = st["clients"] = None                # si rilegge ogni volta che si apre la sezione
        self.ctl.sync_minecraft()

        def rows():
            import minecraft as mc
            import modproviders as mp
            exe = mc.prism_exe()
            out = [Row("header", "Prism Launcher")]
            if exe is None:
                out += [Row("action", "Scarica Prism Launcher", "Gratuito e open source: Qube lo usa per i pacchetti "
                            "con le mod (prismlauncher.org)", icon="rocket",
                            run=lambda: QDesktopServices.openUrl(QUrl(mc.PRISM_DOWNLOAD))),
                        Row("action", "Ho già Prism Launcher", "Scegli il programma di Prism Launcher (anche la versione portatile)",
                            icon="folder", run=self._pick_prism)]
            else:
                out.append(Row("action", "Prism Launcher", " ".join(mc.prism_command() or []), value="Apri", icon="check",
                               run=lambda: mc._run(mc.prism_command())))
                insts = mc.list_instances()
                # l'elenco dei pacchetti ha una pagina sua: con tanti pacchetti questa resta corta
                out += [
                    Row("header", "Pacchetti"),
                    Row("action", "I tuoi pacchetti", self._mc_names(insts) if insts else
                        "Ancora nessuno: creane uno o installa un modpack", icon="cube",
                        value=str(len(insts)), run=lambda: self.push(self._page_mc_packs())),
                    Row("action", "Crea un pacchetto", "Versione di Minecraft e loader, poi le mod da Modrinth e "
                        "CurseForge" if mp.cf_enabled() else "Versione di Minecraft e loader, poi le mod da Modrinth",
                        icon="plus", run=lambda: self.push(self._page_mc_new())),
                    Row("action", "Installa un modpack", "Cerca tra i modpack di Modrinth e CurseForge"
                        if mp.cf_enabled() else "Cerca tra i modpack di Modrinth", icon="library",
                        run=lambda: self._mc_search_prompt("", "modpack")),
                    Row("action", "Importa un file .mrpack o .zip", "Modpack di Modrinth, CurseForge o Prism già scaricato",
                        icon="folder", run=self._mc_import_file),
                ]
            out.append(Row("header", "Da altri launcher"))
            ext = st["external"]
            if ext is None:
                self._mc_load()
                out.append(Row("info", "Ricerca dei profili…", icon="refresh"))
            elif not ext:
                out.append(Row("info", "Nessun profilo trovato", "Profili del Modrinth App e istanze dell'app di "
                               "CurseForge: si importano in Prism con le loro mod e impostazioni", icon="info"))
            else:
                done = mc.imported_sources() if exe else set()
                todo = [e for e in ext if str(e.path).lower() not in done]
                out.append(Row("action", "Modrinth App e app di CurseForge",
                               (f"{len(ext)} profili" if len(ext) != 1 else "1 profilo") + "  ·  "
                               + (f"{len(todo)} da importare" if todo else
                                  ("già importato" if len(ext) == 1 else "tutti importati")),
                               icon="refresh", value="Vedi", run=lambda: self.push(self._page_mc_external())))
                if exe is not None and len(todo) > 1:
                    out.append(Row("action", f"Importa tutti ({len(todo)})", "Li copia in Prism uno dopo l'altro",
                                   icon="plus", run=lambda: self._mc_import_external(todo)))
            out.append(Row("header", "Client senza mod"))
            cl = st["clients"]
            if cl is None:
                out.append(Row("info", "Ricerca dei client…", icon="refresh"))
            else:
                have = {g.store_id for g in self.store.games if g.platform == "minecraft"}
                for c in cl:
                    inlib = f"client:{c['key']}" in have
                    out.append(Row("action", c["name"], "Si apre il suo launcher: è un gioco separato della libreria",
                                   icon="gamepad", value="In libreria" if inlib else "Aggiungi",
                                   run=None if inlib else (lambda c=c: self._mc_add_client(c))))
                missing = [name for key, name, *_ in mc.CLIENTS if key not in {c["key"] for c in cl}]
                if missing:
                    out.append(Row("info", "Non installati", ", ".join(missing), icon="info"))
            out += [
                Row("header", "Fornitori di mod"),
                Row("info", "Modrinth", "Sempre attivo, non serve nessun account", value="Attivo", icon="check"),
                Row("action", "CurseForge", "Serve una chiave API personale gratuita: console.curseforge.com",
                    value="Chiave impostata" if mp.cf_enabled() else "Imposta la chiave", icon="shield",
                    run=self._mc_cf_key),
                self._toggle("minecraft_sync", "Pacchetti nella libreria di Qube",
                             "Le istanze di Prism compaiono (e scompaiono) da sole nella voce Minecraft della "
                             "libreria (non in «Tutti i giochi»)", icon="library"),
            ]
            return out
        t, d, i = SECTION_INFO["minecraft"]
        return Page("minecraft", t, d, rows, icon=i)

    @staticmethod
    def _mc_names(insts: list) -> str:
        """«A, B, C e altri 4»: i primi pacchetti per nome."""
        import i18n
        names = ", ".join(i.name for i in insts[:3])
        more = len(insts) - 3
        if more <= 0:
            return names
        return i18n.trf("{} e un altro", names) if more == 1 else i18n.trf("{} e altri {}", names, more)

    def _page_mc_packs(self) -> Page:
        """Tutti i pacchetti di Prism, ognuno con la sua pagina."""
        def rows():
            import minecraft as mc
            insts = mc.list_instances()
            out = [Row("action", "Crea un pacchetto", "Versione di Minecraft e loader, poi le mod", icon="plus",
                       run=lambda: self.push(self._page_mc_new()))]
            if not insts:
                out.append(Row("info", "Nessun pacchetto in Prism Launcher", icon="info"))
            else:
                out.append(Row("header", f"Pacchetti · {len(insts)}"))
            for inst in insts:
                n = mc.mod_count(inst)
                out.append(Row("action", inst.name, inst.label + (f"  ·  {n} mod" if n else ""), icon="cube",
                               value="Gestisci", run=lambda i=inst.id: self.push(self._page_mc_instance(i))))
            return out
        return Page("mc_packs", "I tuoi pacchetti", "Istanze di Prism Launcher", rows, icon="cube")

    def _page_mc_external(self) -> Page:
        """Profili del Modrinth App e istanze dell'app di CurseForge, da importare in Prism."""
        st = self._mc_state()

        def rows():
            import minecraft as mc
            exe = mc.prism_exe()
            ext = st["external"] or []
            done = mc.imported_sources() if exe else set()
            todo = [e for e in ext if str(e.path).lower() not in done]
            out = []
            if exe is not None and len(todo) > 1:
                out.append(Row("action", f"Importa tutti ({len(todo)})", "Li copia in Prism uno dopo l'altro",
                               icon="plus", run=lambda: self._mc_import_external(todo)))
            if not ext:
                out.append(Row("info", "Nessun profilo trovato", icon="info"))
            for e in ext:
                imported = str(e.path).lower() in done
                src = "Modrinth App" if e.source == "modrinth" else "CurseForge"
                loader = mc.LOADER_NAME.get(e.loader, e.loader)
                out.append(Row("action", e.name, f"{src}  ·  {e.mc}  ·  {loader}", icon="refresh",
                               value="Importato" if imported else ("Importa" if exe else "serve Prism"),
                               run=None if imported or exe is None else (lambda e=e: self._mc_import_external([e]))))
            return out
        return Page("mc_external", "Da altri launcher", "Modrinth App e app di CurseForge", rows, icon="refresh")

    def _pick_prism(self):
        path = self._file("Scegli Prism Launcher", "Prism Launcher (prismlauncher PrismLauncher* *)")
        if path:
            self.ctl.update_settings(prism_path=path)
            self.ctl.sync_minecraft()
            self.refresh()

    def _steam_api_key(self):
        def done(key):
            key = (key or "").strip()
            self.ctl.update_settings(steam_webapi_key=key)
            import steamfriends
            steamfriends.configure(self.ctl.settings)
            self.ctl._progress("Chiave della Steam Web API salvata" if key else "Chiave della Steam Web API rimossa")
            self.refresh()
        self.text_prompt.ask("Chiave della Steam Web API (vuota per toglierla)", self.ctl.settings.steam_webapi_key, done)

    def _sgdb_key(self):
        def done(key):
            key = (key or "").strip()
            self.ctl.update_settings(steamgriddb_key=key)
            import storeart
            storeart.configure(self.ctl.settings)
            self.ctl._progress("Chiave di SteamGridDB salvata" if key else "Chiave di SteamGridDB rimossa")
            self.refresh()
        self.text_prompt.ask("Chiave API di SteamGridDB (vuota per toglierla)", self.ctl.settings.steamgriddb_key, done)

    def _mc_cf_key(self):
        def done(key):
            key = (key or "").strip()
            self.ctl.update_settings(curseforge_key=key)
            self.ctl._progress("Chiave di CurseForge salvata: le ricerche useranno anche CurseForge" if key
                               else "Chiave di CurseForge rimossa: si cerca solo su Modrinth")
            self.refresh()
        self.text_prompt.ask("Chiave API di CurseForge (vuota per toglierla)", self.ctl.settings.curseforge_key, done)

    def _mc_bg(self, work, done=None, fail_prefix="Minecraft"):
        """Lavoro lungo (rete, copie) in un thread; i messaggi vanno nelle notifiche di Qube."""
        def run():
            try:
                res = work(lambda msg: self.ctl.notice.emit(msg))
            except Exception as e:
                log.warning("%s: %s", fail_prefix, e)
                self.ctl.notice.emit(str(e).split("\n")[0])
                return
            if done is not None:
                self.ui_call.emit(lambda: done(res))
        threading.Thread(target=run, daemon=True).start()

    def _mc_import_external(self, items: list):
        import minecraft as mc
        sounds.play("enter")

        def work(progress):
            return [mc.import_external(e, progress) for e in items]

        def done(insts):
            self.ctl.sync_minecraft()
            self.ctl._progress(f"Importato in Prism: {', '.join(i.name for i in insts)}")
            self.refresh()
        self._mc_bg(work, done, "Importazione in Prism")

    def _mc_add_client(self, c: dict):
        import minecraft as mc
        games = [g for g in mc.library_games() if g.store_id == f"client:{c['key']}"]
        if games:
            self.store.add(*games)
            self.ctl._progress(f"«{c['name']}» aggiunto alla libreria")
        self.refresh()

    def _mc_import_file(self):
        import minecraft as mc
        path = self._file("Modpack da importare", "Modpack (*.mrpack *.zip)")
        if not path:
            return
        if path.lower().endswith(".mrpack"):
            self._mc_bg(lambda progress: mc.install_mrpack(path, progress),
                        lambda inst: self._mc_installed(inst), "Modpack")
        else:
            try:
                mc.prism_import(path)
                self.ctl._progress("Prism Launcher sta importando il pacchetto: conferma nella sua finestra")
            except Exception as e:
                self.ctl._progress(str(e))

    def _mc_installed(self, inst):
        self.ctl.sync_minecraft()
        if inst is None:
            self.ctl._progress("Prism Launcher sta importando il modpack: conferma nella sua finestra")
            return
        self.ctl._progress(f"«{inst.name}» installato: lo trovi nella voce Minecraft della libreria")
        if self.pages and self.pages[-1].key in ("mc_results", "minecraft"):
            self.push(self._page_mc_instance(inst.id))

    def _mc_play(self, iid: str):
        import minecraft as mc
        g = next((g for g in self.store.games if g.store_id == f"prism:{iid}"), None)
        if g is None:
            inst = mc.find_instance(iid)
            g = Game(name=inst.name if inst else iid, platform="minecraft", store_id=f"prism:{iid}",
                     install_dir=str(inst.path) if inst else "")
        sounds.play("launch")
        self.ctl.launch(g)

    def _page_mc_instance(self, iid: str) -> Page:
        def rows():
            import minecraft as mc
            import modproviders as mp
            inst = mc.find_instance(iid)
            if inst is None:
                return [Row("info", "Questo pacchetto non c'è più in Prism Launcher", icon="info")]
            exe = mc.prism_exe()
            out = [
                Row("action", "Gioca", inst.label, icon="play", run=lambda: self._mc_play(iid)),
                Row("action", "Aggiungi mod", f"Cerca su Modrinth e CurseForge: solo versioni per {inst.label}"
                    if mp.cf_enabled() else f"Cerca su Modrinth: solo versioni per {inst.label}", icon="plus",
                    run=lambda: self._mc_search_prompt(iid, "mod")),
                Row("action", "Apri in Prism Launcher", "Java, memoria, account, aggiornamento delle mod",
                    icon="rocket", run=lambda: mc._run([*mc.prism_command(), "--show", iid]) if exe else None),
                Row("action", "Apri la cartella", str(inst.game_dir), icon="folder",
                    run=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(inst.game_dir)))),
            ]
            ms = mc.mods(inst)
            on = sum(m["enabled"] for m in ms)
            out.append(Row("header", f"Mod · {on} attive su {len(ms)}" if ms else "Mod"))
            for m in ms:
                f = m["file"]
                out.append(Row("toggle", m["name"], "  ·  ".join(x for x in (m["version"], f) if x), icon="cube",
                               get=lambda on=m["enabled"]: on,
                               set=lambda v, f=f: (mc.set_mod_enabled(inst, f, v), self.refresh())))
            if not ms:
                out.append(Row("info", "Nessuna mod", "Aggiungile con «Aggiungi mod»", icon="info"))
            if on < len(ms):
                out.append(Row("action", "Elimina le mod disattivate", "Toglie i file dalla cartella mods",
                               icon="trash", danger=True, run=lambda: self._ask(
                                   "Eliminare le mod disattivate?", "I file delle mod disattivate verranno cancellati.",
                                   "Elimina", lambda: (mc.delete_disabled(inst), self.refresh()), icon="trash")))
            return out
        import minecraft as mc
        inst = mc.find_instance(iid)
        return Page("mc_instance", inst.name if inst else iid, inst.label if inst else "", rows, icon="cube")

    def _mc_search_prompt(self, iid: str, kind: str):
        title = "Cerca una mod" if kind == "mod" else "Cerca un modpack"
        self.text_prompt.ask(title, "", lambda q: q and q.strip() and self.push(self._page_mc_results(iid, kind, q.strip())))

    def _page_mc_results(self, iid: str, kind: str, query: str) -> Page:
        import minecraft as mc
        import modproviders as mp
        inst = mc.find_instance(iid) if iid else None
        st = {"hits": None, "errors": [], "busy": set(), "added": set()}

        def search():
            try:
                hits, errors = mp.search(query, kind, inst.mc if inst else "", inst.loader if inst else "")
            except Exception as e:
                hits, errors = [], [str(e)]

            def done():
                st["hits"], st["errors"] = hits, errors
                self.refresh()
            self.ui_call.emit(done)
        threading.Thread(target=search, daemon=True).start()

        def rows():
            out = []
            if st["hits"] is None:
                return [Row("info", "Ricerca in corso…", f"«{query}»", icon="search")]
            installed = set()
            if inst is not None:
                cur = mc.find_instance(iid) or inst
                idx = mc._index(cur)
                installed = {mp.norm_slug(v.get("slug", "")) for v in idx.values()} | \
                    {(v.get("provider"), v.get("project_id")) for v in idx.values()} | \
                    {mp.norm_slug(m.get("id", "")) for m in mc.mods(cur)}
            for e in st["errors"]:
                out.append(Row("info", "Ricerca non riuscita", e, icon="info"))
            for h in st["hits"]:
                have = (h.provider, h.id) in installed or (mp.norm_slug(h.slug) in installed and h.slug) or \
                    h.id in st["added"]
                busy = h.id in st["busy"]
                dl = f"{h.downloads / 1e6:.1f} M" if h.downloads >= 1e6 else (
                    f"{h.downloads // 1000} k" if h.downloads >= 1000 else str(h.downloads))
                desc = f"{h.providers_label}  ·  {dl} download  ·  {h.summary}"
                value = "Installata" if have else ("In corso…" if busy else ("Aggiungi" if kind == "mod" else "Installa"))
                out.append(Row("action", h.name, desc, icon="cube" if kind == "mod" else "library", value=value,
                               run=None if have or busy else (lambda h=h: self._mc_get(inst, h, st))))
            if not st["hits"] and not st["errors"]:
                out.append(Row("info", "Nessun risultato", f"Nessuna {'mod' if kind == 'mod' else 'modpack'} per «{query}»"
                               + (f" compatibile con {inst.label}" if inst else ""), icon="info"))
            if not mp.cf_enabled():
                out.append(Row("info", "Solo Modrinth", "Per cercare anche su CurseForge imposta la chiave API in "
                               "Impostazioni › Minecraft", icon="info"))
            return out
        sub = f"{'Mod' if kind == 'mod' else 'Modpack'} · «{query}»" + (f" · {inst.label}" if inst else "")
        return Page("mc_results", "Risultati", sub, rows, icon="search")

    def _mc_get(self, inst, hit, st: dict):
        import minecraft as mc
        st["busy"].add(hit.id)
        sounds.play("enter")
        self.refresh()

        def finish(res):
            st["busy"].discard(hit.id)
            if hit.kind == "mod":
                st["added"].add(hit.id)
                self.ctl._progress(f"Aggiunte a «{inst.name}»: {', '.join(res)}")
                self.refresh()
            else:
                self._mc_installed(res)

        def work(progress):
            try:
                if hit.kind == "mod":
                    return mc.add_mod(mc.find_instance(inst.id) or inst, hit, progress)
                return mc.install_pack(hit, progress)
            except Exception:
                self.ui_call.emit(lambda: (st["busy"].discard(hit.id), self.refresh()))
                raise
        self._mc_bg(work, finish, "Minecraft")

    def _page_mc_new(self) -> Page:
        import minecraft as mc
        st = {"name": "Nuovo pacchetto", "mc": "", "loader": "fabric", "versions": None, "busy": False}

        def load():
            try:
                vers = mc.mc_versions()
            except Exception as e:
                log.warning("Minecraft: versioni non lette: %s", e)
                vers = []

            def done():
                st["versions"] = vers
                st["mc"] = st["mc"] or (vers[0] if vers else "")
                self.refresh()
            self.ui_call.emit(done)
        threading.Thread(target=load, daemon=True).start()

        def rows():
            vers = st["versions"]
            opts = [(v, v) for v in (vers or [])[:60]] or [("", "caricamento…" if vers is None else "non disponibili")]
            return [
                Row("action", "Nome", value=st["name"], icon="edit",
                    run=lambda: self.text_prompt.ask("Nome del pacchetto", st["name"],
                                                     lambda t: t and t.strip() and (st.update(name=t.strip()),
                                                                                    self.refresh()))),
                Row("choice", "Versione di Minecraft", "Le più recenti per prime",
                    get=lambda: st["mc"], set=lambda v: (st.update(mc=v), self.refresh()), options=opts, icon="cube"),
                Row("choice", "Loader", "Fabric e Quilt: mod leggere e aggiornate · Forge e NeoForge: le grandi mod",
                    get=lambda: st["loader"], set=lambda v: (st.update(loader=v), self.refresh()),
                    options=[("fabric", "Fabric"), ("neoforge", "NeoForge"), ("forge", "Forge"), ("quilt", "Quilt"),
                             ("vanilla", "Nessuno (vanilla)")], icon="sliders"),
                Row("action", "Crea il pacchetto", "Poi aggiungi le mod che vuoi", icon="plus",
                    value="In corso…" if st["busy"] else "", run=None if st["busy"] or not st["mc"] else create),
            ]

        def create():
            st["busy"] = True
            self.refresh()

            def done(inst):
                st["busy"] = False
                self.ctl.sync_minecraft()
                self.ctl._progress(f"Pacchetto «{inst.name}» creato: ora aggiungi le mod")
                if self.pages and self.pages[-1].key == "mc_new":
                    self.pages.pop()
                    self._positions.pop()
                self.push(self._page_mc_instance(inst.id))

            def work(progress):
                try:
                    progress(f"Creazione di «{st['name']}»…")
                    return mc.create_instance(st["name"], st["mc"], st["loader"])
                except Exception:
                    st["busy"] = False
                    self.ui_call.emit(self.refresh)
                    raise
            self._mc_bg(work, done, "Nuovo pacchetto")
        return Page("mc_new", "Crea un pacchetto", "Prism Launcher scarica Minecraft e il loader al primo avvio",
                    rows, icon="plus")

    def _page_tv(self) -> Page:
        import tvapps
        import tvui

        def rows():
            s = self.ctl.settings
            found = tvapps.find_browser()
            folder = s.video_folder or tvui.default_video_folder()
            out = [
                Row("info", "Browser per le app", "Il browser di Qube, in versione TV: niente puntatore, la croce "
                    "passa da un elemento all'altro. Edge non si usa mai", value="Qube", icon="tv"),
                Row("info", "Video protetti", "Netflix, Prime Video, Disney+, DAZN, Mediaset, RaiPlay e Twitch "
                    "hanno bisogno di un browser con la protezione dei contenuti: Qube usa questo, vestito da TV",
                    value=found[0] if found else "nessuno: installa Chrome", icon="shield"),
                Row("action", "Cartella dei video", folder, value=Path(folder).name or folder, icon="folder",
                    run=self._pick_video_folder),
                Row("action", "Usa la cartella Video", tvui.default_video_folder(), icon="refresh",
                    run=lambda: (self.ctl.update_settings(video_folder=""), self.ctl.reload_videos(), self.refresh())),
                Row("header", "App"),
            ]
            for a in tvapps.CATALOG:
                where = "browser di Qube" if not a.needs else (found[0] if found else "serve Chrome")
                out.append(Row("toggle", a.name, f"Versione TV, col controller come telecomando · {where}", icon="tv",
                               get=lambda k=a.key: k not in set(self.ctl.settings.tv_hidden_apps),
                               set=lambda v, k=a.key: self._show_app(k, v)))
            for c in s.tv_custom_apps:
                out.append(Row("action", c["name"], c["url"], value="Rimuovi", icon="trash",
                               run=lambda c=c: self._ask(f"Rimuovere «{c['name']}»?",
                                                         "L'app sparirà dalla scheda TV.", "Rimuovi",
                                                         lambda: self._remove_app(c["key"]), icon="trash")))
            out.append(Row("action", "Aggiungi un'app", "Qualsiasi sito web, aperto a schermo intero come un'app",
                           icon="plus", run=self._add_app))
            # Kodi e RetroArch: programmi veri, compaiono nella scheda TV se installati
            out.append(Row("header", "Kodi, emulatori e IPTV"))
            for a in tvapps.NATIVE:
                exe = tvapps.find_native(a.key)
                desc = {"kodi": "Media center coi suoi componenti aggiuntivi", "retroarch": "Emulatori di console"}[a.key]
                if exe is None:
                    busy = a.key in self._installing
                    out.append(Row("action", a.name, desc + (" · installazione in corso…" if busy else
                                                             " · non installato: Qube lo installa da Flathub"),
                                   value="Attendi…" if busy else "Installa", icon="plus",
                                   run=lambda a=a: self._install_native(a)))
                else:
                    out.append(Row("toggle", a.name, f"{desc} · {exe.parent}", icon="tv",
                                   get=lambda k=a.key: k not in set(self.ctl.settings.tv_hidden_apps),
                                   set=lambda v, k=a.key: self._show_app(k, v)))
            out.append(Row("toggle", "Giochi di RetroArch nella libreria",
                           "Le playlist di RetroArch diventano giochi: A li avvia col loro emulatore",
                           get=lambda: self.ctl.settings.retroarch_import,
                           set=self._retroarch_import, icon="gamepad"))
            src = s.iptv_source
            out.append(Row("action", "Lista IPTV (M3U)", src or "Indirizzo web o file .m3u con i canali",
                           value="Cambia" if src else "Aggiungi", icon="tv", run=self._iptv_source))
            if src:
                kodi = tvapps.find_native("kodi") is not None
                opts = [("qube", "Qube (VLC)")] + ([("kodi", "Kodi")] if kodi else [])
                out.append(Row("choice", "Guarda l'IPTV con", "Qube: dentro qView, su/giù cambiano canale. Kodi: "
                               "col suo PVR IPTV Simple Client (Qube gli passa la lista)", options=opts,
                               get=lambda: s.iptv_player if kodi else "qube",
                               set=lambda v: self.ctl.update_settings(iptv_player=v), icon="tv"))
            return out
        t, d, i = SECTION_INFO["tv"]
        return Page("tv", t, d, rows, icon=i)

    def _iptv_source(self):
        """Lista IPTV: indirizzo (tastiera a schermo) o file (selettore di Qube), oppure toglierla."""
        import dialogs
        s = self.ctl.settings
        choices = ["Scrivi l'indirizzo", "Scegli un file"] + (["Togli la lista"] if s.iptv_source else []) + ["Annulla"]
        i = dialogs.ask("Lista IPTV (M3U)", "L'indirizzo te lo dà il tuo fornitore IPTV (finisce di solito con .m3u "
                        "o .m3u8). Qube la rilegge ogni 6 ore.", choices, default=0, cancel=len(choices) - 1, parent=self)
        if i == 0:
            self.text_prompt.ask("Indirizzo della lista IPTV", s.iptv_source if s.iptv_source.startswith("http") else "",
                                 lambda v: self._set_iptv(v.strip()))
        elif i == 1:
            path = dialogs.pick_file("Lista IPTV", "", "Liste M3U (*.m3u *.m3u8)", parent=self)
            if path:
                self._set_iptv(path)
        elif choices[i] == "Togli la lista":
            self._set_iptv("")

    def _set_iptv(self, src: str):
        self.ctl.update_settings(iptv_source=src)
        big = getattr(self.ctl, "big", None)
        if big is not None and hasattr(big, "iptv_page"):
            big.iptv_page.channels = []
        if src and self.ctl.settings.iptv_player == "kodi":
            import iptv
            iptv.write_kodi_settings(src)
        self.refresh()

    _installing: set = set()

    def _install_native(self, app):
        """Kodi o RetroArch da Flathub, in background."""
        import i18n
        import tvapps
        if app.key in self._installing:
            return
        win = self.window()
        if not tvapps.flatpak_install(app.key, lambda ok, msg, a=app: self._native_installed(a, ok, msg)):
            return
        self._installing.add(app.key)
        if hasattr(win, "toast"):
            win.toast(i18n.trf("Installo {}…", app.name))
        self.refresh()

    def _native_installed(self, app, ok: bool, msg: str):
        import i18n
        self._installing.discard(app.key)
        win = self.window()
        if hasattr(win, "toast"):
            win.toast(i18n.trf("{} installato: lo trovi nella scheda TV", app.name) if ok else
                      i18n.trf("{} non installato: {}", app.name, msg))
        try:
            self.refresh()
            big = getattr(self.ctl, "big", None)
            if big is not None and hasattr(big.dash, "boards") and "tv" in big.dash.boards:
                big.dash.boards["tv"].set_builder(big.dash._builder("tv"))
        except RuntimeError:
            pass

    def _retroarch_import(self, on: bool):
        """Accesa: si cercano subito le playlist. Spenta: i giochi di RetroArch escono dalla libreria."""
        self.ctl.update_settings(retroarch_import=on)
        st = self.ctl.store
        if on:
            st.import_installed()
            return
        gone = [g for g in st.games if g.platform == "retroarch"]
        if gone:
            st.games = [g for g in st.games if g.platform != "retroarch"]
            st.save()
            st.changed.emit("")

    def _show_app(self, key: str, visible: bool):
        hidden = [k for k in self.ctl.settings.tv_hidden_apps if k != key]
        if not visible:
            hidden.append(key)
        self.ctl.update_settings(tv_hidden_apps=hidden)

    def _remove_app(self, key: str):
        self.ctl.update_settings(tv_custom_apps=[c for c in self.ctl.settings.tv_custom_apps if c["key"] != key])
        self.refresh()

    def _add_app(self):
        import tvapps

        def got_name(name):
            if not name.strip():
                return
            QTimer.singleShot(150, lambda: self.text_prompt.ask(f"Indirizzo di «{name.strip()}» (es. www.sito.it)", "",
                                                                lambda url: got_url(name, url)))

        def got_url(name, url):
            if not url.strip():
                return
            apps = list(self.ctl.settings.tv_custom_apps) + [tvapps.new_custom(name, url)]
            self.ctl.update_settings(tv_custom_apps=apps)
            self.refresh()
        self.text_prompt.ask("Nome dell'app", "", got_name, select=True)

    def _pick_video_folder(self):
        import tvui
        start = self.ctl.settings.video_folder or tvui.default_video_folder()
        import dialogs
        path = dialogs.pick_folder("Cartella dei video", start, parent=self)
        self.window().activateWindow()
        self.setFocus()
        if path:
            self.ctl.update_settings(video_folder=path)
            self.ctl.reload_videos()
            self.refresh()

    # ------------------------------------------------------------------ sezione: prestazioni
    def _page_performance(self) -> Page:
        def rows():
            import fpsoverlay
            import presentmon
            exe = presentmon.find_exe()
            out = [
                self._toggle("gpu", "Accelerazione hardware",
                             "Animazioni via GPU con sincronizzazione verticale · effetto al prossimo avvio",
                             icon="bolt"),
                Row("header", "Misura delle prestazioni dei giochi"),
                self._toggle("perf_enabled", "Registra FPS e utilizzo dei componenti",
                             "Per ogni gioco avviato da Qube: scheda Prestazioni", icon="sliders"),
                self._toggle("fps_overlay", "Contatore FPS durante il gioco",
                             "Anche dalla barra del tasto Guide · non si vede nei giochi a schermo intero esclusivo",
                             icon="bolt"),
                Row("choice", "Posizione del contatore", "Angolo dello schermo in cui viene mostrato",
                    get=lambda: self.ctl.settings.fps_corner,
                    set=lambda v: self.ctl.update_settings(fps_corner=v),
                    options=list(fpsoverlay.CORNERS), icon="monitor"),
            ]
            if exe is not None:
                out.append(Row("info", "MangoHud", "Misura FPS e tempi per fotogramma nei giochi Vulkan e OpenGL "
                               "(licenza MIT)", value="Installato", icon="check"))
            else:
                out.append(Row("info", "MangoHud non c'è", "Viene misurato solo l'utilizzo dei componenti", icon="info"))
            return out
        t, d, i = SECTION_INFO["performance"]
        return Page("performance", t, d, rows, icon=i)

    # ------------------------------------------------------------------ sezione: sistema
    def _page_system(self) -> Page:
        """Sistema: elenco delle sottocategorie (schermo, audio, rete, prestazioni, informazioni)."""
        def rows():
            out = []
            for key in SYSTEM:
                t, d, i = SECTION_INFO[key]
                out.append(Row("action", t, d, icon=i,
                               run=lambda key=key: self.push(getattr(self, f"_page_{key}")())))
            out += self._os_rows()
            out.append(Row("header", "Ripristino"))
            out.append(Row("action", "Ripristina le impostazioni di fabbrica",
                           "Qube torna come appena installato: si cancellano impostazioni, libreria, immagini, musica e temi",
                           icon="refresh", danger=True, run=self._ask_factory_reset))
            return out
        t, d, i = SECTION_INFO["system"]
        return Page("system", t, d, rows, icon=i)

    # ------------------------------------------------------------------ Qube OS
    _os_hw = None
    _os_busy = ""

    def _os_rows(self) -> list:
        """Modalità desktop, spegnimento, driver, aggiornamenti e menu d'avvio del sistema."""
        import qubeos
        s = self.ctl.settings
        playing = self.ctl.any_game_running() if hasattr(self.ctl, "any_game_running") else False
        out = [Row("header", "Sistema operativo")]
        out.append(Row("action", "Modalità desktop",
                       "Chiudi prima il gioco in corso" if playing else
                       "Il desktop con mouse e tastiera: «Torna a Qube» per rientrare", icon="monitor",
                       run=lambda: self.ctl.desktop_mode(parent=self)))
        out.append(Row("action", "Spegnimento", "Spegni, riavvia o sospendi", icon="power",
                       run=lambda: self.ctl.power(parent=self)))
        out.append(Row("action", "Driver e hardware", "Scheda video, Wi-Fi, Bluetooth e controller trovati",
                       icon="cpu" if "cpu" in getattr(icons, "NAMES", ()) else "gear",
                       run=lambda: self.push(self._page_os_drivers())))
        busy = self._os_busy
        out.append(Row("action", "Aggiornamenti di sistema",
                       "Scaricamento in corso…" if busy == "update" else
                       "Si scaricano in background e valgono dal riavvio · la versione precedente resta",
                       value="Attendi…" if busy == "update" else "Controlla", icon="refresh",
                       run=lambda: self._os_task("update", qubeos.update, "Aggiornamento pronto: vale dal riavvio")))
        out.append(Row("action", "Torna alla versione precedente",
                       "Se dopo un aggiornamento qualcosa non va: al riavvio si usa quella di prima",
                       icon="refresh", run=lambda: self._ask("Tornare alla versione precedente?",
                                                             "Al prossimo riavvio Qube OS parte con la versione di prima.",
                                                             "Torna indietro", lambda: self._os_task(
                                                                 "rollback", qubeos.rollback,
                                                                 "Fatto: riavvia per usare la versione precedente"),
                                                             icon="refresh")))
        info = qubeos.boot_info()
        others = info.get("systems") or []
        desc = ("Altri sistemi trovati: " + ", ".join(o.get("name", "?") for o in others)) if others else \
            "Nessun altro sistema trovato sul PC"
        out.append(Row("choice", "Menu d'avvio", desc, get=lambda: self.ctl.settings.boot_menu,
                       set=lambda v: self.ctl.update_settings(boot_menu=v), options=list(qubeos.BOOT_MODES),
                       icon="cube"))
        return out

    def _os_task(self, key: str, fn, ok_msg: str):
        if self._os_busy:
            return
        import workers
        self._os_busy = key
        sounds.play("enter")
        self.refresh()

        def done(res):
            self._os_busy = ""
            ok, msg = res
            win = self.window()
            if hasattr(win, "toast"):
                win.toast(ok_msg if ok else f"Non riuscito: {msg}")
            self.refresh()
        workers.run(fn, done, lambda e: done((False, str(e)[:120])))

    def _page_os_drivers(self) -> Page:
        import qubeos
        import workers

        def rows():
            hw = self._os_hw
            if hw is None:
                workers.run(qubeos.detect, self._os_hw_found, lambda e: None)
                return [Row("info", "Cerco l'hardware…", icon="search")]
            want, cur = qubeos.recommended(hw), qubeos.current_variant()
            out = [Row("info", line, icon="check") for line in qubeos.describe(hw)]
            out.append(Row("header", "Driver della scheda video"))
            out.append(Row("info", "In uso", qubeos.VARIANTS.get(cur, "sconosciuta (non è Qube OS?)"), icon="monitor"))
            if cur and want != cur:
                out.append(Row("action", "Passa ai driver consigliati", qubeos.VARIANTS[want] +
                               " · si scaricano adesso, valgono dal riavvio", icon="refresh",
                               value="Attendi…" if self._os_busy == "switch" else "Installa",
                               run=lambda: self._os_task("switch", lambda: qubeos.switch(want),
                                                         "Driver pronti: riavvia per usarli")))
            elif cur:
                out.append(Row("info", "Sono già i driver giusti", icon="check"))
            for key, desc in qubeos.VARIANTS.items():
                if key not in (cur, want):
                    out.append(Row("action", desc, "Solo se sai cosa stai facendo", icon="gear",
                                   run=lambda k=key: self._os_task("switch", lambda: qubeos.switch(k),
                                                                   "Driver pronti: riavvia per usarli")))
            return out
        return Page("os_drivers", "Driver e hardware", "Qube OS sceglie i driver in base all'hardware", rows,
                    icon="gear")

    def _os_hw_found(self, hw):
        self._os_hw = hw
        self.refresh()

    def _ask_factory_reset(self):
        self._ask("Ripristinare le impostazioni di fabbrica?",
                  "Qube cancella tutti i suoi dati: impostazioni, giochi della libreria, immagini, musica e temi scaricati. Poi si riavvia come appena installato e ripropone la prima configurazione.",
                  "Ripristina", self.ctl.factory_reset, danger=True, icon="refresh")

    def _page_about(self) -> Page:
        def rows():
            import log
            from PySide6.QtWidgets import QApplication
            from library import data_dir
            in_qview = hasattr(self.window(), "dash")
            return [
                Row("action", "Torna al desktop", "Chiude qView e apre la finestra desktop di Qube", icon="monitor",
                    run=self._to_desktop),
                Row("action", "Chiudi Qube", "Termina completamente Qube", icon="power", danger=True,
                    run=self._ask_quit),
            ][0 if in_qview else 1:] + [
                Row("header", "Informazioni"),
                Row("action", "Apri il registro", "qube.log · registro diagnostico per la risoluzione dei problemi", icon="info",
                    run=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(log.LOG_FILE)))),
                Row("action", "Cartella dei dati", str(data_dir()), icon="folder",
                    run=lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))),
                Row("action", "Componenti", "Librerie e programmi che servono alle varie funzioni", icon="check",
                    value=self._deps_value(), run=lambda: self.push(self._page_components())),
                Row("info", "Versione", value=f"Qube {QApplication.instance().property('qube_release') or QApplication.applicationVersion()}", icon="cube"),
                Row("header", "Ripristino"),
                Row("action", "Ripristina le impostazioni di fabbrica",
                    "Qube torna come appena installato: si cancellano impostazioni, libreria, immagini, musica e temi",
                    icon="refresh", danger=True, run=self._ask_factory_reset),
            ]
        t, d, i = SECTION_INFO["about"]
        return Page("about", t, d, rows, icon=i)

    def _deps_value(self) -> str:
        import deps
        found = self.ctl.deps
        if found is None:
            return "Controllo…"
        bad = deps.missing(found)
        return "Tutto presente" if not bad else f"{len(bad)} {'mancante' if len(bad) == 1 else 'mancanti'}"

    def _page_components(self) -> Page:
        import deps

        def rows():
            found = self.ctl.deps
            if found is None:
                return [Row("info", "Controllo in corso…", icon="refresh")]
            out = []
            libs = [d for d in found if not d.external]
            if libs:
                out.append(Row("header", "Librerie Python"))
                for d in libs:
                    out.append(Row("info", d.name, d.feature, icon="check" if d.ok else "info",
                                   value=(d.detail or "Presente") if d.ok else "Manca" if "non" in d.detail else d.detail))
            elif deps.frozen():
                out.append(Row("info", "Librerie Python incluse nell'eseguibile", icon="check"))
            out.append(Row("header", "Programmi e driver"))
            for d in (d for d in found if d.external):
                out.append(Row("info", d.name, f"{d.feature}  ·  {d.detail}", icon="check" if d.ok else "info",
                               value="Presente" if d.ok else "Assente"))
            bad = deps.missing(found)
            out.append(Row("header", "Azioni"))
            if bad and not deps.frozen():
                pkgs = " ".join(d.pip for d in bad if d.pip)
                out.append(Row("action", "Installa le librerie mancanti", f"python -m pip install {pkgs}",
                               icon="refresh", value="Installa", run=self._install_deps))
            out.append(Row("action", "Controlla di nuovo", "Rilegge lo stato di librerie e programmi",
                           icon="refresh", run=self._recheck_deps))
            return out
        return Page("components", "Componenti", "Librerie Python, programmi e driver usati da Qube", rows,
                    icon="check")

    def _recheck_deps(self):
        sounds.play("enter")
        self.ctl.deps = None
        self.refresh()
        self.ctl.deps_checked.connect(self._deps_rechecked)
        self.ctl.check_deps()

    def _deps_rechecked(self, _found):
        try:
            self.ctl.deps_checked.disconnect(self._deps_rechecked)
        except (RuntimeError, TypeError):
            pass
        self.refresh()

    def _install_deps(self):
        import deps
        found = self.ctl.deps or []
        sounds.play("enter")
        self.window().toast("Installazione delle librerie con pip…")

        def done(ok):
            def finish():
                self.window().toast("Librerie installate: riavvia Qube per usarle" if ok
                                    else "Installazione non riuscita: dettagli in qube.log")
                self._recheck_deps()
            self.ui_call.emit(finish)
        deps.install(found, done)

    def _to_desktop(self):
        sounds.play("back")
        QTimer.singleShot(0, self.window().close)

    def _ask_quit(self):
        msg = "Qube verrà chiuso."
        s = self.ctl.session
        if s is not None and s.active:
            msg += f" «{s.game.name}» resterà aperto."
        from PySide6.QtWidgets import QApplication
        self._ask("Chiudere Qube?", msg, "Chiudi Qube", self.ctl.quit_app)

    # ------------------------------------------------------------------ disegno
    def paintEvent(self, e):
        p = QPainter(self)
        import skin
        p.drawImage(e.rect(), skin.backdrop(self.width(), self.height()), e.rect())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.side.setVisible(self.width() >= self.px(1500))
        for prompt in (self.text_prompt, self.capture, self.confirm):
            if prompt.isVisible():
                prompt.setGeometry(self.rect())

    def sizeHint(self):
        return QSize(1280, 720)
