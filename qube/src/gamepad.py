"""Controller in Qube: lo stato arriva dal mapper (SDL, tutti i controller), anche mentre si gioca.

I pulsanti vengono tradotti in tasti e inviati al widget con il focus (solo quando la finestra
di Big Picture è attiva, così non interferiscono col gioco):
  croce / levetta sinistra -> frecce       A -> Invio            B -> Esc
  LB / RB -> Pagina su / giù (sezioni)     X -> play/pausa musica
  LT / RT -> brano precedente / successivo    Y -> filtro della libreria
  View -> opzioni (aggiungi alla Home…)    Start -> menu laterale (mai "conferma")
Il pulsante Guida viene letto SEMPRE, anche mentre si gioca: serve a riportare Qube in primo piano.
"""
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication

import log

DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT = 0x0001, 0x0002, 0x0004, 0x0008
START, BACK = 0x0010, 0x0020
LB, RB, GUIDE = 0x0100, 0x0200, 0x0400
BTN_A, BTN_B, BTN_X, BTN_Y = 0x1000, 0x2000, 0x4000, 0x8000
LT, RT = 0x10000, 0x20000          # grilletti, trattati come pulsanti virtuali

KEYMAP = {
    DPAD_UP: Qt.Key_Up, DPAD_DOWN: Qt.Key_Down, DPAD_LEFT: Qt.Key_Left, DPAD_RIGHT: Qt.Key_Right,
    BTN_A: Qt.Key_Return, BTN_B: Qt.Key_Escape, START: Qt.Key_Return, BACK: Qt.Key_Menu,
    LB: Qt.Key_PageUp, RB: Qt.Key_PageDown, BTN_X: Qt.Key_MediaTogglePlayPause, BTN_Y: Qt.Key_Y,
    LT: Qt.Key_MediaPrevious, RT: Qt.Key_MediaNext,
}
REPEAT = {DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT}
STICK_DEADZONE = 16000
TRIGGER_THRESHOLD = 120
CURRENT = None
SCROLL_DEADZONE = 8000             # levetta destra: scorrimento delle liste
SCROLL_MIN, SCROLL_MAX = 3.0, 26.0   # "scatti" della rotellina al secondo (poco inclinata / tutta)
REPEAT_DELAY = 0.40
REPEAT_RATE = 0.11
# tenendo premuto si accelera: (dopo quanti secondi, intervallo). Su/giù molto (liste lunghe), sinistra/destra
# meno (cursori e valori)
ACCEL_VERTICAL = ((2.2, 0.03), (1.0, 0.055))
ACCEL_HORIZONTAL = ((1.6, 0.07),)


SWAP_AB = False                    # configurazione iniziale / Impostazioni › Controller: tasti invertiti in Qube
SWAP_XY = False


def configure_buttons(swap_ab: bool, swap_xy: bool) -> None:
    global SWAP_AB, SWAP_XY
    SWAP_AB, SWAP_XY = bool(swap_ab), bool(swap_xy)


def _swapped(b: int) -> int:
    """A↔B e/o X↔Y (per chi conferma col tasto a destra, come sui controller Nintendo)."""
    if SWAP_AB:
        a, bb = b & BTN_A, b & BTN_B
        b = (b & ~(BTN_A | BTN_B)) | (BTN_B if a else 0) | (BTN_A if bb else 0)
    if SWAP_XY:
        x, y = b & BTN_X, b & BTN_Y
        b = (b & ~(BTN_X | BTN_Y)) | (BTN_Y if x else 0) | (BTN_X if y else 0)
    return b


def repeat_rate(bit: int, held: float) -> float:
    """Intervallo tra le ripetizioni di un tasto tenuto premuto da `held` secondi."""
    steps = ACCEL_VERTICAL if bit in (DPAD_UP, DPAD_DOWN) else ACCEL_HORIZONTAL
    for after, rate in steps:
        if held >= after:
            return rate
    return REPEAT_RATE


