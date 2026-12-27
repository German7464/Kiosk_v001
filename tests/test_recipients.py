import json
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from kiosk.app import create_app
from kiosk.database import get_database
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

    def test_existing_post_can_be_added_once_without_losing_recipients(self):
        self.assertEqual(self.publish(self.draft(selected=[self.tv])).status_code, 200)
        page = self.owner.get("/admin/screens?assign=" + self.separate)
        self.assertIn('name="publication" value="1.1"', page.text)
        self.assertIn("No publications assigned", page.text)
        fields = {"action": "assign", "device_id": self.separate, "publication": "1.1"}
        self.assertEqual(self.client.post("/admin/screens", data=fields).status_code, 403)
        self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 302)
        self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 409)
        self.assertEqual(self.db.execute("SELECT version FROM post_access").fetchone()[0], 2)
        self.assertEqual({r[0] for r in self.db.execute("SELECT device_id FROM post_recipients WHERE version=2")},
                         {self.tv, self.separate})
        self.assertNotIn('name="publication"', self.owner.get("/admin/screens?assign=" + self.separate).text)

    def test_only_administrator_sets_idle_timeout(self):
        fields = {"action": "session", "minutes": "15"}
        self.assertEqual(self.client.post("/admin/screens", data=fields).status_code, 403)
        self.assertEqual(self.owner.post("/admin/screens", data={**fields, "minutes": "0"}).status_code, 400)
        self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 302)
        with self.db:
            self.db.execute("UPDATE admin_sessions SET seen_at=seen_at-610,issued_at=issued_at-610")
        self.assertEqual(self.client.get("/admin/posts").status_code, 200)
        with self.db:
            self.db.execute("UPDATE admin_sessions SET seen_at=seen_at-910,issued_at=issued_at-910")
        self.assertEqual(self.client.get("/admin/posts").status_code, 302)

    def test_first_text_draft_previews_before_an_explicit_destination(self):
        self.client = self.owner
        form = self.client.get("/admin/posts/create")
        self.assertEqual(form.status_code, 200)
        self.assertIn("data-screen-notice hidden", form.text)
        self.assertIn("data-photo-hint", form.text)
        self.assertIn("data-editor-back", form.text)
        draft = self.draft("Announcement")
        self.assertEqual(draft["recipients"], {"version": 0, "devices": [], "shared": False})
        self.assertEqual(self.state()["text"], "Announcement")
        for screen in ("tv", "kiosk"):
            preview = self.client.get(f"/admin/posts/0/preview/{screen}")
            self.assertEqual(preview.status_code, 200)
            self.assertIn("Announcement", preview.text)
        self.assertEqual(self.publish(draft).status_code, 400)
        draft["recipients"]["devices"] = [self.tv]
        self.assertEqual(self.publish(self.save(draft).json).status_code, 200)
        self.assertEqual(self.state(1)["recipients"]["devices"], [self.tv])
        self.assertEqual(self.client.get("/api/display").json["events"], [])

    def test_published_delivery_uses_confirmed_version_and_not_a_new_draft(self):
        self.client = self.owner
        self.assertEqual(self.publish(self.draft(selected=[self.tv])).status_code, 200)
        page = self.client.get("/admin/posts/1/edit")
        self.assertEqual(page.status_code, 200)
        self.assertIn("0 of 1 selected screens", page.text)
        self.assertIn('data-published-url="/admin/screens?event=1"', page.text)
        self.assertIn("No new changes", page.text)
        self.assertNotIn("data-flash-message", page.text)
        with self.db:
            self.db.execute("INSERT INTO delivery_receipts VALUES (1,1,?,1)", (self.tv,))
        state = self.state(1)
        state["recipients"]["devices"].append(self.kiosk)
        draft = self.save(state, 1).json
        self.assertIn("1 of 1 selected screens", self.client.get("/admin/posts/1/edit").text)
        self.assertEqual(self.publish(draft, 1).status_code, 200)
        self.assertIn("0 of 2 selected screens", self.client.get("/admin/posts/1/edit").text)
        state = self.state(1)
        state["recipients"].update(devices=[], shared=True)
        self.assertEqual(self.publish(self.save(state, 1).json, 1).status_code, 200)
        public = self.client.get("/admin/posts/1/edit").text
        self.assertIn("public browser does not report delivery", public)
        self.assertIn('data-published-url="/admin/posts"', public)
        self.assertNotIn("0 of 0", public)

    def test_delivery_read_is_versioned_scoped_and_does_not_extend_sign_in(self):
        self.assertEqual(self.publish(self.draft(selected=[self.tv, self.kiosk])).status_code, 200)
        url = "/admin/screens?event=1&delivery=1"
        page = self.client.get("/admin/posts/1/edit").text
        self.assertIn("event=1&amp;delivery=1", page)
        self.assertIn("js/admin_delivery.js", page)
        with self.db:
            self.db.execute("UPDATE admin_sessions SET seen_at=seen_at-120")
            self.db.execute("INSERT INTO delivery_receipts VALUES (1,1,?,1)", (self.tv,))
        before = self.db.execute("SELECT SUM(seen_at) FROM admin_sessions").fetchone()[0]
        response = self.client.get(url)
        self.assertEqual(response.json, {"applied": 1, "selected": 2, "version": 1})
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(before, self.db.execute("SELECT SUM(seen_at) FROM admin_sessions").fetchone()[0])
        self.assertEqual(self.client.get("/admin/screens?event=1&delivery=2").status_code, 409)
        self.assertEqual(self.client.get("/admin/screens?delivery=1").status_code, 404)
        with self.db:
            self.db.execute("DELETE FROM device_grants WHERE device_id=?", (self.tv,))
        self.assertEqual(self.client.get(url).json, {"applied": 0, "selected": 1, "version": 1})
        self.assertEqual(self.owner.get(url).json, {"applied": 1, "selected": 2, "version": 1})
        with self.db:
            self.db.execute("UPDATE events SET status='hidden' WHERE id=1")
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_staff_cannot_read_the_owners_delivery_count(self):
        staff, self.client = self.client, self.owner
        self.assertEqual(self.publish(self.draft(selected=[self.tv])).status_code, 200)
        self.assertEqual(staff.get("/admin/screens?event=1&delivery=1").status_code, 403)

    def test_staff_defaults_group_selection_publication_and_restricted_media(self):
        self.assertEqual(self.owner.post("/admin/screens", data={
            "action": "group", "name": "Both", "device": [self.tv, self.separate],
        }).status_code, 302)
        form = self.client.get("/admin/posts/create").text
        self.assertIn("Both", form)
        self.assertNotIn("Excluded", form)
        self.assertNotIn("data-shared", form)
        self.assertNotIn("data-create-tag", form)
        self.assertIn("data-create-tag", self.owner.get("/admin/posts/create").text)
        self.assertEqual(self.client.post("/admin/tags/create", headers={"Accept": "application/json"},
                                          data={"editor": "select", "name": "Unavailable"}).status_code, 403)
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

    def test_removal_checks_the_draft_created_since_the_list_was_opened(self):
        self.assertEqual(self.publish(self.draft()).status_code, 200)
        page = self.owner.get("/admin/posts").text
        self.assertIn('name="draftSet" value=""', page)
        edit = self.state(1)
        request = {"baseVersion": edit["baseVersion"], "draftSet": ""}
        edit["text"] = "New unsent draft"
        self.assertEqual(self.save(edit, 1).status_code, 200)
        self.assertEqual(self.owner.post("/admin/posts/1/delete", data=request).status_code, 409)
        self.assertEqual(self.state(1)["text"], "New unsent draft")
        self.assertNotIn('name="draftSet" value=""', self.owner.get("/admin/posts").text)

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

    def test_staff_grant_removal_limits_status_and_prevents_reuse(self):
        self.assertEqual(self.publish(self.draft()).status_code, 200)
        edit = self.state(1)
        edit["text"] = "Change"
        draft = self.save(edit, 1).json
        self.assertEqual(self.owner.post("/admin/screens", data={
            "action": "grants", "user_id": 2, "device": [self.kiosk],
        }).status_code, 302)
        self.assertEqual(self.publish(draft, 1).status_code, 403)
        self.assertEqual(self.client.get("/admin/screens?event=1").text.count("<article data-screen>"), 1)
        self.assertIn("Applied 0 / 1", self.client.get("/admin/posts").text)
        self.assertIn("Applied 0 / 2", self.owner.get("/admin/posts").text)

    def test_parent_approval_checked_for_management_and_revoke_cascades_through_admin(self):
        child = secrets.token_hex(16)
        key = "management_parent." + child
        with self.db:
            self.db.execute(
                "INSERT INTO devices VALUES (?, 'Staff', 'windows', randomblob(32), 'management', 'en', 60, 1, 0, 1, NULL)",
                (child,),
            )
            self.db.execute("INSERT INTO settings VALUES (?,?, 'now')", (key, self.tv))
        account = browser_client(self.app)
        account.environ_base.update({
            "screen_axis.management_device": child, "screen_axis.management_session": secrets.token_hex(16),
        })
        self.assertEqual(account.post("/admin/login", data=self.staff).status_code, 302)
        self.assertEqual(account.get("/admin/posts").status_code, 200)
        for parent in (self.device, secrets.token_hex(16)):
            with self.db:
                self.db.execute("UPDATE settings SET value=? WHERE key=?", (parent, key))
            self.assertEqual(account.get("/admin/posts").status_code, 403)
        with self.db:
            self.db.execute("UPDATE settings SET value=? WHERE key=?", (self.tv, key))
        self.assertEqual(self.owner.post("/admin/screens", data={
            "action": "revoke", "device_id": self.tv, "confirm": "yes",
        }).status_code, 302)
        devices = self.db.execute(
            "SELECT management_allowed,revoked_at FROM devices WHERE id IN (?,?)", (child, self.tv),
        ).fetchall()
        self.assertIsNotNone(devices[0]["revoked_at"])
        self.assertEqual([tuple(row) for row in devices], [(0, devices[0]["revoked_at"])] * 2)
        self.assertEqual(account.get("/admin/posts").status_code, 403)
        self.assertEqual(self.owner.get("/admin/screens").status_code, 200)

    def test_staff_password_work_is_bounded_and_precedes_the_write_lock(self):
        fields = {"action": "create", "username": "colleague", "password": secrets.token_urlsafe(24)}
        slots = self.app.extensions["password_workers"]
        for _ in range(2):
            self.assertTrue(slots.acquire(blocking=False))
        try:
            self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 429)
        finally:
            slots.release()
            slots.release()
        with patch("kiosk.features.admin.devices.generate_password_hash") as password_hash:
            def authorize(_password):
                self.assertFalse(get_database().in_transaction)
                return "unused"
            password_hash.side_effect = authorize
            self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 302)
            password_hash.assert_called_once()

    def test_exit_grants_require_approved_admin_and_password_without_enabling_ordinary_http(self):
        fields = {"action": "exit_code", "device_id": self.kiosk, "password": self.auth["password"]}
        self.assertNotIn("data-exit-issue", self.client.get("/admin/screens").text)
        self.assertEqual(self.client.post("/admin/screens", data=fields).status_code, 403)
        self.assertEqual(self.owner.post("/admin/screens", data={**fields, "password": "no"}).status_code, 401)
        self.assertEqual(self.owner.post("/admin/screens", data={**fields, "device_id": self.tv}).status_code, 409)
        self.assertIn("data-exit-issue", self.owner.get("/admin/screens").text)
        result = self.owner.post("/admin/screens", data=fields)
        self.assertEqual(result.status_code, 200)
        self.assertIn("no-store", result.headers["Cache-Control"])
        code = result.json["code"]
        self.assertRegex(code, "^[0-9]{16}$")
        self.assertNotIn(code, self.owner.get("/admin/screens").text)
        self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 409)
        with self.db:
            self.db.execute("DELETE FROM settings WHERE key='access_mode'")
        http = browser_client(self.app)
        self.assertEqual(http.get("/admin/screens").status_code, 404)
        self.assertEqual(http.post("/admin/login", data=self.auth).status_code, 302)
        self.assertEqual(http.get("/admin/screens").status_code, 404)
        self.assertEqual(http.post("/admin/screens", data=fields).status_code, 404)
        legacy = self.sign_in(self.auth)
        page = legacy.get("/admin/screens")
        self.assertEqual(page.status_code, 200)
        self.assertIn("data-exit-issue", page.text)
        self.assertNotIn("Screen A", page.text)
        self.assertNotIn('name="action" value="grants"', page.text)
        self.assertEqual(legacy.post("/admin/screens", data={"action": "retry", "device_id": self.tv}).status_code, 404)
        self.assertEqual(self.db.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()[0], "1")
