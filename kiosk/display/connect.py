"""Single-owner native connection workflow; no new authority or wire protocol."""
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import queue
import threading
import time

from kiosk.delivery.protocol import decode, sha
from kiosk.publication.exporter import PackageError
from kiosk.publication.store import PublicationStore, _atomic_write
from .delivery_authority import bootstrap, origin
from .delivery_client import MAX_RETRY_SECONDS, Client
from .delivery_transport import TransportError


class Cancelled(Exception):
    pass


_REVIEW_ONLY = object()


def public_input(raw, address, *, now=None, confirmation=_REVIEW_ONLY, confirmed=False):
    if not isinstance(raw, bytes) or not 1 <= len(raw) <= 16384:
        raise PackageError('bootstrap_size')
    origin(address)
    value = bootstrap(decode(raw), int(time.time()) if now is None else now)
    if value['origin'] != address:
        raise PackageError('origin_mismatch')
    if confirmation is not _REVIEW_ONLY and (not confirmed or confirmation != sha(raw)):
        raise PackageError('independent_bootstrap_confirmation_required')
    return value


def confirmed_time(value, checked):
    if not checked:
        raise PackageError('time_confirmation_required')
    try:
        moment = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if moment.tzinfo is None:
            raise ValueError()
        seconds = int(moment.timestamp())
    except (ValueError, OverflowError, AttributeError):
        raise PackageError('time_confirmation_refused') from None
    if abs(seconds - time.time()) > 60:
        raise PackageError('time_confirmation_refused')
    return seconds


def error_status(error):
    """Only fixed labels cross the worker/UI boundary, never arbitrary exception text."""
    status = getattr(error, 'status', 0)
    code = str(error)
    if code in ('onboarding_peer_unavailable', 'onboarding_tls_refused', 'onboarding_code_refused',
                'onboarding_status_pending', 'onboarding_refused', 'onboarding_expired',
                'onboarding_cancelled', 'onboarding_restart_required', 'onboarding_slots_full'):
        return code
    if code in ('time_confirmation_required', 'uncertain_time', 'time_confirmation_refused'):
        return 'time_required'
    # The server's own fixed refusal label decides the meaning; the HTTP status is
    # only a fallback. An expired credential, a revoked/replaced credential and an
    # expired signed group authority have different recovery paths.
    if code in ('admission_authority_expired', 'trust_binding_or_time_refused'):
        return 'authority_expired'
    if code in ('credential_expired', 'bootstrap_expired_or_future'):
        return 'expired'
    if code in ('invalid_credential', 'credential_revoked'):
        return 'access_refused'
    if status == 403:
        return 'denied'
    if status == 410:
        return 'expired'
    if status == 401:
        return 'access_refused'
    if code == 'no_publication':
        return 'no_content'
    if code == 'display_start_cancelled':
        return 'cancelled'
    if code in ('display_unavailable', 'display_coordinator_failed', 'display_engine_exited'):
        return 'display_unavailable'
    if isinstance(error, TransportError):
        return 'network_unavailable' if not status else 'server_refused'
    return 'operation_refused'


class _Response:
    def __init__(self, response, stop):
        self.response, self.stop = response, stop

    def __getattr__(self, name):
        return getattr(self.response, name)

    def read(self, size=-1):
        if self.stop.is_set():
            raise Cancelled()
        return self.response.read(size)


class InteractiveClient(Client):
    def __init__(self, *args, stop, **kwargs):
        self.stop = stop
        super().__init__(*args, **kwargs)

    def connect(self, *, route=None):
        transport = super().connect(route=route)
        original = transport.response

        @contextmanager
        def response(*args, **kwargs):
            if self.stop.is_set():
                raise Cancelled()
            with original(*args, **kwargs) as current:
                if self.stop.is_set():
                    raise Cancelled()
                yield _Response(current, self.stop)

        transport.response = response
        return transport


