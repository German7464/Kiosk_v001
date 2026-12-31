import hashlib
import io
import json
import re
import secrets
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlencode, urlsplit
from zipfile import ZipFile

from kiosk.core.diagnostic_review import overview
from kiosk.features.admin.drafts import DEFAULT_FRAME
from kiosk.features.devices.management import revoke_device
from kiosk.features.devices.receipts import record_report
from kiosk.features.training.course import CHAPTERS
from tests import test_recipients
from tests.test_device_receipts import report
from tests.test_post_editor import image


PREFIX = "/admin/training"
EDITOR = "/admin/posts/create"
DRAFT = "/admin/posts/0/draft"
PUBLISH = "/admin/posts/0/publish"


def course(page):
    return json.loads(re.search(r'id="training-data">([^<]+)</script>', page.text)[1])


def token(page):
    return re.search(r'name="csrf-token" content="([^"]+)"', page.text)[1]


class TrainingIsolationTests(unittest.TestCase):
    def setUp(self):
        self.work = self.site()
        self.client = self.work.client

    def site(self):
        fixture = test_recipients.RecipientTests()
        self.addCleanup(fixture.doCleanups)
        fixture.tv, fixture.kiosk, fixture.separate = (secrets.token_hex(16) for _ in range(3))
        fixture.setUp()
        return fixture

    def start(self, action="start"):
        start = self.client.post(PREFIX, data={"action": action, "chapter": "publish"})
        self.assertEqual(start.status_code, 200)
        self.prefix = start.json["url"].removesuffix("/admin/posts")
        self.assertRegex(self.prefix, r"^/admin/training/[0-9a-f]{32}$")
        page = self.client.get(self.prefix + EDITOR)
        self.assertEqual(page.status_code, 200)
        self.csrf = token(page)
        self.training = course(page)
        return page

    def write(self, route, fields, status=200):
        response = self.client.post(self.prefix + route, headers={"X-CSRF-Token": self.csrf}, data=fields)
        response.request.input_stream.close()
        self.assertEqual(response.status_code, status, route)
        return response

    def event(self, step, action="enter", chapter="publish", **extra):
        return self.write("/event", {"action": action, "id": secrets.token_hex(16),
                                     "chapter": chapter, "step": step, **extra})

    def save(self, state, photo=None, status=200):
        fields = {"revision": state["revision"], "baseVersion": state["baseVersion"],
                  "operation": secrets.token_hex(16)}
        if photo:
            fields.update(target="photo", media=(io.BytesIO(photo), "private-name.png"))
            state["frames"].append({**DEFAULT_FRAME, "source": "upload"})
        fields["state"] = json.dumps(state)
        return self.write(DRAFT, fields, status).json

    def example(self, page):
        state = json.loads(re.search(r"data-state='([^']+)'", page.text)[1])
        self.assertCountEqual(state["recipients"]["devices"], self.training["state"]["targets"])
        self.assertEqual(len(state["recipients"]["devices"]), 2)
        self.assertNotIn("data-screen-choice", page.text)
        self.event("text")
        state["text"] = "Practice text stays private"
        self.event("photo")
        with self.client.get(self.prefix + "/sample") as sample:
            self.assertEqual(sample.mimetype, "image/jpeg")
            state = self.save(state, sample.data)
        self.event("save")
        state = self.save(state)
        self.event("preview")
        preview = self.client.get(self.prefix + "/admin/posts/0/preview/tv")
        self.assertEqual(preview.status_code, 200)
        self.assertIn(state["text"], preview.text)
        self.event("targets")
        self.assertCountEqual(state["recipients"]["devices"], self.training["state"]["targets"])
        return self.save(state)

    def send(self, state):
        self.event("send")
        fields = {"revision": state["revision"], "operation": secrets.token_hex(16)}
        result = self.write(PUBLISH, fields).json
        self.assertEqual(result["url"], self.prefix + "/admin/posts")
        return fields

    def snapshot(self):
        rows = {name: list(self.work.db.execute(f"SELECT * FROM {name}")) for name in (
            "events", "post_drafts", "post_access", "post_recipients", "users", "devices", "device_grants", "settings",
        )}
        media = {
            path: hashlib.sha256(path.read_bytes()).digest()
            for name in ("PUBLIC_UPLOAD_DIR", "PRIVATE_UPLOAD_DIR")
            for path in self.work.app.config[name].rglob("*") if path.is_file()
        }
        return rows, media

    def test_sample_media_preview_and_lost_reply_do_not_touch_work_draft_or_public_display(self):
        working = self.work.add_photo(self.work.draft("Unrelated normal draft"), media=image())
        before = self.snapshot()
        normal = self.client.get(EDITOR)
        page = self.start()
        scope = re.compile('data-recovery-scope="([^"]+)"')
        self.assertNotEqual(scope.search(page.text)[1], scope.search(normal.text)[1])
        self.assertNotIn(self.prefix + "/static/", page.text)
        self.assertNotIn("Unrelated normal draft", page.text)
        self.assertNotIn("data-admin-maintenance", page.text)
        self.assertFalse(self.training["state"]["lab"])
        state = self.example(page)
        photo = state["frames"][0]["photo"]
        self.assertTrue(photo.startswith(self.prefix + "/admin/posts/"))
        with self.client.get(photo) as response:
            self.assertEqual((response.status_code, response.mimetype), (200, "image/jpeg"))
            self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(self.work.owner.get(photo).status_code, 410)
        public = self.work.app.test_client()
        self.assertEqual(public.get(photo).status_code, 404)
        self.assertEqual(public.get(PREFIX).status_code, 404)
        self.write(PUBLISH, {"revision": state["revision"], "operation": secrets.token_hex(16)}, 403)
        fields = self.send(state)
        receipt = self.prefix + "/admin/posts/0/result/" + fields["operation"]
        stored = self.client.get(receipt).json
        self.assertEqual((stored["kind"], stored["result"]), ("publish", 1))
        self.assertEqual(stored["url"], self.prefix + "/admin/posts")
        self.write(PUBLISH, fields, 409)
        self.assertEqual(self.client.get(receipt.replace("/0/", "/1/")).json, {"result": None})
        self.assertEqual(self.client.get(receipt.removeprefix(self.prefix)).json, {"result": None})
        facts = self.client.get(self.prefix + "/status").json
        self.assertEqual((facts["version"], facts["selected"], facts["applied"]), (1, 2, 0))
        listing = self.client.get(self.prefix + "/admin/posts").text
        published_url = re.search('src="([^"]+/published-media/[^"]+)"', listing)[1]
        with self.client.get(published_url) as response:
            self.assertEqual(response.status_code, 200)
        self.assertEqual(public.get(published_url).status_code, 404)
        self.assertEqual(public.get("/api/display").json["events"], [])
        self.assertEqual(self.work.state(), working)
        self.assertEqual(before, self.snapshot())
        archive = self.work.owner.get("/admin/diagnostics/download/logs?filtered=1&mode=training&run=" + self.training["run"])
        self.assertEqual(archive.status_code, 200)
        with ZipFile(io.BytesIO(archive.data)) as logs:
            data = b"".join(logs.read(name) for name in logs.namelist())
            for private in (self.csrf, self.prefix.rsplit("/", 1)[1], fields["operation"], state["text"], "private-name.png"):
                self.assertNotIn(private.encode(), data)
            rows = list(map(json.loads, logs.read("logs.jsonl").splitlines()))
        self.assertEqual(sum(r["action"] == "publish" and r["result"] == "saved" for r in rows), 1)
        self.assertTrue(any(r["action"] == "result" and r["confirmation"] == "server" for r in rows))
        self.assertFalse(any(r["confirmation"] == "receipt" for r in rows))

    def test_ticket_and_csrf_cannot_be_reused_in_work_another_session_or_after_pause(self):
        normal = token(self.client.get(EDITOR))
        before = self.snapshot()
        state = self.example(self.start())
        self.assertNotEqual(self.csrf, normal)
        fields = {"operation": secrets.token_hex(16), "revision": state["revision"]}
        self.assertEqual(self.client.post(PUBLISH + "?training=1", data=fields,
                                          headers={"X-CSRF-Token": self.csrf}).status_code, 403)
        self.assertEqual(self.client.post(self.prefix + PUBLISH, data=fields,
                                          headers={"X-CSRF-Token": normal}).status_code, 403)
        same_user = self.work.sign_in(self.work.staff)
        self.assertEqual(same_user.get(self.prefix + "/status").status_code, 410)
        self.assertEqual(self.work.owner.get(self.prefix + "/status").status_code, 410)
        for path in ("/admin/settings", "/admin/screens", "/admin/diagnostics", "/admin/posts/1/tags",
                     "/admin/update/status", "/api/display"):
            self.assertEqual(self.client.get(self.prefix + path).status_code, 404, path)
        for path in ("/admin/screens", "/admin/password/change", "/admin/posts/create", "/admin/update/ack"):
            self.write(path, {"action": "test"}, 404)
        old_prefix, old_csrf = self.prefix, self.csrf
        self.event("targets", "exit")
        self.save(state, status=410)
        self.write(PUBLISH, fields, 410)
        self.assertEqual(self.client.get(state["frames"][0]["photo"]).status_code, 410)
        resumed = self.start("resume")
        self.assertNotEqual(self.prefix, old_prefix)
        self.assertNotEqual(self.csrf, old_csrf)
        self.assertEqual(self.training["state"]["revision"], state["revision"])
        restored = json.loads(re.search(r"data-state='([^']+)'", resumed.text)[1])
        self.assertEqual(restored["frames"][0]["source"], state["frames"][0]["source"])
        self.assertNotIn(old_prefix, resumed.text)
        for variant in ("photo", "thumb"):
            path = restored["frames"][0][variant]
            self.assertTrue(path.startswith(self.prefix + "/admin/posts/"))
            with self.client.get(path) as response:
                self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get(old_prefix + "/status").status_code, 410)
        self.assertEqual(before, self.snapshot())

    def test_material_actions_can_be_confirmed_after_lost_replies_and_reload(self):
        lab = self.site()
        self.work.app.config["TRAINING_SITE"] = lab.app, [lab.tv, lab.kiosk], 2
        before = self.snapshot()
        self.send(self.example(self.start()))
        status = self.prefix + "/status"
        listing = self.prefix + "/admin/posts"
        initial = self.client.get(status).json
        post = initial["post"]
        self.assertEqual(initial["deleted"], 0)
        for step in ("hide", "show", "delete"):
            self.event(step, chapter="materials")
            path = f"/admin/posts/{post}/" + ("delete" if step == "delete" else "toggle")
            version = lab.db.execute("SELECT updated_at FROM events WHERE id=?", (post,)).fetchone()[0]
            self.write(path, {"baseVersion": "stale"}, 409)
            self.write("/event", dict(action="complete", id=secrets.token_hex(16),
                                      chapter="materials", step=step), 409)
            self.assertEqual(self.client.get(status).json["post"], post)
            self.event(step, "retry", "materials")
            self.write(path, {"baseVersion": version}, 302)
            recovered = self.client.get(status).json
            reloaded = course(self.client.get(listing))
            self.assertEqual(reloaded["step"], step)
            for key in ("post", "version", "active", "shown", "deleted"):
                self.assertEqual(reloaded["state"][key], recovered[key], key)
            if step == "delete":
                self.assertEqual((recovered["post"], recovered["deleted"]), (0, post))
            else:
                self.assertEqual((recovered["post"], recovered["deleted"]), (post, 0))
                self.assertEqual((recovered["active"], recovered["shown"]), (step == "show", step == "show"))
            self.write(path, {"baseVersion": version}, 409)
            self.event(step, "complete", "materials")
        self.assertEqual(self.snapshot(), before)

    def test_lab_allows_only_two_dedicated_devices_and_current_receipts(self):
        lab = self.site()
        self.work.app.config["TRAINING_SITE"] = lab.app, [lab.tv, lab.kiosk], 2
        before = self.snapshot()
        state = self.example(self.start())
        self.assertTrue(self.training["state"]["lab"])
        self.assertNotIn(lab.separate, self.training["state"]["targets"])
        for extra in ({"shared": True}, {"devices": [lab.separate]}, {"devices": [self.work.tv]}):
            self.save({**state, "recipients": {**state["recipients"], **extra}}, status=403)
        fields = self.send(state)
        self.event("delivery")
        endpoint = self.prefix + "/status"
        facts = self.client.get(endpoint).json
        event, version = facts["post"], facts["version"]
        self.assertEqual((facts["selected"], facts["applied"]), (2, 0))
        scope = SimpleNamespace(mode="tv", posts=[(event, version)])
        for device, generation, expected in ((lab.tv, 1, 0), (lab.tv, 2, 1), (lab.tv, 2, 1), (lab.kiosk, 2, 2)):
            with lab.db:
                record_report(lab.db, device, scope, report(generation, event), 2, current=True)
            self.assertEqual(self.client.get(endpoint).json["applied"], expected)
        rows = overview(self.work.app.config["INSTANCE_DIR"] / "logs")["logs"]
        self.assertEqual([(r["applied"], r["post"], r["publication_version"]) for r in reversed(rows)
                          if r["confirmation"] == "receipt"], [(count, event, version) for count in (0, 1, 2)])
        self.assertEqual(lab.app.test_client().get("/api/display").json["events"], [])
        self.assertEqual(self.client.get(self.prefix + "/admin/posts/1/edit").status_code, 200)
        self.write("/admin/posts/1/delete", {}, 409)
        for step in ("hide", "show"):
            self.event(step, chapter="materials")
            version = lab.db.execute("SELECT updated_at FROM events WHERE id=?", (event,)).fetchone()[0]
            self.write(f"/admin/posts/{event}/toggle", {"baseVersion": version}, 302)
        updated = self.client.get(endpoint).json
        self.assertEqual((updated["post"], updated["version"], updated["selected"], updated["applied"]), (event, 3, 2, 0))
        recovered = self.client.get(self.prefix + "/admin/posts/0/result/" + fields["operation"]).json
        self.assertEqual(recovered["result"], event)
        self.event("delete", chapter="materials")
        version = lab.db.execute("SELECT updated_at FROM events WHERE id=?", (event,)).fetchone()[0]
        self.write(f"/admin/posts/{event}/delete", {"baseVersion": version}, 302)
        self.assertEqual(self.client.get(endpoint).json["post"], 0)
        rows = overview(self.work.app.config["INSTANCE_DIR"] / "logs")["logs"]
        self.assertEqual([(r["action"], r["post"], r["publication_version"]) for r in reversed(rows)
                          if r["action"] in ("result", "delete")], [("result", event, 1), ("delete", event, 3)])
        with lab.db:
            lab.db.execute("UPDATE devices SET revoked_at=1234 WHERE id=?", (lab.tv,))
        self.assertEqual(self.client.get(endpoint).status_code, 403)
        self.assertEqual(before, self.snapshot())

    def test_receipt_after_pause_reaches_the_same_journal_without_reopening_practice(self):
        from kiosk.features.devices.receipts import delivery_totals
        from kiosk.features.training.storage import observe_deliveries

        lab = self.site()
        self.work.app.config["TRAINING_SITE"] = lab.app, [lab.tv, lab.kiosk], 2
        self.send(self.example(self.start()))
        facts = self.client.get(self.prefix + "/status").json
        post = facts["post"]
        scope = SimpleNamespace(mode="tv", posts=[(post, facts["version"])])
        site = lab.db.execute("SELECT server_id FROM site_identity").fetchone()[0]
        self.event("delivery", "exit")
        for device in (lab.tv, lab.kiosk):
            with lab.db:
                record_report(lab.db, device, scope, report(2, post), 2, current=True)
            entry = delivery_totals(lab.db)[post]
            with self.work.app.app_context():
                observe_deliveries(site, [{**entry, "version": entry["version"] + 1}])
                observe_deliveries(site, [entry])
                observe_deliveries(site, [entry])
        records = overview(self.work.app.config["INSTANCE_DIR"] / "logs")["logs"]
        self.assertEqual([(r["applied"], r["run"]) for r in reversed(records) if r["action"] == "delivery"],
                         [(n, self.training["run"]) for n in (0, 1, 2)])

    def test_lab_cannot_use_the_live_installation_for_practice(self):
        self.work.app.config["TRAINING_SITE"] = self.work.app, [self.work.tv, self.work.kiosk], 2
        before = self.snapshot()
        start = self.client.post(PREFIX, data={"action": "start", "chapter": "publish"})
        self.assertEqual(self.client.get(start.json["url"]).status_code, 409)
        self.assertEqual(self.snapshot(), before)

    def test_completion_cannot_claim_unsaved_media_unpublished_post_or_missing_receipts(self):
        page = self.start()

        def claim(step, chapter="publish"):
            self.write("/event", dict(action="complete", id=secrets.token_hex(16),
                                      chapter=chapter, step=step), 409)

        for step in ("photo", "save", "targets", "send", "delivery"):
            claim(step)
        claim("delete", "materials")
        self.assertEqual(course(self.client.get(PREFIX))["marks"], {})
        state = self.example(page)
        for step in ("photo", "save", "targets"):
            self.event(step, "complete")
        claim("send")
        self.send(state)
        self.event("send", "complete")
        claim("delivery")
        self.assertEqual(course(self.client.get(PREFIX))["marks"],
                         {"publish." + step: "done" for step in ("photo", "save", "targets", "send")})

    def test_finish_removes_only_the_current_practice_draft(self):
        before = self.snapshot()
        original = self.example(self.start())
        first = self.prefix
        self.example(self.start())
        self.event("logs", "finish", chapter="service")
        self.start("resume")
        self.assertEqual(self.training["state"]["revision"], "")
        self.assertEqual(self.client.get(first + "/status").json["revision"], original["revision"])
        self.assertEqual(self.snapshot(), before)

    def test_management_envelope_preserves_scoped_forms_and_rechecks_approval(self):
        from kiosk.device_transport.management import dispatch, pack, unpack
        from kiosk.device_transport.protocol import TransportError

        state = self.example(self.start())
        device = self.work.device
        cookie = self.client.get_cookie(self.work.app.config["SESSION_COOKIE_NAME"])
        headers = {"Cookie": cookie.key + "=" + cookie.value, "X-CSRF-Token": self.csrf,
                   "Content-Type": "application/x-www-form-urlencoded"}
        metadata = {"session": self.client.environ_base["screen_axis.management_session"],
                    "method": "POST", "path": self.prefix + "/event", "query": "", "headers": headers}

        def send(body=b"", **changes):
            envelope = pack({**metadata, **changes}, body)
            return unpack(dispatch(self.work.app, self.work.db, device, "127.0.0.1", envelope))

        fields = urlencode({"id": secrets.token_hex(16), "chapter": "publish", "step": "send",
                            "action": "enter"}).encode("ascii")
        response, result = send(fields)
        self.assertEqual((response["status"], json.loads(result)), (200, {"ok": True}))
        self.assertEqual(send(fields, session=secrets.token_hex(16))[0]["status"], 403)
        with self.assertRaisesRegex(TransportError, "invalid_request"):
            send(fields, headers={**headers, "X-Training": "1"})
        photo = urlsplit(state["frames"][0]["photo"])
        response, data = send(method="GET", path=photo.path, query=photo.query)
        self.assertEqual((response["status"], response["headers"]["Content-Type"]), (200, "image/jpeg"))
        self.assertGreater(len(data), 0)
        with self.work.db:
            self.assertTrue(revoke_device(self.work.db, device, int(time.time())))
        with self.assertRaisesRegex(TransportError, "management_denied"):
            send(method="GET", path=self.prefix + "/status")

    def test_reconnect_deduplicates_interactions_and_other_device_only_receives_progress(self):
        state = self.example(self.start())
        event = secrets.token_hex(16)
        self.event("photo", "retry", id=event)
        self.event("menu", "complete", chapter="welcome")
        self.event("photo", "retry", id=event)
        data = course(self.client.get(self.prefix + "/admin/posts"))
        self.assertEqual((data["chapter"], data["step"]), ("welcome", "menu"))
        rows = overview(self.work.app.config["INSTANCE_DIR"] / "logs")["logs"]
        self.assertEqual([row["attempt"] for row in rows if row["action"] == "retry"], [2])
        previous = self.prefix
        device = secrets.token_hex(16)
        with self.work.db:
            self.work.db.execute(
                "INSERT INTO devices VALUES (?, 'Phone', 'android', randomblob(32), 'management', 'ru', 60, 1, 0, 1, NULL)",
                (device,),
            )
        self.work.device = device
        self.client = self.work.sign_in(self.work.staff)
        self.assertEqual(self.client.get(previous + "/status").status_code, 410)
        self.assertEqual(self.client.get(state["frames"][0]["photo"]).status_code, 410)
        self.assertEqual(course(self.client.get(PREFIX))["marks"]["welcome.menu"], "done")
        fresh = self.start("resume")
        self.assertNotEqual(self.prefix, previous)
        self.assertEqual(self.training["state"]["revision"], "")
        self.assertNotIn(state["text"], fresh.text)
        self.assertEqual(self.work.client.get(previous + "/status").json["revision"], state["revision"])
        self.assertEqual(self.client.get("/admin/diagnostics?mode=training").status_code, 403)

    def test_chapter_upgrade_continues_at_surviving_step_and_preserves_other_marks(self):
        self.start()
        self.event("menu", "complete", chapter="welcome")
        self.event("text", "skip_step")
        self.event("photo", "exit")
        chapter = CHAPTERS["publish"]
        revised = {"version": chapter["version"] + 1,
                   "steps": {key: value for key, value in chapter["steps"].items() if key != "photo"}}
        with patch.dict(CHAPTERS, publish=revised):
            self.start("resume")
            self.assertEqual(self.training["step"], "save")
            self.assertEqual(self.training["marks"]["welcome.menu"], "done")
            self.assertNotIn("publish.text", self.training["marks"])
        self.client = self.work.owner
        self.start()
        self.assertEqual(self.training["marks"], {})

    def test_skip_and_resume_keep_achievements_and_distinguish_pending_from_done(self):
        self.start()
        self.event("menu", "complete", chapter="welcome")
        self.event("controls", "skip_chapter", chapter="welcome")
        self.event("find", "skip_step", chapter="devices")
        self.event("approval", "error", chapter="devices", reason="permission")
        self.event("delivery", "wait")
        self.event("save", "enter")
        self.event("save", "contents")
        self.assertEqual(self.client.get(self.prefix + "/status").status_code, 410)
        menu = course(self.client.get(PREFIX))
        self.assertEqual(menu["resume"], self.training["run"])
        self.assertEqual(menu["marks"], {
            "welcome.menu": "done", "welcome.controls": "skipped", "devices.find": "skipped",
            "devices.approval": "unavailable", "publish.delivery": "pending",
        })
        self.start("resume")
        self.assertEqual((self.training["chapter"], self.training["step"]), ("publish", "save"))
        self.event("save", "skip_all")
        self.assertEqual(self.client.get(self.prefix + "/status").status_code, 410)
        self.start("resume")
        expected = {chapter + "." + step: "skipped" for chapter, item in CHAPTERS.items() for step in item["steps"]}
        self.assertEqual(self.training["current"], {**expected, **menu["marks"]})
        self.assertEqual(self.training["marks"], self.training["current"])
        self.assertEqual((self.training["chapter"], self.training["step"]), ("publish", "save"))
        self.assertEqual(self.training["run"], menu["resume"])

    def test_separate_training_tabs_share_progress_without_moving_each_others_cursor(self):
        self.start()
        self.event("photo")
        first_prefix, first_csrf = self.prefix, self.csrf
        self.start()
        second_prefix = self.prefix
        self.assertNotEqual(first_prefix, second_prefix)
        self.event("menu", "complete", chapter="welcome")
        self.event("targets")
        self.prefix, self.csrf = first_prefix, first_csrf
        first = course(self.client.get(first_prefix + EDITOR))
        self.assertEqual(first["marks"], {"welcome.menu": "done"})
        self.assertEqual((first["chapter"], first["step"]), ("publish", "photo"))
        self.event("photo", "skip_step")
        self.event("save", "exit")
        second = course(self.client.get(second_prefix + EDITOR))
        self.assertEqual((second["chapter"], second["step"]), ("publish", "targets"))
        self.assertEqual(second["marks"].get("publish.photo"), "skipped")
        self.assertEqual(self.client.get(first_prefix + EDITOR).status_code, 410)

    def test_selecting_a_topic_preserves_the_paused_exercise_but_start_is_fresh(self):
        state = self.example(self.start())
        first = self.training["run"]
        self.event("targets", "contents")
        for chapter in ("welcome", "publish"):
            result = self.client.post(PREFIX, data={"action": "chapter", "chapter": chapter})
            listing = self.client.get(result.json["url"])
            self.prefix = result.json["url"].removesuffix("/admin/posts")
            self.csrf = token(listing)
            current = course(listing)
            self.assertEqual((current["chapter"], current["run"]), (chapter, first))
            self.assertEqual(current["state"]["revision"], state["revision"])
            self.event(current["step"], "exit", chapter)
        self.start()
        self.assertNotEqual(first, self.training["run"])
        self.assertEqual(self.training["state"]["revision"], "")
