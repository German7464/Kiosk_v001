"""Bounded Windows diagnostics on the existing device-authenticated transport."""
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
import uuid

from kiosk.delivery.protocol import encode, sha
from kiosk.publication.exporter import PackageError, _is_link, _plain_path
from kiosk.publication.store import _atomic_write
from kiosk.version import VERSION


EVENT_CODES = {
    'windows_lifecycle': frozenset({'started', 'stopped', 'storage_refused'}),
    'windows_delivery': frozenset({'link_ready', 'link_failed', 'delivery_activated', 'delivery_failed'}),
    'windows_webview': frozenset({'startup_failed', 'navigation_failed', 'process_failed', 'tls_refused'}),
    'windows_publisher': frozenset({'worker_failed', 'review_failed', 'approval_failed',
                                    'review_requested', 'review_ready', 'approval_requested', 'approval_confirmed'}),
    'windows_crash': frozenset({'managed_exception'}),
}
REASONS = frozenset({'startup', 'shutdown', 'storage', 'connection', 'tls', 'transport',
                     'protocol', 'timeout', 'eof', 'io', 'refused', 'unknown'})
FRAMES = frozenset({'offline_display.main', 'offline_display.unhandled'})
LEVELS = frozenset({'info', 'warning', 'error', 'critical'})
FIELDS = frozenset({'id', 'occurred_at', 'session_id', 'seq', 'level', 'component', 'code', 'version'})
OPTIONAL_FIELDS = frozenset({'operation_id', 'reason', 'frames'})
UUID = re.compile(r'[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
BUILD = re.compile(r'(?:v?[0-9]{1,6}(?:\.[0-9]{1,6}){0,3}|unknown)')
NATIVE_FILE = re.compile(r'native-(?:display|admin)-[0-9]{8}(?:_[0-9]{3,8})?\.jsonl')
SCOPE = re.compile(r'[0-9a-f]{64}')
MAX_NATIVE_FILE_BYTES = 34 * 1024
MAX_NATIVE_FILES = 8
MAX_EVENT_BYTES = 1536
MAX_LOCAL_EVENTS = 192
MAX_ACKS = 3072
MAX_STATE_BYTES = 512 * 1024
BATCH_SIZE = 16
STATE_FILE = 'connector.json'


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _safe_event(event):
    if not isinstance(event, dict) or not FIELDS <= event.keys() <= FIELDS | OPTIONAL_FIELDS:
        return False
    component, code = event['component'], event['code']
    if (not isinstance(component, str) or not isinstance(code, str)
            or code not in EVENT_CODES.get(component, ())
            or not isinstance(event['level'], str) or event['level'] not in LEVELS
            or not _matches(UUID, event['id']) or not _matches(UUID, event['session_id'])
            or not _matches(BUILD, event['version'])
            or type(event['occurred_at']) is not int or not 0 < event['occurred_at'] < 2**53
            or type(event['seq']) is not int or not 0 <= event['seq'] < 2**31):
        return False
    if 'operation_id' in event and not _matches(UUID, event['operation_id']):
        return False
    if 'reason' in event and (not isinstance(event['reason'], str) or event['reason'] not in REASONS):
        return False
    if 'frames' in event:
        frames = event['frames']
        if (not isinstance(frames, list) or not 1 <= len(frames) <= len(FRAMES)
                or any(not isinstance(frame, str) or frame not in FRAMES for frame in frames)):
            return False
    return len(encode(event)) <= MAX_EVENT_BYTES


def enrollment_scope(state):
    anchor, binding, credential = (state.get(key) for key in ('bootstrap', 'binding', 'credential'))
    if not all(isinstance(part, dict) for part in (anchor, binding, credential)) or state.get('revoked'):
        return None
    identifiers = [anchor.get('server_id'), anchor.get('group_id'), binding.get('device_id'),
                   binding.get('request_id')]
    if not all(isinstance(value, str) and 1 <= len(value) <= 128 for value in identifiers):
        return None
    return sha(encode(['windows-diagnostics-v1', *identifiers]))


def open_queue(private, state, shell):
    """Provision an explicit same-user DACL before any diagnostic file exists."""
    scope = enrollment_scope(state)
    if scope is None or os.name != 'nt':
        return None
    parent = Path(private).absolute() / 'diagnostics-v1'
    directory = parent / scope
    try:
        checked = subprocess.run([str(shell), '--check-diagnostic-store', str(directory)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, timeout=3, creationflags=subprocess.CREATE_NO_WINDOW)
        if checked.returncode == 0:
            return WindowsDiagnostics(directory)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


class WindowsDiagnostics:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.scope = self.directory.name
        self.session = uuid.uuid4().hex
        self.sequence = 0
        self.next_upload = 0.0
        self.link_ready = None
        self.lock = threading.Lock()
        self.worker = None
        self.failure = None

    def _state(self):
        path = self.directory / STATE_FILE
        if not path.exists():
            return [], []
        with _plain_path(self.directory, STATE_FILE).open('rb') as stream:
            raw = stream.read(MAX_STATE_BYTES + 1)
        if len(raw) > MAX_STATE_BYTES:
            raise ValueError('diagnostics_state_size')
        value = json.loads(raw)
        if (not isinstance(value, dict) or set(value) != {'events', 'acked'}
                or not isinstance(value['events'], list) or not isinstance(value['acked'], list)):
            raise ValueError('diagnostics_state_shape')
        return ([event for event in value['events'][-MAX_LOCAL_EVENTS:] if _safe_event(event)],
                [item for item in value['acked'][-MAX_ACKS:] if _matches(UUID, item)])

    def _save(self, events, acked):
        raw = encode({'events': events[-MAX_LOCAL_EVENTS:], 'acked': acked[-MAX_ACKS:]})
        if len(raw) <= MAX_STATE_BYTES:
            _atomic_write(self.directory / STATE_FILE, raw)

    def record(self, code, *, level='info', reason=None):
        event = {'id': uuid.uuid4().hex, 'occurred_at': int(time.time()),
                 'session_id': self.session, 'seq': self.sequence,
                 'version': VERSION if _matches(BUILD, VERSION) else 'unknown',
                 'level': level, 'component': 'windows_delivery', 'code': code}
        if reason is not None:
            event['reason'] = reason
        if not _safe_event(event):
            return
        with self.lock:
            now = time.monotonic()
            if code == 'delivery_failed':
                if self.failure is not None and self.failure[0] == reason and now < self.failure[1]:
                    return
                self.failure = reason, now + 60
            self.sequence += 1
            try:
                prior, acked = self._state()
                self._save([*prior, event], acked)
            except (OSError, ValueError, RecursionError):
                pass

    def link(self, ready, *, reason=None):
        if ready == self.link_ready:
            return
        self.link_ready = ready
        self.record('link_ready' if ready else 'link_failed',
                    level='info' if ready else 'warning', reason=reason)

    def _native(self):
        candidates = []
        for path in self.directory.iterdir():
            if not NATIVE_FILE.fullmatch(path.name):
                continue
            try:
                details = path.lstat()
                if _is_link(details) or not path.is_file() or details.st_size > MAX_NATIVE_FILE_BYTES:
                    continue
                candidates.append((details.st_mtime_ns, path.name))
            except OSError:
                continue
        for _, name in sorted(candidates)[-MAX_NATIVE_FILES:]:
            try:
                with _plain_path(self.directory, name).open('rb') as stream:
                    raw = stream.read(MAX_NATIVE_FILE_BYTES + 1)
                if len(raw) > MAX_NATIVE_FILE_BYTES:
                    continue
            except (OSError, ValueError):
                continue
            for line in raw.split(b'\n')[:-1]:  # Do not consume a concurrently appended partial event.
                if not 0 < len(line) <= MAX_EVENT_BYTES:
                    continue
                try:
                    event = json.loads(line.decode('utf-8'))
                    if _safe_event(event):
                        yield event
                except (ValueError, RecursionError):
                    continue

    def _batch(self, prior, acked):
        known = set(acked)
        ready = []
        for event in sorted([*prior, *self._native()],
                            key=lambda item: (item['occurred_at'], item['session_id'], item['seq'])):
            if event['id'] not in known:
                ready.append(event)
                known.add(event['id'])
                if len(ready) == BATCH_SIZE:
                    break
        return ready

    def pending(self):
        try:
            with self.lock:
                return bool(self._batch(*self._state()))
        except (OSError, ValueError, RecursionError):
            return False

    def offer(self, transport):
        """One low-priority upload for an immutable verified-route snapshot."""
        with self.lock:
            if self.next_upload > time.monotonic() or self.worker is not None and self.worker.is_alive():
                return
            self.worker = threading.Thread(target=self._upload, args=(transport,),
                                           name='Kiosk-WindowsDiagnostics', daemon=True)
            try:
                self.worker.start()
            except RuntimeError:
                self.worker = None

    def _upload(self, transport):
        try:
            self.flush(transport())
        except (OSError, ValueError, PackageError, RecursionError):
            pass

    def flush(self, transport):
        """Only acknowledge UUIDs from this exact successful batch."""
        now = time.monotonic()
        try:
            with self.lock:
                if self.next_upload > now:
                    return
                batch = self._batch(*self._state())
                if not batch:
                    return
                self.next_upload = now + 30
            response = transport.diagnostics(batch)
            accepted = response.get('accepted') if isinstance(response, dict) and set(response) == {'accepted'} else None
            sent = {event['id'] for event in batch}
            if (not isinstance(accepted, list) or not all(isinstance(item, str) and item in sent for item in accepted)
                    or len(set(accepted)) != len(accepted)):
                return
            with self.lock:
                prior, acked = self._state()
                self._save(prior, list(dict.fromkeys([*acked, *accepted])))
        except (OSError, ValueError, PackageError, RecursionError):
            # The pinned production client stays usable with earlier servers and when reporting fails.
            pass

    def retain_scopes(self):
        """Keep two prior owned scopes; never erase unrecognised or linked entries."""
        parent = self.directory.parent
        try:
            candidates = []
            for path in parent.iterdir():
                if path == self.directory or not SCOPE.fullmatch(path.name):
                    continue
                details = path.lstat()
                if not _is_link(details) and path.is_dir():
                    candidates.append((details.st_mtime_ns, path))
            for _, path in sorted(candidates, reverse=True)[2:]:
                items = list(path.iterdir())
                if any((_is_link(item.lstat()) or not item.is_file()
                        or (item.name != STATE_FILE and not NATIVE_FILE.fullmatch(item.name)))
                       for item in items):
                    continue
                for item in items:
                    item.unlink()
                path.rmdir()
        except OSError:
            pass
