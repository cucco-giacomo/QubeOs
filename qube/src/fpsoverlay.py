"""Contatore FPS sopra il gioco (si attiva dalla barra laterale del tasto Guide o dalle Impostazioni).

Una piccola finestra sempre in primo piano, trasparente ai clic e che non prende mai il focus
(come la notifica dei brani): il gioco continua a ricevere mouse, tastiera e controller.
I dati arrivano dalla registrazione delle prestazioni (perf.Recorder), letta ogni mezzo secondo:
nessun segnale tra thread e nessuna chiamata dentro il processo del gioco.
Si vede solo quando la finestra davanti è quella del gioco (non sopra qView, l'overlay o il desktop), sullo
schermo di quella finestra.

In gamescope la finestra è un overlay (STEAM_OVERLAY) senza input: gamescope la compone sopra il gioco.
"""
import os
from collections import deque

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

import log
import theme

class _NoOsd:
    active = False

    def available(self) -> bool:
        return False

    def show(self, text: str) -> bool:
        return False

    def clear(self) -> None:
        pass

    def close(self) -> None:
        pass


CORNERS = [("tl", "In alto a sinistra"), ("tr", "In alto a destra"),
           ("bl", "In basso a sinistra"), ("br", "In basso a destra")]
LIMITER_COLORS = {"gpu": "#ff8a4c", "cpu": "#4cc3ff", "cap": "#5ad07a", "mixed": "#c9a7ff"}


