import time

from PIL import ImageTk

from kiosk.features.devices.pairing_qr import image

from .management import expiry


def show_qr(window):
    ticket = window.desktop.client.pending
    window.reset()
    window.text(window.t("qr_details"))
    if hasattr(window, "picture"):
        view = window.picture(image(ticket))
    else:
        from tkinter import ttk

        photo = ImageTk.PhotoImage(image(ticket))
        view = ttk.Label(window.body, image=photo)
        view.image = photo
        view.grid(row=window.row, column=0, columnspan=2, pady=5)
        window.row += 1
    window.text(expiry(window, {"expires_at": ticket.expires_at}))
    window.actions(("back", window.dashboard))

    def hide():
        if view.winfo_exists():
            window.dashboard()

    window.root.after(max(1, int((ticket.expires_at - time.time()) * 1000)), hide)


def enter_invitation(window):
    from .setup import groups

    client = window.desktop.client
    ticket = client.pending
    window.reset()
    window.text(window.t("invite_enter"), "Title.TLabel")
    window.text(window.t("verify"))
    window.text(groups(ticket.verification), "Code.TLabel")
    compared, agreed = window.checkbox("groups_verified")
    invitation = window.field("invitation")

    def submit():
        if not compared.get():
            window.message.set(window.t("verify"))
            return
        code = invitation.get().strip()
        invitation.delete(0, "end")

        def accept():
            return client.accept_invitation(code, ticket.verification)

        if hasattr(window, "pairing_task"):
            window.pairing_task(accept)
        else:
            window.task(accept, window.resume)

    window.actions(("connect", submit), ("back", window.dashboard))
    invitation.focus_set()


def issue_invitation(window):
    window.reset()
    window.text(window.t("invitation"), "Title.TLabel")
    window.text(window.t("invite_details"))
    window.credentials()

    def show():
        credentials = window.get_credentials()
        window.task(lambda: window.desktop.site.server.pending(**credentials),
                    lambda entries: window.choose(entries, invitation=True))

    window.actions(("list", show), ("cancel", window.dashboard))
    window.password.focus_set()


def send_invitation(window):
    server = window.desktop.site.server
    try:
        request_id, options = window.registration()
    except ValueError:
        window.message.set(window.t("error"))
        return

    def show(ticket):
        window.reset()
        window.text(window.t("invitation") + " · " + options["name"], "Title.TLabel")
        code = window.text(ticket.code, "Code.TLabel")
        window.text(window.t("invite_once"))
        window.text(expiry(window, {"expires_at": ticket.expires_at}))

        def cancel():
            server.enrollment.cancel(ticket)
            window.dashboard()

        def expire():
            if code.winfo_exists():
                code.configure(text=window.t("expired"))

        window.actions(("back", window.dashboard), ("invite_cancel", cancel))
        window.root.after(max(1, int((ticket.expires_at - time.time()) * 1000)), expire)

    window.task(lambda: server.enrollment.issue(request_id, **options), show)
