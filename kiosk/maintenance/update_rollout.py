"""Durable rollout policy for one trusted, admitted software release.

The caller supplies authenticated membership, assigned profiles, and current
installation observations. This module owns assignment and transition decisions.
"""
from __future__ import annotations

import hashlib
import json
import re

from kiosk.core.update_release import compatibility, integer, key_fingerprint, require
from kiosk.delivery.state import MAX_DEVICES

SERVER_TARGETS = {'windows-host', 'windows-server'}
ACTIVE = ('scheduled', 'running', 'halted')
IN_FLIGHT = ('installing', 'pending_user', 'installed')
TRANSITIONS = {
    'queued': {'downloading', 'ready'},
    'downloading': {'ready', 'failed'},
    'ready': {'installing', 'failed'},
    'installing': {'pending_user', 'installed', 'failed'},
    'pending_user': {'installed', 'failed'},
    'installed': {'healthy', 'failed'},
}
IDENTITY_FIELDS = ('target', 'version', 'core_api', 'data_schema', 'application_id',
                   'apk_signer', 'sdk', 'version_code')


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _identifier(value):
    require(isinstance(value, str) and 0 < len(value) <= 128 and value.isprintable()
            and value == value.strip(), 'update_identifier_invalid')
    return value


def _identity(installed):
    if installed is None:
        return None
    require(isinstance(installed, dict), 'update_installed_identity_invalid')
    identity = {}
    for key in IDENTITY_FIELDS:
        if key in installed:
            value = installed[key]
            require(integer(value) or isinstance(value, str) and len(value) <= 255
                    and value.isprintable(), 'update_installed_identity_invalid')
            identity[key] = value
    for key in ('core_api', 'data_schema', 'sdk', 'version_code'):
        require(key not in identity or integer(identity[key]), 'update_installed_identity_invalid')
    for key in ('target', 'version', 'application_id', 'apk_signer'):
        require(key not in identity or isinstance(identity[key], str), 'update_installed_identity_invalid')
    if 'modules' in installed:
        modules = installed['modules']
        require(isinstance(modules, dict) and len(modules) <= 32, 'update_installed_identity_invalid')
        identity['modules'] = {}
        for name, module in modules.items():
            require(isinstance(module, dict), 'update_installed_identity_invalid')
            versions = {key: module[key] for key in ('version', 'data_version') if key in module}
            require(all(integer(value) for value in versions.values()), 'update_installed_identity_invalid')
            identity['modules'][_identifier(name)] = versions
    return identity


def _policy(value, catalog, now):
    require(isinstance(value, dict) and value.keys() <= {
        'mode', 'start', 'end', 'profiles', 'exceptions', 'pilot', 'wave_size',
    }, 'update_policy_invalid')
    mode = value.get('mode')
    start, end = value.get('start'), value.get('end')
    end = catalog['expires'] if end is None else end
    require(mode in ('now', 'schedule', 'defer') and integer(end)
            and now < end <= catalog['expires'], 'update_window_invalid')
    if mode == 'schedule':
        require(integer(start) and start < end, 'update_window_invalid')
    else:
        require(start is None, 'update_window_invalid')
    profiles = value.get('profiles', [])
    exceptions = value.get('exceptions', {})
    wave_size = value.get('wave_size', 1)
    require(isinstance(profiles, list) and len(profiles) <= MAX_DEVICES
            and isinstance(exceptions, dict) and len(exceptions) <= MAX_DEVICES
            and integer(wave_size, MAX_DEVICES), 'update_policy_invalid')
    profiles = list(map(_identifier, profiles))
    require(len(profiles) == len(set(profiles)), 'update_policy_invalid')
    for key, action in exceptions.items():
        _identifier(key)
        require(action in ('allow', 'exclude'), 'update_exception_invalid')
    pilot = value.get('pilot')
    return dict(mode=mode, start=start, end=end, profiles=sorted(profiles),
                exceptions=exceptions, pilot=None if pilot is None else _identifier(pilot),
                wave_size=wave_size)


