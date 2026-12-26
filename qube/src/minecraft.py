"""Minecraft in Qube.

Pacchetti con le mod (modpack) → Prism Launcher. Ogni istanza di Prism è un gioco della libreria di Qube e si
avvia con `prismlauncher --launch <istanza>`. Qube può:
- importare in Prism i profili del Modrinth App e le istanze dell'app di CurseForge (copia della cartella);
- installare modpack di Modrinth (.mrpack, anche da file) e di CurseForge (passati a Prism con --import);
- creare pacchetti nuovi (versione di Minecraft + loader) e aggiungere mod cercandole su Modrinth e CurseForge,
  con le dipendenze obbligatorie.

Client senza mod (Lunar Client, Badlion Client, Feather Client) e il Launcher ufficiale restano giochi separati:
si apre il loro launcher.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import sys
import tempfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path

import log
from library import Game

LOADER_UID = {"fabric": "net.fabricmc.fabric-loader", "quilt": "org.quiltmc.quilt-loader",
              "forge": "net.minecraftforge", "neoforge": "net.neoforged"}
UID_LOADER = {v: k for k, v in LOADER_UID.items()}
LOADER_NAME = {"fabric": "Fabric", "quilt": "Quilt", "forge": "Forge", "neoforge": "NeoForge", "vanilla": "Vanilla"}
MRPACK_LOADER = {"fabric-loader": "fabric", "quilt-loader": "quilt", "forge": "forge", "neoforge": "neoforge"}
PRISM_DOWNLOAD = "https://prismlauncher.org/download/"
PRISM_ID = "org.prismlauncher.PrismLauncher"

_settings = None


def configure(settings) -> None:
    global _settings
    _settings = settings
    import modproviders
    modproviders.configure(settings)


def _env(path: str) -> Path:
    """Percorso con ~ e le variabili d'ambiente espanse."""
    return Path(os.path.expandvars(os.path.expanduser(path)))


# --------------------------------------------------------------------------- Prism Launcher

def prism_command() -> list[str] | None:
    """Il comando di Prism Launcher: quello scelto in Impostazioni, il Flatpak o quello di sistema."""
    custom = getattr(_settings, "prism_path", "") if _settings is not None else ""
    if custom and Path(custom).is_file():
        return [custom]
    import stores
    return stores.app_command(PRISM_ID, "prismlauncher")


def prism_exe() -> Path | None:
    """Compatibilità: il primo elemento del comando di Prism (None se Prism non c'è)."""
    cmd = prism_command()
    return Path(cmd[0]) if cmd else None


def data_dir(exe: Path | None = None) -> Path | None:
    custom = getattr(_settings, "prism_path", "") if _settings is not None else ""
    if custom and (Path(custom).parent / "portable.txt").exists():
        return Path(custom).parent                        # versione portatile: i dati stanno accanto
    for d in (Path.home() / ".var/app" / PRISM_ID / "data/PrismLauncher", Path.home() / ".local/share/PrismLauncher"):
        if d.is_dir():
            return d
    return None


def instances_dir() -> Path | None:
    d = data_dir()
    if d is None:
        return None
    inst = "instances"
    cfg = d / "prismlauncher.cfg"
    if cfg.is_file():
        m = re.search(r"^InstanceDir=(.+)$", cfg.read_text(encoding="utf-8", errors="ignore"), re.M)
        if m and m.group(1).strip():
            inst = _ini_unquote(m.group(1).strip())
    p = Path(inst)
    return p if p.is_absolute() else d / p


