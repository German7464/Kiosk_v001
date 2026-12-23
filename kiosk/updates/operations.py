import os
import socket
import subprocess
import sys
import time
import tkinter as tk
import uuid
from datetime import datetime, timezone
from pathlib import Path

from kiosk.core.branding import PRODUCT_NAME
from kiosk.updates.backup import PROOF, external_copy, recovery_point, restore_copy
from kiosk.updates.data import (
    copy_data, compare_data, data_size, database_path, inspect_media, read_database, roomy_copy_bytes, snapshot_program,
    verify_legacy,
)
from kiosk.updates.health import probe, probe_launcher
from kiosk.updates.migrations import manifest_fixture, migrate, program_fixture, validate_schema
from kiosk.updates.bundle import server_delivery
from kiosk.updates.package import compatible, ensure_space
from kiosk.updates.paths import path_error, project_paths
from kiosk.updates.platform import Busy, file_lock, launcher_process, read_control_byte, running_programs
from kiosk.updates.storage import (
    CLI, ENTRY, ROOT_ENV, SLOT_ENV, TRIAL_ENV, Installation, UpdateError, decode, load, require, sync_file, write,
)


class Cancelled(UpdateError):
    pass


def reason(error):
    if isinstance(error, OSError) and (code := path_error(error)):
        return code
    value = str(error) if isinstance(error, UpdateError) else getattr(error, "sqlite_errorname", "")
    if value and value.isascii() and all(character.isalnum() or character == "_" for character in value):
        return value
    return type(error).__name__


def administrator(data, username, password):
    from kiosk.core.credentials import AccountError, admin_password_matches, local_admin

    require(isinstance(username, str) and isinstance(password, str) and len(username) <= 128 and len(password) <= 128,
            "invalid_credentials")
    with read_database(database_path(data)) as db:
        import sqlite3

        db.row_factory = sqlite3.Row
        try:
            user = local_admin(db)
        except AccountError as error:
            raise UpdateError("ambiguous_administrator") from error
        require(user is not None and user["username"] == username.strip()
                and admin_password_matches(user, password), "invalid_credentials")


def access_control():
    if os.name == "nt":
        from kiosk.launcher.windows import inherited_stream

        return inherited_stream(-10, "rb", buffering=0)
    return os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0)


def publish(installation, request, report, *, retained=True):
    write(installation.request(request), report)
    if retained:
        write(installation.history, report)


def release_info(manifest, slot):
    return {**{key: manifest[key] for key in ("version", "build", "schema")}, "slot": slot}


def close_profiles(data):
    from kiosk.launcher.browser import KioskBrowser
    from kiosk.launcher.settings import available_browsers

    options = available_browsers()
    directory = data / "instance/browser"
    if not directory.exists():
        return
    profiles = tuple(path for path in directory.iterdir() if path.is_dir() and path.name.startswith("chrome-"))
    if profiles:
        require("chrome" in options, "chrome_profile_cannot_be_checked")
        browser = KioskBrowser()
        for profile in profiles:
            browser.release_display(profile, options["chrome"], "Google Chrome")


def configured_listener(data):
    from kiosk.launcher.service import managed_listener
    from kiosk.launcher.settings import SettingsFile

    settings = SettingsFile(data / "instance/launcher.json").load()
    host = socket.getaddrinfo(settings.host, settings.port, socket.AF_INET, socket.SOCK_STREAM)[0][4][0]
    with managed_listener(host, settings.port) as listener:
        listener.listen(1)


def migrate_target(installation, old, target, on_progress, cancelled):
    slot = target["slot"]
    progress = installation.slot(slot) / "migration.json"
    executable = installation.program(slot) / CLI
    env = installation.environment(slot, **{TRIAL_ENV: "migration"})
    command = [str(executable), "--update-migrate", str(old), str(target["schema"])]
    process = launcher_process(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    current = {}
    try:
        deadline = time.monotonic() + 1800
        while True:
            code = process.poll()
            if progress.exists():
                latest = load(progress)
                if current != latest:
                    current = latest
                    on_progress(**current)
            cancelled()
            if code is not None:
                require(code == 0, "migration_failed")
                return
            require(time.monotonic() < deadline, "migration_timeout")
            time.sleep(0.1)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)


