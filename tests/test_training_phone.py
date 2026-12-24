import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

from flask import Flask

from tools import training_phone as mobile


class TrainingPhoneTests(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.config["TRAINING_SITE"] = object()
        app.add_url_rule("/admin/login", "login", lambda: "ok")
        main = SimpleNamespace(app=app, address=("127.0.0.1", 18324), server=Mock())
        self.station = SimpleNamespace(port=18324, main=main, account={}, keys={"site": "lab"})
        self.phone = mobile.TrainingPhone(self.station)

    def test_refuses_unrelated_station_and_other_devices_before_touch(self):
        self.phone._invoke = Mock()
        self.station.main.address = ("127.0.0.1", 18222)
        with self.assertRaisesRegex(RuntimeError, mobile.VERIFY):
            self.phone.connect()
        self.phone._invoke.assert_not_called()
        self.station.main.address = ("127.0.0.1", self.station.port)
        self.phone._invoke.side_effect = ["device-a", "device", "another model"]
        with self.assertRaisesRegex(RuntimeError, mobile.USB_ERROR):
            self.phone.connect()
        self.phone._invoke.side_effect = ["device-b"]
        with self.assertRaisesRegex(RuntimeError, mobile.USB_ERROR):
            self.phone._identify()
        self.assertEqual(self.phone.serial, "device-a")

    def test_reverse_preserves_preexisting_and_reassigned_routes(self):
        self.phone._identify = Mock()
        owned = "usb tcp:18324 tcp:18324"
        other = "usb tcp:18222 tcp:18222"
        changed = "usb tcp:18324 tcp:15990"
        self.phone._adb = Mock(side_effect=[owned, other, "", other + "\n" + owned, changed])
        with self.assertRaisesRegex(RuntimeError, mobile.BUSY):
            self.phone._link()
        self.phone.close()
        self.assertEqual(self.phone._adb.call_count, 1)
        self.phone._link()
        self.phone.close()
        self.assertIn(call("reverse", "--no-rebind", "tcp:18324", "tcp:18324"), self.phone._adb.mock_calls)
        self.assertFalse(any("--remove" in entry.args for entry in self.phone._adb.mock_calls))
        self.phone._adb = Mock(side_effect=[other, "", owned, owned, ""])
        self.phone._link()
        self.phone.close()
        self.phone._adb.assert_called_with("reverse", "--remove", "tcp:18324")

    def test_pairing_requires_exact_device_code_and_all_six_groups(self):
        request = {"verification": "abcd" * 6, "platform": "android"}
        text = "ABC-234 " + " ".join(["abcd"] * 6)
        self.assertEqual(mobile.pairing_request(text, [request]), (request, "ABC-234"))
        for message, pending in [
            (text[:-1], [request]), (text, [request, request]), ("ABC-234 " + text, [request]),
            (text, [{**request, "platform": "windows"}]), (text, [{**request, "verification": "abcd"}]),
        ]:
            with self.assertRaisesRegex(RuntimeError, mobile.VERIFY):
                mobile.pairing_request(message, pending)

    def test_resume_approved_display_needs_exact_words_and_its_own_login(self):
        request = {"device_id": "display", "platform": "android", "id": "request", "words": "one two three four five"}
        permissions = self.station.main.server.management
        permissions.pending.return_value = [request]
        permissions.approve.return_value = "approved"
        phone = self.phone
        phone._binding = Mock(return_value=("display", None))
        phone._activity = Mock(side_effect=["Setup", "Setup", "Management"])
        phone._tap = Mock()
        phone._nodes = Mock(return_value={"manage": object()})
        phone._message = Mock(side_effect=["prefix two one three four five", "prefix " + request["words"], None])
        with self.assertRaisesRegex(RuntimeError, mobile.VERIFY):
            phone._open()
        permissions.approve.assert_not_called()
        client = self.station.main.app.test_client()
        phone._wait = lambda _: client.get("/admin/login", environ_overrides={"screen_axis.management_device": "approved"})
        phone._open()
        permissions.approve.assert_called_once_with("request", request["words"])
        self.assertEqual(phone.manager, "approved")

    def test_other_management_session_is_not_confirmation(self):
        phone = self.phone
        phone._binding = Mock(return_value=("display", "expected"))
        phone._activity = Mock(return_value="Management")
        phone._shell = Mock()
        phone._nodes = Mock(return_value={"manage": object()})
        phone._tap = Mock()
        client = self.station.main.app.test_client()
        phone._wait = Mock(side_effect=["Setup", lambda: None])
        phone._tap.side_effect = lambda _: client.get("/admin/login", environ_overrides={"screen_axis.management_device": "other"})
        with patch("tools.training_phone.threading.Event.wait", lambda event, timeout: event.is_set()):
            with self.assertRaisesRegex(RuntimeError, mobile.VERIFY):
                phone._open()
        self.assertIsNone(phone.manager)

    def test_apk_must_match_training_namespace_hash_and_lab_trust(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(mobile, "MOBILE", root))
        path = root / mobile.APK
        with ZipFile(path, "w") as archive:
            archive.writestr("assets/pages.json", '{"site":"lab"}')
            archive.writestr("classes.dex", "Lorg/screenaxis/client/training/SetupActivity;")
        path.with_suffix(".sha256").write_text(mobile.digest(path), encoding="ascii")
        self.assertEqual(mobile.checked_apk(self.station)[0], path)
        self.station.keys = {"site": "other"}
        with self.assertRaisesRegex(RuntimeError, mobile.WRONG_APK):
            mobile.checked_apk(self.station)
        self.station.keys = {"site": "lab"}
        with path.open("ab") as stream:
            stream.write(b"changed")
        with self.assertRaisesRegex(RuntimeError, mobile.WRONG_APK):
            mobile.checked_apk(self.station)
