import errno
import io
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from kiosk.app import create_app
from kiosk.core.credentials import local_admin_status, save_admin_password, validate_password
from kiosk.core.diagnostic_review import clean_filters, export_zip, filter_rows, overview
from kiosk.core.diagnostics import BUILD_VERSION, DiagnosticJournal, build_identity, open_log, utc_timestamp, valid_record
from kiosk.launcher.service import ServerProcess, WORKER_TOKEN
from kiosk.launcher.settings import Settings


WORKER_SCRIPT = """
import sys
from pathlib import Path
from kiosk.config import Config
from kiosk.launcher.service import worker
Config.BASE_DIR = Path(sys.argv[1])
Config.INSTANCE_DIR = Config.BASE_DIR / "instance"
Config.DATABASE_PATH = Config.INSTANCE_DIR / "kiosk.sqlite"
sys.exit(worker(sys.argv[2], int(sys.argv[3])))
"""


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def application(self, journal):
        return create_app({
            "BASE_DIR": self.directory, "INSTANCE_DIR": self.directory,
            "DATABASE_PATH": self.directory / "fixture.sqlite", "PUBLIC_UPLOAD_DIR": self.directory / "public",
            "PRIVATE_UPLOAD_DIR": self.directory / "private", "TESTING": True,
        }, diagnostics=journal)

    def test_journal_uses_running_windows_kit_and_legacy_metadata(self):
        release = self.directory / "update-release.json"
        release.write_text(json.dumps({"version": "1.0.0-light.14"}))
        desktop = self.directory / "display-lab/lab.json"
        desktop.parent.mkdir()
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "_MEIPASS", self.directory, create=True):
            self.assertEqual(build_identity(), ("1.0.0-light.14", None))
            (self.directory / "build-id.txt").write_text("a" * 40)
            self.assertEqual(build_identity(), ("1.0.0-light.14", "a" * 40))
            desktop.write_text(json.dumps({"version": "1.0.0-light.19", "build": "3" * 40}))
            self.assertEqual(build_identity(), ("1.0.0-light.19", "3" * 40))
            desktop.write_text(json.dumps({"version": "1.0.0-light.20", "build": "invalid value"}))
            self.assertEqual(build_identity(), ("1.0.0-light.20", None))
            for value in ('{"version":"UNVALIDATED"}', "{", "[]"):
                desktop.write_text(value)
                self.assertEqual(build_identity(), ("unknown", None))
            record = {"time": utc_timestamp(), "event": "launcher_ready", "component": "launcher", "version": "unknown"}
            self.assertTrue(valid_record(record))
            self.assertFalse(valid_record({**record, "version": "UNVALIDATED"}))

    def test_identified_display_reports_deduplicate_recover_and_preserve_view(self):
        journal = DiagnosticJournal(self.directory / "logs", "server")
        self.addCleanup(journal.close)
        app = self.application(journal)
        endpoint = "/api/display/diagnostics"
        clients = [app.test_client(), app.test_client()]
        devices = ["1" * 32, "2" * 32]
        original_time = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="milliseconds")
        old_view = {"screen": "tv", "post": 42, "position": 3, "total": 12, "slide": 2, "slides": 5}
        current_view = {**old_view, "slide": 3}

        def send(client, payload, expected=204):
            with client.session_transaction() as session:
                token = session["csrf_token"]
            answer = client.post(endpoint, json=payload, headers={"X-CSRF-Token": token})
            self.assertEqual(answer.status_code, expected)

        for index, (client, device) in enumerate(zip(clients, devices)):
            self.assertEqual(client.get("/tv").status_code, 200)
            send(client, {"device": device, "screen": "tv", "view": {**current_view, "post": 42 + index}})
        state = {"device": devices[0], "screen": "tv", "view": old_view}
        failure = {**state, "time": original_time, "event_id": "a" * 32, "error": "image_failed"}
        send(clients[0], {**failure, "password": "fixture-password"}, 400)
        send(clients[0], {**failure, "time": "actual cookie"}, 400)
        send(clients[0], failure)
        send(clients[0], failure)
        send(clients[0], {**failure, "event_id": "b" * 32})
        send(clients[0], {**failure, "event_id": "d" * 32, "error": "update_failed"})
        send(clients[0], {**failure, "event_id": "e" * 32, "error": "connection_lost", "operation": "c" * 32})
        send(clients[0], {**failure, "event_id": "f" * 32, "time": utc_timestamp(),
                          "error": "connection_restored", "operation": "c" * 32})
        send(clients[1], {**failure, "device": devices[1]})
        journal.close()
        restarted = DiagnosticJournal(self.directory / "logs", "server")
        self.addCleanup(restarted.close)
        app.extensions["diagnostics"] = restarted
        send(clients[0], failure)
        data = overview(journal.directory)
        self.assertEqual(data["issues"], [])
        self.assertEqual({entry["device"]: entry["view"]["post"] for entry in data["devices"]}, dict(zip(devices, (42, 43))))
        self.assertTrue(all(entry["view"]["slide"] == 3 for entry in data["devices"]))
        reports = {(report["latest"]["event"], report["latest"]["device"]): report for report in data["reports"]}
        self.assertEqual(len(reports), 3)
        group = reports[("display_image_failed", devices[0])]
        self.assertEqual(group["count"], 2)
        self.assertEqual(group["first"], original_time)
        self.assertEqual(group["latest"]["view"]["slide"], 2)
        self.assertEqual(reports[("display_image_failed", devices[1])]["count"], 1)
        recovery = reports[("display_connection_lost", devices[0])]
        self.assertTrue(recovery["recovered"])
        self.assertTrue(any(event["event"] == "display_update_failed" for event in recovery["cases"][0]["related"]))
        selected = clean_filters({
            "start": original_time[:10], "end": original_time[:10], "query": "слайд 2",
            "component": "tv", "device": devices[0], "event": "display_image_failed",
        })
        self.assertEqual(filter_rows(data, "reports", selected), [group])
        selected["start"] = (datetime.fromisoformat(original_time) + timedelta(days=1)).date().isoformat()
        self.assertEqual(filter_rows(data, "reports", selected), [])

    def test_reports_survive_rotation_respect_ttl_and_bound_capacity(self):
        directory = self.directory / "logs"
        journal = DiagnosticJournal(directory, "launcher", limit=600)
        self.addCleanup(journal.close)
        operation = "a" * 32
        journal.record("server_start_requested", operation=operation)
        journal.record("server_start_failed", "port_unavailable", 10048, operation=operation)
        journal.record("server_ready", operation=operation)
        for _ in range(35):
            journal.record("launcher_started")
        journal.close()
        data = overview(directory)
        self.assertFalse(any(row["event"] == "server_start_failed" for row in data["logs"]))
        report, = data["reports"]
        self.assertEqual(report["cases"][0]["related"][0]["event"], "server_start_requested")
        self.assertTrue(report["recovered"])
        time_of_failure = datetime.fromisoformat(report["first"])
        self.assertEqual(len(overview(directory, time_of_failure + timedelta(days=30))["reports"]), 1)
        self.assertEqual(overview(directory, time_of_failure + timedelta(days=30, milliseconds=1))["reports"], [])
        with journal.store.write(time_of_failure + timedelta(days=31)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM cases").fetchone()[0], 0)
        restarted = DiagnosticJournal(directory, "launcher")
        self.addCleanup(restarted.close)
        with patch("kiosk.core.diagnostic_reports.MAX_CASES", 2):
            for index in range(5):
                restarted.record("server_exited", "unexpected", index)
        self.assertEqual(len(overview(directory)["reports"]), 2)

    def test_admin_diagnostics_and_every_download_require_session_and_allowlisted_data(self):
        journal = DiagnosticJournal(self.directory / "logs", "server")
        self.addCleanup(journal.close)
        app = self.application(journal)
        self.assertEqual(local_admin_status(app), ("setup", None))
        password = "fixture-test-secret-password"
        save_admin_password(app, password, setup=True)
        self.assertEqual(local_admin_status(app), ("reset", "admin"))
        stream = journal.handler.stream
        stream.write('{"password":"fixture-password","token":"fixture-token","cookie":"fixture-cookie"}\n')
        stream.write('{"time":"2026-12-05T00:00:00.000+00:00","version":"1.0.0-light.1","component":"server","event":"server_ready","kind":"fixture-secret"}\n')
        journal.close()
        journal = DiagnosticJournal(journal.directory, "server")
        self.addCleanup(journal.close)
        app.extensions["diagnostics"] = journal
        journal.record("server_start_failed", "port_unavailable", 10048)
        try:
            raise RuntimeError("fixture-exception-local-and-request-secret")
        except RuntimeError as error:
            journal.record("request_failed", "unexpected", error=error)
        report = next(item for item in overview(journal.directory)["reports"] if item["latest"]["event"] == "server_start_failed")
        report_id = report["id"]
        paths = ["/admin/diagnostics", "/admin/diagnostics?section=reports", f"/admin/diagnostics/reports/{report_id}"]
        downloads = "/admin/diagnostics/download/"
        exports = [
            ("all", {"logs.jsonl", "reports.json", "displays.json"}),
            ("logs", {"logs.jsonl"}),
            ("logs?filtered=1&event=server_start_failed", {"logs.jsonl"}),
            ("reports", {"reports.json"}),
            ("reports?filtered=1&event=server_start_failed", {"reports.json"}),
            (f"report?id={report_id}", {"reports.json"}),
        ]
        client = app.test_client()
        for path in paths + [downloads + key for key, _ in exports]:
            self.assertEqual(client.get(path).status_code, 302)
        self.assertEqual(client.get("/admin/login").status_code, 200)
        with client.session_transaction() as session:
            token = session["csrf_token"]
        self.assertEqual(client.post("/admin/login", data={
            "username": "admin", "password": password, "csrf_token": token,
        }).status_code, 302)
        for path in paths:
            page = client.get(path)
            self.assertEqual(page.status_code, 200)
            self.assertNotIn(b"fixture-", page.data)
        for key, required in exports:
            response = client.get(downloads + key)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            with ZipFile(io.BytesIO(response.data)) as archive:
                self.assertIsNone(archive.testzip())
                names = set(archive.namelist())
                self.assertTrue({"README.txt", "summary.json"} | required <= names)
                self.assertTrue(all(name.endswith((".json", ".jsonl", ".txt")) for name in names))
                self.assertNotIn(b"fixture-", b"".join(archive.read(name) for name in names))
                self.assertTrue(json.loads(archive.read("summary.json"))["issues"])
                if "filtered" in key and "logs.jsonl" in names:
                    self.assertEqual([json.loads(line)["event"] for line in archive.read("logs.jsonl").splitlines()],
                                     ["server_start_failed"])
                if "filtered" in key and "reports.json" in names:
                    self.assertEqual([row["id"] for row in json.loads(archive.read("reports.json"))], [report_id])
        self.assertEqual(client.get(downloads + "report?id=" + "a" * 32).status_code, 404)
        with client.session_transaction() as session:
            token = session["csrf_token"]
        self.assertEqual(client.post("/admin/logout", data={"csrf_token": token}).status_code, 302)
        for path in paths + [downloads + key for key, _ in exports]:
            self.assertEqual(client.get(path).status_code, 302)

    def test_export_reader_shares_rotation_and_reports_missing_store(self):
        directory = self.directory / "logs"
        journal = DiagnosticJournal(directory, "launcher", limit=600)
        self.addCleanup(journal.close)
        journal.record("launcher_started")
        with open_log(directory / "launcher.log") as reader:
            for _ in range(14):
                journal.record("launcher_started")
            self.assertIn(b"launcher_started", reader.read())
        self.assertFalse(journal.unavailable)
        self.assertTrue((directory / "launcher.log.2").exists())
        (directory / "reports.sqlite").write_bytes(b"fixture-secret-invalid-store")
        data = overview(directory)
        with ZipFile(export_zip(data, "all", clean_filters({"query": "fixture-secret"}))) as archive:
            summary = json.loads(archive.read("summary.json"))
            self.assertTrue(summary["issues"])
            self.assertTrue(summary["search_applied"])
            self.assertNotIn(b"fixture-secret", archive.read("summary.json"))

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_background_exception_keeps_only_sanitized_location(self):
        from kiosk.launcher.window import Launcher

        launcher = Launcher.__new__(Launcher)
        launcher.notices = queue.Queue()
        launcher.background(lambda: validate_password("short"), Mock(), Mock())
        notice, _, error = launcher.notices.get(timeout=5)
        self.assertEqual(notice, "callback")
        self.assertIsNone(error.__traceback__)
        journal = DiagnosticJournal(self.directory / "logs", "launcher")
        self.addCleanup(journal.close)
        journal.record("ui_callback_failed", "invalid", error=error)
        report, = overview(journal.directory)["reports"]
        self.assertRegex(report["latest"]["location"], r"^kiosk/core/credentials\.py:[0-9]+$")
        self.assertEqual(report["latest"]["kind"], "ValueError")

    def test_display_state_and_failure_context_are_bounded_and_copied(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            instance = directory / "instance"
            journal = DiagnosticJournal(instance / "logs", "server")
            copy = DiagnosticJournal(instance / "logs", "launcher")
            try:
                app = create_app({
                    "BASE_DIR": directory, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
                    "PUBLIC_UPLOAD_DIR": directory / "public", "PRIVATE_UPLOAD_DIR": instance / "uploads", "TESTING": True,
                }, diagnostics=journal)
                client = app.test_client()
                for route in ("/kiosk/feed", "/tv"):
                    self.assertEqual(client.get(route).status_code, 200)
                with client.session_transaction() as session:
                    headers = {"X-CSRF-Token": session["csrf_token"]}
                route = "/api/display/diagnostics"
                view = {"screen": "kiosk", "post": 42, "position": 3, "total": 12, "slide": 2, "slides": 5}
                self.assertEqual(client.post(route, json={"view": view}).status_code, 403)
                for invalid in (
                    {"view": view, "error": ["image_failed"]}, {"view": {**view, "post": True}},
                    {"view": {**view, "slide": 6}}, {"view": {**view, "url": "fixture-secret"}},
                    {"view": view, "error": "fixture-secret"},
                ):
                    self.assertEqual(client.post(route, json=invalid, headers=headers).status_code, 400)
                self.assertEqual(client.post(route, json={"view": "x" * 512}, headers=headers).status_code, 413)
                with patch("kiosk.core.diagnostics.time.monotonic", return_value=1) as clock:
                    self.assertEqual(client.post(route, json={"view": view}, headers=headers).status_code, 204)
                    clock.return_value = 2
                    next_view = {**view, "slide": 3}
                    self.assertEqual(client.post(route, json={"view": next_view}, headers=headers).status_code, 204)
                    self.assertFalse((journal.directory / "server.log").read_bytes())
                    self.assertEqual(client.post(route, json={"view": view, "error": "image_failed"}, headers=headers).status_code, 204)
                summary = copy.summary()
                self.assertIn("пост 42 · 3 из 12 · слайд 3 из 5", summary)
                self.assertIn("display_image_failed", summary)
                self.assertIn('"slide":2', summary)
                self.assertNotIn("fixture-secret", summary)
                self.assertEqual(len(list(journal.directory.glob("view-*"))), 1)
                self.assertEqual(client.get("/static/uploads/view-kiosk.json").status_code, 404)
            finally:
                copy.close()
                journal.close()

    def test_rotation_persistence_writer_lease_and_copy_allowlist(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            journal = DiagnosticJournal(directory, "launcher", limit=420)
            occupied = Mock()
            contender = DiagnosticJournal(directory, "launcher", occupied)
            try:
                occupied.assert_called_once_with()
                self.assertIsNone(contender.handler)
                for code in range(24):
                    journal.record("server_exited", "unexpected", code)
            finally:
                contender.close()
                journal.close()
            logs = sorted(directory.glob("launcher.log*"))
            self.assertEqual(len(logs), 3)
            self.assertTrue(all(path.stat().st_size <= 420 for path in logs))
            with (directory / "server.log").open("w", encoding="utf-8") as file:
                file.write('{"password":"fixture-password","token":"fixture-token"}\n')
                file.write('{"time":"2026-12-05T00:00:00.000+00:00","version":"1.0.0-light.1","component":"server","event":"fixture-secret","event":"server_ready"}\n')
            restarted = DiagnosticJournal(directory, "launcher", limit=420)
            try:
                restarted.record("settings_read_failed", "fixture-cookie")
                summary = restarted.summary()
                self.assertIn(BUILD_VERSION, summary)
                self.assertIn("server_exited", summary)
                self.assertNotIn("fixture-", summary)
            finally:
                restarted.close()

    def test_log_destination_and_disk_full_failures_are_reported_once(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            unavailable = Mock()
            blocker = directory / "file"
            blocker.touch()
            journal = DiagnosticJournal(blocker, "launcher", unavailable)
            journal.record("launcher_started")
            journal.record("server_stopped")
            unavailable.assert_called_once()
            self.assertIn("server_stopped", journal.summary())
            unavailable.reset_mock()
            journal = DiagnosticJournal(directory / "logs", "launcher", unavailable)
            try:
                with patch.object(journal.handler.stream, "write", side_effect=OSError(errno.ENOSPC, "fixture-password")):
                    journal.record("server_ready")
                    journal.record("server_stopped")
                unavailable.assert_called_once()
                self.assertIn("server_ready", journal.summary())
                self.assertNotIn("fixture-password", journal.summary())
            finally:
                journal.close()

    def test_repeated_failures_are_aggregated(self):
        with tempfile.TemporaryDirectory() as temporary:
            journal = DiagnosticJournal(Path(temporary), "server")
            try:
                for _ in range(5):
                    journal.record("database_failed", "busy", 5)
                summary = journal.summary().splitlines()[1:]
                rows = [json.loads(line) for line in summary]
                self.assertEqual(len(rows), 2)
                self.assertEqual([row["count"] for row in rows if "count" in row], [4])
            finally:
                journal.close()

    def test_worker_lifecycle_with_log_failure_and_unexpected_exit(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            instance = base / "instance"
            instance.mkdir()
            log_directory = instance / "logs"
            log_directory.touch()
            notices = queue.Queue()
            journal = DiagnosticJournal(base / "supervisor", "launcher")
            server = ServerProcess(notices, journal)
            children = []

            def spawn(host, port):
                token = "fixture-worker-token"
                child = subprocess.Popen(
                    [sys.executable, "-c", WORKER_SCRIPT, str(base), host, str(port)],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    env={**os.environ, WORKER_TOKEN: token},
                )
                children.append(child)
                return child, token

            pending = {}

            def wait_for(event):
                if event in pending:
                    return pending.pop(event)
                deadline = time.monotonic() + 22
                while True:
                    notice = notices.get(timeout=max(0.01, deadline - time.monotonic()))
                    if notice[0] == event:
                        return notice
                    pending[notice[0]] = notice

            try:
                with patch.object(server, "spawn", side_effect=spawn):
                    with socket.socket() as reservation:
                        reservation.bind(("127.0.0.1", 0))
                        port = reservation.getsockname()[1]
                    settings = Settings(host="127.0.0.1", port=port, auto_kiosk=False)
                    self.assertTrue(server.start(settings))
                    wait_for("journal_unavailable")
                    wait_for("running")
                    server.stop()
                    wait_for("stopped")
                    server.thread.join(5)
                    with socket.socket() as released:
                        released.bind(("127.0.0.1", port))
                        released.listen()
                        self.assertTrue(server.start(settings))
                        wait_for("journal_unavailable")
                        wait_for("server_error")
                        server.thread.join(5)
                    log_directory.unlink()
                    self.assertTrue(server.start(settings))
                    wait_for("running")
                    children[-1].terminate()
                    wait_for("server_error")
                    server.thread.join(5)
                summary = journal.summary()
                for event in ("server_ready", "server_stopped", "port_unavailable", "server_exited"):
                    self.assertIn(event, summary)
                self.assertNotIn("fixture-worker-token", summary)
                self.assertTrue((log_directory / "server.log").is_file())
            finally:
                for child in children:
                    if child.poll() is None:
                        child.terminate()
                        child.wait(timeout=5)
                journal.close()

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_launcher_logs_queue_and_browser_failures_and_copies_while_stopped(self):
        from kiosk.launcher.window import BrowserLaunchError, Launcher

        with tempfile.TemporaryDirectory() as temporary:
            launcher = Launcher.__new__(Launcher)
            launcher.journal = DiagnosticJournal(Path(temporary), "launcher")
            launcher.notices = queue.Queue()
            launcher.root = Mock()
            launcher.browser = Mock()
            launcher.state = "running"
            launcher.bind = ("127.0.0.1", 5001)
            launcher.opening_browser = False
            launcher.countdown = None
            launcher.closed = False
            launcher.settings = Settings(browser="chrome")
            launcher.feedback = Mock()
            launcher.show_problem = launcher.show = launcher.clear_problem = launcher.update_timer = launcher.tabs = Mock()
            launcher.dashboard = Mock()
            launcher.server_notice = Mock()
            launcher.notices.put(("action", Mock(side_effect=RuntimeError("fixture-cookie"))))
            launcher.notices.put(("stopped",))
            launcher.poll()
            launcher.server_notice.assert_called_once_with("stopped")

            def run_browser(_operation, _success, failure):
                failure(BrowserLaunchError("fixture-browser-secret", "browser_unavailable"))

            launcher.background = run_browser
            try:
                launcher.open_kiosk()
                launcher.state = "stopped"
                launcher.copy_diagnostics()
                summary = launcher.root.clipboard_append.call_args.args[0]
                self.assertIn("ui_callback_failed", summary)
                self.assertIn("browser_unavailable", summary)
                self.assertNotIn("fixture-", summary)
            finally:
                launcher.journal.close()
