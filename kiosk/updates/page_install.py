import hashlib
import os
import tempfile
import threading
import uuid
from contextlib import suppress
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from kiosk.features.api.pages import BUNDLED_WEB_VERSION, DOCUMENTS, STYLE, build_pages, metadata, verify_pages
from kiosk.updates.bundle import BUNDLE_FORMAT, Delivery, dependency_order
from kiosk.updates.data import database_path, read_database
from kiosk.updates.desktop_contract import controls_ready, desktop_contract
from kiosk.updates.package import SUFFIX, ensure_space, open_package, trust_keys
from kiosk.updates.platform import file_lock, replace_durable
from kiosk.updates.storage import SHA, TRIAL_ENV, UpdateError, canonical, decode, require, safe_node, valid_id, version_order, write


MAX_PAGE_PACKAGE = 40 * 1024**2
REFRESH_LOCK = threading.Lock()
EMPTY = {"current": None, "previous": None, "highest": BUNDLED_WEB_VERSION}


def checked_selection(selected):
    require(isinstance(selected, dict) and selected.keys() == EMPTY.keys()
            and all(selected[name] is None or valid_id(selected[name], SHA) for name in ("current", "previous"))
            and version_order(selected["highest"]) >= version_order(BUNDLED_WEB_VERSION), "invalid_page_selection")
    return selected


def recovery_record(selected, pending=None):
    state = {"selected": selected, "pending": pending}
    return {**state, "sha256": hashlib.sha256(canonical(state)).hexdigest()}


def read_selection(path, *, recovery=False):
    info = safe_node(path)
    require(info.st_nlink == 1 and info.st_size <= 1024, "invalid_page_selection")
    record = decode(path.read_bytes())
    if not recovery:
        return checked_selection(record)
    require(isinstance(record, dict) and record.keys() == {"selected", "pending", "sha256"}
            and record == recovery_record(record["selected"], record["pending"]), "invalid_page_selection")
    checked_selection(record["selected"])
    if record["pending"] is not None:
        checked_selection(record["pending"])
    return record


def page_state(installation):
    root = installation.state / "pages"
    try:
        safe_node(root)
    except FileNotFoundError:
        return EMPTY.copy()
    current = recovery = None
    damaged = False
    try:
        current = read_selection(root / "current.json")
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError, UpdateError):
        damaged = True
    try:
        recovery = read_selection(root / "selection.json", recovery=True)
    except FileNotFoundError:
        pass
    except (OSError, ValueError, RecursionError, UpdateError):
        damaged = True
    if recovery:
        selected, pending = recovery["selected"], recovery["pending"]
        if pending and current == pending:
            return pending
        highest = max(selected["highest"], (pending or selected)["highest"], key=version_order)
        if current and version_order(current["highest"]) > version_order(highest):
            return current
        if pending and current != selected:
            return {**selected, "highest": highest}
        return selected
    if current:
        return current
    require(not damaged and not any(root.glob("*" + SUFFIX)), "invalid_page_selection")
    return EMPTY.copy()


def save_page_state(installation, selected, *, previous=None):
    root = installation.state / "pages"
    safe_node(root)
    current, recovery = root / "current.json", root / "selection.json"
    for path in (current, recovery):
        if os.path.lexists(path):
            require(safe_node(path).st_nlink == 1 and path.is_file(), "invalid_page_selection")
    checked_selection(selected)
    if previous is None:
        write(current, selected)
        write(recovery, recovery_record(selected))
        return
    checked_selection(previous)
    selected = {**selected, "highest": max(previous["highest"], selected["highest"], key=version_order)}
    try:
        committed = read_selection(current)
    except (OSError, ValueError, RecursionError, UpdateError):
        committed = None
    if committed != previous:
        write(current, previous)
    write(recovery, recovery_record(previous, selected))
    write(current, selected)
    with suppress(OSError):
        write(recovery, recovery_record(selected))


def selection_id(active, selected):
    return active["slot"], selected["current"], selected["previous"], selected["highest"]


def render_reference(version, controls):
    from kiosk.app import create_app

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        app = create_app({
            "BASE_DIR": root, "INSTANCE_DIR": root / "instance", "DATABASE_PATH": root / "instance/kiosk.sqlite",
            "PUBLIC_UPLOAD_DIR": root / "static/uploads", "PRIVATE_UPLOAD_DIR": root / "instance/uploads",
            "STATIC_FOLDER": root / "static", "INSTALL_DIR": None, "DATA_SCHEMA": None, "DEVICE_STORAGE": False,
        })
        return build_pages(app, BytesIO(), version, controls)


def candidate_reference(baseline, version, controls):
    source = BytesIO(baseline)
    files = verify_pages(source, BUNDLED_WEB_VERSION)["files"]
    with ZipFile(source) as archive:
        for name in DOCUMENTS:
            markup = archive.read(name).replace(BUNDLED_WEB_VERSION.encode("ascii"), version.encode("ascii"))
            files[name] = metadata(markup)
    files[STYLE] = metadata(controls)
    return {"version": version, "files": files}


def checked_controls(source, version, app=None, *, baseline=None):
    manifest = verify_pages(source, version)
    with ZipFile(source) as archive:
        controls = archive.read(STYLE)
    require(controls_ready(controls), "incompatible_display_pages")
    desktop_contract(controls)
    if baseline is not None:
        expected = candidate_reference(baseline, version, controls)
    else:
        expected = build_pages(app, BytesIO(), version, controls) if app else render_reference(version, controls)
    require(manifest == expected, "incompatible_display_pages")
    return controls


