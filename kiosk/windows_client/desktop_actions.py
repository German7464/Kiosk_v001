import math
import sys
import time

from kiosk.device_transport import TransportError
from kiosk.device_transport.discovery import discover
from kiosk.launcher.windows import local_ipv4_addresses, set_startup, startup_enabled
from kiosk.updates.storage import require

from .desktop_forms import Forms
from .desktop_login import active_owner, sign_in
from .desktop_settings import proposed_port, save_settings
from .desktop_skin import presentation
from .exit_prompt import exit_prompt, manage
from .labels import LANGUAGES, label
from .management import remote_access
from .pairing import enter_invitation, issue_invitation, show_qr
from .rotation import rotate_key
from .runtime import software_reason
from .server_choice import choose_server
from .software_panel import download_percentage, show_software


class Actions(Forms):
    new_screen = None

    def t(self, key):
        return label(self.language, key)

    @property
    def autostart_available(self):
        return bool(getattr(sys, "frozen", False) and self.role != "portable"
                    and self.desktop.folder.parent == self.desktop.program)

    def toggle(self, enabled):
        require(self.autostart_available and type(enabled) is bool, "invalid_mode")
        set_startup(self.identity, enabled, executable=self.starter)
        self.startup = startup_enabled(self.identity, executable=self.starter)

    def configure(self, data):
        app = self.desktop
        require(not self.configured and not (app.client and (app.client.profile or app.client.pending)), "already_approved")
        role, language = data["role"], data["language"]
        require(role in ("server", "display", "combined", "portable")
                and (role != "portable" or not (app.program / "windows-install.json").exists())
                and (app.folder.parent == app.program or role == "portable"), "invalid_mode")
        host, port = data["host"].strip(), int(data["port"])
        require(language in LANGUAGES, "invalid_mode")
        settings = dict(role=role, language=language, host=host, port=port, browser="qt")
        local = role in ("server", "combined")
        if local:
            require(host == "127.0.0.1" or host in local_ipv4_addresses(), "invalid_address")
            if not (app.site and app.site.address):
                self.suggested_port = proposed_port(host, port)
                require(port == self.suggested_port, "port_busy")
            settings.update(username=data.get("username", "admin").strip(), name=data["name"].strip(),
                            password=data["password"])
            if role == "combined":
                settings.update(mode=data["mode"], volume=int(data["volume"]))
        self.role, self.language = role, language
        startup = data.get("startup") is True

        def create():
            app.configure(**settings)
            if local:
                sign_in(app, settings["username"], settings["password"])
            if local and host != "127.0.0.1":
                app.site.announce()

        def created(_):
            self.configured = True
            if local:
                self.last_login = settings["username"]
            if startup and self.autostart_available:
                try:
                    self.toggle(True)
                except (OSError, ValueError):
                    self.journal.record("settings_write_failed", "storage")
            self.resume()

        self.task(create, created)

    def discover(self):
        def found(results):
            self.servers = [dict(name=item.name, host=item.host, port=item.port) for item in results]
            self.message.set("")

        self.task(discover, found)

    def register(self):
        app = self.desktop
        require(app.client and not app.client.profile and not app.client.pending and not app.site, "invalid_mode")
        if app.display:
            app.display.stop()
            app.display = None
        app.client = app.device(new=True)
        self.configured = False
        self.dashboard()

    def pairing_task(self, operation):
        client = self.desktop.client

        def verify():
            try:
                operation()
            except TransportError as error:
                if error.status != 403 or client.pending or client.profile:
                    raise
                if error.code == "request_closed":
                    return error.code
                if error.code == "revoked_device" and client.revoked:
                    return "revoked"
                raise

        def finish(notice):
            require(client is self.desktop.client, "request_closed")
            if client.profile:
                return self.resume()
            self.register()
            if notice:
                self.message.set(self.t(notice))

        self.task(verify, finish)

    def control(self, data):
        action = data["action"]
        app, site = self.desktop, self.desktop.site
        if action == "lesson":
            return self.lessons.record(data)
        require(not self.working and not self.closing, "busy")
        if action == "activity":
            active_owner(app, touch=True)
            return
        if self.form_id:
            require(action == "form" and self.file_action is None, "busy")
            return self.form_action(data)
        if action == "language":
            require(data["language"] in LANGUAGES, "invalid_mode")
            if app.options:
                settings = dict(app.options, language=data["language"])
                save_settings(app.settings, settings)
                app.options = settings
            self.language = self.views.language = data["language"]
            self.message.set("")
            return
        if action == "logout":
            require(not app.window("editor"), "close_editor")
            app.close_management()
            self.message.set(self.t("signed_out"))
            return
        if action == "exit":
            return self.exit()
        if not self.configured:
            if action == "discover":
                return self.discover()
            require(action == "configure", "invalid_mode")
            return self.configure(data)

        client = app.client
        if client and client.pending:
            ticket = client.pending
            if action == "renew":
                return self.task(client.renew_request, lambda _: self.resume() if client.profile else self.dashboard())
            if action == "confirm":
                return self.pairing_task(lambda: client.confirm(ticket.verification))
            if action == "cancel":
                return self.pairing_task(client.cancel)
            if action == "enter_invitation":
                return enter_invitation(self)
            if action == "show_qr":
                return show_qr(self)
        if action == "open":
            require(app.display and app.display.player and not app.display.stopped.is_set(), "display_not_ready")
            require(not app.window("editor"), "close_editor")
            self.playback_paused = False
            return self.start_playback()
        if action == "cancel_start":
            require(self.auto_pending, "display_not_ready")
            self.cancel_start()
            self.message.set("")
            return
        if action == "delay":
            delay = data["seconds"]
            require(not app.exit_locked() and type(delay) is int and 3 <= delay <= 300, "invalid_mode")
            settings = dict(app.options, playback_delay=delay)
            save_settings(app.settings, settings)
            app.options = settings
            if self.countdown is not None:
                self.countdown = time.monotonic() + delay
            self.message.set(self.t("ready"))
            return
        if action == "later":
            self.new_screen = None
            self.message.set("")
            return
        if action in ("manage", "course", "screens", "workspace", "assign"):
            require(not self.trial, "checking_trial")
            if site:
                app.destination = ("/admin/screens" if action == "screens" else "/admin/training" if action == "course" else
                                   "/admin/posts/create" if self.empty else "/admin/posts")
                if action == "workspace":
                    app.destination = "/admin"
                elif action == "assign":
                    require(self.new_screen and not app.window("editor"), "close_editor")
                    app.destination = "/admin/screens?assign=" + self.new_screen
                return manage(self, lambda: self.task(lambda: app.open(manager=True)))
            require(client and client.profile, "management_denied")
            app.destination = {"course": "/admin/training", "screens": "/admin/screens", "workspace": "/admin"}.get(action, "/admin/posts")
            return manage(self, lambda: remote_access(self))
        if action == "repair":
            return self.repair()
        if action == "register":
            return self.register()
        if app.exit_locked() and not site:
            return exit_prompt(self)
        if action == "startup":
            require(not app.exit_locked(), "exit_required")
            return self.toggle(data["enabled"])
        if site and site.address:
            if action == "pending":
                return self.offer_network() if site.address[0] == "127.0.0.1" else self.requests()
            if action == "invitation":
                return issue_invitation(self)
            if action == "rotate":
                return rotate_key(self)
            if action == "updates":
                return self.pages_update()
            if action == "discovery":
                require(not app.exit_locked() and type(data["enabled"]) is bool, "exit_required")
                return self.task(site.announce if data["enabled"] else site.disable_discovery)
        if not site and client and client.profile:
            if action == "connection":
                return choose_server(self)
            if action == "software" and app.display and app.display.software:
                return show_software(self)
        raise ValueError("invalid_mode")

    def update_status(self, software, editor_open):
        if software and software.paused.is_set():
            return self.t("software_stopped")
        phase = software and software_reason(software.phase)
        if phase == "downloading":
            return f"{self.t('loading')} {download_percentage(software)}".rstrip()
        if phase == "software_approval":
            return self.t("software_wait_editor" if editor_open else "software_ready")
        return self.t(phase) if phase else ""

    def snapshot(self):
        app, site, display = self.desktop, self.desktop.site, self.desktop.display
        client = app.client
        ticket = client.pending if client else None
        pending = None
        if ticket:
            pending = dict(code=ticket.code, name=ticket.name, verification=ticket.verification,
                           remaining=0 if ticket == self.closed_ticket else max(0, ticket.expires_at - int(time.time())))
        profile = client and client.profile or {}
        server = bool(site and site.address and not site.server.interrupted)
        playback = self.views["playback"]
        generation = display.player.displayed()[0] if display and display.player else None
        current = bool(generation and display.snapshot and generation == display.snapshot.generation)
        playing = bool(playback.live() and playback.loaded and current)
        notice = self.message.value
        if self.trial and not self.form_id and notice in ("", self.t("ready")):
            notice = self.t("checking_trial")
        elif not self.trial and notice == self.t("checking_trial"):
            notice = ""
        if notice == self.t("offline") and playing:
            notice = self.t("offline_cached")
        editor_open = self.views["editor"].live()
        web, selected = presentation(app, self.language)
        return dict(web=web, presentation=selected, role=self.role, language=self.language, configured=self.configured,
                    busy=self.working or self.closing, trial=self.trial,
                    notice=notice, host=app.options.get("host", ""), port=app.options.get("port", self.suggested_port),
                    addresses=list(self.networks), networkLabels=self.networks,
                    name=app.options.get("name") or profile.get("name", ""),
                    startup=self.startup, autostartAvailable=self.autostart_available, servers=self.servers,
                    pending=pending, registered=bool(profile), server=server,
                    delay=app.options.get("playback_delay", 10),
                    countdown=max(0, math.ceil(self.countdown - time.monotonic())) if self.countdown else None,
                    unassigned=bool(display and display.snapshot and not display.snapshot.has_posts and self.online),
                    playback=playing, playbackPaused=self.playback_paused, waitingForPost=self.waiting_for_post,
                    newScreen=bool(self.new_screen), editorOpen=editor_open, signedIn=bool(app.login and app.login.authenticated),
                    synced=bool(display and display.snapshot and display.snapshot.applied and self.online),
                    mode=profile.get("mode", "tv"), volume=profile.get("volume", 75), locked=app.exit_locked(),
                    discovery=bool(site and site.broadcast), progress=self.progress,
                    diagnostics=self.diagnostics(), training=self.lessons.progress,
                    maximized=bool(self.views["launcher"].status.get("maximized")),
                    form=self.form(), version=self.version,
                    updates=self.update_status(display and display.software, editor_open),
                    portableOnly=app.folder.parent != app.program,
                    installed=(app.program / "windows-install.json").is_file(), empty=self.empty)
