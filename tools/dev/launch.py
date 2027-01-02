import ctypes
import hashlib
import json
import msvcrt
import os
import sys
import time
import traceback
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[2]
ROOT = SOURCE.parent
DATA = ROOT / "profile"
sys.path.insert(0, str(SOURCE))


def record(event):
    with (ROOT / "events.log").open("a", encoding="utf-8") as log:
        print(time.strftime("%Y-%m-%d %H:%M:%S"), event, file=log)


def error_name(exc):
    frame = traceback.extract_tb(exc.__traceback__)[-1]
    return f"{type(exc).__name__} {Path(frame.filename).name}:{frame.lineno}"


def visible(pid):
    user = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def visit(hwnd, _):
        owner = ctypes.c_ulong()
        user.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(True)
        return True

    user.EnumWindows(visit, 0)
    return bool(found)


def publish(state):
    temp = ROOT / "state.new"
    temp.write_text(json.dumps(state), encoding="ascii")
    temp.replace(ROOT / "state.json")


def run():
    from kiosk.launcher.windows import Tray
    from kiosk.windows_client.desktop_core import DesktopCore

    class Development(DesktopCore):
        def failed(self, error, **options):
            record(error_name(error))
            return super().failed(error, **options)

    core = Development(ROOT / "resources", DATA, "ScreenAxisDev")
    core.cancel_start()
    tray = Tray(core.identity, lambda: core.notify("show"), lambda: core.notify("tray_exit"), tooltip="SCREEN AXIS DEV")
    version = (ROOT / "revision").read_text()
    record("starting " + version[:12])
    stop = ROOT / "stop"
    last = None
    awakened = False

    def poll():
        nonlocal last, awakened, version
        try:
            app = core.desktop
            if not awakened and app.display and not core.working and (core.role != "combined" or app.site and app.site.address):
                app.display.wake.set()
                awakened = True
            views = [v for v in core.views.items.values() if v.live() and v.loaded and
                     time.monotonic() - v.last < 20 and visible(v.process.pid)]
            busy = bool(core.working or core.form_id or app.window("editor") or app.exit_locked()
                        or any(v.choosing for v in core.views.items.values()))
            refresh = ROOT / "refresh.json"
            if refresh.exists() and not busy:
                request = json.loads(refresh.read_bytes())
                if request["pid"] == os.getpid() and request["before"] == version:
                    if app.site:
                        app.site.app.jinja_env.cache.clear()
                    version = request["after"]
                    record("refreshed " + version[:12])
                refresh.unlink(missing_ok=True)
            profile = app.client and app.client.profile
            state = dict(pid=os.getpid(), version=version, window=[v.kind for v in views],
                         busy=busy, configured=bool(core.configured and profile),
                         server=bool(app.site and app.site.address and not app.site.server.interrupted),
                         device=hashlib.sha256(profile["device_id"].encode()).hexdigest() if profile else "",
                         display=bool(app.display), online=core.online)
            if state != last or time.time() - (ROOT / "state.json").stat().st_mtime > 1:
                publish(state)
                last = state
            if stop.exists() and stop.read_text() == str(os.getpid()):
                stop.unlink()
                if not busy:
                    record("stop requested")
                    core.views["launcher"].send("close")
                    core.exit()
                else:
                    record("busy: close editor, form or protected playback")
        except OSError:
            pass
        core.root.after(150, poll)

    try:
        core.start()
        core.root.after(100, poll)
        core.root.run()
    finally:
        tray.close()
        core.shutdown()
        record("stopped")


if __name__ == "__main__":
    with (ROOT / "process.lock").open("a+b") as lock:
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            run()
        except Exception as error:
            record(error_name(error))
            raise
