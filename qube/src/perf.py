"""Prestazioni dei giochi: registrazione durante il gioco, analisi del collo di bottiglia e archivio per gioco.

Per ogni secondo di gioco:
- FPS e tempi del fotogramma da PresentMon (CPU occupata, GPU occupata), se disponibile;
- utilizzo dei componenti (perfcounters): CPU totale e core più carico, motori della GPU, memoria video, RAM,
  e per le schede NVIDIA unità di calcolo, controller della memoria, temperatura, frequenze, consumo.
Ogni secondo viene classificato (chi limita gli FPS: GPU, CPU, limite FPS/VSync, misto); a fine sessione
si salva un riepilogo con i dettagli in ~/.local/share/qube/perf/<gioco>.json.
"""
import json
import threading
import time
from collections import Counter

from PySide6.QtCore import QObject, Signal

import log
from library import data_dir

BIN_MS = 0.1                 # istogramma dei tempi del fotogramma: passi da 0,1 ms
MAX_BINS = 3000              # fino a 300 ms
TIMELINE_STEP = 5            # un punto del grafico ogni 5 secondi
MIN_SECONDS = 20             # sessioni più corte non vengono salvate
KEEP_SESSIONS = 15
COMMON_CAPS = (30, 40, 48, 50, 60, 72, 75, 90, 100, 120, 144, 165, 170, 175, 180, 200, 240, 360)

LIMITER_LABEL = {"gpu": "GPU (scheda video)", "cpu": "CPU (processore)", "cap": "Limite FPS / VSync",
                 "mixed": "Nessun componente al limite", "unknown": "Non determinato"}


def perf_dir():
    d = data_dir() / "perf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


# --------------------------------------------------------------------------- classificazione

def classify(sec: dict, refresh: float = 0.0) -> str:
    """Chi ha limitato gli FPS in questo secondo."""
    ft, cb, gb = sec.get("frametime"), sec.get("cpu_busy"), sec.get("gpu_busy")
    if ft and (cb is not None or gb is not None):
        cr = (cb or 0) / ft
        gr = (gb or 0) / ft
        if gr >= 0.9 and gr >= cr:
            return "gpu"
        if cr >= 0.9:
            return "cpu"
        fps = 1000.0 / ft
        caps = list(COMMON_CAPS) + ([refresh] if refresh else [])
        if max(cr, gr) < 0.85 and any(abs(fps - c) <= c * 0.04 for c in caps):
            return "cap"
        if gr >= 0.75 and gr > cr + 0.15:
            return "gpu"
        if cr >= 0.75 and cr > gr + 0.15:
            return "cpu"
        return "mixed"
    # senza PresentMon: solo dagli utilizzi
    gpu = sec.get("gpu_game") or sec.get("gpu") or 0
    if gpu >= 92:
        return "gpu"
    if (sec.get("cpu_max_core") or 0) >= 90 or (sec.get("cpu") or 0) >= 90:
        return "cpu"
    return "unknown"


def percentile_ms(hist: list[int], q: float) -> float | None:
    total = sum(hist)
    if not total:
        return None
    target = total * q
    acc = 0
    for i, c in enumerate(hist):
        acc += c
        if acc >= target:
            return (i + 0.5) * BIN_MS
    return len(hist) * BIN_MS


