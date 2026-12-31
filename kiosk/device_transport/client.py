import re
import socket
import ssl
import threading
from dataclasses import dataclass, field
from http.client import HTTPException, HTTPSConnection

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric import ec

from kiosk.core.i18n import SUPPORTED_LANGUAGES
from kiosk.display_cache.manifest import MAX_CHUNK, MAX_MANIFEST
from kiosk.features.devices.exit_code import EXIT_HEADER
from kiosk.features.devices.registration import RegistrationError, display_name
from kiosk.updates.storage import HEX, SHA, VERSION, canonical, valid_id

from .exit_access import ExitAccess
from .identity import Identity
from .management import MANAGEMENT_DOWNLOAD, MANAGEMENT_UPLOAD, RESPONSE_HEADERS, pack, safe_headers, unpack
from .permissions import agreement
from .protocol import (
    SIGNATURE, TLS_NAME, TransportError, binary, check, document, encode, matches, request_bytes, verification,
)


@dataclass(frozen=True)
class ConnectionRequest:
    request_id: str
    name: str
    server_id: str
    expires_at: int
    code: str = field(repr=False)
    verification: str = field(repr=False)


def endpoint(host, port):
    check(isinstance(host, str) and len(host) <= 253 and all(
        re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", name) for name in host.split(".")
    ) and type(port) is int and 1 <= port <= 65535, "invalid_address")
    return {"host": host, "port": port}


def proposed_ca(host, port, timeout):
    probe = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    probe.check_hostname = False
    probe.verify_mode = ssl.CERT_NONE
    probe.minimum_version = ssl.TLSVersion.TLSv1_2
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with probe.wrap_socket(raw, server_hostname=TLS_NAME) as sock:
                chain = sock.get_unverified_chain()
        check(len(chain) == 2 and len(chain[-1]) <= 4096, "server_untrusted")
        ca = x509.load_der_x509_certificate(chain[-1])
        ca.verify_directly_issued_by(ca)
        key = ca.public_key()
        check(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1)
              and ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca, "server_untrusted")
        return chain[-1]
    except (ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm, x509.ExtensionNotFound, ssl.SSLError):
        raise TransportError("server_untrusted") from None
    except OSError:
        raise TransportError("offline") from None


def validate_profile(profile, server_id):
    check(valid_id(profile.get("device_id"), HEX) and profile.get("server_id") == server_id
          and valid_id(profile.get("server_version"), VERSION)
          and profile.get("mode") in ("kiosk", "tv", "management")
          and isinstance(profile.get("name"), str) and 0 < len(profile["name"]) <= 120
          and isinstance(profile.get("language"), str) and profile["language"] in SUPPORTED_LANGUAGES
          and type(profile.get("volume")) is int and 0 <= profile["volume"] <= 100)


