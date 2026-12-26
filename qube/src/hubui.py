"""Scheda Impostazioni di qView come la guida della Xbox 360: a sinistra un elenco verticale di categorie,
a destra i sottomenu della categoria scelta a riquadri. Spostandosi nell'elenco i riquadri cambiano subito."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

import icons
import skin
import theme
from qsettings import SECTION_INFO
from tiles import PANELS, Tile

NAV_CS = 4          # larghezza delle voci dell'elenco, in colonne
SUB_COL = NAV_CS    # prima colonna dei riquadri
SUB_CS = 2
SUB_RS = 2

# chiave, titolo, descrizione, icona, contenuto: sezioni delle impostazioni o voci speciali
CATEGORIES = [
    ("cat:games", "Giochi", "Libreria, avvio e Minecraft", "library", ["games", "launch", "minecraft"]),
    ("cat:media", "Media", "TV, video e meteo", "tv", ["tv", "weather"]),
    ("cat:system", "Sistema", "Profilo, aspetto, schermo, audio, controller e altro",
     "gear", ["profile", "appearance", "display", "audio", "controller", "network", "performance", "about", "exit"]),
]   # lo Store è una scheda (o un'app sulla NXE), non una voce delle impostazioni

STORE_INFO = {
    "store:themes": ("Temi completi", "Stile, colori e sfondo in un colpo solo", "palette"),
    "store:fonts": ("Caratteri", "Scarica nuovi caratteri per l'interfaccia", "font"),
    "store:backgrounds": ("Sfondi", "Sfondi dello stile, colore e copertine", "monitor"),
    "store:sounds": ("Suoni", "Pacchetti di effetti sonori dell'interfaccia", "volume"),
    "store:icons": ("Icone", "Pacchetti di icone dell'interfaccia", "image"),
}


def builder(dash, current: str):
    """Disposizione: le categorie in colonna, i riquadri della categoria `current` in griglia accanto."""
    def build(rows: int) -> list[Tile]:
        tiles: list[Tile] = []
        for i, (key, title, desc, icon, _items) in enumerate(CATEGORIES):
            t = Tile(key, "navrow", title=title, subtitle=desc, icon=icon, data=(key == current))
            t.col, t.row, t.cs, t.rs = 0, i, NAV_CS, 1
            tiles.append(t)
        items = next(c[4] for c in CATEGORIES if c[0] == current)
        per_col = max(1, rows // SUB_RS)
        for j, item in enumerate(items):
            t = _item_tile(dash, item)
            t.col, t.row = grid_pos(j, len(items), per_col, SUB_COL)
            t.cs, t.rs = SUB_CS, SUB_RS
            tiles.append(t)
        return tiles
    return build


def grid_pos(j: int, n: int, per_col: int, first_col: int) -> tuple[int, int]:
    """Posto del riquadro j di n: tre per riga finché stanno in altezza, poi per colonne (si scorre a destra)."""
    if n <= per_col * 3:
        return first_col + (j % 3) * SUB_CS, (j // 3) * SUB_RS
    return first_col + (j // per_col) * SUB_CS, (j % per_col) * SUB_RS


def _item_tile(dash, item: str) -> Tile:
    if item == "exit":
        return Tile("exit", "action", title="Chiudi Qube", subtitle="Termina Qube del tutto", icon="power",
                    action=dash.quit_requested.emit)
    if item.startswith("store:"):
        title, desc, icon = STORE_INFO[item]
        cat = item.split(":", 1)[1]
        return Tile(item, "action", title=title, subtitle=desc, icon=icon,
                    action=lambda c=cat: dash.open_store(c))
    title, desc, icon = SECTION_INFO[item]
    if item == "appearance":                      # Aspetto: temi installati con l'anteprima, come lo Store
        return Tile(item, "action", title=title, subtitle=desc, icon=icon, action=lambda: dash.open_look())
    return Tile(item, "action", title=title, subtitle=desc, icon=icon,
                action=lambda k=item: dash.open_settings.emit(k))


def first_item(board, cat_key: str):
    """Indice del primo riquadro della categoria (A su una voce dell'elenco ci entra)."""
    for i, t in enumerate(board.tiles):
        if t.kind != "navrow":
            return i
    return None


# --------------------------------------------------------------------------- disegno delle voci

def _paint_navrow(p: QPainter, r: QRectF, tile: Tile, hovered: bool, selected: bool, lp: float, dpr: float):
    active = bool(tile.data)
    k = skin.kind()
    radius = theme.radius(max(6.0, lp * 0.5), r.width(), r.height())
    p.save()
    if selected:
        skin.row(p, r, radius, lp, True, hovered)
    elif active:
        # categoria aperta ma la selezione è sui riquadri: resta evidenziata, più tenue
        if k == "gloss":
            skin.row(p, r, radius, lp, False, True)
        else:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.ACCENT, 46))
            p.drawRoundedRect(r, radius, radius)
        p.fillRect(QRectF(r.x(), r.y() + r.height() * 0.18, max(3.0, lp * 0.22), r.height() * 0.64),
                   QColor(theme.ACCENT))
    else:
        skin.row(p, r, radius, lp, False, hovered)
    fg = skin.row_text(selected)
    if not selected and not active:
        fg = QColor(fg)
        fg.setAlpha(205)
    h = r.height()
    m = h * 0.3
    icon_s = h * 0.38
    p.drawPixmap(QRectF(r.x() + m, r.center().y() - icon_s / 2, icon_s, icon_s).toRect(),
                 icons.pixmap(tile.icon, fg.name(), max(8, int(icon_s)), dpr))
    tx = r.x() + m * 1.6 + icon_s
    f = skin.title_font(h * 0.27)
    p.setFont(f)
    p.setPen(fg)
    title = skin.case(tile.title)
    fm = QFontMetricsF(f)
    ty = r.y() + h * 0.18
    p.drawText(QRectF(tx, ty, r.right() - tx - m * 1.8, fm.height()), Qt.AlignLeft | Qt.AlignVCenter,
               fm.elidedText(title, Qt.ElideRight, r.right() - tx - m * 1.8))
    sf = theme.font_px(max(9, int(h * 0.16)))
    p.setFont(sf)
    sub = QColor(fg)
    sub.setAlpha(170)
    p.setPen(sub)
    sfm = QFontMetricsF(sf)
    p.drawText(QRectF(tx, ty + fm.height() + h * 0.02, r.right() - tx - m * 1.8, sfm.height()),
               Qt.AlignLeft | Qt.AlignVCenter,
               sfm.elidedText(tile.subtitle, Qt.ElideRight, r.right() - tx - m * 1.8))
    # freccia: la categoria si apre a destra
    cx, cy, s = r.right() - m * 1.1, r.center().y(), h * 0.09
    pen = QPen(fg, max(1.5, h * 0.03))
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline([QPointF(cx - s, cy - s * 1.6), QPointF(cx + s * 0.6, cy), QPointF(cx - s, cy + s * 1.6)])
    p.restore()


PANELS["navrow"] = _paint_navrow
