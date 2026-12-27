import json
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from unittest.mock import patch
from urllib.parse import urlsplit

from kiosk.database import increase_content_version
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.session import DisplaySession, retry_delay
from tests import test_device_transport


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class DisplaySessionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.site = test_device_transport.TransportTests()
        self.addCleanup(self.site.doCleanups)
        self.site.setUp()
        self.lab = self.site.lab
        self.profile = self.site.pair()

    def screen(self, folder="display"):
        client = DeviceClient(self.site.root / folder)
        session = DisplaySession(client, self.site.root / "screens", self.lab.fixture.keys)
        self.addCleanup(session.stop)
        session.restore()
        return session

    def apply_in_browser(self, screen, post):
        entry = urlsplit(screen.player.entry_url())
        connection = HTTPConnection(entry.hostname, entry.port, timeout=4)
        self.addCleanup(connection.close)
        connection.request("GET", entry.path)
        response = connection.getresponse()
        self.assertEqual(response.status, 303)
        response.read()
        cookie = response.getheader("Set-Cookie").split(";")[0]
        headers = {"Cookie": cookie, "Content-Type": "application/json", "Origin": "http://" + entry.netloc}
        snapshot = screen.snapshot
        report = {"revision": snapshot.display_revision, "generation": snapshot.generation,
                  "pages": snapshot.version["web_version"], "post": post}
        for changes, expected in (({"generation": 0}, 409), ({"post": 999}, 409), ({"pages": "old"}, 409), ({}, 204)):
            connection.request("POST", "/api/local-applied", body=json.dumps({**report, **changes}), headers=headers)
            response = connection.getresponse()
            self.assertEqual(response.status, expected)
            response.read()
        connection.close()
        self.assertEqual(screen.player.displayed(), (snapshot.generation, post))

    def test_two_bound_clients_cold_start_no_files_after_edit_and_one_then_two_receipts(self):
        self.site.client = DeviceClient(self.site.root / "other", create=True)
        other = self.site.pair()
        with self.lab.db as database:
            database.execute("INSERT INTO post_access SELECT 1,id,0,1 FROM users WHERE username='admin'")
            database.executemany("INSERT INTO post_recipients VALUES (1,1,?)",
                                 [(p["device_id"],) for p in (self.profile, other)])
        first, second = self.screen(), self.screen("other")
        self.assertIsNone(first.player)
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda screen: screen.synchronize(), (first, second)))
        self.assertEqual(first.snapshot.display, second.snapshot.display)
        self.assertGreater(first.received, 0)
        self.assertEqual(first.player.displayed(), (None, None))

        def count():
            return self.lab.db.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0]

        first.synchronize()
        self.assertEqual(count(), 0)
        second.stop()
        self.apply_in_browser(first, 1)
        first.synchronize()
        first.synchronize()
        self.assertEqual(count(), 1)
        self.site.server.stop()
        first.stop()
        first, second = self.screen(), self.screen("other")
        self.assertEqual(first.snapshot.display, second.snapshot.display)
        with self.assertRaisesRegex(TransportError, "offline"):
            second.synchronize()
        self.assertEqual(second.snapshot.media(self.lab.photo).read_bytes(), self.lab.path(self.lab.photo).read_bytes())
        self.site.server.start(port=self.site.port)
        self.apply_in_browser(second, 1)
        second.synchronize()
        second.synchronize()
        self.assertEqual(count(), 2)
        with self.lab.db as database:
            database.execute("UPDATE events SET title='New title' WHERE id=1")
            increase_content_version(database)
        for screen in (first, second):
            with patch.object(screen.client, "fetch", side_effect=AssertionError):
                screen.synchronize()
            self.assertEqual(screen.snapshot.display["events"][0]["title"], "New title")
            self.assertEqual(screen.total, 0)
            self.assertEqual(screen.player.displayed(), (None, None))

    def test_remove_before_transfer_and_persist_revocation(self):
        session = self.screen()
        session.synchronize()
        self.apply_in_browser(session, 1)
        with self.lab.db as database:
            database.execute("UPDATE events SET status='hidden' WHERE id=1")
            self.lab.path(self.lab.other).write_bytes(b"edited")
            increase_content_version(database)

        def interrupted(*args):
            self.assertEqual([event["id"] for event in session.snapshot.display["events"]], [2])
            self.assertFalse(session.snapshot.applied)
            self.assertEqual(session.player.displayed(), (None, None))
            raise TransportError("offline")

        with patch.object(session.client, "fetch", interrupted), self.assertRaises(TransportError):
            session.synchronize()
        session.synchronize()
        self.assertEqual(session.snapshot.media(self.lab.other).read_bytes(), b"edited")
        self.site.server.revoke(self.profile["device_id"], **self.site.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            session.synchronize()
        self.assertTrue(session.stopped.is_set())
        self.assertIsNone(session.cache.current())
        with self.assertRaisesRegex(UpdateError, "display_registration_required"):
            self.screen()

    def test_interrupted_download_preserves_the_player_until_new_preferences_can_be_applied(self):
        session = self.screen()
        session.synchronize()
        player = session.player
        previous_media = session.snapshot.media(self.lab.other).read_bytes()
        self.apply_in_browser(session, 1)
        notices = []
        session.notify = lambda kind, value: notices.append(kind)
        with self.lab.db as database:
            database.execute("UPDATE devices SET language='de', volume=20 WHERE id=?", (self.profile["device_id"],))
            self.lab.path(self.lab.other).write_bytes(b"edited")
            increase_content_version(database)
        with patch.object(session.client, "fetch", side_effect=TransportError("offline")), self.assertRaises(TransportError):
            session.synchronize()
        self.assertIs(session.player, player)
        self.assertEqual(session.snapshot.media(self.lab.other).read_bytes(), previous_media)
        self.assertFalse(session.snapshot.applied)
        self.assertEqual(player.displayed(), (None, None))
        self.assertNotIn("reopen", notices)
        session.synchronize()
        self.assertIsNot(session.player, player)
        self.assertEqual((session.player._language, session.player._volume), ("de", 20))
        self.assertEqual(session.snapshot.media(self.lab.other).read_bytes(), b"edited")
        self.assertEqual(session.player.displayed(), (None, None))
        self.assertEqual([kind for kind in notices if kind in ("reopen", "ready")], ["reopen", "ready"])
        self.apply_in_browser(session, 1)

    def test_preferences_only_restart_once_without_downloading_again(self):
        session = self.screen()
        session.synchronize()
        previous = session.player
        ready = []
        session.notify = lambda kind, value: ready.append(session.snapshot) if kind == "ready" else None
        with self.lab.db as database:
            database.execute("UPDATE devices SET volume=20 WHERE id=?", (self.profile["device_id"],))
        with patch.object(session.client, "fetch", side_effect=AssertionError):
            session.synchronize()
            session.synchronize()
        self.assertIsNot(session.player, previous)
        self.assertEqual(session.player._volume, 20)
        self.assertEqual(ready, [session.snapshot])

    def test_worker_creation_failure_still_allows_session_cleanup(self):
        session = self.screen()
        with patch("threading.Thread.start", side_effect=RuntimeError("worker unavailable")):
            with self.assertRaisesRegex(RuntimeError, "worker unavailable"):
                session.start()
        session.stop()
        self.assertTrue(session.stopped.is_set())

    def test_pending_preferences_cannot_restore_withdrawn_posts_or_a_previous_mode(self):
        session = self.screen()
        session.synchronize()
        player = session.player
        self.apply_in_browser(session, 1)
        with self.lab.db as database:
            database.execute("UPDATE devices SET volume=20 WHERE id=?", (self.profile["device_id"],))
            database.execute("UPDATE events SET status='hidden' WHERE id=1")
            self.lab.path(self.lab.other).write_bytes(b"edited")
            increase_content_version(database)
        with patch.object(session.client, "fetch", side_effect=TransportError("offline")):
            with self.assertRaises(TransportError):
                session.synchronize()
            self.assertIs(session.player, player)
            self.assertEqual([event["id"] for event in session.snapshot.display["events"]], [2])
            self.assertFalse(session.snapshot.applied)
            self.assertEqual(session.player.displayed(), (None, None))
            with self.lab.db as database:
                database.execute("UPDATE devices SET mode='kiosk' WHERE id=?", (self.profile["device_id"],))
            with self.assertRaises(TransportError):
                session.synchronize()
            self.assertIsNone(session.player)
            self.assertIsNone(session.snapshot)
        self.site.server.revoke(self.profile["device_id"], **self.site.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            session.synchronize()
        self.assertTrue(session.stopped.is_set())
        self.assertIsNone(session._cache("tv").current())
        self.assertIsNone(session._cache("kiosk").current())

    def test_retry_respects_server_delay_and_stays_bounded(self):
        self.assertEqual(retry_delay(2, 60), 60)
        self.assertLessEqual(90, retry_delay(30))
        self.assertLessEqual(retry_delay(30), 120)
