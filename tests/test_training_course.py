import hashlib
import json
import re
import unittest
from pathlib import Path

from kiosk.features.training.course import CHAPTERS, catalogue
from kiosk.features.training.routes import LABELS


ROOT = Path(__file__).resolve().parents[1] / "kiosk"


class CourseTests(unittest.TestCase):
    def test_all_steps_and_controls_use_matching_localized_labels(self):
        required = {"training." + key for key in LABELS}
        for chapter, details in CHAPTERS.items():
            required.update(("training." + chapter, f"training.{chapter}.about"))
            self.assertGreater(details["version"], 0)
            for name, step in details["steps"].items():
                required.add(f"training.{chapter}.{name}")
                self.assertIn(step["page"], ("list", "editor", "edit"))
                self.assertTrue(step["check"] == "read" or step["target"])
        parameters = None
        for language in ("ru", "de", "en"):
            labels = json.loads((ROOT / "translations" / (language + ".json")).read_text("utf-8"))
            self.assertEqual(len(catalogue(labels.__getitem__)), 8)
            self.assertFalse(required - labels.keys())
            fields = {}
            for key in required:
                self.assertTrue(labels[key].strip() and not labels[key].startswith("training."), key)
                fields[key] = sorted(re.findall(r"\{\w+\}", labels[key]))
            if parameters is not None:
                self.assertEqual(fields, parameters)
            parameters = fields

    def test_unmodified_offline_driver_assets_match_the_inventory(self):
        manifest = (ROOT / "features/training/DRIVER.md").read_text("utf-8")
        for path in ("css/driver.css", "js/driver.js", "js/vendor/driver-1.14.0.LICENSE"):
            self.assertIn(hashlib.sha256((ROOT / "static" / path).read_bytes()).hexdigest(), manifest)
        template = (ROOT / "templates/base.html").read_text("utf-8")
        self.assertIn("if g.training", template)
        self.assertNotRegex(template, r'(?:src|href)="https?://[^"]*driver')
