import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import android_key as custody
from kiosk.updates.storage import UpdateError, digest


@unittest.skipUnless(os.name == "nt", "Windows access controls")
class AndroidCustodyTests(unittest.TestCase):
    def setUp(self):
        self.area = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.area / "private"
        self.alias = "disposable"
        self.media = self.area / "test-drive"
        self.media.mkdir()

    def test_interruption_never_replaces_key(self):
        with patch.object(custody, "inspect", side_effect=KeyboardInterrupt) as command:
            with self.assertRaises(KeyboardInterrupt):
                custody.initialize(self.root, self.area, self.alias, None, True)
            with self.assertRaises(UpdateError):
                custody.initialize(self.root, self.area, self.alias, None, True)
            with self.assertRaises(OSError):
                custody.initialize(self.root, self.area, self.alias, None, False)
            command.assert_called_once()
        with self.assertRaises(UpdateError):
            custody.initialize(self.area / "new", self.area, self.alias, "f" * 64, True)

    def test_existing_or_substituted_path(self):
        custody.private_directory(self.root)
        (self.root / "creation.id").write_text("a" * 32)
        (self.root / custody.STORE).write_bytes(b"fixture")
        (self.root / "created.sha256").write_text("0" * 64)
        with patch.object(custody, "inspect") as check:
            with self.assertRaisesRegex(UpdateError, "changed"):
                custody.initialize(self.root, self.area, self.alias, None, False)
            check.assert_not_called()
        linked = self.area / "hardlink"
        linked.hardlink_to(self.root / custody.STORE)
        with self.assertRaisesRegex(UpdateError, "path"):
            custody.checked(linked)

    def test_copy_failure_and_cleanup(self):
        source = self.area / "fixture"
        source.write_bytes(b"encrypted test")
        backup, expected = custody.backup(source, self.media)
        backup.write_bytes(b"changed")
        with self.assertRaisesRegex(UpdateError, "copy"):
            custody.restore(self.area, backup, expected, self.area, {})
        self.assertFalse(list(self.area.glob("restore-*")))
        self.assertEqual(digest(source), expected)
        self.assertTrue(backup.is_file())

    def test_disposable_java_round_trip(self):
        import shutil

        keytool = shutil.which("keytool")
        if not keytool or not shutil.which("javac"):
            self.skipTest("JDK required")
        folder = Path(keytool).parent
        secret = secrets.token_hex(24).encode("ascii")
        helper = self.area / "DisposableCheck.java"
        helper.write_text("""
import java.nio.file.Path;
class DisposableCheck {
    public static void main(String[] args) throws Exception {
        char[] test = new String(System.in.readAllBytes(), "US-ASCII").toCharArray();
        if (args[2].equals("setup")) AndroidKeyCheck.generate(Path.of(args[0]), args[1], test);
        System.out.print(AndroidKeyCheck.inspect(Path.of(args[0]), args[1], test));
    }
}
""", encoding="ascii")
        subprocess.run(["javac", "-d", self.area, custody.CHECK, helper], check=True, timeout=30)

        def inspect(folder, path, alias, action="verify"):
            self.assertEqual(alias, self.alias)
            self.assertTrue(path.is_relative_to(self.area))
            if path.parent != self.root:
                with self.assertRaises(PermissionError):
                    (self.root / custody.STORE).read_bytes()
            return subprocess.run([folder / "java.exe", "-cp", self.area, "DisposableCheck", path, alias, action],
                                  input=secret, capture_output=True, check=True, timeout=30).stdout.decode("ascii")

        with patch.object(custody, "inspect", side_effect=inspect):
            with patch.object(custody, "inspect", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    custody.initialize(self.root, folder, self.alias, None, True)
            public = custody.initialize(self.root, folder, self.alias, None, False, resume=True)
            with self.assertRaisesRegex(UpdateError, "exists"):
                custody.initialize(self.root, folder, self.alias, None, False, resume=True)
            self.assertEqual(public["bits"], 3072)
            source = self.root / custody.STORE
            before = digest(source)
            with self.assertRaisesRegex(UpdateError, "exists"):
                custody.initialize(self.root, folder, self.alias, None, True)
            self.assertEqual(custody.initialize(self.root, folder, self.alias, public["certificate_sha256"], False), public)
            with self.assertRaisesRegex(UpdateError, "certificate"):
                custody.initialize(self.root, folder, self.alias, "0" * 64, False)
            copy, checksum = custody.backup(source, self.media)
            with custody.deny_access(source):
                custody.restore(self.area, copy, checksum, folder, public)
            self.assertEqual(before, digest(copy))
            self.assertEqual(digest(source), before)
            self.assertFalse(list(self.area.glob("restore-*")))
            self.assertFalse(any(secret in p.read_bytes() for p in self.area.rglob("*") if p.is_file()))
