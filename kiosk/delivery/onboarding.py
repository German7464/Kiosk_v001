"""LAN onboarding exchange and one-use native registration."""

from base64 import b64encode
from hashlib import sha256
import hmac
from pathlib import Path
from queue import Empty, Queue
import re
import secrets
import subprocess
import sys
import threading

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .protocol import DeliveryError, PROFILE, decode, digest, encode, fields
from .state import CREDENTIAL_SECONDS, MAX_DEVICES

LIFETIME = 300
CLOCK_WINDOW = 3600
MAX_REQUESTS = 256
MAX_PEERS = 8
LABEL = re.compile(r'[A-Za-z0-9 ._-]{1,48}')
LEGACY_LOCATOR = re.compile(r'[0-9]{6}')
LOCATOR = re.compile(r'(?:[0-9]{2}|[0-9]{6})')
LEGACY_CODE = re.compile(r'[0-9]{14}')
SHORT_CODE = re.compile(r'([0-9]{2}) ?([ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{4})',
                        re.IGNORECASE | re.ASCII)
IDENTITY = re.compile(r'[0-9a-f]{32}')
FRAME = re.compile(r'[A-Za-z0-9:,-]{1,5700}')
SCHEMA = """
CREATE TABLE IF NOT EXISTS device_onboarding (
 id TEXT PRIMARY KEY, device_id TEXT NOT NULL, locator TEXT NOT NULL,
 label TEXT NOT NULL, context TEXT NOT NULL, group_id TEXT NOT NULL,
 origin TEXT NOT NULL, request BLOB NOT NULL,
 expires INTEGER NOT NULL, phase TEXT NOT NULL, attempt TEXT,
 peer_frames BLOB, profile BLOB, exchange_proof TEXT, sealed_response BLOB,
 ticket_digest TEXT, action TEXT
);
CREATE INDEX IF NOT EXISTS device_onboarding_open_locator ON device_onboarding(locator, expires);
CREATE INDEX IF NOT EXISTS device_onboarding_group_locator ON device_onboarding(group_id, locator, expires);
"""


def checked(pattern, value):
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise DeliveryError('onboarding_input_refused')
    return value


def b64(value):
    return b64encode(value).decode('ascii')


def exchange_context(values):
    parts = [values[key] for key in ('id', 'device_id', 'locator', 'label')]
    if values.get('version') == 2:
        parts = ['kiosk-onboarding-v2', *parts, values['group']]
    return sha256('\n'.join(parts).encode('utf-8')).hexdigest()


def split_code(value):
    if isinstance(value, str):
        short = SHORT_CODE.fullmatch(value)
        if short:
            return short[1], short[2].upper()
        if LEGACY_CODE.fullmatch(value):
            return value[:6], value[6:]
    raise DeliveryError('onboarding_code_refused', 403)


