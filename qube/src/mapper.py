"""Mapping del controller per Qube OS.

- Legge tutti i controller con SDL (pygame-ce), anche mentre si gioca: Qube naviga con questo stato
  (nav_state) e lo usa per il tasto Guida. I driver del kernel (xpadneo, xone, hid-playstation,
  hid-nintendo) e il database di SDL riconoscono già quasi tutti i controller.
- Per un controller che SDL non conosce, o per cambiare i tasti, si crea una mappatura personale: Qube la
  scrive come mappatura SDL e la passa ai giochi e ai launcher che avvia (SDL_GAMECONTROLLERCONFIG). La
  usano i giochi SDL, Proton e Steam. Nessun controller virtuale e nessun driver da installare.

Una mappatura è {bersaglio: sorgente}; bersagli: A, B, X, Y, LB, RB, BACK, START, GUIDE, LS, RS,
DUP/DDOWN/DLEFT/DRIGHT (pulsanti), LX/LY/RX/RY (levette, -1..1, Y positivo = su), LT/RT (grilletti, 0..1).
Sorgenti: "b3" pulsante 3 · "h0u" croce 0 su (u/d/l/r) · "a2" asse 2 · "a2~" asse invertito ·
"a2+" / "a2-" metà dell'asse · "a2t" asse da -1..1 a 0..1 (grilletti).
"""
import os
import re
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

import log

BUTTON_TARGETS = [
    ("A", "A"), ("B", "B"), ("X", "X"), ("Y", "Y"), ("LB", "LB"), ("RB", "RB"),
    ("BACK", "View / Back"), ("START", "Menu / Start"), ("GUIDE", "Guide (Home)"),
    ("LS", "Clic levetta sinistra"), ("RS", "Clic levetta destra"),
    ("DUP", "Croce su"), ("DDOWN", "Croce giù"), ("DLEFT", "Croce sinistra"), ("DRIGHT", "Croce destra"),
]
AXIS_TARGETS = [("LX", "Levetta sinistra: destra"), ("LY", "Levetta sinistra: su"),
                ("RX", "Levetta destra: destra"), ("RY", "Levetta destra: su")]
TRIGGER_TARGETS = [("LT", "Grilletto sinistro (LT)"), ("RT", "Grilletto destro (RT)")]
TARGETS = BUTTON_TARGETS + TRIGGER_TARGETS + AXIS_TARGETS
TARGET_LABEL = dict(TARGETS)
BUTTONS = {k for k, _ in BUTTON_TARGETS}

