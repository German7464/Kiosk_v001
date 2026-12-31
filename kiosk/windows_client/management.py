import time
from uuid import uuid4

from kiosk.device_transport import DeviceClient
from kiosk.updates.storage import HEX, load, require, valid_id, write

from .site import private_folder


def companion(desktop):
    profile = desktop.client.profile
    if profile and profile["mode"] == "management":
        return desktop.client
    require(profile and valid_id(profile["device_id"], HEX), "display_registration_required")
    root = private_folder(desktop.folder / ("management-" + profile["device_id"]))
    selection = root / "selected.json"
    if selection.exists():
        identifier = load(selection)
        require(valid_id(identifier, HEX), "invalid_profile_path")
        manager = DeviceClient(root / identifier)
        if not manager.revoked:
            if manager.profile:
                require(manager.profile.get("parent_device_id") == profile["device_id"], "management_denied")
                if (manager.profile["host"], manager.profile["port"]) != (profile["host"], profile["port"]):
                    manager.relocate(profile["host"], profile["port"])
            return manager
    identifier = uuid4().hex
    manager = DeviceClient(root / identifier, create=True)
    write(selection, identifier)
    return manager


def remote_access(window):
    desktop = window.desktop

    def show(manager):
        if manager.profile:
            window.task(lambda: desktop.open(manager=True))
            return
        window.reset()
        window.text(window.t("publish_access"), "Title.TLabel")
        ticket = manager.management_request
        if ticket:
            if ticket.get("code"):
                from types import SimpleNamespace
                from kiosk.features.devices.pairing_qr import image
                from .setup import groups

                window.text(ticket["code"], "Code.TLabel")
                window.text(groups(ticket["verification"]), "Code.TLabel")
                if hasattr(window, "picture"):
                    window.picture(image(SimpleNamespace(**ticket)))
            window.text(window.t("compare_words"))
            window.text(ticket["words"], "Code.TLabel")
            window.text(expiry(window, ticket))

            def cancel():
                manager.cancel_management(desktop.device())

            def confirm():
                from kiosk.device_transport import TransportError

                try:
                    manager.confirm_management(ticket["words"])
                except TransportError as error:
                    if error.code != "permission_expired":
                        raise
                    return False
                desktop.open(manager=True)
                return True

            def done(accepted):
                if accepted:
                    window.dashboard()
                else:
                    show(manager)
                    window.message.set(window.t("permission_expired"))

            window.text(window.t("waiting_access"))
            window.access_request = (manager, lambda: window.task(confirm, done))
            window.actions(("cancel", lambda: window.task(cancel, window.dashboard)))
            window.actions(("back", window.dashboard))
        else:
            window.text(window.t("separate_access"))

            def request():
                manager.request_management(desktop.device())
                return manager

            window.actions(("ask_access", lambda: window.task(request, show)), ("back", window.dashboard))

    window.task(lambda: companion(desktop), show)


def expiry(window, ticket):
    clock = time.strftime("%H:%M:%S", time.localtime(ticket["expires_at"]))
    return window.t("permission_until").format(clock=clock)


def review_access(window):
    permissions = window.desktop.site.server.management
    credentials = window.get_credentials()

    def show(result):
        pending, active = result
        rows = [*pending, *active]
        if not rows:
            window.message.set(window.t("no_permissions"))
            return
        window.reset()
        window.text(window.t("publish_access"), "Title.TLabel")
        names = [f"{window.t('awaiting' if 'words' in item else 'granted')} · {item['name']} · {item['platform']} "
                 f"· {item['device_id'][:8]}" for item in rows]
        choice = window.field("device", names[0], names)
        words = window.text("", "Code.TLabel")
        instruction = window.text("")
        compared, agreed = window.checkbox("permission_verified")
        window.credentials()

        def finish(_result):
            window.dashboard()
            window.message.set(window.t("permissions_saved"))

        def approve():
            item = rows[choice.current()]
            if "words" not in item or not compared.get():
                window.message.set(window.t("compare_words"))
                return
            owner = window.get_credentials()
            window.task(lambda: permissions.approve(item["id"], item["words"], **owner), finish)

        def deny():
            item = rows[choice.current()]
            owner = window.get_credentials()
            window.task(lambda: permissions.deny(item["id"], **owner), finish)

        window.actions(("allow_access", approve), ("deny_access", deny), ("back", window.dashboard))
        allow, remove, _ = window.buttons

        def select(_event=None):
            item = rows[choice.current()]
            window.message.set("")
            compared.set(False)
            window.password.delete(0, "end")
            if "words" in item:
                words.configure(text=item["words"])
                instruction.configure(text=window.t("compare_words") + " " + expiry(window, item))
                agreed.grid()
                allow.pack(side="left", before=remove, padx=(0, 8))
                remove.configure(text=window.t("deny_access"))
            else:
                words.configure(text=window.t("granted"))
                instruction.configure(text=window.t("revoke_details"))
                agreed.grid_remove()
                allow.pack_forget()
                remove.configure(text=window.t("remove_access"))

        choice.bind("<<ComboboxSelected>>", select)
        select()
        window.password.focus_set()

    window.task(lambda: permissions.review(**credentials), show)
