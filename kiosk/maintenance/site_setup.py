"""One-account Windows site setup using the accepted combined host layout."""

from contextlib import ExitStack
import base64
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding

from kiosk.core.credentials import validate_password
from kiosk.delivery.state import DeliveryState
from kiosk.launcher.storage import safe_local_path
from kiosk.launcher.windows import current_user_sid
from kiosk.publication.store import _atomic_write
from kiosk.transport.profile_operations import ProfileLease, bounded_bytes
from kiosk.transport.windows import OwnedJob

from . import deployment, host
from .lan import attached_interfaces, lan_origin
from .serve import Runtime, verify_caddy


SIDES = ('content', 'maintenance')
MODES = {'kiosk': 'site-kiosk', 'tv': 'site-tv'}
MIN_FREE = 1024 ** 3
LAUNCH_PROFILE = 'site-launch.json'


def config_path(root, side):
    return root / side / 'config' / (side + '.json')


def _read(path):
    return json.loads(bounded_bytes(path))


def _write(path, value):
    _atomic_write(path, (json.dumps(value, indent=2) + '\n').encode('utf-8'))


def _rebase(value, stage, root):
    if isinstance(value, dict):
        return {key: _rebase(item, stage, root) for key, item in value.items()}
    if isinstance(value, str) and value.startswith(str(stage) + os.sep):
        return str(root / Path(value).relative_to(stage))
    return value


def open_site(root):
    """Recognize the combined site without normalizing its config or identities."""
    root = safe_local_path(root)
    install = _read(safe_local_path(root / 'install.json'))
    if install.get('version') != 1 or install.get('mode') != 'combined' or Path(install['root']) != root:
        raise deployment.DeploymentError('site_layout_refused')
    origins = {side: install[f'{side}_origin'] for side in SIDES}
    for side, origin in origins.items():
        config = _read(safe_local_path(config_path(root, side)))
        actual = config['ROAMING_WORKSPACE']['origin'] if side == 'content' else config['MAINTENANCE_ORIGIN']
        lan_origin(origin)
        if actual != origin:
            raise deployment.DeploymentError('site_origin_changed')
    return root, install


def _check_ports(ports):
    if len(set(ports)) != 2 or any(type(port) is not int or not 1024 <= port <= 65535 for port in ports):
        raise deployment.DeploymentError('site_ports_invalid')
    for port in ports:
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind(('0.0.0.0', port))
            except OSError:
                raise deployment.DeploymentError('site_port_occupied') from None


def prepare_site(root, *, address, group, password, caddy, ports=(29543, 29553), media_dir=None,
                 start_on_login=False, account_publishing=False):
    """Publish the new directory only after initialization and activation finish."""
    root = safe_local_path(root)
    if root.exists():
        return open_site(root)[1]
    verify_caddy(safe_local_path(caddy))
    validate_password(password)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,47}', group):
        raise deployment.DeploymentError('site_group_invalid')
    if address not in {str(ip) for ip, _ in attached_interfaces()}:
        raise deployment.DeploymentError('site_address_unavailable')
    _check_ports(ports)
    tools = {}
    if media_dir:
        for name in ('ffmpeg', 'ffprobe'):
            executable = safe_local_path(Path(media_dir) / (name + '.exe'))
            if not executable.is_file():
                raise deployment.DeploymentError('site_media_tools_missing')
            tools[name] = str(executable)
    if not root.parent.is_dir() or shutil.disk_usage(root.parent).free < MIN_FREE:
        raise deployment.DeploymentError('site_storage_unavailable')

    with ProfileLease(root):
        if root.exists():
            return open_site(root)[1]
        stage = Path(tempfile.mkdtemp(prefix='Kiosk-setup-', dir=root.parent))
        # Protect the directory before generating any TLS or publisher keys.
        deployment.set_security(stage, deployment.sddl(full=(current_user_sid(),)), recursive=False)
        origins = [f'https://{address}:{port}' for port in ports]
        install = host.create_lab(SimpleNamespace(
            root=stage, mode='combined', content_origin=origins[0], maintenance_origin=origins[1],
            group=group, admin='admin', admin_password=password, node='n1', counterpart='',
            tls_content_cert=None, lan_auto=True, lan_label='Kiosk', content_identity='LocalService',
            maintenance_identity='NetworkService', content_service='KioskContentLab',
            maintenance_service='KioskMaintenanceLab'))
        delivery = DeliveryState(stage / 'content' / 'data' / 'delivery')
        for mode, identity in MODES.items():
            delivery.save_profile(identity, 'TV' if mode == 'tv' else 'Kiosk', mode)
        for side in SIDES:
            path = config_path(stage, side)
            config = _read(path)
            if side == 'content':
                config['ROAMING_WORKSPACE'].update(stage6_pages=True, mvp_feed=True, **tools)
                config['KIOSK_ONBOARDING_PROFILES'] = MODES
            else:
                config['MVP_FEED'] = True
                if account_publishing:
                    config['MVP_ACCOUNT_PUBLISHING'] = True
            _write(path, config)
        host.import_install(SimpleNamespace(
            install=stage / 'install.json', bundle=stage / 'transfer' / 'install.bundle',
            passphrase_file=stage / 'admin-only' / 'transfer-passphrase.txt', destination_id=None,
            claim_db=stage / 'admin-only' / 'staging' / 'maintenance.sqlite'))
        ca_path = stage / 'public' / 'root-ca.pem'
        certificate = x509.load_pem_x509_certificate(ca_path.read_bytes())
        ca_path.with_suffix('.cer').write_bytes(certificate.public_bytes(Encoding.DER))
        for side in SIDES:
            path = config_path(stage, side)
            _write(path, _rebase(_read(path), stage, root))
            install[f'{side}_config_sha256'] = host._sha(path)
        install['root'] = str(root)
        _write(stage / 'install.json', _rebase(install, stage, root))
        _write(stage / LAUNCH_PROFILE, {'version': 1, 'start_on_login': start_on_login})
        # The same-volume rename has no overwrite semantics on Windows. A
        # failed attempt leaves only a protected, inactive staging directory.
        stage.rename(root)
    return open_site(root)[1]


