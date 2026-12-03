"""Content-owned, bounded draft uploads. Media never executes in the request."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import file_digest, sha256
from pathlib import Path
import re
import secrets
import shutil
import time

from kiosk.delivery.protocol import decode
from kiosk.features.events.mvp_media import MediaError, normalize_image, prepare_video
from .workspace import WorkspaceError


CHUNK_BYTES = 2 * 1024 * 1024
VIDEO_BYTES = 200 * 1024 * 1024
IMAGE_BYTES = 16 * 1024 * 1024
UPLOAD_SECONDS = 3600
MAX_PENDING = 4
NAME = re.compile(r'[0-9a-f]{32}\.(jpg|jpeg|png|mp4)\Z')


class FeedUploads:
    def __init__(self, workspace, private, public, *, ffprobe=None, ffmpeg=None):
        self.workspace = workspace
        self.private, self.output = Path(private) / 'mvp', Path(public) / 'mvp'
        self.private.mkdir(parents=True, exist_ok=True)
        self.output.mkdir(parents=True, exist_ok=True)
        self.ffprobe, self.ffmpeg = ffprobe, ffmpeg
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='feed-media')
        with workspace.db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS feed_uploads (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL, size INTEGER NOT NULL,
                received INTEGER NOT NULL, state TEXT NOT NULL, expires INTEGER NOT NULL,
                name TEXT, reason TEXT, sha256 TEXT
            )''')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(feed_uploads)')}
            if 'sha256' not in columns:
                db.execute('ALTER TABLE feed_uploads ADD COLUMN sha256 TEXT')
            db.execute("UPDATE feed_uploads SET state='failed', reason='media_worker_restarted' "
                       "WHERE state='processing'")

    def _actor(self, db, secret):
        user, _ = self.workspace._session(db, secret)
        self.workspace._require_active_write(db)
        self.workspace._edit_authority(user, 'event')
        self.workspace._require_events(db, 'event')
        return user['user_id']

    def begin(self, secret, kind, size):
        if kind not in ('image', 'video') or type(size) is not int or not 1 <= size <= (
                IMAGE_BYTES if kind == 'image' else VIDEO_BYTES):
            raise WorkspaceError('media_size_refused', 413)
        if kind == 'video' and not self.ffprobe:
            raise WorkspaceError('video_tools_unavailable', 503)
        with self.workspace.db() as db:
            user = self._actor(db, secret)
            now = int(time.time())
            for row in db.execute("SELECT id FROM feed_uploads WHERE expires<? AND state IN ('uploading','failed')",
                                  (now,)):
                self._input(row['id']).unlink(missing_ok=True)
            db.execute("DELETE FROM feed_uploads WHERE expires<? AND state IN ('uploading','failed')", (now,))
            pending, allocated = db.execute(
                "SELECT COUNT(*),coalesce(SUM(size-received),0) FROM feed_uploads WHERE state IN ('uploading','processing')"
            ).fetchone()
            if pending >= MAX_PENDING:
                raise WorkspaceError('media_queue_full', 429)
            if shutil.disk_usage(self.private).free < allocated + size + 96 * 1024 * 1024:
                raise WorkspaceError('media_space_required', 507)
            identity = secrets.token_hex(16)
            with self._input(identity).open('xb'):
                pass
            db.execute("INSERT INTO feed_uploads VALUES (?,?,?,?,0,'uploading',?,NULL,NULL,NULL)",
                       (identity, user, kind, size, now + UPLOAD_SECONDS))
        return {'id': identity, 'chunk_bytes': CHUNK_BYTES}

    def _input(self, identity):
        return self.private / (identity + '.upload')

    @staticmethod
    def _row(db, user, identity):
        row = db.execute('SELECT * FROM feed_uploads WHERE id=? AND owner=?', (identity, user)).fetchone()
        if row is None:
            raise WorkspaceError('media_upload_not_found', 404)
        return row

    def write(self, secret, identity, offset, data):
        if type(offset) is not int or offset < 0 or not 1 <= len(data) <= CHUNK_BYTES:
            raise WorkspaceError('media_chunk_refused')
        with self.workspace.db() as db:
            row = self._row(db, self._actor(db, secret), identity)
            if row['state'] != 'uploading' or row['expires'] < int(time.time()):
                raise WorkspaceError('media_upload_closed', 409)
            if offset != row['received'] or offset + len(data) > row['size']:
                raise WorkspaceError('media_chunk_position', 409)
            with self._input(identity).open('r+b') as handle:
                handle.truncate(offset)
                handle.seek(offset)
                handle.write(data)
            received = offset + len(data)
            db.execute('UPDATE feed_uploads SET received=? WHERE id=?', (received, identity))
            return {'received': received}

    def finish(self, secret, identity):
        pending = False
        with self.workspace.db() as db:
            row = self._row(db, self._actor(db, secret), identity)
            if row['state'] == 'uploading':
                if row['received'] != row['size'] or row['expires'] < int(time.time()):
                    raise WorkspaceError('media_upload_incomplete', 409)
                db.execute("UPDATE feed_uploads SET state='processing' WHERE id=?", (identity,))
                pending = True
        if pending:
            self.worker.submit(self._prepare, identity, row['kind'])
        return self.status(secret, identity)

    def _prepare(self, identity, kind):
        source = self._input(identity)
        name, reason, digest = None, None, None
        try:
            if kind == 'image':
                with source.open('rb') as stream:
                    name = normalize_image(stream, self.output).name
            else:
                name = identity + '.mp4'
                prepare_video(source, self.output / name, ffprobe=self.ffprobe, ffmpeg=self.ffmpeg)
            if not NAME.fullmatch(name):
                raise MediaError('media_name_refused')
            with (self.output / name).open('rb') as prepared:
                digest = file_digest(prepared, 'sha256').hexdigest()
        except MediaError as error:
            name, reason = None, error.code
        except Exception:
            name, reason = None, 'media_preparation_failed'
        finally:
            source.unlink(missing_ok=True)
        with self.workspace.db() as db:
            db.execute("UPDATE feed_uploads SET state=?,name=?,reason=?,sha256=? WHERE id=? AND state='processing'",
                       ('ready' if name else 'failed', name, reason, digest, identity))

    def verify_package_media(self, files):
        """Bind the compiled package to the previously checked media bytes."""
        prefix = 'static/uploads/mvp/'
        with self.workspace.db() as db:
            for name, payload in files['package'].items():
                if not name.startswith(prefix):
                    continue
                row = db.execute("SELECT sha256 FROM feed_uploads WHERE name=? AND state='ready'",
                                 (name.removeprefix(prefix),)).fetchone()
                if row is None or row['sha256'] != sha256(payload).hexdigest():
                    raise WorkspaceError('prepared_media_changed', 409)

    def status(self, secret, identity):
        with self.workspace.db() as db:
            row = self._row(db, self._actor(db, secret), identity)
        return {'state': row['state'], 'reason': row['reason'],
                'path': '/static/uploads/mvp/' + row['name'] if row['name'] else None}

    def validate_media(self, secret, post, payload):
        with self.workspace.db() as db:
            self.validate_draft_media(db, self._actor(db, secret), post, payload)

    def validate_draft_media(self, db, owner, post, payload):
        """Check media inside an already authenticated draft-write transaction."""
        gallery = payload.get('gallery')
        if not isinstance(gallery, list):
            raise WorkspaceError('invalid_event_gallery')
        paths = gallery + ([payload['video']] if payload.get('video') else [])
        row = db.execute('SELECT payload FROM objects WHERE id=?', (post,)).fetchone() if post is not None else None
        old = decode(row['payload']) if row else {}
        retained = old.get('gallery', []) + ([old['video']] if old.get('video') else [])
        for path in paths:
            if path in retained:
                continue
            if not isinstance(path, str) or not path.startswith('/static/uploads/mvp/'):
                raise WorkspaceError('media_not_ready', 409)
            name = path.removeprefix('/static/uploads/mvp/')
            if not NAME.fullmatch(name) or db.execute(
                "SELECT 1 FROM feed_uploads WHERE name=? AND owner=? AND state='ready'", (name, owner)
            ).fetchone() is None:
                raise WorkspaceError('media_not_ready', 409)
