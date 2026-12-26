"""Immagini per i giochi senza copertina (Epic, GOG, Ubisoft, EA, giochi aggiunti a mano…), prese dalla vetrina di Steam.

Molti giochi sono anche su Steam: si cerca il nome nella vetrina pubblica (nessun account, nessuna chiave)
e, se il nome corrisponde, si scaricano copertina verticale, copertina orizzontale, sfondo e logo in
~/.local/share/qube/art/<id del gioco>\\. I giochi che su Steam non ci sono (Valorant, Fortnite…) tengono la
copertina disegnata da Qube. Le immagini scelte a mano nelle impostazioni del gioco hanno sempre la precedenza.

Niente viene applicato da solo: si scarica in art\\<id>\\proposta\\, qView mostra l'anteprima e chiede.
«Applica» le sposta accanto (dove le legge covers), «Non chiedere più» le cancella e lo segna nel gioco.
"""
from __future__ import annotations

import difflib
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

import log
from library import data_dir

KINDS = {"cover": "cover.jpg", "header": "header.jpg", "hero": "hero.jpg", "logo": "logo.png",
         "capsule": "capsule.jpg"}       # capsule: orizzontale 616x353, la misura delle schede grandi
_CDN = ["https://shared.akamai.steamstatic.com/store_item_assets/", "https://cdn.akamai.steamstatic.com/"]
_LEGACY = {"cover": ["library_600x900_2x.jpg", "library_600x900.jpg"], "header": ["header.jpg"],
           "hero": ["library_hero.jpg"], "logo": ["logo.png"], "capsule": ["capsule_616x353.jpg"]}
_ASSET_KEYS = {"cover": ["library_capsule_2x", "library_capsule"], "header": ["header"],
               "hero": ["library_hero_2x", "library_hero"], "capsule": ["main_capsule"]}


def art_dir(game_id: str) -> Path:
    return data_dir() / "art" / game_id


def cached(game_id: str, kind: str) -> Path | None:
    """Immagine già scaricata per il gioco (None se non c'è)."""
    if not game_id or kind not in KINDS:
        return None
    p = art_dir(game_id) / KINDS[kind]
    import covers
    return p if covers.exists(p) else None


def norm(name: str) -> str:
    s = name.casefold().replace("&", " and ")
    s = re.sub(r"[™®©:'’\-–—_.,!?()\[\]]", " ", s)
    s = re.sub(r"\b(the|edition|game of the year|goty|definitive|remastered|standard)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9",
         "x": "10", "xi": "11", "xii": "12", "xiii": "13"}
ABBREV = {"gta": "grand theft auto", "cod": "call of duty", "rdr": "red dead redemption", "nfs": "need for speed",
          "ac": "assassins creed", "bf": "battlefield", "mw": "modern warfare"}


def _tokens(name: str) -> list[str]:
    """Parole del nome confrontabili: numeri romani come cifre («V» = «5»), «GTA5» = «grand theft auto 5»."""
    out = []
    for t in norm(name).split():
        m = re.fullmatch(r"([a-z]+)(\d+)", t)            # «gta5», «mw2»
        parts = [m.group(1), m.group(2)] if m and m.group(1) in ABBREV else [t]
        for x in parts:
            x = ABBREV.get(x, x)
            out.extend(ROMAN.get(y, y) for y in x.split())
    return out


def match_score(want: str, got: str) -> float:
    """Quanto il nome trovato `got` è il gioco cercato `want` (0–1). Ogni parola cercata deve esserci intera:
    «Grand Theft Auto V» non è «Grand Theft Auto: Vice City» (manca il 5), ed è «Grand Theft Auto V Enhanced».
    Un numero diverso (seguito, capitolo) esclude il risultato."""
    year = re.compile(r"(19|20)\d\d")
    a = [t for t in _tokens(want) if not year.fullmatch(t)]     # l'anno nel nome della cartella non conta
    b = [t for t in _tokens(got) if not year.fullmatch(t)]
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    nums_a = [t for t in a if t.isdigit() and len(t) < 4]
    nums_b = [t for t in b if t.isdigit() and len(t) < 4]
    if set(nums_a) != set(nums_b):
        return 0.3 * difflib.SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
    rest = list(b)
    hit = 0
    for t in a:
        same = next((x for x in rest if x == t or (len(t) >= 5 and difflib.SequenceMatcher(None, x, t).ratio() >= 0.85)), None)
        if same is not None:
            rest.remove(same)
            hit += 1
    if hit < len(a):                                       # una parola cercata manca: probabilmente un altro gioco
        return 0.7 * hit / len(a)
    return 0.9 + 0.1 * len(a) / len(b)                     # tutte presenti: meglio con meno parole in più