def run_site(root, caddy):
    """Run both accepted HTTPS sides under the current Windows user."""
    root, _ = open_site(root)
    with ProfileLease(root / 'install.json'):
        database = safe_local_path(root / 'maintenance' / 'data' / 'maintenance.sqlite')
        placement = host.MaintenanceStore(database).placement() if database.is_file() else None
        if not placement or not placement['active'] or placement['fence']:
            raise deployment.DeploymentError('site_inactive')
        status = root / 'logs' / 'site-status.json'
        stop_file = status.with_name('site-stop.json')
        run = secrets.token_hex(16)
        try:
            for retry in range(3):
                _write(status, {'state': 'starting', 'attempt': retry + 1, 'run': run})
                try:
                    with ExitStack() as stack:
                        job = OwnedJob()
                        stack.callback(job.close)
                        sides = []
                        for side in reversed(SIDES):
                            runtime = Runtime(config_path(root, side), side, caddy_path=caddy, job=job)
                            stack.callback(runtime.stop)
                            runtime.start()
                            runtime.wait_ready()
                            sides.append(runtime)
                        _write(status, {'state': 'ready', 'run': run})
                        while True:
                            if stop_file.is_file() and _read(stop_file).get('run') == run:
                                _write(status, {'state': 'stopped'})
                                return 0
                            if any(item.edge_failed() for item in sides):
                                raise deployment.DeploymentError('site_edge_stopped')
                            time.sleep(1)
                except (OSError, ValueError, RuntimeError) as error:
                    _write(status, {'state': 'failed', 'attempt': retry + 1, 'error_type': type(error).__name__,
                                    'reason': str(error) if re.fullmatch(r'[a-z_]+', str(error)) else 'runtime_failed'})
                    if retry == 2:
                        return 1
                    time.sleep(2 ** retry)
        except KeyboardInterrupt:
            _write(status, {'state': 'stopped'})
    return 0


def request_stop(root):
    root, _ = open_site(root)
    status = root / 'logs' / 'site-status.json'
    run = _read(status).get('run') if status.is_file() else None
    if isinstance(run, str) and re.fullmatch(r'[0-9a-f]{32}', run):
        _write(status.with_name('site-stop.json'), {'run': run})
        return True
    return False


def health(root, caddy):
    """Probe both known origins over strict HTTPS, routing over local LAN loopback."""
    import ssl
    from http.client import HTTPException
    for side in SIDES:
        runtime = Runtime(config_path(root, side), side, caddy_path=caddy)
        if not runtime.local_route:
            return False
        context = ssl.create_default_context(cafile=runtime.tls['ca'])
        path = '/api/version' if side == 'content' else '/api/health'
        try:
            if runtime._local_https_status(path, context) != 200:
                return False
        except (OSError, HTTPException):
            return False
    return True


def site_command(*args):
    import sys
    entry = [sys.executable] if getattr(sys, 'frozen', False) else [sys.executable, '-m', 'kiosk.maintenance.host']
    return [*entry, *map(str, args)]


def _powershell_program():
    directory = ctypes.create_unicode_buffer(32768)
    count = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < count < len(directory):
        raise OSError('Windows system directory unavailable')
    return str(Path(directory.value) / 'WindowsPowerShell/v1.0/powershell.exe')


