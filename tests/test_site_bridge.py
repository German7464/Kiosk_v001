import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.backup import PROOF
from kiosk.updates.data import database_path, projection, read_database
from kiosk.updates.device_schema import migrate_devices
from kiosk.updates.migrations import DEVICE_FORMAT, DEVICE_MARKER
from kiosk.updates.page_install import page_state, verified_selection
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import CLI, ENTRY, Installation, UpdateError, canonical, digest, write
from kiosk.windows_client.bridge import SOURCE, adopt_managed
from kiosk.windows_client.site import ScreenSite
from tests import test_device_schema
from tools import build_update, site_recovery
from tools.build_display_lab import CONTROLS_WEB_VERSION, LabSigner, prepare


@unittest.skipUnless(os.name == "nt", "Windows CNG and DPAPI")
class ManagedBridgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.assets = Path(temporary.name).resolve()
        cls.signer = LabSigner()
        cls.resources = prepare(cls.assets, "a" * 40, server=SOURCE, issuer=cls.signer)

    def setUp(self):
        fixture = test_device_schema.DeviceSchemaTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.populate()
        migrate_devices(fixture.source, fixture.progress)
        self.owner = dict(username="admin", password=fixture.password)
        self.source = Installation(fixture.root / "managed")
        self.source.root.mkdir()
        self.source.initialize()
        for path in (self.source.gate, self.source.lease):
            path.touch()
        release = {"version": SOURCE, "schema": 2, "build": "b" * 40}
        self.active = {**release, "slot": uuid4().hex}
        self.slot = self.source.slot(self.active["slot"])
        self.program = self.slot / "program"
        (self.program / "_internal").mkdir(parents=True)
        for path in (ENTRY, CLI):
            (self.program / path).write_bytes(b"fixture")
        (self.program / DEVICE_MARKER).write_bytes(DEVICE_FORMAT)
        (self.program / "_internal/build-id.txt").write_text(release["build"], encoding="ascii")
        write(self.program / "_internal/update-release.json", release)
        manifest = build_update.prepare(self.program, self.signer.key, [{"version": "1.0.0-light.15", "schema": 1}])
        raw = canonical(manifest)
        (self.slot / PROOF[0]).write_bytes(raw)
        (self.slot / PROOF[1]).write_bytes(self.signer.sign(raw))
        self.data = self.slot / "data"
        fixture.source.rename(self.data)
        self.source.commit(self.active)
        self.destination = fixture.root / "site"

    def adopt(self):
        return adopt_managed(self.source.root, self.destination, self.resources, **self.owner)

    def test_existing_owner_and_playback_survive_first_setup_and_restart(self):
        pages = self.source.state / "pages"
        pages.mkdir()
        payload = self.assets / "controls.kiosk-update"
        identity = digest(payload)
        (pages / (identity + ".kiosk-update")).write_bytes(payload.read_bytes())
        write(pages / "current.json", {"current": identity, "previous": None, "highest": CONTROLS_WEB_VERSION})
        browser = self.data / "instance/browser"
        browser.mkdir()
        (browser / "profile").touch()
        with read_database(database_path(self.data)) as database:
            original = projection(database)
            server_id = database.execute("SELECT server_id FROM site_identity").fetchone()[0]
            self.assertTrue(database.execute("SELECT 1 FROM admin_sessions").fetchone())
        result = self.adopt()
        self.assertEqual(result.active(), {**self.active, "build": "a" * 40})
        self.assertEqual(verified_selection(result, result.active(), page_state(result)), (CONTROLS_WEB_VERSION, identity))
        data = result.data(result.active()["slot"])
        self.assertFalse((data / "instance/browser").exists())
        with read_database(database_path(data)) as database:
            self.assertFalse(database.execute("SELECT 1 FROM admin_sessions").fetchone())
        site = ScreenSite(result.root, self.resources)
        self.addCleanup(site.stop)
        setup = dict(name="Lab", language="de", host="127.0.0.1", port=0)
        with self.assertRaisesRegex(RegistrationError, "invalid_credentials"):
            site.setup(**setup, username="admin", password="incorrect")
        site.setup(**setup, **self.owner)
        self.assertEqual(site.local_manager().status()["mode"], "management")
        self.assertEqual(site.server.server_id, server_id)
        address = site.address
        site.stop()
        restored = ScreenSite(result.root, self.resources)
        self.addCleanup(restored.stop)
        restored.start(*address)
        self.assertEqual(restored.local_manager().status()["mode"], "management")
        client = restored.app.test_client()
        self.assertEqual(client.get("/admin/login").status_code, 200)
        response = client.get("/api/display?screen=tv")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["short_description"] for row in response.json["events"]], ["First", "Programm"])
        with read_database(database_path(data)) as database:
            actual = projection(database)
            for name in ("users", "events", "post_drafts", "post_presentation", "event_story_audio", "settings"):
                self.assertEqual(actual[name], original[name])
        with self.assertRaisesRegex(UpdateError, "empty_destination_required"):
            self.adopt()
        self.assertEqual(self.source.active(), self.active)
        with read_database(database_path(self.data)) as database:
            self.assertEqual(projection(database), original)

    def test_stopped_predecessor_and_original_credentials_required(self):
        for path in (self.source.gate, self.source.lease):
            with file_lock(path, shared=True), self.assertRaisesRegex(UpdateError, "stop_managed_server"):
                self.adopt()
        self.source.intent.touch()
        with self.assertRaisesRegex(UpdateError, "recovery_required"):
            self.adopt()
        self.source.intent.unlink()
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            adopt_managed(self.source.root, self.destination, self.resources, username="admin", password="incorrect")
        self.source.commit({**self.active, "version": "1.0.0-light.15"})
        with self.assertRaisesRegex(UpdateError, "unsupported_source_release"):
            self.adopt()
        self.source.commit(self.active)
        with closing(sqlite3.connect(database_path(self.data))) as database, database:
            database.execute("UPDATE site_identity SET name='Configured', public_key=randomblob(32)")
        with self.assertRaisesRegex(UpdateError, "unconfigured_site_required"):
            self.adopt()
        self.assertFalse(self.destination.exists())

    def test_current_lab_cannot_replace_the_matching_archived_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            resources = prepare(Path(directory), "d" * 40, issuer=self.signer)
            with self.assertRaisesRegex(UpdateError, "matching_runtime_required"):
                adopt_managed(self.source.root, self.destination, resources, **self.owner)
        self.assertFalse(self.destination.exists())
        self.assertEqual(self.source.active(), self.active)

    def test_source_cannot_add_its_own_trust_or_skip_verification(self):
        alternative = LabSigner()
        write(self.source.root / "update-trust.json", alternative.keys)
        manifest = build_update.prepare(self.program, alternative.key, [{"version": "1.0.0-light.15", "schema": 1}])
        raw = canonical(manifest)
        (self.slot / PROOF[0]).write_bytes(raw)
        (self.slot / PROOF[1]).write_bytes(alternative.sign(raw))
        with self.assertRaisesRegex(UpdateError, "untrusted_signing_key"):
            self.adopt()
        (self.slot / PROOF[0]).unlink()
        with self.assertRaisesRegex(UpdateError, "signed_program_required"):
            self.adopt()
        self.assertFalse(self.destination.exists())

    def test_failed_checks_leave_no_partial_site(self):
        with patch("kiosk.updates.package.shutil.disk_usage") as space:
            space.return_value.free = 0
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                self.adopt()
        with patch("kiosk.windows_client.bridge.copy_file", side_effect=OSError("interruption")):
            with self.assertRaisesRegex(OSError, "interruption"):
                self.adopt()
        (self.program / ENTRY).write_bytes(b"changed")
        with self.assertRaisesRegex(UpdateError, "backup_payload_mismatch"):
            self.adopt()
        self.assertFalse(self.destination.exists())

    def test_command_preserves_rollback_floor_and_refuses_damaged_selection(self):
        pages = self.source.state / "pages"
        pages.mkdir()
        identity = digest(self.assets / "controls.kiosk-update")
        (pages / (identity + ".kiosk-update")).write_bytes(b"damaged")
        selected = {"current": identity, "previous": None, "highest": CONTROLS_WEB_VERSION}
        write(pages / "current.json", selected)
        with self.assertRaisesRegex(UpdateError, "payload_hash_mismatch"):
            self.adopt()
        self.assertFalse(self.destination.exists())
        write(pages / "current.json", {**selected, "current": None})
        args = ["site_recovery", "--site", str(self.destination), "--resources", str(self.resources),
                "adopt-managed", str(self.source.root)]
        with patch("sys.argv", args), patch.object(site_recovery, "owner", return_value=self.owner):
            self.assertEqual(site_recovery.main(), 0)
        self.assertEqual(page_state(Installation(self.destination)), {**selected, "current": None})
