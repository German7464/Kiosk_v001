import secrets
import threading
import time
from datetime import datetime, timezone
from uuid import uuid4

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from kiosk.core.request_security import AuthenticationLimiter
from kiosk.features.devices import feeds
from kiosk.features.devices.management import revoke_device
from kiosk.features.devices.registration import LIFETIME, RegistrationError, new_code

from .protocol import SIGNATURE, TransportError, binary, check, encode, public_bytes


WORDS = {
    "en": "apple boat bird moon river bell star book sky cloud sun lion leaf tree bear house "
          "hill sea wind grain pear horse duck rose lamp train watch hand fox bridge lake stone",
    "ru": "яблоко лодка птица луна река звон звезда книга небо туча солнце лев лист дерево медведь дом "
          "гора море ветер зерно груша конь утка роза лампа поезд часы рука лиса мост озеро камень",
    "de": "Apfel Boot Vogel Mond Fluss Glocke Stern Buch Himmel Wolke Sonne Löwe Blatt Baum Bär Haus "
          "Berg Meer Wind Korn Birne Pferd Ente Rose Lampe Zug Uhr Hand Fuchs Brücke See Stein",
}


def agreement(site, parent, key):
    return f"screenaxis-management-v1\n{site}\n{parent}\n{encode(key)}".encode("ascii")


def verified_key(site, parent, public_key, proof):
    try:
        encoded = binary(public_key)
        key = serialization.load_der_public_key(encoded)
        check(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1)
              and encoded == public_bytes(key), "invalid_proof", 401)
        key.verify(binary(proof), agreement(site, parent, encoded), SIGNATURE)
        return encoded
    except (ValueError, InvalidSignature, UnsupportedAlgorithm):
        raise TransportError("invalid_proof", 401) from None


def available(database, key, parent):
    row = database.execute(
        "SELECT id, name, platform, language FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv','kiosk')",
        (parent,),
    ).fetchone()
    check(row, "device_denied", 403)
    check(not database.execute("SELECT 1 FROM devices WHERE public_key=?", (key,)).fetchone(),
          "already_registered", 403)
    check(not database.execute(
        """SELECT 1 FROM devices d JOIN settings s ON s.key='management_parent.' || d.id
           WHERE s.value=? AND d.revoked_at IS NULL""", (parent,),
    ).fetchone(), "already_approved", 403)
    return row


class ManagementPermissions:
    def __init__(self, server):
        self._server = server
        self._requests = {}
        self._lock = threading.Lock()
        self._attempts = AuthenticationLimiter(account_limit=5, source_limit=30, window=LIFETIME)

    def _expire(self):
        now = int(time.time())
        self._requests = {key: item for key, item in self._requests.items()
                          if 0 < item["expires_at"] - now <= LIFETIME}

    def begin(self, database, parent, source, public_key, proof):
        key = verified_key(self._server.server_id, parent, public_key, proof)
        check(key != self._server.public_key, "invalid_public_key", 403)
        row = available(database, key, parent)
        with self._lock:
            self._expire()
            for item in self._requests.values():
                if item["device_id"] == parent:
                    check(item["key"] == key, "already_pending", 403)
                    return self._ticket(item)
            retry = self._attempts.reserve(source, parent)
            if retry:
                raise TransportError("rate_limited", 429, retry)
            check(len(self._requests) < 256, "busy", 429)
            words = " ".join(secrets.SystemRandom().sample(WORDS[row["language"]].split(), 5))
            identifier = uuid4().hex
            item = {"id": identifier, "device_id": parent, "key": key, "words": words,
                    "expires_at": int(time.time()) + LIFETIME}
            if feeds.enabled(database):
                from .protocol import verification

                item["code"] = new_code()
                display_key = database.execute("SELECT public_key FROM devices WHERE id=?", (parent,)).fetchone()[0]
                item["verification"] = verification(self._server._ca, display_key)
                item["server_id"] = self._server.server_id
            self._requests[identifier] = item
            return self._ticket(item)

    @staticmethod
    def _ticket(item):
        data = {"request_id": item["id"], "words": item["words"], "expires_at": item["expires_at"]}
        if "code" in item:
            data.update(code=item["code"][:3] + "-" + item["code"][3:], verification=item["verification"],
                        server_id=item["server_id"])
        return data

    def cancel(self, parent, request_id):
        with self._lock:
            self._expire()
            check(isinstance(request_id, str) and self._requests.get(request_id, {}).get("device_id") == parent,
                  "request_closed", 403)
            del self._requests[request_id]
        return {"cancelled": True}

    def awaiting(self, key):
        with self._lock:
            self._expire()
            return any(value["key"] == key for value in self._requests.values())

    def review(self, *, username, password):
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._server.registration._owner(database, username, password), self._lock:
                self._expire()
                pending = []
                for item in self._requests.values():
                    try:
                        parent = available(database, item["key"], item["device_id"])
                    except TransportError:
                        continue
                    pending.append({**{k: v for k, v in item.items() if k != "key"},
                                    "name": parent["name"], "platform": parent["platform"]})
                current = database.execute(
                    """SELECT d.id,p.id device_id,p.name,p.platform FROM devices d
                       JOIN settings s ON s.key='management_parent.' || d.id
                       JOIN devices p ON p.id=s.value WHERE d.mode='management'
                       AND d.revoked_at IS NULL AND p.revoked_at IS NULL ORDER BY p.name,d.id""",
                )
                return pending, [dict(item) for item in current]

    def pending(self, *, username, password):
        return self.review(username=username, password=password)[0]

    def approve(self, request_id, words, *, username, password):
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._server.registration._owner(database, username, password) as (_, owner), self._lock:
                return self._finish(database, request_id, words, owner)

    def review_code(self, database, code):
        with self._lock:
            self._expire()
            matches = [item for item in self._requests.values() if item.get("code") == code and code]
            if len(matches) != 1:
                return None
            item, = matches
            parent = available(database, item["key"], item["device_id"])
            return dict(item, name=parent["name"], platform=parent["platform"])

    def accept_code(self, database, identifier, words, owner):
        with self._lock:
            return self._finish(database, identifier, words, owner)

    def _finish(self, database, request_id, words, owner):
        self._expire()
        item = self._requests.pop(request_id, None)
        if not item:
            raise RegistrationError("permission_expired")
        if item["words"] != words:
            raise RegistrationError("verification_mismatch")
        parent = available(database, item["key"], item["device_id"])
        identifier = uuid4().hex
        database.execute(
            """INSERT INTO devices(id,name,platform,public_key,mode,language,volume,approved_by,approved_at,
                                   management_allowed) VALUES (?,?,?,?,'management',?,100,?,?,1)""",
            (identifier, parent["name"], parent["platform"], item["key"], parent["language"], owner,
             int(time.time())),
        )
        database.execute(
            "INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)",
            ("management_parent." + identifier, item["device_id"], datetime.now(timezone.utc).isoformat()),
        )
        return identifier


    def deny(self, identifier, *, username, password):
        with self._server.app.app_context():
            database, _ = self._server._checked_database()
            with self._server.registration._owner(database, username, password), self._lock:
                self._expire()
                if self._requests.pop(identifier, None):
                    return
                known = database.execute(
                    """SELECT 1 FROM devices WHERE id=? AND mode='management' AND revoked_at IS NULL
                       AND EXISTS (SELECT 1 FROM settings WHERE key='management_parent.' || devices.id)""", (identifier,),
                )
                if not known.fetchone() or not revoke_device(database, identifier, int(time.time())):
                    raise RegistrationError("permission_expired")
