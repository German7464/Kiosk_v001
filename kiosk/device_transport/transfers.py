import hmac
import threading
import time
from uuid import uuid4

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.features.devices.management import revoke_device
from kiosk.features.devices.registration import LIFETIME, display_name
from kiosk.updates.storage import HEX, valid_id

from .protocol import TransportError, check, matches


def active_display(database, device):
    row = database.execute(
        "SELECT id, name, platform FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv', 'kiosk')",
        (device,),
    ).fetchone()
    check(row, "device_denied", 403)
    return row


class Transfers:
    def __init__(self, server):
        self._server = server
        self._items = {}
        self._lock = threading.Lock()
        self._attempts = AuthenticationLimiter(account_limit=5, source_limit=30, window=LIFETIME)

    def _expire(self):
        now = int(time.time())
        self._items = {key: value for key, value in self._items.items()
                       if 0 < value["expires_at"] - now <= LIFETIME}

    def _current(self, device, switch_id):
        self._expire()
        item = self._items.get(switch_id) if valid_id(switch_id, HEX) else None
        check(item and item["device_id"] == device, "switch_closed", 403)
        return item

    def begin(self, database, device, source, *, destination_id, name, verification, request_id):
        check(valid_id(destination_id, HEX) and valid_id(request_id, HEX)
              and isinstance(verification, str) and len(verification) == 24
              and all(value in "abcdef0123456789" for value in verification), "invalid_request", 400)
        check(destination_id != self._server.server_id, "same_site", 400)
        active_display(database, device)
        destination = {"name": display_name(name), "destination_id": destination_id,
                       "request_id": request_id, "verification": verification}
        with self._lock:
            self._expire()
            for entry in self._items.values():
                if entry["device_id"] == device:
                    check(entry["destination"] == destination, "switch_in_progress", 409)
                    return self._ticket(entry)
            retry = self._attempts.reserve(source, device)
            if retry:
                raise TransportError("rate_limited", 429, retry)
            check(len(self._items) < 256, "busy", 429)
            switch_id = uuid4().hex
            entry = {"switch_id": switch_id, "device_id": device, "destination": destination,
                     "expires_at": int(time.time()) + LIFETIME, "approved": False, "confirmed": False}
            self._items[switch_id] = entry
            return self._ticket(entry)

    @staticmethod
    def _ticket(entry):
        return {"switch_id": entry["switch_id"], "expires_at": entry["expires_at"]}

    def pending(self, *, username, password):
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._server.registration._owner(database, username, password), self._lock:
                self._expire()
                pending = []
                for item in self._items.values():
                    if item["approved"]:
                        continue
                    try:
                        display = active_display(database, item["device_id"])
                    except TransportError:
                        continue
                    pending.append({**self._ticket(item), **item["destination"], "device_id": display["id"],
                                    "display_name": display["name"], "platform": display["platform"]})
                return pending

    def review(self, switch_id, verification, *, username, password, approve):
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._server.registration._owner(database, username, password), self._lock:
                self._expire()
                entry = self._items.get(switch_id)
                check(entry and not entry["approved"], "switch_closed", 403)
                if approve is False:
                    del self._items[switch_id]
                    return
                check(approve is True and matches(verification, entry["destination"]["verification"]),
                      "verification_mismatch")
                active_display(database, entry["device_id"])
                entry["credentials"] = self._server.registration.owner_stamp(database)
                entry["approved"] = True

    def finish(self, database, device, *, action, switch_id):
        with database:
            database.execute("BEGIN IMMEDIATE")
            active_display(database, device)
            with self._lock:
                item = self._current(device, switch_id)
                if action == "cancel-switch":
                    del self._items[switch_id]
                    return {"cancelled": True}
                check(item["approved"], "switch_pending", 403)
                check(hmac.compare_digest(self._server.registration.owner_stamp(database), item["credentials"]),
                      "switch_closed", 403)
                if action == "confirm-switch":
                    item["confirmed"] = True
                    proof = {key: item["destination"][key] for key in ("destination_id", "verification", "request_id")}
                    return {"approved": True, **proof}
                check(action == "retire-switch" and item["confirmed"], "switch_pending", 403)
                check(revoke_device(database, device, int(time.time())), "device_denied", 403)
                del self._items[switch_id]
                return {"retired": True}
