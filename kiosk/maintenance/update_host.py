"""Local same-schema activation for the combined Windows host installation."""
from __future__ import annotations

from contextlib import closing
import ctypes
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import ssl
import stat
import sys
from urllib.parse import urlsplit
import zipfile

from kiosk.core.update import (_duplicate_guard, copy_directory, new_transaction_id,
                               rollback_directories, swap_directories, verify_snapshot)
from kiosk.core.update_owner import Owner
from kiosk.core.update_release import (DIGEST, MAX_FILE, VERSION, compatibility, file_entry,
                                       integer, require, shape)
from kiosk.launcher.storage import atomic_json, safe_local_path
from kiosk.launcher.windows import administrator
from kiosk.publication.authority import origin

from . import deployment
from .update_store import MIN_FREE

SIDES = ('content', 'maintenance')
HOST_EXE = 'KioskMaintenanceHost.exe'
REQUIRED_FILES = {HOST_EXE, 'package.json', 'caddy/caddy.exe'}
BACKUP_DIRS = ('content/config', 'content/data', 'content/tls',
               'maintenance/config', 'maintenance/data', 'maintenance/tls', 'public')
DATABASES = ('content/data/instance/kiosk.sqlite', 'content/data/workspace.sqlite',
             'content/data/delivery/delivery.sqlite', 'maintenance/data/maintenance.sqlite')
MAX_MEMBERS = 10_000
META_LIMIT = 128 * 1024
TERMINAL = {'healthy', 'recovered', 'refused'}
MEMBER_PART = re.compile(r'[A-Za-z0-9._+ -]+')
RESERVED = re.compile(r'(?i)CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9]')


def _read_json(path):
    path = safe_local_path(path)
    _plain(path, directory=False)
    with path.open('rb') as stream:
        body = stream.read(META_LIMIT + 1)
    require(len(body) <= META_LIMIT, 'host_metadata_limit')
    return json.loads(body, object_pairs_hook=_duplicate_guard)


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _stamp(value):
    data = json.dumps(value, sort_keys=True, separators=(',', ':'), default=repr).encode()
    return hashlib.sha256(data).hexdigest()


def _plain(path, *, directory):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    require(kind(info.st_mode) and not (getattr(info, 'st_file_attributes', 0)
                                      & stat.FILE_ATTRIBUTE_REPARSE_POINT),
            'host_path_refused')
    if not directory:
        require(info.st_nlink == 1, 'host_path_refused')
    return info


def _files(root):
    root = safe_local_path(root)
    _plain(root, directory=True)
    for folder, directories, files in os.walk(root, followlinks=False):
        current = Path(folder)
        for name in sorted(directories):
            _plain(current / name, directory=True)
        for name in sorted(files):
            path = current / name
            yield path, _plain(path, directory=False).st_size


def _inventory(root):
    return {path.relative_to(root).as_posix(): _digest(path) for path, _ in _files(root)}


def _copy_durable(source, destination):
    with source.open('rb') as reader, destination.open('xb') as writer:
        shutil.copyfileobj(reader, writer, length=1024 * 1024)
        writer.flush()
        os.fsync(writer.fileno())


def _database_facts(root):
    schemas = {}
    publications = {}
    for relative in DATABASES:
        path = safe_local_path(root / relative)
        _plain(path, directory=False)
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            require(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)],
                    'host_database_integrity_failed')
            schemas[relative] = (db.execute('PRAGMA user_version').fetchone(),
                                 db.execute('PRAGMA application_id').fetchone(),
                                 db.execute('SELECT type,name,tbl_name,sql FROM sqlite_schema '
                                            'ORDER BY type,name').fetchall())
            if relative.endswith('/workspace.sqlite'):
                publications['workspace_heads'] = db.execute('SELECT id FROM heads ORDER BY id').fetchall()
            elif relative.endswith('/delivery.sqlite'):
                publications['events'] = db.execute(
                    'SELECT profile,generation,package_id,metadata_hash FROM assignments ORDER BY profile'
                ).fetchall()
                publications['pages'] = db.execute(
                    'SELECT device_id,generation,plan_id,package_id,metadata_hash,revision_sha256 '
                    'FROM page_assignments ORDER BY device_id'
                ).fetchall()
    public = _read_json(root / 'content/data/delivery/public.json')
    publications['delivery_identity'] = {key: public[key] for key in ('group_id', 'server_id', 'origin')}
    return {'schema': _stamp(schemas), 'publication': _stamp(publications)}


