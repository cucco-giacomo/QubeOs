"""Immagini dei giochi: copertine verticali, tessere orizzontali, sfondi e loghi (pagina del gioco).

Fonti in ordine di preferenza: immagini scelte dall'utente, cache locale di Steam, segnaposto generato.
"""
import sys
import weakref
import zlib
from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QFileInfo, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QImage, QImageReader, QLinearGradient, QPainter, QPainterPath, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QFileIconProvider

import steam
import theme
from library import Game

_cache: "OrderedDict[tuple, QPixmap]" = OrderedDict()
_images: "OrderedDict[str, QPixmap]" = OrderedDict()
_backgrounds: "OrderedDict[tuple, QPixmap | None]" = OrderedDict()
_icon_provider: QFileIconProvider | None = None

# memoria massima delle cache (prima contavano solo il numero di immagini: con gli sfondi 4K di Steam
# potevano superare i 500 MB)
MB = 1 << 20
BUDGET = {"cache": 72 * MB, "images": 48 * MB, "backgrounds": 64 * MB}   # sfondi: almeno 3 a 2560×1600
_totals = {"cache": 0, "images": 0, "backgrounds": 0}
_names = {id(_cache): "cache", id(_images): "images", id(_backgrounds): "backgrounds"}   # _icons: solo numero
MAX_W, MAX_H = 2560, 1600          # le immagini più grandi si decodificano già rimpicciolite

PENDING = object()                 # immagine in arrivo da un thread: si riprova quando è pronta
_pending: set = set()


class _Events(QObject):
    changed = Signal()             # sono arrivate immagini nuove: chi le mostra si ridisegna


_events: _Events | None = None
_notify_timer: QTimer | None = None


def events() -> _Events:
    global _events
    if _events is None:
        _events = _Events()
    return _events


_generation = 0                    # cambia a ogni clear_cache(): chi tiene disegni suoi li butta
_misses = 0                        # disegni fatti col segnaposto perché l'immagine arrivava ancora
_exists: dict = {}                 # percorso -> (quando, esiste): niente stat ripetuti mentre si disegna
EXISTS_TTL = 4.0


def clear_cache() -> None:
    global _generation
    _generation += 1
    _aspects.clear()
    _cache.clear()
    _images.clear()
    _backgrounds.clear()
    _icons.clear()
    _exists.clear()
    for k in _totals:
        _totals[k] = 0


def release_large() -> None:
    """Butta le immagini originali e gli sfondi (i più pesanti): si ricaricano da disco quando servono.
    Le tile già pronte (_cache) restano, così il ritorno in Qube è immediato."""
    _images.clear()
    _backgrounds.clear()
    _totals["images"] = _totals["backgrounds"] = 0


def generation() -> int:
    return _generation


def misses() -> int:
    """Contatore dei disegni col segnaposto: se cambia mentre si disegna una scheda, quella scheda non va
    tenuta in cache (si ridisegna quando l'immagine arriva)."""
    return _misses


def note_miss() -> None:
    global _misses
    _misses += 1


def exists(path) -> bool:
    """Path.is_file con qualche secondo di memoria: le tessere lo chiedono a ogni disegno, e su Windows (con
    l'antivirus) ogni controllo sul disco costa; scorrendo veloce si sommavano."""
    import time
    key = str(path)
    now = time.monotonic()
    hit = _exists.get(key)
    if hit is not None and now - hit[0] < EXISTS_TTL:
        return hit[1]
    try:
        ok = Path(key).is_file()
    except OSError:
        ok = False
    if len(_exists) > 4000:
        _exists.clear()
    _exists[key] = (now, ok)
    return ok


def _bytes(v) -> int:
    if isinstance(v, tuple):
        v = v[0]
    if v is None:
        return 0
    try:
        return v.width() * v.height() * 4
    except AttributeError:
        return 0


