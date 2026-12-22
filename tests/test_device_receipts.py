import os
import unittest
from unittest.mock import patch

from kiosk.features.devices.receipts import delivery_totals, screen_statuses
from kiosk.features.devices.sync import DeviceSync, SyncError
from tests import test_device_sync


def report(applied, post=1, **values):
    return {"applied": applied, "post": post, "free": 1000000, "received": 15, "total": 15, "error": None, **values}


@unittest.skipUnless(os.name == "nt", "Windows CNG verifies signed display packages")
class DeviceReceiptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_device_sync.DeviceSyncTests.setUpClass()
        cls.addClassCleanup(test_device_sync.DeviceSyncTests.doClassCleanups)

    def setUp(self):
        self.lab = test_device_sync.DeviceSyncTests()
        self.addCleanup(self.lab.doCleanups)
        self.lab.setUp()
        self.tv, self.kiosk = self.lab.tv, self.lab.kiosk
        self.db = self.lab.db
        self.sync = self.lab.service
        with self.db:
            self.db.execute("INSERT INTO post_access VALUES (1,1,0,1)")
            self.db.executemany("INSERT INTO post_recipients VALUES (1,1,?)", [(self.tv,), (self.kiosk,)])
            self.db.execute("INSERT INTO devices VALUES (?, 'Third', 'windows', randomblob(32), 'tv', 'en', 60, 1, 0, 0, NULL)",
                            ("e" * 32,))

    def counts(self):
        current = delivery_totals(self.db)[1]
        return current["applied"], current["selected"]

    def test_disconnect_and_catch_up_after_restart_without_publication_or_duplicate(self):
        self.sync.heartbeat(self.tv)
        self.sync.heartbeat(self.tv, 1)
        self.assertEqual(self.counts(), (0, 2))
        with patch("kiosk.features.devices.receipts.time.time", return_value=1000):
            self.assertTrue(self.sync.heartbeat(self.tv, 1, report=report(1))["unchanged"])
        self.assertEqual(self.counts(), (1, 2))
        for now, expected in ((1119, True), (1120, False)):
            with patch("kiosk.features.devices.receipts.time.time", return_value=now):
                tv = next(row for row in screen_statuses(self.db, event=1) if row["id"] == self.tv)
                self.assertEqual((tv["online"], tv["applied_at"], tv["post"]), (expected, 1000, 1))
        cold = DeviceSync(self.lab.site, self.lab.baseline)
        cold.heartbeat(self.tv, 1, report=report(1))
        self.assertEqual(self.db.execute("SELECT applied_at FROM delivery_receipts").fetchone()[0], 1000)
        self.assertEqual(cold.heartbeat(self.kiosk)["display"]["content_version"], 1)
        cold.heartbeat(self.kiosk, 1, report=report(1))
        self.assertEqual(self.counts(), (2, 2))
        with self.db:
            self.db.execute("UPDATE devices SET revoked_at=1234 WHERE id=?", (self.tv,))
        self.assertEqual(self.counts(), (1, 1))
        with self.assertRaisesRegex(SyncError, "revoked_device"):
            cold.heartbeat(self.tv, 1, report=report(1))

    def test_only_completed_current_sets_count(self):
        self.sync.heartbeat(self.tv, 1, report=report(1))
        self.assertEqual(self.counts(), (0, 2))
        for data in (report(None), report(2), report(1, post=2), report(1, received=3), report(1, error="render_failed")):
            self.sync.heartbeat(self.tv, 1, report=data)
        third = "e" * 32
        self.sync.heartbeat(third)
        self.sync.heartbeat(third, 1, report=report(1, post=None))
        self.assertEqual(self.counts(), (0, 2))
        self.sync.heartbeat(self.tv, 1, report=report(1))
        with self.db:
            self.db.execute("UPDATE post_access SET version=2 WHERE event_id=1")
            self.db.execute("INSERT INTO post_recipients VALUES (1,2,?)", (self.tv,))
        self.assertEqual(self.sync.heartbeat(self.tv, 1, report=report(1))["generation"], 2)
        self.assertEqual(self.counts(), (0, 1))
        self.sync.heartbeat(self.tv, 2, report=report(2))
        self.assertEqual(self.counts(), (1, 1))
        with self.db:
            self.db.execute("UPDATE events SET status='hidden' WHERE id=1")
        self.assertEqual(self.sync.heartbeat(self.tv, 2, report=report(2))["display"]["events"], [])
        self.assertEqual(delivery_totals(self.db), {})

    def test_invalid_claims_and_legacy_reports_grant_nothing(self):
        for data in ({}, "x", report(True), report(1, post=False), report(1, total=3), report(1, free=-1),
                     report(1, error="private"), report(1, error=[]), report(1, device=self.tv)):
            with self.assertRaisesRegex(SyncError, "invalid_report"):
                self.sync.heartbeat(self.tv, 1, report=data)
        with self.assertRaisesRegex(SyncError, "device_denied"):
            self.sync.heartbeat(self.lab.owner, 1, report=report(1))
        with self.db:
            self.db.execute("DELETE FROM post_access")
        self.sync.heartbeat(self.tv)
        self.sync.heartbeat(self.tv, 1, report=report(1))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM delivery_receipts").fetchone()[0], 0)
