from pathlib import Path

from kiosk.updates.package import validate_keys
from kiosk.updates.storage import load, require, safe_node


ROOT = Path(__file__).resolve().parents[1]
RELEASE_TRUST = ROOT / "tools/release-trust.json"
APPROVED_KEY = "f7a13e0ff9e4baad2f1421d8177442264e7531a93d482ef9b496729631d2cfe9"


def require_trust(path, mode):
    path = Path(path).absolute()
    require(mode in ("lab", "release"), "unknown_build_mode")
    require(path.resolve() == path and safe_node(path).st_size <= 16384, "invalid_trust_store")
    keys = validate_keys(load(path))
    if mode == "release":
        require(set(keys) == {APPROVED_KEY}, "wrong_release_trust")
    else:
        require(APPROVED_KEY not in keys, "release_key_in_lab")
    return keys