def _remember(store: OrderedDict, key, value, limit: int):
    name = _names.get(id(store))
    if key in store and name:
        _totals[name] -= _bytes(store[key])
    store[key] = value
    store.move_to_end(key)
    if name:
        _totals[name] += _bytes(value)
    while len(store) > 1 and (len(store) > limit or (name and _totals[name] > BUDGET[name])):
        _, old = store.popitem(last=False)
        if name:
            _totals[name] -= _bytes(old)
    return value


# Nota sui thread: PySide6 tiene il lock globale di Python durante QImage.scaled, convertToFormat e il disegno
# con QPainter, quindi in un thread di lavoro bloccano lo stesso l'interfaccia (fino a 1 s misurato).
# QImageReader.read() invece lo rilascia: lettura, riduzione e ritaglio si fanno tutti lì dentro, e il poco
# disegno che resta si fa a strisce sottili (l'interfaccia si inserisce tra una striscia e l'altra).
BAND = 96


def decode(path: str) -> QImage:
    """Legge un'immagine (anche da un altro thread), già rimpicciolita se è più grande di 2560×1600."""
    r = QImageReader(path)
    r.setAutoTransform(True)
    size = r.size()
    if size.isValid() and (size.width() > MAX_W or size.height() > MAX_H):
        size.scale(MAX_W, MAX_H, Qt.KeepAspectRatio)
        r.setScaledSize(size)
    return r.read()                  # il formato lo sistema QPixmap.fromImage, nel thread dell'interfaccia


