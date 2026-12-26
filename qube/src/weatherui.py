"""App Meteo di qView: riquadro nella Home e pagina a schermo intero.

Il riquadro mostra il tempo di adesso (icona, temperatura, città, minima e massima di oggi) su uno sfondo
che cambia col tempo e con l'ora (cielo sereno, nuvole, pioggia, notte). A apre la pagina: adesso
(percepita, umidità, vento), le prossime 24 ore e i prossimi 7 giorni. B torna alla Home, X aggiorna.
I dati arrivano da Open-Meteo (weather.py); la città si sceglie in Impostazioni › Meteo.
"""
import time

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QWidget

import sounds
import theme
import tiles
import weather


def sky(data: dict) -> tuple[QColor, QColor]:
    """Colori dello sfondo secondo il tempo e l'ora."""
    icon = data.get("icon", "cloud")
    day = data.get("day", True)
    if not day:
        return QColor("#15223f"), QColor("#070b16")
    return {
        "clear": (QColor("#3e8fe0"), QColor("#1b4f9a")),
        "partly": (QColor("#4f86c6"), QColor("#2a4f80")),
        "cloud": (QColor("#6c7a90"), QColor("#36404f")),
        "fog": (QColor("#8a93a0"), QColor("#4a515c")),
        "drizzle": (QColor("#53677f"), QColor("#2a3646")),
        "rain": (QColor("#45596f"), QColor("#1f2a38")),
        "snow": (QColor("#9fb2c8"), QColor("#5d6f86")),
        "storm": (QColor("#3b3f55"), QColor("#16182a")),
    }.get(icon, (QColor("#4f86c6"), QColor("#2a4f80")))


def _deg(v, unit="°") -> str:
    return f"{v}{unit}" if v is not None else "—"


def paint_weather(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    w = tile.data
    data = w.data if w is not None else {}
    top, bottom = sky(data) if data else (QColor(theme.SURFACE_2), QColor(theme.SURFACE))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, top)
    g.setColorAt(1, bottom)
    p.fillRect(r, g)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 18))
    m = lp * 0.9
    if not data:
        p.setPen(QColor(255, 255, 255, 200))
        p.setFont(theme.font_px(int(lp * 1.0), QFont.Bold))
        p.drawText(r.adjusted(m, m, -m, -m), Qt.AlignLeft | Qt.AlignBottom,
                   "Meteo\n" + ("Non disponibile" if w is not None and w.error else "Caricamento…"))
        return
    # icona grande in alto a destra, temperatura in alto a sinistra
    s = min(r.height() * 0.55, r.width() * 0.42)
    weather.paint_icon(p, QRectF(r.right() - s - m * 0.6, r.top() + m * 0.5, s, s), data.get("icon", "cloud"),
                       data.get("day", True))
    p.setPen(QColor("#ffffff"))
    f = theme.font_px(int(lp * 3.0), QFont.Bold)
    p.setFont(f)
    p.drawText(QRectF(r.left() + m, r.top() + m * 0.6, r.width(), QFontMetrics(f).height()),
               Qt.AlignLeft | Qt.AlignTop, f"{data.get('temp', '—')}°")
    # città, descrizione, min/max di oggi
    today = (data.get("days") or [{}])[0]
    sub = f"{data.get('label', '')}  ·  {today.get('min', '—')}° / {today.get('max', '—')}°"
    nf, sf = theme.font_px(int(lp * 1.0), QFont.Bold), theme.font_px(int(lp * 0.72))
    p.setFont(nf)
    nh = QFontMetrics(nf).height()
    p.drawText(QRectF(r.left() + m, r.bottom() - m - nh - lp * 0.95, r.width() - 2 * m, nh),
               Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(nf).elidedText(data.get("city", "") or "Meteo",
                                                                          Qt.ElideRight, int(r.width() - 2 * m)))
    p.setFont(sf)
    p.setPen(QColor(255, 255, 255, 200))
    p.drawText(QRectF(r.left() + m, r.bottom() - m - lp * 0.95, r.width() - 2 * m, lp * 0.95),
               Qt.AlignLeft | Qt.AlignVCenter, QFontMetrics(sf).elidedText(sub, Qt.ElideRight, int(r.width() - 2 * m)))


tiles.PAINTERS["weather"] = paint_weather


