from pathlib import Path
from tkinter import filedialog

from kiosk.database import get_database
from kiosk.updates.bundle import inspect_update
from kiosk.updates.page_install import install_pages, page_state, read_release, rollback_pages, selection_id, verified_selection
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, require


def summary(installation, *, details=False):
    with file_lock(installation.gate):
        active = installation.active()
        selected = page_state(installation)
        current, identity = verified_selection(installation, active, selected)
        previous = None
        if selected["current"]:
            try:
                previous, _ = read_release(installation, active, selected["previous"])
            except (OSError, ValueError, UpdateError):
                pass
        result = current, previous, selection_id(active, selected)
        return (*result, identity != selected["current"]) if details else result


def inspect_package(installation, path):
    try:
        from .site_update import inspect_server

        return inspect_update(installation, path, site_server=inspect_server)
    except UpdateError as error:
        if str(error) in ("invalid_page_selection", "downgrade_or_same_version", "insufficient_disk_space", "missing_bundle_dependency",
                          "unsupported_component", "unsupported_source_release", "invalid_bundle_dependencies"):
            raise
        raise UpdateError("page_check_failed") from error
    except (OSError, ValueError) as error:
        raise UpdateError("page_check_failed") from error


def inspect_pages(installation, path):
    inspection = inspect_package(installation, path)
    require(inspection.pages_only, "pages_only")
    return inspection


def show_updates(window):
    from .rollout_panel import recipients, requirements, review_clients, show_status, storage_amount, target_lines

    site = window.desktop.site
    installation = site.installation

    def success(version):
        window.dashboard()
        window.message.set(window.t("pages_installed").format(version=version))

    def confirm(description, action):
        window.reset()
        window.text(window.t("pages_update"), "Title.TLabel")
        window.text(description)
        window.text(window.t("page_delivery"))
        window.credentials(fresh=True)

        def apply():
            owner = window.get_credentials()
            window.task(lambda: action(**owner), success)

        window.actions(("apply_pages", apply), ("back", window.pages_update))
        window.password.focus_set()

    def choose():
        if hasattr(window, "choose_update"):
            return window.choose_update(chosen)
        chosen(filedialog.askopenfilename(parent=window.root, title=window.t("choose_pages"),
                                          filetypes=[("SCREEN AXIS", "*.kiosk-update")]))

    def chosen(filename):
        if not filename:
            return
        path = Path(filename)

        def inspect():
            inspection = inspect_package(installation, path)
            rows = recipients(site, inspection)
            targets = list(target_lines(window, inspection, rows)) if rows else []
            return inspection, rows, targets

        def review(result):
            inspection, rows, targets = result
            if rows is not None:
                review_clients(window, path, inspection, rows, targets)
                return
            part = inspection.manifest["parts"]["pages"]
            requires = requirements(window, part) or "—"
            description = window.t("pages_checked").format(
                file=path.name, version=part["version"], space=storage_amount(window, inspection.required_bytes), needs=requires,
            )
            confirm(description, lambda **owner: install_pages(installation, path, inspection, **owner))

        window.task(inspect, review)

    def options(state):
        (current, previous, expected, fallback), plan = state
        window.reset()
        window.text(window.t("pages_update"), "Title.TLabel")
        window.text(window.t("current_pages").format(version=current))
        if fallback:
            window.text(window.t("pages_fallback"))
        if plan:
            window.actions(("rollout_title", lambda: show_status(window, plan)))
        available = not plan or plan["closed"]
        if available:
            window.actions(("choose_pages", choose))
        if previous and available:
            def rollback():
                confirm(window.t("restore_pages").format(version=previous),
                        lambda **owner: rollback_pages(installation, expected, **owner))

            window.actions(("restore_previous", rollback))
        window.actions(("back", window.dashboard))

    def overview():
        with site.app.app_context():
            return summary(installation, details=True), site.server.software.status(get_database())

    window.task(overview, options)
