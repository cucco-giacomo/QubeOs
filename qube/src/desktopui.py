"""Pagine della finestra desktop che prima c'erano solo in qView: Prestazioni e Impostazioni complete.

Le pagine riusano gli stessi componenti di qView (SettingsView, PerfPage) a una scala da scrivania, così
mappatura del controller, schermo, audio, rete, TV, componenti e statistiche delle prestazioni si usano
anche col mouse, senza aprire qView.
"""
from __future__ import annotations

import datetime

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics, QIcon
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QStackedWidget,
    QVBoxLayout, QWidget,
)

import covers
import icons
import theme
from widgets import NavButton

DESK_K = 0.62          # scala dei componenti di qView dentro la finestra desktop

# voci dell'elenco a sinistra: (chiave, titolo, icona) — None = intestazione
SETTINGS_ENTRIES = [
    ("games", "Giochi", "library"), ("appearance", "Aspetto", "palette"), ("launch", "Avvio dei giochi", "rocket"),
    ("controller", "Controller", "gamepad"), ("mapping", "Mappatura", "sliders"), ("weather", "Meteo", "sun"),
    ("tv", "TV", "tv"), ("minecraft", "Minecraft", "cube"), None,
    ("display", "Schermo", "monitor"), ("audio", "Audio", "volume"), ("network", "Wi-Fi e Bluetooth", "wifi"),
    ("performance", "Prestazioni", "bolt"), ("about", "Informazioni", "info"),
]


class SectionButton(NavButton):
    """Voce dell'elenco delle sezioni: come quelle della barra laterale, senza contatore."""

    def paintEvent(self, e):
        QPushButton.paintEvent(self, e)


class DesktopSettings(QWidget):
    """Tutte le impostazioni di qView, a sinistra l'elenco delle sezioni."""

    def __init__(self, ctl, parent=None):
        super().__init__(parent)
        from qsettings import SettingsView
        self.ctl = ctl
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(210)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 22, 12, 12)
        lay.setSpacing(2)
        cap = QLabel("IMPOSTAZIONI")
        cap.setObjectName("Caption")
        cap.setContentsMargins(12, 0, 0, 6)
        lay.addWidget(cap)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, SectionButton] = {}
        for entry in SETTINGS_ENTRIES:
            if entry is None:
                lay.addSpacing(10)
                c = QLabel("SISTEMA")
                c.setObjectName("Caption")
                c.setContentsMargins(12, 0, 0, 6)
                lay.addWidget(c)
                continue
            key, title, icon = entry
            b = SectionButton(title, icon)
            b.clicked.connect(lambda _=False, k=key: self.open(k))
            self.group.addButton(b)
            self.buttons[key] = b
            lay.addWidget(b)
        lay.addStretch(1)
        root.addWidget(side)

        self.view = SettingsView(ctl, DESK_K)
        self.view.animate = False                   # sulla scrivania le pagine cambiano subito
        self.view.side.hide()                       # l'icona grande serve sulla TV, qui ruba spazio
        self.view.closed.connect(lambda: None)      # B / Esc sulla prima pagina: si resta qui
        root.addWidget(self.view, 1)
        self.section = ""

    def open(self, key: str):
        if key not in self.buttons:
            key = "games"
        self.buttons[key].setChecked(True)
        if key != self.section or not self.view.pages:
            self.section = key
            self.view.open_section(key)
        self.view.setFocus()

    def current_section(self) -> str:
        return self.view.section or self.section

    def showEvent(self, e):
        super().showEvent(e)
        if not self.view.pages:
            self.open(self.section or "games")


