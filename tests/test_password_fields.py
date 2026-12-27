import io
import json
import unittest
from html.parser import HTMLParser
from zipfile import ZipFile

from kiosk.features.api.pages import BUNDLED_WEB_VERSION, DOCUMENTS, build_pages
from kiosk.windows_client.desktop_forms import Forms, Message
from tests import test_recipients


class PasswordMarkup(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.fields = []
        self.toggles = []
        self.scripts = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "input" and values.get("type") == "password":
            self.fields.append(values)
        if tag == "input" and "data-password-toggle" in values:
            self.toggles.append(values)
        if tag == "script" and values.get("src", "").endswith("/admin_password.js"):
            self.scripts.append(values["src"])


class PasswordFields(unittest.TestCase):
    def check_fields(self, response, expected):
        self.assertEqual(response.status_code, 200)
        page = PasswordMarkup(response.text)
        self.assertEqual(len(page.fields), len(expected))
        self.assertEqual(len(page.toggles), len(expected))
        self.assertEqual(len(page.scripts), int(bool(expected)))
        self.assertEqual({field["id"] for field in page.fields}, expected)
        self.assertEqual({toggle["data-password-toggle"] for toggle in page.toggles}, expected)
        for field in page.fields:
            self.assertNotIn("value", field)
            self.assertIn("required", field)
            self.assertEqual(field["spellcheck"], "false")
        for toggle in page.toggles:
            self.assertEqual(toggle["type"], "checkbox")
            self.assertEqual(toggle["aria-controls"], toggle["data-password-toggle"])
            self.assertTrue(toggle["aria-label"])
            self.assertNotIn("name", toggle)
            self.assertNotIn("checked", toggle)
        return {field["id"]: field for field in page.fields}

    def test_account_creation_confirmation_and_public_boundaries(self):
        site = test_recipients.RecipientTests()
        self.addCleanup(site.doCleanups)
        site.setUp()
        with site.db:
            site.db.execute("UPDATE devices SET mode='kiosk' WHERE id=?", (site.tv,))
        self.check_fields(site.owner.get("/admin/login"), {"password"})
        self.check_fields(site.owner.get("/admin"), {
            "username-current-password", "password-current-password", "new_password", "confirm_password",
        })
        fields = self.check_fields(site.owner.get("/admin/screens"), {
            "exit-password-" + site.kiosk, "exit-password-" + site.tv, "staff-password",
        })
        self.assertEqual(fields["staff-password"]["minlength"], "12")
        self.assertTrue(all(field["maxlength"] == "128" for field in fields.values()))
        self.assertEqual(fields["exit-password-" + site.kiosk]["autocomplete"], "off")
        self.check_fields(site.client.get("/admin/screens"), set())
        public = site.app.test_client()
        for path in ("/kiosk", "/kiosk/feed", "/tv"):
            self.check_fields(public.get(path), set())
        with site.db:
            site.db.execute("DELETE FROM settings WHERE key='access_mode'")
        for path in ("/kiosk", "/kiosk/feed"):
            self.check_fields(public.get(path), {"kiosk-password"})
        self.check_fields(public.get("/tv"), set())
        output = io.BytesIO()
        pages = build_pages(site.app, output, BUNDLED_WEB_VERSION)
        self.assertNotIn("static/js/admin_password.js", pages["files"])
        with ZipFile(output) as archive:
            for name in DOCUMENTS:
                self.assertNotIn(b"data-password-toggle", archive.read(name))

    def test_utility_keeps_secrets_out_of_serialized_forms(self):
        ui = Forms()
        ui.t = lambda key: key
        ui.message = Message()
        ui.reset()
        keys = ["password", "invitation", "code"]
        controls = [ui.field(key, "private-value") for key in keys]
        for field in controls:
            field.set("private-value")
        ui.actions(("confirm", lambda: None))
        items = ui.form()["items"][:-1]
        self.assertEqual([item["key"] for item in items if item["show"]], keys)
        self.assertNotIn("private-value", json.dumps(ui.form()))
        values = {str(i): "private-value" for i in range(len(keys))}
        ui.form_action({"id": ui.form_id, "index": len(keys), "values": values})
        self.assertTrue(all(field.get() == "" for field in controls))
        self.assertNotIn("private-value", json.dumps(ui.form()))