def _powershell(script, payload):
    return subprocess.run([_powershell_program(), '-NoProfile', '-NonInteractive', '-Command', script],
                          input=json.dumps(payload).encode('ascii'), capture_output=True,
                          timeout=55, creationflags=subprocess.CREATE_NO_WINDOW, check=True).stdout


def firewall_command(root, caddy):
    """Prepare two local-scope rules for elevated Windows PowerShell."""
    import sys
    from kiosk.discovery import PORT
    if not getattr(sys, 'frozen', False):
        raise deployment.DeploymentError('site_firewall_requires_installed_app')
    root, install = open_site(root)
    verify_caddy(caddy)
    ports = [str(urlsplit(install[f'{side}_origin']).port) for side in SIDES]
    payload = {'id': host._sha(root / 'public' / 'root-ca.pem')[:16], 'ports': ','.join(ports),
               'edge': str(caddy), 'host': sys.executable, 'discovery': str(PORT)}
    encoded = base64.b64encode(json.dumps(payload).encode('ascii')).decode('ascii')
    script = r'''
        Add-Type -AssemblyName System.Windows.Forms
        $ErrorActionPreference = 'Stop'
        $v = [Text.Encoding]::ASCII.GetString([Convert]::FromBase64String('KIOSK_PAYLOAD')) | ConvertFrom-Json
        try {
        foreach ($kind in 'edge', 'host') {
            $name = 'KioskMvp-' + $v.id + '-' + $kind
            $rule = Get-NetFirewallRule -Name $name -ErrorAction SilentlyContinue
            $protocol = if ($kind -eq 'edge') { 'TCP' } else { 'UDP' }
            $ports = if ($kind -eq 'edge') { $v.ports } else { $v.discovery }
            $program = if ($kind -eq 'edge') { $v.edge } else { $v.host }
            if ($rule) {
                $port = $rule | Get-NetFirewallPortFilter
                if ($rule.Action -ne 'Allow' -or $rule.Direction -ne 'Inbound' -or
                    $rule.Enabled -ne 'True' -or $rule.Profile -ne 'Any' -or
                    ($rule | Get-NetFirewallAddressFilter).RemoteAddress -ne 'LocalSubnet' -or
                    ($rule | Get-NetFirewallApplicationFilter).Program -ne $program -or
                    $port.Protocol -ne $protocol -or
                    (@($port.LocalPort | Sort-Object) -join ',') -ne
                    (@($ports.Split(',') | Sort-Object) -join ',')) { throw 'Existing firewall rule differs' }
            } else {
                New-NetFirewallRule -Name $name -DisplayName ('Kiosk MVP ' + $kind) `
                  -Direction Inbound -Action Allow -RemoteAddress LocalSubnet -Profile Any `
                  -Program $program -Protocol $protocol -LocalPort $ports.Split(',') | Out-Null
            }
        }
        $notice = 'Kiosk: LAN access is ready.'
        } catch { $notice = 'Kiosk: Windows could not configure or verify LAN access.' }
        [Windows.Forms.MessageBox]::Show($notice, 'Kiosk') | Out-Null
    '''.replace('KIOSK_PAYLOAD', encoded)
    command = base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    return [_powershell_program(), '-NoProfile', '-NonInteractive', '-EncodedCommand', command]


def configure_logon(root, caddy):
    """Install an idempotent shortcut for the same DPAPI-owning Windows user."""
    profile = root / LAUNCH_PROFILE
    if not profile.is_file() or _read(profile) != {'version': 1, 'start_on_login': True}:
        return
    command = site_command('site-run', '--root', root, '--caddy', caddy)
    _powershell(r'''
        $ErrorActionPreference = 'Stop'
        $v = [Console]::In.ReadToEnd() | ConvertFrom-Json
        $shell = New-Object -ComObject WScript.Shell
        $path = Join-Path ([Environment]::GetFolderPath('Startup')) ('Kiosk-' + $v.id + '.lnk')
        $exists = Test-Path -LiteralPath $path
        $shortcut = $shell.CreateShortcut($path)
        if ($exists) {
            if ($shortcut.TargetPath -ne $v.target -or $shortcut.Arguments -ne $v.args) {
                throw 'Existing shortcut differs'
            }
        } else {
            $shortcut.TargetPath = $v.target
            $shortcut.Arguments = $v.args
            $shortcut.WorkingDirectory = $v.cwd
            $shortcut.WindowStyle = 7
            $shortcut.Save()
        }
    ''', {'id': host._sha(root / 'public' / 'root-ca.pem')[:16], 'target': command[0],
          'args': subprocess.list2cmdline(command[1:]), 'cwd': str(root)})
