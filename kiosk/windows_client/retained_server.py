import os
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from kiosk.device_transport.protocol import binary
from kiosk.updates.data import database_path
from kiosk.updates.package import MAX_MANIFEST, validate_keys
from kiosk.updates.storage import (
    BUILD, HEX, SHA, UpdateError, decode, load, require, safe_node, valid_id, version_order, write,
)

from .runtime_package import RELEASE, TRUST, checked_archive, signed_part


ERROR = "retained_server_unverified"
INVALID = (OSError, ValueError, UpdateError, KeyError, TypeError, RecursionError)


def record(path, limit=8192):
    info = safe_node(path)
    require(info.st_size <= limit and info.st_nlink == 1 and path.resolve() == path, ERROR)
    value = load(path)
    require(isinstance(value, dict), ERROR)
    return value


def read_selection(path):
    if not os.path.lexists(path):
        return None
    state = record(path)
    require(state.keys() == {"active", "pending", "error"}
            and (state["active"] is None or valid_id(state["active"], HEX)), ERROR)
    item = state["pending"]
    if item is not None:
        require(isinstance(item, dict) and {"phase", "slot", "source", "attempts", "order", "pages", "review"} <= item.keys()
                and item["phase"] in ("restart", "trial", "delivery") and valid_id(item["slot"], HEX)
                and isinstance(item["order"], list) and "server" in item["order"] and valid_id(item["review"], SHA)
                and type(item["attempts"]) is int and item["attempts"] in (0, 1, 2), ERROR)
    return state


def release(value):
    require(isinstance(value, dict) and value.keys() == {"version", "build", "slot", "schema"}
            and valid_id(value["slot"], HEX) and valid_id(value["build"], BUILD) and value["schema"] == 2, ERROR)
    version_order(value["version"])
    return value


def matches(identity, selected):
    return all(identity[key] == selected[key] for key in ("version", "build"))


def delivered_server(store, program, selected):
    try:
        plan = record(store / "software/plan.json", 2 * MAX_MANIFEST)
        keys = validate_keys(record(program / TRUST, 16384))
        part = signed_part(binary(plan["manifest"]), binary(plan["signature"]), keys, component="server")
    except INVALID:
        return None
    require(version_order(selected["version"]) >= version_order(part["version"]), ERROR)
    return plan if selected["version"] == part["version"] else None


def signed_slot(home, slot, selected, program, delivery, verify_archive):
    folder = home / slot
    safe_node(folder)
    plan = record(folder / "plan.json", 2 * MAX_MANIFEST)
    require(plan["id"] == slot, ERROR)
    if delivery is not None:
        require(all(plan[key] == delivery[key] for key in ("id", "manifest", "signature")), ERROR)
    keys = validate_keys(record(program / TRUST, 16384))
    part = signed_part(binary(plan["manifest"]), binary(plan["signature"]), keys, component="server")
    require(part["version"] == selected["version"], ERROR)
    archive = folder / "runtime.zip"
    require(safe_node(archive).st_nlink == 1 and archive.resolve() == archive, ERROR)
    if verify_archive:
        with checked_archive(archive, folder / "program", part, keys, component="server") as (source, _, _):
            require(matches(decode(source.read(RELEASE)), selected), ERROR)


@dataclass(frozen=True)
class RetainedServer:
    state: dict
    selected: dict | None = None
    missing: Path | None = None

    def confirm(self, launch):
        if self.selected is None:
            return launch
        require(launch.slot == self.state["active"] and matches(record(launch.path.parent / RELEASE), self.selected), ERROR)
        if self.missing:
            path = self.missing
            require(path.parent.resolve() == path.parent and not os.path.lexists(path), ERROR)
            temporary = path.with_name(uuid4().hex)
            try:
                write(temporary, self.state if path.name == "server.json" else self.selected)
                temporary.rename(path)
            finally:
                temporary.unlink(missing_ok=True)
        return launch


def inspect(data, program, *, installing=False):
    home = data / "runtime"
    primary = home / "server.json"
    site = data / "site"
    store = site / "store"
    active, stamp = store / "active.json", site / "display-site.json"
    state = read_selection(primary)
    fresh = {"active": None, "pending": None, "error": None}
    if state is None and not os.path.lexists(site):
        return RetainedServer(fresh)
    require(site.resolve() == site and store.resolve() == store and home.resolve() == home, ERROR)
    saved = [release(record(path)) if os.path.lexists(path) else None for path in (active, stamp)]
    selected = saved[0] or saved[1]
    require(selected is not None, ERROR)
    base = record(program / RELEASE)
    missing = None
    pending = state and state["pending"]
    if pending and pending["phase"] != "delivery":
        selected = release(pending["source"])
        require(all(value and value["slot"] == selected["slot"] for value in saved), ERROR)
        require(pending["phase"] == "trial" or saved[0] == saved[1] == selected, ERROR)
    else:
        require(not pending or pending["slot"] == state["active"], ERROR)
        if None in saved:
            require(state is not None, ERROR)
            missing = active if saved[0] is None else stamp
        else:
            require(saved[0] == saved[1], ERROR)
    delivery = delivered_server(store, program, selected)
    if state is None:
        if matches(base, selected):
            return RetainedServer(fresh, selected)
        require(delivery and valid_id(delivery["id"], HEX), ERROR)
        state = {**fresh, "active": delivery["id"]}
        missing = primary
    if missing:
        database = database_path(store / "slots" / selected["slot"] / "data")
        require(database.resolve() == database and safe_node(database).st_nlink == 1 and database.is_file(), ERROR)
    if state["active"] is None:
        require(matches(base, selected), ERROR)
    else:
        require(version_order(selected["version"]) > version_order(base["version"]), ERROR)
        signed_slot(home, state["active"], selected, program, delivery, installing or bool(missing or pending))
    return RetainedServer(state, selected, missing)


def retained_server(data, program, *, installing=False):
    try:
        return inspect(data, program, installing=installing)
    except INVALID:
        raise UpdateError(ERROR) from None
