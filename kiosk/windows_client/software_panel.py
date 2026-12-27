from kiosk.device_transport import TransportError
from kiosk.updates.storage import UpdateError, require

from .relocation import registered_display
from .runtime import software_reason
from .runtime_launch import RESTART
from .software import failure


def update_button(window, button, updates):
    if button.winfo_exists():
        key = "software_ready" if updates.phase == "software_approval" else "software"
        button.configure(text=window.t(key))
        window.root.after(1000, update_button, window, button, updates)


def restart_updated(window, runtime):
    pending = runtime.state()["pending"]
    if not pending or pending["phase"] != "restart" or window.desktop.window("editor"):
        window.message.set(window.t("close_editor" if pending else "page_selection_changed"))
        return
    window.outcome = RESTART
    window.closing = True
    window.task(window.desktop.stop)


def download_percentage(updates):
    total = updates.total
    return f"{min(100, updates.received * 100 // total)}%" if total else ""


def approve_update(updates, display, selected):
    try:
        updates.approve(display, selected)
    except TransportError as error:
        if error.code == "revoked_device":
            raise
        raise UpdateError(updates.phase) from None
    except (ValueError, OSError, UpdateError) as error:
        if str(error) == "software_paused":
            raise
        if str(error) == "selection_changed":
            raise UpdateError("page_selection_changed") from None
        raise UpdateError(failure(error)) from None


def automatic_install(window):
    desktop = window.desktop
    display = desktop.display
    updates = display and display.software
    if (not updates or updates.phase != "software_approval" or updates.interrupted()
            or desktop.transfer or desktop.window("editor")
            or updates.thread and updates.thread.is_alive()):
        return

    def approve():
        registered_display(desktop)
        pending = updates.runtime.state()["pending"]
        require(pending and pending["phase"] == "approval", "page_selection_changed")
        approve_update(updates, display, pending)

    def restart(_):
        restart_updated(window, updates.runtime)

    updates.phase = "software_verifying"
    window.task(approve, restart)


def show_software(window):
    desktop = window.desktop
    display = desktop.display
    updates = display.software
    window.reset()
    window.text(window.t("software"), "Title.TLabel")
    window.text(window.t("current_windows").format(version=updates.version))
    status = window.text("")
    details = window.text("")
    selected = None

    def restart(_):
        restart_updated(window, updates.runtime)

    def install():
        registered_display(desktop)
        require(not desktop.transfer and desktop.display is display, "switch_in_progress")
        approve_update(updates, display, selected)

    def toggle():
        if updates.paused.is_set():
            updates.paused.clear()
            updates.check(display)
        else:
            updates.paused.set()

    window.actions(("software_install", lambda: window.task(install, restart)), ("software_pause", toggle),
                   ("back", window.dashboard))
    approve, pause, back = window.buttons

    def refresh():
        nonlocal selected
        if not status.winfo_exists():
            return
        window.root.after(600, refresh)
        if window.working:
            return
        phase = updates.phase or "software_idle"
        message = ""
        if updates.paused.is_set():
            phase = "software_stopped"
        try:
            item = updates.runtime.state()["pending"]
        except (OSError, ValueError, UpdateError):
            item = None
            phase = "software_storage"
        if phase == "software_approval" and item and item["phase"] == "approval":
            if selected and selected != item:
                window.dashboard()
                return
            selected = item
            labels = {"server": "connection", "pages": "software_pages"}
            needs = " · ".join(window.t(labels[key]) + " ≥ " + value for key, value in item["requires"].items()) or "—"
            message = window.t("software_info").format(
                version=item["version"], size=round(item["size"] / 1024**2, 1), needs=needs)
            approve.state(["!disabled"])
        else:
            approve.state(["disabled"])
        if phase in ("software_stopped", "downloading", "software_verifying"):
            pause.configure(text=window.t("software_resume" if updates.paused.is_set() else "software_pause"))
            if not pause.winfo_manager():
                pause.pack(side="left", before=back, padx=(0, 8))
            if phase == "downloading":
                message = download_percentage(updates)
                phase = "loading"
        else:
            pause.pack_forget()
        status.configure(text=window.t(software_reason(phase)))
        details.configure(text=message)

    refresh()
    back.focus_set()
