import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask
from werkzeug.test import Client

from kiosk.launcher.service import PROBE_HEADER, identify_probe, managed_listener
from kiosk.launcher.settings import Settings, SettingsFile


class LauncherTests(unittest.TestCase):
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
            replacement = Settings(host="127.0.0.1", port=51491, auto_kiosk=False, delay=34, browser="chrome")
            store.save(replacement)
            with patch("kiosk.launcher.settings.available_browsers", return_value={}):
                self.assertEqual(store.load(), replacement)
            for invalid in ({"host": "http://localhost"}, {"port": 0}, {"delay": -1},
                            {"browser": "unknown"}, {"auto_kiosk": "false"}):
                with self.subTest(settings=invalid), self.assertRaises(ValueError):
                    Settings(**invalid)


if __name__ == "__main__":
    unittest.main()
