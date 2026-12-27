from tests.browser_client import browser_client
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from werkzeug.security import check_password_hash

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.core.media import IMAGE_KEYS, media_path, orphan_media
from kiosk.database import get_database, increase_content_version
from kiosk.features.api import routes as api_routes
from kiosk.server import active_urls, find_clientkiosk_executable, launch_clientkiosk, local_server_is_ready, reset_admin_password_command, startup_launch_lines, startup_message, run_waitress_with_launcher
from serve import parse_args


class MvpSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.test_root = Path(self.temporary_directory.name)
        self.instance_dir = self.test_root / "instance"
        self.static_dir = self.test_root / "static"
        self.app = create_app(
            {
                "TESTING": True,
                "BASE_DIR": self.test_root,
                "INSTANCE_DIR": self.instance_dir,
                "DATABASE_PATH": self.instance_dir / "kiosk.sqlite",
                "PRIVATE_UPLOAD_DIR": self.instance_dir / "uploads",
                "PUBLIC_UPLOAD_DIR": self.static_dir / "uploads",
                "STATIC_FOLDER": self.static_dir,
                "SECRET_KEY": "test",
            }
        )
        save_admin_password(self.app, "smoke-test-password", setup=True)
        self.client = browser_client(self.app)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def test_main_routes_and_authentication(self):
        expected_statuses = {
            "/kiosk": 200,
            "/kiosk/feed": 200,
            "/tv": 200,
            "/preview": 200,
            "/admin": 302,
            "/admin/login": 200,
            "/api/version": 200,
            "/api/display": 200,
            "/api/events": 200,
            "/api/tags": 200,
        }

        for path, expected_status in expected_statuses.items():
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, expected_status)

        wrong_login = self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "wrong"},
        )
        self.assertEqual(wrong_login.status_code, 401)

        login = self.login()
        self.assertEqual(login.status_code, 302)
        admin_response = self.client.get("/admin")
        self.assertEqual(admin_response.status_code, 200)
        for route in ("/kiosk", "/kiosk/feed", "/tv"):
            self.assertIn(f'href="{route}"', admin_response.text)
        self.assertNotIn('href="/preview"', admin_response.text)
        self.assertIn("data-repeat-post", self.client.get("/kiosk/feed").text)

        logout = self.client.post("/admin/logout")
        self.assertEqual(logout.status_code, 302)
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_tag_selection_is_idempotent_and_invalid_names_keep_the_list(self):
        self.login()
        headers = {"Accept": "application/json"}
        path = "/admin/tags/create"
        data = {"editor": "select", "name": "  Зал & <Клуб>  "}
        version = lambda: self.client.get("/api/version").json["content_version"]
        before = version()
        created = self.client.post(path, headers=headers, data=data)
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json["name"], "Зал & <Клуб>")
        self.assertEqual(self.client.post(path, headers=headers, data=data).json, created.json)
        self.assertEqual(self.client.post(path, data=data).status_code, 409)
        self.assertEqual(self.client.post(path, headers=headers, data={"editor": "select", "name": " "}).status_code, 400)
        invalid = self.client.post(path, data={"name": "   "})
        self.assertEqual(invalid.status_code, 400)
        self.assertIn("Зал &amp; &lt;Клуб&gt;", invalid.text)
        self.assertIn('aria-describedby="tag-error"', invalid.text)
        self.assertIn("data-remove-dialog", invalid.text)
        self.assertNotIn("Tag name is required.", invalid.text)
        self.assertEqual(version(), before + 1)

    def test_an_old_confirmation_cannot_remove_a_renamed_tag_or_changed_post(self):
        self.login()
        tag = self.create_tag("Music")
        post = self.create_event("Music workshop")
        self.assign_tag(post, tag)
        with self.app.app_context():
            db = get_database()
            tag_form = {"baseVersion": db.execute("SELECT updated_at FROM tags WHERE id=?", (tag,)).fetchone()[0]}
            post_form = {"baseVersion": db.execute("SELECT updated_at FROM events WHERE id=?", (post,)).fetchone()[0]}
        self.assertEqual(self.edit_tag(tag, "Workshop").status_code, 302)
        self.assertEqual(self.client.post(f"/admin/posts/{post}/toggle", data=post_form).status_code, 302)
        before = self.client.get("/api/version").json["content_version"]
        for action in ("delete", "edit"):
            result = self.client.post(f"/admin/tags/{tag}/{action}", data={**tag_form, "name": "Old copy"})
            self.assertEqual(result.status_code, 409)
            self.assertIn('href="/admin/tags"', result.text)
        for action in ("delete", "toggle"):
            result = self.client.post(f"/admin/posts/{post}/{action}", data=post_form)
            self.assertEqual(result.status_code, 409)
            self.assertIn('href="/admin/posts"', result.text)
        self.assertEqual(self.client.get("/api/version").json["content_version"], before)
        with self.app.app_context():
            db = get_database()
            self.assertEqual(db.execute("SELECT name FROM tags WHERE id=?", (tag,)).fetchone()[0], "Workshop")
            self.assertIsNotNone(db.execute("SELECT 1 FROM event_tags WHERE event_id=? AND tag_id=?", (post, tag)).fetchone())

    def test_post_form_and_feed_order_without_legacy_fields(self):
        self.login()
        self.client.post("/admin/tags/create", data={"name": "Topic"})
        tag = self.client.get("/api/tags").json["tags"][0]["id"]
        form = self.client.get("/admin/posts/create").text
        for field in ("title", "event_date", "place", "full_description"):
            self.assertNotIn(f'name="{field}"', form)
        response = self.client.post("/admin/posts/create", data={
            "short_description": "First post", "edit_tags": "1", "tag_ids": str(tag), "status": "active",
        })
        self.assertEqual(response.status_code, 302)
        first = self.client.get("/api/events").json["events"][0]
        self.assertEqual(first["short_description"], "First post")
        self.assertEqual([item["id"] for item in first["tags"]], [tag])
        second = self.create_event("Legacy title")
        self.client.post(f"/admin/posts/{second}/edit", data={"short_description": "Updated", "status": "active"})
        self.assertEqual(self.client.get(f"/api/events/{second}").json["event"]["title"], "Legacy title")
        self.client.post(f"/admin/posts/{second}/move", data={"direction": "up"})
        self.assertEqual([item["id"] for item in self.client.get("/api/display").json["events"]], [second, first["id"]])

    def test_posts_url_is_canonical(self):
        posts = self.client.get("/admin/posts/create")
        self.assertEqual(posts.location, "/admin/login")
        self.assertEqual(self.login().location, "/admin/posts/create")
        self.assertIn('href="/admin/posts"', self.client.get("/admin").text)
        for suffix in ("", "/create", "/1/edit", "/1/tags", "/1/delete", "/1/toggle", "/1/move"):
            for method in (self.client.get, self.client.post):
                response = method(f"/admin/events{suffix}")
                self.assertEqual((response.status_code, response.location), (404, None))

    def test_display_snapshot_keeps_version_and_rows_in_the_same_read_transaction(self):
        self.login()
        event_id = self.create_event("Original snapshot")
        self.client.post(f"/admin/posts/{event_id}/toggle")
        tag_id = self.create_tag("Original tag")
        self.assign_tag(event_id, tag_id)
        previous = self.client.get("/api/display").json
        self.assertEqual(previous["events"], self.client.get("/api/events").json["events"])
        self.assertEqual(previous["tags"], self.client.get("/api/tags").json["tags"])
        self.assertEqual(previous["events"][0]["tags"][0]["name"], "Original tag")
        writer = sqlite3.connect(self.app.config["DATABASE_PATH"])
        try:
            writer.execute("PRAGMA journal_mode = WAL")
            active_events = api_routes.active_events

            def commit_concurrent_update(reader, mask, *, visibility):
                writer.execute("UPDATE events SET title = ? WHERE id = ?", ("New snapshot", event_id))
                writer.execute("UPDATE tags SET name = ? WHERE id = ?", ("New tag", tag_id))
                increase_content_version(writer)
                writer.commit()
                return active_events(reader, mask, visibility=visibility)

            writer.row_factory = sqlite3.Row
            with patch.object(api_routes, "active_events", side_effect=commit_concurrent_update):
                self.assertEqual(self.client.get("/api/display").json, previous)
            current = self.client.get("/api/display").json
            self.assertEqual(current["content_version"], previous["content_version"] + 1)
            self.assertEqual(current["events"][0]["title"], "New snapshot")
            self.assertEqual(current["events"][0]["tags"][0]["name"], "New tag")
            self.assertEqual(current["tags"][0]["name"], "New tag")
        finally:
            writer.close()

    def test_serve_cli_arguments_and_startup_message(self):
        default_args = parse_args([])
        loopback_args = parse_args(["--host", "127.0.0.1"])
        lan_args = parse_args(["--host", "0.0.0.0"])
        specific_args = parse_args(["--host", "192.168.1.117", "--port", "5000"])
        no_client_args = parse_args(["--no-client"])
        reset_args = parse_args(["--reset-admin-password"])

        self.assertEqual(default_args.host, "0.0.0.0")
        self.assertEqual(default_args.port, 5000)
        self.assertFalse(default_args.reset_admin_password)
        self.assertFalse(default_args.no_client)
        self.assertEqual(loopback_args.host, "127.0.0.1")
        self.assertEqual(lan_args.host, "0.0.0.0")
        self.assertEqual(specific_args.host, "192.168.1.117")
        self.assertEqual(specific_args.port, 5000)
        self.assertTrue(no_client_args.no_client)
        self.assertTrue(reset_args.reset_admin_password)

        loopback_app = create_app(
            {
                "TESTING": True,
                "BASE_DIR": self.test_root,
                "INSTANCE_DIR": self.instance_dir,
                "DATABASE_PATH": self.instance_dir / "kiosk.sqlite",
                "PRIVATE_UPLOAD_DIR": self.instance_dir / "uploads",
                "PUBLIC_UPLOAD_DIR": self.static_dir / "uploads",
                "STATIC_FOLDER": self.static_dir,
                "SECRET_KEY": "test",
                "SERVER_HOST": "127.0.0.1",
                "SERVER_PORT": 5000,
            }
        )
        lan_app = create_app(
            {
                "TESTING": True,
                "BASE_DIR": self.test_root,
                "INSTANCE_DIR": self.instance_dir,
                "DATABASE_PATH": self.instance_dir / "kiosk.sqlite",
                "PRIVATE_UPLOAD_DIR": self.instance_dir / "uploads",
                "PUBLIC_UPLOAD_DIR": self.static_dir / "uploads",
                "STATIC_FOLDER": self.static_dir,
                "SECRET_KEY": "test",
                "SERVER_HOST": "0.0.0.0",
                "SERVER_PORT": 5000,
            }
        )
        specific_host_app = create_app(
            {
                "TESTING": True,
                "BASE_DIR": self.test_root,
                "INSTANCE_DIR": self.instance_dir,
                "DATABASE_PATH": self.instance_dir / "kiosk.sqlite",
                "PRIVATE_UPLOAD_DIR": self.instance_dir / "uploads",
                "PUBLIC_UPLOAD_DIR": self.static_dir / "uploads",
                "STATIC_FOLDER": self.static_dir,
                "SECRET_KEY": "test",
                "SERVER_HOST": "192.168.1.117",
                "SERVER_PORT": 5000,
            }
        )

        self.assertIn("Other devices cannot connect to 127.0.0.1.", startup_message(loopback_app))

        lan_message = startup_message(lan_app)
        self.assertIn("Local URLs (127.0.0.1):", lan_message)
        self.assertIn("Other devices should use the computer LAN IP address.", lan_message)
        self.assertIn("If another device cannot connect, disable VPN, check that both devices are on the same Wi-Fi, and allow TCP port 5000 in Windows Firewall.", lan_message)

        specific_message = startup_message(specific_host_app)
        self.assertIn("Other devices should use http://192.168.1.117:5000.", specific_message)
        with patch("kiosk.server.find_clientkiosk_executable") as find_client_mock, patch("kiosk.server.launch_browser") as launch_browser_mock:
            no_client_message = startup_launch_lines("0.0.0.0", 5000, path="/kiosk", auto_launch=False)

        find_client_mock.assert_not_called()
        launch_browser_mock.assert_not_called()
        self.assertIn("Automatic kiosk client/browser launch: disabled", "\n".join(no_client_message))
        self.assertIn("Automatic client/browser launch disabled with --no-client.", "\n".join(no_client_message))
        self.assertIn("Open this URL manually: http://127.0.0.1:5000/kiosk", "\n".join(no_client_message))

        from kiosk.core.security import load_session_key, local_server_proof

        instance = self.app.config["INSTANCE_DIR"]
        secret = load_session_key(instance)
        nonce = "1" * 48
        with patch("kiosk.server.Config.INSTANCE_DIR", instance), patch("kiosk.server.secrets.token_hex", return_value=nonce), patch("kiosk.server.http.client.HTTPConnection") as connector:
            response = connector.return_value.getresponse.return_value
            response.status = 200
            response.getheader.return_value = ""
            self.assertFalse(local_server_is_ready("127.0.0.1", 5000))
            response.getheader.return_value = local_server_proof(secret, 5000, nonce)
            self.assertTrue(local_server_is_ready("127.0.0.1", 5000))

        with patch("kiosk.server.find_clientkiosk_executable", return_value=None), patch("kiosk.server.launch_browser") as launch_browser, patch("kiosk.server.create_app") as create_app_mock, patch("kiosk.server.create_kiosk_server") as create_server:
            output = io.StringIO()
            with redirect_stdout(output):
                with patch("kiosk.server.local_server_is_ready", return_value=True):
                    run_waitress_with_launcher(host="0.0.0.0", port=5000, path="/tv")

            create_app_mock.assert_not_called()
            create_server.assert_not_called()
            launch_browser.assert_called_once_with("http://127.0.0.1:5000/tv", kiosk_mode=True)
            self.assertIn("This SCREEN AXIS installation is already serving", output.getvalue())

    def test_clientkiosk_detection_and_launch_fallback(self):
        with tempfile.TemporaryDirectory() as client_directory_name:
            client_directory = Path(client_directory_name)
            client_executable = client_directory / "ClientKiosk.exe"
            client_executable.write_text("stub", encoding="utf-8")

            self.assertEqual(find_clientkiosk_executable(base_dir=client_directory), client_executable)
            with patch("kiosk.server.clientkiosk_search_directories", return_value=[client_directory / "missing"]):
                self.assertIsNone(find_clientkiosk_executable())

        client_path = Path("C:/ClientKiosk.exe")

        with patch("kiosk.server.subprocess.Popen") as popen_mock:
            launched = launch_clientkiosk(client_path, "0.0.0.0", 5000, "/tv")

        self.assertTrue(launched)
        popen_mock.assert_called_once()
        command = popen_mock.call_args.args[0]
        self.assertEqual(command[0], str(client_path))
        self.assertEqual(command[1:], ["--url", "http://127.0.0.1:5000/tv", "--host", "127.0.0.1", "--port", "5000", "--mode", "tv"])

        with patch("kiosk.server.find_clientkiosk_executable", return_value=None), patch("kiosk.server.launch_browser", return_value=False) as launch_browser:
            output_lines = startup_launch_lines("0.0.0.0", 5000, path="/kiosk", auto_launch=True)

        launch_browser.assert_called_once_with("http://127.0.0.1:5000/kiosk", kiosk_mode=True)
        joined_lines = "\n".join(output_lines)
        self.assertIn("Automatic kiosk client/browser launch: enabled", joined_lines)
        self.assertIn("ClientKiosk.exe was not found.", joined_lines)
        self.assertIn("Default browser could not be opened.", joined_lines)
        self.assertIn("Open this URL manually: http://127.0.0.1:5000/kiosk", joined_lines)

    def test_kiosk_fullscreen_unlock_uses_current_admin_credentials(self):
        self.login()

        wrong_response = self.client.post(
            "/admin/fullscreen/validate",
            data=json.dumps({"username": "admin", "password": "wrong"}),
            content_type="application/json",
        )
        self.assertEqual(wrong_response.status_code, 200)
        self.assertEqual(wrong_response.get_json(), {"success": False})
        self.assertNotIn("password_hash", wrong_response.get_data(as_text=True))
        self.assertEqual(set(wrong_response.get_json().keys()), {"success"})

        correct_response = self.client.post(
            "/admin/fullscreen/validate",
            data=json.dumps({"username": "admin", "password": "smoke-test-password"}),
            content_type="application/json",
        )
        self.assertEqual(correct_response.status_code, 200)
        self.assertEqual(correct_response.get_json(), {"success": True})
        self.assertNotIn("password_hash", correct_response.get_data(as_text=True))
        self.assertEqual(set(correct_response.get_json().keys()), {"success"})

        change_response = self.client.post(
            "/admin/password/change",
            data={
                "current_password": "smoke-test-password",
                "action": "password",
                "new_password": "changed-admin-password",
                "confirm_password": "changed-admin-password",
            },
        )
        self.assertEqual(change_response.status_code, 302)

        old_password_response = self.client.post(
            "/admin/fullscreen/validate",
            data=json.dumps({"username": "admin", "password": "smoke-test-password"}),
            content_type="application/json",
        )
        self.assertEqual(old_password_response.get_json(), {"success": False})

        new_password_response = self.client.post(
            "/admin/fullscreen/validate",
            data=json.dumps({"username": "admin", "password": "changed-admin-password"}),
            content_type="application/json",
        )
        self.assertEqual(new_password_response.get_json(), {"success": True})

        kiosk_controls_js = Path("kiosk/static/js/kiosk_controls.js").read_text(encoding="utf-8")
        self.assertIn("requestFullscreen", kiosk_controls_js)
        self.assertIn("sendKioskCredentials", kiosk_controls_js)
        self.assertNotIn("admin/admin", kiosk_controls_js)
        self.assertNotIn("exitFullscreen().call(document)", kiosk_controls_js)

    def test_event_tag_and_image_flow(self):
        self.login()
        event_id = self.create_event("Hidden smoke event")
        event = self.fetch_event(event_id)

        self.assertEqual(event["status"], "hidden")
        self.assertNotIn(event_id, self.api_event_ids())
        self.assert_image_outputs_exist(event)

        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/toggle").status_code, 302)
        self.assertIn(event_id, self.api_event_ids())
        self.assertEqual(self.client.get(f"/api/events/{event_id}").status_code, 200)

        edit_response = self.client.post(
            f"/admin/posts/{event_id}/edit",
            data={
                "title": "Edited smoke event",
                "short_description": "Edited short description",
                "full_description": "Edited full description",
                "event_date": "2030-01-02",
                "place": "Edited place",
                "status": "active",
                "sort_order": "5",
            },
        )
        self.assertEqual(edit_response.status_code, 302)
        self.assertEqual(self.fetch_event(event_id)["title"], "Edited smoke event")

        tag_id = self.create_tag("Smoke tag")
        self.assertEqual(self.edit_tag(tag_id, "Edited smoke tag").status_code, 302)
        self.assertEqual(self.assign_tag(event_id, tag_id).status_code, 302)

        event_list_item = self.get_api_event(event_id, "/api/events")
        event_detail = self.client.get(f"/api/events/{event_id}").get_json()["event"]
        self.assertEqual(event_list_item["tags"][0]["name"], "Edited smoke tag")
        self.assertEqual(event_detail["tags"][0]["name"], "Edited smoke tag")

        self.assertEqual(self.client.post(f"/admin/tags/{tag_id}/delete").status_code, 302)
        event_after_tag_delete = self.client.get(f"/api/events/{event_id}").get_json()["event"]
        self.assertEqual(event_after_tag_delete["tags"], [])

        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/delete").status_code, 302)
        self.assertEqual(self.client.get(f"/api/events/{event_id}").status_code, 404)

    def test_kiosk_feed_route_home_link_and_inactivity_warning(self):
        retired_route = self.client.get("/kiosk/events")
        self.assertEqual(retired_route.status_code, 404)
        self.assertNotIn("Location", retired_route.headers)
        self.assertIn('href="/kiosk/feed"', self.client.get("/kiosk").get_data(as_text=True))
        self.assertIn('href="/kiosk/feed"', self.client.get("/preview").get_data(as_text=True))
        links = active_urls("127.0.0.1", 5000)
        self.assertIn("http://127.0.0.1:5000/kiosk/feed", links)
        self.assertNotIn("http://127.0.0.1:5000/kiosk/events", links)
        self.login()

        kiosk_events_response = self.client.get("/kiosk/feed")
        self.assertEqual(kiosk_events_response.status_code, 200)
        self.assertIn("data-inactivity-warning", kiosk_events_response.get_data(as_text=True))
        self.assertNotIn("kiosk.inactivity_warning_title", kiosk_events_response.get_data(as_text=True))
        self.assertNotIn("KIOSK.INACTIVITY_WARNING_LABEL", kiosk_events_response.get_data(as_text=True))

        kiosk_events_js = Path("kiosk/static/js/kiosk_events.js").read_text(encoding="utf-8")
        self.assertIn("const inactivityWarningDelaySeconds = 120;", kiosk_events_js)
        self.assertIn("const inactivityWarningCountdownSeconds = 30;", kiosk_events_js)
        self.assertIn("scheduleAutoplay()", kiosk_events_js)
        self.assertIn("resetInactivityTimer", kiosk_events_js)
        self.assertIn("data-inactivity-warning-countdown", Path("kiosk/templates/kiosk_events.html").read_text(encoding="utf-8"))

        for language in ("ru", "en", "de"):
            translation_text = Path(f"kiosk/translations/{language}.json").read_text(encoding="utf-8")
            self.assertIn("kiosk.inactivity_warning_text", translation_text)
            self.assertNotIn("kiosk.inactivity_warning_message", translation_text)
            self.assertNotIn("kiosk.inactivity_warning_touch", translation_text)

    def test_translation_keys_are_unique_and_available_in_all_site_languages(self):
        catalogues = []
        for language in ("ru", "en", "de"):
            pairs = json.loads(Path(f"kiosk/translations/{language}.json").read_text(encoding="utf-8"),
                               object_pairs_hook=list)
            keys = [key for key, _ in pairs]
            self.assertEqual(len(keys), len(set(keys)), language)
            catalogues.append(set(keys))
        self.assertEqual(catalogues[0], catalogues[1])
        self.assertEqual(catalogues[1], catalogues[2])

    def test_display_languages_preserve_the_authors_text(self):
        self.login()
        text = "Встреча • Town Hall • Grüße"
        response = self.client.post("/admin/posts/create", data={"short_description": text, "status": "active"})
        self.assertEqual(response.status_code, 302)
        visitor = self.app.test_client()
        for language in ("ru", "en", "de"):
            with self.subTest(language=language):
                settings = {"site_title": "Town Hall", "interface_language": language}
                self.assertEqual(self.client.post("/admin/settings", data=settings).status_code, 302)
                labels = json.loads(Path(f"kiosk/translations/{language}.json").read_text(encoding="utf-8"))
                for path, screen, keys in (
                    ("/kiosk/feed", "kiosk", ("kiosk.repeat_post", "kiosk.inactivity_warning_text")),
                    ("/tv", "tv", ("tv.fullscreen_enter", "tv.empty_title")),
                ):
                    page = visitor.get(path)
                    self.assertEqual(page.status_code, 200)
                    self.assertIn(f'<html lang="{language}"', page.text)
                    for key in keys:
                        self.assertIn(labels[key], page.text)
                    events = visitor.get(f"/api/display?screen={screen}").json["events"]
                    self.assertEqual([event["short_description"] for event in events], [text])

    def test_settings_flow_increases_content_version(self):
        self.login()
        initial_version = self.client.get("/api/version").get_json()["content_version"]
        response = self.client.post(
            "/admin/settings",
            data={
                "site_title": "Smoke Test Kiosk",
                "interface_language": "ru",
            },
        )
        next_version = self.client.get("/api/version").get_json()["content_version"]

        self.assertEqual(response.status_code, 302)
        self.assertGreater(next_version, initial_version)

        with self.app.app_context():
            rows = get_database().execute(
                "SELECT key, value FROM settings WHERE key IN (?, ?)",
                ("site_title", "interface_language"),
            ).fetchall()
            settings = {row["key"]: row["value"] for row in rows}

        self.assertEqual(settings["site_title"], "Smoke Test Kiosk")
        self.assertEqual(settings["interface_language"], "ru")

    def test_event_media_replacement_rollback_and_shared_reference(self):
        self.login()
        event_id = self.create_event("Media under edit")
        shared_id = self.create_event("Shared media")
        earlier = self.fetch_event(event_id)
        previous_files = self.media_files()
        body = lambda: {"title": "Changed", "event_image": (self.create_image_file(), "new.png")}

        with patch("kiosk.core.media.increase_content_version", side_effect=sqlite3.OperationalError("test rollback")):
            with self.assertRaises(sqlite3.OperationalError):
                self.client.post(f"/admin/posts/{event_id}/edit", data=body())
        self.assertEqual(self.fetch_event(event_id)["image_kiosk"], earlier["image_kiosk"])
        self.assertEqual(self.media_files(), previous_files)

        with self.app.app_context():
            database = get_database()
            database.execute("UPDATE events SET image_kiosk = ?, status='active' WHERE id = ?", (earlier["image_kiosk"], shared_id))
            database.commit()
        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/edit", data=body()).status_code, 302)
        for key in IMAGE_KEYS:
            candidate = media_path(earlier[key], self.app.config)
            self.assertEqual(candidate.is_file(), key == "image_kiosk")
        current = self.fetch_event(event_id)
        self.assert_image_outputs_exist(current)
        self.assertEqual(self.client.get(earlier["image_kiosk"], buffered=True).status_code, 200)
        self.assertEqual(self.client.post(f"/admin/posts/{shared_id}/delete").status_code, 302)
        self.assertEqual(self.client.get(earlier["image_kiosk"]).status_code, 404)
        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/delete").status_code, 302)
        self.assertEqual(self.client.get(current["image_kiosk"]).status_code, 404)
        self.assertFalse(media_path(current["image_original"], self.app.config).exists())

    def test_withdrawn_media_is_private_while_files_remain(self):
        self.login()
        event_id = self.create_event("Retained photo")
        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/toggle").status_code, 302)
        url = self.fetch_event(event_id)["image_kiosk"]
        private_url = url.replace("/static/uploads/", f"/admin/posts/{event_id}/published-media/")
        anonymous = self.app.test_client()
        with anonymous.get(url, buffered=True) as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertNotIn("image_original", anonymous.get(f"/api/events/{event_id}").json["event"])
        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/toggle").status_code, 302)
        self.assertEqual(anonymous.get(url).status_code, 404)
        self.assertEqual(anonymous.get(private_url).status_code, 302)
        self.assertEqual(self.client.get(private_url, buffered=True).status_code, 200)
        self.assertIn(private_url, self.client.get(f"/admin/posts/{event_id}/preview/kiosk?published=1").text)
        self.assertEqual(self.client.post(f"/admin/posts/{event_id}/toggle").status_code, 302)
        self.assertEqual(anonymous.get(url, buffered=True).status_code, 200)
        with patch("kiosk.core.media.discard_images"):
            self.assertEqual(self.client.post(f"/admin/posts/{event_id}/delete").status_code, 302)
        self.assertTrue(media_path(url, self.app.config).is_file())
        self.assertEqual(anonymous.get(url).status_code, 404)

    def test_legacy_icon_replacement_and_read_only_orphan_inventory(self):
        self.login()

        def upload():
            return self.client.post("/admin/settings", data={"site_icon": (self.create_image_file(), "test.png")})

        self.assertEqual(upload().status_code, 302)
        with self.app.app_context():
            database = get_database()
            icon_settings = dict(database.execute("SELECT key, value FROM settings WHERE key LIKE 'site_icon%'").fetchall())
            database.execute("DELETE FROM settings WHERE key = 'site_icon_original'")
            database.commit()
            original = media_path(icon_settings["site_icon_original"], self.app.config)
            orphan = original.with_name("a" * 32 + ".png")
            orphan.write_bytes(b"synthetic stale original")
            self.assertEqual(orphan_media(database, self.app.config), [orphan])
            self.assertTrue(orphan.exists())

        previous_files = self.media_files()
        with patch("kiosk.core.media.increase_content_version", side_effect=sqlite3.OperationalError("test rollback")):
            with self.assertRaises(sqlite3.OperationalError):
                upload()
        self.assertEqual(self.media_files(), previous_files)
        self.assertEqual(self.client.get(icon_settings["site_icon"], buffered=True).status_code, 200)
        self.assertEqual(upload().status_code, 302)
        self.assertFalse(original.exists())
        self.assertEqual(self.client.get(icon_settings["site_icon"]).status_code, 404)
        self.assertTrue(orphan.exists())

    def media_files(self):
        return {path for root in (self.instance_dir / "uploads", self.static_dir / "uploads")
                for path in root.rglob("*") if path.is_file()}

    def test_admin_password_reset_uses_temporary_database(self):
        temporary_password = "replacement-test-password"
        save_admin_password(self.app, temporary_password)

        with self.app.app_context():
            row = get_database().execute(
                "SELECT password_hash FROM users WHERE username = ?",
                ("admin",),
            ).fetchone()

        self.assertIsNotNone(row)
        self.assertNotEqual(row["password_hash"], temporary_password)
        self.assertTrue(check_password_hash(row["password_hash"], temporary_password))
        self.assertFalse((Path.cwd() / "instance" / "kiosk.sqlite").samefile(self.instance_dir / "kiosk.sqlite") if (Path.cwd() / "instance" / "kiosk.sqlite").exists() else False)

        normal_output = startup_message(self.app)
        self.assertNotIn("Temporary password:", normal_output)

        reset_output = io.StringIO()
        with redirect_stdout(reset_output), patch("kiosk.core.credentials.sys.stdin.isatty", return_value=True), patch("kiosk.core.credentials.getpass.getpass", side_effect=[temporary_password, temporary_password]):
            self.assertEqual(reset_admin_password_command(self.app), 0)

        self.assertNotIn(temporary_password, reset_output.getvalue())
        self.assertIn("credentials saved", reset_output.getvalue())

    def login(self):
        return self.client.post(
            "/admin/login",
            data={"username": "admin", "password": "smoke-test-password"},
        )

    def create_event(self, title):
        response = self.client.post(
            "/admin/posts/create",
            data={
                "title": title,
                "short_description": "Short description",
                "full_description": "Full description",
                "event_date": "2030-01-01",
                "place": "Smoke room",
                "status": "hidden",
                "sort_order": "1",
                "event_image": (self.create_image_file(), "event.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            row = get_database().execute(
                "SELECT id FROM events WHERE title = ?",
                (title,),
            ).fetchone()

        self.assertIsNotNone(row)
        return row["id"]

    def create_tag(self, name):
        response = self.client.post("/admin/tags/create", data={"name": name})
        self.assertEqual(response.status_code, 302)

        with self.app.app_context():
            row = get_database().execute(
                "SELECT id FROM tags WHERE name = ?",
                (name,),
            ).fetchone()

        self.assertIsNotNone(row)
        return row["id"]

    def edit_tag(self, tag_id, name):
        return self.client.post(f"/admin/tags/{tag_id}/edit", data={"name": name})

    def assign_tag(self, event_id, tag_id):
        return self.client.post(
            f"/admin/posts/{event_id}/tags",
            data={"tag_ids": [str(tag_id)]},
        )

    def fetch_event(self, event_id):
        with self.app.app_context():
            return get_database().execute(
                "SELECT * FROM events WHERE id = ?",
                (event_id,),
            ).fetchone()

    def api_event_ids(self):
        return {event["id"] for event in self.client.get("/api/events").get_json()["events"]}

    def get_api_event(self, event_id, path):
        events = self.client.get(path).get_json()["events"]
        return next(event for event in events if event["id"] == event_id)

    def create_image_file(self):
        image_file = io.BytesIO()
        image = Image.new("RGB", (32, 32), "blue")
        image.save(image_file, "PNG")
        image_file.seek(0)
        return image_file

    def assert_image_outputs_exist(self, event):
        self.assertTrue((self.test_root / event["image_original"]).is_file())

        for key in ("image_kiosk", "image_tv", "image_thumb"):
            image_path = event[key].removeprefix("/static/")
            self.assertTrue((self.static_dir / image_path).is_file())


if __name__ == "__main__":
    unittest.main()
