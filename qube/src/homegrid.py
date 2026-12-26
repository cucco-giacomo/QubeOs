"""Home personalizzabile in stile Metro: riquadri e widget su una griglia, ognuno con la sua misura.

La disposizione è una lista in settings.home_layout: [{"ref": "...", "size": "2x1", "col": 3, "row": 0}, ...].
Ogni riquadro resta nella cella in cui l'hai messo (prima la posizione dipendeva dall'ordine: bastava un album
non ancora caricato per far scorrere tutti gli altri). Le voci senza posizione (disposizione predefinita,
riquadri appena aggiunti) vanno nel primo spazio libero. `None` = disposizione predefinita.

Riferimenti:
  w:hero       gioco in primo piano (in corso o l'ultimo avviato)
  w:all        tutti i giochi          w:music    musica / brano in riproduzione
  w:clock      orologio e data         w:weather  meteo
  w:tip        "Lo sapevi?"            w:suggest  gioco suggerito
  w:recent:N   un gioco recente (il prossimo non già presente)
  w:videos     video locali            w:tv       scheda TV
  game:<id>    album:<key>  mix  playlist:<id>  tvapp:<key>  perf:<id>   (fissati dalle altre schede)

I dischi (CD e DVD) non si fissano: quando ne inserisci uno prende il posto (e la misura) di un riquadro scelto
in modifica (settings.disc_slot, di base «Musica»): niente colonne aggiunte né spazi vuoti. Se quel riquadro
non c'è, prende il primo dopo il gioco in primo piano. Gli amici di Steam sono una scheda a sé.
"""
from __future__ import annotations

import uuid

from PySide6.QtCore import QDate, QRectF, Qt, QTime
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient

import icons
import theme
import tiles
from tiles import Tile

SIZES = ["1x1", "2x1", "2x2", "1x2"]
SIZE_NAMES = {"1x1": "piccolo", "2x1": "largo", "2x2": "grande", "1x2": "alto"}

# widget che si aggiungono da "Aggiungi un riquadro": ref, titolo, descrizione, icona, misura iniziale
WIDGETS = [
    ("w:hero", "Gioco in primo piano", "Il gioco in corso o l'ultimo avviato", "rocket", "2x2"),
    ("w:all", "Tutti i giochi", "Apre la libreria completa", "library", "1x1"),
    ("w:recent", "Gioco recente", "Uno dei giochi avviati di recente (si può aggiungere più volte)", "gamepad", "1x1"),
    ("w:suggest", "Gioco suggerito", "Un gioco della libreria da riscoprire", "trophy", "1x1"),
    ("w:music", "Musica", "Brano in riproduzione, con la copertina", "music", "2x1"),
    ("w:clock", "Orologio", "Ora e data", "clock", "1x1"),
    ("w:weather", "Meteo", "Il tempo di adesso", "sun", "1x1"),
    ("w:tip", "Lo sapevi?", "Suggerimenti su come usare Qube", "info", "1x1"),
    ("w:videos", "Video locali", "I video della cartella Video", "film", "1x1"),
    ("w:tv", "TV", "App di streaming, video e dischi", "tv", "1x1"),
]

# densità della Home: (righe al massimo, altezza minima e massima del riquadro in px a 4K)
DENSITIES = {"compact": (4, 110, 170), "normal": (3, 128, 230), "airy": (2, 190, 330)}
DENSITY_NAMES = {"compact": "Compatta", "normal": "Normale", "airy": "Ariosa"}


def default_layout(weather: bool = True) -> list[dict]:
    out = [{"ref": "w:hero", "size": "2x2"}, {"ref": "w:all", "size": "1x1"}, {"ref": "w:music", "size": "1x1"},
           {"ref": "w:suggest", "size": "1x1"}, {"ref": "w:tip", "size": "1x1"}]
    if weather:
        out.append({"ref": "w:weather", "size": "1x1"})
    out += [{"ref": f"w:recent:{i}", "size": "1x1"} for i in range(1, 8)]
    return out