@dataclass(frozen=True)
class Service:
    root: Path
    side: str
    name: str
    identity: str
    origin: str
    node: str

    @property
    def app(self):
        return self.root / 'app' / self.side

    @property
    def config(self):
        return self.root / self.side / 'config' / (self.side + '.json')

    @property
    def arguments(self):
        return [str(self.app / HOST_EXE), 'run',
                '--config', str(self.config), '--side', self.side,
                '--caddy', str(self.app / 'caddy' / 'caddy.exe'),
                '--service-name', self.name, '--log',
                str(self.root / self.side / 'logs' / 'service.log')]


def _validate_binding(service, arguments, account):
    # SCM service_create explicitly supplies each argument, including the
    # current side's Caddy and config paths. Extra arguments are refused.
    actual = [item.casefold() for item in arguments]
    wanted = [item.casefold() for item in service.arguments]
    require(actual == wanted and account.casefold() == deployment.identity_account(
        service.identity).casefold(), 'host_service_binding_mismatch')


class WindowsHostOperations:
    """SCM and strict HTTPS operations used by the independent local executor."""

    @staticmethod
    def context(root):
        require(administrator(), 'host_elevation_required')
        app = root / 'app'
        require(not Path(sys.executable).resolve().is_relative_to(app)
                and not Path.cwd().resolve().is_relative_to(app),
                'host_independent_process_required')

    @staticmethod
    def owner(path):
        return closing(Owner(path))

    @staticmethod
    def protect(path):
        deployment.set_security(path, deployment.sddl(), recursive=False)

    @staticmethod
    def grant_read(path, service):
        deployment.grant_identity_read(path, service.identity)

    @staticmethod
    def grant_version_read(path, content, maintenance):
        deployment.grant_version_read(path, content.identity, maintenance.identity)

    @staticmethod
    def verify(service):
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            rf'SYSTEM\CurrentControlSet\Services\{service.name}') as key:
            command = winreg.QueryValueEx(key, 'ImagePath')[0]
            account = winreg.QueryValueEx(key, 'ObjectName')[0]
        # Reject unquoted executable paths with spaces before parsing. The
        # service manager and the argv parser otherwise disagree on the image.
        require(isinstance(command, str) and command.startswith('"') and isinstance(account, str),
                'host_service_binding_mismatch')
        parser = ctypes.windll.shell32.CommandLineToArgvW
        parser.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
        parser.restype = ctypes.POINTER(ctypes.c_wchar_p)
        count = ctypes.c_int()
        argv = parser(command, ctypes.byref(count))
        require(bool(argv), 'host_service_binding_mismatch')
        try:
            _validate_binding(service, list(argv[:count.value]), account)
        finally:
            free = ctypes.windll.kernel32.LocalFree
            free.argtypes = [ctypes.c_void_p]
            free.restype = ctypes.c_void_p
            free(argv)

    @staticmethod
    def status(service):
        return deployment.service_status(service.name)

    @staticmethod
    def stop(service):
        deployment.service_stop(service.name)

    @staticmethod
    def start(service):
        deployment.service_start(service.name)

    @staticmethod
    def health(service):
        connection = urlsplit(service.origin)
        context = ssl.create_default_context(cafile=str(service.root / 'public' / 'root-ca.pem'))
        path = '/kiosk' if service.side == 'content' else '/api/health'
        with closing(http.client.HTTPSConnection(connection.hostname, connection.port,
                                                context=context, timeout=5)) as client:
            client.request('GET', path, headers={'Cache-Control': 'no-cache'})
            with client.getresponse() as response:
                require(response.status == 200, 'host_https_health_failed')
                body = response.read(META_LIMIT + 1)
                require(0 < len(body) <= META_LIMIT, 'host_https_health_failed')
        if service.side == 'maintenance':
            value = json.loads(body, object_pairs_hook=_duplicate_guard)
            placement = value.get('placement') or {}
            require(value.get('version') == 1 and value.get('state') == 'ready'
                    and placement.get('active') == 1 and placement.get('mode') == 'combined'
                    and placement.get('side') == service.side
                    and placement.get('node') == service.node
                    and placement.get('origin') == service.origin,
                    'host_https_identity_mismatch')