def read_payload(path):
    require(safe_node(path).st_size <= MAX_PAGE_PACKAGE, "package_too_large")
    with path.open("rb") as source:
        data = source.read(MAX_PAGE_PACKAGE + 1)
    require(len(data) <= MAX_PAGE_PACKAGE, "package_too_large")
    return data


def validate_payload(data, installation, active, *, app=None, expected=None, minimum=BUNDLED_WEB_VERSION):
    with open_package(BytesIO(data), trust_keys(installation), reader=Delivery) as delivery:
        require(delivery.manifest["format"] == BUNDLE_FORMAT and set(delivery.members) == {"pages"},
                "invalid_bundle_parts")
        require(expected is None or delivery.manifest == expected, "page_selection_changed")
        dependency_order(delivery.members, {"server": active["version"], "pages": minimum})
        delivery.transfer()
        version = delivery.members["pages"]["version"]
        with delivery.archive.open("parts/pages") as stream:
            return version, checked_controls(stream, version, app)


def read_release(installation, active, identity, app=None):
    if identity is None:
        return BUNDLED_WEB_VERSION, None
    require(valid_id(identity, SHA), "invalid_page_selection")
    data = read_payload(installation.state / "pages" / (identity + SUFFIX))
    require(hashlib.sha256(data).hexdigest() == identity, "payload_hash_mismatch")
    return validate_payload(data, installation, active, app=app)


def verified_selection(installation, active, selected, pages=None):
    chosen = BUNDLED_WEB_VERSION, None
    if not selected["current"]:
        return chosen
    for identity in (selected["current"], selected["previous"]):
        if not identity:
            continue
        try:
            version, controls = read_release(installation, active, identity, pages.app if pages else None)
            if pages is None:
                return version, identity
            pages.prepare(version, controls)
            if chosen[1] is None:
                chosen = version, identity
        except (OSError, ValueError, UpdateError):
            continue
    return chosen


def authorized_selection(installation, expected, username, password):
    from kiosk.updates.operations import administrator

    require(not installation.intent.exists(), "recovery_required")
    active = installation.active()
    administrator(installation.data(active["slot"]), username, password)
    selected = page_state(installation)
    require(selection_id(active, selected) == expected, "page_selection_changed")
    return active, selected


def install_pages(installation, path, inspection, username, password):
    with file_lock(installation.gate):
        active, selected = authorized_selection(installation, inspection.source, username, password)
        payload = read_payload(path)
        return activate_pages(installation, active, selected, payload, inspection.manifest)


def activate_pages(installation, active, selected, payload, manifest):
    version, _ = validate_payload(payload, installation, active, expected=manifest, minimum=selected["highest"])
    ensure_space(installation.state, len(payload) + 4096)
    root = installation.state / "pages"
    root.mkdir(exist_ok=True)
    safe_node(root)
    if not os.path.lexists(root / "current.json"):
        write(root / "current.json", selected)
    identity = hashlib.sha256(payload).hexdigest()
    pending = root / (uuid.uuid4().hex + ".tmp")
    try:
        with pending.open("xb") as target:
            target.write(payload)
            target.flush()
            os.fsync(target.fileno())
        require(read_payload(pending) == payload, "payload_hash_mismatch")
        replace_durable(pending, root / (identity + SUFFIX))
    finally:
        pending.unlink(missing_ok=True)
    _, previous = verified_selection(installation, active, selected)
    save_page_state(installation, {"current": identity, "previous": previous, "highest": version}, previous=selected)
    return version


def compatible_pages(database, version, device=None):
    rows = database.execute(
        """SELECT s.value FROM settings s JOIN devices d ON s.key='software_pages.' || d.id
           WHERE d.revoked_at IS NULL AND d.mode IN ('kiosk','tv') AND (? IS NULL OR d.id=?)""",
        (device, device),
    )
    require(all(version_order(version) >= version_order(row[0]) for row in rows), "pages_required_by_client")


def rollback_pages(installation, expected, username, password):
    with file_lock(installation.gate):
        active, selected = authorized_selection(installation, expected, username, password)
        require(selected["current"] is not None, "no_previous_pages")
        version, _ = read_release(installation, active, selected["previous"])
        if active["schema"] >= 2:
            with read_database(database_path(installation.data(active["slot"]))) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='devices'").fetchone():
                    compatible_pages(db, version)
        save_page_state(installation, {**selected, "current": selected["previous"], "previous": None}, previous=selected)
        return version


def page_stamp(path):
    try:
        info = safe_node(path)
        return info.st_ino, info.st_size, info.st_mtime_ns
    except (OSError, UpdateError):
        return None


def selection_stamp(installation, selected):
    if not selected["current"]:
        return installation.root, None
    root = installation.state / "pages"
    payloads = tuple((key, page_stamp(root / (key + SUFFIX))) for key in
                     (selected["current"], selected["previous"]) if key)
    return installation.root, payloads, page_stamp(installation.active_path), page_stamp(installation.root / "update-trust.json")


def refresh_pages(installation, pages):
    if installation is None or os.environ.get(TRIAL_ENV):
        return
    with REFRESH_LOCK:
        try:
            selected = page_state(installation)
            marker = selection_stamp(installation, selected)
            if getattr(pages, "_selection", None) == marker:
                return
            active = installation.active() if selected["current"] else None
            pages.active, _ = verified_selection(installation, active, selected, pages)
            pages._selection = marker
        except (OSError, ValueError, UpdateError):
            pages.active = BUNDLED_WEB_VERSION
            pages._selection = None
            return
