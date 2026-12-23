import tkinter as tk
from tkinter import ttk

from kiosk.device_transport.discovery import discover

from .management import expiry
from .relocation import DisplayTransfer, change_address


def choose_server(window):
    desktop = window.desktop
    if desktop.transfer:
        show_transfer(window, desktop.transfer)
        return
    profile = desktop.client.profile
    window.reset()
    window.text(window.t("connection"), "Title.TLabel")
    window.text(window.t("address_help"))
    window.host = window.field("host", profile["host"], [profile["host"]], editable=True)
    window.port = window.field("port", profile["port"])

    def done(saved):
        window.dashboard()
        window.message.set(window.t("address_updated" if saved else "address_partial"))

    def submit(switch):
        try:
            host = window.host.get().strip()
            port = int(window.port.get())
        except ValueError:
            window.message.set(window.t("invalid_address"))
            return
        if switch:
            window.task(lambda: DisplayTransfer(desktop).begin(host, port), lambda result: show_transfer(window, result))
        else:
            window.task(lambda: change_address(desktop, host, port), done)

    window.actions(("update_address", lambda: submit(False)), ("search", lambda: window.task(discover, window.found)))
    window.text(window.t("change_help"))
    window.actions(("new_server", lambda: submit(True)), ("back", window.dashboard))
    window.host.focus_set()


def show_transfer(window, transfer):
    from .setup import groups

    ticket = transfer.ticket
    window.reset()
    window.text(window.t("new_server"), "Title.TLabel")
    window.text(ticket.name)
    window.text(ticket.code + "   " + groups(ticket.verification), "Code.TLabel")
    window.text(window.t("switch_help"))
    window.text(expiry(window, {"expires_at": transfer.expires_at}))
    compared = tk.BooleanVar(window.root)
    agreed = ttk.Checkbutton(window.body, variable=compared, text=window.t("groups_verified"))
    agreed.grid(row=window.row, column=0, columnspan=2, sticky="w", pady=6)
    window.row += 1

    def done(saved):
        window.dashboard()
        window.message.set(window.t("switch_complete" if saved else "address_partial"))

    def confirm():
        if not compared.get():
            window.message.set(window.t("verify"))
            return
        window.task(lambda: transfer.commit(ticket.verification), done)

    def cancelled(closed):
        window.dashboard()
        window.message.set(window.t("switch_cancelled" if closed else "switch_check"))

    window.actions(("switch_now", confirm), ("cancel", lambda: window.task(transfer.cancel, cancelled)))
    window.actions(("back", window.dashboard))


def review_transfers(window):
    from .setup import groups

    credentials = window.get_credentials()
    transfers = window.desktop.site.server.transfers

    def choose(entries):
        if not entries:
            window.message.set(window.t("no_display_requests"))
            return
        username = window.user.get()
        window.reset()
        window.text(window.t("review_switch"), "Title.TLabel")
        window.text(window.t("review_help"))
        names = [f"{entry['display_name']} · {entry['platform']} · {entry['device_id'][:8]}" for entry in entries]
        selector = window.field("device", names[0], names)
        destination = window.text("")
        proof = window.text("", "Code.TLabel")
        compared = tk.BooleanVar(window.root)
        agreed = ttk.Checkbutton(window.body, variable=compared, text=window.t("groups_verified"))
        agreed.grid(row=window.row, column=0, columnspan=2, sticky="w", pady=6)
        window.row += 1
        window.credentials(username)

        def select(_event=None):
            entry = entries[selector.current()]
            destination.configure(text=entry["name"] + " · " + expiry(window, entry))
            proof.configure(text=groups(entry["verification"]))
            compared.set(False)
            window.password.delete(0, "end")

        def done(_result):
            window.dashboard()
            window.message.set(window.t("switch_saved"))

        def submit(approve):
            if approve and not compared.get():
                window.message.set(window.t("verify"))
                return
            entry = entries[selector.current()]
            owner = window.get_credentials()
            window.task(lambda: transfers.review(entry["switch_id"], entry["verification"], approve=approve,
                                                 **owner), done)

        selector.bind("<<ComboboxSelected>>", select)
        select()
        window.actions(("allow_switch", lambda: submit(True)), ("deny_access", lambda: submit(False)),
                       ("back", window.dashboard))

    window.task(lambda: transfers.pending(**credentials), choose)
