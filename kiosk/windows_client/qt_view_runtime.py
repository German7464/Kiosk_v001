import json
import sys
import threading
import time
from pathlib import Path

from PySide6 import __version__
from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal, Slot, qVersion
from PySide6.QtGui import QColor
from PySide6.QtNetwork import QNetworkProxy
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineScript, QWebEngineSettings, qWebEngineChromiumVersion,
                                    qWebEngineVersion)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu
from shiboken6 import isValid

from kiosk.core.branding import PRODUCT_NAME
from .qt_frame import Frame
from .qt_view_io import local_origin
from .qt_view_policy import Page, profile_for, same_origin, save_download


TV_CONTROLS = """
(() => {
    const header = document.querySelector("html[data-portable-display] .tv-header");
    const button = header?.querySelector("[data-tv-fullscreen]");
    if (!button || button.dataset.nativeExit) return;
    header.querySelector(".tv-system-name").style.gridColumn = "auto";
    header.querySelector(".tv-status").style.display = "flex";
    button.hidden = false;
    button.style.display = "grid";
    button.dataset.nativeExit = "true";
    button.title = button.dataset.fullscreenExit;
    button.setAttribute("aria-label", button.title);
    button.setAttribute("aria-pressed", "true");
    button.addEventListener("click", event => {
        event.stopImmediatePropagation();
        if (event.isTrusted) window.close();
    }, true);
})()
"""


class Canvas(QWebEngineView):
    def contextMenuEvent(self, event):
        if self.lastContextMenuRequest().isContentEditable():
            actions = QWebEnginePage.WebAction
            menu = QMenu(self)
            for operation in (actions.Undo, actions.Redo, actions.Cut, actions.Copy, actions.Paste, actions.SelectAll):
                menu.addAction(self.pageAction(operation))
            menu.exec(event.globalPos())
            menu.deleteLater()
        event.accept()