def _ini_unquote(v: str) -> str:
    if len(v) >= 2 and v[0] == v[-1] == '"':
        v = v[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return v


def _ini_quote(v: str) -> str:
    if any(c in v for c in ',;"=\\') or v != v.strip():
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return v


def _read_cfg(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="ignore")
    if not text.lstrip().startswith("["):
        text = "[General]\n" + text                         # formato di MultiMC: senza sezione
    cp = configparser.ConfigParser(interpolation=None, strict=False)
    cp.optionxform = str
    try:
        cp.read_string(text)
    except configparser.Error:
        return {}
    return {k: _ini_unquote(v) for k, v in (cp["General"].items() if cp.has_section("General") else [])}


def _write_cfg(path: Path, values: dict) -> None:
    lines = ["[General]"] + [f"{k}={_ini_quote(str(v))}" for k, v in values.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@dataclass
class Instance:
    id: str                    # nome della cartella in instances/
    path: Path
    name: str
    mc: str = ""
    loader: str = "vanilla"
    loader_version: str = ""
    icon: str = ""
    source: str = ""           # da dove è stato importato (percorso), se da Qube

    @property
    def game_dir(self) -> Path:
        for sub in (".minecraft", "minecraft"):
            if (self.path / sub).is_dir():
                return self.path / sub
        return self.path / ".minecraft"

    @property
    def mods_dir(self) -> Path:
        return self.game_dir / "mods"

    @property
    def label(self) -> str:
        parts = [self.mc or "?"]
        if self.loader != "vanilla":
            parts.append(LOADER_NAME.get(self.loader, self.loader))
        return " · ".join(parts)


def read_instance(folder: Path) -> Instance | None:
    cfg = folder / "instance.cfg"
    if not cfg.is_file():
        return None
    values = _read_cfg(cfg)
    inst = Instance(folder.name, folder, values.get("name") or folder.name, icon=values.get("iconKey", ""),
                    source=values.get("QubeImportedFrom", ""))
    try:
        pack = json.loads((folder / "mmc-pack.json").read_text(encoding="utf-8", errors="ignore"))
        for c in pack.get("components", []):
            uid = c.get("uid", "")
            if uid == "net.minecraft":
                inst.mc = c.get("version", "") or c.get("cachedVersion", "")
            elif uid in UID_LOADER:
                inst.loader = UID_LOADER[uid]
                inst.loader_version = c.get("version", "") or c.get("cachedVersion", "")
    except (OSError, ValueError):
        pass
    return inst


def list_instances() -> list[Instance]:
    d = instances_dir()
    if d is None or not d.is_dir():
        return []
    out = []
    for sub in d.iterdir():
        if sub.is_dir() and not sub.name.startswith(("_", ".")):
            inst = read_instance(sub)
            if inst is not None:
                out.append(inst)
    return sorted(out, key=lambda i: i.name.casefold())


def find_instance(iid: str) -> Instance | None:
    d = instances_dir()
    return read_instance(d / iid) if d is not None and iid and (d / iid).is_dir() else None


def _unique_id(name: str) -> str:
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip(" .") or "Pacchetto"
    d = instances_dir()
    iid, n = base, 2
    while d is not None and (d / iid).exists():
        iid, n = f"{base} ({n})", n + 1
    return iid


def create_instance(name: str, mc: str, loader: str, loader_version: str = "", icon: bytes | None = None,
                    source: str = "") -> Instance:
    """Nuova istanza di Prism (cartella, instance.cfg, mmc-pack.json). Prism la vede da solo."""
    d = instances_dir()
    if d is None:
        raise RuntimeError("Prism Launcher non è installato: scaricalo da prismlauncher.org")
    if loader != "vanilla" and not loader_version:
        loader_version = latest_loader(loader, mc)
    iid = _unique_id(name)
    folder = d / iid
    (folder / ".minecraft" / "mods").mkdir(parents=True)
    icon_key = "default"
    if icon:
        icons = data_dir() / "icons"
        icons.mkdir(parents=True, exist_ok=True)
        icon_key = "qube_" + re.sub(r"[^a-z0-9]+", "_", iid.lower()).strip("_")
        (icons / f"{icon_key}.png").write_bytes(icon)
    values = {"ConfigVersion": "1.2", "InstanceType": "OneSix", "iconKey": icon_key, "name": name}
    if source:
        values["QubeImportedFrom"] = source
    _write_cfg(folder / "instance.cfg", values)
    comps = [{"important": True, "uid": "net.minecraft", "version": mc}]
    if loader in ("fabric", "quilt"):
        comps.append({"dependencyOnly": True, "uid": "net.fabricmc.intermediary", "version": mc})
    if loader in LOADER_UID:
        comps.append({"uid": LOADER_UID[loader], "version": loader_version})
    (folder / "mmc-pack.json").write_text(json.dumps({"components": comps, "formatVersion": 1}, indent=4),
                                          encoding="utf-8")
    log.info("Minecraft: creata l'istanza %r (%s %s %s)", iid, mc, loader, loader_version)
    return read_instance(folder)


# --------------------------------------------------------------------------- versioni

_mc_cache: list = []


def mc_versions() -> list[str]:
    """Versioni di Minecraft (solo release, dalla più recente)."""
    global _mc_cache
    if not _mc_cache:
        import modproviders
        data = modproviders.get_json("https://piston-meta.mojang.com/mc/game/version_manifest_v2.json")
        _mc_cache = [v["id"] for v in data.get("versions", []) if v.get("type") == "release"]
    return _mc_cache


def latest_loader(loader: str, mc: str) -> str:
    """Versione consigliata del loader per quella versione di Minecraft."""
    import modproviders
    if loader == "fabric":
        data = modproviders.get_json("https://meta.fabricmc.net/v2/versions/loader")
        return next((v["version"] for v in data if v.get("stable")), data[0]["version"])
    if loader == "quilt":
        data = modproviders.get_json("https://meta.quiltmc.org/v3/versions/loader")
        return next((v["version"] for v in data if "beta" not in v["version"]), data[0]["version"])
    uid = LOADER_UID[loader]
    data = modproviders.get_json(f"https://meta.prismlauncher.org/v1/{uid}/index.json")
    ok = [v for v in data.get("versions", [])
          if any(r.get("uid") == "net.minecraft" and r.get("equals") == mc for r in v.get("requires", []))]
    if not ok:
        raise RuntimeError(f"{LOADER_NAME[loader]} non esiste per Minecraft {mc}")
    return next((v["version"] for v in ok if v.get("recommended")), ok[0]["version"])


# --------------------------------------------------------------------------- mod di un'istanza

INDEX = "qube-mods.json"
_meta_cache: dict = {}


def _index(inst: Instance) -> dict:
    try:
        return json.loads((inst.mods_dir / INDEX).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_index(inst: Instance, data: dict) -> None:
    inst.mods_dir.mkdir(parents=True, exist_ok=True)
    (inst.mods_dir / INDEX).write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")


def _jar_meta(path: Path) -> dict:
    """Nome, id e versione scritti dentro il .jar (Fabric, Quilt, Forge, NeoForge)."""
    # chiave senza «.disabled»: attivare o disattivare una mod (rinomina il file) non la fa rileggere
    name = path.name[:-len(".disabled")] if path.name.lower().endswith(".disabled") else path.name
    key = (str(path.parent), name, path.stat().st_mtime_ns if path.exists() else 0)
    if key in _meta_cache:
        return _meta_cache[key]
    out = {}
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            if "fabric.mod.json" in names:
                j = json.loads(z.read("fabric.mod.json").decode("utf-8", "ignore"), strict=False)
                out = {"id": j.get("id", ""), "name": j.get("name", ""), "version": j.get("version", "")}
            elif "quilt.mod.json" in names:
                j = json.loads(z.read("quilt.mod.json").decode("utf-8", "ignore"), strict=False).get("quilt_loader", {})
                meta = j.get("metadata", {})
                out = {"id": j.get("id", ""), "name": meta.get("name", ""), "version": j.get("version", "")}
            else:
                toml = next((n for n in ("META-INF/neoforge.mods.toml", "META-INF/mods.toml") if n in names), None)
                if toml:
                    t = z.read(toml).decode("utf-8", "ignore")
                    get = lambda k: (re.search(rf'^\s*{k}\s*=\s*"([^"]*)"', t, re.M) or [None, ""])[1]
                    out = {"id": get("modId"), "name": get("displayName"), "version": get("version")}
    except (OSError, zipfile.BadZipFile, ValueError):
        pass
    _meta_cache[key] = out
    return out


def mods(inst: Instance) -> list[dict]:
    """Mod dell'istanza: [{"file", "enabled", "name", "version", "provider"}], in ordine di nome."""
    d = inst.mods_dir
    if not d.is_dir():
        return []
    idx = _index(inst)
    out = []
    for f in d.iterdir():
        low = f.name.lower()
        if not f.is_file() or not (low.endswith(".jar") or low.endswith(".jar.disabled")):
            continue
        enabled = low.endswith(".jar")
        base = f.name[:-len(".disabled")] if not enabled else f.name
        info = idx.get(base, {})
        meta = {} if info.get("name") else _jar_meta(f)
        name = info.get("name") or meta.get("name") or re.sub(r"[-_ ]?v?\d[\w.+-]*$", "", base[:-4]) or base
        out.append({"file": base, "enabled": enabled, "name": name, "version": info.get("version") or
                    meta.get("version", ""), "provider": info.get("provider", ""), "id": meta.get("id", "")})
    return sorted(out, key=lambda m: m["name"].casefold())


_mod_counts: dict = {}


def mod_count(inst: Instance) -> int:
    """Mod attive di un'istanza; si riconta solo se la cartella cambia."""
    d = inst.mods_dir
    try:
        stamp = d.stat().st_mtime_ns
    except OSError:
        return 0
    hit = _mod_counts.get(str(d))
    if hit is not None and hit[0] == stamp:
        return hit[1]
    try:
        with os.scandir(d) as it:
            n = sum(1 for e in it if e.name.lower().endswith(".jar"))
    except OSError:
        n = 0
    _mod_counts[str(d)] = (stamp, n)
    return n


def set_mod_enabled(inst: Instance, file: str, on: bool) -> None:
    """Attiva/disattiva una mod come fa Prism: «.disabled» in fondo al nome del file."""
    on_path, off_path = inst.mods_dir / file, inst.mods_dir / (file + ".disabled")
    if on and off_path.exists():
        off_path.rename(on_path)
    elif not on and on_path.exists():
        on_path.rename(off_path)


def delete_disabled(inst: Instance) -> int:
    n = 0
    idx = _index(inst)
    for f in list(inst.mods_dir.glob("*.jar.disabled")):
        f.unlink()
        idx.pop(f.name[:-len(".disabled")], None)
        n += 1
    _save_index(inst, idx)
    return n


def add_mod(inst: Instance, hit, progress=lambda msg: None) -> list[str]:
    """Scarica la mod (versione giusta per Minecraft e loader dell'istanza) e le sue dipendenze obbligatorie.
    Restituisce i nomi delle mod aggiunte."""
    import modproviders as mp
    first = mp.resolve(hit, inst.mc, inst.loader)
    if first is None:
        raise RuntimeError(f"«{hit.name}» non ha una versione per Minecraft {inst.label}")
    idx = _index(inst)
    have_ids = {(v.get("provider"), v.get("project_id")) for v in idx.values()}
    have_slugs = ({mp.norm_slug(v.get("slug", "")) for v in idx.values()}
                  | {mp.norm_slug(m.get("id", "")) for m in mods(inst)}) - {""}
    queue, added, seen = [first], [], set()
    while queue:
        f = queue.pop(0)
        key = (f.provider, f.project_id)
        if key in seen or key in have_ids or (f is not first and mp.norm_slug(f.slug) in have_slugs):
            continue
        seen.add(key)
        if not f.url:
            raise RuntimeError(f"CurseForge non permette di scaricare «{f.name or f.filename}» fuori dal sito: "
                               "scaricala da curseforge.com e mettila nella cartella mods")
        progress(f"Download di {f.name or f.filename}…")
        mp.download(f.url, inst.mods_dir / f.filename, f.sha1)
        idx[f.filename] = {"provider": f.provider, "project_id": f.project_id, "version_id": f.version_id,
                           "name": f.name, "slug": f.slug, "version": f.version}
        have_slugs.add(mp.norm_slug(f.slug))
        added.append(f.name or f.filename)
        for prov, pid in f.deps:
            if (prov, pid) not in seen and (prov, pid) not in have_ids:
                dep = mp.resolve_dep(prov, pid, inst.mc, inst.loader)
                if dep is not None:
                    queue.append(dep)
    _save_index(inst, idx)
    log.info("Minecraft: %s aggiunte a %r", added, inst.name)
    return added


# --------------------------------------------------------------------------- modpack

def _safe_target(root: Path, rel: str) -> Path:
    target = (root / rel).resolve()
    if not str(target).startswith(str(root.resolve())):
        raise RuntimeError(f"percorso non valido nel pacchetto: {rel}")
    return target


def install_mrpack(source: str, progress=lambda msg: None, name: str = "", icon_url: str = "") -> Instance:
    """Installa un modpack di Modrinth (.mrpack, da file o da indirizzo) come istanza di Prism."""
    import concurrent.futures
    import modproviders as mp
    tmpdir = Path(tempfile.mkdtemp(prefix="qube-mrpack-"))
    try:
        if source.startswith(("http://", "https://")):
            progress("Download del modpack…")
            path = tmpdir / "pack.mrpack"
            mp.download(source, path)
        else:
            path = Path(source)
        with zipfile.ZipFile(path) as z:
            idx = json.loads(z.read("modrinth.index.json").decode("utf-8"))
            deps = idx.get("dependencies", {})
            mc = deps.get("minecraft", "")
            loader, lver = "vanilla", ""
            for k, v in deps.items():
                if k in MRPACK_LOADER:
                    loader, lver = MRPACK_LOADER[k], v
            icon = None
            if icon_url:
                try:
                    icon = mp._request(icon_url)
                except Exception:
                    icon = None
            files = [f for f in idx.get("files", []) if (f.get("env") or {}).get("client", "required") != "unsupported"]
            probe = Path(tempfile.gettempdir()) / "qube-mrpack-check"
            for f in files:                                   # niente percorsi che escono dalla cartella del gioco
                _safe_target(probe, f["path"])
            for n in z.namelist():
                for prefix in ("overrides/", "client-overrides/"):
                    if n.startswith(prefix):
                        _safe_target(probe, n[len(prefix):])
            inst = create_instance(name or idx.get("name") or path.stem, mc, loader, lver, icon,
                                   source=source if not source.startswith("http") else "")
            root = inst.game_dir
            done = [0]
            mod_idx = {}

            def fetch(f):
                target = _safe_target(root, f["path"])
                urls = f.get("downloads") or []
                err = None
                for url in urls:
                    try:
                        mp.download(url, target, (f.get("hashes") or {}).get("sha1", ""))
                        m = re.search(r"/data/([A-Za-z0-9]+)/versions/([A-Za-z0-9]+)/", url)
                        if m and f["path"].startswith("mods/"):
                            mod_idx[Path(f["path"]).name] = {"provider": "modrinth", "project_id": m.group(1),
                                                             "version_id": m.group(2)}
                        break
                    except Exception as e:
                        err = e
                else:
                    raise RuntimeError(f"{f['path']}: {err}")
                done[0] += 1
                progress(f"Download dei file del modpack… {done[0]}/{len(files)}")
            try:
                with concurrent.futures.ThreadPoolExecutor(4) as ex:
                    list(ex.map(fetch, files))
            except Exception:
                shutil.rmtree(inst.path, ignore_errors=True)  # niente istanze a metà
                raise
            for prefix in ("overrides/", "client-overrides/"):
                for n in z.namelist():
                    if n.startswith(prefix) and not n.endswith("/"):
                        target = _safe_target(root, n[len(prefix):])
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with z.open(n) as src, open(target, "wb") as dst:
                            shutil.copyfileobj(src, dst)
        if mod_idx:
            data = _index(inst)
            data.update(mod_idx)
            _save_index(inst, data)
        log.info("Minecraft: modpack %r installato (%d file)", inst.name, len(files))
        return read_instance(inst.path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def install_pack(hit, progress=lambda msg: None) -> Instance | None:
    """Modpack trovato nella ricerca: Modrinth lo installa Qube, CurseForge lo passa a Prism (--import)."""
    import modproviders as mp
    if hit.provider == "modrinth":
        f = mp.mr_best_version(hit.id, "", "")
        if f is None:
            raise RuntimeError(f"«{hit.name}» non ha file scaricabili")
        return install_mrpack(f.url, progress, name=hit.name, icon_url=hit.icon)
    f = mp.cf_best_file(hit.id, "", "")
    if f is None or not f.url:
        raise RuntimeError(f"CurseForge non permette di scaricare «{hit.name}» fuori dal sito")
    prism_import(f.url)
    return None


def prism_import(source: str) -> None:
    """Fa importare a Prism un pacchetto (zip di CurseForge, Prism/MultiMC o .mrpack, file o indirizzo)."""
    cmd = prism_command()
    if cmd is None:
        raise RuntimeError("Prism Launcher non è installato: scaricalo dallo Store di Qube")
    _run([*cmd, "--import", source])


# --------------------------------------------------------------------------- altri launcher con le mod

@dataclass
class External:
    source: str              # "modrinth" | "curseforge"
    name: str
    path: Path
    mc: str
    loader: str
    loader_version: str
    icon: str = ""


def modrinth_profiles() -> list[External]:
    out = []
    for base in (_env("~/.local/share/ModrinthApp"), _env("~/.var/app/com.modrinth.ModrinthApp/data/ModrinthApp"),
                 _env("~/.local/share/com.modrinth.theseus")):
        profiles = base / "profiles"
        if not profiles.is_dir():
            continue
        rows = _modrinth_db(base / "app.db")
        for sub in sorted(profiles.iterdir()):
            if not sub.is_dir():
                continue
            r = rows.get(sub.name)
            if r is None and (sub / "profile.json").is_file():          # versioni vecchie dell'app
                try:
                    j = json.loads((sub / "profile.json").read_text(encoding="utf-8"))
                    meta = j.get("metadata", {})
                    lv = meta.get("loader_version")
                    r = {"name": meta.get("name", sub.name), "game_version": meta.get("game_version", ""),
                         "mod_loader": meta.get("loader", "vanilla"),
                         "mod_loader_version": lv.get("id", "") if isinstance(lv, dict) else (lv or ""),
                         "icon_path": meta.get("icon", "") or ""}
                except (OSError, ValueError):
                    r = None
            if not r or not r.get("game_version"):
                continue
            loader = str(r.get("mod_loader") or "vanilla").lower()
            out.append(External("modrinth", r.get("name") or sub.name, sub, r["game_version"],
                                loader if loader in LOADER_NAME else "vanilla", r.get("mod_loader_version") or "",
                                r.get("icon_path") or ""))
        if out:
            break
    return out


def _modrinth_db(db: Path) -> dict:
    if not db.is_file():
        return {}
    import sqlite3
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=3)
        con.row_factory = sqlite3.Row
        rows = {r["path"]: dict(r) for r in con.execute("SELECT * FROM profiles")}
        con.close()
        return rows
    except Exception as e:
        log.warning("Modrinth App: profili non letti (%s)", e)
        return {}


def curseforge_instances() -> list[External]:
    out = []
    for root in (Path.home() / "curseforge" / "minecraft" / "Instances",
                 Path.home() / "Documents" / "Curse" / "Minecraft" / "Instances"):
        if not root.is_dir():
            continue
        for sub in sorted(root.iterdir()):
            f = sub / "minecraftinstance.json"
            if not f.is_file():
                continue
            try:
                j = json.loads(f.read_text(encoding="utf-8-sig", errors="ignore"))
            except ValueError:
                continue
            base = j.get("baseModLoader") or {}
            mc = j.get("gameVersion") or base.get("minecraftVersion") or ""
            loader, lver = "vanilla", ""
            kind, _, rest = str(base.get("name") or "").partition("-")
            if kind.lower() in LOADER_UID:
                loader = kind.lower()
                # fabric-0.15.3-1.20.1 → 0.15.3 · forge-47.2.0 → 47.2.0 · neoforge-20.4.80-beta → 20.4.80-beta
                lver = rest.split("-")[0] if loader in ("fabric", "quilt") else rest
            if mc:
                out.append(External("curseforge", j.get("name") or sub.name, sub, mc, loader, lver,
                                    str(j.get("profileImagePath") or "")))
    return out


SKIP_COPY = {"logs", "crash-reports", "minecraftinstance.json", "profile.json", ".curseclient", "natives",
             ".mixin.out", "debug", "downloads"}


def import_external(ext: External, progress=lambda msg: None) -> Instance:
    """Copia un profilo del Modrinth App o un'istanza di CurseForge in una nuova istanza di Prism.
    I .jar e gli zip (mod, resource pack, shader) si collegano senza occupare altro spazio quando si può."""
    icon = None
    if ext.icon and Path(ext.icon).is_file():
        try:
            icon = Path(ext.icon).read_bytes()
        except OSError:
            icon = None
    inst = create_instance(ext.name, ext.mc, ext.loader, ext.loader_version, icon, source=str(ext.path))
    files = [p for p in ext.path.rglob("*") if p.is_file() and p.relative_to(ext.path).parts[0] not in SKIP_COPY]
    total = sum(p.stat().st_size for p in files) or 1
    done = 0
    last = time.monotonic()
    for p in files:
        rel = p.relative_to(ext.path)
        target = inst.game_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        linked = False
        if p.suffix.lower() in (".jar", ".zip"):
            try:
                os.link(p, target)
                linked = True
            except OSError:
                linked = False
        if not linked:
            shutil.copy2(p, target)
        done += p.stat().st_size
        if time.monotonic() - last > 0.3:
            progress(f"Importazione di «{ext.name}»… {int(done * 100 / total)}%")
            last = time.monotonic()
    log.info("Minecraft: importato %r da %s (%d file)", ext.name, ext.source, len(files))
    return read_instance(inst.path)


def external_profiles() -> list[External]:
    return modrinth_profiles() + curseforge_instances()


def imported_sources() -> set[str]:
    return {i.source.lower() for i in list_instances() if i.source}


# --------------------------------------------------------------------------- client senza mod

CLIENTS = [
    # chiave, nome, comandi (Flatpak o programma), cartelle dei dati, parole nella riga di comando di Java
    ("lunar", "Lunar Client", (("flatpak", "com.lunarclient.LunarClient"), ("program", "lunarclient")),
     ("~/.lunarclient",), ("lunarclient",)),
    ("official", "Minecraft Launcher", (("flatpak", "com.mojang.Minecraft"), ("program", "minecraft-launcher")),
     ("~/.minecraft", "~/.var/app/com.mojang.Minecraft/.minecraft"), ("/.minecraft", "net.minecraft.client.main")),
]


def clients() -> list[dict]:
    """Client trovati: [{"key", "name", "cmd_line" (comando), "folders", "cmd" (parole)}]."""
    import shutil
    import linuxsys
    out = []
    for key, name, cands, data, words in CLIENTS:
        cmd = None
        for kind, ident in cands:
            if kind == "flatpak" and linuxsys.flatpak_installed(ident):
                cmd = ["flatpak", "run", ident]
            elif kind == "program" and shutil.which(ident):
                cmd = [shutil.which(ident)]
            if cmd:
                break
        if cmd:
            folders = [str(_env(p)) for p in data if _env(p).is_dir()]
            out.append({"key": key, "name": name, "exe": " ".join(cmd), "cmd_line": cmd, "folders": folders,
                        "cmd": list(words)})
    return out


# --------------------------------------------------------------------------- libreria e avvio

def instance_games() -> list[Game]:
    """Le istanze di Prism come giochi della libreria."""
    if prism_exe() is None:
        return []
    return [Game(name=inst.name, platform="minecraft", store_id=f"prism:{inst.id}", install_dir=str(inst.path))
            for inst in list_instances()]


def library_games() -> list[Game]:
    """Istanze di Prism e client trovati, come giochi della libreria."""
    out = instance_games()
    for c in clients():
        exe = c["exe"]
        out.append(Game(name=c["name"], platform="minecraft", store_id=f"client:{c['key']}",
                        install_dir=c["folders"][0] if c["folders"] else ""))
    return out


def icon_path(game: Game) -> Path | None:
    """Icona personalizzata dell'istanza di Prism (None con quelle incluse in Prism)."""
    kind, _, key = game.store_id.partition(":")
    if kind != "prism":
        return None
    inst = find_instance(key)
    d = data_dir()
    if inst is None or d is None or not inst.icon:
        return None
    for ext in (".png", ".jpg", ".jpeg", ".ico", ".svg"):
        p = d / "icons" / f"{inst.icon}{ext}"
        if p.is_file():
            return p
    return None


def describe(game: Game) -> str:
    """Riga informativa per la libreria: «1.20.1 · Fabric · 42 mod» o il nome del client."""
    kind, _, key = game.store_id.partition(":")
    if kind == "prism":
        inst = find_instance(key)
        if inst is None:
            return "Istanza di Prism non trovata"
        n = sum(1 for m in mods(inst) if m["enabled"])
        return inst.label + (f" · {n} mod" if n else "")
    return next((c[1] for c in CLIENTS if c[0] == key), "Client")


def _run(cmd: list[str]) -> None:
    import spawn
    if not spawn.run(cmd):
        raise RuntimeError(f"Impossibile avviare {cmd[-1]}")


def launch(game: Game) -> list[Path]:
    kind, _, key = game.store_id.partition(":")
    if kind == "prism":
        cmd = prism_command()
        if cmd is None:
            raise RuntimeError("Prism Launcher non è installato: scaricalo dallo Store di Qube")
        inst = find_instance(key)
        if inst is None:
            raise RuntimeError(f"L'istanza «{game.name}» non c'è più in Prism Launcher.")
        log.info("Minecraft: avvio dell'istanza %r con Prism", inst.id)
        _run([*cmd, "--launch", inst.id])
        return [inst.path]
    c = next((c for c in clients() if c["key"] == key), None)
    if c is None:
        raise RuntimeError(f"{game.name} non risulta installato.")
    log.info("Minecraft: apro %s (%s)", c["name"], c["exe"])
    _run(c["cmd_line"])
    return [Path(f) for f in c["folders"] if Path(f).is_dir()]


def session_hints(game: Game) -> dict:
    """Come riconoscere il gioco in corso: Minecraft è un processo Java, spesso fuori dalle cartelle."""
    kind, _, key = game.store_id.partition(":")
    if kind == "prism":
        d = instances_dir()
        path = str((d / key) if d else Path(game.install_dir)).lower()
        return {"cmd_keys": [path], "exclude": {"prismlauncher"}, "timeout": 900}
    c = next((x for x in CLIENTS if x[0] == key), None)
    return {"cmd_keys": [k.lower() for k in c[4]] if c else [], "exclude": set(), "timeout": 900}
