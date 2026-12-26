"""Siti web in "versione TV": niente puntatore, si va da un elemento all'altro con la croce del controller.

Serve a tutte le app della scheda TV:
- nel browser di Qube (tvbrowser.py, QtWebEngine) lo script si inietta direttamente;
- nelle app che il browser di Qube non può riprodurre (DRM Widevine e video H.264: Netflix, Prime Video,
  Disney+, DAZN, RaiPlay, Mediaset, Twitch) si usa un Chromium installato che NON sia Edge (Chrome, Brave,
  Vivaldi, Opera) in modalità app, e lo stesso script gli arriva dal protocollo DevTools (CdpInjector), sul
  suo profilo separato e solo da questo PC (127.0.0.1, porta scelta dal browser).

Lo script:
- nasconde il puntatore e le barre di scorrimento;
- disegna un bordo ben visibile sull'elemento scelto e lo tiene al centro dello schermo;
- con la navigazione spaziale di Chromium le frecce passano all'elemento più vicino in quella direzione;
  se nulla è scelto, la prima freccia sceglie il primo elemento visibile;
- "Indietro" del controller: esce dallo schermo intero del video, altrimenti torna alla pagina di prima.
"""
import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.request
from pathlib import Path

import log

BACK_KEY = "F13"            # tasto che il controller manda per "indietro" (nessun sito lo usa)


def script(accent: str = "#6a00ff", tv_native: bool = False) -> str:
    """Script iniettato in ogni pagina. tv_native: il sito è già fatto per la TV (YouTube TV): solo puntatore
    e barre nascosti, la navigazione la fa il sito."""
    a = accent.lstrip("#")
    if len(a) != 6:
        a = "6a00ff"
    ring = "" if tv_native else (
        ":focus-visible, .qube-focus {"
        " outline: 4px solid #ffffff !important; outline-offset: 4px !important;"
        f" box-shadow: 0 0 0 10px #{a}66, 0 12px 40px rgba(0,0,0,.55) !important;"
        " border-radius: 10px; transition: outline-offset .12s ease, box-shadow .12s ease; }")
    css = ("*, *::before, *::after { cursor: none !important; }"
           " ::-webkit-scrollbar { width: 0 !important; height: 0 !important; display: none !important; }"
           " html { scrollbar-width: none !important; }" + ring)
    return """
(function () {
  if (window.__qubeTv) return; window.__qubeTv = true;
  var CSS = %s, NATIVE = %s, BACK = %s;
  function style() {
    var root = document.head || document.documentElement;
    if (!root || document.getElementById('qube-tv-style')) return;     // documento non ancora pronto
    var s = document.createElement('style'); s.id = 'qube-tv-style'; s.textContent = CSS;
    root.appendChild(s);
  }
  try { style(); } catch (_) {}
  document.addEventListener('DOMContentLoaded', style);
  document.addEventListener('readystatechange', style);
  setInterval(style, 2000);
  function visible(el) {
    var r = el.getBoundingClientRect();
    if (r.width < 8 || r.height < 8) return false;
    if (r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth) return false;
    var cs = getComputedStyle(el);
    return cs.visibility !== 'hidden' && cs.display !== 'none' && cs.opacity !== '0';
  }
  function first() {
    var all = document.querySelectorAll('a[href], button, [role=button], [role=link], [tabindex]:not([tabindex="-1"]), input, select');
    var best = null, bd = 1e12;
    for (var i = 0; i < all.length; i++) {
      var el = all[i]; if (el.disabled || !visible(el)) continue;
      var r = el.getBoundingClientRect(), d = r.top * 4 + r.left;     // in alto a sinistra
      if (d < bd) { bd = d; best = el; }
    }
    return best;
  }
  document.addEventListener('keydown', function (e) {
    if (e.key === BACK || e.code === BACK) {
      e.preventDefault(); e.stopPropagation();
      if (document.fullscreenElement) { document.exitFullscreen(); return; }
      if (NATIVE) {
        var t = document.activeElement || document.body;
        t.dispatchEvent(new KeyboardEvent('keydown', {key: 'Escape', code: 'Escape', keyCode: 27, which: 27, bubbles: true}));
        return;
      }
      history.back(); return;
    }
    if (NATIVE || !/^Arrow/.test(e.key)) return;
    var a = document.activeElement;
    if (a && a !== document.body && a !== document.documentElement) return;
    var el = first();
    if (el) { el.focus({preventScroll: false}); e.preventDefault(); e.stopPropagation(); }
  }, true);
  if (!NATIVE) {
    document.addEventListener('focusin', function (e) {
      try { e.target.scrollIntoView({block: 'center', inline: 'nearest', behavior: 'smooth'}); } catch (_) {}
    }, true);
  }
})();
""" % (json.dumps(css), "true" if tv_native else "false", json.dumps(BACK_KEY))


