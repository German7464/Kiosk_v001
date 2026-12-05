import hmac
from pathlib import Path


def chrome_profile(instance_directory, port):
    return Path(instance_directory) / "browser" / f"chrome-{port}"


def chrome_exit_token(secret, port):
    return hmac.digest(secret.encode("utf-8"), f"kiosk-chrome-exit:{port}".encode("ascii"), "sha256").hex()