# bit dei pulsanti (gli stessi usati da gamepad.py)
XINPUT_BITS = {"DUP": 0x0001, "DDOWN": 0x0002, "DLEFT": 0x0004, "DRIGHT": 0x0008, "START": 0x0010,
               "BACK": 0x0020, "LS": 0x0040, "RS": 0x0080, "LB": 0x0100, "RB": 0x0200, "GUIDE": 0x0400,
               "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000}

SDL_NAMES = {"a": "A", "b": "B", "x": "X", "y": "Y", "leftshoulder": "LB", "rightshoulder": "RB",
             "back": "BACK", "start": "START", "guide": "GUIDE", "leftstick": "LS", "rightstick": "RS",
             "dpup": "DUP", "dpdown": "DDOWN", "dpleft": "DLEFT", "dpright": "DRIGHT",
             "leftx": "LX", "lefty": "LY", "rightx": "RX", "righty": "RY",
             "lefttrigger": "LT", "righttrigger": "RT"}
HAT_BITS = {1: "u", 2: "r", 4: "d", 8: "l"}
_SPEC = re.compile(r"^(b|a|h)(\d+)([udlr+\-t~]?)$")


# --------------------------------------------------------------------------- mappature

def from_sdl_mapping(m: dict) -> dict:
    """Converte la mappatura standard di SDL (database dei controller) nel formato di Qube."""
    out = {}
    for sdl_name, value in (m or {}).items():
        target = SDL_NAMES.get(str(sdl_name).lower())
        if not target or not isinstance(value, str) or not value:
            continue
        v = value.strip()
        sign = ""
        if v[0] in "+-":
            sign, v = v[0], v[1:]
        inverted = v.endswith("~")
        v = v.rstrip("~")
        if v.startswith("h") and "." in v:
            hat, bit = v[1:].split(".", 1)
            if bit.isdigit() and int(bit) in HAT_BITS:
                out[target] = f"h{hat}{HAT_BITS[int(bit)]}"
        elif v.startswith("b") and v[1:].isdigit():
            out[target] = v
        elif v.startswith("a") and v[1:].isdigit():
            if target in ("LT", "RT"):
                out[target] = f"{v}{'+' if sign == '+' else '-' if sign == '-' else 't'}"
            elif target in BUTTONS:
                out[target] = f"{v}{'-' if sign == '-' else '+'}"
            else:
                # in SDL l'asse Y cresce verso il basso: per Qube (e XInput) positivo = su
                flip = (target in ("LY", "RY")) != inverted
                out[target] = f"{v}{'~' if flip else ''}"
    return out


GENERIC_MAP = {"A": "b0", "B": "b1", "X": "b2", "Y": "b3", "LB": "b4", "RB": "b5", "BACK": "b6",
               "START": "b7", "LS": "b8", "RS": "b9", "DUP": "h0u", "DDOWN": "h0d", "DLEFT": "h0l",
               "DRIGHT": "h0r", "LX": "a0", "LY": "a1~", "RX": "a2", "RY": "a3~", "LT": "a4+", "RT": "a5+"}


def describe(spec: str) -> str:
    m = _SPEC.match(spec or "")
    if not m:
        return "—"
    kind, n, mod = m.groups()
    if kind == "b":
        return f"Pulsante {int(n) + 1}"
    if kind == "h":
        return f"Croce {int(n) + 1} " + {"u": "su", "d": "giù", "l": "sinistra", "r": "destra"}.get(mod, "")
    return f"Asse {int(n) + 1}" + {"": "", "~": " (invertito)", "+": " (+)", "-": " (−)", "t": " (grilletto)"}[mod]


def guid_vidpid(guid: str) -> tuple[int, int]:
    """VID/PID dal GUID SDL del dispositivo (0, 0 se non disponibili, es. backend XInput)."""
    try:
        b = bytes.fromhex(guid)
    except ValueError:
        return 0, 0
    if len(b) < 10 or b[4:6] == b"\0\0":
        return 0, 0
    if guid.lower().startswith("78696e707574"):         # "xinput": nessun VID/PID
        return 0, 0
    return int.from_bytes(b[4:6], "little"), int.from_bytes(b[8:10], "little")


def read_source(js, spec: str) -> float:
    m = _SPEC.match(spec or "")
    if not m:
        return 0.0
    kind, n, mod = m.groups()
    n = int(n)
    try:
        if kind == "b":
            return 1.0 if n < js.get_numbuttons() and js.get_button(n) else 0.0
        if kind == "h":
            if n >= js.get_numhats():
                return 0.0
            x, y = js.get_hat(n)
            return 1.0 if {"u": y > 0, "d": y < 0, "l": x < 0, "r": x > 0}.get(mod, False) else 0.0
        if n >= js.get_numaxes():
            return 0.0
        v = float(js.get_axis(n))
    except Exception:
        return 0.0
    return {"": v, "~": -v, "+": max(0.0, v), "-": max(0.0, -v), "t": (v + 1) / 2}[mod]


def _dz(v: float, dz: float) -> float:
    if abs(v) < dz:
        return 0.0
    return max(-1.0, min(1.0, (abs(v) - dz) / (1 - dz) * (1 if v > 0 else -1)))


def compute(js, mapping: dict, deadzone: float):
    """(pulsanti XInput, lx, ly, rx, ry, lt, rt) dal controller fisico secondo la mappatura."""
    buttons = 0
    for t in BUTTONS:
        if mapping.get(t) and read_source(js, mapping[t]) > 0.5:
            buttons |= XINPUT_BITS[t]
    ax = {t: _dz(read_source(js, mapping.get(t, "")), deadzone) for t in ("LX", "LY", "RX", "RY")}
    trig = {t: max(0.0, min(1.0, read_source(js, mapping.get(t, "")))) for t in ("LT", "RT")}
    trig = {t: 0.0 if v < 0.04 else v for t, v in trig.items()}
    return buttons, ax["LX"], ax["LY"], ax["RX"], ax["RY"], trig["LT"], trig["RT"]


def snapshot(js) -> dict:
    out = {}
    for i in range(js.get_numbuttons()):
        out[f"b{i}"] = float(js.get_button(i))
    for i in range(js.get_numaxes()):
        out[f"a{i}"] = float(js.get_axis(i))
    for i in range(js.get_numhats()):
        out[f"h{i}"] = js.get_hat(i)
    return out


def detect_input(base: dict, now: dict, target: str) -> str | None:
    """Primo input cambiato rispetto a `base`, già nel formato adatto al bersaglio."""
    for k, v in now.items():
        b = base.get(k)
        if k.startswith("b") and v > 0.5 and (b or 0) < 0.5:
            return k
        if k.startswith("h") and v != b and v != (0, 0):
            x, y = v
            d = "u" if y > 0 else "d" if y < 0 else "l" if x < 0 else "r"
            return f"{k}{d}"
    for k, v in now.items():
        if not k.startswith("a"):
            continue
        b = base.get(k, 0.0)
        if abs(v - b) < 0.6 or abs(v) < 0.6:      # il ritorno al centro non conta come input
            continue
        if target in ("LX", "LY", "RX", "RY"):          # l'utente muove verso destra / verso l'alto
            return k if v > b else f"{k}~"
        if b < -0.8:                                    # asse a riposo a -1: grilletto
            return f"{k}t"
        return f"{k}+" if v > b else f"{k}-"
    return None


# --------------------------------------------------------------------------- mappature SDL per i giochi

QUBE_TO_SDL = {v: k for k, v in SDL_NAMES.items()}
HAT_NUM = {v: k for k, v in HAT_BITS.items()}


def to_sdl_value(target: str, spec: str) -> str:
    """Una sorgente di Qube nella sintassi delle mappature SDL ("b3", "h0.1", "-a2", "a1~")."""
    m = _SPEC.match(spec or "")
    if not m:
        return ""
    kind, n, mod = m.groups()
    if kind == "b":
        return f"b{n}"
    if kind == "h":
        return f"h{n}.{HAT_NUM.get(mod, 1)}"
    if target in ("LX", "LY", "RX", "RY"):
        inverted = mod == "~"
        if target in ("LY", "RY"):                 # in SDL l'asse Y cresce verso il basso
            inverted = not inverted
        return f"a{n}{'~' if inverted else ''}"
    if mod in ("+", "-"):
        return f"{mod}a{n}"
    return f"a{n}"


def sdl_mapping(guid: str, name: str, mapping: dict) -> str:
    parts = [guid, (name or "Controller").replace(",", " ")]
    for target, spec in sorted(mapping.items()):
        key, val = QUBE_TO_SDL.get(target), to_sdl_value(target, spec)
        if key and val:
            parts.append(f"{key}:{val}")
    parts.append("platform:Linux")
    return ",".join(parts) + ","


def sdl_env(settings) -> dict:
    """Variabili da dare ai programmi avviati: le mappature personali attive."""
    lines = [sdl_mapping(guid, p.get("name", ""), p.get("map", {}))
             for guid, p in (getattr(settings, "mapping_profiles", None) or {}).items()
             if p.get("enabled") and p.get("custom") and p.get("map")]
    return {"SDL_GAMECONTROLLERCONFIG": "\n".join(lines)} if lines and getattr(settings, "mapping_enabled", True) else {}


def missing_packages() -> list[str]:
    import importlib.util
    importlib.invalidate_caches()
    return [] if importlib.util.find_spec("pygame") is not None else ["pygame-ce"]


# --------------------------------------------------------------------------- dispositivi

class Device:
    def __init__(self, js, guid: str, name: str):
        self.js = js
        self.guid = guid
        self.name = name
        self.vid, self.pid = guid_vidpid(guid)
        self.xinput = False
        self.native = False          # compatibilità con l'interfaccia: nessun controller è escluso
        self.pad = None


def cleanup_hidden(settings) -> None:
    """Compatibilità: Qube OS non nasconde i controller."""
    if getattr(settings, "mapping_hidden", None):
        settings.mapping_hidden = []


class Mapper(QObject):
    devicesChanged = Signal()
    message = Signal(str)
    captured = Signal(str, str)      # bersaglio, sorgente ("" = nessun input entro il tempo)
    profilesChanged = Signal()       # profili o dispositivi nascosti cambiati: vanno salvati
    restart_requested = Signal()     # dal thread di installazione: riavvio nel thread principale

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.settings = None
        self.enabled = False
        self.hide = True
        self.deadzone = 0.12
        self.devices: dict[int, Device] = {}
        self._nav = (0, 0, 0, 0, 0, 0, 0)
        self._capture = None
        self._reconfigure = False
        self._pg = self._sdlc = None
        self.restart_requested.connect(self.restart)
        self.sdl_ok: bool | None = None
        self.vigem_ok = True                     # compatibilità: nessun driver da installare
        self.error = ""

    # --- configurazione (thread principale)
    def configure(self, settings) -> None:
        with self._lock:
            self.settings = settings
            changed = (self.enabled, self.hide) != (settings.mapping_enabled, settings.mapping_hide)
            self.enabled = settings.mapping_enabled
            self.hide = settings.mapping_hide
            self.deadzone = settings.mapping_deadzone
            self._reconfigure = changed

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="qube-mapper", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(2.0)
        self._thread = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def active(self) -> bool:
        """Su Qube OS lo stato dei controller arriva sempre da qui (SDL)."""
        return self.running and bool(self.devices)

    def nav_state(self):
        return self._nav             # tupla sostituita in blocco: lettura senza lock (il thread può essere occupato)

    def device_list(self) -> list[dict]:
        devs = list(self.devices.values())
        profs = getattr(self.settings, "mapping_profiles", {}) or {}
        return [dict(guid=d.guid, name=d.name, vid=d.vid, pid=d.pid,
                     mapped=bool(profs.get(d.guid, {}).get("custom") and profs.get(d.guid, {}).get("enabled")),
                     hidden=False, xinput=False, native=False) for d in devs]

    def profile(self, guid: str) -> dict:
        with self._lock:
            return self.settings.mapping_profiles.setdefault(guid, {"name": guid, "enabled": True, "map": {}})

    def set_mapping(self, guid: str, target: str, spec: str) -> None:
        with self._lock:
            self.profile(guid)["map"][target] = spec
            self.profile(guid)["custom"] = True
        self.profilesChanged.emit()

    def set_profile_enabled(self, guid: str, on: bool) -> None:
        with self._lock:
            self.profile(guid)["enabled"] = on
            self._reconfigure = True
        self.profilesChanged.emit()

    def reset_profile(self, guid: str) -> None:
        with self._lock:
            dev = next((d for d in self.devices.values() if d.guid == guid), None)
            self.profile(guid)["map"] = self._default_map(dev) if dev else dict(GENERIC_MAP)
            self.profile(guid)["custom"] = False
        self.profilesChanged.emit()

    def install_packages(self, on_done=None) -> None:
        """Compatibilità: su Qube OS pygame-ce fa parte del sistema."""

    def restart(self) -> None:
        import importlib
        importlib.invalidate_caches()
        self.stop()
        self.sdl_ok = None
        self.error = ""
        if self.enabled:
            self.start()

    def capture(self, guid: str, target: str, timeout: float = 6.0) -> None:
        """Il prossimo input del controller `guid` diventa la sorgente di `target` (segnale captured)."""
        with self._lock:
            self._capture = [guid, target, time.monotonic() + timeout, None]

    def cancel_capture(self) -> None:
        with self._lock:
            self._capture = None

    # --- thread del mapper
    def _run(self):
        try:
            # solo per Qube (procs.set_env): SDL_VIDEODRIVER=dummy passato a un gioco fatto con SDL lo farebbe
            # partire senza finestra
            import procs
            procs.set_env("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
            procs.set_env("SDL_VIDEODRIVER", "dummy")
            procs.set_env("SDL_NO_SIGNAL_HANDLERS", "1")      # i segnali restano a Qube, non a SDL
            procs.set_env("PYGAME_HIDE_SUPPORT_PROMPT", "1")
            import pygame
            from pygame._sdl2 import controller as sdl_controller
            pygame.display.init()
            pygame.joystick.init()
            sdl_controller.init()
            self._pg, self._sdlc = pygame, sdl_controller
            self.sdl_ok = True
        except Exception as e:
            self.sdl_ok = False
            self.error = f"Errore di SDL: {e}"
            log.error("Mapper: %s", self.error)
            self.message.emit(self.error)
            return
        log.info("Mapper avviato")
        self._reconfigure = True
        power_at = 0.0
        try:
            self._scan()
            while not self._stop.is_set():
                if time.monotonic() - power_at > 10:        # batteria dei controller (SDL): ogni 10 secondi
                    power_at = time.monotonic()
                    self._read_power()
                for ev in self._pg.event.get():
                    if ev.type in (self._pg.JOYDEVICEADDED, self._pg.JOYDEVICEREMOVED):
                        self._scan()
                with self._lock:
                    self._reconfigure = False
                    self._tick()
                time.sleep(0.004)
        except Exception as e:
            log.error("Mapper: errore %s", e)
            self.message.emit(f"Mapping del controller interrotto: {e}")
        finally:
            with self._lock:
                self.devices.clear()
                self._nav = (0, 0, 0, 0, 0, 0, 0)
            import gamepad
            gamepad.SDL_POWER = {}
            try:
                self._pg.quit()
            except Exception:
                pass
            log.info("Mapper fermato")

    def _read_power(self):
        """Livello della batteria che SDL legge dai driver (PlayStation, Switch…), per gamepad.battery_status."""
        import gamepad
        out = {}
        for d in list(self.devices.values()):
            try:
                lv = d.js.get_power_level()
            except Exception:                               # noqa: BLE001
                continue
            if lv and lv != "unknown":
                out[d.guid] = lv
        gamepad.SDL_POWER = out

    def _default_map(self, dev: Device) -> dict:
        if self._pg is None:
            return dict(GENERIC_MAP)
        try:
            for i in range(self._pg.joystick.get_count()):
                js = self._pg.joystick.Joystick(i)
                if js.get_instance_id() == dev.js.get_instance_id() and self._sdlc.is_controller(i):
                    mapped = from_sdl_mapping(self._sdlc.Controller(i).get_mapping())
                    if mapped:
                        return mapped
        except Exception as e:
            log.warning("Mapper: mappatura SDL non disponibile per %s: %s", dev.name, e)
        return dict(GENERIC_MAP)

    def _scan(self):
        pg = self._pg
        with self._lock:
            present = {}
            for i in range(pg.joystick.get_count()):
                try:
                    js = pg.joystick.Joystick(i)
                    present[js.get_instance_id()] = js
                except Exception:
                    continue
            for iid in list(self.devices):
                if iid not in present:
                    log.info("Mapper: scollegato %s", self.devices[iid].name)
                    self.devices.pop(iid)
            now = time.monotonic()
            for iid, js in present.items():
                if iid in self.devices:
                    continue
                dev = Device(js, js.get_guid(), js.get_name())
                self.devices[iid] = dev
                prof = self.settings.mapping_profiles.get(dev.guid)
                if prof is None or not prof.get("map"):
                    self.settings.mapping_profiles[dev.guid] = {"name": dev.name, "enabled": True,
                                                                "custom": False, "map": self._default_map(dev)}
                log.info("Mapper: collegato %s (guid %s, VID %04X PID %04X)", dev.name, dev.guid, dev.vid, dev.pid)
                self._reconfigure = True
                self.profilesChanged.emit()
        self.devicesChanged.emit()

    def _tick(self):
        nav_b, nav = 0, [0.0] * 6
        cap = self._capture
        for d in self.devices.values():
            prof = self.settings.mapping_profiles.get(d.guid, {})
            if cap is not None and cap[0] == d.guid:
                self._capture_step(d, cap)
            b, lx, ly, rx, ry, lt, rt = compute(d.js, prof.get("map", {}), self.deadzone)
            nav_b |= b
            nav = [max(nav[0], lx, key=abs), max(nav[1], ly, key=abs), max(nav[2], lt), max(nav[3], rt),
                   max(nav[4], rx, key=abs), max(nav[5], ry, key=abs)]
        self._nav = (nav_b, int(nav[0] * 32767), int(nav[1] * 32767), int(nav[2] * 255), int(nav[3] * 255),
                     int(nav[4] * 32767), int(nav[5] * 32767))
        if cap is not None and time.monotonic() > cap[2]:
            self._capture = None
            self.captured.emit(cap[1], "")

    def _capture_step(self, dev: Device, cap):
        snap = snapshot(dev.js)
        if cap[3] is None:
            cap[3] = snap                 # stato di partenza: si cerca il primo input diverso
            return
        spec = detect_input(cap[3], snap, cap[1])
        if not spec:
            # un tasto tenuto premuto all'inizio (es. A per avviare la mappatura) conta di nuovo appena
            # lo si lascia: prima restava "già premuto" per tutto il passo e non si poteva più assegnare
            for k, v in snap.items():
                if k.startswith("b") and v < 0.5:
                    cap[3][k] = 0.0
                elif k.startswith("h") and v == (0, 0):
                    cap[3][k] = (0, 0)
        if spec:
            self.profile(dev.guid)["map"][cap[1]] = spec
            self.profile(dev.guid)["custom"] = True
            self._capture = None
            log.info("Mapper: %s -> %s per %s", cap[1], spec, dev.name)
            self.profilesChanged.emit()
            self.captured.emit(cap[1], spec)