def _inventory(group, inventory, policy, catalog):
    records = {}
    servers = {}
    for row in inventory:
        if row['group'] != group:
            continue
        device_id = _identifier(row['id'])
        profile = _identifier(row['profile'])
        require(device_id not in records, 'update_inventory_duplicate')
        installed = _identity(row.get('installed'))
        target = installed.get('target') if installed is not None else None
        order = row.get('server_order')
        if target in SERVER_TARGETS:
            require(order is None or integer(order), 'update_server_order_invalid')
            servers[device_id] = order
        else:
            require(order is None, 'update_server_order_invalid')
        selected = not policy['profiles'] or profile in policy['profiles']
        exception = policy['exceptions'].get(device_id)
        if exception == 'exclude' or (not selected and exception != 'allow'):
            reason = 'update_device_excluded' if exception == 'exclude' else 'update_profile_excluded'
        elif installed is None:
            reason = 'update_identity_unavailable'
        elif target not in catalog['targets']:
            reason = 'update_wrong_target'
        else:
            reason = compatibility(target, catalog['targets'][target], installed)
        expected = None
        if target in catalog['targets']:
            signed_target = catalog['targets'][target]
            expected = {key: signed_target[key] for key in (*IDENTITY_FIELDS, 'modules')
                        if key in signed_target}
            expected['target'] = target
        records[device_id] = dict(id=device_id, profile=profile, installed=installed,
                                  target=target, expected=expected, reason=reason, phase=None)
    require(policy['exceptions'].keys() <= records.keys(), 'update_exception_outside_group')
    require(len(servers) < 2 or (None not in servers.values()
            and len(set(servers.values())) == len(servers)), 'update_server_order_required')
    return records, sorted(servers, key=lambda device_id: (servers[device_id] or 0, device_id))


def _phases(records, servers, policy):
    eligible = {key for key, row in records.items() if row['reason'] is None}
    if policy['mode'] == 'defer':
        return None
    pilot = policy['pilot']
    if pilot not in eligible:
        return 'update_pilot_required'
    server_updates = [device_id for device_id in servers if device_id in eligible]
    if pilot in server_updates and pilot != server_updates[0]:
        return 'update_server_order_required'
    clients = sorted(eligible.difference(servers, {pilot}))
    remaining = [device_id for device_id in server_updates if device_id != pilot]
    size = policy['wave_size']
    waves = [[pilot], *([device_id] for device_id in remaining),
             *(clients[start:start + size] for start in range(0, len(clients), size))]
    for phase, wave in enumerate(waves):
        for device_id in wave:
            records[device_id]['phase'] = phase
    return None


