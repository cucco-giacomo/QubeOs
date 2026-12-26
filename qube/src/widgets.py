"""Componenti dell'interfaccia condivisi: modello, griglia di copertine,
barre di navigazione, pannello dettagli e finestra di modifica."""
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal,
)
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
)
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QListView, QPushButton, QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget,
)

import covers
import icons
import sounds
import theme
from library import Game

GAME_ROLE = Qt.UserRole + 1
PLATFORM_LABEL = {"steam": "STEAM", "manual": "PC"}
PLATFORM_NAME = {"steam": "Steam", "epic": "Epic Games", "riot": "Riot Games", "gog": "GOG",
                 "ubisoft": "Ubisoft Connect", "ea": "EA app", "minecraft": "Minecraft", "retroarch": "RetroArch",
                 "manual": "PC"}
STORE_ORDER = ["steam", "epic", "riot", "gog", "ubisoft", "ea", "minecraft", "retroarch"]

# Stile Moderno: copertine verticali
CARD_W = 158
COVER_H = 222
CELL_H = COVER_H + 48 + 22
MIN_CELL_W = CARD_W + 26
RADIUS = 10


def relative_time(ts: float, prefix: bool = True) -> str:
    if not ts:
        return "Mai avviato" if prefix else "mai"
    d = time.time() - ts
    if d < 60:
        s = "adesso"
    elif d < 3600:
        s = f"{int(d // 60)} min fa"
    elif d < 86400:
        h = int(d // 3600)
        s = f"{h} {'ora' if h == 1 else 'ore'} fa"
    elif d < 2 * 86400:
        s = "ieri"
    elif d < 30 * 86400:
        s = f"{int(d // 86400)} giorni fa"
    else:
        s = ("il " if prefix else "") + datetime.fromtimestamp(ts).strftime("%d/%m/%Y")
    return f"Avviato {s}" if prefix else s


# --------------------------------------------------------------------------- modello

class GameModel(QAbstractListModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._games: list[Game] = []

    def set_games(self, games: list[Game]) -> None:
        self.beginResetModel()
        self._games = list(games)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._games)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        g = self._games[index.row()]
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return g.name
        if role == GAME_ROLE:
            return g
        return None

    def row_of(self, game_id: str) -> int:
        return next((i for i, g in enumerate(self._games) if g.id == game_id), -1)

    def game_changed(self, game: Game) -> None:
        row = self.row_of(game.id)
        if row >= 0:
            idx = self.index(row)
            self.dataChanged.emit(idx, idx)


SECTIONS = {
    "all": ("Tutti i giochi", "library", "tutti"),
    "recent": ("Recenti", "clock", "recenti"),
    "steam": ("Steam", "gamepad", "steam"),
    "epic": ("Epic Games", "gamepad", "epic"),
    "riot": ("Riot Games", "gamepad", "riot"),
    "gog": ("GOG", "gamepad", "gog"),
    "ubisoft": ("Ubisoft Connect", "gamepad", "ubisoft"),
    "ea": ("EA app", "gamepad", "ea"),
    "minecraft": ("Minecraft", "cube", "minecraft"),
    "manual": ("Aggiunti a mano", "monitor", "pc"),
}
ALWAYS_SHOWN = ("all", "recent", "steam", "manual")   # le altre voci compaiono solo se hanno giochi


def game_folder(g: Game | None) -> Path | None:
    """Cartella del gioco (installazione del negozio, o quella dell'eseguibile)."""
    if g is None:
        return None
    if g.install_dir and Path(g.install_dir).is_dir():
        return Path(g.install_dir)
    if g.exe and Path(g.exe).parent.is_dir():
        return Path(g.exe).parent
    if g.platform == "steam" and g.steam_appid:
        import steam
        d = steam.install_dir(g.steam_appid)
        return d if d is not None and d.is_dir() else None
    return None


# voci che non compaiono in «Tutti i giochi»: i pacchetti e i client di Minecraft hanno la loro voce
# (restano in Recenti, se li hai usati, e si trovano cercandoli per nome)
NOT_IN_ALL = {"minecraft"}


def group_minecraft(games: list) -> list:
    """Istanze e client di Minecraft raccolti in una sola voce «Minecraft» (al posto del primo, con la data
    dell'ultimo usato): aprendola si vedono tutte le istanze (Libreria › Minecraft)."""
    mc = [g for g in games if g.platform == "minecraft"]
    if not mc:
        return list(games)
    import dataclasses
    rep = max(mc, key=lambda g: g.last_played)
    grp = dataclasses.replace(rep, name="Minecraft")
    grp.qube_group = "minecraft"
    out, placed = [], False
    for g in games:
        if g.platform != "minecraft":
            out.append(g)
        elif not placed:
            out.append(grp)
            placed = True
    return out


def is_group(g) -> bool:
    return getattr(g, "qube_group", "") == "minecraft"


def in_all(g: Game) -> bool:
    return g.platform not in NOT_IN_ALL


def matches_section(g: Game, section: str) -> bool:
    if section == "recent":
        return g.last_played > 0
    if section in PLATFORM_NAME:
        return g.platform == section
    return in_all(g)


def sort_key(section: str, sort_mode: str = "name"):
    if section == "recent" or sort_mode == "recent":
        return lambda g: (-g.last_played, g.name.casefold())
    return lambda g: g.name.casefold()


def filter_games(games: list[Game], section: str = "all", text: str = "", sort_mode: str = "name") -> list[Game]:
    text = text.strip().casefold()
    if text and section == "all":
        out = [g for g in games if text in g.name.casefold()]     # cercando si trova tutto
    else:
        out = [g for g in games if matches_section(g, section) and (not text or text in g.name.casefold())]
    return sorted(out, key=sort_key(section, sort_mode))


def most_recent(games: list[Game]) -> Game | None:
    played = [g for g in games if g.last_played > 0]
    return max(played, key=lambda g: g.last_played) if played else None


# --------------------------------------------------------------------------- disegno delle tessere

def card_rect(cell: QRect) -> QRectF:
    return QRectF(cell.x() + (cell.width() - CARD_W) / 2, cell.y() + 12, CARD_W, COVER_H)


class GameDelegate(QStyledItemDelegate):
    def __init__(self, view: QListView):
        super().__init__(view)
        self.view = view
        self.title_font = theme.font(10, QFont.DemiBold)
        self.sub_font = theme.font(8)
        self.chip_font = theme.font(7, QFont.Bold)

    def sizeHint(self, option, index):
        gs = self.view.gridSize()
        return gs if gs.isValid() else QSize(MIN_CELL_W, CELL_H)

    def paint(self, p: QPainter, option, index):
        game: Game = index.data(GAME_ROLE)
        if game is None:
            return
        hovered = bool(option.state & QStyle.State_MouseOver)
        selected = bool(option.state & QStyle.State_Selected)
        dpr = p.device().devicePixelRatioF() if p.device() else 1.0
        self._paint_card(p, option, game, hovered, selected, dpr)

    def _paint_card(self, p, option, game, hovered, selected, dpr):
        card = card_rect(option.rect)
        p.save()
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.setPen(Qt.NoPen)
        import skin
        skin.drop_shadow(p, QRectF(card), RADIUS, 8, 3, 90)

        clip = QPainterPath()
        clip.addRoundedRect(card, RADIUS, RADIUS)
        p.setClipPath(clip)
        p.drawPixmap(card.topLeft(), covers.render(game, CARD_W, COVER_H, dpr, wait=False))
        grad = QLinearGradient(card.topLeft(), card.bottomLeft())
        grad.setColorAt(0, QColor(0, 0, 0, 70))
        grad.setColorAt(0.25, QColor(0, 0, 0, 0))
        p.fillRect(card, grad)
        if hovered:
            p.fillRect(card, QColor(255, 255, 255, 22))

        label = PLATFORM_LABEL.get(game.platform, game.platform.upper())
        p.setFont(self.chip_font)
        fm = QFontMetrics(self.chip_font)
        chip = QRectF(card.x() + 8, card.y() + 8, fm.horizontalAdvance(label) + 12, fm.height() + 4)
        p.setBrush(QColor(8, 10, 16, 190))
        p.drawRoundedRect(chip, 5, 5)
        p.setPen(QColor(255, 255, 255, 220))
        p.drawText(chip, Qt.AlignCenter, label)
        p.setClipping(False)

        p.setBrush(Qt.NoBrush)
        if selected:
            p.setPen(QPen(QColor(theme.ACCENT), 2.5))
            p.drawRoundedRect(card.adjusted(-1.5, -1.5, 1.5, 1.5), RADIUS + 1.5, RADIUS + 1.5)
        else:
            p.setPen(QPen(QColor(255, 255, 255, 50 if hovered else 18), 1))
            p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), RADIUS, RADIUS)

        tx = QRectF(card.x() + 2, card.bottom() + 9, CARD_W - 4, 20)
        p.setFont(self.title_font)
        p.setPen(QColor(theme.TEXT))
        name = QFontMetrics(self.title_font).elidedText(game.name, Qt.ElideRight, int(tx.width()))
        p.drawText(tx, Qt.AlignLeft | Qt.AlignVCenter, name)
        p.setFont(self.sub_font)
        p.setPen(QColor(theme.MUTED))
        p.drawText(tx.translated(0, 19), Qt.AlignLeft | Qt.AlignVCenter, relative_time(game.last_played))
        p.restore()


