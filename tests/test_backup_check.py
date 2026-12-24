import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

if os.name == "nt":
    from kiosk.updates.storage import UpdateError
    from tests.backup_check_fixtures import pair, sample
    from tools import build_backup_check as builder
    from tools.backup_check import local, report


@unittest.skipUnless(os.name == "nt", "Windows backup verification")
class BackupCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        builder.WORK.mkdir(exist_ok=True, parents=True)
        cls.values, cls.content = pair()

    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=builder.WORK, prefix="Тест копий ")))
        self.pins = builder.pins(self.values, True)
        self.build = dict(version="1", commit="a" * 40, mode="LAB", pins=self.pins)

    def complete(self, role):
        ref = self.pins[role]
        flags = ",".join(report.COMMON + report.EXTRA[role])
        start, end = self.pins["A"]["from"], self.pins["A"]["to"]
        return f"{role} OK {flags} {ref['file']} {ref['certificate']} {start} {end}"

    def test_completed_and_missing_comparisons(self):
        answers = {r: report.outcome(r, self.pins, 3000, line=self.complete(r), match="MATCH") for r in "AW"}
        self.assertEqual(report.document(self.build, answers, False)["overall"], report.YES)
        self.assertEqual(report.document(self.build, {"A": answers["A"]}, False)["overall"], report.UNKNOWN)
        self.assertEqual(report.document(self.build, answers, False, True)["overall"], report.CANCEL)
        for role in "AW":
            self.assertEqual(set(answers[role]["checks"].values()), {report.YES})
            no_file = builder.pins(dict(self.values, android_file=None, windows_file=None), True)
            limited = report.outcome(role, no_file, 1024, line=self.complete(role))
            self.assertEqual(limited["reason"], "LIMITED")
            self.assertEqual(limited["checks"]["checksum"], report.UNKNOWN)
            self.assertEqual(limited["file_sha256"], self.pins[role]["file"])
            line = self.complete(role).replace(self.pins[role]["file"], "8" * 64)
            changed = report.outcome(role, self.pins, 1024, line=line, match="OTHER")
            self.assertEqual(changed["reason"], "CHECKSUM")
            self.assertEqual(changed["checks"]["key"], report.YES)
            with self.assertRaises(ValueError):
                report.outcome(role, self.pins, 1024, line=line, match="MATCH")

    def test_redact_and_limit_response(self):
        canary = sample(b"ScreenAxis isolated trial").decode()
        answers = {}
        for role in "AW":
            line = f"{role} FOREIGN format,integrity,open,single " + " ".join(["c" * 64] * 4)
            answers[role] = report.outcome(role, self.pins, 774, line=line, match="OTHER")
            self.assertFalse(any(answers[role][f] for f in ("size", "file_sha256", "certificate_sha256", "identifier")))
            for broken in (self.complete(role).replace(",key", ""), canary, f"{role} OK - - - - -",
                           self.complete(role).replace(self.pins[role]["certificate"], "d" * 64)):
                with self.assertRaises(ValueError):
                    report.outcome(role, self.pins, 100, line=broken)
        data = report.document(self.build, answers, False)
        path = report.save(self.base, data)
        for source in (path, path.with_suffix(".json")):
            text = source.read_text(encoding="utf-8")
            self.assertIn("Чужая идентичность", text)
            for value in (canary, str(self.base), "c" * 64, "Traceback"):
                self.assertNotIn(value, text)
        self.assertEqual(json.loads(path.with_suffix(".json").read_bytes()), data)

    def test_failed_checks_are_not_interchangeable(self):
        before = "format,integrity,open,single,rsa,identity,modulus,exponent"
        failure = report.outcome("W", self.pins, 1000, line=f"W CERT {before} - - - -")
        self.assertEqual(failure["checks"]["identity"], report.YES)
        self.assertEqual(failure["checks"]["cert"], report.NO)
        self.assertEqual(failure["checks"]["key"], report.UNKNOWN)
        known = report.outcome("A", self.pins, 555, line="A PASSWORD format - - - -", match="MATCH")
        self.assertEqual(known["checks"]["checksum"], report.YES)
        self.assertEqual(known["checks"]["integrity"], report.NO)
        self.assertEqual(known["checks"]["key"], report.UNKNOWN)
        self.assertEqual(known["result"], report.NO)
        self.assertIsNone(report.outcome("W", self.pins, 555, line="W PASSWORD format - - - -",
                                         match="OTHER")["file_sha256"])

    def test_interruption_after_results_is_not_success(self):
        reader = local.Reader(self.build)
        outputs = []
        for end in (b"", b"DONE\n"):
            lines = "\n".join(("CHECKING", self.complete("A"), self.complete("W"))) + "\n"
            with patch.object(local, "verify"), patch.object(reader, "send"), patch.object(reader, "process") as proc:
                proc.stdout = io.BytesIO(lines.encode("ascii") + end)
                proc.wait.return_value = 1
                with self.assertRaises(ValueError):
                    reader.check("AW", lambda key, data: outputs.append((key, data)))
            self.assertEqual([o[1][0] for o in outputs if o[0] == "result"], ["A"])
            outputs.clear()

    def test_immutable_reports_and_save_retry(self):
        data = report.document(self.build, {"A": report.outcome("A", self.pins, code="CANCELLED")}, False, True)
        with patch.object(Path, "rename", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                report.save(self.base, data)
        self.assertFalse(list(self.base.iterdir()))
        first = report.save(self.base, data)
        initial = first.read_bytes()
        second = report.save(self.base, data)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), initial)
        self.assertIn(data["session"], second.read_text(encoding="utf-8"))
        self.assertEqual(json.loads(second.with_suffix(".json").read_bytes())["overall"], report.CANCEL)
        self.assertEqual(len(list(self.base.iterdir())), 4)

    def test_location_discovery_skip_cloud_and_cancel(self):
        for name, data in self.content.items():
            path = self.base / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for name in ("OneDrive - Test", "Dropbox", "Google Drive"):
            base = self.base / name
            base.mkdir()
            (base / local.NAMES["A"]).write_bytes(b"test")
        stop = threading.Event()
        found, _ = local.sources(self.base, "AW", stop)
        self.assertEqual([len(found[r]) for r in "AW"], [1, 3])
        found, _ = local.sources(self.base / "Пара", "AW", stop)
        self.assertEqual([len(found[r]) for r in "AW"], [1, 1])
        for path in (r"\\example.invalid\data", "relative", r"C:\folder:stream", self.base / "Dropbox"):
            with self.assertRaises(ValueError):
                local.local(path)
        stop.set()
        with self.assertRaises(InterruptedError):
            local.sources(self.base, "AW", stop)
        with patch.object(sys, "executable", str(self.base / "check.exe")):
            self.assertEqual(local.location(), self.base)

    def test_protocol_real_helper_no_ui(self):
        program = builder.compile_reader(self.base, self.values, "LAB")
        reader = local.Reader(self.build)
        with patch.object(local, "verify", return_value=program):
            try:
                for name, content in self.content.items():
                    path = self.base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                    role = "A" if name.endswith(".p12") else "W"
                    size, match = reader.load(role, path)
                    self.assertEqual(size, len(content))
                    self.assertEqual(match, "MATCH" if name.startswith("Пара") else "OTHER")
                    path.unlink()
                with self.assertRaises(ValueError):
                    reader.load("A", self.base / "Pins.cs")
                with self.assertRaises(FileNotFoundError):
                    reader.load("A", self.base / "missing.p12")
            finally:
                reader.close()
        self.assertEqual(reader.process.returncode, 0)
        self.assertTrue(reader.process.stdout.closed)

    def test_native_lab(self):
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        harness = self.base / "BackupReaderLab.exe"
        subprocess.run([compiler, "/nologo", "/codepage:65001", "/optimize+", "/platform:x64",
                        "/target:exe", "/main:BackupReaderLab", "/out:" + str(harness),
                        builder.CODE / "Reader.cs", builder.ROOT / "tests/BackupReaderLab.cs"],
                       cwd=self.base, timeout=60, check=True)
        result = subprocess.run([harness], cwd=self.base, capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(b"OK buffer-cleared", result.stdout)

    def test_no_production_operations(self):
        source = (builder.CODE / "Reader.cs").read_text(encoding="utf-8")
        for marker in ("X509Store", "CertAdd", "SignData(", "SignHash(", "ExportParameters(true)", "Export(",
                       "Process.Start(", "Environment.GetEnvironment", "Assembly.Load", "CreateSelfSigned(",
                       "X509KeyStorageFlags", "Clipboard.", "WriteAll", "OpenWrite", "Console.Read", "Restore("):
            self.assertNotIn(marker, source)
        self.assertIn("AlwaysCng | UserKeySet | NoPersist", source)
        self.assertIn("NoPersist = 0x8000", source)
        self.assertIn("rsa.Key.IsEphemeral", source)
        self.assertIn("native.DangerousGetHandle() == context.Key", source)
        self.assertNotIn("input.Text)", source)
        with self.assertRaises(UpdateError):
            builder.pins(self.values, False)
        with self.assertRaises(UpdateError):
            builder.pins(dict(self.values, exponent="AA"), True)

    def test_input_guards_and_tamper(self):
        with patch.object(sys, "_MEIPASS", str(self.base), create=True):
            for name in (local.HELPER, local.PROGRAM, local.GUIDE, local.NOTICE):
                (self.base / name).write_bytes(name.encode())
            build = {key: local.sha(self.base / name) for key, name in (
                ("reader", local.HELPER), ("guide", local.GUIDE), ("notice", local.NOTICE))}
            sums = self.base / "SHA256SUMS.txt"
            sums.write_text("".join(local.sha(self.base / name) + "  " + name + "\n"
                                    for name in (local.PROGRAM, local.GUIDE, local.NOTICE)))
            local.verify(build, self.base)
            for target in (self.base / local.HELPER, self.base / local.PROGRAM, sums):
                previous = target.read_bytes()
                target.write_bytes(b"damaged")
                with self.assertRaises(ValueError):
                    local.verify(build, self.base)
                target.write_bytes(previous)
            (self.base / local.HELPER).unlink()
            with self.assertRaises(FileNotFoundError):
                local.verify(build, self.base)

    @unittest.skipUnless(builder.build_recovery.RECEIPT.is_file(), "approved public Android receipt required")
    def test_public_records_only(self):
        with patch.object(builder.android_key, "location", side_effect=AssertionError), \
                patch.object(builder.android_key, "initialize", side_effect=AssertionError):
            references = builder.owner_references(self.base, self.base)
            self.assertIsNone(references["android_file"])
            self.assertIsNone(references["windows_file"])
            with self.assertRaises(UpdateError):
                builder.pins(references, True)
            (self.base / "created.sha256").write_text("wrong")
            with self.assertRaises(UpdateError):
                builder.owner_references(self.base, self.base)