class ApproverPeer:
    """Bounded stdin/stdout adapter for the pinned Bouncy Castle implementation."""

    def __init__(self, path, context, password, round1):
        try:
            self.process = subprocess.Popen(
                [str(path)], cwd=str(path.parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding='ascii',
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            raise DeliveryError('onboarding_peer_unavailable', 503) from None
        self.responses = Queue(maxsize=6)
        threading.Thread(target=self._read, daemon=True).start()
        try:
            self._send('approver', context, password)
            first = checked(FRAME, self._response())
            self._send(round1)
            second = checked(FRAME, self._response())
            self.frames = dict(round1=first, round2=second)
        except Exception:
            self.close()
            raise

    def _read(self):
        try:
            for _ in range(5):
                line = self.process.stdout.readline(6000)
                if not line.endswith('\n'):
                    break
                self.responses.put(line.rstrip('\n'))
        finally:
            self.responses.put(None)

    def _send(self, *lines):
        try:
            for line in lines:
                self.process.stdin.write(line + '\n')
            self.process.stdin.flush()
        except OSError:
            raise DeliveryError('onboarding_proof_refused', 403) from None

    def _response(self):
        try:
            value = self.responses.get(timeout=4)
        except Empty:
            raise DeliveryError('onboarding_peer_unavailable', 503) from None
        if not value:
            raise DeliveryError('onboarding_proof_refused', 403)
        return value

    def finish(self, round2, round3):
        from base64 import b64decode
        self._send(round2)
        outgoing = checked(FRAME, self._response())
        self._send(round3)
        try:
            raw = b64decode(self._response(), validate=True)
        except ValueError:
            raise DeliveryError('onboarding_proof_refused', 403) from None
        if not 1 <= len(raw) <= 384:
            raise DeliveryError('onboarding_proof_refused', 403)
        return outgoing, raw

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.process.stdin.close()
        self.process.stdout.close()


class Onboarding:
    def __init__(self, delivery, profile_ids, peer_path=None, *, peer=ApproverPeer):
        if not isinstance(profile_ids, dict) or set(profile_ids) - {'kiosk', 'tv'}:
            raise ValueError('onboarding_profiles_invalid')
        if any(not isinstance(value, str) or not 1 <= len(value) <= 64
               for value in profile_ids.values()):
            raise ValueError('onboarding_profiles_invalid')
        self.profile_ids = dict(profile_ids)
        self.delivery = delivery
        self.path = Path(peer_path) if peer_path else (
            Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / 'onboarding' / 'KioskOnboardingPeer.exe')
        self.peer = peer
        self.lock = threading.Lock()
        self.peers = {}
        with delivery.connection() as db:
            db.executescript(SCHEMA)

    def _row(self, db, identity):
        row = db.execute('SELECT * FROM device_onboarding WHERE id=?', (identity,)).fetchone()
        if row is None or row['expires'] <= int(self.delivery.clock()):
            raise DeliveryError('onboarding_expired', 410)
        return row

    def start(self, value):
        if not self.path.is_file():
            raise DeliveryError('onboarding_unavailable', 503)
        short = 'version' in value
        fields(value, 'version id device_id label' if short else 'id device_id locator label round1')
        if short and (type(value['version']) is not int or value['version'] != 2):
            raise DeliveryError('onboarding_input_refused')
        identity = checked(IDENTITY, value['id'])
        device = checked(IDENTITY, value['device_id'])
        locator = checked(LEGACY_LOCATOR, value['locator']) if not short else None
        label = checked(LABEL, value['label'])
        if not short:
            checked(FRAME, value['round1'])
        config = self.delivery.configuration()
        group = config['group_id']
        raw = encode(value)
        with self.delivery.connection() as db:
            now = int(self.delivery.clock())
            existing = db.execute('SELECT * FROM device_onboarding WHERE id=?', (identity,)).fetchone()
            if existing is not None:
                if existing['expires'] <= now:
                    raise DeliveryError('onboarding_expired', 410)
                original = decode(bytes(existing['request']))
                if original.get('version') == 2:
                    original.pop('round1', None)
                if (original != value or existing['group_id'] != group
                        or existing['origin'] != config['origin']):
                    raise DeliveryError('onboarding_request_changed', 409)
                if existing['phase'] in ('consumed', 'refused'):
                    raise DeliveryError('onboarding_used', 409)
                if short:
                    return dict(version=2, state='reserved', locator=existing['locator'],
                                group=group, expires=existing['expires'], interval=3)
                return dict(version=1, state='pending', expires=existing['expires'], interval=3)
            db.execute('DELETE FROM device_onboarding WHERE expires<=?', (now - CLOCK_WINDOW,))
            if db.execute('SELECT 1 FROM devices WHERE device_id=?', (device,)).fetchone():
                raise DeliveryError('onboarding_device_exists', 409)
            if short:
                occupied = {row['locator'] for row in db.execute(
                    'SELECT locator FROM device_onboarding '
                    'WHERE group_id=? AND length(locator)=2 AND expires>?', (group, now))}
                locator = next((f'{number:02d}' for number in range(100)
                                if f'{number:02d}' not in occupied), None)
                if locator is None:
                    raise DeliveryError('onboarding_slots_full', 429)
                context = exchange_context(dict(value, locator=locator, group=group))
            else:
                if db.execute('SELECT 1 FROM device_onboarding WHERE group_id=? AND locator=? AND expires>?',
                              (group, locator, now - CLOCK_WINDOW)).fetchone():
                    raise DeliveryError('onboarding_locator_in_use', 409)
                if db.execute('SELECT COUNT(*) FROM device_onboarding '
                              'WHERE group_id=? AND length(locator)=6', (group,)).fetchone()[0] >= MAX_REQUESTS:
                    raise DeliveryError('onboarding_capacity', 429)
                context = exchange_context(value)
            until = now + LIFETIME
            db.execute('INSERT INTO device_onboarding '
                       '(id,device_id,locator,label,context,group_id,origin,request,expires,phase) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?)',
                       (identity, device, locator, label, context, group, config['origin'],
                        raw, until, 'reserved' if short else 'pending'))
        if short:
            return dict(version=2, state='reserved', locator=locator, group=group,
                        expires=until, interval=3)
        return dict(version=1, state='pending', expires=until, interval=3)

    def arm(self, value):
        fields(value, 'id round1')
        identity = checked(IDENTITY, value['id'])
        frame = checked(FRAME, value['round1'])
        config = self.delivery.configuration()
        with self.delivery.connection() as db:
            row = self._row(db, identity)
            request = decode(bytes(row['request']))
            if (request.get('version') != 2 or row['group_id'] != config['group_id']
                    or row['origin'] != config['origin']):
                raise DeliveryError('onboarding_binding_refused', 403)
            if row['phase'] == 'reserved':
                db.execute("UPDATE device_onboarding SET phase='pending', request=? WHERE id=?",
                           (encode(dict(request, round1=frame)), identity))
            elif row['phase'] != 'pending' or request['round1'] != frame:
                raise DeliveryError('onboarding_used', 409)
        return dict(version=2, state='pending', expires=row['expires'], interval=3)

    def _profiles(self, db):
        result = {}
        for mode, identity in self.profile_ids.items():
            row = db.execute('SELECT revision,mode FROM display_profiles WHERE id=?',
                             (identity,)).fetchone()
            if row is not None and row['mode'] == mode:
                result[mode] = dict(id=identity, revision=row['revision'])
        return result

    def review(self, value):
        fields(value, 'locator id' if 'id' in value else 'locator')
        locator = checked(LOCATOR, value['locator'])
        config = self.delivery.configuration()
        with self.delivery.connection(write=False) as db:
            if 'id' in value:
                row = self._row(db, checked(IDENTITY, value['id']))
            else:
                located = db.execute('SELECT id FROM device_onboarding '
                                     'WHERE group_id=? AND origin=? AND locator=? ORDER BY expires DESC',
                                     (config['group_id'], config['origin'], locator)).fetchone()
                if located is None:
                    raise DeliveryError('onboarding_code_refused', 404)
                row = self._row(db, located['id'])
            if (row['locator'] != locator or row['group_id'] != config['group_id']
                    or row['origin'] != config['origin'] or row['phase'] == 'reserved'):
                raise DeliveryError('onboarding_code_refused', 404)
            if row['phase'] != 'pending':
                raise DeliveryError('onboarding_attempt_limit', 429)
            modes = sorted(self._profiles(db))
            return dict(version=1, id=row['id'], device_id=row['device_id'], label=row['label'],
                        group=row['group_id'], expires=row['expires'], modes=modes)

    def approve(self, value):
        fields(value, 'id code site login')
        identity = checked(IDENTITY, value['id'])
        locator, password = split_code(value['code'])
        site = value['site']
        fields(site, 'maintenance_origin maintenance_ca publisher_root')
        config = self.delivery.configuration()
        from kiosk.display.delivery_authority import bootstrap, origin
        now = int(self.delivery.clock())
        if not isinstance(site['maintenance_ca'], str) or not 1 <= len(site['maintenance_ca']) <= 8192:
            raise DeliveryError('onboarding_site_refused', 403)
        origin(site['maintenance_origin'])
        publisher = site['publisher_root']
        if (not isinstance(publisher, dict) or publisher.get('group_id') != config['group_id']
                or publisher.get('origin') != config['origin']):
            raise DeliveryError('onboarding_site_refused', 403)
        bootstrap(config['bootstrap'], now)
        login = value['login']
        if login is not None:
            fields(login, 'name ticket')
            digest(login['ticket'])
            if not isinstance(login['name'], str) or not 1 <= len(login['name']) <= 80:
                raise DeliveryError('onboarding_login_refused', 403)
        attempt = secrets.token_hex(16)
        with self.lock:
            self._prune(now)
            if len(self.peers) >= MAX_PEERS:
                raise DeliveryError('onboarding_capacity', 429)
            with self.delivery.connection() as db:
                row = self._row(db, identity)
                if row['phase'] != 'pending':
                    raise DeliveryError('onboarding_attempt_limit', 429)
                if (row['locator'] != locator or row['group_id'] != config['group_id']
                        or row['origin'] != config['origin']):
                    raise DeliveryError('onboarding_binding_refused', 403)
                modes = self._profiles(db)
                if not modes and login is None:
                    raise DeliveryError('onboarding_no_actions', 403)
                profile = dict(
                    version=1, id=identity, device_id=row['device_id'], group=row['group_id'],
                    expires=row['expires'], bootstrap=config['bootstrap'], **site,
                    ticket=secrets.token_hex(32), modes=sorted(modes), login=login)
                db.execute("UPDATE device_onboarding SET phase='preparing', attempt=?, profile=? WHERE id=?",
                           (attempt, encode(dict(modes, login=login is not None)), identity))
            try:
                request = decode(bytes(row['request']))
                peer = self.peer(self.path, row['context'], password, request['round1'])
                with self.delivery.connection() as db:
                    db.execute("UPDATE device_onboarding SET phase='exchange', peer_frames=? WHERE id=?",
                               (encode(peer.frames), identity))
                self.peers[identity] = (row['expires'], peer, profile)
                expiry = threading.Timer(max(0, row['expires'] - now), self._expire_peer,
                                         args=(identity, peer))
                expiry.daemon = True
                expiry.start()
            except Exception:
                self._refuse(identity)
                if 'peer' in locals():
                    peer.close()
                raise
        return dict(version=1, state='approved')

    def _prune(self, now):
        for identity, (expires, peer, _) in list(self.peers.items()):
            if expires <= now or peer.process.poll() is not None:
                self.peers.pop(identity)
                peer.close()

    def _expire_peer(self, identity, peer):
        with self.lock:
            current = self.peers.get(identity)
            if current is None or current[1] is not peer:
                return
            self.peers.pop(identity)
        peer.close()

    def _refuse(self, identity):
        with self.delivery.connection() as db:
            db.execute("UPDATE device_onboarding SET phase='refused', peer_frames=NULL WHERE id=?",
                       (identity,))

    def poll(self, value):
        fields(value, 'id')
        identity = checked(IDENTITY, value['id'])
        with self.delivery.connection(write=False) as db:
            row = self._row(db, identity)
            if row['phase'] in ('refused', 'consumed'):
                raise DeliveryError('onboarding_used', 409)
            if row['phase'] == 'exchange':
                return dict(version=1, state='exchange', attempt=row['attempt'],
                            **decode(bytes(row['peer_frames'])))
            return dict(version=1, state='pending')

    def exchange(self, value):
        fields(value, 'id attempt round2 round3')
        identity = checked(IDENTITY, value['id'])
        attempt = checked(IDENTITY, value['attempt'])
        round2 = checked(FRAME, value['round2'])
        round3 = checked(FRAME, value['round3'])
        request_proof = sha256(encode(value)).hexdigest()
        with self.delivery.connection() as db:
            row = self._row(db, identity)
            if row['attempt'] != attempt:
                raise DeliveryError('onboarding_binding_refused', 403)
            if row['phase'] == 'sealed' and row['exchange_proof'] == request_proof:
                return decode(bytes(row['sealed_response']))
            if row['phase'] != 'exchange':
                raise DeliveryError('onboarding_attempt_limit', 429)
            db.execute("UPDATE device_onboarding SET phase='processing' WHERE id=?", (identity,))
        with self.lock:
            selected = self.peers.pop(identity, None)
        if selected is None:
            self._refuse(identity)
            raise DeliveryError('onboarding_attempt_limit', 429)
        _, peer, profile = selected
        try:
            confirm, material = peer.finish(round2, round3)
            context = row['context']
            key = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes.fromhex(context),
                       info=b'kiosk-onboarding-v1').derive(material)
            nonce = secrets.token_bytes(12)
            sealed = AESGCM(key).encrypt(nonce, encode(profile), context.encode('ascii'))
            result = dict(version=1, round3=confirm, nonce=b64(nonce), bundle=b64(sealed))
            with self.delivery.connection() as db:
                self._row(db, identity)
                db.execute("UPDATE device_onboarding SET phase='sealed', peer_frames=NULL, "
                           "exchange_proof=?, sealed_response=?, ticket_digest=? WHERE id=?",
                           (request_proof, encode(result), sha256(profile['ticket'].encode()).hexdigest(),
                            identity))
        except Exception:
            self._refuse(identity)
            raise
        finally:
            peer.close()
        return result

    def finish(self, value):
        fields(value, 'id ticket action secret_verifier')
        identity = checked(IDENTITY, value['id'])
        ticket = sha256(digest(value['ticket']).encode()).hexdigest()
        verifier = digest(value['secret_verifier'])
        action = value['action']
        if action not in ('login', 'kiosk', 'tv'):
            raise DeliveryError('onboarding_action_refused', 403)
        config = self.delivery.configuration()
        with self.delivery.connection() as db:
            row = self._row(db, identity)
            if row['phase'] != 'sealed':
                raise DeliveryError('onboarding_used', 409)
            if (not hmac.compare_digest(row['ticket_digest'], ticket)
                    or row['group_id'] != config['group_id'] or row['origin'] != config['origin']):
                raise DeliveryError('onboarding_ticket_refused', 403)
            modes = decode(bytes(row['profile']))
            if action == 'login':
                if modes.get('login') is not True:
                    raise DeliveryError('onboarding_action_refused', 403)
            else:
                mode = modes.get(action)
                if mode is None or self._profiles(db).get(action) != mode:
                    raise DeliveryError('onboarding_action_refused', 403)
            if db.execute('SELECT COUNT(*) FROM devices').fetchone()[0] >= MAX_DEVICES:
                raise DeliveryError('device_capacity', 429)
            device_id = row['device_id']
            if db.execute('SELECT 1 FROM devices WHERE device_id=? OR verifier=?',
                          (device_id, verifier)).fetchone():
                raise DeliveryError('onboarding_device_exists', 409)
            db.execute('INSERT INTO devices VALUES(?,?,?,?,?,0)', (
                device_id, PROFILE, secrets.token_hex(16), verifier,
                int(self.delivery.clock()) + CREDENTIAL_SECONDS))
            if action != 'login':
                db.execute('INSERT INTO device_profiles VALUES (?,?)', (device_id, mode['id']))
            db.execute("UPDATE device_onboarding SET phase='consumed', action=?, sealed_response=NULL,"
                       " ticket_digest=NULL WHERE id=?", (action, identity))
            device = db.execute('SELECT * FROM devices WHERE device_id=?', (device_id,)).fetchone()
        return self.delivery._device(device)
