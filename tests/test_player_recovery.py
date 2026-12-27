import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from kiosk.windows_client.desktop_repair import Health


class PlayerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.health = state = Health()
        self.display = Mock()
        self.display.stopped.is_set.return_value = False
        self.display.thread.is_alive.return_value = False
        self.client = Mock(profile={"mode": "tv"})
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.app = state.desktop = SimpleNamespace(folder=folder, site=None, options={}, display=self.display,
                                                   client=self.client, transfer=None, unlocked=None,
                                                   close_playback=Mock(), resume_display=Mock())
        state.sync_restarts = state.sync_retry_at = state.last_sync_start = 0
        state.working = state.closing = False
        state.journal = Mock()
        state.message = Mock()
        state.t = str
        state.views = {"playback": Mock(wanted=False)}
        state.views["playback"].live.return_value = False
        state.notify = Mock()
        state.watch_network = Mock()
        state.watch = SimpleNamespace(exhausted=False)
        state.task = self.run_task

    def run_task(self, action, then=None, *, quiet=False):
        result = action()
        if then:
            then(result)

    def resume(self):
        self.app.display = Mock()
        self.app.display.stopped.is_set.return_value = False
        self.app.display.thread.is_alive.return_value = True
        self.app.display.player.interrupted = False

    def test_timed_out_stop_retries_without_starting_a_second_worker(self):
        def timeout():
            self.display.stopped.is_set.return_value = True
            raise OSError("timeout")

        self.display.stop.side_effect = timeout
        with self.assertRaises(OSError):
            self.health.watch_sync(100)
        self.display.stop.side_effect = None
        self.app.resume_display.side_effect = self.resume
        self.health.watch_sync(104)
        self.app.resume_display.assert_not_called()
        self.health.watch_sync(105)
        self.assertEqual(self.display.stop.call_count, 2)
        self.app.resume_display.assert_called_once()
        self.assertIsNot(self.app.display, self.display)
        self.health.watch_sync(260)
        self.assertEqual(self.health.sync_restarts, 0)

    def test_failed_construction_retries_up_to_limit_and_manual_repair_can_resume(self):
        self.app.resume_display.side_effect = OSError("storage")
        for now in (100, 105, 120):
            with self.assertRaises(OSError):
                self.health.watch_sync(now)
        self.assertIsNone(self.app.display)
        self.health.watch_sync(300)
        self.assertEqual(self.app.resume_display.call_count, 3)
        self.app.resume_display.side_effect = self.resume
        self.health.repair()
        self.assertEqual(self.app.resume_display.call_count, 4)
        self.assertTrue(self.app.display.thread.is_alive())

    def test_failed_restart_cannot_revive_a_revoked_registration(self):
        self.app.resume_display.side_effect = OSError("storage")
        with self.assertRaises(OSError):
            self.health.watch_sync(100)
        self.app.transfer = object()
        self.health.watch_sync(110)
        self.app.transfer = None
        self.client.profile = None
        self.health.watch_sync(120)
        self.health.repair()
        self.app.resume_display.assert_called_once()

    def test_failed_restart_cannot_follow_a_replacement_registration(self):
        self.app.resume_display.side_effect = OSError("storage")
        with self.assertRaises(OSError):
            self.health.watch_sync(100)
        self.app.client = Mock(profile={"mode": "tv"})
        self.health.watch_sync(200)
        self.health.repair()
        self.app.resume_display.assert_called_once()

    def test_deliberately_stopped_player_is_never_restarted(self):
        self.display.stopped.is_set.return_value = True
        self.health.watch_sync(100)
        self.health.repair()
        self.app.resume_display.assert_not_called()
        self.display.stop.assert_not_called()
        self.health.notify.assert_not_called()
        self.health.message.set.assert_called_once_with("storage_checked")
