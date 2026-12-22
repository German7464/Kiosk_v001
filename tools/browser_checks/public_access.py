import json

from kiosk.database import get_database


def prepare_restricted_site(directory):
    database = get_database()
    with database:
        database.execute("BEGIN IMMEDIATE")
        database.execute("INSERT INTO settings VALUES ('access_mode','restricted','now')")
        database.execute("UPDATE events SET status='hidden' WHERE id=2")
        database.executemany("INSERT INTO post_access VALUES (?, 1, ?, 1)", [(1, 1), (2, 1), (3, 0), (5, 1)])
        database.execute("INSERT INTO devices VALUES (?, 'Wall', 'windows', randomblob(32), 'tv', 'en', 60, 1, 0, 0, NULL)",
                         ("a" * 32,))
        database.execute("INSERT INTO post_recipients VALUES (3,1,?)", ("a" * 32,))
        database.execute("INSERT INTO post_drafts VALUES (1,0,'draft',NULL,?)",
                         (json.dumps({"frames": [], "audio": None, "text": "Draft only"}),))
        for event_id in range(1, 6):
            database.execute("INSERT INTO tags VALUES (?,?, 'now', 'now')", (event_id, f"Label {event_id}"))
            database.execute("INSERT INTO event_tags VALUES (?,?)", (event_id, event_id))
        private = database.execute(
            """SELECT image_kiosk,image_tv,image_thumb,audio_path FROM events
               JOIN event_story_audio ON events.id=event_id WHERE id=3"""
        ).fetchone()
    (directory / "withheld.json").write_text(json.dumps(list(private)), encoding="utf-8")
