"""Il sistema operativo sotto Qube (Qube OS): hardware e driver, aggiornamenti, menu d'avvio.

Qube OS è un'immagine bootc (Fedora Atomic, base Bazzite) in tre varianti, che differiscono solo per i
driver grafici. Tutti gli altri driver (Wi-Fi, Bluetooth, controller Xbox/PlayStation/Switch, audio) sono
uguali in tutte le varianti:

  qubeos               AMD, Intel e NVIDIA molto vecchie (driver liberi Mesa)
  qubeos-nvidia        NVIDIA GeForce GTX 16xx, RTX 20xx e successive (driver NVIDIA open)
  qubeos-nvidia-legacy NVIDIA GeForce GTX 750–1080 (Maxwell e Pascal: driver NVIDIA proprietario)

detect() legge l'hardware (lspci, /sys) e recommended() dice la variante giusta; switch() cambia variante
(bootc switch: si scarica l'immagine con i driver, al riavvio si usa quella; la precedente resta per tornare
indietro). Le funzioni che toccano il sistema passano da /usr/libexec/qube/qube-system (pkexec, consentito
agli utenti del posto senza password dalla regola polkit di Qube OS).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import log

REGISTRY = os.environ.get("QUBE_OS_REGISTRY", "ghcr.io/qubeteam")
VARIANTS = {
    "qubeos": "AMD, Intel e altre schede (driver liberi)",
    "qubeos-nvidia": "NVIDIA GeForce GTX 16xx / RTX (driver NVIDIA)",
    "qubeos-nvidia-legacy": "NVIDIA GeForce GTX 750–1080 (driver NVIDIA proprietario)",
}
HELPER = "/usr/libexec/qube/qube-system"
STATE = Path("/var/lib/qube")
# famiglie NVIDIA dal nome del chip in lspci ("NVIDIA Corporation AD104 [GeForce RTX 4070]")
NV_OPEN = ("TU", "GA", "AD", "GB", "GH", "GN")        # Turing e successive: moduli open
NV_LEGACY = ("GM", "GP")                              # Maxwell, Pascal: driver chiuso (ramo 580)
NV_TOO_OLD = ("GK", "GF", "GT", "G9", "G8", "MCP", "NV")   # Kepler e precedenti: solo nouveau


@dataclass
class Gpu:
    vendor: str            # amd, intel, nvidia, other
    name: str
    chip: str = ""
    family: str = ""       # NVIDIA: open, legacy, old


@dataclass
class Hardware:
    gpus: list = field(default_factory=list)
    wifi: list = field(default_factory=list)
    bluetooth: list = field(default_factory=list)
    controllers: list = field(default_factory=list)
    cpu: str = ""
    ram_gb: float = 0.0
    handheld: str = ""
    missing: list = field(default_factory=list)   # dispositivi senza driver (nessun modulo del kernel)


def _run(argv: list[str], timeout: float = 20, stdin: str | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout, input=stdin)
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _lspci() -> list[dict]:
    """lspci -vmmnnk: un dizionario per dispositivo (Class, Vendor, Device, Driver…)."""
    code, out = _run(["lspci", "-vmmnnk"])
    devs, cur = [], {}
    for ln in out.splitlines():
        if not ln.strip():
            if cur:
                devs.append(cur)
            cur = {}
            continue
        k, _, v = ln.partition(":")
        cur[k.strip()] = v.strip()
    if cur:
        devs.append(cur)
    return devs


def _nv_family(text: str) -> tuple[str, str]:
    m = re.search(r"\b(TU|GA|AD|GB|GH|GN|GM|GP|GK|GF|GT|G9|G8|MCP|NV)\d{2,3}[A-Z]?\b", text)
    if not m:
        return "", "open" if re.search(r"RTX|GTX 16", text) else ""
    chip = m.group(0)
    fam = "open" if chip.startswith(NV_OPEN) else "legacy" if chip.startswith(NV_LEGACY) else "old"
    return chip, fam


def detect() -> Hardware:
    hw = Hardware()
    for d in _lspci():
        cls, vendor, dev = d.get("Class", ""), d.get("Vendor", ""), d.get("Device", "")
        text = f"{vendor} {dev}"
        if re.search(r"VGA|3D|Display", cls):
            v = ("nvidia" if "[10de]" in vendor else "amd" if "[1002]" in vendor else
                 "intel" if "[8086]" in vendor else "other")
            chip, fam = _nv_family(dev) if v == "nvidia" else ("", "")
            hw.gpus.append(Gpu(v, re.sub(r"\s*\[[0-9a-f]{4}\]", "", dev), chip, fam))
        elif re.search(r"Network controller|Wireless", cls):
            hw.wifi.append(re.sub(r"\s*\[[0-9a-f]{4}\]", "", text))
            if not d.get("Driver"):
                hw.missing.append(re.sub(r"\s*\[[0-9a-f]{4}\]", "", text))
    for p in Path("/sys/class/bluetooth").glob("hci*"):
        hw.bluetooth.append(p.name)
    try:
        for block in Path("/proc/bus/input/devices").read_text().split("\n\n"):
            if "js" in block and "H: Handlers=" in block:
                m = re.search(r'N: Name="([^"]+)"', block)
                if m and m.group(1) not in hw.controllers:
                    hw.controllers.append(m.group(1))
    except OSError:
        pass
    try:
        hw.cpu = next(ln.split(":", 1)[1].strip() for ln in open("/proc/cpuinfo") if ln.startswith("model name"))
        hw.ram_gb = round(int(next(ln.split()[1] for ln in open("/proc/meminfo") if ln.startswith("MemTotal")))
                          / 1024 ** 2, 1)
    except (OSError, StopIteration, ValueError):
        pass
    try:
        product = Path("/sys/devices/virtual/dmi/id/product_name").read_text().strip()
        if product in ("Jupiter", "Galileo", "ROG Ally RC71L", "ROG Ally X RC72LA") or "Legion Go" in product:
            hw.handheld = product
    except OSError:
        pass
    return hw


def recommended(hw: Hardware) -> str:
    """La variante con i driver giusti. Con due schede (portatili ibridi) decide la NVIDIA."""
    nv = [g for g in hw.gpus if g.vendor == "nvidia"]
    if nv:
        fam = nv[0].family
        if fam == "open":
            return "qubeos-nvidia"
        if fam == "legacy":
            return "qubeos-nvidia-legacy"
    return "qubeos"


def describe(hw: Hardware) -> list[str]:
    """Righe per l'utente: cosa c'è e con quali driver va."""
    out = []
    for g in hw.gpus:
        drv = {"amd": "driver AMD liberi (Mesa)", "intel": "driver Intel liberi (Mesa)"}.get(g.vendor, "")
        if g.vendor == "nvidia":
            drv = {"open": "driver NVIDIA", "legacy": "driver NVIDIA proprietario",
                   "old": "troppo vecchia per i driver NVIDIA: driver liberi, prestazioni ridotte"}.get(
                       g.family, "driver NVIDIA")
        out.append(f"{g.name} · {drv}" if drv else g.name)
    if hw.wifi:
        out.append("Wi-Fi: " + ", ".join(hw.wifi))
    if hw.bluetooth:
        out.append("Bluetooth pronto (anche per i controller)")
    for c in hw.controllers:
        out.append(f"Controller: {c}")
    for m in hw.missing:
        out.append(f"Senza driver: {m}")
    return out


# --------------------------------------------------------------------------- immagine e aggiornamenti
def status() -> dict:
    """bootc status in JSON: immagine in uso, aggiornamento pronto, immagine precedente."""
    code, out = _run(["bootc", "status", "--format=json"], timeout=30)
    if code != 0:
        return {}
    try:
        st = json.loads(out).get("status", {})
    except ValueError:
        return {}

    def img(entry):
        try:
            return entry["image"]["image"]["image"]
        except (KeyError, TypeError):
            return ""
    return {"booted": img(st.get("booted")), "staged": img(st.get("staged")),
            "rollback": img(st.get("rollback")),
            "version": ((st.get("booted") or {}).get("image") or {}).get("version", "")}


def current_variant() -> str:
    ref = status().get("booted", "")
    name = ref.rsplit("/", 1)[-1].split(":", 1)[0]
    return name if name in VARIANTS else ""


def helper(*args: str, timeout: float = 3600) -> tuple[int, str]:
    """Le operazioni da amministratore, attraverso il programma di Qube OS (pkexec)."""
    if not Path(HELPER).exists():
        return 127, "Disponibile solo su Qube OS"
    return _run(["pkexec", HELPER, *args], timeout=timeout)


def switch(variant: str) -> tuple[bool, str]:
    if variant not in VARIANTS:
        return False, "variante sconosciuta"
    code, out = helper("switch", variant)
    log.info("Qube OS: passaggio a %s: codice %s", variant, code)
    return code == 0, out.strip().splitlines()[-1] if out.strip() else ""


def update() -> tuple[bool, str]:
    code, out = helper("update")
    return code == 0, out.strip().splitlines()[-1] if out.strip() else ""


def rollback() -> tuple[bool, str]:
    code, out = helper("rollback")
    return code == 0, out.strip().splitlines()[-1] if out.strip() else ""


# --------------------------------------------------------------------------- menu d'avvio
BOOT_MODES = [("auto", "Solo se c'è un altro sistema"), ("always", "Sempre"), ("never", "Mai")]


def boot_info() -> dict:
    """/var/lib/qube/boot.json, scritto all'avvio da qube-bootcheck: altri sistemi trovati e quelli nuovi."""
    try:
        return json.loads((STATE / "boot.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_boot(mode: str, theme: dict) -> tuple[bool, str]:
    """Menu d'avvio: quando mostrarlo e con che colori (quelli del tema di Qube)."""
    data = json.dumps({"mode": mode, **theme})
    code, out = helper("boot", data, timeout=120)
    return code == 0, out.strip()


def boot_theme(settings) -> dict:
    """I colori del tema scelto, per il menu d'avvio."""
    import theme
    return {"accent": settings.accent_color or theme.ACCENT, "background": theme.BG, "text": theme.TEXT,
            "muted": theme.MUTED, "style": settings.ui_style}


def ack_new_systems() -> None:
    helper("boot-ack", timeout=30)