class Host(QObject):
    command = Signal(dict)

    def __init__(self, app, channel, options):
        super().__init__(app)
        self.app = app
        self.channel = channel
        self.options = options
        self.kind = options["kind"]
        self.origin = QUrl(local_origin(self.kind, options["url"]))
        self.directory = Path(options["profile"])
        self.frame = Frame(self.kind, options["language"], self.directory)
        self.frame.closeRequested.connect(self.request_close)
        self.frame.stateChanged.connect(self.window_state)
        self.profile = profile_for(self, self.directory)
        self.profile.setHttpAcceptLanguage(options["language"])
        self.profile.downloadRequested.connect(self.download)
        self.view = Canvas(self.frame)
        self.view.setAcceptDrops(self.kind == "editor")
        self.frame.attach_view(self.view)
        self.page = None
        self.popups = []
        self.ready = False
        self.pending = False
        self.closing = False
        self.choosing = False
        self.announced = False
        self.last_exit = 0
        self.stage = 0
        self.stable = self.last_response = time.monotonic()
        self.command.connect(self.handle, Qt.ConnectionType.QueuedConnection)
        self.timer = QTimer(self, interval=3000)
        self.timer.timeout.connect(self.ping)
        self.create_page()

    def create_page(self):
        old = self.page
        self.page = page = Page(self, self.view)
        self.view.setPage(page)
        if old:
            old.deleteLater()
        page.setBackgroundColor(QColor("#f5f7fb"))
        page.loadFinished.connect(self.loaded)
        page.renderProcessTerminated.connect(self.crashed)
        page.windowCloseRequested.connect(self.user_close)
        page.fullScreenRequested.connect(self.fullscreen)
        page.newWindowRequested.connect(self.open_link)

    def start(self):
        self.app.installEventFilter(self)
        self.frame.restore()
        self.view.setFocus()
        self.page.load(QUrl(self.options["url"]))
        self.timer.start()
        threading.Thread(target=self.commands, daemon=True).start()

    def commands(self):
        try:
            while not self.closing:
                self.command.emit(self.channel.read())
        except (ValueError, EOFError, OSError):
            self.command.emit({"command": "close"})

    def send(self, event, **fields):
        try:
            self.channel.send(event, **fields)
        except OSError:
            self.quit()

    @Slot(dict)
    def handle(self, payload):
        if self.closing:
            return
        command = payload.get("command")
        if command == "close":
            self.quit()
        elif command == "hide" and self.kind == "launcher":
            self.frame.save()
            self.frame.hide()
            self.send("hidden")
        elif command == "show":
            if self.frame.isMinimized():
                self.frame.setWindowState(self.frame.windowState() & ~Qt.WindowState.WindowMinimized)
            if self.kind == "playback":
                self.frame.showFullScreen()
            else:
                self.frame.show()
            self.frame.raise_()
            self.frame.activateWindow()
            self.send("shown")
        elif command == "reload" and self.kind != "editor":
            self.recover()
        elif command == "choose" and self.kind == "launcher" and not self.choosing:
            kind = payload.get("kind")
            choices = {"update": "SCREEN AXIS (*.kiosk-update)", "qr": "QR (*.png *.jpg *.jpeg *.webp)"}
            if kind in choices:
                path = self.choose(QFileDialog.getOpenFileName, "", choices[kind])
                self.send("chosen", kind=kind, path=path)

    def choose(self, dialog, default, filters):
        if self.choosing or self.closing:
            return ""
        self.choosing = True
        self.send("picker", active=True)
        try:
            path, _ = dialog(self.frame, PRODUCT_NAME, default, filters)
            return "" if self.closing else path
        finally:
            self.choosing = False
            self.last_response = time.monotonic()
            self.send("picker", active=False)

    def request_close(self):
        if self.kind == "editor":
            self.page.triggerAction(QWebEnginePage.WebAction.RequestClose)
        elif self.kind == "launcher" and self.ready and not self.closing:
            page = self.page

            def finish(handled):
                if not self.closing and page is self.page and handled is not True:
                    self.user_close()

            page.runJavaScript("window.Desktop?.confirmSetupExit?.() === true", finish)
        else:
            self.user_close()

    def user_close(self):
        if self.kind == "editor":
            self.send("close")
            self.quit()
        elif self.kind == "launcher":
            self.send("close")
        elif time.monotonic() - self.last_exit > 1:
            self.last_exit = time.monotonic()
            self.send("exit_prompt")

    def quit(self, code=0):
        if self.closing:
            return
        self.closing = True
        self.timer.stop()
        self.frame.save()
        self.app.removeEventFilter(self)
        self.app.exit(code)

    def fail(self, reason):
        self.send("failed", reason=reason)
        self.quit(1)

    def loaded(self, ok):
        if self.closing or self.sender() is not self.page:
            return
        if not same_origin(self.page.url(), self.origin):
            self.fail("origin")
            return
        if not ok:
            if self.kind != "editor":
                QTimer.singleShot(500, self.recover)
            elif not self.ready:
                self.fail("initial_load")
            return
        if self.kind == "playback":
            self.page.runJavaScript(TV_CONTROLS, QWebEngineScript.ScriptWorldId.ApplicationWorld)
        self.ready = True
        self.frame.reveal_view(self.view)
        self.window_state()
        self.ping()

    def window_state(self):
        if self.ready and not self.closing and self.kind == "launcher":
            state = json.dumps(self.frame.isMaximized())
            self.page.runJavaScript("dispatchEvent(new CustomEvent('axis-window-state',{detail:{maximized:" + state + "}}))")

    def ping(self):
        if self.closing or self.choosing:
            return
        now = time.monotonic()
        if now - self.last_response > (28 if self.kind != "editor" else 85):
            self.recover()
        elif self.ready and not self.pending:
            page = self.page
            self.pending = True
            callback = lambda state: self.responded(page, state)
            if self.kind == "launcher":
                page.runJavaScript("window.Desktop?.state ? document.readyState : ''", callback)
            else:
                page.runJavaScript("document.readyState", QWebEngineScript.ScriptWorldId.ApplicationWorld, callback)

    def responded(self, page, state):
        if self.closing or page is not self.page:
            return
        self.pending = False
        if state not in ("complete", "interactive"):
            return
        now = self.last_response = time.monotonic()
        if self.stage and now - self.stable > 120:
            self.stage = 0
        fields = {"maximized": self.frame.isMaximized(), "visible": self.frame.isVisible()}
        if not self.announced:
            self.announced = True
            fields.update(pyside=__version__, qt=qVersion(), engine=qWebEngineVersion(),
                          chromium=qWebEngineChromiumVersion(), software=self.options["software"])
            self.send("recovered" if self.stage else "ready", **fields)
        else:
            self.send("heartbeat", **fields)

    def crashed(self, status, code):
        if self.sender() is self.page and not self.closing:
            self.recover()

    def recover(self):
        if self.closing:
            return
        url = self.page.url()
        if self.kind == "editor" or self.stage >= 2 or not same_origin(url, self.origin) or url.path().startswith("/open/"):
            self.fail("renderer")
            return
        self.ready = self.pending = self.announced = False
        self.stable = self.last_response = time.monotonic()
        self.stage += 1
        if self.stage == 2:
            self.create_page()
        self.page.load(url)

    def fullscreen(self, request):
        if self.kind == "editor" and same_origin(request.origin(), self.origin):
            request.accept()
            self.frame.switch_fullscreen(request.toggleOn())
        else:
            request.reject()

    def open_link(self, request):
        if (self.kind != "editor" or not request.isUserInitiated()
                or not same_origin(request.requestedUrl(), self.origin) or self.popups):
            return
        frame = Frame("editor", self.options["language"], self.directory)
        view = Canvas(frame)
        page = Page(self, view)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.FullScreenSupportEnabled, False)
        view.setPage(page)
        frame.column.addWidget(view)

        def close():
            if frame in self.popups:
                self.popups.remove(frame)
                frame.deleteLater()

        frame.closeRequested.connect(lambda: page.triggerAction(QWebEnginePage.WebAction.RequestClose))
        page.windowCloseRequested.connect(close)
        self.popups.append(frame)
        frame.resize(self.frame.size())
        frame.show()
        request.openIn(page)

    def download(self, item):
        save_download(self, item)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.KeyPress or self.closing:
            return False
        key = event.key()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        if key == Qt.Key.Key_F12 or (ctrl and key in (Qt.Key.Key_O, Qt.Key.Key_N, Qt.Key.Key_P, Qt.Key.Key_S, Qt.Key.Key_U)):
            return True
        if self.kind == "playback":
            if key in (Qt.Key.Key_Escape, Qt.Key.Key_F11) or (ctrl and key == Qt.Key.Key_W):
                self.user_close()
                return True
            if key in (Qt.Key.Key_F5, Qt.Key.Key_Back) or (ctrl and key == Qt.Key.Key_R):
                return True
        elif QApplication.activeWindow() is self.frame:
            if key == Qt.Key.Key_Escape and self.frame.isFullScreen():
                self.page.triggerAction(QWebEnginePage.WebAction.ExitFullScreen)
                return True
            if ctrl and key == Qt.Key.Key_W:
                self.request_close()
                return True
            if ctrl and key in (Qt.Key.Key_0, Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
                factor = self.view.zoomFactor() + (-0.1 if key == Qt.Key.Key_Minus else 0.1)
                self.view.setZoomFactor(1 if key == Qt.Key.Key_0 else min(2, max(0.7, factor)))
                return True
        return False


def execute(channel, options):
    app = QApplication([PRODUCT_NAME])
    app.setQuitOnLastWindowClosed(False)
    QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
    host = Host(app, channel, options)

    def on_error(kind, error, trace):
        if not host.closing:
            host.fail(kind.__name__)

    sys.excepthook = on_error
    host.start()
    code = app.exec()
    host.closing = True
    for frame in [*host.popups, host.frame]:
        frame.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if isValid(host.profile):
        host.profile.deleteLater()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return code
