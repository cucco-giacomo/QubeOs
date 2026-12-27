"""L'installer di Qube OS: la prima metà della configurazione, dalla ISO live, tutta col controller.

Stessa grafica e stessi passi della prima configurazione di Qube (oobe.Wizard): lingua, controller (anche
Bluetooth: i driver sono già nella ISO) e prova del controller; poi i passi del sistema: termini e privacy,
rete, hardware e driver, disco, utente, riepilogo, installazione. Al primo avvio del sistema installato la
configurazione riprende da dove l'installer si è fermato (schermo, audio, libreria, tema): le scelte passano
con /var/lib/qube/install.json (vedi qube-install e qube-firstboot).
"""
from __future__ import annotations

import threading
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QLineEdit

import log
import osinstall
import i18n
import qubeos
import sounds
import theme
from oobe import Opt, Screen, Wizard

INSTALL_SECTIONS = ("Lingua", "Controller", "Prova", "Termini", "Rete", "Hardware", "Disco", "Utente", "Installazione")
S_LANG, S_PAD, S_TEST, S_TERMS, S_NET, S_HW, S_DISK, S_USER, S_INST = range(9)


class InstallerWizard(Wizard):
    SECTION_NAMES = INSTALL_SECTIONS

    def __init__(self, owner):
        self.hw = None
        self.disk_list = None
        self.disk = None
        self.mode = "disk"
        self.variant = "qubeos"
        self.user_name = ""
        self.password = ""
        self.accepted = False
        self.bt_found: list = []
        self.bt_busy = ""
        self.wifi: list | None = None
        self.net_busy = ""
        self.job: osinstall.Install | None = None
        self.text_scroll = 0.0
        self._poll = None
        super().__init__(owner)
        threading.Thread(target=self._probe, daemon=True).start()    # hardware e dischi intanto che si sceglie

    def _probe(self):
        hw = qubeos.detect()
        disks = osinstall.disks()
        self.ui_call.emit(lambda: self._probed(hw, disks))

    def _probed(self, hw, disks):
        self.hw, self.disk_list = hw, disks
        self.variant = qubeos.recommended(hw)
        log.info("Installer: hardware %s; consigliata %s; dischi %s", qubeos.describe(hw), self.variant,
                 [d["path"] for d in disks])
        if self.key in ("hardware", "disk"):
            self._go(self.key, 1, record=False)

    # ------------------------------------------------------------------ percorso
    def _flow(self) -> list[str]:
        s = self.ctl.settings
        out = ["language", "bt"] if not self.has_pad_now() else ["language"]
        out += ["pad", "swap_ab", "swap_xy"] + (["swap_ui"] if s.swap_ab or s.swap_xy else []) + ["pad_ready", "test"]
        out += ["terms", "privacy"]
        if not osinstall.online():
            out.append("network")
        out += ["hardware", "disk"]
        if self.disk is not None and self.disk.get("can_alongside"):
            out.append("mode")
        out += ["name", "password", "summary", "installing", "finished"]
        return out

    def _go(self, key: str, direction: int, record: bool = True):
        super()._go(key, direction, record)
        if self._note and self.screen is not None:      # un errore da dire: al posto del sottotitolo
            self.screen.sub, self._note = self._note, ""

    def _say(self, msg: str):
        if self.screen is not None:
            self.screen.sub = msg
        self.update()

    def has_pad_now(self) -> bool:
        return self.owner.has_pad() if hasattr(self.owner, "has_pad") else False

    def _back(self):
        if self.key in ("installing", "finished"):
            sounds.play("blocked")
            return
        super()._back()

    # ------------------------------------------------------------------ controller Bluetooth
    def _s_bt(self):
        sub = ("Tieni premuto il tasto di associazione del controller (Xbox: il tasto sopra; PlayStation: "
               "Share + PS; Switch: il tasto sul bordo), poi «Cerca»")
        opts = [Opt("scan", "Cerca…" if self.bt_busy == "scan" else "Cerca controller", icon="search")]
        for d in self.bt_found:
            opts.append(Opt(d["id"], d["name"], "Associazione…" if self.bt_busy == d["id"] else "Associa",
                            icon="gamepad"))
        opts.append(Opt("skip", "Uso un controller col cavo o la tastiera", icon="keyboard"))

        def choose(v):
            if v == "skip":
                return None
            if self.bt_busy:
                return False
            self.bt_busy = v
            threading.Thread(target=self._bt_job, args=(v,), daemon=True).start()
            self._go("bt", 1, record=False)
            return False
        return Screen("bt", S_PAD, "Collega il controller", sub, options=opts, get=lambda: "scan", choose=choose)

    def _bt_job(self, what):
        import network
        if what == "scan":
            network.bt_set_radio(True)
            found = network.bt_scan(10)
            err = ""
        else:
            err = network.bt_pair(what)
            found = self.bt_found
        self.ui_call.emit(lambda: self._bt_done(what, found, err))

    def _bt_done(self, what, found, err):
        self.bt_busy = ""
        self.bt_found = found
        if what != "scan":
            if err:
                sounds.play("error")
                self._note = err
            else:
                sounds.play("toggle")
                QTimer.singleShot(400, lambda: self._next() if self.key == "bt" else None)
                return
        if self.key == "bt":
            self._go("bt", 1, record=False)

    # ------------------------------------------------------------------ termini
    def _s_terms(self):
        return self._text_screen("terms", S_TERMS, "Termini di servizio", "terms",
                                 [Opt("yes", "Accetto", icon="check"), Opt("no", "Non accetto", icon="close")])

    def _s_privacy(self):
        return self._text_screen("privacy", S_TERMS, "Privacy", "privacy",
                                 [Opt("yes", "Ho capito", icon="check")])

    def _text_screen(self, key, section, title, doc, opts):
        lang = (self.pending.get("language") or self.ctl.settings.language or "it")[:2]
        body = osinstall.legal_text(doc, lang) or "Testo non disponibile."
        self.text_scroll = 0.0

        def choose(v):
            if v == "no":
                sounds.play("blocked")
                self._say("Per installare Qube OS servono i termini accettati")
                return False
            if key == "terms":
                self.accepted = True
        sc = Screen(key, section, title, "Su e giù per leggere", kind="text", options=opts, get=lambda: "yes",
                    choose=choose)
        sc.body = body
        return sc

    def _paint_kind_text(self, p: QPainter, w, h, a, acc, text, muted):
        px = self._px
        sc = self.screen
        box = QRectF(w * 0.2, h * 0.335, w * 0.6, h * 0.30)
        bg = QColor(0, 0, 0, 110) if QColor(text).lightness() > 128 else QColor(255, 255, 255, 150)
        p.setOpacity(a)
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(box, px(14), px(14))
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(10, int(px(20))))
        p.setFont(f)
        p.setPen(text)
        inner = box.adjusted(px(28), px(22), -px(28), -px(22))
        p.save()
        p.setClipRect(inner)
        flags = Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop
        full = p.boundingRect(QRectF(0, 0, inner.width(), 100000), flags, sc.body)
        self._text_max = max(0.0, full.height() - inner.height())
        self.text_scroll = min(self.text_scroll, self._text_max)
        p.drawText(QRectF(inner.x(), inner.y() - self.text_scroll, inner.width(), full.height() + px(10)), flags,
                   sc.body)
        p.restore()
        if self._text_max > 0:                              # barra di scorrimento
            frac = self.text_scroll / self._text_max
            bar_h = max(px(30), inner.height() * inner.height() / (inner.height() + self._text_max))
            p.setBrush(acc)
            p.drawRoundedRect(QRectF(box.right() - px(10), inner.y() + (inner.height() - bar_h) * frac, px(4), bar_h),
                              px(2), px(2))
        p.setOpacity(1.0)
        return h * 0.655

    def _key_kind_text(self, k) -> bool:
        if k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_PageUp, Qt.Key_PageDown):
            step = self._px(60) * (4 if k in (Qt.Key_PageUp, Qt.Key_PageDown) else 1)
            self.text_scroll = max(0.0, min(getattr(self, "_text_max", 0.0),
                                            self.text_scroll + (step if k in (Qt.Key_Down, Qt.Key_PageDown) else -step)))
            self.update()
            return True
        return False

    # ------------------------------------------------------------------ rete
    def _s_network(self):
        if self.wifi is None and not self.net_busy:
            self.net_busy = "scan"
            threading.Thread(target=self._wifi_scan, daemon=True).start()
        opts = [Opt(n["ssid"], n["ssid"], f"{n['signal']}%" + (" · protetta" if n["secured"] else ""), icon="wifi")
                for n in (self.wifi or [])[:8]]
        if not osinstall.netinstall():
            opts.append(Opt("rescan", "Cerca di nuovo", "Con un cavo o l'hotspot USB la rete arriva da sola",
                            icon="refresh"))
            opts.append(Opt("skip", "Installa senza rete", "Gli aggiornamenti dopo, appena c'è la connessione",
                            icon="close"))
        else:
            opts.append(Opt("rescan", "Cerca di nuovo", "Questa chiavetta scarica Qube OS: serve Internet",
                            icon="refresh"))
        sub = "Cerco le reti Wi-Fi…" if self.net_busy == "scan" else \
            ("Connessione…" if self.net_busy else
             (getattr(self, "wifi_err", "") if not self.wifi and getattr(self, "wifi_err", "") else
              "Con la rete Qube OS scarica i driver giusti già adesso"))

        def choose(v):
            if v == "skip":
                return None
            if v == "rescan":
                if osinstall.online():
                    return None
                self.wifi = None
                self._go("network", 1, record=False)
                return False
            net = next((n for n in self.wifi or [] if n["ssid"] == v), None)
            if net is None or self.net_busy:
                return False
            if net["secured"] and not net["saved"]:
                self._ask_text(f"Password di «{v}»", "", lambda pw: self._wifi_connect(v, pw), secret=True)
            else:
                self._wifi_connect(v, None)
            return False
        return Screen("network", S_NET, "Connettiti a Internet", sub, options=opts, get=lambda: "skip", choose=choose)

    def _wifi_scan(self):
        import network
        import time
        if not network.wifi_status()["available"]:
            self.ui_call.emit(lambda: self._wifi_found([], "Nessuna scheda Wi-Fi trovata: usa un cavo o l'hotspot USB del telefono"))
            return
        network.wifi_radio_on()
        nets, err = [], ""
        # appena avviato, il Wi-Fi può metterci qualche secondo a vedere le reti: si riprova un paio di volte
        for _ in range(3):
            nets, err = network.wifi_networks()
            if nets:
                break
            network.wifi_rescan()
            time.sleep(5)
        self.ui_call.emit(lambda: self._wifi_found(nets, err or ("" if nets else "Nessuna rete Wi-Fi trovata")))

    def _wifi_found(self, nets, err=""):
        self.wifi, self.net_busy, self.wifi_err = nets, "", err
        if self.key == "network":
            self._go("network", 1, record=False)

    def _wifi_connect(self, ssid, pw):
        import network
        self.net_busy = ssid
        self._go("network", 1, record=False)

        def job():
            err = network.wifi_connect(ssid, pw)
            self.ui_call.emit(lambda: self._wifi_connected(err))
        threading.Thread(target=job, daemon=True).start()

    def _wifi_connected(self, err):
        self.net_busy = ""
        if err:
            sounds.play("error")
            self._note = err
            self._go("network", 1, record=False)
        else:
            sounds.play("toggle")
            self._next()

    # ------------------------------------------------------------------ hardware
    def _s_hardware(self):
        if self.hw is None:
            return self._wait_screen("hardware", S_HW, "Guardo com'è fatto il tuo PC")
        lines = qubeos.describe(self.hw)
        variants = [Opt(self.variant, "Driver consigliati", qubeos.VARIANTS[self.variant], icon="check")]
        variants += [Opt(k, "Altri driver", d, icon="gear") for k, d in qubeos.VARIANTS.items() if k != self.variant]

        def choose(v):
            self.variant = v
        sc = Screen("hardware", S_HW, "Il tuo PC", "Ho già messo i driver: Wi-Fi, Bluetooth, controller e audio",
                    kind="text", options=variants, get=lambda: self.variant, choose=choose)
        sc.body = "\n".join("•  " + ln for ln in lines) or "Nessun dispositivo particolare trovato."
        return sc

    def _wait_screen(self, key, section, title):
        QTimer.singleShot(500, lambda: self._go(key, 1, record=False) if self.key == key else None)
        sc = Screen(key, section, title, "Un momento…", kind="text", options=[])
        sc.body = "…"
        return sc

    # ------------------------------------------------------------------ disco
    def _s_disk(self):
        if self.disk_list is None:
            return self._wait_screen("disk", S_DISK, "Cerco i dischi")
        opts = []
        for d in self.disk_list:
            bits = [f"{d['size_gb']} GB"]
            if d["systems"]:
                bits.append("c'è " + ", ".join(d["systems"]))
            if d["usb"]:
                bits.append("USB")
            opts.append(Opt(d["path"], d["name"], " · ".join(bits), icon="disc"))
        if not opts:
            opts = [Opt("none", "Nessun disco adatto", f"Serve un disco da almeno {osinstall.MIN_GB} GB", icon="close")]

        def choose(v):
            d = next((x for x in self.disk_list if x["path"] == v), None)
            if d is None:
                sounds.play("blocked")
                return False
            if d["bitlocker"]:
                self._note = "Sul disco c'è BitLocker: disattivalo da Windows prima di installare accanto"
            self.disk = d
            self.mode = "alongside" if d["can_alongside"] else "disk"     # mai cancellare per scelta di serie
        return Screen("disk", S_DISK, "Dove installo Qube OS?", "", options=opts,
                      get=lambda: self.disk["path"] if self.disk else (opts[0].value if opts else ""), choose=choose)

    def _s_mode(self):
        d = self.disk
        others = ", ".join(d["systems"])
        opts = [Opt("alongside", f"Accanto a {others}", f"Nei {d['free_gb']} GB liberi · all'accensione scegli quale",
                    icon="check"),
                Opt("disk", "Cancella tutto il disco", f"{others} e tutti i file spariscono", icon="close")]

        def choose(v):
            self.mode = v
        return Screen("mode", S_DISK, f"Sul disco c'è {others}", "", options=opts, get=lambda: self.mode,
                      choose=choose)

    # ------------------------------------------------------------------ utente
    def _s_name(self):
        name = self.user_name or self.ctl.settings.profile_name

        def choose(v):
            if v == "edit" or not name:
                self._ask_text("Come ti chiami?", name, self._name_set)
                return False
            self.user_name = name
        opts = ([Opt("ok", f"Sono {name}", icon="check")] if name else []) + \
            [Opt("edit", "Scrivi il tuo nome" if not name else "Cambia nome", icon="edit")]
        return Screen("name", S_USER, "Come ti chiami?", "Sarà anche il nome del tuo utente", options=opts,
                      get=lambda: "ok", choose=choose)

    def _name_set(self, t):
        t = " ".join((t or "").split())[:24]
        if t:
            self.user_name = t
            self._set(profile_name=t)
            self._next()

    def _s_password(self):
        def choose(v):
            if v == "set":
                self._ask_text("Password", "", self._pw_set, secret=True)
                return False
            self.password = ""
        return Screen("password", S_USER, "Vuoi una password?",
                      "Senza password Qube OS si accende direttamente, come una console",
                      options=[Opt("none", "Senza password", icon="play"),
                               Opt("set", "Imposta una password", "Serve anche per il desktop", icon="shield")],
                      get=lambda: "set" if self.password else "none", choose=choose)

    def _pw_set(self, t):
        self.password = t or ""
        self._next()

    def _ask_text(self, title, value, done, secret=False):
        from firstrun import _make_prompt
        if self._prompt is None:
            self._prompt = _make_prompt(self, max(0.6, self.height() / 1080), "")
        self._prompt.edit.setEchoMode(QLineEdit.Password if secret else QLineEdit.Normal)

        def finish(t):
            self._prompt.edit.setEchoMode(QLineEdit.Normal)
            self.setFocus()
            done(t)
        self._prompt.ask(title, value, finish, select=True)

    # ------------------------------------------------------------------ riepilogo e installazione
    def _s_summary(self):
        d = self.disk or {}
        where = (f"accanto a {', '.join(d.get('systems', []))} su {d.get('name', '')}" if self.mode == "alongside"
                 else f"su tutto il disco {d.get('name', '')} ({d.get('size_gb', '?')} GB): il contenuto sparisce")
        body = "\n".join([
            f"•  Qube OS {where}",
            f"•  Driver: {qubeos.VARIANTS.get(self.variant, self.variant)}",
            "•  " + i18n.trf("Utente: {} (con password)" if self.password else "Utente: {} (senza password)",
                             self.user_name or i18n.tr("Giocatore")),
            "•  Controller e reti Wi-Fi collegati adesso restano collegati",
            "•  Al primo avvio scegli schermo, audio, libreria e tema",
        ])

        def choose(v):
            if v == "back":
                self._back()
                return False
            self._go("installing", 1)
            return False
        sc = Screen("summary", S_INST, "Tutto pronto per installare", "Tieni il PC collegato alla corrente",
                    kind="text", options=[Opt("go", "Installa", icon="check"), Opt("back", "Indietro", icon="back")],
                    get=lambda: "go", choose=choose)
        sc.body = body
        return sc

    def _qube_choices(self) -> dict:
        s = self.ctl.settings
        out = {k: getattr(s, k) for k in ("controller_type", "swap_ab", "swap_xy", "swap_ui", "mapping_profiles")}
        out["language"] = self.pending.get("language", s.language)
        out["profile_name"] = self.user_name
        return out

    def _s_installing(self):
        if self.job is None:
            plan = osinstall.make_plan(self.disk, self.mode, self.variant, self.user_name, self.password,
                                       self._qube_choices().get("language") or "it", self._qube_choices())
            self.password = ""
            self.job = osinstall.Install(plan).start()
            self._poll = QTimer(self, interval=250, timeout=self._install_tick)
            self._poll.start()
        return Screen("installing", S_INST, "Installo Qube OS", "Non spegnere il PC", kind="progress", options=[])

    def _install_tick(self):
        j = self.job
        self.update()
        if j.error:
            self._poll.stop()
            sounds.play("error")
            self._go("failed", 1)
        elif j.done:
            self._poll.stop()
            sounds.play("toggle")
            self._go("finished", 1)

    def _paint_kind_progress(self, p: QPainter, w, h, a, acc, text, muted):
        px = self._px
        j = self.job
        pct = j.pct if j else 0
        bar = QRectF(w * 0.25, h * 0.50, w * 0.5, px(14))
        p.setOpacity(a)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 40))
        p.drawRoundedRect(bar, px(7), px(7))
        p.setBrush(acc)
        p.drawRoundedRect(QRectF(bar.x(), bar.y(), bar.width() * pct / 100, bar.height()), px(7), px(7))
        f = QFont(theme.FONT_FAMILY)
        f.setPixelSize(max(10, int(px(24))))
        p.setFont(f)
        p.setPen(text)
        p.drawText(QRectF(0, bar.bottom() + px(24), w, px(40)), Qt.AlignHCenter, f"{j.msg if j else ''}  ·  {pct}%")
        p.setOpacity(1.0)
        return None

    def _s_finished(self):
        mok = self.job is not None and self.job.mok
        sub = ("Togli la chiavetta e premi A. Al riavvio compare una schermata blu (Secure Boot): con la tastiera "
               "scegli «Enroll MOK», «Continue», «Yes» e scrivi la password universalblue") if mok else \
            "Togli la chiavetta e premi A: Qube OS si accende e finisce la configurazione"

        def choose(_v):
            osinstall.reboot()
            return False
        return Screen("finished", S_INST, "Installazione completata", sub,
                      options=[Opt("reboot", "Riavvia", icon="refresh")], get=lambda: "reboot", choose=choose)

    def _s_failed(self):
        err = self.job.error if self.job else ""

        def choose(v):
            if v == "retry":
                self.job = None
                self._go("summary", -1, record=False)
            else:
                osinstall.reboot()
            return False
        return Screen("failed", S_INST, "Installazione non riuscita", err[:140],
                      options=[Opt("retry", "Riprova", icon="refresh"), Opt("reboot", "Riavvia", icon="power")],
                      get=lambda: "retry", choose=choose)

    def _finish(self):                                   # mai: l'installer finisce col riavvio
        return
