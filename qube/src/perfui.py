"""Scheda Prestazioni di qView: FPS medi per gioco, utilizzo dei componenti e collo di bottiglia.

- Riquadri della scheda: il gioco in corso (dal vivo) e un riquadro per ogni gioco misurato.
- Pagina di un gioco (a schermo intero): FPS medi, 1% e 0,1% low, verdetto ("cosa ti frena") con dettagli
  e consigli, grafico nel tempo, utilizzo medio dei componenti, motori della GPU, elenco delle sessioni.
"""
import datetime

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import covers
import perf
import sounds
import theme
import tiles

LIMITER_COLOR = {"gpu": "#ff8a5c", "cpu": "#4fc3f7", "cap": "#66d17a", "mixed": "#b9c0cf", "unknown": "#8b91a3"}


def color(limiter: str) -> QColor:
    return QColor(LIMITER_COLOR.get(limiter, "#8b91a3"))


def fmt_dur(sec: float) -> str:
    sec = int(sec)
    if sec < 3600:
        return f"{max(1, sec // 60)} min"
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min"


def fmt_gb(b) -> str:
    return f"{b / 2**30:.1f} GB" if b else "—"


def _num(v, nd=0) -> str:
    if v is None:
        return "—"
    return f"{v:.{nd}f}".replace(".", ",")


# --------------------------------------------------------------------------- tessere

def _chip(p, r, text, col: QColor, lp, m):
    f = theme.font_px(int(lp * 0.72), QFont.Bold)
    p.setFont(f)
    t = text.upper()
    w = QFontMetrics(f).horizontalAdvance(t) + lp
    rr = QRectF(r.x() + m, r.y() + m, w, lp * 1.5)
    p.setPen(Qt.NoPen)
    p.setBrush(col)
    p.drawRoundedRect(rr, lp * 0.4, lp * 0.4)
    p.setPen(QColor("#10131a"))
    p.drawText(rr, Qt.AlignCenter, t)


def paint_perfgame(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    """Gioco misurato: copertina scurita, FPS medi grandi, colpevole."""
    s = tile.data or {}
    game = tile.game
    if game is not None:
        pm = covers.render_tile(game, int(r.width()), int(r.height()), dpr, wait=False)[0]
        p.drawPixmap(r.topLeft(), pm)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, QColor(0, 0, 0, 150))
    g.setColorAt(1, QColor(0, 0, 0, 220))
    p.fillRect(r, g)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 18))
    m = lp
    lim = s.get("limiter", "unknown")
    _chip(p, r, perf.LIMITER_LABEL.get(lim, lim).split(" (")[0], color(lim), lp, m * 0.8)
    big = theme.font_px(int(lp * 2.8), QFont.Bold)
    small = theme.font_px(int(lp * 0.8), QFont.DemiBold)
    fps = s.get("fps_avg")
    p.setFont(big)
    p.setPen(QColor("#ffffff"))
    bh = QFontMetrics(big).height()
    txt = _num(fps) if fps else "—"
    p.drawText(QRectF(r.x() + m, r.center().y() - bh * 0.62, r.width(), bh), Qt.AlignLeft | Qt.AlignVCenter, txt)
    tw = QFontMetrics(big).horizontalAdvance(txt)
    p.setFont(small)
    p.setPen(QColor(255, 255, 255, 200))
    p.drawText(QRectF(r.x() + m + tw + lp * 0.4, r.center().y() - bh * 0.62, r.width(), bh),
               Qt.AlignLeft | Qt.AlignBottom, "FPS medi" if fps else "solo utilizzo")
    low = s.get("fps_low1")
    if low:
        p.drawText(QRectF(r.x() + m, r.center().y() + bh * 0.38, r.width() - 2 * m, lp * 1.3),
                   Qt.AlignLeft | Qt.AlignVCenter, f"1% low {_num(low)}  ·  {s.get('sessions', 1)} sessioni")
    nf = theme.font_px(int(lp * 0.95), QFont.DemiBold)
    p.setFont(nf)
    p.setPen(QColor("#ffffff"))
    fh = QFontMetrics(nf).height()
    p.drawText(QRectF(r.x() + m * 0.8, r.bottom() - m * 0.7 - fh, r.width() - 1.6 * m, fh),
               Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(nf).elidedText(tile.title, Qt.ElideRight,
                                                                         int(r.width() - 1.6 * m)))


