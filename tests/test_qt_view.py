from importlib.util import find_spec
import os
from pathlib import Path
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch

from kiosk.windows_client.qt_view_io import Channel, configure_engine, local_origin, validate


PLAYBACK = "http://127.0.0.1:56001"
EDITOR = "http://m-" + "7" * 32 + ".localhost:56002"


class WindowPipes(TestCase):
    def test_role_bound_origins(self):
        for kind, good, wrong in (("editor", EDITOR, PLAYBACK), ("launcher", PLAYBACK, EDITOR),
                                  ("playback", PLAYBACK, EDITOR)):
            with self.subTest(kind=kind):
                self.assertEqual(local_origin(kind, good + "/open/start"), good)
                for url in (wrong, good + "@other.example", good.replace("http:", "file:"),
                            good.replace("http://", "http://user:pass@"), good + ".test",
                            good.replace("http:", "https:"), "http://localhost:5000", "http://127.0.0.1",
                            "http://127.0.0.1:123\\test", "http://127.0.0.1:123/\n"):
                    with self.assertRaises(ValueError):
                        local_origin(kind, url)

    def test_invalid_profiles_and_flags(self):
        options = dict(kind="launcher", url=PLAYBACK, profile=str(Path.cwd()), language="en", software=False)
        self.assertEqual(validate(options), options)
        for field, invalid in (("profile", "relative"), ("profile", str(Path.cwd() / ".." / "other")),
                               ("kind", "raw"), ("language", None), ("software", 1)):
            with self.assertRaises(ValueError):
                validate({**options, field: invalid})

    def test_renderer_rejects_external_debugger_and_unsafe_flags(self):
        names = ("QTWEBENGINE_DISABLE_SANDBOX", "QTWEBENGINE_REMOTE_DEBUGGING", "QTWEBENGINE_CHROMIUM_FLAGS",
                 "QTWEBENGINE_PROCESS_PATH", "QTWEBENGINE_RESOURCES_PATH", "QT_OPENGL")
        with patch.dict(os.environ, dict.fromkeys(names, "untrusted")):
            configure_engine(False)
            for name in names:
                self.assertNotIn(name, os.environ)
            configure_engine(True)
            self.assertEqual(os.environ["QTWEBENGINE_CHROMIUM_FLAGS"], "--disable-gpu")
            self.assertEqual(os.environ["QT_OPENGL"], "software")

    def test_disconnect_and_command_framing(self):
        with patch("kiosk.windows_client.qt_view_io.pipe", return_value=-1):
            channel = Channel()
        with patch("os.read", side_effect=[b'{"com', b'mand":"hide"}\n{"command":"show"}\n', b""]):
            self.assertEqual(channel.read(), {"command": "hide"})
            self.assertEqual(channel.read(), {"command": "show"})
            with self.assertRaises(EOFError):
                channel.read()
        with patch("os.read", return_value=b"x" * 4096):
            with self.assertRaises(EOFError):
                channel.read()


