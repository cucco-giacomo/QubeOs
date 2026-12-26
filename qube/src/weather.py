"""Meteo per l'indicatore di qView: Open-Meteo (gratuito, senza chiave).

La posizione è quella della città scelta nelle impostazioni (geocoding di Open-Meteo) oppure,
se il campo è vuoto, quella approssimativa ricavata dall'indirizzo IP. Aggiornamento ogni 20 minuti.
"""
import json
import math
import threading
import time
import urllib.parse
import urllib.request

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap

import log
import net

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
ALLOW_IP = False          # la posizione dall'IP si chiede solo col consenso (Impostazioni › Meteo)
IP_URLS = ("https://ipapi.co/json/", "https://ipwho.is/")
REFRESH_MS = 20 * 60 * 1000
USER_AGENT = "Qube game launcher"

# codice WMO -> (descrizione, icona)
CODES = {
    0: ("Sereno", "clear"), 1: ("Prevalentemente sereno", "clear"), 2: ("Parzialmente nuvoloso", "partly"),
    3: ("Coperto", "cloud"), 45: ("Nebbia", "fog"), 48: ("Nebbia con brina", "fog"),
    51: ("Pioviggine leggera", "drizzle"), 53: ("Pioviggine", "drizzle"), 55: ("Pioviggine intensa", "drizzle"),
    56: ("Pioviggine gelata", "drizzle"), 57: ("Pioviggine gelata intensa", "drizzle"),
    61: ("Pioggia debole", "rain"), 63: ("Pioggia", "rain"), 65: ("Pioggia forte", "rain"),
    66: ("Pioggia gelata", "rain"), 67: ("Pioggia gelata forte", "rain"),
    71: ("Neve debole", "snow"), 73: ("Neve", "snow"), 75: ("Neve forte", "snow"), 77: ("Granelli di neve", "snow"),
    80: ("Rovesci deboli", "rain"), 81: ("Rovesci", "rain"), 82: ("Rovesci violenti", "rain"),
    85: ("Rovesci di neve", "snow"), 86: ("Forti rovesci di neve", "snow"),
    95: ("Temporale", "storm"), 96: ("Temporale con grandine", "storm"), 97: ("Temporale forte", "storm"),
    99: ("Temporale con grandine", "storm"),
}
DAYS = ["lun", "mar", "mer", "gio", "ven", "sab", "dom"]


def describe(code: int) -> tuple[str, str]:
    return CODES.get(int(code), ("—", "cloud"))


def _get_json(url: str, timeout: float = 8.0):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with net.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def locate_ip() -> tuple[float, float, str] | None:
    """Posizione approssimativa dall'indirizzo IP: (lat, lon, città)."""
    for url in IP_URLS:
        try:
            d = _get_json(url)
        except Exception as e:
            log.warning("Meteo: posizione da %s non disponibile: %s", url, e)
            continue
        lat, lon = d.get("latitude"), d.get("longitude")
        if lat is not None and lon is not None and d.get("success", True) is not False:
            return float(lat), float(lon), str(d.get("city") or "")
    return None


def geocode(city: str) -> tuple[float, float, str] | None:
    q = urllib.parse.urlencode({"name": city, "count": 1, "language": "it", "format": "json"})
    d = _get_json(f"{GEOCODE_URL}?{q}")
    res = (d.get("results") or [None])[0]
    if not res:
        return None
    return float(res["latitude"]), float(res["longitude"]), str(res.get("name") or city)


def forecast(lat: float, lon: float, fahrenheit: bool = False) -> dict:
    params = {
        "latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}",
        "current": "temperature_2m,weather_code,is_day,apparent_temperature,relative_humidity_2m,wind_speed_10m",
        "hourly": "temperature_2m,weather_code,is_day,precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min,weather_code,precipitation_probability_max,sunrise,sunset",
        "timezone": "auto", "forecast_days": 7,
    }
    if fahrenheit:
        params["temperature_unit"] = "fahrenheit"
    return _get_json(f"{FORECAST_URL}?{urllib.parse.urlencode(params)}")


