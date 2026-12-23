from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from kiosk.device_transport.identity import protect
from kiosk.updates.platform import private_directory
from kiosk.updates.storage import require, safe_node, write
from tools.build_display_lab import LabSigner
from tools.build_policy import require_trust


PURPOSE = "build-lab-v1"


def create(work):
    folder = work / "identity"
    private_directory(folder)
    issuer = LabSigner()
    write(work / "update-trust.json", issuer.keys)
    require_trust(work / "update-trust.json", "lab")
    raw = issuer._private.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                        serialization.NoEncryption())
    with (folder / "test.dpapi").open("xb") as stream:
        stream.write(protect(raw, PURPOSE))
    return issuer


def resume(work):
    keys = require_trust(work / "update-trust.json", "lab")
    path = work / "identity/test.dpapi"
    require(path.resolve() == path and safe_node(path).st_size <= 8192, "wrong_lab_identity")
    raw = protect(path.read_bytes(), PURPOSE, unlock=True)
    private = serialization.load_der_private_key(raw, password=None)
    require(isinstance(private, rsa.RSAPrivateKey) and private.key_size == 3072, "wrong_lab_identity")
    issuer = LabSigner(lab_key=private)
    require(issuer.keys == keys, "wrong_lab_identity")
    return issuer
