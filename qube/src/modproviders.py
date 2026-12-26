"""Fornitori di mod e modpack per Minecraft: Modrinth e CurseForge.

- Modrinth: API pubblica (https://api.modrinth.com/v2), nessuna chiave.
- CurseForge: API ufficiale (https://api.curseforge.com/v1), serve una chiave API personale gratuita
  (console.curseforge.com). Senza chiave si cerca solo su Modrinth.

Le ricerche interrogano entrambi i fornitori e uniscono i risultati: la stessa mod presente su tutti e due
compare una volta sola (si scarica da Modrinth, che non ha limiti alla distribuzione dei file).
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

import log

MODRINTH = "https://api.modrinth.com/v2"
CURSEFORGE = "https://api.curseforge.com/v1"
CF_GAME = 432                                   # Minecraft
CF_CLASS = {"mod": 6, "modpack": 4471, "resourcepack": 12, "shader": 6552}
CF_LOADER = {"forge": 1, "fabric": 4, "quilt": 5, "neoforge": 6}
USER_AGENT = "Qube-launcher/2 (Minecraft integration; Linux)"

_cf_key = ""
_lock = threading.Lock()


def configure(settings) -> None:
    global _cf_key
    _cf_key = (getattr(settings, "curseforge_key", "") or "").strip()


def cf_enabled() -> bool:
    return bool(_cf_key)


# --------------------------------------------------------------------------- rete

def _request(url: str, data: dict | None = None, cf: bool = False, timeout: float = 20.0) -> bytes:
    import net
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    body = None
    if cf:
        headers["x-api-key"] = _cf_key
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    with net.urlopen(req, timeout=timeout) as r:
        return r.read()


def get_json(url: str, cf: bool = False, data: dict | None = None):
    return json.loads(_request(url, data=data, cf=cf))


def download(url: str, dest: Path, sha1: str = "", progress=None) -> None:
    """Scarica `url` in `dest` (file temporaneo, controllo SHA-1 se noto, poi rinomina)."""
    import net
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    h = hashlib.sha1()
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with net.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            done += len(chunk)
            if progress and total:
                progress(done / total)
    if sha1 and h.hexdigest().lower() != sha1.lower():
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"file danneggiato durante il download: {dest.name}")
    tmp.replace(dest)


# --------------------------------------------------------------------------- risultati

@dataclass
class Hit:
    provider: str                   # "modrinth" | "curseforge"
    id: str                         # id del progetto
    slug: str
    name: str
    summary: str = ""
    downloads: int = 0
    icon: str = ""                  # URL dell'icona
    kind: str = "mod"
    also: list = field(default_factory=list)     # altri fornitori con la stessa mod: [(provider, id)]

    @property
    def providers_label(self) -> str:
        names = {"modrinth": "Modrinth", "curseforge": "CurseForge"}
        return " · ".join([names[self.provider]] + [names[p] for p, _ in self.also])


@dataclass
class ModFile:
    provider: str
    project_id: str
    version_id: str
    filename: str
    url: str
    sha1: str = ""
    name: str = ""
    slug: str = ""
    version: str = ""
    deps: list = field(default_factory=list)     # [(provider, project_id)] obbligatorie


def norm_slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def loaders_for(loader: str, mc: str) -> list[str]:
    """Loader accettati per le mod: Quilt carica anche le mod Fabric; NeoForge 1.20.1 anche quelle Forge."""
    loader = loader.lower()
    if loader == "quilt":
        return ["quilt", "fabric"]
    if loader == "neoforge" and mc == "1.20.1":
        return ["neoforge", "forge"]
    return [loader] if loader and loader != "vanilla" else []


# --------------------------------------------------------------------------- Modrinth

def mr_search(query: str, kind: str = "mod", mc: str = "", loader: str = "", limit: int = 20) -> list[Hit]:
    facets = [[f"project_type:{kind}"]]
    if mc:
        facets.append([f"versions:{mc}"])
    lds = loaders_for(loader, mc) if kind == "mod" else []
    if lds:
        facets.append([f"categories:{x}" for x in lds])
    q = urllib.parse.urlencode({"query": query, "limit": limit, "index": "relevance",
                                "facets": json.dumps(facets)})
    data = get_json(f"{MODRINTH}/search?{q}")
    return [Hit("modrinth", h["project_id"], h.get("slug", ""), h.get("title", ""), h.get("description", ""),
                int(h.get("downloads") or 0), h.get("icon_url") or "", kind) for h in data.get("hits", [])]


def mr_project(project_id: str) -> dict:
    return get_json(f"{MODRINTH}/project/{urllib.parse.quote(project_id)}")


def mr_best_version(project_id: str, mc: str, loader: str, version_id: str = "") -> ModFile | None:
    if version_id:
        versions = [get_json(f"{MODRINTH}/version/{urllib.parse.quote(version_id)}")]
    else:
        params = {}
        if mc:
            params["game_versions"] = json.dumps([mc])
        lds = loaders_for(loader, mc)
        if lds:
            params["loaders"] = json.dumps(lds)
        versions = get_json(f"{MODRINTH}/project/{urllib.parse.quote(project_id)}/version?"
                            + urllib.parse.urlencode(params))
    if not versions:
        return None
    # la release più recente; senza release, la beta più recente…
    rank = {"release": 0, "beta": 1, "alpha": 2}
    ver = min(versions, key=lambda x: (rank.get(x.get("version_type"), 3), -_ts(x.get("date_published", ""))))
    files = ver.get("files") or []
    f = next((x for x in files if x.get("primary")), files[0] if files else None)
    if f is None:
        return None
    deps = [("modrinth", d["project_id"]) for d in ver.get("dependencies") or []
            if d.get("dependency_type") == "required" and d.get("project_id")]
    return ModFile("modrinth", project_id, ver["id"], f["filename"], f["url"], (f.get("hashes") or {}).get("sha1", ""),
                   version=ver.get("version_number", ""), deps=deps)


# --------------------------------------------------------------------------- CurseForge

def cf_search(query: str, kind: str = "mod", mc: str = "", loader: str = "", limit: int = 20) -> list[Hit]:
    if not cf_enabled():
        return []
    params = {"gameId": CF_GAME, "classId": CF_CLASS.get(kind, 6), "searchFilter": query, "pageSize": limit,
              "sortField": 2, "sortOrder": "desc"}                      # 2 = popolarità
    if mc:
        params["gameVersion"] = mc
    if kind == "mod" and loader in CF_LOADER:
        params["modLoaderType"] = CF_LOADER[loader]
    data = get_json(f"{CURSEFORGE}/mods/search?" + urllib.parse.urlencode(params), cf=True)
    out = []
    for m in data.get("data", []):
        out.append(Hit("curseforge", str(m["id"]), m.get("slug", ""), m.get("name", ""), m.get("summary", ""),
                       int(m.get("downloadCount") or 0), (m.get("logo") or {}).get("thumbnailUrl", ""), kind))
    return out


def cf_best_file(mod_id: str, mc: str, loader: str, file_id: str = "") -> ModFile | None:
    if not cf_enabled():
        raise RuntimeError("Per CurseForge serve la chiave API (Impostazioni › Minecraft)")
    if file_id:
        files = [get_json(f"{CURSEFORGE}/mods/{mod_id}/files/{file_id}", cf=True)["data"]]
    else:
        params = {"pageSize": 50}
        if mc:
            params["gameVersion"] = mc
        if loader in CF_LOADER:
            params["modLoaderType"] = CF_LOADER[loader]
        files = get_json(f"{CURSEFORGE}/mods/{mod_id}/files?" + urllib.parse.urlencode(params), cf=True).get("data", [])
        if not files and loader == "quilt":
            return cf_best_file(mod_id, mc, "fabric")
    files = [f for f in files if f.get("isAvailable", True)]
    if not files:
        return None
    # 1 = release, 2 = beta, 3 = alpha: la più stabile, poi la più recente
    f = sorted(files, key=lambda x: (x.get("releaseType", 3), -_ts(x.get("fileDate", ""))))[0]
    sha1 = next((h["value"] for h in f.get("hashes") or [] if h.get("algo") == 1), "")
    url = f.get("downloadUrl") or ""
    deps = [("curseforge", str(d["modId"])) for d in f.get("dependencies") or [] if d.get("relationType") == 3]
    return ModFile("curseforge", str(mod_id), str(f["id"]), f.get("fileName", ""), url, sha1,
                   version=f.get("displayName", ""), deps=deps)


def _ts(s: str) -> float:
    import datetime
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def cf_mod(mod_id: str) -> dict:
    return get_json(f"{CURSEFORGE}/mods/{mod_id}", cf=True).get("data", {})


# --------------------------------------------------------------------------- insieme

def search(query: str, kind: str = "mod", mc: str = "", loader: str = "") -> tuple[list[Hit], list[str]]:
    """Cerca su tutti i fornitori in parallelo. Restituisce (risultati uniti, errori per fornitore)."""
    results: dict[str, list[Hit]] = {}
    errors: list[str] = []

    def run(name, fn):
        try:
            results[name] = fn(query, kind, mc, loader)
        except Exception as e:
            log.warning("Ricerca su %s non riuscita: %s", name, e)
            errors.append(f"{name}: {e}")
    threads = [threading.Thread(target=run, args=("Modrinth", mr_search))]
    if cf_enabled():
        threads.append(threading.Thread(target=run, args=("CurseForge", cf_search)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    mr, cf = results.get("Modrinth", []), results.get("CurseForge", [])
    by_slug = {norm_slug(h.slug) or norm_slug(h.name): h for h in mr}
    merged = list(mr)
    for h in cf:
        twin = by_slug.get(norm_slug(h.slug)) or by_slug.get(norm_slug(h.name))
        if twin is not None:
            twin.also.append(("curseforge", h.id))
            twin.downloads += h.downloads
        else:
            merged.append(h)
    merged.sort(key=lambda h: -h.downloads)
    return merged, errors


def resolve(hit: Hit, mc: str, loader: str) -> ModFile | None:
    """Il file giusto della mod per questa versione e questo loader (Modrinth prima, poi CurseForge)."""
    tries = [(hit.provider, hit.id)] + list(hit.also)
    for provider, pid in tries:
        try:
            f = mr_best_version(pid, mc, loader) if provider == "modrinth" else cf_best_file(pid, mc, loader)
        except Exception as e:
            log.warning("%s: versione di %s non trovata: %s", provider, hit.name, e)
            f = None
        if f is not None and f.url:
            f.name, f.slug = f.name or hit.name, f.slug or hit.slug
            return f
    return None


def resolve_dep(provider: str, project_id: str, mc: str, loader: str) -> ModFile | None:
    try:
        if provider == "modrinth":
            f = mr_best_version(project_id, mc, loader)
            if f is not None:
                p = mr_project(project_id)
                f.name, f.slug = p.get("title", ""), p.get("slug", "")
            return f
        f = cf_best_file(project_id, mc, loader)
        if f is not None:
            m = cf_mod(project_id)
            f.name, f.slug = m.get("name", ""), m.get("slug", "")
        return f
    except Exception as e:
        log.warning("Dipendenza %s/%s non risolta: %s", provider, project_id, e)
        return None
