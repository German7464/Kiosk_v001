"""Bounded technical events. The publication and user-action journals stay independent."""
from __future__ import annotations

import logging
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from flask import g, request

from kiosk.delivery.protocol import DeliveryError, decode, encode, fields, text
from kiosk.version import VERSION

MAX_BODY = 24 * 1024
MAX_BATCH = 16
MAX_ROWS = 20_000
MAX_SOURCE_ROWS = 1024
KEEP_SECONDS = 30 * 24 * 60 * 60
LEVELS = {'info': 0, 'warning': 1, 'error': 2, 'critical': 3}
CODES = {
    'android_lifecycle': ('process_start', 'previous_process_exit', 'uncaught_exception',
                          'mode_selected', 'admin_opened'),
    'android_delivery': ('sync_failed', 'route_recovered', 'package_activated'),
    'android_webview': ('navigation_failed', 'http_failed', 'tls_refused', 'renderer_gone'),
    'windows_lifecycle': ('started', 'stopped', 'storage_refused'),
    'windows_delivery': ('link_ready', 'link_failed', 'delivery_activated', 'delivery_failed'),
    'windows_webview': ('startup_failed', 'navigation_failed', 'process_failed', 'tls_refused'),
    'windows_publisher': ('worker_failed', 'review_failed', 'approval_failed', 'review_requested',
                          'review_ready', 'approval_requested', 'approval_confirmed'),
    'windows_crash': ('managed_exception',),
    'server_content': ('started', 'stopped', 'runtime_failed', 'request_failed', 'draft_saved',
                       'draft_ready', 'review_prepared', 'release_approved'),
    'server_maintenance': ('started', 'stopped', 'runtime_failed', 'request_failed',
                           'draft_saved', 'draft_ready', 'review_requested', 'review_opened',
                           'release_approved'),
}
REASONS = frozenset('display admin maintenance crash native_crash anr low_memory network verification '
                    'renderer_crash renderer_killed kiosk tv startup shutdown storage connection tls '
                    'transport protocol timeout eof io refused unknown request_refused server_error '
                    'runtime_wait runtime_edge runtime_backend ticket_expired ticket_refused '
                    'permission_refused revision_changed signature_refused content_unavailable '
                    'package_integrity'.split())
FRAMES = frozenset({'offline_display.main', 'offline_display.unhandled'})
BUILD = re.compile(r'(?:v?[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}|unknown)')
IDENTITY = re.compile(r'[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', re.ASCII)
REQUIRED = {'id', 'occurred_at', 'session_id', 'seq', 'level', 'component', 'code', 'version'}
OPTIONAL = {'operation_id', 'reason', 'frames'}


def identifier(value):
    if not isinstance(value, str) or not IDENTITY.fullmatch(value):
        raise DeliveryError('diagnostics_identifier')
    return value.replace('-', '')


def batch(value, source):
    fields(value, 'events')
    events = value['events']
    if not isinstance(events, list) or not 1 <= len(events) <= MAX_BATCH:
        raise DeliveryError('diagnostics_batch')
    seen = set()
    for event in events:
        if not isinstance(event, dict) or not REQUIRED <= set(event) <= REQUIRED | OPTIONAL:
            raise DeliveryError('diagnostics_fields')
        identity = identifier(event['id'])
        if identity in seen:
            raise DeliveryError('diagnostics_batch')
        seen.add(identity)
        identifier(event['session_id'])
        if 'operation_id' in event:
            identifier(event['operation_id'])
        component, code, level, version = (event[name] for name in ('component', 'code', 'level', 'version'))
        if not all(isinstance(item, str) for item in (component, code, level, version)):
            raise DeliveryError('diagnostics_event')
        allowed = component.startswith(('android_', 'windows_')) if source == 'device' else component == 'server_' + source
        if not allowed or code not in CODES.get(component, ()) or level not in LEVELS or not BUILD.fullmatch(version):
            raise DeliveryError('diagnostics_event')
        if type(event['occurred_at']) is not int or not 0 <= event['occurred_at'] <= 253402300799:
            raise DeliveryError('diagnostics_time')
        if type(event['seq']) is not int or not 0 <= event['seq'] <= 2**31 - 1:
            raise DeliveryError('diagnostics_sequence')
        if 'reason' in event and (not isinstance(event['reason'], str) or event['reason'] not in REASONS):
            raise DeliveryError('diagnostics_reason')
        if 'frames' in event:
            frames = event['frames']
            if not isinstance(frames, list) or len(frames) > 8 or any(
                    not isinstance(frame, str) or frame not in FRAMES for frame in frames):
                raise DeliveryError('diagnostics_frames')
    return events


def request_batch(source):
    if request.mimetype != 'application/json':
        raise DeliveryError('json_required', 415)
    raw = request.stream.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise DeliveryError('diagnostics_limit', 413)
    return batch(decode(raw), source)


