import json
import secrets
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import Future
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kiosk.core.diagnostics import DiagnosticJournal, valid_record
from kiosk.device_transport import TransportError
from kiosk.device_transport.discovery import Candidate
from kiosk.features.devices.registration import RegistrationError
from kiosk.updates.storage import UpdateError, load, write
from kiosk.windows_client.desktop_core import DesktopCore
from kiosk.windows_client.desktop_host import LauncherHost
from kiosk.windows_client.desktop_lessons import Lessons
from kiosk.windows_client.desktop_loop import Scheduler
from kiosk.windows_client.desktop_repair import relocate_known
from kiosk.windows_client.desktop_settings import proposed_port, read_settings, save_settings
from kiosk.windows_client.desktop_skin import appearance_css
from kiosk.windows_client.site import open_device
from kiosk.windows_client.view_process import View
from tools.build_display_lab import prepare


class Controls(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_missing_launcher_assets_do_not_disable_playback(self):
        from kiosk.windows_client.desktop_repair import resources

        for name in resources(self.root, launcher=False):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.assertIn("kiosk/templates/desktop.html", resources(self.root))
        self.assertIn("kiosk/static/js/desktop_presentation.js", resources(self.root))
        self.assertFalse(resources(self.root, launcher=False))

    def test_short_editor_paths_preserve_existing_profiles_and_isolate_installations(self):
        from kiosk.windows_client.desktop import view_folder

        first = self.root / ("a" * 72)
        second = self.root / ("b" * 72)
        first.mkdir()
        second.mkdir()
        device = "a" * 32
        with patch.dict("os.environ", LOCALAPPDATA=str(self.root)):
            selected = view_folder(first, "editor", device)
            self.assertTrue(selected.is_relative_to(self.root / "ScreenAxis" / "Editor"))
            self.assertEqual(selected, view_folder(first, "editor", device))
            self.assertNotEqual(view_folder(second, "editor", device), selected)
            self.assertNotEqual(view_folder(first, "editor", "b" * 32), selected)
            self.assertEqual(view_folder(first, "playback", device).parent, first)
            legacy = second / ("engine-editor-" + "c" * 32)
            legacy.mkdir()
            self.assertEqual(view_folder(second, "editor", "c" * 32), legacy)

    def test_isolate_failed_callback(self):
        observations = []
        loop = Scheduler(lambda key, value: observations.append(key), lambda exc: observations.append("error"))
        loop.after(0, lambda: 1 / 0)
        loop.after(0, observations.append, "alive")
        loop.notify("display")
        loop.cycle()
        self.assertEqual(observations, ["display", "error", "alive"])

    def test_settings_only_recover_the_matching_last_record(self):
        path = self.root / "screen.json"
        value = dict(role="combined", language="de", name="Example", host="127.0.0.1", port=5443)
        save_settings(path, dict(value, password="excluded", device_id="excluded"))
        old = load(path)
        self.assertEqual(old, value)
        value.update(host="127.0.0.2")
        save_settings(path, value)
        path.write_text("{", encoding="ascii")
        self.assertEqual(read_settings(path), value)
        write(path, {"role": "server"})
        write(path.with_name("screen.valid.json"), old)
        with self.assertRaisesRegex(UpdateError, "recovery_required"):
            read_settings(path)
        self.assertEqual(load(path), {"role": "server"})

    def test_interrupted_initial_settings_have_a_readable_primary_before_backups(self):
        path = self.root / "screen.json"
        data = dict(role="display", language="de", host="192.0.2.1", port=5443)

        def partial(item, value):
            if item.name.endswith(".sha256"):
                raise OSError("no space")
            write(item, value)

        with patch("kiosk.windows_client.desktop_settings.write", partial), self.assertRaises(OSError):
            save_settings(path, data)
        self.assertEqual(read_settings(path), data)
        save_settings(path, data)
        path.unlink()
        self.assertEqual(read_settings(path), data)

    def test_port_collision_and_relocation(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            busy = sock.getsockname()[1]
            self.assertNotEqual(proposed_port("127.0.0.1", busy), busy)
        client = Mock(profile=dict(host="127.0.0.1", port=5443, server_id="a", device_id="b"))
        item = Candidate("Name", "a", "127.0.0.2", 5443)
        same = Candidate("Name", "a", "127.0.0.1", 5443)
        self.assertFalse(relocate_known(client, [Candidate("Name", "foreign", item.host, item.port)]))
        self.assertFalse(relocate_known(client, [item, Candidate("Name", "a", item.host, 5444)]))
        self.assertFalse(relocate_known(client, [same]))
        self.assertFalse(relocate_known(client, [same, item]))
        client.relocate.assert_not_called()
        client.relocate.return_value = dict(client.profile, host=item.host)
        self.assertTrue(relocate_known(client, [item, item]))
        client.relocate.assert_called_once_with(item.host, item.port)
        client.relocate.return_value = dict(client.profile, server_id="foreign")
        with self.assertRaisesRegex(UpdateError, "wrong_server"):
            relocate_known(client, [item])

    def test_presentation_contract_is_not_arbitrary_css(self):
        self.assertEqual(appearance_css(b"--axis-desktop-button:#223344;"), "")
        text = b":root{--axis-desktop-contract:1;--axis-desktop-button:#123456;--axis-desktop-link:url(http://invalid);}"
        self.assertEqual(appearance_css(text), ":root{--theme-button:#123456;}")
        self.assertEqual(appearance_css(text.replace(b"contract:1", b"contract:2")), "")

    def test_web_hint_and_geometry_are_bounded(self):
        style = (':root{--axis-desktop-contract:1;--axis-desktop-width:72rem;--axis-desktop-radius:60px;'
                 '--axis-hint-ru-style:"Выберите цвет.";--axis-hint-en-play:"<button>run</button>";'
                 '--axis-hint-ru-unknown:"Example";}').encode()
        self.assertEqual(appearance_css(style), ':root{--axis-desktop-width:72rem;--axis-hint-ru-style:"Выберите цвет.";}')
        self.assertEqual(appearance_css(style + b"--axis-desktop-contract:2;"), "")

    def test_lesson_cursor_only_uses_known_keys(self):
        journal = DiagnosticJournal(self.root, "launcher")
        self.addCleanup(journal.close)
        lessons = Lessons(self.root / "course.json", journal)
        step = dict(chapter="site", step="network", done=["network"], skipped=[], extra="ignored")
        lessons.record(dict(training=step, event="demo"))
        self.assertNotIn("extra", Lessons(lessons.path, journal).progress)
        self.assertTrue(valid_record(json.loads(journal.history[-1])))
        self.assertEqual(json.loads(journal.history[-1])["result"], "demonstrated")
        with self.assertRaises(UpdateError):
            lessons.record(dict(training=dict(step, step="not_a_step"), event="done"))

    def test_v1_history_survives_without_awarding_or_skipping_replaced_actions(self):
        journal = DiagnosticJournal(self.root, "launcher")
        self.addCleanup(journal.close)
        path = self.root / "course.json"
        previous = dict(chapter="site", step="network", done=["role", "style", "site_name"],
                        skipped=["network", "find", "window"], dismissed=True)
        write(path, dict(version=1, progress=previous, appearance={}))
        lessons = Lessons(path, journal)
        self.assertEqual(lessons.previous, previous)
        self.assertEqual(lessons.progress["done"], ["style"])
        self.assertEqual(lessons.progress["skipped"], ["window"])
        self.assertEqual(load(path)["version"], 1)
        lessons.record(dict(training=dict(lessons.progress, done=["style", "network"]), event="demo"))
        restored = Lessons(path, journal)
        self.assertEqual(restored.previous, previous)
        self.assertEqual(restored.progress["done"], ["style", "network"])
        self.assertEqual(load(path)["version"], 2)

    def test_view_survives_supervision_while_windows_is_creating_its_process(self):
        for kind in ("launcher", "editor", "playback"):
            with self.subTest(kind=kind):
                announce = Mock()
                item = View(kind, announce)
                child = Mock()
                child.poll.return_value = None

                def slow_start(*args, **kwargs):
                    now = time.monotonic()
                    item.poll(now + 1)
                    item.poll(now + 4)
                    return child

                with patch("subprocess.Popen", side_effect=slow_start), patch("threading.Thread"):
                    item.open("http://127.0.0.1:8080/", self.root, "en")
                announce.assert_not_called()
                self.assertEqual((item.due, item.failures), (0, 0))
                child.stdin.write.assert_called_once()
                self.assertEqual(item.accept(child, {"event": "ready"}), "ready")
                self.assertTrue(item.live() and item.loaded)

    def test_close_cannot_route_rapid_reopen_to_a_dying_editor(self):
        item = View("editor", Mock())
        old, new = Mock(), Mock()
        old.poll.return_value = new.poll.return_value = None
        item.process, item.wanted = old, True
        item.accept(old, {"event": "close"})
        self.assertFalse(item.live())
        with patch("subprocess.Popen", return_value=new), patch("threading.Thread"):
            item.open("http://127.0.0.1:8080/", self.root, "en")
        self.assertIs(item.process, new)
        old.wait.assert_called_once()
        self.assertIsNone(item.accept(old, {"event": "ended"}))
        self.assertTrue(item.live())

    def test_broken_initial_pipe_closes_only_its_child_and_schedules_recovery(self):
        item = View("editor", Mock())
        child = Mock()
        child.poll.return_value = None
        child.stdin.write.side_effect = BrokenPipeError()
        with patch("subprocess.Popen", return_value=child), patch("threading.Thread"):
            with self.assertRaises(OSError):
                item.open("http://127.0.0.1:8080/", self.root, "en")
        self.assertFalse(item.live())
        self.assertEqual(item.failures, 1)
        self.assertGreater(item.due, 0)
        child.wait.assert_called_once()

    def test_failed_spawn_retries_after_busy_action_with_a_fresh_ticket(self):
        notify = Mock()
        item = View("playback", notify)
        with patch("subprocess.Popen", side_effect=OSError("cannot_start")):
            with self.assertRaises(OSError):
                item.open("http://127.0.0.1:8080/", self.root, "en")
        self.assertIsNone(item.process)
        self.assertTrue(item.wanted)
        self.assertGreater(item.due, 0)
        item.poll(item.due - 1)
        notify.assert_not_called()
        item.poll(item.due)
        item.poll(item.due + 1)
        notify.assert_called_once_with("restart", ("playback", item.restart_ticket))
        first = item.restart_ticket
        self.assertFalse(item.take_restart(first, busy=True))
        item.poll(item.due + 2)
        self.assertEqual(notify.call_count, 2)
        second = item.restart_ticket
        self.assertIsNot(first, second)
        self.assertFalse(item.take_restart(first, busy=False))
        self.assertTrue(item.take_restart(second, busy=False))
        self.assertEqual(item.due, 0)
        self.assertFalse(item.take_restart(second, busy=False))

    def test_native_dialog_allows_time_to_choose_a_file_but_cannot_hide_a_crash(self):
        item = View("editor", Mock())
        item.wanted = item.loaded = True
        item.process = Mock()
        item.process.poll.return_value = None
        with patch.object(item, "failed") as fail:
            item.accept(item.process, {"event": "picker", "active": True})
            item.poll(item.last + 500)
            fail.assert_not_called()
            item.process.poll.return_value = 1
            item.poll(item.last + 501)
            fail.assert_called_once()
            item.process.poll.return_value = None
            item.accept(item.process, {"event": "picker", "active": False})
            item.poll(item.last + 106)
            self.assertEqual(fail.call_count, 2)

    def test_stale_process_cannot_reopen_after_stop_and_recovery_is_bounded(self):
        notify = Mock()
        item = View("playback", notify)
        item.wanted = True
        item.process = Mock()
        item.accept(item.process, {"event": "recovered"})
        self.assertTrue(item.loaded)
        with patch.object(item, "stop") as stop:
            for n in range(4):
                item.due = 0
                item.failed(n + 1)
            self.assertTrue(item.software)
            self.assertEqual(stop.call_count, 4)
            notify.assert_called_once_with("exhausted", "playback")
        item.wanted = False
        item.accept(item.process, {"event": "ended"})
        item.poll(10000)
        notify.assert_called_once()


class HostTests(unittest.TestCase):
    def test_closed_local_surface(self):
        def notify(key, request):
            request[2].set_result({"ok": True})

        host = LauncherHost(SimpleNamespace(notify=notify))
        self.addCleanup(host.stop)
        client = host.app.test_client()
        origin = host.origin
        url = host.entry_url()
        self.assertEqual(client.get("/state", base_url=origin).status_code, 403)
        self.assertEqual(client.get(url).status_code, 303)
        self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(client.get("/state", base_url=origin).status_code, 403)
        headers = {"X-Axis": host.csrf}
        self.assertEqual(client.get("/state", base_url=origin, headers=headers).status_code, 200)
        for key, value in (("Host", "other.invalid"), ("Origin", "http://other.invalid"),
                           ("Sec-Fetch-Site", "cross-site")):
            response = client.get("/state", base_url=origin, headers={**headers, key: value})
            self.assertEqual(response.status_code, 403)
        self.assertEqual(client.post("/action", base_url=origin, headers=headers, json={}).status_code, 403)
        host.invalidate()
        self.assertEqual(client.get("/state", base_url=origin, headers=headers).status_code, 403)


class SetupFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        cls.assets = prepare(cls.root, "7" * 40)

    def wait(self, core):
        deadline = time.monotonic() + 40
        while core.working and time.monotonic() < deadline:
            core.root.cycle()
            time.sleep(.025)
        self.assertFalse(core.working)

    def api(self, core, kind="state", values=None):
        future = Future()
        core.dispatch("request", (kind, values, future, "approved"))
        return future.result(timeout=.1)

    def test_connection_form_preserves_local_api_and_server_port(self):
        from kiosk.windows_client.server_choice import choose_server

        core = DesktopCore(self.assets, self.root / "manual", "Test")
        self.addCleanup(core.shutdown)
        core.launcher_host = Mock(csrf="approved")
        client = Mock(profile=dict(host="127.0.0.1", port=5443), pending=None)
        with patch.object(core.desktop, "client", client):
            choose_server(core)
            view = self.api(core)
            self.assertIsInstance(view["port"], int)
            self.assertIsInstance(view["form"], dict)
            self.assertTrue(self.api(core, "action", dict(action="form", id=core.form_id,
                            index=core.controls.index(core.buttons[-1]), values={"2": "127.0.0.1", "3": "5443"}))["ok"])
            self.assertIsNone(self.api(core)["form"])

    def test_expired_pairing_returns_to_search_only_after_server_confirmation(self):
        core = DesktopCore(self.assets, self.root / "expired", "Test")
        self.addCleanup(core.shutdown)
        core.configured = True
        core.role = "display"
        ticket = Mock(verification="groups")
        client = core.desktop.client = Mock(pending=ticket, profile=None)
        client.cancel.side_effect = TransportError("already_approved", 403)
        client.confirm.side_effect = TransportError("offline")

        def closed(_):
            client.pending = None
            raise TransportError("request_closed", 403)

        with patch.object(core.desktop, "device", return_value=Mock(pending=None, profile=None)) as device:
            for action, error in (("confirm", "offline"), ("cancel", "already_approved")):
                core.control({"action": action})
                self.wait(core)
                self.assertEqual(core.message.value, core.t(error))
                self.assertTrue(core.configured)
                self.assertIs(client.pending, ticket)
                device.assert_not_called()
            client.confirm.side_effect = closed
            core.control({"action": "confirm"})
            self.wait(core)
            self.assertFalse(core.configured)
            self.assertEqual(core.message.value, core.t("request_closed"))
            device.assert_called_once_with(new=True)

    def test_expired_invitation_returns_to_setup_and_clears_the_form(self):
        core = DesktopCore(self.assets, self.root / "invitation", "Test")
        self.addCleanup(core.shutdown)
        core.configured = True
        core.role = "display"
        client = core.desktop.client = Mock(pending=Mock(verification="groups"), profile=None)

        def closed(code, groups):
            client.pending = None
            raise TransportError("request_closed", 403)

        client.accept_invitation.side_effect = closed
        core.control({"action": "enter_invitation"})
        values = {str(i): True if node.options["kind"] == "check" else "example"
                  for i, node in enumerate(core.controls) if node.options["kind"] in ("check", "input")}
        with patch.object(core.desktop, "device", return_value=Mock(pending=None, profile=None)):
            core.control(dict(action="form", id=core.form_id, index=core.controls.index(core.buttons[0]), values=values))
            self.wait(core)
        client.accept_invitation.assert_called_once_with("example", "groups")
        self.assertIsNone(core.form())
        self.assertFalse(core.configured)

    def test_link_recovery_ignores_stale_discovery_and_stops_on_authenticated_revocation(self):
        core = DesktopCore(self.assets, self.root / "recover-link", "Test")
        self.addCleanup(core.shutdown)
        desktop = core.desktop
        desktop.options = {"role": "display"}
        client = desktop.client = Mock(profile=dict(host="127.0.0.1", port=5443, server_id="a", device_id="b"))
        display = desktop.display = Mock(error="offline")
        display.stopped.is_set.return_value = False
        result = [Candidate("Name", "a", "127.0.0.2", 5444)]

        def found(timeout):
            display.error = None
            return result

        with patch("kiosk.windows_client.desktop_repair.discover", side_effect=found):
            core.watch_network()
            self.wait(core)
            client.relocate.assert_not_called()
            display.wake.set.assert_not_called()
        core.network_due = 0
        display.error = "offline"
        client.relocate.side_effect = TransportError("revoked_device", 403)
        with patch("kiosk.windows_client.desktop_repair.discover", return_value=result):
            core.watch_network()
            self.wait(core)
            display.revoke.assert_called_once()
            display.wake.set.assert_not_called()

    def test_unique_relocation_saves_the_port_and_wakes_the_same_session(self):
        core = DesktopCore(self.assets, self.root / "live-address", "Test")
        self.addCleanup(core.shutdown)
        desktop = core.desktop
        desktop.options = {"role": "portable"}
        client = desktop.client = Mock(profile=dict(host="127.0.0.1", port=5443, server_id="a", device_id="b"))
        display = desktop.display = Mock(error="offline")
        display.stopped.is_set.return_value = False
        result = Candidate("Name", "a", "127.0.0.2", 5444)

        def move(host, port):
            client.profile = dict(client.profile, host=host, port=port)
            return client.profile

        client.relocate.side_effect = move
        with patch("kiosk.windows_client.desktop_repair.discover", return_value=[result]):
            core.watch_network()
            self.wait(core)
        display.wake.set.assert_called_once()
        self.assertIs(desktop.display, display)
        self.assertEqual(read_settings(desktop.settings), dict(role="portable", host=result.host, port=result.port))

    def test_local_site_offers_an_explicit_named_network_and_does_not_send_on_cancel(self):
        core = DesktopCore(self.assets, self.root / "offer", "Test")
        self.addCleanup(core.shutdown)
        core.configured, core.role = True, "server"
        core.last_login = "local.user"
        addresses = {"192.0.2.1": "Wi-Fi · 192.0.2.1", "192.0.2.2": "Local cable · 192.0.2.2"}
        site = Mock(address=("127.0.0.1", 5443))
        with patch.object(core.desktop, "site", site), patch("kiosk.windows_client.site_network.enable_network") as activate:
            with patch("kiosk.launcher.windows.local_networks", return_value={}):
                core.control({"action": "pending"})
                self.assertEqual(core.buttons[0].options["key"], "network_refresh")
                self.assertNotIn(core.t("network_private"), [item["text"] for item in core.form()["items"]])
            with patch("kiosk.launcher.windows.local_networks", return_value=addresses):
                core.buttons[0].command()
                self.assertIn(core.t("network_private"), [item["text"] for item in core.form()["items"]])
                self.assertEqual(core.network_address.get(), "")
                self.assertTrue(core.network_address.options["labels"][""])
                self.assertEqual(core.network_address.options["labels"]["192.0.2.1"], addresses["192.0.2.1"])
                self.assertEqual(core.user.value, "local.user")
                core.requests()
                switch = next(button for button in core.buttons if button.options.get("key") == "network_placeholder")
                self.assertNotIn("group", switch.options)
                switch.command()
                self.assertEqual(core.network_address.get(), "")
                with self.assertRaisesRegex(UpdateError, "network_select"):
                    core.apply_network()
                core.buttons[1].command()
                self.assertIsNone(core.form())
            activate.assert_not_called()
            site.announce.assert_not_called()
            with patch("kiosk.launcher.windows.local_networks", return_value={"192.0.2.1": addresses["192.0.2.1"]}):
                core.control({"action": "pending"})
                self.assertEqual(core.network_address.get(), "192.0.2.1")
                activate.assert_not_called()

    def test_registered_folder_cannot_be_reconfigured_as_portable_from_the_page(self):
        root = self.root / "installed"
        root.mkdir()
        write(root / "windows-install.json", {"test": True})
        core = DesktopCore(self.assets, root / "ScreenAxisData", "Test")
        self.addCleanup(core.shutdown)
        core.launcher_host = Mock(csrf="approved")
        self.assertTrue(self.api(core)["installed"])
        with self.assertRaises(UpdateError):
            core.control(dict(action="configure", role="portable", language="ru", host="192.0.2.1", port=5443))
        self.assertFalse(core.desktop.settings.exists())

    def test_empty_site_goes_to_the_real_editor_without_skipping_management(self):
        core = DesktopCore(self.assets, self.root / "empty-site", "Test")
        self.addCleanup(core.shutdown)
        core.launcher_host = Mock(csrf="approved")
        self.assertFalse(self.api(core)["editorOpen"])
        with patch.object(core.views["editor"], "live", return_value=True):
            self.assertTrue(self.api(core)["editorOpen"])
        core.role, core.configured, core.empty = "server", True, True
        with patch.object(core.desktop, "site", Mock()), patch("kiosk.windows_client.desktop_actions.manage") as gate:
            core.control({"action": "manage"})
            self.assertEqual(core.desktop.destination, "/admin/posts/create")
            core.control({"action": "course"})
            self.assertEqual(core.desktop.destination, "/admin/training")
            core.empty = False
            core.control({"action": "manage"})
            self.assertEqual(core.desktop.destination, "/admin/posts")
            core.control({"action": "workspace"})
            self.assertEqual(core.desktop.destination, "/admin")
            self.assertEqual(gate.call_count, 4)

    def test_countdown_can_be_cancelled_or_started_early(self):
        core = DesktopCore(self.assets, self.root / "countdown", "Test")
        self.addCleanup(core.shutdown)
        core.configured = True
        core.desktop.options = dict(role="display", host="127.0.0.1", port=5443)
        core.desktop.display = Mock()
        core.desktop.display.stopped.is_set.return_value = False
        core.views["launcher"].loaded = True
        core.control(dict(action="delay", seconds=24))
        self.assertEqual(read_settings(core.desktop.settings)["playback_delay"], 24)
        with patch.object(core.desktop, "open") as start, patch.object(core, "runtime_available", return_value=True):
            core.dispatch("ready", None)
            self.assertTrue(core.countdown)
            core.control(dict(action="cancel_start"))
            core.advance_start(time.monotonic() + 60)
            core.dispatch("ready", None)
            start.assert_not_called()
            core.control(dict(action="open"))
            self.wait(core)
            start.assert_called_once()
            self.assertFalse(core.hidden)
            view = Mock(kind="playback")
            view.accept.return_value = "ready"
            core.view_event(view, None, {})
            self.assertTrue(core.hidden)

    def test_trial_blocks_real_editor_and_course_without_disabling_exit(self):
        core = DesktopCore(self.assets, self.root / "trial-access", "Test")
        self.addCleanup(core.shutdown)
        core.launcher_host = Mock(csrf="approved")
        core.configured = core.trial = True
        state = self.api(core)
        self.assertTrue(state["trial"])
        self.assertFalse(state["busy"])
        self.assertEqual(state["notice"], core.t("checking_trial"))
        with patch("kiosk.windows_client.desktop_actions.manage") as gate:
            for role in ("server", "combined", "display", "portable"):
                core.role = role
                site = Mock() if role in ("server", "combined") else None
                with patch.object(core.desktop, "site", site), patch.object(core.desktop, "client", Mock(pending=None)):
                    for action in ("manage", "course"):
                        with self.subTest(role=role, action=action), self.assertRaisesRegex(UpdateError, "checking_trial"):
                            core.control({"action": action})
            gate.assert_not_called()
            self.assertFalse(hasattr(core.desktop, "destination"))
            with patch.object(core.desktop, "exit_locked", return_value=True), patch.object(core, "show"):
                core.control({"action": "exit"})
                self.assertIsNotNone(core.form_id)
                self.assertEqual(core.buttons[0].options["key"], "check_exit_code")
                core.buttons[-1].command()
            core.trial = False
            with patch.object(core.desktop, "site", Mock()):
                core.control({"action": "course"})
                self.assertEqual(core.desktop.destination, "/admin/training")
                gate.assert_called_once()

    def test_late_restart_cannot_disconnect_a_reopened_editor(self):
        core = DesktopCore(self.assets, self.root / "late-restart", "Test")
        self.addCleanup(core.shutdown)
        view = core.views["editor"]
        event = Mock()
        view.event = event
        view.wanted = True
        view.failed(time.monotonic())
        view.poll(view.due + 1)
        self.assertEqual(event.call_args.args[0], "restart")
        child = Mock()
        child.poll.return_value = None
        with patch("subprocess.Popen", return_value=child), patch("threading.Thread"):
            view.open("http://127.0.0.1:8080/", self.root, "en")
        with patch.object(core.desktop, "close_management") as closed, patch.object(core, "show"):
            core.dispatch(*event.call_args.args)
            self.assertTrue(view.live() and view.wanted)
            closed.assert_not_called()

    def test_editor_reuses_a_session_only_for_a_successfully_reactivated_window(self):
        core = DesktopCore(self.assets, self.root / "restart-session", "Test")
        self.addCleanup(core.shutdown)
        app = core.desktop
        view = core.views["editor"]
        app.site = Mock()
        app.site.local_manager.return_value.profile = {"device_id": "a" * 32}
        for result in ("alive", "exited", "pipe", "interrupted"):
            with self.subTest(result=result):
                old = app.management = Mock()
                old.client.profile = {"device_id": "a" * 32}
                old.entry_url.return_value = "http://127.0.0.1:8081/"
                old.interrupted = result == "interrupted"
                child = view.process = Mock()
                view.wanted = True
                child.poll.return_value = 1 if result == "exited" else None
                if result == "exited":
                    view.poll(time.monotonic())
                    self.assertGreater(view.due, 0)
                if result == "pipe":
                    child.stdin.write.side_effect = BrokenPipeError()
                fresh = Mock()
                fresh.poll.return_value = None
                with patch("kiosk.windows_client.desktop.ManagementHost") as make_host, \
                        patch("subprocess.Popen", return_value=fresh) as spawn, patch("threading.Thread"), \
                        patch.object(app, "exit_locked", return_value=False):
                    host = make_host.return_value
                    host.client.profile = {"device_id": "a" * 32}
                    host.entry_url.return_value = "http://127.0.0.1:8080/"
                    app.open(manager=True)
                    if result == "alive":
                        self.assertIs(app.management, old)
                        old.stop.assert_not_called()
                        spawn.assert_not_called()
                    else:
                        old.stop.assert_called_once()
                        host.start.assert_called_once()
                        self.assertIs(app.management, host)
                        self.assertIs(view.process, fresh)
                        core.view_event(view, child, {"event": "ended"})
                        self.assertIs(app.management, host)
                        self.assertEqual(view.due, 0)
                view.stop()
                app.close_management()

    def test_trial_remembers_only_a_loaded_launcher_hidden_by_the_user(self):
        core = DesktopCore(self.assets, self.root / "trial-launcher", "Test")
        self.addCleanup(core.shutdown)
        core.configured = core.trial = True
        view = core.views["launcher"]
        view.wanted = True
        core.view_event(view, None, {"event": "close"})
        self.assertTrue(core.hidden)
        self.assertFalse(core.launcher_ready)
        core.hidden = False
        view.wanted = True
        core.view_event(view, None, {"event": "ready"})
        self.assertTrue(core.launcher_ready)
        core.view_event(view, None, {"event": "close"})
        self.assertTrue(core.hidden)
        self.assertFalse(view.loaded)
        self.assertTrue(core.launcher_ready)
        core.hidden = False
        self.assertFalse(core.launcher_ready)

    def test_shutdown_error_does_not_restart_an_intentionally_closed_site(self):
        from kiosk.windows_client.supervision import supervise

        core = DesktopCore(self.assets, self.root / "stop", "Test")
        self.addCleanup(core.shutdown)

        def stop():
            core.exit()
            self.wait(core)
            self.assertFalse(core.root.running)
            return core.outcome

        with patch.object(core.desktop, "stop", side_effect=OSError("interrupted")) as shutdown:
            self.assertEqual(supervise(stop, lambda: "en", Mock(), sleep=Mock()), 0)
            shutdown.assert_called_once()
        core.outcome = 72
        core.dispatch("failed", OSError())
        self.assertEqual(core.outcome, 1)

    def test_new_combined_site_waits_for_content_and_editor_close(self):
        core = DesktopCore(self.assets, self.root / "first-screen", "Test")
        self.addCleanup(core.shutdown)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with patch.object(core.desktop, "open") as start, patch.object(core, "runtime_available", return_value=True):
            core.control(dict(action="configure", host="127.0.0.1", port=port, role="combined",
                              language="en", name="First", username="admin", password=secrets.token_urlsafe(27),
                              mode="tv", volume=75))
            self.wait(core)
            self.assertTrue(core.snapshot()["waitingForPost"])
            display = core.desktop.display
            deadline = time.monotonic() + 15
            while not display.snapshot and time.monotonic() < deadline:
                core.root.cycle()
                time.sleep(.025)
            self.assertIsNotNone(display.snapshot)
            self.assertFalse(display.snapshot.has_posts)
            core.dispatch("ready", None)
            core.first_playback()
            start.assert_not_called()
            self.assertTrue(core.empty)
            core.empty = False
            core.deferred.update(("ready", "revoked"))
            core.first_playback()
            start.assert_not_called()
            post = Mock(has_posts=True, generation="first")
            with patch.object(display, "snapshot", post):
                core.first_playback()
                start.assert_not_called()
                core.deferred.remove("revoked")
                core.deferred.add("reopen")
                core.first_playback()
                start.assert_not_called()
                core.deferred.remove("reopen")
                with patch.object(core.views["editor"], "live", return_value=True):
                    core.first_playback()
                start.assert_not_called()
                core.first_playback()
                self.wait(core)
                self.assertFalse(core.waiting_for_post)
                self.assertNotIn("ready", core.deferred)
                self.assertFalse(core.empty)
                core.first_playback()
                self.assertTrue(core.auto_pending)
                self.assertIsNone(core.countdown)
                core.views["launcher"].loaded = True
                core.advance_start(100)
                self.assertEqual(core.countdown, 110)
                core.advance_start(109)
                start.assert_not_called()
                core.advance_start(110)
                self.wait(core)
                start.assert_called_once_with()

    def test_remote_training_uses_the_approved_management_flow_and_resets_the_target(self):
        core = DesktopCore(self.assets, self.root / "training-target", "Test")
        self.addCleanup(core.shutdown)
        core.configured = True
        core.role = "display"
        client = core.desktop.client = Mock(profile={"mode": "tv"}, pending=None)
        client.exit_access.active = False
        with patch("kiosk.windows_client.desktop_actions.remote_access") as access:
            core.control({"action": "course"})
            access.assert_called_once_with(core)
            self.assertEqual(core.desktop.destination, "/admin/training")
            core.control({"action": "manage"})
            self.assertEqual(core.desktop.destination, "/admin/posts")
            core.control({"action": "workspace"})
            self.assertEqual(core.desktop.destination, "/admin")
            client.exit_access.active = True
            with patch("kiosk.windows_client.exit_prompt.exit_prompt") as prompt:
                core.control({"action": "course"})
                prompt.assert_called_once_with(core)
                self.assertEqual(access.call_count, 3)

    def test_editor_close_expires_the_management_session(self):
        core = DesktopCore(self.assets, self.root / "session", "Test")
        self.addCleanup(core.shutdown)
        management = core.desktop.management = Mock()
        view = Mock(kind="editor")
        view.accept.return_value = "close"
        core.view_event(view, None, {})
        management.stop.assert_called_once()
        self.assertIsNone(core.desktop.management)

    def test_dead_player_restores_sync_but_does_not_cancel_an_intentional_exit(self):
        core = DesktopCore(self.assets, self.root / "player", "Test")
        self.addCleanup(core.shutdown)
        display = Mock()
        display.stopped.is_set.return_value = False
        display.thread.is_alive.return_value = True
        display.player.interrupted = True
        app = core.desktop
        app.client = Mock()
        app.display = display
        app.unlocked = "receipt"
        with patch.object(app, "resume_display") as resume, patch.object(app, "open") as start:
            core.watch_sync(time.monotonic())
            self.wait(core)
            resume.assert_called_once()
            app.display = display
            core.dispatch("ready", None)
            app.unlocked = None
            core.playback_paused = True
            core.dispatch("ready", None)
            start.assert_not_called()
            display.stopped.is_set.return_value = True
            core.watch_sync(time.monotonic() + 180)
            self.assertFalse(core.working)

    def test_windows_network_hint_only_for_lan_server_replacement(self):
        from kiosk.windows_client.rollout_panel import review_clients

        core = DesktopCore(self.assets, self.root / "lan-hint", "Test")
        self.addCleanup(core.shutdown)
        site = Mock()
        with patch.object(core.desktop, "site", site):
            for language in ("ru", "en", "de"):
                core.language = language
                hint = core.t("network_private")
                self.assertIn("ScreenAxis.exe", hint)
                for host, part, expected in (("127.0.0.1", "server", False), ("192.0.2.1", "windows", False),
                                             ("192.0.2.1", "server", True)):
                    site.address = (host, 5443)
                    entry = dict(requires={}, size=1048576, version="1.0.0-light.20")
                    inspection = SimpleNamespace(order=[part], required_bytes=2097152, manifest={"parts": {part: entry}})
                    review_clients(core, Path("trial.kiosk-update"), inspection, [], [])
                    items = core.form()["items"]
                    self.assertEqual(sum(item["text"] == hint for item in items), int(expected))

    def test_automatic_update_status_tracks_received_bytes_and_waits_for_editor(self):
        core = DesktopCore(self.assets, self.root / "download", "Test")
        self.addCleanup(core.shutdown)
        display = Mock(profile={"server_version": "v1"}, error=None, snapshot=None, player=None)
        core.desktop.display = display
        software = display.software
        for language in ("ru", "en", "de"):
            core.language = language
            with self.subTest(language=language):
                software.paused = threading.Event()
                software.phase = "downloading"
                for received, total, expected in ((0, 0, ""), (0, 100, " 0%"), (45, 182, " 24%"),
                                                  (1819, 1820, " 99%"), (182, 182, " 100%")):
                    software.received, software.total = received, total
                    self.assertEqual(core.snapshot()["updates"], core.t("loading") + expected)
                software.paused.set()
                self.assertEqual(core.snapshot()["updates"], core.t("software_stopped"))
                software.paused.clear()
                software.phase = "software_offline"
                self.assertEqual(core.snapshot()["updates"], core.t("software_offline"))
                software.phase = "software_approval"
                self.assertEqual(core.snapshot()["updates"], core.t("software_ready"))
                with patch.object(core.views["editor"], "live", return_value=True):
                    self.assertEqual(core.snapshot()["updates"], core.t("software_wait_editor"))
                    self.assertNotEqual(core.snapshot()["updates"], core.t("error"))
                software.phase = ""
                self.assertEqual(core.snapshot()["updates"], "")

    def test_recovered_update_has_one_message_for_storage_and_launch_failures(self):
        core = DesktopCore(self.assets, self.root / "rollback", "Test")
        self.addCleanup(core.shutdown)
        display = Mock(profile={"server_version": "v1"}, error=None, snapshot=None, player=None)
        display.software.paused = threading.Event()
        core.desktop.display = display
        for reason in ("damaged_runtime", "launch_failed", "launch_interrupted", "software_storage"):
            display.software.phase = reason
            expected = "software_storage" if reason == "software_storage" else "software_rollback"
            self.assertEqual(core.snapshot()["updates"], core.t(expected))
        self.assertNotEqual(core.t("damaged_runtime"), core.t("software_rollback"))

    def test_cached_notice_requires_live_confirmed_playback(self):
        core = DesktopCore(self.assets, self.root / "notice", "Test")
        self.addCleanup(core.shutdown)
        display = Mock(profile={"server_version": "v1"}, error="offline")
        display.snapshot.generation = "current"
        display.snapshot.version = {"web_version": "v2"}
        display.player.displayed.return_value = ("current", 1)
        core.desktop.display = display
        core.dispatch("error", "offline")
        playback = core.views["playback"]
        with patch.object(playback, "live", return_value=True):
            playback.loaded = True
            self.assertEqual(core.snapshot()["notice"], core.t("offline_cached"))
            display.player.displayed.return_value = ("old", 1)
            self.assertEqual(core.snapshot()["notice"], core.t("offline"))
        display.player.displayed.return_value = ("current", 1)
        self.assertEqual(core.snapshot()["notice"], core.t("offline"))

    def test_training_storage_failure_and_retry_do_not_replace_the_site_status(self):
        core = DesktopCore(self.assets, self.root / "lesson-retry", "Test")
        self.addCleanup(core.shutdown)
        core.launcher_host = Mock(csrf="approved")
        core.message.set("Current site")
        step = dict(chapter="site", step="network", done=["network"], skipped=[])
        data = dict(action="lesson", training=step, event="demo")
        previous = dict(core.lessons.progress)
        with patch.object(core.lessons, "persist", side_effect=PermissionError("locked")):
            for kind, values in (("action", data), ("appearance", {})):
                self.assertFalse(self.api(core, kind, values)["ok"])
                self.assertEqual(self.api(core)["notice"], "Current site")
        self.assertEqual(core.lessons.progress, previous)
        self.assertTrue(self.api(core, "action", data)["ok"])
        self.assertEqual(self.api(core)["notice"], "Current site")
        self.assertEqual(core.lessons.progress["done"], ["network"])

    def test_launcher_requests_in_flight_at_close_expire_without_changing_the_live_window(self):
        core = DesktopCore(self.assets, self.root / "closing-queue", "Test")
        self.addCleanup(core.shutdown)
        host = core.launcher_host = Mock(csrf="approved")
        host.invalidate.side_effect = lambda: setattr(host, "csrf", None)
        core.working = True
        view = Mock(kind="launcher")
        view.accept.return_value = "close"
        core.view_event(view, None, {})
        self.assertTrue(core.hidden)
        with patch.object(core, "control") as action, patch.object(core, "failed", wraps=core.failed) as failure:
            result = self.api(core, "action", {"action": "discover"})
            self.assertEqual(result, {"ok": False, "error": core.t("permission_expired")})
            core.hidden = False
            host.csrf = "reopened"
            core.message.set("Current window")
            self.assertFalse(self.api(core)["ok"])
            self.assertEqual(core.message.value, "Current window")
            host.csrf = "approved"
            core.closing = True
            self.assertFalse(self.api(core, "action", {"action": "discover"})["ok"])
            action.assert_not_called()
            failure.assert_not_called()

    def test_scan_closed_during_discovery_exits_after_the_worker(self):
        core = DesktopCore(self.assets, self.root / "scan", "Test")
        self.addCleanup(core.shutdown)
        core.working = True
        view = Mock(kind="launcher")
        view.accept.return_value = "close"
        core.view_event(view, None, {})
        self.assertTrue(core.hidden)
        core.dispatch("done", (None, []))
        self.wait(core)
        self.assertFalse(core.root.running)

    def test_signed_web_changes_desktop_theme_and_can_roll_back(self):
        from kiosk.updates.page_install import rollback_pages
        from kiosk.windows_client.desktop_skin import presentation_css
        from kiosk.windows_client.page_update import summary
        from kiosk.windows_client.site import ScreenSite

        site = ScreenSite(self.root / "skin", self.assets)
        self.addCleanup(site.stop)
        credentials = "admin", secrets.token_urlsafe(27)
        site.setup("Local", *credentials, "en", "127.0.0.1", 0)
        desktop = SimpleNamespace(site=site)
        self.assertEqual(presentation_css(desktop), "")
        site.update_pages(self.root / "controls.kiosk-update", *credentials)
        self.assertIn("--theme-button:#00675a;", presentation_css(desktop))
        rollback_pages(site.installation, summary(site.installation)[2], *credentials)
        self.assertEqual(presentation_css(desktop), "")

    def test_review_retry_does_not_transfer_fields_to_a_different_identity(self):
        core = DesktopCore(self.assets, self.root / "review-retry", "Test")
        self.addCleanup(core.shutdown)
        core.language = "en"
        request = dict(platform="windows", id="a" * 32, verification="b" * 24)
        other = dict(platform="windows", id="c" * 32, verification="d" * 24)
        previous = ("admin", request["id"], request["verification"]), ("West", "TV", "65%", "English")
        for user, second, expected in (("operator", request, False),
                                       ("admin", {**request, "verification": "e" * 24}, False),
                                       ("admin", request, True)):
            core.user = Mock()
            core.user.get.return_value = user
            core.review_retry = previous
            core.review(([other, second], Mock()))
            self.assertEqual(core.device.get(), "West" if expected else "")
            self.assertEqual(core.request.current(), int(expected))
            self.assertIsNone(core.review_retry)
            self.assertFalse(core.compare.get())
        core.compare.set(True)
        core.code.set("sample")
        core.request.set(core.request.options["choices"][0])
        core.request.selected(None)
        self.assertEqual(core.device.get(), "")
        self.assertEqual(core.volume.get(), "75%")
        self.assertFalse(core.compare.get())
        self.assertEqual(core.code.get(), "")

    def test_renew_and_auto_connect_after_one_owner_review(self):
        from kiosk.database import get_database

        server = DesktopCore(self.assets, self.root / "renew-site", "Test")
        self.addCleanup(server.shutdown)
        display = DesktopCore(self.assets, self.root / "renew-client", "Test")
        self.addCleanup(display.shutdown)
        address = dict(host="127.0.0.1", port=server.suggested_port)
        server.control(dict(action="configure", role="server", language="ru", name="Lab",
                            username="admin", password=secrets.token_urlsafe(27), **address))
        self.wait(server)
        self.assertTrue(server.snapshot()["signedIn"])
        display.control(dict(action="configure", role="display", language="ru", **address))
        self.wait(display)
        client = display.desktop.client
        previous = client.pending
        with server.desktop.site.app.app_context(), get_database() as database:
            database.execute("UPDATE pairing_requests SET created_at=created_at-310,expires_at=expires_at-310 WHERE id=?",
                             (previous.request_id,))
        display.control(dict(action="renew"))
        self.wait(display)
        ticket = client.pending
        self.assertNotEqual(ticket.request_id, previous.request_id)
        self.assertEqual(ticket.verification, previous.verification)
        server.requests()
        self.assertFalse(server.user.winfo_manager())
        server.read_requests()
        self.wait(server)
        server.device.value = "Lobby"
        server.code.value = ticket.code
        server.compare.value = True
        server.approve()
        self.wait(server)
        self.assertFalse(server.snapshot()["newScreen"])
        display.watch_approval(time.monotonic())
        deadline = time.monotonic() + 10
        while (display.approval_check or display.working) and time.monotonic() < deadline:
            display.root.cycle()
            time.sleep(.025)
        self.assertIsNone(client.pending)
        self.assertEqual(client.profile["name"], "Lobby")
        self.assertTrue(display.snapshot()["registered"])
        server.control(dict(action="logout"))
        server.requests()
        self.assertTrue(server.user.winfo_manager())

    def test_approval_session_requires_identity_and_expires(self):
        root = self.root
        core = DesktopCore(self.assets, root / "site-test", "Test")
        self.addCleanup(core.shutdown)
        password = secrets.token_urlsafe(27)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        core.control(dict(action="configure", host="127.0.0.1", port=port, role="server",
                          language="en", name="Sample", username="admin", password=password))
        self.wait(core)
        self.assertTrue(core.snapshot()["server"])
        self.assertTrue(core.empty)
        site = core.desktop.site
        client = open_device(root / "station")
        ticket = client.begin(*site.address)
        settings = dict(mode="tv", language="en", name="Station", volume=75)
        owner = dict(username="admin", password=password)
        entries, grant = site.server.review_pending(**owner)
        self.assertEqual(len(entries), 1)
        with self.assertRaisesRegex(Exception, "verification_mismatch"):
            grant(ticket.request_id, ticket.code, "other", **settings)
        with patch("kiosk.features.devices.registration.time.monotonic", return_value=time.monotonic() + 121):
            with self.assertRaisesRegex(Exception, "permission_expired"):
                grant(ticket.request_id, ticket.code, ticket.verification, **settings)
        core.requests()
        core.user.value = "admin"
        core.password.value = password
        core.read_requests()
        self.wait(core)
        core.launcher_host = Mock(csrf="approved")
        self.assertEqual(self.api(core)["form"], core.form())
        self.assertNotIn(password, json.dumps(core.form()))
        self.assertFalse(any(c.options["text"] == core.t("password") for c in core.controls))
        core.device.value = "Station"
        core.code.value = ticket.code
        with self.assertRaisesRegex(UpdateError, "verify"):
            core.approve()
        core.compare.value = True
        core.volume.value = "64%"
        core.approval = Mock(side_effect=RegistrationError("permission_expired"))
        core.approve()
        self.wait(core)
        self.assertIsNone(core.approval)
        self.assertEqual(core.user.value, "admin")
        self.assertEqual(core.password.value, "")
        self.assertNotIn(ticket.code, json.dumps(core.form()))
        self.assertNotIn("Station", json.dumps(core.form()))
        core.password.value = password
        core.read_requests()
        self.wait(core)
        self.assertEqual(core.device.value, "Station")
        self.assertEqual(core.volume.value, "64%")
        self.assertEqual(core.code.value, "")
        self.assertFalse(core.compare.value)
        core.code.value = ticket.code
        core.compare.value = True
        core.approve()
        self.wait(core)
        self.assertEqual(client.confirm(ticket.verification)["name"], "Station")
        self.assertFalse(core.form())
        with self.assertRaisesRegex(ValueError, "invalid_mode"):
            core.control(dict(action="execute"))
