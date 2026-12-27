import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.core.diagnostics import DiagnosticJournal, valid_record
from kiosk.updates.storage import UpdateError
from kiosk.windows_client.desktop_lessons import Lessons
from kiosk.windows_client.desktop_text import labels


class LessonStorage(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.journal = DiagnosticJournal(root, "launcher")
        self.addCleanup(self.journal.close)
        self.file = root / "course.json"
        self.lessons = Lessons(self.file, self.journal)
        self.initial = dict(chapter="site", step="role", dismissed=True, done=[], skipped=[])
        self.lessons.record(dict(training=self.initial, event="start"))

    def test_retry_after_a_lost_reply_preserves_exactly_one_attempt(self):
        request = dict(training=self.initial, event="hint", operation="2" * 32)
        self.lessons.record(request)
        history = list(self.journal.history)
        with patch("kiosk.windows_client.desktop_lessons.write") as disk:
            self.lessons.record(request)
            with self.assertRaises(UpdateError):
                self.lessons.record(dict(request, event="skip"))
            disk.assert_not_called()
        self.assertEqual(list(self.journal.history), history)
        self.lessons.record(dict(request, operation="3" * 32))
        self.assertEqual(json.loads(self.journal.history[-1])["attempt"], 2)

    def test_failed_write_preserves_previous_cursor_and_retry_logs_once(self):
        before = self.file.read_bytes()
        history = list(self.journal.history)
        next_step = dict(self.initial, done=["role"], step="site_name")
        action = dict(training=next_step, event="done", target=dict(chapter="site", step="role"))
        with patch("kiosk.windows_client.desktop_lessons.write", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.lessons.record(action)
        self.assertEqual(self.lessons.progress, self.initial)
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(list(self.journal.history), history)
        self.lessons.persist()
        self.assertEqual(Lessons(self.file, self.journal).progress, self.initial)
        self.lessons.record(action)
        self.assertEqual(Lessons(self.file, self.journal).progress, next_step)
        event = json.loads(self.journal.history[-1])
        self.assertTrue(valid_record(event))
        self.assertEqual((event["step"], event["action"], event["attempt"]), ("role", "complete", 1))

    def test_appearance_changes_only_after_write(self):
        original = self.lessons.appearance.copy()
        changed = dict(original, preset="custom", opacity=78)
        self.assertNotEqual(changed, original)
        with patch("kiosk.windows_client.desktop_lessons.write", side_effect=OSError("read only")):
            with self.assertRaises(OSError):
                self.lessons.persist(appearance=changed)
        self.assertEqual(self.lessons.appearance, original)
        self.lessons.record(dict(training=self.initial, event="pause"))
        self.assertEqual(Lessons(self.file, self.journal).appearance, original)
        self.lessons.persist(appearance=changed)
        self.assertEqual(Lessons(self.file, self.journal).appearance, changed)

    def test_navigation_and_skips_have_distinct_journal_actions(self):
        for event, action in (("skip", "skip_step"), ("section", "skip_chapter"), ("all", "skip_all"),
                              ("back", "back"), ("contents", "contents"), ("pause", "exit")):
            with self.subTest(event=event):
                self.lessons.record(dict(training=self.initial, event=event))
                recorded = json.loads(self.journal.history[-1])
                self.assertTrue(valid_record(recorded))
                self.assertEqual(recorded["action"], action)
                self.assertEqual(recorded["attempt"], 1)

    def test_storage_and_comparison_labels(self):
        for language in ("ru", "en", "de"):
            with self.subTest(language=language):
                copy = labels(language)
                for key in ("lessonSaving", "lessonSaveFailed", "lessonRetry"):
                    self.assertTrue(copy[key])
                self.assertIn("7c2d 9b16 4ae5 d03c 62fb 2084", copy["verifyTraining"])
                self.assertIn("7c2d 9b16 4ae5 d03c 62fb 2048", copy["approval"])
