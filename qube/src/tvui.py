"""Scheda TV di qView: DVD nel lettore, app (YouTube TV, Netflix…) e i video della cartella Video.

- DVD video: riquadro grande "Guarda il film" (+ gli altri titoli); i DVD protetti da CSS lo dicono.
- App: A apre l'app (o ci torna se è già aperta), Y la chiude. Si aggiungono o nascondono in
  Impostazioni › TV.
- Video: i file della cartella scelta (di default Video di Windows), riprodotti a schermo intero.
"""
import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QStandardPaths, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter

import icons
import log
import theme
import tiles

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".wmv", ".m4v", ".webm", ".ts", ".m2ts", ".mpg", ".mpeg", ".vob"}
MAX_VIDEOS = 300


def default_video_folder() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.MoviesLocation) or str(Path.home() / "Videos")


class VideoLibrary(QObject):
    """Elenco dei video della cartella (letto in un thread)."""
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.folder = ""
        self.videos: list = []          # (percorso, titolo, dimensione, data)
        self.scanning = False

    def load(self, folder: str):
        if folder == self.folder and (self.videos or self.scanning):
            return
        self.folder = folder
        self.scanning = True

        def work():
            found = []
            try:
                root = Path(folder)
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if not d.startswith(".")]
                    if len(Path(dirpath).relative_to(root).parts) >= 3:
                        dirnames.clear()
                    for f in filenames:
                        p = Path(dirpath) / f
                        if p.suffix.lower() in VIDEO_EXT:
                            try:
                                st = p.stat()
                            except OSError:
                                continue
                            found.append((str(p), p.stem.replace("_", " "), st.st_size, st.st_mtime))
                    if len(found) >= MAX_VIDEOS:
                        break
            except Exception as e:
                log.warning("TV: cartella dei video non leggibile: %s", e)
            found.sort(key=lambda v: -v[3])
            self.videos = found
            self.scanning = False
            log.info("TV: %d video in %s", len(found), folder)
            self.changed.emit()
        threading.Thread(target=work, name="qube-videos", daemon=True).start()


# --------------------------------------------------------------------------- tessere

def _label(p, r, lp, title, sub=""):
    nf = theme.font_px(int(lp * 1.0), QFont.Bold)
    sf = theme.font_px(int(lp * 0.72))
    m = lp * 0.85
    fh = QFontMetrics(nf).height()
    p.setFont(nf)
    p.setPen(QColor("#ffffff"))
    y = r.bottom() - m - fh - (lp * 0.95 if sub else 0)
    p.drawText(QRectF(r.x() + m, y, r.width() - 2 * m, fh), Qt.AlignLeft | Qt.AlignVCenter,
               QFontMetrics(nf).elidedText(title, Qt.ElideRight, int(r.width() - 2 * m)))
    if sub:
        p.setFont(sf)
        p.setPen(QColor(255, 255, 255, 190))
        p.drawText(QRectF(r.x() + m, y + fh, r.width() - 2 * m, lp * 1.0), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(sf).elidedText(sub, Qt.ElideRight, int(r.width() - 2 * m)))


def _chip(p, r, text, lp, color="#ffffff", fg="#111111"):
    f = theme.font_px(int(lp * 0.62), QFont.Bold)
    p.setFont(f)
    w = QFontMetrics(f).horizontalAdvance(text) + lp * 0.9
    c = QRectF(r.x() + lp * 0.8, r.y() + lp * 0.8, w, lp * 1.15)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawRoundedRect(c, lp * 0.3, lp * 0.3)
    p.setPen(QColor(fg))
    p.drawText(c, Qt.AlignCenter, text)


def paint_tvapp(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    app = tile.data
    base = QColor(app.color)
    g = QLinearGradient(r.topLeft(), r.bottomRight())
    g.setColorAt(0, base.lighter(125))
    g.setColorAt(1, base.darker(160))
    p.fillRect(r, g)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 22))
    big = theme.font_px(int(lp * (2.6 if r.width() > lp * 22 else 1.6)), QFont.Black)
    p.setFont(big)
    p.setPen(QColor(255, 255, 255, 235))
    p.drawText(r.adjusted(lp, 0, -lp, -lp * 1.2), Qt.AlignCenter | Qt.TextWordWrap, app.name)
    if tile.badge:
        _chip(p, r, tile.badge, lp, "#5ad07a")
    sf = theme.font_px(int(lp * 0.72))
    p.setFont(sf)
    p.setPen(QColor(255, 255, 255, 190))
    p.drawText(QRectF(r.x() + lp * 0.85, r.bottom() - lp * 1.9, r.width() - lp * 1.7, lp * 1.2),
               Qt.AlignLeft | Qt.AlignVCenter, tile.subtitle)


