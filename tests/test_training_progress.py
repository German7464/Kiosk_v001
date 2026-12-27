import json
import secrets
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from kiosk.features.devices.receipts import record_report
from tests.test_device_receipts import report

from kiosk.features.training.appearance import PRESETS, STANDARD
from kiosk.features.training.course import CHAPTERS
from kiosk.features.training.storage import ledger
from tests import test_training_isolation as isolation


class TrainingProgressTests(unittest.TestCase):
    def setUp(self):
        self.exercise = isolation.TrainingIsolationTests()
        self.addCleanup(self.exercise.doCleanups)
        self.exercise.setUp()
        self.client = self.exercise.client
        self.site = self.exercise.work

    def menu(self, client=None):
        return isolation.course((client or self.client).get(isolation.PREFIX))

    def test_appearance_changes_only_log_against_the_run_shown_in_the_menu(self):
        self.exercise.start()
        first = self.exercise.training["run"]
        self.exercise.start()
        self.assertNotEqual(first, self.exercise.training["run"])
        endpoint = isolation.PREFIX + "/appearance"
        preference = {"appearance": json.dumps(PRESETS["contrast"])}
        with patch("kiosk.features.training.storage.log") as record:
            response = self.client.post(endpoint, data={**preference, "run": first})
            self.assertTrue(response.json["ok"])
            self.assertEqual(record.call_args.args[0]["id"], first)
            self.assertEqual(record.call_args.args[1:], ("appearance", "saved", "server"))
            self.assertEqual(self.client.post(endpoint, data={**preference, "run": "0"*16}).status_code, 410)
            self.assertTrue(self.client.post(endpoint, data={"appearance": json.dumps(STANDARD)}).json["ok"])
            record.assert_called_once()

    def test_tab_uses_its_own_run_for_the_editor_contents_resume_and_summary(self):
        exercise = self.exercise
        exercise.start()
        first = exercise.training
        exercise.event("text", "complete")
        exercise.event("photo", "contents")
        exercise.start()
        second = exercise.training
        exercise.event("menu", "complete", chapter="welcome")
        page = isolation.course(self.client.get(first["contents"]))
        self.assertEqual(page["resume"], first["run"])
        self.assertEqual(page["current"], {"publish.text": "done"})
        self.assertEqual(page["marks"]["welcome.menu"], "done")
        response = self.client.post(isolation.PREFIX, data={"action": "resume", "run": first["run"]})
        resumed = self.client.get(response.json["url"])
        exercise.prefix = response.json["url"].removesuffix("/admin/posts")
        exercise.csrf = isolation.token(resumed)
        self.assertEqual(isolation.course(resumed)["step"], "photo")
        exercise.event("updates", "finish", chapter="service")
        second_editor = self.client.get(second["prefix"] + isolation.EDITOR)
        page = isolation.course(second_editor)
        self.assertFalse(page["finished"])
        self.assertEqual(page["resume"], second["run"])
        self.assertEqual(page["current"], {"welcome.menu": "done"})
        self.assertEqual(page["marks"]["publish.text"], "done")
        exercise.prefix, exercise.csrf = second["prefix"], isolation.token(second_editor)
        exercise.event("targets")
        summary = isolation.course(self.client.get(first["contents"]))
        self.assertTrue(summary["finished"])
        self.assertEqual(summary["resume"], first["run"])
        self.assertEqual(summary["current"], {"publish.text": "done"})
        self.assertEqual(self.menu()["resume"], second["run"])

    def test_run_selection_requires_the_same_account_and_device(self):
        self.exercise.start()
        run = self.exercise.training
        self.assertEqual(self.site.owner.get(run["contents"]).status_code, 410)
        self.assertEqual(self.site.owner.post(isolation.PREFIX, data={"action": "resume", "run": run["run"]}).status_code, 410)
        self.site.device = secrets.token_hex(16)
        with self.site.db:
            self.site.db.execute(
                "INSERT INTO devices VALUES (?, 'Phone', 'android', randomblob(32), 'management', 'ru', 60, 1, 0, 1, NULL)",
                (self.site.device,),
            )
        phone = self.site.sign_in(self.site.staff)
        self.assertEqual(phone.get(run["contents"]).status_code, 410)
        self.assertEqual(phone.post(isolation.PREFIX, data={"action": "resume", "run": run["run"]}).status_code, 410)
        self.assertEqual(self.client.get(run["prefix"] + "/status").status_code, 200)

    def test_an_empty_catalogue_cannot_take_over_a_run_paused_in_another_tab(self):
        empty = self.menu()
        self.exercise.start()
        paused = self.exercise.training
        self.exercise.event("photo", "contents")
        response = self.client.post(isolation.PREFIX, data={
            "action": "chapter", "chapter": "welcome", "run": empty["resume"],
        })
        fresh = isolation.course(self.client.get(response.json["url"]))
        self.assertNotEqual(fresh["run"], paused["run"])
        self.assertEqual(fresh["chapter"], "welcome")
        self.assertEqual(isolation.course(self.client.get(paused["contents"]))["resume"], paused["run"])

    def test_delivery_checks_depend_on_the_assigned_training_site_and_do_not_create_credit(self):
        practice = self.exercise
        practice.start()
        practice.event("delivery", "error", reason="unavailable")
        practice.event("check", "error", chapter="delivery", reason="unavailable")
        practice.event("offline", "complete", chapter="delivery")
        practice.event("restore", "skip_step", chapter="delivery")
        practice.event("updates", "finish", chapter="service")
        page = self.client.get(practice.training["contents"])
        menu = isolation.course(page)
        self.assertIn("data-training-receipt-help", page.text)
        self.assertTrue(menu["finished"])
        self.assertEqual(menu["current"], {
            "publish.delivery": "unavailable", "delivery.check": "unavailable",
            "delivery.offline": "demonstrated", "delivery.restore": "skipped",
        })
        self.assertEqual(menu["result"], {
            "status": "interrupted", "available": 56, "passed": 1, "skipped": 1, "missed": 54,
            "unavailable": ["publish.delivery", "delivery.check"],
        })
        chapters = {chapter["id"]: chapter for chapter in menu["chapters"]}
        self.assertEqual(chapters["publish"]["total"], 8)
        self.assertEqual([step["number"] for step in chapters["publish"]["steps"]], [*range(1, 9), None])
        self.assertEqual(chapters["delivery"]["total"], 2)
        self.assertEqual([step["number"] for step in chapters["delivery"]["steps"]], [None, 1, 2])
        lab = practice.site()
        self.site.app.config["TRAINING_SITE"] = lab.app, [lab.tv, lab.kiosk], 2
        practice.start()
        with_screens = self.client.get(isolation.PREFIX)
        self.assertNotIn("data-training-receipt-help", with_screens.text)
        connected = isolation.course(with_screens)
        self.assertEqual(connected["result"]["available"], 58)
        for chapter in connected["chapters"]:
            self.assertEqual(chapter["total"], len(chapter["steps"]))
            self.assertEqual([step["number"] for step in chapter["steps"]], list(range(1, chapter["total"] + 1)))
        self.assertEqual(self.menu(self.site.owner)["result"]["available"], 56)

    def test_preferences_follow_account_and_device_without_modifying_posts_or_settings(self):
        before = self.exercise.snapshot()
        endpoint = isolation.PREFIX + "/appearance"

        def offer():
            return self.client.post(endpoint, data={"offer": "1"}).json["offer"]

        self.assertTrue(offer())
        headers = {"X-CSRF-Token": isolation.token(self.site.owner.get(isolation.PREFIX))}
        self.assertEqual(self.client.post(endpoint, data={"dismiss": "1"}, headers=headers).status_code, 403)
        self.assertTrue(offer())
        self.assertTrue(self.client.post(endpoint, data={"dismiss": "1"}).json["ok"])
        self.assertFalse(offer())
        self.exercise.start()
        self.exercise.event("text")
        saved = PRESETS["contrast"]
        self.exercise.write("/appearance", {"appearance": json.dumps(saved)})
        for bad in ("null", "[", json.dumps(dict(saved, version=0))):
            self.exercise.write("/appearance", {"appearance": bad}, 400)
        self.assertEqual(self.menu()["appearance"], saved)
        self.assertEqual(self.menu()["current"], {})
        self.assertEqual(self.menu(self.site.owner)["appearance"], STANDARD)
        self.assertEqual(self.exercise.snapshot(), before)
        self.exercise.event("text", "exit")
        self.exercise.write("/appearance", {"appearance": json.dumps(STANDARD)}, 410)
        self.exercise.start("resume")
        self.assertEqual(self.exercise.training["step"], "text")
        self.assertEqual(self.exercise.training["appearance"], saved)
        with self.site.app.app_context(), ledger() as db:
            db.execute("UPDATE preferences SET appearance='broken'")
        self.assertEqual(self.menu()["appearance"], STANDARD)
        self.assertFalse(offer())
        self.exercise.write("/appearance", {"appearance": json.dumps(saved)})
        self.site.device = secrets.token_hex(16)
        with self.site.db:
            self.site.db.execute(
                "INSERT INTO devices VALUES (?, 'Phone', 'android', randomblob(32), 'management', 'ru', 60, 1, 0, 1, NULL)",
                (self.site.device,),
            )
        self.assertEqual(self.menu(self.site.sign_in(self.site.staff))["appearance"], STANDARD)

    def test_v1_history_survives_replacement_skips_and_a_new_run(self):
        self.exercise.start()
        with self.site.app.app_context(), ledger() as db:
            owner = db.execute("SELECT owner FROM runs").fetchone()[0]
            db.executemany("INSERT INTO marks VALUES (?,?,?,1,?)", (
                (owner, "welcome", "menu", "read"), (owner, "media", "timeline", "read"),
                (owner, "media", "tv", "done"), (owner, "publish", "text", "done"),
            ))
        menu = self.menu()
        history = menu["history"]
        self.assertEqual(len(history), 4)
        self.assertEqual(menu["marks"], {"media.tv": "done", "publish.text": "done"})
        self.exercise.event("menu", "complete", "welcome")
        self.exercise.event("controls", "skip_all", "welcome")
        old = self.menu()
        self.assertEqual(old["current"]["welcome.menu"], "done")
        self.assertEqual(sum(v == "skipped" for v in old["current"].values()),
                         sum(len(c["steps"]) for c in CHAPTERS.values()) - 1)
        self.exercise.start()
        new = self.menu()
        self.assertNotEqual(new["resume"], old["resume"])
        self.assertEqual(new["current"], {})
        self.assertEqual(new["history"], history)
        self.assertEqual(new["marks"]["publish.text"], "done")
        self.assertEqual(new["marks"]["welcome.menu"], "done")

    def test_return_requires_a_visibility_transition_and_only_matching_receipts_clear_wait(self):
        for revise in (True, False):
            with self.subTest(revise=revise):
                exercise = self.exercise
                lab = exercise.site()
                self.site.app.config["TRAINING_SITE"] = lab.app, [lab.tv, lab.kiosk], 2
                exercise.send(exercise.example(exercise.start()))
                status = exercise.prefix + "/status"
                first = self.client.get(status).json
                post = first["post"]
                exercise.event("delivery", "wait")
                exercise.write("/event", {"action": "complete", "id": secrets.token_hex(16),
                                          "chapter": "materials", "step": "show"}, 409)
                if revise:
                    for step in ("hide", "show"):
                        exercise.event(step, chapter="materials")
                        version = lab.db.execute("SELECT updated_at FROM events WHERE id=?", (post,)).fetchone()[0]
                        exercise.write(f"/admin/posts/{post}/toggle", {"baseVersion": version}, 302)
                        exercise.event(step, "complete", "materials")
                current = self.client.get(status).json
                self.assertEqual(current["version"] != first["version"], revise)
                scope = SimpleNamespace(mode="tv", posts=[(post, current["version"])])
                for device in (lab.tv, lab.kiosk):
                    with lab.db:
                        record_report(lab.db, device, scope, report(2, post), 2, current=True)
                exercise.event("check", "complete", "delivery")
                self.assertEqual(self.menu()["current"]["publish.delivery"], "pending" if revise else "done")

    def test_preexisting_caption_is_not_evidence_of_recovery(self):
        exercise = self.exercise
        exercise.example(exercise.start())
        exercise.event("restore", chapter="delivery")
        exercise.write("/event", {"action": "complete", "id": secrets.token_hex(16),
                                  "chapter": "delivery", "step": "restore"}, 409)
