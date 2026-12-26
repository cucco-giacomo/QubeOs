"""Tessere di dimensioni diverse con navigazione spaziale, ispirate alla dashboard di Xbox 360 (2011).

L'ultimo gioco avviato occupa una tessera grande in primo piano; gli altri seguono in colonne
che scorrono in orizzontale. Usato da Big Picture.
"""
from dataclasses import dataclass
from typing import Callable

import time

from PySide6.QtCore import QElapsedTimer, QEasingCurve, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

import covers
import icons
import sounds
import theme
from library import Game

PLATFORM_LABEL = {"steam": "steam", "manual": "pc"}


@dataclass(eq=False)
class Tile:
    key: str
    kind: str = "game"            # game | feature | action | music | album | mix | playlist
    game: Game | None = None
    title: str = ""
    subtitle: str = ""
    icon: str = ""
    action: Callable | None = None
    portrait: bool = False        # copertina verticale invece che orizzontale
    image: str = ""               # album: copertina
    images: tuple = ()            # mix: copertine per il collage
    data: object = None           # oggetto associato (es. musiclib.Album)
    badge: str = ""               # etichetta in alto a sinistra (es. "In riproduzione")
    col: int = 0
    row: int = 0
    cs: int = 1
    rs: int = 1


# --------------------------------------------------------------------------- disposizioni

def flow(items: list[Tile], rows: int, occupied: set) -> None:
    """Dispone tessere 1x1 per colonne (dall'alto in basso, poi a destra) saltando le celle occupate."""
    col = row = 0
    for t in items:
        while (col, row) in occupied:
            row += 1
            if row >= rows:
                row, col = 0, col + 1
        t.col, t.row, t.cs, t.rs = col, row, 1, 1
        occupied.add((col, row))


def _feature_cells(cs: int, rs: int) -> set:
    return {(c, r) for c in range(cs) for r in range(rs)}


def featured_layout(games: list[Game], rows: int, featured: Game | None, portrait: bool = False,
                    label: str = "ultimo gioco") -> list[Tile]:
    """Ultimo gioco grande in alto a sinistra, gli altri a seguire."""
    tiles, occ = [], set()
    if featured is not None:
        cs, rs = (2, 1) if portrait else (2, min(2, rows))   # in verticale: due colonne su una riga sola
        tiles.append(Tile(featured.id, "feature", featured, subtitle=label, col=0, row=0, cs=cs, rs=rs))
        occ |= _feature_cells(cs, rs)
    rest = [Tile(g.id, "game", g, portrait=portrait) for g in games if g is not featured]
    flow(rest, rows, occ)
    return tiles + rest


def home_layout(rows: int, featured: Tile, under_feature: list[Tile], others: list[Tile]) -> list[Tile]:
    """Home stile Xbox 360: tessera grande, sotto di essa tessere piccole, a destra il resto."""
    featured.col, featured.row, featured.cs, featured.rs = 0, 0, 2, min(2, rows)
    occ = _feature_cells(2, featured.rs)
    flow(under_feature + others, rows, set(occ))
    # griglia ben squadrata: niente colonna finale mezza vuota (le ultime tessere, i giochi meno
    # recenti, lasciano il posto); la colonna resta solo se è l'unica dopo la tessera grande
    while others:
        last = max(t.col for t in others)
        in_last = [t for t in others if t.col == last]
        if len(in_last) >= rows or last <= 2:
            break
        others = [t for t in others if t.col != last]
    return [featured] + under_feature + others


# --------------------------------------------------------------------------- disegno

def _anim(parent, duration: int, on_value, easing=QEasingCurve.OutCubic) -> QVariantAnimation:
    a = QVariantAnimation(parent)
    a.setDuration(duration)
    a.setEasingCurve(easing)
    a.valueChanged.connect(on_value)
    return a


def _elide(text: str, font: QFont, width: float) -> str:
    return QFontMetrics(font).elidedText(text, Qt.ElideRight, int(max(10, width)))


def _relative(ts: float) -> str:
    from widgets import relative_time
    return relative_time(ts)


def _draw_logo(p: QPainter, r: QRectF, game, m: float) -> bool:
    """Sullo sfondo del gioco: il logotipo (Steam o scelto) in basso a sinistra al posto del titolo.
    False se il logo non c'è (o non si legge): allora si scrive il nome."""
    logo = covers.logo_for(game, dark_background=True, wait=False)
    if logo.isNull():
        return False
    lw, lh = logo.width() / logo.devicePixelRatio(), logo.height() / logo.devicePixelRatio()
    if lw <= 0 or lh <= 0:
        return False
    box_w, box_h = r.width() * 0.55, r.height() * 0.34
    k = min(box_w / lw, box_h / lh)
    tw, th = lw * k, lh * k
    p.drawPixmap(QRectF(r.x() + m, r.bottom() - m - th, tw, th), logo, QRectF(logo.rect()))
    return True


def _draw_feature_text(p: QPainter, r: QRectF, tile: Tile, lp: int, fg: QColor, dark_bg: bool):
    """Titolo + riga con l'ultimo avvio, in basso a sinistra della tessera grande."""
    game = tile.game
    m = lp * 1.2
    meta_f = theme.font_px(int(lp * 0.95))
    meta = _relative(game.last_played)
    mh = QFontMetrics(meta_f).height()
    p.setFont(meta_f)
    c = QColor(fg)
    c.setAlpha(210)
    p.setPen(c)
    p.drawText(QRectF(r.x() + m, r.bottom() - m - mh, r.width() - 2 * m, mh), Qt.AlignLeft | Qt.AlignVCenter, meta)

    bottom = r.bottom() - m - mh - lp * 0.4
    # sempre il nome scritto, come nelle altre tessere (niente logo: uno sì e gli altri no stona)
    tf = theme.font_px(int(lp * 2.3), QFont.Bold)
    p.setFont(tf)
    p.setPen(fg)
    th = QFontMetrics(tf).height()
    p.drawText(QRectF(r.x() + m, bottom - th, r.width() - 2 * m, th), Qt.AlignLeft | Qt.AlignVCenter,
               _elide(game.name, tf, r.width() - 2 * m))


def paint_tile(p: QPainter, r: QRectF, tile: Tile, hovered: bool, selected: bool, lp: int, dpr: float,
               music: tuple | None = None) -> None:
    """Disegna qualsiasi tessera nello stile corrente. `lp` = dimensione base del testo in pixel."""
    p.save()
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
    _paint_modern(p, r, tile, hovered, selected, lp, dpr, music)
    p.restore()


def _music_lines(music: tuple | None) -> tuple[str, str, bool]:
    if not music or not music[0]:
        return "", "", False
    title, artist, playing = music
    return title, artist, playing


_ART: "dict[tuple, QPixmap]" = {}
# tessere che mentre la tavola scorre si disegnano da un'immagine già pronta (le altre mostrano dati dal vivo
# o hanno un disegno animato: si ridisegnano sempre)
SPRITE_KINDS = {"game", "feature", "album", "mix", "playlist", "artist", "action", "group"}
SPRITE_LIMIT = 64
PAINTERS: dict = {}           # tipi di tessera aggiuntivi: kind -> funzione(p, r, tile, hovered, lp, dpr)
LIGHT_AWARE: set = {"storeitem"}   # tipi che sui fondi chiari si arrangiano da soli
PANELS: dict = {}             # tipi che si disegnano da soli, selezione compresa: kind -> f(p, r, tile, hov, sel, lp, dpr)


