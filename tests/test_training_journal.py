import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.core.diagnostic_review import clean_filters, export_zip, filter_rows, overview
from kiosk.core.diagnostics import DiagnosticJournal, safe_record
from kiosk.database import get_database
from kiosk.features.training.course import CHAPTERS
from kiosk.features.training.journal import record_training
from tests.browser_client import browser_client


RUN = "1" * 16
OTHER = "2" * 16
OPERATION = "b" * 32


class TrainingJournalTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.logs = root / "logs"
        self.app = create_app({
            "BASE_DIR": root, "INSTANCE_DIR": root, "DATABASE_PATH": root / "test.sqlite",
            "PUBLIC_UPLOAD_DIR": root / "public", "PRIVATE_UPLOAD_DIR": root / "private", "TESTING": True,
        })

    def writer(self, **kwargs):
        journal = DiagnosticJournal(self.logs, "server", **kwargs)
        self.app.extensions["diagnostics"] = journal
        self.addCleanup(journal.close)
        return journal

    def record(self, **changes):
        event = dict(run=RUN, chapter="publish", step="send", version=1, platform="android", action="publish",
                     result="saved", source="server", operation=OPERATION, post=5, publication_version=2)
        with self.app.app_context():
            return record_training(**{**event, **changes})

    def test_receipts_and_progress_are_distinct_and_idempotent_after_restart(self):
        journal = self.writer()
        event = dict(event_id="a" * 32, source="ui", action="attempt", result="started", operation="")
        self.assertTrue(self.record(**event))
        self.assertTrue(self.record())
        journal.close()
        self.writer()
        self.assertTrue(self.record(**event))
        self.assertTrue(self.record())
        for count in (1, 1, 2):
            self.assertTrue(self.record(
                action="delivery", source="receipt", result="applied" if count == 2 else "pending",
                step="delivery", applied=count, selected=2,
            ))
        rows = list(reversed(overview(self.logs)["logs"]))
        self.assertEqual([row["confirmation"] for row in rows], ["ui", "server", "receipt", "receipt"])
        self.assertEqual([row["applied"] for row in rows[2:]], [1, 2])
        self.assertEqual(len({row["operation_ref"] for row in rows[1:]}), 1)
        self.assertNotIn(OPERATION, json.dumps(rows))
        self.assertNotIn(event["event_id"], json.dumps(rows))
        self.assertTrue(all(row["mode"] == "training" and row["run"] == RUN for row in rows))

    def test_allowlist_checked_at_write_read_and_export(self):
        journal = self.writer()
        self.assertTrue(self.record())
        raw = json.loads(journal.history[-1])
        for updates in (
            {"platform": "foreign"}, {"reason": "sample_caption"}, {"run": "private-user"},
            {"chapter": "personal"}, {"step": "private"}, {"source": "attacker"},
            {"attempt": False}, {"step_version": -2}, {"event_id": "token"},
            {"operation": "not-an-editor-op"}, {"action": "password"}, {"result": "pair_code"},
            {"applied": 3, "selected": 2, "action": "delivery"}, {"applied": 1},
        ):
            with self.subTest(updates=updates):
                self.assertFalse(self.record(**updates))
        for changes in ({"event": "server_ready"}, {"mode": "other"}, {"step": []}, {"run": None},
                        {"reason": "fixture-text"}, {"password": "fixture-secret"}, {"confirmation": "cookie"}):
            line = json.dumps({**raw, **changes})
            self.assertIsNone(safe_record(line))
            journal.handler.stream.write(line + "\n")
        journal.handler.stream.flush()
        journal.record("request_failed", "unexpected")
        data = overview(self.logs)
        self.assertEqual(len(data["logs"]), 2)
        self.assertTrue(data["issues"])
        self.assertEqual(data["reports"][0]["cases"][0]["related"], [])
        with ZipFile(export_zip(data, "all")) as archive:
            for name in archive.namelist():
                contents = archive.read(name)
                self.assertNotIn(b"fixture-", contents)
                self.assertNotIn(OPERATION.encode(), contents)

    def test_removed_step_history_keeps_original_version_only_for_known_identifiers(self):
        self.assertTrue(self.record())
        newer = {"version": 2, "steps": {"review": {}}}
        with patch.dict(CHAPTERS, publish=newer):
            self.assertEqual(overview(self.logs)["logs"], [])
            with patch("kiosk.core.diagnostic_training.RETIRED_STEPS", {("publish", "send")}):
                row, = overview(self.logs)["logs"]
                self.assertEqual((row["chapter_version"], row["step_version"]), (1, 1))
                self.assertFalse(self.record(step="foreign"))

    def test_filtered_download_and_localized_admin_review_without_persistent_writer(self):
        self.assertTrue(self.record())
        self.assertTrue(self.record(run=OTHER, platform="windows"))
        self.writer().record("server_ready")
        data = overview(self.logs)
        self.assertEqual(len(filter_rows(data, "logs", clean_filters({"mode": "training"}))), 2)
        self.assertEqual(filter_rows(data, "logs", clean_filters({"run": "invalid-user-input"})), [])
        client = browser_client(self.app)
        url = "/admin/diagnostics"
        download = url + "/download/logs?filtered=1&mode=training&run=" + RUN
        self.assertEqual(client.get(download).status_code, 302)
        password = "disposable-owner-fixture"
        save_admin_password(self.app, password, setup=True)
        self.assertEqual(client.post("/admin/login", data={"username": "admin", "password": password}).status_code, 302)
        for locale, caption in (("ru", "Прохождение"), ("en", "Training run"), ("de", "Durchlauf")):
            with self.app.app_context(), get_database() as db:
                db.execute("UPDATE settings SET value=? WHERE key='interface_language'", (locale,))
            page = client.get(url + "?mode=training&run=" + RUN)
            self.assertEqual(page.status_code, 200)
            self.assertIn(caption, page.text)
            self.assertIn("run=" + RUN, page.text)
            self.assertNotIn("download/all", page.text)
            self.assertNotIn("run=" + OTHER, page.text)
        response = client.get(download)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        with ZipFile(io.BytesIO(response.data)) as archive:
            self.assertEqual(set(archive.namelist()), {"logs.jsonl", "logs.txt", "README.txt", "summary.json"})
            summary = json.loads(archive.read("summary.json"))
            self.assertEqual(summary["filters"], {"mode": "training", "run": RUN})
            row, = map(json.loads, archive.read("logs.jsonl").splitlines())
            self.assertEqual(row["run"], RUN)
            readable = archive.read("logs.txt").decode()
            self.assertIn("publication_version: 2", readable)
            self.assertIn("confirmation: server", readable)
            self.assertNotIn(OTHER, readable)

    def test_failed_write_can_be_replayed_once_and_rotation_remains_bounded(self):
        journal = self.writer()
        with patch.object(journal.handler.stream, "write", side_effect=OSError("test-write")):
            self.assertFalse(self.record())
        journal.close()
        self.writer(limit=1024)
        self.assertTrue(self.record())
        self.assertTrue(self.record())
        self.assertEqual(len(overview(self.logs)["logs"]), 1)
        for attempt in range(1, 18):
            self.assertTrue(self.record(action="hint", source="ui", result="shown", operation="", attempt=attempt))
        self.assertEqual(len(list(self.logs.glob("server.log*"))), 3)
        self.assertEqual(overview(self.logs)["logs"][0]["attempt"], 17)