# --------------------------------------------------------------------------- browser esterni (mai Edge)
# (nome, app di Flathub, programma di sistema). Edge è escluso apposta.
CHROMIUMS = [
    ("Google Chrome", "com.google.Chrome", "google-chrome-stable"),
    ("Brave", "com.brave.Browser", "brave-browser"),
    ("Vivaldi", "com.vivaldi.Vivaldi", "vivaldi-stable"),
    ("Chromium", "org.chromium.Chromium", "chromium-browser"),
    ("Opera", "com.opera.Opera", "opera"),
]
FLATPAK_PROCS = {"com.google.Chrome": "chrome", "com.brave.Browser": "brave", "com.vivaldi.Vivaldi": "vivaldi-bin",
                 "org.chromium.Chromium": "chromium", "com.opera.Opera": "opera",
                 "google-chrome-stable": "chrome", "brave-browser": "brave", "vivaldi-stable": "vivaldi-bin",
                 "chromium-browser": "chromium"}


def find_chromium() -> tuple[str, Path] | None:
    """(nome, percorso) del primo browser Chromium installato con la protezione dei contenuti (Widevine):
    prima le app di Flathub (lo Store di Qube installa Chrome), poi quelli di sistema."""
    import shutil
    import flatapps
    for name, app_id, native in CHROMIUMS:
        p = flatapps.bin_path(app_id)
        if p is not None:
            return name, p
        w = shutil.which(native)
        if w:
            return name, Path(w)
    return None


def chromium_args(exe: Path, profile: Path, url: str, rect, scale: float) -> list[str]:
    argv = [str(exe), f"--user-data-dir={profile}", f"--app={url}", "--start-fullscreen", "--kiosk",
            "--no-first-run", "--no-default-browser-check", "--disable-features=Translate,HardwareMediaKeyHandling",
            "--autoplay-policy=no-user-gesture-required", "--enable-spatial-navigation",
            "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1",
            "--disable-session-crashed-bubble", "--hide-crash-restore-bubble", "--noerrdialogs",
            "--disable-infobars", "--overscroll-history-navigation=0"]
    if scale and abs(scale - 1.0) > 0.01:
        argv.append(f"--force-device-scale-factor={scale:.2f}")
    if rect is not None:
        x, y, w, h = rect
        argv += [f"--window-position={x},{y}", f"--window-size={w},{h}"]
    return argv


def tv_scale(width_px: int) -> float:
    """Ingrandimento perché un sito per PC si legga dal divano: ~1280 punti CSS di larghezza."""
    return max(1.0, min(3.0, round(width_px / 1280, 2))) if width_px else 1.0


