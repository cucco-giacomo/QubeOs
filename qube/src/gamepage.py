"""Pagina del gioco: si apre prima dell'avvio (conferma) con sfondo, informazioni e un grande pulsante Gioca.

Le schede "Obiettivi" e "Attività amici" sono segnaposto per funzioni future.
Usata sia nella finestra normale sia in Big Picture (big=True, tutto più grande e navigabile col controller).
"""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPixmap, QRadialGradient
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

import covers
import fx
import icons
import sounds
import theme
from library import Game
from widgets import PLATFORM_NAME, Button, PivotBar, relative_time


class GamePage(QWidget):
    back = Signal()
    play = Signal(object)
    edit = Signal(object)
    open_folder = Signal(object)
    close_game = Signal(object)      # chiusura forzata del gioco in corso (la conferma la chiede chi ascolta)

    def __init__(self, big: bool = False, scale: float = 1.0, parent=None):
        super().__init__(parent)
        self.big = big
        self.k = scale
        self.game: Game | None = None
        self.running = False
        self._bg = None
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self._launch_timer = QTimer(self, singleShot=True, interval=4000, timeout=self._launch_done)
        self._bg_wait = False
        covers.events().changed.connect(self._bg_arrived)

        px = self.px
        root = QVBoxLayout(self)
        m = px(56 if big else 36)
        root.setContentsMargins(m, px(24), m, px(28))
        root.setSpacing(0)

        # --- barra superiore
        top = QHBoxLayout()
        self.back_btn = Button()
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setFocusPolicy(Qt.NoFocus)
        self.back_btn.clicked.connect(self.back)
        self.back_btn.setIcon(icons.icon("back", theme.TEXT, px(20)))
        self.back_btn.setIconSize(QSize(px(20), px(20)))
        self.back_btn.setText("  Libreria")
        self.back_btn.setObjectName("Ghost")
        self.back_btn.setToolTip("Torna alla libreria (Esc)")
        top.addWidget(self.back_btn)
        top.addStretch(1)
        root.addLayout(top)
        root.addStretch(1)

        # --- contenuto in basso a sinistra
        content = QWidget()
        content.setMaximumWidth(px(1000))
        content.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        cl = QVBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)

        self.logo = QLabel()
        self.logo.hide()
        cl.addWidget(self.logo)
        self.title = QLabel()
        self.title.setWordWrap(True)
        self.title.setFont(theme.font_px(px(40), QFont.Bold))
        cl.addWidget(self.title)
        cl.addSpacing(px(8))
        self.meta = QLabel()
        self.meta.setFont(theme.font_px(px(15)))
        self.meta.setStyleSheet(f"color: {theme.rgba(theme.TEXT, 190)};")
        cl.addWidget(self.meta)
        cl.addSpacing(px(26))

        row = QHBoxLayout()
        row.setSpacing(px(10))
        self.play_btn = Button("  GIOCA")
        self.play_btn.setObjectName("Primary")
        self.play_btn.setCursor(Qt.PointingHandCursor)
        self.play_btn.setIcon(icons.icon("play", theme.ACCENT_TEXT, px(24)))
        self.play_btn.setIconSize(QSize(px(24), px(24)))
        self.play_btn.setMinimumSize(px(280), px(66))
        radius = px(14)
        weight = 700
        focus = (f"QPushButton#Primary:focus {{ border: {px(4)}px solid {theme.TEXT}; }}" if big else "")
        self.play_btn.setStyleSheet(
            f"QPushButton#Primary {{ font-size: {px(22)}px; font-weight: {weight}; border-radius: {radius}px;"
            f" padding: 0 {px(34)}px; }} {focus}")
        self.play_btn.clicked.connect(self._on_play)
        row.addWidget(self.play_btn)

        self.kill_btn = Button("  Chiudi gioco")
        self.kill_btn.setCursor(Qt.PointingHandCursor)
        self.kill_btn.setIcon(icons.icon("close", theme.TEXT, px(20)))
        self.kill_btn.setIconSize(QSize(px(20), px(20)))
        self.kill_btn.setMinimumHeight(px(66))
        kfocus = (f"QPushButton:focus {{ border: {px(4)}px solid {theme.TEXT}; }}" if big else "")
        self.kill_btn.setStyleSheet(
            f"QPushButton {{ font-size: {px(18)}px; font-weight: 600; border-radius: {radius}px;"
            f" padding: 0 {px(26)}px; }} QPushButton:hover {{ background: #b3261e; }} {kfocus}")
        self.kill_btn.clicked.connect(lambda: self.game and self.close_game.emit(self.game))
        self.kill_btn.hide()
        row.addWidget(self.kill_btn)

        self.edit_btn = self._side_button("edit", "Modifica", lambda: self.edit.emit(self.game))
        self.folder_btn = self._side_button("folder", "Apri cartella", lambda: self.open_folder.emit(self.game))
        row.addWidget(self.edit_btn)
        row.addWidget(self.folder_btn)
        row.addStretch(1)
        if big:
            self.edit_btn.hide()
            self.folder_btn.hide()
        cl.addLayout(row)
        cl.addSpacing(px(34))

        self.tabs = PivotBar(["Informazioni", "Obiettivi", "Attività amici"],
                             px(16), focusable=big)
        cl.addWidget(self.tabs)
        cl.addSpacing(px(10))

        self.panel = QFrame()
        self.panel.setObjectName("TabPanel")
        self.panel.setFixedHeight(px(176))
        self.panel.setMinimumWidth(px(760))
        pl = QVBoxLayout(self.panel)
        pad = px(20)
        pl.setContentsMargins(pad, pad, pad, pad)
        self.stack = QStackedWidget()
        pl.addWidget(self.stack)
        self.info = QWidget()
        self.info_grid = QGridLayout(self.info)
        self.info_grid.setContentsMargins(0, 0, 0, 0)
        self.info_grid.setHorizontalSpacing(px(18))
        self.info_grid.setVerticalSpacing(px(8))
        self.stack.addWidget(self.info)
        self.stack.addWidget(self._placeholder(
            "trophy", "Obiettivi",
            "Qui vedrai gli obiettivi sbloccati e i progressi del gioco."))
        self.stack.addWidget(self._placeholder(
            "users", "Attività degli amici",
            "Qui vedrai a cosa stanno giocando i tuoi amici e i loro ultimi risultati."))
        self.tabs.currentChanged.connect(self.stack.setCurrentIndex)
        cl.addWidget(self.panel)

        root.addWidget(content, 0, Qt.AlignLeft)
        self.setFocusProxy(self.play_btn)
        self.back.connect(lambda: sounds.play("back"))
        self.ripple = fx.LaunchRipple(self)
        self.nxe = None                     # vista NXE (nxegame.NxeGameView), con la dashboard a canali

    def set_nxe(self, on: bool, background=None) -> None:
        """Dashboard a canali NXE: la pagina si disegna nello stile NXE, sopra lo sfondo della dashboard."""
        if on and self.nxe is None:
            import nxegame
            self.nxe = nxegame.NxeGameView(self)
        if self.nxe is not None:
            self.nxe.background = background
            self.nxe.setGeometry(self.rect())
            self.nxe.setVisible(on)
            if on:
                self.nxe.raise_()
                self.nxe.sync()
        self.setFocusProxy(self.nxe.play_btn if on else self.play_btn)

    def _nxe_on(self) -> bool:
        return self.nxe is not None and self.nxe.isVisible()

    # ------------------------------------------------------------------ helper

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    def _side_button(self, icon_name: str, tip: str, slot) -> Button:
        b = Button()
        s = self.px(66)
        b.setFixedSize(s, s)
        b.setIcon(icons.icon(icon_name, theme.TEXT, self.px(22)))
        b.setIconSize(QSize(self.px(22), self.px(22)))
        b.setToolTip(tip)
        b.setCursor(Qt.PointingHandCursor)
        b.setObjectName("Ghost")
        b.setStyleSheet(f"QPushButton {{ border-radius: {self.px(14)}px; }}")
        b.clicked.connect(slot)
        return b

    def _placeholder(self, icon_name: str, title: str, text: str) -> QWidget:
        px = self.px
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, px(4), 0, 0)
        lay.setSpacing(px(18))
        ic = QLabel()
        ic.setPixmap(icons.pixmap(icon_name, theme.MUTED, px(44)))
        lay.addWidget(ic, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(px(4))
        t = QLabel(title)
        t.setFont(theme.font_px(px(20), QFont.DemiBold))
        col.addWidget(t)
        d = QLabel(text)
        d.setWordWrap(True)
        d.setFont(theme.font_px(px(14)))
        d.setStyleSheet(f"color: {theme.MUTED};")
        col.addWidget(d)
        soon = QLabel("Prossimamente")
        soon.setFont(theme.font_px(px(12), QFont.Bold))
        soon.setStyleSheet(f"color: {theme.ACCENT_HOVER}; background: {theme.rgba(theme.ACCENT, 40)};"
                           f" border-radius: {px(6)}px; padding: {px(3)}px {px(8)}px;")
        soon.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        col.addSpacing(px(6))
        col.addWidget(soon)
        col.addStretch(1)
        lay.addLayout(col, 1)
        return w

    # ------------------------------------------------------------------ dati

    def set_running(self, running: bool) -> None:
        """Il gioco mostrato è già in esecuzione: «Riprendi» e «Chiudi gioco» al posto di «Gioca»."""
        had_focus = self.kill_btn.hasFocus()
        self.running = running
        self.kill_btn.setVisible(running)
        if self.play_btn.isEnabled():
            self.play_btn.setText(self._play_label())
        if had_focus and not running:
            self.play_btn.setFocus()
        if self.nxe is not None:
            self.nxe.sync()

    def _play_label(self) -> str:
        return "  RIPRENDI" if self.running else "  GIOCA"

    def set_game(self, game: Game | None, running: bool = False) -> None:
        self.game = game
        self.running = running
        self.kill_btn.setVisible(running)
        self._launch_timer.stop()
        self._launch_done()
        self.tabs.set_index(0)
        if game is not None:
            self._populate(game)
        if self.nxe is not None:
            self.nxe.sync()

    def refresh(self) -> None:
        """Aggiorna i dati mostrati (es. dopo un avvio) senza reimpostare la pagina."""
        if self.game:
            self._populate(self.game)

    def _populate(self, game: Game) -> None:
        px = self.px
        logo = covers.logo_for(game, dark_background=theme.DARK)
        if not logo.isNull():
            pm = logo.scaled(px(520), px(150), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.logo.setPixmap(pm)
            self.logo.show()
            self.title.hide()
        else:
            self.logo.hide()
            self.title.setText(game.name)
            self.title.show()

        parts = [PLATFORM_NAME.get(game.platform, game.platform), relative_time(game.last_played)]
        if game.play_count:
            parts.append(f"{game.play_count} {'avvio' if game.play_count == 1 else 'avvii'}")
        meta = "   ·   ".join(parts)
        self.meta.setText(meta)

        from widgets import game_folder
        has_folder = game_folder(game) is not None
        self.folder_btn.setEnabled(has_folder)
        self._fill_info(game)
        self._update_background()

    def _fill_info(self, game: Game) -> None:
        while self.info_grid.count():
            item = self.info_grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        rows = [
            ("Piattaforma", PLATFORM_NAME.get(game.platform, game.platform)),
            ("Ultimo avvio", relative_time(game.last_played, prefix=False)),
            ("Avvii da Qube", str(game.play_count)),
            ("Aggiunto", datetime.fromtimestamp(game.added).strftime("%d/%m/%Y") if game.added else ""),
            ("Steam AppID", game.steam_appid) if game.platform == "steam" else
            ("ID nel negozio", game.store_id) if game.platform in ("epic", "riot", "ubisoft", "ea") else
            ("Minecraft", __import__("minecraft").describe(game)) if game.platform == "minecraft" else
            ("Percorso", game.exe),
            ("Argomenti", game.args),
            ("Script pre-avvio", Path(game.pre_script).name if game.pre_script else ""),
            ("Account Steam", "Chiedi ogni volta" if game.steam_account == "?" else game.steam_account),
        ]
        rows = [(k, v) for k, v in rows if v]
        key_font = theme.font_px(self.px(13), QFont.DemiBold)
        val_font = theme.font_px(self.px(14))
        val_w = self.px(330)
        for i, (k, v) in enumerate(rows):
            r, c = i % 4, (i // 4) * 2
            kl = QLabel(k)
            kl.setFont(key_font)
            kl.setStyleSheet(f"color: {theme.MUTED};")
            vl = QLabel()
            vl.setFont(val_font)
            fm = vl.fontMetrics()
            vl.setText(fm.elidedText(v, Qt.ElideMiddle, val_w))
            if fm.horizontalAdvance(v) > val_w:
                vl.setToolTip(v)
            vl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.info_grid.addWidget(kl, r, c)
            self.info_grid.addWidget(vl, r, c + 1)
        self.info_grid.setColumnStretch(4, 1)
        self.info_grid.setRowStretch(4, 1)

    # ------------------------------------------------------------------ avvio

    def _on_play(self):
        if self.game is None or not self.play_btn.isEnabled():
            return
        if self.running:
            sounds.play("enter")
            self.play.emit(self.game)
            return
        sounds.play("launch")
        self.play.emit(self.game)
        src = self.nxe.play_btn if self._nxe_on() else self.play_btn
        self.ripple.play(src.mapTo(self, src.rect().center()))
        self.play_btn.setText("  Avvio in corso…")
        self.play_btn.setEnabled(False)
        self._launch_timer.start()

    def _launch_done(self):
        had_focus = not self.play_btn.isEnabled()
        self.play_btn.setText(self._play_label())
        self.play_btn.setEnabled(True)
        if self.nxe is not None:
            self.nxe.sync()
        if had_focus and self.isVisible() and self.big:
            self.focus_play()

    def focus_play(self):
        if self._nxe_on():
            self.nxe.focus_first()
        else:
            self.play_btn.setFocus()

    # ------------------------------------------------------------------ eventi

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.back.emit()
        elif k == Qt.Key_Up:
            self.play_btn.setFocus()
        elif k == Qt.Key_Right and self.big and self.play_btn.hasFocus() and self.kill_btn.isVisible():
            sounds.play("move")
            self.kill_btn.setFocus()
        elif k == Qt.Key_Left and self.big and self.kill_btn.hasFocus():
            sounds.play("move")
            self.play_btn.setFocus()
        elif k == Qt.Key_Down and self.tabs.focusPolicy() != Qt.NoFocus:
            self.tabs.setFocus()
        elif k in (Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Q, Qt.Key_E):
            step = -1 if k in (Qt.Key_PageUp, Qt.Key_Q) else 1
            self.tabs.set_index((self.tabs.index + step) % len(self.tabs.items))
        else:
            super().keyPressEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.nxe is not None:
            self.nxe.setGeometry(self.rect())
        self._update_background()

    def _bg_arrived(self):
        if self._bg_wait and self.game is not None:
            self._update_background()
            self.update()

    def _update_background(self):
        """Compone una volta sola sfondo + sfumature; paintEvent copia solo la parte da ridisegnare."""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        bg = covers.render_background(self.game, w, h, wait=False) if self.game else None
        self._bg_wait = bg is covers.PENDING           # lo prepara un thread: si ricompone quando arriva
        if self._bg_wait:
            if self._bg is not None and self._bg.size() == self.size():
                return                                  # intanto resta quello di prima
            bg = None
        pm = QPixmap(w, h)
        pm.fill(QColor(theme.BG))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        if bg is not None:
            p.drawPixmap(0, 0, bg)
        else:
            # nessuna immagine: sfumatura col colore d'accento
            g = QRadialGradient(QPointF(w * 0.78, h * 0.1), max(w, h) * 0.8)
            g.setColorAt(0, theme.qcolor(theme.ACCENT, 120))
            g.setColorAt(1, theme.qcolor(theme.ACCENT, 0))
            p.fillRect(pm.rect(), g)
        v = QLinearGradient(0, 0, 0, h)
        v.setColorAt(0.0, theme.qcolor(theme.BG, 70))
        v.setColorAt(0.40, theme.qcolor(theme.BG, 120))
        v.setColorAt(0.72, theme.qcolor(theme.BG, 225))
        v.setColorAt(1.0, theme.qcolor(theme.BG, 255))
        p.fillRect(pm.rect(), v)
        hg = QLinearGradient(0, 0, w, 0)
        hg.setColorAt(0.0, theme.qcolor(theme.BG, 200))
        hg.setColorAt(0.55, theme.qcolor(theme.BG, 40))
        hg.setColorAt(1.0, theme.qcolor(theme.BG, 0))
        p.fillRect(pm.rect(), hg)
        p.end()
        self._bg = pm
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        if self._bg is None or self._bg.size() != self.size():
            p.fillRect(e.rect(), QColor(theme.BG))
            return
        p.drawPixmap(e.rect(), self._bg, e.rect())
