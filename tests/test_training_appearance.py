import unittest

from kiosk.features.training.appearance import PRESETS, STANDARD, sanitize, translations, valid


class TrainingAppearanceTests(unittest.TestCase):
    def test_presets_and_versions(self):
        for value in PRESETS.values():
            self.assertTrue(valid(value))
            self.assertEqual(value, sanitize(value))
            self.assertIsNot(value, sanitize(value))
        custom = dict(STANDARD, preset="custom", dim=False, color="#00ff12", delay=120, opacity=0, width=8)
        self.assertTrue(valid(custom))
        self.assertEqual(custom, sanitize(custom))
        for bad in (None, [], {}, "text", dict(custom, version=2), dict(custom, width=False),
                    dict(custom, version=True), dict(custom, text="hidden"), dict(custom, color="#00ff12;"),
                    dict(custom, unknown=0), dict(custom, preset="standard"), dict(custom, opacity=91),
                    dict(custom, delay=1), dict(custom, arrow=0), dict(custom, width=0), dict(custom, padding=-1)):
            self.assertFalse(valid(bad))
            self.assertEqual(sanitize(bad), STANDARD)

    def test_localizations(self):
        for language in ("ru", "en", "de"):
            labels = translations(language)
            self.assertTrue(all(value.strip() for value in labels.values()))
            self.assertTrue(set(PRESETS) <= labels.keys())
        self.assertEqual(translations("other"), translations("en"))
