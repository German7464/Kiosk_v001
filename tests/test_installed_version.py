import sys
import tempfile
import unittest
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from kiosk.updates.storage import UpdateError, digest, load, write
from kiosk.windows_client import setup_windows as setup
from kiosk.windows_client.desktop_core import DesktopCore
from kiosk.windows_client.installed_version import sync_installed_version
from kiosk.windows_client.runtime_launch import TrialWatch
from kiosk.windows_client.site_trial import ServerTrial


BASE = "1.0.0-light.19"
WINDOWS = "1.0.0-light.20"
SERVER = "1.0.0-light.21"
SLOT = "d" * 32


class InstalledVersionTests(unittest.TestCase):
    def setUp(self):
        area = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(area).resolve() / "Registered"
        self.data = self.root / setup.DATA
        self.runtime = Mock(root=self.root, home=self.data / "runtime")
        self.active = self.runtime.home / SLOT / "program"
        self.state = {"active": SLOT, "pending": None}
        self.runtime.state.return_value = self.state
        for folder, identity in ((self.root, dict(version=BASE, build="a"*40)),
                                 (self.active, dict(version=SERVER, windows=WINDOWS, build="b"*40))):
            (folder / setup.RELEASE).parent.mkdir(parents=True)
            write(folder / setup.RELEASE, identity)
            write(folder / setup.TRUST, {"synthetic": True})
            (folder / setup.PROGRAM).write_bytes(b"synthetic executable")
        self.preset = dict(role="combined", language="ru")
        self.owner = dict(self.preset, root=str(self.root), product=setup.product_id(False), id="c"*32,
                          trust=digest(self.root / setup.TRUST), program=digest(self.root / setup.PROGRAM),
                          payload="d"*64, version=BASE)
        write(self.root / setup.PRESET, self.preset)
        for folder in (self.root, self.data):
            write(folder / setup.OWNER, self.owner)
        self.server = dict(version=SERVER, build="b"*40, schema=2, slot="e"*32)
        (self.data / "site/store").mkdir(parents=True)
        write(self.data / "site/store/active.json", self.server)
        write(self.data / "site/display-site.json", self.server)
        self.desktop = SimpleNamespace(program=self.root, folder=self.data, options=dict(self.preset), site=None)
        self.values = {setup.RECORD: {}}
        self.uninstaller = self.root / "unins000.exe"
        self.uninstaller.write_bytes(b"uninstaller")
        self.key = self.register(False)
        self.registry = SimpleNamespace(HKEY_CURRENT_USER=object(), REG_SZ=1, KEY_READ=0x20019, KEY_QUERY_VALUE=1,
                                        KEY_SET_VALUE=2, KEY_WOW64_64KEY=256, OpenKey=Mock(side_effect=self.open),
                                        QueryValueEx=Mock(side_effect=self.read), SetValueEx=Mock(side_effect=self.save))
        self.enterContext(patch.dict(sys.modules, winreg=self.registry))
        self.maintenance = self.enterContext(patch.object(setup, "maintenance_active", return_value=False))
        self.enterContext(patch.object(sys, "frozen", True, create=True))
        self.enterContext(patch.object(sys, "executable", str(self.active / setup.PROGRAM)))
        self.select(self.active)

    def register(self, production):
        product = setup.product_id(production)
        key = setup.UNINSTALL + "\\" + product + "_is1"
        self.values[setup.RECORD][product] = str(self.root)
        self.values[key] = dict(DisplayVersion=BASE, DisplayName=setup.product_name(production),
                                InstallLocation=str(self.root), UninstallString=f'"{self.uninstaller}"')
        return key

    def select(self, folder):
        sys.executable = str(folder / setup.PROGRAM)
        self.desktop.resources = (folder / setup.RELEASE).parent

    @contextmanager
    def open(self, hive, path, *, access):
        self.assertIs(hive, self.registry.HKEY_CURRENT_USER)
        self.assertIn(access, (0x20119, 0x103))
        if path not in self.values:
            raise FileNotFoundError
        yield path

    def read(self, key, name):
        if name not in self.values[key]:
            raise FileNotFoundError
        return self.values[key][name], self.registry.REG_SZ

    def save(self, key, name, reserved, kind, value):
        self.assertEqual((name, reserved, kind), ("DisplayVersion", 0, self.registry.REG_SZ))
        self.values[key][name] = value

    def sync(self):
        sync_installed_version(self.desktop, self.runtime)

    def test_server_acknowledgement_uses_windows_and_preserves_the_base_kit(self):
        site = self.desktop.site = Mock()
        site.local_manager.return_value.status.return_value = dict(mode="management", server_version=SERVER)
        trial = ServerTrial.__new__(ServerTrial)
        trial.window = SimpleNamespace(desktop=self.desktop, role="server")
        trial.runtime, trial.launch = self.runtime, SimpleNamespace(version=SERVER)
        self.state["pending"] = dict(phase="trial", slot=SLOT)
        self.runtime.acknowledge.side_effect = UpdateError("wrong_trial")
        with self.assertRaises(UpdateError):
            trial.verify()
        self.sync()
        self.registry.SetValueEx.assert_not_called()
        self.runtime.acknowledge.side_effect = lambda *a, **k: self.state["pending"].update(phase="delivery")
        trial.verify()
        self.state["pending"] = None
        self.sync()
        self.registry.SetValueEx.assert_called_once_with(self.key, "DisplayVersion", 0, 1, WINDOWS)
        for folder in (self.root, self.data):
            self.assertEqual(load(folder / setup.OWNER), self.owner)

    def test_display_updates_after_first_render_and_reconciles_rollback_on_startup(self):
        self.desktop.options["role"] = "display"
        self.state.update(version=WINDOWS, highest=WINDOWS)
        display = self.desktop.display = Mock()
        display.profile = {"device_id": "f" * 32}
        display.software.runtime = self.runtime
        self.desktop.resume_server = Mock()
        window = SimpleNamespace(trial=True, desktop=self.desktop, closing=False, working=False, root=Mock(),
                                 task=lambda start, done: start())
        trial = TrialWatch.__new__(TrialWatch)
        trial.window, trial.runtime, trial.launch, trial.deadline = window, self.runtime, Mock(), float("inf")
        DesktopCore.resume(window)
        display.player.displayed.return_value = (None, None)
        trial.poll()
        self.registry.SetValueEx.assert_not_called()
        display.player.displayed.return_value = (1, 23)
        trial.poll()
        self.assertFalse(window.trial)
        self.assertEqual(self.values[self.key]["DisplayVersion"], WINDOWS)
        self.select(self.root)
        self.state.update(active=None, version=BASE, error="damaged_runtime")
        DesktopCore.resume(window)
        self.assertEqual(self.values[self.key]["DisplayVersion"], BASE)
        self.assertEqual(self.registry.SetValueEx.call_count, 2)

    def test_confirmed_server_is_visible_even_when_delivery_cannot_resume(self):
        self.state["pending"] = dict(phase="delivery", slot=SLOT)
        self.runtime.continue_delivery.side_effect = UpdateError("rollout_active")
        self.desktop.site = Mock()
        self.desktop.site.app.app_context.return_value = nullcontext()
        self.desktop.resume_server = Mock()
        self.desktop.display = Mock()
        window = SimpleNamespace(trial=False, desktop=self.desktop, task=lambda start, done: start())
        with patch("kiosk.windows_client.desktop_core.get_database", return_value=Mock()), \
                patch("kiosk.windows_client.site_update.ServerRuntime", return_value=self.runtime):
            with self.assertRaisesRegex(UpdateError, "rollout_active"):
                DesktopCore.resume(window)
        self.assertEqual(self.values[self.key]["DisplayVersion"], WINDOWS)
        self.assertEqual(self.state["pending"]["phase"], "delivery")

    def test_distinct_release_registration_does_not_change_lab(self):
        key = self.register(True)
        for folder in (self.root, self.data):
            write(folder / setup.OWNER, dict(self.owner, product=setup.product_id(True)))
        self.sync()
        self.registry.SetValueEx.assert_called_once_with(key, "DisplayVersion", 0, 1, WINDOWS)
        self.assertEqual(self.values[self.key]["DisplayVersion"], BASE)

    def test_portable_unregistered_or_source_runs_do_not_open_registry(self):
        with patch.object(sys, "frozen", False):
            self.sync()
        with patch.object(self.desktop, "folder", self.root.parent / "Portable"):
            self.sync()
        with patch.dict(self.desktop.options, role="portable"):
            self.sync()
        write(self.root / setup.PRESET, dict(self.preset, role="portable", portable_id="a"*32))
        self.sync()
        write(self.root / setup.PRESET, self.preset)
        self.maintenance.return_value = True
        self.sync()
        self.maintenance.return_value = False
        (self.root / setup.OWNER).unlink()
        self.sync()
        self.registry.OpenKey.assert_not_called()

    def test_stale_selection_or_unverified_server_cannot_change_version(self):
        for changes in (dict(active=None), dict(active="a"*32), dict(pending=dict(phase="restart")),
                        dict(pending=dict(phase="delivery", slot="e"*32))):
            with patch.dict(self.state, changes):
                self.sync()
        with patch.object(sys, "executable", str(self.root / setup.PROGRAM)):
            self.sync()
        write(self.data / "site/display-site.json", dict(self.server, build="c"*40))
        self.sync()
        write(self.data / "site/store/active.json", dict(self.server, build="c"*40))
        self.sync()
        self.desktop.options["role"] = "display"
        self.state["version"] = SERVER
        self.sync()
        self.registry.SetValueEx.assert_not_called()

    def test_unrelated_or_incomplete_installations_are_not_modified(self):
        for name, value in (("InstallLocation", str(self.root.parent)), ("DisplayName", "Other application"),
                            ("UninstallString", str(self.root.parent / "unins000.exe")), ("DisplayVersion", "1.0")):
            with patch.dict(self.values[self.key], {name: value}):
                self.sync()
        with patch.dict(self.values[setup.RECORD], {setup.product_id(False): str(self.root.parent)}):
            self.sync()
        with patch.dict(self.values[self.key]):
            self.values[self.key].pop("DisplayVersion")
            self.sync()
        with patch.dict(self.values):
            self.values.pop(self.key)
            self.sync()
        write(self.data / setup.OWNER, dict(self.owner, id="f"*32))
        self.sync()
        write(self.data / setup.OWNER, self.owner)
        (self.root / setup.PROGRAM).write_bytes(b"another program")
        self.sync()
        self.registry.SetValueEx.assert_not_called()

    def test_denied_access_does_not_abort_or_undo_a_confirmed_update(self):
        with patch.object(self.registry, "OpenKey", side_effect=PermissionError):
            self.sync()
        with patch.object(self.registry, "SetValueEx", side_effect=PermissionError):
            self.sync()
        self.assertEqual(self.values[self.key]["DisplayVersion"], BASE)
        self.sync()
        self.assertEqual(self.values[self.key]["DisplayVersion"], WINDOWS)

    def test_wrong_registry_value_type_and_unreadable_selection_are_ignored(self):
        with patch.object(self.registry, "QueryValueEx", return_value=(BASE, 4)):
            self.sync()
        with patch.object(self.runtime, "state", side_effect=UpdateError("invalid_selection")):
            self.sync()
        self.registry.SetValueEx.assert_not_called()
