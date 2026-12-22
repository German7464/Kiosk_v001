import hashlib
import hmac
import json
import secrets
import time
from datetime import datetime, timezone

from kiosk.core.kiosk_auth import DELAYS
from kiosk.updates.storage import HEX, SHA, valid_id


EXIT_HEADER = "X-Axis-Kiosk-Exit"
LIFETIME = 7 * 86400


def verifier(code, identifier):
    return hashlib.pbkdf2_hmac("sha256", code.encode("ascii"), identifier.encode("ascii"), 600000).hex()


def new_code():
    identifier = secrets.token_hex(16)
    code = f"{secrets.randbelow(10**16):016d}"
    return code, {"id": identifier, "expires": int(time.time()) + LIFETIME, "verifier": verifier(code, identifier)}


def valid_grant(grant):
    return (isinstance(grant, dict) and grant.keys() == {"id", "expires", "verifier", "used"}
            and valid_id(grant["id"], HEX) and valid_id(grant["verifier"], SHA)
            and type(grant["expires"]) is int and 0 < grant["expires"] < 2**53 and type(grant["used"]) is bool)


def valid_receipt(receipt):
    return (isinstance(receipt, dict) and receipt.keys() == {"id", "used"}
            and valid_id(receipt["id"], HEX) and type(receipt["used"]) is bool)


def save(database, device, grant, status):
    database.execute(
        """INSERT INTO settings (key,value,updated_at) VALUES (?,?,?)
           ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated_at=excluded.updated_at""",
        ("kiosk_exit." + device, json.dumps({"grant": grant, "status": status}), datetime.now(timezone.utc).isoformat()),
    )


def lookup(database, device):
    row = database.execute("SELECT value FROM settings WHERE key=?", ("kiosk_exit." + device,)).fetchone()
    if row:
        return json.loads(row[0])


def assign_code(database, device, grant):
    if not database.execute(
            "SELECT 1 FROM devices WHERE id=? AND mode='kiosk' AND revoked_at IS NULL", (device,),
    ).fetchone() or not valid_grant({**grant, "used": False}):
        raise ValueError("invalid_kiosk")
    save(database, device, grant, "pending")


def status(database, device):
    entry = lookup(database, device)
    if not entry:
        return {"id": "", "state": "off"}
    grant = entry["grant"]
    state = "expired" if grant["expires"] <= int(time.time()) else entry["status"]
    return {"id": grant["id"], "state": state}


def delivery(database, device, receipt):
    entry = lookup(database, device)
    if not entry:
        return None
    grant, state = entry["grant"], entry["status"]
    if receipt and receipt["id"] == grant["id"] and state != "used":
        updated = "used" if receipt["used"] else "ready"
        if state != updated:
            with database:
                database.execute("BEGIN IMMEDIATE")
                if lookup(database, device) == entry:
                    save(database, device, grant, updated)
                    state = updated
                else:
                    return delivery(database, device, None)
    return {**grant, "used": state == "used"}


def install(current, grant):
    if current and current["expires"] > grant["expires"]:
        return current
    if current and current["id"] == grant["id"]:
        return {**current, "used": current["used"] or grant["used"]}
    return {**grant, "attempts": 0, "blocked": 0}


def consume(current, candidate):
    now = int(time.time())
    if not current or current["used"] or current["expires"] <= now:
        return current, "renew"
    if current["blocked"] > now:
        return current, "wait"
    code = candidate.replace(" ", "") if isinstance(candidate, str) else ""
    if (len(code) == 16 and code.isascii() and code.isdigit()
            and hmac.compare_digest(current["verifier"], verifier(code, current["id"]))):
        return {**current, "used": True}, "accepted"
    attempts = current["attempts"] + 1
    delay = DELAYS[min(attempts // 3 - 1, len(DELAYS) - 1)] if attempts % 3 == 0 else 0
    return {**current, "attempts": attempts, "blocked": now + delay}, "wait" if delay else "wrong"
