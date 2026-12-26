"""Richiesta di conferma dentro una finestra a schermo intero (qView, overlay), comandabile col controller."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

import fx
import icons
import sounds
import theme
from widgets import Button


class ConfirmPanel(QWidget):
    accepted = Signal()
    rejected = Signal()

    def __init__(self, parent: QWidget, k: float = 1.0):
        super().__init__(parent)
        self.k = k
        self._on_yes = None
        self._return_focus = None
        px = self.px
        self.hide()
        outer = QVBoxLayout(self)
        outer.addStretch(1)
        self.card = QFrame()
        self.card.setObjectName("ConfirmCard")
        self.card.setMaximumWidth(px(760))
        self.card.setStyleSheet(
            f"QFrame#ConfirmCard {{ background: {theme.SURFACE}; border: 1px solid {theme.rgba(theme.TEXT, 30)};"
            f" border-radius: {px(18)}px; }}")
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(px(40), px(34), px(40), px(30))
        lay.setSpacing(px(10))
        self.title = QLabel()
        self.title.setFont(theme.font_px(px(30), QFont.Bold))
        self.title.setWordWrap(True)
        self.text = QLabel()
        self.text.setFont(theme.font_px(px(18)))
        self.text.setStyleSheet(f"color: {theme.MUTED};")
        self.text.setWordWrap(True)
        lay.addWidget(self.title)
        lay.addWidget(self.text)
        self.preview = QLabel()                 # anteprima facoltativa (copertine trovate online)
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.hide()
        lay.addWidget(self.preview)
        lay.addSpacing(px(18))
        row = QHBoxLayout()
        row.setSpacing(px(14))
        row.addStretch(1)
        self.no_btn = self._button("Annulla")
        self.alt_btn = self._button("")          # terza scelta facoltativa
        self.alt_btn.hide()
        self.yes_btn = self._button("Conferma", primary=True)
        self.no_btn.clicked.connect(self.reject)
        self.alt_btn.clicked.connect(self._alternative)
        self.yes_btn.clicked.connect(self.accept)
        # le frecce vanno gestite qui: i pulsanti di Qt le userebbero per la catena del Tab, che alcune
        # pagine (impostazioni, album) bloccano, e la scelta non si poteva cambiare col controller
        for b in (self.no_btn, self.alt_btn, self.yes_btn):
            b.installEventFilter(self)
            row.addWidget(b)
        lay.addLayout(row)
        self.nxe = theme.DIALOG == "nxe"
        if self.nxe:                    # come le finestre della Xbox 360: titolo sopra, scelte in elenco
            import nxedialog
            self.card.setStyleSheet("QFrame#ConfirmCard { background: transparent; border: none; }")
            self.card.setMaximumWidth(px(820))
            self.card.setMinimumWidth(px(700))
            lay.setContentsMargins(px(34), px(nxedialog.HEAD + 26), px(34), px(nxedialog.FOOT + 22))
            self.title.hide()
            self.text.setFont(nxedialog.font(px(25)))
            self.text.setStyleSheet("color: #f3f5f7;")
            for b in (self.yes_btn, self.alt_btn, self.no_btn):     # in elenco: prima la scelta principale
                row.removeWidget(b)
                b.setMinimumSize(0, px(54))
                b.setStyleSheet(nxedialog.button_qss(self.k))
                lay.addWidget(b)
            self.card.paintEvent = self._paint_nxe
        h = QHBoxLayout()
        h.addStretch(1)
        h.addWidget(self.card, 3)
        h.addStretch(1)
        outer.addLayout(h)
        outer.addStretch(1)

    def _paint_nxe(self, e):
        import nxedialog
        p = QPainter(self.card)
        nxedialog.paint(p, QRectF(self.card.rect()), self.title.text(), self.k,
                        (("A", "Seleziona"), ("B", "Annulla")))

    def px(self, n: float) -> int:
        return max(1, int(round(n * self.k)))

    def _button(self, text: str, primary: bool = False) -> Button:
        b = Button(text)
        b.setMinimumSize(self.px(200), self.px(58))
        b.setCursor(Qt.PointingHandCursor)
        if primary:
            b.setObjectName("Primary")
        sel = "QPushButton#Primary" if primary else "QPushButton"
        b.setStyleSheet(f"{sel} {{ font-size: {self.px(19)}px; border-radius: {self.px(12)}px; padding: 0 {self.px(24)}px; }}"
                        f"{sel}:focus {{ border: {self.px(3)}px solid {theme.TEXT}; }}")
        return b

    def ask(self, title: str, text: str, yes_label: str, on_yes, danger: bool = True, icon: str = "power",
            on_no=None, no_label: str = "Annulla", image=None, alt_label: str = "", on_alt=None,
            focus_yes: bool = False):
        self._on_yes = on_yes
        self._on_no = on_no
        self._on_alt = on_alt
        self.alt_btn.setText(alt_label)
        self.alt_btn.setVisible(bool(alt_label))
        if image is not None and not image.isNull():
            w = self.px(640)
            pm = image.scaledToWidth(int(w * self.devicePixelRatioF()), Qt.SmoothTransformation)
            pm.setDevicePixelRatio(self.devicePixelRatioF())
            self.preview.setPixmap(pm)
            self.preview.show()
        else:
            self.preview.clear()
            self.preview.hide()
        self.no_btn.setText(no_label)
        self._return_focus = self.window().focusWidget()
        self.title.setText(title)
        self.text.setText(text)
        self.yes_btn.setText("  " + yes_label)
        self.yes_btn.setIcon(icons.icon(icon, theme.ACCENT_TEXT, self.px(20)))
        self.yes_btn.setIconSize(QSize(self.px(20), self.px(20)))
        if not hasattr(self, "_base_style"):
            self._base_style = self.yes_btn.styleSheet()
        if not self.nxe:
            self.yes_btn.setStyleSheet(self._base_style + (
                f"QPushButton#Primary {{ background: {theme.DANGER}; border-color: {theme.DANGER}; }}"
                if danger else ""))
        else:
            self.yes_btn.setIcon(icons.icon(icon, "#ffffff", self.px(20)))
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        fx.fade_in(self, 180)
        (self.yes_btn if focus_yes else self.no_btn).setFocus()   # di solito la scelta sicura
        sounds.play("enter")

    def _buttons(self) -> list:
        order = (self.yes_btn, self.alt_btn, self.no_btn) if self.nxe else (self.no_btn, self.alt_btn, self.yes_btn)
        return [b for b in order if not b.isHidden()]

    def _move(self, obj, step: int):
        bs = self._buttons()
        i = bs.index(obj) if obj in bs else 0
        j = max(0, min(len(bs) - 1, i + step))
        if j != i:
            sounds.play("move")
            bs[j].setFocus()

    def _alternative(self):
        cb = getattr(self, "_on_alt", None)
        self._close()
        sounds.play("enter")
        if self._return_focus is not None:
            try:
                self._return_focus.setFocus()
            except RuntimeError:
                pass
        if cb:
            cb()

    @property
    def active(self) -> bool:
        return self.isVisible()

    def accept(self):
        cb = self._on_yes
        self._close()
        sounds.play("enter")
        if self._return_focus is not None:
            try:
                self._return_focus.setFocus()
            except RuntimeError:
                pass
        if cb:
            cb()
        self.accepted.emit()

    def reject(self):
        cb = getattr(self, "_on_no", None)
        self._close()
        sounds.play("back")
        if self._return_focus is not None:
            try:
                self._return_focus.setFocus()
            except RuntimeError:
                pass
        if cb:
            cb()
        self.rejected.emit()

    def _close(self):
        self.hide()
        self._on_yes = None
        self._on_no = None
        self._on_alt = None

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.KeyPress and obj in (self.no_btn, self.alt_btn, self.yes_btn):
            k = e.key()
            if k in ((Qt.Key_Up, Qt.Key_Down) if self.nxe else (Qt.Key_Left, Qt.Key_Right)):
                self._move(obj, 1 if k in (Qt.Key_Down, Qt.Key_Right) else -1)
                return True
            if k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Left, Qt.Key_Right):
                return True
            if k in (Qt.Key_Escape, Qt.Key_Backspace):
                self.reject()
                return True
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            self.reject()
        elif k in (Qt.Key_Left, Qt.Key_Right):
            (self.yes_btn if self.no_btn.hasFocus() else self.no_btn).setFocus()
        elif k in (Qt.Key_Up, Qt.Key_Down):
            pass
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e):
        if not self.card.geometry().contains(e.position().toPoint()):
            self.reject()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 160))