def analyze(s: dict) -> dict:
    """Verdetto leggibile: componente che limita, dettagli e consigli (sul riepilogo di una sessione)."""
    share = s.get("limiter_share") or {}
    known = {k: v for k, v in share.items() if k != "unknown"}
    limiter = max(known, key=known.get) if known else (max(share, key=share.get) if share else "unknown")
    details, tips = [], []
    ft, cb, gb = s.get("frametime_avg"), s.get("cpu_busy_avg"), s.get("gpu_busy_avg")
    cr = cb / ft if ft and cb is not None else None
    gr = gb / ft if ft and gb is not None else None
    eng = s.get("engines_avg") or {}
    nv = s.get("nvml_avg") or {}
    vram_used, vram_total = s.get("vram_used_avg"), s.get("vram_total")
    vram_frac = vram_used / vram_total if vram_used and vram_total else None
    pct = lambda x: f"{round(x * 100)}%"

    if limiter == "gpu":
        if gr is not None:
            details.append(f"La scheda video lavora per il {pct(gr)} del tempo di ogni fotogramma: "
                           "è lei a decidere quanti FPS fai, il processore la aspetta.")
        else:
            details.append(f"La scheda video è quasi sempre al massimo ({round(s.get('gpu_avg') or 0)}%).")
        if eng:
            top = max(eng, key=eng.get)
            from perfcounters import engine_label
            details.append(f"Il motore della GPU più carico è «{engine_label(top)}» ({round(eng[top])}%).")
            if top.startswith("Copy") and eng[top] > 50:
                details.append("Molto lavoro di copia: la GPU sposta continuamente dati (texture) dentro e fuori "
                               "dalla memoria video.")
        if nv.get("sm") is not None and nv.get("mem_ctrl") is not None:
            sm, mc = nv["sm"], nv["mem_ctrl"]
            if sm >= 85 and mc >= 85:
                details.append(f"Dentro la GPU sono al limite sia le unità di calcolo ({round(sm)}%) sia il "
                               f"controller della memoria video ({round(mc)}%): la scheda è sfruttata tutta.")
                tips.append("Abbassa la risoluzione (o usa DLSS / FSR / XeSS): alleggerisce sia i calcoli sia "
                            "la memoria.")
            elif mc >= 70 and mc >= sm * 0.85:
                details.append(f"Dentro la GPU il limite è la memoria video (controller al {round(mc)}%, unità di "
                               f"calcolo al {round(sm)}%): conta la larghezza di banda più dei calcoli.")
                tips.append("Abbassa risoluzione, antialiasing e qualità delle texture: riducono il traffico verso "
                            "la memoria video.")
            else:
                details.append(f"Dentro la GPU sono le unità di calcolo (shader) a non tenere il passo "
                               f"({round(sm)}%); la memoria regge ({round(mc)}%).")
                tips.append("Abbassa ombre, effetti, illuminazione e risoluzione, oppure attiva DLSS / FSR / XeSS.")
        else:
            tips.append("Abbassa risoluzione o qualità grafica (ombre, effetti, antialiasing), oppure attiva "
                        "DLSS / FSR / XeSS.")
        thr = s.get("throttle_share") or {}
        if thr.get("limite di potenza", 0) > 0.3 and nv.get("power"):
            lim = f" su {round(nv['power_limit'])} W" if nv.get("power_limit") else ""
            details.append(f"La GPU arriva al suo limite di potenza ({round(nv['power'])} W{lim}) e abbassa "
                           "le frequenze.")
        hot = thr.get("temperatura (software)", 0) + thr.get("temperatura (hardware)", 0)
        if hot > 0.1:
            details.append(f"La GPU si scalda ({round(nv.get('temp') or 0)} °C) e rallenta per la temperatura.")
            tips.append("Pulisci le ventole e migliora il ricircolo d'aria del case.")
        if nv.get("clock_gpu") and nv.get("clock_gpu_max"):
            details.append(f"Frequenza media della GPU: {round(nv['clock_gpu'])} MHz su un massimo di "
                           f"{round(nv['clock_gpu_max'])} MHz.")
    elif limiter == "cpu":
        if cr is not None:
            details.append(f"Il processore impiega {cb:.1f} ms per preparare ogni fotogramma ({pct(cr)} del tempo): "
                           "la scheda video resta in attesa.")
        mc, avg = s.get("cpu_max_core_avg"), s.get("cpu_avg")
        if mc is not None and avg is not None:
            if mc >= 80 and avg < 65:
                details.append(f"Un singolo core è al {round(mc)}% mentre la media dei core è al {round(avg)}%: "
                               "il gioco è frenato dal suo thread principale.")
            elif avg >= 85:
                details.append(f"Tutti i core sono molto occupati (media {round(avg)}%).")
        tips.append("Riduci le opzioni che pesano sul processore (distanza visiva, densità di folla e traffico, "
                    "fisica) e chiudi i programmi in background. Alzare la risoluzione qui non costa FPS.")
    elif limiter == "cap":
        fps = s.get("fps_avg") or 0
        extra = f" (CPU al {pct(cr)}, GPU al {pct(gr)} del tempo)" if cr is not None and gr is not None else ""
        details.append(f"Gli FPS restano fermi intorno a {round(fps)}: c'è un limite (VSync o limitatore del gioco) "
                       f"e nessun componente è al massimo{extra}. Hai margine.")
        tips.append("Se vuoi più FPS disattiva il VSync o alza il limite; altrimenti va bene così e consumi meno.")
    elif limiter == "mixed":
        if cr is not None and gr is not None:
            details.append(f"Né CPU né GPU sono piene (CPU {pct(cr)}, GPU {pct(gr)} del tempo del fotogramma): "
                           "il gioco aspetta altro (sincronizzazione, caricamenti, il suo motore).")
    else:
        details.append("Senza PresentMon i tempi dei fotogrammi non sono misurati: il verdetto si basa solo "
                       "sull'utilizzo dei componenti.")
    if vram_frac is not None and vram_frac >= 0.92:
        details.append(f"La memoria video è quasi piena ({vram_used / 2**30:.1f} su {vram_total / 2**30:.1f} GB): "
                       "il gioco deve scaricare e ricaricare texture, con possibili scatti.")
        if not any("texture" in t for t in tips):
            tips.append("Abbassa la qualità delle texture.")
    if (s.get("ram_avg") or 0) >= 90:
        details.append(f"La RAM è quasi piena ({round(s['ram_avg'])}%): il sistema usa lo swap su disco al suo posto.")
        tips.append("Chiudi il browser e gli altri programmi aperti mentre giochi.")
    low, avg = s.get("fps_low1"), s.get("fps_avg")
    if low and avg and low < avg * 0.5:
        details.append(f"Scatti: l'1% dei fotogrammi più lenti scende a {round(low)} FPS contro una media di "
                       f"{round(avg)}.")
    return {"limiter": limiter, "label": LIMITER_LABEL.get(limiter, limiter), "details": details, "tips": tips}


