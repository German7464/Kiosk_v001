from tests.browser_client import browser_client
import sqlite3
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from kiosk.app import create_app
from kiosk.core.security import load_session_key
from kiosk.core.credentials import save_admin_password
from werkzeug.security import generate_password_hash


class SessionSecurityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def config(self, name='installation'):
        root = self.root / name
        return {'TESTING': True, 'BASE_DIR': root, 'INSTANCE_DIR': root / 'instance',
                'DATABASE_PATH': root / 'instance/kiosk.sqlite',
                'PRIVATE_UPLOAD_DIR': root / 'instance/uploads',
                'PUBLIC_UPLOAD_DIR': root / 'static/uploads', 'STATIC_FOLDER': root / 'static'}

    def test_key_persistence_and_installation_isolation(self):
        first = load_session_key(self.root / 'first')
        self.assertEqual(len(first), 64)
        self.assertEqual(first, load_session_key(self.root / 'first'))
        self.assertNotEqual(first, load_session_key(self.root / 'second'))

    def test_concurrent_process_initialization(self):
        with ProcessPoolExecutor(max_workers=4) as pool:
            keys = list(pool.map(load_session_key, [self.root] * 12))
        self.assertEqual(len(set(keys)), 1)
        self.assertEqual(list(self.root.iterdir()), [self.root / 'session.key'])

    def test_explicit_key_and_debug_default(self):
        config = self.config()
        app = create_app({**config, 'SECRET_KEY': 'explicit-test-key'})
        self.assertFalse(app.debug)
        self.assertFalse((config['INSTANCE_DIR'] / 'session.key').exists())
        with self.assertRaises(RuntimeError):
            create_app({**config, 'SECRET_KEY': ''})

    def test_invalid_keys_are_preserved_and_errors_are_sanitized(self):
        path = self.root / 'session.key'
        for content in (b'', b'private-invalid-value', b'\xff' * 64, b'a' * 63, b'a' * 65):
            path.write_bytes(content)
            with self.assertRaises(RuntimeError) as caught:
                load_session_key(self.root)
            self.assertNotIn('private-invalid-value', str(caught.exception))
            self.assertEqual(path.read_bytes(), content)

    def test_io_failures_stop_startup(self):
        for target in ('pathlib.Path.read_bytes', 'tempfile.NamedTemporaryFile', 'os.link', 'os.fsync'):
            with self.subTest(target=target), patch(target, side_effect=PermissionError('private-secret')):
                with self.assertRaises(RuntimeError) as caught:
                    load_session_key(self.root / target)
                self.assertNotIn('private-secret', str(caught.exception))
        self.assertFalse((self.root / 'session.key').exists())

    def test_session_survives_restart_and_public_routes(self):
        config = self.config()
        app = create_app(config)
        save_admin_password(app, "session-test-password", setup=True)
        client = browser_client(app)
        statuses = {path: client.get(path).status_code for path in
                    ('/kiosk', '/kiosk/feed', '/tv', '/preview', '/admin/login',
                     '/api/version', '/api/events', '/api/tags')}
        self.assertEqual(set(statuses.values()), {200})
        self.assertEqual(client.get('/admin').status_code, 302)
        self.assertEqual(client.post('/admin/login', data={'username': 'admin', 'password': 'session-test-password'}).status_code, 302)
        cookie = client.get_cookie('session')
        restarted = browser_client(create_app(config))
        restarted.set_cookie('session', cookie.value)
        self.assertEqual(restarted.get('/admin').status_code, 200)
        print('Flask routes:', statuses, '/admin: 302 before login, 200 after restart')

    def test_mvp_database_copy_is_unchanged(self):
        source = self.config('mvp')
        create_app({**source, 'SECRET_KEY': 'dev'})
        with closing(sqlite3.connect(source['DATABASE_PATH'])) as database:
            database.execute("INSERT INTO users (username, password_hash, created_at, updated_at) VALUES (?, ?, 'old', 'old')", ('admin', generate_password_hash('admin')))
            database.execute("INSERT INTO events (title, image_original, image_kiosk, image_tv, image_thumb, created_at, updated_at) VALUES ('Preserved', 'instance/uploads/original.png', '/static/uploads/kiosk.jpg', '/static/uploads/tv.jpg', '/static/uploads/thumb.jpg', 'old', 'old')")
            database.execute("INSERT INTO tags (name, created_at, updated_at) VALUES ('Preserved tag', 'old', 'old')")
            database.execute('INSERT INTO event_tags VALUES (1, 1)')
            database.commit()
            before = list(database.iterdump())
            destination = self.config('upgraded')
            destination['INSTANCE_DIR'].mkdir(parents=True)
            with closing(sqlite3.connect(destination['DATABASE_PATH'])) as copied:
                database.backup(copied)
        create_app(destination)
        with closing(sqlite3.connect(destination['DATABASE_PATH'])) as database:
            self.assertEqual(before, list(database.iterdump()))

    def test_logout_revokes_copied_cookie_and_status_does_not_extend_idle_timeout(self):
        app = create_app(self.config())
        save_admin_password(app, "session-test-password", setup=True)
        operator = browser_client(app)
        other = browser_client(app)
        login = {"username": "admin", "password": "session-test-password"}
        with patch("kiosk.core.security.time", return_value=100000):
            self.assertEqual(operator.post("/admin/login", data=login).status_code, 302)
            other.set_cookie("session", operator.get_cookie("session").value)
            self.assertEqual(operator.post("/admin/logout", data={"destination": "/tv"},
                                           headers={"Accept": "application/json"}).status_code, 204)
            self.assertEqual(other.get("/admin").status_code, 302)
            self.assertEqual(operator.post("/admin/login", data=login).status_code, 302)
        with patch("kiosk.core.security.time", return_value=101799):
            self.assertEqual(operator.get("/admin/update/status").status_code, 200)
        with patch("kiosk.core.security.time", return_value=101800):
            expired = operator.get("/admin/update/status", headers={"Accept": "application/json"})
            self.assertEqual(expired.status_code, 401)
            self.assertEqual(operator.get("/admin").status_code, 302)


if __name__ == '__main__':
    unittest.main()