def parse(data: dict, city: str) -> dict:
    """Risposta di Open-Meteo -> dati semplici per l'interfaccia."""
    cur = data.get("current") or {}
    daily = data.get("daily") or {}
    code = int(cur.get("weather_code", 3))
    label, icon = describe(code)
    days = []
    for i, day in enumerate(daily.get("time") or []):
        try:
            y, m, dd = (int(x) for x in day.split("-"))
            import datetime
            wd = DAYS[datetime.date(y, m, dd).weekday()]
        except (ValueError, IndexError):
            wd = day
        c = int((daily.get("weather_code") or [3])[i])
        rain = (daily.get("precipitation_probability_max") or [None] * (i + 1))[i]
        days.append({"day": "oggi" if i == 0 else wd, "code": c, "icon": describe(c)[1], "label": describe(c)[0],
                     "max": round(daily["temperature_2m_max"][i]), "min": round(daily["temperature_2m_min"][i]),
                     "rain": rain if rain is not None else None,
                     "sunrise": ((daily.get("sunrise") or [""] * (i + 1))[i] or "")[11:16],
                     "sunset": ((daily.get("sunset") or [""] * (i + 1))[i] or "")[11:16]})
    # prossime 24 ore, dall'ora attuale
    hourly = data.get("hourly") or {}
    hours = []
    now_key = (cur.get("time") or "")[:13]
    times = hourly.get("time") or []
    start = next((i for i, t in enumerate(times) if t[:13] >= now_key), 0) if now_key else 0
    for i in range(start, min(len(times), start + 24)):
        hc = int((hourly.get("weather_code") or [3] * len(times))[i])
        hours.append({"hour": times[i][11:16], "code": hc, "icon": describe(hc)[1],
                      "temp": round((hourly.get("temperature_2m") or [0] * len(times))[i]),
                      "rain": (hourly.get("precipitation_probability") or [None] * len(times))[i],
                      "day": bool((hourly.get("is_day") or [1] * len(times))[i])})
    return {"city": city, "temp": round(float(cur.get("temperature_2m", 0.0))), "code": code, "label": label,
            "icon": icon, "day": bool(cur.get("is_day", 1)), "days": days, "hours": hours,
            "feels": round(float(cur["apparent_temperature"])) if cur.get("apparent_temperature") is not None else None,
            "humidity": cur.get("relative_humidity_2m"), "wind": cur.get("wind_speed_10m"), "time": time.time()}


class Weather(QObject):
    """Aggiorna il meteo in un thread; `updated` porta il dizionario di `parse` (o {} se non disponibile)."""
    updated = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data: dict = {}
        self.error = ""
        self.city = ""
        self.fahrenheit = False
        self.enabled = True
        self._busy = False
        self._loc_cache: tuple | None = None
        self._loc_key = None
        self._timer = QTimer(self, interval=REFRESH_MS, timeout=self.refresh)
        self.updated.connect(self._store)

    def configure(self, enabled: bool, city: str, fahrenheit: bool):
        changed = (enabled, city.strip(), fahrenheit) != (self.enabled, self.city, self.fahrenheit)
        self.enabled, self.city, self.fahrenheit = enabled, city.strip(), fahrenheit
        if not enabled:
            self._timer.stop()
            self.data = {}
            self.updated.emit({})
            return
        if not self._timer.isActive():
            self._timer.start()
        if changed or not self.data:
            self.refresh()

    @property
    def unit(self) -> str:
        return "°F" if self.fahrenheit else "°C"

    def refresh(self):
        if self._busy or not self.enabled:
            return
        self._busy = True
        city, fahrenheit = self.city, self.fahrenheit

        def work():
            try:
                key = city.casefold()
                if self._loc_key != key or self._loc_cache is None:
                    loc = geocode(city) if city else (locate_ip() if ALLOW_IP else None)
                    if loc is None:
                        raise RuntimeError(f"città «{city}» non trovata" if city else
                                           "scegli la città in Impostazioni › Meteo" if not ALLOW_IP else
                                           "posizione non disponibile")
                    self._loc_cache, self._loc_key = loc, key
                lat, lon, name = self._loc_cache
                data = parse(forecast(lat, lon, fahrenheit), name or city)
                self.error = ""
                self.updated.emit(data)
            except Exception as e:
                self.error = str(e)
                log.warning("Meteo non disponibile: %s", e)
                self.updated.emit(dict(self.data, stale=True) if self.data else {})
            finally:
                self._busy = False
        threading.Thread(target=work, daemon=True).start()

    def _store(self, data: dict):
        self.data = data


# --------------------------------------------------------------------------- icone

SUN, MOON = QColor("#ffc94a"), QColor("#dfe4f2")
CLOUD, CLOUD_DARK = QColor("#e8ecf6"), QColor("#9aa3b8")
RAIN, SNOW, BOLT = QColor("#5fb4ff"), QColor("#ffffff"), QColor("#ffd23f")