_COVERS: dict = {}


def _cover_image(path: str):
    from PySide6.QtGui import QImage
    if path not in _COVERS:
        img = QImage(path)
        _COVERS[path] = img if not img.isNull() else None
        if len(_COVERS) > 16:
            _COVERS.pop(next(iter(_COVERS)))
    return _COVERS[path]


_DISC_BG: dict = {}


def paint_tvdisc(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    """Disco inserito: copertina/locandina da internet se c'è (sfondo sfocato + immagine intera), se no icona."""
    img = _cover_image(tile.data) if isinstance(tile.data, str) and tile.data else None
    if img is not None:
        bw, bh = int(r.width() * dpr / 8) or 1, int(r.height() * dpr / 8) or 1
        bg = _DISC_BG.get((tile.data, bw, bh))
        if bg is None:                           # prima si ricalcolava a ogni ridisegno
            if len(_DISC_BG) > 6:
                _DISC_BG.clear()
            bg = _DISC_BG[(tile.data, bw, bh)] = img.scaled(bw, bh, Qt.KeepAspectRatioByExpanding,
                                                            Qt.SmoothTransformation)
        p.save()
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(r, bg)                       # sfondo: la stessa immagine, molto ingrandita (sfocata)
        p.fillRect(r, QColor(0, 0, 0, 120))
        h = r.height() * 0.78
        w = min(r.width() * 0.62, h * img.width() / max(1, img.height()))
        h = w * img.height() / max(1, img.width())
        box = QRectF(r.center().x() - w / 2, r.top() + r.height() * 0.08, w, h)
        p.drawImage(box, img.scaled(int(w * dpr), int(h * dpr), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        p.restore()
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0.45, QColor(0, 0, 0, 0))
        g.setColorAt(1, QColor(0, 0, 0, 215))
        p.fillRect(r, g)
        if hovered:
            p.fillRect(r, QColor(255, 255, 255, 18))
    else:
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor("#24324a"))
        g.setColorAt(1, QColor("#0b0f18"))
        p.fillRect(r, g)
        if hovered:
            p.fillRect(r, QColor(255, 255, 255, 18))
        s = min(r.width(), r.height()) * 0.34
        p.drawPixmap(QRectF(r.center().x() - s / 2, r.center().y() - s * 0.75, s, s).toRect(),
                     icons.pixmap(tile.icon or "film", "#ffffff", int(s), dpr))
    if tile.badge:
        _chip(p, r, tile.badge, lp, theme.ACCENT, theme.ACCENT_TEXT)
    _label(p, r, lp, tile.title, tile.subtitle)


def paint_tvvideo(p: QPainter, r: QRectF, tile, hovered: bool, lp: int, dpr: float):
    import musiclib
    img = musiclib.placeholder(tile.title, "", int(max(r.width(), r.height()) * dpr), label=False)
    p.drawImage(r, img.scaled(int(r.width() * dpr), int(r.height() * dpr), Qt.KeepAspectRatioByExpanding,
                              Qt.SmoothTransformation))
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0.3, QColor(0, 0, 0, 40))
    g.setColorAt(1, QColor(0, 0, 0, 210))
    p.fillRect(r, g)
    if hovered:
        p.fillRect(r, QColor(255, 255, 255, 18))
    s = lp * 2.6
    p.drawPixmap(QRectF(r.center().x() - s / 2, r.center().y() - s * 0.9, s, s).toRect(),
                 icons.pixmap("play", "#ffffff", int(s), dpr))
    _label(p, r, lp, tile.title, tile.subtitle)


tiles.PAINTERS.update({"tvapp": paint_tvapp, "tvdisc": paint_tvdisc, "tvvideo": paint_tvvideo})