class WeatherPage(QWidget):
    """Meteo a schermo intero: adesso, prossime 24 ore, 7 giorni. B indietro, X aggiorna,
    sinistra/destra scorrono le ore."""
    back = Signal()

    def __init__(self, ctl, k: float, parent=None):
        super().__init__(parent)
        self.ctl = ctl
        self.k = k
        self.hour0 = 0                       # prima ora mostrata
        self.setFocusPolicy(Qt.StrongFocus)
        ctl.weather.updated.connect(self._updated)
        self._clock = QTimer(self, interval=30_000, timeout=self.update)
        self._clock.start()

    def px(self, n: float) -> float:
        return n * self.k

    def _updated(self, _data):
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self.back.emit()
        elif k in (Qt.Key_X, Qt.Key_MediaTogglePlayPause, Qt.Key_F5):
            sounds.play("enter")
            self.ctl.weather.refresh()
        elif k in (Qt.Key_Left, Qt.Key_Right):
            hours = len(self.ctl.weather.data.get("hours") or [])
            new = max(0, min(max(0, hours - 8), self.hour0 + (-4 if k == Qt.Key_Left else 4)))
            if new != self.hour0:
                self.hour0 = new
                sounds.play("move")
                self.update()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        data = self.ctl.weather.data
        top, bottom = sky(data) if data else (QColor(theme.SURFACE_2), QColor(theme.BG))
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, top)
        g.setColorAt(1, bottom.darker(130))
        p.fillRect(self.rect(), g)
        px = self.px
        m = px(80)
        p.setPen(QColor("#ffffff"))
        if not data:
            p.setFont(theme.font_px(int(px(26)), QFont.Bold))
            msg = ("Meteo non disponibile: " + self.ctl.weather.error) if self.ctl.weather.error else "Caricamento del meteo…"
            p.drawText(self.rect(), Qt.AlignCenter, msg + "\n\nB per tornare indietro")
            return
        unit = self.ctl.weather.unit if isinstance(self.ctl.weather.unit, str) else self.ctl.weather.unit()
        # --- adesso
        p.setFont(theme.font_px(int(px(30)), QFont.Bold))
        p.drawText(QRectF(m, px(40), w - 2 * m, px(44)), Qt.AlignLeft | Qt.AlignVCenter, data.get("city", "Meteo"))
        p.setFont(theme.font_px(int(px(17))))
        p.setPen(QColor(255, 255, 255, 190))
        upd = time.strftime("%H:%M", time.localtime(data.get("time", time.time())))
        p.drawText(QRectF(m, px(82), w - 2 * m, px(26)), Qt.AlignLeft | Qt.AlignVCenter,
                   f"Aggiornato alle {upd}" + ("  ·  dati non aggiornati" if data.get("stale") else ""))
        s = px(170)
        weather.paint_icon(p, QRectF(m - px(10), px(120), s, s), data.get("icon", "cloud"), data.get("day", True))
        p.setPen(QColor("#ffffff"))
        f = theme.font_px(int(px(110)), QFont.Bold)
        p.setFont(f)
        p.drawText(QRectF(m + s + px(20), px(110), px(400), px(150)), Qt.AlignLeft | Qt.AlignVCenter,
                   f"{data.get('temp', '—')}°")
        p.setFont(theme.font_px(int(px(26)), QFont.DemiBold))
        p.drawText(QRectF(m + s + px(24), px(250), px(600), px(36)), Qt.AlignLeft | Qt.AlignVCenter,
                   data.get("label", ""))
        # dettagli a destra
        today = (data.get("days") or [{}])[0]
        details = [("Percepita", _deg(data.get("feels"))),
                   ("Minima / massima", f"{today.get('min', '—')}° / {today.get('max', '—')}°"),
                   ("Umidità", f"{data['humidity']}%" if data.get("humidity") is not None else "—"),
                   ("Vento", f"{round(data['wind'])} km/h" if data.get("wind") is not None else "—"),
                   ("Pioggia oggi", f"{today['rain']}%" if today.get("rain") is not None else "—"),
                   ("Alba · tramonto", f"{today.get('sunrise') or '—'} · {today.get('sunset') or '—'}")]
        dx, dy = w - m - px(560), px(130)
        for i, (label, value) in enumerate(details):
            cx = dx + (i % 2) * px(290)
            cy = dy + (i // 2) * px(62)
            p.setPen(QColor(255, 255, 255, 170))
            p.setFont(theme.font_px(int(px(15))))
            p.drawText(QRectF(cx, cy, px(280), px(22)), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setPen(QColor("#ffffff"))
            p.setFont(theme.font_px(int(px(24)), QFont.Bold))
            p.drawText(QRectF(cx, cy + px(22), px(280), px(32)), Qt.AlignLeft | Qt.AlignVCenter, value)
        # --- prossime ore (8 alla volta, sinistra/destra per scorrere)
        hours = data.get("hours") or []
        y = px(330)
        self._section(p, m, y, "Prossime ore" + ("   ◀ ▶" if len(hours) > 8 else ""))
        card = QRectF(m, y + px(36), w - 2 * m, px(170))
        self._card(p, card)
        shown = hours[self.hour0:self.hour0 + 8]
        cw = card.width() / 8
        for i, hr in enumerate(shown):
            cx = card.left() + cw * i
            p.setPen(QColor(255, 255, 255, 190))
            p.setFont(theme.font_px(int(px(17)), QFont.DemiBold))
            p.drawText(QRectF(cx, card.top() + px(12), cw, px(26)), Qt.AlignCenter,
                       "Adesso" if self.hour0 == 0 and i == 0 else hr["hour"])
            weather.paint_icon(p, QRectF(cx + cw / 2 - px(26), card.top() + px(42), px(52), px(52)), hr["icon"],
                               hr.get("day", True))
            p.setPen(QColor("#ffffff"))
            p.setFont(theme.font_px(int(px(24)), QFont.Bold))
            p.drawText(QRectF(cx, card.top() + px(98), cw, px(32)), Qt.AlignCenter, f"{hr['temp']}°")
            if hr.get("rain"):
                p.setPen(QColor("#8fd0ff"))
                p.setFont(theme.font_px(int(px(15)), QFont.DemiBold))
                p.drawText(QRectF(cx, card.top() + px(132), cw, px(24)), Qt.AlignCenter, f"{hr['rain']}%")
        # --- prossimi giorni
        days = data.get("days") or []
        y2 = card.bottom() + px(34)
        self._section(p, m, y2, "Prossimi giorni")
        dcard = QRectF(m, y2 + px(36), w - 2 * m, min(h - y2 - px(110), px(52) * len(days) + px(16)))
        self._card(p, dcard)
        if not days:
            return
        lo = min(d["min"] for d in days)
        hi = max(d["max"] for d in days)
        rh = (dcard.height() - px(16)) / len(days)
        bar_x, bar_w = dcard.left() + dcard.width() * 0.48, dcard.width() * 0.34
        for i, d in enumerate(days):
            ry = dcard.top() + px(8) + rh * i
            mid = ry + rh / 2
            p.setPen(QColor("#ffffff"))
            p.setFont(theme.font_px(int(px(20)), QFont.Bold))
            p.drawText(QRectF(dcard.left() + px(24), ry, px(160), rh), Qt.AlignLeft | Qt.AlignVCenter,
                       d["day"].capitalize())
            weather.paint_icon(p, QRectF(dcard.left() + px(180), mid - px(18), px(36), px(36)), d["icon"], True)
            p.setPen(QColor(255, 255, 255, 190))
            p.setFont(theme.font_px(int(px(16))))
            p.drawText(QRectF(dcard.left() + px(228), ry, bar_x - dcard.left() - px(240), rh),
                       Qt.AlignLeft | Qt.AlignVCenter,
                       QFontMetrics(p.font()).elidedText(d.get("label", "") + (f"  ·  pioggia {d['rain']}%" if d.get("rain") else ""),
                                                          Qt.ElideRight, int(bar_x - dcard.left() - px(250))))
            # barra minima-massima, sulla scala di tutta la settimana
            p.setPen(QColor(255, 255, 255, 200))
            p.setFont(theme.font_px(int(px(18)), QFont.DemiBold))
            p.drawText(QRectF(bar_x - px(64), ry, px(54), rh), Qt.AlignRight | Qt.AlignVCenter, f"{d['min']}°")
            p.drawText(QRectF(bar_x + bar_w + px(10), ry, px(60), rh), Qt.AlignLeft | Qt.AlignVCenter, f"{d['max']}°")
            track = QRectF(bar_x, mid - px(4), bar_w, px(8))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 40))
            p.drawRoundedRect(track, px(4), px(4))
            span = max(1, hi - lo)
            a = bar_x + bar_w * (d["min"] - lo) / span
            b = bar_x + bar_w * (d["max"] - lo) / span
            grad = QLinearGradient(a, 0, b, 0)
            grad.setColorAt(0, QColor("#6fc3ff"))
            grad.setColorAt(1, QColor("#ffb259"))
            p.setBrush(grad)
            p.drawRoundedRect(QRectF(a, mid - px(4), max(px(8), b - a), px(8)), px(4), px(4))
        p.setPen(QColor(255, 255, 255, 150))
        p.setFont(theme.font_px(int(px(14))))
        p.drawText(QRectF(m, h - px(48), w - 2 * m, px(24)), Qt.AlignRight | Qt.AlignVCenter,
                   f"Temperature in {unit}  ·  dati Open-Meteo  ·  città in Impostazioni › Meteo")

    def _section(self, p, x, y, text):
        p.setPen(QColor(255, 255, 255, 200))
        p.setFont(theme.font_px(int(self.px(15)), QFont.Bold))
        p.drawText(QRectF(x, y, self.width(), self.px(26)), Qt.AlignLeft | Qt.AlignVCenter, text.upper())

    def _card(self, p, r):
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(0, 0, 0, 55))
        p.drawRoundedRect(r, self.px(18), self.px(18))