def read_fit(path: str, w: int, h: int, anchor_y: float = 0.5) -> QImage:
    """Immagine che copre esattamente w×h (ritagliata, come KeepAspectRatioByExpanding), fatta tutta dal
    lettore: niente lock di Python durante la riduzione."""
    from PySide6.QtCore import QRect, QSize
    r = QImageReader(path)
    r.setAutoTransform(True)
    size = r.size()
    if not size.isValid() or size.width() <= 0 or size.height() <= 0 or w <= 0 or h <= 0:
        return r.read()
    from PySide6.QtGui import QImageIOHandler
    if r.transformation() & QImageIOHandler.TransformationRotate90:
        return r.read()            # ruotata di 90° (EXIF): i lati si scambiano dopo; ci pensa chi chiama
    scale = max(w / size.width(), h / size.height())
    sw, sh = max(w, round(size.width() * scale)), max(h, round(size.height() * scale))
    r.setScaledSize(QSize(sw, sh))
    r.setScaledClipRect(QRect((sw - w) // 2, int((sh - h) * anchor_y), w, h))
    return r.read()


def _banded(out: QImage, draw) -> None:
    """Disegna su `out` a strisce orizzontali: draw(painter, y, altezza) per ogni striscia. Dopo ogni striscia
    il thread cede il passo (sleep(0)): senza, l'interfaccia aspettava il lock di Python fino a 30 ms."""
    import time
    for y in range(0, out.height(), BAND):
        hh = min(BAND, out.height() - y)
        p = QPainter(out)
        p.setClipRect(0, y, out.width(), hh)
        draw(p, y, hh)
        p.end()
        time.sleep(0)


def _arrived(key: str, img: QImage) -> None:
    _pending.discard(key)
    _remember(_images, key, QPixmap.fromImage(img) if not img.isNull() else QPixmap(), 64)
    _schedule_notify()


def _schedule_notify() -> None:
    global _notify_timer
    if _notify_timer is None:
        _notify_timer = QTimer(singleShot=True, interval=50)
        _notify_timer.timeout.connect(_notify)
    if not _notify_timer.isActive():
        _notify_timer.start()                   # tante immagini insieme: un ridisegno ogni 50 ms al massimo


_watchers = weakref.WeakSet()


def watch(widget) -> None:
    """Il widget disegna copertine senza aspettarle: quando arrivano si ridisegna da solo."""
    _watchers.add(widget)


def pending() -> bool:
    return bool(_pending or _bg_pending)


def _notify() -> None:
    import shiboken6
    for w in list(_watchers):
        try:
            if shiboken6.isValid(w) and w.isVisible():
                w.update()
        except RuntimeError:
            pass
    events().changed.emit()


# --------------------------------------------------------------------------- fonti

def _file(path: str) -> Path | None:
    return Path(path) if path and exists(path) else None


_ART_KIND = {"cover_path": "cover", "header_path": "header", "hero_path": "hero", "logo_path": "logo"}


def _steam(game: Game, kind: str) -> Path | None:
    """Immagine automatica: la cache di Steam per i giochi Steam, quelle scaricate per gli altri negozi."""
    if game.platform == "steam" and game.steam_appid:
        hit = getattr(steam, kind)(game.steam_appid)
        if hit is None and kind in ("logo_path", "cover_path"):   # che Steam non ha in cache: scaricati da Qube
            import storeart
            hit = storeart.cached(game.id, _ART_KIND[kind])
        return hit
    if game.platform == "minecraft":
        import storeart
        if kind == "logo_path":                            # il logo di Minecraft, non quello dell'istanza
            return storeart.minecraft_logo()
        if getattr(game, "qube_group", "") == "minecraft":  # la voce unica, disegnata come un gioco
            if kind == "header_path":                      # tessera orizzontale
                return storeart.minecraft_art("tile") or storeart.minecraft_art("wallpaper")
            if kind == "cover_path":                       # tessera verticale
                return storeart.minecraft_art("card")
            if kind == "hero_path":                        # sfondo: quello di sempre
                return storeart.minecraft_art("wallpaper")
        return None
    if game.platform not in ("minecraft", "retroarch"):      # anche i giochi aggiunti a mano (copertine online)
        import storeart
        return storeart.cached(game.id, _ART_KIND[kind])
    return None


def card_source(game: Game) -> Path | None:
    """Immagine verticale (copertina verticale)."""
    return (_file(game.cover) or _steam(game, "cover_path") or _file(game.cover_wide)
            or _steam(game, "header_path") or _file(game.background))


def _capsule(game: Game) -> Path | None:
    """Immagine orizzontale nella misura delle schede grandi (capsule 616x353 di Steam), se scaricata."""
    if game.platform in ("minecraft", "retroarch"):
        return None
    import storeart
    return storeart.cached(game.id, "capsule")


def tile_source(game: Game) -> Path | None:
    """Immagine orizzontale (copertina orizzontale) per tessere e home."""
    return (_file(game.cover_wide) or _capsule(game) or _steam(game, "header_path") or _file(game.background)
            or _steam(game, "hero_path") or _file(game.cover) or _steam(game, "cover_path"))


_aspects: dict = {}


def tile_aspect(game: Game) -> float:
    """Proporzioni (larghezza/altezza) dell'immagine orizzontale del gioco, 0 se non c'è. Letta dall'intestazione
    del file, senza caricarla."""
    path = tile_source(game)
    if not path:
        return 0.0
    key = str(path)
    a = _aspects.get(key)
    if a is None:
        from PySide6.QtGui import QImageReader
        sz = QImageReader(key).size()
        a = sz.width() / sz.height() if sz.isValid() and sz.height() > 0 else 0.0
        if len(_aspects) > 2000:
            _aspects.clear()
        _aspects[key] = a
    return a


def tile_is_background(game: Game) -> bool:
    """La tessera userà lo sfondo del gioco (niente immagine nella sua misura): al posto del titolo va il logo."""
    if _file(game.cover_wide) or _capsule(game) or _steam(game, "header_path"):
        return False
    return bool(_file(game.background) or _steam(game, "hero_path"))


def background_source(game: Game) -> Path | None:
    """Sfondo grande: sfondo scelto, hero di Steam."""
    return _file(game.background) or _steam(game, "hero_path")


def feature_source(game: Game) -> Path | None:
    """Immagine per la tessera grande dell'ultimo gioco: la più grande disponibile in orizzontale."""
    return background_source(game) or tile_source(game)


_lum: dict = {}


def logo_for(game: Game, dark_background: bool = True, wait: bool = True) -> QPixmap:
    """Logo col titolo del gioco. Quello scelto dall'utente viene sempre usato; quello di Steam
    solo se si legge sullo sfondo (chiaro su scuro, scuro su chiaro). wait=False (tessere): se il logo non è
    ancora in memoria lo legge un thread e intanto niente logo (si scrive il nome)."""
    custom = _load(_file(game.logo), wait)
    if custom is PENDING:
        return QPixmap()
    if not custom.isNull():
        return custom
    pm = _load(_steam(game, "logo_path"), wait)
    if pm is PENDING or pm.isNull():
        return QPixmap()
    lum = _lum.get(pm.cacheKey())
    if lum is None:                    # misurata una volta per logo (prima a ogni disegno della tessera grande)
        if len(_lum) > 500:
            _lum.clear()
        lum = _lum[pm.cacheKey()] = visible_luminance(pm)
    if (dark_background and lum < 0.22) or (not dark_background and lum > 0.6):
        return QPixmap()
    return pm


def visible_luminance(pm: QPixmap) -> float:
    """Luminosità media dei pixel visibili (per capire se un logo si legge sullo sfondo)."""
    img = pm.toImage().scaled(48, 16)
    total = weight = 0.0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            a = c.alphaF()
            total += a * (0.2126 * c.redF() + 0.7152 * c.greenF() + 0.0722 * c.blueF())
            weight += a
    return total / weight if weight else 0.5


def _load(path: Path | None, wait: bool = True):
    """Immagine sorgente. wait=False (disegno di griglie e tessere): se non è ancora in memoria la legge un
    thread e intanto restituisce PENDING; chi disegna mostra il segnaposto e si ridisegna all'arrivo."""
    if not path:
        return QPixmap()
    key = str(path)
    pm = _images.get(key)
    if pm is not None:
        _images.move_to_end(key)
        return pm
    import workers
    if wait or not workers.ready():
        return _remember(_images, key, QPixmap.fromImage(decode(key)), 64)
    if key not in _pending:
        _pending.add(key)
        workers.run(lambda: decode(key), done=lambda img: _arrived(key, img),
                    fail=lambda e: _arrived(key, QImage()))
    note_miss()
    return PENDING


def tile_pending(game: Game) -> bool:
    """True se l'immagine della tessera del gioco la sta ancora leggendo un thread."""
    path = tile_source(game)
    return bool(path) and str(path) in _pending


# --------------------------------------------------------------------------- disegno

def initials(name: str) -> str:
    words = [w for w in name.replace("-", " ").replace(":", " ").split() if w[:1].isalnum()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


_icons: "OrderedDict[tuple, QPixmap]" = OrderedDict()


def exe_icon(game: Game, size: int = 64) -> QPixmap:
    """Icona dell'eseguibile (in memoria: estrarla costa qualche millisecondo ogni volta)."""
    key = (game.platform, game.id, game.exe, size)
    pm = _icons.get(key)
    if pm is None:
        pm = _remember(_icons, key, _exe_icon(game, size), 256)
    return pm


def _exe_icon(game: Game, size: int) -> QPixmap:
    global _icon_provider
    if game.platform == "minecraft" and not game.exe:
        import minecraft
        icon = minecraft.icon_path(game)               # icona dell'istanza di Prism (anche quella del modpack)
        if icon is not None:
            pm = QPixmap(str(icon))
            if not pm.isNull():
                return pm.scaled(size, size, Qt.KeepAspectRatio, Qt.FastTransformation)
        exe = minecraft.prism_exe()
        game = Game(name=game.name, exe=str(exe)) if exe is not None else game
    if not game.exe or not Path(game.exe).exists():
        return QPixmap()
    if game.exe.endswith(".desktop"):                  # collegamento del desktop: la sua icona del tema
        from PySide6.QtGui import QIcon
        for ln in Path(game.exe).read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("Icon="):
                v = ln[5:].strip()
                icon = QIcon(v) if v.startswith("/") else QIcon.fromTheme(v)
                if not icon.isNull():
                    return icon.pixmap(size, size)
                break
        return QPixmap()
    if game.exe.lower().endswith(".exe"):              # programma Windows: niente icona di tipo file generica
        return QPixmap()
    if _icon_provider is None:
        _icon_provider = QFileIconProvider()
    return _icon_provider.icon(QFileInfo(game.exe)).pixmap(size, size)


def _draw_fit(p: QPainter, img: QPixmap, w: float, h: float, anchor_y: float = 0.5) -> None:
    """Disegna `img` riempiendo w x h (ritaglio centrato orizzontalmente, verticale su anchor_y)."""
    iw, ih = img.width(), img.height()
    scale = max(w / iw, h / ih)
    sw, sh = w / scale, h / scale
    src = QRectF((iw - sw) / 2, (ih - sh) * anchor_y, sw, sh)
    p.drawPixmap(QRectF(0, 0, w, h), img, src)


def _new_canvas(w: float, h: float, dpr: float) -> tuple[QPixmap, QPainter]:
    pm = QPixmap(max(1, int(w * dpr)), max(1, int(h * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
    return pm, p


def _loading_placeholder(p: QPainter, w: float, h: float) -> None:
    """Riquadro neutro mentre l'immagine si carica (un attimo): niente colori che lampeggiano."""
    p.fillRect(QRectF(0, 0, w, h), QColor(theme.SURFACE_2))


def _minecraft_placeholder(p: QPainter, game: Game, w: float, h: float) -> bool:
    """Minecraft (la voce unica): cielo e prato squadrati con il logo di Minecraft al centro."""
    import storeart
    path = storeart.minecraft_logo()
    logo = _load(path, True) if path is not None else QPixmap()
    if logo is PENDING or logo.isNull():
        return False
    sky = QLinearGradient(0, 0, 0, h)
    sky.setColorAt(0, QColor(96, 160, 236))
    sky.setColorAt(0.68, QColor(170, 210, 250))
    p.fillRect(QRectF(0, 0, w, h), sky)
    ground = h * 0.74
    p.fillRect(QRectF(0, ground, w, h - ground), QColor(134, 96, 67))          # terra
    p.fillRect(QRectF(0, ground, w, max(2.0, h * 0.06)), QColor(95, 159, 53))  # erba
    block = max(4.0, h * 0.06)
    p.setPen(Qt.NoPen)
    shade = QColor(0, 0, 0, 28)
    x, i = 0.0, 0
    while x < w:                                         # la terra a blocchi, senza immagini
        if i % 3 == 1:
            p.fillRect(QRectF(x, ground + block * 1.6, block, block), shade)
        x += block
        i += 1
    lw = w * 0.72
    lh = lw * logo.height() / max(1, logo.width())
    if lh > h * 0.42:
        lh = h * 0.42
        lw = lh * logo.width() / max(1, logo.height())
    p.drawPixmap(QRectF((w - lw) / 2, h * 0.36 - lh / 2, lw, lh), logo, QRectF(logo.rect()))
    return True


def _modern_placeholder(p: QPainter, game: Game, w: float, h: float) -> None:
    group = getattr(game, "qube_group", "") == "minecraft"     # la voce unica «Minecraft», non un'istanza
    if group and h >= 100 and _minecraft_placeholder(p, game, w, h):
        return
    hue = zlib.crc32(game.name.lower().encode("utf-8")) % 360
    grad = QLinearGradient(0, 0, w * 0.4, h)
    grad.setColorAt(0, QColor.fromHsv(hue, 150, 120))
    grad.setColorAt(1, QColor.fromHsv((hue + 35) % 360, 170, 38))
    p.fillRect(QRectF(0, 0, w, h), grad)
    glow = QRadialGradient(QPointF(w * 0.8, h * 0.15), w * 0.9)
    glow.setColorAt(0, QColor(255, 255, 255, 40))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    p.fillRect(QRectF(0, 0, w, h), glow)

    small = h < 100                               # miniature (menu laterale): solo le iniziali, al centro
    f = QFont(theme.FONT_FAMILY)
    f.setPixelSize(max(9, int(h * 0.4)) if small else max(12, int(h * 0.13)))
    f.setWeight(QFont.Bold)
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 235))
    if small:
        p.drawText(QRectF(0, 0, w, h), Qt.AlignCenter, initials(game.name))
        return
    icon = QPixmap() if group else exe_icon(game)              # mai l'icona dell'ultima istanza per tutto Minecraft
    text_y = h * 0.42
    if not icon.isNull():
        s = min(w * 0.3, 64)
        p.drawPixmap(QRectF((w - s) / 2, h * 0.26, s, s), icon, QRectF(icon.rect()))
        text_y = h * 0.26 + s + h * 0.04
    line = QFontMetrics(f).height()
    text_y = min(text_y, h - line - 2)
    p.drawText(QRectF(0, text_y, w, max(h * 0.2, line + 2)), Qt.AlignHCenter | Qt.AlignTop, initials(game.name))


def render(game: Game, w: int, h: int, dpr: float = 1.0, wait: bool = True) -> QPixmap:
    """Copertina verticale w x h per lo stile Moderno (wait=False: non blocca per leggere l'immagine)."""
    key = ("card", game.id, game.name, game.exe, game.cover, game.cover_wide, game.background,
           game.steam_appid, w, h, dpr)
    pm = _cache.get(key)
    if pm is not None:
        _cache.move_to_end(key)
        return pm
    pm, p = _new_canvas(w, h, dpr)
    img = _load(card_source(game), wait)
    if img is PENDING:
        _loading_placeholder(p, w, h)
        p.end()
        return pm                                 # non si mette in cache: all'arrivo si ridisegna
    if img.isNull():
        _modern_placeholder(p, game, w, h)
    elif img.width() / img.height() > 1.15:
        # niente copertina verticale: la tessera resta verticale, riempita dallo sfondo del gioco (o dall'immagine
        # orizzontale) ritagliato al centro, mai una striscia orizzontale in mezzo
        bg = _load(background_source(game), wait) if background_source(game) else None
        _draw_fit(p, bg if bg is not None and bg is not PENDING and not bg.isNull() else img, w, h)
    else:
        _draw_fit(p, img, w, h)
    p.end()
    return _remember(_cache, key, pm, 600)


def render_tile(game: Game, w: int, h: int, dpr: float = 1.0, wait: bool = True) -> tuple[QPixmap, bool]:
    """Immagine orizzontale w x h per le tessere. Restituisce (pixmap, ha_immagine)."""
    key = ("tile", game.id, game.name, game.exe, game.cover, game.cover_wide, game.background,
           game.steam_appid, w, h, dpr)
    hit = _cache.get(key)
    if hit is not None:
        _cache.move_to_end(key)
        return hit
    pm, p = _new_canvas(w, h, dpr)
    img = _load(tile_source(game), wait)
    if img is PENDING:
        _loading_placeholder(p, w, h)
        p.end()
        return pm, False
    has_image = not img.isNull()
    if has_image:
        portrait = img.height() > img.width()
        _draw_fit(p, img, w, h, anchor_y=0.3 if portrait else 0.5)
    else:
        _modern_placeholder(p, game, w, h)
    p.end()
    return _remember(_cache, key, (pm, has_image), 600)


def render_feature(game: Game, w: int, h: int, dpr: float = 1.0, wait: bool = True) -> QPixmap | None:
    """Immagine per la tessera grande (ultimo gioco). None se il gioco non ha immagini (o arrivano ancora)."""
    key = ("feature", game.id, game.background, game.cover_wide, game.cover, game.steam_appid, w, h, dpr)
    if key in _cache:
        return _cache[key]
    img = _load(feature_source(game), wait)
    if img is not PENDING and img.isNull():
        img = _load(card_source(game), wait)
    if img is PENDING:
        return None
    if img.isNull():
        return _remember(_cache, key, None, 600)
    pm, p = _new_canvas(w, h, dpr)
    _draw_fit(p, img, w, h, anchor_y=0.3)
    p.end()
    return _remember(_cache, key, pm, 600)


def _blurred(img: QPixmap) -> QPixmap:
    small = img.scaled(max(8, img.width() // 28), max(8, img.height() // 28),
                       Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return small.scaled(small.width() * 6, small.height() * 6, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)


_bg_pending: set = set()


def _background_image(main: str | None, alt: str | None, w: int, h: int) -> QImage | None:
    """Tutto il lavoro dello sfondo (lettura, sfocatura, ritaglio) su QImage: si può fare in un altro thread."""
    img = read_fit(main, w, h, anchor_y=0.25) if main else QImage()
    if not img.isNull() and (img.width() != w or img.height() != h):
        img = _fit_banded(img, w, h, 0.25)
    if img.isNull() and alt:
        # copertina sfocata: letta piccolissima e poi ingrandita, entrambe le volte dal lettore
        small = read_fit(alt, max(8, w // 28), max(8, h // 28), anchor_y=0.25)
        if not small.isNull():
            img = _upscale(small, w, h)
    return None if img.isNull() else img


def _upscale(img: QImage, w: int, h: int) -> QImage:
    """Ingrandisce un'immagine piccola fuori dal lock di Python: la si rilegge da memoria chiedendo al lettore
    la misura grande (QImage.scaled lo terrebbe per tutta la durata)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
    data = QByteArray()
    out = QBuffer(data)
    out.open(QIODevice.WriteOnly)
    img.save(out, "BMP")
    out.close()
    src = QBuffer(data)
    src.open(QIODevice.ReadOnly)
    r = QImageReader(src, b"BMP")
    r.setScaledSize(QSize(max(1, w), max(1, h)))
    big = r.read()
    src.close()
    return big if not big.isNull() else _fit_banded(img, w, h, 0.5)


def _fit_banded(img: QImage, w: int, h: int, anchor_y: float) -> QImage:
    """Adatta img a w×h (ritagliando) disegnando a strisce."""
    out = QImage(max(1, w), max(1, h), QImage.Format_ARGB32_Premultiplied)
    iw, ih = max(1, img.width()), max(1, img.height())
    scale = max(w / iw, h / ih)
    sw, sh = w / scale, h / scale
    src = QRectF((iw - sw) / 2, (ih - sh) * anchor_y, sw, sh)

    def draw(p, y, hh):
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(0, y, w, hh, Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, w, h), img, src)
    _banded(out, draw)
    return out


def render_background(game: Game, w: int, h: int, wait: bool = True):
    """Sfondo a tutto schermo per la pagina del gioco: hero di Steam o sfondo scelto,
    altrimenti la copertina sfocata. None se il gioco non ha immagini; PENDING se lo prepara ancora un thread
    (con wait=False: prima si leggeva e ridimensionava l'immagine 4K nel thread dell'interfaccia)."""
    key = (game.id, game.background, game.cover, game.cover_wide, game.steam_appid, w, h)
    if key in _backgrounds:
        _backgrounds.move_to_end(key)
        return _backgrounds[key]
    import workers
    if not wait and workers.ready():
        if key not in _bg_pending:
            main = background_source(game)
            alt = tile_source(game) or card_source(game)
            _bg_pending.add(key)

            def done(img, key=key):
                _bg_pending.discard(key)
                _remember(_backgrounds, key, QPixmap.fromImage(img) if img is not None else None, 4)
                _schedule_notify()
            workers.run(lambda: _background_image(str(main) if main else None, str(alt) if alt else None, w, h),
                        done=done, fail=lambda e, key=key: done(None, key))
        return PENDING
    img = _load(background_source(game), wait)
    if img is PENDING:
        return PENDING
    if img.isNull():
        src = _load(tile_source(game) or card_source(game), wait)
        if src is PENDING:
            return PENDING
        img = _blurred(src) if not src.isNull() else QPixmap()
    if img.isNull():
        return _remember(_backgrounds, key, None, 4)
    pm, p = _new_canvas(w, h, 1.0)
    _draw_fit(p, img, w, h, anchor_y=0.25)
    p.end()
    return _remember(_backgrounds, key, pm, 4)


def _backdrop_image(main: str | None, alt: str | None, w: int, h: int, base: str, stops) -> QImage:
    """Sfondo della dashboard già composto (immagine al 75% sul colore del tema + sfumatura verticale), tutto
    nel thread: prima la composizione a 4K (tre passate su 33 MB) bloccava l'interfaccia a ogni cambio."""
    from PySide6.QtGui import QLinearGradient
    out = QImage(max(1, w), max(1, h), QImage.Format_RGB32)
    img = _background_image(main, alt, w, h) if (main or alt) else None
    g = QLinearGradient(0, 0, 0, h)
    for pos, alpha in stops:
        c = QColor(base)
        c.setAlpha(alpha)
        g.setColorAt(pos, c)
    solid = QColor(base)

    def draw(p, y, hh):
        p.fillRect(0, y, out.width(), hh, solid)        # anche il riempimento a strisce (33 MB a 4K)
        if img is not None:
            p.setOpacity(0.75 if QColor(base).lightness() < 128 else 0.95)
            p.drawImage(0, 0, img)
            p.setOpacity(1.0)
        p.fillRect(out.rect(), g)
    _banded(out, draw)
    return out


BACKDROP_STOPS = ((0.0, 200), (0.25, 110), (0.6, 150), (1.0, 245))
# fondi chiari: un velo bianco più leggero, perché l'arte del gioco si veda e i testi scuri restino leggibili
BACKDROP_STOPS_LIGHT = ((0.0, 175), (0.22, 70), (0.55, 105), (0.8, 190), (1.0, 235))


def render_backdrop(game: Game | None, w: int, h: int):
    """Sfondo composto della dashboard per `game` (None = solo il colore del tema), preparato da un thread:
    PENDING finché non è pronto."""
    import workers
    if game is None:
        import skin
        return skin.backdrop(w, h)          # lo sfondo dello stile (nastri, carta, griglia…)
    key = ("backdrop", game.id if game else None, game.background if game else None, game.cover if game else None,
           game.cover_wide if game else None, game.steam_appid if game else None, w, h, theme.BG)
    if key in _backgrounds:
        _backgrounds.move_to_end(key)
        return _backgrounds[key]
    main = background_source(game) if game else None
    alt = (tile_source(game) or card_source(game)) if game else None
    args = (str(main) if main else None, str(alt) if alt else None, w, h, theme.BG,
            BACKDROP_STOPS if theme.DARK else BACKDROP_STOPS_LIGHT)
    # resta QImage: disegnarla costa come una QPixmap, e si evita di copiare 33 MB (a 4K) nel thread
    # dell'interfaccia per convertirla
    if not workers.ready():
        return _remember(_backgrounds, key, _backdrop_image(*args), 6)
    if key not in _bg_pending:
        _bg_pending.add(key)

        def done(img, key=key):
            _bg_pending.discard(key)
            _remember(_backgrounds, key, img, 6)
            _schedule_notify()
        workers.run(lambda: _backdrop_image(*args), done=done, fail=lambda e, key=key: done(None, key))
    return PENDING


def rounded(pm: QPixmap, radius: float) -> QPixmap:
    if radius <= 0:
        return pm
    dpr = pm.devicePixelRatio()
    out = QPixmap(pm.size())
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pm.width() / dpr, pm.height() / dpr), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out
