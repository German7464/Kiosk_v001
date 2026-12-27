import os
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.updates.data import database_path
from kiosk.updates.platform import Busy, file_lock
from kiosk.updates.storage import UpdateError, canonical, digest, load, write
from kiosk.windows_client.site import ScreenSite, open_device
from tools import build_bundle, refresh_site_starter as starter
from tools.build_display_lab import CONTROLS_WEB_VERSION, LabSigner, prepare


@unittest.skipUnless(os.name == "nt", "Windows CNG, DPAPI and file replacement")
class StarterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.base = Path(temporary.name).resolve()
        signer = LabSigner()
        for name, letter in (("old", "a"), ("new", "b")):
            program = cls.base / name
            program.mkdir()
            assets = prepare(program, letter * 40, server=starter.VERSION, issuer=signer)
            (program / "_internal").mkdir()
            assets.rename(program / "_internal/display-lab")
            (program / starter.EXE).write_bytes(name.encode())
        payload = cls.base / "starter.zip"
        starter.pack_starter(cls.base / "old", cls.base / "new", payload)
        spec = {"windows": {"version": starter.VERSION, "path": payload, "requires": {"server": starter.VERSION}}}
        manifest = build_bundle.prepare(spec, signer.key)
        cls.package = cls.base / "starter.kiosk-update"
        build_bundle.pack(spec, manifest, signer.sign(canonical(manifest)), signer.keys, cls.package)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.program = self.root / "pc"
        shutil.copytree(self.base / "old", self.program)
        self.home = self.program / "ScreenAxisData"
        self.home.mkdir()
        self.lock = self.home / "runtime/supervisor.lock"
        self.lock.parent.mkdir()
        self.lock.touch()
        write(self.home / "screen.json", {"role": "combined"})
        self.owner = dict(username="admin", password=secrets.token_urlsafe(27))
        self.resources = self.program / "_internal/display-lab"
        site = ScreenSite(self.home / "site", self.resources)
        self.addCleanup(site.stop)
        site.setup("Local", language="de", host="127.0.0.1", port=0, **self.owner)
        self.remote = open_device(self.root / "remote")
        site.pair_local(self.remote, mode="tv", language="de", volume=39, **self.owner)
        site.update_pages(self.program / "controls.kiosk-update", **self.owner)
        self.address = site.address
        self.lease = site.server.lease
        self.installation = site.installation
        self.active = self.installation.active()
        self.journal = self.program / starter.JOURNAL
        site.stop()

    def check_build(self, letter, expected):
        record = {**self.active, "build": letter * 40}
        self.assertEqual(self.installation.active(), record)
        self.assertEqual(load(self.installation.root / "display-site.json"), record)
        self.assertEqual(load(self.program / starter.RELEASE)["build"], record["build"])
        self.assertEqual((self.program / starter.EXE).read_bytes(), expected)

    def test_interruption_between_pointers_resumes_without_source_file(self):
        before = self.installation.data(self.active["slot"])
        paths = (self.lease.parent / "server.dpapi", database_path(before), self.home / "screen.json",
                 self.program / "controls.kiosk-update", self.installation.state / "pages/current.json")
        checksums = [digest(path) for path in paths]
        bundle = self.root / self.package.name
        shutil.copyfile(self.package, bundle)
        with patch.object(starter, "write", side_effect=SystemExit), self.assertRaises(SystemExit):
            starter.refresh(self.program, bundle, **self.owner)
        bundle.unlink()
        self.assertFalse((self.program / starter.EXE).exists())
        self.assertEqual((self.journal / "previous" / starter.EXE).read_bytes(), b"old")
        starter.refresh(self.program, **self.owner)
        self.check_build("b", b"new")
        self.assertEqual([digest(path) for path in paths], checksums)
        with self.assertRaisesRegex(UpdateError, "existing_transition"):
            starter.refresh(self.program, self.package, **self.owner)
        site = ScreenSite(self.home / "site", self.resources)
        self.addCleanup(site.stop)
        site.start(*self.address)
        self.assertEqual(self.remote.heartbeat()["web_version"], CONTROLS_WEB_VERSION)
        self.assertEqual(self.remote.status()["volume"], 39)
        self.assertEqual(site.local_manager().status()["mode"], "management")

    def test_io_failure_restores_old_program_and_both_build_pointers(self):
        with patch.object(starter, "write", side_effect=OSError("read-only")), self.assertRaisesRegex(OSError, "read-only"):
            starter.refresh(self.program, self.package, **self.owner)
        self.check_build("a", b"old")
        starter.refresh(self.program, **self.owner)
        self.check_build("b", b"new")

    def test_role_owner_locks_and_dependency_guards(self):
        for path in (self.lock, self.lease, self.installation.gate):
            with file_lock(path), self.assertRaises(Busy):
                starter.refresh(self.program, self.package, **self.owner)
        with self.assertRaisesRegex(UpdateError, "invalid_credentials"):
            starter.refresh(self.program, self.package, username="admin", password="wrong")
        with patch("kiosk.updates.package.shutil.disk_usage") as space:
            space.return_value.free = 1
            with self.assertRaisesRegex(UpdateError, "insufficient_disk_space"):
                starter.refresh(self.program, self.package, **self.owner)
        write(self.home / "screen.json", {"role": "display"})
        with self.assertRaisesRegex(UpdateError, "server_required"):
            starter.refresh(self.program, self.package, **self.owner)
        self.check_build("a", b"old")
        self.assertFalse(self.journal.exists())

    def test_refuse_damaged_or_incompatible_program_and_damaged_web(self):
        broken = self.root / "broken.kiosk-update"
        with ZipFile(self.package) as source, ZipFile(broken, "x") as output:
            for name in source.namelist():
                output.writestr(name, bytes(384) if name == "manifest.sig" else source.read(name))
        with self.assertRaisesRegex(UpdateError, "invalid_signature"):
            starter.refresh(self.program, broken, **self.owner)
        other = self.program / "_internal/unrelated"
        other.touch()
        with self.assertRaisesRegex(UpdateError, "unsupported_source_release"):
            starter.refresh(self.program, self.package, **self.owner)
        other.unlink()
        selected = next((self.installation.state / "pages").glob("*.kiosk-update"))
        selected.write_bytes(b"damaged")
        with self.assertRaisesRegex(UpdateError, "payload_hash_mismatch"):
            starter.refresh(self.program, self.package, **self.owner)
        self.check_build("a", b"old")
        self.assertFalse(self.journal.exists())