class DeviceClient:
    def __init__(self, root, *, create=False, timeout=5):
        self._identity = Identity(root, "client", create)
        self.exit_access = ExitAccess(self._identity)
        self.public_key = self._identity.public_key
        self._nonce = None
        self._timeout = timeout
        self._candidate = self._identity.record.get("connection")
        self._requests = threading.RLock()
        self.software_available = False
        self.feed_protocol = False

    @property
    def profile(self):
        profile = self._identity.record.get("profile")
        return dict(profile) if profile else None

    @property
    def pending(self):
        request = self._identity.record.get("pending")
        if not request:
            return None
        return ConnectionRequest(**{name: request[name] for name in ConnectionRequest.__annotations__})

    def require_unpaired(self):
        check(not self._identity.record.get("revoked"), "revoked_device", 403)
        check(not self.profile, "already_registered")
        check(not self.pending and not self.management_request, "already_pending")

    def _save(self, **changes):
        record = {"private": self._identity.record["private"], **changes}
        if "profile" in changes and self.management_port:
            record["management_port"] = self.management_port
        if "profile" in changes and self._identity.record.get("exit_required"):
            record["exit_required"] = self._identity.record["exit_required"]
        if "profile" in changes and self.retirement_pending:
            record["retirement_pending"] = True
        self._identity.save(record)
        self._candidate = record.get("connection")

    @property
    def management_port(self):
        return self._identity.record.get("management_port", 0)

    def remember_management_port(self, port):
        check(self.profile and self.profile["mode"] == "management", "management_denied", 403)
        check(type(port) is int and 1024 <= port <= 65535, "invalid_port")
        self._identity.save({**self._identity.record, "management_port": port})

    def _request(self, action, body=None, headers=None, length=None):
        peer = self._candidate
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(cadata=binary(peer["ca"]))
        context.verify_flags |= ssl.VERIFY_X509_STRICT
        connection = HTTPSConnection(TLS_NAME, peer["port"], timeout=self._timeout, context=context)
        try:
            with socket.create_connection((peer["host"], peer["port"]), timeout=self._timeout) as raw:
                connection.sock = context.wrap_socket(raw, server_hostname=TLS_NAME)
                connection.request("POST" if body is not None else "GET", "/v1/" + action, body=body,
                                   headers={"Connection": "close", **(headers or {})})
                response = connection.getresponse()
                binary_result = (length is not None or action == "manage") and response.status == 200
                limit = {"manage": MANAGEMENT_DOWNLOAD, "heartbeat": MAX_MANIFEST}.get(action, 8192)
                if binary_result and length is not None:
                    limit = length
                media = "application/octet-stream" if binary_result else "application/json"
                check(response.headers.get_content_type() == media and response.length is not None
                      and 0 <= response.length <= limit and not response.getheader("Content-Encoding")
                      and not response.getheader("Transfer-Encoding"))
                payload = response.read()
                if response.status != 200:
                    error = document(payload).get("error")
                    check(isinstance(error, str) and re.fullmatch(r"[a-z_]{1,64}", error))
                    retry = response.getheader("Retry-After", "")
                    if error == "revoked_device" and response.status == 403 and self.profile:
                        self._save(revoked=True)
                    raise TransportError(error, response.status, int(retry) if re.fullmatch(r"[0-9]{1,5}", retry) else None)
                self.feed_protocol = response.getheader("X-Axis-Feeds") == "1"
                if action != "identity":
                    nonce = response.getheader("X-Axis-Nonce")
                    check(valid_id(nonce, SHA))
                    self._nonce = nonce
                if binary_result:
                    check(length is None or len(payload) == length)
                    return payload
                result = document(payload)
                if action == "heartbeat":
                    self.software_available = response.getheader("X-Axis-Software") == "1"
                    version = response.getheader("X-Axis-Version")
                    check(valid_id(version, VERSION))
                    encoded = response.getheader("X-Axis-Profile")
                    if encoded:
                        try:
                            profile = document(binary(encoded))
                        except ValueError:
                            raise TransportError("invalid_response") from None
                        check(profile.get("server_version") == version and profile.get("mode") in ("kiosk", "tv"))
                        check(result.get("screen", self.profile["mode"]) == profile["mode"], "stale_generation", 409)
                        self._approved(profile)
                    elif version != self.profile["server_version"]:
                        self._save(connection=peer, profile={**self.profile, "server_version": version})
                    recovery = response.getheader("X-Axis-Recovery")
                    if recovery:
                        check(valid_id(recovery,SHA) and result.get("device_id") == self.profile["device_id"]
                              and result.get("server_id") == self.profile["server_id"])
                        self.exit_access.install_recovery(recovery)
                    grant = response.getheader(EXIT_HEADER)
                    if grant:
                        check(result.get("server_id") == self.profile["server_id"]
                              and result.get("device_id") == self.profile["device_id"] and self.profile["mode"] == "kiosk")
                        self.exit_access.receive(grant)
                return result
        except ssl.SSLCertVerificationError:
            raise TransportError("server_untrusted") from None
        except (OSError, HTTPException):
            raise TransportError("offline") from None
        finally:
            connection.close()

    def _identify(self):
        remote = self._request("identity")
        check(valid_id(remote.get("nonce"), SHA) and valid_id(remote.get("server_id"), HEX))
        try:
            remote["name"] = display_name(remote.get("name"))
        except RegistrationError:
            raise TransportError("invalid_response") from None
        check(remote["server_id"] == self._candidate.get("server_id", remote["server_id"]), "wrong_server")
        self._nonce = remote["nonce"]
        return remote

    def _post(self, action, data, length=None):
        with self._requests:
            return self._send(action, data, length)

    def _send(self, action, data, length):
        check(not self._identity.record.get("revoked"), "revoked_device", 403)
        check(self._candidate, "not_registered")
        body = data if action == "manage" else canonical(data)
        media = "application/octet-stream" if action == "manage" else "application/json"
        for attempt in range(2):
            if not self._nonce:
                self._identify()
            nonce, self._nonce = self._nonce, None
            message = request_bytes(self._candidate["server_id"], action, nonce, body)
            headers = {"Content-Type": media, "X-Axis-Key": encode(self.public_key),
                       "X-Axis-Nonce": nonce, "X-Axis-Signature": encode(self._identity.key.sign(message, SIGNATURE))}
            try:
                return self._request(action, body, headers, length)
            except TransportError as error:
                if attempt or error.status != 401 or error.code != "invalid_nonce":
                    raise

    def begin(self, host, port=5443, *, expected_verification=None):
        self.require_unpaired()
        address = endpoint(host, port)
        ca = proposed_ca(host, port, self._timeout)
        comparison = verification(ca, self.public_key)
        if expected_verification is not None:
            check(matches(expected_verification, comparison), "verification_mismatch")
        self._candidate = {**address, "ca": encode(ca)}
        remote = self._identify()
        self._candidate["server_id"] = remote["server_id"]
        return self._begin_request(remote, comparison)

    def renew_request(self):
        ticket = self.pending
        check(ticket, "request_closed")
        try:
            status = self._post("status", {})
        except TransportError as error:
            if error.code != "request_closed" or error.status != 403:
                raise
            return self._begin_request(self._identify(), ticket.verification)
        check(status != {"pending": True}, "approval_pending")
        return self.confirm(ticket.verification)

    def approval_ready(self):
        return self._post("status", {}) != {"pending": True}

    def _begin_request(self, remote, comparison):
        request = self._post("begin", {"platform": "windows"})
        check(valid_id(request.get("request_id"), HEX) and type(request.get("expires_at")) is int
              and isinstance(request.get("code"), str) and re.fullmatch(r"[A-Z2-9]{3}-[A-Z2-9]{3}", request["code"])
              and isinstance(request.get("cancel_token"), str) and len(request["cancel_token"]) == 44)
        check(request.keys() == {"request_id", "expires_at", "code", "cancel_token"})
        request.update(name=remote["name"], server_id=remote["server_id"], verification=comparison)
        self._save(connection=self._candidate, pending=request)
        return self.pending

    def _approved(self, profile):
        validate_profile(profile, self._candidate["server_id"])
        if self.profile:
            check(self.profile["device_id"] == profile["device_id"], "wrong_device")
        profile.update(host=self._candidate["host"], port=self._candidate["port"])
        if self.profile != profile:
            self._save(connection=self._candidate, profile=profile)
        return self.profile

    def bind_local(self, ca, port, profile):
        self.require_unpaired()
        self._candidate = {**endpoint("127.0.0.1", port), "ca": encode(ca), "server_id": profile["server_id"]}
        self._approved(profile)

    @property
    def management_request(self):
        return self._identity.record.get("management_request")

    @property
    def revoked(self):
        return bool(self._identity.record.get("revoked"))

    def request_management(self, display):
        self.require_unpaired()
        parent = display.profile
        check(parent and parent["mode"] in ("tv", "kiosk"), "display_registration_required")
        message = agreement(parent["server_id"], parent["device_id"], self.public_key)
        ticket = display._post("request-management", {"public_key": encode(self.public_key),
                                                       "proof": encode(self._identity.key.sign(message, SIGNATURE))})
        check(valid_id(ticket.get("request_id"), HEX) and type(ticket.get("expires_at")) is int
              and isinstance(ticket.get("words"), str) and len(ticket["words"].split()) == 5)
        ticket["parent_device_id"] = parent["device_id"]
        self._save(connection=display._candidate.copy(), management_request=ticket)
        return ticket

    def cancel_management(self, display):
        ticket = self.management_request
        check(ticket and display.profile and display.profile["device_id"] == ticket["parent_device_id"],
              "permission_expired")
        try:
            display._post("cancel-management", {"request_id": ticket["request_id"]})
        except TransportError as error:
            if error.code != "request_closed":
                raise
            try:
                status = self._status()
            except TransportError as closed:
                if closed.code != "request_closed":
                    raise
            else:
                check(status.get("pending"), "already_approved", 403)
        self._save()

    def confirm_management(self, words):
        ticket = self.management_request
        check(ticket and ticket["words"] == words, "verification_mismatch")
        try:
            profile = self._status()
        except TransportError as error:
            if error.code != "request_closed":
                raise
            self._save()
            raise TransportError("permission_expired", 403) from None
        check(profile != {"pending": True}, "approval_pending")
        check(profile.get("mode") == "management" and profile.get("parent_device_id") == ticket["parent_device_id"],
              "management_denied")
        return self._approved(profile)

    def _status(self):
        try:
            return self._post("status", {})
        except TransportError as error:
            if error.status == 403 and self.pending:
                if error.code == "request_closed":
                    self._save()
                elif error.code == "revoked_device":
                    self._save(revoked=True)
            raise

    def status(self):
        profile = self._status()
        if profile == {"pending": True}:
            return None
        check(self.profile, "verification_required")
        return self._approved(profile)

    def confirm(self, verification):
        check(self.pending and matches(verification, self.pending.verification), "verification_mismatch")
        profile = self._status()
        check(profile != {"pending": True}, "approval_pending")
        check(profile.get("mode") in ("kiosk", "tv", "management"), "device_denied")
        return self._approved(profile)

    def accept_invitation(self, invitation, verification):
        check(self.pending and matches(verification, self.pending.verification), "verification_mismatch")
        data = {"request_id": self.pending.request_id, "invitation": invitation}
        try:
            profile = self._post("invitation", data)
        except TransportError as error:
            if error.code == "request_closed":
                return self.confirm(verification)
            raise
        check(profile.get("mode") in ("kiosk", "tv"), "device_denied")
        return self._approved(profile)

    def cancel(self):
        check(self.pending, "request_closed")
        ticket = self._identity.record["pending"]
        try:
            result = self._post("cancel", {"request_id": ticket["request_id"], "cancel_token": ticket["cancel_token"]})
        except TransportError as error:
            if error.code != "request_closed" or error.status != 403:
                raise
            status = self._status()
            if status == {"pending": True}:
                raise
            validate_profile(status, ticket["server_id"])
            check(status["mode"] in ("kiosk", "tv"), "device_denied")
            raise TransportError("already_approved", 403) from None
        check(result == {"cancelled": True})
        self._save()

    def relocate(self, host, port=5443):
        with self._requests:
            check(self.profile, "not_registered")
            original = self._candidate
            self._candidate = {**original, **endpoint(host, port)}
            try:
                self._identify()
                return self.status()
            finally:
                self._candidate = self._identity.record.get("connection")

    def request_switch(self, ticket):
        check(self.profile and self.profile["mode"] in ("tv", "kiosk"), "display_registration_required")
        check(ticket.server_id != self.profile["server_id"], "same_site")
        result = self._post("request-switch", {"destination_id": ticket.server_id, "name": ticket.name,
                                               "verification": ticket.verification, "request_id": ticket.request_id})
        check(valid_id(result.get("switch_id"), HEX) and type(result.get("expires_at")) is int)
        return result

    def confirm_switch(self, switch_id, ticket):
        result = self._post("confirm-switch", {"switch_id": switch_id})
        check(result.get("approved") is True and result.get("destination_id") == ticket.server_id
              and result.get("request_id") == ticket.request_id and result.get("verification") == ticket.verification,
              "verification_mismatch")

    def cancel_switch(self, switch_id):
        check(self._post("cancel-switch", {"switch_id": switch_id}) == {"cancelled": True})

    def retire_switch(self, switch_id):
        check(self._post("retire-switch", {"switch_id": switch_id}) == {"retired": True})
        self._save(revoked=True)

    @property
    def retirement_pending(self):
        return bool(self._identity.record.get("retirement_pending"))

    def mark_retirement(self, pending):
        check(self.profile and self.profile["mode"] in ("tv", "kiosk"), "display_registration_required")
        self._identity.save({**self._identity.record, "retirement_pending": bool(pending)})

    def heartbeat(self, generation=None, *, report=None):
        check(not self.revoked, "revoked_device", 403)
        check(self.profile, "not_registered")
        data = {"generation": generation}
        if not self._nonce:
            self._identify()
        if self.feed_protocol:
            data["feed_model"] = "group-feeds-v1"
        if report is not None:
            data["report"] = report
        receipt = self.exit_access.receipt()
        if receipt:
            data["exit_code"] = receipt
        result = self._post("heartbeat", data)
        check(result.get("server_id") == self.profile["server_id"] and
              result.get("device_id") == self.profile["device_id"], "wrong_device")
        if result.get("unchanged"):
            check(generation is not None and result.get("generation") == generation)
        return result

    def exit_display(self, username, password):
        check(self.profile and self.profile["mode"] in ("tv","kiosk"), "not_registered")
        try:
            return self._post("display-exit", {"username":username, "password":password})["result"]
        except TransportError:
            return "unavailable"

    def software(self, version, pages, *, report=None):
        check(self.profile, "not_registered")
        return self._post("software", {"version": version, "pages": pages, "report": report})

    def software_chunk(self, operation, offset, length):
        check(self.profile, "not_registered")
        check(type(length) is int and 0 < length <= MAX_CHUNK, "invalid_range")
        return self._post("software-chunk", {"id": operation, "offset": offset, "length": length}, length)

    def fetch(self, generation, sha256, offset, length):
        check(not self.revoked, "revoked_device", 403)
        check(self.profile, "not_registered")
        check(type(length) is int and 0 < length <= MAX_CHUNK, "invalid_range")
        return self._post("fetch", {"generation": generation, "sha256": sha256, "offset": offset,
                                    "length": length}, length)

    def management_reader(self):
        from copy import copy

        check(self.profile and self.profile["mode"] == "management", "management_denied", 403)
        reader = copy(self)
        reader._nonce = None
        reader._requests = threading.RLock()
        return reader

    def manage(self, session, method, path, query="", headers=None, body=b""):
        check(self.profile and self.profile["mode"] == "management", "management_denied", 403)
        data = pack({"session": session, "method": method, "path": path, "query": query,
                     "headers": headers or {}}, body)
        check(len(data) <= MANAGEMENT_UPLOAD, "request_too_large", 413)
        metadata, payload = unpack(self._post("manage", data))
        check(metadata.keys() == {"status", "headers"} and type(metadata["status"]) is int
              and 200 <= metadata["status"] <= 599 and safe_headers(metadata["headers"], RESPONSE_HEADERS))
        return metadata["status"], metadata["headers"], payload
