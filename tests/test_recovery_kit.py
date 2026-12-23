import json
import os
import secrets
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.updates.storage import UpdateError, digest
from tools import android_key
from tools import build_recovery as recovery


def lab(directory):
    recovery.compile_exe(directory / "RecoveryLab.exe", recovery.ROOT / "tests/RecoveryLab.cs", main="RecoveryLab")


@unittest.skipUnless(os.name == "nt", "Windows-only custody")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        work = recovery.ROOT / "build/recovery-kit"
        work.mkdir(parents=True, exist_ok=True)
        self.work = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Проверка с пробелами ", dir=work)))

    def test_standalone_has_no_signer_or_secret_inputs(self):
        code = "\n".join((recovery.CODE / name).read_text(encoding="utf-8") for name in recovery.SOURCES)
        for forbidden in ("SignData(", "SignHash(", "ExportParameters(true)", "Export(", "Process.Start(",
                          "keytool", "sign_update", "Assembly.Load", "WebClient", "HttpClient", "Console.Read",
                          "Environment.CommandLine", "Clipboard.", "CreateSelfSigned(", "RecoveryLab", "java.exe"):
            self.assertNotIn(forbidden, code)
        self.assertIn("NoPersist = 0x8000", code)
        self.assertIn("UserKeySet = 0x1000", code)

    def test_public_mismatch(self):
        with self.assertRaises(FileNotFoundError):
            recovery.public_identity(self.work / "absent")
        entry = self.work / "test.json"
        entry.write_text(json.dumps({"certificate_sha256": "0" * 64}))
        with self.assertRaises(UpdateError):
            recovery.public_identity(entry)

    @unittest.skipUnless(recovery.RECEIPT.is_file(), "approved public Android receipt required")
    def test_standalone(self):
        folder = self.work / "build"
        with patch.object(recovery, "OUTPUT", folder), patch.object(android_key, "location", side_effect=AssertionError), \
                patch.object(android_key, "initialize", side_effect=AssertionError):
            kit = recovery.build()[0] / "Recovery"
        initial = digest(kit / recovery.FILES[0])
        from zipfile import ZipFile

        with ZipFile(kit.parent / recovery.ARCHIVE) as archive:
            self.assertEqual(archive.namelist(), ["Recovery/" + name for name in recovery.FILES])
            for name in archive.namelist():
                data = archive.read(name).lower()
                for marker in ("-----begin private key", "-----begin rsa private key", str(Path.home()).lower(),
                               "recoverylab", ".dpapi", "sign_update", "session.key", "test.pfx"):
                    for encoding in ("utf-8", "utf-16le"):
                        self.assertFalse(marker.encode(encoding) in data, name)
        self.assertIn(digest(kit.parent / recovery.ARCHIVE), (kit.parent / recovery.CARD).read_text(encoding="utf-8-sig"))
        extra = kit / "unlisted.txt"
        extra.write_text("test")
        with self.assertRaises(subprocess.CalledProcessError):
            subprocess.run([kit / recovery.FILES[0], "--check"], check=True, timeout=15)
        extra.unlink()
        entry = kit / recovery.FILES[1]
        entry.write_bytes(entry.read_bytes() + b"bad")
        (kit / recovery.FILES[3]).write_bytes("".join(
            f"{digest(kit / name)}  {name}\r\n" for name in recovery.FILES[:3]).encode())
        with self.assertRaises(subprocess.CalledProcessError):
            recovery.inventory(kit)
        self.assertEqual(digest(kit / recovery.FILES[0]), initial)

    @unittest.skipUnless(recovery.RECEIPT.is_file(), "approved public Android receipt required")
    def test_keytool_interoperability(self):
        jdk = android_key.jdk()
        with patch.object(recovery, "OUTPUT", self.work / "out"):
            kit = recovery.build()[0] / "Recovery"
        lab(self.work)
        helper = self.work / "DisposableCheck.java"
        helper.write_text("""
import java.nio.file.Path;
import java.nio.file.Files;
import java.security.KeyStore;
class DisposableCheck {
    public static void main(String[] args) throws Exception {
        char[] test = new String(System.in.readAllBytes(), "US-ASCII").toCharArray();
        if (args[2].equals("setup")) {
            Path file = Path.of(args[0]);
            AndroidKeyCheck.generate(file, args[1], test);
            var store = KeyStore.getInstance("PKCS12");
            try (var in = Files.newInputStream(file)) { store.load(in, test); }
            var protection = new KeyStore.PasswordProtection(test);
            var entry = store.getEntry(args[1], protection);
            store.deleteEntry(args[1]);
            store.setEntry("different", entry, protection);
            var directory = Files.createDirectory(file.getParent().resolve("alias"));
            try (var out = Files.newOutputStream(directory.resolve(file.getFileName()))) { store.store(out, test); }
        }
        System.out.print(AndroidKeyCheck.inspect(Path.of(args[0]), args[1], test));
    }
}
""", encoding="ascii")
        secret = secrets.token_hex(24).encode()
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS", "CLASSPATH")}
        subprocess.run([jdk / "javac.exe", "-d", self.work, android_key.CHECK, helper],
                       env=clean, capture_output=True, check=True, timeout=30)

        def inspect(folder, path, alias, action="verify"):
            self.assertTrue(path.is_relative_to(self.work))
            return subprocess.run([folder / "java.exe", "-cp", self.work, "DisposableCheck", path, alias, action],
                                  input=secret, env=clean, capture_output=True, check=True, timeout=60).stdout.decode("ascii")

        source = self.work / android_key.STORE
        alias = android_key.ALIAS
        identity = android_key.validate(inspect(jdk, source, alias, "setup"), alias, None)
        before = digest(source)
        trial = subprocess.run([self.work / "RecoveryLab.exe", kit, "java-fixture"], cwd=self.work,
                               capture_output=True, input=secret + b"\n", timeout=100)
        self.assertEqual(trial.returncode, 0, trial.stdout.decode("ascii", "replace"))
        self.assertNotIn(secret, trial.stdout + trial.stderr)
        self.assertIn(b"unchanged-both", trial.stdout)
        self.assertIn(b"wrong-keytool-alias", trial.stdout)
        root = self.work / "ScreenAxisSigning"
        with patch.object(android_key, "inspect", side_effect=inspect) as probe:
            self.assertEqual(android_key.initialize(root, jdk, alias, identity["certificate_sha256"], False), identity)
            probe.assert_called_once_with(jdk, root / android_key.STORE, alias)
        self.assertEqual(before, digest(source))
        self.assertEqual(before, digest(root / android_key.STORE))
        self.assertFalse(any(secret in p.read_bytes() for p in self.work.rglob("*") if p.is_file()))
