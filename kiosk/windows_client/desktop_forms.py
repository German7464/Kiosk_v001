import base64
import io
import secrets

from kiosk.database import get_database
from kiosk.features.devices.recipients import available_posts
from kiosk.updates.storage import require

from .desktop_login import active_owner, sign_in
from .labels import LANGUAGES
from .setup import SetupWindow, groups


class Control:
    def __init__(self, owner, kind, text="", value="", choices=None, **extra):
        self.owner = owner
        self.options = dict(kind=kind, text=text, value=value, choices=choices, **extra)
        self.value = value
        self.selected = None
        owner.controls.append(self)

    def get(self):
        return self.value

    def current(self):
        return self.options["choices"].index(self.value)

    def configure(self, **params):
        self.options.update(params)

    def delete(self, *_):
        self.set("")

    def set(self, value):
        self.value = value
        if not self.options.get("show"):
            self.options["value"] = value

    def winfo_exists(self):
        return self in self.owner.controls

    def winfo_manager(self):
        return not self.options.get("hidden")

    def state(self, flags):
        self.configure(disabled="disabled" in flags)

    def pack(self, **_):
        self.configure(hidden=False)

    grid = pack

    def pack_forget(self):
        self.configure(hidden=True)

    grid_remove = pack_forget

    def bind(self, event, action):
        if event == "<<ComboboxSelected>>":
            self.selected = action
            self.configure(change=True)

    def focus_set(self):
        self.owner.focus = self.owner.controls.index(self)


class Message:
    def __init__(self):
        self.value = ""

    def set(self, text):
        self.value = text


