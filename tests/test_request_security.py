import io
import json
import re
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.core.request_security import AuthenticationLimiter
from kiosk.database import get_database


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms = []
        self.current = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.current = {"method": attrs.get("method", "get"), "action": attrs.get("action"), "token": None}
            self.forms.append(self.current)
        if tag == "input" and self.current is not None and attrs.get("name") == "csrf_token":
            self.current["token"] = attrs.get("value")

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None


class RequestSecurityTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.app = create_app({"TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": root / "instance", "DATABASE_PATH": root / "instance/kiosk.sqlite", "PRIVATE_UPLOAD_DIR": root / "instance/uploads", "PUBLIC_UPLOAD_DIR": root / "public/uploads", "STATIC_FOLDER": root / "public"})
        save_admin_password(self.app, "security-test-password", setup=True)
        self.client = self.app.test_client()

    def token(self, client=None, page="/kiosk"):
        response = (client or self.client).get(page)
        self.assertEqual(response.status_code, 200)
        return re.search(r'<meta name="csrf-token" content="([^"]+)"', response.get_data(as_text=True)).group(1)

    def login(self):
        return self.client.post("/admin/login", data={"username": "admin", "password": "security-test-password", "csrf_token": self.token()})

    def dump(self):
        with closing(sqlite3.connect(self.app.config["DATABASE_PATH"])) as database:
            return list(database.iterdump())

    def test_all_admin_post_routes_reject_missing_token_without_mutation(self):
        self.assertEqual(self.login().status_code, 302)
        before = self.dump()
        paths = []
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint.startswith("admin.") and "POST" in rule.methods:
                path = re.sub(r"<int:\w+>", "1", rule.rule)
                paths.append(path)
                with self.subTest(path=path):
                    response = self.client.post(path, data={"name": "forged", "site_title": "forged"})
                    self.assertEqual(response.status_code, 403)
        self.assertEqual(self.dump(), before)
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertIn("/admin/training/appearance", paths)
        self.assertEqual(len(paths), 23)
        print("CSRF Flask checks:", len(paths), "administrative POST routes reject missing tokens with 403")

    def test_tokens_are_session_bound_validated_and_rotated(self):
        first = self.token()
        other = self.app.test_client()
        foreign = self.token(other)
        self.assertNotEqual(first, foreign)
        for value in ("", "wrong", foreign, "я" * 64):
            with self.subTest(value=value[:5]):
                self.assertEqual(self.client.post("/admin/login", data={"username": "admin", "password": "security-test-password", "csrf_token": value}).status_code, 403)
        self.assertEqual(self.login().status_code, 302)
        after_login = self.token()
        self.assertNotEqual(first, after_login)
        self.assertEqual(self.client.post("/admin/tags/create", data={"name": "forged", "csrf_token": first}).status_code, 403)
        self.assertEqual(self.client.post("/admin/logout", headers={"X-CSRF-Token": after_login}).status_code, 302)
        self.assertNotEqual(after_login, self.token())

    def test_display_logout_requires_csrf_and_an_exact_public_destination(self):
        requests = {"Accept": "application/json"}
        self.assertEqual(self.login().status_code, 302)
        token = self.token(page="/admin")
        for path in ("/preview", "//example.invalid", "/kiosk?next=/admin", "https://example.invalid", ""):
            response = self.client.post("/admin/logout", data={"destination": path, "csrf_token": token}, headers=requests)
            self.assertEqual(response.status_code, 400, path)
            self.assertEqual(self.client.get("/admin").status_code, 200)
        self.assertEqual(self.client.post("/admin/logout", data={"destination": "/tv"}, headers=requests).status_code, 403)
        for path in ("/kiosk", "/kiosk/feed", "/tv"):
            self.assertEqual(self.client.post("/admin/logout", data={
                "destination": path, "csrf_token": self.token(page="/admin"),
            }, headers=requests).status_code, 204)
            self.assertEqual(self.client.get(path).status_code, 200)
            self.assertEqual(self.client.get("/admin").status_code, 302)
            self.assertEqual(self.login().status_code, 302)

    def test_rendered_forms_include_working_tokens(self):
        parser = FormParser()
        parser.feed(self.client.get("/admin/login").get_data(as_text=True))
        self.assertEqual(len(parser.forms), 1)
        response = self.client.post(parser.forms[0]["action"], data={"username": "admin", "password": "security-test-password", "csrf_token": parser.forms[0]["token"]})
        self.assertEqual(response.status_code, 302)
        with self.app.app_context():
            database = get_database()
            database.execute("INSERT INTO events (title, created_at, updated_at) VALUES ('Test', 'old', 'old')")
            database.execute("INSERT INTO tags (name, created_at, updated_at) VALUES ('Test', 'old', 'old')")
            database.commit()
        forms = {}
        for page in ("/admin", "/admin/posts", "/admin/posts/create", "/admin/posts/1/edit", "/admin/posts/1/tags", "/admin/tags", "/admin/tags/1/edit", "/admin/settings"):
            response = self.client.get(page)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            parser = FormParser()
            parser.feed(response.text)
            for form in parser.forms:
                if form["method"] == "post":
                    self.assertEqual(form["token"], self.token())
                    forms[form["action"]] = form["token"]
            token = re.search(r'<meta name="csrf-token" content="([^"]+)"', response.text).group(1)
            for path in re.findall(r'data-(?:save|discard|publish)="(/admin/posts/[^"]+)"', response.text):
                self.assertEqual(token, self.token())
                forms[path] = token
            for path in re.findall(r'data-appearance-endpoint="(/admin/settings/appearance)"', response.text):
                self.assertEqual(token, self.token())
                forms[path] = token
            for path in re.findall(r'data-ack="(/admin/update/ack)"', response.text):
                self.assertEqual(token, self.token())
                forms[path] = token
        compatibility_posts = {"admin.create_event_post", "admin.edit_event_post"}
        for endpoint in ("admin.training", "admin.training_view", "admin.training_appearance"):
            rule = next(rule for rule in self.app.url_map.iter_rules() if rule.endpoint == endpoint)
            path = rule.rule.replace("<ticket>", "0" * 32).replace("<path:resource>", "event")
            self.assertIn(self.client.post(path, data={"csrf_token": self.token()}).status_code, {403, 404})
            compatibility_posts.add(endpoint)
        for rule in self.app.url_map.iter_rules():
            if rule.endpoint.startswith("admin.") and "POST" in rule.methods and rule.endpoint not in compatibility_posts | {"admin.login_post", "admin.fullscreen_validate", "admin.kiosk_login"}:
                path = re.sub(r"<int:\w+>", "1", rule.rule)
                self.assertIn(path, forms)
        response = self.client.post("/admin/tags/create", data={"name": "Allowed", "csrf_token": forms["/admin/tags/create"]})
        self.assertEqual(response.status_code, 302)
        self.assertIn("Allowed", self.client.get("/admin/tags").get_data(as_text=True))

    def test_multipart_upload_and_version_change_with_token(self):
        self.login()
        image = io.BytesIO()
        Image.new("RGB", (32, 32), "blue").save(image, "PNG")
        image.seek(0)
        version = self.client.get("/api/version").json["content_version"]
        response = self.client.post("/admin/posts/create", data={"title": "Uploaded", "status": "active", "csrf_token": self.token(), "event_image": (image, "event.png")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 302)
        event = self.client.get("/api/events").json["events"][0]
        with self.client.get(event["image_kiosk"]) as image_response:
            self.assertEqual(image_response.status_code, 200)
        self.assertGreater(self.client.get("/api/version").json["content_version"], version)

    def test_fullscreen_json_csrf_and_malformed_payloads(self):
        data = {"username": "admin", "password": "security-test-password"}
        response = self.client.post("/admin/fullscreen/validate", json=data)
        self.assertEqual(response.status_code, 403)
        self.assertFalse(response.json["success"])
        headers = {"X-CSRF-Token": self.token()}
        response = self.client.post("/admin/fullscreen/validate", json=data, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"success": True})
        for data in ([], None, "not an object"):
            response = self.client.post("/admin/fullscreen/validate", data=json.dumps(data), content_type="application/json", headers=headers)
            self.assertEqual(response.status_code, 400)
            self.assertFalse(response.json["success"])

    def test_all_kiosk_lock_steps_and_success_reset_with_controlled_time(self):
        routes = ["/admin/fullscreen/validate", "/admin/kiosk/login"]
        token = self.token()
        headers = {"X-CSRF-Token": token, "X-Kiosk-Controls": "1"}
        now = 100000

        def submit(path, password):
            return self.client.post(path, json={"username": "admin", "password": password}, headers=headers)

        with patch("kiosk.features.admin.routes.time", side_effect=lambda: now), patch.object(self.app.extensions["authentication_limiter"], "reserve", return_value=0):
            for delay in (10, 60, 300, 600, 1800, 3600, 3600):
                for index in range(3):
                    response = submit(routes[index % 2], "wrong")
                    self.assertFalse(response.json["success"])
                    self.assertEqual(response.json["attempts"]["used"], index + 1)
                self.assertEqual(response.json["attempts"]["retry_after"], delay)
                self.assertEqual(submit(routes[1], "security-test-password").status_code, 429)
                now += delay - 1
                self.assertEqual(self.app.test_client().get("/admin/kiosk/auth-status").json["retry_after"], 1)
                now += 1
                self.assertEqual(self.app.test_client().get("/admin/kiosk/auth-status").json["used"], 0)

            self.assertTrue(submit(routes[0], "security-test-password").json["success"])
            self.assertEqual(self.client.get("/admin").status_code, 302)
            headers["X-CSRF-Token"] = self.token()
            for _ in range(3):
                response = submit(routes[0], "wrong")
            self.assertEqual(response.json["attempts"]["retry_after"], 10)
            now += 61
            self.assertEqual(submit(routes[1], "security-test-password").json["destination"], "/admin")
            self.assertEqual(self.client.get("/admin").status_code, 200)

    def test_kiosk_lock_status_survives_app_restart(self):
        headers = {"X-CSRF-Token": self.token()}
        payload = {"username": "missing", "password": "wrong"}
        with patch("kiosk.features.admin.routes.time", return_value=100000):
            for _ in range(3):
                self.client.post("/admin/kiosk/login", json=payload, headers=headers)
            restarted = create_app(self.app.config)
            with restarted.test_client() as browser:
                self.assertEqual(browser.get("/admin/kiosk/auth-status").json,
                                 {"used": 3, "remaining": 0, "retry_after": 10})

    def test_parallel_kiosk_checks_count_three_and_preserve_other_sources(self):
        def attempt(_):
            browser = self.app.test_client()
            return browser.post(
                "/admin/kiosk/login", json={"username": "missing", "password": "wrong"},
                headers={"X-CSRF-Token": self.token(browser)},
            ).status_code

        with ThreadPoolExecutor(5) as executor:
            self.assertCountEqual(executor.map(attempt, range(5)), [401, 401, 401, 429, 429])
        with self.app.test_client() as other:
            response = other.post(
                "/admin/kiosk/login", json={"username": "admin", "password": "security-test-password"},
                headers={"X-CSRF-Token": self.token(other)}, environ_overrides={"REMOTE_ADDR": "192.0.2.2"},
            )
            self.assertEqual(response.status_code, 200)

    def test_chrome_exit_requires_valid_credentials_loopback_token_and_csrf(self):
        from kiosk.core.native_display import chrome_exit_token

        closed = []
        self.app.extensions["close_chrome_display"] = lambda: closed.append(True) or True
        token = self.token()
        headers = {"X-CSRF-Token": token, "X-Kiosk-Native-Exit": "a" * 64}
        credentials = {"username": "admin", "password": "security-test-password"}
        path = "/admin/fullscreen/validate"
        self.assertEqual(self.client.post(path, json=credentials, headers=headers).status_code, 403)
        headers["X-Kiosk-Native-Exit"] = chrome_exit_token(self.app.secret_key, 5000)
        self.assertEqual(self.client.post(path, json=credentials, headers=headers,
                                          environ_overrides={"REMOTE_ADDR": "192.0.2.2"}).status_code, 403)
        self.assertEqual(self.client.post(path, json=credentials).status_code, 403)
        self.assertFalse(self.client.post(path, json={**credentials, "password": "wrong"}, headers=headers).json["success"])
        self.assertEqual(closed, [])
        self.assertTrue(self.client.post(path, json=credentials, headers=headers).json["success"])
        self.assertEqual(closed, [True])
        self.assertEqual(self.client.get("/admin").status_code, 302)

    def test_new_cookies_and_forwarded_headers_do_not_bypass_kiosk_lock(self):
        for index in range(4):
            browser = self.app.test_client()
            token = self.token(browser)
            response = browser.post(
                "/admin/fullscreen/validate", json={"username": f"account-{index}", "password": "wrong"},
                headers={"X-CSRF-Token": token, "X-Forwarded-For": f"192.0.2.{index}"},
            )
            self.assertEqual(response.status_code, 200 if index < 3 else 429)
        self.assertIn("Retry-After", response.headers)
        self.assertEqual(response.json["attempts"]["used"], 3)
        fresh = self.app.test_client()
        self.assertEqual(fresh.get("/admin/kiosk/auth-status", environ_overrides={"REMOTE_ADDR": "192.0.2.1"}).json["used"], 0)

    def test_source_limit_prevents_username_rotation(self):
        token = self.token()
        with patch("kiosk.core.request_security.time.monotonic", return_value=100):
            for index in range(40):
                response = self.client.post("/admin/login", data={"username": f"missing-{index}", "password": "wrong", "csrf_token": token})
                self.assertEqual(response.status_code, 401)
            response = self.client.post("/admin/fullscreen/validate", json={"username": "admin", "password": "security-test-password"}, headers={"X-CSRF-Token": token})
            self.assertEqual(response.status_code, 429)
            self.assertFalse(response.json["success"])
        print("Throttle Flask checks: login/fullscreen 429 with Retry-After; expiry permits retry")

    def test_current_password_checks_share_authenticated_account_budget(self):
        from kiosk.core.security import time

        self.enterContext(patch("kiosk.core.security.time", return_value=time()))
        with patch("kiosk.core.request_security.time.monotonic", return_value=100):
            self.login()
            token = self.token()
            for index in range(9):
                response = self.client.post("/admin/password/change", data={"action": "password" if index % 2 else "username", "username": f"spoof-{index}", "current_password": "wrong", "new_password": "replacement-password", "confirm_password": "replacement-password", "csrf_token": token})
                self.assertEqual(response.status_code, 401)
            before = self.dump()
            response = self.client.post("/admin/password/change", data={"action": "password", "current_password": "security-test-password", "new_password": "replacement-password", "confirm_password": "replacement-password", "csrf_token": token})
            self.assertEqual(response.status_code, 429)
            self.assertIn(b'aria-describedby="password-current-password-error"', response.data)
            self.assertIn("Retry-After", response.headers)
            self.assertEqual(self.dump(), before)

    def test_limiter_concurrency_expiry_and_capacity(self):
        limiter = AuthenticationLimiter()
        with patch("kiosk.core.request_security.time.monotonic", return_value=100), ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(lambda index: limiter.reserve("source", "admin"), range(30)))
        self.assertEqual(results.count(0), 10)
        self.assertEqual(results.count(60), 20)
        limiter = AuthenticationLimiter(capacity=4)
        with patch("kiosk.core.request_security.time.monotonic", return_value=100):
            self.assertEqual(limiter.reserve("first", "admin"), 0)
            self.assertEqual(limiter.reserve("second", "admin"), 0)
            self.assertEqual(limiter.reserve("third", "admin"), 60)
            self.assertEqual(len(limiter.entries), 4)
        with patch("kiosk.core.request_security.time.monotonic", return_value=160):
            self.assertEqual(limiter.reserve("third", "admin"), 0)
            self.assertEqual(len(limiter.entries), 2)

    def test_invalid_csrf_does_not_consume_password_budget_and_cookie_policy(self):
        self.token()
        for index in range(12):
            self.assertEqual(self.client.post("/admin/login").status_code, 403)
        self.assertEqual(self.login().status_code, 302)
        self.assertEqual(len(self.app.extensions["authentication_limiter"].entries), 2)
        response = self.app.test_client().get("/kiosk")
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", response.headers["Set-Cookie"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        for path in ("/api/events", "/api/tags", "/api/version"):
            response = self.app.test_client().get(path)
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("csrf", json.dumps(response.json))
            self.assertNotIn("Set-Cookie", response.headers)


if __name__ == "__main__":
    unittest.main()
