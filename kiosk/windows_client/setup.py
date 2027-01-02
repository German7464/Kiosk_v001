import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk

from kiosk.device_transport.discovery import discover
from kiosk.launcher.settings import BROWSERS, available_browsers
from kiosk.launcher.windows import local_ipv4_addresses, set_startup, startup_enabled
from kiosk.updates.storage import load, write

from .desktop import Desktop, ROLES
from .exit_prompt import exit_prompt, manage
from .labels import LANGUAGES, label


def groups(value):
    return " ".join(value[index:index + 4] for index in range(0, len(value), 4))


class SetupWindow:
    def __init__(self, root, resources, folder, identity):
        self.root = root
        self.identity = identity
        self.inbox = queue.SimpleQueue()
        self.desktop = Desktop(resources, folder, self.notify)
        preset = self.desktop.program / "first-run.json"
        defaults = self.desktop.options or (load(preset) if preset.exists() else {})
        self.language = defaults.get("language", "ru")
        self.role = defaults.get("role", "combined")
        self.working = False
        self.closing = False
        self.outcome = 0
        self.starter = self.desktop.program / "ScreenAxis.exe"
        self.startup = tk.BooleanVar(value=startup_enabled(identity, executable=self.starter))
        self.buttons = []
        self.message = tk.StringVar()
        root.title("SCREEN AXIS")
        root.resizable(True, True)
        root.minsize(620, 530)
        root.configure(background="#f5f7fb")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background="#f5f7fb", foreground="#17273c")
        style.configure("TEntry", padding=6, fieldbackground="white")
        style.configure("TCombobox", padding=6, fieldbackground="white")
        style.configure("TButton", padding=(12, 8), background="#e5ebf5", borderwidth=0)
        style.map("TButton", background=[("pressed", "#bfd0e9"), ("active", "#d5e0f3")])
        style.configure("Action.TButton", background="#1451a1", foreground="white")
        style.map("Action.TButton", foreground=[("disabled", "#495363")],
                  background=[("disabled", "#dae0ea"), ("pressed", "#0b3875"), ("active", "#2061bc")])
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 16))
        style.configure("Code.TLabel", font=("Consolas", 19), foreground="#12488e")
        style.configure("Hint.TLabel", foreground="#40536c")
        top = ttk.Frame(root, padding=(24, 16, 24, 12))
        top.pack(fill="x")
        ttk.Label(top, text="SCREEN AXIS", style="Title.TLabel").pack(side="left")
        self.locale = ttk.Combobox(top, state="readonly", values=list(LANGUAGES.values()), width=12)
        self.locale.set(LANGUAGES[self.language])
        self.locale.pack(side="right")
        self.locale.bind("<<ComboboxSelected>>", self.localize)
        self.footer = ttk.Frame(root, padding=(24, 6, 24, 16))
        self.footer.pack(side="bottom", fill="x")
        self.progress = ttk.Progressbar(self.footer)
        self.progress.pack(fill="x", pady=(0, 8))
        ttk.Label(self.footer, textvariable=self.message, wraplength=545, style="Hint.TLabel").pack(anchor="w")
        self.body = ttk.Frame(root, padding=(24, 2, 24, 10))
        self.body.pack(fill="both", expand=True)
        self.body.columnconfigure(1, weight=1)
        self.root.protocol("WM_DELETE_WINDOW", self.exit)
        self.root.after(70, self.pump)
        if getattr(sys, "frozen", False):
            self.root.after(2000, self.apply_software)
        if self.desktop.options:
            self.resume()
        else:
            self.setup()

    def t(self, key):
        return label(self.language, key)

    def notify(self, kind, value):
        self.inbox.put((kind, value))

    def localize(self, _event):
        self.language = list(LANGUAGES)[self.locale.current()]
        if self.desktop.options:
            self.desktop.options["language"] = self.language
            from .desktop_settings import save_settings

            save_settings(self.desktop.settings, self.desktop.options)
            self.dashboard()
        else:
            self.setup()

    def reset(self):
        for widget in self.body.winfo_children():
            widget.destroy()
        self.buttons.clear()
        self.message.set("")
        self.row = 0

    def text(self, value, style="Hint.TLabel"):
        widget = ttk.Label(self.body, text=value, wraplength=555, style=style)
        widget.grid(row=self.row, column=0, columnspan=2, sticky="w", pady=5)
        self.row += 1
        return widget

    def field(self, key, value="", choices=None, *, editable=False):
        ttk.Label(self.body, text=self.t(key)).grid(row=self.row, column=0, sticky="w", padx=(0, 18))
        if choices is not None:
            widget = ttk.Combobox(self.body, values=choices, state="normal" if editable else "readonly")
            widget.set(value)
        else:
            widget = ttk.Entry(self.body, show="•" if key == "password" else "")
            widget.insert(0, str(value))
        widget.grid(row=self.row, column=1, sticky="ew", pady=3)
        self.row += 1
        if key == "password":
            visible, _ = self.checkbox("show_password")
            visible.trace_add("write", lambda *_: widget.configure(show="" if visible.get() else "•") if widget.winfo_exists() else None)
            widget.bind("<Unmap>", lambda event: visible.set(False))
        return widget

    def actions(self, *commands):
        group = ttk.Frame(self.body)
        group.grid(row=self.row, column=0, columnspan=2, sticky="w", pady=7)
        self.row += 1
        for index, (key, command) in enumerate(commands):
            button = ttk.Button(group, text=self.t(key), command=command, style="TButton" if index else "Action.TButton")
            button.pack(side="left", padx=(0, 8))
            self.buttons.append(button)

    def checkbox(self, key):
        compared = tk.BooleanVar(self.root)
        agreed = ttk.Checkbutton(self.body, variable=compared, text=self.t(key))
        agreed.grid(row=self.row, column=0, columnspan=2, sticky="w", pady=6)
        self.row += 1
        return compared, agreed

    def preferences(self):
        self.mode = self.field("screen", self.t("tv"), [self.t("tv"), self.t("kiosk")])
        self.volume = self.field("volume", "75%", [f"{i}%" for i in range(101)], editable=True)

    def credentials(self, username="admin", *, fresh=False):
        self.user = self.field("username", username)
        self.password = self.field("password")

    def get_credentials(self):
        value = self.password.get()
        self.password.delete(0, "end")
        return {"username": self.user.get().strip(), "password": value}

    def selection(self):
        return {"mode": ("tv", "kiosk")[self.mode.current()],
                "volume": int(self.volume.get().strip().removesuffix("%"))}

    def setup(self):
        self.reset()
        role = self.field("mode", self.t(self.role), [self.t(item) for item in ROLES])

        def switch(_event):
            self.role = ROLES[role.current()]
            self.setup()

        role.bind("<<ComboboxSelected>>", switch)
        if self.desktop.folder.parent != self.desktop.program:
            role.state(["disabled"])
        local = self.role in ("combined", "server")
        if local:
            self.name = self.field("name", self.desktop.options.get("name", ""))
            self.text(self.t("local"))
        addresses = ["127.0.0.1", *local_ipv4_addresses()] if local else []
        self.host = self.field("host", "127.0.0.1" if local else "", addresses, editable=not local)
        self.port = self.field("port", 5443)
        self.browsers = list(available_browsers())
        names = [BROWSERS[key] for key in self.browsers]
        self.browser = self.field("browser", names[0] if names else "", names)
        if local:
            self.credentials()
            self.text(self.t("new"))
            if self.role == "combined":
                self.preferences()
            self.actions(("start", self.create))
        else:
            self.actions(("connect", self.create), ("search", lambda: self.task(discover, self.found)))
        if not names:
            self.message.set(self.t("browser_unavailable"))

    def found(self, results):
        if not results:
            self.message.set(self.t("none"))
            return
        items = [f"{item.name} · {item.host} · {item.port}" for item in results]
        self.host.configure(values=items)

        def choose(_event):
            item = results[self.host.current()]
            self.host.set(item.host)
            self.port.delete(0, "end")
            self.port.insert(0, str(item.port))

        self.host.bind("<<ComboboxSelected>>", choose)
        self.host.focus_set()
        self.host.event_generate("<Down>")

    def create(self):
        try:
            options = {"role": self.role, "language": self.language, "host": self.host.get().strip(),
                       "port": int(self.port.get()), "browser": self.browsers[self.browser.current()]}
            if self.role in ("combined", "server"):
                options.update(name=self.name.get().strip(), **self.get_credentials())
            if self.role == "combined":
                options.update(self.selection())
        except (ValueError, IndexError):
            self.message.set(self.t("error"))
            return
        self.task(lambda: self.desktop.configure(**options), self.resume)

    def resume(self, _result=None):
        def start():
            self.desktop.resume_display()
            self.desktop.resume_server()
            if self.desktop.site and getattr(sys, "frozen", False):
                from .site_update import ServerRuntime

                runtime = ServerRuntime(self.desktop.program)
                runtime.continue_delivery(self.desktop.site.server.software)
                return runtime.state()

        def started(state):
            if state and state["pending"]:
                self.reset()
                self.text(self.t("server_starting"), "Title.TLabel")
            else:
                self.dashboard()
                if state and state["error"]:
                    self.message.set(self.t(state["error"]))

        self.task(start, started)

    def pages_update(self):
        from .page_update import show_updates

        show_updates(self)

    def dashboard(self, _result=None):
        from .management import remote_access
        from .pairing import enter_invitation, issue_invitation, show_qr
        from .rotation import rotate_key
        from .server_choice import choose_server
        from .software_panel import show_software, update_button

        self.reset()
        app = self.desktop
        client = app.client
        self.text(self.t(self.role), "Title.TLabel")
        if client and client.pending:
            ticket = client.pending
            self.text(ticket.name + " · " + app.options["host"])
            clock = self.text(ticket.code + "   " + groups(ticket.verification), "Code.TLabel")
            self.text(self.t("sent") + " " + self.t("verify"))

            def tick():
                if not clock.winfo_exists():
                    return
                left = max(0, ticket.expires_at - int(time.time()))
                timer.configure(text=f"{left // 60}:{left % 60:02}" if left else self.t("expired"))
                if left:
                    self.root.after(1000, tick)

            timer = self.text("")
            tick()
            self.actions(("confirm", lambda: self.task(lambda: client.confirm(ticket.verification), self.resume)),
                         ("cancel", lambda: self.task(client.cancel, self.setup)))
            self.actions(("show_qr", lambda: show_qr(self)), ("invite_enter", lambda: enter_invitation(self)))
            return
        if client and not client.profile:
            self.text(self.t("reset"))
            self.actions(("reset", self.register_again))
        if app.display and client and client.profile:
            profile = app.display.profile
            self.text(f"{profile['name']}   ·   {self.t(profile['mode'])}   ·   {profile['language'].upper()}   ·   {profile['volume']}%")
            actions = [("open", lambda: self.task(app.open))]
            if not app.site:
                actions.append(("manage", lambda: manage(self, lambda: remote_access(self))))
                actions.append(("connection", lambda: manage(self, lambda: choose_server(self))))
            self.actions(*actions)
            if getattr(app.display, "software", None):
                self.actions(("software", lambda: manage(self, lambda: show_software(self))))
                update_button(self, self.buttons[-1], app.display.software)
            if client.retirement_pending:
                self.text(self.t("old_access"))
        if app.site and app.site.address:
            site = app.site
            self.text(f"{site.server.name}   ·   {site.address[0]}   ·   {site.address[1]}")
            actions = [("manage", lambda: manage(self, lambda: self.task(lambda: app.open(manager=True)))),
                       ("pending", self.requests)]
            if site.discovery_allowed or site.broadcast is not None:
                actions.append(("disable_discovery", lambda: self.task(site.disable_discovery, self.dashboard)))
                if site.discovery_error == "discovery_unavailable":
                    actions.append(("retry_discovery", lambda: self.task(site.announce, self.dashboard)))
            else:
                actions.append(("announce", lambda: self.task(site.announce, self.dashboard)))
            self.actions(*actions)
            if site.discovery_error:
                self.text(self.t(site.discovery_error))
            elif site.broadcast is not None:
                self.text(self.t("discovery_active"))
            self.watch_discovery(site, self.buttons[-1])
            self.actions(("tls_key", lambda: rotate_key(self)), ("invitation", lambda: issue_invitation(self)),
                         ("pages_update", self.pages_update))
            if app.site.server.renewal_error:
                self.message.set(self.t(app.site.server.renewal_error))
        if self.role != "portable" and getattr(sys, "frozen", False):
            ttk.Checkbutton(self.body, variable=self.startup, text=self.t("autostart"),
                            command=self.toggle_startup).grid(row=self.row, column=0, columnspan=2, sticky="w", pady=12)
            self.row += 1
        self.actions(("exit", self.exit))

    def watch_discovery(self, site, button):
        state = site.discovery_error, site.address, site.broadcast is not None

        def refresh():
            if self.closing or not button.winfo_exists():
                return
            if not self.working and state != (site.discovery_error, site.address, site.broadcast is not None):
                self.dashboard()
            else:
                self.root.after(1000, refresh)

        self.root.after(1000, refresh)

    def toggle_startup(self):
        try:
            set_startup(self.identity, self.startup.get(), executable=self.starter)
        except (OSError, ValueError):
            self.message.set(self.t("error"))
        self.startup.set(startup_enabled(self.identity, executable=self.starter))

    def register_again(self):
        if self.desktop.display:
            self.desktop.display.stop()
            self.desktop.display = None
        self.desktop.client = self.desktop.device(new=True)
        self.setup()

    def requests(self):
        from .management import review_access
        from .server_choice import review_transfers
        from .browser_access import recover_management, review_browser_access

        self.reset()
        self.credentials()
        self.actions(("list", self.read_requests), ("publish_access", lambda: review_access(self)),
                     ("cancel", self.dashboard))
        self.actions(("review_switch", lambda: review_transfers(self)),
                     ("browser_access", lambda: review_browser_access(self)))
        self.actions(("restore_management", lambda: recover_management(self)))
        self.password.focus_set()

    def read_requests(self):
        credentials = self.get_credentials()
        self.task(lambda: self.desktop.site.server.pending(**credentials), self.choose)

    def choose(self, entries, *, invitation=False):
        if not entries:
            self.message.set(self.t("no_display_requests"))
            return
        username = self.user.get()
        self.reset()
        self.text(self.t("verify"))
        self.entries = entries
        names = [item["platform"] + " · " + groups(item["verification"]) for item in entries]
        self.request = self.field("pending", names[0], names)
        if not invitation:
            self.code = self.field("code")
        self.device = self.field("device")
        self.preferences()
        self.screen_language = self.field("language", LANGUAGES[self.language], list(LANGUAGES.values()))
        self.credentials(username)
        if invitation:
            from .pairing import send_invitation

            self.actions(("invite_create", lambda: send_invitation(self)), ("cancel", self.dashboard))
            self.device.focus_set()
        else:
            self.actions(("approve", self.approve), ("cancel", self.dashboard))
            self.code.focus_set()

    def registration(self):
        entry = self.entries[self.request.current()]
        options = dict(name=self.device.get().strip(), verification=entry["verification"],
                       language=list(LANGUAGES)[self.screen_language.current()], **self.selection(), **self.get_credentials())
        return entry["id"], options

    def approve(self):
        code = self.code.get().strip()
        try:
            request_id, options = self.registration()
        except ValueError:
            self.message.set(self.t("error"))
            return

        def done(_device):
            self.dashboard()
            self.message.set(self.t("approved"))

        self.task(lambda: self.desktop.site.server.approve(request_id, code, **options), done)

    def task(self, action, then=None):
        if self.working:
            return
        self.working = True
        self.locale.configure(state="disabled")
        inputs = [child for child in self.body.winfo_children() if isinstance(child, (ttk.Entry, ttk.Checkbutton))]
        self.paused = [widget for widget in [*self.buttons, *inputs] if not widget.instate(["disabled"])]
        for widget in self.paused:
            widget.state(["disabled"])
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.message.set(self.t("busy"))

        def worker():
            try:
                result = action()
            except Exception as error:
                self.notify("failed", str(error))
            else:
                self.notify("done", (then, result))

        threading.Thread(target=worker, daemon=True).start()

    def pump(self):
        while not self.inbox.empty():
            kind, value = self.inbox.get()
            if kind in ("done", "failed"):
                self.working = False
                self.locale.configure(state="readonly")
                self.progress.stop()
                self.progress.configure(mode="determinate", value=0)
                for widget in self.paused:
                    if widget.winfo_exists():
                        widget.state(["!disabled"])
                self.paused.clear()
                if self.closing:
                    self.root.destroy()
                    return
                if kind == "failed":
                    if not self.buttons and self.desktop.options:
                        self.dashboard()
                    if value == "request_closed" and not self.desktop.transfer:
                        if self.desktop.site:
                            self.dashboard()
                        else:
                            self.setup()
                    self.message.set(self.t(value))
                else:
                    then, result = value
                    self.message.set(self.t("ready"))
                    if then:
                        then(result)
            elif kind == "exit_prompt":
                if self.desktop.display and self.desktop.display.player is value:
                    exit_prompt(self)
            elif kind in ("ready", "revoked", "reopen"):
                if self.working:
                    self.notify(kind, value)
                    break
                if kind == "revoked":
                    self.dashboard()
                    self.message.set(self.t(kind))
                elif kind == "reopen":
                    self.task(self.desktop.close_playback, self.dashboard)
                else:
                    self.task(self.desktop.open)
            elif kind == "error" and not self.working:
                self.message.set(self.t(value))
            elif kind == "current" and not self.working:
                self.message.set(self.t("ready"))
                self.progress.configure(value=100)
            elif kind == "transfer" and not self.working:
                done, total = value
                if total:
                    percentage = int(100 * done / total)
                    self.progress.configure(value=percentage)
                    self.message.set(f"{self.t('loading')}  {percentage}%")
        self.root.after(80, self.pump)

    def apply_software(self):
        from .software_panel import automatic_install

        if not self.closing:
            self.root.after(2000, self.apply_software)
            if not self.working:
                automatic_install(self)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def exit(self):
        if self.working:
            return
        if self.desktop.exit_locked():
            exit_prompt(self, shutdown=True)
            return
        if self.desktop.window("editor"):
            self.show()
            self.message.set(self.t("close_editor"))
            return
        self.closing = True
        self.task(self.desktop.stop)
