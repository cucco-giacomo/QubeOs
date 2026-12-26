"""Controller come mouse e tastiera per le app della TV pensate per il mouse (Netflix, Prime Video…).

Solo mentre una di quelle app è davanti (lo decide il Controller); con YouTube TV e nei giochi no.
- levetta sinistra: puntatore (più inclinata, più veloce) · levetta destra: scorrimento
- A: clic (tenuto premuto: trascina) · LT: clic destro · RT: Invio
- B: indietro (Alt+←) · View/Back: Esc (esce dallo schermo intero) · Start: Invio
- X: spazio (play/pausa) · Y: F (schermo intero del video)
- croce: frecce (nei video: avanti/indietro e volume) · LB/RB: Maiusc+Tab / Tab (elemento precedente/successivo)
Gli input arrivano al sistema da un mouse e una tastiera virtuali (uinput, python-evdev), come quelli veri.
"""
import time

import log

DEADZONE = 7000
SPEED = 1500.0           # pixel al secondo con la levetta tutta inclinata (schermo 1080p)
SCROLL_DEADZONE = 9000
SCROLL_SPEED = 14.0      # scatti della rotellina al secondo

# pulsanti XInput
DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT = 0x0001, 0x0002, 0x0004, 0x0008
START, BACK = 0x0010, 0x0020
LB, RB = 0x0100, 0x0200
BTN_A, BTN_B, BTN_X, BTN_Y = 0x1000, 0x2000, 0x4000, 0x8000
LT, RT = 0x10000, 0x20000          # grilletti (bit aggiunti da gamepad.py)

VK_RETURN, VK_ESCAPE, VK_SPACE, VK_TAB, VK_SHIFT, VK_MENU = 0x0D, 0x1B, 0x20, 0x09, 0x10, 0x12
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN, VK_F = 0x25, 0x26, 0x27, 0x28, 0x46
KEYS = {
    DPAD_UP: [VK_UP], DPAD_DOWN: [VK_DOWN], DPAD_LEFT: [VK_LEFT], DPAD_RIGHT: [VK_RIGHT],
    BTN_B: [VK_MENU, VK_LEFT], BACK: [VK_ESCAPE], RT: [VK_RETURN],
    BTN_X: [VK_SPACE], BTN_Y: [VK_F], LB: [VK_SHIFT, VK_TAB], RB: [VK_TAB],
}
REPEAT = {DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT}

# codici dei tasti (quelli di Windows, usati qui come nomi) -> tasti di Linux (input-event-codes.h)
LINUX_KEYS = {VK_RETURN: 28, VK_ESCAPE: 1, VK_SPACE: 57, VK_TAB: 15, VK_SHIFT: 42, VK_MENU: 56,
              VK_LEFT: 105, VK_UP: 103, VK_RIGHT: 106, VK_DOWN: 108, VK_F: 33, 0x7C: 183,   # F13
              0x10: 42, 0x11: 29, 0x4D: 50, 0x51: 16, 0x42: 48, 0x50: 25, 0x4E: 49}
BTN_LEFT, BTN_RIGHT = 0x110, 0x111
EV_SYN, EV_KEY, EV_REL = 0, 1, 2
REL_X, REL_Y, REL_HWHEEL, REL_WHEEL = 0, 1, 6, 8
MOUSE_MOVE, LEFT_DOWN, LEFT_UP, RIGHT_DOWN, RIGHT_UP, WHEEL, HWHEEL = 0x1, 0x2, 0x4, 0x8, 0x10, 0x800, 0x1000

_dev = None
_dev_failed = False


def _device():
    """Mouse e tastiera virtuali di Qube (creati alla prima richiesta)."""
    global _dev, _dev_failed
    if _dev is not None or _dev_failed:
        return _dev
    try:
        from evdev import UInput, ecodes
        caps = {ecodes.EV_KEY: sorted(set(LINUX_KEYS.values()) | {BTN_LEFT, BTN_RIGHT}),
                ecodes.EV_REL: [REL_X, REL_Y, REL_WHEEL, REL_HWHEEL]}
        _dev = UInput(caps, name="Qube controller come mouse")
    except Exception as e:                                 # noqa: BLE001
        _dev_failed = True
        log.warning("Controller come mouse: uinput non disponibile (%s)", e)
    return _dev