_ART_PENDING: set = set()


def _crop(img: QImage, w: int, h: int) -> QImage:
    img = img.scaled(w, h, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    return img.copy((img.width() - w) // 2, (img.height() - h) // 2, w, h)


def _art_job(path: str, w: int, h: int):
    """Nel thread: copertina letta già ridotta e ritagliata dal lettore (che non tiene il lock di Python)."""
    img = covers.read_fit(path, w, h)
    if img.isNull():
        return None
    return img if (img.width(), img.height()) == (w, h) else _crop(img, w, h)


def _art(path: str, title: str, artist: str, w: int, h: int, wait: bool = False) -> QPixmap | None:
    """Copertina (o immagine generata) ritagliata a w x h, in cache. Le copertine non ancora in memoria
    le legge un thread (prima si decodificavano tutte mentre si disegnava la scheda Musica): intanto
    None, e la griglia si ridisegna quando arrivano."""
    key = (path, title if not path else "", w, h)
    pm = _ART.get(key)
    if pm is not None:
        return pm
    import musiclib
    import workers

    def store(img):
        _ART_PENDING.discard(key)
        if img is None or img.isNull():
            img = _crop(musiclib.placeholder(title, artist, max(w, h), label=False), w, h)  # titolo già sotto
        if len(_ART) > 300:
            _ART.clear()
        _ART[key] = QPixmap.fromImage(img)
        return _ART[key]

    if not path:
        return store(None)
    if wait or not workers.ready():
        return store(_art_job(path, w, h))
    if key not in _ART_PENDING:
        _ART_PENDING.add(key)

        def done(img):
            store(img)
            covers._schedule_notify()
        workers.run(lambda: _art_job(path, w, h), done=done, fail=lambda e: done(None))
    covers.note_miss()                # disegnata col segnaposto: chi la tiene in cache la ridisegna dopo
    return None


def _draw_art(p: QPainter, target: QRectF, pm: QPixmap | None, w: int, h: int):
    if pm is None:
        p.fillRect(target, QColor(theme.SURFACE_2))     # in arrivo: riquadro neutro
    else:
        p.drawPixmap(target, pm, QRectF(0, 0, w, h))


def _chip(p: QPainter, r: QRectF, text: str, lp: int, m: float):
    chip_f = theme.font_px(int(lp * 0.72), QFont.Bold)
    p.setFont(chip_f)
    text = text.upper()
    cw = QFontMetrics(chip_f).horizontalAdvance(text) + lp
    chip = QRectF(r.x() + m, r.y() + m, cw, lp * 1.5)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.ACCENT))
    p.drawRoundedRect(chip, lp * 0.4, lp * 0.4)
    p.setPen(QColor(theme.ACCENT_TEXT))
    p.drawText(chip, Qt.AlignCenter, text)


def _paint_group(p: QPainter, r: QRectF, tile: Tile, hovered: bool, lp: int):
    """Tessera-intestazione di un gruppo (lettera, decennio…): vetro colorato con il nome in grande."""
    a = QColor(theme.ACCENT)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    a.setAlpha(120 if hovered else 92)
    g.setColorAt(0.0, a)
    a.setAlpha(36)
    g.setColorAt(1.0, a)
    p.fillRect(r, QColor(255, 255, 255, 16))
    p.fillRect(r, g)
    m = lp * 1.0
    big = len(tile.title) <= 2
    tf = theme.font_px(int(min(r.height() * 0.42, lp * 4.2) if big else lp * 1.5), QFont.Bold)
    p.setFont(tf)
    p.setPen(QColor("#ffffff"))
    p.drawText(r.adjusted(m, m, -m, -m * 2.2), (Qt.AlignLeft | Qt.AlignTop) if big else
               (Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap), tile.title)
    sf = theme.font_px(int(lp * 0.82))
    p.setFont(sf)
    p.setPen(QColor(255, 255, 255, 190))
    p.drawText(QRectF(r.x() + m, r.bottom() - m - lp * 1.4, r.width() - 2 * m, lp * 1.4),
               Qt.AlignLeft | Qt.AlignVCenter, tile.subtitle)


def _paint_album(p: QPainter, r: QRectF, tile: Tile, hovered: bool, lp: int, dpr: float):
    m = lp * 1.0
    w, h = max(1, int(r.width() * dpr)), max(1, int(r.height() * dpr))
    if tile.kind == "album":
        _draw_art(p, r, _art(tile.image, tile.title, tile.subtitle, w, h), w, h)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.5, QColor(0, 0, 0, 0))
        g.setColorAt(1.0, QColor(0, 0, 0, 205))
        p.fillRect(r, g)
        if hovered:
            p.fillRect(r, QColor(255, 255, 255, 22))
        if tile.badge:
            _chip(p, r, tile.badge, lp, m * 0.8)
        tf = theme.font_px(int(lp * 0.95), QFont.DemiBold)
        sf = theme.font_px(int(lp * 0.78))
        th, sh = QFontMetrics(tf).height(), QFontMetrics(sf).height()
        tw = r.width() - 1.6 * m
        p.setFont(tf)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(r.x() + m * 0.8, r.bottom() - m * 0.7 - sh - th, tw, th), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(tile.title, tf, tw))
        p.setFont(sf)
        p.setPen(QColor(255, 255, 255, 185))
        p.drawText(QRectF(r.x() + m * 0.8, r.bottom() - m * 0.7 - sh, tw, sh), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(tile.subtitle, sf, tw))
        return
    # mix consigliato: collage delle copertine, velo nel colore d'accento, titolo grande
    covers_ = list(tile.images)[:4] or [("", tile.title, "")]
    if len(covers_) in (2, 3):                       # collage 2x2 anche con 2-3 copertine
        covers_ = [covers_[i] for i in ([0, 1, 1, 0] if len(covers_) == 2 else [0, 1, 2, 0])]
    n = len(covers_)
    cells = [r] if n == 1 else (
        [QRectF(r.x(), r.y(), r.width() / 2, r.height()), QRectF(r.center().x(), r.y(), r.width() / 2, r.height())]
        if n == 2 else [QRectF(r.x() + (i % 2) * r.width() / 2, r.y() + (i // 2) * r.height() / 2,
                               r.width() / 2, r.height() / 2) for i in range(4)])
    for i, cell in enumerate(cells):
        path, title, artist = covers_[i % n]
        cw, ch = max(1, int(cell.width() * dpr)), max(1, int(cell.height() * dpr))
        _draw_art(p, cell, _art(path, title, artist, cw, ch), cw, ch)
    mix = tile.kind == "mix"
    if mix:
        veil = QLinearGradient(r.topLeft(), r.bottomRight())
        a = QColor(theme.ACCENT)
        a.setAlpha(215)
        veil.setColorAt(0.0, a)
        a.setAlpha(120)
        veil.setColorAt(0.55, a)
        veil.setColorAt(1.0, QColor(0, 0, 0, 120))
        p.fillRect(r, veil)
    shade = QLinearGradient(r.topLeft(), r.bottomLeft())
    shade.setColorAt(0.45, QColor(0, 0, 0, 0))
    shade.setColorAt(1.0, QColor(0, 0, 0, 200))
    p.fillRect(r, shade)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 18))
    if mix or tile.badge:
        _chip(p, r, tile.badge or "Consigliati per te", lp, m)
    tf = theme.font_px(int(lp * (2.2 if mix else 1.25)), QFont.Bold)
    sf = theme.font_px(int(lp * 0.95))
    th, sh = QFontMetrics(tf).height(), QFontMetrics(sf).height() * (2 if mix else 1)
    tw = r.width() - 2 * m - (lp * 4 if mix else 0)
    p.setFont(sf)
    p.setPen(QColor(255, 255, 255, 215))
    p.drawText(QRectF(r.x() + m, r.bottom() - m - sh, tw, sh), Qt.AlignLeft | Qt.AlignBottom | Qt.TextWordWrap,
               tile.subtitle)
    p.setFont(tf)
    p.setPen(QColor("#ffffff"))
    p.drawText(QRectF(r.x() + m, r.bottom() - m - sh - th - lp * 0.2, tw, th), Qt.AlignLeft | Qt.AlignVCenter,
               _elide(tile.title, tf, tw))
    if not mix:
        return
    d = lp * 3.2
    c = QRectF(r.right() - m - d, r.bottom() - m - d, d, d)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(c)
    s = d * 0.42
    p.drawPixmap(QRectF(c.center().x() - s / 2 + d * 0.04, c.center().y() - s / 2, s, s).toRect(),
                 icons.pixmap("play", theme.ACCENT, int(s)))