def layout(settings) -> list[dict]:
    raw = getattr(settings, "home_layout", None)
    if not isinstance(raw, list):
        return default_layout(getattr(settings, "weather_enabled", True))
    out = []
    for e in raw:
        if isinstance(e, dict) and isinstance(e.get("ref"), str) and e.get("size") in SIZES:
            d = {"ref": e["ref"], "size": e["size"]}
            if isinstance(e.get("col"), int) and isinstance(e.get("row"), int) and e["col"] >= 0 and e["row"] >= 0:
                d["col"], d["row"] = e["col"], e["row"]
            out.append(d)
    return out


# --------------------------------------------------------------------------- posizioni sulla griglia

def _cells(c: int, r: int, cs: int, rs: int) -> set:
    return {(c + i, r + j) for i in range(cs) for j in range(rs)}


def _fits(occ: set, c: int, r: int, cs: int, rs: int, rows: int) -> bool:
    return c >= 0 and r >= 0 and r + rs <= rows and not (_cells(c, r, cs, rs) & occ)


def _first_free(occ: set, cs: int, rs: int, rows: int, start_col: int = 0) -> tuple[int, int]:
    col = max(0, start_col)
    while True:
        for r in range(rows - rs + 1):
            if _fits(occ, col, r, cs, rs, rows):
                return col, r
        col += 1


def _nearest_free(occ: set, c: int, r: int, cs: int, rs: int, rows: int,
                  prefer: set | None = None) -> tuple[int, int]:
    """Posto libero più vicino a (c, r); se `prefer` (celle appena liberate) ne contiene uno, quello."""
    width = max([x for x, _ in occ] + [c]) + cs + 2
    spots = [(x, y) for x in range(width + 1) for y in range(rows - rs + 1) if _fits(occ, x, y, cs, rs, rows)]
    if prefer:
        inside = [s for s in spots if _cells(s[0], s[1], cs, rs) <= prefer]
        if inside:
            spots = inside
    if not spots:
        return _first_free(occ, cs, rs, rows)
    return min(spots, key=lambda s: (abs(s[0] - c) + abs(s[1] - r) * 1.1, s[0], s[1]))


def place(entries: list[dict], rows: int) -> list[dict]:
    """Copia delle voci, tutte con una posizione valida per `rows` righe: le posizioni salvate restano, quelle
    fuori dalla griglia o sovrapposte vanno nel posto libero più vicino, le altre nel primo posto libero."""
    rows = max(1, rows)
    occ: set = set()
    out: list[dict] = [dict(e) for e in entries]
    later = []
    for e in out:
        cs, rs = span(e["size"])
        rs = min(rs, rows)
        if "col" in e and "row" in e:
            c, r = e["col"], min(e["row"], rows - rs)
            if not _fits(occ, c, r, cs, rs, rows):
                c, r = _nearest_free(occ, c, r, cs, rs, rows)
            e["col"], e["row"] = c, r
            occ |= _cells(c, r, cs, rs)
        else:
            later.append(e)
    for e in later:
        cs, rs = span(e["size"])
        rs = min(rs, rows)
        e["col"], e["row"] = _first_free(occ, cs, rs, rows)
        occ |= _cells(e["col"], e["row"], cs, rs)
    return out


def _occupied(entries: list[dict], rows: int, skip: str | None = None) -> set:
    occ: set = set()
    for e in entries:
        if e["ref"] != skip:
            cs, rs = span(e["size"])
            occ |= _cells(e["col"], e["row"], cs, min(rs, rows))
    return occ


