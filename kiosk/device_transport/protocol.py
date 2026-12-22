import base64
import hashlib
import hmac
import secrets
import threading
import time
from collections import OrderedDict

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from kiosk.updates.storage import UpdateError, decode


TLS_NAME = "screenaxis.local"
MAX_REQUEST = 8192
SIGNATURE = ec.ECDSA(hashes.SHA256())


class TransportError(Exception):
    def __init__(self, code, status=0, retry_after=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.retry_after = retry_after


def check(condition, reason="invalid_response", status=0):
    if not condition:
        raise TransportError(reason, status)


def encode(value):
    return base64.b64encode(value).decode("ascii")


def binary(text):
    if not isinstance(text, str):
        raise ValueError("invalid_binary")
    return base64.b64decode(text, validate=True)


def document(data, status=0):
    try:
        value = decode(data.decode("utf-8"))
        if isinstance(value, dict):
            return value
    except (ValueError, RecursionError, UpdateError):
        pass
    raise TransportError("invalid_request" if status else "invalid_response", status)


def public_bytes(key):
    return key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def verification(certificate, device):
    return hashlib.sha256(certificate + device).hexdigest()[:24]


def matches(value, expected):
    return isinstance(value, str) and value.isascii() and hmac.compare_digest(
        value.replace(" ", "").lower(), expected,
    )


def request_bytes(server_id, action, nonce, body):
    return f"screenaxis-v1\n{server_id}\n{action}\n{nonce}\n".encode("ascii") + body


class Challenges:
    def __init__(self):
        self.lock = threading.Lock()
        self.tokens = OrderedDict()

    def issue(self, key=None):
        nonce = secrets.token_hex(32)
        with self.lock:
            now = time.monotonic()
            while self.tokens and (len(self.tokens) >= 4096 or next(iter(self.tokens.values()))[0] <= now):
                self.tokens.popitem(last=False)
            self.tokens[nonce] = (now + 90, key)
        return nonce

    def consume(self, headers, server_id, action, body):
        nonce = headers.get("X-Axis-Nonce", "")
        with self.lock:
            expires, device = self.tokens.pop(nonce, (0, None))
        check(time.monotonic() < expires, "invalid_nonce", 401)
        try:
            encoded = binary(headers.get("X-Axis-Key"))
            check(device is None or device == encoded, "invalid_proof", 401)
            key = serialization.load_der_public_key(encoded)
            check(isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1)
                  and encoded == public_bytes(key), "invalid_proof", 401)
            signature = binary(headers.get("X-Axis-Signature"))
            key.verify(signature, request_bytes(server_id, action, nonce, body), SIGNATURE)
            return encoded
        except (ValueError, InvalidSignature, UnsupportedAlgorithm):
            raise TransportError("invalid_proof", 401) from None