def _get(url: str, timeout: float = 12.0) -> bytes:
    import net
    req = urllib.request.Request(url, headers={"User-Agent": "Qube/2 (+launcher)", "Accept-Language": "en"})
    with net.urlopen(req, timeout=timeout) as r:
        return r.read()


def steam_appid_for(name: str) -> str | None:
    """AppID di Steam del gioco con questo nome (None se non c'è o il nome non corrisponde abbastanza)."""
    q = urllib.parse.quote(name)
    data = json.loads(_get(f"https://store.steampowered.com/api/storesearch/?term={q}&l=english&cc=US"))
    best, score = None, 0.0
    for it in (data.get("items") or [])[:10]:
        if it.get("type") not in (None, "app"):
            continue
        r = match_score(name, str(it.get("name", "")))
        if r > score:
            best, score = str(it.get("id", "")), r
    return best if best and score >= 0.88 else None


def lookup(name: str) -> tuple[str, str, float]:
    """(appid, nome ufficiale, somiglianza 0–1) del risultato più vicino nella vetrina di Steam ("" se nessuno)."""
    q = urllib.parse.quote(name)
    data = json.loads(_get(f"https://store.steampowered.com/api/storesearch/?term={q}&l=english&cc=US"))
    best = ("", "", 0.0)
    for it in (data.get("items") or [])[:10]:
        if it.get("type") not in (None, "app"):
            continue
        r = match_score(name, str(it.get("name", "")))
        if r > best[2]:
            best = (str(it.get("id", "")), str(it.get("name", "")), r)
    return best


def _asset_urls(appid: str) -> dict[str, list[str]]:
    """URL delle immagini dalla vetrina (anche quelle nuove, con l'hash nel percorso)."""
    out: dict[str, list[str]] = {}
    try:
        req = {"ids": [{"appid": int(appid)}], "context": {"language": "english", "country_code": "US"},
               "data_request": {"include_assets": True}}
        url = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1?input_json=" + \
              urllib.parse.quote(json.dumps(req, separators=(",", ":")))
        item = (json.loads(_get(url)).get("response", {}).get("store_items") or [{}])[0]
        assets = item.get("assets") or {}
        fmt = assets.get("asset_url_format", "")
        if fmt:
            for kind, keys in _ASSET_KEYS.items():
                out[kind] = [_CDN[0] + fmt.replace("${FILENAME}", assets[k]) for k in keys if assets.get(k)]
    except Exception as e:
        log.info("Immagini: vetrina di Steam per %s non disponibile (%s), uso i percorsi classici", appid, e)
    for kind, files in _LEGACY.items():
        out.setdefault(kind, [])
        out[kind] += [f"{cdn}steam/apps/{appid}/{f}" for cdn in _CDN for f in files]
    return out


def _valid_image(data: bytes) -> bool:
    from PySide6.QtGui import QImage
    img = QImage()
    return len(data) > 1000 and img.loadFromData(data) and img.width() >= 64


def proposal_dir(game_id: str) -> Path:
    return art_dir(game_id) / "proposta"


def proposal(game_id: str, kind: str) -> Path | None:
    p = proposal_dir(game_id) / KINDS.get(kind, "")
    return p if kind in KINDS and p.is_file() else None


def has_proposal(game_id: str) -> bool:
    return any(proposal(game_id, k) for k in KINDS)


def accept_proposal(game_id: str) -> bool:
    """Le immagini proposte diventano quelle del gioco."""
    src = proposal_dir(game_id)
    moved = False
    for name in KINDS.values():
        f = src / name
        if f.is_file():
            f.replace(art_dir(game_id) / name)
            moved = True
    discard_proposal(game_id)
    return moved


def discard_proposal(game_id: str) -> None:
    import shutil
    shutil.rmtree(proposal_dir(game_id), ignore_errors=True)