def open_previous_mode(installation):
    try:
        launcher_process([str(installation.root / ENTRY)], env=installation.environment(installation.active()["slot"]),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True


def timestamp():
    return datetime.now(timezone.utc).isoformat()


class Update:
    def __init__(self, installation, request, control):
        self.installation = installation
        self.request = request
        self.control = control
        self.cancel_path = installation.request(request).with_suffix(".cancel")
        self.active = None
        self.target = None
        self.left = False
        self.commit_started = False
        self.visual = None
        self.same_release_repair = False
        self.report = {"id": request, "state": "checking", "phase": "preflight", "started_at": timestamp()}

    def show(self, state, **values):
        self.report.update(state=state, **values)
        publish(self.installation, self.request, self.report)
        if self.visual is not None:
            self.use_window(lambda: self.visual.update(self.report))

    def use_window(self, action):
        try:
            return action()
        except tk.TclError:
            self.visual = None
            self.report["progress_ui"] = "report_only"
            self.report["progress_error"] = "TclError"
            publish(self.installation, self.request, self.report)
            return None

    def prepare_window(self):
        from kiosk.updates.progress import Progress

        self.visual = self.use_window(lambda: Progress(self.cancel_path))
        if self.visual is not None:
            self.use_window(lambda: self.visual.update(self.report))
        self.report["progress_ui"] = "window" if self.visual is not None else "report_only"

    def cancelled(self):
        if self.visual is not None:
            self.use_window(self.visual.pump)
        if not self.commit_started and self.cancel_path.exists():
            raise Cancelled("cancelled_by_operator")

    def read_plan(self, direct=None):
        if direct is None:
            raw = self.control.readline(65537)
            require(0 < len(raw) <= 65536, "invalid_update_request")
            plan = decode(raw)
        else:
            plan = direct
        self.active = self.installation.active()
        self.report.update(active=self.active["version"], source=self.active["version"], source_build=self.active["build"])
        require(direct is not None or os.environ.get(SLOT_ENV) == self.active["slot"], "inactive_runtime")
        administrator(self.installation.data(self.active["slot"]), plan["username"], plan.pop("password"))
        return plan

    def before_stop(self, plan, repair=False):
        installation = self.installation
        source = self.active["slot"]
        data = installation.data(source)
        program = installation.program(source)
        verify = self.cancelled
        with server_delivery(installation, Path(plan["package"]), plan.get("review_id"), verify) as package:
            same_release = all(package.manifest[key] == self.active[key] for key in ("version", "build", "schema"))
            self.same_release_repair = repair and same_release
            if not self.same_release_repair:
                compatible(package.manifest, self.active)
            self.target = release_info(package.manifest, uuid.uuid4().hex)
            self.report.update(target=self.target["version"], target_build=self.target["build"])
            external = Path(plan["external"]) if plan.get("external") else None
            project_paths(installation, self.active, package.manifest["files"], external,
                          use_candidate_program=self.same_release_repair)
            self.fixture = manifest_fixture(package.manifest)
            validate_schema(data, self.active["schema"], fixture=self.fixture)
            needed = (data_size(data) * 3 + package.bytes + 64 * 1024**2
                      if self.same_release_repair else roomy_copy_bytes(data, program))
            ensure_space(installation.state, package.bytes + needed)
            self.show("checking", phase="verify_payload")
            slot = installation.slot(self.target["slot"])
            slot.mkdir()
            package.transfer(slot / "program", verify)
            package.check_release(slot / "program")
            require(program_fixture(slot / "program", self.target["schema"]) == self.fixture, "candidate_schema_mismatch")
            for name, value in zip(PROOF, (package.raw, package.signature), strict=True):
                path = slot / name
                path.write_bytes(value)
                sync_file(path)
            project_paths(installation, self.active, package.manifest["files"], external,
                          use_candidate_program=self.same_release_repair)
        verify()
        if not repair:
            self.prepare_window()
            require(self.visual is not None or not plan.get("external"), "update_progress_unavailable")
        write(installation.intent, {"id": self.request, "previous": source, "target": self.target["slot"],
                                    "running": bool(plan["running"])})
        prepare_admin = bool(plan.get("running") and plan.get("maintenance"))
        self.show("stop_requested", phase="prepare_admin" if prepare_admin else "stop_server",
                  prepared_admin=prepare_admin)

    def wait_for_launcher(self):
        end = time.monotonic() + 180
        while (signal := read_control_byte(self.control)) is None:
            self.cancelled()
            require(time.monotonic() < end, "launcher_stop_timeout")
            time.sleep(0.1)
        if signal == b"E":
            outcome = load(self.installation.request(self.request).with_suffix(".drain"))["result"]
            require(False, outcome)
        require(signal == b"S", "launcher_did_not_confirm_stop")
        self.left = True
        self.cancelled()

    def prepare_data(self, plan):
        installation = self.installation
        self.show("processing", phase="recovery_point")
        data = installation.data(self.active["slot"])
        close_profiles(data)
        point = recovery_point(installation, self.active, self.request, self.cancelled,
                               trusted_slot=self.target["slot"] if self.same_release_repair else None)
        self.report["recovery"] = self.request
        if plan.get("external"):
            self.show("processing", phase="external_copy")
            parent = Path(plan["external"])
            while parent is not None:
                self.cancelled()
                try:
                    copied = external_copy(point, parent, installation, self.cancelled)
                    self.report["external_copy"] = "verified"
                    self.report["external_folder"] = copied.name
                    break
                except Cancelled:
                    raise
                except (OSError, ValueError, UpdateError) as error:
                    self.report["external_copy"] = "failed"
                    self.show("processing", phase="external_copy", external_reason=reason(error))
                    require(self.visual is not None, "update_progress_unavailable")
                    parent = self.use_window(lambda: self.visual.copy_failed(parent, reason(error)))
                    require(self.visual is not None, "update_progress_unavailable")
            if parent is None:
                self.report["external_copy"] = "skipped_after_error"
        else:
            self.report["external_copy"] = "skipped"
        source = point / "data"
        destination = installation.data(self.target["slot"])
        self.show("processing", phase="migrate")
        copy_data(source, destination, self.cancelled)
        migrate_target(installation, self.active["schema"], self.target,
                       lambda **progress: self.show("processing", **progress), self.cancelled)
        compare_data(source, destination)
        inspect_media(destination)
        self.show("processing", phase="validate")
        probe(installation, self.target, self.cancelled)
        probe_launcher(installation, self.target, self.cancelled)
        validate_schema(destination, self.target["schema"], fixture=self.fixture)
        compare_data(source, destination)
        if plan["running"]:
            configured_listener(destination)
        self.cancelled()

    def run(self, direct=None):
        installation = self.installation
        from contextlib import nullcontext

        try:
            with file_lock(installation.gate), (file_lock(installation.lease) if direct is not None else nullcontext()):
                self.show("checking")
                try:
                    if direct is not None and installation.intent.exists():
                        from kiosk.updates.bootstrap import recover

                        recover(installation, installation.active())
                        installation.intent.unlink()
                    require(not installation.intent.exists(), "recovery_required")
                    plan = self.read_plan(direct)
                    self.before_stop(plan, repair=direct is not None)
                    if direct is None:
                        self.wait_for_launcher()
                    else:
                        self.left = True
                    with (file_lock(installation.lease, timeout=25) if direct is None else nullcontext()):
                        self.prepare_data(plan)
                        self.commit_started = True
                        self.show("processing", phase="activate")
                        installation.commit(self.target)
                    self.show("installed", phase="complete", active=self.target["version"], finished_at=timestamp())
                except Exception as error:
                    selected = installation.active() if installation.active_path.exists() else self.active
                    activated = self.target is not None and selected is not None and selected["slot"] == self.target["slot"]
                    if not self.left and self.target is not None and installation.intent.exists():
                        journal = load(installation.intent)
                        if journal["id"] == self.request:
                            installation.intent.unlink()
                    status = "installed" if activated else ("cancelled" if isinstance(error, Cancelled) else "failed")
                    self.show(status, reason=reason(error), active=selected["version"] if selected else "",
                              finished_at=timestamp())
        except Busy:
            publish(installation, self.request, {**self.report, "state": "failed", "reason": "another_update_running"},
                    retained=False)
        finally:
            if self.visual is not None:
                try:
                    self.visual.close()
                except tk.TclError:
                    pass
        if self.left:
            open_previous_mode(installation)
        return 0 if self.report.get("state") == "installed" else 1


def repair_installation(installation, package):
    import getpass

    require(sys.stdin.isatty(), "interactive_terminal_required")
    require(installation.active_path.is_file(), "managed_installation_required")
    plan = {"username": input(f"{PRODUCT_NAME} administrator username: ").strip(),
            "password": getpass.getpass(f"{PRODUCT_NAME} administrator password: "),
            "package": str(package), "running": False}
    update = Update(installation, uuid.uuid4().hex, None)
    result = update.run(plan)
    print(f"{update.report['state']}: {update.report.get('reason') or update.report.get('active', '')}")
    return result


def transfer_autostart(source, target):
    import winreg
    from kiosk.launcher.windows import RUN_KEY, installation_id, startup_command, startup_name

    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, access=winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE)
    except FileNotFoundError:
        return
    with key:
        name = startup_name(installation_id(source))
        try:
            command, kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return
        if kind == winreg.REG_SZ and command == startup_command(source):
            destination = startup_command(target)
            require(len(destination) <= 260, "startup_path_too_long")
            write(target / "store/startup.json", {"identity": installation_id(source)})
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, destination)