def device_source(device_id):
    return 'device:' + text(device_id)


def query_filters(value):
    result = {}
    for field in ('source', 'level', 'session', 'operation'):
        if field not in value or value[field] == '':
            continue
        selected = value[field]
        if field == 'source' and selected in ('content', 'maintenance'):
            result[field] = selected
        elif field == 'source' and isinstance(selected, str) and selected.startswith('device:'):
            result[field] = device_source(selected.removeprefix('device:'))
        elif field == 'level' and isinstance(selected, str) and selected in LEVELS:
            result[field] = selected
        elif field in ('session', 'operation'):
            result[field] = identifier(selected)
        else:
            raise DeliveryError('diagnostics_filter')
    return result


class DiagnosticStore:
    def __init__(self, path, *, clock=time.time, rows=MAX_ROWS, source_rows=MAX_SOURCE_ROWS):
        self.path = Path(path)
        self.clock = clock
        self.rows, self.source_rows = rows, source_rows

    @contextmanager
    def connection(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=0.25)
        db.row_factory = sqlite3.Row
        try:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('PRAGMA max_page_count=32768')
            db.execute('''CREATE TABLE IF NOT EXISTS events (
                scope TEXT NOT NULL, source TEXT NOT NULL, id TEXT NOT NULL, received INTEGER NOT NULL,
                priority INTEGER NOT NULL, session TEXT NOT NULL, sequence INTEGER NOT NULL,
                operation TEXT, component TEXT NOT NULL, code TEXT NOT NULL, reason TEXT, body BLOB NOT NULL,
                PRIMARY KEY (scope, source, id))''')
            db.execute('CREATE INDEX IF NOT EXISTS events_scope_date ON events(scope, received DESC)')
            db.execute('CREATE INDEX IF NOT EXISTS events_retention ON events(received)')
            with db:
                yield db
        finally:
            db.close()

    def accept(self, scope, source, events):
        now = int(self.clock())
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM events WHERE received < ?', (now - KEEP_SECONDS,))
            for event in events:
                identity = identifier(event['id'])
                payload = encode(event)
                old = db.execute('SELECT body FROM events WHERE scope=? AND source=? AND id=?',
                                 (scope, source, identity)).fetchone()
                if old:
                    if bytes(old['body']) != payload:
                        raise DeliveryError('diagnostics_id_conflict', 409)
                    continue
                db.execute('INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', (
                    scope, source, identity, now, LEVELS[event['level']], identifier(event['session_id']),
                    event['seq'],
                    identifier(event['operation_id']) if 'operation_id' in event else None,
                    event['component'], event['code'], event.get('reason'), payload))
            db.execute('''DELETE FROM events WHERE rowid IN (SELECT rowid FROM events WHERE scope=? AND source=?
                       ORDER BY priority DESC,received DESC,rowid DESC LIMIT -1 OFFSET ?)''',
                       (scope, source, self.source_rows))
            db.execute('''DELETE FROM events WHERE rowid IN (SELECT rowid FROM events
                       ORDER BY priority DESC,received DESC,rowid DESC LIMIT -1 OFFSET ?)''', (self.rows,))
        # Acknowledge only after the transaction has committed.
        return [event['id'] for event in events]

    def snapshot(self, scope, filters, *, limit=200):
        columns = {'source': 'source', 'level': 'priority', 'session': 'session', 'operation': 'operation'}
        where = 'scope=? AND received>=?'
        args = [scope, int(self.clock()) - KEEP_SECONDS]
        for field, column in columns.items():
            if field in filters:
                where += ' AND ' + column + '=?'
                args.append(LEVELS[filters[field]] if field == 'level' else filters[field])
        with self.connection() as db:
            order = 'sequence DESC, rowid DESC' if 'session' in filters else 'received DESC, rowid DESC'
            rows = db.execute(f'SELECT source,received,body FROM events WHERE {where} '
                              f'ORDER BY {order} LIMIT ?', (*args, limit)).fetchall()
            incidents = db.execute(f'''SELECT component,code,reason,count(*) AS count,
                min(received) AS first_received,max(received) AS last_received FROM events
                WHERE {where} AND priority>=2 GROUP BY component,code,reason
                ORDER BY last_received DESC, count DESC LIMIT 50''', args).fetchall()
            sources = db.execute('''SELECT source,max(received) AS last_received FROM events
                WHERE scope=? AND received>=? GROUP BY source ORDER BY last_received DESC LIMIT 102''',
                args[:2]).fetchall()
        return {'events': [dict(decode(row['body']), source=row['source'], received_at=row['received']) for row in rows],
                'incidents': [dict(row) for row in incidents], 'sources': [dict(row) for row in sources]}

    def pending(self, scope):
        if not self.path.is_file():
            return []
        with self.connection() as db:
            rows = db.execute('SELECT body FROM events WHERE scope=? AND received>=? ORDER BY priority DESC,rowid LIMIT ?',
                              (scope, int(self.clock()) - KEEP_SECONDS, MAX_BATCH)).fetchall()
        return [decode(row['body']) for row in rows]

    def acknowledge(self, scope, ids):
        with self.connection() as db:
            db.executemany("DELETE FROM events WHERE scope=? AND source='maintenance' AND id=?",
                           ((scope, identifier(value)) for value in ids))


