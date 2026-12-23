import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kiosk.updates.storage import write
from kiosk.windows_client.supervision import DELAYS, STABLE, ServiceWatch, configured_server, supervise


class SupervisorTests(unittest.TestCase):
    def test_child_process_crash_restart_and_deliberate_stop(self):
        starts, waits, errors = [], [], []

        def start():
            starts.append(len(starts))
            return subprocess.run([sys.executable, "-B", "-c", f"raise SystemExit({int(len(starts) < 3)})"],
                                  check=False, timeout=15).returncode

        self.assertEqual(supervise(start, lambda: "en", errors.append, sleep=waits.append), 0)
        self.assertEqual((starts, waits, errors), ([0, 1, 2], [5, 15], []))

    def test_restart_limit_and_reset_after_stable_use(self):
        errors, waits = [], []
        clock = iter([0, 1, 2, STABLE + 2, 0, 1, 0, 1, 0, 1])
        code = supervise(lambda: 79, lambda: "de", errors.append, sleep=waits.append, clock=lambda: next(clock))
        self.assertEqual((code, waits), (79, [5, *DELAYS]))
        self.assertEqual(len(errors), 1)
        self.assertIn("79", errors[0])

    def test_unconfigured_portable_and_clean_shutdown_never_retry(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            settings = path / "ScreenAxisData" / "screen.json"
            settings.parent.mkdir()
            self.assertIsNone(configured_server(path))
            write(settings, {"role": "portable", "language": "en"})
            self.assertEqual(supervise(lambda: 3, lambda: configured_server(path), self.fail, sleep=self.fail), 3)
            for role in ("server", "combined"):
                write(settings, {"role": role, "language": "ru"})
                self.assertEqual(configured_server(path), "ru")
                self.assertEqual(supervise(lambda: 0, lambda: configured_server(path), self.fail, sleep=self.fail), 0)

    def watch(self, server):
        task = lambda start, then: then(start())
        self.now = 0
        site = SimpleNamespace(server=server, address=("127.0.0.1", server.port))
        window = SimpleNamespace(root=Mock(), closing=False, working=False, task=task, language="en",
                                 desktop=SimpleNamespace(site=site), show=Mock())
        return ServiceWatch(window, clock=lambda: self.now)

    def test_three_failed_listener_restarts_explain_cause_and_quit_cancels_pending(self):
        server = Mock(interrupted=True, port=1234)
        server.start.side_effect = PermissionError()
        watch = self.watch(server)
        with patch("kiosk.windows_client.supervision.messagebox.showerror") as report:
            for self.now in range(90):
                watch.poll()
        self.assertEqual(server.start.call_count, 3)
        report.assert_called_once()
        self.assertIn("PermissionError", report.call_args.args[1])
        self.assertIsNone(watch.site.address)
        watch = self.watch(server)
        watch.poll()
        watch.window.closing = True
        self.now = 12
        watch.poll()
        self.assertEqual(server.start.call_count, 3)

    @unittest.skipUnless(os.name == "nt", "Device identities require Windows DPAPI")
    def test_lost_listener_restarts_once_and_keeps_the_approved_client(self):
        from tests.test_device_transport import TransportTests

        TransportTests.setUpClass()
        self.addCleanup(TransportTests.doClassCleanups)
        live = TransportTests()
        self.addCleanup(live.doCleanups)
        live.setUp()
        approved = live.pair()
        server = live.server
        watch = self.watch(server)
        server._listener.stop()
        server._thread.join(10)
        self.assertTrue(server.interrupted)
        watch.poll()
        self.now = 4
        watch.poll()
        self.assertEqual(watch.attempts, 0)
        self.now = 5
        watch.poll()
        self.assertEqual(live.client.status()["device_id"], approved["device_id"])
        self.assertEqual(watch.attempts, 1)
        server.stop()
        self.now = 40
        watch.poll()
        self.assertIsNone(watch.due)
        self.assertIsNone(server.port)
