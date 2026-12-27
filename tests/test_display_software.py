import os
import threading
import unittest
from unittest.mock import patch

from kiosk.device_transport import TransportError
from kiosk.updates.bundle import inspect_update
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.runtime_package import BLOCK, RELEASE
from kiosk.windows_client.session import DisplaySession
from kiosk.windows_client.site import LAB_VERSION
from kiosk.windows_client.software import SoftwareUpdates
from tests import test_device_transport
from tests.test_display_runtime import VERSION, package, setup_runtime
from tools import build_bundle


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class SoftwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.live = live = test_device_transport.TransportTests()
        self.addCleanup(live.doCleanups)
        live.setUp()
        live.lab.site.commit({**live.lab.site.active(), "version": LAB_VERSION})
        self.device = live.pair()["device_id"]
        self.client = live.client
        self.service = live.server.software
        self.database = live.lab.db
        issuer = live.lab.fixture
        self.home = live.root / "remote"
        self.runtime = setup_runtime(self.home, issuer)
        self.software = SoftwareUpdates(self.home, (self.home / RELEASE).parent)
        self.display = DisplaySession(live.client, live.root / "cache", issuer.keys)
        self.addCleanup(self.display.stop)
        spec, manifest, signature = package(live.root / "runtime.zip", issuer, executable=os.urandom(2 * BLOCK + 100))
        path = live.root / "windows.kiosk-update"
        build_bundle.pack(spec, manifest, signature, issuer.keys, path)
        review = inspect_update(live.lab.site, path)
        self.operation = self.service.begin(self.database, path, review, **live.owner)
        self.display.synchronize()
        self.assertTrue(self.client.software_available)

    def status(self):
        return self.service.status(self.database)["devices"][self.device]

    def restart(self):
        self.live.server.stop()
        self.live.server.start(self.live.host, self.live.port)

    def test_network_interruption_restart_resume_pause_consent_and_launched_receipt_retry(self):
        actual = self.client.software_chunk

        def disconnected(operation, offset, length):
            if offset:
                raise TransportError("offline")
            return actual(operation, offset, length)

        with patch.object(self.client, "software_chunk", disconnected):
            self.software._run(self.display)
        self.assertEqual(self.software.phase, "software_offline")
        partial = self.runtime.home / (self.operation + ".partial")
        self.assertEqual(partial.stat().st_size, BLOCK)
        self.assertEqual(self.status()["state"], "downloading")
        self.restart()
        with patch.object(self.client, "software_chunk", wraps=actual) as chunks:
            self.software.sync(self.display)
        self.assertEqual(chunks.call_args_list[0].args[1], BLOCK)
        self.assertFalse(partial.exists())
        self.assertEqual(self.status()["state"], "approval")
        pending = self.runtime.state()["pending"]
        self.service.control(self.database, self.operation, "pause", **self.live.owner)
        with self.assertRaisesRegex(UpdateError, "software_paused"):
            self.software.approve(self.display, pending)
        self.assertEqual(self.software.phase, "software_paused")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.service.control(self.database, self.operation, "resume", **self.live.owner)
        self.software.approve(self.display, pending)
        launch = self.runtime.launch()
        self.assertEqual(launch.version, VERSION)
        self.runtime.acknowledge(launch, self.device)
        updated = SoftwareUpdates(self.home, (launch.path.parent / RELEASE).parent)
        self.client.software_available = False
        self.live.server.stop()
        updated._run(self.display)
        self.assertEqual(self.runtime.state()["report"]["body"]["state"], "launched")
        self.live.server.start(self.live.host, self.live.port)
        updated.sync(self.display)
        self.assertEqual(self.status()["state"], "launched")
        self.assertIsNone(self.runtime.state()["report"])
        self.assertTrue(self.service.status(self.database)["closed"])

    def test_final_offer_check_reports_disconnect_and_can_resume_without_downloading(self):
        self.software.sync(self.display)
        pending = self.runtime.state()["pending"]
        for error, expected in ((TransportError("offline"), "software_offline"),
                                (TransportError("paused", 409), "software_paused"),
                                (TransportError("unknown_operation", 404), "software_paused"),
                                (TransportError("rate_limited", 429, 5), "rate_limited"),
                                (TransportError("service_unavailable", 503), "software_unavailable"),
                                (TransportError("server_untrusted"), "server_untrusted"),
                                (TransportError("wrong_server"), "wrong_server")):
            with self.subTest(reason=expected):
                self.software.phase = "software_verifying"
                with patch.object(self.client, "software", side_effect=error), self.assertRaises(TransportError):
                    self.software.approve(self.display, pending)
                self.assertEqual(self.software.phase, expected)
                self.assertEqual(self.runtime.state()["pending"], pending)
                self.assertTrue(self.display.snapshot.applied)
        with patch.object(self.client, "software_chunk") as download:
            self.software.sync(self.display)
            self.assertEqual(self.software.phase, "software_approval")
            self.software.approve(self.display, pending)
            download.assert_not_called()
        self.assertEqual(self.runtime.launch().version, VERSION)

    def test_long_target_path_retains_the_current_screen_and_reports_a_path_error(self):
        with patch.object(self.software.runtime, "stage", side_effect=UpdateError("software_path")):
            self.software.sync(self.display)
        self.assertEqual(self.software.phase, "software_path")
        self.assertEqual(self.status()["reason"], "software_path")
        self.assertIsNone(self.runtime.state()["pending"])
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertTrue(self.display.snapshot.applied)

    def test_bad_chunk_pauses_rollout_and_retry_after_failed_launch(self):
        with patch.object(self.client, "software_chunk", lambda operation, offset, length: bytes(length)):
            self.software.sync(self.display)
        self.assertEqual(self.status()["reason"], "software_damaged")
        self.assertTrue(self.service.status(self.database)["paused"])
        self.assertIsNone(self.runtime.state()["pending"])
        self.service.control(self.database, self.operation, "resume", **self.live.owner)
        self.software.sync(self.display)
        item = self.runtime.state()["pending"]
        self.software.approve(self.display, item)
        self.runtime.failed_launch(self.runtime.launch())
        self.software.sync(self.display)
        self.assertTrue(self.service.status(self.database)["paused"])
        self.assertEqual(self.status()["reason"], "software_rollback")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertTrue(self.display.snapshot.applied)

    def test_changed_files_before_approval_stop_rollout_and_preserve_playback(self):
        self.software.sync(self.display)
        pending = self.runtime.state()["pending"]
        (self.runtime.home / pending["slot"] / "program/ScreenAxis.exe").write_bytes(b"damaged")
        with self.assertRaisesRegex(UpdateError, "damaged_runtime"):
            self.software.approve(self.display, pending)
        self.software.thread.join(10)
        self.assertTrue(self.service.status(self.database)["paused"])
        self.assertEqual(self.status()["reason"], "software_damaged")
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertTrue(self.display.snapshot.applied)

    def test_download_pause_allows_heartbeat_then_resumes_same_file(self):
        first, release = threading.Event(), threading.Event()
        transfer = self.client.software_chunk

        def delayed(operation, offset, length):
            part = transfer(operation, offset, length)
            first.set()
            release.wait(10)
            return part

        with patch.object(self.client, "software_chunk", delayed):
            self.software.check(self.display)
            try:
                self.assertTrue(first.wait(10))
                self.display.synchronize()
                self.assertTrue(self.display.snapshot.applied)
                self.assertTrue(self.software.thread.is_alive())
                self.software.paused.set()
            finally:
                release.set()
                self.software.thread.join(10)
        self.assertEqual(self.software.received, BLOCK)
        self.assertFalse(self.service.status(self.database)["paused"])
        self.software.paused.clear()
        self.software.sync(self.display)
        self.assertEqual(self.status()["state"], "approval")

    def test_owner_close_clears_only_the_unapproved_download_at_next_heartbeat(self):
        self.software.sync(self.display)
        candidate = self.runtime.home / self.runtime.state()["pending"]["slot"]
        self.assertTrue(candidate.is_dir())
        self.assertEqual(self.software.phase, "software_approval")
        incomplete = self.runtime.home / (self.operation + ".partial")
        unrelated = self.runtime.home / "other.partial"
        for path in (incomplete, unrelated):
            path.write_bytes(b"partial")
        self.service.control(self.database, self.operation, "close", **self.live.owner)
        self.display.synchronize()
        self.assertFalse(self.client.software_available)
        self.software.sync(self.display)
        self.assertIsNone(self.runtime.state()["pending"])
        self.assertIsNone(self.software.phase)
        self.assertFalse(candidate.exists())
        self.assertFalse(incomplete.exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(self.runtime.launch(), self.runtime.original)
        self.assertTrue(self.display.snapshot.applied)

    def test_worker_stops_revoked_playback_before_the_next_display_heartbeat(self):
        self.display.software = self.software
        self.live.server.revoke(self.device, **self.live.owner)
        self.software.check(self.display)
        self.software.thread.join(10)
        self.assertTrue(self.display.stopped.is_set())
        self.assertIsNone(self.display.snapshot)
        self.assertIsNone(self.display.cache.current())
        self.assertTrue(self.client.revoked)

    def test_revocation_at_approval_also_blocks_cache(self):
        self.software.sync(self.display)
        pending = self.runtime.state()["pending"]
        self.live.server.revoke(self.device, **self.live.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            self.software.approve(self.display, pending)
        self.assertTrue(self.display.stopped.is_set())
        self.assertIsNone(self.display.cache.current())
        self.assertEqual(self.runtime.launch(), self.runtime.original)
