"""Qube Developer Kit: crea, controlla e prova i pacchetti di suoni, musiche e icone di Qube.

    python tools/qdk.py [cartella del pacchetto]      (oppure «Qube Developer Kit.pyw» nella cartella di Qube)

- Suoni: ogni suono dell'interfaccia, da ascoltare, sostituire con un tuo MP3/OGG/FLAC/WAV o riportare a quello di Qube,
  con il suo volume; il sottofondo può suonare sotto mentre li provi.
- Musica: la forma d'onda dei sottofondi con i punti di loop (trascinabili o a mano, al campione), l'intro
  ombreggiata, «aggancia allo zero», l'ascolto con il loop vero e «prova il giunto» (gli ultimi secondi prima della
  fine del loop e i primi dopo l'inizio, di seguito, come li sentirà Qube).
- Icone: tutte le icone di Qube nei tratti di serie, con le tue PNG o SVG al posto di quelle che vuoi, provate a più
  misure su fondo chiaro e scuro.
- Controllo: cosa viene dal pacchetto e cosa da Qube, file non validi, punti di loop sospetti, giunti che scattano.
- Esporta: la cartella strutturata (formato descritto in src/packs.py); «Installa in Qube» la mette direttamente
  nella cartella «pacchetti», da dove Qube la propone in Impostazioni › Aspetto.
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal   # noqa: E402
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap   # noqa: E402
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QSpinBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,   # noqa: E402
                               QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSlider,
                               QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

import audiofile   # noqa: E402
import numpy as np   # noqa: E402
import packs   # noqa: E402
import tempo   # noqa: E402
from sounds import AMBIENT_LEVEL, LEVELS   # noqa: E402   (i volumi di serie di Qube: l'anteprima suona come Qube)


def qube_ui_volume() -> float:
    """Il «Volume dei suoni» scelto in Qube (Impostazioni › Audio): l'anteprima del Kit lo segue."""
    try:
        import settings as settings_mod
        return max(0.0, min(1.0, float(settings_mod.load().ui_volume)))
    except Exception:                                   # noqa: BLE001
        return 0.6


def pct(v: float) -> str:
    return f"{round(v * 100)}%"

TITLE = "Qube Developer Kit"
DESC = {"move": "navigazione", "back": "indietro", "tab": "cambio di scheda",
        "toggle": "interruttore", "launch": "avvio di un gioco / tema applicato", "error": "errore",
        "edge": "fine del menu (prima/ultima voce, bordo)", "blocked": "riquadro con cui non si può interagire",
        "enter": "conferma ed entrata (A su una voce, in un menu)",
        "guide": "apertura della guida", "blade": "cambio di lama",
        "boot": "avvio (schermata di benvenuto)", "home": "comparsa della dashboard (anche tornando da giochi e app)",
        "amb_dash": "sottofondo della dashboard", "amb_store": "sottofondo dello Store"}
ACCENT = "#6cc72a"
QSS = f"""
QWidget {{ background: #15181d; color: #e8ebef; font-size: 13px; }}
QTabWidget::pane {{ border: 1px solid #2a2f37; }}
QTabBar::tab {{ background: #1d2128; padding: 8px 18px; border: 1px solid #2a2f37; border-bottom: none; }}
QTabBar::tab:selected {{ background: #262b33; color: white; border-top: 2px solid {ACCENT}; }}
QPushButton {{ background: #262b33; border: 1px solid #353b45; padding: 6px 12px; border-radius: 4px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: #0d1a05; font-weight: bold; border: none; }}
QLineEdit, QDoubleSpinBox, QComboBox, QPlainTextEdit {{ background: #0f1115; border: 1px solid #2f353e;
    padding: 4px 6px; border-radius: 3px; }}
QTableWidget, QListWidget {{ background: #101317; border: 1px solid #2a2f37; gridline-color: #232830; }}
QHeaderView::section {{ background: #1d2128; border: none; padding: 6px; color: #aab3bd; }}
QListWidget::item:selected {{ background: #2c3a22; }}
"""


def icon_names() -> list[str]:
    """I nomi di tutte le icone disegnate da Qube (letti da src/icons.py)."""
    text = (SRC / "icons.py").read_text(encoding="utf-8")
    names = set(re.findall(r'name == "([a-z_]+)"', text))
    for group in re.findall(r'name in \(([^)]*)\)', text):
        names.update(re.findall(r'"([a-z_]+)"', group))
    return sorted(names)


def wav_ok(path: Path) -> str:
    """"" se il file audio (MP3, OGG, FLAC o WAV) va bene per Qube, altrimenti il problema."""
    import audiofile
    try:
        audiofile.read(path)
    except (OSError, ValueError, EOFError) as e:
        return f"non si legge ({e})"
    return ""


def read_samples(path: Path):
    """(campioni mono interi a 16 bit, frequenza, fotogrammi), decodificati come li suona Qube."""
    import audiofile
    import numpy as np
    x, rate = audiofile.read(path)
    a = (np.clip(x[:, 0], -1, 1) * 32767).astype(np.int32).tolist()
    return a, rate, len(a)


