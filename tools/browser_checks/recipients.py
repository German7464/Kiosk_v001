import os

from werkzeug.security import generate_password_hash

from kiosk.database import get_database
from tools.browser_checks import management


def prepare(app):
    with app.app_context(), get_database() as db:
        db.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
        db.execute("INSERT INTO users VALUES (2,'staff',?,'now','now')",
                   (generate_password_hash(os.environ["KIOSK_EDITOR_TEST_PASSWORD"]),))
        db.execute("INSERT INTO user_roles VALUES (2,'staff')")
        db.executemany("INSERT INTO post_access VALUES (?, 1, 0, 1)", [(n,) for n in range(1, 6)])
        db.execute("INSERT INTO device_groups VALUES (1,'Входная группа')")
        for key, name, platform, mode in (
                ("a", "Стойка информации", "windows", "kiosk"),
                ("b", "Вход", "android", "tv"), ("c", "Служебное помещение", "windows", "tv")):
            db.execute("INSERT INTO devices VALUES (?, ?, ?, randomblob(32), ?, 'ru', 60, 1, 0, 0, NULL)",
                       (key * 32, name, platform, mode))
            db.execute("INSERT INTO device_group_members VALUES (1,?)", (key * 32,))
            if key != "c":
                db.execute("INSERT INTO device_grants VALUES (2,?)", (key * 32,))


def run(directory):
    management.run(directory, prepare=prepare)
