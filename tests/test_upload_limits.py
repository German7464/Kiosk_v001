import http.client
import io
import socket
import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import Future
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import RequestEntityTooLarge
from flask.testing import FlaskClient

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.core.images import process_event_image
from kiosk.server import create_kiosk_server, create_managed_server, run_waitress, run_waitress_with_launcher
from tests.browser_client import browser_client


class UploadLimitTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.config = {'TESTING': True, 'SECRET_KEY': 'upload-test', 'BASE_DIR': self.root, 'INSTANCE_DIR': self.root / 'instance', 'DATABASE_PATH': self.root / 'instance/db.sqlite', 'PRIVATE_UPLOAD_DIR': self.root / 'instance/uploads', 'PUBLIC_UPLOAD_DIR': self.root / 'static/uploads', 'STATIC_FOLDER': self.root / 'static'}
        self.app = create_app(self.config)
        save_admin_password(self.app, 'upload-test-password', setup=True)
        self.client = browser_client(self.app)
        self.assertEqual(self.client.post('/admin/login', data={'username': 'admin', 'password': 'upload-test-password'}).status_code, 302)

    def png(self, size=(10, 10)):
        output = io.BytesIO()
        Image.new('RGB', size, 'blue').save(output, 'PNG')
        return output.getvalue()

    def snapshot(self):
        with closing(sqlite3.connect(self.config['DATABASE_PATH'])) as database:
            dump = list(database.iterdump())
        files = {str(p.relative_to(self.root)): p.read_bytes() for directory in ('instance/uploads', 'static/uploads') for p in (self.root / directory).rglob('*') if p.is_file()}
        return dump, files

    def upload(self, data, path='/admin/posts/create'):
        field = 'site_icon' if path == '/admin/settings' else 'event_image'
        return self.client.post(path, data={'title': 'Test', field: (io.BytesIO(data), 'photo.png')})

    def test_file_and_pixel_boundaries_and_preservation(self):
        from kiosk.core.security import time

        self.enterContext(patch("kiosk.core.security.time", return_value=time()))
        data = self.png()
        self.app.config.update(MAX_UPLOAD_FILE_BYTES=len(data), MAX_IMAGE_PIXELS=100)
        self.assertEqual(self.upload(data).status_code, 302)
        before = self.snapshot()
        for path in ('/admin/posts/create', '/admin/posts/1/edit', '/admin/settings'):
            self.app.config['MAX_UPLOAD_FILE_BYTES'] = len(data)-1
            self.assertEqual(self.upload(data, path).status_code, 413)
            self.app.config['MAX_UPLOAD_FILE_BYTES'] = len(data)
            self.app.config['MAX_IMAGE_PIXELS'] = 99
            self.assertEqual(self.upload(data, path).status_code, 413)
            self.app.config['MAX_IMAGE_PIXELS'] = 100
            self.assertEqual(self.upload(b'broken', path).status_code, 400)
            self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.upload(data, '/admin/posts/1/edit').status_code, 302)
        self.assertEqual(self.upload(data, '/admin/settings').status_code, 302)

    def test_partial_output_cleanup(self):
        before = self.snapshot()
        def fail(source, target, size, **_transform):
            target.write_bytes(b'partial')
            raise OSError('simulated disk failure')
        with patch('kiosk.core.images.save_optimized_image', side_effect=fail):
            with self.assertRaises(OSError):
                self.upload(self.png())
        self.assertEqual(self.snapshot(), before)

    def test_request_and_field_exact_boundaries(self):
        token = self.client.get('/kiosk').get_data(as_text=True).split('name="csrf-token" content="')[1].split('"')[0]
        raw = FlaskClient(self.app)
        with self.client.session_transaction() as source, raw.session_transaction() as target:
            target.update(source)
        self.app.config['MAX_CONTENT_LENGTH'] = 64
        self.assertEqual(raw.post('/admin/fullscreen/validate', data=b' '*64, content_type='application/json', headers={'X-CSRF-Token': token}).status_code, 400)
        self.assertEqual(raw.post('/admin/fullscreen/validate', data=b' '*65, content_type='application/json', headers={'X-CSRF-Token': token}).status_code, 413)
        self.app.config['MAX_CONTENT_LENGTH'] = 20000
        self.app.config['MAX_FORM_MEMORY_SIZE'] = 256
        self.assertEqual(self.client.post('/admin/tags/create', data={'name': 'x'*256}).status_code, 302)
        before = self.snapshot()
        self.assertEqual(self.client.post('/admin/tags/create', data={'name': 'x'*257}).status_code, 413)
        self.assertEqual(self.snapshot(), before)

    def test_icon_partial_output_and_truncated_decode_cleanup(self):
        self.assertEqual(self.upload(self.png(), '/admin/settings').status_code, 302)
        before = self.snapshot()
        def fail(source, target):
            target.write_bytes(b'partial icon')
            raise OSError('simulated icon failure')
        with patch('kiosk.core.images.save_optimized_icon', side_effect=fail):
            with self.assertRaises(OSError):
                self.upload(self.png(), '/admin/settings')
        self.assertEqual(self.snapshot(), before)
        data = self.png((100, 100))
        self.assertEqual(self.upload(data[:len(data)//2]).status_code, 400)
        self.assertEqual(self.snapshot(), before)

    def test_logo_crop_reuses_original_and_preserves_alpha(self):
        source = Image.new("RGBA", (80, 40), (0, 0, 0, 0))
        source.paste((50, 86, 220, 95), (40, 0, 80, 40))
        original = io.BytesIO()
        source.save(original, "PNG")
        original_bytes = original.getvalue()
        path = "/admin/settings"
        original_url = path + "/logo/original"
        self.assertEqual(browser_client(self.app).get(original_url).status_code, 302)
        self.assertEqual(self.client.get(original_url).status_code, 404)
        uploaded = self.client.post(path, data={"site_icon": (io.BytesIO(original_bytes), "wide.png"),
                                                "site_icon_crop": "[500,0,500,1000]"})
        self.assertEqual(uploaded.status_code, 302)
        self.assertTrue(uploaded.location.endswith("#system-settings-result"))
        confirmed = self.client.get(uploaded.location).data
        self.assertEqual(confirmed.count(b'id="system-settings-result"'), 1)
        self.assertNotIn(b'data-flash-message', confirmed)
        self.assertNotIn(b'id="system-settings-result"', self.client.get(path).data)
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as database:
            settings = dict(database.execute("SELECT key, value FROM settings"))
        with Image.open(self.root / "static" / settings["site_icon"].removeprefix("/static/")) as cropped:
            self.assertEqual((cropped.size, cropped.getpixel((0, 0))[3]), ((256, 256), 95))
        response = self.client.get(original_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        with Image.open(io.BytesIO(response.data)) as preview:
            self.assertEqual(preview.size, (80, 40))
        original_path = self.root / settings["site_icon_original"]
        before = self.snapshot()
        for value, base, expected in (("[0,0,2000,1000]", settings["site_icon"], 400),
                                      ("[0,0,500,1000]", "", 409)):
            rejected = self.client.post(path, data={"site_icon_crop": value, "site_icon_base": base,
                                                    "site_title": "Unsaved title"})
            self.assertEqual(rejected.status_code, expected)
            self.assertIn(b'id="settings-logo-error" data-logo-error role="alert"', rejected.data)
            self.assertIn(b'data-settings-result tabindex="-1"', rejected.data)
            self.assertIn(b'Unsaved title', rejected.data)
            self.assertIn(settings["site_icon"].encode(), rejected.data)
            self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.client.post(path, data={"site_icon_crop": "[0,0,500,1000]",
                                                      "site_icon_base": settings["site_icon"]}).status_code, 302)
        self.assertEqual(original_path.read_bytes(), original_bytes)
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as database:
            recropped_url = database.execute("SELECT value FROM settings WHERE key='site_icon'").fetchone()[0]
        with Image.open(self.root / "static" / recropped_url.removeprefix("/static/")) as recropped:
            self.assertEqual(recropped.getpixel((0, 0))[3], 0)
        self.assertIn(recropped_url, self.client.get("/kiosk").get_data(as_text=True))

    def test_old_logo_without_original_can_be_cropped(self):
        self.assertEqual(self.upload(self.png((40, 30)), "/admin/settings").status_code, 302)
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as database:
            settings = dict(database.execute("SELECT key, value FROM settings"))
            database.execute("DELETE FROM settings WHERE key='site_icon_original'")
            database.commit()
        (self.root / settings["site_icon_original"]).unlink()
        old_image = (self.root / "static" / settings["site_icon"].removeprefix("/static/")).read_bytes()
        self.assertIn(settings["site_icon"], self.client.get("/kiosk").get_data(as_text=True))
        self.assertEqual(self.client.get("/admin/settings/logo/original").status_code, 200)
        self.assertEqual(self.client.post("/admin/settings", data={"site_icon_crop": "[0,0,500,1000]",
                                                                   "site_icon_base": settings["site_icon"]}).status_code, 302)
        with closing(sqlite3.connect(self.config["DATABASE_PATH"])) as database:
            restored = database.execute("SELECT value FROM settings WHERE key='site_icon_original'").fetchone()[0]
        self.assertEqual((self.root / restored).read_bytes(), old_image)

    def test_actual_stream_size_ignores_declared_length(self):
        before = self.snapshot()
        self.app.config['MAX_UPLOAD_FILE_BYTES'] = 4
        with self.app.app_context():
            with self.assertRaises(RequestEntityTooLarge):
                process_event_image(FileStorage(stream=io.BytesIO(b'12345'), filename='fake.png', content_length=1))
        self.assertEqual(self.snapshot(), before)

    def test_body_form_limits_and_json_error(self):
        self.app.config['MAX_CONTENT_LENGTH'] = 128
        before = self.snapshot()
        self.assertEqual(self.client.post('/admin/fullscreen/validate', json={'padding': 'x'*200}).status_code, 413)
        self.assertFalse(self.client.post('/admin/fullscreen/validate', json={'padding': 'x'*200}).json['success'])
        self.app.config['MAX_CONTENT_LENGTH'] = 20000
        self.app.config['MAX_FORM_PARTS'] = 2
        self.assertEqual(self.upload(self.png()).status_code, 302)
        before = self.snapshot()
        self.app.config['MAX_FORM_PARTS'] = 1
        self.assertEqual(self.upload(self.png()).status_code, 413)
        self.app.config['MAX_FORM_PARTS'] = 100
        self.app.config['MAX_FORM_MEMORY_SIZE'] = 256
        self.assertEqual(self.client.post('/admin/tags/create', data={'name': 'x'*257}).status_code, 413)
        self.assertEqual(self.snapshot(), before)

    def test_configuration_and_server_entrypoints(self):
        for name in ('MAX_CONTENT_LENGTH', 'MAX_UPLOAD_FILE_BYTES', 'MAX_IMAGE_PIXELS', 'MAX_FORM_MEMORY_SIZE', 'MAX_FORM_PARTS'):
            for invalid in (0, -1, None, True):
                with self.assertRaisesRegex(ValueError, name):
                    create_app({**self.config, name: invalid})
        with patch('kiosk.server.Config.INSTANCE_DIR', self.config['INSTANCE_DIR']), patch('kiosk.server.create_app', return_value=self.app), patch('kiosk.server.create_kiosk_server') as create_server:
            run_waitress(host='127.0.0.1', port=5000)
            self.assertEqual(create_server.call_args.args[0].config["MAX_CONTENT_LENGTH"], 20*1024*1024)
            create_server.return_value.run.assert_called_once_with()
        with patch('kiosk.server.local_server_is_ready', return_value=False), patch('kiosk.launcher.service.ServerProcess') as worker:
            def refuse(notices):
                worker.return_value.start.side_effect = lambda _: notices.put(("server_error", "Port unavailable"))
                return worker.return_value
            worker.side_effect = refuse
            with patch('kiosk.server.startup_launch_lines') as launch:
                self.assertEqual(run_waitress_with_launcher(host='127.0.0.1', port=5000), 1)
                launch.assert_not_called()

    @contextmanager
    def running_server(self, server, socket_map):
        exited = Future()

        def run():
            try:
                server.run()
            except BaseException as error:
                exited.set_exception(error)
            else:
                exited.set_result(None)

        def close():
            server.task_dispatcher.shutdown()
            server.asyncore.close_all(map=socket_map)

        with self.assertNoLogs("waitress", level="ERROR"):
            thread = threading.Thread(target=run, daemon=True)
            thread.start()
            try:
                yield server.effective_port
            finally:
                if not exited.done():
                    server.trigger.pull_trigger(close)
                thread.join(timeout=6)
                self.assertFalse(thread.is_alive())
                exited.result()
                self.assertFalse(socket_map)
                self.assertFalse(server.task_dispatcher.threads)

    def test_waitress_http_body_rejection(self):
        limit = 1024 * 1024
        self.app.config["MAX_CONTENT_LENGTH"] = limit
        socket_map = {}
        server = create_kiosk_server(self.app, socket_map, host="127.0.0.1", port=0)
        before = self.snapshot()
        with self.running_server(server, socket_map) as port:
            with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as connection:
                connection.request("POST", "/admin/posts/create", body=b"x" * (limit + 1))
                with connection.getresponse() as response:
                    self.assertEqual(response.status, 413)
                    self.assertIn(b"exceeds max_body", response.read())
                connection.request("GET", "/api/version")
                with connection.getresponse() as response:
                    self.assertEqual(response.status, 200)
                    response.read()
        self.assertEqual(self.snapshot(), before)

    def test_managed_waitress_rejects_oversize_before_continue(self):
        self.app.config["MAX_CONTENT_LENGTH"] = 256
        before = self.snapshot()
        socket_map = {}
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            server = create_managed_server(self.app, listener, socket_map)
            with self.running_server(server, socket_map) as port:
                with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
                    connection.sendall(
                        b"POST /admin/posts/create HTTP/1.1\r\nHost: localhost\r\n"
                        b"Content-Length: 257\r\nExpect: 100-continue\r\n\r\n"
                    )
                    with connection.makefile("rb") as response:
                        self.assertTrue(response.readline().startswith(b"HTTP/1.1 413 "))
                        self.assertIn(b"exceeds max_body", response.read())
        self.assertEqual(self.snapshot(), before)
