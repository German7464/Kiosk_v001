import os
import queue
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from flask import Flask
from werkzeug.test import Client

from kiosk.launcher.service import PROBE_HEADER, ServerProcess, identify_probe, managed_listener
from kiosk.launcher.settings import Settings, SettingsFile


class LauncherTests(unittest.TestCase):
    def test_pipe_close_failure_still_publishes_stopped(self):
        notices = queue.Queue()
        server = ServerProcess(notices)
        process = Mock()
        process.poll.return_value = 0
        process.stdin.close.side_effect = OSError("pipe")
        process.stdout.close.side_effect = OSError("pipe")
        with patch.object(server, "spawn", return_value=(process, "probe")), patch.object(server, "monitor", return_value=("stopped",)):
            server.supervise(Settings(host="127.0.0.1"))
        self.assertEqual(notices.get_nowait(), ("stopped",))

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_bad_callback_does_not_block_terminal_notice_or_next_poll(self):
        from kiosk.launcher.window import Launcher

        launcher = Launcher.__new__(Launcher)
        launcher.root = Mock()
        launcher.ui_error = Mock()
        launcher.server_notice = Mock()
        launcher.notices = queue.Queue()
        launcher.countdown = None
        launcher.closed = False
        launcher.notices.put(("callback", Mock(side_effect=RuntimeError("test")), None))
        launcher.notices.put(("stopped",))
        launcher.poll()
        launcher.ui_error.assert_called_once()
        launcher.server_notice.assert_called_once_with("stopped")
        launcher.root.after.assert_called_once_with(70, launcher.poll)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_damaged_preferences_require_save_and_explicit_start(self):
        from kiosk.launcher import window

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "launcher.json"
            path.write_text("{", encoding="utf-8")
            root = Mock()

            def widgets(launcher):
                launcher.preferences = Mock()
                launcher.access = Mock()

            with (
                patch.object(window.Config, "INSTANCE_DIR", path.parent),
                patch.object(window.tk, "StringVar", return_value=Mock()),
                patch.object(window.tk, "PhotoImage"),
                patch.object(window, "Tray"),
                patch.object(window, "DiagnosticJournal"),
                patch.object(window, "configure_style"),
                patch.object(window.Launcher, "build", widgets),
                patch.object(window.Launcher, "update_state"),
                patch.object(window.Launcher, "show_problem"),
                patch.object(window.Launcher, "clear_problem"),
                patch.object(window.Launcher, "cancel_countdown"),
                patch.object(window.ServerProcess, "start", return_value=True) as start,
            ):
                launcher = window.Launcher(root, "test")
                launcher.start_server()
                start.assert_not_called()
                self.assertEqual(path.read_text(encoding="utf-8"), "{")
                self.assertEqual(launcher.settings.host, "127.0.0.1")
                self.assertFalse(launcher.settings.auto_kiosk)
                self.assertNotIn((100, launcher.start_server), [call.args for call in root.after.call_args_list])
                launcher.save_settings(launcher.settings)
                start.assert_not_called()
                launcher.start_server()
                start.assert_called_once_with(launcher.settings)
    def test_existing_listener_survives_managed_bind_failure(self):
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", 0))
            foreign.listen()
            port = foreign.getsockname()[1]
            with self.assertRaises(OSError):
                managed_listener("127.0.0.1", port)
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                connection, _ = foreign.accept()
                connection.close()

    def test_health_probe_keeps_normal_api_response_and_checks_identity(self):
        app = Flask(__name__)
        app.add_url_rule("/api/version", endpoint="version", view_func=lambda: {"version": 1})
        app.add_url_rule("/kiosk", endpoint="kiosk", view_func=lambda: "kiosk")
        client = Client(identify_probe(app, "instance-token"))

        normal = client.get("/api/version")
        wrong = client.get("/api/version", headers={PROBE_HEADER: "different-token"})
        identified = client.get("/api/version", headers={PROBE_HEADER: "instance-token"})
        self.assertEqual(normal.get_json(), {"version": 1})
        self.assertEqual(normal.data, identified.data)
        self.assertNotIn(PROBE_HEADER, normal.headers)
        self.assertNotIn(PROBE_HEADER, wrong.headers)
        self.assertEqual(identified.headers[PROBE_HEADER], "instance-token")
        self.assertNotIn(PROBE_HEADER, client.get("/kiosk", headers={PROBE_HEADER: "instance-token"}).headers)

    def test_settings_defaults_persistence_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as temporary:
            store = SettingsFile(Path(temporary) / "instance" / "launcher.json")
            with patch("kiosk.launcher.settings.available_browsers", return_value={"edge": Path("msedge.exe")}):
                defaults = store.load()
            self.assertEqual(defaults, Settings(browser="edge"))
            store.path.parent.mkdir()
            store.path.write_text('{"browser":"chrome","auto_kiosk":false}', encoding="utf-8")
            self.assertEqual(store.load().startup_page, "/kiosk")
            replacement = Settings(host="127.0.0.1", port=51491, auto_kiosk=False, delay=34, browser="chrome",
                                   startup_page="/tv")
            store.save(replacement)
            with patch("kiosk.launcher.settings.available_browsers", return_value={}):
                self.assertEqual(store.load(), replacement)
            for invalid in ({"host": "http://localhost"}, {"port": 0}, {"delay": -1},
                            {"browser": "unknown"}, {"auto_kiosk": "false"}, {"startup_page": "/admin"}):
                with self.subTest(settings=invalid), self.assertRaises(ValueError):
                    Settings(**invalid)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_autostart_only_changes_countdown_destination(self):
        from kiosk.launcher.window import Launcher

        launcher = Launcher.__new__(Launcher)
        launcher.state = "running"
        launcher.bind = ("127.0.0.1", 51491)
        launcher.browser = Mock()
        launcher.clear_problem = Mock()
        launcher.update_timer = Mock()
        launcher.background = lambda task, ok, fail: ok(task())
        launcher.opening_browser = False
        for page in ("/kiosk", "/kiosk/feed", "/tv"):
            launcher.settings = Settings(browser="edge", startup_page=page)
            launcher.countdown = 1
            launcher.open_kiosk()
            launcher.browser.open.assert_called_with("edge", f"http://127.0.0.1:51491{page}", None,
                                                     fullscreen=page != "/tv", replace_display=True)
            self.assertIsNone(launcher.countdown)
        launcher.open_kiosk()
        launcher.browser.open.assert_called_with("edge", "http://127.0.0.1:51491/kiosk", None,
                                                 fullscreen=True, replace_display=False)

    @unittest.skipUnless(os.name == "nt", "Windows launcher")
    def test_show_password_masks_both_entries_when_leaving(self):
        from kiosk.launcher.panels import AccessPanel
        from kiosk.launcher.window import Launcher

        access = AccessPanel.__new__(AccessPanel)
        access._w = ".admin"
        access.entries = [Mock(), Mock()]
        access.password_visible = Mock()
        access.password_visible.get.return_value = True
        access.update_password_visibility()
        for entry in access.entries:
            entry.configure.assert_called_once_with(show="")
        access.password_visible.get.return_value = False
        launcher = Launcher.__new__(Launcher)
        launcher.access = access
        launcher.diagnostics = Mock()
        launcher.tabs = Mock()
        launcher.tabs.select.return_value = "settings"
        launcher.on_tab_changed(None)
        access.password_visible.set.assert_called_once_with(False)
        for entry in access.entries:
            entry.configure.assert_called_with(show="•")


if __name__ == "__main__":
    unittest.main()