def move(entries: list[dict], ref: str, dc: int, dr: int, rows: int) -> list[dict] | None:
    """Sposta di una cella il riquadro `ref`; quelli che occupano il nuovo posto si spostano nello spazio
    lasciato libero (o nel posto libero più vicino). None se non si può andare in quella direzione."""
    out = place(entries, rows)
    me = next((e for e in out if e["ref"] == ref), None)
    if me is None:
        return None
    cs, rs = span(me["size"])
    rs = min(rs, rows)
    c, r = me["col"] + dc, me["row"] + dr
    if c < 0 or r < 0 or r + rs > rows:
        return None
    old = _cells(me["col"], me["row"], cs, rs)
    new = _cells(c, r, cs, rs)
    me["col"], me["row"] = c, r
    hit = [e for e in out if e is not me and _cells(e["col"], e["row"], *_span_rows(e, rows)) & new]
    occ = _occupied([e for e in out if e not in hit], rows)
    freed = old - new
    for e in sorted(hit, key=lambda e: (e["col"], e["row"])):
        ecs, ers = _span_rows(e, rows)
        e["col"], e["row"] = _nearest_free(occ, e["col"] - dc, e["row"] - dr, ecs, ers, rows, prefer=freed)
        occ |= _cells(e["col"], e["row"], ecs, ers)
        freed -= occ
    return out


def resize(entries: list[dict], ref: str, size: str, rows: int) -> list[dict]:
    """Cambia la misura di `ref` restando nello stesso angolo; chi resta sotto si sposta lì vicino."""
    out = place(entries, rows)
    me = next((e for e in out if e["ref"] == ref), None)
    if me is None:
        return out
    me["size"] = size
    cs, rs = _span_rows(me, rows)
    me["row"] = min(me["row"], rows - rs)
    new = _cells(me["col"], me["row"], cs, rs)
    hit = [e for e in out if e is not me and _cells(e["col"], e["row"], *_span_rows(e, rows)) & new]
    occ = _occupied([e for e in out if e not in hit], rows)
    for e in sorted(hit, key=lambda e: (e["col"], e["row"])):
        ecs, ers = _span_rows(e, rows)
        e["col"], e["row"] = _nearest_free(occ, e["col"], e["row"], ecs, ers, rows)
        occ |= _cells(e["col"], e["row"], ecs, ers)
    return out


def compact(entries: list[dict], rows: int) -> list[dict]:
    """Toglie i buchi: rimette i riquadri nell'ordine in cui compaiono (colonna dopo colonna)."""
    out = sorted(place(entries, rows), key=lambda e: (e["col"], e["row"]))
    for e in out:
        e.pop("col", None)
        e.pop("row", None)
    return place(out, rows)


def _span_rows(e: dict, rows: int) -> tuple[int, int]:
    cs, rs = span(e["size"])
    return cs, min(rs, rows)


def new_ref(ref: str) -> str:
    return f"w:recent:{uuid.uuid4().hex[:6]}" if ref == "w:recent" else ref


def span(size: str) -> tuple[int, int]:
    c, r = size.split("x")
    return int(c), int(r)


def pack(items: list[Tile], rows: int) -> list[Tile]:
    """Dispone tessere di misure diverse colonna per colonna, nel primo spazio libero (come Metro)."""
    occ: set = set()
    for t in items:
        t.rs = max(1, min(t.rs, rows))
        col = 0
        while True:
            spot = next((r for r in range(rows - t.rs + 1)
                         if not any((col + i, r + j) in occ for i in range(t.cs) for j in range(t.rs))), None)
            if spot is not None:
                t.col, t.row = col, spot
                occ |= {(col + i, spot + j) for i in range(t.cs) for j in range(t.rs)}
                break
            col += 1
    return items


def ref_for(tile: Tile) -> str | None:
    """Riferimento con cui una tessera (di qualsiasi scheda) si fissa nella Home; None = non si può."""
    ref = getattr(tile, "ref", None)
    if ref:
        return ref
    k = tile.kind
    if k in ("game", "feature") and tile.game is not None and not tile.key.startswith(("run-", "sugg-")):
        return f"game:{tile.game.id}"
    if k == "album" and tile.data is not None:
        return f"album:{tile.data.key}"
    if k == "mix":
        return "mix"
    if k == "playlist" and tile.data:
        return f"playlist:{tile.data}"
    if k == "tvapp" and tile.data is not None:
        return f"tvapp:{tile.data.key}"
    if tile.key == "tv-videos":
        return "w:videos"
    if k in ("perfgame", "perflive") and tile.game is not None:
        return f"perf:{tile.game.id}"
    return {"weather": "w:weather", "tip": "w:tip", "music": "w:music"}.get(k) or \
        ("w:all" if tile.key == "all" else None)