def _paint_tip(p: QPainter, r: QRectF, tile: Tile, hovered: bool, lp: int):
    """"Lo sapevi?": consiglio su come usare Qube, testo a capo."""
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, theme.qcolor(theme.SURFACE_3, 175))
    g.setColorAt(1, theme.qcolor(theme.SURFACE_2, 150))
    p.fillRect(r, g)
    edge = QColor(theme.ACCENT)
    p.fillRect(QRectF(r.x(), r.y(), max(3.0, lp * 0.25), r.height()), edge)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 16))
    m = lp * 1.0
    s = lp * 1.3
    p.drawPixmap(QRectF(r.x() + m, r.y() + m * 0.9, s, s).toRect(), icons.pixmap("info", theme.ACCENT_HOVER, int(s)))
    hf = theme.font_px(int(lp * 0.8), QFont.Bold)
    p.setFont(hf)
    p.setPen(QColor(theme.ACCENT_HOVER))
    p.drawText(QRectF(r.x() + m + s + lp * 0.5, r.y() + m * 0.9, r.width(), s), Qt.AlignLeft | Qt.AlignVCenter,
               (tile.subtitle or "Lo sapevi?").upper())
    top = r.y() + m * 0.9 + s + lp * 0.5
    box = QRectF(r.x() + m, top, r.width() - 2 * m, r.bottom() - top - m * 0.6)
    size = lp * 1.0
    while size > lp * 0.7:          # rimpicciolisce il testo finché non ci sta
        f = theme.font_px(int(size), QFont.DemiBold)
        need = QFontMetrics(f).boundingRect(box.toRect(), Qt.TextWordWrap, tile.title).height()
        if need <= box.height():
            break
        size -= lp * 0.06
    p.setFont(theme.font_px(int(size), QFont.DemiBold))
    p.setPen(QColor(theme.TEXT))
    p.drawText(box, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, tile.title)


def _paint_modern(p, r, tile, hovered, selected, lp, dpr, music):
    radius = max(8.0, lp * 0.75)
    if tile.kind in PANELS:                 # tessere che non sono riquadri (voci dell'elenco delle impostazioni)
        PANELS[tile.kind](p, r, tile, hovered, selected, lp, dpr)
        return
    clip = QPainterPath()
    clip.addRoundedRect(r, radius, radius)

    import skin
    skin.tile_under(p, r, radius, lp)

    p.save()
    p.setClipPath(clip)
    m = lp * 1.0
    fg = QColor("#ffffff")
    if tile.kind in PAINTERS:
        if not theme.DARK and tile.kind not in LIGHT_AWARE:
            # questi riquadri (meteo, amici, prestazioni, TV…) scrivono in chiaro: sui fondi chiari
            # hanno una base scura propria, mai testo bianco su bianco
            base = QLinearGradient(r.topLeft(), r.bottomLeft())
            base.setColorAt(0, QColor("#3a4047"))
            base.setColorAt(1, QColor("#22262b"))
            p.fillRect(r, base)
        PAINTERS[tile.kind](p, r, tile, hovered, lp, dpr)
    elif tile.kind in ("album", "mix", "playlist", "artist"):
        _paint_album(p, r, tile, hovered, lp, dpr)
    elif tile.kind == "group":
        _paint_group(p, r, tile, hovered, lp)
    elif tile.kind == "tip":
        _paint_tip(p, r, tile, hovered, lp)
    elif tile.kind in ("game", "feature"):
        game = tile.game
        import badges
        # con la fascia, la copertina sta tutta sotto (rimpicciolita): la tessera resta alta uguale, niente tagliato
        bh = badges.height(r) if badges.style_for(game) is not None else 0.0
        cr = r.adjusted(0, bh, 0, 0)
        cw, ch = int(cr.width()), max(1, int(cr.height()))
        # wait=False: le immagini non ancora in memoria le legge un thread; la tavola si ridisegna all'arrivo
        if tile.kind == "feature":
            pm = covers.render_feature(game, cw, ch, dpr, wait=False)
            if pm is None:
                pm = covers.render_tile(game, cw, ch, dpr, wait=False)[0]
        elif tile.portrait and r.height() > r.width():      # copertina verticale solo nelle tessere verticali
            pm = covers.render(game, cw, ch, dpr, wait=False)
        else:
            pm = covers.render_tile(game, cw, ch, dpr, wait=False)[0]
        p.drawPixmap(cr.topLeft(), pm)                 # la vista stringe la tessera (nxeview._tile_w): niente tagli
        # solo l'immagine: niente nome scritto sopra, quindi niente velo scuro per leggerlo
        if hovered:
            p.fillRect(r, QColor(255, 255, 255, 22))
        band = badges.paint(p, r, game)              # fascia del negozio in cima (STEAM, PC…)
        if tile.kind == "feature":
            chip_f = theme.font_px(int(lp * 0.72), QFont.Bold)
            p.setFont(chip_f)
            text = tile.subtitle.upper()
            cw = QFontMetrics(chip_f).horizontalAdvance(text) + lp
            skin.chip(p, QRectF(r.x() + m, r.y() + m + band, cw, lp * 1.5), text, lp)
        else:
            if tile.badge:
                _chip(p, r.adjusted(0, band, 0, 0), tile.badge, lp, m * 0.8)
            if covers.tile_is_background(game):     # solo lo sfondo del gioco: il logo (immagine) lo fa riconoscere
                _draw_logo(p, cr, game, m)
    else:
        icon_color, fg = skin.icon_fill(p, r, tile.kind == "music")
        if hovered:
            p.fillRect(r, QColor(255, 255, 255, 18))
        import tileart                              # disegno del sottomenu, animato sulla tessera scelta
        if skin.nxe():                              # solo NXE: cerchi come nel tema della console, sotto il disegno
            tileart.nxe_rings(p, r, tile.key, QColor(fg).lightness() > 200)
        tileart.paint(p, r, tile, icon_color, time.monotonic() if selected else None)
        title, artist, playing = _music_lines(music) if tile.kind == "music" else ("", "", False)
        text_r = QRectF(r)
        if tile.kind == "music" and title and tile.image and r.width() > r.height() * 1.25:
            # brano in riproduzione su un riquadro largo: la copertina a destra, sfumata nel colore d'accento
            side = r.height()
            ar = QRectF(r.right() - side, r.y(), side, side)
            w = h = max(1, int(side * dpr))
            _draw_art(p, ar, _art(tile.image, title, artist, w, h), w, h)
            fade = QLinearGradient(ar.topLeft(), ar.topRight())
            c0 = QColor(theme.ACCENT)
            fade.setColorAt(0.0, c0)
            c0 = QColor(c0)
            c0.setAlpha(0)
            fade.setColorAt(0.45, c0)
            p.fillRect(ar, fade)
            text_r = QRectF(r.x(), r.y(), r.width() - side * 0.7, r.height())
        r_full, r = r, text_r
        s = min(r.height() * 0.3, lp * 3)
        p.drawPixmap(QRectF(r.x() + m, r.y() + m, s, s).toRect(), icons.pixmap(tile.icon or "music", icon_color, int(s)))
        tf = skin.title_font(lp * 1.15)
        sf = theme.font_px(int(lp * 0.85))
        main_text = title or tile.title
        sub_text = (artist or ("In riproduzione" if playing else "In pausa")) if title else tile.subtitle
        th, sh = QFontMetrics(tf).height(), QFontMetrics(sf).height()
        p.setFont(tf)
        p.setPen(fg)
        p.drawText(QRectF(r.x() + m, r.bottom() - m - sh - th, r.width() - 2 * m, th), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(main_text, tf, r.width() - 2 * m))
        c = QColor(fg)
        c.setAlpha(190)
        p.setFont(sf)
        p.setPen(c)
        p.drawText(QRectF(r.x() + m, r.bottom() - m - sh, r.width() - 2 * m, sh), Qt.AlignLeft | Qt.AlignVCenter,
                   _elide(sub_text, sf, r.width() - 2 * m))
        r = r_full
    skin.tile_over(p, r, radius, lp)
    p.restore()

    p.setBrush(Qt.NoBrush)
    if selected:
        skin.focus(p, r, radius, lp)
    else:
        skin.tile_border(p, r, radius, lp, hovered)


