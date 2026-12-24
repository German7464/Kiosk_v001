import base64
import hashlib
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zipfile import ZipFile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from tools import build_backup_check as builder
from tools.backup_check.local import NAMES


def fixture(role, secret):
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "SCREEN AXIS")])
    now = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now).not_valid_after(now + timedelta(days=10000))
            .sign(key, hashes.SHA384()))
    alias = builder.android_key.ALIAS.encode() if role == "A" else None
    def seal(value):
        return pkcs12.serialize_key_and_certificates(alias, key, cert, None, serialization.BestAvailableEncryption(value))
    return cert, seal(secret), seal


def sample(label):
    return b" " + hashlib.sha256(label).hexdigest().encode() * 2 + b"  "


def pair():
    first = sample(b"ScreenAxis isolated trial")
    a, phone, _ = fixture("A", first)
    w, pc, seal = fixture("W", first)
    modulus = w.public_key().public_numbers().n.to_bytes(384, "big")
    values = {"certificate_sha256": a.fingerprint(hashes.SHA256()).hex(),
              "windows_cert": w.fingerprint(hashes.SHA256()).hex(), "windows_modulus_sha256": builder.sha(modulus),
              "modulus": base64.b64encode(modulus).decode("ascii"), "exponent": "AQAB",
              "from": a.not_valid_before_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "to": a.not_valid_after_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
              "alias": builder.android_key.ALIAS, "android": "org.screenaxis.client",
              "android_file": builder.sha(phone), "windows_file": builder.sha(pc)}
    damaged = bytearray(pc)
    damaged[len(pc) // 2] ^= 1
    return values, {"Пара/Android/" + NAMES["A"]: phone, "Пара/Windows/" + NAMES["W"]: pc,
                    "Wrong/" + NAMES["W"]: seal(sample(b"ScreenAxis isolated second")),
                    "Damaged/" + NAMES["W"]: bytes(damaged)}


if __name__ == "__main__":
    refs, data = pair()
    archive, checksum = builder.build(refs)
    destination = builder.WORK / ("Fixtures-" + uuid4().hex[:8] + ".zip")
    with ZipFile(destination, "x") as package:
        for path, content in data.items():
            package.writestr("Проверка копий/" + path, content)
    print("LAB", archive, checksum, "\nTEST", destination)