def _bar(p, r: QRectF, frac: float, col: QColor, bg_alpha=40):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, bg_alpha))
    p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
    if frac > 0:
        p.setBrush(col)
        p.drawRoundedRect(QRectF(r.x(), r.y(), max(r.height(), r.width() * min(1.0, frac)), r.height()),
                          r.height() / 2, r.height() / 2)


def _sparkline(p, r: QRectF, values: list, col: QColor):
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return
    top = max(vals) * 1.15 or 1
    path = QPainterPath()
    for i, v in enumerate(values[-len(vals):]):
        x = r.x() + r.width() * i / (len(vals) - 1)
        y = r.bottom() - r.height() * (v or 0) / top
        path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
    p.setPen(QPen(col, max(1.5, r.height() / 30), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)


def paint_perflive(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    """Gioco in corso: FPS dal vivo, tempi di CPU/GPU, colpevole di adesso, andamento dell'ultimo minuto."""
    rec = tile.data
    game = tile.game
    if game is not None:
        bg = covers.render_feature(game, int(r.width()), int(r.height()), dpr, wait=False) or \
            covers.render_tile(game, int(r.width()), int(r.height()), dpr, wait=False)[0]
        p.drawPixmap(r.topLeft(), bg)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    a = QColor(theme.ACCENT)
    a.setAlpha(200)
    g.setColorAt(0, QColor(0, 0, 0, 215))
    g.setColorAt(1, a)
    p.fillRect(r, g)
    m = lp * 1.2
    live = rec.live if rec is not None else {}
    lim = live.get("limiter", "unknown")
    _chip(p, r, "In corso", QColor(theme.ACCENT_HOVER), lp, m)
    big = theme.font_px(int(lp * 5.2), QFont.Bold)
    p.setFont(big)
    p.setPen(QColor("#ffffff"))
    fps = live.get("fps")
    bh = QFontMetrics(big).height()
    y0 = r.y() + m + lp * 2.2
    txt = _num(fps) if fps else "—"
    p.drawText(QRectF(r.x() + m, y0, r.width(), bh), Qt.AlignLeft | Qt.AlignVCenter, txt)
    tw = QFontMetrics(big).horizontalAdvance(txt)
    sf = theme.font_px(int(lp * 1.1), QFont.DemiBold)
    p.setFont(sf)
    p.drawText(QRectF(r.x() + m + tw + lp * 0.6, y0, r.width(), bh * 0.85), Qt.AlignLeft | Qt.AlignBottom,
               "FPS" if fps else ("FPS non disponibili (manca PresentMon)" if rec and not rec.presentmon else "FPS"))
    y = y0 + bh + lp * 0.6
    lf = theme.font_px(int(lp * 0.9), QFont.DemiBold)
    bw = r.width() * 0.55
    rows = []
    ft = live.get("frametime")
    if ft and live.get("cpu_busy") is not None:
        rows.append(("CPU sul fotogramma", live["cpu_busy"] / ft, f"{_num(live['cpu_busy'], 1)} ms"))
    else:
        rows.append(("CPU (core più carico)", (live.get("cpu_max_core") or 0) / 100, f"{_num(live.get('cpu_max_core'))}%"))
    if ft and live.get("gpu_busy") is not None:
        rows.append(("GPU sul fotogramma", live["gpu_busy"] / ft, f"{_num(live['gpu_busy'], 1)} ms"))
    else:
        rows.append(("GPU", (live.get("gpu_game") or live.get("gpu") or 0) / 100,
                     f"{_num(live.get('gpu_game') or live.get('gpu'))}%"))
    for label, frac, val in rows:
        p.setFont(lf)
        p.setPen(QColor(255, 255, 255, 220))
        p.drawText(QRectF(r.x() + m, y, bw, lp * 1.3), Qt.AlignLeft | Qt.AlignVCenter, label)
        p.drawText(QRectF(r.x() + m, y, bw, lp * 1.3), Qt.AlignRight | Qt.AlignVCenter, val)
        _bar(p, QRectF(r.x() + m, y + lp * 1.45, bw, lp * 0.45), frac,
             color("gpu" if "GPU" in label else "cpu"))
        y += lp * 2.4
    p.setFont(theme.font_px(int(lp * 1.0), QFont.Bold))
    p.setPen(color(lim))
    p.drawText(QRectF(r.x() + m, y, r.width() - 2 * m, lp * 1.5), Qt.AlignLeft | Qt.AlignVCenter,
               "Adesso limita: " + perf.LIMITER_LABEL.get(lim, lim))
    secs = rec.seconds[-90:] if rec is not None else []
    _sparkline(p, QRectF(r.x() + m, r.bottom() - m - lp * 3.5, r.width() - 2 * m, lp * 3),
               [x.get("fps") for x in secs], QColor("#ffffff"))
    nf = theme.font_px(int(lp * 1.1), QFont.Bold)
    p.setFont(nf)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(r.x() + m, r.y() + m, r.width() - 2 * m, lp * 1.5), Qt.AlignRight | Qt.AlignVCenter,
               QFontMetrics(nf).elidedText(tile.title, Qt.ElideRight, int(r.width() * 0.6)))


tiles.PAINTERS["perfgame"] = paint_perfgame
tiles.PAINTERS["perflive"] = paint_perflive


def build_tiles(ctl, open_settings) -> "callable":
    """Builder delle tessere della scheda Prestazioni."""
    store = ctl.store
    rec = ctl.recorder if ctl.recorder is not None and not ctl.recorder._stop.is_set() else None
    items = []
    for gid in perf.all_games():
        g = store.find(gid)
        agg = perf.game_summary(gid)
        if g is not None and agg is not None:
            items.append((g, agg))
    items.sort(key=lambda x: -(x[1]["last"].get("start") or 0))
    import presentmon
    pm_missing = presentmon.find_exe() is None

    def build(rows: int) -> list:
        out = []
        if rec is not None:
            out.append(tiles.Tile("live", "perflive", rec.game, title=rec.game.name, data=rec))
        for g, agg in items:
            out.append(tiles.Tile(f"perf-{g.id}", "perfgame", g, title=g.name, data=agg))
        if not items and rec is None:
            out.append(tiles.Tile("empty", "action", title="Ancora nessuna misurazione",
                                  subtitle="Avvia un gioco da Qube: le prestazioni si registrano da sole",
                                  icon="bolt", action=lambda: None))
        if pm_missing:
            out.append(tiles.Tile("pm", "action", title="FPS non misurati",
                                  subtitle="Serve PresentMon: Impostazioni › Prestazioni", icon="info",
                                  action=lambda: open_settings("performance")))
        if out and out[0].kind == "perflive":
            return tiles.home_layout(rows, out[0], [], out[1:])
        tiles.flow(out, rows, set())
        return out
    return build


# --------------------------------------------------------------------------- pagina del gioco

class PerfPage(QWidget):
    """Prestazioni di un gioco, a schermo intero. Su/giù scelgono la sessione, B torna indietro."""
    back = Signal()

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.k = k
        self.game = None
        self.entries: list[tuple[str, dict]] = []     # (etichetta, dati) — 0 = riepilogo
        self.sel = 0
        self._bg = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._live_timer = QTimer(self, interval=1000, timeout=self._live_tick)
        self._bg_wait = False
        covers.events().changed.connect(self._bg_arrived)

    def _bg_arrived(self):
        if self._bg_wait and self.game is not None:
            self._make_bg()
            self.update()

    def px(self, n: float) -> float:
        return n * self.k

    def show_game(self, game):
        self.game = game
        self.sel = 0
        self.reload()
        self._make_bg()
        self._live_timer.start()

    def _live_rec(self):
        rec = self.ctl.recorder
        if rec is not None and self.game is not None and rec.game.id == self.game.id and not rec._stop.is_set():
            return rec
        return None

    def reload(self):
        if self.game is None:
            return
        d = perf.load(self.game.id)
        sessions = list(reversed(d.get("sessions") or []))
        entries = []
        rec = self._live_rec()
        if rec is not None:
            part = rec.partial()
            if part is not None:
                entries.append(("In corso", part))
        agg = perf.game_summary(self.game.id)
        if agg is not None and len(sessions) > 1:
            merged = dict(sessions[0])
            merged.update({k: v for k, v in agg.items() if v is not None and k not in ("last",)})
            merged["timeline"] = sessions[0].get("timeline", [])
            merged.update(perf.analyze(merged))
            entries.append((f"Media di {len(sessions)} sessioni", merged))
        for s in sessions:
            when = datetime.datetime.fromtimestamp(s.get("start", 0)).strftime("%d/%m %H:%M")
            entries.append((when, s))
        self.entries = entries
        self.sel = min(self.sel, max(0, len(entries) - 1))
        self.update()

    def _live_tick(self):
        if not self.isVisible():
            self._live_timer.stop()
            return
        if self._live_rec() is not None or (self.entries and self.entries[0][0] == "In corso"):
            self.reload()

    def _make_bg(self):
        w, h = max(1, self.width()), max(1, self.height())
        bg = covers.render_background(self.game, w, h, wait=False) if self.game else None
        self._bg_wait = bg is covers.PENDING           # lo prepara un thread: si ricompone quando arriva
        if self._bg_wait:
            bg = None
        from PySide6.QtGui import QPixmap
        pm = QPixmap(w, h)
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        if bg is not None:
            p.setOpacity(0.35)
            p.drawPixmap(0, 0, bg)
            p.setOpacity(1)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, theme.qcolor(theme.BG, 120))
        g.setColorAt(1, theme.qcolor(theme.BG, 245))
        p.fillRect(pm.rect(), g)
        p.end()
        self._bg = pm

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.game is not None:
            self._make_bg()

    # --- input
    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self._live_timer.stop()
            self.back.emit()
        elif k in (Qt.Key_Up, Qt.Key_Down) and self.entries:
            new = max(0, min(len(self.entries) - 1, self.sel + (-1 if k == Qt.Key_Up else 1)))
            if new != self.sel:
                self.sel = new
                sounds.play("move")
                self.update()
        else:
            super().keyPressEvent(e)

    def wheelEvent(self, e):
        step = -1 if e.angleDelta().y() > 0 else 1
        if self.entries:
            self.sel = max(0, min(len(self.entries) - 1, self.sel + step))
            self.update()

    def mousePressEvent(self, e):
        for i, rr in enumerate(getattr(self, "_entry_rects", [])):
            if rr is not None and rr.contains(e.position()):
                self.sel = i
                sounds.play("move")
                self.update()
                return
        if e.position().y() < self.px(90) and e.position().x() < self.px(400):
            sounds.play("back")
            self.back.emit()

    # --- disegno
    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        if self._bg is not None:
            p.drawPixmap(0, 0, self._bg)
        else:
            p.fillRect(self.rect(), QColor(theme.BG))
        if self.game is None:
            return
        px = self.px
        W, H = self.width(), self.height()
        m = px(80)
        # intestazione
        p.setFont(theme.font_px(int(px(16)), QFont.DemiBold))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(m, px(30), W, px(24)), Qt.AlignLeft | Qt.AlignVCenter, "‹  Prestazioni")
        p.setFont(theme.font_px(int(px(40)), QFont.Bold))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(m, px(56), W - 2 * m, px(52)), Qt.AlignLeft | Qt.AlignVCenter, self.game.name)
        if not self.entries:
            p.setFont(theme.font_px(int(px(20))))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(m, px(130), W - 2 * m, px(60)), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap,
                       "Ancora nessuna misurazione per questo gioco: avvialo da Qube e gioca almeno qualche minuto.")
            return
        label, s = self.entries[self.sel]
        sub = "  ·  ".join(x for x in (label, s.get("gpu_name", ""),
                                       f"{fmt_dur(s.get('duration') or s.get('seconds') or 0)} misurati",
                                       "" if s.get("presentmon") else "senza PresentMon: solo utilizzo") if x)
        p.setFont(theme.font_px(int(px(17))))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(m, px(108), W - 2 * m, px(26)), Qt.AlignLeft | Qt.AlignVCenter, sub)

        top = px(150)
        left_w = px(540)
        gap = px(28)
        bottom = H - px(40)
        # --- colonna sinistra: FPS e verdetto
        y = self._card_fps(p, QRectF(m, top, left_w, px(190)), s)
        self._card_verdict(p, QRectF(m, y + gap, left_w, bottom - y - gap), s)
        # --- colonna destra: grafico, componenti, sessioni
        rx = m + left_w + gap
        rw = W - m - rx
        chart_h = (bottom - top) * 0.42
        self._card_chart(p, QRectF(rx, top, rw, chart_h), s)
        y2 = top + chart_h + gap
        half = (rw - gap) / 2
        self._card_components(p, QRectF(rx, y2, half, bottom - y2), s)
        self._card_sessions(p, QRectF(rx + half + gap, y2, half, bottom - y2))

    def _card(self, p, r: QRectF, title: str = ""):
        p.setPen(QPen(theme.qcolor(theme.TEXT, 22), 1))
        p.setBrush(theme.qcolor(theme.SURFACE_2, 215))
        p.drawRoundedRect(r, self.px(16), self.px(16))
        if title:
            p.setFont(theme.font_px(int(self.px(13)), QFont.Bold))
            p.setPen(QColor(theme.ACCENT_HOVER))
            p.drawText(QRectF(r.x() + self.px(20), r.y() + self.px(14), r.width(), self.px(18)),
                       Qt.AlignLeft | Qt.AlignVCenter, title.upper())
        return r.adjusted(self.px(20), self.px(40) if title else self.px(18), -self.px(20), -self.px(16))

    def _card_fps(self, p, r: QRectF, s: dict) -> float:
        px = self.px
        inner = self._card(p, r, "Fotogrammi al secondo")
        fps = s.get("fps_avg")
        big = theme.font_px(int(px(76)), QFont.Bold)
        p.setFont(big)
        p.setPen(QColor(theme.TEXT))
        txt = _num(fps) if fps else "—"
        bh = QFontMetrics(big).height()
        p.drawText(QRectF(inner.x(), inner.y(), inner.width(), bh), Qt.AlignLeft | Qt.AlignVCenter, txt)
        tw = QFontMetrics(big).horizontalAdvance(txt)
        p.setFont(theme.font_px(int(px(18)), QFont.DemiBold))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(inner.x() + tw + px(12), inner.y(), px(200), bh * 0.85), Qt.AlignLeft | Qt.AlignBottom,
                   "medi" if fps else "FPS non misurati")
        stats = [("1% low", _num(s.get("fps_low1"))), ("0,1% low", _num(s.get("fps_low01"))),
                 ("Fotogramma", (_num(s.get("frametime_avg"), 1) + " ms") if s.get("frametime_avg") else "—")]
        cw = inner.width() / 3
        for i, (k_, v) in enumerate(stats):
            x = inner.x() + i * cw
            p.setFont(theme.font_px(int(px(13)), QFont.DemiBold))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(x, inner.bottom() - px(48), cw, px(18)), Qt.AlignLeft | Qt.AlignVCenter, k_)
            p.setFont(theme.font_px(int(px(24)), QFont.Bold))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(x, inner.bottom() - px(30), cw, px(30)), Qt.AlignLeft | Qt.AlignVCenter, v)
        return r.bottom()

    def _card_verdict(self, p, r: QRectF, s: dict):
        px = self.px
        inner = self._card(p, r, "Cosa ti frena")
        lim = s.get("limiter", "unknown")
        p.setFont(theme.font_px(int(px(28)), QFont.Bold))
        p.setPen(color(lim))
        p.drawText(QRectF(inner.x(), inner.y(), inner.width(), px(36)), Qt.AlignLeft | Qt.AlignVCenter,
                   s.get("label") or perf.LIMITER_LABEL.get(lim, lim))
        # quota di tempo per ogni "colpevole"
        share = s.get("limiter_share") or {}
        y = inner.y() + px(44)
        bar = QRectF(inner.x(), y, inner.width(), px(10))
        x = bar.x()
        order = ["gpu", "cpu", "cap", "mixed", "unknown"]
        path = QPainterPath()
        path.addRoundedRect(bar, px(5), px(5))
        p.save()
        p.setClipPath(path)
        p.fillRect(bar, QColor(255, 255, 255, 30))
        for key in order:
            v = share.get(key, 0)
            if v <= 0:
                continue
            w = bar.width() * v
            p.fillRect(QRectF(x, bar.y(), w, bar.height()), color(key))
            x += w
        p.restore()
        y += px(18)
        legend = [f"{perf.LIMITER_LABEL[k].split(' (')[0]} {round(share[k] * 100)}%" for k in order
                  if share.get(k, 0) >= 0.03]
        p.setFont(theme.font_px(int(px(13))))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(inner.x(), y, inner.width(), px(18)), Qt.AlignLeft | Qt.AlignVCenter,
                   f"Tempo: {'  ·  '.join(legend)}" if legend else "")
        y += px(30)
        f = theme.font_px(int(px(16)))
        fm = QFontMetrics(f)
        for kind, lines in (("·", s.get("details") or []), ("→", s.get("tips") or [])):
            for line in lines:
                p.setFont(f)
                rect = fm.boundingRect(QRectF(0, 0, inner.width() - px(22), 1000).toRect(),
                                       Qt.TextWordWrap, line)
                if y + rect.height() > inner.bottom():
                    return
                p.setPen(QColor(theme.ACCENT_HOVER if kind == "→" else theme.MUTED))
                p.drawText(QRectF(inner.x(), y, px(18), fm.height()), Qt.AlignLeft | Qt.AlignTop, kind)
                p.setPen(QColor(theme.TEXT if kind == "·" else theme.ACCENT_HOVER))
                p.drawText(QRectF(inner.x() + px(22), y, inner.width() - px(22), rect.height()),
                           Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, line)
                y += rect.height() + px(8)

    def _card_chart(self, p, r: QRectF, s: dict):
        px = self.px
        inner = self._card(p, r, "Andamento della sessione")
        tl = s.get("timeline") or []
        if len(tl) < 2:
            p.setFont(theme.font_px(int(px(16))))
            p.setPen(QColor(theme.MUTED))
            p.drawText(inner, Qt.AlignCenter, "Dati insufficienti per il grafico")
            return
        legend_h = px(22)
        plot = QRectF(inner.x() + px(40), inner.y() + legend_h, inner.width() - px(80), inner.height() - legend_h - px(22))
        has_fps = any(pt.get("fps") for pt in tl)
        fps_max = max([pt.get("fps") or 0 for pt in tl] + [1]) * 1.15
        # bande del "colpevole" sotto il grafico
        n = len(tl)
        for i, pt in enumerate(tl):
            c = color(pt.get("limiter", "unknown"))
            c.setAlpha(170)
            p.fillRect(QRectF(plot.x() + plot.width() * i / n, plot.bottom() + px(6), plot.width() / n + 1, px(6)), c)
        p.setPen(QPen(QColor(255, 255, 255, 25), 1))
        for j in range(5):
            yy = plot.y() + plot.height() * j / 4
            p.drawLine(QPointF(plot.x(), yy), QPointF(plot.right(), yy))
        p.setFont(theme.font_px(int(px(11))))
        p.setPen(QColor(theme.MUTED))
        if has_fps:
            for j in range(5):
                v = fps_max * (4 - j) / 4
                p.drawText(QRectF(inner.x(), plot.y() + plot.height() * j / 4 - px(8), px(36), px(16)),
                           Qt.AlignRight | Qt.AlignVCenter, f"{round(v)}")
        for j in range(5):
            p.drawText(QRectF(plot.right() + px(4), plot.y() + plot.height() * j / 4 - px(8), px(36), px(16)),
                       Qt.AlignLeft | Qt.AlignVCenter, f"{(4 - j) * 25}%")

        def line(values, top, col, width):
            pts = [(i, v) for i, v in enumerate(values) if v is not None]
            if len(pts) < 2:
                return
            path = QPainterPath()
            for j, (i, v) in enumerate(pts):
                x = plot.x() + plot.width() * i / (n - 1)
                y = plot.bottom() - plot.height() * min(1.0, v / top)
                path.moveTo(x, y) if j == 0 else path.lineTo(x, y)
            p.setPen(QPen(col, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        busy = any(pt.get("gpu_busy") for pt in tl)
        cpu_vals = [(pt["cpu_busy"] / pt["frametime"] * 100) if busy and pt.get("cpu_busy") and pt.get("frametime")
                    else pt.get("cpu_max_core") for pt in tl]
        gpu_vals = [(pt["gpu_busy"] / pt["frametime"] * 100) if busy and pt.get("gpu_busy") and pt.get("frametime")
                    else (pt.get("gpu_game") or pt.get("gpu")) for pt in tl]
        line(cpu_vals, 100, color("cpu"), max(1.5, px(2)))
        line(gpu_vals, 100, color("gpu"), max(1.5, px(2)))
        if has_fps:
            line([pt.get("fps") for pt in tl], fps_max, QColor("#ffffff"), max(2.0, px(3)))
        # legenda
        items = ([("FPS", QColor("#ffffff"))] if has_fps else []) + [
            ("CPU sul fotogramma" if busy else "CPU (core più carico)", color("cpu")),
            ("GPU sul fotogramma" if busy else "GPU", color("gpu"))]
        x = inner.x() + px(40)
        p.setFont(theme.font_px(int(px(13)), QFont.DemiBold))
        for name, c in items:
            p.setPen(Qt.NoPen)
            p.setBrush(c)
            p.drawRoundedRect(QRectF(x, inner.y() + px(4), px(14), px(6)), px(3), px(3))
            p.setPen(QColor(theme.TEXT))
            w = QFontMetrics(p.font()).horizontalAdvance(name)
            p.drawText(QRectF(x + px(20), inner.y() - px(2), w + 4, px(18)), Qt.AlignLeft | Qt.AlignVCenter, name)
            x += px(20) + w + px(22)
        dur = tl[-1].get("t", 0)
        p.setPen(QColor(theme.MUTED))
        p.setFont(theme.font_px(int(px(11))))
        p.drawText(QRectF(plot.x(), plot.bottom() + px(12), plot.width(), px(14)), Qt.AlignRight | Qt.AlignVCenter,
                   fmt_dur(dur))

    def _card_components(self, p, r: QRectF, s: dict):
        px = self.px
        inner = self._card(p, r, "Utilizzo medio dei componenti")
        rows = []
        ft = s.get("frametime_avg")
        if ft and s.get("cpu_busy_avg") is not None:
            rows.append(("CPU sul fotogramma", s["cpu_busy_avg"] / ft, f"{_num(s['cpu_busy_avg'], 1)} ms", "cpu"))
        rows.append(("CPU (media dei core)", (s.get("cpu_avg") or 0) / 100, f"{_num(s.get('cpu_avg'))}%", "cpu"))
        rows.append(("CPU (core più carico)", (s.get("cpu_max_core_avg") or 0) / 100,
                     f"{_num(s.get('cpu_max_core_avg'))}%", "cpu"))
        if ft and s.get("gpu_busy_avg") is not None:
            rows.append(("GPU sul fotogramma", s["gpu_busy_avg"] / ft, f"{_num(s['gpu_busy_avg'], 1)} ms", "gpu"))
        g = s.get("gpu_game_avg") or s.get("gpu_avg")
        rows.append(("GPU", (g or 0) / 100, f"{_num(g)}%", "gpu"))
        nv = s.get("nvml_avg") or {}
        if nv.get("sm") is not None:
            rows.append(("· unità di calcolo", nv["sm"] / 100, f"{_num(nv['sm'])}%", "gpu"))
        if nv.get("mem_ctrl") is not None:
            rows.append(("· controller memoria", nv["mem_ctrl"] / 100, f"{_num(nv['mem_ctrl'])}%", "gpu"))
        for eng, v in sorted((s.get("engines_avg") or {}).items(), key=lambda x: -x[1])[:3]:
            from perfcounters import engine_label
            rows.append((f"· {engine_label(eng)}", v / 100, f"{_num(v)}%", "gpu"))
        vu, vt = s.get("vram_used_avg"), s.get("vram_total")
        if vu and vt:
            rows.append(("Memoria video", vu / vt, f"{fmt_gb(vu)} / {fmt_gb(vt)}", "mixed"))
        if s.get("ram_avg") is not None:
            rows.append(("RAM", s["ram_avg"] / 100, f"{_num(s['ram_avg'])}%", "mixed"))
        if nv.get("temp") is not None:
            rows.append(("Temperatura GPU", nv["temp"] / 95, f"{_num(nv['temp'])} °C", "cap"))
        if nv.get("clock_gpu") and nv.get("clock_gpu_max"):
            rows.append(("Frequenza GPU", nv["clock_gpu"] / nv["clock_gpu_max"],
                         f"{_num(nv['clock_gpu'])} / {_num(nv['clock_gpu_max'])} MHz", "cap"))
        if nv.get("power") and nv.get("power_limit"):
            rows.append(("Consumo GPU", nv["power"] / nv["power_limit"],
                         f"{_num(nv['power'])} / {_num(nv['power_limit'])} W", "cap"))
        rh = px(36)
        y = inner.y()
        f = theme.font_px(int(px(14)), QFont.DemiBold)
        for label, frac, val, kind in rows:
            if y + rh > inner.bottom() + px(4):
                break
            p.setFont(f)
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(inner.x(), y, inner.width(), px(18)), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(inner.x(), y, inner.width(), px(18)), Qt.AlignRight | Qt.AlignVCenter, val)
            c = color(kind)
            if frac >= 0.9:
                c = QColor("#ff6b6b")
            _bar(p, QRectF(inner.x(), y + px(21), inner.width(), px(7)), max(0.0, frac), c)
            y += rh

    def _card_sessions(self, p, r: QRectF):
        px = self.px
        inner = self._card(p, r, "Sessioni  ·  su/giù per sceglierle")
        rh = px(40)
        self._entry_rects = []
        first = max(0, min(self.sel - int(inner.height() // rh) + 1, len(self.entries)))
        y = inner.y()
        for i in range(first, len(self.entries)):
            if y + rh > inner.bottom() + px(4):
                break
            label, s = self.entries[i]
            rr = QRectF(inner.x() - px(8), y, inner.width() + px(16), rh - px(4))
            self._entry_rects.append(rr)
            sel = i == self.sel
            if sel:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(theme.ACCENT))
                p.drawRoundedRect(rr, px(8), px(8))
            lim = s.get("limiter", "unknown")
            p.setPen(Qt.NoPen)
            p.setBrush(color(lim))
            p.drawEllipse(QPointF(rr.x() + px(16), rr.center().y()), px(5), px(5))
            p.setFont(theme.font_px(int(px(15)), QFont.DemiBold))
            p.setPen(QColor(theme.ACCENT_TEXT if sel else theme.TEXT))
            p.drawText(QRectF(rr.x() + px(30), rr.y(), rr.width() * 0.5, rr.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       label)
            p.setPen(QColor(theme.ACCENT_TEXT if sel else theme.MUTED))
            right = "  ·  ".join(x for x in (f"{_num(s.get('fps_avg'))} FPS" if s.get("fps_avg") else "",
                                             fmt_dur(s.get("duration") or s.get("seconds") or 0)) if x)
            p.drawText(QRectF(rr.x(), rr.y(), rr.width() - px(12), rr.height()), Qt.AlignRight | Qt.AlignVCenter,
                       right)
            y += rh
        self._entry_rects = [None] * first + self._entry_rects