def _cloud_path(cx: float, cy: float, w: float) -> QPainterPath:
    h = w * 0.55
    base = QPainterPath()
    base.addRoundedRect(QRectF(cx - w / 2, cy - h * 0.15, w, h * 0.62), h * 0.31, h * 0.31)
    for c, r in ((QPointF(cx - w * 0.16, cy - h * 0.08), w * 0.22), (QPointF(cx + w * 0.12, cy - h * 0.22), w * 0.27)):
        puff = QPainterPath()
        puff.addEllipse(c, r, r)
        base = base.united(puff)
    return base


def _sun(p: QPainter, c: QPointF, r: float):
    p.setPen(QPen(SUN, r * 0.22, Qt.SolidLine, Qt.RoundCap))
    for i in range(8):
        a = i * math.pi / 4
        p.drawLine(QPointF(c.x() + math.cos(a) * r * 1.45, c.y() + math.sin(a) * r * 1.45),
                   QPointF(c.x() + math.cos(a) * r * 1.85, c.y() + math.sin(a) * r * 1.85))
    p.setPen(Qt.NoPen)
    p.setBrush(SUN)
    p.drawEllipse(c, r, r)


def _moon(p: QPainter, c: QPointF, r: float):
    path = QPainterPath()
    path.addEllipse(c, r, r)
    cut = QPainterPath()
    cut.addEllipse(QPointF(c.x() + r * 0.55, c.y() - r * 0.35), r * 0.85, r * 0.85)
    p.setPen(Qt.NoPen)
    p.setBrush(MOON)
    p.drawPath(path.subtracted(cut))


def paint_icon(p: QPainter, rect: QRectF, kind: str, day: bool = True):
    """Disegna l'icona meteo `kind` (clear, partly, cloud, fog, drizzle, rain, snow, storm) nel rettangolo.
    Le nuvole restano tonde con qualsiasi forma degli angoli scelta (anche "netti" della NXE)."""
    import theme
    with theme.unscaled():
        _paint_icon(p, rect, kind, day)


def _paint_icon(p: QPainter, rect: QRectF, kind: str, day: bool = True):
    s = min(rect.width(), rect.height())
    x0, y0 = rect.center().x() - s / 2, rect.center().y() - s / 2
    P = lambda fx, fy: QPointF(x0 + fx * s, y0 + fy * s)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    if kind == "clear":
        (_sun if day else _moon)(p, P(0.5, 0.5), s * (0.2 if day else 0.3))
    else:
        if kind == "partly":
            (_sun if day else _moon)(p, P(0.36, 0.36), s * (0.14 if day else 0.2))
        dark = kind in ("rain", "storm", "drizzle", "snow")
        cloud = _cloud_path(x0 + s * (0.56 if kind == "partly" else 0.5), y0 + s * (0.5 if kind == "partly" else 0.42),
                            s * (0.7 if kind == "partly" else 0.8))
        p.setPen(Qt.NoPen)
        p.setBrush(CLOUD_DARK if dark else CLOUD)
        p.drawPath(cloud)
        if kind in ("rain", "drizzle"):
            p.setPen(QPen(RAIN, s * (0.05 if kind == "drizzle" else 0.065), Qt.SolidLine, Qt.RoundCap))
            n = 3
            for i in range(n):
                fx = 0.32 + i * 0.18
                p.drawLine(P(fx, 0.72), P(fx - 0.05, 0.86 if kind == "rain" else 0.8))
        elif kind == "snow":
            p.setPen(Qt.NoPen)
            p.setBrush(SNOW)
            for fx, fy in ((0.32, 0.76), (0.5, 0.84), (0.68, 0.76)):
                p.drawEllipse(P(fx, fy), s * 0.045, s * 0.045)
        elif kind == "storm":
            bolt = QPainterPath()
            for i, (fx, fy) in enumerate(((0.55, 0.6), (0.42, 0.78), (0.52, 0.78), (0.45, 0.95), (0.64, 0.72),
                                          (0.54, 0.72), (0.6, 0.6))):
                (bolt.moveTo if i == 0 else bolt.lineTo)(P(fx, fy))
            bolt.closeSubpath()
            p.setBrush(BOLT)
            p.drawPath(bolt)
        elif kind == "fog":
            p.setPen(QPen(CLOUD, s * 0.055, Qt.SolidLine, Qt.RoundCap))
            for fy, a, b in ((0.74, 0.22, 0.78), (0.86, 0.3, 0.7)):
                p.drawLine(P(a, fy), P(b, fy))
    p.restore()


def icon_pixmap(kind: str, size: int, day: bool = True, dpr: float = 2.0) -> QPixmap:
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_icon(p, QRectF(0, 0, size, size), kind, day)
    p.end()
    return pm
