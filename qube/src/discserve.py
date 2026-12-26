"""Lettura dei dischi da parte di Qube, per il suo lettore: un piccolo server HTTP solo locale (127.0.0.1).

QtMultimedia riproduce un indirizzo http://127.0.0.1:<porta>/<chiave>/... come un file in rete: chiede i
byte che le servono (anche a salti, per spostarsi nel brano) e Qube li legge dal disco in quel momento:
- CD audio: letti da Qube stesso, con l'unità alla velocità scelta (1x di default) e al passo della musica;
- DVD video: i VOB di un titolo come un unico film.
Nessuna copia su disco. Tutto il codice Python gira nei thread del server, mai in quelli di QtMultimedia.
Il server ascolta solo su 127.0.0.1 (nessun altro computer può collegarsi) e ogni indirizzo contiene
una chiave casuale generata a ogni avvio.
"""
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import log

BLOCK = 64 * 1024


class Source:
    """Un "file" servito dal server: dimensione, tipo e lettura di un intervallo di byte."""
    content_type = "application/octet-stream"
    size = 0

    def iter_range(self, start: int, end: int):           # byte da start a end compresi
        raise NotImplementedError

    def close(self):
        pass


class JitterReader:
    """Lettura continua di un CD audio con correzione del "jitter".

    Molte unità (soprattutto DVD e slim) non sono "accurate stream": quando si chiede il settore N,
    i dati restituiti possono partire qualche campione prima o dopo. Letti a blocchi, ai punti di
    giunzione restano buchi o pezzi ripetuti: clic, scatti, suono "sporco". Come fanno i programmi
    di ripping, ogni lettura riparte un settore prima della fine della precedente e si cerca dove le
    due si sovrappongono davvero, campione per campione: da lì si prosegue senza giunture."""
    OVERLAP = 3                            # settori riletti a ogni blocco (ricerca fino a ±1700 campioni)
    MATCH = 256                            # byte (64 campioni) da ritrovare
    TAIL = 4 * 256                         # coda tenuta per i confronti (chiavi di riserva)
    SECTOR = 2352
    RETRIES = 2                            # riletture quando la giuntura non si trova

    def __init__(self, reader, lba: int, first: int, last: int, block: int = 0):
        import cdaudio
        self.reader, self.lba, self.last = reader, lba, last      # settori della traccia: [first, last)
        self.block = block or cdaudio.CHUNK    # settori per comando
        self.pos = first * self.SECTOR         # posizione (byte nella traccia) della fine di quanto ricevuto
        self.tail = b""                        # ultimi byte ricevuti
        self.buf = bytearray()                 # ricevuti e non ancora consegnati
        self.fixed = 0                         # giunture corrette (dati spostati)
        self.lost = 0                          # giunture non ritrovate (usata la posizione teorica)
        self.retried = 0                       # letture ripetute per ritrovare la giuntura
        self.devs: list = []                   # ultimi spostamenti trovati (la prima lettura stessa ne ha uno)
        self.seams = 0                         # giunture controllate
        self.verify = False                    # lettura verificata (ogni blocco più volte, a maggioranza)
        self.verified = 0                      # blocchi verificati
        self.voted = 0                         # campioni corretti dalla maggioranza
        self.unverified = 0                    # blocchi rimasti senza conferma
        self.active = True                     # unità precisa ("accurate stream"): dopo un po' si smette

    @property
    def bias(self) -> int:
        """Spostamento tipico (la mediana degli ultimi): la ricerca parte da lì."""
        if not self.devs:
            return 0
        d = sorted(self.devs)[len(self.devs) // 2]
        return d - d % 4

    def read(self, n: int) -> bytes:
        """n settori di audio (sempre n*2352 byte)."""
        size = n * self.SECTOR
        while len(self.buf) < size:
            if not self._fetch():
                break
        if len(self.buf) < size:                # fine della traccia: il pezzetto che manca è silenzio
            self.buf += bytes(size - len(self.buf))
        out = bytes(self.buf[:size])
        del self.buf[:size]
        return out

    def _fetch(self) -> bool:
        sec = self.pos // self.SECTOR
        if sec >= self.last:
            return False
        if not self.active or not self.tail or sec < self.OVERLAP:
            start = sec
            count = min(self.block, self.last - sec)
            raw = self.reader.read(self.lba + sec, count)
            cut = self.pos - sec * self.SECTOR
        else:
            start = sec - self.OVERLAP
            count = min(self.block, self.last - start)
            cut = None
            for attempt in range(self.RETRIES + 1):
                raw = self.reader.read(self.lba + start, count)
                cut = self._splice(raw, start * self.SECTOR, final=attempt == self.RETRIES)
                if cut is not None:
                    break
                self.retried += 1
        new = raw[cut:]
        if new and self.verify:
            new = self._verified(raw, cut, start, count)
        if not new:
            return False
        self.buf += new
        self.pos += len(new)
        self.tail = bytes((self.tail + new)[-self.TAIL:])
        return True

    def _splice(self, raw: bytes, raw_pos: int, final: bool):
        """Dati che seguono la coda già ricevuta. raw_pos: dove "dovrebbe" iniziare raw nella traccia.
        None se la giuntura non si trova (e non è l'ultimo tentativo)."""
        tail, k = self.tail, self.MATCH
        L = len(tail)
        span = self.OVERLAP * self.SECTOR
        bias = self.bias
        # chiavi: la fine della coda, poi pezzi più indietro (se la fine stessa era rovinata)
        for a in (L - k, L - 2 * k, L - 4 * k):
            if a < 0:
                continue
            key = tail[a:a + k]
            base = self.pos - (L - a) - raw_pos         # posizione teorica della chiave in raw
            expected = base + bias
            if key.count(key[:4]) * 4 >= k:            # silenzio o suono costante: niente da allineare
                return max(0, min(len(raw), expected + (L - a)))
            lo, hi = max(0, expected - span), min(len(raw), expected + span + k)
            best = -1
            i = raw.find(key, lo, hi)
            while i != -1:
                if i % 4 == 0 and (best < 0 or abs(i - expected) < abs(best - expected)):
                    best = i
                i = raw.find(key, i + 1, hi)
            if best < 0:
                continue
            if best != base:
                self.fixed += 1
            self.devs = (self.devs + [best - base])[-15:]
            self.seams += 1
            if self.seams >= 150 and self.fixed == 0 and self.lost == 0:
                # 150 giunture perfette: l'unità è precisa, rileggere ogni volta serve solo a rallentare
                self.active = False
            return best + (L - a)
        if not final:
            return None
        self.lost += 1
        return max(0, min(len(raw), self.pos - raw_pos + bias))

    # --- lettura verificata: ogni blocco letto più volte, per ogni campione vince la maggioranza
    VERIFY_MAX = 5                         # letture al massimo per blocco

    def _align(self, ref: bytes, other: bytes, cut: int, length: int):
        """Spostamento (byte) di `other` rispetto a `ref` per il pezzo ref[cut:cut+length], o None."""
        span = self.OVERLAP * self.SECTOR
        found = {}
        k = self.MATCH
        for f in (0.5, 0.25, 0.75, 0.1, 0.9):
            o = cut + (int(length * f) // 4) * 4
            key = ref[o:o + k]
            if len(key) < k or key.count(key[:4]) * 4 >= k:
                continue
            lo, hi = max(0, o - span), min(len(other), o + span + k)
            i = other.find(key, lo, hi)
            best = None
            while i != -1:
                if i % 4 == 0 and (best is None or abs(i - o) < abs(best - o)):
                    best = i
                i = other.find(key, i + 1, hi)
            if best is not None:
                found[best - o] = found.get(best - o, 0) + 1
                if found[best - o] >= 2:
                    break
        if not found:
            return None
        return max(found, key=found.get)

    def _verified(self, raw: bytes, cut: int, start: int, count: int) -> bytes:
        first = raw[cut:]
        length = len(first)
        copies = [first]
        for _ in range(self.VERIFY_MAX - 1):
            other = self.reader.read(self.lba + start, count)
            d = self._align(raw, other, cut, length)
            if d is None:
                d = 0 if first.count(first[:4]) * 4 >= length else None
            if d is None:
                continue                              # non allineabile (tutto rovinato?): si rilegge
            seg = other[max(0, cut + d):cut + d + length]
            if cut + d < 0:
                seg = first[:-(cut + d)] + seg
            if len(seg) < length:
                seg = seg + first[len(seg):]
            copies.append(seg)
            if len(copies) == 2 and seg == first:
                self.verified += 1                    # due letture identiche: va bene così
                return first
            if len(copies) >= 3:
                import numpy as np
                arr = np.stack([np.frombuffer(c, dtype="<i2") for c in copies])
                med = np.median(arr, axis=0)
                agree = (arr == med).sum(axis=0)
                if len(copies) >= self.VERIFY_MAX or (agree >= 2).mean() > 0.9995:
                    out = np.round(med).astype("<i2")
                    self.voted += int((out != arr[0]).sum() // 2)
                    self.verified += 1
                    return out.tobytes()
        self.unverified += 1
        return first


class WindowReader:
    """Lettura verificata a "finestre": qualche secondo di audio letto di fila, poi di nuovo tutto da capo,
    e si confrontano le letture. Se sono identiche va bene; se no si rilegge ancora e per ogni campione
    vince la maggioranza. Leggere di fila (invece di tornare indietro per ogni pezzetto) lascia girare
    l'unità alla sua velocità: un solo salto indietro ogni finestra.
    Stessi contatori di JitterReader (per il registro)."""
    WINDOW = 375                           # settori per finestra (5 s di audio)
    PASSES_MAX = 4

    def __init__(self, reader, lba: int, first: int, last: int, block: int = 0):
        self.reader, self.lba, self.last, self.block = reader, lba, last, block
        self.next_sec = first
        self.tail = b""
        self.buf = bytearray()
        self.verify = True
        self.active = True
        self.fixed = self.retried = self.lost = 0
        self.verified = self.voted = self.unverified = 0
        self._plain = None

    def read(self, n: int) -> bytes:
        size = n * JitterReader.SECTOR
        while len(self.buf) < size and self.next_sec < self.last:
            if self.verify:
                self._plain = None
                self._window()
            else:
                self._plain_chunk(n)
        if len(self.buf) < size:
            self.buf += bytes(size - len(self.buf))
        out = bytes(self.buf[:size])
        del self.buf[:size]
        return out

    def _new_jr(self, start: int, end: int) -> JitterReader:
        jr = JitterReader(self.reader, self.lba, start, end, self.block)
        jr.active = self.active
        if self.tail:
            jr.tail = self.tail
        return jr

    def _collect(self, jr: JitterReader):
        self.fixed += jr.fixed
        self.retried += jr.retried
        self.lost += jr.lost

    def _push(self, data: bytes, count: int):
        self.buf += data
        self.tail = bytes(data[-JitterReader.TAIL:])
        self.next_sec += count

    def _window(self):
        start = self.next_sec
        count = min(self.WINDOW, self.last - start)
        copies = []
        result = None
        for _ in range(self.PASSES_MAX):
            jr = self._new_jr(start, start + count)
            data = jr.read(count)
            self._collect(jr)
            if copies:
                data = self._aligned(copies[0], data)
            copies.append(data)
            if len(copies) == 2 and copies[0] == copies[1]:
                result = copies[0]
                break
            if len(copies) >= 3:
                import numpy as np
                arr = np.stack([np.frombuffer(c, dtype="<i2") for c in copies])
                med = np.median(arr, axis=0)
                agree = (arr == med).sum(axis=0)
                if (agree >= 2).mean() > 0.9995 or len(copies) == self.PASSES_MAX:
                    out = np.round(med).astype("<i2")
                    self.voted += int((out != arr[0]).sum() // 2)
                    result = out.tobytes()
                    break
        if result is None:
            result = copies[0]
            self.unverified += 1
        else:
            self.verified += 1
        self._push(result, count)

    @staticmethod
    def _aligned(ref: bytes, other: bytes) -> bytes:
        """`other` spostato in modo che coincida con `ref` (le letture possono partire qualche campione
        prima o dopo); ai bordi, dove manca, si completa con `ref`."""
        k, span = 256, 3 * JitterReader.SECTOR
        votes: dict = {}
        n = len(ref)
        for f in (0.1, 0.3, 0.5, 0.7, 0.9):
            o = (int(n * f) // 4) * 4
            key = ref[o:o + k]
            if len(key) < k or key.count(key[:4]) * 4 >= k:
                continue
            lo, hi = max(0, o - span), min(len(other), o + span + k)
            i, best = other.find(key, lo, hi), None
            while i != -1:
                if i % 4 == 0 and (best is None or abs(i - o) < abs(best - o)):
                    best = i
                i = other.find(key, i + 1, hi)
            if best is not None:
                votes[best - o] = votes.get(best - o, 0) + 1
        if not votes:
            return other
        d = max(votes, key=votes.get)
        if d == 0:
            return other
        if d > 0:                                 # other è avanti di d byte
            out = other[d:] + ref[n - d:]
        else:
            out = ref[:-d] + other[:n + d]
        return out[:n]

    def _plain_chunk(self, n: int):
        if self._plain is None:
            self._plain = self._new_jr(self.next_sec, self.last)
        count = min(n, self.last - self.next_sec)
        data = self._plain.read(count)
        self._push(data, count)


class CdTrackSource(Source):
    """Traccia di un CD audio come file WAV, letta da Qube stesso direttamente dall'unità.

    L'unità viene messa alla velocità scelta (di solito 1x: silenziosa, niente rumore nell'ascolto) e
    letta in tempo reale: solo un paio di secondi davanti a quello che suona, come un lettore CD. Ogni
    blocco passa per la correzione delle giunture (JitterReader) e dei clic (declick). Niente copie su disco."""
    content_type = "audio/wav"

    def __init__(self, drive: str, number: int, speed: int = 1, verify: bool = True, direct: bool = False):
        import cdaudio
        self.reader = cdaudio.CdReader(drive)
        try:
            entries, leadout = self.reader.toc()
            tracks, _, _ = cdaudio.toc_from_entries(entries, leadout)
            t = next((t for t in tracks if t.number == number), None)
            if t is None:
                raise OSError(f"traccia {number} non presente sul disco")
            try:
                self.reader.set_speed(speed)     # se l'unità non vuole, si legge lo stesso
            except Exception as e:
                log.warning("CD %s: velocità non impostata: %s", drive, e)
        except Exception:
            self.reader.close()
            raise
        self.speed = speed
        self.verify = verify and not direct
        self.direct = direct                  # niente correzioni: i dati come li dà l'unità
        self.lba, self.sectors = t.lba, t.sectors
        self.drive = drive
        later = [x for x in tracks if x.number > number and getattr(x, "audio", True)]
        self.next_track = min(later, key=lambda x: x.number) if later else None
        self.header = cdaudio.wav_header(t.sectors * cdaudio.SECTOR)
        self.size = len(self.header) + t.sectors * cdaudio.SECTOR
        self.sector = cdaudio.SECTOR
        self._readers: list = []
        self.chunk = cdaudio.CHUNK                # settori consegnati per volta (~0,27 s)

    BUFFER_S = 12.0                        # margine: la lettura verificata lavora a finestre di 5 s
    HEAD_S = 8                             # inizio della traccia tenuto in memoria: il lettore all'apertura
    _heads: dict = {}                      # lo chiede due volte (analisi, poi riproduzione)

    def iter_range(self, start, end):
        """Un thread legge dall'unità senza pause (comandi uno dopo l'altro: a 1x ogni attesa fa perdere
        un giro del disco e la lettura resta indietro rispetto alla musica), il server manda quello che c'è.
        Se il lettore non consuma (pausa) la lettura si ferma quando l'anticipo arriva a BUFFER_S."""
        import queue
        import time
        h = len(self.header)
        pos = start
        if pos < h:
            piece = self.header[pos:min(h, end + 1)]
            yield piece
            pos += len(piece)
        if pos > end:
            return
        first = (pos - h) // self.sector
        skip = (pos - h) - first * self.sector
        last = min(self.sectors, (end - h) // self.sector + 1)
        key = (self.reader.drive, self.lba, self.sectors)
        waited = time.monotonic()
        while key in self._prefetching and time.monotonic() - waited < 10:
            time.sleep(0.05)                      # l'inizio di questa traccia si sta già leggendo: si aspetta
        head = self._heads.get(key, b"")
        head_secs = len(head) // self.sector
        if first < head_secs:                     # già letto: subito, senza l'unità
            piece = head[first * self.sector + skip:min(len(head), (end + 1 - h))]
            skip = 0
            yield piece
            pos += len(piece)
            first = head_secs
            if pos > end:
                return
        q: queue.Queue = queue.Queue(maxsize=max(4, int(self.BUFFER_S * 75 / self.chunk)))
        stop = threading.Event()
        head_limit = self.HEAD_S * 75
        if len(self._heads) > 4:
            self._heads.clear()
        self._readers.append(stop)

        def produce():
            sec, t0, got, busy = first, time.monotonic(), 0, 0.0
            logged = False
            buf = bytearray(head) if first == head_secs and head_secs < head_limit else None
            import cdaudio
            try:
                block = self.reader.max_read(self.lba + sec)
                if self.reader.layout(self.lba + sec) != cdaudio.SECTOR:      # record più lunghi dei settori
                    block = max(1, (block * cdaudio.SECTOR) // self.reader.layout(self.lba + sec) - 1)
            except Exception:                         # noqa: BLE001
                block = 0
            if self.verify:                               # finestre lette più volte (WindowReader)
                jr = WindowReader(self.reader, self.lba, sec, last, block)
            else:
                jr = JitterReader(self.reader, self.lba, sec, last, block)
            if self.direct:
                jr.active = False                         # lettura diretta: nessuna rilettura delle giunture
            try:
                import declick as fixer
            except ImportError:                           # senza numpy: niente riparazione
                fixer = None
            if self.direct:
                fixer = None
            prev, clicks = b"", 0
            if head and first == head_secs:
                jr.tail = head[-JitterReader.TAIL:]
            try:
                while sec < last and not stop.is_set():
                    n = min(self.chunk, last - sec)
                    t_read = time.monotonic()
                    data = jr.read(n)
                    busy += time.monotonic() - t_read
                    if fixer is not None:                 # clic delle unità che leggono male
                        try:
                            data, c = fixer.repair_pcm(data, prev)
                            clicks += c
                        except Exception:                 # noqa: BLE001
                            pass
                    prev = data
                    sec += n
                    got += n
                    if buf is not None:                   # inizio della traccia: subito in memoria
                        buf += data
                        self._heads[key] = bytes(buf)
                        if sec >= head_limit or sec >= last:
                            buf = None
                    while not stop.is_set():
                        try:
                            q.put(data, timeout=0.5)
                            break
                        except queue.Full:
                            pass
                    el = time.monotonic() - t0
                    if not logged and el >= 8.0:
                        logged = True
                        # velocità di lettura vera: solo il tempo passato a leggere (non l'attesa quando
                        # il margine è pieno)
                        rate = got / 75 / max(0.001, busy)
                        log.info("CD %s: lettura a %.2fx (velocità chiesta: %s) · giunture: corrette %d, "
                                 "rilette %d, non ritrovate %d · clic riparati %d · verifica: %s, blocchi %d, "
                                 "campioni corretti a maggioranza %d, senza conferma %d", self.reader.drive, rate,
                                 f"{self.speed}x" if self.speed > 0 else "massima", jr.fixed, jr.retried, jr.lost,
                                 clicks, "sì" if jr.verify else "no", jr.verified, jr.voted, jr.unverified)
                        if jr.verify and rate < 1.05 and self.speed != 0:
                            # le riletture non stanno al passo con la musica: prima si alza la velocità
                            # dell'unità (2x, 4x, massima), la verifica resta
                            self.speed = {1: 2, 2: 4}.get(self.speed, 0)
                            log.info("CD %s: lettura verificata troppo lenta, l'unità passa a %s", self.reader.drive,
                                     f"{self.speed}x" if self.speed else "velocità massima")
                            try:
                                self.reader.set_speed(self.speed)
                            except Exception:                 # noqa: BLE001
                                pass
                            logged = False
                            t0, got, busy = time.monotonic(), 0, 0.0
                        elif jr.verify and rate < 1.0:
                            # già alla massima e ancora troppo lenta: si legge una volta sola (restano la
                            # correzione delle giunture e dei clic)
                            log.info("CD %s: unità troppo lenta per la lettura verificata, la sospendo",
                                     self.reader.drive)
                            jr.verify = False
                            logged = False
                            t0, got, busy = time.monotonic(), 0, 0.0
                        elif 0 < self.speed < 4 and rate < 0.98 * self.speed and jr.active and \
                                jr.fixed == 0 and jr.lost == 0:
                            # unità precisa: la rilettura di controllo è solo tempo perso
                            log.info("CD %s: unità precisa, niente riletture", self.reader.drive)
                            jr.active = False
                            logged = False
                            t0, got, busy = time.monotonic(), 0, 0.0
                        elif 0 < self.speed < 4 and rate < 0.98 * self.speed:
                            # più lenta della musica (succede a 1x vera): l'audio si fermerebbe
                            # ogni tanto ad aspettare i dati. Un gradino più veloce.
                            log.info("CD %s: troppo lenta per l'ascolto, passo a %dx", self.reader.drive, self.speed * 2)
                            self.speed *= 2
                            try:
                                self.reader.set_speed(self.speed)
                            except Exception:                 # noqa: BLE001
                                pass
                if sec >= self.sectors and not stop.is_set():
                    self._prefetch_next()                 # fine della traccia: si prepara l'inizio della prossima
                q.put(None)
            except Exception as e:                        # noqa: BLE001
                q.put(e)
        th = threading.Thread(target=produce, name="qube-cd-read", daemon=True)
        stop.thread = th
        th.start()
        try:
            while pos <= end:
                item = q.get()
                if item is None:
                    return
                if isinstance(item, Exception):
                    raise item
                piece = item[skip:skip + (end + 1 - pos)]
                skip = 0
                if not piece:
                    return
                yield piece
                pos += len(piece)
        finally:
            stop.set()

    _prefetching: set = set()

    def _prefetch_next(self):
        """Legge subito i primi secondi della traccia dopo (in un thread, con un accesso all'unità tutto
        suo): quando il lettore ci arriva li trova in memoria e parte senza attese, quasi senza pausa."""
        t = self.next_track
        if t is None:
            return
        key = (self.drive, t.lba, t.sectors)
        if key in self._heads or key in self._prefetching:
            return
        self._prefetching.add(key)
        verify, head_s = self.verify, self.HEAD_S

        def work():
            import cdaudio
            try:
                with cdaudio.CdReader(self.drive) as r:
                    block = r.max_read(t.lba)
                    if r.layout(t.lba) != cdaudio.SECTOR:
                        block = max(1, (block * cdaudio.SECTOR) // r.layout(t.lba) - 1)
                    n_total = min(t.sectors, head_s * 75)
                    jr = (WindowReader if verify else JitterReader)(r, t.lba, 0, t.sectors, block)
                    try:
                        import declick as fixer
                    except ImportError:
                        fixer = None
                    out, prev, done = bytearray(), b"", 0
                    while done < n_total:
                        n = min(cdaudio.CHUNK, n_total - done)
                        data = jr.read(n)
                        if fixer is not None:
                            try:
                                data, _ = fixer.repair_pcm(data, prev)
                            except Exception:         # noqa: BLE001
                                pass
                        prev = data
                        out += data
                        done += n
                    if len(self._heads) > 4:
                        self._heads.clear()
                    self._heads[key] = bytes(out)
                    log.info("CD %s: pronti i primi %d s della traccia %d", self.drive, head_s, t.number)
            except Exception as e:                    # noqa: BLE001
                log.info("CD %s: traccia %d non preparata in anticipo: %s", self.drive, t.number, e)
            finally:
                self._prefetching.discard(key)
        threading.Thread(target=work, name="qube-cd-next", daemon=True).start()

    def close(self):
        for stop in self._readers:                # prima si ferma chi legge, poi si chiude l'unità
            stop.set()
            th = getattr(stop, "thread", None)
            if th is not None and th is not threading.current_thread():
                th.join(2.0)
        self.reader.close()


class FilesSource(Source):
    """Più file letti uno dopo l'altro come un file unico (i VOB di un titolo del DVD)."""
    content_type = "video/mpeg"

    def __init__(self, paths: list):
        import os
        self.paths = [str(p) for p in paths]
        self.sizes = [os.path.getsize(p) for p in self.paths]
        self.size = sum(self.sizes)

    def iter_range(self, start, end):
        base = 0
        for path, size in zip(self.paths, self.sizes):
            if end < base:
                return
            if start < base + size:
                a = max(start, base) - base
                b = min(end, base + size - 1) - base
                with open(path, "rb") as f:
                    f.seek(a)
                    left = b - a + 1
                    while left > 0:
                        data = f.read(min(BLOCK, left))
                        if not data:
                            return
                        yield data
                        left -= len(data)
            base += size


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):          # niente stderr (nell'exe a finestra non esiste)
        pass

    def do_HEAD(self):
        self._serve(body=False)

    def do_GET(self):
        self._serve(body=True)

    def _serve(self, body: bool):
        srv = self.server
        parts = self.path.strip("/").split("/")
        factory = srv.routes.get(parts[1]) if len(parts) >= 2 and parts[0] == srv.token else None
        if factory is None:
            self.send_error(404)
            return
        try:
            src = factory()
        except Exception as e:
            log.warning("Disco: %s non leggibile: %s", self.path.split("/")[-1], e)
            self.send_error(503)
            return
        try:
            size = src.size
            start, end, partial = 0, size - 1, False
            rng = self.headers.get("Range", "")
            if rng.startswith("bytes="):
                a, _, b = rng[6:].split(",")[0].strip().partition("-")
                try:
                    if a:
                        start, end = int(a), (int(b) if b else size - 1)
                    elif b:                                   # ultimi N byte
                        start, end = max(0, size - int(b)), size - 1
                    partial = True
                except ValueError:
                    pass
                end = min(end, size - 1)
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
            self.send_response(206 if partial else 200)
            self.send_header("Content-Type", src.content_type)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if partial:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if not body:
                return
            for chunk in src.iter_range(start, end):
                self.wfile.write(chunk)
        except (ConnectionError, TimeoutError):
            pass                                              # il lettore ha chiuso (cambio brano, salto)
        except OSError as e:
            log.warning("Disco: lettura interrotta (%s): %s", self.path.split("/")[-1], e)
        finally:
            src.close()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


_server = None
_lock = threading.Lock()


def _get() -> _Server:
    global _server
    with _lock:
        if _server is None:
            srv = _Server(("127.0.0.1", 0), _Handler)
            srv.token = secrets.token_hex(8)
            srv.routes = {}
            threading.Thread(target=srv.serve_forever, name="qube-disc", daemon=True).start()
            log.info("Disco: lettura diretta pronta su 127.0.0.1:%d", srv.server_address[1])
            _server = srv
        return _server


def url(key: str, factory, name: str) -> str:
    """Indirizzo da dare al lettore per la sorgente creata da `factory()` (una per ogni richiesta)."""
    srv = _get()
    srv.routes[key] = factory
    return f"http://127.0.0.1:{srv.server_address[1]}/{srv.token}/{key}/{name}"


def cd_track_url(drive: str, number: int, speed: int = 1, mode: str = "verified") -> str:
    """mode: "verified" (letture ripetute a maggioranza + correzioni), "direct" (una lettura, nient'altro)."""
    if mode is True or mode is False:                 # vecchia firma (verify)
        mode = "verified" if mode else "direct"
    key = f"cd{drive[0].upper()}{number:02d}x{speed}{mode[0]}"
    return url(key, lambda: CdTrackSource(drive, number, speed, mode == "verified", direct=mode == "direct"),
               f"traccia-{number:02d}.wav")


def files_url(key: str, paths: list, name: str) -> str:
    return url(key, lambda: FilesSource(paths), name)


def stop():
    global _server
    with _lock:
        if _server is not None:
            try:
                _server.shutdown()
                _server.server_close()
            except Exception:
                pass
            _server = None
