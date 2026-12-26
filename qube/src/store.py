"""Libreria condivisa tra finestra normale e Big Picture: modifiche, salvataggio e avvio dei giochi."""
import threading
from pathlib import Path
import time

from PySide6.QtCore import QObject, Signal

import launcher
import log
import library
from library import Game


class GameStore(QObject):
    changed = Signal(str)        # la lista è cambiata; argomento: id da selezionare ("" = nessuno)
    updated = Signal(object)     # un singolo gioco è cambiato (es. ultimo avvio)
    error = Signal(str, str)     # titolo, messaggio
    progress = Signal(str)       # messaggi durante l'avvio (es. cambio account Steam)
    launched = Signal(object, list)   # gioco, cartelle del gioco (per trovarne le finestre)
    import_done = Signal(object)      # {negozio: (nuovi, trovati) | None se il negozio non è installato}
    _found = Signal(object)           # dal thread di ricerca al thread dell'interfaccia
    _art = Signal(str, str)           # id del gioco, esito della ricerca delle immagini
    _art_end = Signal()
    _capsules = Signal()              # immagini per le schede grandi arrivate (dal thread)
    art_found = Signal(str)           # immagini trovate online per il gioco: qView chiede se applicarle

    def __init__(self, parent=None):
        super().__init__(parent)
        self.games: list[Game] = library.load()
        self._last_launch: dict[str, float] = {}
        self._save_timer = None
        self.importing = False
        self._art_running = False
        self._found.connect(self._import_finished)
        self._art.connect(self._art_result)
        self._art_end.connect(self._art_finished)
        self._capsules.connect(self._capsules_arrived)
        self.art_pending: list[str] = []

    def find(self, game_id: str) -> Game | None:
        return next((g for g in self.games if g.id == game_id), None)

    def save(self) -> None:
        """Salva la libreria: i salvataggi ravvicinati si uniscono e il file si scrive in un altro thread."""
        if self._save_timer is None:
            from PySide6.QtCore import QTimer
            self._save_timer = QTimer(self, singleShot=True, interval=400, timeout=self._write)
        self._save_timer.start()

    def _write(self) -> None:
        import workers
        data = library.snapshot(self.games)             # copia fatta qui: il thread non tocca i Game
        seq = library.next_seq()

        def fail(e):
            self.error.emit("Qube", f"Impossibile salvare la libreria:\n{e}")
        workers.run(lambda: library.write(data, seq), fail=fail)

    def flush(self) -> None:
        """Salvataggio immediato (uscita da Qube)."""
        if self._save_timer is not None and self._save_timer.isActive():
            self._save_timer.stop()
            try:
                library.write(library.snapshot(self.games), library.next_seq())
            except OSError as e:
                log.error("Libreria non salvata all'uscita: %s", e)

    def add(self, *games: Game) -> None:
        now = time.time()
        for g in games:
            g.added = g.added or now
        self.games.extend(games)
        self.save()
        self.changed.emit(games[0].id if games else "")

    def find_by_exe(self, path: str, skip_id: str = "") -> Game | None:
        """Il gioco che ha già questo eseguibile: stesso file, o file dentro la sua cartella d'installazione."""
        try:
            want = str(Path(path).resolve()).casefold()
        except OSError:
            want = str(path).casefold()
        for g in self.games:
            if g.id == skip_id:
                continue
            if g.exe and str(Path(g.exe)).casefold() in (want, str(path).casefold()):
                return g
            if g.install_dir and g.platform != "manual":
                d = str(Path(g.install_dir)).casefold().rstrip("\\/")
                if d and any(w.startswith(d + "\\") or w.startswith(d + "/") for w in (want, str(Path(path)).casefold())):
                    return g
        return None

    def drop_duplicates(self) -> list[str]:
        """Toglie i giochi aggiunti a mano che sono già in libreria da un negozio (stesso eseguibile o file dentro
        la cartella del gioco del negozio, o stesso gioco di Steam). Tiene quello del negozio, con le sue immagini."""
        gone = []
        for g in list(self.games):
            if g.platform != "manual" or not g.exe:
                continue
            other = self.find_by_exe(g.exe, skip_id=g.id)
            if other is None and g.steam_appid:
                other = next((x for x in self.games if x.platform == "steam" and x.steam_appid == g.steam_appid), None)
            if other is not None and (other.platform != "manual" or other.id in {x.id for x in self.games[:self.games.index(g)]}):
                other.last_played = max(other.last_played, g.last_played)
                other.play_count += g.play_count
                self.games = [x for x in self.games if x.id != g.id]
                gone.append(g.name)
                log.info("Libreria: «%s» aggiunto a mano è già «%s» (%s): tolto il doppione", g.name, other.name,
                         other.platform)
        if gone:
            self.save()
            self.changed.emit("")
        return gone

    def update(self, game: Game) -> None:
        self.games = [game if g.id == game.id else g for g in self.games]
        self.save()
        self.changed.emit(game.id)

    def remove(self, game: Game, select_id: str = "") -> None:
        self.games = [g for g in self.games if g.id != game.id]
        self.save()
        self.changed.emit(select_id)

    def launch(self, game: Game, account: str | None = None) -> bool:
        """Avvia il gioco in un thread. False se era appena stato avviato (doppio clic).
        `account`: account Steam scelto adesso (None = quello impostato nel gioco)."""
        now = time.time()
        if now - self._last_launch.get(game.id, 0) < 3:
            return False
        self._last_launch[game.id] = now
        game.last_played = now
        game.play_count += 1
        self.save()
        self.updated.emit(game)

        def work():
            try:
                folders = launcher.launch(game, self.progress.emit, account=account)
                self.launched.emit(game, folders)
            except Exception as e:
                log.error("Avvio di %r fallito: %s", game.name, e)
                self.error.emit("Errore di avvio", f"«{game.name}» non è stato avviato.\n\n{e}")

        threading.Thread(target=work, daemon=True).start()
        return True

    # ------------------------------------------------------------------ importazione dai negozi
    def import_installed(self) -> bool:
        """Cerca i giochi installati da Steam e dagli altri negozi (in un thread). Fine: import_done."""
        if self.importing:
            return False
        self.importing = True

        def work():
            import steam
            import stores
            found: dict = {}
            try:
                found["steam"] = steam.installed_games() if steam.steam_root() else None
            except Exception as e:
                log.warning("Importazione da Steam non riuscita: %s", e)
                found["steam"] = []
            found.update(stores.installed_games())
            s = getattr(self.parent(), "settings", None)
            if s is not None and not getattr(s, "retroarch_import", True):
                found.pop("retroarch", None)                # giochi di RetroArch non voluti in libreria
            self._found.emit(found)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _import_finished(self, found: dict):
        import stores
        self.importing = False
        by_key = {stores.identity(g): g for g in self.games}
        new, summary, touched = [], {}, False
        for store, games in found.items():
            if games is None:
                summary[store] = None
                continue
            n = 0
            for g in games:
                key = stores.identity(g)
                old = by_key.get(key)
                if old is not None:
                    # già in libreria: si aggiornano solo i dati del negozio (cartella spostata, nuovo indirizzo)
                    for attr in ("install_dir", "launch_uri"):
                        if getattr(g, attr) and getattr(old, attr) != getattr(g, attr):
                            setattr(old, attr, getattr(g, attr))
                            touched = True
                    continue
                by_key[key] = g
                new.append(g)
                n += 1
            summary[store] = (n, len(games))
        if new:
            self.add(*new)
        elif touched:
            self.save()
        self.drop_duplicates()
        log.info("Importazione: %s", {k: v for k, v in summary.items()})
        self.import_done.emit(summary)
        self.fetch_art()

    @staticmethod
    def import_message(summary: dict) -> str:
        from widgets import PLATFORM_NAME
        new = sum(v[0] for v in summary.values() if v)
        parts = [f"{PLATFORM_NAME.get(k, k)} {v[0]}" for k, v in summary.items() if v and v[0]]
        seen = [f"{PLATFORM_NAME.get(k, k)} {v[1]}" for k, v in summary.items() if v and v[1]]
        if new:
            head = f"{new} {'nuovo gioco importato' if new == 1 else 'nuovi giochi importati'} ({', '.join(parts)})"
        elif seen:
            head = "Nessun nuovo gioco: la libreria è già aggiornata"
        else:
            return "Nessun gioco installato trovato (Steam, Epic Games, Riot Games, GOG, Ubisoft Connect, EA app)"
        return head + (f"  ·  trovati: {', '.join(seen)}" if seen else "")

    ART_RETRY = 14 * 86400            # «più tardi» / non trovato: si riprova dopo due settimane

    def art_candidates(self) -> list:
        """Giochi senza immagini proprie per cui ha senso cercarle online."""
        import storeart
        now = time.time()
        return [g for g in self.games
                if g.platform not in ("steam", "minecraft", "retroarch") and not g.art_never
                and not (g.cover or g.cover_wide or g.background)
                and not storeart.cached(g.id, "header") and not storeart.cached(g.id, "cover")
                and now - (g.art_checked or 0) > self.ART_RETRY]

    def fetch_art(self) -> None:
        """Cerca online (vetrina di Steam) le immagini dei giochi che non le hanno e le propone: si applicano
        solo se l'utente dice di sì, guardando l'anteprima (vedi art_found)."""
        import storeart
        storeart.fetch_capsules(list(self.games), done=self._capsules.emit)   # schede grandi: sempre
        if any(g.platform == "minecraft" for g in self.games):
            storeart.fetch_minecraft_logo(done=self._capsules.emit)          # logo di Minecraft (non incluso)
        if not getattr(self, "art_scan", True):
            return
        for g in self.games:                              # proposte rimaste dall'ultima volta
            if storeart.has_proposal(g.id) and not g.art_never and g.id not in self.art_pending:
                self.art_pending.append(g.id)
                self.art_found.emit(g.id)
        todo = [g for g in self.art_candidates() if g.id not in self.art_pending]
        if not todo or self._art_running:
            return
        self._art_running = True

        def work():
            for g in todo:
                try:
                    res = storeart.fetch(g, storeart.proposal_dir(g.id))
                except Exception as e:
                    log.warning("Immagini di «%s»: %s", g.name, e)
                    res = "error"
                self._art.emit(g.id, res)
                if res == "error":
                    break                       # niente rete: si riprova al prossimo avvio
            self._art_end.emit()
        threading.Thread(target=work, daemon=True).start()

    def _capsules_arrived(self):
        import covers
        covers.clear_cache()
        covers.events().changed.emit()

    def _art_result(self, gid: str, res: str):
        g = self.find(gid)
        if g is None:
            return
        if res == "none":
            g.art_checked = time.time()
            self._art_dirty = True
        elif res == "ok" and gid not in self.art_pending:
            self.art_pending.append(gid)
            self.art_found.emit(gid)

    def _art_finished(self):
        self._art_running = False
        if getattr(self, "_art_dirty", False):
            self._art_dirty = False
            self.save()

    def answer_art(self, gid: str, answer: str) -> None:
        """Risposta alla proposta: "applica", "dopo" (si richiede tra due settimane), "mai"."""
        import covers
        import storeart
        g = self.find(gid)
        if gid in self.art_pending:
            self.art_pending.remove(gid)
        if g is None:
            storeart.discard_proposal(gid)
            return
        if answer == "applica":
            storeart.accept_proposal(gid)
            covers.clear_cache()
            self.updated.emit(g)
        else:
            storeart.discard_proposal(gid)
            g.art_never = answer == "mai"
        g.art_checked = time.time()
        self.save()
        self.changed.emit(gid if answer == "applica" else "")

    # ------------------------------------------------------------------ Minecraft (istanze di Prism)
    def sync_minecraft(self, found: list) -> None:
        """Le istanze di Prism sono giochi della libreria: aggiunge le nuove, aggiorna i nomi, toglie quelle
        cancellate in Prism (tutte, se Prism non c'è più). I client (Lunar, Badlion…) si aggiungono solo con
        «Importa giochi» e si tolgono quando non sono più installati."""
        import stores
        want = {stores.identity(g): g for g in found if g.store_id.startswith("prism:")}
        clients = {g.store_id for g in found if g.store_id.startswith("client:")}
        changed, select = False, ""
        keep = []
        for g in self.games:
            if g.platform == "minecraft" and g.store_id.startswith("client:") and g.store_id not in clients:
                changed = True                       # launcher disinstallato: niente Minecraft senza launcher
                log.info("Minecraft: «%s» non è più installato, tolto dalla libreria", g.name)
                continue
            if g.platform == "minecraft" and g.store_id.startswith("prism:"):
                key = stores.identity(g)
                if key not in want:
                    changed = True
                    log.info("Minecraft: «%s» non c'è più in Prism, tolto dalla libreria", g.name)
                    continue
                new = want.pop(key)
                if new.name != g.name or new.install_dir != g.install_dir:
                    g.name, g.install_dir = new.name, new.install_dir
                    changed = True
            keep.append(g)
        now = time.time()
        for g in want.values():
            g.added = now
            keep.append(g)
            select = g.id
            changed = True
            log.info("Minecraft: «%s» aggiunto alla libreria", g.name)
        if changed:
            self.games = keep
            self.save()
            self.changed.emit(select)
