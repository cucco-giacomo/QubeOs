"""Tastiera al posto del controller, per tutto qView (anche la guida e il menu laterale).

Ogni tasto del controller ha il suo tasto (quelli che mostrano i suggerimenti quando il controller non è
collegato, vedi icons.KEY_LABELS):

    A  Invio / Spazio      B  Esc / Backspace      X  X      Y  Y
    LB Q / PagSu           RB E / PagGiù           LT ,      RT .
    View  O / Menu         Start  M                Guide  G  (apre e chiude la guida, anche sopra un gioco
                                                              se Qube ha il fuoco)
    croce  frecce

Il controller arriva a Qube come tasti (gamepad.py: A → Invio, LB → PagSu, X → Play/Pausa, View → Menu…):
qui la tastiera fa lo stesso. Un tasto prima va al widget così com'è (molte schermate capiscono già Q, E, O,
X); solo se nessuno lo usa viene ritradotto nel tasto del controller. Nei campi di testo non si traduce niente.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget

# tasto della tastiera → tasto che manda il controller
TRANSLATE = {
    Qt.Key_Q: Qt.Key_PageUp, Qt.Key_E: Qt.Key_PageDown,
    Qt.Key_X: Qt.Key_MediaTogglePlayPause,
    Qt.Key_O: Qt.Key_Menu,
    Qt.Key_Comma: Qt.Key_MediaPrevious, Qt.Key_Period: Qt.Key_MediaNext,
    Qt.Key_Space: Qt.Key_Return,
    Qt.Key_Backspace: Qt.Key_Escape,
}


def _typing(w) -> bool:
    if w is None:
        return False
    if isinstance(w, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
        return True
    if isinstance(w, QComboBox) and w.isEditable():
        return True
    name = type(w).__name__
    return "WebEngine" in name or "RenderWidgetHost" in name      # pagine web (TV): la tastiera è loro


class KeyboardInput(QObject):
    """Filtro di tutta l'applicazione: G apre la guida, M il menu, e i tasti senza effetto diventano quelli
    del controller. Solo nelle finestre di qView (dash, guida, impostazioni…), non nella finestra desktop."""

    def __init__(self, ctl):
        super().__init__(ctl)
        self.ctl = ctl
        self._busy = False
        QApplication.instance().installEventFilter(self)

    def _in_qview(self, w) -> bool:
        main = getattr(self.ctl, "main", None)
        top = w.window() if w is not None else None
        return top is not None and top is not main

    def eventFilter(self, obj, e):
        if self._busy or e.type() != QEvent.KeyPress:
            return False
        app = QApplication.instance()
        fw = app.focusWidget()
        if fw is None and isinstance(obj, QWidget) and obj.isWindow():
            fw = obj                                    # finestra senza un widget col fuoco: la finestra stessa
        if obj is not fw or fw is None:                 # una volta sola, al primo widget che lo riceve
            return False
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        if _typing(fw) or not self._in_qview(fw) or getattr(self.ctl, "capturing", False):
            return False
        k = e.key()
        if k == Qt.Key_G and not e.isAutoRepeat():
            self.ctl.summon()                           # tasto Guide
            return True
        if k == Qt.Key_M and not e.isAutoRepeat():
            self.ctl.start_button()                     # tasto Start
            return True
        target = TRANSLATE.get(k)
        if target is None:
            return False
        self._busy = True
        try:
            first = QKeyEvent(QEvent.KeyPress, k, e.modifiers(), e.text(), e.isAutoRepeat(), e.count())
            app.sendEvent(fw, first)                    # così com'è: chi conosce già Q, E, O, X lo usa
            if not first.isAccepted():
                ev = QKeyEvent(QEvent.KeyPress, target, Qt.NoModifier, "", e.isAutoRepeat(), e.count())
                app.sendEvent(fw, ev)
        finally:
            self._busy = False
        return True