def _paint_selected(p: QPainter, r: QRectF, radius: float, lp: float, mode: str):
    """La tessera scelta negli altri modi di selezione (Impostazioni › Aspetto)."""
    acc = QColor(theme.ACCENT)
    if mode == "solleva":
        # ombra più profonda, riflesso di luce in alto, filo chiaro sul bordo
        import skin
        skin.drop_shadow(p, r, radius, lp * 0.8, lp * 0.45, 85)
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        p.save()
        p.setClipPath(clip)
        sheen = QLinearGradient(r.topLeft(), QPointF(r.x() + r.width() * 0.55, r.y() + r.height() * 0.7))
        sheen.setColorAt(0, QColor(255, 255, 255, 64))
        sheen.setColorAt(0.45, QColor(255, 255, 255, 10))
        sheen.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillRect(r, sheen)
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 150), max(1.5, lp / 10)))
        p.drawRoundedRect(r.adjusted(0.75, 0.75, -0.75, -0.75), radius, radius)
        p.setPen(QPen(theme.qcolor(theme.ACCENT, 200), max(2.0, lp / 7)))
        o = max(2.0, lp / 6)
        p.drawRoundedRect(r.adjusted(-o, -o, o, o), radius + o, radius + o)
    elif mode == "barra":
        h = max(4.0, lp / 3.2)
        gap = max(3.0, lp / 4)
        bar = QRectF(r.x(), r.bottom() + gap, r.width(), h)
        p.setPen(Qt.NoPen)
        glow = theme.qcolor(theme.ACCENT, 60)
        p.setBrush(glow)
        p.drawRoundedRect(bar.adjusted(-2, -2, 2, 2), h, h)
        p.setBrush(acc)
        p.drawRoundedRect(bar, h / 2, h / 2)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 110), 1.2))
        p.drawRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    elif mode == "riempimento":
        # come la dashboard Metro: la tessera si colora del colore principale e ha un bordo pieno
        clip = QPainterPath()
        clip.addRoundedRect(r, radius, radius)
        p.save()
        p.setClipPath(clip)
        p.fillRect(r, theme.qcolor(theme.ACCENT, 70))
        p.restore()
        w = max(3.0, lp / 4)
        p.setPen(QPen(acc, w))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r.adjusted(w / 2, w / 2, -w / 2, -w / 2), max(0.0, radius - w / 2),
                          max(0.0, radius - w / 2))


# --------------------------------------------------------------------------- widget