class _ServerSink(logging.Handler):
    def __init__(self, store, scope, source):
        super().__init__()
        self.store, self.scope, self.source = store, scope, source
        self.session = uuid.uuid4().hex
        self.sequence = 0
        self.last = {}
        self.storage_warning = 0

    def emit(self, record):
        code, reason, operation = record.diagnostic
        if code not in CODES['server_' + self.source] or (reason and reason not in REASONS):
            return
        now = int(self.store.clock())
        if code in ('request_failed', 'runtime_failed') and not operation:
            key = code, reason
            if now - self.last.get(key, now - 30) < 30:
                return
            self.last[key] = now
        self.sequence += 1
        event = dict(id=uuid.uuid4().hex, occurred_at=now, session_id=self.session, seq=self.sequence,
                     level=record.levelname.lower(), component='server_' + self.source, code=code,
                     version=VERSION if BUILD.fullmatch(VERSION) else 'unknown')
        if reason:
            event['reason'] = reason
        if operation:
            event['operation_id'] = operation
        try:
            self.store.accept(self.scope, self.source, [event])
        except (OSError, sqlite3.Error):
            if now >= self.storage_warning:
                self.storage_warning = now + 60
                logging.getLogger('kiosk.runtime').warning('diagnostics_storage_unavailable side=%s', self.source)


def record(app, level, code, reason=None, operation=None):
    logger = app.extensions.get('diagnostic_logger')
    if logger:
        logger.log(level, code, extra={'diagnostic': (code, reason, operation)})


def request_refusal(code):
    if getattr(g, 'diagnostic_operation', None):
        g.diagnostic_reason = REFUSALS.get(code)


def install(app, store, scope, source):
    logger = logging.Logger('kiosk.diagnostics.' + source, level=logging.INFO)
    logger.addHandler(_ServerSink(store, scope, source))
    app.extensions['diagnostic_logger'] = logger
    app.extensions['diagnostic_store'] = store
    lock = Lock()
    started = False

    @app.before_request
    def trace():
        nonlocal started
        if not started:
            with lock:
                if not started:
                    record(app, logging.INFO, 'started')
                    started = True
        if publication_event():
            trace_id = request.headers.get('X-Kiosk-Diagnostic-Operation', '')
            g.diagnostic_operation = identifier(trace_id) if IDENTITY.fullmatch(trace_id) else uuid.uuid4().hex

    @app.after_request
    def trace_result(response):
        endpoint = request.endpoint or ''
        if 'diagnostics' in endpoint:
            return response
        code = publication_event()
        operation = getattr(g, 'diagnostic_operation', None)
        if code and 200 <= response.status_code < 300:
            record(app, logging.INFO, code, operation=operation)
        elif response.status_code >= 500 or (operation and response.status_code >= 400):
            level = logging.ERROR if response.status_code >= 500 else logging.WARNING
            reason = getattr(g, 'diagnostic_reason', None) or (
                'server_error' if level == logging.ERROR else 'request_refused')
            record(app, level, 'request_failed', reason, operation)
        if operation:
            response.headers['X-Kiosk-Diagnostic-Operation'] = operation
        return response


PUBLICATION_EVENTS = {
    'service.page_native_ticket': 'review_requested',
    'service.page_native_open': 'review_opened',
    'service.page_native_approve': 'release_approved',
    'content_service.feed_save': 'draft_saved',
    'content_service.feed_ready': 'draft_ready',
    'content_service.page_prepare': 'review_prepared',
    'content_service.page_approve': 'release_approved',
}

REFUSALS = {
    'native_ticket_expired': 'ticket_expired',
    'editor_ticket_expired': 'ticket_expired',
    'native_ticket_bound': 'ticket_refused',
    'native_ticket_required': 'ticket_refused',
    'native_ticket_open_required': 'ticket_refused',
    'native_open_refused': 'ticket_refused',
    'permission_required': 'permission_refused',
    'native_scope_refused': 'permission_refused',
    'native_plan_changed': 'revision_changed',
    'native_targets_changed': 'revision_changed',
    'prepared_revision_changed': 'revision_changed',
    'native_approval_refused': 'signature_refused',
    'native_chain_refused': 'signature_refused',
    'content_unavailable': 'content_unavailable',
    'publication_integrity': 'package_integrity',
}


def publication_event():
    if request.endpoint == 'service.feed_action':
        return {'draft': 'draft_saved', 'ready': 'draft_ready'}.get((request.view_args or {}).get('operation'))
    return PUBLICATION_EVENTS.get(request.endpoint)
