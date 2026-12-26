import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from flask import request, request_finished

from kiosk.database import get_database
from kiosk.features.devices.registration import ALPHABET
from kiosk.updates.storage import decode, digest, safe_node


MODEL = "SM-A307FN"
PACKAGE = "org.screenaxis.client.training"
APK = "ScreenAxis-training.apk"
DISPLAY = "Samsung · Обучение"
PAIR_CODE = re.compile(rf"\b[{ALPHABET}]{{3}}-[{ALPHABET}]{{3}}\b")
MOBILE = Path(__file__).resolve().parents[1] / "build/axis-training/mobile-v2"
USB_ERROR = "Подключите один разблокированный Samsung по USB и подтвердите отладку. Нажмите «Подключить Samsung»."
BUSY = "Учебный порт телефона занят. Другие подключения сохранены."
VERIFY = "Телефон или заявка не совпали с учебным стендом. Проверьте устройство и адрес."
SETUP = "Откройте настройки SCREEN AXIS TRAINING на Samsung. Оставьте телефон разблокированным и повторите подключение."
WRONG_APK = "Не удалось подтвердить учебное приложение. Сохраните установленную версию и проверьте комплект стенда."


def sdk():
    return Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
                or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk").resolve()


def build():
    from android import build as android
    from tools.build_versions import START

    source = MOBILE.parent / "bundle/resources/update-trust.json"
    code = int(START["android"].rsplit(".", 1)[1])
    target = MOBILE / APK
    if target.exists() or target.with_suffix(".sha256").exists():
        raise FileExistsError("Keep the existing training APK and checksum together.")
    apk = android.build(sdk(), source, mode="training", version_code=code, output_dir=MOBILE)
    with apk.with_suffix(".sha256").open("x", encoding="ascii") as output:
        output.write(digest(apk) + "\n")


def checked_apk(station):
    root = station.resources if getattr(sys, "frozen", False) else MOBILE
    path = root / APK
    stamp = path.with_suffix(".sha256")
    if any(item.resolve() != item or safe_node(item).st_size > limit
           for item, limit in [(stamp, 80), (path, 32 * 1024**2)]):
        raise RuntimeError(WRONG_APK)
    expected = stamp.read_text("ascii").strip()
    if expected != digest(path):
        raise RuntimeError(WRONG_APK)
    with ZipFile(path) as archive:
        if (archive.getinfo("assets/pages.json").file_size > 16384
                or decode(archive.read("assets/pages.json")) != station.keys
                or b"Lorg/screenaxis/client/training/SetupActivity;" not in archive.read("classes.dex")):
            raise RuntimeError(WRONG_APK)
    return path, expected


def pairing_request(message, pending):
    codes = PAIR_CODE.findall(message)
    matches = [item for item in pending if item["platform"] == "android"
               and message.endswith(" " + grouped(item["verification"]))]
    if len(codes) != 1 or len(matches) != 1:
        raise RuntimeError(VERIFY)
    return matches[0], codes[0]


def grouped(verification):
    if not re.fullmatch("[0-9a-f]{24}", verification):
        raise RuntimeError(VERIFY)
    return " ".join(re.findall(".{4}", verification))


def management_request(message, pending, display):
    matches = [item for item in pending if item["device_id"] == display and item["platform"] == "android"
               and len(item["words"].split()) == 5 and message.endswith(" " + item["words"])]
    if len(matches) != 1:
        raise RuntimeError(VERIFY)
    return matches[0]