def _copy_archive(source, destination, entry):
    source = safe_local_path(source)
    require(_plain(source, directory=False).st_size == entry['size'], 'host_archive_size_mismatch')
    with source.open('rb') as reader, destination.open('xb') as writer:
        remaining = entry['size']
        while remaining:
            chunk = reader.read(min(remaining, 1024 * 1024))
            require(bool(chunk), 'host_archive_size_mismatch')
            writer.write(chunk)
            remaining -= len(chunk)
        require(not reader.read(1), 'host_archive_size_mismatch')
        writer.flush()
        os.fsync(writer.fileno())
    require(file_entry(destination) == entry, 'host_archive_hash_mismatch')


def _members(archive):
    members = archive.infolist()
    require(0 < len(members) <= MAX_MEMBERS, 'host_archive_members')
    files, directories = set(), {}
    names = set()
    for item in members:
        name = item.orig_filename
        parts = name.split('/')
        require(len(name) <= 512 and all(MEMBER_PART.fullmatch(part)
                and not part.endswith(('.', ' '))
                and not RESERVED.fullmatch(part.partition('.')[0].rstrip(' ')) for part in parts),
                'host_archive_path_refused')
        require(item.compress_type == zipfile.ZIP_STORED and item.compress_size == item.file_size
                and not item.flag_bits & 1 and not item.is_dir()
                and stat.S_IFMT(item.external_attr >> 16) in (0, stat.S_IFREG),
                'host_archive_member_refused')
        path = name.casefold()
        require(path not in files and path not in directories, 'host_archive_duplicate_path')
        for index in range(1, len(parts)):
            parent = '/'.join(parts[:index])
            normalized = parent.casefold()
            require(normalized not in files and directories.setdefault(normalized, parent) == parent,
                    'host_archive_duplicate_path')
        files.add(path)
        names.add(name)
    require(REQUIRED_FILES <= names and sum(item.file_size for item in members) <= MAX_FILE,
            'host_archive_members')
    return members


def _extract(source, target):
    with zipfile.ZipFile(source) as archive:
        members = _members(archive)
        target.mkdir()
        for item in members:
            path = target / item.filename
            path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(item) as reader, path.open('xb') as writer:
                shutil.copyfileobj(reader, writer, length=1024 * 1024)
                writer.flush()
                os.fsync(writer.fileno())


def _identity(directory):
    path = safe_local_path(directory)
    require(all((safe_local_path(path / name)).is_file() for name in REQUIRED_FILES),
            'host_binary_missing')
    return _version_identity(path / 'package.json')


def _version_identity(marker):
    manifest = _read_json(marker)
    require(shape(manifest, {'product', 'version', 'core_api', 'data_schema', 'modules'})
            and manifest['product'] == 'kiosk-maintenance-host'
            and isinstance(manifest['version'], str) and VERSION.fullmatch(manifest['version'])
            and integer(manifest['core_api'], 65535) and integer(manifest['data_schema'], 65535)
            and shape(manifest['modules'], {'events'})
            and shape(manifest['modules']['events'], {'version', 'data_version'})
            and all(integer(value, 65535) for value in manifest['modules']['events'].values()),
            'host_identity_invalid')
    return {'target': 'windows-host',
            **{name: manifest[name] for name in ('version', 'core_api', 'data_schema', 'modules')}}