class Connection:
    """Tk consumes safe snapshots; one cancellable thread owns native state/network/display."""
    def __init__(self, root, shell, *, audit=None, client_factory=InteractiveClient):
        self.root, self.shell, self.audit = Path(root), Path(shell), audit
        self.factory = client_factory
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.thread = None
        self._guard = threading.Lock()
        self._joining = None
        self._login_ticket = None

    @property
    def onboarding_peer(self):
        return self.shell.parent / 'onboarding' / 'KioskOnboardingPeer.exe'

    def take_onboarding_login(self):
        ticket, self._login_ticket = self._login_ticket, None
        return ticket

    @property
    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def emit(self, state, **facts):
        self.events.put(dict(state=state, **facts))

    def cancel(self):
        self.stop.set()
        self._joining = None
        self._login_ticket = None

    def start(self, action, **options):
        with self._guard:
            if self.busy:
                return False
            self.stop.clear()
            self.thread = threading.Thread(target=self._work, args=(action, options), daemon=False)
            self.thread.start()
            return True

    def _facts(self, client):
        data = client.native.data
        anchor = data.get('bootstrap', {})
        binding = data.get('binding', {})
        credential = data.get('credential')
        active = client.active_publication()
        recovery = client.recovery() or {}
        return dict(origin=anchor.get('origin', ''), group=anchor.get('group_id', ''),
                    server=anchor.get('server_id', ''), device=binding.get('device_id', ''),
                    nonce=binding.get('nonce', ''), request=binding.get('request_id', ''),
                    profile=binding.get('profile', ''), saved=bool(anchor),
                    approved=bool(credential), revoked=bool(data.get('revoked')),
                    recovery=recovery.get('state', ''), recovery_code=recovery.get('code', ''),
                    credential_expires=credential['expires_at'] if credential else None,
                    mode=data.get('ui_mode', 'tv'), onboarding_pending=bool(data.get('onboarding_pending')),
                    content=active['package_id'] if active else None)

    def _work(self, action, options):
        try:
            if action == 'discover':
                # Same worker/lease as enrollment and display; discovery cannot fork
                # a competing synchronization owner or inspect/change native state.
                from kiosk.discovery import search
                with PublicationStore(self.root / 'private')._lease():
                    hints = search(self.stop)
                self.emit('discovery_cancelled' if self.stop.is_set() else 'discovered', hints=hints)
                return
            # New inputs are validated before creating/changing private state or sending anything.
            raw = options.get('raw')
            if raw is not None:
                anchor = public_input(raw, options['address'], confirmation=options['digest'],
                                      confirmed=options['confirmed'])
                if not options.get('utc') or abs(options['utc'] - time.time()) > 60:
                    raise PackageError('time_confirmation_required')
            client = self.factory(self.root, self.shell, stop=self.stop, audit=self.audit)
            with client.ownership():
                if self.stop.is_set():
                    raise Cancelled()
                if raw is not None and client.native.data:
                    if client.native.data.get('bootstrap') != anchor:
                        raise PackageError('saved_connection_preserved')
                if action == 'onboard':
                    from .onboarding import join
                    if client.native.data:
                        raise PackageError('saved_connection_preserved')
                    self._joining = None
                    bundle, confirmed = join(options['address'], options['label'], self.onboarding_peer, self.stop,
                                            lambda code, request_id: self.emit(
                                                'onboarding_wait', code=code, join_request_id=request_id))
                    if self.stop.is_set():
                        raise Cancelled()
                    self._joining = bundle, confirmed
                    self.emit('onboarding_ready', modes=bundle['modes'], expires=bundle['expires'],
                              group=bundle['group'], login_name=bundle['login']['name'] if bundle['login'] else None)
                elif action == 'onboard_finish':
                    candidate, self._joining = self._joining, None
                    if candidate is None:
                        raise PackageError('onboarding_refused')
                    try:
                        result = client.finish_onboarding(*candidate, options['choice'])
                    except (PackageError, OSError, ValueError):
                        if client.native.data.get('onboarding_pending'):
                            self.emit('saved', **self._facts(client))
                        raise
                    self._onboarding_ready(client, result)
                elif action == 'onboard_discard':
                    client.discard_expired_onboarding()
                    self.emit('saved', **self._facts(client))
                elif action == 'inspect':
                    self.emit('saved', **self._facts(client))
                elif action == 'diagnostics':
                    client.flush_diagnostics()
                elif action == 'time':
                    if not client.native.data.get('bootstrap'):
                        raise PackageError('confirmed_bootstrap_required')
                    client.native.confirm_time(options['utc'])
                    self.emit('time_confirmed', **self._facts(client))
                elif action == 'enroll':
                    if client.native.data.get('onboarding_pending'):
                        self._onboarding_ready(client, client.resume_onboarding())
                        return
                    path = self.root / 'control' / 'confirmed-bootstrap.json'
                    if raw is not None and not client.native.data:
                        _atomic_write(path, raw)
                    try:
                        self._enroll(client, path if raw is not None else None, options)
                    finally:
                        if path.exists():
                            path.unlink()
                elif action == 'recover':
                    # Explicit administrator-confirmed re-pairing of the SAME device
                    # identity. Accepted offline content and its binding stay valid.
                    client.recover()
                    self._enroll(client, None, options)
                elif action == 'display':
                    self._display(client, options['mode'], options['online'])
                else:
                    raise ValueError('unknown_action')
        except Cancelled:
            if action != 'diagnostics':
                self.emit('cancelled')
        except Exception as error:
            if action != 'diagnostics':
                self.emit('discovery_failed' if action == 'discover' else error_status(error), http=getattr(error, 'status', 0))
        finally:
            if action != 'diagnostics':
                self.emit('idle')

    def _onboarding_ready(self, client, result):
        action, self._login_ticket = result
        self.emit('onboarding_joined', action=action, **self._facts(client))

    def _enroll(self, client, path, options):
        while not self.stop.is_set():
            result = client.enroll(path, options.get('digest'), options.get('utc'))
            if self.stop.is_set():
                raise Cancelled()
            self.emit(result['result'], code=result.get('user_code', ''),
                      wait=int(result.get('retry_after', result.get('wait', 0)) or 0), **self._facts(client))
            if result['result'] == 'approved':
                return
            delay = 5
            if result['result'] == 'rate_limited':
                # Bounded wait from the server; a legitimate pending request resumes
                # here without a restart, a new identity or a second approval. The
                # wait is interruptible through self.stop, so a longer server delay
                # never freezes the window or makes the UI unresponsive to cancel.
                delay = min(MAX_RETRY_SECONDS, max(1, int(result.get('retry_after', 5))))
            elif result.get('wait'):
                delay = min(30, max(1, int(result['wait'])))
            if self.stop.wait(delay):
                raise Cancelled()

    def _display(self, client, mode, online):
        if mode not in ('tv', 'kiosk'):
            raise PackageError('invalid_mode')
        if client.active_publication() is None:
            if not online:
                raise PackageError('no_publication')
            self.emit('synchronizing')
            client.synchronize()
        if self.stop.is_set():
            raise Cancelled()
        self.emit('opening_display')
        with client.display(mode) as run:
            client.native.data['ui_mode'] = mode
            client.native.save()
            self.emit('ready', online=online, **self._facts(client))
            delay = 5
            while not self.stop.is_set() and run.process.poll() is None:
                if online:
                    try:
                        client.flush_ready()
                        client.synchronize()
                        client.switch_to_active(run)
                        if run.pending is None:
                            client.queue_ready(run)
                        client.flush_ready()
                        self.emit('connected', **self._facts(client))
                        delay = 5
                    except Cancelled:
                        raise
                    except Exception as error:
                        self.emit(error_status(error), http=getattr(error, 'status', 0), retained=True)
                        if error_status(error) in ('access_refused', 'expired', 'time_required'):
                            online = False  # Stop new admission; keep the existing native window alive.
                        delay = max(5, getattr(error, 'retry_after', min(60, delay * 2)))
                deadline = time.monotonic() + (delay if online else .25)
                while run.process.poll() is None and time.monotonic() < deadline and not self.stop.is_set():
                    run.poll_visitor(online=online)
                    self.stop.wait(min(.2, max(0, deadline - time.monotonic())))
        self.emit('display_closed')