def _size(n: int) -> str:
    return f"{n / 1024 ** 3:.1f} GB".replace(".", ",") if n >= 1024 ** 3 else f"{n / 1024 ** 2:.0f} MB"


def build_tiles(ctl, big) -> "callable":
    """Builder delle tessere della scheda TV (riletto quando cambiano disco, app o video)."""
    import tvapps
    disc = ctl.discs.video_disc() if getattr(ctl, "discs", None) is not None else None
    reading = bool(getattr(ctl, "discs", None) and ctl.discs.reading)
    apps = tvapps.apps(ctl.settings)
    lib = ctl.videos
    videos = list(lib.videos)

    def build(rows: int) -> list:
        feat = None
        under, others = [], []
        if disc is not None:
            facts = "  ·  ".join(x for x in (disc.year, disc.genre) if x)
            if disc.protected:
                feat = tiles.Tile(f"dvd-{disc.disc_id}", "tvdisc", data=disc.cover, title=disc.title, icon="film",
                                  subtitle="Guarda il film" + (f"  ·  {facts}" if facts else ""),
                                  badge="DVD", action=lambda: big.play_dvd_protected(disc))
            else:
                main = disc.titles[0]
                extra = facts or "  ·  ".join(x for x in (main.aspect, main.standard, ", ".join(main.langs[:3])) if x)
                feat = tiles.Tile(f"dvd-{disc.disc_id}", "tvdisc", data=disc.cover, title=disc.title, icon="film",
                                  subtitle=f"Guarda il film  ·  {extra}" if extra else "Guarda il film",
                                  badge="DVD", action=lambda: big.play_dvd(disc, main))
                for t in disc.titles[1:6]:
                    under.append(tiles.Tile(f"dvd-{disc.disc_id}-{t.number}", "tvdisc", title=t.label,
                                            icon="film", subtitle=f"{t.aspect}  ·  {_size(t.size)}",
                                            action=lambda t=t: big.play_dvd(disc, t)))
        elif reading:
            others.append(tiles.Tile("dvd-reading", "tvdisc", title="Lettura del disco…", icon="disc",
                                     subtitle=ctl.discs.status(), action=lambda: None))
        for a in apps:
            running = ctl.tv.is_running(a.key)
            others.append(tiles.Tile(f"app-{a.key}", "tvapp", title=a.name, data=a,
                                     subtitle="In esecuzione · A torna · Y chiudi" if running else
                                     ({"kodi": "Media center e componenti aggiuntivi",
                                       "retroarch": "Emulatori"}.get(a.key, "Versione TV")),
                                     badge="Aperta" if running else "",
                                     action=lambda a=a: big.open_tv_app(a)))
        if videos:                             # i video della cartella stanno in un unico riquadro
            import videosui
            thumb = next((str(videosui.thumb_path(p, sz)) for p, _, sz, _ in videos[:12]
                          if videosui.thumb_path(p, sz).exists()), "")
            others.append(tiles.Tile("tv-videos", "tvdisc", data=thumb, title="Video locali", icon="film",
                                     subtitle=f"{len(videos)} video  ·  {_size(sum(v[2] for v in videos))}",
                                     action=big.open_local_videos))
        # IPTV: i canali della lista M3U (VLC dentro qView, oppure Kodi se scelto in Impostazioni › TV)
        import tvapps
        iptv_app = tvapps.TvApp("iptv", "IPTV", "", "#0f6b5c", mode="native", engine="native")
        others.append(tiles.Tile("tv-iptv", "tvapp", title="IPTV", data=iptv_app,
                                 subtitle=("Canali con Kodi" if ctl.settings.iptv_player == "kodi" else "Canali in diretta")
                                 if ctl.settings.iptv_source else "Aggiungi la tua lista M3U",
                                 action=big.open_iptv))
        others.append(tiles.Tile("tv-store", "action", title="Scarica app", icon="store",
                                 subtitle="YouTube, Netflix, Kodi, VLC… dallo Store",
                                 action=lambda: ctl.big.dash.open_store("apps")))
        if feat is None and others and others[0].kind == "tvapp":
            feat = others.pop(0)                   # senza DVD il riquadro grande è la prima app (YouTube)
        if feat is not None:
            return tiles.home_layout(rows, feat, under, others)
        tiles.flow(others, rows, set())
        return others
    return build
