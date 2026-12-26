"""Modalità di debug audio: un pannello in sovraimpressione (sempre in primo piano, non prende né focus né
clic) che mostra quali suoni stanno suonando e perché: sottofondo con il motivo, musica, suoni
dell'interfaccia in corso e gli ultimi eventi con chi li ha chiesti (modulo.funzione:riga) e com'è andata.
Si accende in Impostazioni › Audio › «Debug audio» (o con Ctrl+Maiusc+D in qView)."""
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import QWidget

import sounds
import theme

OK, WARN, BAD, DIM = QColor("#7bd88f"), QColor("#f2c14e"), QColor("#ff6b6b"), QColor(255, 255, 255, 150)


class AudioDebug(QWidget):
    def __init__(self, ctl):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput | Qt.NoDropShadowWindowHint)
        self.ctl = ctl
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self._timer = QTimer(self, interval=150, timeout=self._refresh)
        self.lines: list[tuple[str, QColor, bool]] = []

    def start(self):
        screen = QGuiApplication.primaryScreen()
        big = getattr(self.ctl, "big", None)
        if big is not None and big.isVisible():
            screen = big.screen()
        geo = screen.geometry()
        self.k = max(0.8, min(2.0, geo.height() / 1080))
        self.resize(int(640 * self.k), int(520 * self.k))
        self.move(geo.x() + int(16 * self.k), geo.y() + int(120 * self.k))
        try:
            self._refresh()
        except Exception as e:                       # noqa: BLE001  il pannello si mostra comunque
            import log
            log.warning("Debug audio: %s", e)
        self.show()
        self.raise_()
        try:
            import winctl
            winctl.keep_topmost(int(self.winId()))
        except Exception:                            # noqa: BLE001
            pass
        self._timer.start()
        import log
        g = self.geometry()
        log.info("Debug audio: pannello acceso (%dx%d in %d,%d, schermo %s, visibile=%s)", g.width(), g.height(),
                 g.x(), g.y(), screen.name(), self.isVisible())

    def stop(self):
        self._timer.stop()
        self.hide()

    def _music(self) -> tuple[str, QColor]:
        mp = getattr(self.ctl, "_music", None)
        if mp is None:
            return "ferma (lettore non ancora usato)", DIM
        try:
            if mp.playing:
                title = " · ".join(x for x in (mp.title(), mp.artist()) if x) or "brano"
                return f"▶ {title}", OK
            return "ferma", DIM
        except Exception as e:                       # noqa: BLE001
            return f"? ({e})", WARN

    def _refresh(self):
        try:
            self._build()
        except Exception as e:                       # noqa: BLE001  mai un pannello vuoto senza spiegazione
            self.lines = [("DEBUG AUDIO", QColor(theme.ACCENT_HOVER), True), (f"Errore: {e}", BAD, False)]
            self.update()

    def _build(self):
        st = sounds.debug_state()
        now = time.monotonic()
        L = []
        L.append(("DEBUG AUDIO", QColor(theme.ACCENT_HOVER), True))
        pack = f"pacchetto {st['pack']} · volume {int(st['volume'] * 100)}%"
        if not st["enabled"]:
            L.append((f"Suoni dell'interfaccia: SPENTI ({pack})", BAD, False))
        elif st["muted_by_music"]:
            L.append((f"Suoni dell'interfaccia: zittiti dalla musica ({pack})", WARN, False))
        else:
            L.append((f"Suoni dell'interfaccia: attivi ({pack})", OK, False))
        if sounds.sound_path("move") is None:
            L.append(("   i file dei suoni non si trovano: pacchetto mancante o incompleto", BAD, False))
        amb = st["ambient"]
        if amb:
            state = "in riproduzione" if st["ambient_playing"] else "in caricamento"
            L.append((f"Sottofondo: {amb} ({sounds.DESC.get(amb, '')}) · {state}", OK if st["ambient_playing"] else WARN,
                      False))
        else:
            L.append(("Sottofondo: nessuno", DIM, False))
        L.append((f"   perché: {st['ambient_why'] or '—'}", DIM, False))
        text, col = self._music()
        L.append((f"Musica: {text}", col, False))
        if st["voices"]:
            L.append(("Suonano adesso: " + ", ".join(f"{n} ×{c}" if c > 1 else n for n, c in st["voices"]), OK, False))
        else:
            L.append(("Suonano adesso: nessun suono dell'interfaccia", DIM, False))
        L.append(("", DIM, False))
        L.append(("Ultimi eventi (più recente in alto)", QColor(theme.ACCENT_HOVER), True))
        for t, name, why, outcome in reversed(st["events"]):
            col = OK if outcome in ("suona", "sottofondo avviato") else BAD if outcome == "file mancante" else WARN
            desc = sounds.DESC.get(name, "")
            L.append((f"{now - t:5.1f}s  {name}{f' ({desc})' if desc else ''} — {outcome}", col, False))
            lead = "perché:" if "sottofondo" in outcome else "chiesto da"
            L.append((f"          {lead} {why}", DIM, False))
        self.lines = L
        self.update()

    def paintEvent(self, e):
        k = self.k
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        f = QFont("Consolas")
        f.setStyleHint(QFont.Monospace)
        f.setPixelSize(int(13 * k))
        fb = QFont(f)
        fb.setBold(True)
        lh = QFontMetrics(f).height() + 2 * k
        h = min(self.height(), int(len(self.lines) * lh + 24 * k))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(10, 12, 16, 215))
        p.drawRoundedRect(QRectF(0, 0, self.width(), h), 8 * k, 8 * k)
        y = 12 * k
        fm = QFontMetrics(f)
        for text, col, bold in self.lines:
            if y + lh > h:
                break
            p.setFont(fb if bold else f)
            p.setPen(col)
            p.drawText(QRectF(12 * k, y, self.width() - 24 * k, lh), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(text, Qt.ElideRight, int(self.width() - 24 * k)))
            y += lh