def search(name: str, limit: int = 8) -> list[dict]:
    """Giochi della vetrina di Steam che potrebbero essere `name`, dal più somigliante:
    [{appid, name, score}]. Per la correzione assistita («Gioco riconosciuto male?»)."""
    seen: dict[str, dict] = {}
    for v in name_variants(name)[:3]:
        q = urllib.parse.quote(v)
        data = json.loads(_get(f"https://store.steampowered.com/api/storesearch/?term={q}&l=english&cc=US"))
        for it in (data.get("items") or [])[:15]:
            if it.get("type") not in (None, "app") or not it.get("id"):
                continue
            aid, title = str(it["id"]), str(it.get("name", ""))
            score = match_score(name, title)
            if aid not in seen or score > seen[aid]["score"]:
                seen[aid] = {"appid": aid, "name": title, "score": score, "tiny": str(it.get("tiny_image") or "")}
    out = sorted(seen.values(), key=lambda d: -d["score"])
    return out[:limit]


def search_thumbs(results: list) -> None:
    """Immagine orizzontale di ogni risultato (header di Steam) per la scelta con le figure: r["thumb"] = percorso.
    Restano in art/_search (piccole, riusate alla prossima ricerca)."""
    folder = data_dir() / "art" / "_search"
    for r in results:
        aid = r.get("appid")
        if not aid:
            continue
        p = folder / f"{aid}.jpg"
        if not p.is_file():
            urls = [f"{cdn}steam/apps/{aid}/header.jpg" for cdn in _CDN] + ([r["tiny"]] if r.get("tiny") else [])
            for url in urls:
                try:
                    data = _get(url, timeout=8)
                except Exception:                 # noqa: BLE001
                    continue
                if _valid_image(data):
                    folder.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(data)
                    break
        if p.is_file():
            r["thumb"] = str(p)


def fetch_chosen(game, appid: str) -> str:
    """Immagini del gioco scelto dall'utente: tutte nuove (le vecchie, magari di un altro gioco, si tolgono).
    appid "" = non è su Steam: Wikipedia e il web col nome del gioco. "ok" / "none" / "error"."""
    folder = proposal_dir(game.id)
    discard_proposal(game.id)
    got = _fetch_steam(game, appid, folder) if appid else 0
    if not got:
        got = _fetch_wikipedia(game, folder) + _fetch_web(game, folder)
    if not got:
        discard_proposal(game.id)
        return "none" if _online() else "error"
    for name in KINDS.values():                        # via le immagini del gioco sbagliato
        try:
            (art_dir(game.id) / name).unlink()
        except FileNotFoundError:
            pass
    accept_proposal(game.id)
    return "ok"


def name_variants(name: str) -> list[str]:
    """Il nome e le sue varianti più probabili nei negozi: senza anno, «A - B» → «A: B», senza «Demo»…"""
    out = [name]
    v = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", "", name).strip()            # «… (2026)», «[Beta]»
    out.append(v)
    out.append(re.sub(r"\s+-\s+", ": ", v))
    out.append(re.sub(r"(?i)\b(demo|beta|playtest|launcher)\b", "", v).strip(" -:"))
    seen = []
    for x in out:
        x = " ".join(x.split())
        if x and x.casefold() not in [y.casefold() for y in seen]:
            seen.append(x)
    return seen


def fetch(game, folder: Path | None = None) -> str:
    """Scarica le immagini del gioco (in `folder`, di solito la cartella della proposta).
    Prima la vetrina di Steam (anche con le varianti del nome), poi Wikipedia, infine la ricerca immagini sul web.
    "ok" (almeno una), "none" (nessuna trovata), "error" (rete)."""
    folder = folder or art_dir(game.id)
    appid = None
    try:
        for v in name_variants(game.name)[:4]:
            appid = steam_appid_for(v)
            if appid:
                break
    except Exception as e:
        log.info("Immagini di «%s»: ricerca su Steam non riuscita (%s)", game.name, e)
    got = _fetch_steam(game, appid, folder) if appid else 0
    if not got:
        log.info("Immagini di «%s»: niente su Steam, provo Wikipedia e il web", game.name)
        got = _fetch_wikipedia(game, folder) + _fetch_web(game, folder)
    if got:
        return "ok"
    return "none" if _online() else "error"