def is_disc(tile: Tile) -> bool:
    return tile.kind == "tvdisc" and tile.key != "tv-videos" or tile.key.startswith(("home-cd-", "home-dvd-"))


# --------------------------------------------------------------------------- costruzione

class Context:
    """Quello che serve per costruire la Home, calcolato una volta per ogni ricostruzione."""

    def __init__(self, dash):
        from widgets import in_all, most_recent
        import suggest
        import bigpicture
        self.dash = dash
        ctl = dash.ctl
        self.ctl = ctl
        self.settings = ctl.settings
        from widgets import group_minecraft
        self.games = group_minecraft(list(dash.store.games))      # le istanze di Minecraft: una voce sola
        self.all_games = [g for g in self.games if in_all(g)]   # senza i pacchetti di Minecraft
        played = most_recent(self.games)
        self.played = played
        hero = played or (max(self.all_games, key=lambda g: g.added) if self.all_games else None)
        s = ctl.session
        self.session = s
        self.running = s.game if s is not None and s.active else None
        if self.running is not None:
            hero = dash.store.find(self.running.id) or self.running
        self.hero = hero
        self.sugg = suggest.suggest_game(self.all_games, {hero.id} if hero else set())
        self.tip = suggest.TIPS[dash.tip_index % len(suggest.TIPS)]
        self.music_tab = bigpicture.TAB_KEYS.index("music")
        self.tv_tab = bigpicture.TAB_KEYS.index("tv")
        mon = getattr(ctl, "discs", None)
        self.dvd = mon.video_disc() if mon is not None else None
        self.cd = mon.music_disc() if mon is not None else None

    def recent_pool(self, pinned_games: set) -> list:
        skip = set(pinned_games)
        if self.hero is not None:
            skip.add(self.hero.id)
        if self.sugg is not None:
            skip.add(self.sugg[0].id)
        recent = sorted((g for g in self.games if g.last_played and g.id not in skip), key=lambda g: -g.last_played)
        fill = sorted((g for g in self.all_games if not g.last_played and g.id not in skip), key=lambda g: -g.added)
        return recent + fill


def build(ctx: Context, entries: list[dict], rows: int, edit: bool = False) -> list[Tile]:
    """Tessere della Home, ognuna nella sua cella. Un riquadro che adesso non si può mostrare (album con la
    musica ancora da leggere, gioco disinstallato…) lascia il suo spazio vuoto: gli altri non si spostano."""
    rows = max(1, rows)
    placed = place(entries, rows)
    pinned_games = {e["ref"].split(":", 1)[1] for e in placed if e["ref"].startswith("game:")}
    pool = iter(ctx.recent_pool(pinned_games))
    out: list[Tile] = []
    hero = None
    for e in placed:
        ref, size = e["ref"], e["size"]
        cs, rs = span(size)
        t = _resolve(ctx, ref, cs, rs, pool)
        if t is None:
            if not edit:
                continue
            t = Tile(f"miss-{ref}", "action", title=_missing_title(ref), subtitle="Non disponibile adesso",
                     icon="info", action=lambda: None)
        t.cs, t.rs = cs, min(rs, rows)
        t.col, t.row = e["col"], e["row"]
        t.ref = ref
        out.append(t)
        if ref == "w:hero":
            hero = t
    slot = getattr(ctx.settings, "disc_slot", "w:music") if getattr(ctx, "settings", None) is not None else "w:music"
    hosts = disc_hosts(out, slot)
    if edit:
        if hosts:
            hosts[0].disc_host = True          # in modifica: si vede dove comparirà il disco
    else:
        extras = _extras(ctx)
        if extras:
            if hosts:
                # il disco prende il posto e la misura del riquadro scelto: niente spazi vuoti
                for disc, host in zip(extras, hosts):
                    disc.col, disc.row, disc.cs, disc.rs = host.col, host.row, host.cs, host.rs
                    disc.host = host                   # per il menu "Il disco compare al posto di"
                    out.remove(host)
                    out.append(disc)
                left = extras[len(hosts):]
            else:
                left = extras
            if left:
                _insert_band(out, left, rows, hero.col + hero.cs if hero is not None else 0)
    for t in out:
        if not hasattr(t, "ref"):
            t.ref = None
    return out