@skipUnless(find_spec("PySide6"), "Requires the Windows Qt toolchain")
class EmbeddedWindows(TestCase):
    def test_editor_never_reports_a_failed_entry_as_ready_or_replays_a_form(self):
        from PySide6.QtCore import QUrl
        from kiosk.windows_client.qt_view_runtime import Host

        host = Mock(kind="editor", closing=False, ready=False, origin=QUrl(EDITOR))
        host.sender.return_value = host.page
        host.page.url.return_value = QUrl(EDITOR + "/open/start")
        Host.loaded(host, False)
        host.fail.assert_called_once()
        self.assertFalse(host.ready)
        host.frame.reveal_view.assert_not_called()
        host.ping.assert_not_called()
        host.page.load.assert_not_called()
        host.fail.reset_mock()
        host.ready = True
        Host.loaded(host, False)
        host.fail.assert_not_called()
        host.page.load.assert_not_called()

    def test_native_editor_media_picker_uses_one_filter_even_for_mixed_mime_and_extension(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtWebEngineCore import QWebEnginePage
        from kiosk.windows_client.qt_view_policy import Page
        from kiosk.windows_client.qt_view_runtime import Host

        page = Mock()
        page.url.return_value = page.host.origin = QUrl(EDITOR)
        page.host.kind = "editor"
        page.host.choosing = page.host.closing = False
        page.host.choose = lambda *args: Host.choose(page.host, *args)
        modes = QWebEnginePage.FileSelectionMode
        with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("Piano.mp3", "")) as one, \
                patch("PySide6.QtWidgets.QFileDialog.getOpenFileNames", return_value=(["A.jpg", "B.png"], "")) as many:
            select = lambda *types: Page.chooseFiles(page, modes.FileSelectOpen, ["ignored"], types)
            self.assertEqual(select(".mp3", "audio/mpeg"), ["Piano.mp3"])
            self.assertEqual(one.call_args.args[2:], ("", "MP3 (*.mp3)"))
            self.assertFalse(page.host.choosing)
            self.assertEqual([call.kwargs["active"] for call in page.host.send.call_args_list], [True, False])
            self.assertEqual(Page.chooseFiles(page, modes.FileSelectOpenMultiple, [], ["image/*"]), ["A.jpg", "B.png"])
            self.assertIn("*.webp", many.call_args.args[-1])
            one.return_value = ("", "")
            self.assertEqual(select("image/jpeg", "image/png", "image/webp"), [])
            self.assertEqual(select("text/html"), [])
            self.assertEqual(Page.chooseFiles(page, modes.FileSelectSave, [], [".mp3"]), [])
            page.host.kind = "playback"
            self.assertEqual(select(".mp3"), [])
            page.host.kind = "editor"
            page.url.return_value = QUrl(PLAYBACK)
            self.assertEqual(select(".mp3"), [])
            self.assertEqual(one.call_count, 2)

    def test_saved_positions_follow_monitor_changes(self):
        from PySide6.QtCore import QRect
        from kiosk.windows_client.qt_frame import fitted

        areas = [QRect(0, 0, 1280, 688), QRect(-1920, 90, 1920, 1040)]
        previous = [-1899, 110, 1250, 830]
        self.assertEqual(fitted(areas, previous), QRect(*previous))
        for value in (previous, [], [1, 2, 0, 0], [1, False, 1200, 500], [20, 0, 1599, 900], None):
            self.assertTrue(areas[0].contains(fitted(areas[:1], value)))

    def test_block_external_requests_and_subframe_navigation(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtWebEngineCore import QWebEngineUrlRequestInfo
        from kiosk.windows_client.qt_view_policy import OriginFence, Page

        kinds = QWebEngineUrlRequestInfo.ResourceType
        root = QUrl(EDITOR)
        origin = OriginFence(None, root)
        page = Mock()
        page.host.origin = root
        for address, blocked, navigation in (
            (EDITOR + "/admin", False, True), (PLAYBACK, True, False), (EDITOR + "0", True, False),
            ("https://example.com", True, False), ("file:///sample.html", True, False),
            ("devtools://devtools", True, False), ("data:image/png,hello", False, False),
            ("blob:" + EDITOR + "/id", False, False), ("blob:" + PLAYBACK + "/id", True, False),
        ):
            with self.subTest(address=address):
                request = Mock()
                request.requestUrl.return_value = QUrl(address)
                request.resourceType.return_value = kinds.ResourceTypeImage
                origin.interceptRequest(request)
                self.assertEqual(request.block.called, blocked)
                for main in (True, False):
                    self.assertEqual(Page.acceptNavigationRequest(page, QUrl(address), None, main), navigation)
                request.resourceType.return_value = kinds.ResourceTypeMainFrame
                origin.interceptRequest(request)
                self.assertEqual(request.block.called, not navigation)

    def test_renderer_recovery_cannot_continue_forever_or_repeat_an_editor_action(self):
        from PySide6.QtCore import QUrl
        from kiosk.windows_client.qt_view_runtime import Host

        for kind, attempts in (("playback", 2), ("launcher", 2), ("editor", 0)):
            host = Mock(kind=kind, closing=False, stage=0, origin=QUrl(PLAYBACK))
            host.page.url.return_value = QUrl(PLAYBACK + "/kiosk")
            for _ in range(3):
                Host.recover(host)
            self.assertEqual(host.page.load.call_count, attempts)
            self.assertEqual(host.create_page.call_count, int(bool(attempts)))
            self.assertTrue(host.fail.called)
        host = Mock(kind="launcher", closing=False, stage=0, origin=QUrl(PLAYBACK))
        host.page.url.return_value = QUrl(PLAYBACK + "/open/used")
        Host.recover(host)
        host.page.load.assert_not_called()

    def test_protected_close_requires_parent_approval(self):
        from kiosk.windows_client.qt_view_runtime import Host

        for kind, signal in (("launcher", "close"), ("playback", "exit_prompt"), ("editor", "close")):
            host = Mock(kind=kind, last_exit=0)
            Host.user_close(host)
            host.send.assert_called_once_with(signal)
            self.assertEqual(host.quit.called, kind == "editor")
