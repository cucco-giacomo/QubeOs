"""Browser di Qube per le app della TV (tutte quelle che non hanno bisogno di DRM o H.264).

Gira come processo separato e da utente normale (mai da amministratore):
    Qube.exe --tv-browser --url URL --key youtube --screen "\\\\.\\DISPLAY2" [--ua UA] [--header-ua UA]
             [--accent #rrggbb] [--tv-native] [--plain]
Versione TV per tutti i siti (tvweb.py): puntatore nascosto, navigazione spaziale con la croce, bordo ben
visibile sull'elemento scelto, sito ingrandito per la distanza (tranne quelli già fatti per la TV).
È un'unica finestra a schermo intero, senza barre, sullo schermo di Qube, basata su Chromium (QtWebEngine).
Per YouTube TV fa quello che fa DeckTube:
- la pagina vede lo user agent di Cobalt 19 (il browser di YouTube sulle console);
- le richieste a youtube.com partono con lo user agent di Cobalt 26;
- niente "client hints" (Sec-CH-UA, navigator.userAgentData) che direbbero "Chromium su Windows";
- l'API Gamepad nascosta: il controller lo traduce Qube in tasti (frecce, Invio, Esc), una volta sola.
Il profilo (accesso a YouTube) resta in ~/.local/share/qube/tvapps/<app>/web.
"""
import os
import sys


def _arg(argv, name, default=""):
    return argv[argv.index(name) + 1] if name in argv and argv.index(name) + 1 < len(argv) else default


HIDE_SCRIPT = """
(function () {
  try { Object.defineProperty(navigator, 'userAgentData', { get: function () { return undefined; } }); } catch (e) {}
  try { navigator.getGamepads = function () { return []; }; } catch (e) {}
})();
"""


def main(argv: list[str]) -> int:
    url = _arg(argv, "--url", "https://www.youtube.com/tv")
    key = _arg(argv, "--key", "web")
    screen_name = _arg(argv, "--screen")
    ua = _arg(argv, "--ua")
    header_ua = _arg(argv, "--header-ua") or ua
    accent = _arg(argv, "--accent", "#6a00ff")
    native = "--tv-native" in argv
    plain = "--plain" in argv          # app di terzi: la pagina non si modifica (solo la navigazione del browser)
    # prima di QApplication: niente client hints, audio e video senza clic
    flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = " ".join(x for x in (
        flags, "--disable-features=UserAgentClientHint,UserAgentClientHintFullVersionList",
        "--autoplay-policy=no-user-gesture-required") if x)

    from PySide6.QtCore import QCoreApplication, Qt, QUrl
    from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,
                                         QWebEngineSettings, QWebEngineUrlRequestInterceptor)
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import QApplication, QLabel, QStackedLayout, QWidget
    from PySide6.QtGui import QColor, QFont, QPalette

    QCoreApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("Qube TV")

    from library import data_dir
    base = data_dir() / "tvapps" / key / "web"
    base.mkdir(parents=True, exist_ok=True)

    profile = QWebEngineProfile(f"qube-{key}", app)
    profile.setPersistentStoragePath(str(base / "storage"))
    profile.setCachePath(str(base / "cache"))
    profile.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
    if ua:
        profile.setHttpUserAgent(ua)
    else:                                   # "QtWebEngine" nello user agent fa rifiutare alcuni siti
        import re
        profile.setHttpUserAgent(re.sub(r"\s*QtWebEngine/\S+", "", profile.httpUserAgent()))

    class Interceptor(QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            host = info.requestUrl().host()
            if header_ua and (host == "youtube.com" or host.endswith(".youtube.com")):
                info.setHttpHeader(b"User-Agent", header_ua.encode())
    interceptor = Interceptor(app)
    profile.setUrlRequestInterceptor(interceptor)

    script = QWebEngineScript()
    script.setName("qube-hide")
    script.setSourceCode(HIDE_SCRIPT)
    script.setInjectionPoint(QWebEngineScript.DocumentCreation)
    script.setWorldId(QWebEngineScript.MainWorld)
    script.setRunsOnSubFrames(True)
    if not plain:
        profile.scripts().insert(script)
    import tvweb
    tv = QWebEngineScript()
    tv.setName("qube-tv")
    tv.setSourceCode(tvweb.script(accent, native))
    tv.setInjectionPoint(QWebEngineScript.DocumentCreation)
    tv.setWorldId(QWebEngineScript.MainWorld)
    tv.setRunsOnSubFrames(False)
    if not plain:
        profile.scripts().insert(tv)

    win = QWidget()
    win.setWindowTitle("Qube TV")
    win.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
    pal = win.palette()
    pal.setColor(QPalette.Window, QColor("#000000"))
    win.setPalette(pal)
    win.setAutoFillBackground(True)
    stack = QStackedLayout(win)
    stack.setStackingMode(QStackedLayout.StackAll)
    view = QWebEngineView()
    page = QWebEnginePage(profile, view)
    page.setBackgroundColor(QColor("#000000"))
    s = page.settings()
    s.setAttribute(QWebEngineSettings.FullScreenSupportEnabled, True)
    s.setAttribute(QWebEngineSettings.PlaybackRequiresUserGesture, False)
    s.setAttribute(QWebEngineSettings.ShowScrollBars, False)
    s.setAttribute(QWebEngineSettings.SpatialNavigationEnabled, not native)   # la croce va all'elemento vicino
    page.fullScreenRequested.connect(lambda req: req.accept())
    page.windowCloseRequested.connect(win.close)          # "Esci" dall'app di YouTube
    view.setPage(page)
    win.setCursor(Qt.BlankCursor)                          # niente puntatore: si usa il controller
    view.setCursor(Qt.BlankCursor)
    loading = QLabel("Caricamento…")
    loading.setAlignment(Qt.AlignCenter)
    loading.setCursor(Qt.BlankCursor)
    loading.setStyleSheet("color: #9aa3b8; background: #000000;")
    f = QFont()
    f.setPointSize(22)
    loading.setFont(f)
    stack.addWidget(view)
    stack.addWidget(loading)
    stack.setCurrentWidget(loading)
    loading.raise_()

    zoom = [1.0]

    def loaded(ok):
        loading.hide()
        if zoom[0] != 1.0 and abs(page.zoomFactor() - zoom[0]) > 0.01:
            page.setZoomFactor(zoom[0])                    # alcuni siti la perdono cambiando pagina
        view.setFocus()
    view.loadFinished.connect(loaded)

    # schermo di Qube
    target = next((sc for sc in app.screens() if screen_name and sc.name() == screen_name), app.primaryScreen())
    if not native:
        zoom[0] = tvweb.tv_scale(target.geometry().width())
        page.setZoomFactor(zoom[0])                        # leggibile dal divano
    import screenfit
    screenfit.show_fullscreen_on(win, target)
    win.activateWindow()
    view.setFocus()
    view.load(QUrl(url))
    return app.exec()