# --------------------------------------------------------------------------- DevTools (WebSocket minimo)
class _WS:
    """Client WebSocket minimo (solo testo, solo 127.0.0.1) per il protocollo DevTools."""

    def __init__(self, url: str, timeout: float = 3.0):
        assert url.startswith("ws://")
        hostport, path = url[5:].split("/", 1)
        host, port = hostport.rsplit(":", 1)
        if host not in ("127.0.0.1", "localhost"):
            raise ValueError("solo locale")
        self.sock = socket.create_connection((host, int(port)), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("chiuso")
            resp += chunk
        if b" 101 " not in resp.split(b"\r\n", 1)[0]:
            raise ConnectionError(resp.split(b"\r\n", 1)[0].decode(errors="replace"))
        self.buf = resp.split(b"\r\n\r\n", 1)[1]
        self.next_id = 1

    def send(self, method: str, params: dict | None = None) -> int:
        i = self.next_id
        self.next_id += 1
        data = json.dumps({"id": i, "method": method, "params": params or {}}).encode()
        head = bytearray([0x81])
        n = len(data)
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        mask = os.urandom(4)
        head += mask
        self.sock.sendall(bytes(head) + bytes(b ^ mask[k % 4] for k, b in enumerate(data)))
        return i

    def drain(self) -> None:
        """Legge e scarta quello che è arrivato (risposte), senza bloccare."""
        self.sock.setblocking(False)
        try:
            while True:
                chunk = self.sock.recv(65536)
                if not chunk:
                    raise ConnectionError("chiuso")
        except BlockingIOError:
            pass
        finally:
            self.sock.setblocking(True)

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class CdpInjector:
    """Inietta lo script TV in ogni pagina del browser aperto con --remote-debugging-port=0 sul profilo dato.
    Thread in sottofondo finché stop() o il browser si chiude."""

    def __init__(self, profile: Path, source: str):
        self.profile = Path(profile)
        self.source = source
        self._stop = threading.Event()
        self._conns: dict = {}
        self._port = 0
        self._thread = threading.Thread(target=self._run, name="tvweb-cdp", daemon=True)

    def start(self):
        try:
            (self.profile / "DevToolsActivePort").unlink()       # quello di un'apertura precedente
        except OSError:
            pass
        self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    def _read_port(self) -> int:
        try:
            return int((self.profile / "DevToolsActivePort").read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return 0

    def _targets(self) -> list:
        with urllib.request.urlopen(f"http://127.0.0.1:{self._port}/json/list", timeout=2) as r:
            return [t for t in json.loads(r.read().decode()) if t.get("type") == "page"]

    def _run(self):
        t0 = time.monotonic()
        while not self._stop.is_set():
            if not self._port:
                self._port = self._read_port()
                if not self._port:
                    if time.monotonic() - t0 > 60:
                        log.warning("TV: il browser non ha aperto DevTools: niente versione TV")
                        return
                    self._stop.wait(0.3)
                    continue
            try:
                targets = self._targets()
            except OSError:
                if time.monotonic() - t0 > 10 and not self._conns:
                    pass
                self._stop.wait(1.0)
                if self._conns and not self._port_alive():
                    break                                       # browser chiuso
                continue
            seen = set()
            for t in targets:
                tid, url = t.get("id"), t.get("webSocketDebuggerUrl")
                if not tid or not url:
                    continue
                seen.add(tid)
                ws = self._conns.get(tid)
                try:
                    if ws is None:
                        ws = _WS(url)
                        ws.send("Page.addScriptToEvaluateOnNewDocument", {"source": self.source})
                        self._conns[tid] = ws
                    ws.send("Runtime.evaluate", {"expression": self.source})     # anche sulla pagina già aperta
                    ws.drain()
                except (OSError, ValueError, ConnectionError) as e:
                    log.info("TV: DevTools %s: %s", tid[:8], e)
                    if ws is not None:
                        ws.close()
                    self._conns.pop(tid, None)
            for tid in list(self._conns):
                if tid not in seen:
                    self._conns.pop(tid).close()
            self._stop.wait(2.0)
        for ws in self._conns.values():
            ws.close()
        self._conns.clear()

    def _port_alive(self) -> bool:
        try:
            with socket.create_connection(("127.0.0.1", self._port), timeout=1):
                return True
        except OSError:
            return False
