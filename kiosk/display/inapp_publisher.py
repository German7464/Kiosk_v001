"""Windows in-app Maintenance page release and editor admission; no WebView signing bridge.

The native shell starts this module through the installed KioskConnect binary as
a private stdin/stdout worker. A WebView can only initiate the exact
``kiosk://roaming/page`` or ``kiosk://roaming/editor`` navigation. Page review
uses the existing LocalPublisher/PublisherBridge immutable-plan path; editor
admission signs only the fixed ``page-editor-open`` challenge. This module never
exports a generic signing, hashing or candidate-selection operation.

One maintenance configuration selects one independently provisioned publisher
grant. A different Windows user/profile therefore needs its own configuration
and grant; this module never switches signer identities.
"""
from dataclasses import dataclass
import io
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time
from urllib.parse import parse_qsl, urlsplit

from kiosk.display.delivery_transport import Transport, TransportError
from kiosk.display.delivery_authority import PrivateState
from kiosk.display.lan_maintenance import MaintenanceRoute
from kiosk.display.maintenance_broker import MaintenanceBroker
from kiosk.delivery.protocol import encode, sha
from kiosk.display import page_view
from kiosk.publication import authority, page_release, pages
from kiosk.publication.authority import origin as check_origin
from kiosk.publication.publisher import LocalPublisher, native_token
from kiosk.publication.publish_ui import PublisherBridge


CONFIG_NAME = 'maintenance.json'
PROFILE_NAME = 'maintenance-webview'
DISPLAY_PROFILE = 'profile'
DISPLAY_ROOTS = ('private', 'store', 'cache', 'state', 'profile', 'capture',
                 'control', 'diagnostics', 'admin-webview')
MAX_CONFIG_BYTES = 16384
MAX_CA_BYTES = 65536
MAX_WORKER_LINE = 2 * 1024 * 1024 + 65536
MAX_ITEMS = 10000
MAX_PROJECTION_BYTES = 2 * 1024 * 1024
MAX_TARGETS = 100
MAX_PARENTS = 32
MAX_PACKAGE_FILES = 512
EDITOR_OPEN_PATH = '/api/page/editor/open'
EDITOR_PATHS = ('/api/page/editor/',)


class MaintenanceError(Exception):
    """A fixed local label; arbitrary exception text never reaches the UI."""


MESSAGES = {
    'maintenance_config_required': 'Для публикации страниц нужен независимо установленный maintenance.json.',
    'maintenance_config_refused': 'Локальная конфигурация обслуживания повреждена или не является точным HTTPS-источником.',
    'maintenance_ca_required': 'Не найден независимо установленный CA обслуживания.',
    'maintenance_grant_required': 'Нет независимо установленного publisher-grant для этого профиля Windows.',
    'maintenance_grant_refused': 'Локальный publisher-grant недоступен или не подтверждает право публикации.',
    'maintenance_already_open': 'Окно обслуживания уже открыто.',
    'maintenance_shell_missing': 'Не найден встроенный просмотрщик приложения. Обновите сборку.',
    'maintenance_unavailable': 'Не удалось открыть встроенное обслуживание.',
    'maintenance_exit_policy': 'Обслуживание не запущено: неверный локальный адрес или профиль.',
    'maintenance_exit_storage': 'Обслуживание не запущено: профиль или хранилище недоступны.',
    'maintenance_exit_busy': 'Окно обслуживания уже использует этот профиль.',
    'maintenance_failed': 'Окно обслуживания завершилось с ошибкой.',
    'device_access_unavailable': 'Не удалось подтвердить доступ с устройства. Проверьте связь и повторите.',
    'device_access_refused': 'Доступ с устройства отклонён. Проверьте регистрацию, группу и состояние доступа.',
}


