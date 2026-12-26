import json
import secrets
import unittest
from types import SimpleNamespace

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