def import_legacy(installation, source):
    from kiosk.updates.platform import deny_running_executables

    require(not source.is_relative_to(installation.root) and not installation.root.is_relative_to(source),
            "source_and_target_overlap")
    executables = (source / ENTRY, source / CLI)
    require(not running_programs(executables), "legacy_installation_running")
    verify_legacy(source)
    identifier = uuid.uuid4().hex
    active = installation.active()
    release = {**active, "slot": identifier}
    slot = installation.slot(identifier)
    slot.mkdir()
    ensure_space(installation.state, roomy_copy_bytes(source, installation.program(active["slot"])))
    with deny_running_executables(executables):
        require(not running_programs(executables), "legacy_installation_running")
        close_profiles(source)
        copy_data(source, slot / "data")
        compare_data(source, slot / "data")
        snapshot_program(installation.program(active["slot"]), slot / "program", lambda: None)
        migrate_target(installation, 0, release, lambda **_progress: None, lambda: None)
        validate_schema(slot / "data", release["schema"], fixture=program_fixture(slot / "program", release["schema"]))
        compare_data(source, slot / "data")
        inspect_media(slot / "data")
        probe(installation, release, lambda: None)
        installation.commit(release)
        transfer_autostart(source, installation.root)
    return release


def dispatch_update(arguments):
    from kiosk.updates.bootstrap import message

    require(os.environ.get(ROOT_ENV) is not None, "managed_installation_required")
    installation = Installation(os.environ[ROOT_ENV])
    command, *args = arguments
    try:
        if command == "--update-worker" and len(args) == 1:
            with access_control() as control:
                return Update(installation, args[0], control).run()
        if command == "--update-migrate" and len(args) == 2:
            slot = os.environ[SLOT_ENV]
            release = load(installation.program(slot) / "_internal/update-release.json")
            require(release["schema"] == int(args[1]), "candidate_schema_mismatch")
            progress = installation.slot(slot) / "migration.json"
            try:
                fixture = program_fixture(installation.program(slot), release["schema"])
                migrate(installation.data(slot), int(args[0]), int(args[1]), progress, fixture=fixture)
            except Exception as error:
                status = load(progress) if progress.exists() else {}
                write(progress, {**status, "migration_error": reason(error)})
                return 1
            return 0
        require(command in ("--import-legacy", "--restore-copy") and len(args) == 1, "invalid_update_arguments")
        with file_lock(installation.gate), file_lock(installation.lease):
            active = installation.active()
            require(not database_path(installation.data(active["slot"])).exists(), "target_installation_not_empty")
            source = Path(args[0]).resolve(strict=True)
            if command == "--restore-copy":
                updated = restore_copy(installation, source)
                probe(installation, updated, lambda: None)
                installation.commit(updated)
            else:
                updated = import_legacy(installation, source)
            write(installation.history, {"state": "installed", "phase": command.removeprefix("--"), "active": updated["version"],
                                         "target_build": updated["build"], "finished_at": timestamp()})
        print(updated["version"])
        return 0
    except Exception as error:
        if command != "--update-migrate":
            message(f"Операция обновления прервана. Код: {reason(error)}.")
        return 1