def _online() -> bool:
    try:
        _get("https://store.steampowered.com/", timeout=6)
        return True
    except Exception:
        return False


def _save(folder: Path, kind: str, data: bytes) -> bool:
    if not _valid_image(data):
        return False
    folder.mkdir(parents=True, exist_ok=True)
    (folder / KINDS[kind]).write_bytes(data)
    return True


def _get_h(url: str, headers: dict, timeout: float = 12.0) -> bytes:
    import net
    h = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
                       "Chrome/120 Safari/537.36", "Accept-Language": "en"}
    h.update(headers)
    with net.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r:
        return r.read()


def _fetch_wikipedia(game, folder: Path) -> int:
    """L'immagine della voce di Wikipedia del gioco (di solito la copertina)."""
    try:
        for v in name_variants(game.name)[:3]:
            q = urllib.parse.quote(f"{v} video game")
            data = json.loads(_get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch={q}"
                                   f"&srlimit=3&format=json"))
            for hit in (data.get("query", {}).get("search") or []):
                title = hit.get("title", "")
                t = norm(re.sub(r"\s*\(.*\)", "", title))
                if match_score(v, re.sub(r"\s*\(.*\)", "", title)) < 0.85:     # deve essere proprio quel gioco
                    continue
                summ = json.loads(_get("https://en.wikipedia.org/api/rest_v1/page/summary/" +
                                       urllib.parse.quote(title.replace(" ", "_"))))
                img = (summ.get("originalimage") or summ.get("thumbnail") or {})
                src, w, h = img.get("source"), img.get("width", 0), img.get("height", 0)
                if not src or src.lower().endswith(".svg"):
                    continue
                kind = "cover" if h > w * 1.1 else "header"
                if _save(folder, kind, _get(src)):
                    log.info("Immagini di «%s»: %s da Wikipedia («%s»)", game.name, kind, title)
                    return 1
    except Exception as e:
        log.info("Immagini di «%s»: Wikipedia non disponibile (%s)", game.name, e)
    return 0


# --------------------------------------------------------------------------- SteamGridDB
# Immagini dei giochi dalla API ufficiale di SteamGridDB (gratuita: la chiave personale si crea su
# steamgriddb.com › Preferenze › API e si scrive in Impostazioni › Giochi). Senza chiave non si cerca sul web:
# Qube non legge le pagine dei motori di ricerca, i loro termini d'uso non lo permettono.
SGDB = "https://www.steamgriddb.com/api/v2"
SGDB_KINDS = {"cover": ("grids", "dimensions=600x900,342x482,660x930"), "header": ("grids", "dimensions=920x430,460x215"),
              "hero": ("heroes", ""), "logo": ("logos", ""), "icon": ("icons", "")}
sgdb_key = ""


def configure(settings) -> None:
    global sgdb_key
    sgdb_key = (getattr(settings, "steamgriddb_key", "") or "").strip()


def sgdb_enabled() -> bool:
    return bool(sgdb_key)


def _sgdb(path: str) -> dict:
    return json.loads(_get_h(f"{SGDB}/{path}", {"Authorization": f"Bearer {sgdb_key}", "Accept": "application/json"}))


def sgdb_images(query: str, kind: str = "cover", limit: int = 20) -> list[dict]:
    """Immagini di SteamGridDB per il gioco più simile a query: [{image, thumb, width, height, title}].
    kind: cover (verticale), header (orizzontale), hero (sfondo largo), logo, icon. Vuota senza chiave."""
    if not sgdb_key or not query.strip():
        return []
    games = _sgdb("search/autocomplete/" + urllib.parse.quote(query.strip())).get("data") or []
    if not games:
        return []
    best = max(games[:6], key=lambda g: match_score(query, str(g.get("name", ""))))
    ep, flt = SGDB_KINDS.get(kind, SGDB_KINDS["cover"])
    data = _sgdb(f"{ep}/game/{best['id']}" + (f"?{flt}" if flt else "")).get("data") or []
    return [{"image": d.get("url"), "thumb": d.get("thumb") or d.get("url"), "width": int(d.get("width") or 0),
             "height": int(d.get("height") or 0), "title": best.get("name", "")}
            for d in data[:limit] if d.get("url")]


