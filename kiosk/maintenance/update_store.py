"""Durable admission of signed software releases in a private local directory."""
from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import os
import secrets
import shutil
import sqlite3
import tempfile
import time
import zipfile
from pathlib import Path

from kiosk.core.update_release import (
    CATALOG, MAX_CATALOG, MAX_RELEASE, SIGNATURE, ReleaseArchive, ReleaseError,
    file_entry, integer, key_fingerprint, verify_catalog,
)
from kiosk.trust.crypto import SIGNATURE_BYTES

MIN_FREE = 1024**3
MAX_ARCHIVE = MAX_RELEASE + 2 * MAX_CATALOG
UPLOAD_CHUNK = 4 * 1024 * 1024
UPLOAD_TTL = 3600


class UpdateStore:
    def __init__(self, directory, *, clock=time.time, disk_usage=shutil.disk_usage):
        self.root = Path(directory).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self.disk_usage = disk_usage
        self.admission_guard = None
        with self.connection(write=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS release_head (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    public_key BLOB, sequence INTEGER NOT NULL,
                    observed INTEGER NOT NULL, release_id TEXT
                )""")
            db.execute('INSERT OR IGNORE INTO release_head VALUES (1,NULL,0,0,NULL)')
            db.execute("""
                CREATE TABLE IF NOT EXISTS release_upload (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    id TEXT NOT NULL, owner TEXT NOT NULL, total INTEGER NOT NULL,
                    received INTEGER NOT NULL, expires INTEGER NOT NULL
                )""")

    @contextmanager
    def connection(self, *, write=False):
        db = sqlite3.connect(self.root / 'software-updates.sqlite', timeout=10)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            yield db
            if write:
                db.commit()
        except BaseException:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _head(db):
        return db.execute('SELECT * FROM release_head WHERE singleton=1').fetchone()

    def change_trust(self, public_key, fingerprint):
        """A local operator checks the expected fingerprint through a separate channel."""
        if public_key is not None:
            try:
                valid = key_fingerprint(public_key) == fingerprint
            except (ValueError, TypeError):
                valid = False
            if not valid:
                raise ReleaseError('release_trust_fingerprint_refused')
        with self.connection(write=True) as db:
            head = self._head(db)
            # Revocation names the key it removes. A stale command cannot
            # revoke the replacement key or reset the release sequence floor.
            if public_key is None and (
                    head['public_key'] is None or key_fingerprint(head['public_key']) != fingerprint):
                raise ReleaseError('release_trust_fingerprint_refused')
            db.execute('UPDATE release_head SET public_key=? WHERE singleton=1', (public_key,))

    def _time(self, head):
        now = int(self.clock())
        if now < head['observed']:
            raise ReleaseError('update_time_uncertain')
        return now

    def _space(self, size):
        if self.disk_usage(self.root).free < size + MIN_FREE:
            raise ReleaseError('release_low_space')

    def start_upload(self, owner, size):
        if not integer(size, MAX_ARCHIVE):
            raise ReleaseError('release_size_limit')
        with self.connection(write=True) as db:
            head = self._head(db)
            now = self._time(head)
            if head['public_key'] is None:
                raise ReleaseError('release_trust_unconfigured')
            prior = db.execute('SELECT * FROM release_upload WHERE singleton=1').fetchone()
            if prior is not None:
                if prior['expires'] > now:
                    raise ReleaseError('release_upload_busy')
                self._drop_upload(db, prior)
            # Keep capacity for the upload and its verified, uncompressed copy.
            self._space(2 * size)
            upload = secrets.token_hex(16)
            (self.root / (upload + '.upload')).touch(exist_ok=False)
            db.execute('INSERT INTO release_upload VALUES (1,?,?,?,0,?)',
                       (upload, owner, size, now + UPLOAD_TTL))
        return {'id': upload, 'chunk_bytes': UPLOAD_CHUNK}

    def _upload(self, db, owner, identity):
        row = db.execute('SELECT * FROM release_upload WHERE singleton=1').fetchone()
        if (row is None or row['id'] != identity or row['owner'] != owner
                or row['expires'] <= self._time(self._head(db))):
            raise ReleaseError('release_upload_refused')
        return row

    def _drop_upload(self, db, row):
        (self.root / (row['id'] + '.upload')).unlink(missing_ok=True)
        db.execute('DELETE FROM release_upload WHERE singleton=1')

    def append(self, owner, identity, offset, data):
        if type(offset) is not int or offset < 0 or not 0 < len(data) <= UPLOAD_CHUNK:
            raise ReleaseError('release_chunk_invalid')
        with self.connection(write=True) as db:
            row = self._upload(db, owner, identity)
            received = row['received']
            if offset + len(data) > row['total'] or offset > received:
                raise ReleaseError('release_chunk_offset')
            with (self.root / (identity + '.upload')).open('r+b') as stream:
                if offset < received:
                    stream.seek(offset)
                    if offset + len(data) > received or stream.read(len(data)) != data:
                        raise ReleaseError('release_chunk_offset')
                    return received
                if stream.seek(0, os.SEEK_END) < received:
                    raise ReleaseError('release_upload_incomplete')
                self._space(len(data))
                # A crash can leave a flushed chunk ahead of the SQLite
                # offset. Only bytes committed in both stores count.
                stream.seek(received)
                stream.truncate()
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            received += len(data)
            db.execute('UPDATE release_upload SET received=? WHERE singleton=1', (received,))
            return received

    def finish_upload(self, owner, identity):
        with self.connection() as db:
            row = self._upload(db, owner, identity)
            if row['received'] != row['total']:
                raise ReleaseError('release_upload_incomplete')
        path = self.root / (identity + '.upload')
        if path.stat().st_size != row['total']:
            raise ReleaseError('release_upload_incomplete')
        release_id = self.admit(path, upload=(owner, identity))
        with self.connection(write=True) as db:
            row = db.execute('SELECT * FROM release_upload WHERE id=? AND owner=?',
                             (identity, owner)).fetchone()
            if row is not None:
                self._drop_upload(db, row)
        return release_id

    def cancel_upload(self, owner, identity):
        with self.connection(write=True) as db:
            row = self._upload(db, owner, identity)
            self._drop_upload(db, row)

    def admit(self, archive, *, upload=None):
        if not integer(Path(archive).stat().st_size, MAX_ARCHIVE):
            raise ReleaseError('release_size_limit')
        with self.connection() as db:
            prior = self._head(db)
        public_key = prior['public_key']
        if public_key is None:
            raise ReleaseError('release_trust_unconfigured')
        try:
            with ReleaseArchive(archive, public_key, now=self._time(prior)) as release:
                return self._admit(release, public_key, upload)
        except zipfile.BadZipFile:
            raise ReleaseError('release_archive_invalid') from None

    def _check_head(self, head, release, public_key):
        now = self._time(head)
        if head['public_key'] != public_key:
            raise ReleaseError('release_trust_changed')
        sequence = release.catalog['sequence']
        if sequence <= head['sequence'] and not (
                sequence == head['sequence'] and release.id == head['release_id']):
            raise ReleaseError('release_sequence_refused')
        if not release.catalog['issued'] <= now < release.catalog['expires']:
            raise ReleaseError('release_expired_or_future')
        return now

    def _admit(self, release, public_key, upload):
        final = self.root / release.id
        with self.connection() as db:
            head = self._head(db)
            self._check_head(head, release, public_key)
        if head['release_id'] == release.id:
            # Verify all submitted bytes on retry too. A matching catalog
            # alone does not make a corrupted upload a valid release.
            release.verify_files()
            with self.connection() as db:
                self._check_head(self._head(db), release, public_key)
                if upload is not None:
                    self._upload(db, *upload)
            return release.id
        self._space(sum(entry['size'] for entry in release.files.values())
                    + MAX_CATALOG + SIGNATURE_BYTES)
        with tempfile.TemporaryDirectory(prefix='release-staging-', dir=self.root) as staging:
            prepared = Path(staging) / 'release'
            release.verify_files(prepared)
            with self.connection(write=True) as db:
                head = self._head(db)
                now = self._check_head(head, release, public_key)
                if upload is not None:
                    self._upload(db, *upload)
                if self.admission_guard is not None and head['release_id'] != release.id:
                    self.admission_guard(db)
                # Files precede the DB pointer. If a process stopped after
                # rename and before commit, verify the orphan before reuse.
                if final.exists():
                    self._verify_directory(final, release)
                else:
                    os.rename(prepared, final)
                db.execute('UPDATE release_head SET sequence=?,observed=?,release_id=? WHERE singleton=1',
                           (release.catalog['sequence'], now, release.id))
        return release.id

    @staticmethod
    def _verify_directory(root, release):
        if (root / CATALOG).read_bytes() != release.raw or (root / SIGNATURE).read_bytes() != release.signature:
            raise ReleaseError('release_storage_integrity')
        for name, expected in release.files.items():
            if file_entry(root / name) != expected:
                raise ReleaseError('release_storage_integrity')

    def current(self):
        """Return the still-trusted catalog and its ID. Never attest to install success."""
        with self.connection(write=True) as db:
            head = self._head(db)
            if head['release_id'] is None:
                return None, None
            if head['public_key'] is None:
                raise ReleaseError('release_trust_unconfigured')
            now = self._time(head)
            # Persist observed UTC even when the catalog proves unusable.
            # A clock step cannot make an already observed expiry usable again.
            db.execute('UPDATE release_head SET observed=? WHERE singleton=1', (now,))
            db.commit()
            root = self.root / head['release_id']
            with (root / CATALOG).open('rb') as stream:
                raw = stream.read(MAX_CATALOG + 1)
            with (root / SIGNATURE).open('rb') as stream:
                signature = stream.read(SIGNATURE_BYTES + 1)
            catalog = verify_catalog(raw, signature, head['public_key'], now=now)
            if sha256(raw).hexdigest() != head['release_id'] or catalog['sequence'] != head['sequence']:
                raise ReleaseError('release_storage_integrity')
            return head['release_id'], catalog