class DesktopPerf(QWidget):
    """Prestazioni: a sinistra i giochi misurati, a destra il dettaglio (lo stesso di qView)."""

    def __init__(self, ctl, open_settings, parent=None):
        super().__init__(parent)
        from perfui import PerfPage
        self.ctl = ctl
        self.open_settings = open_settings
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        left = QFrame()
        left.setObjectName("Sidebar")
        left.setFixedWidth(330)
        lay = QVBoxLayout(left)
        lay.setContentsMargins(14, 22, 14, 14)
        lay.setSpacing(8)
        cap = QLabel("GIOCHI MISURATI")
        cap.setObjectName("Caption")
        cap.setContentsMargins(6, 0, 0, 2)
        lay.addWidget(cap)
        self.list = QListWidget()
        self.list.setObjectName("PerfList")
        self.list.setIconSize(QSize(92, 43))
        self.list.setFrameShape(QFrame.NoFrame)
        self.list.setStyleSheet(
            f"QListWidget#PerfList {{ background: transparent; outline: none; }}"
            f"QListWidget#PerfList::item {{ padding: 8px 6px; border-radius: 8px; color: {theme.TEXT}; }}"
            f"QListWidget#PerfList::item:hover {{ background: {theme.SURFACE_2}; }}"
            "QListWidget#PerfList::item:selected { background: rgba(%d, %d, %d, 70); }" % theme.qcolor(theme.ACCENT, 70).getRgb()[:3])
        self.list.currentRowChanged.connect(self._selected)
        lay.addWidget(self.list, 1)
        self.pm_note = QLabel()
        self.pm_note.setObjectName("Muted")
        self.pm_note.setWordWrap(True)
        lay.addWidget(self.pm_note)
        self.pm_btn = QPushButton("  Impostazioni › Prestazioni")
        self.pm_btn.setIcon(icons.icon("bolt", theme.TEXT, 16))
        self.pm_btn.setCursor(Qt.PointingHandCursor)
        self.pm_btn.clicked.connect(lambda: self.open_settings("performance"))
        lay.addWidget(self.pm_btn)
        root.addWidget(left)

        self.stack = QStackedWidget()
        self.page = PerfPage(ctl, DESK_K)
        self.page.back.connect(lambda: self.list.setFocus())
        self.empty = QLabel()
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setObjectName("Muted")
        self.empty.setContentsMargins(40, 40, 40, 40)
        self.stack.addWidget(self.page)
        self.stack.addWidget(self.empty)
        root.addWidget(self.stack, 1)
        self.games: list = []
        self._icons_wait: list[int] = []      # righe con la copertina ancora in arrivo
        covers.events().changed.connect(self._covers_arrived)

    def _covers_arrived(self):
        if not self._icons_wait:
            return
        dpr = self.devicePixelRatioF()
        still = []
        for row in self._icons_wait:
            it = self.list.item(row)
            if it is None or row >= len(self.games):
                continue
            pm, ok = covers.render_tile(self.games[row], 184, 86, dpr, wait=False)
            it.setIcon(QIcon(pm))
            if not ok:
                still.append(row)
        self._icons_wait = still if covers.pending() else []

    def reload(self):
        import perf
        import presentmon
        store = self.ctl.store
        rec = self.ctl.recorder if self.ctl.recorder is not None and not self.ctl.recorder._stop.is_set() else None
        items = []
        for gid in perf.all_games():
            g = store.find(gid)
            agg = perf.game_summary(gid)
            if g is not None and agg is not None:
                items.append((g, agg))
        items.sort(key=lambda x: -(x[1]["last"].get("start") or 0))
        if rec is not None and all(g.id != rec.game.id for g, _ in items):
            items.insert(0, (rec.game, None))
        cur = self.games[self.list.currentRow()].id if 0 <= self.list.currentRow() < len(self.games) else None
        self.games = [g for g, _ in items]
        self.list.blockSignals(True)
        self.list.clear()
        fm = QFontMetrics(self.list.font())
        self._icons_wait = []
        dpr = self.devicePixelRatioF()
        for g, agg in items:
            live = rec is not None and rec.game.id == g.id
            if agg is None:
                sub = "in corso"
            else:
                fps = agg.get("fps_avg")
                when = datetime.datetime.fromtimestamp(agg["last"].get("start", 0)).strftime("%d/%m")
                sub = (f"{fps:.0f} FPS medi" if fps else "solo utilizzo") + f"  ·  {when}"
                if live:
                    sub = "in corso  ·  " + sub
            name = fm.elidedText(g.name, Qt.ElideRight, 150)
            pm, ok = covers.render_tile(g, 184, 86, dpr, wait=False)     # le copertine le legge un thread
            if not ok:
                self._icons_wait.append(self.list.count())
            self.list.addItem(QListWidgetItem(QIcon(pm), f"{name}\n{sub}"))
        self.list.blockSignals(False)
        missing = presentmon.find_exe() is None
        self.pm_note.setText("Gli FPS si misurano con PresentMon: senza, Qube registra solo l'uso di CPU, GPU "
                             "e memoria." if missing else "")
        self.pm_note.setVisible(missing)
        self.pm_btn.setVisible(missing)
        if not self.games:
            self.empty.setText("Ancora nessuna misurazione.\n\nAvvia un gioco da Qube: le prestazioni (FPS, "
                               "CPU, GPU, memoria e cosa ti frena) si registrano da sole mentre giochi.")
            self.stack.setCurrentWidget(self.empty)
            return
        row = next((i for i, g in enumerate(self.games) if g.id == cur), 0)
        self.list.setCurrentRow(row)
        self._selected(row)

    def _selected(self, row: int):
        if 0 <= row < len(self.games):
            self.stack.setCurrentWidget(self.page)
            self.page.show_game(self.games[row])

    def showEvent(self, e):
        super().showEvent(e)
        self.reload()
