import hmac
import secrets
import threading
import time
from dataclasses import dataclass, field

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.features.devices.registration import (
    LIFETIME, MAX_ATTEMPTS, RegistrationError, device_settings, new_code, normalize_code, require,
)
from kiosk.updates.storage import HEX, valid_id

from .protocol import TransportError, check, matches, verification


@dataclass(frozen=True)
class Invitation:
    request_id: str
    expires_at: int
    code: str = field(repr=False)
    token: str = field(repr=False)


class Enrollment:
    def __init__(self, server):
        self._server = server
        self._registration = server.registration
        self._lock = threading.Lock()
        self._invitations = {}
        self._reviews = {}
        self._attempts = AuthenticationLimiter(account_limit=MAX_ATTEMPTS, source_limit=30, window=LIFETIME)

    def _expire(self):
        now = int(time.time())
        for records in (self._invitations, self._reviews):
            for key, item in list(records.items()):
                if not 0 < item["expires_at"] - now <= LIFETIME:
                    del records[key]

    def _limit(self, source, selector):
        wait = self._attempts.reserve(source, selector)
        if wait:
            raise TransportError("rate_limited", 429, wait)

    def issue(self, request_id, *, verification, username, password, name, mode, language, volume):
        settings = device_settings(name, mode, language, volume)
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._registration._owner(database, username, password) as (_, owner), self._lock:
                self._expire()
                row = self._registration.open_request(database, request_id)
                require(matches(verification, self._server._verification(database, request_id)), "verification_mismatch")
                require(len(self._invitations) < 256, "rate_limited")
                code = new_code()
                token = secrets.token_hex(16)
                self._invitations[request_id] = {
                    "token": token, "owner": owner, "settings": settings, "expires_at": row["expires_at"],
                    "digest": self._registration._digest(b"invitation", code),
                    "credentials": self._registration.owner_stamp(database),
                }
                return Invitation(request_id, row["expires_at"], code[:3] + "-" + code[3:], token)

    def pending_screens(self, database):
        now = int(time.time())
        return [dict(id=key, platform=platform, verification=verification(self._server._ca, public),
                     expires=expires) for key, platform, public, expires in database.execute(
            """SELECT id,platform,public_key,expires_at FROM pairing_requests
               WHERE created_at<=? AND expires_at>? AND status='pending' ORDER BY created_at""", (now, now))]

    def issue_for_screen(self, database, actor, identifier, comparison, **preferences):
        actor.check(database, admin=True)
        group = preferences.pop("group", 0)
        settings = device_settings(**preferences)
        row = self._registration.open_request(database, identifier)
        require(matches(comparison, verification(self._server._ca, row["public_key"])), "verification_mismatch")
        with self._lock:
            self._expire()
            require(len(self._invitations) < 256, "rate_limited")
            code, token = new_code(), secrets.token_hex(16)
            self._invitations[identifier] = {
                "token": token, "group": group, "owner": actor.user, "settings": settings, "expires_at": row["expires_at"],
                "digest": self._registration._digest(b"invitation", code),
                "credentials": self._registration.owner_stamp(database), "issuer": actor.device,
                "password_stamp": database.execute("SELECT password_hash FROM users WHERE id=?", (actor.user,)).fetchone()[0],
            }
            return Invitation(identifier, row["expires_at"], code[:3] + "-" + code[3:], token)

    def cancel(self, invitation):
        with self._lock:
            self._expire()
            entry = self._invitations.get(invitation.request_id)
            if entry and matches(invitation.token, entry["token"]):
                del self._invitations[invitation.request_id]

    def redeem(self, database, key, source, *, request_id, invitation):
        check(valid_id(request_id, HEX), "invalid_request", 400)
        self._limit(source, key.hex())
        with database:
            database.execute("BEGIN IMMEDIATE")
            row = self._registration.open_request(database, request_id)
            require(row["public_key"] == key, "request_closed")
            with self._lock:
                self._expire()
                item = self._invitations.get(request_id)
                require(item, "invalid_code")
                require(hmac.compare_digest(self._registration.owner_stamp(database), item["credentials"]),
                        "invalid_code")
                if "issuer" in item:
                    from kiosk.features.devices import feeds
                    from kiosk.features.devices.management import approved_management

                    require(approved_management(database, item["issuer"]) and
                            feeds.role(database, item["owner"]) in ("admin", "system") and
                            database.execute("SELECT 1 FROM users WHERE id=? AND password_hash=?",
                                             (item["owner"], item["password_stamp"])).fetchone(), "invalid_code")
                digest = self._registration._digest(b"invitation", normalize_code(invitation))
                if hmac.compare_digest(item["digest"], digest):
                    group = item.get("group", 0)
                    if group:
                        require(feeds.workspace(database) and database.execute(
                            "SELECT 1 FROM device_groups WHERE id=?", (group,)).fetchone(), "request_closed")
                    device = self._registration.finish_request(database, row, item["owner"], **item["settings"])
                    if group:
                        feeds.move_screen(database, device, group)
                    del self._invitations[request_id]
                    return
                self._registration.reject_code(database, request_id)
        raise RegistrationError("invalid_code")

    def reserve_review(self, source, binding):
        require(not self._attempts.reserve(source, binding[0]), "rate_limited")

    def review(self, database, binding, code, qr=None):
        if qr is not None:
            require(not code and qr["server_id"] == self._server.server_id, "verification_mismatch")
            code = qr["code"]
        digest = self._registration._digest(b"code", normalize_code(code))
        now = int(time.time())
        row = database.execute(
            """SELECT * FROM pairing_requests WHERE code_digest=? AND status='pending'
               AND created_at<=? AND expires_at>?""", (digest, now, now),
        ).fetchone()
        companion = None
        if not row and len(binding) == 4 and binding[3]:
            companion = self._server.management.review_code(database, normalize_code(code))
        row = row or companion
        require(row, "invalid_code")
        proof = companion["verification"] if companion else verification(self._server._ca, row["public_key"])
        if qr:
            require(qr["request_id"] == row["id"] and matches(qr["verification"], proof), "verification_mismatch")
        with self._lock:
            self._expire()
            require(len(self._reviews) < 256, "rate_limited")
            token = secrets.token_hex(16)
            self._reviews[token] = {"id": row["id"], "binding": tuple(binding), "expires_at": row["expires_at"],
                                    "verification": proof, "companion": companion}
        return {"token": token, "platform": row["platform"], "verification": proof,
                "words": companion and companion["words"], "parent": companion and companion["name"]}

    def approve(self, database, binding, owner, token, *, name, language, mode, volume):
        workstation = len(binding) == 4 and binding[3] is True
        settings = device_settings(name, mode, language, volume, local=workstation)
        with self._lock:
            self._expire()
            item = self._reviews.get(token)
            require(item and item["binding"] == tuple(binding), "request_closed")
            if item.get("companion"):
                require(workstation, "request_closed")
                companion = item["companion"]
                del self._reviews[token]
                return self._server.management.accept_code(database, item["id"], companion["words"], owner)
            row = self._registration.open_request(database, item["id"])
            require(matches(item["verification"], verification(self._server._ca, row["public_key"])),
                    "verification_mismatch")
            device = self._registration.finish_request(database, row, owner, workstation=workstation, **settings)
            del self._reviews[token]
            return device
