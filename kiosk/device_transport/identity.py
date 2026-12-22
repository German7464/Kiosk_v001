import ctypes
import os
import secrets
import ssl
import tempfile
from ctypes import wintypes as wt
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cheroot.ssl.builtin import BuiltinSSLAdapter
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from kiosk.updates.platform import file_lock, private_directory
from kiosk.updates.storage import UpdateError, canonical, decode, load, safe_node, write

from .protocol import TLS_NAME, TransportError, binary, check, encode, public_bytes


class Blob(ctypes.Structure):
    _fields_ = [("length", wt.DWORD), ("data", wt.LPVOID)]


def machine_binding():
    import winreg

    access = winreg.KEY_READ | winreg.KEY_WOW64_64KEY
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0, access) as key:
        guid = winreg.QueryValueEx(key, "MachineGuid")[0]
        check(isinstance(guid, str) and len(guid) >= 32, "profile_unavailable")
        return guid.encode("ascii")


def protect(data, role, *, unlock=False):
    from kiosk.updates.platform import bind, local_free

    name = "CryptUnprotectData" if unlock else "CryptProtectData"
    pointer = ctypes.POINTER(Blob)
    operation = bind(ctypes.WinDLL("crypt32", use_last_error=True), name, wt.BOOL,
                     pointer, wt.LPVOID, pointer, wt.LPVOID, wt.LPVOID, wt.DWORD, pointer)
    entropy = b"SCREEN AXIS:" + role.encode("ascii") + b":" + machine_binding()
    source = Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data), wt.LPVOID))
    binding = Blob(len(entropy), ctypes.cast(ctypes.create_string_buffer(entropy), wt.LPVOID))
    result = Blob()
    if not operation(source, None, binding, None, None, 1, result):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(result.data, result.length)
    finally:
        ctypes.memset(result.data, 0, result.length)
        local_free(result.data)


def issue_certificate(key, *, issuer=None, signer=None):
    now = datetime.now(timezone.utc)
    ca = issuer is None
    name = "SCREEN AXIS site " + secrets.token_hex(8) if ca else TLS_NAME
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    signing_key = key if ca else signer
    public = key.public_key()
    builder = (
        x509.CertificateBuilder().subject_name(subject).issuer_name(subject if ca else issuer.subject)
        .public_key(public).serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650) if ca else min(now + timedelta(days=7), issuer.not_valid_after_utc))
        .add_extension(x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True)
        .add_extension(x509.KeyUsage(digital_signature=not ca, content_commitment=False, key_encipherment=False,
                                     data_encipherment=False, key_agreement=False, key_cert_sign=ca, crl_sign=ca,
                                     encipher_only=False, decipher_only=False), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(public), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(signing_key.public_key()), critical=False)
    )
    if not ca:
        builder = builder.add_extension(x509.SubjectAlternativeName([x509.DNSName(TLS_NAME)]), critical=False)
        builder = builder.add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    return builder.sign(signing_key, hashes.SHA256())


def generate(role):
    key = ec.generate_private_key(ec.SECP256R1())
    record = {"private": encode(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption()))}
    if role == "server":
        record["ca"] = encode(issue_certificate(key).public_bytes(serialization.Encoding.DER))
        record["pairing"] = encode(secrets.token_bytes(32))
    return record


class Identity:
    def __init__(self, root, role, create):
        check(os.name == "nt", "windows_required")
        self.role = role
        root = Path(root).absolute()
        self.path = root / (role + ".dpapi")
        try:
            if create and not root.exists():
                root.parent.mkdir(parents=True, exist_ok=True)
                private_directory(root)
            safe_node(root)
            check(root.resolve() == root, "profile_unavailable")
            with file_lock(root / (role + ".lock")):
                if create:
                    check(not self.path.exists(), "profile_exists")
                    self.save(generate(role))
                info = safe_node(self.path)
                check(info.st_size <= 65536 and info.st_nlink == 1, "profile_unavailable")
                self.record = decode(protect(binary(load(self.path)), role, unlock=True))
            self.key = serialization.load_der_private_key(binary(self.record["private"]), None)
            self.public_key = public_bytes(self.key.public_key())
            if role == "server":
                self.ca = x509.load_der_x509_certificate(binary(self.record["ca"]))
                self.ca.verify_directly_issued_by(self.ca)
                check(public_bytes(self.ca.public_key()) == self.public_key, "profile_unavailable")
                self.pairing_key = binary(self.record["pairing"])
        except (OSError, KeyError, ValueError, TypeError, InvalidSignature, UnsupportedAlgorithm, UpdateError):
            raise TransportError("profile_unavailable") from None

    def save(self, record):
        try:
            write(self.path, encode(protect(canonical(record), self.role)))
            self.record = record
        except (ValueError, OSError):
            raise TransportError("profile_unavailable") from None

    def tls(self):
        now = datetime.now(timezone.utc)
        check(self.ca.not_valid_before_utc <= now < self.ca.not_valid_after_utc, "site_certificate_expired")
        key = ec.generate_private_key(ec.SECP256R1())
        leaf = issue_certificate(key, issuer=self.ca, signer=self.key)
        password = secrets.token_hex(32)
        with tempfile.TemporaryDirectory(dir=self.path.parent) as temp:
            chain = Path(temp) / "chain.pem"
            private = Path(temp) / "leaf.pem"
            chain.write_bytes(leaf.public_bytes(serialization.Encoding.PEM)
                              + self.ca.public_bytes(serialization.Encoding.PEM))
            private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                  serialization.BestAvailableEncryption(password.encode("ascii"))))
            adapter = BuiltinSSLAdapter(str(chain), str(private), private_key_password=password)
            adapter.private_key_password = None
            adapter.context.minimum_version = ssl.TLSVersion.TLSv1_2
            return adapter, leaf.not_valid_after_utc