# --------------------------------------------------------------------------- registratore

class Recorder(QObject):
    """Registra le prestazioni del gioco in corso (una sessione di GameSession)."""
    updated = Signal()            # nuovo secondo disponibile (per la vista dal vivo)
    finished = Signal(str)        # id del gioco (registrazione finita; riepilogo salvato se abbastanza lunga)

    def __init__(self, session, refresh_hz: float = 0.0, parent=None, save: bool = True):
        super().__init__(parent)
        self.save = save                      # False: solo per il contatore FPS (registrazione spenta)
        self.session = session
        self.game = session.game
        self.refresh = refresh_hz
        self.seconds: list[dict] = []         # un dizionario per secondo
        self.hist = [0] * MAX_BINS
        self.live: dict = {}
        self.presentmon = False
        self._frames: list[dict] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._pm = None
        self._pm_pid = 0
        self.start_time = time.time()
        self._thread = threading.Thread(target=self._run, name="qube-perf", daemon=True)
        self._thread.start()
        session.ended.connect(self.stop)

    # --- fotogrammi (thread di PresentMon)
    def _on_frame(self, fr: dict):
        with self._lock:
            self._frames.append(fr)

    def _ensure_presentmon(self, pids: set):
        import presentmon
        import winctl
        if self._pm is not None and self._pm.running and self._pm_pid in pids:
            return
        wins = winctl.windows_of(pids)
        if not wins:
            return
        pid = winctl._pid_of(wins[0])
        if self._pm is not None and pid == self._pm_pid and self._pm.running:
            return
        exe = presentmon.find_exe()
        if exe is None:
            return
        if self._pm is not None:
            self._pm.stop()
        self._pm = presentmon.PresentMonRun(exe, pid, self._on_frame)
        self._pm_pid = pid
        self.presentmon = self._pm.running

    # --- campionamento (thread proprio)
    def _run(self):
        import perfcounters
        sampler = perfcounters.SystemSampler()
        try:
            next_t = time.monotonic() + 1.0
            while not self._stop.is_set():
                time.sleep(max(0.0, next_t - time.monotonic()))
                next_t += 1.0
                pids = set(self.session.pids)
                if not pids:
                    continue
                try:
                    self._ensure_presentmon(pids)
                except Exception as e:
                    log.warning("Prestazioni: PresentMon: %s", e)
                with self._lock:
                    frames, self._frames = self._frames, []
                if self.session.suspended:                  # in pausa (overlay): non conta
                    continue
                sec = sampler.sample(pids)
                sec.update(self._frame_stats(frames))
                sec["limiter"] = classify(sec, self.refresh)
                sec["t"] = round(time.time() - self.start_time, 1)
                self.seconds.append(sec)
                self.live = sec
                self.updated.emit()
        except Exception as e:
            log.error("Prestazioni: registrazione interrotta: %s", e)
        finally:
            sampler.close()
            if self._pm is not None:
                self._pm.stop()

    def _frame_stats(self, frames: list[dict]) -> dict:
        if not frames:
            return {}
        n = len(frames)
        out = {"frames": n, "frametime": sum(f["frame"] for f in frames) / n}
        out["fps"] = 1000.0 / out["frametime"] if out["frametime"] else 0.0
        for key in ("cpu_busy", "gpu_busy", "gpu_time", "cpu_wait", "gpu_wait", "latency", "video"):
            vals = [f[key] for f in frames if key in f]
            if vals:
                out[key] = sum(vals) / len(vals)
        for f in frames:
            b = min(MAX_BINS - 1, int(f["frame"] / BIN_MS))
            self.hist[b] += 1
        return out

    def stop(self):
        if self._stop.is_set():
            return
        self._stop.set()
        self._thread.join(3.0)
        summary = self.summary() if self.save else None
        if summary is None:
            log.info("Prestazioni: sessione di %r troppo breve, non salvata", self.game.name)
            self.finished.emit(self.game.id)
            return
        save_session(self.game, summary)
        log.info("Prestazioni: %r · %.0f FPS medi · limite %s", self.game.name, summary.get("fps_avg") or 0,
                 summary["limiter"])
        self.finished.emit(self.game.id)

    # --- riepilogo
    def partial(self) -> dict | None:
        """Riepilogo di quello che è stato misurato fin qui (vista dal vivo)."""
        return self.summary(minimum=3)

    def summary(self, minimum: int = MIN_SECONDS) -> dict | None:
        secs = list(self.seconds)
        if len(secs) < minimum:
            return None
        s = {"start": self.start_time, "duration": len(secs), "presentmon": any("fps" in x for x in secs),
             "refresh": self.refresh}
        framed = [x for x in secs if "frametime" in x]
        if framed:
            total_frames = sum(x["frames"] for x in framed)
            total_ms = sum(x["frametime"] * x["frames"] for x in framed)
            s["fps_avg"] = 1000.0 * total_frames / total_ms if total_ms else None
            s["frametime_avg"] = total_ms / total_frames if total_frames else None
            p99, p999 = percentile_ms(self.hist, 0.99), percentile_ms(self.hist, 0.999)
            s["fps_low1"] = 1000.0 / p99 if p99 else None
            s["fps_low01"] = 1000.0 / p999 if p999 else None
            for key in ("cpu_busy", "gpu_busy", "gpu_time"):
                vals = [(x[key], x["frames"]) for x in framed if key in x]
                if vals:
                    s[key + "_avg"] = sum(v * n for v, n in vals) / sum(n for _, n in vals)
        for key in ("cpu", "cpu_max_core", "cpu_game", "ram", "ram_game", "gpu", "gpu_game", "vram_game",
                    "vram_used"):
            s[key + "_avg"] = _mean([x.get(key) for x in secs])
        s["ram_total"] = next((x["ram_total"] for x in reversed(secs) if x.get("ram_total")), None)
        s["vram_total"] = next((x["vram_total"] for x in reversed(secs) if x.get("vram_total")), None)
        s["gpu_name"] = next((x["gpu_name"] for x in reversed(secs) if x.get("gpu_name")), "")
        engines: dict = {}
        for x in secs:
            for k, v in (x.get("engines_game") or x.get("engines") or {}).items():
                engines.setdefault(k, []).append(v)
        s["engines_avg"] = {k: sum(v) / len(secs) for k, v in engines.items() if sum(v) / len(secs) >= 0.5}
        nv = [x["nvml"] for x in secs if x.get("nvml")]
        if nv:
            s["nvml_avg"] = {k: _mean([n.get(k) for n in nv]) for k in
                             ("sm", "mem_ctrl", "temp", "clock_gpu", "clock_gpu_max", "clock_mem", "power",
                              "power_limit", "encoder", "decoder") if any(k in n for n in nv)}
            from perfcounters import THROTTLE
            thr = Counter()
            for n in nv:
                for bit, name in THROTTLE.items():
                    if n.get("throttle", 0) & bit:
                        thr[name] += 1
            s["throttle_share"] = {k: v / len(nv) for k, v in thr.items()}
        counts = Counter(x["limiter"] for x in secs)
        s["limiter_share"] = {k: v / len(secs) for k, v in counts.items()}
        s.update(analyze(s))
        s["timeline"] = timeline(secs)
        return s


