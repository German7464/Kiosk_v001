import argparse
import json
import queue
import secrets
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

from kiosk.config import Config
from kiosk.updates.storage import load
from kiosk.windows_client.desktop_core import DesktopCore
from kiosk.windows_client.qt_view_io import configure_engine
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import open_device, private_folder


class DesktopFixture:
    def __init__(self, resources, output, folder, software):
        configure_engine(software)
        from PySide6.QtWidgets import QApplication
        from PySide6.QtNetwork import QNetworkProxy

        self.software = software
        self.qt = QApplication([])
        self.qt.setQuitOnLastWindowClosed(False)
        QNetworkProxy.setApplicationProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.output = output
        self.core = DesktopCore(resources, folder / "ScreenAxisData", "QtFixture" + secrets.token_hex(6))
        self.requests = queue.SimpleQueue()
        self.core.views.open = lambda *args: self.requests.put(args)
        self.windows = []
        self.displays = {}
        self.failure = ""
        self.stall_photo = False

    def send(self, event, **fields):
        if event == "failed":
            self.failure = fields["reason"]
        if event == "ready":
            self.core.views[self.window.kind].status.update(fields)

    def cycle(self):
        self.core.root.cycle()
        self.qt.processEvents()
        if self.failure:
            raise RuntimeError(self.failure)
        time.sleep(0.012)

    def wait(self, name, condition, timeout=16):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.cycle()
            value = condition()
            if value:
                return value
        raise TimeoutError(name)

    def javascript(self, expression):
        result = []
        self.window.page.runJavaScript(expression, result.append)
        self.wait("script", lambda: result, 4)
        return result[0]

    def until(self, expression, name):
        self.wait(name, lambda: self.javascript("Boolean(" + expression + ")"))

    def open(self, expected):
        from PySide6.QtCore import QUrl
        from kiosk.windows_client.qt_view_runtime import Host

        self.wait("open " + expected, lambda: not self.requests.empty())
        kind, url, profile = self.requests.get()
        assert kind == expected
        self.window = Host(self.qt, self, dict(kind=kind, url=url, profile=str(profile),
                                                language=self.core.language, software=self.software))
        self.windows.append(self.window)
        self.qt.installEventFilter(self.window)
        self.window.frame.restore()
        self.window.view.setFocus()
        if kind == "launcher":
            from kiosk.windows_client.qt_frame import Opening
            assert isinstance(self.window.frame.layers.currentWidget(), Opening)
            self.qt.processEvents()
            assert self.window.frame.grab().save(str(self.output / "launcher-starting.png"))
        self.window.page.load(QUrl(url))
        self.wait("Qt page", lambda: self.window.ready)
        if kind != "playback":
            assert self.window.frame.layers.count() == 1
            assert self.window.frame.layers.currentWidget() is self.window.view
        self.window.timer.start()

    def click(self, selector):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest

        ref = "document.querySelector(" + json.dumps(selector) + ")"
        self.until(ref + "?.getClientRects().length && !" + ref + ".closest('[inert]') && !" +
                   ref + ".matches(':disabled')", selector)
        self.javascript(ref + ".scrollIntoView({block:'nearest',behavior:'instant'})")
        position = ("JSON.stringify((()=>{const node=" + ref + ";const r=node.getBoundingClientRect();"
                    "const x=r.left+r.width/2,y=r.top+r.height/2;"
                    "return node.contains(document.elementFromPoint(x,y)) ? [x,y] : []})())")
        if not json.loads(self.javascript(position)):
            self.javascript(ref + ".scrollIntoView({block:'center',behavior:'instant'})")
        point = self.wait("obscured " + selector, lambda: json.loads(self.javascript(position)), 3)
        widget = self.window.view.focusProxy() or self.window.view
        zoom = self.window.view.zoomFactor()
        QTest.mouseClick(widget, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         QPoint(*(round(value * zoom) for value in point)))

    def type(self, selector, value):
        from PySide6.QtTest import QTest

        self.click(selector)
        QTest.keyClicks(self.window.view.focusProxy() or self.window.view, value)

    def picture(self, name):
        self.javascript("window.testPainted=false;requestAnimationFrame(()=>requestAnimationFrame(()=>window.testPainted=true))")
        self.until("window.testPainted", "render " + name)
        for _ in range(50 if self.window.kind == "playback" else 18):
            self.cycle()
        assert self.javascript("document.documentElement.scrollWidth <= innerWidth+1"), name
        assert self.window.frame.grab().save(str(self.output / (name + ".png")))
        print(name, flush=True)

    def step(self, step):
        self.until("document.querySelector('.training-card')?.dataset.step===" + json.dumps(step), step)

    def course(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        self.click("#takeTour")
        self.step("role")
        self.picture("training-highlight")
        self.click("#create")
        self.step("site_name")
        self.type("#siteName", "North")
        self.click("[data-command=next]")
        self.step("login")
        self.picture("training-account")
        self.click("[data-command=next]")
        self.step("practice_password")
        self.click("[data-command=sample]")
        self.until("document.querySelector('#password').value==='Север-Demo-1234'", "insert practice phrase")
        self.click("[data-command=next]")
        self.step("reveal")
        self.click("#showPassword")
        self.until("document.querySelector('#password').type==='text'", "synthetic reveal")
        self.picture("training-reveal")
        self.click("#showPassword")
        self.step("local_display")
        self.click("#showHere")
        self.step("display_mode")
        self.javascript("const mode=document.querySelector('#mode');mode.value='tv';"
                        "mode.dispatchEvent(new Event('change',{bubbles:true}))")
        self.step("level")
        self.until("""(() => {
            const box = document.querySelector('.training-spotlight').getBoundingClientRect();
            const field = document.querySelector('#loudness').getBoundingClientRect();
            const space = Math.max(box.left - field.right, field.left - box.right,
                                   box.top - field.bottom, field.top - box.bottom);
            return space >= 12 && space <= 32 && !document.querySelector('.driver-popover-arrow').hidden;
        })()""", "volume ring and arrow clearance")
        self.picture("training-volume")
        self.click("#volume")
        self.step("network")
        self.click("[data-command=more]")
        self.click("[data-command=settings]")
        self.until("document.querySelector('dialog.training-settings').open", "appearance")
        self.picture("training-settings")
        self.javascript("const preset=document.querySelector('[name=preset]');"
                        "preset.value='contrast';preset.dispatchEvent(new Event('input',{bubbles:true}))")
        self.click("[data-settings-action=save]")
        self.until("!document.querySelector('dialog.training-settings').open", "settings saved")
        self.step("network")
        self.click("[data-command=exit]")
        self.until("!Desktop.practicing && !document.querySelector('.training-card')", "return to setup")
        self.wait("pause", lambda: self.core.lessons.progress.get("step") == "network" and any(
            '"interrupted"' in line and '"network"' in line for line in self.core.journal.history))
        self.javascript("window.beforeReload=true")
        self.window.page.triggerAction(self.window.page.WebAction.Reload)
        self.until("!window.beforeReload && window.Desktop?.state?.training?.step==='network'", "resumed state")
        self.click("#guide")
        self.click("#continue")
        self.step("network")
        assert self.javascript("TrainingSettings.value.opacity") == 78
        self.click("#lan")
        self.step("auto_start")
        self.click("#serverStartup")
        self.step("finish_site")
        self.until("""(() => {
            const copy = document.querySelector('.training-card').textContent;
            return copy.includes(document.querySelector('#volume').value + '%') &&
                copy.includes(Desktop.text.networkAvailable) && copy.includes(Desktop.text.startupOn) && !copy.includes('Demo-1234');
        })()""", "review active choices before practice submit")
        self.picture("training-review")
        self.click("#saveSite")
        self.step("device_requests")
        self.click("[data-action=pending]")
        self.step("join_display")
        self.click("#join")
        self.step("search_site")
        self.click("#discover")
        self.step("find")
        self.picture("training-search")
        self.click("[data-training-id=north]")
        self.step("verify")
        self.click("[data-action=confirm]")
        self.until("!document.querySelector('.training-card [data-note]').hidden", "recognize mismatch")
        self.step("verify")
        self.picture("training-verify")
        self.click("[data-action=cancel]")
        self.step("approval")
        self.click("[data-action=confirm]")
        self.step("style")
        self.click("[data-command=more]")
        self.click("[data-command=settings]")
        self.until("document.querySelector('dialog.training-settings').open", "appearance")
        self.javascript("const preset=document.querySelector('[name=preset]');preset.selectedIndex=1;"
                        "if(preset.value==='contrast') preset.selectedIndex=0;"
                        "preset.dispatchEvent(new Event('input',{bubbles:true}))")
        self.click("[data-settings-action=save]")
        self.step("window")
        QTest.mouseDClick(self.window.frame.title, Qt.MouseButton.LeftButton)
        self.step("settings_panel")
        QTest.mouseClick(self.window.frame.title.toggle, Qt.MouseButton.LeftButton)
        self.click("[data-tab=settings]")
        self.step("startup")
        self.click("#startup")
        self.step("play")
        self.click("[data-action=open]")
        self.step("status")
        self.click("[data-tab=diagnostics]")
        self.step("outage")
        self.click("[data-command=playing]")
        self.step("repair")
        self.click("#repairNow")
        self.step("publish")
        self.click("[data-action=manage]")
        self.wait("all desktop steps", lambda: len(self.core.lessons.progress["done"]) == 26)
        assert not self.core.desktop.options and not self.core.desktop.site
        self.picture("training-catalogue")
        self.click("#leave")

    def site(self, posts):
        if not posts:
            with patch("kiosk.windows_client.desktop_actions.discover", return_value=[]) as discovery:
                self.click("#join")
                self.wait("discovery", lambda: discovery.called and not self.core.working)
            self.core.message.set(self.core.t("offline"))
            self.until("!document.querySelector('#offlineSetup').hidden", "offline connection guidance")
            self.click("#changeRole")
            self.until("!document.querySelector('#choices').hidden && document.querySelector('#toast').hidden",
                       "discard connection error on role change")
        self.click("#create")
        self.until("document.querySelector('#showHere').checked && !document.querySelector('#local').hidden",
                   "combined setup")
        if not posts:
            for width, height, zoom in ((1280, 720, 1), (1366, 768, 1.25), (1600, 900, 1.5), (1920, 1080, 1)):
                self.window.frame.resize(width, height)
                self.window.view.setZoomFactor(zoom)
                self.picture(f"setup-{width}-{zoom:g}")
                position = self.javascript("JSON.stringify([innerWidth,innerHeight,"
                                           "getComputedStyle(document.querySelector('#siteSubmit')).position,"
                                           "document.querySelector('#saveSite').getBoundingClientRect().bottom])")
                _, viewport, _, bottom = json.loads(position)
                assert bottom <= viewport + 1, position
                assert self.javascript("document.querySelector('#toast').hidden")
            self.core.message.set("")
            self.window.view.setZoomFactor(1)
            self.window.frame.resize(1120, 740)
        self.click("#showHere")
        self.until("!document.querySelector('#showHere').checked && document.querySelector('#displayOptions').hidden",
                   "server only")
        self.picture("server-setup")
        password = secrets.token_hex(16)
        self.type("#password", password)
        self.window.frame.close()
        self.until("document.querySelector('#confirmExit').open && document.activeElement.id === 'stay'",
                   "cancel focused on pending setup")
        self.picture("setup-close")
        self.click("#stay")
        self.until("!document.querySelector('#confirmExit').open && document.querySelector('#password').value.length === 32",
                   "cancel preserves pending setup")
        self.click("#saveSite")
        self.until("window.Desktop.state?.server && !Desktop.state.busy", "local server")
        assert self.core.desktop.options["host"] == "127.0.0.1"
        assert self.core.desktop.options["role"] == "server"
        assert self.javascript("Desktop.confirmSetupExit()") is False
        self.picture("server-dashboard")
        if not self.javascript("document.querySelector('#moreTools').open"):
            self.click("#moreTools summary")
        self.click("[data-tab=diagnostics]")
        self.until("!document.querySelector('#technicalDetails').open", "technical details collapsed")
        self.click("#diagnostics [data-action=repair]")
        self.until("Desktop.state.notice === Desktop.text.site_checked && !Desktop.state.busy", "site checks")
        self.until("document.querySelector('#toast').hidden && "
                   "document.querySelector('#checkScope').innerText === Desktop.text.site_checked", "one check result")
        self.click("#technicalDetails summary")
        self.until("document.querySelector('#technicalDetails').open && "
                   "document.querySelector('#technical').innerText.includes(Desktop.text.disk_free)", "storage report")
        self.picture("server-technical")
        self.click("#technicalDetails summary")
        self.click("#home [data-action=pending]")
        self.until("document.querySelector('#utility [data-control=network_enable],#utility [data-control=network_refresh]')",
                   "explain local access")
        self.picture("server-network")
        self.click("#utility summary")
        self.click("#utility [data-control=list]")
        self.until("document.querySelector('#utility [data-control=publish_access]')", "approval")
        self.picture("server-confirmation")
        self.click("#utility [data-control=cancel]")
        self.until("!Desktop.state.form", "close approval")
        if posts:
            self.register(password)
            self.click("#home [data-action=manage]")
        else:
            self.click("#guide")
            self.click("#editorCourse")
        self.open("editor")
        assert self.javascript("document.documentElement.lang") == "ru"
        assert not self.javascript("document.querySelector('[name=password]') !== null"), "Setup session was lost"
        if posts:
            self.publish()
            return
        self.until("document.querySelector('[data-training-menu][aria-current=page]') && "
                   "document.querySelector('.training-menu [data-chapter=publish]')", "direct course after login")
        self.picture("training-contents")
        self.click("[data-chapter=publish]")
        self.step("create")
        self.click("[data-training-create]")
        self.step("text")
        self.type("textarea[name=short_description]", "North")
        self.click("[data-command=done]")
        self.step("photo")
        self.click("[data-command=example]")
        self.step("save")
        self.click("[data-editor-save]")
        self.step("preview")
        self.picture("editor-example")
        self.click("[data-editor-preview]")
        self.step("close")
        self.click("[data-admin-preview-modal] form button")
        self.step("targets")
        self.click("[data-screen-mode]:not(:checked)")
        self.click("[data-screen-mode]:not(:checked)")
        self.step("send")
        self.click("[data-publish-button]")
        self.step("delivery")
        self.picture("training-no-displays")

    def register(self, password):
        desktop = self.core.desktop
        site = desktop.site
        for mode in ("tv", "kiosk"):
            client = open_device(desktop.folder / ("client-" + mode))
            ticket = client.begin(*site.address)
            site.server.approve(ticket.request_id, ticket.code, verification=ticket.verification,
                                name="LAB " + mode, mode=mode, language="ru", volume=50,
                                username="admin", password=password)
            client.confirm(ticket.verification)
            self.displays[mode] = DisplaySession(client, desktop.folder / "players", desktop.keys)

    def publish(self):
        self.until("location.pathname==='/admin/posts/create'", "create shortcut")
        self.until("document.readyState==='complete' && document.querySelector('[data-editor-status]')?.innerText",
                   "editor ready")
        self.type("textarea[name=short_description]", "North")
        self.until("document.querySelector('textarea[name=short_description]').value==='North'", "typed")
        self.javascript("""
            (() => {
                const canvas = document.createElement("canvas");
                canvas.width = 3000;
                canvas.height = 2000;
                const context = canvas.getContext("2d");
                const sky = context.createLinearGradient(0, 0, 0, canvas.height);
                sky.addColorStop(0, "#072145");
                sky.addColorStop(.55, "#0894ab");
                sky.addColorStop(1, "#faefbb");
                context.fillStyle = sky;
                context.fillRect(0, 0, canvas.width, canvas.height);
                context.fillStyle = "#ffcc66";
                context.beginPath();
                context.arc(1740, 1100, 500, 0, Math.PI * 2);
                context.fill();
                for (let i=0; i<5; i++) {
                    context.fillStyle = "hsl(208 65% " + (36 - i*6) + "%)";
                    context.beginPath();
                    context.moveTo(0, 2000);
                    for (let x=0; x<=3000; x+=10) {
                        context.lineTo(x, 1170 + i*160 + 158*Math.sin(x/500 + 1.65*i));
                    }
                    context.lineTo(3000, 2000);
                    context.fill();
                }
                canvas.toBlob(blob => {
                    const input = document.querySelector("[data-photo-picker]");
                    const files = new DataTransfer();
                    files.items.add(new File([blob], "North.webp", {type:"image/webp"}));
                    input.files = files.files;
                    input.dispatchEvent(new Event("change", {bubbles:true}));
                }, "image/webp");
            })()
        """)
        photo = "document.querySelector('[data-selected-photo]')"
        self.until(photo + "?.naturalWidth > 100", "upload")
        self.click("[data-edit-crop]")
        self.click("[data-crop-zoom='0.15']")
        self.until("[...document.querySelectorAll('[data-crop-edge]')].every(input => +input.value > 0 "
                   "&& +input.value < 100)", "zoom changed")
        self.click("[data-crop-rotate]")
        self.picture("ordinary-crop")
        self.click("[data-crop-dialog] [value=apply]")
        vertical = photo + "?.naturalHeight > " + photo + "?.naturalWidth"
        self.until(vertical, "rotation applied")
        for mode in self.displays:
            self.click("[data-screen-mode=" + mode + "]:not(:checked)")
        self.click("[data-publish-button]:enabled")
        self.until(r"/^\/admin\/posts\/\d+\/edit$/.test(location.pathname)", "published")
        self.until("document.readyState==='complete' && " + vertical +
                   " && document.querySelectorAll('[data-screen-mode]:checked').length === 2", "published crop")
        self.picture("ordinary-publication")
        for mode, display in self.displays.items():
            display.synchronize()
            assert len(display.snapshot.display["events"]) == 1
            if self.stall_photo and mode == "tv":
                self.delayed_photo(display)
            else:
                self.render(mode, display)
            display.synchronize()
            display.stop()
        self.core.desktop.site.stop()
        for mode, old in list(self.displays.items()):
            display = DisplaySession(old.client, old.directory.parent, old.keys)
            self.displays[mode] = display
            display.restore()
            self.render(mode, display, offline=True)

    def delayed_photo(self, display):
        opened = threading.Event()
        release = threading.Event()
        resolve = display.snapshot.media
        requests = []

        def delayed(url):
            path = resolve(url)
            requests.append(url)
            if len(requests) == 1:
                opened.set()
                release.wait(30)
            return path

        try:
            with patch.object(display.snapshot, "media", delayed):
                self.render("tv", display, pending=opened)
            assert requests.count(requests[0]) >= 2
        finally:
            release.set()

    def render(self, mode, display, offline=False, pending=None):
        profile = private_folder(self.core.desktop.folder / ("playback-" + mode))
        self.requests.put(("playback", display.player.entry_url(), profile))
        self.open("playback")
        if mode == "kiosk":
            self.click("[data-kiosk-home] a[href='/kiosk/feed']")
        if pending:
            self.wait("photo request", pending.is_set)
            self.until("tvCover?.snapshot().state === 'loading'", "waiting for photo")
            self.until("document.querySelector('.photo-frame .story-placeholder')?.getClientRects().length",
                       "waiting indicator")
            self.picture("delayed-tv")
            self.until("tvCover.snapshot().state === 'failed'", "image load deadline")
            assert display.player.displayed() == (None, None), "The empty frame was acknowledged"
            self.picture("delayed-tv-retrying")
        selector = "[data-feed-text]" if mode == "kiosk" else "[data-tv-description]"
        self.until("document.querySelector('" + selector + "')?.innerText.includes('North') && "
                   "[...document.images].some(img=>img.naturalHeight>img.naturalWidth && "
                   "img.naturalWidth>200 && img.getClientRects().length)", mode)
        expected = display.snapshot.display["events"][0]["id"]
        self.wait("confirmed", lambda: display.player.displayed() == (display.snapshot.generation, expected))
        if mode == "kiosk":
            caption = "document.querySelector('[data-feed-copy]')"
            if self.javascript(caption + ".inert"):
                self.click("[data-feed-scroll]")
            self.until("getComputedStyle(" + caption + ").opacity==='1'", "kiosk caption")
        self.picture(("offline-" if offline else "ordinary-") + mode)
        self.window.timer.stop()
        self.window.frame.hide()

    def run(self, posts):
        self.core.language = self.core.views.language = "ru"
        self.core.start()
        self.open("launcher")
        self.until("window.Desktop?.state && !Desktop.state.configured", "first run")
        if posts:
            return self.site(True)
        for width, height, zoom in ((1280, 720, 1), (1366, 768, 1.25), (1600, 900, 1.5), (1920, 1080, 1)):
            self.window.frame.resize(width, height)
            self.window.view.setZoomFactor(zoom)
            self.picture(f"welcome-{width}-{zoom:g}")
        self.window.frame.resize(1120, 740)
        self.course()
        self.site(False)

    def close(self):
        from PySide6.QtCore import QEvent

        for window in self.windows:
            window.closing = True
            window.timer.stop()
            self.qt.removeEventFilter(window)
            window.frame.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for window in self.windows:
            window.profile.deleteLater()
        self.qt.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        for display in self.displays.values():
            display.stop()
        self.core.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("lab", nargs="?")
    parser.add_argument("--software", action="store_true")
    parser.add_argument("--source", action="store_true")
    parser.add_argument("--posts", action="store_true")
    parser.add_argument("--stall-photo", action="store_true")
    args = parser.parse_args()
    if args.stall_photo and not args.posts:
        parser.error("--stall-photo requires --posts")
    if bool(args.lab) == args.source or args.lab and not args.lab.isalnum():
        parser.error("Provide an isolated display LAB name.")
    build = Config.RESOURCE_DIR / "build"
    output = build / "qt-ui-checks" / ("qt-" + secrets.token_hex(5))
    output.mkdir(parents=True)
    print(output.name, flush=True)
    with tempfile.TemporaryDirectory(dir=output) as clean:
        if args.source:
            from tools.build_display_lab import prepare
            resources = prepare(Path(clean), "f" * 40)
        else:
            resources = build / "display-lab" / args.lab / "ScreenAxis" / "_internal" / "display-lab"
            load(resources / "lab.json")
        fixture = DesktopFixture(resources, output, Path(clean), args.software)
        fixture.stall_photo = args.stall_photo
        try:
            fixture.run(args.posts)
        finally:
            fixture.close()


if __name__ == "__main__":
    main()
