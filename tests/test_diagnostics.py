import errno
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from kiosk.app import create_app
from kiosk.core.diagnostics import BUILD_VERSION, DiagnosticJournal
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