def timeline(secs: list[dict], step: int = TIMELINE_STEP, max_points: int = 720) -> list[dict]:
    step = max(step, -(-len(secs) // max_points))
    out = []
    for i in range(0, len(secs), step):
        chunk = secs[i:i + step]
        point = {"t": chunk[0].get("t", i)}
        for key in ("fps", "frametime", "cpu_busy", "gpu_busy", "cpu", "cpu_max_core", "gpu", "gpu_game", "ram"):
            v = _mean([c.get(key) for c in chunk])
            if v is not None:
                point[key] = round(v, 2)
        vt = _mean([c.get("vram_total") for c in chunk])
        vu = _mean([c.get("vram_used") for c in chunk])
        if vt and vu:
            point["vram"] = round(vu / vt * 100, 1)
        point["limiter"] = Counter(c.get("limiter", "unknown") for c in chunk).most_common(1)[0][0]
        out.append(point)
    return out


# --------------------------------------------------------------------------- archivio

def _file(game_id: str):
    return perf_dir() / f"{game_id}.json"


_loaded: dict = {}            # file -> ((mtime, dimensione), dati): si rilegge solo se il file cambia
_summaries: dict = {}


def _read(game_id: str) -> dict:
    try:
        d = json.loads(_file(game_id).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _stamp(game_id: str):
    try:
        st = _file(game_id).stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def load(game_id: str) -> dict:
    """Dati salvati di un gioco (da non modificare: sono condivisi). Aprire Prestazioni leggeva e
    interpretava ogni volta i file di tutti i giochi."""
    stamp = _stamp(game_id)
    hit = _loaded.get(game_id)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    d = _read(game_id) if stamp is not None else {}
    _loaded[game_id] = (stamp, d)
    return d


def save_session(game, summary: dict) -> None:
    d = _read(game.id)
    d["name"] = game.name
    d.setdefault("sessions", []).append(summary)
    d["sessions"] = d["sessions"][-KEEP_SESSIONS:]
    try:
        import safefile
        safefile.write_text(_file(game.id), json.dumps(d, ensure_ascii=False))
    except OSError as e:
        log.warning("Prestazioni non salvate: %s", e)


def game_summary(game_id: str) -> dict | None:
    """Medie di tutte le sessioni di un gioco (pesate sulla durata) + verdetto dell'ultima."""
    d = load(game_id)
    hit = _summaries.get(game_id)
    if hit is not None and hit[0] is d:
        return hit[1]
    agg = _summary(d)
    _summaries[game_id] = (d, agg)
    return agg


def _summary(d: dict) -> dict | None:
    sessions = d.get("sessions") or []
    if not sessions:
        return None
    total = sum(s.get("duration", 0) for s in sessions) or 1

    def wavg(key):
        vals = [(s[key], s.get("duration", 0)) for s in sessions if s.get(key) is not None]
        w = sum(dur for _, dur in vals)
        return sum(v * dur for v, dur in vals) / w if w else None
    shares = Counter()
    for s in sessions:
        for k, v in (s.get("limiter_share") or {}).items():
            shares[k] += v * s.get("duration", 0) / total
    agg = {"name": d.get("name", ""), "sessions": len(sessions), "seconds": total,
           "fps_avg": wavg("fps_avg"), "fps_low1": wavg("fps_low1"), "frametime_avg": wavg("frametime_avg"),
           "cpu_busy_avg": wavg("cpu_busy_avg"), "gpu_busy_avg": wavg("gpu_busy_avg"),
           "cpu_avg": wavg("cpu_avg"), "cpu_max_core_avg": wavg("cpu_max_core_avg"), "gpu_avg": wavg("gpu_avg"),
           "gpu_game_avg": wavg("gpu_game_avg"), "ram_avg": wavg("ram_avg"), "vram_used_avg": wavg("vram_used_avg"),
           "vram_total": sessions[-1].get("vram_total"), "ram_total": sessions[-1].get("ram_total"),
           "gpu_name": sessions[-1].get("gpu_name", ""), "limiter_share": dict(shares),
           "last": sessions[-1], "presentmon": any(s.get("presentmon") for s in sessions)}
    known = {k: v for k, v in shares.items() if k != "unknown"}
    agg["limiter"] = max(known, key=known.get) if known else "unknown"
    agg["label"] = LIMITER_LABEL.get(agg["limiter"], agg["limiter"])
    return agg


def all_games() -> list[str]:
    return [p.stem for p in perf_dir().glob("*.json")]
