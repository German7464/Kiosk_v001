from kiosk.database import get_database


DELAYS = (10, 60, 300, 600, 1800, 3600)


def current_state(database, source):
    row = database.execute(
        "SELECT failures, step, blocked_until FROM kiosk_auth_attempts WHERE source = ?", (source,)
    ).fetchone()
    return tuple(row) if row else (0, 0, 0)


def attempt_status(failures, blocked_until, now):
    return {"used": failures, "remaining": 3 - failures, "retry_after": max(0, blocked_until - now)}


def kiosk_attempt_status(source, now):
    failures, _, blocked_until = current_state(get_database(), source)
    return attempt_status(0 if blocked_until and blocked_until <= now else failures, blocked_until, now)


def check_kiosk_credentials(source, now, verify, reserve):
    database = get_database()
    failures, _, blocked_until = current_state(database, source)
    if blocked_until > now:
        return None, attempt_status(failures, blocked_until, now), True
    wait = reserve()
    if wait:
        return None, attempt_status(0 if blocked_until else failures, now + wait, now), True
    user = verify()
    database.execute("BEGIN IMMEDIATE")
    try:
        failures, step, blocked_until = current_state(database, source)
        if blocked_until > now:
            return None, attempt_status(failures, blocked_until, now), True
        failures = 0 if blocked_until else failures
        if user is not None:
            database.execute("DELETE FROM kiosk_auth_attempts WHERE source = ?", (source,))
            database.commit()
            return user, attempt_status(0, 0, now), False
        failures += 1
        blocked_until = 0
        if failures == 3:
            blocked_until = now + DELAYS[step]
            step = min(step + 1, len(DELAYS) - 1)
        database.execute(
            """
            INSERT INTO kiosk_auth_attempts (source, failures, step, blocked_until)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(source) DO UPDATE SET failures=excluded.failures,
                step=excluded.step, blocked_until=excluded.blocked_until
            """,
            (source, failures, step, blocked_until),
        )
        database.commit()
        return None, attempt_status(failures, blocked_until, now), False
    finally:
        if database.in_transaction:
            database.rollback()
