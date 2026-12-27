import locale
import subprocess
import sys
import threading
import time

from kiosk.config import Config
from kiosk.core.diagnostics import DiagnosticJournal
from kiosk.database import get_database
from kiosk.launcher.windows import local_networks, startup_enabled
from kiosk.updates.storage import load

from .desktop import Desktop
from .desktop_actions import Actions
from .desktop_forms import Message
from .desktop_host import LauncherHost
from .desktop_lessons import Lessons
from .desktop_loop import Scheduler
from .desktop_repair import Health, resources
from .desktop_settings import proposed_port, save_settings
from .exit_prompt import exit_prompt
from .installed_version import sync_installed_version
from .labels import LANGUAGES
from .runtime_launch import TRIAL, TrialWatch
from .site import private_folder
from .site_trial import ServerTrial
from .software_panel import automatic_install
from .supervision import ServiceWatch
from .view_process import Views, child_command


class DesktopCore(Actions, Health):
    def __init__(self, resources_path, folder, identity):
        self.identity = identity
        self.root = Scheduler(self.dispatch, self.failed)
        self.notify = self.root.notify
        self.desktop = app = Desktop(resources_path, folder, self.notify)
        self.views = app.views = Views(app)
        self.journal = DiagnosticJournal(app.folder / "logs", "launcher")
        self.lessons = Lessons(app.folder / "onboarding.json", self.journal)
        self.configured = bool(app.options)
        self.version = load(app.resources / "lab.json")["version"]
        preset = app.program / "first-run.json"
        defaults = app.options or (load(preset) if preset.exists() else {})
        system = (locale.getlocale()[0] or "").lower()[:2]
        self.language = defaults.get("language", system if system in LANGUAGES else "ru")
        self.views.language = self.language
        self.role = defaults.get("role", "")
        self.suggested_port = app.options.get("port") or proposed_port("127.0.0.1")
        self.starter = app.program / "ScreenAxis.exe"
        self.startup = startup_enabled(identity, executable=self.starter)
        try:
            self.networks = local_networks()
        except OSError:
            self.networks = {}
        self.discovery_due = 0
        self.last_sync = 0
        self.last_sync_start = 0
        self.sync_restarts = 0
        self.sync_retry_at = 0
        self.servers = []
        self.empty = self.working = self.closing = self.online = False
        self.outcome = self.network_due = self.network_failures = self.receipt_due = 0
        self.progress = self.launcher_host = self.free = self.emergency = None
        self.missing = []
        self.message = Message()
        self.dashboard()
        self.watch = ServiceWatch(self)
        self.deferred = set()
        self.hidden = False
        self.hidden_after_ready = False
        self.approval_check = False
        self.closed_ticket = None
        self.approval_due = 0
        self.access_request = None
        self.countdown = None
        self.auto_pending = False
        self.playback_started = False
        self.hide_on_ready = False
        self.playback_paused = False
        self.waiting_for_post = False
        self.trial = TRIAL in sys.argv[1:]
        self.in_background = False
        self.device_count = None

    def start(self):
        self.journal.record("launcher_started")
        self.watch.poll()
        self.root.after(500, self.tick)
        if self.configured:
            self.resume()
        if self.trial:
            watch = ServerTrial if self.role in ("server", "combined") else TrialWatch
            if watch is ServerTrial:
                self.show()
            watch(self, sys.argv[sys.argv.index(TRIAL) + 1]).poll()
        if not self.trial and not (self.role == "server" and self.configured and self.startup and "--autostart" in sys.argv):
            self.show()

    def resume(self, _result=None):
        def start():
            app = self.desktop
            if not app.display:
                app.resume_display()
            app.resume_server()
            if app.site:
                with app.site.app.app_context():
                    self.empty = not get_database().execute("SELECT 1 FROM events LIMIT 1").fetchone()
                if getattr(sys, "frozen", False):
                    from .site_update import ServerRuntime

                    runtime = ServerRuntime(app.program)
                    if not self.trial:
                        sync_installed_version(app, runtime)
                    runtime.continue_delivery(app.site.server.software)
                    return runtime.state()
            elif not self.trial and app.display and app.display.software:
                sync_installed_version(app, app.display.software.runtime)

        def done(state):
            self.dashboard()
            self.views.language = self.language
            self.waiting_for_post = (self.role == "combined" and not self.trial and not self.playback_paused
                                     and not self.views["playback"].live() and not self.desktop.exit_locked()
                                     and "--autostart" not in sys.argv)
            if self.waiting_for_post and self.desktop.site:
                self.desktop.site.app.extensions["first_playback_device"] = self.first_playback_device
            if state and state["error"]:
                self.message.set(self.t(state["error"]))
            if self.desktop.options and not self.desktop.settings.with_name("screen.valid.sha256").exists():
                save_settings(self.desktop.settings, self.desktop.options)

        self.task(start, done)

    def task(self, action, then=None, *, quiet=False):
        if self.working:
            return
        self.working = True
        self.in_background = quiet

        def worker():
            try:
                result = action()
            except Exception as error:
                self.notify("failed", error)
            else:
                self.notify("done", (then, result))

        threading.Thread(target=worker, daemon=True).start()

    def failed(self, error, *, announce=True):
        self.journal.record("ui_callback_failed", "unexpected")
        message = self.t(str(error))
        if announce:
            self.message.set(message)
        return message

    def handle_request(self, command, values, future, token):
        if not future.set_running_or_notify_cancel():
            return
        if self.closing or self.hidden or not token or not self.launcher_host or self.launcher_host.csrf != token:
            future.set_result({"ok": False, "error": self.t("permission_expired")})
            return
        try:
            if command == "state":
                return future.set_result(self.snapshot())
            if command == "page":
                return future.set_result((self.language, self.lessons.appearance))
            if command == "appearance":
                self.lessons.persist(appearance=values)
            elif command == "action":
                self.control(values)
            else:
                raise ValueError("invalid_mode")
            future.set_result({"ok": True})
        except Exception as error:
            training = command == "appearance" or (
                command == "action" and isinstance(values, dict) and values.get("action") == "lesson"
            )
            future.set_result({"ok": False, "error": self.failed(error, announce=not training)})

    def dispatch(self, kind, value):
        app = self.desktop
        if kind == "approval":
            self.approval_check = False
            client, ticket, form, result = value
            if self.closing or self.working or form != self.form_id:
                return
            if form:
                if self.access_request and self.access_request[0] is client and client.management_request == ticket:
                    if result is True or result == "request_closed":
                        self.access_request[1]()
                    elif result:
                        self.message.set(self.t(result))
            elif client is app.client and client.pending == ticket:
                if result is True:
                    self.pairing_task(lambda: client.confirm(ticket.verification))
                elif result == "request_closed":
                    self.closed_ticket = ticket
                elif result:
                    self.message.set(self.t(result))
            return
        if kind == "maintenance":
            return self.exit()
        if kind == "request":
            return self.handle_request(*value)
        if kind == "view":
            return self.view_event(*value)
        if kind in ("done", "failed"):
            quiet = self.in_background
            self.working = self.in_background = False
            if self.closing:
                if kind == "failed":
                    self.journal.record("ui_callback_failed", "unexpected")
                    if self.outcome or self.trial:
                        self.outcome = 1
                self.root.running = False
                return
            if self.hidden and not self.configured and not app.options:
                self.exit()
                return
            if kind == "failed":
                self.failed(value)
            else:
                then, result = value
                if not quiet:
                    self.message.set(self.t("ready"))
                if then:
                    then(result)
            return
        if self.closing:
            return
        if kind in ("ready", "revoked", "reopen", "exit_prompt") and self.working:
            self.deferred.add(kind)
        elif kind == "revoked":
            self.cancel_start()
            self.waiting_for_post = False
            self.online = False
            app.close_playback()
            self.views["editor"].stop()
            app.close_management()
            self.dashboard()
            self.message.set(self.t("revoked"))
            self.show()
        elif kind == "exit_prompt":
            if value is None or app.display and app.display.player is value:
                if app.exit_locked():
                    exit_prompt(self)
                else:
                    self.playback_paused = True
                    app.close_playback()
                    self.show()
        elif kind == "reopen":
            self.countdown = None
            self.auto_pending = False
            app.close_playback()
        elif kind == "ready":
            if self.waiting_for_post:
                return
            if app.display and app.display.player and not app.display.stopped.is_set() and not app.unlocked and not self.playback_paused:
                if self.trial or self.playback_started:
                    self.start_playback()
                else:
                    self.auto_pending = True
                    self.advance_start(time.monotonic())
        elif kind == "error":
            self.online = False
            if not self.working:
                self.message.set(self.t(value))
        elif kind == "current":
            self.progress = None
            self.online = True
            self.last_sync = time.monotonic()
            if self.message.value in (self.t("offline"), self.t("offline_cached"), self.t("recovering")):
                self.message.set(self.t("ready"))
        elif kind == "transfer":
            received, total = value
            self.progress = int(received * 100 / total) if total else None
        elif kind == "restart":
            name, ticket = value
            if self.views[name].take_restart(ticket, busy=self.working and name != "launcher"):
                self.restart(name)
        elif kind == "exhausted":
            self.journal.record("browser_start_failed", "browser_exited")
            self.rescue()
        elif kind == "show":
            self.show()
        elif kind == "tray_exit":
            self.confirm_exit()

    def cancel_start(self):
        self.countdown = None
        self.auto_pending = self.hide_on_ready = False
        self.playback_paused = True

    def advance_start(self, now):
        if not self.auto_pending or self.working or self.closing:
            return
        if self.views["editor"].live() or self.form_id or not self.launcher_ready:
            self.countdown = None
            return
        if self.countdown is None:
            self.countdown = now + self.desktop.options.get("playback_delay", 10)
        elif now >= self.countdown:
            self.start_playback()

    def start_playback(self):
        app = self.desktop
        self.auto_pending = False
        self.countdown = None
        if not app.display or not app.display.player or app.display.stopped.is_set() or self.playback_paused:
            return
        if not self.runtime_available(launcher=False):
            return
        self.waiting_for_post = self.playback_paused = False
        self.hide_on_ready = not self.trial and not self.form_id
        self.playback_started = True

        def opened(_result):
            if "reopen" not in self.deferred:
                self.deferred.discard("ready")
            if self.views["playback"].loaded:
                self.playback_ready()

        self.task(app.open, opened, quiet=True)

    def hide_launcher(self):
        view = self.views["launcher"]
        self.hidden_after_ready = view.loaded
        self.hidden = True
        if self.launcher_host:
            self.launcher_host.invalidate()
        self.dashboard()
        view.stop()

    def playback_ready(self):
        if self.hide_on_ready and not self.form_id and not self.hidden:
            self.hide_launcher()
        self.hide_on_ready = False

    @property
    def launcher_ready(self):
        return self.views["launcher"].loaded or self.hidden and self.hidden_after_ready

    def view_event(self, view, process, data):
        event = view.accept(process, data)
        if event == "ready" and view.kind == "launcher":
            self.journal.record("launcher_ready")
            self.discovery_due = 0
        elif event in ("ready", "recovered") and view.kind == "playback":
            self.playback_ready()
        elif event == "close" and view.kind == "launcher":
            if self.configured or self.working:
                self.hide_launcher()
            else:
                self.exit()
        elif view.kind == "editor" and event in ("close", "ended", "failed"):
            self.desktop.close_management(remember=event == "close" and not self.desktop.window("playback"))
            if self.desktop.site:
                with self.desktop.site.app.app_context():
                    self.empty = not get_database().execute("SELECT 1 FROM events LIMIT 1").fetchone()
                if getattr(self.desktop, "destination", "").startswith("/admin/screens?assign="):
                    self.new_screen = None
            if event != "close":
                self.journal.record("browser_start_failed", "browser_exited")
        elif event == "exit_prompt" and view.kind == "playback":
            self.notify("exit_prompt")
        elif event == "chosen" and view.kind == "launcher" and self.file_action:
            action, self.file_action = self.file_action, None
            if data.get("kind") == "update" and data.get("path"):
                action(data["path"])
        elif event == "failed":
            self.file_action = None
            self.journal.record("browser_start_failed", "browser_exited")

    def runtime_available(self, *, launcher=True):
        if getattr(sys, "frozen", False) and resources(Config.RESOURCE_DIR, launcher=launcher):
            self.rescue()
            return False
        return True

    def show(self):
        if self.closing or not self.runtime_available():
            return
        self.hidden = False
        if self.launcher_host and self.launcher_host.closed.is_set():
            self.views["launcher"].stop()
        if self.views["launcher"].send("show"):
            return
        try:
            if not self.launcher_host or self.launcher_host.closed.is_set():
                self.launcher_host = LauncherHost(self)
            profile = private_folder(self.desktop.folder / "engine-launcher")
            self.views.open("launcher", self.launcher_host.entry_url(), profile)
        except Exception as error:
            self.failed(error)
            self.rescue()

    def restart(self, kind):
        if kind == "launcher":
            if not self.hidden:
                self.show()
            return
        if kind == "playback":
            self.message.set(self.t("recovering"))
            self.notify("ready")
        elif kind == "editor":
            self.views["editor"].wanted = False
            self.desktop.close_management()
            self.show()
            self.message.set(self.t("editor_interrupted"))

    def first_playback_device(self, binding):
        display, host = self.desktop.display, self.desktop.management
        if (not self.waiting_for_post or self.playback_paused or self.desktop.unlocked or self.closing
                or not display or display.stopped.is_set() or not host or not host.serves(binding)
                or not self.views["editor"].live() or self.views["playback"].live()):
            return None
        return display.profile["device_id"]

    def first_playback(self):
        if (not self.waiting_for_post or self.working or self.form_id or self.views["editor"].live()
                or self.playback_paused or self.desktop.unlocked or {"revoked", "reopen", "exit_prompt"} & self.deferred):
            return
        display = self.desktop.display
        snapshot = display and display.snapshot
        if not snapshot or display.stopped.is_set():
            return
        available = snapshot.has_posts
        if available or self.desktop.exit_locked():
            self.waiting_for_post = False
            if available:
                self.empty = False
            self.deferred.discard("ready")
            self.dispatch("ready", snapshot.generation)

    def watch_approval(self, now):
        if self.approval_check or now < self.approval_due or not self.configured:
            return
        form = self.form_id
        if form and not self.access_request:
            return
        client = self.access_request[0] if form else self.desktop.client
        ticket = client and (client.management_request if form else client.pending)
        if not ticket or not form and ticket == self.closed_ticket:
            return
        self.approval_due = now + 3
        self.approval_check = True

        def check():
            try:
                result = client.approval_ready()
            except Exception as error:
                result = str(error)
            self.notify("approval", (client, ticket, form, result))

        threading.Thread(target=check, daemon=True).start()

    def tick(self):
        if self.closing:
            return
        self.root.after(1000, self.tick)
        now = time.monotonic()
        if self.launcher_host and self.launcher_host.closed.is_set() and not self.hidden:
            self.views["launcher"].failed(now)
        if not self.working and self.desktop.management and self.desktop.management.interrupted:
            self.views["editor"].failed(now)
            self.desktop.close_management()
        for view in self.views.items.values():
            view.poll(now)
        if self.emergency and self.emergency.poll() is not None:
            code = self.emergency.returncode
            self.emergency = None
            self.rescue_action(code)
        if self.working:
            return
        if self.views["launcher"].loaded and now >= self.discovery_due:
            self.discovery_due = now + 15
            try:
                self.networks = local_networks()
            except OSError:
                self.networks = {}
            self.refresh_devices()
        self.watch_approval(now)
        self.watch_sync(now)
        if self.working:
            return
        self.first_playback()
        self.advance_start(now)
        if self.working:
            return
        for kind in ("revoked", "reopen", "ready", "exit_prompt"):
            if kind in self.deferred:
                self.deferred.remove(kind)
                self.notify(kind)
                return
        display = self.desktop.display
        view = self.views["playback"]
        if display and display.player and view.loaded and not display.stopped.is_set():
            if display.player.displayed()[0] is not None:
                self.receipt_due = now + 90
            elif now > max(self.receipt_due, view.started + 95):
                self.receipt_due = now + 100
                view.failed(now)
        if getattr(sys, "frozen", False) and not self.trial:
            automatic_install(self)
        if not self.working:
            self.watch_network()

    def confirm_exit(self):
        if self.working or self.closing:
            return
        if not self.desktop.site:
            return self.exit()
        from .desktop_text import labels

        self.show()
        self.reset()
        text = labels(self.language)
        self.text(text["exitServer"])
        self.actions(("exit", self.exit), ("cancel", self.dashboard))

    def exit(self):
        if self.working or self.closing:
            return
        if self.desktop.exit_locked():
            return exit_prompt(self, shutdown=True)
        if self.desktop.window("editor"):
            self.show()
            self.message.set(self.t("close_editor"))
            return
        self.closing = True
        self.task(self.desktop.stop)

    def rescue(self):
        if self.trial or self.emergency and self.emergency.poll() is None:
            return
        self.missing = resources(Config.RESOURCE_DIR) if getattr(sys, "frozen", False) else []
        self.emergency = subprocess.Popen([*child_command("--axis-recovery"), self.language,
                                           "server" if self.desktop.site else "client",
                                           "locked" if self.desktop.exit_locked() else "free",
                                           *self.missing], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL)

    def rescue_action(self, code):
        if code in (11, 12, 13):
            for view in self.views.items.values():
                view.failures = 0
                if code == 12:
                    view.software = True
            if code == 13:
                self.repair()
            self.show()
            if not self.views["playback"].live():
                self.notify("ready")
        if code == 14 and not self.desktop.exit_locked():
            self.exit()

    def shutdown(self):
        self.views.stop()
        if self.emergency and self.emergency.poll() is None:
            self.emergency.terminate()
        if self.launcher_host:
            self.launcher_host.stop()
        if not self.closing:
            self.desktop.stop()
        self.journal.close()
