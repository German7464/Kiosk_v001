import os
import secrets
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.database import get_database, increase_content_version
from kiosk.device_transport import DeviceClient, TransportError
from kiosk.device_transport.backup import create_backup
from kiosk.device_transport.recovery import restore_site, transfer_approval
from kiosk.device_transport.schedule import BackupSchedule
from kiosk.updates.platform import Busy
from kiosk.updates.storage import UpdateError, load
from kiosk.windows_client.site import ScreenSite
from tools.build_display_lab import CONTROLS_WEB_VERSION, prepare


@unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
class BackupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.resources = prepare(cls.root, "a" * 40)

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.owner = {"username": "admin", "password": secrets.token_hex(18)}
        self.secret = secrets.token_hex(20)
        self.site = self.open(self.folder / "site")
        self.site.setup("Backup test", **self.owner, language="en", host="127.0.0.1", port=0)
        self.client = DeviceClient(self.folder / "first", create=True)
        self.site.pair_local(self.client, **self.owner, language="ru", mode="tv", volume=55)
        self.backup = self.folder / "external"
        self.backup.mkdir()
        self.restored = self.folder / "restored"
        self.media = secrets.token_bytes(128)
        self.photo = "/static/uploads/events/tv/post.jpg"
        file = self.site.app.config["STATIC_DIR"] / self.photo.removeprefix("/static/")
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(self.media)
        with self.site.app.app_context(), get_database() as db:
            db.execute("DELETE FROM settings WHERE key GLOB 'axis.*'")
            db.execute("DELETE FROM device_groups")
            db.execute(
                """INSERT INTO events(title,status,image_tv,created_at,updated_at)
                   VALUES ('Private lab post','active',?,'now','now')""", (self.photo,),
            )
            db.execute("INSERT INTO post_access SELECT id,1,0,1 FROM events")
            db.execute("INSERT INTO post_recipients SELECT id,1,? FROM events", (self.client.profile["device_id"],))
            increase_content_version(db)

    def open(self, path):
        site = ScreenSite(path, self.resources)
        self.addCleanup(site.stop)
        return site

    def save(self):
        return create_backup(self.site, self.backup, self.secret, **self.owner)

    def approve(self, challenge):
        return transfer_approval(self.site, challenge, **self.owner)

    def test_owner_review_requires_ready_client_and_verified_backup(self):
        import re
        from urllib.parse import urlsplit
        from types import SimpleNamespace
        from kiosk.device_transport.management_host import ManagementHost
        from tests.test_device_management import ManagementTests

        host = ManagementHost(self.site.manager)
        self.addCleanup(host.stop)
        console = ManagementTests()
        console.host = host
        console.entry = urlsplit(host.start())
        console.cookie = ""
        console.lab = SimpleNamespace(owner=self.owner)
        console.login()
        path = "/admin/screens/review"
        status, page = console.request(path)
        self.assertEqual(status, 200)
        csrf = re.search(rb'name="csrf_token" value="([a-f0-9]{64})"', page)[1].decode()
        proposal = {"csrf_token": csrf, "post_1": "0"}
        self.assertNotIn(b'name="confirm"', console.request(path, form=proposal)[1])
        self.client.heartbeat()
        status, page = console.request(path, form=proposal)
        self.assertEqual(status, 200)
        ref = re.search(rb'name="confirm" value="([a-f0-9]{64})"', page)[1].decode()
        data = dict(proposal, confirm=ref, password=self.owner["password"], passphrase=self.secret, folder=str(self.backup))
        self.assertEqual(console.request(path, form=dict(data, private="0"))[0], 409)
        self.assertFalse(list(self.backup.iterdir()))
        self.assertEqual(console.request(path, form=data)[0], 302)
        self.assertEqual(len(list(self.backup.glob("*.axis-backup"))), 1)
        self.assertEqual(console.request("/admin/posts")[0], 302)
        self.assertEqual(len(self.client.heartbeat()["display"]["events"]), 1)

    def test_encrypted_restore_reconciles_revocation_and_keeps_pages_and_trust(self):
        other = DeviceClient(self.folder / "other", create=True)
        profile = self.site.pair_local(other, **self.owner, language="en", mode="kiosk", volume=42)
        self.site.update_pages(self.root / "controls.kiosk-update", **self.owner)
        before = self.client.heartbeat()
        archive = self.save()
        for value in (self.media, self.secret.encode(), b"Private lab post", self.site.server.public_key):
            self.assertNotIn(value, archive.read_bytes())
        self.site.server.revoke(profile["device_id"], **self.owner)
        with self.assertRaisesRegex(UpdateError, "stop_original_server"):
            self.approve(secrets.token_hex(32))
        self.site.stop()
        restore_site(archive, self.secret, self.restored, self.resources, approval=self.approve)
        new = self.open(self.restored)
        new.setup("Backup test", **self.owner, language="en", host="127.0.0.1", port=0)
        self.client.relocate(*new.address)
        self.assertEqual(self.client.heartbeat(), before)
        self.assertEqual(before["web_version"], CONTROLS_WEB_VERSION)
        self.assertEqual(self.client.fetch(before["generation"], before["media"][self.photo]["sha256"], 0,
                                          len(self.media)), self.media)
        with self.assertRaisesRegex(TransportError, "revoked_device"):
            other.relocate(*new.address)

    def test_full_loss_requires_new_site_key_and_quarantines_previous_access(self):
        archive = self.save()
        self.site.stop()
        password = secrets.token_hex(18)
        restore_site(archive, self.secret, self.restored, self.resources, new_owner_password=password)
        restored = self.open(self.restored)
        restored.setup("Backup test", "admin", password, "en", "127.0.0.1", 0)
        self.assertNotEqual(restored.server.server_id, self.client.profile["server_id"])
        self.assertNotEqual(restored.server.public_key, self.site.server.public_key)
        with self.assertRaisesRegex(TransportError, "server_untrusted"):
            self.client.relocate(*restored.address)
        browser = restored.app.test_client()
        self.assertEqual(browser.get("/api/display?screen=tv").get_json()["events"], [])
        self.assertEqual(browser.get("/admin/login").status_code, 404)
        with restored.app.app_context():
            db = get_database()
            self.assertEqual(db.execute("SELECT status FROM events").fetchone()[0], "hidden")
            self.assertEqual(db.execute("SELECT count(*) FROM devices WHERE revoked_at IS NULL").fetchone()[0], 1)

    def test_wrong_password_tampering_stale_data_and_replay_never_activate(self):
        archive = self.save()
        with self.site.app.app_context(), get_database() as db:
            db.execute("UPDATE events SET title='New publication'")
            increase_content_version(db)
        self.site.stop()
        old = self.approve(secrets.token_hex(32))
        with self.assertRaisesRegex(UpdateError, "invalid_transfer_approval"):
            restore_site(archive, self.secret, self.restored, self.resources, approval=lambda _: old)
        with self.assertRaisesRegex(UpdateError, "newer_site_state_requires_fresh_backup"):
            restore_site(archive, self.secret, self.restored, self.resources, approval=self.approve)
        with self.assertRaisesRegex(UpdateError, "invalid_backup"):
            restore_site(archive, secrets.token_hex(16), self.restored, self.resources, approval=self.approve)
        damaged = bytearray(archive.read_bytes())
        damaged[-20] ^= 1
        archive.write_bytes(damaged)
        with self.assertRaisesRegex(UpdateError, "invalid_backup"):
            restore_site(archive, self.secret, self.restored, self.resources, approval=self.approve)
        self.assertFalse(self.restored.exists())
        with self.assertRaisesRegex(UpdateError, "empty_destination_required"):
            restore_site(archive, self.secret, self.site.home, self.resources, approval=self.approve)

    def test_running_service_lock_and_schedule_survive_restart(self):
        separate_handle = self.open(self.site.home)
        with self.assertRaises(Busy):
            transfer_approval(separate_handle, secrets.token_hex(32), **self.owner)
        plan = self.site.backups
        with self.assertRaisesRegex(UpdateError, "separate_volume_required"):
            plan.configure(self.backup, self.secret, 24, **self.owner)
        with patch("kiosk.device_transport.schedule.different_volume", return_value=True):
            plan.configure(self.backup, self.secret, 24, **self.owner)
            end = time.monotonic() + 10
            while time.monotonic() < end and load(plan.status)["state"] in {"writing", "scheduled"}:
                time.sleep(.1)
            self.assertEqual(load(plan.status)["state"], "verified")
            self.assertNotIn(self.secret.encode(), plan.schedule.read_bytes())
            self.site.stop()
            next_plan = BackupSchedule(self.site)
            next_plan.run_due()
            archive, = self.backup.glob("*.axis-backup")
            self.assertTrue(archive.is_file())
            self.assertEqual(list(self.backup.glob("*.partial")), [])
            next_plan.disable(**self.owner)
            self.assertFalse(plan.schedule.exists())

    def test_unauthorized_cancelled_and_local_destination_do_not_create_archives(self):
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            create_backup(self.site, self.backup, self.secret, username="admin", password="no")
        with self.assertRaisesRegex(UpdateError, "separate_backup_password_required"):
            create_backup(self.site, self.backup, self.owner["password"], **self.owner)
        with self.assertRaisesRegex(UpdateError, "external_backup_required"):
            create_backup(self.site, self.site.home, self.secret, **self.owner)

        def cancel():
            if list(self.backup.glob("*.partial")):
                raise UpdateError("cancelled")

        with self.assertRaisesRegex(UpdateError, "cancelled"):
            create_backup(self.site, self.backup, self.secret, cancelled=cancel, **self.owner)
        self.assertEqual(list(self.backup.iterdir()), [])
