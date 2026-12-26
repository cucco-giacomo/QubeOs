"""Archivio dei giochi (JSON in ~/.local/share/qube)."""
import json
import os
import threading
import uuid
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path


_made: set = set()


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    d = Path(base) / "qube"
    if str(d) not in _made:          # una volta sola: la chiedono anche le tessere mentre si disegnano
        d.mkdir(parents=True, exist_ok=True)
        _made.add(str(d))
    return d


LIB_FILE = data_dir() / "library.json"


@dataclass
class Game:
    name: str
    platform: str = "manual"      # manual | steam | epic | riot | gog | ubisoft | ea
    exe: str = ""
    args: str = ""
    pre_script: str = ""          # script opzionale eseguito prima del gioco
    steam_appid: str = ""
    steam_account: str = ""       # account Steam: "" automatico, "?" chiedi ogni volta, altrimenti quel nome
    store_id: str = ""            # id nel negozio: Epic AppName, Riot "prodotto.patchline", GOG/Ubisoft/EA id
    install_dir: str = ""         # cartella d'installazione (negozi diversi da Steam)
    launch_uri: str = ""          # indirizzo con cui il negozio avvia il gioco (com.epicgames.launcher://…)
    art_checked: float = 0.0      # ultima ricerca automatica delle immagini (negozi diversi da Steam)
    art_never: bool = False       # «non chiedere più»: per questo gioco niente proposte di immagini online
    cover: str = ""               # copertina verticale (griglia Moderno, libreria Big Picture Moderno)
    cover_wide: str = ""          # copertina orizzontale (tessere e home di Big Picture)
    background: str = ""          # sfondo (pagina del gioco, sfondo di Big Picture)
    logo: str = ""                # PNG trasparente col titolo: sostituisce il nome nella pagina del gioco
    last_played: float = 0.0      # timestamp dell'ultimo avvio (0 = mai)
    play_count: int = 0           # numero di avvii da Qube
    added: float = 0.0            # timestamp di aggiunta alla libreria (0 = sconosciuto)
    id: str = field(default_factory=lambda: uuid.uuid4().hex)


def load() -> list[Game]:
    if not LIB_FILE.exists():
        return []
    try:
        raw = json.loads(LIB_FILE.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    known = {f.name for f in fields(Game)}
    games = []
    for g in raw if isinstance(raw, list) else []:
        if isinstance(g, dict) and g.get("name"):
            games.append(Game(**{k: v for k, v in g.items() if k in known}))
    return games


_write_lock = threading.Lock()


def snapshot(games: list[Game]) -> list[dict]:
    return [asdict(g) for g in games]


_seq = {"next": 0, "written": -1}


def next_seq() -> int:
    """Numero d'ordine di una fotografia della libreria (preso nel thread dell'interfaccia)."""
    _seq["next"] += 1
    return _seq["next"]


def write(data: list[dict], seq: int | None = None) -> None:
    """Scrive la libreria (anche da un altro thread: un salvataggio alla volta, file sostituito in un colpo).
    Con seq, una fotografia più vecchia di quella già scritta non sovrascrive mai la più recente."""
    text = json.dumps(data, indent=2, ensure_ascii=False)
    with _write_lock:
        if seq is not None:
            if seq <= _seq["written"]:
                return
            _seq["written"] = seq
        import safefile
        safefile.write_text(LIB_FILE, text)


def save(games: list[Game]) -> None:
    write(snapshot(games))
