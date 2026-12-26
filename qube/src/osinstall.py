"""Installer di Qube OS (lato interfaccia): dischi, rete, hardware e avvio dell'installazione.

L'installazione vera la fa /usr/libexec/qube/qube-install come root (sudo, consentito senza password
all'utente della ISO live); qui si prepara il piano e si leggono le righe di avanzamento.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import log

INSTALLER = "/usr/libexec/qube/qube-install"
MIN_GB = 64                          # spazio minimo per Qube OS e qualche gioco
LEGAL_DIR = Path("/usr/share/qube-os/legal")
# lingua -> (locale, tastiera, fuso orario) di partenza: si cambiano poi dal desktop
LOCALES = {"it": ("it_IT.UTF-8", "it", "Europe/Rome"), "en": ("en_US.UTF-8", "us", "UTC"),
           "de": ("de_DE.UTF-8", "de", "Europe/Berlin"), "fr": ("fr_FR.UTF-8", "fr", "Europe/Paris"),
           "es": ("es_ES.UTF-8", "es", "Europe/Madrid"), "pl": ("pl_PL.UTF-8", "pl", "Europe/Warsaw"),
           "ru": ("ru_RU.UTF-8", "ru", "Europe/Moscow")}


def is_live() -> bool:
    return Path("/run/initramfs/live").exists() or os.environ.get("QUBE_INSTALLER") == "1"


def _run(argv, timeout=30, stdin=None):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, input=stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + ("" if r.returncode == 0 else (r.stderr or ""))


def _live_disk() -> str:
    code, src = _run(["findmnt", "-no", "SOURCE", "/run/initramfs/live"])
    src = src.strip()
    if not src:
        return ""
    code, parent = _run(["lsblk", "-no", "PKNAME", src])
    return "/dev/" + parent.strip().splitlines()[0] if parent.strip() else src


def _free_end(disk: str) -> int:
    """Byte liberi alla fine del disco (dopo l'ultima partizione)."""
    code, out = _run(["sfdisk", "--list-free", "--bytes", disk])
    best = 0
    for ln in out.splitlines():
        f = ln.split()
        if len(f) >= 4 and f[0].isdigit() and f[3].isdigit():
            best = max(best, int(f[3]))
    return best


def disks() -> list[dict]:
    """[{path, name, size_gb, removable, systems, free_gb, can_alongside}] escluso il disco della ISO."""
    code, out = _run(["lsblk", "-J", "-b", "-p", "-o", "NAME,SIZE,TYPE,MODEL,TRAN,RM,RO,PTTYPE,FSTYPE,LABEL"])
    try:
        devs = json.loads(out)["blockdevices"]
    except (ValueError, KeyError):
        return []
    live = _live_disk()
    systems = other_systems()
    res = []
    for d in devs:
        if d.get("type") != "disk" or d.get("ro") or d["name"] == live or d["name"].startswith(("/dev/zram", "/dev/loop")):
            continue
        size = int(d.get("size") or 0) / 1e9
        if size < MIN_GB:
            continue
        found = [s for s in systems if s["device"].startswith(d["name"])]
        bitlocker = any((c.get("fstype") or "") == "BitLocker" for c in d.get("children") or [])
        free = _free_end(d["name"]) / 1e9 if d.get("pttype") == "gpt" else 0
        model = (d.get("model") or "").strip() or ("Disco USB" if d.get("tran") == "usb" else "Disco")
        res.append({"path": d["name"], "name": model, "size_gb": round(size), "removable": bool(d.get("rm")),
                    "usb": d.get("tran") == "usb", "systems": [s["name"] for s in found], "bitlocker": bitlocker,
                    "free_gb": round(free), "can_alongside": bool(found) and free >= MIN_GB})
    return res


def other_systems() -> list[dict]:
    code, out = _run(["sudo", "-n", "os-prober"], timeout=120)
    res = []
    for ln in out.splitlines():
        p = ln.split(":")
        if len(p) >= 4:
            res.append({"device": p[0].split("@")[0], "name": p[1] or p[2], "kind": p[3]})
    return res


def netinstall() -> bool:
    """ISO leggera: il sistema si scarica durante l'installazione (serve la rete)."""
    return Path("/usr/share/qube-os/netinstall").exists()


def online() -> bool:
    code, out = _run(["nmcli", "-t", "networking", "connectivity", "check"], timeout=10)
    return out.strip() == "full"


def legal_text(name: str, lang: str = "it") -> str:
    name = {"terms": "termini"}.get(name, name)
    src = Path(__file__).resolve().parent.parent.parent / "os" / "legal"          # sorgente (prove)
    for f in (LEGAL_DIR / f"{name}-{lang}.txt", LEGAL_DIR / f"{name}-it.txt", src / f"{name}-{lang}.txt",
              src / f"{name}-it.txt"):
        try:
            return f.read_text(encoding="utf-8")
        except OSError:
            continue
    return ""


def login_from(name: str) -> str:
    """«Mario Rossi» -> «mario»: il nome per il sistema (minuscole, senza accenti né spazi)."""
    import unicodedata
    first = (name.split() or ["giocatore"])[0]
    s = unicodedata.normalize("NFKD", first).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9_-]", "", s)
    if not s or not s[0].isalpha():
        s = "giocatore"
    return s[:30] if s not in ("root", "bin", "daemon", "adm", "liveuser") else s + "1"


