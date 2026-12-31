import hashlib
import hmac
import re
import secrets
from time import time

from kiosk.core.credentials import admin_password_matches
from kiosk.core.kiosk_auth import DELAYS, check_kiosk_credentials
from kiosk.features.devices import feeds
from kiosk.features.devices.registration import require


def authenticate(db, device, username, password, limiter):
    require(feeds.enabled(db) and isinstance(username,str) and 0 < len(username) <= 64
            and isinstance(password,str) and 0 < len(password) <= 128, "invalid_credentials")
    require(db.execute("SELECT 1 FROM devices WHERE id=? AND revoked_at IS NULL AND mode IN ('tv','kiosk')",
                       (device,)).fetchone(), "invalid_mode")

    def verify():
        user = db.execute("SELECT id,username,password_hash FROM users WHERE username=?", (username,)).fetchone()
        if user and admin_password_matches(user,password) and feeds.can_exit(db,user["id"],device):
            return user

    user, attempts, blocked = check_kiosk_credentials("exit." + device, int(time()), verify,
                                                     lambda: limiter.reserve(device,username))
    if user:
        with db:
            db.execute("BEGIN")
            if (not feeds.can_exit(db,user["id"],device) or not db.execute(
                    """SELECT 1 FROM users,devices WHERE users.id=? AND password_hash=? AND devices.id=?
                       AND devices.revoked_at IS NULL AND devices.mode IN ('tv','kiosk')""",
                    (user["id"],user["password_hash"],device)).fetchone()):
                user = None
    return {"result":"accepted" if user else "wait" if blocked or attempts["retry_after"] else "wrong"}


def recovery_key(registration, device):
    return registration._digest(b"display-recovery-v1", device)


def challenge():
    return f"{secrets.randbelow(10**12):012d}"


def answer(key, number):
    require(isinstance(number,str) and re.fullmatch("[0-9]{12}",number), "invalid_code")
    digest = hmac.new(key, number.encode("ascii"), hashlib.sha256).digest()
    return f"{int.from_bytes(digest[:8], 'big') % 10**16:016d}"


def consume(record, code):
    now = int(time())
    if record["blocked"] > now:
        return record, "wait"
    code = code.replace(" ","")
    if re.fullmatch("[0-9]{16}",code) and hmac.compare_digest(code,answer(bytes.fromhex(record["key"]),record["challenge"])):
        return dict(record, challenge=challenge(), attempts=0, blocked=0), "accepted"
    attempts = record["attempts"] + 1
    delay = DELAYS[min(attempts // 3 - 1,len(DELAYS)-1)] if attempts % 3 == 0 else 0
    return dict(record, attempts=attempts, blocked=now+delay), "wait" if delay else "wrong"
