import json
import secrets
import socket
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kiosk.core.diagnostics import DiagnosticJournal, valid_record
from kiosk.device_transport.discovery import Candidate
from kiosk.updates.storage import UpdateError, load, write
from kiosk.windows_client.desktop_core import DesktopCore
from kiosk.windows_client.desktop_host import LauncherHost
from kiosk.windows_client.desktop_lessons import Lessons
from kiosk.windows_client.desktop_loop import Scheduler
from kiosk.windows_client.desktop_repair import relocate_known
from kiosk.windows_client.desktop_settings import proposed_port, read_settings, save_settings
from kiosk.windows_client.desktop_skin import appearance_css
from kiosk.windows_client.site import open_device
from kiosk.windows_client.view_process import View
from tools.build_display_lab import prepare


class Controls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_isolate_failed_callback(self):
        observations = []
        loop = Scheduler(lambda key, value: observations.append(key), lambda exc: observations.append("error"))
        loop.after(0, lambda: 1 / 0)
        loop.after(0, observations.append, "alive")
        loop.notify("display")
        loop.cycle()
        self.assertEqual(observations, ["display", "error", "alive"])

    def test_settings_only_recover_the_matching_last_record(self):
        path = self.root / "screen.json"
        value = dict(role="combined", language="de", name="Example", host="127.0.0.1", port=5443)
        save_settings(path, dict(value, password="excluded", device_id="excluded"))
        old = load(path)
        self.assertEqual(old, value)
        value.update(host="127.0.0.2")
        save_settings(path, value)
        path.write_text("{", encoding="ascii")
        self.assertEqual(read_settings(path), value)
        write(path, {"role": "server"})
        write(path.with_name("screen.valid.json"), old)
        with self.assertRaisesRegex(UpdateError, "recovery_required"):
            read_settings(path)
        self.assertEqual(load(path), {"role": "server"})

    def test_port_collision_and_relocation(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            busy = sock.getsockname()[1]
            self.assertNotEqual(proposed_port("127.0.0.1", busy), busy)
        client = Mock(profile=dict(host="127.0.0.1", port=5443, server_id="a", device_id="b"))
        item = Candidate("Name", "a", "127.0.0.2", 5443)
        self.assertFalse(relocate_known(client, [Candidate("Name", "foreign", item.host, item.port)]))
        self.assertFalse(relocate_known(client, [item, Candidate("Name", "a", item.host, 5444)]))
        client.relocate.assert_not_called()
        client.relocate.return_value = client.profile
        self.assertTrue(relocate_known(client, [item]))
        client.relocate.assert_called_once_with(item.host, item.port)

    def test_presentation_contract_is_not_arbitrary_css(self):
        self.assertEqual(appearance_css(b"--axis-desktop-button:#223344;"), "")
        text = b":root{--axis-desktop-contract:1;--axis-desktop-button:#123456;--axis-desktop-link:url(http://invalid);}"
        self.assertEqual(appearance_css(text), ":root{--theme-button:#123456;}")
        self.assertEqual(appearance_css(text.replace(b"contract:1", b"contract:2")), "")

    def test_lesson_cursor_only_uses_known_keys(self):
        journal = DiagnosticJournal(self.root, "launcher")
        self.addCleanup(journal.close)
        lessons = Lessons(self.root / "course.json", journal)
        step = dict(chapter="site", step="network", done=["network"], skipped=[], extra="ignored")
        lessons.record(dict(training=step, event="demo"))
        self.assertNotIn("extra", Lessons(lessons.path, journal).progress)
        self.assertTrue(valid_record(json.loads(journal.history[-1])))
        self.assertEqual(json.loads(journal.history[-1])["result"], "demonstrated")
        with self.assertRaises(UpdateError):
            lessons.record(dict(training=dict(step, step="not_a_step"), event="done"))

    def test_stale_process_cannot_reopen_after_stop_and_recovery_is_bounded(self):
        notify = Mock()
        item = View("playback", notify)
        item.wanted = True
        item.process = Mock()
        item.accept(item.process, {"event": "recovered"})
        self.assertTrue(item.loaded)
        with patch.object(item, "stop") as stop:
            for n in range(4):
                item.due = 0
                item.failed(n + 1)
            self.assertTrue(item.software)
            self.assertEqual(stop.call_count, 4)
            notify.assert_called_once_with("exhausted", "playback")
        item.wanted = False
        item.accept(item.process, {"event": "ended"})
        item.poll(10000)
        notify.assert_called_once()


class HostTests(unittest.TestCase):
    def test_closed_local_surface(self):
        def notify(key, request):
            request[2].set_result({"ok": True})

        host = LauncherHost(SimpleNamespace(notify=notify))
        self.addCleanup(host.stop)
        client = host.app.test_client()
        origin = host.origin
        url = host.entry_url()
        self.assertEqual(client.get("/state", base_url=origin).status_code, 403)
        self.assertEqual(client.get(url).status_code, 303)
        self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(client.get("/state", base_url=origin).status_code, 403)
        headers = {"X-Axis": host.csrf}
        self.assertEqual(client.get("/state", base_url=origin, headers=headers).status_code, 200)
        for key, value in (("Host", "other.invalid"), ("Origin", "http://other.invalid"),
                           ("Sec-Fetch-Site", "cross-site")):
            response = client.get("/state", base_url=origin, headers={**headers, key: value})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(client.post("/action", base_url=origin, headers=headers, json={}).status_code, 403)
        host.invalidate()
        self.assertEqual(client.get("/state", base_url=origin, headers=headers).status_code, 403)


class SetupFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.assets = prepare(cls.root, "7" * 40)

    def wait(self, core):
        deadline = time.monotonic() + 40
        while core.working and time.monotonic() < deadline:
            core.root.cycle()
            time.sleep(.025)
        self.assertFalse(core.working)

    def test_scan_closed_during_discovery_exits_after_the_worker(self):
        core = DesktopCore(self.assets, self.root / "scan", "Test")
        self.addCleanup(core.shutdown)
        core.working = True
        view = Mock(kind="launcher")
        view.accept.return_value = "close"
        core.view_event(view, None, {})
        self.assertTrue(core.hidden)
        core.dispatch("done", (None, []))
        self.wait(core)
        self.assertFalse(core.root.running)

    def test_signed_web_changes_desktop_theme_and_can_roll_back(self):
        from kiosk.updates.page_install import rollback_pages
        from kiosk.windows_client.desktop_skin import presentation_css
        from kiosk.windows_client.page_update import summary
        from kiosk.windows_client.site import ScreenSite

        site = ScreenSite(self.root / "skin", self.assets)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(27)
        site.setup("Local", *credentials, "en", "127.0.0.1", 0)
        desktop = SimpleNamespace(site=site)
        self.assertEqual(presentation_css(desktop), "")
        site.update_pages(self.root / "controls.kiosk-update", *credentials)
        self.assertIn("--theme-button:#00675a;", presentation_css(desktop))
        rollback_pages(site.installation, summary(site.installation)[2], *credentials)
        self.assertEqual(presentation_css(desktop), "")

    def test_approval_session_requires_identity_and_expires(self):
        root = self.root
        core = DesktopCore(self.assets, root / "site-test", "Test")
        self.addCleanup(core.shutdown)
        password = secrets.token_urlsafe(27)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        core.control(dict(action="configure", host="127.0.0.1", port=port, role="server",
                          language="en", name="Sample", username="admin", password=password))
        self.wait(core)
        self.assertTrue(core.snapshot()["server"])
        self.assertTrue(core.empty)
        site = core.desktop.site
        client = open_device(root / "station")
        ticket = client.begin(*site.address)
        settings = dict(mode="tv", language="en", name="Station", volume=75)
        owner = dict(username="admin", password=password)
        entries, grant = site.server.review_pending(**owner)
        self.assertEqual(len(entries), 1)
        with self.assertRaisesRegex(Exception, "verification_mismatch"):
            grant(ticket.request_id, ticket.code, "other", **settings)
        with patch("kiosk.features.devices.registration.time.monotonic", return_value=time.monotonic() + 121):
            with self.assertRaisesRegex(Exception, "permission_expired"):
                grant(ticket.request_id, ticket.code, ticket.verification, **settings)
        core.requests()
        core.user.value = "admin"
        core.password.value = password
        core.read_requests()
        self.wait(core)
        self.assertNotIn(password, json.dumps(core.form()))
        self.assertFalse(any(c.options["text"] == core.t("password") for c in core.controls))
        core.device.value = "Station"
        core.code.value = ticket.code
        with self.assertRaisesRegex(UpdateError, "verify"):
            core.approve()
        core.compare.value = True
        core.approve()
        self.wait(core)
        self.assertEqual(client.confirm(ticket.verification)["name"], "Station")
        self.assertFalse(core.form())
        with self.assertRaisesRegex(ValueError, "invalid_mode"):
            core.control(dict(action="execute"))