def disc_hosts(out: list[Tile], slot: str) -> list[Tile]:
    """Riquadri al cui posto compaiono i dischi: quello scelto, poi i primi dopo il gioco in primo piano."""
    order = sorted((t for t in out if getattr(t, "ref", None) not in (None, "w:hero")), key=lambda t: (t.col, t.row))
    first = [t for t in order if t.ref == slot][:1]
    return first + [t for t in order if t not in first][:1]


def _insert_band(tiles_: list[Tile], extras: list[Tile], rows: int, at: int) -> None:
    """Le tessere automatiche (dischi, "Chiudi gioco") entrano in colonne aggiunte subito dopo il gioco in
    primo piano: quello che c'è dopo scorre a destra tutto insieme, senza cambiare disposizione."""
    width = max(t.cs for t in extras)
    while True:
        occ: set = set()
        for t in tiles_:
            c = t.col + width if t.col >= at else t.col
            occ |= _cells(c, t.row, t.cs, t.rs)
        spots, ok = [], True
        for t in extras:
            t.rs = min(t.rs, rows)
            spot = next(((c, r) for c in range(at, at + width - t.cs + 1) for r in range(rows - t.rs + 1)
                         if _fits(occ, c, r, t.cs, t.rs, rows)), None)
            if spot is None:
                ok = False
                break
            spots.append(spot)
            occ |= _cells(spot[0], spot[1], t.cs, t.rs)
        if ok:
            break
        width += 1
    for t in tiles_:
        if t.col >= at:
            t.col += width
    for t, (c, r) in zip(extras, spots):
        t.col, t.row = c, r
    tiles_.extend(extras)


def _missing_title(ref: str) -> str:
    kind = ref.split(":", 1)[0]
    return {"game": "Gioco non trovato", "album": "Album non trovato", "playlist": "Playlist non trovata",
            "tvapp": "App non trovata", "perf": "Prestazioni non disponibili", "mix": "Mix non ancora pronto"}.get(
        kind, next((w[1] for w in WIDGETS if ref.startswith(w[0])), ref))


def _extras(ctx: Context) -> list[Tile]:
    """Tessere automatiche (non si spostano né si fissano): DVD e CD inseriti. (Il gioco in corso si chiude dalle
    opzioni del suo riquadro o dal menu laterale: niente colonna in più.)"""
    dash, out = ctx.dash, []
    dvd = ctx.dvd
    if dvd is not None and (dvd.protected or dvd.titles):
        import tvui  # noqa: F401 - disegno dei riquadri dei dischi
        facts = "  ·  ".join(x for x in (dvd.year, dvd.genre) if x)
        sub = "Guarda il DVD" + (f"  ·  {facts}" if facts else "")
        if dvd.protected:
            act = lambda: dash.window().play_dvd_protected(dvd)
        else:
            main_title = dvd.titles[0]
            act = lambda: dash.window().play_dvd(dvd, main_title)
        out.append(Tile(f"home-dvd-{dvd.disc_id}", "tvdisc", data=dvd.cover, title=dvd.title, icon="play",
                        subtitle=sub, badge="DVD", action=act, cs=2))
    cd = ctx.cd
    if cd is not None:
        import tvui  # noqa: F401,F811
        artist = getattr(cd, "artist", "")
        name = cd.label if getattr(cd, "kind", "audio") == "audio" else cd.title
        out.append(Tile(f"home-cd-{cd.disc_id}", "tvdisc", data=getattr(cd, "cover", ""), title=name,
                        icon="disc", badge="CD", subtitle="Ascolta il CD" + (f"  ·  {artist}" if artist else ""),
                        action=lambda: dash.window().open_disc_music(cd), cs=2))
    for t in out:
        t.ref = None
    return out


