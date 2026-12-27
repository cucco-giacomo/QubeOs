"""Wi-Fi e Bluetooth per Impostazioni › Wi-Fi e Bluetooth.

Wi-Fi: NetworkManager con nmcli in modalità «terse» (-t: campi separati da ':' con i ':' dei valori
preceduti da '\\'), che non cambia con la lingua del sistema.
Bluetooth: BlueZ con bluetoothctl. Le funzioni sono bloccanti: vanno chiamate da un thread.
"""
from __future__ import annotations

import re
import subprocess
import time

import log


def _run(argv: list, timeout: float = 15, stdin: str | None = None) -> tuple[int, str]:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout,
                           input=stdin, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _fields(line: str) -> list[str]:
    """Una riga di nmcli -t: i ':' veri separano, quelli preceduti da '\\' fanno parte del valore."""
    out, cur, esc = [], "", False
    for ch in line:
        if esc:
            cur += ch
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def _err(text: str, fallback: str) -> str:
    t = text.strip().splitlines()
    msg = t[-1] if t else fallback
    return re.sub(r"^Error:\s*", "", msg)[:160]


# --- Wi-Fi --------------------------------------------------------------------------------------

def wifi_status() -> dict:
    """{available, connected, ssid, signal, interface}."""
    st = {"available": False, "connected": False, "ssid": "", "signal": None, "interface": ""}
    code, text = _run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"])
    if code != 0:
        return st
    for ln in text.splitlines():
        f = _fields(ln)
        if len(f) >= 3 and f[1] == "wifi":
            st["available"], st["interface"] = True, f[0]
            break
    if not st["available"]:
        return st
    code, text = _run(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL", "device", "wifi", "list", "--rescan", "no"])
    for ln in text.splitlines():
        f = _fields(ln)
        if len(f) >= 3 and f[0] == "yes":
            st.update(connected=True, ssid=f[1], signal=int(f[2]) if f[2].isdigit() else None)
            break
    return st


def wifi_radio_on():
    """Accende il Wi-Fi se era spento (nella ISO può partire spento)."""
    _run(["nmcli", "radio", "wifi", "on"])


def wifi_rescan():
    _run(["nmcli", "device", "wifi", "rescan"], timeout=15)


def wifi_profiles() -> list[str]:
    code, text = _run(["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"])
    return [f[0] for f in map(_fields, text.splitlines()) if len(f) >= 2 and f[1] == "802-11-wireless"]


def wifi_networks() -> tuple[list[dict], str]:
    """([{ssid, signal, secured, saved}], errore)."""
    code, text = _run(["nmcli", "-t", "-f", "SSID,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "auto"],
                      timeout=25)
    if code != 0:
        return [], _err(text, "Wi-Fi non disponibile")
    saved = set(wifi_profiles())
    nets: dict[str, dict] = {}
    for ln in text.splitlines():
        f = _fields(ln)
        if len(f) < 3 or not f[0]:
            continue
        sig = int(f[1]) if f[1].isdigit() else 0
        n = nets.get(f[0])
        if n is None or sig > n["signal"]:
            nets[f[0]] = {"ssid": f[0], "signal": sig, "secured": f[2] not in ("", "--"), "saved": f[0] in saved}
    return sorted(nets.values(), key=lambda n: -n["signal"]), ""


def wifi_connect(ssid: str, password: str | None = None, interface: str = "") -> str:
    """Si collega alla rete (NetworkManager salva il profilo). "" se riuscito, altrimenti il motivo.
    La password passa da stdin (--ask), non dalla riga di comando, così non si vede tra i processi."""
    if password is None and ssid in wifi_profiles():
        argv = ["nmcli", "connection", "up", "id", ssid]
        code, text = _run(argv, timeout=45)
    else:
        argv = ["nmcli", "--ask", "device", "wifi", "connect", ssid]
        if interface:
            argv += ["ifname", interface]
        code, text = _run(argv, timeout=45, stdin=(password or "") + "\n")
    log.info("Wi-Fi: connessione a una rete: codice %s", code)
    return "" if code == 0 else _err(text, "connessione non riuscita")


def wifi_wait_connected(ssid: str, seconds: float = 12) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        st = wifi_status()
        if st["connected"] and st["ssid"] == ssid:
            return True
        time.sleep(1)
    return False


def wifi_disconnect() -> str:
    st = wifi_status()
    if not st["interface"]:
        return "Wi-Fi non disponibile"
    code, text = _run(["nmcli", "device", "disconnect", st["interface"]])
    return "" if code == 0 else _err(text, "non riuscito")


def wifi_forget(ssid: str) -> str:
    code, text = _run(["nmcli", "connection", "delete", "id", ssid])
    return "" if code == 0 else _err(text, "non riuscito")


# --- Bluetooth ----------------------------------------------------------------------------------

def _bt(*args, timeout: float = 15) -> tuple[int, str]:
    return _run(["bluetoothctl", *args], timeout=timeout)


def _bt_devices(which: str = "") -> list[tuple[str, str]]:
    code, text = _bt("devices", *([which] if which else []))
    out = []
    for ln in text.splitlines():
        m = re.match(r"Device ([0-9A-F:]{17}) (.*)", ln.strip())
        if m:
            out.append((m.group(1), m.group(2)))
    return out


def _bt_info(mac: str) -> dict:
    code, text = _bt("info", mac)
    info = {}
    for ln in text.splitlines():
        k, _, v = ln.strip().partition(": ")
        if v:
            info[k] = v
    return info


def bt_status() -> dict:
    """{available, on, devices: [{id, name, paired, connected}], error}."""
    code, text = _bt("show")
    if code != 0 or "Controller" not in text:
        return {"available": False, "on": False, "devices": [], "error": "unavailable"}
    on = bool(re.search(r"Powered: yes", text))
    devs = []
    for mac, name in _bt_devices("Paired"):
        info = _bt_info(mac)
        devs.append({"id": mac, "name": info.get("Alias", name), "paired": True,
                     "connected": info.get("Connected") == "yes"})
    return {"available": True, "on": on, "devices": devs, "error": ""}


def bt_set_radio(on: bool) -> str:
    if on:
        _run(["rfkill", "unblock", "bluetooth"])
    code, text = _bt("power", "on" if on else "off")
    return "" if code == 0 else _err(text, "non riuscito")


def bt_scan(seconds: int = 12) -> list[dict]:
    """Dispositivi vicini non associati (da mettere in modalità di associazione prima della ricerca)."""
    _bt("--timeout", str(seconds), "scan", "on", timeout=seconds + 10)
    paired = {m for m, _ in _bt_devices("Paired")}
    return [{"id": mac, "name": name, "paired": False, "connected": False}
            for mac, name in _bt_devices() if mac not in paired and name.replace("-", ":") != mac]


def bt_pair(device_id: str) -> str:
    """Associa, rende attendibile (si ricollega da solo) e collega. I controller non chiedono codici."""
    code, text = _bt("pair", device_id, timeout=40)
    if code != 0 and "AlreadyExists" not in text:
        return PAIRING_ERRORS.get(_bt_error(text), _err(text, "associazione non riuscita"))
    _bt("trust", device_id)
    code, text = _bt("connect", device_id, timeout=30)
    return "" if code == 0 else _err(text, "associato ma non collegato: riaccendi il dispositivo")


def bt_unpair(device_id: str) -> str:
    code, text = _bt("remove", device_id)
    return "" if code == 0 else _err(text, "non riuscito")


def _bt_error(text: str) -> str:
    m = re.search(r"org\.bluez\.Error\.(\w+)", text)
    return m.group(1) if m else ""


PAIRING_ERRORS = {
    "AuthenticationTimeout": "tempo scaduto: metti il dispositivo in modalità di associazione e riprova",
    "AuthenticationFailed": "associazione rifiutata dal dispositivo",
    "AuthenticationRejected": "associazione rifiutata dal dispositivo",
    "ConnectionAttemptFailed": "il dispositivo non risponde: avvicinalo e riprova",
    "AuthenticationCanceled": "associazione annullata",
    "Failed": "associazione non riuscita",
    "NotReady": "il Bluetooth è spento",
}


def open_system_settings(page: str) -> None:
    """Le impostazioni di sistema (KDE) sulla pagina indicata: «bluetooth», «wifi»…; servono il desktop."""
    import linuxsys
    import spawn
    if linuxsys.in_gamescope():
        f = __import__("pathlib").Path.home() / ".config" / "qube" / "desktop-once"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"systemsettings kcm_{page}\n", encoding="utf-8")
        linuxsys.desktop_mode()
    else:
        spawn.run(["systemsettings", f"kcm_{page}"])