class FpsCounter(QWidget):
    def __init__(self, ctl):
        flags = (Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                 | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.ctl = ctl
        self.setWindowTitle("Qube – FPS")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.history: deque = deque(maxlen=60)
        self._last_t = None
        self.data: dict = {}
        self.low1 = None
        self.has_pm = False
        self._screen_name = ""
        self._k = 1.0
        self.exclusive = False             # il gioco tiene lo schermo intero esclusivo (ultima volta davanti)
        self.game_exe = ""                 # eseguibile della finestra del gioco (per le ottimizzazioni)
        self.fso_off = False               # per quel gioco le ottimizzazioni a schermo intero sono spente
        self._fg = 0
        self.rtss = _NoOsd()                  # compatibilità: nessun programma esterno disegna nel gioco
        self._timer = QTimer(self, interval=500, timeout=self._tick)
        self._timer.start()
        self._tick()

    # --- dati e visibilità (timer nel thread dell'interfaccia)
    def _tick(self):
        try:
            self._read()
            want = self._should_show()
            if want and self.rtss.show(self._osd_text()):
                # RivaTuner lo disegna dentro il gioco: si vede anche a schermo intero esclusivo
                if self.isVisible():
                    self.hide()
            elif want:
                self._place()
                if not self.isVisible():
                    self.show()
                    self.raise_()
                self._keep_on_top()
                self.update()
            else:
                self.rtss.clear()
                if self.isVisible():
                    self.hide()
        except Exception as e:                       # il contatore non deve mai disturbare il gioco
            log.warning("Contatore FPS: %s", e)
            self.hide()

    def _check_exclusive(self):
        """Il gioco davanti tiene lo schermo in modo esclusivo? (lo si ricorda per il menu laterale)"""
        import winctl
        excl = winctl.d3d_fullscreen()
        fg, pid = winctl.foreground_window_pid()
        if excl != self.exclusive or (excl and fg != self._fg):
            self.exclusive = excl
            self._fg = fg
            if excl:
                self.game_exe = winctl.process_path(pid)
                self.fso_off = winctl.fso_disabled(self.game_exe)
                log.info("Contatore FPS: %s è a schermo intero esclusivo (ottimizzazioni %s): una finestra "
                         "sopra non si vede%s", self.game_exe or "il gioco", "spente" if self.fso_off else "attive",
                         "")

    def _osd_text(self) -> str:
        """La riga del contatore in testo semplice."""
        d = self.data
        fps = d.get("fps")
        parts = [f"Qube  {fps:.0f} FPS" if fps else "Qube  -- FPS"]
        if fps:
            parts.append(f"{d.get('frametime', 0):.1f} ms".replace(".", ","))
            if self.low1:
                parts.append(f"1% low {self.low1:.0f}")
        cpu = d.get("cpu")
        gpu = d.get("gpu_game") if d.get("gpu_game") is not None else d.get("gpu")
        if cpu is not None:
            parts.append(f"CPU {cpu:.0f}%")
        if gpu is not None:
            parts.append(f"GPU {gpu:.0f}%")
        return "  |  ".join(parts)

    def _read(self):
        rec = self.ctl.recorder
        if rec is None:
            self.data = {}
            return
        live = dict(rec.live or {})
        self.has_pm = bool(rec.presentmon)
        if live.get("t") != self._last_t:
            self._last_t = live.get("t")
            if live.get("fps"):
                self.history.append(live["fps"])
            elif not self.has_pm:
                self.history.clear()
            try:
                import perf
                p99 = perf.percentile_ms(rec.hist, 0.99)
                self.low1 = 1000.0 / p99 if p99 else None
            except Exception:
                self.low1 = None
        self.data = live

    def _should_show(self) -> bool:
        ctl = self.ctl
        s = ctl.session
        if not ctl.settings.fps_overlay or s is None or not s.running or s.suspended or ctl.overlay is not None:
            return False
        import winctl
        fg = winctl.foreground_pid()
        return not fg or (fg != os.getpid() and fg in set(s.pids))

    def _screen(self):
        """Lo schermo su cui si trova la finestra del gioco (altrimenti quello di qView). Prima la finestra in
        primo piano (è quella del gioco quando il contatore si vede): la più grande del gioco poteva essere
        un'altra (launcher, finestra nascosta) su un altro schermo."""
        window = self.ctl.big or self.ctl.main
        return window.screen() if window is not None else QGuiApplication.primaryScreen()

    def _place(self):
        sc = self._screen()
        g = sc.geometry()
        self._k = max(0.7, min(2.0, g.height() / 1080))
        k = self._k
        w, h = int(236 * k), int(112 * k)
        m = int(18 * k)
        corner = self.ctl.settings.fps_corner
        x = g.left() + m if corner in ("tl", "bl") else g.right() - w - m
        y = g.top() + m if corner in ("tl", "tr") else g.bottom() - h - m
        if self.size().width() != w or self.size().height() != h:
            self.resize(w, h)
        if self.pos() != QPoint(x, y):
            self.move(x, y)

    def _keep_on_top(self):
        """Alcuni giochi si mettono anche loro in primo piano: si ribadisce, senza attivarsi né aspettare."""
        import winctl
        winctl.set_overlay(int(self.winId()), True, input_focus=False)

    # --- disegno
    def paintEvent(self, e):
        k = self._k
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(8, 10, 14, 175))
        p.drawRoundedRect(r, 12 * k, 12 * k)
        pad = 14 * k
        d = self.data
        fps = d.get("fps")
        lim = d.get("limiter")
        accent = QColor(LIMITER_COLORS.get(lim, theme.ACCENT))

        # numero grande
        p.setPen(QColor("#ffffff"))
        f = theme.font_px(int(40 * k), QFont.Bold)
        p.setFont(f)
        big = f"{fps:.0f}" if fps else "—"
        bw = p.fontMetrics().horizontalAdvance(big)
        p.drawText(QRectF(pad, 6 * k, r.width(), 50 * k), Qt.AlignLeft | Qt.AlignVCenter, big)
        p.setFont(theme.font_px(int(13 * k), QFont.Bold))
        p.setPen(QColor(255, 255, 255, 170))
        p.drawText(QRectF(pad + bw + 6 * k, 22 * k, 60 * k, 28 * k), Qt.AlignLeft | Qt.AlignVCenter, "FPS")

        # riga dei dettagli
        p.setFont(theme.font_px(int(12 * k)))
        if fps:
            parts = [f"{d.get('frametime', 0):.1f} ms".replace(".", ",")]
            if self.low1:
                parts.append(f"1% low {self.low1:.0f}")
            line = "  ·  ".join(parts)
        elif self.ctl.recorder is None:
            line = "In attesa del gioco…"
        elif not self.has_pm:
            line = "FPS: serve PresentMon (Impostazioni)"
        else:
            line = "In attesa dei fotogrammi…"
        p.drawText(QRectF(pad, 54 * k, r.width() - 2 * pad, 18 * k), Qt.AlignLeft | Qt.AlignVCenter, line)

        # CPU / GPU (in colore chi sta frenando)
        def comp(label, val, x, hot):
            p.setPen(accent if hot else QColor(255, 255, 255, 210))
            p.setFont(theme.font_px(int(12 * k), QFont.Bold))
            txt = f"{label} {val:.0f}%" if val is not None else f"{label} —"
            p.drawText(QRectF(x, 74 * k, 100 * k, 18 * k), Qt.AlignLeft | Qt.AlignVCenter, txt)
        comp("CPU", d.get("cpu"), pad, lim == "cpu")
        comp("GPU", d.get("gpu_game") if d.get("gpu_game") is not None else d.get("gpu"), pad + 92 * k,
             lim == "gpu")

        # andamento degli ultimi 60 secondi, in alto a destra
        hist = list(self.history)
        if len(hist) >= 2:
            gx, gy, gw, gh = r.width() - pad - 84 * k, 14 * k, 84 * k, 34 * k
            top = max(hist) * 1.1 or 1
            path = QPainterPath()
            n = len(hist)
            for i, v in enumerate(hist):
                x, y = gx + gw * i / (n - 1), gy + gh - gh * min(1.0, v / top)
                if i:
                    path.lineTo(x, y)
                else:
                    path.moveTo(x, y)
            p.setPen(QPen(accent, 1.6 * k))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.end()

    def closeEvent(self, e):
        self._timer.stop()
        self.rtss.close()
        super().closeEvent(e)