def _fetch_web(game, folder: Path) -> int:
    """Per i giochi che Steam non conosce: copertina verticale, immagine orizzontale per le tessere e sfondo
    largo da SteamGridDB (solo con la chiave dell'utente)."""
    if not sgdb_enabled():
        return 0
    got = 0
    name = name_variants(game.name)[1] if len(name_variants(game.name)) > 1 else game.name
    plan = (("cover", f"{name} game cover art", lambda w, h: h > w * 1.2),
            ("header", f"{name} game key art", lambda w, h: w >= 600 and 1.3 <= w / max(h, 1) <= 2.4),
            ("hero", f"{name} game wallpaper", lambda w, h: w >= 1280 and w > h * 1.5))
    for kind, query, good in plan:
        if (folder / KINDS[kind]).is_file():
            continue
        try:
            results = sgdb_images(name, kind)
        except Exception as e:
            log.info("Immagini di «%s»: SteamGridDB non disponibile (%s)", game.name, e)
            break
        if not results or match_score(name, str(results[0].get("title", ""))) < 0.6:
            continue
        for r in results[:8]:
            w, h = int(r.get("width") or 0), int(r.get("height") or 0)
            if not r.get("image") or not good(w, h):
                continue
            try:
                if _save(folder, kind, _get_h(r["image"], {}, timeout=10)):
                    log.info("Immagini di «%s»: %s da SteamGridDB (%s)", game.name, kind, r["image"][:80])
                    got += 1
                    break
            except Exception:
                continue
    return got


def _fetch_steam(game, appid: str, folder: Path) -> int:
    got = 0
    for kind, urls in _asset_urls(appid).items():
        for url in urls:
            try:
                data = _get(url)
            except Exception:
                continue
            if _valid_image(data):
                folder.mkdir(parents=True, exist_ok=True)
                (folder / KINDS[kind]).write_bytes(data)
                got += 1
                break
    log.info("Immagini di «%s» (Steam %s): %d scaricate", game.name, appid, got)
    return got


# --------------------------------------------------------------------------- schede grandi (capsule 616x353)
_capsule_running = False


def _capsule_appid(game) -> str | None:
    if getattr(game, "steam_appid", ""):
        return str(game.steam_appid)
    try:
        for v in name_variants(game.name)[:3]:
            appid = steam_appid_for(v)
            if appid:
                return appid
    except Exception:                                     # noqa: BLE001
        return None
    return None


def _has_logo(game) -> bool:
    if cached(game.id, "logo") or getattr(game, "logo", ""):
        return True
    if game.platform == "steam" and getattr(game, "steam_appid", ""):
        try:
            import steam
            return bool(steam.logo_path(str(game.steam_appid)))
        except Exception:                                 # noqa: BLE001
            return False
    return False


def _has_cover(game) -> bool:
    if getattr(game, "cover", "") or cached(game.id, "cover"):
        return True
    if game.platform == "steam" and getattr(game, "steam_appid", ""):
        try:
            import steam
            return bool(steam.cover_path(str(game.steam_appid)))
        except Exception:                                 # noqa: BLE001
            return False
    return False


def _need(game, kind: str) -> bool:
    if kind == "cover":                               # copertina verticale (600x900) che Steam non ha in cache
        return not _has_cover(game) and not (art_dir(game.id) / "cover.none").exists()
    if kind == "capsule":
        return not cached(game.id, "capsule") and not (art_dir(game.id) / "capsule.none").exists()
    return not _has_logo(game) and not (art_dir(game.id) / "logo.none").exists()


