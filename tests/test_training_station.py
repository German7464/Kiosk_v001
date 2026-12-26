import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kiosk.updates.storage import UpdateError


@unittest.skipUnless(os.name == "nt", "The lab uses Windows DPAPI and private Chromium profiles")
class TrainingStationTests(unittest.TestCase):
    def test_browser_waits_for_exclusive_debug_marker_and_matching_job(self):
        from tools.training_display import StationBrowser

        browser = StationBrowser.__new__(StationBrowser)
        browser.profile = Path("profile")
        browser.job = Mock()
        browser.job.pids.return_value = {123}
        marker = "14567\n/devtools/browser/a5e6"
        with patch.object(Path, "read_text", side_effect=[FileNotFoundError, PermissionError, "145", marker, marker]), \
                patch("tools.training_display.listening_ports", side_effect=[{14567: {456}}, {14567: {123}}]):
            for _ in range(4):
                self.assertFalse(browser._debug_ready())
            self.assertTrue(browser._debug_ready())
            self.assertEqual(browser.endpoint, "ws://127.0.0.1:14567/devtools/browser/a5e6")

    def test_mobile_credentials_wait_for_the_selected_phone(self):
        from tools.training_launcher import StationWindow

        with patch("tools.training_launcher.tk.Toplevel") as dialog:
            for connected, pending in [(False, False), (False, True), (True, True)]:
                StationWindow.reveal(SimpleNamespace(phone_ready=connected, pending=pending))
            dialog.assert_not_called()

    def test_isolated_names_ports_and_gallery_trigger(self):
        from tools.training_station import TrainingStation, pending_gallery

        for name in ("", "A/B", "..", "aux", "Bundle", "C:" + os.sep + "temp"):
            with self.assertRaises(UpdateError):
                TrainingStation(name)
        with self.assertRaisesRegex(UpdateError, "debug_not_allowed"):
            TrainingStation("Owner", debug=True)
        with self.assertRaisesRegex(UpdateError, "invalid_port"):
            TrainingStation("Tests", port=18222)
        rows = [
            {"event_id": 1, "selected": 1, "applied": 1, "version": 1},
            {"event_id": 2, "selected": 2, "applied": 2, "version": 3},
            {"event_id": 3, "selected": 2, "applied": 0, "version": 2},
        ]
        self.assertFalse(pending_gallery({"posts": rows}))
        rows[2]["applied"] = 1
        self.assertEqual(pending_gallery({"posts": rows}), [(3, 2)])

    def test_v2_resolves_only_the_prepared_owner_and_never_uses_it_for_checks(self):
        from tools import training_station as station

        with tempfile.TemporaryDirectory() as path:
            root = Path(path).resolve()
            original = root / "station/ScreenAxisTraining/Stations/Owner"
            new = root / "station-v2/ScreenAxisTraining/Stations"
            with patch.object(station, "BASE", new), patch.object(station, "FROZEN", True):
                self.assertEqual(station.directory_for("Owner"), new / "Owner")
                original.mkdir(parents=True)
                with self.assertRaisesRegex(UpdateError, "incomplete_station"):
                    station.directory_for("Owner")
                (original / "prepared.dpapi").touch()
                self.assertEqual(station.directory_for("Owner"), original)
                self.assertEqual(station.directory_for("Fresh"), new / "Fresh")
                with self.assertRaisesRegex(UpdateError, "debug_not_allowed"):
                    station.TrainingStation("Owner", debug=True)

    def test_only_known_training_apk_can_be_replaced_and_must_match_after_install(self):
        from tools import training_phone as phone

        old = "cfa6568a195d22b0a9c0c8af5c92c1f3488a78920210f2557ba92c52cf9dcb79"
        candidate = "a" * 64
        sample = Mock()
        sample._shell.return_value = "package:" + phone.PACKAGE
        sample._adb.return_value = "Success"
        with patch.object(phone, "checked_apk", return_value=("example.apk", candidate)):
            sample._installed_digest.side_effect = [candidate, "b" * 64, old, candidate, old, "b" * 64]
            phone.TrainingPhone._install(sample)
            with self.assertRaises(RuntimeError):
                phone.TrainingPhone._install(sample)
            sample._adb.assert_not_called()
            phone.TrainingPhone._install(sample)
            sample._adb.assert_called_once_with("install", "--no-incremental", "-r", "--user", "0",
                                                 "--pkg", "org.screenaxis.client.training", "example.apk", timeout=80)
            with self.assertRaises(RuntimeError):
                phone.TrainingPhone._install(sample)

    def test_two_sites_real_receipts_and_restart(self):
        from kiosk.launcher.settings import available_browsers
        from kiosk.updates.platform import Busy
        from tools import training_station as station
        from tools.build_display_lab import prepare
        from tools.prepare_observation import editor, inspect_installation, publish
        from tools.training_display import wait_for

        if not available_browsers():
            self.skipTest("A local Chrome or Edge installation is required")
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.enterContext(patch.object(station, "BASE", root))
        assets = prepare(root, "1" * 40)
        with station.TrainingStation("Demo", assets, port=0, automatic=True, debug=True) as desk:
            baseline = inspect_installation(desk.main.installation)
            self.assertEqual((baseline["accounts"], baseline["posts"]), (2, []))
            self.assertNotEqual(desk.practice.server.server_id, desk.main.server.server_id)
            self.assertEqual(desk.main.app.config["TRAINING_SITE"][:2], (desk.practice.app, desk.targets))
            self.assertFalse(desk.status()["screens"]["Галерея"]["online"])
            with self.assertRaises(Busy):
                with station.TrainingStation("Demo", assets, port=0):
                    self.fail("overlapping launch")
            targets = desk.targets.copy()
            access = station.lab_accounts(desk.directory, False, desk.keys)
            with editor(desk.practice.manager, access["practice"]) as request:
                post = publish(request, "Тест связи", desk.directory / "computer.webp", targets)
            wait_for(lambda: (post, 1) in station.pending_gallery(desk.status()), 30, "first receipt")
            self.assertNotIn("gallery", desk.displays)
            wait_for(lambda: any(entry["event_id"] == post and entry["version"] == 1 and entry["applied"] == 2
                                 for entry in desk.status()["posts"]), 60, "second receipt")
            self.assertEqual(desk.status()["screens"]["Архив"]["post"], 1)
            self.assertEqual(inspect_installation(desk.main.installation), baseline)
            self.assertEqual(desk.practice.app.test_client().get("/api/display?screen=tv").json["events"], [])
        with station.TrainingStation("Demo", assets, port=0, debug=True) as resumed:
            self.assertEqual(resumed.targets, targets)
            self.assertEqual(len(resumed.status()["posts"]), 2)
            self.assertEqual(resumed.account, desk.account)
            self.assertNotIn("gallery", resumed.displays)
        with self.assertRaisesRegex(UpdateError, "different_lab"):
            station.lab_accounts(desk.directory, False, {})
