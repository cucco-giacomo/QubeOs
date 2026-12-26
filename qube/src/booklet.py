"""Libretto del CD a schermo intero: le scansioni della confezione (Cover Art Archive), una pagina alla volta.

Sinistra/destra (o LB/RB) sfogliano, A ingrandisce (la pagina si allarga a tutto schermo e su/giù la fanno
scorrere), B torna al disco. Le pagine si scaricano in background in ~/.local/share/qube/booklets.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

import sounds
import theme


def _cache(url: str) -> Path:
    import library
    d = library.data_dir() / "booklets"
    d.mkdir(parents=True, exist_ok=True)
    return d / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg")


def fetch(url: str) -> str:
    p = _cache(url)
    if p.is_file():
        return str(p)
    try:
        import urllib.request
        req = urllib.request.Request(url, headers={"User-Agent": "Qube"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read()
        if len(data) > 500:
            p.write_bytes(data)
            return str(p)
    except Exception:
        pass
    return ""


class BookletPage(QWidget):
    back = Signal()

    def __init__(self, k: float, parent=None):
        super().__init__(parent)
        self.k = k
        self.title = ""
        self.pages: list = []
        self.paths: dict = {}
        self.i = 0
        self.zoom = False
        self.scroll = 0.0
        self._img = QPixmap()
        self.setFocusPolicy(Qt.StrongFocus)

    def open(self, title: str, pages: list):
        self.title, self.pages, self.i, self.zoom, self.scroll = title, list(pages), 0, False, 0.0
        self.paths = {}
        self._img = QPixmap()
        import workers

        def load_all():
            for u in self.pages:
                path = fetch(u)
                workers.post(lambda u=u, path=path: self._arrived(u, path))
        workers.run(load_all)
        self.update()

    def _arrived(self, url: str, path: str):
        self.paths[url] = path
        if self.pages and url == self.pages[self.i]:
            self._img = QPixmap(path) if path else QPixmap()
        self.update()

    def _show(self, i: int):
        if not self.pages:
            return
        self.i = i % len(self.pages)
        path = self.paths.get(self.pages[self.i], "")
        self._img = QPixmap(path) if path else QPixmap()
        self.zoom, self.scroll = False, 0.0
        self.update()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Escape, Qt.Key_Backspace):
            sounds.play("back")
            self.back.emit()
        elif k in (Qt.Key_Right, Qt.Key_PageDown, Qt.Key_E):
            sounds.play("move")
            self._show(self.i + 1)
        elif k in (Qt.Key_Left, Qt.Key_PageUp, Qt.Key_Q):
            sounds.play("move")
            self._show(self.i - 1)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            sounds.play("toggle")
            self.zoom, self.scroll = not self.zoom, 0.0
            self.update()
        elif k in (Qt.Key_Up, Qt.Key_Down) and self.zoom:
            self.scroll += (-1 if k == Qt.Key_Up else 1) * self.height() * 0.25
            self.update()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(8, 9, 12))
        k = self.k
        if self._img.isNull():
            p.setPen(QColor(theme.MUTED))
            p.setFont(theme.font_px(int(24 * k)))
            p.drawText(self.rect(), Qt.AlignCenter, "Scarico le pagine del libretto…" if self.pages else "Nessuna pagina")
        else:
            iw, ih = self._img.width(), self._img.height()
            if self.zoom:
                s = w / iw                                     # larga quanto lo schermo, si scorre
                th = ih * s
                self.scroll = max(0.0, min(self.scroll, max(0.0, th - h)))
                target = QRectF(0, -self.scroll if th > h else (h - th) / 2, w, th)
            else:
                top, m = 56 * k, 24 * k
                s = min((w - 2 * m) / iw, (h - top - m) / ih)
                target = QRectF((w - iw * s) / 2, top + (h - top - m - ih * s) / 2, iw * s, ih * s)
            p.drawPixmap(target, self._img, QRectF(self._img.rect()))
        # in alto: titolo e numero di pagina (i comandi sono nella barra dei suggerimenti di qView)
        top = QRectF(40 * k, 0, w - 80 * k, 56 * k)
        p.setPen(QColor("#ffffff"))
        p.setFont(theme.font_px(int(20 * k), QFont.Bold))
        p.drawText(top, Qt.AlignVCenter | Qt.AlignLeft, self.title)
        if self.pages:
            import i18n
            p.setFont(theme.font_px(int(18 * k)))
            p.setPen(QColor(255, 255, 255, 200))
            p.drawText(top, Qt.AlignVCenter | Qt.AlignRight, i18n.tr("Pagina {} di {}").format(self.i + 1, len(self.pages)))
