import json
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from kiosk.app import create_app
from kiosk.features.devices.receipts import delivery_totals
from kiosk.features.devices.registration import Registration
from kiosk.updates.data import database_path
from tests import test_post_editor
from tests.browser_client import browser_client


class RecipientTests(unittest.TestCase):
    tv, kiosk, separate = ("a" * 32, "b" * 32, "c" * 32)

    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        root = Path(area.name).resolve()
        path = database_path(root)
        self.app = create_app({
            "TESTING": True, "BASE_DIR": root, "INSTANCE_DIR": path.parent, "DATABASE_PATH": path,
            "DEVICE_STORAGE": True, "DATA_SCHEMA": 2, "PUBLIC_UPLOAD_DIR": root / "kiosk/static/uploads",
            "PRIVATE_UPLOAD_DIR": path.parent / "uploads", "STATIC_FOLDER": root / "kiosk/static",
        })
        self.db = self.enterContext(closing(sqlite3.connect(path)))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.auth = {"username": "admin", "password": secrets.token_urlsafe(24)}
        self.staff = {"username": "staff", "password": secrets.token_urlsafe(24)}
        registration = Registration(secrets.token_bytes(32))
        registration.configure(self.db, **self.auth, name="Test", public_key=secrets.token_bytes(40))
        self.device = registration.approve_local(
            self.db, **self.auth, name="Desk", public_key=secrets.token_bytes(40), language="en",
        )
        with self.db:
            self.db.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
            self.db.executemany(
                "INSERT INTO devices VALUES (?, ?, ?, randomblob(32), ?, 'en', 60, 1, 0, 0, NULL)",
                [(self.tv, "Screen A", "windows", "tv"), (self.kiosk, "Screen B", "android", "kiosk"),
                 (self.separate, "Excluded", "windows", "tv")],
            )
        self.owner = self.sign_in(self.auth)
        self.assertEqual(self.owner.post("/admin/screens", data={
            "action": "create", **self.staff, "device": [self.tv, self.kiosk],
        }).status_code, 302)
        self.client = self.sign_in(self.staff)

    def sign_in(self, credentials):
        client = browser_client(self.app)
        client.environ_base.update({
            "screen_axis.management_device": self.device,
            "screen_axis.management_session": secrets.token_hex(16),
        })
        self.assertEqual(client.post("/admin/login", data=credentials).status_code, 302)
        return client

    state = test_post_editor.PostEditorTests.state
    save = test_post_editor.PostEditorTests.save
    publish = test_post_editor.PostEditorTests.publish
    add_photo = test_post_editor.PostEditorTests.add_photo

    def draft(self, text="Staff only", selected=None):
        state = self.state()
        state["text"] = text
        if selected is not None:
            state["recipients"]["devices"] = selected
        response = self.save(state)
        self.assertEqual(response.status_code, 200)
        return response.json

    def test_staff_defaults_group_selection_publication_and_restricted_media(self):
        self.assertEqual(self.owner.post("/admin/screens", data={
            "action": "group", "name": "Both", "device": [self.tv, self.separate],
        }).status_code, 302)
        form = self.client.get("/admin/posts/create").text
        self.assertIn("Both", form)
        self.assertNotIn("Excluded", form)
        self.assertNotIn("data-shared", form)
        draft = self.draft()
        self.assertEqual(draft["recipients"], {"version": 0, "devices": [self.tv, self.kiosk], "shared": False})
        draft = self.add_photo(draft)
        operation = secrets.token_hex(16)
        data = {"revision": draft["revision"], "operation": operation}
        self.assertEqual(self.client.post("/admin/posts/0/publish", data=data).status_code, 200)
        self.assertEqual(self.client.post("/admin/posts/0/publish", data=data).status_code, 409)
        receipt = self.client.get("/admin/posts/0/result/" + operation).json
        self.assertEqual(receipt["url"], "/admin/posts/1/edit")
        selection = self.state(1)["recipients"]
        self.assertEqual(selection["devices"], [self.tv, self.kiosk])
        self.assertEqual(selection["version"], 1)
        self.assertEqual(delivery_totals(self.db)[1]["selected"], 2)
        self.assertEqual(self.client.get("/api/display").json["events"], [])
        self.assertEqual(self.client.get("/admin/posts/1/preview/tv?published=1").status_code, 200)
        path = self.db.execute("SELECT image_thumb FROM events").fetchone()[0]
        self.assertEqual(self.client.get(path).status_code, 404)
        with self.client.get(path.replace("/static/uploads/", "/admin/posts/1/published-media/")) as result:
            self.assertEqual(result.status_code, 200)
        self.assertIn("Applied 0 / 2", self.client.get("/admin/posts").text)
        self.assertNotIn("Excluded", self.client.get("/admin/screens").text)
        self.assertEqual(self.client.get("/admin/screens?event=1").status_code, 200)

    def test_permissions_are_rechecked_before_writing_and_no_legacy_bypass(self):
        for route in ("/admin/settings", "/admin/tags", "/admin/diagnostics"):
            self.assertEqual(self.client.get(route).status_code, 403)
        for route in ("/admin/screens", "/admin/posts/create", "/admin/posts/1/move", "/admin/posts/1/tags"):
            self.assertEqual(self.client.post(route).status_code, 403)
        for selected in ([self.separate], [], [self.device], [self.tv]):
            draft = self.draft(selected=selected)
            if selected == [self.tv]:
                self.assertEqual(self.owner.post("/admin/screens", data={
                    "action": "grants", "user_id": 2, "device": [self.kiosk],
                }).status_code, 302)
            self.assertIn(self.publish(draft).status_code, (400, 403))
        draft["recipients"].update(devices=[self.kiosk], shared=True)
        self.assertEqual(self.publish(self.save(draft).json).status_code, 403)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM post_drafts").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()[0], "1")

    def test_staff_cannot_read_or_change_another_authors_post(self):
        self.client, staff = self.owner, self.client
        state = self.state()
        state.update(text="Private content")
        state["recipients"]["devices"] = [self.separate]
        self.assertEqual(self.publish(self.save(state).json).status_code, 200)
        self.assertNotIn("Private content", staff.get("/admin/posts").text)
        for path in ("preview/tv?published=1", "edit", "draft/media/saved:0/source", "published-media/example.jpg"):
            self.assertEqual(staff.get("/admin/posts/1/" + path).status_code, 404)
        for path in ("toggle", "delete", "draft", "publish", "draft/discard"):
            self.assertEqual(staff.post("/admin/posts/1/" + path).status_code, 404)
        edit = self.state(1)
        edit["recipients"].update(shared=True)
        self.assertEqual(self.publish(self.save(edit, 1).json, 1).status_code, 200)
        self.assertEqual(self.client.get("/api/display").json["events"][0]["id"], 1)

    def test_conflict_retains_both_versions_and_staff_can_hide_and_remove_own_record(self):
        self.assertEqual(self.publish(self.draft()).status_code, 200)
        edit = self.state(1)
        stale = edit["baseVersion"]
        edit["text"] = "Staff change"
        draft = self.save(edit, 1).json
        self.client, staff = self.owner, self.client
        other = self.state(1)
        other["text"] = "Owner change"
        self.assertEqual(self.publish(self.save(other, 1).json, 1).status_code, 200)
        self.client = staff
        self.assertEqual(self.publish(draft, 1).status_code, 409)
        self.assertEqual(self.db.execute("SELECT short_description FROM events").fetchone()[0], "Owner change")
        self.assertEqual(json.loads(self.db.execute("SELECT payload FROM post_drafts").fetchone()[0])["text"], "Staff change")
        self.assertEqual(staff.post("/admin/posts/1/delete", data={"baseVersion": stale}).status_code, 409)
        for action in ("toggle", "toggle", "delete"):
            base = self.db.execute("SELECT updated_at FROM events WHERE id=1").fetchone()[0]
            self.assertEqual(staff.post("/admin/posts/1/" + action, data={"baseVersion": base}).status_code, 302)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM post_recipients").fetchone()[0], 0)

    def test_personal_password_revokes_sessions_preserves_owner_and_display(self):
        second = self.sign_in(self.staff)
        password = secrets.token_urlsafe(24)
        result = self.client.post("/admin/password/change", data={
            "action": "password", "current_password": self.staff["password"],
            "new_password": password, "confirm_password": password,
        })
        self.assertEqual(result.status_code, 302)
        self.assertEqual(second.get("/admin/posts").status_code, 302)
        self.assertEqual(self.owner.get("/admin/settings").status_code, 200)
        self.assertEqual(self.db.execute("SELECT value FROM settings WHERE key='local_admin_id'").fetchone()[0], "1")
        self.assertEqual(self.sign_in({**self.staff, "password": password}).get("/admin").status_code, 200)
        self.assertEqual(self.app.test_client().get("/tv").status_code, 200)

    def test_administrator_device_actions_and_session_binding(self):
        self.assertEqual(self.owner.get("/admin/screens").status_code, 200)
        self.assertEqual(self.owner.post("/admin/screens", headers={"X-CSRF-Token": "bad"}).status_code, 403)
        for action in ({"action": "edit", "name": "Lobby", "mode": "kiosk"}, {"action": "retry"}):
            self.assertEqual(self.owner.post("/admin/screens", data={**action, "device_id": self.tv}).status_code, 302)
        self.assertEqual(tuple(self.db.execute(
            "SELECT name,mode FROM devices WHERE id=?", (self.tv,),
        ).fetchone()), ("Lobby", "kiosk"))
        revoke = {"action": "revoke", "device_id": self.tv}
        self.assertEqual(self.owner.post("/admin/screens", data=revoke).status_code, 400)
        self.assertEqual(self.owner.post("/admin/screens", data={**revoke, "confirm": "yes"}).status_code, 302)
        self.assertNotIn("Lobby", self.owner.get("/admin/screens").text)
        self.owner.environ_base["screen_axis.management_session"] = secrets.token_hex(16)
        self.assertEqual(self.owner.get("/admin/posts").status_code, 403)
        self.client.environ_base.clear()
        self.assertEqual(self.client.get("/admin/posts").status_code, 403)