def _resolve(ctx: Context, ref: str, cs: int, rs: int, pool) -> Tile | None:
    dash, ctl = ctx.dash, ctx.ctl
    big = cs >= 2 and rs >= 2
    if ref == "w:hero":
        g = ctx.hero
        if g is None:
            return Tile("empty", "action", title="La libreria è vuota", subtitle="Aggiungi i tuoi giochi",
                        icon="plus", action=lambda: dash.open_settings.emit("games"))
        if ctx.running is not None:
            s = ctx.session
            return Tile(f"run-{g.id}", "feature" if big or cs >= 2 else "game", g,
                        subtitle="In pausa" if s.suspended else "In esecuzione", badge="In corso",
                        action=dash.resume_game.emit)
        return Tile(g.id, "feature" if cs >= 2 else "game", g,
                    subtitle="Ultimo gioco" if ctx.played else "Aggiunto di recente",
                    badge="Ultimo gioco" if ctx.played else "")
    if ref == "w:all":
        return Tile("all", "action", title="Tutti i giochi", subtitle=f"{len(ctx.all_games)}", icon="library",
                    action=dash._show_all)
    if ref == "w:music":
        cur = dash.player.current() if dash.player.available else None
        return Tile("music", "music", title="Musica", icon="music", image=(cur.cover or "") if cur else "",
                    action=lambda: dash.set_tab(ctx.music_tab))
    if ref == "w:clock":
        return Tile("clock", "clock", title="Orologio")
    if ref == "w:weather":
        if not ctl.settings.weather_enabled:
            return None
        import weatherui  # noqa: F401
        return Tile("weather", "weather", title="Meteo", data=ctl.weather, action=dash.open_weather.emit)
    if ref == "w:tip":
        return Tile("tip", "tip", title=ctx.tip, subtitle="Lo sapevi?", icon="info", action=dash.next_tip)
    if ref == "w:suggest":
        if ctx.sugg is None:
            return None
        g, why = ctx.sugg
        return Tile(f"sugg-{g.id}", "feature" if big else "game", g, subtitle=why if not big else "Suggerito",
                    badge="Suggerito")
    if ref.startswith("w:recent"):
        g = next(pool, None)
        if g is None:
            return None
        return Tile(f"recent-{g.id}", "feature" if big else "game", g, subtitle="Recente")
    if ref == "w:tv":
        return Tile("w-tv", "action", title="TV", subtitle="App, video e dischi", icon="tv",
                    action=lambda: dash.set_tab(ctx.tv_tab))
    if ref == "w:videos":
        import tvui
        import videosui
        videos = list(ctl.videos.videos)
        thumb = next((str(videosui.thumb_path(p, sz)) for p, _, sz, _ in videos[:12]
                      if videosui.thumb_path(p, sz).exists()), "")
        sub = f"{len(videos)} video  ·  {tvui._size(sum(v[2] for v in videos))}" if videos else "Nessun video"
        return Tile("pin-videos", "tvdisc", data=thumb, title="Video locali", icon="film", subtitle=sub,
                    action=lambda: dash.window().open_local_videos())
    kind, _, key = ref.partition(":")
    if kind == "game":
        g = dash.store.find(key)
        if g is None:
            return None
        return Tile(f"pin-{g.id}", "feature" if big else "game", g, subtitle="Preferito")
    pl = dash.player
    if kind == "album":
        a = next((a for a in pl.albums if a.key == key), None)
        if a is None:
            return None
        cur = pl.current()
        return Tile(f"pin-album-{key}", "album", title=a.title, subtitle=a.artist + (f"  ·  {a.year}" if a.year else ""),
                    image=a.cover, data=a, action=lambda: dash.open_album.emit(a),
                    badge="In riproduzione" if cur and not cur.cd and cur.album_key == a.key else "")
    if ref == "mix":
        rec = pl.recommendation() if pl.albums else None
        if rec is None:
            return None

        def play_mix():
            if rec.tracks:
                pl.play_queue(rec.tracks, 0)
        return Tile("pin-mix", "mix", title=rec.title, subtitle=rec.subtitle,
                    images=tuple((a.cover, a.title, a.artist) for a in rec.albums[:4]), data=rec, action=play_mix)
    if kind == "playlist":
        p = next((p for p in pl.playlists.items if p.get("id") == key), None)
        if p is None:
            return None
        lib = {t.path: t for t in pl.library}
        covers = []
        for path in p["tracks"]:
            t = lib.get(path)
            if t is not None and (t.cover, t.album, t.display_artist) not in covers:
                covers.append((t.cover, t.album, t.display_artist))
            if len(covers) >= 4:
                break
        n = len(p["tracks"])
        return Tile(f"pin-pl-{key}", "playlist", title=p["name"], subtitle=f"{n} {'brano' if n == 1 else 'brani'}",
                    images=tuple(covers), data=key, action=lambda: dash.open_playlist.emit(key))
    if kind == "tvapp":
        import tvapps
        import tvui  # noqa: F401
        a = next((a for a in tvapps.apps(ctl.settings) if a.key == key), None)
        if a is None:
            return None
        running = ctl.tv.is_running(a.key)
        return Tile(f"pin-app-{key}", "tvapp", title=a.name, data=a, badge="Aperta" if running else "",
                    subtitle="In esecuzione" if running else "App TV",
                    action=lambda: dash.window().open_tv_app(a))
    if kind == "perf":
        import perf
        import perfui  # noqa: F401
        g = dash.store.find(key)
        agg = perf.game_summary(key) if g is not None else None
        if agg is None:
            return None
        return Tile(f"pin-perf-{key}", "perfgame", g, title=g.name, data=agg)
    return None


