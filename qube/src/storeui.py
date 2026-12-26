"""Scheda Store di qView: a sinistra le categorie (come Impostazioni), a destra gli elementi con l'anteprima dal vivo.
Nello Store A installa; in Impostazioni › Aspetto la stessa vista mostra solo ciò che è installato e A applica."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen

import hubui
import icons
import qstore
import skin
import sounds
import theme
from tiles import PAINTERS, Tile

NAV_CS = 4
SUB_CS = SUB_RS = 2


LOOK_EXTRA = ("altro", "Altre opzioni", "sliders")


def look_categories() -> list:
    return list(qstore.CATEGORIES) + [LOOK_EXTRA]


def builder(dash, current: str, mode: str = "store", bar: bool = False):
    """mode «store»: tutto il catalogo, A installa. mode «look» (Impostazioni › Aspetto): solo ciò che è
    installato, con l'anteprima, A applica."""
    s = dash.ctl.settings
    global _dash
    _dash = dash
    look = mode == "look"
    cats = list(qstore.CATEGORIES) + [LOOK_EXTRA] if look else list(qstore.STORE_CATEGORIES) + list(qstore.CATEGORIES)
    if not look and current == "apps":
        import appsart                       # logo e screenshot delle app (non inclusi): la prima volta
        appsart.fetch_all(done=lambda: __import__("covers").events().changed.emit())
    first = 0 if bar else NAV_CS            # menu globale: le categorie stanno in alto, niente elenco a sinistra

    def build(rows: int) -> list[Tile]:
        tiles = []
        for i, (key, title, icon) in enumerate([] if bar else cats):
            if key == "altro":
                sub = "Colori, forme, animazioni, guida…"
            else:
                n = len(qstore.installed_items(key, s) if look else qstore.items(key))
                sub = f"{n} installati" if look else f"{n} elementi"
            t = Tile("sc:" + key, "navrow", title=title, subtitle=sub, icon=icon, data=(key == current))
            t.col, t.row, t.cs, t.rs = 0, i, NAV_CS, 1
            tiles.append(t)
        per_col = max(1, rows // SUB_RS)
        if current == "altro":
            win = dash
            extra = [Tile("look:all", "action", title="Tutte le opzioni", icon="sliders",
                          subtitle="Colore, carattere, forme, selezione, guida, finestre…",
                          action=lambda: win.open_settings.emit("appearance")),
                     Tile("look:store", "action", title="Store", icon="store",
                          subtitle="Installa altri temi, caratteri, sfondi, suoni e icone",
                          action=lambda: win.open_store("themes"))]
            for j, t in enumerate(extra):
                t.col, t.row = hubui.grid_pos(j, len(extra), per_col, first)
                t.cs, t.rs = SUB_CS, SUB_RS
                tiles.append(t)
            return tiles
        # nello Store prima quello da scaricare, in fondo quello già installato (col segno ✓)
        its = qstore.installed_items(current, s) if look else qstore.store_items(current, s)
        if not its and current == "games":
            t = Tile("store:nogames", "action", title="Nessun gioco, per ora", icon="gamepad",
                     subtitle="Qui arriveranno i giochi da scaricare", action=lambda: sounds.play("blocked"))
            t.col, t.row = hubui.grid_pos(0, 1, per_col, first)
            t.cs, t.rs = SUB_CS, SUB_RS
            return tiles + [t]
        for j, it in enumerate(its):
            t = Tile("si:" + it.key, "storeitem", title=it.name, subtitle=it.desc, data=it)
            if look:
                t.badge = "In uso" if qstore.in_use(it, s) else ""
            else:
                t.badge = ""
                t.image = "installed" if qstore.installed(it, s) else ""
            t.col, t.row = hubui.grid_pos(j, len(its), per_col, first)
            t.cs, t.rs = SUB_CS, SUB_RS
            tiles.append(t)
        return tiles
    return build


def _refresh(dash, key: str):
    if "store" in dash.boards:                   # niente ricostruzione: si aggiornano le etichette
        dash.boards["store"].set_builder(dash._builder("store"), keep_key="si:" + key)


def activate(dash, tile: Tile) -> None:
    it: qstore.Item = tile.data
    if getattr(dash, "_store_mode", "store") == "look":
        apply(dash, it)
        return
    install(dash, it)


def install(dash, it: qstore.Item) -> None:
    """Lo Store installa e basta: il tema si sceglie poi in Impostazioni › Aspetto."""
    ctl = dash.ctl
    win = dash.window()
    s = ctl.settings
    if it.category in ("apps", "games"):
        install_app(dash, it)
        return
    if qstore.installed(it, s):
        sounds.play("enter")
        win.toast(f"{it.name} è già installato · sceglilo in Impostazioni › Aspetto")
        return

    def mark():
        keys = list(ctl.settings.store_installed or [])
        if it.key not in keys:
            keys.append(it.key)
        ctl.update_settings(store_installed=keys)
        sounds.play("toggle")
        win.toast(f"{it.name}: installato · lo trovi in Impostazioni › Aspetto")
        _refresh(dash, it.key)

    if it.category == "fonts" and it.url:
        win.toast(f"Scarico {it.name}…")
        sounds.play("enter")

        def done(ok, msg):
            if not ok:
                sounds.play("error")
                win.toast(f"{it.name}: download non riuscito. Controlla la connessione")
                return
            theme.register_font(it.settings["ui_font"], it.name, it.files, it.body)
            mark()
        qstore.download_font(it, done)
        return
    if it.category == "sounds" and it.settings.get("ui_sound_pack"):
        if qstore.ensure_sound_pack(it.settings["ui_sound_pack"]) is None:
            sounds.play("error")
            win.toast(f"{it.name}: installazione non riuscita")
            return
    mark()


def install_app(dash, it: qstore.Item) -> None:
    """App della TV: compare nella scheda TV. Negozi, emulatori e programmi: si installano da Flathub.
    Un negozio già installato si apre: davanti a Qube se si accede col controller, altrimenti dal desktop."""
    ctl = dash.ctl
    win = dash.window()
    key = it.key[2:]
    fkey = it.settings.get("flatpak")
    if fkey:
        import flatapps
        if flatapps.busy(fkey):
            win.toast(f"{it.name}: installazione in corso…")
            return
        if flatapps.installed(fkey):
            sounds.play("enter")
            login = it.settings.get("login")
            if login == "desktop":
                win.toast(f"Accedi da desktop: {it.name} si apre sul desktop, chiudila per tornare a Qube")
                flatapps.login_on_desktop(fkey)
            elif flatapps.open_app(fkey):
                win.toast(f"Apro {it.name}…")
            return
        sounds.play("enter")

        def done(ok, msg):
            if ok:
                sounds.play("toggle")
                win.toast(f"{it.name}: installata" + (" · premi di nuovo per accedere" if it.settings.get("login")
                                                      else ""))
                if it.category == "games":
                    ctl.store.scan() if hasattr(ctl.store, "scan") else None
            else:
                sounds.play("error")
                win.toast(f"{it.name}: installazione non riuscita ({msg})")
            _refresh(dash, it.key)
        if flatapps.install(fkey, done):
            win.toast(f"Installo {it.name}… (qualche minuto)")
            _refresh(dash, it.key)
        return
    if qstore.installed(it, ctl.settings):
        sounds.play("enter")
        win.toast(f"{it.name} è già installata · la trovi in TV")
        return

    def refresh():
        _refresh(dash, it.key)
        for name in ("refresh_tv", "_tv_changed"):
            f = getattr(ctl, name, None)
            if callable(f):
                f()
                break
        nxe = getattr(dash, "nxe", None)
        if nxe is not None:
            nxe.reload("tv")
    keys = list(ctl.settings.tv_installed_apps or [])
    if key not in keys:
        keys.append(key)
    ctl.update_settings(tv_installed_apps=keys)
    sounds.play("toggle")
    win.toast(f"{it.name}: installata · la trovi in TV")
    refresh()


def apply(dash, it: qstore.Item) -> None:
    ctl = dash.ctl
    changes = qstore.changes(it, ctl.settings)
    if all(getattr(ctl.settings, k) == v for k, v in changes.items()):
        sounds.play("enter")
        return
    sounds.play("launch")                       # applicare un tema suona come l'avvio di un gioco
    ctl.update_settings(reopen_section=f"look:{it.category}:{it.key}", **changes)
    if it.category == "sounds":
        sounds.play("launch")                   # col pacchetto nuovo: si sente subito com'è
    big = ctl.big
    if big is not None:
        _refresh(big.dash, it.key)
        big.toast(f"{it.name}: applicato")


# --------------------------------------------------------------------------- anteprime
_cache: dict = {}
_dash = None            # lo Store si ridisegna quando arriva l'anteprima di un carattere


def _repaint():
    try:
        if _dash is not None:
            _dash.boards["store"].update()
            _dash.update()
    except RuntimeError:            # qView ricostruita nel frattempo
        pass
_SWAP = ("BG", "SURFACE", "SURFACE_2", "SURFACE_3", "BORDER", "BORDER_HOVER", "TEXT", "MUTED", "DISABLED")


def _theme_preview(it: qstore.Item, w: int, h: int) -> QImage:
    """Miniatura del tema: il suo sfondo, le schede e tre riquadri nel suo stile, coi suoi colori."""
    key = ("t", it.key, w, h)
    if key in _cache:
        return _cache[key]
    pv = it.preview
    style = theme.STYLES[pv["style"]]
    saved = {k: getattr(theme, k) for k in _SWAP + ("DARK", "TITLE_FAMILY", "SKIN", "STYLE")}
    img = QImage(w, h, QImage.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    try:
        for k, v in zip(_SWAP, theme.PALETTES[pv["palette"]]):
            setattr(theme, k, v)
        theme.DARK = pv["palette"] not in ("chiaro", "argento")
        theme.SKIN, theme.STYLE = style, pv["style"]
        theme.TITLE_FAMILY = theme._family(pv["font"])
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        acc = QColor(pv["accent"])
        skin.BACKDROPS.get(pv["backdrop"], skin.BACKDROPS["luce"])[1](p, w, h, acc)
        kind = style["tile"]
        # schede in alto
        f = QFont(theme.TITLE_FAMILY)
        f.setPixelSize(max(8, int(h * 0.075)))
        f.setBold(kind in ("print",))
        labels = ["home", "libreria", "musica"]
        if style.get("case") == "upper":
            labels = [x.upper() for x in labels]
            f.setLetterSpacing(QFont.AbsoluteSpacing, h * 0.006)
        p.setFont(f)
        fm = QFontMetricsF(f)
        x = w * 0.07
        for i, lab in enumerate(labels):
            p.setPen(QColor(acc) if (i == 0 and kind in ("print", "flat")) else
                     theme.qcolor(theme.TEXT, 255 if i == 0 else 120))
            p.drawText(QPointF(x, h * 0.17), lab)
            if i == 0:
                if kind == "nxe" or style.get("pivot") == "nxe" or kind == "gloss":
                    p.setPen(Qt.NoPen)
                    p.setBrush(acc)
                    p.drawEllipse(QPointF(x + fm.horizontalAdvance(lab) / 2, h * 0.22), h * 0.012, h * 0.012)
                else:
                    p.fillRect(QRectF(x, h * 0.2, fm.horizontalAdvance(lab), max(1.5, h * 0.012)), acc)
            x += fm.horizontalAdvance(lab) + w * 0.06
        # tre riquadri
        y0, th = h * 0.3, h * 0.6
        tw = (w * 0.86 - w * 0.04) / 2.2
        boxes = [QRectF(w * 0.07, y0, tw * 1.2, th), QRectF(w * 0.07 + tw * 1.2 + w * 0.03, y0, tw, th * 0.47),
                 QRectF(w * 0.07 + tw * 1.2 + w * 0.03, y0 + th * 0.53, tw, th * 0.47)]
        rad = {"netti": 0, "smussati": h * 0.02, "arrotondati": h * 0.05, "tagliati": h * 0.04}[style["shape"]]
        for i, b in enumerate(boxes):
            path = QPainterPath()
            if style["shape"] == "tagliati":
                c = rad
                path.moveTo(b.left() + c, b.top())
                path.lineTo(b.right(), b.top())
                path.lineTo(b.right(), b.bottom() - c)
                path.lineTo(b.right() - c, b.bottom())
                path.lineTo(b.left(), b.bottom())
                path.lineTo(b.left(), b.top() + c)
                path.closeSubpath()
            else:
                path.addRoundedRect(b, rad, rad)
            if kind == "gloss":
                g = QLinearGradient(b.topLeft(), b.bottomLeft())
                g.setColorAt(0, acc.lighter(108) if i == 0 else QColor("#fbfcfc"))
                g.setColorAt(1, acc.darker(118) if i == 0 else QColor("#e3e8ec"))
                p.setBrush(g)
                p.setPen(QPen(QColor(0, 0, 0, 40), 1))
            elif kind == "print":
                p.setBrush(acc if i == 0 else QColor(theme.SURFACE))
                p.setPen(QPen(theme.qcolor(theme.TEXT, 40), 1))
            elif kind == "flat":
                p.setBrush(theme.qcolor(theme.SURFACE, 150) if i else theme.qcolor(acc.name(), 60))
                p.setPen(QPen(acc if i == 0 else theme.qcolor(theme.TEXT, 70), 1))
            elif kind == "chrome":
                g = QLinearGradient(b.topLeft(), b.bottomLeft())
                g.setColorAt(0, theme.qcolor(theme.SURFACE_3) if i else acc.darker(140))
                g.setColorAt(1, theme.qcolor(theme.SURFACE) if i else QColor(255, 43, 214).darker(170))
                p.setBrush(g)
                p.setPen(QPen(QColor(acc), 1.2))
            else:
                p.setBrush(acc if i == 0 else theme.qcolor(theme.SURFACE_2, 220))
                p.setPen(QPen(QColor(255, 255, 255, 30), 1))
            p.drawPath(path)
        # titolo del primo riquadro nel carattere del tema
        tf = QFont(theme.TITLE_FAMILY)
        tf.setPixelSize(max(8, int(h * 0.08)))
        tf.setBold(kind not in ("print",))
        p.setFont(tf)
        b = boxes[0]
        on_acc = QColor("#000000") if theme._luminance(acc) > 0.55 else QColor("#ffffff")
        p.setPen(on_acc)
        txt = "Aa  Gioco"
        p.drawText(b.adjusted(h * 0.04, 0, 0, -h * 0.035), Qt.AlignLeft | Qt.AlignBottom,
                   txt.upper() if style.get("case") == "upper" else txt)
    finally:
        p.end()
        for k, v in saved.items():
            setattr(theme, k, v)
    _cache[key] = img
    return img


def _wave(pack: str) -> list[float]:
    key = ("w", pack)
    if key in _cache:
        return _cache[key]
    data: list[float] = []
    try:
        if pack in qstore.SYNTH_PACKS:
            data = qstore._synth(pack, "launch")
        else:
            import packs
            path = packs.builtin().sound("launch")
            if pack.startswith("dir:"):              # pacchetto nella cartella «pacchetti»
                pk = packs.by_key(pack)
                path = (pk.sound("launch") if pk is not None else None) or path
            import audiofile
            x, _rate = audiofile.read(path)
            data = x[:, 0].tolist()
    except Exception:
        data = []
    _cache[key] = data
    return data


def _paint_item(p: QPainter, r: QRectF, tile: Tile, hovered: bool, lp: float, dpr: float):
    it: qstore.Item = tile.data
    band = r.height() * 0.3
    art = QRectF(r.x(), r.y(), r.width(), r.height() - band)
    m = lp * 0.9
    fg = QColor(theme.TEXT)
    if it.category in ("apps", "games"):
        _paint_app(p, art, it, lp, dpr)
    elif it.category == "themes":
        img = _theme_preview(it, int(art.width() * dpr), int(art.height() * dpr))
        p.drawImage(art, img)
    elif it.category == "backgrounds":
        which = it.settings.get("bg_animation", "")
        if it.key == "b:gioco":
            p.fillRect(art, theme.qcolor(theme.SURFACE_2))
            s = art.height() * 0.4
            p.drawPixmap(QRectF(art.center().x() - s / 2, art.center().y() - s / 2, s, s).toRect(),
                         icons.pixmap("image", theme.ACCENT, int(s), dpr))
        else:
            img = skin.preview(which or (theme.SKIN["backdrop"] if it.key == "b:" else ""),
                               int(art.width() * dpr * 2), int(art.height() * dpr * 2))
            p.drawImage(art, img)
            if it.key == "b:tinta":
                p.save()
                p.setCompositionMode(QPainter.CompositionMode_Overlay)
                p.fillRect(art, theme.qcolor(theme.ACCENT, 120))
                p.restore()
    elif it.category == "fonts":
        p.fillRect(art, theme.qcolor(theme.SURFACE_2, 200))
        fam = theme._family(it.settings["ui_font"]) if not it.url else qstore.preview_family(it, _repaint)
        if fam:
            f = QFont(fam)
            theme.weighted(f, QFont.Medium)            # i caratteri variabili partono dal più sottile
            f.setPixelSize(int(art.height() * 0.42))
            p.setFont(f)
            p.setPen(QColor(theme.ACCENT))
            p.drawText(art.adjusted(m, 0, 0, 0), Qt.AlignLeft | Qt.AlignVCenter, "Aa")
            f.setPixelSize(int(art.height() * 0.12))
            theme.weighted(f, QFont.Normal)
            p.setFont(f)
            p.setPen(theme.qcolor(theme.TEXT, 170))
            p.drawText(art.adjusted(m, 0, -m, -m * 0.6), Qt.AlignLeft | Qt.AlignBottom, "Qube 0123")
        else:
            s = art.height() * 0.34
            p.drawPixmap(QRectF(art.center().x() - s / 2, art.center().y() - s / 2, s, s).toRect(),
                         icons.pixmap("download", theme.ACCENT, int(s), dpr))
    elif it.category == "sounds":
        p.fillRect(art, theme.qcolor(theme.SURFACE_2, 200))
        data = _wave(it.settings["ui_sound_pack"])
        if data:
            n = 48
            step = max(1, len(data) // n)
            bw = art.width() * 0.8 / n
            peak = max(1e-6, max(abs(v) for v in data))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            for i in range(n):
                v = max(abs(x) for x in data[i * step:(i + 1) * step] or [0]) / peak
                hh = max(2.0, v * art.height() * 0.6)
                p.drawRoundedRect(QRectF(art.x() + art.width() * 0.1 + i * bw, art.center().y() - hh / 2,
                                         bw * 0.6, hh), bw * 0.3, bw * 0.3)
    elif it.category == "icons":
        p.fillRect(art, theme.qcolor(theme.SURFACE_2, 200))
        old, old_dir = icons.PACK, icons.DIR_PACK
        want = it.settings["icon_pack"] or theme.SKIN.get("icons", "linee")   # senza cambiare quello in uso
        if want.startswith("dir:"):                 # pacchetto nella cartella «pacchetti»: le sue icone
            import packs
            icons.PACK, icons.DIR_PACK = "linee", packs.by_key(want)
        else:
            icons.PACK, icons.DIR_PACK = want, None
        try:
            names = ("home", "library", "music", "gamepad", "store", "gear")
            n = len(names)
            sz = min(art.height() * 0.3, art.width() * 0.8 / n)
            gap = (art.width() - sz * n) / (n + 1)
            for i, nm in enumerate(names):
                pm = icons.pixmap(nm, theme.ACCENT if i == 0 else theme.TEXT, int(sz), dpr)
                p.drawPixmap(QRectF(art.x() + gap + i * (sz + gap), art.center().y() - sz / 2, sz, sz).toRect(), pm)
        finally:
            icons.PACK, icons.DIR_PACK = old, old_dir
    # didascalia
    cap = QRectF(r.x(), r.bottom() - band, r.width(), band)
    p.fillRect(cap, theme.qcolor(theme.SURFACE, 235))
    if skin.kind() == "print":
        p.fillRect(QRectF(cap.x(), cap.y(), cap.width(), max(2.0, lp * 0.12)), QColor(theme.ACCENT))
    tf = skin.title_font(lp * 1.05)
    p.setFont(tf)
    p.setPen(fg)
    tfm = QFontMetricsF(tf)
    p.drawText(QRectF(cap.x() + m, cap.y() + band * 0.12, cap.width() - 2 * m, tfm.height()),
               Qt.AlignLeft | Qt.AlignVCenter, tfm.elidedText(skin.case(it.name), Qt.ElideRight, cap.width() - 2 * m))
    sf = theme.font_px(max(9, int(lp * 0.74)))
    p.setFont(sf)
    p.setPen(QColor(theme.MUTED))
    sfm = QFontMetricsF(sf)
    p.drawText(QRectF(cap.x() + m, cap.y() + band * 0.12 + tfm.height(), cap.width() - 2 * m, sfm.height() * 1.1),
               Qt.AlignLeft | Qt.AlignVCenter, sfm.elidedText(it.desc, Qt.ElideRight, cap.width() - 2 * m))
    if tile.image == "installed":                # installato: un segno ✓ (quello da scaricare non ne ha)
        d = lp * 1.7
        c = QRectF(r.right() - m * 0.7 - d, r.y() + m * 0.7, d, d)
        p.setPen(QPen(QColor(255, 255, 255, 200), max(1.0, lp * 0.1)))
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(c)
        s = d * 0.62
        p.drawPixmap(QRectF(c.center().x() - s / 2, c.center().y() - s / 2, s, s).toRect(),
                     icons.pixmap("check", theme.ACCENT_TEXT, int(s), dpr))
    if tile.badge:
        cf = theme.font_px(int(lp * 0.72), QFont.Bold)
        p.setFont(cf)
        text = tile.badge.upper()
        cw = QFontMetricsF(cf).horizontalAdvance(text) + lp
        skin.chip(p, QRectF(r.right() - m * 0.7 - cw, r.y() + m * 0.7, cw, lp * 1.5), text, lp)


def _paint_app(p: QPainter, art: QRectF, it: qstore.Item, lp: float, dpr: float):
    """App: lo screenshot come sfondo, velato nel colore dell'app, e il logo al centro (scaricati la prima
    volta; senza, il nome dell'app sul suo colore)."""
    import appsart
    import covers
    key = it.key[2:]
    color = QColor(it.settings.get("color", "#333a44"))
    g = QLinearGradient(art.topLeft(), art.bottomRight())
    g.setColorAt(0, color.lighter(125))
    g.setColorAt(1, color.darker(160))
    p.fillRect(art, g)
    shot = appsart.path(key, "shot")
    pm = covers._load(shot, False) if shot else None
    if pm is not None and pm is not covers.PENDING and not pm.isNull():
        sc = max(art.width() / pm.width(), art.height() / pm.height())
        sw, sh = art.width() / sc, art.height() / sc
        p.save()
        p.setClipRect(art)
        p.setOpacity(0.55)
        p.drawPixmap(art, pm, QRectF((pm.width() - sw) / 2, (pm.height() - sh) / 2, sw, sh))
        p.restore()
        veil = QLinearGradient(art.topLeft(), art.bottomLeft())
        c0 = QColor(color)
        c0.setAlpha(90)
        c1 = QColor(color.darker(170))
        c1.setAlpha(220)
        veil.setColorAt(0, c0)
        veil.setColorAt(1, c1)
        p.fillRect(art, veil)
    logo = appsart.path(key, "logo")
    lg = covers._load(logo, False) if logo else None
    if lg is not None and lg is not covers.PENDING and not lg.isNull():
        box = art.adjusted(art.width() * 0.2, art.height() * 0.22, -art.width() * 0.2, -art.height() * 0.22)
        sc = min(box.width() / lg.width(), box.height() / lg.height())
        lw, lh = lg.width() * sc, lg.height() * sc
        plate = QRectF(box.center().x() - lw / 2 - lp * 0.6, box.center().y() - lh / 2 - lp * 0.5,
                       lw + lp * 1.2, lh + lp)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 230))     # i loghi sono pensati per il bianco: una targhetta chiara
        p.drawRoundedRect(plate, lp * 0.5, lp * 0.5)
        p.drawPixmap(QRectF(box.center().x() - lw / 2, box.center().y() - lh / 2, lw, lh), lg, QRectF(lg.rect()))
    else:
        f = QFont(theme.FONT_FAMILY)
        f.setBold(True)
        size = art.height() * 0.2
        fm = QFontMetricsF(f)
        while size > 8:
            f.setPixelSize(int(size))
            fm = QFontMetricsF(f)
            if fm.horizontalAdvance(it.name) <= art.width() * 0.86:
                break
            size -= 1
        p.setFont(f)
        p.setPen(QColor(255, 255, 255))
        p.drawText(art, Qt.AlignCenter, it.name)


PAINTERS["storeitem"] = _paint_item