def _reject_links(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise MaintenanceError('maintenance_config_refused')
    return True


def _root_path(root, relative):
    if not isinstance(relative, str) or not 1 <= len(relative) <= 128:
        raise MaintenanceError('maintenance_config_refused')
    if Path(relative).is_absolute() or ':' in relative:
        raise MaintenanceError('maintenance_config_refused')
    parts = re.split(r'[\\/]+', relative)
    if any(item in ('', '.', '..') for item in parts):
        raise MaintenanceError('maintenance_config_refused')
    root = Path(os.path.abspath(root))
    full = Path(os.path.abspath(Path(root, *parts)))
    try:
        if os.path.commonpath([str(root), str(full)]) != str(root):
            raise MaintenanceError('maintenance_config_refused')
    except ValueError:
        raise MaintenanceError('maintenance_config_refused') from None
    current = root
    for part in parts:
        current = current / part
        _reject_links(current)
    return full


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate')
        result[key] = value
    return result


def _load_json(path, maximum):
    if not _reject_links(path) or not path.is_file():
        raise MaintenanceError('maintenance_config_required')
    size = path.stat().st_size
    if size <= 0 or size > maximum:
        raise MaintenanceError('maintenance_config_refused')
    try:
        return json.loads(path.read_bytes().decode('utf-8'), object_pairs_hook=_unique_pairs)
    except (OSError, UnicodeError, ValueError, RecursionError):
        raise MaintenanceError('maintenance_config_refused') from None


@dataclass(frozen=True)
class MaintenanceConfig:
    maintenance_origin: str
    ca_path: Path
    ca_pem: str
    publisher_root: Path
    config_path: Path


def load_config(root):
    """Load the independently provisioned local pins; never from a web response."""
    root = Path(os.path.abspath(root))
    path = root / CONFIG_NAME
    value = _load_json(path, MAX_CONFIG_BYTES)
    if not isinstance(value, dict) or set(value) != {
            'schema_version', 'maintenance_origin', 'maintenance_ca', 'publisher_root'}:
        raise MaintenanceError('maintenance_config_refused')
    if type(value['schema_version']) is not int or value['schema_version'] != 1:
        raise MaintenanceError('maintenance_config_refused')
    try:
        maintenance_origin = check_origin(value['maintenance_origin'])
    except (TypeError, ValueError):
        raise MaintenanceError('maintenance_config_refused') from None
    ca_path = _root_path(root, value['maintenance_ca'])
    publisher_root = _root_path(root, value['publisher_root'])
    if not _reject_links(ca_path) or not ca_path.is_file():
        raise MaintenanceError('maintenance_ca_required')
    if ca_path.stat().st_size <= 0 or ca_path.stat().st_size > MAX_CA_BYTES:
        raise MaintenanceError('maintenance_config_refused')
    try:
        ca_pem = ca_path.read_text(encoding='ascii')
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_verify_locations(cadata=ca_pem)
    except (OSError, UnicodeError, ValueError, ssl.SSLError):
        raise MaintenanceError('maintenance_config_refused') from None
    return MaintenanceConfig(maintenance_origin, ca_path, ca_pem,
                             publisher_root, path)


def probe_publisher(config, now=None):
    """Validate the existing grant without creating or replacing a key."""
    now = int(time.time()) if now is None else int(now)
    publisher = LocalPublisher(config.publisher_root)
    try:
        status = publisher.status(now)
        scope = publisher.scope(now)
    except FileNotFoundError:
        raise MaintenanceError('maintenance_grant_required') from None
    except (OSError, ValueError, TypeError, KeyError):
        raise MaintenanceError('maintenance_grant_refused') from None
    if (status.get('origin') != scope.get('origin')
            or status.get('user_id') != scope.get('user_id')
            or status.get('group_id') != scope.get('group_id')):
        raise MaintenanceError('maintenance_grant_refused')
    return publisher, status, scope


def _overlap(first, second):
    try:
        common = os.path.commonpath([str(first), str(second)])
    except ValueError:
        return False
    return common in (str(first), str(second))


def maintenance_command(shell, root, *, diagnostic=0, now=None, access_origin=None):
    """Fixed native argv for the isolated Maintenance profile; no credentials."""
    if access_origin is None:
        config = load_config(root)
        probe_publisher(config, now)
        access_origin = config.maintenance_origin
    else:
        try:
            access_origin = check_origin(access_origin)
        except (TypeError, ValueError):
            raise MaintenanceError('device_access_refused') from None
    root = Path(os.path.abspath(root))
    profile = root / PROFILE_NAME
    display = root / DISPLAY_PROFILE
    if _overlap(profile, display) or any(_overlap(profile, root / item) for item in DISPLAY_ROOTS):
        raise MaintenanceError('maintenance_exit_storage')
    if type(diagnostic) is not int or diagnostic and not 1024 <= diagnostic <= 65535:
        raise MaintenanceError('maintenance_exit_policy')
    command = [str(Path(shell).absolute()), '--admin', '--origin',
               access_origin, '--profile', str(profile),
               '--display-profile', str(display)]
    if diagnostic:
        command += ['--diagnostic-port', str(int(diagnostic))]
    return command


class MaintenanceSession:
    """One Maintenance window per control window; launch never blocks Tk."""

    def __init__(self, shell, root, *, popen=None):
        import subprocess
        self.shell, self.root = Path(shell).absolute(), Path(root).absolute()
        self._popen = popen or subprocess.Popen
        self.process, self.last_exit = None, None
        self.broker = None

    @property
    def running(self):
        return self.process is not None and self.process.poll() is None

    @property
    def status_path(self):
        return self.root / PROFILE_NAME / 'admin-status.json'

    def _open_broker(self, origin):
        private = self.root / 'private'
        native = PrivateState(private)
        if not native.data.get('credential'):
            return None
        site = native.data.get('site_profile')
        ca = site.get('maintenance_ca') if isinstance(site, dict) else load_config(self.root).ca_pem
        route = MaintenanceRoute.enrolled(private, origin, ca, native=native)
        return MaintenanceBroker(route) if route else None

    def _close_broker(self):
        if self.broker:
            self.broker.close()
            self.broker = None

    def open(self, *, diagnostic=0, device_access=None, diagnostic_store=None):
        import subprocess
        if self.running:
            raise MaintenanceError('maintenance_already_open')
        self._close_broker()
        self.process = None
        device_only = bool(device_access and len(device_access) == 3 and device_access[2] is True)
        command = (maintenance_command(self.shell, self.root, diagnostic=diagnostic, access_origin=device_access[0])
                   if device_only else maintenance_command(self.shell, self.root, diagnostic=diagnostic))
        if diagnostic_store is not None:
            command.extend(('--diagnostic-store', str(diagnostic_store)))
        options = {}
        environment = dict(os.environ)
        for key in ('KIOSK_MAINTENANCE_BROKER_PORT', 'KIOSK_MAINTENANCE_BROKER_KEY'):
            environment.pop(key, None)
        payload = None
        if device_access is not None:
            origin, voucher = device_access[:2]
            if origin != command[3] or not isinstance(voucher, str) or re.fullmatch(r'[0-9a-f]{64}', voucher) is None:
                raise MaintenanceError('device_access_unavailable')
            payload = voucher.encode('ascii') + b'\n'
            environment.update(KIOSK_DEVICE_ACCESS_STDIN='1',
                               KIOSK_DEVICE_ACCESS_ONLY='1' if device_only else '0')
        try:
            self.broker = self._open_broker(command[3])
            if self.broker:
                environment.update(self.broker.environment())
            if environment != os.environ:
                options['env'] = environment
            self.process = self._popen(command, cwd=str(self.shell.parent),
                                       stdin=subprocess.PIPE if payload else subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
                                       **options)
            if payload:
                with self.process.stdin as pipe:
                    pipe.write(payload)
        except FileNotFoundError:
            self._close_broker()
            raise MaintenanceError('maintenance_shell_missing') from None
        except (OSError, ValueError):
            self._close_broker()
            raise MaintenanceError('maintenance_unavailable') from None
        return self.process

    def last_status(self):
        try:
            payload = self.status_path.read_bytes()
            if len(payload) > 65536:
                return None
            value = json.loads(payload)
            return value if isinstance(value, dict) else None
        except (OSError, ValueError, RecursionError):
            return None

    def poll(self):
        if self.process is None:
            return None
        code = self.process.poll()
        if code is None:
            return None
        self.last_exit = code
        self.process = None
        self._close_broker()
        return code


def exit_message(code, status=None):
    if code == 2:
        return MESSAGES['maintenance_exit_policy']
    if code == 3:
        return MESSAGES['maintenance_exit_storage']
    if code == 4:
        return MESSAGES['maintenance_exit_busy']
    if code == 0 and isinstance(status, dict):
        return 'Окно обслуживания закрыто. Локальный профиль будет очищен.'
    return MESSAGES['maintenance_failed']


def _label(value):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9_.-]{1,128}', value) is None:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _digest(value):
    if not isinstance(value, str) or re.fullmatch(r'[0-9a-f]{64}', value) is None:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


