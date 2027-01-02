import secrets
import unittest
from unittest.mock import Mock, patch

from werkzeug.security import generate_password_hash

from kiosk.core.appearance import BUILTINS, SCREEN_AXIS
from kiosk.database import get_database

from kiosk.features.admin import appearance, feed_review
from kiosk.features.devices import feeds
from kiosk.updates.device_schema import verify_feeds
from tests import test_group_feeds


class ContentPanelTests(unittest.TestCase):
    def setUp(self):
        fixture = test_group_feeds.GroupSite()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.site = fixture
        self.db = fixture.db
        self.owner = fixture.owner
        self.worker = fixture.client
        with self.db:
            feeds.put(self.db, "model", feeds.WORKSPACE)

    def state(self, client):
        response = client.get("/admin/workspace/status")
        self.assertEqual(response.status_code, 200)
        return response.json

    def change(self, client, op, group, ids=None, **fields):
        fields.setdefault("revision", self.state(client)["revision"])
        return client.post("/admin/workspace/action", json=dict(op=op, group=group, ids=ids, **fields))

    def test_management_palette_is_shared_with_the_panel(self):
        for theme, palette in BUILTINS.items():
            with self.subTest(theme=theme):
                with self.db:
                    appearance.activate(self.db, theme, palette)
                changed = {key for key, value in palette.items() if SCREEN_AXIS[key] != value}
                for path in ("/admin/posts", "/admin/screens", "/admin/tags", "/admin/diagnostics", "/admin"):
                    response = self.owner.get(path)
                    self.assertEqual(response.status_code, 200, path)
                    html = response.get_data(as_text=True)
                    edits = html.split('data-theme-edits="', 1)[1].split('"', 1)[0].split()
                    self.assertEqual(set(edits), changed, path)
                    self.assertIn("--theme-panel:" + palette["panel"], html)

    def test_management_home_and_panel_share_navigation(self):
        for client in (self.owner, self.worker):
            home = client.get("/admin")
            self.assertEqual(home.status_code, 200)
            self.assertIn(b' class="workspace-account-header"', home.data)
            self.assertNotIn(b"content_panel.js", home.data)
            for page in (home, client.get("/admin/posts"), client.get("/admin/sessions")):
                self.assertEqual(page.status_code, 200)
                menu = page.data.split(b'class="workspace-nav"', 1)[1].split(b"</nav>", 1)[0]
                self.assertIn(b'aria-controls="workspace-links"', page.data)
                self.assertIn(b'admin_sidebar.js', page.data)
                profile = menu.split(b'class="workspace-profile"', 1)[1].split(b"</details>", 1)[0]
                self.assertEqual(profile.count(b"<a "), 2)
                for target in (b'href="/admin"', b'href="/admin/sessions"'):
                    self.assertIn(target, profile)
                    self.assertEqual(menu.count(target), 1)
                self.assertIn(b"data-sessions=", profile)
                self.assertNotIn(b"/admin/screens?service=1", menu)
                self.assertNotIn(b"/admin#account", menu)
                self.assertIn(self.state(client)["me"]["name"], menu.decode())
                self.assertEqual(menu.count(b'href="/admin/posts"'), 1)
                self.assertIn(b'href="/admin"', menu)
                self.assertEqual(menu.count(b'aria-current="page"'), 1)
                self.assertNotIn(b'href="/admin/screens"', menu)
                self.assertEqual(b'/admin/tags' in menu, client is self.owner)
        self.assertIn(b'workspace-nav', self.owner.get("/admin/screens").data)

    def test_account_save_releases_writer_during_hash_and_returns_current_panel(self):
        def unlocked_hash(value):
            self.assertFalse(get_database().in_transaction)
            return generate_password_hash(value)

        state = self.state(self.owner)
        fields = dict(action="create", username="panel-test", password=secrets.token_urlsafe(16),
                      group=0, role="staff", workspace_revision=state["revision"], workspace_snapshot="1")
        with patch("kiosk.features.admin.devices.generate_password_hash", side_effect=unlocked_hash) as hashing:
            response = self.owner.post("/admin/screens", data=fields)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.cache_control.no_store)
            panel = response.json["panel"]
            person = next(p for p in panel["people"] if p["name"] == fields["username"])
            self.assertEqual(person["group"], 0)
            self.assertNotIn(fields["password"], response.text)
            self.assertNotIn("password_hash", response.text)
            self.assertNotEqual(panel["revision"], fields["workspace_revision"])
            fields.update(action="edit_account", user_id=person["id"], password="", username="renamed")
            self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 409)
            fields.update(workspace_revision=panel["revision"])
            self.assertEqual(self.owner.post("/admin/screens", data=fields).status_code, 200)
            hashing.assert_called_once()
        self.assertIn(b"admin_password.js", self.owner.get("/admin/screens").data)

    def test_panel(self):
        for url in ("/admin/posts", "/admin/screens", "/admin/screens?service=1", "/admin/posts/create?group=1"):
            self.assertEqual(self.owner.get(url).status_code, 200)
        self.assertIn(b"content_panel.js", self.worker.get("/admin/posts").data)
        self.assertEqual(self.worker.get("/admin/screens").status_code, 403)
        self.assertFalse(self.state(self.worker)["people"])
        self.assertFalse(self.state(self.worker)["screens"])
        self.assertFalse(self.state(self.worker)["items"][0]["edit"])
        self.assertEqual(self.change(self.worker, "copy", 2, [1]).status_code, 403)
        self.assertEqual(self.change(self.worker, "copy", 3, [1]).status_code, 200)
        self.assertEqual(self.change(self.worker, "delete", 3, [1]).status_code, 403)
        self.assertFalse(feeds.feed(self.db, self.site.kiosk))
        self.assertEqual(self.change(self.owner, "copy", 2, [1]).status_code, 200)
        stamp = self.state(self.owner)["revision"]
        self.assertEqual(self.change(self.owner, "detach", 1, [1]).status_code, 200)
        self.assertTrue(feeds.detached(self.db, 1))
        self.assertFalse(feeds.feed(self.db, self.site.tv))
        self.assertEqual(self.change(self.owner, "delete", 1, [1], revision=stamp).status_code, 409)
        self.assertEqual(self.change(self.owner, "copy", 1, [1]).status_code, 200)
        self.assertTrue(feeds.feed(self.db, self.site.tv))
        self.assertEqual(self.change(self.owner, "delete", 1, [1]).status_code, 200)
        self.assertEqual(len(self.state(self.owner)["items"]), 2)
        self.assertTrue(feeds.feed(self.db, self.site.kiosk))
        verify_feeds(self.db)

    def test_transfer(self):
        fields = dict(symbol="coffee", name="Cafe", mode="tv", language="ru", volume="25", theme="")
        result = self.change(self.owner, "group", 0, fields=fields, create=True)
        self.assertEqual(result.status_code, 200)
        target = result.json["group"]
        self.assertEqual(feeds.value(self.db, f"symbol.{target}"), "coffee")
        self.assertEqual(self.change(self.owner, "move", 1, users=[2]).status_code, 200)
        self.assertEqual(self.change(self.owner, "removeGroup", target, old=1).status_code, 200)
        self.assertEqual(feeds.work(self.db, 2), target)
        self.assertEqual(feeds.placement(self.db, 1), target)
        self.assertEqual(feeds.display(self.db, self.site.tv), target)
        self.assertEqual(self.change(self.owner, "removeGroup", target, old=0).status_code, 400)
        verify_feeds(self.db)

    def test_enrollment_destination_is_checked_on_server(self):
        for client, selected, expected in ((self.owner, None, 0), (self.owner, 2, 2), (self.worker, 2, 3)):
            enrollment = Mock()
            enrollment.approve.return_value = self.site.tv
            client.environ_base["screen_axis.enrollment"] = enrollment
            with self.db:
                feeds.move_screen(self.db, self.site.tv, 0)
            form = dict(action="approve", match="yes", name="Unit", mode="tv", language="ru", volume="45")
            if selected is not None:
                form["group"] = selected
            self.assertEqual(client.post("/admin/screens/pair", data=form).status_code, 302)
            self.assertEqual(feeds.display(self.db, self.site.tv), expected)

    def test_transition(self):
        with self.site.app.test_request_context(), self.db as db:
            db.execute("BEGIN IMMEDIATE")
            feeds.put(db, "model", feeds.MODEL)
            plan, _, _ = feed_review.proposal(db)
            feed_review.isolate(db, plan, 1)
            verify_feeds(db)
            self.assertNotEqual(feeds.feed(db, self.site.tv), feeds.feed(db, self.site.kiosk))
            self.assertTrue(feeds.feed(db, self.site.kiosk))
            self.assertFalse(feeds.feed(db, self.site.separate))
