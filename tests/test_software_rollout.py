import os
import unittest
from unittest.mock import patch

from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.protocol import binary
from kiosk.device_transport.rollout import SoftwareRollout, participants, reserve_group
from kiosk.features.api.pages import BUNDLED_WEB_VERSION
from kiosk.updates.bundle import inspect_update
from kiosk.updates.page_install import page_state, rollback_pages, selection_id
from kiosk.updates.signature import verify
from kiosk.updates.storage import UpdateError, canonical, decode
from tests import test_device_transport
from tools import build_bundle


OLD = "1.0.0-light.15"
NEXT = "1.0.0-light.23"


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class RolloutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_transport.TransportTests.setUpClass()
        cls.addClassCleanup(test_device_transport.TransportTests.doClassCleanups)

    def setUp(self):
        self.live = live = test_device_transport.TransportTests()
        self.addCleanup(live.doCleanups)
        live.setUp()
        self.db = live.lab.db
        self.service = live.server.software
        self.client = live.client
        self.profile = live.pair()
        self.issuer = live.lab.fixture
        self.path = live.root / "clients.kiosk-update"

    def enroll(self, name, platform="windows"):
        live = self.live
        client = DeviceClient(live.root / name, create=True)
        post = client._post
        with patch.object(client, "_post", lambda action, data: post(action, {**data, "platform": platform})):
            request = client.begin(live.host, live.port)
        live.approve(request)
        client.confirm(request.verification)
        return client

    def bundle(self, platforms=("windows", "android"), pages=None):
        spec = {"pages": {"path": pages, "version": NEXT, "requires": {"server": OLD}}} if pages else {}
        for platform in platforms:
            path = self.live.root / (platform + ".bin")
            path.write_bytes(platform.encode() * 200)
            spec[platform] = {"path": path, "version": NEXT, "requires": {"server": OLD, "pages": NEXT if pages else OLD}}
        manifest = build_bundle.prepare(spec, self.issuer.key)
        signature = self.issuer.sign(canonical(manifest))
        build_bundle.pack(spec, manifest, signature, self.issuer.keys, self.path)
        return inspect_update(self.live.lab.site, self.path)

    def begin(self, review):
        self.operation = self.service.begin(self.db, self.path, review, **self.live.owner)

    def report(self, client, state, *, version=OLD, reason=""):
        body = {"id": self.operation, "state": state, "received": 1400, "reason": reason}
        return client.software(version, OLD, report=body)

    def test_platform_pilots_progress_restart_pause_and_approved_launch(self):
        phone = self.enroll("phone", "android")
        second = self.enroll("second")
        self.client.heartbeat()
        self.assertFalse(self.client.software_available)
        self.begin(self.bundle())
        self.client.heartbeat()
        self.assertTrue(self.client.software_available)
        self.assertEqual(self.client.software(OLD, "1.0.0-light.14"), {})
        for client, platform in ((self.client, "windows"), (phone, "android")):
            offer = client.software(OLD, OLD)
            self.assertEqual(offer["part"], platform)
            raw = binary(offer["manifest"])
            verify(self.issuer.keys[decode(raw)["key"]], raw, binary(offer["signature"]))
            self.assertEqual(client.software_chunk(self.operation, 0, 7), platform.encode())
        self.assertEqual(second.software(OLD, OLD), {})
        with self.assertRaisesRegex(TransportError, "not_offered"):
            second.software_chunk(self.operation, 0, 7)
        self.report(self.client, "error", reason="storage_failed")
        self.assertTrue(self.service.status(self.db)["paused"])
        with self.assertRaisesRegex(TransportError, "not_offered"):
            phone.software_chunk(self.operation, 0, 7)
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            self.service.control(self.db, self.operation, "resume", username="admin", password="no")
        self.service.control(self.db, self.operation, "resume", **self.live.owner)
        self.live.server.stop()
        self.live.server.start(self.live.host, self.live.port)
        self.assertEqual(self.client.software(OLD, OLD)["id"], self.operation)
        self.assertEqual(self.client.software_chunk(self.operation, 1393, 7), b"windows")
        with self.assertRaisesRegex(TransportError, "invalid_range"):
            self.client.software_chunk(self.operation, 1394, 7)
        self.report(self.client, "approval")
        self.assertEqual(second.software(OLD, OLD), {})
        with self.assertRaisesRegex(TransportError, "wrong_version"):
            self.report(self.client, "launched")
        self.report(self.client, "launched", version=NEXT)
        self.assertEqual(second.software(OLD, OLD)["part"], "windows")
        self.report(phone, "launched", version=NEXT)
        self.report(second, "launched", version=NEXT)
        self.assertTrue(self.service.status(self.db)["closed"])
        self.assertFalse((self.service.root / self.operation).exists())
        self.assertEqual(self.report(second, "launched", version=NEXT), {"accepted": True})
        self.client.heartbeat()
        self.assertFalse(self.client.software_available)

    def test_refuse_other_platform_replaced_package_and_revoked_device(self):
        phone = self.enroll("phone", "android")
        review = self.bundle(("windows",))
        self.begin(review)
        self.assertEqual(phone.software(OLD, OLD), {})
        self.assertEqual(self.client.software(OLD, OLD)["part"], "windows")
        self.live.server.revoke(self.profile["device_id"], **self.live.owner)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            self.client.software_chunk(self.operation, 0, 1)
        self.service.control(self.db, self.operation, "close", **self.live.owner)
        self.path = self.live.root / "replacement.kiosk-update"
        self.bundle(("android",))
        with self.assertRaisesRegex(UpdateError, "package_changed"):
            self.begin(review)

    def test_signed_pages_first_and_per_platform_delivery_across_service_recreation(self):
        phone = self.enroll("phone", "android")
        review = self.bundle(pages=self.live.lab.bundle(NEXT))
        self.begin(review)
        self.assertEqual(self.client.heartbeat()["web_version"], NEXT)
        self.assertEqual(self.client.software(OLD, OLD), {})
        self.assertEqual(phone.software(OLD, OLD), {})
        prior = self.service
        self.service = self.live.server.software = SoftwareRollout(prior.installation, prior.sync)
        for client, platform in ((self.client, "windows"), (phone, "android")):
            offer = client.software(OLD, NEXT)
            self.assertEqual(offer["part"], platform)
            self.assertEqual(client.software_chunk(self.operation, 0, 7), platform.encode())
        self.service.control(self.db, self.operation, "close", **self.live.owner)
        self.assertEqual(self.client.software(OLD, NEXT), {})
        self.assertEqual(self.client.heartbeat()["web_version"], NEXT)

    def test_changed_recipients_and_failed_activation_never_offer(self):
        review = self.bundle(pages=self.live.lab.bundle(NEXT))
        expected = participants(self.db, review.order)
        self.enroll("another")
        with self.assertRaisesRegex(UpdateError, "recipients_changed"):
            self.service.begin(self.db, self.path, review, expected=expected, **self.live.owner)
        with patch("kiosk.device_transport.rollout.activate_pages", side_effect=OSError()):
            with self.assertRaises(OSError):
                self.begin(review)
        self.assertIsNone(page_state(self.live.lab.site)["current"])
        self.assertFalse(self.service.available)
        self.assertEqual(self.client.software(OLD, NEXT), {})

    def test_launched_client_protects_minimum_pages_across_another_delivery(self):
        self.begin(self.bundle(("windows",), pages=self.live.lab.bundle(NEXT)))
        self.client.heartbeat()
        self.assertEqual(self.client.software(OLD, NEXT)["part"], "windows")
        with self.assertRaisesRegex(TransportError, "wrong_version"):
            self.report(self.client, "launched", version=NEXT)
        body = {"id": self.operation, "state": "launched", "received": 1400, "reason": ""}
        self.assertTrue(self.client.software(OLD, NEXT, report={**body, "state": "approval"})["accepted"])
        self.service.control(self.db, self.operation, "close", **self.live.owner)
        site = self.live.lab.site
        active = selection_id(site.active(), page_state(site))
        with self.assertRaisesRegex(UpdateError, "pages_required_by_client"):
            rollback_pages(site, active, **self.live.owner)
        self.assertTrue(self.client.software(NEXT, NEXT, report=body)["accepted"])
        self.assertEqual(self.service.status(self.db)["devices"][self.profile["device_id"]]["state"], "launched")
        active = selection_id(site.active(), page_state(site))
        self.path = self.live.root / "other.kiosk-update"
        self.enroll("phone", "android")
        self.begin(self.bundle(("android",)))
        self.service.control(self.db, self.operation, "close", **self.live.owner)
        with self.assertRaisesRegex(UpdateError, "pages_required_by_client"):
            rollback_pages(site, active, **self.live.owner)
        self.live.server.revoke(self.profile["device_id"], **self.live.owner)
        self.assertEqual(rollback_pages(site, active, **self.live.owner), BUNDLED_WEB_VERSION)

    def test_staged_file_failure_pauses_and_excludes_combined(self):
        self.service.local_device = self.profile["device_id"]
        review = self.bundle(("windows",))
        with self.assertRaisesRegex(UpdateError, "no_eligible_devices"):
            self.begin(review)
        display = self.enroll("external")
        self.begin(review)
        self.assertEqual(self.client.software(OLD, OLD), {})
        self.assertEqual(display.software(OLD, OLD)["part"], "windows")
        (self.service.root / self.operation / "windows").write_bytes(b"short")
        with self.assertRaisesRegex(TransportError, "sync_unavailable"):
            display.software_chunk(self.operation, 0, 7)
        status = self.service.status(self.db)
        self.assertTrue(status["paused"])
        item, = status["devices"].values()
        self.assertEqual((item["state"], item["reason"]), ("error", "rollout_file_error"))

    def test_pilot_then_three_until_all_confirm(self):
        rows = [dict(part="windows", state="pending", group=None) for _ in range(5)]
        self.assertTrue(reserve_group(rows, rows[0]))
        self.assertFalse(reserve_group(rows, rows[1]))
        rows[0]["state"] = "launched"
        for row in rows[1:4]:
            self.assertTrue(reserve_group(rows, row))
            self.assertEqual(row["group"], 1)
        self.assertFalse(reserve_group(rows, rows[-1]))
        for row in rows[1:4]:
            row["state"] = "launched"
        self.assertTrue(reserve_group(rows, rows[-1]))
        self.assertEqual(rows[-1]["group"], 2)