class UpdateRollout:
    def __init__(self, store):
        self.store = store
        with store.connection(write=True) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS update_rollout (
                    id TEXT PRIMARY KEY, group_id TEXT NOT NULL, plan TEXT NOT NULL,
                    state TEXT NOT NULL, created INTEGER NOT NULL
                )""")
            db.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS update_rollout_one_active
                ON update_rollout ((1)) WHERE state IN ('scheduled', 'running', 'halted')
                """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS update_rollout_participant (
                    operation_id TEXT NOT NULL, id TEXT NOT NULL, state TEXT NOT NULL,
                    detail TEXT, PRIMARY KEY(operation_id, id)
                )""")

    def _plan(self, group, inventory, policy, release_id, catalog, now):
        _identifier(group)
        require(catalog is not None, 'update_release_required')
        policy = _policy(policy, catalog, now)
        records, servers = _inventory(group, inventory, policy, catalog)
        blocker = _phases(records, servers, policy)
        plan = dict(schema=1, group=group, release_id=release_id, sequence=catalog['sequence'],
                    policy=policy, servers=servers, participants=[records[key] for key in sorted(records)],
                    blocker=blocker)
        plan['id'] = hashlib.sha256(_encoded(plan).encode('utf-8')).hexdigest()
        return plan

    def preview(self, group, inventory, policy):
        release_id, catalog = self.store.current()
        return self._plan(group, inventory, policy, release_id, catalog, int(self.store.clock()))

    @staticmethod
    def _active(db):
        return db.execute("""
            SELECT * FROM update_rollout WHERE state IN ('scheduled', 'running', 'halted')
            """).fetchone()

    def require_import_slot(self, db):
        """Check release replacement while holding the release-head write transaction."""
        require(self._active(db) is None, 'update_rollout_busy')

    @staticmethod
    def _rows(db, operation_id):
        return {row['id']: row for row in db.execute(
            'SELECT * FROM update_rollout_participant WHERE operation_id=?', (operation_id,),
        )}

    def _authority(self, db, catalog, plan):
        head = self.store._head(db)
        now = self.store._time(head)
        require(catalog is not None and head['public_key'] is not None
                and key_fingerprint(head['public_key']) == catalog['signer']
                and head['release_id'] == plan['release_id']
                and head['sequence'] == plan['sequence'] == catalog['sequence'],
                'update_release_changed')
        require(catalog['issued'] <= now < catalog['expires'], 'release_expired_or_future')
        db.execute('UPDATE release_head SET observed=? WHERE singleton=1', (now,))
        return now

    def start(self, group, inventory, policy, reviewed_id):
        release_id, catalog = self.store.current()
        with self.store.connection(write=True) as db:
            plan = self._plan(group, inventory, policy, release_id, catalog, int(self.store.clock()))
            require(plan['id'] == reviewed_id, 'update_review_changed')
            require(plan['blocker'] is None, plan['blocker'])
            now = self._authority(db, catalog, plan)
            operation = db.execute('SELECT * FROM update_rollout WHERE id=?', (reviewed_id,)).fetchone()
            if operation is not None:
                return self._status(db, operation)
            mode = plan['policy']['mode']
            if mode != 'defer':
                active = self._active(db)
                if active is not None:
                    old_plan = json.loads(active['plan'])
                    peers = self._rows(db, active['id'])
                    expired = now >= old_plan['policy']['end'] or old_plan['release_id'] != release_id
                    require(expired and active['state'] != 'halted'
                            and all(row['state'] not in IN_FLIGHT for row in peers.values()),
                            'update_rollout_busy')
                    db.execute('UPDATE update_rollout SET state=? WHERE id=?', ('expired', active['id']))
            state = {'now': 'running', 'schedule': 'scheduled', 'defer': 'deferred'}[mode]
            db.execute('INSERT INTO update_rollout VALUES (?,?,?,?,?)',
                       (reviewed_id, group, _encoded(plan), state, now))
            db.executemany('INSERT INTO update_rollout_participant VALUES (?,?,?,NULL)',
                           [(reviewed_id, row['id'], 'queued') for row in plan['participants']
                            if row['phase'] is not None])
            return self._status(db, self._operation(db, group, reviewed_id))

    @staticmethod
    def _operation(db, group, operation_id):
        operation = db.execute('SELECT * FROM update_rollout WHERE id=? AND group_id=?',
                               (operation_id, group)).fetchone()
        require(operation is not None, 'update_operation_unknown')
        return operation

    def _status(self, db, operation):
        plan = json.loads(operation['plan'])
        progress = self._rows(db, operation['id'])
        return dict(operation_id=operation['id'], state=operation['state'], created=operation['created'],
                    plan=plan, progress={key: dict(state=row['state'],
                                                 detail=json.loads(row['detail']) if row['detail'] else None)
                                         for key, row in progress.items()})

    def status(self, group, operation_id):
        with self.store.connection() as db:
            db.execute('BEGIN')
            return self._status(db, self._operation(db, group, operation_id))

    def latest(self, group):
        """Recover the active operation first, or the latest recorded choice."""
        with self.store.connection() as db:
            db.execute('BEGIN')
            row = db.execute("""
                SELECT * FROM update_rollout WHERE group_id=?
                ORDER BY (state IN ('scheduled', 'running', 'halted')) DESC, rowid DESC
                LIMIT 1
                """, (group,)).fetchone()
            return self._status(db, row) if row is not None else None

    def _window(self, db, operation, catalog, plan, participant, rows, servers_healthy):
        now = self._authority(db, catalog, plan)
        policy = plan['policy']
        lower = operation['created'] if policy['start'] is None else policy['start']
        if operation['state'] not in ('running', 'scheduled') or not lower <= now < policy['end']:
            return False
        phase = participant['phase']
        if any(other['phase'] is not None and other['phase'] < phase
               and rows[other['id']]['state'] != 'healthy' for other in plan['participants']):
            return False
        if participant['target'] in SERVER_TARGETS and len(plan['servers']) > 1:
            peers = set(plan['servers']).difference({participant['id']})
            if not peers.intersection(servers_healthy):
                return False
        return True

    @staticmethod
    def _participant(plan, participant_id, profile):
        return next((row for row in plan['participants'] if row['id'] == participant_id
                     and row['profile'] == profile and row['phase'] is not None), None)

    def offer(self, group, participant_id, profile, installed, *, servers_healthy=()):
        release_id, catalog = self.store.current()
        with self.store.connection(write=True) as db:
            operation = self._active(db)
            if operation is None or operation['group_id'] != group:
                return None
            plan = json.loads(operation['plan'])
            if plan['release_id'] != release_id:
                return None
            participant = self._participant(plan, participant_id, profile)
            if participant is None or participant['installed'] != _identity(installed):
                return None
            rows = self._rows(db, operation['id'])
            state = rows[participant_id]['state']
            if state not in ('queued', 'downloading', 'ready') or not self._window(
                    db, operation, catalog, plan, participant, rows, servers_healthy):
                return None
            target = participant['target']
            return dict(operation_id=operation['id'], release_id=release_id, sequence=plan['sequence'],
                        target=target, metadata=catalog['targets'][target], state=state)

    def report(self, group, operation_id, participant_id, profile, state, *, proof=None,
               reason=None, servers_healthy=(), installed=None):
        if state in ('downloading', 'ready', 'installing'):
            release_id, catalog = self.store.current()
        else:
            release_id, catalog = None, None
        with self.store.connection(write=True) as db:
            operation = self._operation(db, group, operation_id)
            plan = json.loads(operation['plan'])
            participant = self._participant(plan, participant_id, profile)
            require(participant is not None, 'update_participant_unknown')
            rows = self._rows(db, operation_id)
            before = rows[participant_id]
            detail = self._detail(state, proof, reason, participant)
            detail = _encoded(detail) if detail is not None else None
            if before['state'] == state:
                require(before['detail'] == detail, 'update_report_conflict')
                return dict(state=state, transitioned=False)
            require(operation['state'] in ACTIVE and state in TRANSITIONS.get(before['state'], ()),
                    'update_transition_refused')
            if before['state'] not in IN_FLIGHT:
                # Failure reporting from a released phase may halt the wave.
                # Preserve these diagnostics even after its window closed.
                if state == 'failed':
                    require(before['state'] in ('downloading', 'ready'), 'update_transition_refused')
                else:
                    require(release_id == plan['release_id'], 'update_release_changed')
                    require(participant['installed'] == _identity(installed), 'update_identity_changed')
                    require(self._window(db, operation, catalog, plan, participant, rows, servers_healthy),
                            'update_activation_not_allowed')
            db.execute('UPDATE update_rollout_participant SET state=?,detail=? WHERE operation_id=? AND id=?',
                       (state, detail, operation_id, participant_id))
            if state == 'failed':
                db.execute('UPDATE update_rollout SET state=? WHERE id=?', ('halted', operation_id))
            elif state == 'healthy' and all(key == participant_id or row['state'] == 'healthy'
                                          for key, row in rows.items()):
                db.execute('UPDATE update_rollout SET state=? WHERE id=?', ('completed', operation_id))
            elif operation['state'] == 'scheduled':
                db.execute('UPDATE update_rollout SET state=? WHERE id=?', ('running', operation_id))
            return dict(state=state, transitioned=True)

    @staticmethod
    def _detail(state, proof, reason, participant):
        if state == 'failed':
            require(proof is None and isinstance(reason, str) and re.fullmatch('[a-z0-9_]{1,64}', reason),
                    'update_failure_reason_required')
            return {'reason': reason}
        require(reason is None and (proof is None or state == 'healthy'), 'update_report_invalid')
        if state != 'healthy':
            return None
        require(isinstance(proof, dict) and proof.keys() == {'installed', 'runtime_healthy', 'data_preserved'}
                and proof['runtime_healthy'] is True and proof['data_preserved'] is True,
                'update_health_required')
        observed = _identity(proof['installed'])
        require(observed is not None and _matches_health(participant, observed), 'update_health_identity_mismatch')
        return dict(installed=observed, runtime_healthy=True, data_preserved=True)

    def cancel(self, group, operation_id):
        with self.store.connection(write=True) as db:
            operation = self._operation(db, group, operation_id)
            if operation['state'] != 'cancelled':
                states = self._rows(db, operation_id)
                require(operation['state'] in (*ACTIVE, 'deferred')
                        and all(row['state'] not in IN_FLIGHT for row in states.values()),
                        'update_cancel_refused')
                db.execute('UPDATE update_rollout SET state=? WHERE id=?', ('cancelled', operation_id))
            return self._status(db, self._operation(db, group, operation_id))


def _matches_health(participant, observed):
    expected = participant['expected']
    return all(observed.get(key) == value for key, value in expected.items())