class TileBoard(QWidget):
    """Tavola di tessere che scorre in orizzontale. Le tessere vengono generate da `builder(rows)`,
    così la disposizione si adatta all'altezza disponibile."""
    currentChanged = Signal(object)          # Tile | None
    activated = Signal(object)               # Tile
    contextRequested = Signal(object, QPoint)

    @property
    def top_pad(self) -> float:
        """Margine sopra e sotto le tessere: almeno quanto l'alone della tessera scelta (che cresce anche),
        così il bordo luminoso non viene tagliato in cima o in fondo."""
        # lo stesso per ogni tipo di selezione (il più ingombrante): cambiare selezione non cambia le righe
        import skin
        halo = max(skin.focus_margin(self.label_px), self.label_px * 2.4)
        return max(self._top_pad, halo + self.grow * max(1.4, theme.selection_grow()) + 1)

    @top_pad.setter
    def top_pad(self, v: float) -> None:
        self._top_pad = v

    def __init__(self, aspect: float = 2.05, min_unit_h: float = 110, max_unit_h: float = 160,
                 max_rows: int = 5, pad: float = 26, gap: float = 10, top_pad: float = 8, label_px: int = 13,
                 single_click: bool = True, grow: float = 0.0, parent=None):
        super().__init__(parent)
        self.aspect = aspect
        self.min_uh, self.max_uh, self.max_rows = min_unit_h, max_unit_h, max_rows
        self.label_px = label_px
        self.grow = grow
        self.pad, self.gap, self.top_pad = pad, gap, top_pad
        self.single_click = single_click                     # quanto si ingrandisce la tessera selezionata (pixel)
        self.builder: Callable[[int], list[Tile]] | None = None
        self.tiles: list[Tile] = []
        self.current = -1
        self.rows = 0
        self.uw = self.uh = 0.0
        self.music: tuple | None = None
        self.empty_text = ""
        self._hover = -1
        self._pressed = -1
        self._scroll = 0.0
        self._vscroll = 0.0              # righe in più di quelle che stanno (elenchi lunghi): scorre in verticale
        self._vscroll_nav = 0.0          # l'elenco delle categoria (Store, Impostazioni) scorre per conto suo
        self.on_change = None            # funzione(ricostruita: bool) per chi disegna sopra (bordi della dashboard)
        # movimento: scorrimento, ingrandimento della selezione e cornice che scivola seguono tutti lo stesso
        # orologio e inseguono il loro obiettivo da dove sono ADESSO. Premendo più volte in fretta l'obiettivo
        # cambia e il movimento continua da lì: niente ripartenze da capo, niente cose che tornano indietro.
        self._scroll_target = 0.0
        self._grow_v: dict[int, float] = {}  # indice -> quanto è ingrandita (0..1) la tessera adesso
        self._frame: QRectF | None = None    # cornice di selezione in viaggio (coordinate senza scorrimento)
        self._clock = QElapsedTimer()
        self._motion = QTimer(self, interval=15, timerType=Qt.PreciseTimer, timeout=self._motion_step)
        self._art_timer = QTimer(self, interval=40, timeout=self._art_tick)   # tessere con il disegno animato
        self._art_timer.start()
        # entrata delle tessere: scorrono dentro una colonna dopo l'altra, come sulla dashboard Xbox 360
        self._intro_ms = None            # None = nessuna animazione; altrimenti millisecondi trascorsi
        self._intro_dir = 1
        self._intro_dur = 520
        self._intro_stagger = 60
        self._intro_anim = QVariantAnimation(self)
        self._intro_anim.setEasingCurve(QEasingCurve.Linear)
        self._intro_anim.valueChanged.connect(self._set_intro)
        self._intro_anim.finished.connect(self._end_intro)
        self.edit_mode = False               # Home in modifica: le altre tessere si attenuano
        self.moving = False                  # la tessera selezionata si sta spostando
        self._layout_from: dict = {}         # indice -> rettangolo di prima (tessere che scivolano)
        self._layout_t = 1.0
        self._layout_anim = _anim(self, 200, self._set_layout_t)
        self._bump = (0, 0)
        self._bump_t = 0.0
        self._bump_anim = _anim(self, 220, self._set_bump, QEasingCurve.Linear)
        self.size_label = None               # funzione(tile) -> testo della misura (modifica)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        covers.watch(self)

    # --- dati
    def set_builder(self, builder: Callable[[int], list[Tile]], keep_key: str | None = None,
                    reset_scroll: bool = False, animate: bool = False):
        """Nuove tessere. animate=True: quelle che c'erano già scivolano dal posto vecchio a quello nuovo
        (spostamenti e cambi di misura nella Home in modifica)."""
        self.builder = builder
        if keep_key is None and self.current_tile():
            keep_key = self.current_tile().key
        if reset_scroll:
            self._scroll = self._scroll_target = 0.0
            self._vscroll = self._vscroll_nav = 0.0
        old = {t.key: self._base_rect(t) for t in self.tiles} if animate and self.uw else {}
        self._rebuild(keep_key)
        if old:
            self._layout_from = {i: old[t.key] for i, t in enumerate(self.tiles)
                                 if t.key in old and old[t.key] != self._base_rect(t)}
            if self._layout_from:
                self._layout_anim.stop()
                self._layout_anim.setStartValue(0.0)
                self._layout_anim.setEndValue(1.0)
                self._layout_anim.start()

    def _set_layout_t(self, v):
        self._layout_t = float(v)
        if self._layout_t >= 1.0:
            self._layout_from = {}
        self.update()

    def bump(self, dc: int, dr: int):
        """Piccolo urto della tessera selezionata contro il bordo (non si può andare oltre)."""
        self._bump = (dc, dr)
        self._bump_anim.stop()
        self._bump_anim.setStartValue(1.0)
        self._bump_anim.setEndValue(0.0)
        self._bump_anim.start()

    def _set_bump(self, v):
        self._bump_t = float(v)
        self.update()

    def _paint_rect(self, i: int) -> QRectF:
        """Rettangolo dove disegnare la tessera i adesso (durante lo scivolamento, tra il posto vecchio e
        quello nuovo; durante l'urto, spostato verso il bordo)."""
        r = self._rect(i)
        fr = self._layout_from.get(i) if self._layout_from else None
        if fr is not None:
            k = self._layout_t
            fr = fr.translated(-self._scroll, -self._vs(self.tiles[i]))
            r = QRectF(fr.x() + (r.x() - fr.x()) * k, fr.y() + (r.y() - fr.y()) * k,
                       fr.width() + (r.width() - fr.width()) * k, fr.height() + (r.height() - fr.height()) * k)
        if i == self.current and self._bump_t > 0:
            import math
            amp = self.label_px * 0.6 * math.sin(self._bump_t * math.pi)
            r = r.translated(self._bump[0] * amp, self._bump[1] * amp)
        return r

    def _rebuild(self, keep_key: str | None):
        self._metrics()
        self.tiles = self.builder(self.rows) if self.builder else []
        self._sprites = {}
        idx = next((i for i, t in enumerate(self.tiles) if t.key == keep_key), 0 if self.tiles else -1)
        self.current = -1
        self._hover = -1
        self.set_current(idx, animate=False, force_signal=True)
        self._scroll = self._scroll_target = max(0.0, min(self._scroll_target, self._max_scroll()))
        self._ensure_visible(self.current, animate=False)
        self.update()
        if self.on_change is not None:
            self.on_change(True)

    def current_tile(self) -> Tile | None:
        return self.tiles[self.current] if 0 <= self.current < len(self.tiles) else None

    def current_game(self) -> Game | None:
        t = self.current_tile()
        return t.game if t else None

    def enter_from(self, side: str):
        """Si entra nella griglia da un lato (passando da un'altra scheda): selezione sul primo riquadro
        da quel lato, nella riga più vicina a quella di prima."""
        if not self.tiles:
            return
        row = self.current_tile().row if self.current_tile() else 0
        if side == "left":
            key = lambda i: (self.tiles[i].col, abs(self.tiles[i].row - row))
        else:
            key = lambda i: (-(self.tiles[i].col + self.tiles[i].cs), abs(self.tiles[i].row - row))
        self.set_current(min(range(len(self.tiles)), key=key), animate=False)

    def select_key(self, key: str):
        idx = next((i for i, t in enumerate(self.tiles) if t.key == key), -1)
        if idx >= 0:
            self.set_current(idx)

    def _tile_area(self, i: int) -> QRectF:
        """Zona occupata dalla tessera i con ombra, ingrandimento e cornice di selezione."""
        if not (0 <= i < len(self.tiles)):
            return QRectF()
        r = self._rect(i)
        import skin
        base = max(self.label_px * 0.95 + 6, skin.focus_margin(self.label_px) + 3,      # comprende l'alone
                   skin.shadow_extent(self.label_px))                                # e l'ombra intera
        gx = self.grow
        gy = self.grow * max(1.0, r.height() / max(1.0, r.width()))
        return r.adjusted(-gx - base, -gy - base, gx + base, gy + base + self.label_px * 0.4)

    def _update_tiles(self, *indexes: int):
        """Ridisegna solo le tessere indicate (prima ogni spostamento della selezione ridisegnava tutta la
        tavola, e con lei lo sfondo a tutto schermo sotto)."""
        area = QRectF()
        for i in indexes:
            area = area.united(self._tile_area(i))
        if area.isValid():
            self.update(area.toAlignedRect())

    def set_current(self, i: int, animate: bool = True, force_signal: bool = False):
        i = max(-1, min(len(self.tiles) - 1, i))
        changed = i != self.current
        prev = self.current
        self.current = i
        if changed and animate and 0 <= prev < len(self.tiles) and 0 <= i < len(self.tiles):
            if self._frame is None:          # la cornice parte da dov'è la tessera di prima (o da dov'era già)
                self._frame = QRectF(self._base_rect(self.tiles[prev]))
            sounds.play("move")
        elif changed:
            self._frame = None
            self._grow_v = {i: 1.0} if i >= 0 else {}
        self._ensure_visible(i, animate)
        if changed or force_signal:
            self.currentChanged.emit(self.current_tile())
        if changed and animate:
            self._kick()
        else:
            self.update()

    # --- movimento (un solo orologio per tutto, obiettivi che si possono cambiare a metà)
    def _kick(self):
        if not self._motion.isActive():
            self._clock.start()
            self._motion.start()

    def _tau(self, base: float) -> float:
        return base * (1.15 if theme.MOTION == "morbide" else 0.6)

    def _motion_step(self):
        import math
        dt = min(0.05, max(0.001, self._clock.restart() / 1000.0))
        busy = False
        # scorrimento
        d = self._scroll_target - self._scroll
        scrolled = d != 0
        old_frame = self._frame
        if abs(d) > 0.4:
            self._scroll += d * (1 - math.exp(-dt / self._tau(0.075)))
            busy = True
        else:
            self._scroll = self._scroll_target
        # ingrandimento: la selezionata cresce, le altre tornano piano alla loro misura
        kg = 1 - math.exp(-dt / self._tau(0.05))
        for idx in list(self._grow_v):
            if idx != self.current:
                v = self._grow_v[idx] * (1 - kg)
                if v < 0.004:
                    del self._grow_v[idx]
                else:
                    self._grow_v[idx] = v
                    busy = True
        if self.current >= 0:
            v = self._grow_v.get(self.current, 0.0)
            if v < 0.996:
                self._grow_v[self.current] = v + (1 - v) * kg
                busy = True
            else:
                self._grow_v[self.current] = 1.0
        # cornice in viaggio verso la tessera selezionata
        if self._frame is not None and 0 <= self.current < len(self.tiles):
            to = self._base_rect(self.tiles[self.current])
            kf = 1 - math.exp(-dt / self._tau(0.045))
            f = self._frame
            nf = QRectF(f.x() + (to.x() - f.x()) * kf, f.y() + (to.y() - f.y()) * kf,
                        f.width() + (to.width() - f.width()) * kf, f.height() + (to.height() - f.height()) * kf)
            if max(abs(nf.x() - to.x()), abs(nf.y() - to.y()), abs(nf.width() - to.width()),
                   abs(nf.height() - to.height())) < 0.6:
                self._frame = None
            else:
                self._frame = nf
                busy = True
        else:
            self._frame = None
        if scrolled or self._intro_ms is not None or self.edit_mode:
            self.update()
            if scrolled and self.on_change is not None:
                self.on_change(False)
        else:                                 # fermi: si ridisegnano solo le tessere che cambiano
            area = QRectF()
            for idx in set(self._grow_v) | {self.current}:
                if 0 <= idx < len(self.tiles):
                    area = area.united(self._tile_area(idx))
            for fr in (old_frame, self._frame):
                if fr is not None:
                    m = self.label_px * 2 + self.grow * 2
                    area = area.united(fr.translated(-self._scroll, -self._cur_vs()).adjusted(-m, -m, m, m))
            if area.isValid():
                self.update(area.toAlignedRect())
        if not busy:
            self._motion.stop()

    def scrolling(self) -> bool:
        return abs(self._scroll_target - self._scroll) > 0.4

    # --- geometria
    def _metrics(self):
        avail = max(1.0, self.height() - 2 * self.top_pad)
        rows = int((avail + self.gap) // (self.min_uh + self.gap))
        self.rows = max(1, min(self.max_rows, rows))
        self.uh = min(self.max_uh, (avail - self.gap * (self.rows - 1)) / self.rows)
        self.uw = self.uh * self.aspect

    def _base_rect(self, t: Tile) -> QRectF:
        return QRectF(self.pad + t.col * (self.uw + self.gap), self.top_pad + t.row * (self.uh + self.gap),
                      t.cs * self.uw + (t.cs - 1) * self.gap, t.rs * self.uh + (t.rs - 1) * self.gap)

    def _rect(self, i: int) -> QRectF:
        return self._base_rect(self.tiles[i]).translated(-self._scroll, -self._vs(self.tiles[i]))

    def _cur_vs(self) -> float:
        return self._vs(self.tiles[self.current]) if 0 <= self.current < len(self.tiles) else self._vscroll

    def _vs(self, t: Tile) -> float:
        """Scorrimento verticale della tessera: le categorie (navrow) e gli elementi sono due elenchi separati."""
        return self._vscroll_nav if t.kind == "navrow" else self._vscroll

    def _max_scroll(self) -> float:
        if not self.tiles:
            return 0.0
        right = max(self._base_rect(t).right() for t in self.tiles)
        if self.edit_mode:
            right += self.uw + self.gap          # in modifica c'è una colonna vuota in più dove spostare
        return max(0.0, right + self.pad - self.width())

    def _ensure_visible(self, i: int, animate: bool = True):
        if not (0 <= i < len(self.tiles)):
            return
        r = self._base_rect(self.tiles[i])
        target = self._scroll_target          # si ragiona su dove si sta andando, non su dove si è a metà strada
        margin = self.pad + self.grow
        if r.left() - target < margin:
            target = r.left() - margin if i else 0.0
        elif r.right() - target > self.width() - margin:
            target = r.right() - (self.width() - margin)
        target = max(0.0, min(self._max_scroll(), target))
        # in verticale: se l'elenco ha più righe di quante ne stanno, scorre per tenere visibile la scelta;
        # categorie ed elementi scorrono ognuno per conto suo (gli elementi non si tagliano se scendi nell'elenco)
        nav = self.tiles[i].kind == "navrow"
        group = [t for t in self.tiles if (t.kind == "navrow") == nav]
        bottom = max((self._base_rect(t).bottom() for t in group), default=0.0)
        vmax = max(0.0, bottom + self.top_pad + self.grow - self.height())
        v = self._vscroll_nav if nav else self._vscroll
        if r.bottom() - v > self.height() - self.top_pad - self.grow:
            v = r.bottom() - (self.height() - self.top_pad - self.grow)
        elif r.top() - v < self.top_pad + self.grow:
            v = r.top() - self.top_pad - self.grow
        v = max(0.0, min(vmax, v))
        if abs(v - (self._vscroll_nav if nav else self._vscroll)) > 0.5:
            if nav:
                self._vscroll_nav = v
            else:
                self._vscroll = v
            self.update()
        if animate and abs(target - self._scroll) > 1:
            self._scroll_target = target
            self._kick()
        else:
            self._set_scroll(target)

    def _set_scroll(self, v):
        self._scroll = self._scroll_target = float(v)
        self.update()
        if self.on_change is not None:
            self.on_change(False)

    # --- animazione di entrata
    def hold_intro(self):
        """Nasconde le tessere in attesa di play_intro() (es. durante il video di avvio)."""
        self._intro_anim.stop()
        self._intro_ms = 0.0
        self.update()

    def play_intro(self, direction: int = 1, duration: int = 520, stagger: int = 60):
        self._sprites = {}               # durante l'entrata ogni tessera si disegna una volta sola
        self._intro_dir = 1 if direction >= 0 else -1
        self._intro_dur, self._intro_stagger = duration, stagger
        cols = max((t.col for t in self.tiles), default=0) + self.max_rows
        self._intro_anim.stop()
        self._intro_anim.setDuration(duration + stagger * min(cols, 12))
        self._intro_anim.setStartValue(0.0)
        self._intro_anim.setEndValue(float(duration + stagger * min(cols, 12)))
        self._intro_ms = 0.0
        self._intro_anim.start()

    def _set_intro(self, v):
        self._intro_ms = float(v)
        self.update()

    def _art_tick(self):
        if not self.isVisible() or not self.hasFocus() or self._intro_ms is not None:
            return
        t = self.current_tile()
        if t is not None:
            import tileart
            if tileart.animated(t):
                self.update(self._tile_area(self.current).toAlignedRect())

    def _end_intro(self):
        self._intro_ms = None
        self._sprites = {}
        self.update()

    def _sprite(self, i: int, r: QRectF, dpr: float):
        """Tessera già disegnata (con l'ombra) per i fotogrammi dell'animazione d'entrata e dello scorrimento:
        prima ogni fotogramma ridisegnava tutte le tessere (immagini ritagliate, sfumature, testi). Non si tiene
        quella disegnata col segnaposto (copertina ancora in arrivo): si rifà quando arriva."""
        import covers
        sprites = self.__dict__.setdefault("_sprites", {})
        tile = self.tiles[i]
        key = (i, id(tile), tile.key, tile.kind, tile.portrait, round(r.width(), 1), round(r.height(), 1), dpr,
               covers.generation(), theme.ACCENT, tile.title, tile.subtitle, tile.badge,
               tile.game.name if tile.game is not None else "")
        hit = sprites.get(i)
        if hit is not None and hit[0] == key:
            sprites[i] = sprites.pop(i)              # usata ora: è l'ultima a uscire dalla cache
            return hit[1], hit[2]
        misses = covers.misses()
        import skin
        m = max(4.0, self.label_px * 0.6, skin.shadow_extent(self.label_px))   # spazio per l'ombra e la cornice
        pm = QPixmap(max(1, int((r.width() + 2 * m) * dpr)), max(1, int((r.height() + 2 * m) * dpr)))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        sp = QPainter(pm)
        sp.setRenderHint(QPainter.Antialiasing)
        paint_tile(sp, QRectF(m, m, r.width(), r.height()), tile, False, False, self.label_px, dpr,
                   self.music if tile.kind == "music" else None)
        sp.end()
        sprites.pop(i, None)
        if covers.misses() == misses:
            while len(sprites) >= SPRITE_LIMIT:      # le meno usate escono (a 4K una tessera è quasi 1 MB)
                sprites.pop(next(iter(sprites)))
            sprites[i] = (key, pm, m)
        return pm, m

    def _intro_progress(self, t: Tile, first_col: int) -> float:
        if self._intro_ms is None:
            return 1.0
        order = (t.col - first_col) if self._intro_dir > 0 else (first_col + 8 - t.col)
        delay = max(0, order) * self._intro_stagger + t.row * self._intro_stagger * 0.35
        x = max(0.0, min(1.0, (self._intro_ms - delay) / self._intro_dur))
        return 1 - (1 - x) ** 3

    def _neighbor(self, key) -> int:
        """Tessera più vicina nella direzione indicata (navigazione spaziale)."""
        if self.current < 0:
            return 0 if self.tiles else -1
        cur = self._base_rect(self.tiles[self.current])
        best, best_score = -1, None
        for i, t in enumerate(self.tiles):
            if i == self.current:
                continue
            r = self._base_rect(t)
            if key == Qt.Key_Right:
                if r.left() < cur.right() - 1:
                    continue
                primary = r.left() - cur.right()
                overlap = min(r.bottom(), cur.bottom()) - max(r.top(), cur.top())
                secondary = abs(r.top() - cur.top()) if overlap > 0 else 10_000 + abs(r.center().y() - cur.center().y())
            elif key == Qt.Key_Left:
                if r.right() > cur.left() + 1:
                    continue
                primary = cur.left() - r.right()
                overlap = min(r.bottom(), cur.bottom()) - max(r.top(), cur.top())
                secondary = abs(r.top() - cur.top()) if overlap > 0 else 10_000 + abs(r.center().y() - cur.center().y())
            elif key == Qt.Key_Down:
                if r.top() < cur.bottom() - 1:
                    continue
                primary = r.top() - cur.bottom()
                overlap = min(r.right(), cur.right()) - max(r.left(), cur.left())
                secondary = abs(r.left() - cur.left()) if overlap > 0 else 10_000 + abs(r.center().x() - cur.center().x())
            else:  # Up
                if r.bottom() > cur.top() + 1:
                    continue
                primary = cur.top() - r.bottom()
                overlap = min(r.right(), cur.right()) - max(r.left(), cur.left())
                secondary = abs(r.left() - cur.left()) if overlap > 0 else 10_000 + abs(r.center().x() - cur.center().x())
            score = (secondary >= 10_000, primary, secondary)
            if best_score is None or score < best_score:
                best, best_score = i, score
        return best

    # --- eventi
    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            n = self._neighbor(k)
            if n >= 0:
                self.set_current(n)
            else:
                e.ignore()     # bordo: il genitore lo usa (sezioni sopra/sotto, scheda vicina a destra/sinistra)
            return
        if k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select) and self.current_tile():
            self._try_activate(self.current_tile())
            return
        if k == Qt.Key_Menu and self.current_tile():
            r = self._rect(self.current)
            self.contextRequested.emit(self.current_tile(), self.mapToGlobal(r.center().toPoint()))
            return
        super().keyPressEvent(e)

    def _hit(self, pos) -> int:
        return next((i for i in range(len(self.tiles)) if self._rect(i).contains(pos)), -1)

    def mouseMoveEvent(self, e):
        h = self._hit(e.position())
        if h != self._hover:
            old, self._hover = self._hover, h
            self.setCursor(Qt.PointingHandCursor if h >= 0 else Qt.ArrowCursor)
            self._update_tiles(old, h)

    def leaveEvent(self, e):
        old, self._hover = self._hover, -1
        self._update_tiles(old)

    def mousePressEvent(self, e):
        self.setFocus()
        hit = self._hit(e.position())
        self._pressed = hit if e.button() == Qt.LeftButton else -1
        if hit >= 0:
            self.set_current(hit)
        if e.button() == Qt.RightButton and hit >= 0:
            self.contextRequested.emit(self.tiles[hit], e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        if self.single_click and e.button() == Qt.LeftButton and self._pressed >= 0 \
                and self._hit(e.position()) == self._pressed:
            self._try_activate(self.tiles[self._pressed])
        self._pressed = -1

    def mouseDoubleClickEvent(self, e):
        hit = self._hit(e.position())
        if not self.single_click and hit >= 0:
            self._try_activate(self.tiles[hit])

    def _try_activate(self, tile):
        """A su un riquadro: se non fa niente (solo informazioni) suona «bloccato» invece della conferma."""
        check = getattr(self, "can_activate", None)
        if check is not None and not check(tile):
            sounds.play("blocked")
            return
        sounds.play("enter")
        self.activated.emit(tile)

    def wheelEvent(self, e):
        """Rotellina: scorrimento morbido (gli scatti si sommano a dove si sta già andando)."""
        d = e.angleDelta().y() or e.angleDelta().x()
        self._scroll_target = max(0.0, min(self._max_scroll(), self._scroll_target - d * 1.6))
        self._kick()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        old_rows = self.rows
        self._metrics()
        if self.rows != old_rows and self.builder:
            t = self.current_tile()
            self._rebuild(t.key if t else None)
        else:
            self._scroll = self._scroll_target = max(0.0, min(self._scroll_target, self._max_scroll()))
            self._ensure_visible(self.current, animate=False)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.tiles:
            if self.empty_text:
                p.setFont(theme.font_px(int(self.label_px * 1.8), QFont.Normal))
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(self.pad, self.top_pad, self.width() - 2 * self.pad, self.uh or 100),
                           Qt.AlignLeft | Qt.AlignVCenter, self.empty_text)
            return
        dpr = self.devicePixelRatioF()
        order = [i for i in range(len(self.tiles)) if i != self.current] + \
                ([self.current] if self.current >= 0 else [])
        first_col = int(self._scroll // (self.uw + self.gap)) if self.uw else 0
        dirty = QRectF(e.rect())
        partial = dirty.width() < self.width() - 1 or dirty.height() < self.height() - 1
        if self.edit_mode:
            self._paint_cells(p)
        animating = bool(self._layout_from) or self._bump_t > 0
        sliding = self.scrolling()
        for i in order:
            r = self._paint_rect(i) if animating else self._rect(i)
            if r.right() < -50 or r.left() > self.width() + 50:
                continue
            if partial and self._intro_ms is None and not animating and not self._tile_area(i).intersects(dirty):
                continue                   # fuori dalla zona da ridisegnare: niente lavoro
            k = self._intro_progress(self.tiles[i], first_col)
            if k <= 0:
                continue
            p.setOpacity(k)
            r = r.translated((1 - k) * self.uw * 0.7 * self._intro_dir, 0)
            if i != self.current and i != self._hover and not self.edit_mode and (
                    self._intro_ms is not None or (sliding and not animating and self.tiles[i].kind in SPRITE_KINDS
                                                   and self._grow_v.get(i, 0.0) <= 0.0)):
                # durante l'entrata, e mentre la tavola scorre, le tessere ferme sono immagini già pronte:
                # prima a ogni fotogramma dello scorrimento si ridisegnavano tutte (ombre, sfumature, testi),
                # e a 4K un fotogramma arrivava a 70 ms
                pm, m = self._sprite(i, r, dpr)
                p.drawPixmap(QPointF(r.x() - m, r.y() - m), pm)
                continue
            selected = i == self.current and (self.hasFocus() or self.grow > 0)
            gliding = selected and self._frame is not None
            gv = self._grow_v.get(i, 0.0)
            if gv > 0 and self.grow > 0:
                g = self.grow * gv * theme.selection_grow()
                r = r.adjusted(-g, -g * r.height() / r.width(), g, g * r.height() / r.width())
            paint_tile(p, r, self.tiles[i], i == self._hover and i != self.current, selected and not gliding,
                       self.label_px, dpr, self.music if self.tiles[i].kind == "music" else None)
            if gliding:
                self._paint_glide(p, r)
            if self.edit_mode:
                self._paint_edit(p, r, self.tiles[i], i == self.current)
        p.setOpacity(1)

    def _paint_cells(self, p: QPainter):
        """Home in modifica: le celle libere della griglia, appena accennate (dove si può spostare)."""
        if not self.uw or not self.rows:
            return
        used = set()
        for t in self.tiles:
            used |= {(t.col + i, t.row + j) for i in range(t.cs) for j in range(t.rs)}
        cols = (max((t.col + t.cs for t in self.tiles), default=0)) + 1
        radius = max(6.0, self.label_px * 0.6)
        p.save()
        p.setBrush(QColor(255, 255, 255, 10))
        pen = QPen(QColor(255, 255, 255, 34), max(1.0, self.label_px / 12))
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        for col in range(cols):
            for row in range(self.rows):
                if (col, row) in used:
                    continue
                r = QRectF(self.pad + col * (self.uw + self.gap) - self._scroll,
                           self.top_pad + row * (self.uh + self.gap), self.uw, self.uh)
                if r.right() < 0 or r.left() > self.width():
                    continue
                p.drawRoundedRect(r.adjusted(2, 2, -2, -2), radius, radius)
        p.restore()

    def _disc_badge(self, p: QPainter, r: QRectF, tile: Tile):
        """Home in modifica: sul riquadro al cui posto compare il disco inserito, un'etichetta «CD / DVD»."""
        if not getattr(tile, "disc_host", False):
            return
        import i18n
        lp = self.label_px
        f = theme.font_px(int(lp * 0.78), QFont.Bold)
        text = i18n.tr("CD / DVD qui")
        tw = QFontMetrics(f).horizontalAdvance(text) + lp * 2.6
        chip = QRectF(r.x() + lp * 0.6, r.y() + lp * 0.6, tw, lp * 1.6)
        p.save()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.ACCENT))
        p.drawRoundedRect(chip, lp * 0.8, lp * 0.8)
        ic = icons.pixmap("disc", "#ffffff", int(lp * 1.05))
        p.drawPixmap(QRectF(chip.x() + lp * 0.45, chip.y() + lp * 0.28, lp * 1.05, lp * 1.05), ic, QRectF(ic.rect()))
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(chip.adjusted(lp * 1.7, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft | Qt.TextDontClip, text)
        p.restore()

    def _paint_edit(self, p: QPainter, r: QRectF, tile: Tile, current: bool):
        lp = self.label_px
        radius = max(8.0, lp * 0.75)
        fixed = getattr(tile, "ref", None) is None
        if not current:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 160 if fixed else 115))
            p.drawRoundedRect(r, radius, radius)
            self._disc_badge(p, r, tile)
            return
        self._disc_badge(p, r, tile)
        text = self.size_label(tile) if self.size_label else ""
        if fixed:
            text = "automatico"
        if text:
            f = theme.font_px(int(lp * 0.8), QFont.Bold)
            p.setFont(f)
            tw = QFontMetrics(f).horizontalAdvance(text.upper()) + lp * 1.2
            chip = QRectF(r.right() - tw - lp * 0.6, r.bottom() - lp * 2.2, tw, lp * 1.6)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(chip, lp * 0.5, lp * 0.5)
            p.setPen(QColor("#ffffff"))
            p.drawText(chip, Qt.AlignCenter, text.upper())
        if self.moving:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 70))
            p.drawRoundedRect(r, radius, radius)
            a = lp * 0.9
            c = r.center()
            p.setBrush(QColor("#ffffff"))
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPolygonF
            for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                tip = QPointF(c.x() + dx * (r.width() / 2 - a * 0.6), c.y() + dy * (r.height() / 2 - a * 0.6))
                base = QPointF(tip.x() - dx * a, tip.y() - dy * a)
                side = QPointF(dy * a * 0.7, dx * a * 0.7)
                p.drawPolygon(QPolygonF([tip, base + side, base - side]))

    def _paint_glide(self, p: QPainter, to: QRectF):
        """La cornice di selezione scivola dalla tessera di prima a quella nuova (e si adatta alla misura)."""
        if self._frame is None:
            return
        r = self._frame.translated(-self._scroll, -self._cur_vs())
        if to.width() > 0 and self._frame.width() > 0:   # segue anche l'ingrandimento della tessera
            gx = (to.width() - self._base_rect(self.tiles[self.current]).width()) / 2
            gy = (to.height() - self._base_rect(self.tiles[self.current]).height()) / 2
            r = r.adjusted(-gx, -gy, gx, gy)
        lp = self.label_px
        radius = max(8.0, lp * 0.75)
        w = max(2.5, lp / 5)
        o = w / 2 + max(2.0, lp / 6)
        p.save()
        p.setOpacity(1.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.ACCENT), w))
        p.drawRoundedRect(r.adjusted(-o, -o, o, o), radius + o, radius + o)
        p.restore()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()
