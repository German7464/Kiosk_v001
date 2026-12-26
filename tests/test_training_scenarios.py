import json
import re
import unittest

from kiosk.features.training.scenarios import translations
from tests import test_training_isolation


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.exercise = test_training_isolation.TrainingIsolationTests()
        self.addCleanup(self.exercise.doCleanups)
        self.exercise.setUp()

    def test_preview_uses_only_training_media_and_the_real_players(self):
        practice = self.exercise
        before = practice.snapshot()
        practice.start()
        public = practice.work.app.test_client()
        for screen, player, count in (("kiosk", "kiosk_events", 3), ("tv", "tv", 2)):
            route = practice.prefix + "/scenario-" + screen
            response = practice.client.get(route)
            self.assertEqual(response.status_code, 200)
            self.assertIn("no-store", response.headers["Cache-Control"])
            self.assertIn("/js/" + player + ".js", response.text)
            self.assertIn("/js/training_scene_player.js", response.text)
            self.assertNotIn("csrf-token", response.text)
            self.assertNotIn("data-open-admin", response.text)
            self.assertNotIn("data-training-menu", response.text)
            self.assertNotIn("admin_maintenance", response.text)
            snapshot = json.loads(re.search(r"data-preview-snapshot='([^']+)'", response.text)[1])
            self.assertEqual(len(snapshot["events"]), count)
            for item in snapshot["events"]:
                for frame in item.get("story_slides") or [item]:
                    self.assertTrue(frame["image_kiosk"].startswith(practice.prefix + "/sample"))
            self.assertEqual(public.get(route).status_code, 404)
            self.assertEqual(practice.work.owner.get(route).status_code, 410)
            practice.write("/scenario-" + screen, {}, 404)
        self.assertEqual(public.get("/api/display").json["events"], [])
        self.assertEqual(practice.snapshot(), before)

    def test_staff_gets_no_diagnostics_and_admin_summary_ignores_foreign_ids(self):
        practice = self.exercise
        practice.start()
        old_run = practice.training["run"]
        self.assertEqual(practice.client.get(practice.prefix + "/scenario-log").status_code, 403)
        practice.client = practice.work.owner
        practice.start()
        result = practice.client.get(practice.prefix + "/scenario-log?run=" + old_run)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json, {"run": practice.training["run"], "count": 1})
        practice.event("logs", "exit", "service")
        self.assertEqual(practice.client.get(practice.prefix + "/scenario-log").status_code, 410)
        self.assertEqual(practice.client.get(practice.prefix + "/scenario-kiosk").status_code, 410)

    def test_interface_labels_are_available_in_each_language(self):
        with self.exercise.work.app.app_context():
            original = translations("ru")
            for language in ("ru", "en", "de"):
                words = translations(language)
                self.assertEqual(words.keys(), original.keys())
                self.assertNotEqual(words["training.scene.enableSound"], "story.enable_sound")
                for key, value in words.items():
                    self.assertTrue(value, key)
                    if isinstance(value, str):
                        self.assertFalse(value.startswith(("training.", "screens.", "admin.", "tv.")), key)
