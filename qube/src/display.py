"""Schermi su Qube OS: risoluzione e frequenza dello schermo di gamescope.

- `screens()`: gli schermi (da Qt); `device_for(screen)`: il connettore DRM ("HDMI-A-1", "DP-2", "eDP-1").
- `modes(device)`: risoluzioni e frequenze dello schermo, lette dall'EDID del connettore (/sys/class/drm).
- `set_mode(device, w, h, hz)`: le salva per la sessione di Qube (~/.config/environment.d/qube-display.conf:
  SCREEN_WIDTH, SCREEN_HEIGHT, CUSTOM_REFRESH_RATES, letti da qube-session all'avvio di gamescope).
  Restituisce il messaggio per l'utente: la modalità vale dal prossimo avvio della sessione.
"""
from __future__ import annotations

from pathlib import Path

import log

DRM = Path("/sys/class/drm")
CONF = Path.home() / ".config" / "environment.d" / "qube-display.conf"
APPLY_LATER = "si applica al prossimo avvio di Qube"


def _connectors() -> list[Path]:
    """Connettori collegati (card0-HDMI-A-1…)."""
    out = []
    for p in sorted(DRM.glob("card*-*")):
        try:
            if (p / "status").read_text().strip() == "connected":
                out.append(p)
        except OSError:
            continue
    return out


def _name(p: Path) -> str:
    return p.name.split("-", 1)[1] if "-" in p.name else p.name


def device_for(screen) -> str:
    """Il connettore di un QScreen: Qt su X11/Wayland usa già il nome del connettore; altrimenti il primo."""
    if screen is None:
        return ""
    names = [_name(p) for p in _connectors()]
    return screen.name() if screen.name() in names else (names[0] if names else screen.name())


def screen_for(device: str):
    if not device:
        return None
    from PySide6.QtGui import QGuiApplication
    for sc in QGuiApplication.screens():
        if sc.name() == device or device_for(sc) == device:
            return sc
    return None


def describe(screen) -> str:
    if screen is None:
        return "nessuno"
    g = screen.geometry()
    return (f"{screen.name()} ({device_for(screen) or '?'}) {g.x()},{g.y()} {g.width()}x{g.height()} "
            f"scala {screen.devicePixelRatio():g}")


def screens() -> list[dict]:
    from PySide6.QtGui import QGuiApplication
    out = []
    for i, sc in enumerate(QGuiApplication.screens()):
        g = sc.geometry()
        dpr = sc.devicePixelRatio()
        model = " ".join(x for x in (sc.manufacturer(), sc.model()) if x).strip()
        out.append({"name": sc.name(), "index": i + 1, "model": model or sc.name(),
                    "w": round(g.width() * dpr), "h": round(g.height() * dpr), "hz": round(sc.refreshRate()),
                    "primary": sc is QGuiApplication.primaryScreen()})
    return out


def label(s: dict) -> str:
    return f"{s['index']}: {s['model']}  (principale)" if s["primary"] else f"{s['index']}: {s['model']}"


def _conn(device: str) -> Path | None:
    cons = _connectors()
    return next((p for p in cons if _name(p) == device), cons[0] if cons else None)


def _edid_modes(edid: bytes) -> set[tuple[int, int, int]]:
    """Modalità dai descrittori dettagliati dell'EDID (blocco base e blocchi CTA)."""
    out = set()

    def dtd(b: bytes):
        clock = int.from_bytes(b[0:2], "little") * 10_000
        if not clock:
            return
        ha = b[2] | ((b[4] & 0xF0) << 4)
        hb = b[3] | ((b[4] & 0x0F) << 8)
        va = b[5] | ((b[7] & 0xF0) << 4)
        vb = b[6] | ((b[7] & 0x0F) << 8)
        if ha >= 640 and va >= 400 and (ha + hb) and (va + vb):
            out.add((ha, va, round(clock / ((ha + hb) * (va + vb)))))
    if len(edid) >= 128:
        for i in range(4):
            dtd(edid[54 + 18 * i:72 + 18 * i])
        for blk in range(1, len(edid) // 128):
            b = edid[128 * blk:128 * (blk + 1)]
            if b[0] == 0x02 and b[2] >= 4:
                for off in range(b[2], 128 - 18, 18):
                    dtd(b[off:off + 18])
    return out


def modes(device: str) -> list[tuple[int, int, int]]:
    p = _conn(device)
    if p is None:
        return []
    found = set()
    try:
        found |= _edid_modes((p / "edid").read_bytes())
    except OSError:
        pass
    try:                                                    # risoluzioni del driver, almeno a 60 Hz
        for line in (p / "modes").read_text().split():
            w, _, h = line.partition("x")
            if w.isdigit() and h.rstrip("i").isdigit() and int(w) >= 640:
                found.add((int(w), int(h.rstrip("i")), 60))
    except OSError:
        pass
    return sorted(found, key=lambda m: (-m[0] * m[1], -m[2]))


def current(device: str) -> tuple[int, int, int] | None:
    saved = _read_conf()
    if saved.get("SCREEN_WIDTH", "").isdigit():
        hz = (saved.get("CUSTOM_REFRESH_RATES", "60").split(",")[0] or "60")
        return int(saved["SCREEN_WIDTH"]), int(saved["SCREEN_HEIGHT"]), int(hz) if hz.isdigit() else 60
    sc = screen_for(device)
    if sc is None:
        return None
    g, dpr = sc.geometry(), sc.devicePixelRatio()
    return round(g.width() * dpr), round(g.height() * dpr), round(sc.refreshRate())


def resolutions(device: str) -> list[tuple[int, int]]:
    seen, out = set(), []
    for w, h, _ in modes(device):
        if (w, h) not in seen:
            seen.add((w, h))
            out.append((w, h))
    return out


def rates(device: str, w: int, h: int) -> list[int]:
    return sorted({hz for mw, mh, hz in modes(device) if (mw, mh) == (w, h)}, reverse=True)


def _read_conf() -> dict:
    out = {}
    try:
        for line in CONF.read_text().splitlines():
            k, _, v = line.partition("=")
            out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def set_mode(device: str, w: int, h: int, hz: int) -> str:
    """Salva risoluzione e frequenza per la sessione di Qube. Restituisce APPLY_LATER (non un errore)."""
    conf = _read_conf()
    conf.update(SCREEN_WIDTH=str(w), SCREEN_HEIGHT=str(h), CUSTOM_REFRESH_RATES=str(hz), QUBE_OUTPUT=device)
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text("".join(f"{k}={v}\n" for k, v in conf.items()))
    log.info("Schermo %s: %dx%d a %d Hz salvati per la prossima sessione", device, w, h, hz)
    return APPLY_LATER


def primary_device() -> str:
    cons = _connectors()
    return _name(cons[0]) if cons else ""


def make_primary(device: str) -> str:
    """In gamescope c'è uno schermo solo: quello scelto per la sessione."""
    conf = _read_conf()
    conf["QUBE_OUTPUT"] = device
    CONF.parent.mkdir(parents=True, exist_ok=True)
    CONF.write_text("".join(f"{k}={v}\n" for k, v in conf.items()))
    return ""