def password_hash(pw: str) -> str:
    code, out = _run(["openssl", "passwd", "-6", "-stdin"], stdin=pw + "\n")
    return out.strip() if code == 0 else ""


def make_plan(disk: dict, mode: str, variant: str, name: str, password: str, language: str, qube: dict) -> dict:
    lang = (language or "it")[:2]
    locale, keymap, tz = LOCALES.get(lang, LOCALES["en"])
    return {"disk": disk["path"], "mode": mode, "variant": variant, "stamp": str(int(time.time())),
            "user": {"login": login_from(name), "full_name": name or "Giocatore",
                     "password_hash": password_hash(password) if password else ""},
            "system": {"locale": locale, "keymap": keymap, "timezone": tz, "hostname": "qube"},
            "qube": qube}


class Install:
    """Avvia qube-install e segue l'avanzamento (percento, testo, errore, fatto) da un thread."""

    def __init__(self, plan: dict):
        self.plan = plan
        self.pct = 0
        self.msg = "Inizio"
        self.error = ""
        self.done = False
        self.mok = False
        self._thread = threading.Thread(target=self._work, daemon=True)

    def start(self):
        self._thread.start()
        return self

    def _work(self):
        fd, path = tempfile.mkstemp(prefix="qube-plan-", suffix=".json")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.plan, f)
        log.info("Installazione: disco %s, modo %s, variante %s", self.plan["disk"], self.plan["mode"],
                 self.plan["variant"])
        try:
            p = subprocess.Popen(["sudo", "-n", INSTALLER, path], stdout=subprocess.PIPE,
                                 stderr=open("/tmp/qube-install.log", "a"), text=True)
        except OSError as e:
            self.error = str(e)
            return
        for ln in p.stdout:
            ln = ln.strip()
            if ln.startswith("PROGRESS "):
                _, pct, msg = (ln.split(" ", 2) + [""])[:3]
                self.pct, self.msg = int(pct), msg
            elif ln.startswith("ERROR "):
                self.error = ln[6:]
            elif ln == "MOK":
                self.mok = True
            elif ln == "DONE":
                self.done = True
        code = p.wait()
        if code != 0 and not self.error:
            self.error = f"installazione non riuscita (codice {code}, dettagli in /tmp/qube-install.log)"
        try:
            os.remove(path)
        except OSError:
            pass


def reboot():
    _run(["systemctl", "reboot"])