def seam_report(samples, s: int, e: int, tail_end: int = 0) -> tuple[str, bool]:
    """Quanto «scatta» il segnale al giunto (fine del loop → inizio): si guarda la curvatura (differenza seconda)
    attraverso il giunto e la si confronta con quelle normali del pezzo; un salto netto è un clic. Con la coda
    sovrapposta dopo il giunto si sente inizio + coda, che è quello che si confronta."""
    if e - s < 64:
        return "loop troppo corto", False
    a = samples
    after = a[s] + (a[e] if tail_end > e and e < len(a) else 0)
    kink = abs(after - 2 * a[e - 1] + a[e - 2])
    step = max(1, (e - s) // 20000)
    curv = sorted(abs(a[i + 1] - 2 * a[i] + a[i - 1]) for i in range(s + 1, e - 1, step))
    p99 = curv[int(len(curv) * 0.99)] if curv else 1
    ok = kink <= max(48, p99)
    return (f"scatto al giunto {kink} (normale nel pezzo: fino a {p99}) · "
            + ("liscio" if ok else "potrebbe sentirsi un clic: prova «aggancia allo zero» o sposta i punti")), ok


class Project:
    """Il pacchetto in lavorazione: i file scelti (altrimenti quelli di Qube), i punti di loop e le icone."""

    def __init__(self):
        self.meta = dict(packs.PACK_JSON, name="Il mio pacchetto", author="", icons_tint=True, volumes={},
                         music_disabled=[])
        self.sounds: dict[str, Path] = {}
        self.music: dict[str, Path] = {}
        self.loops: dict[str, tuple[int, int]] = {}
        self.icons: dict[str, Path] = {}
        self.variants: dict[str, list[Path]] = {}        # varianti scelte (oltre al file principale)
        self.tempo: dict[str, tuple[float, int, int]] = {}   # bpm, movimenti per battuta, prima battuta
        self.tails: dict[str, int] = {}                  # coda sovrapposta: fine della coda (0 = senza)
        self.base = packs.builtin()
        self.source: Path | None = None

    def volume(self, name: str) -> float:
        """Volume del suono o del sottofondo nel pacchetto (1 = quello di serie di Qube)."""
        return packs.clamp_volume(self.meta["volumes"].get(name, 1.0))

    def set_volume(self, name: str, v: float) -> None:
        v = round(packs.clamp_volume(v), 2)
        if abs(v - 1.0) < 1e-6:
            self.meta["volumes"].pop(name, None)       # come Qube: non serve scriverlo
        else:
            self.meta["volumes"][name] = v

    def music_on(self, name: str) -> bool:
        return name not in self.meta["music_disabled"]

    def set_music_on(self, name: str, on: bool) -> None:
        off = [n for n in self.meta["music_disabled"] if n != name]
        if not on:
            off.append(name)
        self.meta["music_disabled"] = sorted(off)

    def sound_file(self, name: str) -> tuple[Path | None, str]:
        if name in self.sounds:
            return self.sounds[name], "pacchetto"
        return self.base.sound(name), "Qube"

    def variant_files(self, name: str) -> list[Path]:
        """Le varianti del suono (senza il file principale)."""
        if name in self.variants:
            return list(self.variants[name])
        if name in self.sounds:
            return []
        return self.base.sound_variants(name)[1:]

    def all_variants(self, name: str) -> list[Path]:
        main, _ = self.sound_file(name)
        return ([main] if main is not None else []) + self.variant_files(name)

    def tail_of(self, name: str) -> int:
        if name in self.tails:
            return self.tails[name]
        path, _ = self.music_file(name)
        return packs.read_loop(path).tail_end_frame if path is not None else 0

    def tempo_of(self, name: str) -> tuple[float, int, int]:
        if name in self.tempo:
            return self.tempo[name]
        path, _ = self.music_file(name)
        return (packs.read_tempo(path) if path is not None else None) or (0.0, 4, 0)

    def music_file(self, name: str) -> tuple[Path | None, str]:
        if name in self.music:
            return self.music[name], "pacchetto"
        return self.base.music(name), "Qube"

    def loop(self, name: str) -> tuple[int, int]:
        if name in self.loops:
            return self.loops[name]
        path, _ = self.music_file(name)
        if path is None:
            return 0, 0
        lp = packs.read_loop(path)
        return lp.start_frame, lp.end_frame

    def open(self, folder: Path):
        pk = packs.load(folder)
        self.__init__()
        self.source = folder
        self.meta.update(pk.meta)
        vols = pk.meta.get("volumes") if isinstance(pk.meta.get("volumes"), dict) else {}
        self.meta["volumes"] = {k: packs.clamp_volume(v) for k, v in vols.items()}
        off = pk.meta.get("music_disabled") if isinstance(pk.meta.get("music_disabled"), list) else []
        self.meta["music_disabled"] = [n for n in off if n in packs.MUSIC_NAMES]
        for n in packs.SOUND_NAMES:
            p = pk.sound(n)
            if p is not None:
                self.sounds[n] = p
                self.variants[n] = pk.sound_variants(n)[1:]
        for n in packs.MUSIC_NAMES:
            p = pk.music(n)
            if p is not None:
                self.music[n] = p
                lp = packs.read_loop(p)
                self.loops[n] = (lp.start_frame, lp.end_frame)
                t = packs.read_tempo(p)
                if t:
                    self.tempo[n] = t
                self.tails[n] = lp.tail_end_frame
        for n in icon_names():
            p = pk.icon(n)
            if p is not None:
                self.icons[n] = p

    def export(self, dest_parent: Path, include_base: bool = True, badges_conf: dict | None = None) -> Path:
        """Scrive la cartella strutturata del pacchetto in dest_parent/<nome>. include_base: copia anche i suoni
        di Qube che non hai cambiato (pacchetto completo e indipendente)."""
        safe = re.sub(r'[<>:"/\\|?*]+', "", self.meta.get("name") or "Pacchetto").strip() or "Pacchetto"
        out = dest_parent / safe
        tmp = dest_parent / (safe + ".tmp-qdk")
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir(parents=True)
        for n in packs.SOUND_NAMES:
            src, origin = self.sound_file(n)
            if src is not None and (origin == "pacchetto" or include_base):
                d = tmp / packs.SOUNDS_DIR / n
                d.mkdir(parents=True, exist_ok=True)
                audiofile.to_mp3(src, d / n, audiofile.MP3_KBPS_SOUND)
                for i, v in enumerate(self.variant_files(n), start=2):     # move_2.mp3, move_3.mp3, …
                    audiofile.to_mp3(v, d / f"{n}_{i}", audiofile.MP3_KBPS_SOUND)
        for n in packs.MUSIC_NAMES:
            src, origin = self.music_file(n)
            if src is not None and (origin == "pacchetto" or include_base or n in self.loops):
                d = tmp / packs.MUSIC_DIR / n
                d.mkdir(parents=True, exist_ok=True)
                s, e = self.loop(n)                       # misurati sui campioni decodificati di src
                packs.write_loop(audiofile.to_mp3(src, d / n, audiofile.MP3_KBPS_MUSIC), s, e, self.tempo_of(n),
                                 self.tail_of(n))
        if self.icons:
            d = tmp / packs.ICONS_DIR
            d.mkdir(parents=True, exist_ok=True)
            for n, src in self.icons.items():
                shutil.copy2(src, d / f"{n}{src.suffix.lower()}")
        if badges_conf:                                  # le fasce dei giochi viaggiano col pacchetto
            write_badges(tmp / packs.BADGES_DIR, badges_conf)
        meta = dict(self.meta, format=packs.FORMAT)
        (tmp / "pack.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
        packs.write_readme(tmp)
        if out.exists():
            shutil.rmtree(out)
        tmp.rename(out)
        return out


def write_badges(d: Path, conf: dict) -> None:
    """fasce/fasce.json (solo ciò che differisce dai segnaposto) e le immagini accanto, con nomi relativi."""
    import badges
    out = {"enabled": bool(conf.get("enabled", True)), "size": float(conf.get("size", 12)), "platforms": {}}
    d.mkdir(parents=True, exist_ok=True)
    for plat, st in (conf.get("platforms") or {}).items():
        diff = {}
        for f in badges.FIELDS:
            v = st.get(f)
            if v is None or v == badges.DEFAULTS.get(plat, {}).get(f, ""):
                continue
            if f.startswith("image") and v:
                src = Path(v)
                if not src.is_file():
                    continue
                name = f"{plat}_{f}{src.suffix.lower()}"
                shutil.copy2(src, d / name)
                v = name
            diff[f] = v
        if diff:
            out["platforms"][plat] = diff
    (d / "fasce.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- forma d'onda con i punti di loop
class WaveView(QWidget):
    """Forma d'onda con i punti di loop, zoomabile fino al singolo campione.

    Rotella: zoom attorno al cursore · Maiusc+rotella o rotella orizzontale: scorre · trascina con il tasto
    centrale/destro (o con il sinistro lontano dalle linee): scorre · doppio clic: zoom ×4 lì · + / − zoom ·
    ← → scorre · 0 tutto · 1 / 2 vai a inizio / fine loop. La barra in basso mostra la parte visibile."""
    changed = Signal(int, int)          # nuovi punti di loop (fotogrammi)
    tail_changed = Signal(int)          # nuova fine della coda sovrapposta
    view_changed = Signal()
    MINI = 22                           # altezza della panoramica in basso
    RULER = 18                          # righello in alto
    MIN_SPAN = 32                       # fotogrammi visibili al massimo zoom

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.a = np.zeros(0, np.int32)
        self.rate = 44100
        self.frames = 0
        self.ls = self.le = 0
        self.play = -1
        self.v0, self.v1 = 0.0, 1.0      # finestra visibile (fotogrammi)
        self._drag = None
        self._pan = None
        self._hover = -1
        self._mini_peaks = None
        self.bpm, self.bpb, self.grid_off = 0.0, 4, 0      # griglia del tempo (vedi set_tempo)
        self.snap_mode = "bar"
        self.tail = 0                                     # fine della coda sovrapposta (0 = senza)
        self.autogain = True                              # ingrandisce in verticale le parti piano                            # "bar", "beat" o "" (trascinando; Maiusc: libero)

    # ---- dati e vista
    def set_audio(self, samples, rate: int, ls: int, le: int):
        self.a = np.asarray(samples, dtype=np.int32)
        self.rate, self.frames = rate, len(self.a)
        self.ls, self.le = ls, le or self.frames
        self.v0, self.v1 = 0.0, float(max(1, self.frames))
        self._mini_peaks = None
        self.update()
        self.view_changed.emit()

    def set_loop(self, ls: int, le: int):
        self.ls, self.le = ls, le
        self.update()

    def set_tail(self, t: int):
        self.tail = t
        self.update()

    def set_tempo(self, bpm: float, bpb: int, offset: int):
        self.bpm, self.bpb, self.grid_off = float(bpm), int(bpb), int(offset)
        self.update()

    def snap_frame(self, f: float, mode: str | None = None) -> int:
        mode = self.snap_mode if mode is None else mode
        if not mode or self.bpm <= 0:
            return int(round(f))
        return int(max(0, min(self.frames, tempo.snap(f, self.bpm, self.rate, self.grid_off, self.bpb,
                                                     mode == "bar"))))

    def _clamp(self):
        span = max(self.MIN_SPAN, min(self.frames, self.v1 - self.v0)) if self.frames else 1
        v0 = max(0.0, min(self.frames - span, self.v0))
        self.v0, self.v1 = v0, v0 + span

    def set_view(self, v0: float, v1: float):
        self.v0, self.v1 = float(v0), float(v1)
        self._clamp()
        self.update()
        self.view_changed.emit()

    def zoom(self, factor: float, at_frame: float | None = None):
        if not self.frames:
            return
        c = (self.v0 + self.v1) / 2 if at_frame is None else at_frame
        span = max(self.MIN_SPAN, min(self.frames, (self.v1 - self.v0) / factor))
        t = (c - self.v0) / max(1e-9, self.v1 - self.v0)
        self.set_view(c - span * t, c - span * t + span)

    def fit(self):
        self.set_view(0, self.frames)

    def center_on(self, f: int, span: float | None = None):
        span = span or min(self.v1 - self.v0, max(self.MIN_SPAN, self.rate * 0.05))
        self.set_view(f - span / 2, f + span / 2)

    def zoom_factor(self) -> float:
        return self.frames / max(1.0, self.v1 - self.v0)

    # ---- coordinate
    def _wave_rect(self) -> QRectF:
        return QRectF(10, self.RULER, max(1, self.width() - 20), max(1, self.height() - self.RULER - self.MINI - 6))

    def _x(self, f: float) -> float:
        r = self._wave_rect()
        return r.x() + r.width() * (f - self.v0) / max(1e-9, self.v1 - self.v0)

    def _f(self, x: float) -> int:
        r = self._wave_rect()
        f = self.v0 + (x - r.x()) / r.width() * (self.v1 - self.v0)
        return int(round(max(0, min(self.frames, f))))

    def _mini_rect(self) -> QRectF:
        return QRectF(10, self.height() - self.MINI - 2, max(1, self.width() - 20), self.MINI)

    # ---- disegno
    @staticmethod
    def _peaks(a: np.ndarray, f0: int, f1: int, cols: int):
        """(min, max) per colonna di a[f0:f1]."""
        seg = a[f0:f1]
        if len(seg) == 0 or cols <= 0:
            return np.zeros(0), np.zeros(0)
        edges = np.linspace(0, len(seg), cols + 1).astype(np.int64)
        edges = np.minimum(edges[:-1], len(seg) - 1)
        return np.minimum.reduceat(seg, edges), np.maximum.reduceat(seg, edges)

    def _fmt_time(self, f: float, step_s: float) -> str:
        s = f / self.rate
        if step_s >= 1:
            return f"{int(s // 60)}:{s % 60:04.1f}"
        if step_s >= 0.01:
            return f"{s:.2f} s"
        if step_s >= 0.001:
            return f"{s:.3f} s"
        return f"{int(round(f))}"

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d0f12"))
        if not self.frames:
            p.setPen(QColor("#7b8590"))
            p.drawText(self.rect(), Qt.AlignCenter, "Nessun file")
            return
        r = self._wave_rect()
        f0, f1 = int(np.floor(self.v0)), min(self.frames, int(np.ceil(self.v1)) + 1)
        vis = self.a[f0:f1]
        peak = int(np.abs(vis).max()) if len(vis) else 0
        gain = min(64.0, 32768 / max(1, peak) * 0.95) if self.autogain else 1.0
        gain = max(1.0, gain)
        mid, amp = r.center().y(), r.height() / 2 * 0.92 * gain
        p.save()
        p.setClipRect(r)
        x_ls, x_le = self._x(self.ls), self._x(self.le)
        p.fillRect(QRectF(r.x(), r.y(), x_ls - r.x(), r.height()), QColor(255, 255, 255, 14))     # intro
        p.fillRect(QRectF(x_ls, r.y(), x_le - x_ls, r.height()), QColor(108, 199, 42, 34))         # loop
        if self.tail > self.le:                                                                 # coda
            x_te = self._x(self.tail)
            p.fillRect(QRectF(x_le, r.y(), x_te - x_le, r.height()), QColor(176, 120, 255, 30))
            p.fillRect(QRectF(x_le, r.y(), x_te - x_le, r.height()), QBrush(QColor(176, 120, 255, 40), Qt.BDiagPattern))
        p.setPen(QColor(255, 255, 255, 30))
        p.drawLine(QPointF(r.x(), mid), QPointF(r.right(), mid))
        if self.bpm > 0:                                   # griglia: battute (numerate) e movimenti
            beat = 60.0 / self.bpm * self.rate
            bar = beat * self.bpb
            px_beat = beat / max(1e-9, self.v1 - self.v0) * r.width()
            if px_beat >= 5:
                p.setPen(QColor(255, 255, 255, 22))
                k0 = int(np.floor((self.v0 - self.grid_off) / beat))
                k1 = int(np.ceil((self.v1 - self.grid_off) / beat))
                for k in range(k0, k1 + 1):
                    if k % self.bpb:
                        x = self._x(self.grid_off + k * beat)
                        p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
            px_bar = px_beat * self.bpb
            every = 1 if px_bar >= 26 else int(2 ** np.ceil(np.log2(26 / max(0.1, px_bar))))
            j0 = int(np.floor((self.v0 - self.grid_off) / bar))
            j1 = int(np.ceil((self.v1 - self.grid_off) / bar))
            for j in range(j0, j1 + 1):
                if j % every:
                    continue
                x = self._x(self.grid_off + j * bar)
                p.setPen(QColor(120, 170, 255, 70))
                p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
                p.setPen(QColor(150, 190, 255, 160))
                p.drawText(QPointF(x + 3, r.bottom() - 4), str(j + 1))
        cols = int(r.width())
        per_px = (self.v1 - self.v0) / max(1, cols)
        if per_px > 1.5:                                   # tante campioni per pixel: picchi
            lo, hi = self._peaks(self.a, f0, f1, cols)
            p.setPen(QColor("#9fb1c4"))
            for i in range(len(lo)):
                x = r.x() + i + 0.5
                p.drawLine(QPointF(x, mid - hi[i] / 32768 * amp), QPointF(x, mid - lo[i] / 32768 * amp - 0.5))
        else:                                              # zoom forte: la linea dei campioni (e i punti)
            path = QPainterPath()
            pts = [QPointF(self._x(f), mid - self.a[f] / 32768 * amp) for f in range(f0, f1)]
            if pts:
                path.moveTo(pts[0])
                for q in pts[1:]:
                    path.lineTo(q)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(QColor("#9fb1c4"), 1.4))
            p.drawPath(path)
            if 1 / max(1e-9, per_px) >= 6:
                p.setBrush(QColor("#d6e2ee"))
                p.setPen(Qt.NoPen)
                for q in pts:
                    p.drawEllipse(q, 2.2, 2.2)
            p.setRenderHint(QPainter.Antialiasing, False)
        marks = [(x_ls, f"INIZIO LOOP · {self.ls}", QColor(ACCENT)),
                 (x_le, f"FINE LOOP · {self.le}", QColor("#f2c14e"))]
        if self.tail > self.le:
            marks.append((self._x(self.tail), f"FINE CODA · {self.tail}", QColor("#b078ff")))
        for x, label, col in marks:
            p.setPen(QPen(col, 2))
            p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label)
            left = label.startswith("INIZIO")
            p.drawText(QPointF(x + 4 if left else x - tw - 4, r.y() + (30 if label.startswith("FINE CODA") else 14)),
                       label)
        if self.play >= 0:
            p.setPen(QPen(QColor("#ff6b6b"), 1.5))
            x = self._x(self.play)
            p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
        if self._hover >= 0 and self._drag is None and self._pan is None:
            p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
            x = self._x(self._hover)
            p.drawLine(QPointF(x, r.y()), QPointF(x, r.bottom()))
        p.restore()
        # righello
        span_s = (self.v1 - self.v0) / self.rate
        target = span_s / max(1, r.width() / 90)
        steps = [n * 10 ** k for k in range(-5, 4) for n in (1, 2, 5)]
        step_s = next((s for s in steps if s >= target), steps[-1])
        step_f = step_s * self.rate
        zf = self.zoom_factor()
        info = f"zoom ×{zf:.0f}" if zf >= 10 else f"zoom ×{zf:.1f}"
        if gain > 1.05:
            info += f" · ampiezza ×{gain:.1f}"
        if self._hover >= 0:
            info = f"{self._hover} · {self._hover / self.rate:.5f} s   " + info
        info_w = p.fontMetrics().horizontalAdvance(info) + 24
        p.setPen(QColor("#7b8590"))
        t = np.ceil(self.v0 / step_f) * step_f
        while t <= self.v1:
            x = self._x(t)
            if x > self.width() - info_w - 60:
                break
            p.drawLine(QPointF(x, self.RULER - 5), QPointF(x, self.RULER))
            p.drawText(QPointF(x + 3, self.RULER - 5), self._fmt_time(t, step_s))
            t += step_f
        p.setPen(QColor("#aab4bf"))
        p.drawText(QRectF(0, 0, self.width() - 12, self.RULER - 4), Qt.AlignRight | Qt.AlignVCenter, info)
        # panoramica
        m = self._mini_rect()
        p.fillRect(m, QColor("#15191e"))
        if self._mini_peaks is None or len(self._mini_peaks[0]) != int(m.width()):
            self._mini_peaks = self._peaks(self.a, 0, self.frames, int(m.width()))
        lo, hi = self._mini_peaks
        mm, ma = m.center().y(), m.height() / 2 * 0.9
        p.setPen(QColor("#4c5866"))
        for i in range(len(lo)):
            x = m.x() + i + 0.5
            p.drawLine(QPointF(x, mm - hi[i] / 32768 * ma), QPointF(x, mm - lo[i] / 32768 * ma))
        for f, col in ((self.ls, QColor(ACCENT)), (self.le, QColor("#f2c14e"))):
            x = m.x() + m.width() * f / self.frames
            p.setPen(col)
            p.drawLine(QPointF(x, m.y()), QPointF(x, m.bottom()))
        vx0 = m.x() + m.width() * self.v0 / self.frames
        vx1 = m.x() + m.width() * self.v1 / self.frames
        vr = QRectF(vx0, m.y(), max(3.0, vx1 - vx0), m.height())
        p.fillRect(vr, QColor(255, 255, 255, 34))
        p.setPen(QPen(QColor(255, 255, 255, 150), 1))
        p.drawRect(vr)

    # ---- mouse e tastiera
    def _near_marker(self, x: float):
        d = {"ls": abs(x - self._x(self.ls)), "le": abs(x - self._x(self.le))}
        if self.tail > self.le:
            d["te"] = abs(x - self._x(self.tail))
        k = min(d, key=d.get)
        return k if d[k] <= 8 else None

    def mousePressEvent(self, e):
        if not self.frames:
            return
        pos = e.position()
        if self._mini_rect().adjusted(0, -3, 0, 3).contains(pos):
            self._pan = ("mini", pos.x())
            self._mini_jump(pos.x())
            return
        if e.button() == Qt.LeftButton:
            mk = self._near_marker(pos.x())
            if mk is not None:
                self._drag = mk
                self.mouseMoveEvent(e)
                return
        self._pan = ("wave", pos.x(), self.v0, self.v1)
        self.setCursor(Qt.ClosedHandCursor)

    def _mini_jump(self, x: float):
        m = self._mini_rect()
        c = (x - m.x()) / m.width() * self.frames
        span = self.v1 - self.v0
        self.set_view(c - span / 2, c + span / 2)

    def mouseMoveEvent(self, e):
        x = e.position().x()
        if self._pan is not None:
            if self._pan[0] == "mini":
                self._mini_jump(x)
            else:
                _, x0, v0, v1 = self._pan
                df = (x - x0) / self._wave_rect().width() * (v1 - v0)
                self.set_view(v0 - df, v1 - df)
            return
        if self._drag is None:
            self._hover = self._f(x) if self._wave_rect().contains(e.position()) else -1
            self.setCursor(Qt.SizeHorCursor if self._near_marker(x) else Qt.ArrowCursor)
            self.update()
            return
        f = self._f(x)
        if not (e.modifiers() & Qt.ShiftModifier):        # Maiusc: libero, senza griglia
            f = self.snap_frame(f)
        if self._drag == "te":
            self.tail = max(self.le + 1, min(self.frames, f))
            self.update()
            self.tail_changed.emit(self.tail)
            return
        if self._drag == "ls":
            self.ls = max(0, min(self.le - 1, f))
        else:
            self.le = max(self.ls + 1, min(self.frames, f))
            if self.tail and self.tail <= self.le:
                self.tail = self.frames
                self.tail_changed.emit(self.tail)
        self.update()
        self.changed.emit(self.ls, self.le)

    def mouseReleaseEvent(self, e):
        self._drag = None
        self._pan = None
        self.setCursor(Qt.ArrowCursor)

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.frames and self._wave_rect().contains(e.position()):
            self.zoom(4, self.v0 + (e.position().x() - self._wave_rect().x()) / self._wave_rect().width()
                      * (self.v1 - self.v0))

    def wheelEvent(self, e):
        if not self.frames:
            return
        d = e.angleDelta()
        span = self.v1 - self.v0
        if d.x() and not d.y():                                       # touchpad / rotella orizzontale
            df = -d.x() / 120 * span * 0.1
            self.set_view(self.v0 + df, self.v1 + df)
        elif e.modifiers() & Qt.ShiftModifier:
            dy = d.y() or d.x()
            df = -dy / 120 * span * 0.1
            self.set_view(self.v0 + df, self.v1 + df)
        else:
            r = self._wave_rect()
            at = self.v0 + (e.position().x() - r.x()) / r.width() * span
            self.zoom(1.25 ** (d.y() / 120), at)
        e.accept()

    def keyPressEvent(self, e):
        k = e.key()
        span = self.v1 - self.v0
        if k in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom(2)
        elif k in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom(0.5)
        elif k == Qt.Key_0:
            self.fit()
        elif k == Qt.Key_1:
            self.center_on(self.ls)
        elif k == Qt.Key_2:
            self.center_on(self.le)
        elif k in (Qt.Key_Left, Qt.Key_Right):
            df = span * 0.1 * (-1 if k == Qt.Key_Left else 1)
            self.set_view(self.v0 + df, self.v1 + df)
        else:
            super().keyPressEvent(e)


class SeamView(QWidget):
    """Il giunto del loop visto da vicino: gli ultimi campioni prima di FINE LOOP seguiti dai primi da INIZIO LOOP,
    come li sente chi ascolta. Rotella: quanti campioni mostrare."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(120)
        self.a = np.zeros(0, np.int32)
        self.ls = self.le = 0
        self.half = 400
        self.tail = 0                       # coda sovrapposta: dopo il giunto si sente inizio + coda

    def set_audio(self, a, ls, le):
        self.a = np.asarray(a, dtype=np.int32)
        self.ls, self.le = ls, le
        self.update()

    def wheelEvent(self, e):
        self.half = int(max(8, min(48000, self.half / 1.25 ** (e.angleDelta().y() / 120))))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0d0f12"))
        n = len(self.a)
        if not n or self.le <= self.ls:
            return
        h = self.half
        pre = self.a[max(0, self.le - h):self.le]
        post = self.a[self.ls:min(n, self.ls + h)]
        if self.tail > self.le:
            k = min(len(post), self.tail - self.le)
            post = post.copy()
            post[:k] += self.a[self.le:self.le + k]
            post = np.clip(post, -32768, 32767)
        seg = np.concatenate([pre, post])
        r = QRectF(10, 16, self.width() - 20, self.height() - 22)
        peak = int(np.abs(seg).max()) if len(seg) else 0
        gain = max(1.0, min(64.0, 32768 / max(1, peak) * 0.95))
        mid, amp = r.center().y(), r.height() / 2 * 0.92 * gain
        cx = r.x() + r.width() * len(pre) / max(1, len(seg))
        p.fillRect(QRectF(r.x(), r.y(), cx - r.x(), r.height()), QColor(242, 193, 78, 22))
        p.fillRect(QRectF(cx, r.y(), r.right() - cx, r.height()), QColor(108, 199, 42, 26))
        p.setPen(QColor(255, 255, 255, 30))
        p.drawLine(QPointF(r.x(), mid), QPointF(r.right(), mid))
        cols = int(r.width())
        p.setPen(QPen(QColor("#9fb1c4"), 1.3))
        if len(seg) > cols * 1.5:
            lo, hi = WaveView._peaks(seg, 0, len(seg), cols)
            for i in range(len(lo)):
                x = r.x() + i + 0.5
                p.drawLine(QPointF(x, mid - hi[i] / 32768 * amp), QPointF(x, mid - lo[i] / 32768 * amp - 0.5))
        else:
            p.setRenderHint(QPainter.Antialiasing)
            path = QPainterPath()
            for i, v in enumerate(seg):
                q = QPointF(r.x() + r.width() * (i + 0.5) / len(seg), mid - v / 32768 * amp)
                path.moveTo(q) if i == 0 else path.lineTo(q)
            p.drawPath(path)
        p.setPen(QPen(QColor("#ff6b6b"), 1.5, Qt.DashLine))
        p.drawLine(QPointF(cx, r.y()), QPointF(cx, r.bottom()))
        p.setPen(QColor("#8d97a3"))
        p.drawText(QPointF(r.x(), 12), f"… fine loop ({len(pre)} campioni)")
        txt = (f"inizio loop{' + coda' if self.tail > self.le else ''} ({len(post)} campioni) …   "
               "rotella: più o meno campioni")
        p.drawText(QPointF(r.right() - p.fontMetrics().horizontalAdvance(txt), 12), txt)
        p.setPen(QColor("#ff6b6b"))
        p.drawText(QPointF(cx + 4, r.bottom() - 4), "giunto")


class VariantsDialog(QDialog):
    """Le varianti di un suono: ascoltarle, aggiungerne (file tuoi o copie con il tono spostato), toglierle."""

    def __init__(self, win, name: str):
        super().__init__(win)
        self.win, self.n, self.proj = win, name, win.proj
        self.setWindowTitle(f"Varianti di «{name}»")
        self.resize(640, 420)
        v = QVBoxLayout(self)
        v.addWidget(QLabel(f"Qube suona a caso uno di questi file a ogni «{name}», mai lo stesso due volte di "
                           "fila. Il primo è il suono principale (lo cambi con «Sostituisci…»)."))
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda it: self._play_sel())
        v.addWidget(self.list, 1)
        b = QHBoxLayout()
        for text, slot in (("▶ Ascolta", self._play_sel), ("▶ A caso", lambda: win._play_sound(name)),
                           ("Aggiungi file…", self._add_files), ("Togli", self._remove)):
            bt = QPushButton(text)
            bt.clicked.connect(slot)
            b.addWidget(bt)
        b.addStretch(1)
        v.addLayout(b)
        g = QHBoxLayout()
        g.addWidget(QLabel("Crea"))
        self.count = QSpinBox()
        self.count.setRange(1, 8)
        self.count.setValue(2)
        g.addWidget(self.count)
        g.addWidget(QLabel("varianti dal principale con il tono spostato fino a ±"))
        self.cents = QSpinBox()
        self.cents.setRange(10, 400)
        self.cents.setValue(80)
        self.cents.setSuffix(" cent")
        g.addWidget(self.cents)
        mk = QPushButton("Crea")
        mk.clicked.connect(self._make_pitch)
        g.addWidget(mk)
        g.addStretch(1)
        v.addLayout(g)
        close = QPushButton("Fatto")
        close.clicked.connect(self.accept)
        v.addWidget(close, 0, Qt.AlignRight)
        self._fill()

    def _files(self) -> list[Path]:
        return self.proj.all_variants(self.n)

    def _fill(self):
        self.list.clear()
        for i, p in enumerate(self._files()):
            label = "principale" if i == 0 else f"variante {i + 1}"
            try:
                rate, ch, frames = audiofile.info(p)
                extra = f"{frames / rate:.3f} s"
            except (OSError, ValueError):
                extra = "non si legge"
            self.list.addItem(f"{label} · {p.name} · {extra}")
        self.list.setCurrentRow(max(0, self.list.count() - 1))

    def _play_sel(self):
        files = self._files()
        r = self.list.currentRow()
        if 0 <= r < len(files):
            self.win._play_sound(self.n, files[r])

    def _set(self, extra: list[Path]):
        self.proj.variants[self.n] = extra
        self._fill()

    def _add_files(self):
        fs, _ = QFileDialog.getOpenFileNames(self, f"Varianti per «{self.n}»", "", audiofile.FILTER)
        good, bad = [], []
        for f in fs:
            (bad if wav_ok(Path(f)) else good).append(Path(f))
        if bad:
            QMessageBox.warning(self, TITLE, "Non si leggono:\n" + "\n".join(str(p) for p in bad))
        if good:
            self._set(self.proj.variant_files(self.n) + good)

    def _remove(self):
        r = self.list.currentRow()
        extra = self.proj.variant_files(self.n)
        if r >= 1 and r - 1 < len(extra):
            del extra[r - 1]
            self._set(extra)

    def _make_pitch(self):
        """Copie del suono principale ricampionate: ±cent distribuiti in modo uniforme (es. 2 → −80 e +80)."""
        main, _ = self.proj.sound_file(self.n)
        if main is None:
            return
        x, rate = audiofile.read(main)
        k = self.count.value()
        c = self.cents.value()
        steps = [c * (2 * i / (k - 1) - 1) for i in range(k)] if k > 1 else [c]
        steps = [s for s in steps if abs(s) > 1e-6] or [c]
        extra = self.proj.variant_files(self.n)
        for s in steps:
            ratio = 2 ** (s / 1200)                       # >1: più acuto e più corto
            n_out = max(1, int(round(len(x) / ratio)))
            t = np.arange(n_out) * ratio
            y = np.stack([np.interp(t, np.arange(len(x)), x[:, ch]) for ch in range(x.shape[1])], axis=1)
            out = self.win.work / f"{self.n}_tono{'+' if s > 0 else ''}{int(round(s))}_{len(extra) + 2}.mp3"
            audiofile.write_mp3(out, y.astype(np.float32), rate, audiofile.MP3_KBPS_SOUND)
            extra.append(out)
        self._set(extra)


# --------------------------------------------------------------------------- finestra
# ---- Fasce dei giochi -------------------------------------------------------------------------------------
IMAGE_FILTER = "Immagini (*.png *.jpg *.jpeg *.webp)"
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
FAKE_GAMES = (("Starfall Odyssey", "#2b2f77", "#f08a4b", "space"),
              ("Ember Hollow", "#3b1d14", "#f2b33d", "forest"),
              ("Neon Drift", "#140b2e", "#ff3fa4", "city"))
PRESETS = (("Steam", "#1b2838", "#2a475e", "#c7d5e0"), ("Notte", "#101820", "#2c3e50", "#ffffff"),
           ("Viola Qube", "#2a2f7a", "#6d7cff", "#ffffff"), ("Rosso", "#7a0c12", "#d7263d", "#ffffff"),
           ("Oro", "#3b2a08", "#c9971c", "#fff4d6"), ("Verde", "#2f7d1d", "#6dbb2c", "#ffffff"),
           ("Ghiaccio", "#dfe8ef", "#ffffff", "#1d2a36"), ("Carbone", "#111111", "#3a3a3a", "#e6e6e6"))


def fake_cover(name: str, c1: str, c2: str, kind: str, w: int, h: int) -> QPixmap:
    """Immagine di un gioco inventato (cielo, sagome, titolo): per vedere la fascia su qualcosa di realistico."""
    import math
    import random
    from PySide6.QtGui import QLinearGradient, QRadialGradient
    pm = QPixmap(w, h)
    p = QPainter(pm)
    p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2).darker(160))
    p.fillRect(0, 0, w, h, g)
    rnd = random.Random(name)
    glow = QRadialGradient(w * 0.7, h * 0.35, max(w, h) * 0.5)
    gc = QColor(c2)
    gc.setAlpha(170)
    glow.setColorAt(0, gc)
    gc2 = QColor(c2)
    gc2.setAlpha(0)
    glow.setColorAt(1, gc2)
    p.fillRect(0, 0, w, h, glow)
    p.setPen(Qt.NoPen)
    if kind == "space":
        for _ in range(int(w * h / 900)):
            p.setBrush(QColor(255, 255, 255, rnd.randint(80, 255)))
            r = rnd.random() * 1.6 + 0.4
            p.drawEllipse(QPointF(rnd.random() * w, rnd.random() * h * 0.8), r, r)
        p.setBrush(QColor(c2))
        p.drawEllipse(QPointF(w * 0.72, h * 0.38), h * 0.18, h * 0.18)
    path = QPainterPath()                               # colline / montagne / palazzi in primo piano
    path.moveTo(0, h)
    if kind == "city":
        x = 0.0
        while x < w:
            bw = rnd.uniform(0.05, 0.12) * w
            bh = rnd.uniform(0.25, 0.6) * h
            path.lineTo(x, h - bh)
            path.lineTo(x + bw, h - bh)
            x += bw
        path.lineTo(w, h)
    else:
        for i in range(0, 41):
            x = w * i / 40
            y = h * (0.72 - 0.12 * math.sin(i * 0.5 + rnd.random()) - (0.12 if kind == "forest" and i % 3 == 0 else 0))
            path.lineTo(x, y)
        path.lineTo(w, h)
    path.closeSubpath()
    p.setBrush(QColor(0, 0, 0, 170))
    p.drawPath(path)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(max(9, int(min(w * 0.11, h * 0.16))))
    p.setFont(f)
    p.setPen(QColor(255, 255, 255, 235))
    p.drawText(QRectF(0, h * 0.45, w, h * 0.3), Qt.AlignCenter | Qt.TextWordWrap, name.upper())
    p.end()
    return pm


KIND_NAMES = {"wide": "grandi", "small": "piccole", "tall": "verticali"}


class BadgePreview(QWidget):
    """Tre tessere di giochi inventati, di misure diverse, con la fascia scelta: si vede subito se il testo ci
    sta. Trascina un'immagine su una tessera per provare la fascia sopra un'immagine tua."""

    SIZES = ((330, 186), (170, 96), (110, 156))

    def __init__(self, tab):
        super().__init__()
        self.tab = tab
        self.custom: dict[int, QPixmap] = {}
        self.setMinimumSize(680, 250)

    def tile_rects(self) -> list:
        import badges
        from library import Game
        on = badges.style_for(Game(name="x", platform=self.tab.current())) is not None
        out, x = [], 16.0
        for w, h in self.SIZES:
            if on and w > h:                         # come in Qube: con la fascia la tessera si stringe
                w = (h - badges.height(QRectF(0, 0, w, h))) * w / h
            out.append(QRectF(x, 18, w, h))
            x += w + 22
        return out

    def tile_at(self, pos) -> int:
        return next((i for i, r in enumerate(self.tile_rects()) if r.contains(QPointF(pos))), -1)

    def mousePressEvent(self, e):
        i = self.tile_at(e.position().toPoint())
        self._press = None
        if i < 0:
            return
        if e.button() == Qt.RightButton:             # tasto destro: torna all'immagine comune
            self.tab.clear_tile(i)
        else:
            self._press = (i, e.position(), False)     # clic = modifica; trascinata su un'altra tessera = copia

    def mouseMoveEvent(self, e):
        if getattr(self, "_press", None):
            i, start, dragging = self._press
            if dragging or (e.position() - start).manhattanLength() > 8:
                self._press = (i, start, True)
                self._ghost = e.position()
                self.setCursor(Qt.DragCopyCursor)
                self.update()

    def mouseReleaseEvent(self, e):
        press, self._press, self._ghost = getattr(self, "_press", None), None, None
        self.unsetCursor()
        self.update()
        if not press:
            return
        i, _start, dragging = press
        if not dragging:
            self.tab.edit_tile(i)
            return
        j = self.tile_at(e.position().toPoint())
        if j >= 0 and j != i:
            self.tab.copy_tile(i, j)

    def paintEvent(self, e):
        import badges
        from library import Game
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#15181c"))
        for i, r in enumerate(self.tile_rects()):
            name, c1, c2, kind = FAKE_GAMES[i]
            pm = self.custom.get(i)
            if pm is None:
                pm = fake_cover(name, c1, c2, kind, int(r.width()), int(r.height()))
            g = Game(name=name, platform=self.tab.current())
            cr = r.adjusted(0, badges.height(r) if badges.style_for(g) else 0, 0, 0)   # copertina sotto la fascia
            sc = max(cr.width() / pm.width(), cr.height() / pm.height())
            sw, sh = cr.width() / sc, cr.height() / sc
            p.drawPixmap(cr, pm, QRectF((pm.width() - sw) / 2, (pm.height() - sh) / 2, sw, sh))
            badges.paint(p, r, g)
            p.setPen(QColor("#e8ecef"))
            f = QFont()
            f.setPixelSize(12)
            p.setFont(f)
            p.drawText(r.adjusted(8, 0, -8, -6), Qt.AlignBottom | Qt.AlignLeft,
                       p.fontMetrics().elidedText(name, Qt.ElideRight, int(r.width() - 16)))
        p.setPen(QColor("#6b7580"))
        p.drawText(QRectF(16, self.height() - 40, self.width() - 32, 38), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextWordWrap,
                   "Clic su una tessera: fascia solo per quel formato · trascina una tessera su un'altra: ne copia la fascia · destro: torna a quella comune · immagine trascinata fuori dalle tessere: per tutte · Ctrl+rilascio su una tessera: copertina di prova")
        if getattr(self, "_ghost", None) is not None and getattr(self, "_press", None):
            src = self.tile_rects()[self._press[0]]
            bh = badges.height(src)
            g = QRectF(self._ghost.x() - src.width() / 2, self._ghost.y() - bh / 2, src.width(), bh)
            p.setOpacity(0.75)                       # la fascia che si sta copiando segue il mouse
            p.save()
            p.translate(g.x() - src.x(), g.y() - src.y())
            badges.paint(p, src, Game(name="", platform=self.tab.current()))
            p.restore()
            p.setOpacity(1)
            j = self.tile_at(self._ghost.toPoint())
            if j >= 0 and j != self._press[0]:
                p.setPen(QPen(QColor(ACCENT), 2, Qt.DashLine))
                p.setBrush(Qt.NoBrush)
                p.drawRect(self.tile_rects()[j].adjusted(-3, -3, 3, 3))
        p.end()


def _adjust(img, b: float, c: float, s: float, key=None):
    """Luminosità/contrasto/saturazione (-1..1) e colore reso trasparente, con numpy (veloce anche su foto grandi)."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGBA8888)
    if not (b or c or s or key):
        return img
    w, h = img.width(), img.height()
    a = np.frombuffer(img.constBits(), np.uint8, img.bytesPerLine() * h).reshape(h, img.bytesPerLine())[:, :w * 4]
    a = a.reshape(h, w, 4).copy()
    rgb = a[..., :3].astype(np.float32)
    if key is not None:
        d = np.abs(rgb - np.array(key[:3], np.float32)).sum(axis=2)
        a[..., 3][d < 40] = 0
    if b or c or s:
        rgb = (rgb - 128) * (1 + c) + 128 + b * 128
        if s:
            g = (rgb * np.array([0.299, 0.587, 0.114], np.float32)).sum(axis=2, keepdims=True)
            rgb = g + (rgb - g) * (1 + s)
        a[..., :3] = np.clip(rgb, 0, 255).astype(np.uint8)
    out = QImage(a.data, w, h, w * 4, QImage.Format_RGBA8888)
    return out.copy()


class Layer:
    """Un'immagine sulla fascia: posizione e altezza in unità della cornice (altezza della cornice = 1)."""

    def __init__(self, img, ratio: float):
        from PySide6.QtGui import QImage
        self.src = img.convertToFormat(QImage.Format_RGBA8888)
        self.adj = [0.0, 0.0, 0.0]                     # luminosità, contrasto, saturazione
        self.key = None                                # colore reso trasparente
        a = self.src.width() / max(1, self.src.height())
        self.h = max(1.0, ratio / a)                   # all'inizio copre la cornice
        self.x, self.y = (ratio - self.h * a) / 2, (1 - self.h) / 2
        self.view = None
        self.refresh()

    @property
    def w(self) -> float:
        return self.h * self.src.width() / max(1, self.src.height())

    def refresh(self):
        img = self.src
        if max(img.width(), img.height()) > 1600:      # copia leggera per lo schermo
            img = img.scaled(1600, 1600, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.view = _adjust(img, *self.adj, key=self.key)

    def full(self):
        return _adjust(self.src, *self.adj, key=self.key)


class CropCanvas(QWidget):
    """La cornice della fascia ferma al centro, le immagini (livelli) libere sopra: si trascinano anche oltre i
    bordi, la rotella le ingrandisce, «Ritaglia» taglia un pezzo del livello scelto. Fuori cornice è scurito."""
    moved = Signal()

    def __init__(self, aspect: float):
        super().__init__()
        self.aspect = aspect
        self.layers: list[Layer] = []
        self.sel = -1
        self.cut_mode = False
        self._drag = None
        self._cut = None
        self.setMinimumSize(560, 300)
        self.setCursor(Qt.OpenHandCursor)

    @property
    def img(self):
        return self.layers[self.sel].view if self.layer() else None

    def layer(self):
        return self.layers[self.sel] if 0 <= self.sel < len(self.layers) else None

    def ratio(self) -> float:
        if self.aspect:
            return self.aspect
        return self.layers[0].w if self.layers else 1.0

    def add(self, img):
        self.layers.append(Layer(img, self.ratio()))
        self.sel = len(self.layers) - 1
        self.update()
        self.moved.emit()

    def frame(self) -> QRectF:
        W, H = self.width() - 80, self.height() - 80     # margine attorno: si vede cosa sborda
        fw = min(W, H * self.ratio())
        fh = fw / self.ratio()
        return QRectF((self.width() - fw) / 2, (self.height() - fh) / 2, fw, fh)

    def rect_of(self, L: Layer) -> QRectF:
        f = self.frame()
        u = f.height()
        return QRectF(f.x() + L.x * u, f.y() + L.y * u, L.w * u, L.h * u)

    def hit(self, pos) -> int:
        for i in range(len(self.layers) - 1, -1, -1):
            if self.rect_of(self.layers[i]).contains(pos):
                return i
        return -1

    @property
    def zoom(self) -> float:
        L = self.layer()
        return L.h if L else 1.0

    def set_zoom(self, z: float, anchor: QPointF | None = None):
        L = self.layer()
        if L is None:
            return
        z = min(40.0, max(0.05, z))
        f = self.frame()
        r = self.rect_of(L)
        a = anchor if anchor is not None else r.center()
        ax, ay = (a.x() - f.x()) / f.height(), (a.y() - f.y()) / f.height()   # punto fermo sotto il mouse
        k = z / L.h
        L.x, L.y = ax + (L.x - ax) * k, ay + (L.y - ay) * k
        L.h = z
        self.update()
        self.moved.emit()

    def center_layer(self):
        L = self.layer()
        if L:
            a = L.w / L.h
            L.h = max(1.0, self.ratio() / a)
            L.x, L.y = (self.ratio() - L.w) / 2, (1 - L.h) / 2
            self.update()
            self.moved.emit()

    def render(self, height: int, full: bool = True):
        """Quello che sta nella cornice, alto `height` px, sfondo trasparente."""
        from PySide6.QtGui import QImage
        out = QImage(max(1, round(height * self.ratio())), height, QImage.Format_RGBA8888)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        for L in self.layers:
            p.drawImage(QRectF(L.x * height, L.y * height, L.w * height, L.h * height), L.full() if full else L.view)
        p.end()
        return out

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#101215"))
        f = self.frame()
        p.save()
        p.setClipRect(f)
        s = 12
        for y in range(int(f.top()), int(f.bottom()) + s, s):
            for x in range(int(f.left()), int(f.right()) + s, s):
                p.fillRect(x, y, s, s, QColor("#2a2e33" if (x // s + y // s) % 2 else "#1f2226"))
        p.restore()
        for L in self.layers:
            p.drawImage(self.rect_of(L), L.view)
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        inner = QPainterPath()
        inner.addRoundedRect(f, 4, 4)
        p.fillPath(shade.subtracted(inner), QColor(10, 12, 15, 150))
        p.setPen(QPen(QColor(255, 255, 255, 45), 1))
        for i in (1, 2):
            p.drawLine(QPointF(f.left() + f.width() * i / 3, f.top()), QPointF(f.left() + f.width() * i / 3, f.bottom()))
            p.drawLine(QPointF(f.left(), f.top() + f.height() * i / 3), QPointF(f.right(), f.top() + f.height() * i / 3))
        p.setPen(QPen(QColor(ACCENT), 2))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(f, 4, 4)
        L = self.layer()
        if L is not None and (len(self.layers) > 1 or self.cut_mode):
            if True:
                p.setPen(QPen(QColor(255, 255, 255, 190), 1, Qt.DashLine))
                p.drawRect(self.rect_of(L))
        if self._cut is not None:
            r = QRectF(*self._cut).normalized()
            p.setPen(QPen(QColor("#ffd24a"), 2, Qt.DashLine))
            p.setBrush(QColor(255, 210, 74, 40))
            p.drawRect(r)
        p.end()

    def mousePressEvent(self, e):
        pos = e.position()
        if self.cut_mode:
            self._cut = [pos.x(), pos.y(), 0.0, 0.0]
            return
        i = self.hit(pos)
        if i >= 0:
            self.sel = i
            self.moved.emit()
        L = self.layer()
        if L is not None:
            self._drag = (pos, L.x, L.y)
            self.setCursor(Qt.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._cut is not None:
            self._cut[2], self._cut[3] = pos.x() - self._cut[0], pos.y() - self._cut[1]
            self.update()
            return
        if self._drag is not None and self.layer():
            start, x0, y0 = self._drag
            u = self.frame().height()
            L = self.layer()
            L.x, L.y = x0 + (pos.x() - start.x()) / u, y0 + (pos.y() - start.y()) / u   # libero: anche fuori
            self.update()
            self.moved.emit()

    def mouseReleaseEvent(self, e):
        if self._cut is not None:
            self._apply_cut(QRectF(*self._cut).normalized())
            self._cut = None
            self.cut_mode = False
            self.setCursor(Qt.OpenHandCursor)
            self.update()
            return
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def _apply_cut(self, r: QRectF):
        """Tiene solo il pezzo del livello dentro il rettangolo; il pezzo resta dov'era sullo schermo."""
        L = self.layer()
        if L is None or r.width() < 4 or r.height() < 4:
            return
        lr = self.rect_of(L)
        r = r.intersected(lr)
        if r.isEmpty():
            return
        sx, sy = L.src.width() / lr.width(), L.src.height() / lr.height()
        part = QRectF((r.x() - lr.x()) * sx, (r.y() - lr.y()) * sy, r.width() * sx, r.height() * sy).toRect()
        f = self.frame()
        u = f.height()
        L.src = L.src.copy(part)
        L.x, L.y, L.h = (r.x() - f.x()) / u, (r.y() - f.y()) / u, r.height() / u
        L.refresh()
        self.moved.emit()

    def wheelEvent(self, e):
        self.set_zoom(self.zoom * (1.12 if e.angleDelta().y() > 0 else 1 / 1.12), e.position())


class ImageEditor(QDialog):
    """Editor della fascia a livelli: trascina le immagini dove vuoi (anche oltre i bordi), rotella o cursore per
    ingrandire, ✂ per tagliarne un pezzo, aggiungi altre immagini (pulsante, trascinamento o Ctrl+V) e incollale
    insieme. Ruota, rifletti, colori e trasparenza valgono per l'immagine scelta. Sotto, l'anteprima dal vivo."""

    PREVIEW_W = 330

    def __init__(self, image, aspect: float = 0.0, parent=None):
        super().__init__(parent)
        from PySide6.QtGui import QImage, QKeySequence, QShortcut
        self.setWindowTitle("Immagine della fascia")
        self.setWindowFlags(self.windowFlags() | Qt.WindowMaximizeButtonHint | Qt.WindowMinimizeButtonHint)
        self.setAcceptDrops(True)
        self.resize(1040, 680)
        self._pick_key = False
        lay = QHBoxLayout(self)
        left = QVBoxLayout()
        self.canvas = CropCanvas(aspect)
        self.canvas.moved.connect(self._sync)
        self.canvas.installEventFilter(self)
        left.addWidget(self.canvas, 1)
        zr = QHBoxLayout()
        zr.addWidget(QLabel("Zoom dell'immagine scelta  −"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(5, 4000)
        self.zoom.valueChanged.connect(lambda v: self.canvas.set_zoom(v / 100))
        zr.addWidget(self.zoom, 1)
        zr.addWidget(QLabel("+"))
        left.addLayout(zr)
        self.live = QLabel()
        self.live.setFixedHeight(84)
        self.live.setAlignment(Qt.AlignCenter)
        self.live.setStyleSheet("background: #15181c; border-radius: 6px;")
        left.addWidget(self.live)
        lay.addLayout(left, 1)

        side = QVBoxLayout()
        side.addWidget(QLabel("Immagini (in alto = davanti)"))
        self.list = QListWidget()
        self.list.setMaximumHeight(110)
        self.list.currentRowChanged.connect(self._select_row)
        side.addWidget(self.list)
        g = QGridLayout()
        for i, (text, slot) in enumerate((("＋ Aggiungi…", self._add_file), ("Incolla (Ctrl+V)", self._paste),
                                          ("✂ Ritaglia", self._arm_cut), ("Elimina", self._delete),
                                          ("Porta avanti", lambda: self._order(1)), ("Porta dietro", lambda: self._order(-1)))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            g.addWidget(b, i // 2, i % 2)
        side.addLayout(g)
        self.sl = {}
        for key, label, lo, hi, val in (("bright", "Luminosità", -100, 100, 0), ("contrast", "Contrasto", -100, 100, 0),
                                        ("sat", "Saturazione", -100, 100, 0), ("height", "Altezza salvata (px)", 16, 512, 128)):
            side.addWidget(QLabel(label))
            s = QSlider(Qt.Horizontal)
            s.setRange(lo, hi)
            s.setValue(val)
            s.valueChanged.connect(self._colors if key != "height" else self._preview)
            side.addWidget(s)
            self.sl[key] = s
        g2 = QGridLayout()
        for i, (text, slot) in enumerate((("Ruota di 90°", self._rotate), ("Rifletti", self._flip),
                                          ("Rendi trasparente un colore", self._arm_key), ("Togli la trasparenza", self._clear_key),
                                          ("Adatta alla cornice", self.canvas.center_layer), ("⛶ Schermo intero (F11)", self._toggle_full))):
            b = QPushButton(text)
            b.clicked.connect(slot)
            g2.addWidget(b, i // 2, i % 2)
        side.addLayout(g2)
        hint = QLabel("Clic su un'immagine per sceglierla, trascinala dove vuoi (anche fuori dai bordi), rotella per "
                      "ingrandirla. ✂ Ritaglia: trascina un rettangolo sull'immagine e resta solo quel pezzo. Trascina "
                      "altri file nella finestra o incollali per comporre la fascia. Va nella fascia quello che sta "
                      "dentro la cornice verde.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8d97a3;")
        side.addWidget(hint)
        side.addStretch(1)
        row = QHBoxLayout()
        ok, no = QPushButton("Usa"), QPushButton("Annulla")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        no.clicked.connect(self.reject)
        row.addWidget(ok)
        row.addWidget(no)
        side.addLayout(row)
        sw = QWidget()
        sw.setLayout(side)
        sw.setFixedWidth(330)
        lay.addWidget(sw)
        QShortcut(QKeySequence.Paste, self, activated=self._paste)
        QShortcut(QKeySequence.Delete, self, activated=self._delete)
        if image is not None and not QImage(image).isNull():
            self.canvas.add(QImage(image))

    # ---- livelli
    def _refresh_list(self):
        self.list.blockSignals(True)
        self.list.clear()
        for i in range(len(self.canvas.layers) - 1, -1, -1):
            L = self.canvas.layers[i]
            it = QListWidgetItem(QIcon(QPixmap.fromImage(L.view.scaledToHeight(24, Qt.SmoothTransformation))),
                                 f"Immagine {i + 1}  ({L.src.width()}×{L.src.height()})")
            self.list.addItem(it)
        if self.canvas.sel >= 0:
            self.list.setCurrentRow(len(self.canvas.layers) - 1 - self.canvas.sel)
        self.list.blockSignals(False)

    def _select_row(self, row: int):
        if row >= 0:
            self.canvas.sel = len(self.canvas.layers) - 1 - row
            self.canvas.update()
            self._sync()

    def add_image(self, img):
        if img is not None and not img.isNull():
            self.canvas.add(img)

    def _add_file(self):
        from PySide6.QtGui import QImage
        path, _ = QFileDialog.getOpenFileName(self, "Aggiungi un'immagine", "", IMAGE_FILTER)
        if path:
            self.add_image(QImage(path))

    def _paste(self):
        md = QApplication.clipboard().mimeData()
        if md.hasImage():
            self.add_image(QApplication.clipboard().image())
        elif md.hasUrls():
            from PySide6.QtGui import QImage
            for u in md.urls():
                self.add_image(QImage(u.toLocalFile()))

    def _delete(self):
        c = self.canvas
        if c.layer():
            c.layers.pop(c.sel)
            c.sel = min(c.sel, len(c.layers) - 1)
            c.update()
            self._sync()

    def _order(self, d: int):
        c = self.canvas
        j = c.sel + d
        if c.layer() and 0 <= j < len(c.layers):
            c.layers[c.sel], c.layers[j] = c.layers[j], c.layers[c.sel]
            c.sel = j
            c.update()
            self._sync()

    def _arm_cut(self):
        if self.canvas.layer():
            self.canvas.cut_mode = True
            self.canvas.setCursor(Qt.CrossCursor)

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(IMAGE_EXT) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        from PySide6.QtGui import QImage
        for u in e.mimeData().urls():
            if u.toLocalFile().lower().endswith(IMAGE_EXT):
                self.add_image(QImage(u.toLocalFile()))
        e.acceptProposedAction()

    # ---- schermo intero
    def _toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()
        QTimer.singleShot(50, self._preview)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_F11:
            self._toggle_full()
            return
        if e.key() == Qt.Key_Escape and (self.isFullScreen() or self.canvas.cut_mode):
            if self.canvas.cut_mode:
                self.canvas.cut_mode = False
                self.canvas.setCursor(Qt.OpenHandCursor)
            else:
                self._toggle_full()
            return
        super().keyPressEvent(e)

    # ---- colori e trasformazioni dell'immagine scelta
    def _colors(self, *_a):
        L = self.canvas.layer()
        if L is None:
            return
        L.adj = [self.sl[k].value() / 100 for k in ("bright", "contrast", "sat")]
        L.refresh()
        self.canvas.update()
        self._preview()

    def _rotate(self):
        from PySide6.QtGui import QTransform
        L = self.canvas.layer()
        if L:
            cx, cy, old_w = L.x + L.w / 2, L.y + L.h / 2, L.w
            L.src = L.src.transformed(QTransform().rotate(90))
            L.h = old_w                                # i lati si scambiano, stessa grandezza a schermo
            L.x, L.y = cx - L.w / 2, cy - L.h / 2
            L.refresh()
            self.canvas.update()
            self._sync()

    def _flip(self):
        L = self.canvas.layer()
        if L:
            L.src = L.src.mirrored(True, False)
            L.refresh()
            self.canvas.update()
            self._preview()

    def _arm_key(self):
        self._pick_key = True
        self.canvas.setCursor(Qt.CrossCursor)

    def _clear_key(self):
        L = self.canvas.layer()
        if L:
            L.key = None
            L.refresh()
            self.canvas.update()
            self._preview()

    def _sync(self, *_a):
        """Cursori e lista seguono l'immagine scelta."""
        L = self.canvas.layer()
        if L is not None:
            for k, v in zip(("bright", "contrast", "sat"), L.adj):
                self.sl[k].blockSignals(True)
                self.sl[k].setValue(round(v * 100))
                self.sl[k].blockSignals(False)
            self.zoom.blockSignals(True)
            self.zoom.setValue(int(L.h * 100))
            self.zoom.blockSignals(False)
        self._refresh_list()
        self._preview()

    def result_image(self):
        return self.canvas.render(self.sl["height"].value())

    def _preview(self, *_a):
        if not hasattr(self, "live"):
            return
        W = min(float(self.PREVIEW_W), 60.0 * self.canvas.ratio())   # stessa forma della fascia vera
        bh = W / self.canvas.ratio()
        band = self.canvas.render(max(8, int(bh)), full=False)
        pm = QPixmap(int(W + 24), int(bh + 24))
        pm.fill(QColor("#15181c"))
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        p.fillRect(QRectF(12, 12, W, bh), QColor("#2a2f3a"))
        p.drawImage(QRectF(12, 12, W, bh), band)
        p.end()
        self.live.setPixmap(pm)

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if obj is self.canvas and self._pick_key and e.type() == QEvent.MouseButtonPress:
            self._pick_key = False
            self.canvas.setCursor(Qt.OpenHandCursor)
            L = self.canvas.layer()
            if L is not None:
                r = self.canvas.rect_of(L)
                x = int((e.position().x() - r.x()) / r.width() * L.view.width())
                y = int((e.position().y() - r.y()) / r.height() * L.view.height())
                if 0 <= x < L.view.width() and 0 <= y < L.view.height():
                    c = L.view.pixelColor(x, y)
                    L.key = (c.red(), c.green(), c.blue())
                    L.refresh()
                    self.canvas.update()
                    self._preview()
            return True
        return super().eventFilter(obj, e)


class ColorButton(QPushButton):
    """Riquadro del colore: clic apre la tavolozza (con i colori della fascia e quelli di Qube già pronti)."""
    changed = Signal(str)

    def __init__(self):
        super().__init__()
        self.setFixedSize(64, 28)
        self.value = "#000000"
        self.clicked.connect(self._pick)

    def set_value(self, v: str):
        self.value = v or "#000000"
        self.setStyleSheet(f"background: {self.value}; border: 1px solid #5a6370; border-radius: 4px;")
        self.setToolTip(self.value)

    def _pick(self):
        from PySide6.QtWidgets import QColorDialog
        for i, (_n, a, b, t) in enumerate(PRESETS[:5]):
            for j, c in enumerate((a, b, t)):
                if i * 3 + j < 16:
                    QColorDialog.setCustomColor(i * 3 + j, QColor(c))
        c = QColorDialog.getColor(QColor(self.value), self, "Scegli il colore")
        if c.isValid():
            self.set_value(c.name())
            self.changed.emit(self.value)


class BadgesTab(QWidget):
    """Fasce dei giochi (STEAM, PC…): testo, testo breve, colori (tavolozza, combinazioni pronte, contagocce
    dall'immagine) o un'immagine (trascinala sulla finestra; c'è un editor), altezza della fascia. Salvate in
    badges.json, che Qube rilegge da solo."""

    def __init__(self):
        super().__init__()
        import badges
        c = badges.config()
        self.conf = {"enabled": c["enabled"], "size": c.get("size", 12),
                     "platforms": {k: dict(v) for k, v in c["platforms"].items()}}
        self.setAcceptDrops(True)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.enabled = QCheckBox("Mostra le fasce sulle tessere dei giochi")
        self.enabled.setChecked(bool(self.conf["enabled"]))
        self.enabled.toggled.connect(self._changed)
        top.addWidget(self.enabled)
        top.addSpacing(20)
        top.addWidget(QLabel("Piattaforma"))
        self.plat = QComboBox()
        names = {"steam": "Steam", "manual": "Importati in Qube", "epic": "Epic Games", "gog": "GOG",
                 "ubisoft": "Ubisoft Connect", "ea": "EA app", "riot": "Riot Games"}
        for k in self.conf["platforms"]:
            self.plat.addItem(names.get(k, k), k)
        self.plat.currentIndexChanged.connect(self._load)
        top.addWidget(self.plat)
        top.addStretch(1)
        lay.addLayout(top)
        form = QFormLayout()
        self.label, self.short = QLineEdit(), QLineEdit()
        for e in (self.label, self.short):
            e.textEdited.connect(self._changed)
        qrow = QHBoxLayout()
        self.qube_style = QCheckBox("Disegno di Qube (faccia srotolata come le notifiche)")
        self.qube_style.setToolTip("Bianca sui temi scuri, viola su quelli chiari; il testo va a destra se ci sta")
        self.qube_style.toggled.connect(self._changed)
        qrow.addWidget(self.qube_style)
        self.light_prev = QCheckBox("Anteprima con tema chiaro")
        self.light_prev.toggled.connect(self._light_preview)
        qrow.addWidget(self.light_prev)
        qrow.addStretch(1)
        form.addRow("Stile", qrow)
        form.addRow("Testo", self.label)
        form.addRow("Testo breve (se l'altro non ci sta)", self.short)
        colors = QHBoxLayout()
        self.cbtn = {}
        for key, label in (("color", "Sinistra"), ("color2", "Destra"), ("text", "Testo")):
            colors.addWidget(QLabel(label))
            b = ColorButton()
            b.changed.connect(self._changed)
            self.cbtn[key] = b
            colors.addWidget(b)
            colors.addSpacing(8)
        eye = QPushButton("Contagocce dall'immagine")
        eye.setToolTip("Prende i colori dall'immagine della fascia (o dalla prima tessera)")
        eye.clicked.connect(self._eyedrop)
        colors.addWidget(eye)
        colors.addStretch(1)
        form.addRow("Colori", colors)
        presets = QHBoxLayout()
        for name, a, b2, t in PRESETS:
            pb = QPushButton(name)
            pb.setStyleSheet(f"background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {a}, stop:1 {b2});"
                             f" color: {t}; border: 1px solid #3a414b; padding: 4px 8px; border-radius: 4px;")
            pb.clicked.connect(lambda _=False, a=a, b2=b2, t=t: self._preset(a, b2, t))
            presets.addWidget(pb)
        presets.addStretch(1)
        form.addRow("Combinazioni pronte", presets)
        img_row = QHBoxLayout()
        self.image = QLineEdit()
        self.image.setReadOnly(True)
        self.image.setPlaceholderText("Nessuna: la fascia è disegnata con i colori (trascina qui un'immagine)")
        img_row.addWidget(self.image, 1)
        for text, slot in (("Scegli…", self._pick), ("Modifica…", self._edit), ("Togli", self._drop_image)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            img_row.addWidget(b)
        form.addRow("Immagine (PNG, JPG, WebP)", img_row)
        size_row = QHBoxLayout()
        self.size = QSlider(Qt.Horizontal)
        self.size.setRange(5, 30)
        self.size.setValue(int(self.conf["size"]))
        self.size_lbl = QLabel("")
        self.size.valueChanged.connect(self._changed)
        size_row.addWidget(self.size, 1)
        size_row.addWidget(self.size_lbl)
        form.addRow("Altezza della fascia", size_row)
        lay.addLayout(form)
        self.preview = BadgePreview(self)
        lay.addWidget(self.preview)
        btns = QHBoxLayout()
        for text, slot in (("Ripristina il segnaposto", self._reset),):
            b = QPushButton(text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch(1)
        lay.addLayout(btns)
        note = QLabel("Qube non taglia mai la scritta: se non ci sta la rimpicciolisce, poi usa il testo breve, "
                      "poi lascia solo il colore. Le fasce vanno in Qube con «Installa in Qube», insieme al resto del pacchetto.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8d97a3;")
        lay.addWidget(note)
        lay.addStretch(1)
        self._load()

    def current(self) -> str:
        return self.plat.currentData() or "steam"

    def _st(self) -> dict:
        return self.conf["platforms"].setdefault(self.current(), {})

    def _load(self):
        st = self._st()
        self.label.setText(st.get("label", ""))
        self.short.setText(st.get("short", ""))
        for k, b in self.cbtn.items():
            b.set_value(st.get(k, "#000000"))
        self.image.setText(st.get("image", ""))
        self.qube_style.blockSignals(True)
        self.qube_style.setChecked(st.get("style") == "qube")
        self.qube_style.blockSignals(False)
        self._apply_preview()

    def _changed(self, *_):
        st = self._st()
        st["label"], st["short"] = self.label.text().strip(), self.short.text().strip()
        for k, b in self.cbtn.items():
            st[k] = b.value
        st["image"] = self.image.text().strip()
        st["style"] = "qube" if self.qube_style.isChecked() else ""
        self.conf["enabled"] = self.enabled.isChecked()
        self.conf["size"] = self.size.value()
        self._apply_preview()

    def _light_preview(self, on: bool):
        import badges
        badges.PREVIEW_LIGHT = bool(on)
        self.preview.update()

    def _apply_preview(self):
        import badges
        self.size_lbl.setText(f"{self.size.value()}% della tessera")
        badges._conf, badges._conf_t = self.conf, 1e18     # l'anteprima usa le modifiche non ancora salvate
        badges._imgs.clear()
        self.preview.update()

    def _preset(self, a, b, t):
        for k, v in (("color", a), ("color2", b), ("text", t)):
            self.cbtn[k].set_value(v)
        self._changed()

    def _eyedrop(self):
        """Colori presi dall'immagine: il più scuro a sinistra, il più vivo a destra, il testo che si legge."""
        from PySide6.QtGui import QImage
        src = self.image.text().strip()
        img = QImage(src) if src else QImage()
        if img.isNull():
            pm = self.preview.custom.get(0)
            img = pm.toImage() if pm is not None else fake_cover(*FAKE_GAMES[0], 160, 90).toImage()
        small = img.scaled(24, 24)
        cols = [small.pixelColor(x, y) for y in range(24) for x in range(24) if small.pixelColor(x, y).alpha() > 128]
        if not cols:
            return
        dark = min(cols, key=lambda c: c.lightness())
        vivid = max(cols, key=lambda c: c.hsvSaturation() * (c.value() / 255))
        text = "#ffffff" if (dark.lightness() + vivid.lightness()) / 2 < 140 else "#111111"
        self._preset(dark.name(), vivid.name(), text)

    def _store_image(self, path: str):
        """Copia (in PNG) l'immagine nella cartella delle fasce di Qube e la usa per la piattaforma scelta."""
        from PySide6.QtGui import QImage
        img = QImage(path)
        if img.isNull():
            QMessageBox.warning(self, "Fasce dei giochi", "Immagine non leggibile (PNG, JPG o WebP).")
            return
        self._save_image(img)

    def _save_image(self, img, kind: str = ""):
        """kind vuoto: l'immagine per tutte le tessere; "wide"/"small"/"tall": solo per quel formato."""
        from library import data_dir
        dest = data_dir() / "badges" / f"{self.current()}{'_' + kind if kind else ''}.png"
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(str(dest), "PNG")
        if kind:
            self._st()[f"image_{kind}"] = str(dest)
        else:
            self.image.setText(str(dest))
        self._changed()

    def edit_tile(self, i: int, img=None):
        """Modifica la fascia di una sola tessera dell'anteprima (il suo formato), senza toccare le altre."""
        import badges
        from PySide6.QtGui import QImage
        r = self.preview.tile_rects()[i]
        kind = badges.kind(r)
        if img is None:
            src = self._st().get(f"image_{kind}") or self.image.text().strip()
            img = QImage(src) if src else QImage()
            if img.isNull():
                path, _ = QFileDialog.getOpenFileName(self, "Immagine della fascia", "", IMAGE_FILTER)
                img = QImage(path) if path else QImage()
                if img.isNull():
                    return
        dlg = ImageEditor(img, r.width() / badges.height(r), self)
        dlg.setWindowTitle(f"Fascia delle tessere {KIND_NAMES[kind]}")
        if dlg.exec():
            self._save_image(dlg.result_image(), kind)

    def copy_tile(self, i: int, j: int):
        """La fascia della tessera i (la sua o quella comune) diventa anche quella della tessera j."""
        import badges
        from PySide6.QtGui import QImage
        st = self._st()
        rects = self.preview.tile_rects()
        ki, kj = badges.kind(rects[i]), badges.kind(rects[j])
        src = st.get(f"image_{ki}") or self.image.text().strip()
        img = QImage(src) if src else QImage()
        if img.isNull():
            st.pop(f"image_{kj}", None)              # la sorgente non ha immagine: anche la destinazione no
            self._apply_preview()
            return
        self._save_image(img, kj)
        self.window().statusBar().showMessage(f"Fascia copiata sulle tessere {KIND_NAMES[kj]}", 3000) \
            if hasattr(self.window(), "statusBar") else None

    def clear_tile(self, i: int):
        import badges
        self._st().pop(f"image_{badges.kind(self.preview.tile_rects()[i])}", None)
        self._apply_preview()

    def _pick(self):
        from PySide6.QtGui import QImage
        path, _ = QFileDialog.getOpenFileName(self, "Immagine della fascia", "", IMAGE_FILTER)
        img = QImage(path) if path else QImage()
        if not img.isNull():
            self._crop(img)

    def _edit(self):
        from PySide6.QtGui import QImage
        src = self.image.text().strip()
        img = QImage(src) if src else QImage()
        if img.isNull():
            path, _ = QFileDialog.getOpenFileName(self, "Immagine della fascia", "", IMAGE_FILTER)
            img = QImage(path) if path else QImage()
            if img.isNull():
                return
        self._crop(img)

    def _drop_image(self):
        self.image.setText("")
        self._changed()

    # trascina e rilascia: sulle tessere dell'anteprima = copertina di prova; altrove = immagine della fascia
    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith(IMAGE_EXT) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith(IMAGE_EXT)]
        if not files:
            return
        e.acceptProposedAction()
        pos = self.preview.mapFrom(self, e.position().toPoint())
        i = self.preview.tile_at(pos)
        if i >= 0 and e.modifiers() & Qt.ControlModifier:   # Ctrl + rilascio su una tessera: copertina di prova
            for j, f in enumerate(files):
                pm = QPixmap(f)
                if not pm.isNull() and i + j < len(BadgePreview.SIZES):
                    self.preview.custom[i + j] = pm
            self.preview.update()
            return
        from PySide6.QtGui import QImage
        img = QImage(files[0])                       # altrimenti è l'immagine della fascia: si apre il ritaglio
        if img.isNull():
            QMessageBox.warning(self, "Fasce dei giochi", "Immagine non leggibile (PNG, JPG o WebP).")
            return
        if i >= 0:                                   # su una tessera: solo per quel formato
            QTimer.singleShot(0, lambda: self.edit_tile(i, img))
        else:
            QTimer.singleShot(0, lambda: self._crop(img))

    def _crop(self, img):
        import badges
        r = self.preview.tile_rects()[0]
        dlg = ImageEditor(img, r.width() / badges.height(r), self)
        if dlg.exec():
            self._save_image(dlg.result_image())

    def _reset(self):
        import badges
        self.conf["platforms"][self.current()] = dict(badges.DEFAULTS.get(self.current(), {}))
        self._load()

    def save(self):
        """Chiamato da «Installa in Qube»: un solo tasto applica tutto."""
        import badges
        badges.save(self.conf)


class QDK(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.resize(1180, 760)
        self.proj = Project()
        import looper
        self.player = looper.LoopPlayer(self)
        self.player.position.connect(self._playhead)
        self.player.finished.connect(lambda: self._playhead(-1))
        self.bg_player = looper.LoopPlayer(self)        # sottofondo sotto i suoni (scheda Suoni)
        self._bg_name = None
        self.ui_volume = qube_ui_volume()
        self._sfx = None
        self._last_var: dict[str, int] = {}
        self.work = Path(tempfile.mkdtemp(prefix="qdk-"))   # varianti generate (finiscono nel pacchetto esportato)
        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.addLayout(self._top_bar())
        self.tabs = QTabWidget()
        for w, name in ((self._sounds_tab(), "Suoni"), (self._music_tab(), "Musica e loop"), (self._icons_tab(), "Icone"),
                        (self._check_tab(), "Controllo"), (self._badges_tab(), "Fasce dei giochi"),
                        (self._case_tab(), "Custodia")):
            sc = QScrollArea()                         # finestra piccola: la scheda scorre invece di allargarla
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            sc.setWidget(w)
            self.tabs.addTab(sc, name)
        self.tabs.currentChanged.connect(lambda i: self._run_check() if i == 3 else None)
        self.tabs.currentChanged.connect(lambda _i: self._bg_update())
        lay.addWidget(self.tabs, 1)
        self.status = QLabel("")
        self.status.setStyleSheet("color: #8d97a3;")
        lay.addWidget(self.status)
        self._refresh_all()
        self._shrinkable()

    def _shrinkable(self):
        """La finestra si può stringere: le scritte lunghe vanno a capo invece di allargarla."""
        for lab in self.findChildren(QLabel):
            if not lab.wordWrap() and (len(lab.text()) > 30 or not lab.text()):
                lab.setWordWrap(True)
                lab.setMinimumWidth(0)
        for t in self.findChildren(QTableWidget):
            t.setMinimumWidth(200)

    # ---- barra in alto: pacchetto
    def _top_bar(self):
        h = QHBoxLayout()
        logo = QLabel(TITLE)
        logo.setStyleSheet(f"font-size: 18px; font-weight: bold; color: {ACCENT};")
        h.addWidget(logo)
        h.addSpacing(16)
        form = QFormLayout()
        self.f_name, self.f_author, self.f_version = QLineEdit(), QLineEdit(), QLineEdit()
        self.f_desc = QLineEdit()
        row = QHBoxLayout()
        for lab, w, wd in (("Nome", self.f_name, 180), ("Autore", self.f_author, 130), ("Versione", self.f_version, 60),
                           ("Descrizione", self.f_desc, 260)):
            row.addWidget(QLabel(lab))
            w.setMinimumWidth(min(wd, 60))           # si stringono con la finestra
            w.setMaximumWidth(wd)
            w.editingFinished.connect(self._meta_from_fields)
            row.addWidget(w)
        h.addStretch(1)
        for text, slot, primary in (("Nuovo", self._new, False), ("Apri pacchetto…", self._open, False),
                                    ("Esporta…", self._export, False), ("Installa in Qube", self._install, True)):
            b = QPushButton(text)
            if primary:
                b.setObjectName("primary")
            b.clicked.connect(slot)
            h.addWidget(b)
        row.addStretch(1)
        v = QVBoxLayout()                              # due righe: la finestra si può stringere
        v.addLayout(h)
        v.addLayout(row)
        return v

    def _meta_from_fields(self):
        self.proj.meta.update(name=self.f_name.text().strip(), author=self.f_author.text().strip(),
                              version=self.f_version.text().strip() or "1.0", description=self.f_desc.text().strip())

    def _refresh_all(self):
        m = self.proj.meta
        self.f_name.setText(m.get("name", ""))
        self.f_author.setText(m.get("author", ""))
        self.f_version.setText(m.get("version", "1.0"))
        self.f_desc.setText(m.get("description", ""))
        self.tint.setChecked(bool(m.get("icons_tint", True)))
        self._fill_sounds()
        self._music_select(self.music_list.currentRow() if self.music_list.currentRow() >= 0 else 1)
        self._fill_icons()
        src = self.proj.source
        self.status.setText(f"Pacchetto aperto: {src}" if src else "Nuovo pacchetto (parte dai suoni e dalle icone di Qube)")

    def _new(self):
        self.player.stop(0)
        self.proj = Project()
        self._refresh_all()
        self._bg_update(restart=True)

    def _open(self):
        d = QFileDialog.getExistingDirectory(self, "Apri la cartella di un pacchetto", str(packs.user_dirs()[0]))
        if d:
            self.player.stop(0)
            self.proj.open(Path(d))
            self._refresh_all()
            self._bg_update(restart=True)

    def _export(self):
        self._meta_from_fields()
        d = QFileDialog.getExistingDirectory(self, "Dove esportare il pacchetto")
        if d:
            out = self.proj.export(Path(d), badges_conf=self.badges_tab.conf)
            parts = [x for x in (packs.SOUNDS_DIR, packs.MUSIC_DIR, packs.ICONS_DIR, packs.BADGES_DIR) if (out / x).is_dir()]
            self.status.setText(f"Esportato in {out}: " + ", ".join(parts))

    def _case_tab(self):
        from qdk_case import CaseTab
        self.case_tab = CaseTab(self.work)
        return self.case_tab

    def _badges_tab(self):
        self.badges_tab = BadgesTab()
        return self.badges_tab

    def _install(self):
        self._meta_from_fields()
        self.badges_tab.save()                         # anche le fasce: un solo tasto per applicare
        target = packs.user_dirs()[0]
        try:
            target.mkdir(parents=True, exist_ok=True)
        except OSError:
            target = packs.user_dirs()[1]
            target.mkdir(parents=True, exist_ok=True)
        out = self.proj.export(target, badges_conf=self.badges_tab.conf)
        self.status.setText(f"Installato in {out} (fasce dei giochi comprese): sceglilo in Qube da Impostazioni › "
                            "Aspetto › Suoni (e Icone)")

    # ---- suoni
    def _sounds_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("Ogni suono dell'interfaccia ha la sua cartella (suoni/<nome>/<nome>.mp3). MP3, OGG, "
                           "FLAC o WAV. Le varianti (move_2.mp3, …) vengono scelte a caso a ogni play, mai la "
                           "stessa due volte di fila. Quelli che non cambi restano quelli di Qube. Il volume "
                           "di ogni suono finisce nel pacchetto: 100% è quello di serie di Qube."))
        bg = QHBoxLayout()
        self.bg_chk = QCheckBox("Sottofondo mentre provi i suoni:")
        self.bg_chk.setToolTip("Suona in loop il sottofondo del pacchetto, al volume che avrà in Qube, così senti "
                               "i suoni come nella dashboard")
        self.bg_chk.toggled.connect(lambda _on: self._bg_update(restart=True))
        bg.addWidget(self.bg_chk)
        self.bg_combo = QComboBox()
        for n in packs.MUSIC_NAMES:
            self.bg_combo.addItem(f"{n} · {DESC.get(n, '')}", n)
        self.bg_combo.currentIndexChanged.connect(lambda _i: self._bg_update(restart=True))
        bg.addWidget(self.bg_combo)
        self.bg_lbl = QLabel("")
        self.bg_lbl.setStyleSheet("color: #8d97a3;")
        bg.addWidget(self.bg_lbl)
        bg.addStretch(1)
        self.vol_note = QLabel("")
        self.vol_note.setStyleSheet("color: #8d97a3;")
        bg.addWidget(self.vol_note)
        v.addLayout(bg)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Suono", "A cosa serve", "File", "Varianti", "Da", "Volume", ""])
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._open_sound_folder)
        v.addWidget(self.table, 1)
        return w

    def _fill_sounds(self):
        t = self.table
        t.setRowCount(len(packs.SOUND_NAMES))
        for r, n in enumerate(packs.SOUND_NAMES):
            path, origin = self.proj.sound_file(n)
            err = wav_ok(path) if path else "manca"
            t.setItem(r, 0, QTableWidgetItem(n))
            t.setItem(r, 1, QTableWidgetItem(DESC.get(n, "")))
            # solo il nome del file (il percorso intero occupava mezza tabella): il resto nel suggerimento,
            # doppio clic apre la cartella
            it = QTableWidgetItem(("📄 " + Path(path).name) if path else "—")
            it.setToolTip(f"{path}\nDoppio clic: apri la cartella" if path else "")
            if err:
                it.setForeground(QColor("#ff6b6b"))
                it.setToolTip(f"{err}\n{path or ''}")
            t.setItem(r, 2, it)
            nv = len(self.proj.variant_files(n))
            vi = QTableWidgetItem(f"{1 + nv}" if path else "0")
            vi.setTextAlignment(Qt.AlignCenter)
            vi.setForeground(QColor(ACCENT if nv else "#8d97a3"))
            vi.setToolTip("\n".join(str(p) for p in self.proj.all_variants(n)))
            t.setItem(r, 3, vi)
            o = QTableWidgetItem(origin)
            o.setForeground(QColor(ACCENT if origin == "pacchetto" else "#8d97a3"))
            t.setItem(r, 4, o)
            t.setCellWidget(r, 5, self._volume_widget(n, play=lambda n=n: self._play_sound(n), width=80))
            cell = QWidget()
            hl = QHBoxLayout(cell)
            hl.setContentsMargins(2, 0, 2, 0)
            hl.setSpacing(3)
            for text, slot in (("▶ Ascolta", lambda _=False, n=n: self._play_sound(n)),
                               ("Sostituisci", lambda _=False, n=n: self._replace_sound(n)),
                               ("Varianti", lambda _=False, n=n: self._edit_variants(n)),
                               ("Ripristina", lambda _=False, n=n: self._reset_sound(n))):
                b = QPushButton(text)                # scritte vere, ma pulsanti stretti
                b.setStyleSheet("padding: 3px 8px;")
                b.setMinimumWidth(b.sizeHint().width())   # mai schiacciati: semmai la tabella scorre
                b.clicked.connect(slot)
                hl.addWidget(b)
            hl.addStretch(1)
            t.setCellWidget(r, 6, cell)
        t.resizeColumnsToContents()
        t.horizontalHeader().setStretchLastSection(False)   # niente colonne allargate: lo spazio avanza a destra

    def _open_sound_folder(self, row: int, col: int):
        if col != 2:
            return
        path, _origin = self.proj.sound_file(packs.SOUND_NAMES[row])
        if not path:
            return
        import subprocess
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))

    def _play_sound(self, n: str, path: Path | None = None):
        """Come in Qube: una variante a caso, mai la stessa due volte di fila (path: quella precisa)."""
        import random
        files = [path] if path is not None else self.proj.all_variants(n)
        if not files:
            return
        i = 0
        if len(files) > 1:
            i = random.choice([k for k in range(len(files)) if k != self._last_var.get(n)])
            self._last_var[n] = i
        import mixer                         # lo stesso mixer di Qube: ogni play parte pulito dal primo campione
        data = mixer.load(files[i])
        if data is not None:
            mixer.get().play(data, self.ui_volume * LEVELS.get(n, 0.7) * self.proj.volume(n), n)   # come in Qube
            if len(files) > 1:
                self.status.setText(f"{n}: variante {i + 1} di {len(files)} · {files[i].name}")

    # ---- volumi (suoni e sottofondi): finiscono in pack.json, Qube li usa
    def _volume_widget(self, n, play=None, changed=None, width: int = 130) -> QWidget:
        """Cursore del volume di `n` (0–200%, 100% = come Qube). Lasciandolo si sente il suono (play).
        n: il nome, o una funzione che lo dà (il cursore della scheda Musica segue il sottofondo scelto)."""
        name = n if callable(n) else (lambda: n)
        n = name()
        cell = QWidget()
        hl = QHBoxLayout(cell)
        hl.setContentsMargins(4, 0, 4, 0)
        sl = QSlider(Qt.Horizontal)
        sl.setRange(0, int(packs.VOLUME_MAX * 100))
        sl.setSingleStep(5)
        sl.setPageStep(10)
        sl.setFixedWidth(width)
        sl.setValue(round(self.proj.volume(n) * 100))
        lbl = QLabel(pct(self.proj.volume(n)))
        lbl.setFixedWidth(44)
        sl.setToolTip("100% = il volume di serie di Qube")

        def moved(v):
            n = name()
            self.proj.set_volume(n, v / 100)
            lbl.setText(pct(v / 100))
            lbl.setStyleSheet("" if v == 100 else f"color: {ACCENT};")
            if changed is not None:
                changed()
            if n == self._bg_name:
                self.bg_player.setVolume(self._music_gain(n))
        sl.valueChanged.connect(moved)
        if play is not None:
            sl.sliderReleased.connect(play)
        moved(sl.value())
        hl.addWidget(sl)
        hl.addWidget(lbl)
        cell.slider = sl
        return cell

    def _music_gain(self, n: str) -> float:
        """Volume di un sottofondo come lo suona Qube (volume dei suoni × livello dei sottofondi × pacchetto)."""
        return self.ui_volume * AMBIENT_LEVEL * self.proj.volume(n)

    def _bg_update(self, restart: bool = False):
        """Sottofondo sotto i suoni: solo nella scheda Suoni, con la casella accesa e il sottofondo attivo."""
        if not hasattr(self, "bg_chk") or not hasattr(self, "tabs"):
            return
        self.vol_note.setText(f"Volume dei suoni in Qube: {pct(self.ui_volume)} (Impostazioni › Audio)")
        n = self.bg_combo.currentData()
        want = None
        if self.bg_chk.isChecked():
            path, _ = self.proj.music_file(n)
            if not self.proj.music_on(n):
                self.bg_lbl.setText("spento nel pacchetto (lo accendi in «Musica e loop»)")
            elif path is None or wav_ok(path):
                self.bg_lbl.setText("file mancante o non valido")
            else:
                self.bg_lbl.setText(f"volume {pct(self.proj.volume(n))}")
                want = n if self.tabs.currentIndex() == 0 else None
        else:
            self.bg_lbl.setText("")
        if want is None:
            if self.bg_player.isPlaying():
                self.bg_player.stop()
            self._bg_name = None
            return
        if restart or want != self._bg_name or not self.bg_player.isPlaying():
            path, _ = self.proj.music_file(want)
            s, e = self.proj.loop(want)
            self.bg_player.stop(0)
            self.bg_player.setVolume(self._music_gain(want))
            self.bg_player.play(path, s, e, 0, tail_end=self.proj.tail_of(want))
            self._bg_name = want
        else:
            self.bg_player.setVolume(self._music_gain(want))

    def _edit_variants(self, n: str):
        VariantsDialog(self, n).exec()
        self._fill_sounds()

    def _replace_sound(self, n: str):
        f, _ = QFileDialog.getOpenFileName(self, f"Nuovo suono per «{n}»", "", audiofile.FILTER)
        if f:
            err = wav_ok(Path(f))
            if err:
                QMessageBox.warning(self, TITLE, f"Il file {err}: Qube accetta MP3, OGG, FLAC o WAV.")
                return
            self.proj.sounds[n] = Path(f)
            self._fill_sounds()

    def _reset_sound(self, n: str):
        self.proj.sounds.pop(n, None)
        self._fill_sounds()

    # ---- musica e loop
    def _music_tab(self):
        w = QWidget()
        h = QHBoxLayout(w)
        left = QVBoxLayout()
        self.music_list = QListWidget()
        self.music_list.setFixedWidth(220)
        for n in packs.MUSIC_NAMES:
            self.music_list.addItem(f"{n}\n{DESC.get(n, '')}")
        self.music_list.currentRowChanged.connect(self._music_select)
        left.addWidget(self.music_list)
        rep = QPushButton("Sostituisci file…")
        rep.clicked.connect(self._replace_music)
        left.addWidget(rep)
        res = QPushButton("Ripristina quello di Qube")
        res.clicked.connect(self._reset_music)
        left.addWidget(res)
        h.addLayout(left)
        right = QVBoxLayout()
        self.music_info = QLabel("")
        right.addWidget(self.music_info)
        mv = QHBoxLayout()
        self.music_on_chk = QCheckBox("Sottofondo attivo")
        self.music_on_chk.setToolTip("Spento: con questo pacchetto Qube non suona questo sottofondo (né quello di serie)")
        self.music_on_chk.toggled.connect(self._music_on_toggled)
        mv.addWidget(self.music_on_chk)
        mv.addSpacing(16)
        mv.addWidget(QLabel("Volume"))
        self.music_vol = self._volume_widget(self._cur_music, changed=self._music_volume_changed)
        mv.addWidget(self.music_vol)
        self.music_vol_note = QLabel("")
        self.music_vol_note.setStyleSheet("color: #8d97a3;")
        mv.addWidget(self.music_vol_note)
        mv.addStretch(1)
        right.addLayout(mv)
        z = QHBoxLayout()
        z.addWidget(QLabel("Zoom:"))
        for text, slot in (("Tutto", lambda: self.wave.fit()), ("−", lambda: self.wave.zoom(0.5)),
                           ("+", lambda: self.wave.zoom(2)),
                           ("Inizio loop", lambda: self.wave.center_on(self.wave.ls)),
                           ("Fine loop", lambda: self.wave.center_on(self.wave.le)),
                           ("Campioni", lambda: self.wave.center_on(self.wave.ls, 200))):
            bt = QPushButton(text)
            bt.setFocusPolicy(Qt.NoFocus)
            bt.clicked.connect(slot)
            z.addWidget(bt)
        zh = QLabel("rotella: zoom · Maiusc+rotella o trascina: scorri · doppio clic: zoom lì · 0 1 2 + −")
        zh.setStyleSheet("color: #8d97a3;")
        z.addWidget(zh)
        z.addStretch(1)
        right.addLayout(z)
        self.wave = WaveView()
        self.wave.changed.connect(self._loop_dragged)
        self.wave.tail_changed.connect(self._tail_dragged)
        right.addWidget(self.wave, 3)
        self.seam_view = SeamView()
        right.addWidget(self.seam_view, 1)
        g = QHBoxLayout()
        self.sp_start, self.sp_end = QDoubleSpinBox(), QDoubleSpinBox()
        for lab, sp in (("Inizio loop (s)", self.sp_start), ("Fine loop (s)", self.sp_end)):
            sp.setDecimals(4)
            sp.setSingleStep(0.001)
            sp.setRange(0, 3600)
            sp.valueChanged.connect(self._loop_typed)
            g.addWidget(QLabel(lab))
            g.addWidget(sp)
        self.tail_chk = QCheckBox("Coda sovrapposta fino a (s)")
        self.tail_chk.setToolTip("Il riverbero dopo la fine del loop continua a suonare sopra l'inizio del giro "
                                 "successivo, invece di essere tagliato")
        self.tail_chk.toggled.connect(self._tail_toggled)
        g.addWidget(self.tail_chk)
        self.sp_tail = QDoubleSpinBox()
        self.sp_tail.setDecimals(4)
        self.sp_tail.setSingleStep(0.01)
        self.sp_tail.setRange(0, 3600)
        self.sp_tail.valueChanged.connect(self._tail_typed)
        g.addWidget(self.sp_tail)
        self.frames_lbl = QLabel("")
        self.frames_lbl.setStyleSheet("color: #8d97a3;")
        g.addWidget(self.frames_lbl)
        g.addStretch(1)
        right.addLayout(g)
        tp = QHBoxLayout()
        tp.addWidget(QLabel("BPM"))
        self.sp_bpm = QDoubleSpinBox()
        self.sp_bpm.setDecimals(2)
        self.sp_bpm.setRange(0, 400)
        self.sp_bpm.setSpecialValueText("—")
        self.sp_bpm.setToolTip("0 = nessuna griglia")
        tp.addWidget(self.sp_bpm)
        det = QPushButton("Rileva")
        det.clicked.connect(self._detect_tempo)
        tp.addWidget(det)
        tp.addWidget(QLabel("movimenti per battuta"))
        self.sp_bpb = QSpinBox()
        self.sp_bpb.setRange(1, 16)
        self.sp_bpb.setValue(4)
        tp.addWidget(self.sp_bpb)
        tp.addWidget(QLabel("prima battuta (s)"))
        self.sp_off = QDoubleSpinBox()
        self.sp_off.setDecimals(4)
        self.sp_off.setSingleStep(0.001)
        self.sp_off.setRange(0, 3600)
        tp.addWidget(self.sp_off)
        for sp in (self.sp_bpm, self.sp_bpb, self.sp_off):
            sp.valueChanged.connect(self._tempo_typed)
        for text, slot, tip in (("◀", lambda: self._shift_downbeat(-1), "il «uno» un movimento prima"),
                                ("▶", lambda: self._shift_downbeat(1), "il «uno» un movimento dopo"),
                                ("= inizio loop", self._downbeat_at_loop, "la griglia parte dall'inizio del loop")):
            bt = QPushButton(text)
            bt.setToolTip(tip)
            bt.clicked.connect(slot)
            tp.addWidget(bt)
        tp.addWidget(QLabel("aggancio:"))
        self.snap_combo = QComboBox()
        for text, key in (("battute", "bar"), ("movimenti", "beat"), ("nessuno", "")):
            self.snap_combo.addItem(text, key)
        self.snap_combo.currentIndexChanged.connect(
            lambda _i: setattr(self.wave, "snap_mode", self.snap_combo.currentData()))
        tp.addWidget(self.snap_combo)
        sb = QPushButton("Aggancia il loop alle battute")
        sb.clicked.connect(self._snap_bars)
        tp.addWidget(sb)
        tp.addStretch(1)
        right.addLayout(tp)
        b = QHBoxLayout()
        for text, slot in (("Aggancia allo zero", self._snap), ("▶ Ascolta dall'inizio", self._listen),
                           ("▶ Ascolta dal loop", self._listen_loop), ("Prova il giunto", self._test_seam),
                           ("■ Stop", lambda: self.player.stop())):
            bt = QPushButton(text)
            bt.clicked.connect(slot)
            b.addWidget(bt)
        self.seam_secs = QDoubleSpinBox()
        self.seam_secs.setRange(0.5, 10)
        self.seam_secs.setValue(2.0)
        self.seam_secs.setSuffix(" s prima e dopo")
        b.addWidget(self.seam_secs)
        b.addStretch(1)
        right.addLayout(b)
        self.seam_lbl = QLabel("")
        right.addWidget(self.seam_lbl)
        hint = QLabel("Trascina le linee per spostare i punti di loop (si agganciano alla griglia; Maiusc: liberi). L'intro (zona grigia) suona una volta; "
                      "poi si ripete la zona verde. «Prova il giunto» fa sentire la fine del loop seguita dall'inizio.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8d97a3;")
        right.addWidget(hint)
        h.addLayout(right, 1)
        self.music_list.setCurrentRow(1)
        return w

    def _cur_music(self) -> str:
        r = self.music_list.currentRow()
        return packs.MUSIC_NAMES[r] if 0 <= r < len(packs.MUSIC_NAMES) else packs.MUSIC_NAMES[0]

    def _music_select(self, r: int):
        if r < 0:
            return
        if self.music_list.currentRow() != r:
            self.music_list.setCurrentRow(r)
            return
        self.player.stop(0)
        n = self._cur_music()
        self._music_controls(n)
        path, origin = self.proj.music_file(n)
        if path is None or wav_ok(path):
            self.wave.set_audio([], 44100, 0, 0)
            self.music_info.setText(f"{n}: file mancante o non valido")
            return
        self._samples, self._rate, frames = read_samples(path)
        s, e = self.proj.loop(n)
        self.wave.set_audio(self._samples, self._rate, s, e)
        self.seam_view.set_audio(self.wave.a, s, e)
        self._show_tempo(*self.proj.tempo_of(n))
        self._show_tail(self.proj.tail_of(n))
        self.music_info.setText(f"<b>{n}</b> · {DESC.get(n, '')} · da: {origin} · {frames / self._rate:.2f} s · "
                                f"{self._rate} Hz · {path}")
        self._show_loop(s, e)

    def _music_controls(self, n: str):
        """Casella «Sottofondo attivo» e volume del sottofondo scelto."""
        self.music_on_chk.blockSignals(True)
        self.music_on_chk.setChecked(self.proj.music_on(n))
        self.music_on_chk.blockSignals(False)
        self.music_vol.slider.setValue(round(self.proj.volume(n) * 100))
        self.music_vol_note.setText(f"100% = come in Qube · si ascolta al volume che avrà in Qube (volume dei suoni "
                                    f"{pct(self.ui_volume)})")

    def _music_volume_changed(self):
        if self.player.isPlaying():
            self.player.setVolume(self._music_gain(self._cur_music()))

    def _music_on_toggled(self, on: bool):
        n = self._cur_music()
        self.proj.set_music_on(n, on)
        self.status.setText(f"{n}: " + ("Qube lo suona" if on else "spento: con questo pacchetto Qube non lo suona"))
        self._bg_update()

    # ---- coda sovrapposta
    def _show_tail(self, t: int):
        e = self.proj.loop(self._cur_music())[1]
        on = t > e
        for w, v in ((self.tail_chk, on), (self.sp_tail, (t if on else len(self._samples)) / self._rate)):
            w.blockSignals(True)
            (w.setChecked if w is self.tail_chk else w.setValue)(v)
            w.blockSignals(False)
        self.sp_tail.setEnabled(on)
        self.wave.set_tail(t if on else 0)
        self.seam_view.tail = t if on else 0
        self.seam_view.update()

    def _set_tail(self, t: int):
        n = self._cur_music()
        e = self.proj.loop(n)[1]
        t = min(len(self._samples), t) if t > e else 0
        self.proj.tails[n] = t
        self._show_tail(t)
        self._show_loop(*self.proj.loop(n))

    def _tail_toggled(self, on: bool):
        self._set_tail(len(self._samples) if on else 0)      # di serie: fino alla fine del file

    def _tail_typed(self, *_):
        self._set_tail(int(round(self.sp_tail.value() * self._rate)))

    def _tail_dragged(self, t: int):
        self.proj.tails[self._cur_music()] = t
        self._show_tail(t)
        self._show_loop(*self.proj.loop(self._cur_music()))

    def _show_loop(self, s: int, e: int):
        for sp, v in ((self.sp_start, s), (self.sp_end, e)):
            sp.blockSignals(True)
            sp.setValue(v / self._rate)
            sp.blockSignals(False)
        self.frames_lbl.setText(f"fotogrammi {s} → {e} · loop di {(e - s) / self._rate:.3f} s · "
                                f"intro di {s / self._rate:.3f} s")
        bpm = self.wave.bpm
        if bpm > 0:
            bars = (e - s) / (60.0 / bpm * self.wave.bpb * self._rate)
            self.frames_lbl.setText(self.frames_lbl.text() + f" · {bars:.2f} battute")
        self.seam_view.set_audio(self.wave.a, s, e)
        t = self.proj.tail_of(self._cur_music())
        if t > e:
            self.frames_lbl.setText(self.frames_lbl.text() + f" · coda di {(t - e) / self._rate:.3f} s")
        self.seam_view.tail = t if t > e else 0
        text, ok = seam_report(self._samples, s, e, t)
        self.seam_lbl.setText(text)
        self.seam_lbl.setStyleSheet(f"color: {ACCENT if ok else '#f2c14e'};")

    def _set_loop(self, s: int, e: int):
        n = self._cur_music()
        self.proj.loops[n] = (s, e)
        self.wave.set_loop(s, e)
        t = self.proj.tail_of(n)
        if t and t <= e:                     # la coda comincia sempre dopo la fine del loop
            self.proj.tails[n] = len(self._samples) if e < len(self._samples) else 0
            self._show_tail(self.proj.tails[n])
        self._show_loop(s, e)

    # ---- tempo
    def _show_tempo(self, bpm: float, bpb: int, off: int):
        for sp, v in ((self.sp_bpm, bpm), (self.sp_bpb, bpb), (self.sp_off, off / self._rate)):
            sp.blockSignals(True)
            sp.setValue(v)
            sp.blockSignals(False)
        self.wave.set_tempo(bpm, bpb, off)
        self._show_loop(*self.proj.loop(self._cur_music()))

    def _set_tempo(self, bpm: float, bpb: int, off: int):
        if bpm > 0:
            bar = 60.0 / bpm * bpb * self._rate
            off = int(round(off % bar))
        self.proj.tempo[self._cur_music()] = (float(bpm), int(bpb), int(off))
        self._show_tempo(bpm, bpb, off)

    def _tempo_typed(self, *_):
        self._set_tempo(self.sp_bpm.value(), self.sp_bpb.value(), int(round(self.sp_off.value() * self._rate)))

    def _detect_tempo(self):
        if not len(self.wave.a):
            return
        bpm, off, conf = tempo.detect(self.wave.a, self._rate, self.sp_bpb.value())
        if bpm <= 0:
            self.status.setText("BPM: brano troppo corto o senza ritmo riconoscibile")
            return
        if conf < 0.2:                       # rumore, ambienti, pad senza attacchi: meglio nessuna griglia
            self.status.setText(f"Nessun ritmo riconoscibile (il più probabile sarebbe {bpm:.1f} BPM, affidabilità "
                                f"{conf * 100:.0f}%): griglia non cambiata. Se conosci i BPM scrivili a mano.")
            return
        self._set_tempo(round(bpm, 2), self.sp_bpb.value(), off)
        warn = " Affidabilità bassa: controlla a orecchio." if conf < 0.5 else ""
        self.status.setText(f"BPM rilevati: {bpm:.2f} (affidabilità {conf * 100:.0f}%).{warn} Se il «uno» non è "
                            f"al posto giusto spostalo con ◀ ▶ o con «= inizio loop».")

    def _shift_downbeat(self, d: int):
        bpm, bpb, off = self.proj.tempo_of(self._cur_music())
        if bpm > 0:
            self._set_tempo(bpm, bpb, int(round(off + d * 60.0 / bpm * self._rate)))

    def _downbeat_at_loop(self):
        bpm, bpb, _ = self.proj.tempo_of(self._cur_music())
        s, _e = self.proj.loop(self._cur_music())
        self._set_tempo(bpm, bpb, s)

    def _snap_bars(self):
        """Porta inizio e fine del loop alla battuta più vicina (un numero intero di battute)."""
        if self.wave.bpm <= 0:
            self.status.setText("Prima imposta i BPM (o premi «Rileva»)")
            return
        s, e = self.proj.loop(self._cur_music())
        s2, e2 = self.wave.snap_frame(s, "bar"), self.wave.snap_frame(e, "bar")
        if e2 <= s2:
            e2 = self.wave.snap_frame(s2 + 60.0 / self.wave.bpm * self.wave.bpb * self._rate, "bar")
        self._set_loop(max(0, s2), min(len(self._samples), e2))

    def _loop_dragged(self, s: int, e: int):
        self.proj.loops[self._cur_music()] = (s, e)
        self._show_loop(s, e)

    def _loop_typed(self, *_):
        frames = len(self._samples)
        s = max(0, min(frames - 1, int(round(self.sp_start.value() * self._rate))))
        e = max(s + 1, min(frames, int(round(self.sp_end.value() * self._rate))))
        self._set_loop(s, e)

    def _snap(self):
        """Porta i due punti sul passaggio per lo zero (in salita) più vicino: il giunto non fa clic."""
        a = self._samples

        def zero(f):
            for d in range(0, min(4000, len(a))):
                for g in (f + d, f - d):
                    if 1 <= g < len(a) and a[g - 1] < 0 <= a[g]:
                        return g
            return f
        s, e = self.proj.loop(self._cur_music())
        s2, e2 = zero(s), zero(e)
        if e2 <= s2:
            e2 = e
        self._set_loop(s2, e2)

    def _path_loop(self):
        n = self._cur_music()
        path, _ = self.proj.music_file(n)
        s, e = self.proj.loop(n)
        return path, s, e

    def _listen(self):
        path, s, e = self._path_loop()
        if path:
            self.player.setVolume(self._music_gain(self._cur_music()))
            self.player.play(path, s, e, 0, tail_end=self.proj.tail_of(self._cur_music()))

    def _listen_loop(self):
        path, s, e = self._path_loop()
        if path:
            self.player.setVolume(self._music_gain(self._cur_music()))
            self.player.play(path, s, e, s, tail_end=self.proj.tail_of(self._cur_music()))

    def _test_seam(self):
        path, s, e = self._path_loop()
        if path:
            pre = int(self.seam_secs.value() * self._rate)
            begin = max(s, e - pre)
            self.player.setVolume(self._music_gain(self._cur_music()))
            self.player.play(path, s, e, begin, stop_after_frames=(e - begin) + pre,
                             tail_end=self.proj.tail_of(self._cur_music()))

    def _playhead(self, f: int):
        self.wave.play = f
        self.wave.update()

    def _replace_music(self):
        n = self._cur_music()
        f, _ = QFileDialog.getOpenFileName(self, f"Nuova musica per «{n}»", "", audiofile.FILTER)
        if f:
            err = wav_ok(Path(f))
            if err:
                QMessageBox.warning(self, TITLE, f"Il file {err}: Qube accetta MP3, OGG, FLAC o WAV.")
                return
            self.proj.music[n] = Path(f)
            lp = packs.read_loop(Path(f))
            self.proj.loops[n] = (lp.start_frame, lp.end_frame)
            self._music_select(self.music_list.currentRow())

    def _reset_music(self):
        n = self._cur_music()
        self.proj.music.pop(n, None)
        self.proj.loops.pop(n, None)
        self._music_select(self.music_list.currentRow())

    # ---- icone
    def _icons_tab(self):
        w = QWidget()
        h = QHBoxLayout(w)
        left = QVBoxLayout()
        top = QHBoxLayout()
        top.addWidget(QLabel("Tratto di base"))
        self.style_box = QComboBox()
        import icons
        for k, n in icons.PACKS.items():
            self.style_box.addItem(n, k)
        self.style_box.currentIndexChanged.connect(self._fill_icons)
        top.addWidget(self.style_box)
        self.tint = QCheckBox("Colora le mie icone come quelle di Qube (icone monocrome)")
        self.tint.toggled.connect(self._tint_changed)
        top.addWidget(self.tint)
        top.addStretch(1)
        left.addLayout(top)
        self.icon_list = QListWidget()
        self.icon_list.setViewMode(QListWidget.IconMode)
        self.icon_list.setIconSize(QSize(48, 48))
        self.icon_list.setGridSize(QSize(104, 96))
        self.icon_list.setResizeMode(QListWidget.Adjust)
        self.icon_list.setMovement(QListWidget.Static)
        self.icon_list.currentItemChanged.connect(lambda *_: self._icon_preview())
        left.addWidget(self.icon_list, 1)
        h.addLayout(left, 1)
        right = QVBoxLayout()
        self.icon_title = QLabel("")
        self.icon_title.setStyleSheet("font-size: 16px; font-weight: bold;")
        right.addWidget(self.icon_title)
        self.icon_prev = QLabel()
        self.icon_prev.setFixedSize(360, 240)
        right.addWidget(self.icon_prev)
        for text, slot in (("Importa PNG o SVG…", self._import_icon), ("Ripristina quella di Qube", self._reset_icon)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            right.addWidget(b)
        note = QLabel("Le icone vanno in icone/<nome>.svg o .png. Meglio SVG quadrate (24×24 o multiple), "
                      "PNG almeno 96×96 con fondo trasparente.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8d97a3;")
        right.addWidget(note)
        right.addStretch(1)
        h.addLayout(right)
        return w

    def _tint_changed(self, on: bool):
        self.proj.meta["icons_tint"] = bool(on)
        self._fill_icons()

    def _icon_pix(self, name: str, color: str, size: int) -> QPixmap:
        import icons
        f = self.proj.icons.get(name)
        if f is not None:
            pm = icons._render_file(f, color, size, 2.0, bool(self.proj.meta.get("icons_tint", True)))
            if pm is not None:
                return pm
        icons.set_pack(self.style_box.currentData() or "linee")
        return icons.pixmap(name, color, size)

    def _fill_icons(self, *_):
        cur = self.icon_list.currentItem().data(Qt.UserRole) if self.icon_list.currentItem() else None
        self.icon_list.clear()
        for n in icon_names():
            it = QListWidgetItem(QIcon(self._icon_pix(n, "#e8ebef", 48)), n + (" ●" if n in self.proj.icons else ""))
            it.setData(Qt.UserRole, n)
            if n in self.proj.icons:
                it.setForeground(QColor(ACCENT))
            self.icon_list.addItem(it)
            if n == cur:
                self.icon_list.setCurrentItem(it)
        if self.icon_list.currentItem() is None and self.icon_list.count():
            self.icon_list.setCurrentRow(0)
        self._icon_preview()

    def _icon_preview(self):
        it = self.icon_list.currentItem()
        if it is None:
            return
        n = it.data(Qt.UserRole)
        self.icon_title.setText(f"{n} · {'dal pacchetto' if n in self.proj.icons else 'di Qube'}")
        pm = QPixmap(360, 240)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        for row, (bg, fg) in enumerate((("#15181d", "#e8ebef"), ("#eef1f4", "#1b1f24"))):
            p.fillRect(0, row * 120, 360, 120, QColor(bg))
            x = 14
            for s in (16, 24, 48, 96):
                p.drawPixmap(x, row * 120 + (120 - s) // 2, self._icon_pix(n, fg, s))
                x += s + 22
        p.end()
        self.icon_prev.setPixmap(pm)

    def _import_icon(self):
        it = self.icon_list.currentItem()
        if it is None:
            return
        n = it.data(Qt.UserRole)
        f, _ = QFileDialog.getOpenFileName(self, f"Icona per «{n}»", "", "Icone (*.svg *.png)")
        if f:
            self.proj.icons[n] = Path(f)
            self._fill_icons()

    def _reset_icon(self):
        it = self.icon_list.currentItem()
        if it is not None:
            self.proj.icons.pop(it.data(Qt.UserRole), None)
            self._fill_icons()

    # ---- controllo
    def _check_tab(self):
        w = QWidget()
        v = QVBoxLayout(w)
        b = QPushButton("Controlla di nuovo")
        b.clicked.connect(self._run_check)
        v.addWidget(b, 0, Qt.AlignLeft)
        self.report = QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setFont(QFont("Consolas", 10))
        v.addWidget(self.report, 1)
        return w

    def _run_check(self):
        L = [f"Pacchetto «{self.proj.meta.get('name')}» di {self.proj.meta.get('author') or '—'}", ""]
        L.append("SUONI")
        for n in packs.SOUND_NAMES:
            path, origin = self.proj.sound_file(n)
            err = wav_ok(path) if path else "manca"
            vol = self.proj.volume(n)
            L.append(f"  {'✗' if err else '✓'} {n:8} {origin:9} {err or path.name}"
                     + ("" if abs(vol - 1) < 1e-6 else f" · volume {pct(vol)}"))
        L += ["", "MUSICA E LOOP"]
        for n in packs.MUSIC_NAMES:
            path, origin = self.proj.music_file(n)
            if path is None or wav_ok(path):
                L.append(f"  ✗ {n}: {wav_ok(path) if path else 'manca'}")
                continue
            a, rate, frames = read_samples(path)
            s, e = self.proj.loop(n)
            text, ok = seam_report(a, s, e, self.proj.tail_of(n))
            if self.proj.tail_of(n):
                text += f" · coda sovrapposta di {(self.proj.tail_of(n) - e) / rate:.2f} s"
            L.append(f"  {'✓' if ok else '!'} {n:9} {origin:9} intro {s / rate:.3f} s · loop {s / rate:.3f} → "
                     f"{e / rate:.3f} s di {frames / rate:.3f} s")
            L.append(f"      {text}")
            if not self.proj.music_on(n):
                L.append("      spento: con questo pacchetto Qube non lo suona")
            elif abs(self.proj.volume(n) - 1) > 1e-6:
                L.append(f"      volume {pct(self.proj.volume(n))}")
            if e - s < rate:
                L.append("      ! il loop dura meno di un secondo")
        L += ["", f"ICONE: {len(self.proj.icons)} sostituite"]
        known = set(icon_names())
        for n, f in sorted(self.proj.icons.items()):
            pm = self._icon_pix(n, "#ffffff", 24)
            L.append(f"  {'✓' if n in known and not pm.isNull() else '✗'} {n:12} {f.name}")
        self.report.setPlainText("\n".join(L))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(TITLE)
    app.setStyleSheet(QSS)
    w = QDK()
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_dir():
        w.proj.open(Path(sys.argv[1]))
        w._refresh_all()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
