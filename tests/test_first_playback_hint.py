import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from flask import g

from kiosk.device_transport.management_host import ManagementHost
from kiosk.features.admin.devices import first_playback_device
from kiosk.windows_client.desktop_core import DesktopCore
from kiosk.windows_client.view_process import Views
from tests import test_recipients


class FirstPlaybackHintTests(unittest.TestCase):
    def setUp(self):
        site = self.site = test_recipients.RecipientTests()
        self.addCleanup(site.doCleanups)
        site.setUp()
        self.client = site.client
        self.assertEqual(site.publish(site.draft(selected=[site.tv, site.kiosk])).status_code, 200)
        self.editor = "/admin/posts/1/edit"
        self.report = "/admin/screens?event=1"
        self.read = self.report + "&delivery=1"
        profile = {"mode": "management", "language": "en", "device_id": site.device}
        host = ManagementHost(SimpleNamespace(profile=profile))
        host._session = self.client.environ_base["screen_axis.management_session"]
        display = SimpleNamespace(profile={"device_id": site.tv}, stopped=Mock(), snapshot=None)
        display.stopped.is_set.return_value = False
        self.core = core = DesktopCore.__new__(DesktopCore)
        core.desktop = SimpleNamespace(site=SimpleNamespace(app=site.app), display=display,
                                       management=host, options=None, unlocked=None, exit_locked=lambda: False)
        core.role, core.language = "combined", "en"
        core.trial = core.playback_paused = core.closing = False
        core.views = Views(SimpleNamespace(notify=Mock()))
        core.views["editor"].live = Mock(return_value=True)
        core.views["playback"].live = Mock(return_value=False)
        core.dashboard = Mock()
        core.task = lambda start, done: done(None)
        core.resume()

    def check_hint(self, expected, client=None):
        client = client or self.client
        for path in (self.editor, self.report):
            page = client.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertEqual(page.text.count("data-first-playback"), int(expected), path)
        response = client.get(self.read)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json.get("first_playback", False), expected)

    def test_waiting_for_sync_and_ready_to_start_both_explain_the_next_action(self):
        self.check_hint(True)
        self.core.desktop.display.snapshot = SimpleNamespace(has_posts=True)
        self.check_hint(True)
        self.check_hint(False, self.site.owner)
        self.core.views["playback"].live.return_value = True
        self.check_hint(False)
        self.core.views["playback"].live.return_value = False
        self.core.playback_paused = True
        self.check_hint(False)
        self.core.playback_paused = False
        self.core.waiting_for_post = False
        self.check_hint(False)

    def test_hint_tracks_only_the_pending_authorized_recipient(self):
        self.core.desktop.display.profile["device_id"] = self.site.separate
        self.check_hint(False)
        self.core.desktop.display.profile["device_id"] = self.site.tv
        with self.site.db:
            self.site.db.execute("INSERT INTO delivery_receipts VALUES (1,1,?,1)", (self.site.tv,))
        self.check_hint(False)
        self.core.desktop.display.profile["device_id"] = self.site.kiosk
        self.check_hint(True)
        with self.site.db:
            self.site.db.execute("DELETE FROM device_grants WHERE device_id=?", (self.site.kiosk,))
        self.check_hint(False)

    def test_inactive_or_other_management_windows_do_not_receive_the_hint(self):
        self.core.views["editor"].live.return_value = False
        self.check_hint(False)
        self.core.views["editor"].live.return_value = True
        self.core.desktop.management.stop()
        self.check_hint(False)
        self.core.desktop.management = None
        self.check_hint(False)
        self.assertEqual(self.site.app.test_client().get(self.read).status_code, 404)

    def test_only_real_scoped_management_can_consult_the_optional_launcher(self):
        app = self.site.app
        app.extensions.pop("first_playback_device")
        self.check_hint(False)
        callback = app.extensions["first_playback_device"] = Mock(return_value=self.site.tv)
        with app.test_request_context():
            g.scoped = False
            self.assertIsNone(first_playback_device())
            g.scoped = True
            g.training = {"chapter": "delivery"}
            self.assertIsNone(first_playback_device())
        callback.assert_not_called()