class Gamepad(QObject):
    connectedChanged = Signal(bool)
    homePressed = Signal()
    startPressed = Signal()          # Start: in qView apre il menu laterale (lo decide il Controller)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._get_state, self.reads_guide = None, True
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        self._index: int | None = None
        self._next_scan = 0.0
        self._prev = 0
        self._repeat_at: dict[int, float] = {}
        self._held_since: dict[int, float] = {}
        self.connected = False
        global CURRENT
        CURRENT = self                   # per chi deve sapere se un tasto è ancora premuto (LT tenuto: maiuscole)
        self.raw = None                  # ultimo stato letto (pulsanti già invertiti, lx, ly, lt, rt, rx, ry)
        # chi decide se inviare i tasti (di norma: solo se qView o l'overlay sono la finestra attiva)
        self.keys_enabled = lambda: QGuiApplication.applicationState() == Qt.ApplicationActive
        # fonte alternativa dello stato: oggetto con nav_state() -> (pulsanti, lx, ly, lt, rt, rx, ry) o None
        self.provider = None
        self._scroll_acc = [0.0, 0.0]
        self._scroll_t = time.monotonic()
        # app della TV davanti: "mouse" = controller come mouse e tastiera (appinput), altrimenti None
        self.app_mode = lambda: None
        self._mouse = None
        self._ignored_log_at = 0.0
        self._ignored_logs = 4

    def _log_ignored(self, pressed: int):
        """Diagnosi: un tasto premuto mentre i tasti non vanno a Qube (qView non è la finestra attiva)."""
        try:
            w = QApplication.activeWindow()
            front = "?"
            try:
                import winctl
                fg = winctl.foreground_window()
                front = fg[2] if fg and fg[2] else "?"
            except Exception:                                 # noqa: BLE001
                pass
            log.info("Controller: tasto 0x%X ignorato: Qube non è in primo piano (finestra attiva di Qube: %s · "
                     "davanti: %s · fonte: %s)", pressed, type(w).__name__ if w is not None else "nessuna", front,
                     "SDL")
        except Exception:                                     # noqa: BLE001
            pass

    @property
    def available(self) -> bool:
        return self._get_state is not None or self.provider is not None

    def start(self):
        if self._get_state or self.provider is not None:
            self._timer.start(16)

    def stop(self):
        self._timer.stop()

    def _set_interval(self, ms: int):
        if self._timer.interval() != ms:          # cambiarlo riavvia il timer: solo se serve
            self._timer.setInterval(ms)

    def _read(self):
        """(pulsanti, lx, ly, lt, rt, rx, ry) oppure None se non c'è nessun controller."""
        if self.provider is not None and getattr(self.provider, "active", False):
            return self.provider.nav_state()
        return None

    def _poll(self):
        state = self._read()
        connected = state is not None
        if connected != self.connected:
            self.connected = connected
            self.connectedChanged.emit(connected)
        if state is None:
            self.raw = None
            self._prev = 0
            self._repeat_at.clear()
            # nessun controller: basta controllare 4 volte al secondo (prima 60, sempre)
            self._set_interval(250)
            return

        buttons, lx, ly, lt, rt = state[:5]
        rx, ry = (state[5], state[6]) if len(state) >= 7 else (0, 0)
        self.raw = (_swapped(buttons) if SWAP_AB or SWAP_XY else buttons, lx, ly, lt, rt, rx, ry)   # prova dei tasti
        raw = buttons | (LT if lt > TRIGGER_THRESHOLD else 0) | (RT if rt > TRIGGER_THRESHOLD else 0)
        if lx < -STICK_DEADZONE:
            buttons |= DPAD_LEFT
        elif lx > STICK_DEADZONE:
            buttons |= DPAD_RIGHT
        if ly > STICK_DEADZONE:
            buttons |= DPAD_UP
        elif ly < -STICK_DEADZONE:
            buttons |= DPAD_DOWN
        if lt > TRIGGER_THRESHOLD:
            buttons |= LT
        if rt > TRIGGER_THRESHOLD:
            buttons |= RT
        if SWAP_AB or SWAP_XY:
            buttons = _swapped(buttons)

        if buttons & GUIDE and not self._prev & GUIDE:
            self.homePressed.emit()

        active = self.keys_enabled()
        mode = None if active else self.app_mode()
        if mode in ("mouse", "keys", "web", "vlc"):
            # app della TV: il controller fa da mouse e tastiera, o da telecomando (frecce, Invio, Esc)
            if self._mouse is None or getattr(self._mouse, "profile", "mouse") != mode:
                import appinput
                if self._mouse is not None:
                    self._mouse.reset()
                self._mouse = appinput.MouseMode() if mode == "mouse" else appinput.KeyMode(mode)
            self._set_interval(16)
            if buttons & START and not self._prev & START:
                self.startPressed.emit()            # Start apre il menu laterale anche sopra le app
            try:
                self._mouse.feed(raw & ~(GUIDE | START), lx, ly, rx, ry)
            except Exception as e:
                log.warning("Controller come mouse: %s", e)
            self._prev = buttons
            return
        if self._mouse is not None:
            self._mouse.reset()
            self._mouse = None
        # mentre Qube non è in primo piano si controlla solo il tasto Home, e meno spesso
        self._set_interval(16 if active else 50)
        if not active:
            pressed = buttons & ~self._prev & ~GUIDE
            if pressed and self._ignored_logs > 0 and time.monotonic() > self._ignored_log_at:
                self._ignored_logs -= 1                           # nel registro (poche volte): perché «non va»
                self._ignored_log_at = time.monotonic() + 20
                self._log_ignored(pressed)
            self._prev = buttons
            self._repeat_at.clear()
            return

        self._scroll(rx, ry)
        now = time.monotonic()
        for bit, key in KEYMAP.items():
            if buttons & bit:
                if not self._prev & bit:
                    if bit == START:
                        self.startPressed.emit()
                    else:
                        self._send(key)
                    self._repeat_at[bit] = now + REPEAT_DELAY
                    self._held_since[bit] = now
                elif bit in REPEAT and now >= self._repeat_at.get(bit, float("inf")):
                    self._send(key)
                    self._repeat_at[bit] = now + repeat_rate(bit, now - self._held_since.get(bit, now))
            else:
                self._repeat_at.pop(bit, None)
                self._held_since.pop(bit, None)
        self._prev = buttons

    def _scroll(self, rx: int, ry: int):
        """Levetta destra: scorre la lista (o la griglia) che ha il focus, più veloce quanto più è inclinata."""
        now = time.monotonic()
        dt, self._scroll_t = min(0.1, now - self._scroll_t), now
        notches = [0, 0]
        for i, v in enumerate((rx, -ry)):           # su = verso l'alto della lista
            if abs(v) < SCROLL_DEADZONE:
                self._scroll_acc[i] = 0.0
                continue
            f = (abs(v) - SCROLL_DEADZONE) / (32767 - SCROLL_DEADZONE)
            self._scroll_acc[i] += (SCROLL_MIN + (SCROLL_MAX - SCROLL_MIN) * f * f) * dt * (1 if v > 0 else -1)
            n = int(self._scroll_acc[i])
            if n:
                self._scroll_acc[i] -= n
                notches[i] = n
        if not any(notches):
            return
        target = QApplication.focusWidget()
        if target is None:
            return
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QWheelEvent
        pos = QPointF(target.width() / 2, target.height() / 2)
        # scatto positivo = rotellina in su: in una lista verso l'alto, in una griglia verso sinistra
        angle = QPoint(-notches[0] * 120, -notches[1] * 120)
        ev = QWheelEvent(pos, QPointF(target.mapToGlobal(pos.toPoint())), QPoint(0, 0), angle,
                         Qt.NoButton, Qt.NoModifier, Qt.ScrollUpdate, False)
        QApplication.sendEvent(target, ev)

    @staticmethod
    def _send(key):
        target = QApplication.focusWidget() or QApplication.activeWindow()
        if target is None:
            return
        for kind in (QEvent.KeyPress, QEvent.KeyRelease):
            QApplication.sendEvent(target, QKeyEvent(kind, key, Qt.NoModifier))