class HostUpdate:
    """Activate a reviewed release or recover an interrupted same-schema swap."""

    def __init__(self, root, *, store=None, operations=None):
        self.root = safe_local_path(root)
        self.store = store
        self.ops = operations if operations is not None else WindowsHostOperations()
        self.work = safe_local_path(self.root / 'admin-only' / 'software-host')
        self.app = safe_local_path(self.root / 'app')
        self.journal = self.work / 'activation.json'
        self.install = self.root / 'install.json'

    def _services(self):
        install = _read_json(self.install)
        require(install['version'] == 1 and install['mode'] == 'combined'
                and Path(install['root']).is_absolute()
                and safe_local_path(install['root']) == self.root, 'host_installation_mismatch')
        ca = safe_local_path(self.root / 'public' / 'root-ca.pem')
        require(_digest(ca) == install['ca_sha256'], 'host_ca_changed')
        services = []
        for side in SIDES:
            name, identity = install[side + '_service'], install[side + '_identity']
            require(isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', name),
                    'host_service_name_invalid')
            deployment.identity_sid(identity)
            url = install[side + '_origin']
            origin(url)
            service = Service(self.root, side, name, identity, url, install['node'])
            config = _read_json(service.config)
            require(safe_local_path(config['TLS']['ca']) == ca, 'host_ca_changed')
            self._validate_data_paths(service, config, install['content_origin'])
            self.ops.verify(service)
            services.append(service)
        first, second = services
        require(first.name.casefold() != second.name.casefold() and first.identity != second.identity
                and first.origin != second.origin, 'host_service_pair_invalid')
        return services

    def _validate_data_paths(self, service, config, content_origin):
        if service.side == 'content':
            assignments = {
                'DATABASE_PATH': 'content/data/instance/kiosk.sqlite',
                'INSTANCE_DIR': 'content/data/instance',
                'PUBLIC_UPLOAD_DIR': 'content/data/static/uploads',
                'PRIVATE_UPLOAD_DIR': 'content/data/instance/uploads',
                'DEVICE_DELIVERY_ROOT': 'content/data/delivery',
            }
            require(safe_local_path(config['ROAMING_WORKSPACE']['database'])
                    == self.root / 'content/data/workspace.sqlite'
                    and config['ROAMING_WORKSPACE']['origin'] == service.origin, 'host_data_paths_refused')
        else:
            assignments = {'MAINTENANCE_DATABASE': 'maintenance/data/maintenance.sqlite',
                           'MAINTENANCE_SECRETS_DIR': 'maintenance/data/secrets'}
            require(config['MAINTENANCE_ORIGIN'] == service.origin
                    and config['CONTENT_ORIGIN'] == content_origin,
                    'host_installation_mismatch')
        require(all(safe_local_path(config[key]) == self.root / relative
                    for key, relative in assignments.items()), 'host_data_paths_refused')

    def _installed(self, services):
        first, second = (_identity(service.app) for service in services)
        require(first == second, 'host_installed_versions_disagree')
        return first

    def installed(self):
        return self._installed(self._services())

    def review_identity(self):
        """The service can read version markers. The executor verifies the pair separately."""
        first, second = (_version_identity(self.app / side / 'package.json') for side in SIDES)
        require(first == second, 'host_installed_versions_disagree')
        return first

    def _begin(self):
        self.ops.context(self.root)
        require(self.work.parent.is_dir(), 'host_installation_mismatch')
        self.work.mkdir(exist_ok=True)
        self.ops.protect(self.work)
        return self.ops.owner(safe_local_path(self.work / 'activation.owner'))

    def _admitted(self, release_id):
        require(self.store is not None and isinstance(release_id, str)
                and DIGEST.fullmatch(release_id), 'host_release_required')
        current, catalog = self.store.current()
        require(current == release_id and catalog is not None and 'windows-host' in catalog['targets'],
                'host_release_changed')
        return catalog['targets']['windows-host']

    def _record(self, state, phase, **changes):
        state.update(changes, phase=phase)
        atomic_json(self.journal, state)
        if phase in TERMINAL:
            atomic_json(self.work / state['transaction'] / 'result.json', state)
        return state

    def _read_state(self):
        if not self.journal.exists():
            return None
        value = _read_json(self.journal)
        require(value.get('schema') == 1 and isinstance(value.get('transaction'), str)
                and re.fullmatch(r'[0-9a-f]{16}', value['transaction']), 'host_journal_invalid')
        return value

    def _space(self, extra):
        backup_size = sum(size for relative in BACKUP_DIRS
                          for _, size in _files(self.root / relative))
        require(shutil.disk_usage(self.work).free >= backup_size + extra + MIN_FREE, 'host_low_space')

    def _backup(self, destination):
        self._space(0)
        destination.mkdir()
        for relative in BACKUP_DIRS:
            source, saved = self.root / relative, destination / relative
            expected = _inventory(source)
            for name in expected:
                target = saved / name
                target.parent.mkdir(parents=True, exist_ok=True)
                _copy_durable(safe_local_path(source / name), target)
            verify_snapshot(saved, {'files': expected})
            require(_inventory(source) == expected, 'host_backup_source_changed')
        install = destination / 'install.json'
        _copy_durable(self.install, install)
        require(_digest(install) == _digest(self.install), 'host_backup_source_changed')
        return _database_facts(destination)

    def _stop(self, services):
        for service in reversed(services):
            self.ops.verify(service)
            self.ops.stop(service)
            require(self.ops.status(service) == 'stopped', 'host_stop_failed')

    def _health(self, services):
        for service in services:
            self.ops.verify(service)
            require(self.ops.status(service) == 'running', 'host_service_unready')
            self.ops.health(service)

    def _start(self, services):
        for service in services:
            self.ops.verify(service)
            if self.ops.status(service) == 'stopped':
                self.ops.start(service)
        self._health(services)

    def activate(self, release_id, *, authorize):
        """Verify and stage a release before invoking the caller's activation authorization."""
        with self._begin():
            prior = self._read_state()
            require(prior is None or prior['phase'] in TERMINAL, 'host_recovery_required')
            services = self._services()
            installed = self._installed(services)
            service_states = {service.side: self.ops.status(service) for service in services}
            require(set(service_states.values()) <= {'running', 'stopped'}, 'host_service_unready')
            self._health([service for service in services if service_states[service.side] == 'running'])
            if prior and prior['phase'] == 'healthy' and prior['release_id'] == release_id:
                require(set(service_states.values()) == {'running'}, 'host_service_unready')
                require(installed == prior['expected'] and _stamp(_inventory(self.app)) == prior['candidate'],
                        'host_candidate_integrity_failed')
                return prior
            require({path.name for path in self.app.iterdir()} == set(SIDES),
                    'host_binary_layout_refused')
            target = self._admitted(release_id)
            reason = compatibility('windows-host', target, installed)
            require(reason is None, reason)
            entry = target['files']['host.zip']
            self._space(3 * entry['size'])
            transaction = new_transaction_id()
            work = self.work / transaction
            work.mkdir()
            self.ops.protect(work)
            archive = work / 'host.zip'
            source = self.store.root / release_id / 'windows-host' / 'host.zip'
            _copy_archive(source, archive, entry)
            stage = work / 'stage-app'
            stage.mkdir()
            _extract(archive, stage / 'content')
            expected = {key: target[key] if key != 'target' else 'windows-host' for key in installed}
            require(_identity(stage / 'content') == expected, 'host_candidate_identity_mismatch')
            inventory = _inventory(stage / 'content')
            copy_directory(stage / 'content', stage / 'maintenance')
            for service in services:
                side_stage = stage / service.side
                verify_snapshot(side_stage, {'files': inventory})
                self.ops.grant_read(side_stage, service)
            self.ops.grant_version_read(stage / 'content' / 'package.json', *services)
            state = dict(schema=1, transaction=transaction, release_id=release_id,
                         installed=installed, expected=expected,
                         previous_services=service_states,
                         installation_sha256=_digest(self.install),
                         previous=_stamp(_inventory(self.app)),
                         candidate=_stamp(_inventory(stage)), backup=None)
            self._record(state, 'prepared')
            try:
                require(self._admitted(release_id) == target, 'host_release_changed')
                require(authorize() is not False, 'host_activation_not_authorized')
            except BaseException:
                self._record(state, 'refused')
                raise
            self._record(state, 'quiescing')
            try:
                self._stop(services)
                backup = self._backup(work / 'data-backup')
                require(self._admitted(release_id) == target, 'host_release_changed')
                self._record(state, 'swapping', backup=backup)
                swap_directories(stage, self.app, work / 'old-app')
                require(self._installed(services) == expected, 'host_candidate_identity_mismatch')
                require(_stamp(_inventory(self.app)) == state['candidate'],
                        'host_candidate_integrity_failed')
                self._start(services)
                require(_database_facts(self.root) == backup, 'host_data_continuity_failed')
                return self._record(state, 'healthy', proof={
                    'installed': expected, 'runtime_healthy': True, 'data_preserved': True,
                })
            except Exception:
                self._recover(services, state)
                raise

    def recover(self):
        """Recover compatible prior binaries while retaining all data and journals."""
        with self._begin():
            state = self._read_state()
            if state is None or state['phase'] in TERMINAL:
                return state
            if state['phase'] == 'prepared':
                return self._record(state, 'refused')
            return self._recover(self._services(), state)

    def _recover(self, services, state):
        restarting = False
        stops_confirmed = False
        try:
            require(_digest(self.install) == state['installation_sha256'], 'host_installation_changed')
            self._stop(services)
            stops_confirmed = True
            backup = state['backup']
            current_facts = _database_facts(self.root)
            require(backup is None or current_facts['schema'] == backup['schema'],
                    'host_recovery_schema_refused')
            work = safe_local_path(self.work / state['transaction'])
            self._record(state, 'recovering')
            self._restore_app(work, state)
            require(self._installed(services) == state['installed'], 'host_recovery_identity_failed')
            restarting = True
            stops_confirmed = False
            prior = state.get('previous_services', dict.fromkeys(SIDES, 'running'))
            require(shape(prior, set(SIDES)) and set(prior.values()) <= {'running', 'stopped'},
                    'host_journal_invalid')
            self._start([service for service in services if prior[service.side] == 'running'])
            require(all(self.ops.status(service) == prior[service.side] for service in services),
                    'host_recovery_service_state_mismatch')
            require(_database_facts(self.root) == current_facts, 'host_recovery_data_changed')
            return self._record(state, 'recovered')
        except Exception:
            if restarting:
                try:
                    self._stop(services)
                    stops_confirmed = True
                except Exception:
                    pass
            self._record(state, 'recovery_required', recovery_stop_confirmed=stops_confirmed)
            raise

    def _restore_app(self, work, state):
        live = self.app
        live_digest = _stamp(_inventory(live)) if live.exists() else None
        previous = state['previous']
        if live_digest == previous:
            return
        require(state['backup'] is not None and live_digest in (None, state['candidate']),
                'host_recovery_live_unknown')
        old = work / 'old-app'
        require(_stamp(_inventory(old)) == previous, 'host_recovery_backup_mismatch')
        if live.exists():
            rollback_directories(live, old, work / 'discarded-app')
        else:
            # A crash can land after either live-to-backup rename. The old
            # tree was verified above and has one unambiguous destination.
            os.replace(old, live)
        require(_stamp(_inventory(live)) == previous, 'host_recovery_integrity_failed')
