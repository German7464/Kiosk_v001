import base64
import ctypes
import hashlib
import struct
from ctypes import wintypes as wt

from kiosk.updates.storage import require


def verify(key, manifest, signature):
    from kiosk.updates.platform import bind

    provider = ctypes.WinDLL("bcrypt")
    open_provider = bind(provider, "BCryptOpenAlgorithmProvider", wt.LONG, ctypes.POINTER(wt.HANDLE),
                         wt.LPCWSTR, wt.LPCWSTR, wt.ULONG)
    close_provider = bind(provider, "BCryptCloseAlgorithmProvider", wt.LONG, wt.HANDLE, wt.ULONG)
    import_key = bind(provider, "BCryptImportKeyPair", wt.LONG, wt.HANDLE, wt.HANDLE, wt.LPCWSTR,
                      ctypes.POINTER(wt.HANDLE), ctypes.c_char_p, wt.ULONG, wt.ULONG)
    destroy_key = bind(provider, "BCryptDestroyKey", wt.LONG, wt.HANDLE)
    verify_signature = bind(provider, "BCryptVerifySignature", wt.LONG, wt.HANDLE, wt.LPVOID,
                            ctypes.c_char_p, wt.ULONG, ctypes.c_char_p, wt.ULONG, wt.ULONG)

    exponent = base64.b64decode(key["exponent"], validate=True)
    modulus = base64.b64decode(key["modulus"], validate=True)
    require(len(modulus) in (384, 512) and exponent == b"\x01\x00\x01", "invalid_trust_key")
    blob = struct.pack("<6I", 0x31415352, len(modulus) * 8, len(exponent), len(modulus), 0, 0) + exponent + modulus
    algorithm = wt.HANDLE()
    require(open_provider(ctypes.byref(algorithm), "RSA", None, 0) == 0, "signature_provider_unavailable")
    try:
        handle = wt.HANDLE()
        require(import_key(algorithm, None, "RSAPUBLICBLOB", ctypes.byref(handle), blob, len(blob), 0) == 0,
                "invalid_trust_key")
        try:
            digest = hashlib.sha256(manifest).digest()
            padding = ctypes.c_wchar_p("SHA256")
            require(len(signature) == len(modulus) and
                    verify_signature(handle, ctypes.byref(padding), digest, len(digest), signature, len(signature), 2) == 0,
                    "invalid_signature")
        finally:
            destroy_key(handle)
    finally:
        close_provider(algorithm, 0)
