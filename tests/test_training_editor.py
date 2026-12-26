import io
import json
import re
import secrets
import unittest

from PIL import Image

from kiosk.features.training.editor_lessons import CONFIRMED
from tests import test_training_isolation as isolation


class EditorLessons(unittest.TestCase):
    def setUp(self):
        self.exercise = isolation.TrainingIsolationTests()
        self.addCleanup(self.exercise.doCleanups)
        self.exercise.setUp()
        self.initial = self.exercise.snapshot()
        self.page = self.exercise.start()

    def claim(self, chapter, step, status=200):
        self.exercise.write("/event", {"action": "complete", "id": secrets.token_hex(16),
                                       "chapter": chapter, "step": step}, status)

    def test_examples_are_local_and_edits_require_real_draft_changes(self):
        lab = self.exercise
        profiles = {"landscape": (1440, 960), "poster": (1080, 1440), "portrait": (1080, 1440)}
        samples = {}
        for role, size in profiles.items():
            path = lab.prefix + "/sample-" + role
            with lab.client.get(path) as sample:
                samples[role] = sample.data
                with Image.open(io.BytesIO(sample.data)) as image:
                    self.assertEqual(image.size, size)
            self.assertEqual(lab.work.owner.get(path).status_code, 410)
        self.assertNotEqual(samples["poster"], samples["portrait"])
        self.assertEqual(lab.client.get(lab.prefix + "/sample-invalid").status_code, 404)
        for step in CONFIRMED & {"second", "sequence", "duration", "apply", "sound", "loop"}:
            self.claim("media", step, 409)
        lab.event("photo", chapter="media")
        state = json.loads(re.search(r"data-state='([^']+)'", self.page.text)[1])
        state = lab.save(state, samples["landscape"])
        self.claim("media", "apply", 409)
        state["frames"][0].update(crop=[50, 50, 850, 850], rotation=90)
        state = lab.save(state)
        self.claim("media", "apply")
        state["mode"] = "story"
        state = lab.save(state, samples["portrait"])
        self.claim("media", "second")
        self.claim("media", "sequence", 409)
        state["frames"].reverse()
        state = lab.save(state)
        self.claim("media", "sequence")
        self.claim("media", "duration", 409)
        state["frames"][0]["duration"] = 3000
        state = lab.save(state)
        self.claim("media", "duration")
        with lab.client.get(lab.prefix + "/sample-audio") as sample:
            self.assertEqual(sample.mimetype, "audio/mpeg")
            state["audio"] = {"source": "upload", "fit": True}
            state = lab.write(isolation.DRAFT, {
                "revision": state["revision"], "baseVersion": state["baseVersion"], "target": "audio",
                "state": json.dumps(state), "media": (io.BytesIO(sample.data), "tune.mp3"),
                "operation": secrets.token_hex(16),
            }).json
        self.assertGreater(state["audio"]["duration"], 3000)
        self.claim("media", "sound")
        self.claim("media", "loop", 409)
        state["audio"]["loop"] = True
        lab.save(state)
        self.claim("media", "loop")
        self.assertEqual(lab.snapshot(), self.initial)

    def test_revision_requires_the_same_post_and_changed_order(self):
        lab = self.exercise
        lab.send(lab.example(self.page))
        lab.event("edit", chapter="materials")
        listing = lab.client.get(lab.prefix + "/admin/posts")
        facts = isolation.course(listing)["state"]
        post = facts["post"]
        comparison = facts["comparison"]
        self.assertNotEqual(post, comparison)
        self.assertLess(listing.text.index(f'data-training-post="{post}"'),
                        listing.text.index(f'data-training-post="{comparison}"'))
        page = lab.client.get(lab.prefix + "/admin/posts/" + str(post) + "/edit")
        state = json.loads(re.search(r"data-state='([^']+)'", page.text)[1])
        tag = int(re.search('data-tag-name="expo">\\s+<input[^>]+value="(\\d+)"', page.text)[1])
        for step in ("order", "verify", "revise", "change", "assign"):
            self.claim("materials", step, 409)
        state.update(text="Different title", tags=[tag], sort=facts["nextOrder"])
        state = lab.write(f"/admin/posts/{post}/draft", {
            "revision": state["revision"], "baseVersion": state["baseVersion"],
            "state": json.dumps(state), "operation": secrets.token_hex(16),
        }).json
        for step in ("order", "change", "assign"):
            self.claim("materials", step)
        self.claim("materials", "verify", 409)
        fields = {"revision": state["revision"], "baseVersion": state["baseVersion"],
                  "operation": secrets.token_hex(16)}
        lab.write(f"/admin/posts/{post}/publish", fields, 403)
        lab.event("revise", chapter="materials")
        lab.write(f"/admin/posts/{comparison}/publish", fields, 409)
        lab.write(f"/admin/posts/{post}/publish", fields)
        lab.write(f"/admin/posts/{post}/publish", fields, 409)
        self.claim("materials", "revise")
        self.claim("materials", "verify")
        listing = lab.client.get(lab.prefix + "/admin/posts")
        state = isolation.course(listing)["state"]
        self.assertTrue(state["revised"])
        self.assertEqual((state["post"], state["selected"], state["version"]), (post, 2, 2))
        self.assertLess(listing.text.index(f'data-training-post="{comparison}"'),
                        listing.text.index(f'data-training-post="{post}"'))
        lab.event("delete", chapter="materials")
        lab.write(f"/admin/posts/{comparison}/delete", {}, 409)
        self.assertEqual(lab.snapshot(), self.initial)
