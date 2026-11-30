"""Short-lived anonymous device sessions and a separate feedback inbox."""
from contextlib import closing, contextmanager
import re
import sqlite3
import time

from .protocol import DeliveryError, encode, fields, sha


VISITOR_SECONDS = 10 * 60
RECENT_REQUESTS = 60
STORE_LIMIT = 10000
HEX_ID = re.compile(r'[0-9a-f]{32}\Z')


class FeedVisitors:
    def __init__(self, path, *, clock=time.time):
        self.path, self.clock = path, clock
        with self.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS operations (
                    device TEXT NOT NULL, session TEXT NOT NULL, request TEXT NOT NULL,
                    body TEXT NOT NULL, created INTEGER NOT NULL,
                    PRIMARY KEY(device,session,request)
                );
                CREATE TABLE IF NOT EXISTS reactions (
                    device TEXT NOT NULL, session TEXT NOT NULL, post TEXT NOT NULL,
                    liked INTEGER NOT NULL, created INTEGER NOT NULL,
                    PRIMARY KEY(device,session,post)
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY, message TEXT NOT NULL, created INTEGER NOT NULL
                );
            ''')

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def submit(self, device_id, action, value, *, allowed_posts=()):
        common = 'session request_id'
        if action == 'react':
            fields(value, common + ' post_id liked')
            post = value['post_id']
            if not isinstance(post, str) or post not in allowed_posts or type(value['liked']) is not bool:
                raise DeliveryError('feed_post_refused', 403)
            result = {'liked': value['liked']}
        elif action == 'feedback':
            fields(value, common + ' text')
            message = value['text']
            if not isinstance(message, str) or not 1 <= len(message) <= 1000 or not message.strip() or '\x00' in message:
                raise DeliveryError('feed_message_refused')
            result = {'accepted': True}
        else:
            raise DeliveryError('feed_action_refused')
        session, request = (value.get(name) for name in ('session', 'request_id'))
        if any(not isinstance(item, str) or not HEX_ID.fullmatch(item) for item in (session, request)):
            raise DeliveryError('feed_visitor_refused')
        now = int(self.clock())
        witness = sha(encode({'action': action, 'body': value}))
        with self.connection() as db:
            # Keep a generous retry window while retaining no visitor or device ID
            # in the feedback text table.
            db.execute('DELETE FROM operations WHERE created<?', (now - VISITOR_SECONDS,))
            db.execute('DELETE FROM reactions WHERE created<?', (now - VISITOR_SECONDS,))
            previous = db.execute('SELECT body FROM operations WHERE device=? AND session=? AND request=?',
                                  (device_id, session, request)).fetchone()
            if previous is not None:
                if previous[0] != witness:
                    raise DeliveryError('feed_request_conflict', 409)
                if action == 'react':
                    current = db.execute('SELECT liked FROM reactions WHERE device=? AND session=? AND post=?',
                                         (device_id, session, post)).fetchone()
                    return {'liked': bool(current and current[0])}
                return result
            if db.execute('SELECT COUNT(*) FROM operations WHERE device=? AND created>?',
                          (device_id, now - 60)).fetchone()[0] >= RECENT_REQUESTS:
                raise DeliveryError('feed_visitor_rate', 429)
            if action == 'react':
                db.execute('''INSERT INTO reactions VALUES (?,?,?,?,?) ON CONFLICT(device,session,post)
                    DO UPDATE SET liked=excluded.liked,created=excluded.created''',
                           (device_id, session, post, value['liked'], now))
            else:
                if db.execute('SELECT COUNT(*) FROM messages').fetchone()[0] >= STORE_LIMIT:
                    raise DeliveryError('feed_inbox_full', 507)
                db.execute('INSERT INTO messages(message,created) VALUES (?,?)', (message, now))
            db.execute('INSERT INTO operations VALUES (?,?,?,?,?)', (device_id, session, request, witness, now))
        return result

    def inbox(self):
        with self.connection() as db:
            return [dict(id=row[0], text=row[1], created=row[2]) for row in db.execute(
                'SELECT id,message,created FROM messages ORDER BY id DESC LIMIT 100')]