class GameGrid(QListView):
    """Griglia di copertine distribuite su tutta la larghezza. Un clic seleziona soltanto:
    il gioco si avvia dal pannello laterale."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model_ = GameModel(self)
        self.setModel(self.model_)
        self.setObjectName("Grid")
        self.setViewMode(QListView.IconMode)
        self.setResizeMode(QListView.Adjust)
        self.setMovement(QListView.Static)
        self.setWrapping(True)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QListView.SingleSelection)
        self.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(28)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover, True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setFrameShape(QFrame.NoFrame)
        self.setItemDelegate(GameDelegate(self))
        self.setGridSize(QSize(MIN_CELL_W, CELL_H))
        covers.watch(self.viewport())

    def set_games(self, games: list[Game], keep_id: str | None = None):
        self.model_.set_games(games)
        row = self.model_.row_of(keep_id) if keep_id else -1
        idx = self.model_.index(max(row, 0)) if games else QModelIndex()
        if idx.isValid():
            self.setCurrentIndex(idx)
            self.scrollTo(idx)
        else:
            self.selectionModel().clearCurrentIndex()

    def current_game(self) -> Game | None:
        idx = self.currentIndex()
        return idx.data(GAME_ROLE) if idx.isValid() else None

    def game_changed(self, game: Game):
        self.model_.game_changed(game)

    def resizeEvent(self, e):
        avail = self.width() - 2 * self.frameWidth() - self.verticalScrollBar().sizeHint().width() - 4
        cols = max(1, avail // MIN_CELL_W)
        self.setGridSize(QSize(max(MIN_CELL_W, avail // cols), CELL_H))
        super().resizeEvent(e)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.viewport().update()


# --------------------------------------------------------------------------- controlli

class Button(QPushButton):
    """QPushButton che si attiva anche con Invio (tastiera e tasto A del controller)."""

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and self.isEnabled():
            self.animateClick()
            return
        super().keyPressEvent(e)


class ComboBox(QComboBox):
    """QComboBox con freccia disegnata (il foglio di stile nasconde quella di sistema)."""

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = theme.MUTED
        p.setPen(QPen(QColor(color if self.isEnabled() else theme.DISABLED), 1.6,
                      Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        cx, cy = self.width() - 16, self.height() / 2
        p.drawPolyline(QPolygonF([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2), QPointF(cx + 4, cy - 2)]))


class NavButton(QPushButton):
    """Voce della barra laterale (Moderno) con icona e contatore."""

    def __init__(self, text: str, icon_name: str, parent=None):
        super().__init__(text, parent)
        self.setObjectName("NavButton")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self._icon_name = icon_name
        self.setIconSize(QSize(18, 18))
        self.count = 0
        self.toggled.connect(self._restyle)
        self._restyle(False)

    def _restyle(self, checked: bool):
        self.setIcon(icons.icon(self._icon_name, theme.ACCENT_HOVER if checked else theme.MUTED, 18))

    def set_count(self, n: int):
        self.count = n
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        text = str(self.count)
        w = max(22, QFontMetrics(f).horizontalAdvance(text) + 12)
        r = QRectF(self.width() - w - 10, (self.height() - 20) / 2, w, 20)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 16))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor(theme.TEXT if self.isChecked() else theme.MUTED))
        p.drawText(r, Qt.AlignCenter, text)


class PivotBar(QWidget):
    """Schede sottolineate (pagina del gioco, qView).
    Clic per scegliere; con il focus, ←/→ cambiano voce."""
    currentChanged = Signal(int)

    def __init__(self, items: list[str], px: int = 30, parent=None, focusable: bool = False):
        super().__init__(parent)
        self.items = list(items)
        self.px = px
        self.index = 0
        self._hover = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus if focusable else Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        import skin
        self._font = skin.pivot_font(px)
        # la lineetta sotto la voce attiva scivola da una voce all'altra
        from PySide6.QtCore import QEasingCurve, QVariantAnimation
        self._ul_from = -1
        self._ul_t = 1.0
        self._ul_anim = QVariantAnimation(self, duration=280, startValue=0.0, endValue=1.0)
        self._ul_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._ul_anim.valueChanged.connect(self._ul_step)

    def _ul_step(self, v):
        self._ul_t = float(v)
        self.update()

    def _gap(self) -> float:
        return self.px * 1.4

    def _rects(self) -> list[QRectF]:
        from PySide6.QtGui import QFontMetricsF
        fm = QFontMetricsF(self._font)
        x, out = 0.0, []
        pad = 8 if self.focusPolicy() != Qt.NoFocus else 0
        if theme.SKIN.get("pivot") in ("chrome", "bracket"):
            pad = max(pad, int(self.px * 0.9))           # spazio per la pillola / le parentesi
        for text in self._labels():
            # la misura più larga tra avanzamento e disegno vero, più un margine: niente lettere tagliate
            w = max(fm.horizontalAdvance(text), fm.boundingRect(text).right()) + 2
            out.append(QRectF(x + pad, 0, w, fm.height() + 4))
            x += w + self._gap()
        return out

    def _labels(self) -> list[str]:
        import skin
        return [skin.pivot_label(i, t) for i, t in enumerate(self.items)]

    def sizeHint(self):
        fm = QFontMetrics(self._font)
        rs = self._rects()
        w = int(rs[-1].right() + 8 + (self.px if theme.SKIN.get("pivot") in ("chrome", "bracket") else 0)) \
            if rs else 0
        return QSize(w, fm.height() + 14)

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def set_index(self, i: int, emit: bool = True):
        i = max(0, min(len(self.items) - 1, i))
        if i == self.index:
            return
        self._ul_from = self.index
        self.index = i
        if self.isVisible() and 0 <= self._ul_from < len(self.items):
            self._ul_anim.stop()
            self._ul_anim.start()
        else:
            self._ul_t = 1.0
        self.update()
        if emit:
            sounds.play("tab")
            self.currentChanged.emit(i)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setFont(self._font)
        rects = self._rects()
        ul_x = ul_w = 0.0
        if 0 <= self.index < len(rects):
            r = rects[self.index]
            ul_x, ul_w = r.x(), r.width()
            if self._ul_t < 1.0 and 0 <= self._ul_from < len(rects):
                f, t = rects[self._ul_from], self._ul_t
                # si allunga verso la voce nuova e poi si ritira: un piccolo "elastico"
                stretch = 1 - abs(2 * t - 1)
                ul_x = f.x() + (r.x() - f.x()) * t
                ul_w = f.width() + (r.width() - f.width()) * t + abs(r.x() - f.x()) * 0.25 * stretch
                if r.x() < f.x():
                    ul_x -= abs(r.x() - f.x()) * 0.25 * stretch
        import skin
        skin.pivot_paint(p, rects, self._labels(), self.index, self._hover, ul_x, ul_w, self.height(), self.px)
        for i, r in enumerate(rects):
            active = i == self.index
            if active and self.hasFocus():
                pen = QPen(QColor(theme.TEXT), max(2, self.px / 12))
                p.setPen(pen)
                p.setBrush(Qt.NoBrush)
                p.drawRect(r.adjusted(-6, -2, 6, 2))

    def mouseMoveEvent(self, e):
        hit = next((i for i, r in enumerate(self._rects()) if r.contains(e.position())), -1)
        if hit != self._hover:
            self._hover = hit
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        hit = next((i for i, r in enumerate(self._rects()) if r.contains(e.position())), -1)
        if hit >= 0:
            self.set_index(hit)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Left and self.index > 0:
            self.set_index(self.index - 1)
        elif e.key() == Qt.Key_Right and self.index < len(self.items) - 1:
            self.set_index(self.index + 1)
        else:
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()


# --------------------------------------------------------------------------- pannello dettagli (Moderno)

class DetailPanel(QFrame):
    play = Signal()
    close_game = Signal()
    edit = Signal()
    open_folder = Signal()
    remove = Signal()

    COVER_W = 236
    COVER_H = 330

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("DetailPanel")
        self.setFixedWidth(292)
        self.game: Game | None = None
        self.running = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 28, 28, 22)
        lay.setSpacing(0)

        self.cover = QLabel()
        self.cover.setFixedSize(self.COVER_W, self.COVER_H)
        lay.addWidget(self.cover, 0, Qt.AlignHCenter)
        lay.addSpacing(18)

        self.title = QLabel()
        self.title.setObjectName("GameTitle")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addSpacing(8)

        self.chip = QLabel()
        self.chip.setObjectName("Chip")
        self.chip.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        lay.addWidget(self.chip)
        lay.addSpacing(16)

        self.info = QFormLayout()
        self.info.setHorizontalSpacing(12)
        self.info.setVerticalSpacing(7)
        self.info.setLabelAlignment(Qt.AlignLeft)
        self.rows: dict[str, QLabel] = {}
        for key, label in (("last", "Ultimo avvio"), ("path", "Percorso"), ("args", "Argomenti"),
                           ("pre", "Pre-avvio")):
            name = QLabel(label)
            name.setObjectName("Muted")
            value = QLabel()
            value.setObjectName("Value")
            value.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.info.addRow(name, value)
            self.rows[key] = value
        lay.addLayout(self.info)
        lay.addStretch(1)
        lay.addSpacing(16)

        self.play_btn = Button("  Gioca")
        self.play_btn.setObjectName("Primary")
        self.play_btn.setProperty("play", True)
        self.play_btn.setIcon(icons.icon("play", theme.ACCENT_TEXT, 18))
        self.play_btn.setIconSize(QSize(18, 18))
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.clicked.connect(self.play)
        lay.addWidget(self.play_btn)
        lay.addSpacing(10)
        self.kill_btn = Button("  Chiudi gioco")
        self.kill_btn.setObjectName("Danger")
        self.kill_btn.setIcon(icons.icon("close", theme.DANGER, 16))
        self.kill_btn.setIconSize(QSize(16, 16))
        self.kill_btn.setCursor(Qt.PointingHandCursor)
        self.kill_btn.setMinimumHeight(38)
        self.kill_btn.setToolTip("Forza la chiusura del gioco in corso")
        self.kill_btn.clicked.connect(self.close_game)
        self.kill_btn.hide()
        lay.addWidget(self.kill_btn)
        lay.addSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit_btn = self._small("edit", "Modifica", self.edit)
        self.folder_btn = self._small("folder", "Apri cartella", self.open_folder)
        self.remove_btn = self._small("trash", "Rimuovi dalla libreria", self.remove, danger=True)
        for b in (self.edit_btn, self.folder_btn, self.remove_btn):
            row.addWidget(b)
        lay.addLayout(row)
        self.set_game(None)

    def _small(self, icon_name, tip, signal, danger=False) -> QPushButton:
        b = QPushButton()
        b.setIcon(icons.icon(icon_name, theme.DANGER if danger else theme.TEXT, 18))
        b.setIconSize(QSize(18, 18))
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setMinimumHeight(38)
        if danger:
            b.setObjectName("Danger")
        b.clicked.connect(signal)
        return b

    def _empty_cover(self) -> QPixmap:
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(self.COVER_W * dpr), int(self.COVER_H * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor(theme.BORDER_HOVER), 1, Qt.DashLine))
        p.setBrush(QColor(theme.SURFACE_2))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.COVER_W - 1, self.COVER_H - 1), 14, 14)
        p.setOpacity(0.35)
        s = 72
        p.drawPixmap(QRectF((self.COVER_W - s) / 2, (self.COVER_H - s) / 2, s, s).toRect(),
                     icons.pixmap("cube", size=s))
        p.end()
        return pm

    def _set_row(self, key: str, text: str, visible: bool = True):
        label = self.rows[key]
        visible = visible and bool(text)
        label.setVisible(visible)
        self.info.labelForField(label).setVisible(visible)
        fm = QFontMetrics(label.font())
        label.setText(fm.elidedText(text, Qt.ElideMiddle, 140))
        label.setToolTip(text if fm.horizontalAdvance(text) > 140 else "")

    def set_running(self, running: bool):
        """Il gioco selezionato è in esecuzione: «Riprendi» e «Chiudi gioco»."""
        self.running = running
        self.play_btn.setText("  Riprendi" if running else "  Gioca")
        self.kill_btn.setVisible(running)

    def set_game(self, game: Game | None, running: bool = False):
        self.game = game
        self.set_running(running and game is not None)
        for w in (self.play_btn, self.edit_btn, self.remove_btn):
            w.setEnabled(game is not None)
        if game is None:
            self.cover.setPixmap(self._empty_cover())
            self.title.setText("Nessun gioco selezionato")
            self.chip.hide()
            for k in self.rows:
                self._set_row(k, "", False)
            self.folder_btn.setEnabled(False)
            return
        pm = covers.render(game, self.COVER_W, self.COVER_H, self.devicePixelRatioF())
        self.cover.setPixmap(covers.rounded(pm, 14))
        self.title.setText(game.name)
        self.chip.setText(PLATFORM_LABEL.get(game.platform, game.platform.upper()))
        self.chip.show()
        self._set_row("last", relative_time(game.last_played, prefix=False).capitalize())
        self._set_row("path", f"Steam AppID {game.steam_appid}" if game.platform == "steam" else game.exe)
        self._set_row("args", game.args)
        self._set_row("pre", Path(game.pre_script).name if game.pre_script else "")
        self.folder_btn.setEnabled(game_folder(game) is not None)


# --------------------------------------------------------------------------- finestra di modifica

class _PathField(QWidget):
    def __init__(self, file_filter: str, placeholder: str = "", parent=None):
        super().__init__(parent)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        btn = QPushButton()
        btn.setObjectName("Browse")
        btn.setIcon(icons.icon("folder", theme.TEXT, 18))
        btn.setToolTip("Sfoglia…")
        btn.setCursor(Qt.PointingHandCursor)
        btn.clicked.connect(self._pick)
        self.filter = file_filter
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(self.edit)
        lay.addWidget(btn)

    def _pick(self):
        start = str(Path(self.edit.text()).parent) if self.edit.text() else ""
        import dialogs
        path = dialogs.pick_file("Scegli file", start, self.filter, parent=self)
        if path:
            self.edit.setText(str(Path(path)))

    def text(self) -> str:
        return self.edit.text().strip().strip('"')


IMAGE_FILTER = "Immagini (*.png *.jpg *.jpeg *.webp *.bmp);;Tutti i file (*)"


class GameDialog(QDialog):
    def __init__(self, parent=None, game: Game | None = None, exe: str = ""):
        super().__init__(parent)
        self.original = game
        is_steam = bool(game and game.platform == "steam")
        via_store = bool(game and game.platform in ("epic", "riot", "ubisoft", "ea", "minecraft"))   # dal negozio
        self.setWindowTitle("Modifica gioco" if game else "Aggiungi gioco")
        self.setMinimumWidth(580)

        root = QVBoxLayout(self)
        root.setContentsMargins(26, 22, 26, 20)
        root.setSpacing(16)
        title = QLabel(self.windowTitle())
        title.setObjectName("DialogTitle")
        root.addWidget(title)

        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def row(label, widget, tip=""):
            lab = QLabel(label)
            lab.setObjectName("Muted")
            if tip:
                lab.setToolTip(tip)
                widget.setToolTip(tip)
            form.addRow(lab, widget)

        self.name = QLineEdit()
        self.name.setPlaceholderText("Nome del gioco")
        row("Nome", self.name)

        self.exe = _PathField("Programmi (*.sh *.AppImage *.x86_64 *.desktop *.exe);;Tutti i file (*)", "~/Giochi/Gioco/gioco.sh")
        self.appid = QLineEdit()
        self.appid.setReadOnly(True)
        self.args = QLineEdit()
        self.args.setPlaceholderText("es. -windowed -novid")
        if is_steam:
            row("Steam AppID", self.appid)
        elif via_store:
            self.appid.setText(f"{PLATFORM_NAME.get(game.platform, game.platform)}  ·  {game.store_id}")
            row("Negozio", self.appid, "Il gioco si avvia dal suo negozio, come se lo aprissi da lì")
        else:
            row("Eseguibile", self.exe)
            row("Argomenti", self.args)

        self.pre = _PathField("Script (*.bat *.cmd *.ps1 *.py);;Tutti i file (*)", "Opzionale")
        row("Script pre-avvio", self.pre)

        # account Steam di questo gioco: Qube ci passa da solo prima dell'avvio
        self.account = ComboBox()
        self.account.addItem("Automatico (consigliato)", "")
        self.account.addItem("Chiedi ogni volta", "?")
        try:
            import steamaccounts
            accs = steamaccounts.accounts()
            own = {a.steamid64 for a in steamaccounts.owners(game.steam_appid, accs)} if is_steam else set()
        except Exception:
            accs, own = [], set()
        current = game.steam_account if game else ""
        for a in accs:
            label = a.label + ("  ·  ha il gioco" if a.steamid64 in own else "")
            label = label if a.remember else f"{label} – serve «Ricordami» in Steam"
            self.account.addItem(label, a.account)
            if not a.remember:
                item = self.account.model().item(self.account.count() - 1)
                item.setEnabled(False)
        if current and self.account.findData(current) < 0:
            self.account.addItem(f"{current} (non trovato su questo PC)", current)
        self.account.setCurrentIndex(max(0, self.account.findData(current)))
        if not accs and not current:
            self.account.setEnabled(False)
            self.account.setItemText(0, "Nessun account Steam salvato su questo PC")
        elif len(accs) < 2:
            self.account.model().item(1).setEnabled(False)        # «Chiedi» serve solo con più account
        if via_store:
            self.account.hide()
        else:
            row("Account Steam", self.account,
                "Automatico: l'account attivo; se il gioco ce l'ha un solo account Qube passa a quello, se ce "
                "l'hanno più account te lo chiede all'avvio.\nChiedi ogni volta: scegli tu a ogni avvio.\n"
                "Un account: Qube ci passa da solo (chiude e riapre Steam se serve), senza password. L'account "
                "deve aver fatto l'accesso una volta su questo PC con «Ricordami».")
        root.addLayout(form)

        images = QLabel("Immagini")
        images.setObjectName("Section")
        root.addWidget(images)
        note = QLabel("Tutte opzionali." + (" Se lasci vuoto un campo, Qube usa le immagini di Steam."
                                            if is_steam else ""))
        note.setObjectName("Muted")
        root.addWidget(note)
        form = QFormLayout()
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.cover = _PathField(IMAGE_FILTER, "es. 600×900")
        row("Copertina verticale", self.cover,
            "Griglia della libreria e libreria di qView. Consigliata 600×900.")
        self.cover_wide = _PathField(IMAGE_FILTER, "es. 920×430")
        row("Copertina orizzontale", self.cover_wide,
            "Tessere della home di qView. Consigliata 920×430 (o 460×215).")
        self.background = _PathField(IMAGE_FILTER, "es. 1920×1080")
        row("Sfondo", self.background,
            "Sfondo della pagina del gioco in qView e della tessera grande. Consigliato 1920×1080 o più.")
        self.logo = _PathField("Immagini PNG (*.png);;Immagini (*.png *.webp);;Tutti i file (*)",
                               "PNG trasparente con il titolo")
        row("Logo (PNG)", self.logo,
            "Logo trasparente col titolo del gioco: sostituisce il nome scritto nella pagina del gioco.")
        root.addLayout(form)

        self.error = QLabel()
        self.error.setObjectName("Error")
        self.error.hide()
        root.addWidget(self.error)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Annulla")
        save = QPushButton("Salva" if game else "Aggiungi")
        save.setObjectName("Primary")
        save.setDefault(True)
        cancel.clicked.connect(self.reject)
        save.clicked.connect(self._accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        root.addLayout(buttons)

        if game:
            self.name.setText(game.name)
            if not via_store:
                self.appid.setText(game.steam_appid)
            self.exe.edit.setText(game.exe)
            self.args.setText(game.args)
            self.pre.edit.setText(game.pre_script)
            self.cover.edit.setText(game.cover)
            self.cover_wide.edit.setText(game.cover_wide)
            self.background.edit.setText(game.background)
            self.logo.edit.setText(game.logo)
        elif exe:
            self.exe.edit.setText(exe)
            self.name.setText(Path(exe).stem)
        self.exe.edit.textChanged.connect(self._autoname)

    def _autoname(self, text: str):
        if not self.name.text().strip() and text:
            self.name.setText(Path(text.strip('"')).stem)

    def _fail(self, msg: str):
        self.error.setText(msg)
        self.error.show()

    def _accept(self):
        own_exe = not (self.original and self.original.platform in ("steam", "epic", "riot", "ubisoft", "ea",
                                                                    "minecraft"))
        if not self.name.text().strip():
            return self._fail("Inserisci il nome del gioco.")
        if own_exe and not Path(self.exe.text()).is_file():
            return self._fail("L'eseguibile indicato non esiste.")
        for field, what in ((self.pre, "Lo script pre-avvio indicato"),
                            (self.cover, "La copertina verticale indicata"),
                            (self.cover_wide, "La copertina orizzontale indicata"),
                            (self.background, "L'immagine di sfondo indicata"),
                            (self.logo, "Il logo indicato")):
            if field.text() and not Path(field.text()).is_file():
                return self._fail(f"{what} non esiste.")
        self.accept()

    def game(self) -> Game:
        values = dict(name=self.name.text().strip(), pre_script=self.pre.text(), cover=self.cover.text(),
                      steam_account=self.account.currentData() or "",
                      cover_wide=self.cover_wide.text(), background=self.background.text(),
                      logo=self.logo.text())
        if not (self.original and self.original.platform in ("steam", "epic", "riot", "ubisoft", "ea", "minecraft")):
            values.update(exe=self.exe.text(), args=self.args.text().strip())
        if self.original:
            return replace(self.original, **values)
        return Game(**values)


class EmptyState(QWidget):
    def __init__(self, title: str, text: str, actions: list[QPushButton] = (), parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.addStretch(1)
        align = Qt.AlignCenter
        logo = QLabel()
        logo.setPixmap(icons.pixmap("cube", size=72))
        logo.setAlignment(Qt.AlignCenter)
        lay.addWidget(logo)
        lay.addSpacing(14)
        t = QLabel(title)
        t.setObjectName("EmptyTitle")
        t.setAlignment(align)
        lay.addWidget(t)
        self.text = QLabel(text)
        self.text.setObjectName("Muted")
        self.text.setAlignment(align)
        self.text.setWordWrap(True)
        lay.addWidget(self.text)
        if actions:
            lay.addSpacing(18)
            row = QHBoxLayout()
            row.addStretch(1)
            for a in actions:
                row.addWidget(a)
            row.addStretch(1)
            lay.addLayout(row)
        lay.addStretch(2)


from PySide6.QtCore import QPropertyAnimation  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QListWidget  # noqa: E402


class SmoothList(QListWidget):
    """QListWidget che scorre morbido: quando la selezione esce dallo schermo (frecce, controller) o si
    usa la rotellina, la lista ci arriva con una breve animazione invece di saltare."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtCore import QEasingCurve
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self._anim = QPropertyAnimation(self.verticalScrollBar(), b"value", self)
        self._anim.setDuration(260)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _go(self, target: int):
        bar = self.verticalScrollBar()
        target = max(bar.minimum(), min(bar.maximum(), int(target)))
        if self._anim.state() == QPropertyAnimation.State.Running and self._anim.endValue() == target:
            return
        self._anim.stop()
        if abs(target - bar.value()) < 2 or not self.isVisible():
            bar.setValue(target)
            return
        self._anim.setStartValue(bar.value())
        self._anim.setEndValue(target)
        self._anim.start()

    def scrollTo(self, index, hint=QAbstractItemView.EnsureVisible):
        r = self.visualRect(index)
        if not r.isValid():
            return super().scrollTo(index, hint)
        bar = self.verticalScrollBar()
        view = self.viewport().height()
        margin = r.height()                        # una riga di respiro sopra e sotto
        if hint == QAbstractItemView.PositionAtCenter:
            self._go(bar.value() + r.center().y() - view / 2)
        elif r.top() < margin:
            self._go(bar.value() + r.top() - margin)
        elif r.bottom() > view - margin:
            self._go(bar.value() + r.bottom() - view + margin)

    def wheelEvent(self, e):
        bar = self.verticalScrollBar()
        base = self._anim.endValue() if self._anim.state() == QPropertyAnimation.State.Running else bar.value()
        self._go(int(base) - e.angleDelta().y() * 1.2)