def fetch_capsules(games, done=None) -> None:
    """Per le schede grandi (dashboard NXE, home): l'immagine orizzontale nella loro misura (capsule di Steam)
    e il logotipo, se mancano. Una volta per gioco, in un thread. done() si chiama (dal thread) se è arrivato
    qualcosa."""
    global _capsule_running
    todo = [g for g in games if g.platform not in ("minecraft", "retroarch")
            and (_need(g, "capsule") or _need(g, "logo") or _need(g, "cover"))]
    if not todo or _capsule_running:
        return
    _capsule_running = True
    import threading

    def work():
        global _capsule_running
        got = 0
        try:
            for g in todo:
                folder = art_dir(g.id)
                kinds = [k for k in ("capsule", "logo", "cover") if _need(g, k)]
                appid = _capsule_appid(g)
                urls = _asset_urls(appid) if appid else {}
                stop = False
                for kind in kinds:
                    ok = False
                    for url in urls.get(kind, []):
                        try:
                            data = _get(url)
                        except Exception:                 # noqa: BLE001
                            continue
                        if _valid_image(data):
                            folder.mkdir(parents=True, exist_ok=True)
                            (folder / KINDS[kind]).write_bytes(data)
                            ok = True
                            got += 1
                            break
                    if not ok:
                        if not _online():
                            stop = True                   # niente rete: si riprova al prossimo avvio
                            break
                        folder.mkdir(parents=True, exist_ok=True)
                        (folder / f"{kind}.none").write_text("")
                if stop:
                    break
            log.info("Immagini per le schede: %d scaricate per %d giochi", got, len(todo))
        finally:
            _capsule_running = False
        if got and done is not None:
            done()
    threading.Thread(target=work, daemon=True).start()


# --------------------------------------------------------------------------- grafiche di Minecraft
# Logo e immagini di Minecraft sono di Mojang: non si includono in Qube e non si prendono da siti di terzi.
# Si scaricano la prima volta da SteamGridDB (con la chiave dell'utente), altrimenti l'immagine della voce di
# Wikipedia per lo sfondo, e restano nella cartella delle immagini.
_MC_KINDS = {"logo": "logo", "wallpaper": "hero", "tile": "header", "card": "cover"}
_MC_FILES = {"logo": "logo.png", "wallpaper": "wallpaper.jpg", "tile": "tile.jpg", "card": "card.jpg"}
_mc_running = False


def minecraft_art(kind: str) -> Path | None:
    """kind: "logo", "wallpaper" (sfondo), "tile" (tessera orizzontale) o "card" (tessera verticale)."""
    p = data_dir() / "art" / "_minecraft" / _MC_FILES.get(kind, "wallpaper.jpg")
    import covers
    return p if covers.exists(p) else None


def minecraft_logo() -> Path | None:
    return minecraft_art("logo")


def fetch_minecraft_logo(done=None) -> None:
    """Scarica (in un thread) lo sfondo e il logo di Minecraft se mancano; done() se è arrivato qualcosa."""
    global _mc_running
    todo = [k for k in ("wallpaper", "logo", "tile", "card") if minecraft_art(k) is None]
    if _mc_running or not todo:
        return
    _mc_running = True
    import threading

    def work():
        global _mc_running
        got = False
        try:
            for kind in todo:
                try:
                    urls = [r["image"] for r in sgdb_images("Minecraft", _MC_KINDS[kind], 6)]
                except Exception:                     # noqa: BLE001
                    urls = []
                for url in urls:
                    try:
                        data = _get(url)
                    except Exception:                 # noqa: BLE001
                        continue
                    if _valid_image(data):
                        folder = data_dir() / "art" / "_minecraft"
                        folder.mkdir(parents=True, exist_ok=True)
                        (folder / _MC_FILES[kind]).write_bytes(data)
                        log.info("Minecraft: %s scaricato da %s", kind, url.split("/")[2])
                        got = True
                        break
                else:
                    if kind == "wallpaper" and _mc_wallpaper_fallback():
                        got = True
                        continue
                    log.info("Minecraft: %s non scaricato (si riprova al prossimo avvio)", kind)
            if got and done is not None:
                done()
        finally:
            _mc_running = False
    threading.Thread(target=work, daemon=True).start()


def _mc_wallpaper_fallback() -> bool:
    """Sfondo di Minecraft senza SteamGridDB: l'immagine della voce di Wikipedia."""
    folder = data_dir() / "art" / "_minecraft"
    cands = []
    try:
        summ = json.loads(_get("https://en.wikipedia.org/api/rest_v1/page/summary/Minecraft"))
        src = (summ.get("originalimage") or {}).get("source")
        if src and not src.lower().endswith(".svg"):
            cands.append(src)
    except Exception:                         # noqa: BLE001
        pass
    for url in cands:
        try:
            data = _get_h(url, {})
        except Exception:                     # noqa: BLE001
            continue
        if _valid_image(data):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "wallpaper.jpg").write_bytes(data)
            log.info("Minecraft: sfondo scaricato da %s", url.split("/")[2])
            return True
    return False


