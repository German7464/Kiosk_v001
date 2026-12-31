import hashlib

from kiosk.features.devices import display_exit, exit_code
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, canonical, load, safe_node, write

from .identity import protect
from .protocol import TransportError, binary, check, document, encode


class ExitAccess:
    def __init__(self, identity):
        self.identity = identity
        self.lock = identity.path.with_name("exit.lock")
        self.path = identity.path.with_name("exit.dpapi")
        self.role = "exit-" + hashlib.sha256(identity.public_key).hexdigest()

        self.rescue_path = identity.path.with_name("recovery.dpapi")
        self.rescue_role = "recovery-" + self.role
        self.challenge = None
        if self.rescue_path.exists():
            with file_lock(self.lock, timeout=1):
                self.challenge = self._recovery()["challenge"]

    def _recovery(self):
        info = safe_node(self.rescue_path)
        check(info.st_size <= 8192 and info.st_nlink == 1, "profile_unavailable")
        return document(protect(binary(load(self.rescue_path)), self.rescue_role, unlock=True))

    def _store_recovery(self, state):
        write(self.rescue_path, encode(protect(canonical(state), self.rescue_role)))
        self.challenge = state["challenge"]

    def install_recovery(self, key):
        with file_lock(self.lock, timeout=1):
            if self.rescue_path.exists():
                current = self._recovery()
                if current["key"] == key:
                    self.challenge = current["challenge"]
                    return
            self._store_recovery(dict(key=key, challenge=display_exit.challenge(), attempts=0, blocked=0))

    def recover(self, candidate):
        try:
            with file_lock(self.lock, timeout=1):
                state, outcome = display_exit.consume(self._recovery(), candidate)
                self._store_recovery(state)
                return outcome
        except (OSError, KeyError, ValueError, UpdateError, TransportError):
            return "unavailable"

    @property
    def active(self):
        profile = self.identity.record.get("profile")
        return bool(profile and profile["mode"] == "kiosk" and (
            self.identity.record.get("exit_required") or self.path.exists()
        ))

    def _read(self):
        if not self.path.exists():
            return None
        info = safe_node(self.path)
        check(info.st_size <= 8192 and info.st_nlink == 1, "profile_unavailable")
        return document(protect(binary(load(self.path)), self.role, unlock=True))

    def _write(self, state):
        write(self.path, encode(protect(canonical(state), self.role)))

    def receive(self, encoded):
        try:
            grant = document(binary(encoded))
            check(exit_code.valid_grant(grant))
            with file_lock(self.lock, timeout=1):
                current = self._read()
                if not current and self.identity.record.get("exit_required") == grant["id"]:
                    return
                state = exit_code.install(current, grant)
                if current != state:
                    self._write(state)
                if self.identity.record.get("exit_required") != state["id"]:
                    self.identity.save({**self.identity.record, "exit_required": state["id"]})
        except (OSError, ValueError, UpdateError):
            raise TransportError("profile_unavailable") from None

    def receipt(self):
        if self.active:
            try:
                state = self._read()
                if state:
                    return {"id": state["id"], "used": state["used"]}
            except (OSError, ValueError, UpdateError, TransportError):
                return None

    def attempt(self, candidate):
        try:
            with file_lock(self.lock, timeout=1):
                current = self._read()
                state, outcome = exit_code.consume(current, candidate)
                if current != state:
                    self._write(state)
                return outcome
        except (OSError, ValueError, UpdateError, TransportError):
            return "unavailable"