def _send(items: list):
    d = _device() if items else None
    if d is None:
        return
    for kind, code, value in items:
        d.write(kind, code, value)
    d.write(EV_SYN, 0, 0)


def _mouse(flags: int, dx: int = 0, dy: int = 0, data: int = 0):
    if flags == MOUSE_MOVE:
        return [(EV_REL, REL_X, dx), (EV_REL, REL_Y, dy)]
    if flags in (WHEEL, HWHEEL):
        return [(EV_REL, REL_WHEEL if flags == WHEEL else REL_HWHEEL, int(data / 120))]
    return [(EV_KEY, BTN_LEFT if flags in (LEFT_DOWN, LEFT_UP) else BTN_RIGHT,
             1 if flags in (LEFT_DOWN, RIGHT_DOWN) else 0)]


def _key(vk: int, up: bool):
    code = LINUX_KEYS.get(vk)
    return [(EV_KEY, code, 0 if up else 1)] if code else []


def _flat(groups) -> list:
    return [e for g in groups for e in g]


def press_keys(vks: list):
    """Combinazione di tasti: giù in ordine, su al contrario."""
    _send(_flat([_key(v, False) for v in vks] + [_key(v, True) for v in reversed(vks)]))


class MouseMode:
    def __init__(self, scale: float = 1.0):
        self.scale = scale
        self.prev = 0
        self.t = time.monotonic()
        self.acc = [0.0, 0.0, 0.0, 0.0]      # resti di movimento e di scorrimento
        self.repeat_at: dict = {}

    def reset(self):
        """Uscendo dalla modalità: niente tasti del mouse rimasti premuti."""
        if self.prev & BTN_A:
            _send(_mouse(LEFT_UP))
        if self.prev & LT:
            _send(_mouse(RIGHT_UP))
        self.prev = 0
        self.acc = [0.0, 0.0, 0.0, 0.0]
        self.repeat_at.clear()

    def feed(self, buttons: int, lx: int, ly: int, rx: int, ry: int):
        now = time.monotonic()
        dt, self.t = min(0.05, now - self.t), now
        out = []
        # puntatore
        for i, v in enumerate((lx, -ly)):
            if abs(v) > DEADZONE:
                f = (abs(v) - DEADZONE) / (32767 - DEADZONE)
                self.acc[i] += (1 if v > 0 else -1) * SPEED * self.scale * (0.15 * f + 0.85 * f * f) * dt
        dx, dy = int(self.acc[0]), int(self.acc[1])
        if dx or dy:
            self.acc[0] -= dx
            self.acc[1] -= dy
            out.append(_mouse(MOUSE_MOVE, dx, dy))
        # scorrimento
        for i, (v, flag, sign) in enumerate(((ry, WHEEL, 1), (rx, HWHEEL, 1))):
            if abs(v) > SCROLL_DEADZONE:
                f = (abs(v) - SCROLL_DEADZONE) / (32767 - SCROLL_DEADZONE)
                self.acc[2 + i] += (1 if v > 0 else -1) * sign * SCROLL_SPEED * (0.3 + 0.7 * f) * dt
                n = int(self.acc[2 + i])
                if n:
                    self.acc[2 + i] -= n
                    out.append(_mouse(flag, data=n * 120))
            else:
                self.acc[2 + i] = 0.0
        # clic
        pressed, released = buttons & ~self.prev, self.prev & ~buttons
        if pressed & BTN_A:
            out.append(_mouse(LEFT_DOWN))
        if released & BTN_A:
            out.append(_mouse(LEFT_UP))
        if pressed & LT:
            out.append(_mouse(RIGHT_DOWN))
        if released & LT:
            out.append(_mouse(RIGHT_UP))
        _send(_flat(out))
        # tasti
        for bit, vks in KEYS.items():
            if pressed & bit:
                press_keys(vks)
                self.repeat_at[bit] = now + 0.4
            elif buttons & bit and bit in REPEAT and now >= self.repeat_at.get(bit, float("inf")):
                press_keys(vks)
                self.repeat_at[bit] = now + 0.1
            elif not buttons & bit:
                self.repeat_at.pop(bit, None)
        self.prev = buttons