MAX_KINDS = ('event', 'dataset', 'block', 'layout', 'page', 'profile', 'assignment')
MAX_OBJECTS = 2048
IDENTIFIER = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')


def _bounded(value, limit):
    if not isinstance(value, str) or not 1 <= len(value) <= limit:
        raise MaintenanceError('publisher_review_summary_refused')
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _nullable(value, limit):
    return None if value is None else _bounded(value, limit)


def _count(value):
    if type(value) is not int or value < 0:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _positive(value):
    value = _count(value)
    if value < 1:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _identifier(value):
    if not isinstance(value, str) or IDENTIFIER.fullmatch(value) is None:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _safe_path(value):
    value = _bounded(value, 256)
    parts = value.split('/')
    if value.startswith('/') or '\\' in value or '..' in parts:
        raise MaintenanceError('publisher_review_summary_refused')
    return value


def _page_entry(entry, *, excluded=False):
    identity = _bounded(entry['id'], 64)
    try:
        kind = pages.kind(identity)
    except (TypeError, ValueError):
        raise MaintenanceError('publisher_review_summary_refused') from None
    if kind not in MAX_KINDS:
        raise MaintenanceError('publisher_review_summary_refused')
    item = {'kind': kind, 'id': _bounded(identity, 128), 'version': _count(entry['version']),
            'author': _bounded(entry['author'], 256)}
    if excluded:
        reason = _bounded(entry['reason'], 64)
        if reason not in ('unready', 'unselected', 'invalid', 'dependency'):
            raise MaintenanceError('publisher_review_summary_refused')
        item['reason'] = reason
    return item


