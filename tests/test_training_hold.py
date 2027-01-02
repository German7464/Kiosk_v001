import unittest
from unittest.mock import Mock

from kiosk.windows_client.desktop_host import LauncherHost
from kiosk.windows_client.desktop_text import labels
from tests import test_content_panel


class TrainingHoldTests(unittest.TestCase):
    def test_management_stays_available_without_offers_or_practice(self):
        fixture = test_content_panel.ContentPanelTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        for client in (fixture.owner, fixture.worker):
            for url in ("/admin", "/admin/posts"):
                response = client.get(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("training_offer.js", response.text)
                self.assertNotIn('href="/admin/training', response.text)
                self.assertIn('class="training-hold" aria-disabled="true"', response.text)
                if url == "/admin/posts":
                    self.assertIn("data-training-hold=", response.text)
            self.assertEqual(client.get("/admin/training").status_code, 404)
            self.assertEqual(client.post("/admin/training", data={"action": "start"}).status_code, 404)
            self.assertEqual(client.post("/admin/training/appearance").status_code, 404)
            self.assertEqual(client.get("/admin/training/" + "a" * 32 + "/admin/posts").status_code, 404)

    def test_launcher_rejects_training_commands(self):
        for language in ("ru", "de", "en"):
            self.assertTrue(labels(language)["trainingHold"])
        host = LauncherHost(Mock())
        self.addCleanup(host.stop)
        page = host.app.test_client()
        self.assertEqual(page.get(host.entry_url()).status_code, 303)
        headers = {"Origin": host.origin, "X-Axis": host.csrf}
        for action in ("lesson", "course"):
            response = page.post(host.origin + "/action", json={"action": action}, headers=headers)
            self.assertEqual(response.status_code, 404)
        self.assertEqual(page.post(host.origin + "/training/appearance", headers=headers).status_code, 404)