class KeyMode:
    """App comandate come una TV col telecomando: croce e levetta sinistra = frecce (tenute: ripetute),
    A = Invio, X = spazio (play/pausa).
    - "keys" (siti già fatti per la TV: YouTube TV): B = Esc (indietro), LB/RB = sinistra/destra
      veloci (nei video: indietro/avanti);
    - "web" (siti per PC in versione TV, tvweb.py): B = F13, che lo script della pagina trasforma in "esci
      dallo schermo intero" o "pagina precedente"; View = Esc; Y = F (schermo intero del video);
      LB/RB = elemento precedente/successivo (Maiusc+Tab / Tab); levetta destra = scorrimento."""
    STICK = 16000
    VK_F13 = 0x7C
    # VLC (DVD protetti): B = menu del DVD, View = esci, Y = lingua dell'audio, LB/RB = capitolo
    VLC = {"BTN_B": [0x10, 0x4D], "BACK": [0x11, 0x51], "BTN_Y": [0x42], "LB": [0x10, 0x50], "RB": [0x10, 0x4E]}

    def __init__(self, profile: str = "keys"):
        self.prev = 0
        self.repeat_at: dict = {}
        self.profile = profile
        self._acc = 0.0
        self._t = time.monotonic()

    def _wheel(self, ry: int, now: float):
        """Levetta destra: rotellina (il puntatore resta nascosto nell'angolo, la pagina scorre)."""
        dt, self._t = min(0.05, now - self._t), now
        if abs(ry) <= SCROLL_DEADZONE:
            self._acc = 0.0
            return
        f = (abs(ry) - SCROLL_DEADZONE) / (32767 - SCROLL_DEADZONE)
        self._acc += (1 if ry > 0 else -1) * SCROLL_SPEED * (0.3 + 0.7 * f) * dt
        n = int(self._acc)
        if n:
            self._acc -= n
            _send(_mouse(WHEEL, data=n * 120))

    def reset(self):
        self.prev = 0
        self.repeat_at.clear()

    def feed(self, buttons: int, lx: int, ly: int, rx: int, ry: int):
        now = time.monotonic()
        b = buttons
        if lx < -self.STICK:
            b |= DPAD_LEFT
        elif lx > self.STICK:
            b |= DPAD_RIGHT
        if ly > self.STICK:
            b |= DPAD_UP
        elif ly < -self.STICK:
            b |= DPAD_DOWN
        keys = {DPAD_UP: [VK_UP], DPAD_DOWN: [VK_DOWN], DPAD_LEFT: [VK_LEFT], DPAD_RIGHT: [VK_RIGHT],
                BTN_A: [VK_RETURN], BTN_B: [VK_ESCAPE], BACK: [VK_ESCAPE],
                BTN_X: [VK_SPACE], LB: [VK_LEFT], RB: [VK_RIGHT]}
        if self.profile == "web":
            keys.update({BTN_B: [self.VK_F13], BTN_Y: [VK_F], LB: [VK_SHIFT, VK_TAB], RB: [VK_TAB]})
            self._wheel(ry, now)
        if self.profile == "vlc":
            names = {"BTN_B": BTN_B, "BACK": BACK, "BTN_Y": BTN_Y, "LB": LB, "RB": RB}
            for n, vks in self.VLC.items():
                keys[names[n]] = vks
        pressed = b & ~self.prev
        for bit, vks in keys.items():
            if pressed & bit:
                press_keys(vks)
                self.repeat_at[bit] = now + 0.45
            elif b & bit and bit in (DPAD_UP, DPAD_DOWN, DPAD_LEFT, DPAD_RIGHT, LB, RB) and \
                    now >= self.repeat_at.get(bit, float("inf")):
                press_keys(vks)
                self.repeat_at[bit] = now + 0.12
            elif not b & bit:
                self.repeat_at.pop(bit, None)
        self.prev = b
