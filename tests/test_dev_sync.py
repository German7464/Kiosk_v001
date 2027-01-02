import tempfile
import unittest
from pathlib import Path

from tools.dev.sync import allowed, checksum, live_assets, plan, read, save


class DevSyncTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.name = "kiosk/static/js/sample.js"
        self.path = self.root / self.name
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"before")
        self.before = {self.name: checksum(b"before")}
        self.after = {self.name: checksum(b"after")}

    def diff(self, desired, pending=None, full=False):
        return plan(self.root, self.before, pending or {}, desired, full)

    def test_noop_full_and_actual_drift(self):
        self.assertEqual(self.diff(self.before), ([], []))
        self.assertEqual(self.diff(self.before, full=True), ([self.name], []))
        self.path.write_bytes(b"after")
        self.assertEqual(self.diff(self.before), ([self.name], []))
        self.path.unlink()
        self.assertEqual(self.diff(self.before), ([self.name], []))

    def test_new_and_rename(self):
        target = "kiosk/templates/sub/page.html"
        self.assertEqual(self.diff({target: checksum(b"html")}), ([target], [self.name]))

    def test_recover_partial(self):
        self.path.write_bytes(b"after")
        self.assertEqual(self.diff(self.after, self.after), ([], []))
        self.assertEqual(self.diff({}, self.after), ([], [self.name]))
        self.assertEqual(self.diff(self.before, self.after), ([self.name], []))

    def test_unknown_file_protection(self):
        self.path.write_bytes(b"user")
        with self.assertRaises(RuntimeError):
            self.diff({})
        with self.assertRaises(RuntimeError):
            plan(self.root, {}, {}, self.before, True)
        self.assertEqual(self.path.read_bytes(), b"user")

    def test_block_private_and_unsafe_names(self):
        for name in ("kiosk/static/uploads/one.jpg", ".git/config", "C:/temp/file.py", "kiosk/../other.py",
                     "kiosk/static/CON.js", "kiosk/static/.env", "kiosk/static/x.js:stream", "kiosk/site.db",
                     "kiosk/keys.pem", "tools/dev/manage.py", "build/kiosk/app.py", "kiosk/__pycache__/x.py"):
            self.assertFalse(allowed(name), name)

    def test_refresh_is_limited_to_management_assets(self):
        names = ["kiosk/templates/content_panel.html", "kiosk/static/css/admin_workspace.css",
                 "kiosk/static/js/content_panel.js"]
        self.assertTrue(live_assets(names))
        for other in ("kiosk/templates/tv.html", "kiosk/static/js/desktop.js", "kiosk/app.py"):
            self.assertFalse(live_assets(names + [other]))

    def test_independent_manifests(self):
        save(self.root / "pc4", self.before)
        save(self.root / "pc5", self.after)
        save(self.root / "pc5", {})
        self.assertEqual(read(self.root / "pc4"), self.before)
        self.assertEqual(read(self.root / "pc5"), {})