def point(element):
    if element is None or element.get("enabled") != "true":
        raise RuntimeError(SETUP)
    left, top, right, bottom = map(int, re.findall(r"-?\d+", element.get("bounds")))
    if left < 0 or top < 0 or right <= left or bottom <= top:
        raise RuntimeError(SETUP)
    return str((left + right) // 2), str((top + bottom) // 2)


class TrainingPhone:
    def __init__(self, station):
        self.station = station
        self.serial = None
        self.manager = None
        self.port = "tcp:" + str(station.port)
        self.owned = False

    def _invoke(self, *args, timeout=15):
        adb = sdk() / "platform-tools/adb.exe"
        result = subprocess.run([adb, *args], capture_output=True, timeout=timeout,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            raise RuntimeError(USB_ERROR)
        return result.stdout.decode("utf-8", "replace").strip()

    def _adb(self, *args, timeout=15):
        return self._invoke("-s", self.serial, *args, timeout=timeout)

    def _shell(self, *args):
        return self._adb("shell", *args)

    def _identify(self):
        current = self._invoke("-d", "get-serialno")
        if not current or current == "unknown" or (self.serial and current != self.serial):
            raise RuntimeError(USB_ERROR)
        self.serial = current
        if (self._adb("get-state") != "device" or self._shell("getprop", "ro.product.model") != MODEL
                or self._shell("am", "get-current-user") != "0"):
            raise RuntimeError(USB_ERROR)

    def _forward(self):
        return [fields[-1] for line in self._adb("reverse", "--list").splitlines()
                if len(fields := line.split()) >= 2 and fields[-2] == self.port]

    def _link(self):
        routes = self._forward()
        if routes:
            if not self.owned or routes != [self.port]:
                raise RuntimeError(BUSY)
            return
        self._adb("reverse", "--no-rebind", self.port, self.port)
        self.owned = True
        if self._forward() != [self.port]:
            raise RuntimeError(BUSY)

    def close(self):
        if not self.owned:
            return
        try:
            self._identify()
            if self._forward() == [self.port]:
                self._adb("reverse", "--remove", self.port)
        except (RuntimeError, OSError, subprocess.SubprocessError):
            pass
        finally:
            self.owned = False

    def _install(self):
        path, expected = checked_apk(self.station)
        packages = self._shell("pm", "list", "packages", PACKAGE).splitlines()
        if "package:" + PACKAGE not in packages:
            if "Success" not in self._adb("install", "--no-incremental", "-R", "--user", "0", "--pkg", PACKAGE,
                                          str(path), timeout=80):
                raise RuntimeError(WRONG_APK)
        actual = self._installed_digest()
        if actual == "cfa6568a195d22b0a9c0c8af5c92c1f3488a78920210f2557ba92c52cf9dcb79" and actual != expected:
            if "Success" not in self._adb("install", "--no-incremental", "-r", "--user", "0", "--pkg", PACKAGE,
                                          str(path), timeout=80):
                raise RuntimeError(WRONG_APK)
            actual = self._installed_digest()
        if actual != expected:
            raise RuntimeError(WRONG_APK)

    def _installed_digest(self):
        current = self._shell("pm", "path", PACKAGE).removeprefix("package:")
        if not re.fullmatch(r"/data/app/[\w./=~+-]+/base\.apk", current):
            raise RuntimeError(WRONG_APK)
        result = self._shell("sha256sum", current).split()
        if not result or not re.fullmatch("[0-9a-f]{64}", result[0]):
            raise RuntimeError(WRONG_APK)
        return result[0]

    def _activity(self):
        line = self._shell("dumpsys window | grep mCurrentFocus || true")
        name = re.escape(PACKAGE)
        match = re.search(r"\s" + name + "/(?:" + name + r")?\.(Setup|Display|Management)Activity\b", line)
        return match[1] if match else None

    def _setup(self, *command):
        if self._activity() != "Setup":
            raise RuntimeError(SETUP)
        return self._shell(*command)

    def _nodes(self):
        text = self._setup("-tt", "uiautomator", "dump", "/dev/tty")
        tree = ElementTree.fromstring(text[text.index("<hierarchy"):text.index("</hierarchy>") + 12])
        return {node.get("resource-id").split("/")[-1]: node for node in tree.iter("node")
                if node.get("package") == PACKAGE and node.get("resource-id")}

    def _tap(self, item):
        self._setup("input", "tap", *point(item))

    def _fill(self, field, value):
        node = self._nodes().get(field)
        if node is None or node.get("class") != "android.widget.EditText":
            raise RuntimeError(SETUP)
        if node.get("text") == value:
            return
        self._tap(node)
        self._setup("input", "keyevent", "KEYCODE_MOVE_END", *(["KEYCODE_DEL"] * max(1, len(node.get("text")))))
        self._setup("input", "text", value)
        if "mInputShown=true" in self._setup("dumpsys input_method | grep mInputShown || true"):
            self._setup("input", "keyevent", "KEYCODE_BACK")
        if self._nodes()[field].get("text") != value:
            raise RuntimeError(SETUP)

    def _message(self, expected=None):
        deadline = time.monotonic() + 16
        while time.monotonic() < deadline:
            nodes = self._nodes()
            if "message" not in nodes:
                continue
            text = " ".join(nodes["message"].get("text").split())
            if expected is None:
                if len(text.split()) >= 5:
                    return text
            elif expected in text and "button1" in nodes and nodes["button1"].get("enabled") == "true":
                if not PAIR_CODE.search(text):
                    self._tap(nodes["button1"])
                    return
        raise RuntimeError(VERIFY)

    def _register(self):
        self._fill("address", "localhost")
        self._fill("port", str(self.station.port))
        nodes = self._nodes()
        if "connect" not in nodes:
            x, y = point(nodes["viewport"])
            self._setup("input", "swipe", x, y, x, str(int(y) // 3), "390")
            nodes = self._nodes()
        self._tap(nodes.get("connect"))
        server = self.station.main.server
        message = self._message()
        item, code = pairing_request(message, server.pending(**self.station.account))
        display = server.approve(item["id"], code, verification=item["verification"], name=DISPLAY,
                                 mode="tv", language="ru", volume=0, **self.station.account)
        self._message(grouped(item["verification"]))
        return display

    def _wait(self, activities):
        deadline = time.monotonic() + 14
        while time.monotonic() < deadline:
            current = self._activity()
            if current in activities:
                return current
            time.sleep(.25)
        raise RuntimeError(SETUP)

    def _binding(self):
        with self.station.main.app.app_context():
            rows = get_database().execute(
                "SELECT id FROM devices WHERE name=? AND platform='android' AND mode='tv' AND revoked_at IS NULL",
                (DISPLAY,),
            ).fetchall()
        if not rows:
            return None, None
        if len(rows) != 1:
            raise RuntimeError(VERIFY)
        display = rows[0]["id"]
        permissions = self.station.main.server.management
        managers = [item["id"] for item in permissions.review(**self.station.account)[1]
                    if item["device_id"] == display and item["platform"] == "android"]
        if len(managers) > 1:
            raise RuntimeError(VERIFY)
        return display, managers[0] if managers else None

    def _open(self):
        display, manager = self._binding()
        current = self._activity()
        if current == "Management" and manager and manager == self.manager:
            return
        if current != "Setup":
            self._shell("am", "start", "-W", "--activity-reorder-to-front", "-n", PACKAGE + "/.SetupActivity")
            current = self._wait({"Setup", "Display"})
        if current == "Setup" and not display:
            if "manage" in self._nodes():
                raise RuntimeError(VERIFY)
            display = self._register()
            current = self._wait({"Display"})
        if current == "Display":
            if not display or self._activity() != "Display":
                raise RuntimeError(VERIFY)
            self._shell("input", "keyevent", "KEYCODE_BACK")
            self._wait({"Setup"})

        ready = threading.Event()

        def signed_login(sender, response):
            if (request.path == "/admin/login" and request.method == "GET" and response.status_code == 200
                    and manager and request.environ.get("screen_axis.management_device") == manager):
                ready.set()

        with request_finished.connected_to(signed_login, self.station.main.app):
            self._tap(self._nodes().get("manage"))
            if not manager:
                permissions = self.station.main.server.management
                item = management_request(self._message(), permissions.pending(**self.station.account), display)
                manager = permissions.approve(item["id"], item["words"], **self.station.account)
                self._message(item["words"])
            self._wait({"Management"})
            if not ready.wait(15) or self._activity() != "Management":
                raise RuntimeError(VERIFY)
            self.manager = manager

    def connect(self):
        try:
            if (self.station.main.address != ("127.0.0.1", self.station.port)
                    or self.station.port == 18222 or not self.station.main.app.config.get("TRAINING_SITE")):
                raise RuntimeError(VERIFY)
            self._identify()
            self._install()
            self._link()
            self._open()
            return "На Samsung войдите под той же учебной записью. Выберите «Обучение» и нужную главу."
        except Exception as error:
            if isinstance(error, RuntimeError) and str(error) in (USB_ERROR, BUSY, WRONG_APK, VERIFY, SETUP):
                raise
            raise RuntimeError(SETUP) from None


if __name__ == "__main__":
    build()
