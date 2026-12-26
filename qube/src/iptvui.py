"""Pagina IPTV di qView: i canali della lista M3U come tessere col logo. A guarda (VLC dentro qView, su/giù
cambiano canale), Y cambia gruppo, X rilegge la lista, B torna alla TV."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

import iptv
import sounds
import theme
import tiles
from tiles import Tile, TileBoard

_LOGOS: dict = {}


def paint_channel(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    ch = tile.data
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, QColor(255, 255, 255, 34 if hovered else 22))
    g.setColorAt(1, QColor(255, 255, 255, 10))
    p.fillRect(r, g)
    path = _LOGOS.get(ch.logo, "")
    pm = QPixmap(path) if path else QPixmap()
    name_h = lp * 2.2
    box = QRectF(r.x() + lp, r.y() + lp * 0.8, r.width() - 2 * lp, r.height() - name_h - lp * 1.2)
    if not pm.isNull():
        s = min(box.width() / pm.width(), box.height() / pm.height())
        w, h = pm.width() * s, pm.height() * s
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(QRectF(box.center().x() - w / 2, box.center().y() - h / 2, w, h), pm, QRectF(pm.rect()))
    else:
        p.setPen(QColor(255, 255, 255, 220))
        p.setFont(theme.font_px(int(lp * 2.0), QFont.Black))
        p.drawText(box, Qt.AlignCenter, "".join(w[:1] for w in ch.name.split()[:2]).upper() or "TV")
    f = theme.font_px(int(lp * 0.95), QFont.Bold)
    p.setFont(f)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(r.x() + lp * 0.8, r.bottom() - name_h, r.width() - lp * 1.6, name_h - lp * 0.3),
               Qt.AlignCenter, QFontMetrics(f).elidedText(ch.name, Qt.ElideRight, int(r.width() - lp * 1.6)))


tiles.PAINTERS["channel"] = paint_channel


class IptvPage(QWidget):
    back = Signal()
    play = Signal(object, list)            # canale, elenco per cambiare canale

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.k = k
        px = lambda n: int(n * k)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, px(34), 0, px(20))
        root.setSpacing(px(4))
        self.title = QLabel("IPTV")
        self.title.setFont(theme.font_px(px(40), QFont.Bold))
        self.title.setContentsMargins(px(80), 0, px(80), 0)
        root.addWidget(self.title)
        self.sub = QLabel()
        self.sub.setFont(theme.font_px(px(17)))
        self.sub.setStyleSheet(f"color: {theme.MUTED};")
        self.sub.setContentsMargins(px(80), 0, px(80), px(10))
        root.addWidget(self.sub)
        self.board = TileBoard(aspect=16 / 10, min_unit_h=px(170), max_unit_h=px(260), max_rows=3, pad=px(80),
                               gap=px(18), top_pad=px(12), label_px=px(17), grow=px(6))
        self.board.empty_text = "Lettura della lista…"
        self.board.activated.connect(self._activated)
        self.board.installEventFilter(self)
        root.addWidget(self.board, 1)
        self.channels: list = []
        self.error = ""
        self.group = -1                     # -1 = tutti
        self._loading = False

    def refresh(self, force: bool = False):
        import workers
        src = self.ctl.settings.iptv_source
        if not src:
            self.channels, self.error = [], "Nessuna lista: aggiungila in Impostazioni › TV"
            self._rebuild()
            return
        self._loading = True
        self._rebuild()
        workers.run(lambda: iptv.load(src, force), done=self._loaded)

    def _loaded(self, res):
        self._loading = False
        self.channels, self.error = res
        self._rebuild()
        import workers
        logos = [c.logo for c in self.channels if c.logo and c.logo not in _LOGOS][:400]
        if logos:
            def fetch():
                for u in logos:
                    _LOGOS[u] = iptv.fetch_logo(u)
            workers.run(fetch, done=lambda _r: self.board.update())

    def visible_channels(self) -> list:
        gs = iptv.groups(self.channels)
        if 0 <= self.group < len(gs):
            return [c for c in self.channels if c.group == gs[self.group]]
        return list(self.channels)

    def _rebuild(self):
        gs = iptv.groups(self.channels)
        chans = self.visible_channels()
        group = gs[self.group] if 0 <= self.group < len(gs) else "Tutti i canali"
        if self._loading and not self.channels:
            self.sub.setText("Lettura della lista…")
        else:
            parts = [group, f"{len(chans)} canali"]
            if gs:
                parts.append("Y gruppo")
            if self.error:
                parts.append(self.error)
            self.sub.setText("  ·  ".join(parts))
        self.board.empty_text = self.error or "Nessun canale"

        def build(rows: int) -> list:
            out = [Tile(f"ch-{i}-{c.url[-40:]}", "channel", title=c.name, data=c) for i, c in enumerate(chans)]
            for i, t in enumerate(out):
                t.col, t.row = divmod(i, max(1, rows))
            return out
        self.board.set_builder(build)

    def showEvent(self, e):
        super().showEvent(e)
        if not self.channels:
            self.refresh()

    def _activated(self, tile):
        if tile.kind == "channel":
            sounds.play("enter")
            self.play.emit(tile.data, self.visible_channels())

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.KeyPress:
            k = e.key()
            if k in (Qt.Key_Escape, Qt.Key_Backspace):
                sounds.play("back")
                self.back.emit()
                return True
            if k == Qt.Key_Y:
                gs = iptv.groups(self.channels)
                if gs:
                    sounds.play("tab")
                    self.group = self.group + 1 if self.group + 1 < len(gs) else -1
                    self._rebuild()
                return True
            if k in (Qt.Key_X, Qt.Key_F5, Qt.Key_MediaTogglePlayPause):
                sounds.play("enter")
                self.refresh(force=True)
                return True
        return False

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        g = QLinearGradient(0, 0, w, h)
        g.setColorAt(0.0, QColor(18, 24, 40))
        g.setColorAt(1.0, QColor(theme.BG))
        p.fillRect(self.rect(), g)
