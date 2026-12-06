import os
import tempfile
import threading
import unittest
from pathlib import Path
from wsgiref.util import setup_testing_defaults

from kiosk.updates.maintenance import ACK_PATH, Maintenance
from kiosk.updates.paths import check_target, path_error
from kiosk.updates.operations import Cancelled, Update
from kiosk.updates.platform import check_read_access, deny_running_executables, read_control_byte
from kiosk.updates.storage import Installation, UpdateError, load, write


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.installation = Installation(Path(area.name))
        for folder in (self.installation.state, self.installation.state / "requests"):
            folder.mkdir()
        self.slot = "a" * 32
        self.operation = "b" * 32
        self.editor = "c" * 32
        self.gate = Maintenance(self.installation, self.slot)
        self.signal = self.installation.request(self.operation).with_suffix(".drain")

    def write_state(self, state, prepared=True):
        write(self.installation.intent, {"id": self.operation, "previous": self.slot})
        write(self.installation.history, {"id": self.operation, "state": state, "prepared_admin": prepared})

    def request(self, wsgi, method, path, accept="application/json"):
        environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "HTTP_ACCEPT": accept}
        setup_testing_defaults(environ)
        response = []
        body = b"".join(wsgi(environ, lambda status, headers: response.append((status, dict(headers)))))
        return *response[0], body

    def test_prepare_drain_rejects_late_requests_and_waits_for_confirmed_write(self):
        self.write_state("checking")
        self.gate.poll()
        self.assertTrue(self.gate.status(self.editor)["ready"])
        self.write_state("stop_requested")
        self.gate.poll()
        self.assertEqual(self.gate.status(self.editor)["state"], "preparing")
        self.gate.acknowledge(self.operation, self.editor, True)
        self.gate.status(self.editor)
        finished = threading.Event()
        entered = threading.Event()

        def application(environ, start_response):
            if environ["PATH_INFO"] == "/already-admitted":
                entered.set()
                finished.wait(2)
            start_response("200 OK", [])
            return [b"completed"]

        served = self.gate.wrap(application)
        response = []
        writer = threading.Thread(target=lambda: response.append(self.request(served, "POST", "/already-admitted")))
        writer.start()
        try:
            self.assertTrue(entered.wait(2))
            self.gate.started -= 5
            self.gate.poll()
            self.assertFalse(self.signal.exists())
            for path in ("/admin/settings", "/admin/posts/0/draft", "/admin/posts/0/publish"):
                status, headers, body = self.request(served, "POST", path)
                self.assertEqual(status, "503 Service Unavailable")
                self.assertEqual(headers["X-Kiosk-Update"], self.operation)
                self.assertIn(b"maintenance", body)
            self.assertIn(b"Update in progress", self.request(served, "POST", "/admin/settings", "text/html")[2])
            self.assertEqual(self.request(served, "GET", "/admin/update/status")[0], "200 OK")
            self.assertEqual(self.request(served, "POST", ACK_PATH)[0], "200 OK")
        finally:
            finished.set()
            writer.join(3)
        self.assertEqual(response[0][0], "200 OK")
        self.gate.poll()
        self.assertEqual(load(self.signal)["result"], "ready")
        self.write_state("installed")
        self.gate.poll()
        self.assertEqual(self.gate.status(None), {"id": self.operation, "state": "installed", "ready": True})

    def test_failed_or_stalled_browser_and_admitted_save_leave_server_writable(self):
        for scenario in ("editor_backup_failed", "editor_backup_timeout", "accepted_write_timeout"):
            with self.subTest(scenario=scenario):
                self.gate = Maintenance(self.installation, self.slot)
                self.write_state("stop_requested")
                self.gate.status(self.editor)
                self.gate.poll()
                if scenario == "editor_backup_failed":
                    self.gate.acknowledge(self.operation, self.editor, False)
                elif scenario == "editor_backup_timeout":
                    self.gate.started -= 20
                    self.gate.poll()
                else:
                    self.gate.acknowledge(self.operation, self.editor, True)
                    self.gate.started -= 5
                    self.gate.active = 1
                    self.gate.poll()
                    self.gate.deadline -= 22
                    self.gate.poll()
                    self.assertEqual(self.gate.active, 1)
                self.assertEqual(load(self.signal)["result"], scenario)
                self.write_state("failed")
                self.gate.poll()
                self.assertTrue(self.gate.status(None)["ready"])

    def test_legacy_projection_reports_long_path_separately_from_missing_and_busy(self):
        with self.assertRaisesRegex(UpdateError, "windows_path_limit"):
            check_target(self.installation.root, Path("x" * 225) / "nested.yml", True)
        missing = FileNotFoundError()
        missing.winerror = 3
        missing.filename = str(self.installation.root / ("x" * 240))
        self.assertIsNone(path_error(missing))
        busy = PermissionError()
        busy.winerror = 32
        self.assertEqual(path_error(busy), "update_file_busy")

    @unittest.skipUnless(os.name == "nt", "Windows sharing semantics")
    def test_preflight_read_detects_a_real_windows_sharing_violation(self):
        path = self.installation.state / "shared-file"
        path.touch()
        with deny_running_executables([path]):
            with self.assertRaises(PermissionError) as problem:
                check_read_access(path)
        self.assertEqual(path_error(problem.exception), "update_file_busy")
        check_read_access(path)

    def test_cancel_does_not_wait_for_a_launcher_with_an_open_pipe(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb", buffering=0) as control, os.fdopen(writer, "wb", buffering=0) as launcher:
            self.assertIsNone(read_control_byte(control))
            operation = Update(self.installation, self.operation, control)
            operation.cancel_path.touch()
            with self.assertRaises(Cancelled):
                operation.wait_for_launcher()
            launcher.write(b"S")
            with self.assertRaises(Cancelled):
                operation.wait_for_launcher()
            self.assertTrue(operation.left)
