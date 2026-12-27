import tkinter as tk
from collections import Counter
from tkinter import ttk

from kiosk.database import get_database
from kiosk.device_transport.rollout import participants
from kiosk.features.devices.receipts import screen_statuses
from kiosk.updates.storage import require, version_order

from .site_network import LOOPBACK


def details(window, lines, height=6):
    if hasattr(window, "details"):
        return window.details(lines)
    frame = ttk.Frame(window.body)
    frame.grid(row=window.row, column=0, columnspan=2, sticky="ew", pady=4)
    window.row += 1
    field = tk.Text(frame, height=height, width=48, font=("Segoe UI", 10), wrap="word", padx=8, pady=4,
                    relief="flat", foreground="#17273c", highlightthickness=1, highlightcolor="#1451a1")
    scroll = ttk.Scrollbar(frame, command=field.yview)
    field.configure(yscrollcommand=scroll.set)
    scroll.pack(side="right", fill="y")
    field.pack(side="left", fill="x", expand=True)
    field.insert("1.0", "\n".join(lines))
    field.configure(state="disabled")
    field.bind("<Tab>", lambda event: (event.widget.tk_focusNext().focus_set(), "break")[1])


def recipients(site, inspection):
    if inspection.pages_only:
        return None
    require("pages" not in inspection.order or inspection.page_enclosed, "page_envelope_required")
    with site.app.app_context():
        rows = participants(get_database(), inspection.order, site.server.software.local_device)
        require(rows or "server" in inspection.order, "no_eligible_devices")
        return rows


def part_name(window, name):
    if name in ("android", "windows"):
        return name.capitalize()
    return window.t({"server": "connection", "pages": "software_pages"}[name])


def requirements(window, part):
    return ", ".join(f"{part_name(window, key)} ≥ {value}" for key, value in part["requires"].items())


def storage_amount(window, size):
    if size < 1024 ** 2:
        return window.t("size_kb").format(size=(size + 1023) // 1024)
    return window.t("size_mb").format(size=(size + 1024 ** 2 - 1) // 1024 ** 2)


def device_labels(rows):
    counts = Counter(row["name"].casefold() for row in rows.values())
    return {key: row["name"] + (f" · {key[:8]}" if counts[row["name"].casefold()] > 1 else "")
            for key, row in rows.items()}


def target_lines(window, inspection, rows):
    site = window.desktop.site
    with site.app.app_context():
        database = get_database()
        status = {item["id"]: item for item in screen_statuses(database)}
        prior = site.server.software.status(database) or {"devices": {}}
    names = device_labels(rows)
    for key, item in rows.items():
        name = item["part"]
        last = prior["devices"].get(key, {})
        version = last.get("version") if last.get("part") == name else None
        values = [names[key], part_name(window, name)]
        if version:
            values.append(version)
            if version_order(version) >= version_order(inspection.manifest["parts"][name]["version"]):
                values.append(window.t("rollout_current"))
        if not status.get(key, {}).get("online") and last.get("offline", True):
            values.append(window.t("rollout_offline"))
        yield " · ".join(values)


def review_clients(window, path, inspection, rows, targets):
    site = window.desktop.site
    service = site.server.software
    window.reset()
    window.text(window.t("rollout_title"), "Title.TLabel")
    window.text(window.t("rollout_review").format(space=storage_amount(window, inspection.required_bytes), count=len(rows)))
    lines = [path.name]
    for name in inspection.order:
        part = inspection.manifest["parts"][name]
        needs = requirements(window, part)
        line = f'{part_name(window, name)} {part["version"]} · {storage_amount(window, part["size"])}'
        lines.append(line + (f" · {needs}" if needs else ""))
    lines.extend(targets)
    details(window, lines, 5)
    restarting = "server" in inspection.order
    window.text(window.t("server_restart" if restarting else "rollout_first"))
    if restarting and site.address and site.address[0] != LOOPBACK:
        window.text(window.t("network_private"))
    window.credentials(fresh=True)

    def start():
        owner = window.get_credentials()

        def apply():
            with site.app.app_context():
                db = get_database()
                if restarting:
                    from .site_update import ServerRuntime

                    require(not window.desktop.window("editor"), "close_editor")
                    runtime = ServerRuntime(window.desktop.program)
                    runtime.stage_site(service, db, path, inspection, rows, **owner)
                    return runtime
                service.begin(db, path, inspection, expected=rows, **owner)
                return service.status(db)

        def applied(plan):
            if restarting:
                from .software_panel import restart_updated

                restart_updated(window, plan)
            else:
                show_status(window, plan)

        window.task(apply, applied)

    window.actions(("apply_pages", start), ("back", window.pages_update))
    window.password.focus_set()


def status_lines(window, plan):
    if "server" in plan["parts"]:
        yield f'SCREEN AXIS {plan["parts"]["server"]["version"]} · {window.t("rollout_launched")}'
    if "pages" in plan["parts"]:
        yield window.t("pages_installed").format(version=plan["parts"]["pages"]["version"])
    names = device_labels(plan["devices"])
    for identifier, item in plan["devices"].items():
        part = plan["parts"][item["part"]]
        state = item["state"]
        message = window.t("rollout_" + state)
        if state == "downloading":
            message += f' · {int(100 * item["received"] / max(1, part["size"]))}%'
        if state == "error":
            reason = item["reason"]
            if reason in {"low_space", "software_storage", "software_damaged", "software_compatibility", "software_rollback",
                          "software_path", "rollout_file_error", "permission_denied"}:
                message = window.t(reason)
        if item["offline"] and state not in {"revoked", "launched", "current"}:
            message = window.t("rollout_offline") + " · " + message
        yield f'{names[identifier]} · {part_name(window, item["part"])} {part["version"]}\n{message}'


def show_status(window, plan):
    site = window.desktop.site
    service = site.server.software

    def refresh():
        with site.app.app_context():
            return service.status(get_database())

    def render(value):
        show_status(window, value)

    def confirm(action, caption):
        window.reset()
        window.text(window.t(caption), "Title.TLabel")
        if action == "close":
            window.text(window.t("rollout_confirm_close"))
        details(window, status_lines(window, plan))
        window.credentials(fresh=True)

        def submit():
            owner = window.get_credentials()

            def change():
                with site.app.app_context():
                    db = get_database()
                    service.control(db, plan["id"], action, **owner)
                    return service.status(db)

            window.task(change, render)

        window.actions((caption, submit), ("back", lambda: render(plan)))
        window.password.focus_set()

    window.reset()
    state = "closed" if plan["closed"] else "paused" if plan["paused"] else "running"
    window.text(window.t("rollout_" + state), "Title.TLabel")
    details(window, status_lines(window, plan), 9)
    if not plan["closed"]:
        action = "resume" if plan["paused"] else "pause"
        label = "software_" + action
        window.actions(("rollout_refresh", lambda: window.task(refresh, render)),
                       (label, lambda: confirm(action, label)),
                       ("rollout_close", lambda: confirm("close", "rollout_close")))
    window.actions(("back", window.pages_update))