def projection_v1(candidate, *, now=None):
    """Exact bounded projection for the native local review; no secrets.

    Every target package is re-derived from its captured bytes before any fact
    reaches the local page. The projection exposes only allowlisted labels,
    hashes and counts: no token, key, cookie, session, raw draft or error text.
    """
    now = int(time.time()) if now is None else int(now)
    document = candidate.document
    try:
        plan = document['plan']
        revision = document['revision']
        targets = document['targets']
        if not isinstance(targets, list) or not 1 <= len(targets) <= MAX_TARGETS:
            raise KeyError()
        plan_targets = {item['device_id']: item for item in plan['targets']}
        if (len(plan_targets) != len(plan['targets']) or len(plan_targets) != len(targets)
                or sorted(plan_targets) != sorted(item['device_id'] for item in targets)):
            raise KeyError()
        renderer = targets[0]['metadata']['publication']['renderer']
        renderer_view = {'build_id': _bounded(renderer['build_id'], 128),
                         'js_sha256': _digest(renderer['js_sha256']),
                         'css_sha256': _digest(renderer['css_sha256'])}
        summary_targets, package_files = [], []
        for target in targets:
            device_id = target['device_id']
            tree = page_view.read_package_tree(candidate.packages[device_id])
            files = {'package': tree, 'kiosk': {}, 'tv': {}}
            reviewed = page_release.review_target(
                document, device_id=device_id, now=now,
                known_heads=list(plan['parents']), files=files)
            metadata = reviewed['target']['metadata']
            publication = metadata['publication']
            content = reviewed['content']
            page = content['page']
            approved = plan_targets[device_id]
            if (sha(encode(metadata)) != approved['metadata_sha256']
                    or sha(encode(target['configuration'])) != approved['configuration_sha256']):
                raise KeyError()
            summary_targets.append({
                'device_id': _identifier(device_id),
                'projection': _bounded(target['projection'], 64),
                'destination': _bounded(target['destination'], 256),
                'profile_id': None if approved.get('profile_id') is None else _identifier(approved['profile_id']),
                'profile_version': _count(approved.get('profile_version')),
                'mode': _nullable(approved.get('mode'), 64),
                'configuration_sha256': _digest(approved['configuration_sha256']),
                'page_target': _identifier(page.get('target')),
                'start_page': _nullable(page.get('start_page'), 128),
                'page_count': _count(len(page.get('pages', []))),
                'block_count': _count(len(page.get('blocks', {}))),
                'dataset_count': _count(len(page.get('datasets', {}))),
                'event_count': _count(len(content.get('events', []))),
                'revision_sha256': _digest(metadata['revision_sha256']),
                'content_sha256': _digest(metadata['content_sha256']),
                'metadata_sha256': _digest(sha(encode(metadata))),
                'package_id': _digest(publication['package_id']),
                'raw_manifest_sha256': _digest(publication['raw_manifest_sha256']),
                'file_count': _count(len(publication['package']['files'])),
            })
            for item in publication['package']['files']:
                if len(package_files) >= MAX_PACKAGE_FILES:
                    break
                package_files.append({'device_id': _identifier(device_id),
                                      'path': _safe_path(item['path']),
                                      'size': _count(int(item['size'])),
                                      'sha256': _digest(item['sha256'])})
        included = [_page_entry(item) for item in revision['plan']['included']]
        excluded = [_page_entry(item, excluded=True) for item in revision['plan']['excluded']]
        if len(included) > MAX_OBJECTS or len(excluded) > MAX_OBJECTS:
            raise KeyError()
        parents = [_digest(item) for item in plan['parents']]
        if len(parents) > MAX_PARENTS:
            raise KeyError()
        projection = {
            'version': 1,
            'state': 'review',
            'locale': 'en',
            'plan': {
                'id': _digest(plan['id']),
                'confirmation': _digest(plan['id'])[:8].upper(),
                'user_id': _bounded(plan['user_id'], 128),
                'device_id': _digest(plan['device_id']),
                'policy_version': _positive(plan['policy_version']),
                'expires': _count(plan['expires']),
                'revision_sha256': _digest(plan['revision_sha256']),
                'dependencies_sha256': _digest(plan['dependencies_sha256']),
                'renderer': renderer_view,
                'parents': parents,
            },
            'targets': summary_targets,
            'included': included,
            'excluded': excluded,
            'package_files': package_files,
            'counts': {'targets': len(summary_targets), 'included': len(included),
                       'excluded': len(excluded), 'package_files': len(package_files),
                       'settings_version': 0},
            'result': None,
        }
        if len(encode(projection)) > MAX_PROJECTION_BYTES:
            raise MaintenanceError('publisher_review_limit')
        return projection
    except MaintenanceError:
        raise
    except (KeyError, TypeError, ValueError, IndexError, OSError):
        raise MaintenanceError('publisher_review_summary_refused') from None