# --------------------------------------------------------------------------- batteria
BATTERY_WIRED = "cavo"
SDL_POWER: dict = {}          # GUID SDL -> livello letto dal mapper ("empty" "low" "medium" "full" "max" "wired")
SDL_LEVELS = {"empty": 0, "low": 1, "medium": 2, "full": 3, "max": 3}


def _bt_battery() -> int | None:
    """Percentuale della batteria dei controller dai driver del kernel (/sys/class/power_supply, scope
    Device: hid-playstation, hid-nintendo, xpadneo…). La più bassa, se sono più d'uno."""
    from pathlib import Path
    vals = []
    for d in Path("/sys/class/power_supply").glob("*"):
        try:
            if (d / "scope").read_text().strip() != "Device":
                continue
            vals.append(max(0, min(100, int((d / "capacity").read_text().strip()))))
        except (OSError, ValueError):
            continue
    return min(vals) if vals else None


def battery_status() -> dict | None:
    """Batteria del controller: SDL (letta dal mapper) e i driver del kernel (la percentuale).
    {kind: "cavo"|"batteria", level: 0..3, percent: int|None}."""
    percent = _bt_battery()
    powers = list(SDL_POWER.values())
    if powers:
        if all(p == "wired" for p in powers):
            return {"kind": BATTERY_WIRED, "level": 3, "percent": None}
        lv = [SDL_LEVELS[p] for p in powers if p in SDL_LEVELS]
        if lv or percent is not None:
            return {"kind": "batteria", "level": _level(percent) if percent is not None else min(lv),
                    "percent": percent}
    if percent is not None:
        return {"kind": "batteria", "level": _level(percent), "percent": percent}
    return None


def _level(percent: int) -> int:
    return 0 if percent <= 10 else 1 if percent <= 35 else 2 if percent <= 70 else 3


def battery() -> tuple[str, int] | None:
    """("cavo", 3) se il controller è col cavo, ("batteria", 0..3) se è senza fili, None se non si sa."""
    st = battery_status()
    return (st["kind"], st["level"]) if st else None