class Forms:
    last_login = ""
    preferences = SetupWindow.preferences
    selection = SetupWindow.selection
    pages_update = SetupWindow.pages_update

    def credentials(self, username=None, *, fresh=False):
        self.fresh_credentials = fresh
        current = None if fresh else active_owner(self.desktop)
        SetupWindow.credentials(self, current["username"] if current else self.last_login if username is None else username)
        if current:
            self.user.grid_remove()
            self.password.grid_remove()
            self.text(self.t("signed_in").format(name=current["username"]))

    def get_credentials(self):
        if self.fresh_credentials:
            return SetupWindow.get_credentials(self)
        if not self.user.winfo_manager():
            current = active_owner(self.desktop, touch=True)
            if not current or current["username"] != self.user.get():
                self.dashboard()
                raise ValueError("session_expired")
            return current
        owner = SetupWindow.get_credentials(self)
        current = active_owner(self.desktop, touch=True)
        if current and current["username"] == owner["username"]:
            return current
        require(not self.desktop.window("editor"), "close_editor")
        owner["password"] = sign_in(self.desktop, **owner)
        self.last_login = owner["username"]
        self.user.grid_remove()
        self.password.grid_remove()
        return owner

    def offer_network(self):
        from kiosk.launcher.windows import local_networks

        try:
            networks = local_networks()
        except OSError:
            networks = {}
        addresses = list(networks)
        self.reset()
        self.text(self.t("connect_devices"), "Title.TLabel")
        self.text(self.t("network_notice"))
        if addresses:
            if len(addresses) > 1:
                self.text(self.t("network_select"))
                addresses.insert(0, "")
            self.network_address = self.field("network_address", addresses[0], addresses)
            self.network_address.configure(labels={**networks, "": self.t("network_placeholder")}, required=True)
            self.text(self.t("network_private"))
            self.credentials()
            self.user.configure(required=True)
            self.password.configure(required=True)
            self.actions(("network_enable", self.apply_network), ("cancel", self.dashboard))
            (self.network_address if not addresses[0] else self.password if self.last_login else self.user).focus_set()
        else:
            self.text(self.t("network_missing"))
            self.actions(("network_refresh", self.offer_network), ("cancel", self.dashboard))
        self.actions(("list", self.requests))
        self.buttons[-1].configure(group=self.t("additional_actions"))

    def apply_network(self):
        from .site_network import enable_network

        require(not self.trial and not self.desktop.exit_locked(), "exit_required")
        host = self.network_address.get()
        require(host, "network_select")
        owner = self.get_credentials()

        def enable():
            enable_network(self.desktop, host, **owner)
            self.desktop.site.announce()

        def done(_):
            self.last_login = owner["username"]
            self.requests()
            if self.desktop.site.discovery_error:
                self.message.set(self.t(self.desktop.site.discovery_error))

        self.task(enable, done)

    def requests(self):
        from .browser_access import recover_management, review_browser_access
        from .management import review_access
        from .server_choice import review_transfers

        self.reset()
        self.text(self.t("connect_devices"), "Title.TLabel")
        host, port = self.desktop.site.address
        if host != "127.0.0.1":
            self.text(self.t("device_steps"))
            self.text(self.t("device_address").format(host=host, port=port))
        else:
            self.text(self.t("local"))
        self.credentials()
        self.actions(("list", self.read_requests), ("cancel", self.dashboard))
        if host == "127.0.0.1":
            self.actions(("network_placeholder", self.offer_network))
        self.actions(("publish_access", lambda: review_access(self)), ("review_switch", lambda: review_transfers(self)),
                     ("browser_access", lambda: review_browser_access(self)),
                     ("restore_management", lambda: recover_management(self)))
        for button in self.buttons[-4:]:
            button.configure(group=self.t("additional_actions"))
        (self.password if self.last_login else self.user).focus_set()

    def dashboard(self, _result=None):
        self.access_request = None
        self.controls = []
        self.buttons = []
        self.focus = self.approval = self.file_action = None
        self.review_retry = None
        self.message.set("")
        self.form_id = None

    def reset(self):
        self.dashboard()
        self.form_id = secrets.token_hex(8)

    def text(self, value, style=""):
        return Control(self, {"Title.TLabel": "title", "Code.TLabel": "code"}.get(style, "text"), value)

    def details(self, lines):
        return Control(self, "lines", "\n".join(lines))

    def checkbox(self, key):
        node = Control(self, "check", self.t(key), False)
        return node, node

    def picture(self, image):
        stream = io.BytesIO()
        image.save(stream, format="PNG")
        return Control(self, "qr", base64.b64encode(stream.getvalue()).decode("ascii"))

    def field(self, key, value="", choices=None, *, editable=False):
        secret = key in {"code", "invitation", "password"}
        return Control(self, "select" if choices and not editable else "input", self.t(key), "" if secret else str(value),
                       choices=choices, key=key, show=secret)

    def actions(self, *commands):
        for key, command in commands:
            node = Control(self, "button", self.t(key), key=key, primary=not self.buttons)
            node.command = command
            self.buttons.append(node)

    def form(self):
        if not self.form_id:
            return None
        return dict(id=self.form_id, focus=self.focus, items=[dict(item.options) for item in self.controls])

    def form_action(self, data):
        require(self.form_id and self.form_id == data.get("id"), "request_closed")
        index = data["index"]
        require(type(index) is int and 0 <= index < len(self.controls), "invalid_mode")
        node = self.controls[index]
        require(node.winfo_manager() and not node.options.get("disabled"), "invalid_mode")
        controls = list(self.controls)
        try:
            for i, item in enumerate(controls):
                if item.options["kind"] not in {"input", "select", "check"} or not item.winfo_manager():
                    continue
                value = data["values"][str(i)]
                if item.options["kind"] == "check":
                    require(type(value) is bool, "invalid_mode")
                else:
                    require(isinstance(value, str) and len(value) <= 1024, "invalid_mode")
                    if item.options["kind"] == "select":
                        require(value in item.options["choices"], "invalid_mode")
                if item.selected and item.get() != value:
                    require(node is item, "invalid_mode")
                item.value = value
            if node.selected:
                node.options["value"] = node.value
                node.selected(None)
            else:
                require(node in self.buttons, "invalid_mode")
                node.command()
        finally:
            for item in controls:
                if item.options.get("show"):
                    item.value = ""

    def choose_update(self, callback):
        require(self.views["launcher"].send("choose", kind="update"), "page_check_failed")
        self.file_action = callback

    def found(self, results):
        if not results:
            self.message.set(self.t("none"))
            return
        self.host.configure(choices=[item.host for item in results])

    def read_requests(self):
        credentials = self.get_credentials()
        self.task(lambda: self.desktop.site.server.review_pending(**credentials), self.review)

    def review(self, result):
        entries, grant = result
        self.last_login = self.user.get().strip()
        retry, self.review_retry = self.review_retry, None
        if entries:
            self.reset()
            self.text(self.t("connect_devices"), "Title.TLabel")
            self.text(self.t("verify"))
            self.entries = entries
            names = [item["platform"] + " · " + groups(item["verification"]) for item in entries]
            resume = next((i for i, item in enumerate(entries)
                           if retry and retry[0] == (self.last_login, item["id"], item["verification"])), None)
            self.request = self.field("pending", names[resume or 0], names)
            proof = self.text("", "Code.TLabel")
            proof.configure(groups=True)
            self.compare, _ = self.checkbox("groups_verified")
            self.code = self.field("code")
            self.code.configure(reveal=True)
            self.device = self.field("device")
            self.preferences()
            self.screen_language = self.field("language", LANGUAGES[self.language], list(LANGUAGES.values()))

            def choose_request(_):
                proof.configure(text=groups(entries[self.request.current()]["verification"]))
                self.compare.set(False)
                self.code.set("")
                same_request = self.request.current() == resume
                values = retry[1] if same_request else ("", self.t("tv"), "75%", LANGUAGES[self.language])
                for field, value in zip((self.device, self.mode, self.volume, self.screen_language), values):
                    field.set(value)

            self.request.bind("<<ComboboxSelected>>", choose_request)
            choose_request(None)
            self.approval = grant
            self.actions(("approve", self.approve), ("cancel", self.dashboard))
            self.code.focus_set()
        else:
            self.message.set(self.t("no_display_requests"))

    choose = SetupWindow.choose
    registration = SetupWindow.registration

    def approve(self):
        from kiosk.features.devices.registration import RegistrationError

        require(self.compare.get(), "verify")
        entry = self.entries[self.request.current()]
        code = self.code.get().strip()
        name = self.device.get().strip()
        language = list(LANGUAGES)[self.screen_language.current()]
        settings = self.selection()
        grant = self.approval

        def submit():
            try:
                return grant(entry["id"], code, entry["verification"], name=name, language=language, **settings)
            except RegistrationError as error:
                if str(error) not in {"permission_expired", "request_closed"}:
                    raise
                return str(error)

        def done(result):
            if result in ("permission_expired", "request_closed"):
                values = (name, self.mode.get(), self.volume.get(), self.screen_language.get())
                self.code.set("")
                self.requests()
                if result == "permission_expired":
                    self.review_retry = (self.last_login, entry["id"], entry["verification"]), values
                    self.message.set(self.t("review_expired"))
                else:
                    self.message.set(self.t("review_closed"))
                return
            self.dashboard()
            with self.desktop.site.app.app_context():
                self.new_screen = result if available_posts(get_database(), result) else None
            self.message.set(self.t("approved"))

        self.task(submit, done)
