import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from kiosk.updates.storage import UpdateError, load
from kiosk.windows_client.site import ScreenSite, open_device
from tools.browser_checks.__main__ import Run
from tools.build_display_lab import prepare
from tools.prepare_observation import SCREENS, backup, credentials, folder, inspect_installation, issue, render, seed, show


@unittest.skipUnless(os.name == "nt", "Windows observation needs DPAPI")
class ObservationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()

    def test_slow_chrome_rechecks_ownership_and_endpoint(self):
        job = Mock()
        job.pids.return_value = {45}
        listeners = Mock(return_value={9001: {45}})
        args = SimpleNamespace(chrome=sys.executable, node=sys.executable, runs_dir=self.directory,
                               scenario="delivery", case_arg=[])
        browser = Run(args, job, listeners)
        marker = "/devtools/browser/abcd-1234"
        (browser.profile / "DevToolsActivePort").write_text(f"9001\n{marker}", encoding="ascii")
        expected = f"ws://127.0.0.1:9001{marker}"
        replies = [TimeoutError(), {"webSocketDebuggerUrl": expected}, {"webSocketDebuggerUrl": "other"}]
        with patch("tools.browser_checks.__main__.local_json", side_effect=replies) as query:
            self.assertEqual(browser.wait("Chrome", browser.chrome_ready, 3), (9001, expected))
            self.assertEqual(listeners.call_count, 2)
            with self.assertRaisesRegex(RuntimeError, "identity"):
                browser.chrome_ready()
            listeners.return_value = {9001: {46}}
            with self.assertRaisesRegex(RuntimeError, "different process"):
                browser.chrome_ready()
            self.assertEqual(query.call_count, 3)

    def test_observer_closes_browser_job_before_discarding_profile_on_timeout(self):
        with patch("tools.prepare_observation.Desktop"), patch("kiosk.windows_client.session.DisplaySession") as sessions, \
                patch("tools.browser_checks.__main__.Run") as browsers:
            session = sessions.return_value
            session.snapshot.display = {"events": [{"id": 1}]}
            browser = browsers.return_value
            browser.wait.side_effect = TimeoutError("slow_chrome")
            browser.cleanup.side_effect = lambda: self.assertTrue(browsers.call_args.args[0].runs_dir.is_dir())
            with self.assertRaisesRegex(TimeoutError, "slow_chrome"):
                render(self.directory, "control", 1)
            browser.cleanup.assert_called_once_with()
            session.stop.assert_called_once_with()
            self.assertFalse(browsers.call_args.args[0].runs_dir.exists())

    def test_credentials_and_fresh_directory_names(self):
        with patch("builtins.print") as output:
            accounts = issue(self.directory)
            self.assertTrue(credentials(self.directory) == accounts)
            output.assert_not_called()
        encrypted = (self.directory / "access.dpapi").read_bytes()
        for account in accounts.values():
            self.assertTrue(account["password"].encode() not in encrypted)
        with self.assertRaises(FileExistsError):
            issue(self.directory)
        with self.assertRaisesRegex(UpdateError, "invalid_run_name"):
            folder(self.directory, "../outside")

    def test_only_requested_account_is_shown_locally(self):
        accounts = issue(self.directory)
        with patch("tools.prepare_observation.tk.Tk") as window, patch("tools.prepare_observation.ttk") as panel, \
                patch("builtins.print") as output:
            show(self.directory, "staff")
        window.return_value.after.assert_called_once_with(45000, window.return_value.destroy)
        output.assert_not_called()
        labels = {item.kwargs["text"] for item in panel.Label.call_args_list}
        self.assertTrue(set(accounts["staff"].values()) <= labels)
        for role in ("owner", "backup"):
            self.assertTrue(set(accounts[role].values()).isdisjoint(labels))

    def test_restricted_seed_and_recovery(self):
        self.seed_and_restore(False)

    def test_group_feed_seed_and_recovery(self):
        self.seed_and_restore(True)

    def seed_and_restore(self, grouped):
        directory = self.directory
        resources = prepare(directory, "b" * 40)
        photos = {}
        for task, color in (("computer", "teal"), ("phone", "purple")):
            photos[task] = directory / (task + ".webp")
            Image.new("RGB", (480, 270), color).save(photos[task])
        access = issue(directory)
        site = ScreenSite(directory / "site", resources)
        try:
            site.setup("Local", **access["owner"], language="ru", host="127.0.0.1", port=0)
            if not grouped:
                from kiosk.database import get_database

                with site.app.app_context(), get_database() as db:
                    db.execute("DELETE FROM settings WHERE key GLOB 'axis.*'")
                    db.execute("DELETE FROM device_groups")
            clients = {}
            for key, name in SCREENS.items():
                client = open_device(directory / key)
                request = client.begin(*site.address)
                site.server.approve(request.request_id, request.code, name=name, verification=request.verification,
                                    mode="tv", language="ru", volume=35, **access["owner"])
                client.confirm(request.verification)
                clients[key] = client
            seed(site, clients, access, photos)
            status = inspect_installation(site.installation)
            self.assertEqual((status["accounts"], status["grants"]), (2, 0 if grouped else 2))
            self.assertEqual(sorted(row["selected"] for row in status["posts"]), [1, 2])
            self.assertFalse(any(row["applied"] for row in status["posts"]))
            self.assertEqual(set(status["screens"]), set(SCREENS.values()))
            self.assertTrue(all(row["contact"] is None for row in status["screens"].values()))
        finally:
            site.stop()
        with patch("tools.prepare_observation.resources", return_value=resources):
            backup(directory, site, access)
        self.assertTrue((directory / "backup" / load(directory / "recovery.json")["name"]).is_file())