def _public_label(error, default='publisher_worker_refused'):
    if _retryable(error):
        return 'network_unavailable' if not error.status else 'server_temporarily_unavailable'
    if isinstance(error, (MaintenanceError, TransportError, ValueError)):
        code = str(error)
        if re.fullmatch(r'[a-z][a-z0-9_]{0,63}', code):
            return code
    return default


def _retryable(error):
    return (isinstance(error, TransportError)
            and (error.status == 0 or error.status in (408, 425, 429) or error.status >= 500))


def _editor_link(target, now):
    """Strict kiosk://roaming/editor fragment; never accepts a page handoff."""
    if not isinstance(target, str) or len(target) > 1024:
        raise MaintenanceError('publisher_editor_link_refused')
    parsed = urlsplit(target.strip())
    if (parsed.scheme != 'kiosk' or parsed.netloc != 'roaming'
            or parsed.path != '/editor' or parsed.query):
        raise MaintenanceError('publisher_editor_link_refused')
    try:
        pairs = parse_qsl(parsed.fragment, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise MaintenanceError('publisher_editor_link_refused') from None
    names = [name for name, _ in pairs]
    if len(names) != len(set(names)):
        raise MaintenanceError('publisher_editor_link_refused')
    fields = dict(pairs)
    if set(fields) != {'version', 'token', 'expires', 'content_origin',
                       'maintenance_origin'}:
        raise MaintenanceError('publisher_editor_link_refused')
    if fields['version'] != '1' or re.fullmatch('[0-9]{1,12}', fields['expires']) is None:
        raise MaintenanceError('publisher_editor_link_refused')
    if int(fields['expires']) <= now:
        raise MaintenanceError('publisher_editor_link_expired')
    try:
        token = native_token(fields['token'])
        content_origin = check_origin(fields['content_origin'])
        maintenance_origin = check_origin(fields['maintenance_origin'])
    except (TypeError, ValueError):
        raise MaintenanceError('publisher_editor_link_refused') from None
    return {'token': token, 'content_origin': content_origin,
            'maintenance_origin': maintenance_origin}


def _editor_open_approval(publisher, ticket, now):
    """Sign only the fixed page-editor-open challenge with the enrolled leaf."""
    state, key = publisher._read()
    publisher._permission(state, now)
    if ticket['content_origin'] != state['origin']:
        raise MaintenanceError('publisher_content_origin_refused')
    value = {'purpose': 'pages-editor',
             'token_sha256': sha(ticket['token'].encode('ascii')),
             'maintenance_origin': ticket['maintenance_origin'],
             'content_origin': ticket['content_origin']}
    return {'approval': authority.signed(key, 'page-editor-open', value),
            'chain': list(state['chain'])}


class _Editor:
    """One fixed native editor admission; bearer ticket and proof only."""

    def __init__(self, config, *, transport_factory=None, publisher_factory=None, clock=None):
        self.config = config
        self.transport_factory = transport_factory or _maintenance_factory(config, EDITOR_PATHS)
        self.publisher_factory = publisher_factory or LocalPublisher
        self.clock = clock or (lambda: int(time.time()))

    def open(self, target):
        now = int(self.clock())
        ticket = _editor_link(target, now)
        if ticket['maintenance_origin'] != self.config.maintenance_origin:
            raise MaintenanceError('publisher_maintenance_origin_refused')
        publisher = self.publisher_factory(self.config.publisher_root)
        scope = publisher.scope(now)
        if ticket['content_origin'] != scope.get('origin'):
            raise MaintenanceError('publisher_content_origin_refused')
        proof = _editor_open_approval(publisher, ticket, now)
        transport = self.transport_factory(ticket['token'])
        response = transport.json(EDITOR_OPEN_PATH, body=proof, authenticated=True)
        if (not isinstance(response, dict) or set(response) != {'version', 'state'}
                or type(response['version']) is not int or response['version'] != 1
                or response['state'] != 'opened'):
            raise MaintenanceError('publisher_editor_open_refused')
        return {'ok': True, 'result': 'editor_opened'}


class _Worker:
    def __init__(self, config, bridge, editor=None):
        self.config, self.bridge, self.candidate = config, bridge, None
        self.editor = editor or _Editor(config)
        self.phase = 'request'

    def discard(self):
        if self.candidate is not None:
            try:
                self.bridge.discard(self.candidate)
            except Exception:
                pass
            self.candidate = None

    def _review(self, request):
        if set(request) != {'op', 'link'} or not isinstance(request['link'], str):
            raise MaintenanceError('publisher_worker_request_refused')
        self.phase = 'review_plan'
        self.discard()
        candidate = self.bridge.open_page(request['link'], confirm=True)
        self.candidate = candidate
        self.phase = 'review_projection'
        return {'ok': True, 'result': 'reviewed',
                'projection': projection_v1(candidate),
                'target_count': len(candidate.document['targets'])}

    def _held(self, request):
        if set(request) != {'op', 'candidate'}:
            raise MaintenanceError('publisher_worker_request_refused')
        if self.candidate is None or request['candidate'] != self.candidate.identity:
            raise MaintenanceError('publisher_review_required')
        return self.candidate

    @staticmethod
    def _generation(response):
        if not isinstance(response, dict) or not isinstance(response.get('distribution'), dict):
            raise MaintenanceError('publisher_approval_not_acknowledged')
        generation = response['distribution'].get('generation')
        if type(generation) is not int or generation < 0:
            raise MaintenanceError('publisher_approval_not_acknowledged')
        return generation

    def _approved(self, candidate, response):
        self.phase = 'approval_response'
        return {'ok': True, 'result': 'approved',
                'generation': self._generation(response),
                'target_count': len(candidate.document['targets'])}

    def _publish(self, request):
        candidate = self._held(request)
        self.phase = 'publish'
        try:
            response = self.bridge.publish_page(candidate)
        except BaseException as error:
            if _retryable(error):
                return {'ok': False, 'error': _public_label(error), 'retryable': True}
            self.discard()
            raise
        self.discard()
        return self._approved(candidate, response)

    def _retry(self, request):
        candidate = self._held(request)
        self.phase = 'retry'
        try:
            response = self.bridge.retry()
        except BaseException as error:
            if _retryable(error):
                return {'ok': False, 'error': _public_label(error), 'retryable': True}
            self.discard()
            raise
        self.discard()
        return self._approved(candidate, response)

    def _open_editor(self, request):
        if set(request) != {'op', 'link'} or not isinstance(request['link'], str):
            raise MaintenanceError('publisher_worker_request_refused')
        self.phase = 'editor_open'
        return self.editor.open(request['link'])

    def handle(self, request):
        self.phase = 'request'
        if not isinstance(request, dict) or not isinstance(request.get('op'), str):
            raise MaintenanceError('publisher_worker_request_refused')
        op = request['op']
        if op == 'status' and set(request) == {'op'}:
            self.phase = 'status'
            _, status, _ = probe_publisher(self.config)
            return {'ok': True, 'result': 'status', 'status': {
                key: status[key] for key in ('device_id', 'user_id', 'role', 'group_id',
                                             'origin', 'policy_version', 'expires')}}
        if op == 'review':
            return self._review(request)
        if op == 'publish':
            return self._publish(request)
        if op == 'retry':
            return self._retry(request)
        if op == 'open-editor':
            return self._open_editor(request)
        if op == 'discard':
            if set(request) != {'op', 'candidate'}:
                raise MaintenanceError('publisher_worker_request_refused')
            self.discard()
            return {'ok': True, 'result': 'discarded'}
        if op == 'quit' and set(request) == {'op'}:
            return {'ok': True, 'result': 'quit'}
        raise MaintenanceError('publisher_worker_request_refused')


def _maintenance_factory(config, paths, operation=None):
    route = None

    def maintenance_transport(token):
        nonlocal route
        config_path = getattr(config, 'config_path', None)
        if route is None and config_path is not None:
            route = MaintenanceRoute.enrolled(config_path.parent / 'private', config.maintenance_origin, config.ca_pem)
        if route:
            return route.transport(secret=token, paths=paths, diagnostic_operation=operation)
        return Transport({'origin': config.maintenance_origin, 'tls_ca_pem': config.ca_pem},
                         secret=token, paths=paths, diagnostic_operation=operation)

    return maintenance_transport


def _bridge(config):
    from kiosk.publication.publish_ui import MAINTENANCE_PATHS

    publisher = LocalPublisher(config.publisher_root)
    operation = os.environ.pop('KIOSK_DIAGNOSTIC_OPERATION', None)
    return PublisherBridge(publisher, None, config.publisher_root,
                           lambda: int(time.time()),
                           maintenance_origin=config.maintenance_origin,
                           maintenance_ca=config.ca_pem,
                           maintenance_factory=_maintenance_factory(config, MAINTENANCE_PATHS, operation))


def _write(stream, value):
    stream.write(json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n')
    stream.flush()


def serve(root, *, bridge_factory=None, input_stream=None, output_stream=None):
    """Bounded JSON-lines worker; the private channel carries no arbitrary plan."""
    input_stream = input_stream or io.TextIOWrapper(sys.stdin.buffer, encoding='utf-8',
                                                    errors='strict', newline='\n')
    output_stream = output_stream or io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8',
                                                      errors='strict', newline='\n')
    phase = 'config'
    try:
        config = load_config(root)
        phase = 'grant'
        _, status, _ = probe_publisher(config)
        phase = 'worker_init'
        worker = _Worker(config, (bridge_factory or _bridge)(config))
        _write(output_stream, {'type': 'ready', 'ok': True, 'status': {
            key: status[key] for key in ('device_id', 'user_id', 'role', 'group_id',
                                         'origin', 'policy_version', 'expires')}})
    except BaseException as error:
        _write(output_stream, {'type': 'ready', 'ok': False, 'error': _public_label(error),
                               'phase': phase})
        return 1
    try:
        for line in input_stream:
            if len(line) > MAX_WORKER_LINE:
                _write(output_stream, {'type': 'result', 'ok': False,
                                       'error': 'publisher_worker_request_refused', 'phase': 'request'})
                continue
            phase = 'request'
            try:
                request = json.loads(line, object_pairs_hook=_unique_pairs)
            except (ValueError, RecursionError):
                response = {'ok': False, 'error': 'publisher_worker_request_refused'}
            else:
                try:
                    response = worker.handle(request)
                except BaseException as error:
                    response = {'ok': False, 'error': _public_label(error)}
                phase = worker.phase
            if response['ok'] is False:
                response['phase'] = phase
            response['type'] = 'result'
            _write(output_stream, response)
            if response.get('result') == 'quit':
                break
    finally:
        worker.discard()
    return 0


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inapp-publisher', action='store_true')
    parser.add_argument('--root', type=Path, required=True)
    args = parser.parse_args(argv)
    if not args.inapp_publisher:
        parser.error('worker mode required')
    return serve(args.root)


if __name__ == '__main__':
    raise SystemExit(main())