# --------------------------------------------------------------------------- widget: orologio

def paint_clock(p, r: QRectF, tile: Tile, hovered: bool, lp: int, dpr: float):
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, theme.qcolor(theme.SURFACE_3, 245))
    g.setColorAt(1, theme.qcolor(theme.SURFACE_2, 245))
    p.fillRect(r, g)
    glow = QLinearGradient(r.topLeft(), r.bottomLeft())
    a = QColor(theme.ACCENT)
    a.setAlpha(70)
    glow.setColorAt(0, a)
    glow.setColorAt(1, QColor(0, 0, 0, 0))
    p.fillRect(r, glow)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 16))
    m = lp * 1.0
    import i18n
    loc = i18n.locale()
    now = QTime.currentTime().toString("HH:mm")
    day = loc.toString(QDate.currentDate(), "dddd").capitalize()
    date = loc.toString(QDate.currentDate(), "d MMMM yyyy")
    size = min(r.height() * 0.42, r.width() * 0.28)
    tf = theme.font_px(max(8, int(size)), QFont.Bold)
    sf = theme.font_px(int(lp * 0.95), QFont.DemiBold)
    df = theme.font_px(int(lp * 0.8))
    th, sh, dh = QFontMetrics(tf).height(), QFontMetrics(sf).height(), QFontMetrics(df).height()
    p.setPen(QColor(theme.TEXT))
    p.setFont(tf)
    top = r.bottom() - m * 0.8 - dh - sh - th
    p.drawText(QRectF(r.x() + m, top, r.width() - 2 * m, th), Qt.AlignLeft | Qt.AlignVCenter, now)
    p.setFont(sf)
    p.setPen(QColor(theme.ACCENT_HOVER))
    p.drawText(QRectF(r.x() + m, top + th, r.width() - 2 * m, sh), Qt.AlignLeft | Qt.AlignVCenter, day)
    p.setFont(df)
    p.setPen(QColor(theme.MUTED))
    p.drawText(QRectF(r.x() + m, top + th + sh, r.width() - 2 * m, dh), Qt.AlignLeft | Qt.AlignVCenter, date)
    s = lp * 1.3
    p.drawPixmap(QRectF(r.x() + m, r.y() + m * 0.9, s, s).toRect(), icons.pixmap("clock", theme.ACCENT_HOVER, int(s)))


tiles.PAINTERS["clock"] = paint_clock
