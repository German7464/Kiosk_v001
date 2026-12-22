from pathlib import Path
from tkinter import filedialog

from kiosk.updates.bundle import inspect_update
from kiosk.updates.page_install import install_pages, page_state, read_release, rollback_pages, selection_id, verified_selection
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, require


def summary(installation):
    with file_lock(installation.gate):
        active = installation.active()
        selected = page_state(installation)
        current, _ = verified_selection(installation, active, selected)
        previous = None
        if selected["current"]:
            try:
                previous, _ = read_release(installation, active, selected["previous"])
            except (OSError, ValueError, UpdateError):
                pass
        return current, previous, selection_id(active, selected)


def inspect_pages(installation, path):
    try:
        inspection = inspect_update(installation, path)
    except UpdateError as error:
        if str(error) in ("downgrade_or_same_version", "insufficient_disk_space"):
            raise
        raise UpdateError("page_check_failed") from error
    except (OSError, ValueError) as error:
        raise UpdateError("page_check_failed") from error
    require(inspection.pages_only, "pages_only")
    return inspection


def show_updates(window):
    installation = window.desktop.site.installation

    def success(version):
        window.dashboard()
        window.message.set(window.t("pages_installed").format(version=version))

    def confirm(description, action):
        window.reset()
        window.text(window.t("pages_update"), "Title.TLabel")
        window.text(description)
        window.text(window.t("page_delivery"))
        window.credentials()

        def apply():
            owner = window.get_credentials()
            window.task(lambda: action(**owner), success)

        window.actions(("apply_pages", apply), ("back", window.pages_update))
        window.password.focus_set()

    def choose():
        filename = filedialog.askopenfilename(parent=window.root, title=window.t("choose_pages"),
                                              filetypes=[("SCREEN AXIS", "*.kiosk-update")])
        if not filename:
            return
        path = Path(filename)

        def review(inspection):
            part = inspection.manifest["parts"]["pages"]
            requires = ", ".join(f"{key} ≥ {value}" for key, value in part["requires"].items()) or "—"
            description = window.t("pages_checked").format(
                file=path.name, version=part["version"], space=f"{inspection.required_bytes:,}", needs=requires,
            )
            confirm(description, lambda **owner: install_pages(installation, path, inspection, **owner))

        window.task(lambda: inspect_pages(installation, path), review)

    def options(state):
        current, previous, expected = state
        window.reset()
        window.text(window.t("pages_update"), "Title.TLabel")
        window.text(window.t("current_pages").format(version=current))
        window.actions(("choose_pages", choose))
        if previous:
            def rollback():
                confirm(window.t("restore_pages").format(version=previous),
                        lambda **owner: rollback_pages(installation, expected, **owner))

            window.actions(("restore_previous", rollback))
        window.actions(("back", window.dashboard))

    window.task(lambda: summary(installation), options)