# --------------------------------------------------------------------------- informazioni del gioco
# Per la pagina del gioco: descrizione, generi, sviluppatore, uscita, modalità (vetrina di Steam in italiano;
# senza Steam la voce di Wikipedia). Una volta per gioco, in art/<id>/info.json.
_info_running: set = set()
_MODES = {1: "Multigiocatore", 2: "Giocatore singolo", 9: "Cooperativa", 38: "Cooperativa online",
          39: "Cooperativa in locale", 24: "Schermo condiviso", 36: "PvP online", 49: "PvP",
          28: "Supporto completo ai controller", 18: "Supporto parziale ai controller"}


def game_info(game) -> dict | None:
    """Informazioni già scaricate ({} = cercate ma non trovate; None = ancora da cercare)."""
    p = art_dir(game.id) / "info.json"
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _plain(html: str) -> str:
    import html as _h
    text = re.sub(r"<br\s*/?>", "\n", html or "", flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"[ \t]+", " ", _h.unescape(text)).strip()


def _info_steam(appid: str) -> dict:
    data = json.loads(_get(f"https://store.steampowered.com/api/appdetails?appids={appid}&l=italian&cc=IT"))
    d = (data.get(str(appid)) or {}).get("data") or {}
    if not d:
        return {}
    modes = [_MODES[c["id"]] for c in d.get("categories") or [] if c.get("id") in _MODES]
    return {"desc": _plain(d.get("short_description", "")),
            "genres": [g.get("description", "") for g in d.get("genres") or []][:4],
            "developer": ", ".join((d.get("developers") or [])[:2]),
            "publisher": ", ".join((d.get("publishers") or [])[:2]),
            "released": (d.get("release_date") or {}).get("date", ""),
            "modes": modes[:3],
            "metacritic": (d.get("metacritic") or {}).get("score", 0),
            "languages": _languages(d.get("supported_languages", "")),
            "source": "Steam"}


def _languages(html: str) -> list[str]:
    """Le lingue del gioco dalla vetrina di Steam («Inglese*, Italiano…»; l'asterisco segna il doppiaggio)."""
    text = _plain(re.sub(r"<br\s*/?>.*$", "", html or "", flags=re.I | re.S))
    out = []
    for part in text.split(","):
        name = part.replace("*", "").strip()
        if name and len(name) < 40 and name not in out:
            out.append(name)
    return out[:12]


def _info_wikipedia(name: str) -> dict:
    for title in (f"{name} (videogioco)", name):
        try:
            summ = json.loads(_get("https://it.wikipedia.org/api/rest_v1/page/summary/" +
                                   urllib.parse.quote(title.replace(" ", "_"))))
        except Exception:                         # noqa: BLE001
            continue
        desc = str(summ.get("description", "")).lower()
        if summ.get("type") == "standard" and "videogioco" in desc and summ.get("extract"):
            return {"desc": summ["extract"], "source": "Wikipedia"}
    return {}


def fetch_info(game, done=None) -> None:
    """Scarica le informazioni del gioco se mancano (in un thread); done() quando sono arrivate."""
    if game is None or game.id in _info_running or game_info(game) is not None:
        return
    if getattr(game, "qube_group", "") or game.platform in ("minecraft", "retroarch"):
        return
    _info_running.add(game.id)
    import threading

    def work():
        info = {}
        try:
            appid = game.steam_appid or (steam_appid_for(game.name) if game.platform != "steam" else "")
            if appid:
                info = _info_steam(appid)
            if not info.get("desc"):
                info.update({k: v for k, v in _info_wikipedia(game.name).items() if v})
        except Exception as e:                    # noqa: BLE001
            log.info("Informazioni di «%s» non scaricate (%s)", game.name, e)
            if not _online():
                _info_running.discard(game.id)
                return                            # niente rete: si riprova più tardi
        try:
            folder = art_dir(game.id)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "info.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
        _info_running.discard(game.id)
        if info and done is not None:
            done()
    threading.Thread(target=work, daemon=True).start()
