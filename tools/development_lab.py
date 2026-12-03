"""Read-only observations for one prepared Windows lab operation."""
import base64
import hashlib
import http.client
import ipaddress
import json
from pathlib import Path
import re
import socket
import ssl
import subprocess
import time
from urllib.parse import urlsplit
import uuid

from kiosk.display.delivery_authority import bootstrap
from kiosk.publication.authority import verified
from kiosk.trust.crypto import leaf_spki_sha256


WINDOWS_CONFIRM_TIME_LIMIT = 60  # PrivateState.confirm_time
NATIVE_TICKET_SECONDS = 300  # Maintenance native-ticket lifetime
DEVICE_REQUEST_SECONDS = 90  # PublisherDeviceRequest / offline.renew
PROFILE_MARKER = 'KioskAdminWebView/v1\n'
NANOSECONDS = 1_000_000_000
REMOTE = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$v = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__CONFIG__')) | ConvertFrom-Json
function Read-SmallJson($path) {
    if ($path -and (Test-Path -LiteralPath $path -PathType Leaf)) {
        if ((Get-Item -LiteralPath $path).Length -le 65536) {
            Get-Content -Raw -LiteralPath $path | ConvertFrom-Json
        }
    }
}
$r = [ordered]@{
    hostname = $env:COMPUTERNAME
    account = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    utc = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000
    listeners = $null
}
if ($v.ports) {
    try {
        $r.listeners = @(Get-NetTCPConnection -State Listen |
            Where-Object { $_.LocalPort -in $v.ports -and
                $_.LocalAddress -notin @('127.0.0.1', '::1') } |
            Select-Object -ExpandProperty LocalPort -Unique)
    } catch {}
}
if ($v.webview) {
    try {
        $r.console = (Get-CimInstance Win32_ComputerSystem).UserName
    } catch {}
    try {
        $task = Get-ScheduledTask -TaskName $v.webview.task -TaskPath $v.webview.task_path
        $r.task_user = $task.Principal.UserId
        $r.task_logon = [string]$task.Principal.LogonType
        $origins = 'https://(?:[a-zA-Z0-9.-]+):[0-9]{1,5}(?![0-9])'
        $r.task_origins = @([regex]::Matches(($task.Actions.Arguments -join ' '), $origins).Value |
            Sort-Object -Unique)
    } catch {}
    try {
        $profile = Get-Item -LiteralPath $v.webview.profile
        $marker = Get-Item -LiteralPath (Join-Path $profile.FullName 'owner')
        if (!($profile.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
            !($marker.Attributes -band [IO.FileAttributes]::ReparsePoint) -and $marker.Length -le 32) {
            $r.profile_marker = [IO.File]::ReadAllText($marker.FullName, [Text.Encoding]::ASCII)
            $r.profile_owner = (Get-Acl -LiteralPath $profile.FullName).Owner
        }
        $r.profile_origin = (Read-SmallJson $v.webview.config).maintenance_origin
    } catch {}
}
if ($v.native_log) {
    try {
        $log = Get-Item -LiteralPath $v.native_log
        $r.native_log_time = ([DateTimeOffset]$log.LastWriteTimeUtc).ToUnixTimeSeconds()
        $r.boot_time = ([DateTimeOffset](Get-CimInstance Win32_OperatingSystem).LastBootUpTime).ToUnixTimeSeconds()
        foreach ($line in (Get-Content -LiteralPath $log.FullName -Tail 20)) {
            try {
                $event = $line | ConvertFrom-Json
                if ($event.code -in @('uncertain_time', 'time_confirmation_required', 'time_confirmation_refused')) {
                    $r.native_clock = $event.code
                } elseif ($event.result -in @('admitted','active','time_confirmed')) {
                    $r.native_clock = $event.result
                }
            } catch {}
        }
    } catch {}
}
$r.utc_at_output = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds() / 1000
$r | ConvertTo-Json -Depth 4 -Compress
"""


class InputError(ValueError):
    pass


def read_json(path, limit):
    with path.open('rb') as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise InputError('JSON input exceeds its size limit')
    value = json.loads(payload.decode('utf-8-sig'))
    if not isinstance(value, dict):
        raise InputError('Expected a JSON object')
    return value


def https_origin(value):
    if not isinstance(value, str) or not re.fullmatch(r'https://[A-Za-z0-9.-]+:[0-9]{1,5}', value):
        raise InputError('Expected an exact HTTPS origin with explicit port')
    url = urlsplit(value)
    if not url.port:
        raise InputError('Expected a valid nonzero HTTPS port')
    return url


def observation(target, name, ok, reason, **fields):
    return dict(target=target, check=name, status='PASS' if ok else 'BLOCKED',
                reason='ok' if ok else reason, **fields)


def run(command, timeout):
    return subprocess.run(command, capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)


def collect_vm(inventory, vm, ports):
    guest = str(uuid.UUID(vm['uuid']))
    address_hint = run([inventory['vboxmanage'], 'guestproperty', 'get', guest,
                        '/VirtualBox/GuestInfo/Net/0/V4/IP'], 6)
    if address_hint.returncode or not address_hint.stdout.startswith('Value: '):
        return {'error': 'guest_address_unavailable'}
    try:
        address = str(ipaddress.IPv4Address(address_hint.stdout.removeprefix('Value: ').strip()))
    except ValueError:
        return {'error': 'guest_address_unavailable'}
    for value in (vm['ssh_alias'], vm['user']):
        if not re.fullmatch(r'[a-zA-Z0-9_.-]+', value) or value.startswith('-'):
            raise InputError('Invalid SSH alias or assigned account')
    if not re.fullmatch(r'[a-zA-Z0-9_.-]+', vm['hostname']):
        raise InputError('Invalid assigned machine name')
    config = dict(ports=ports, webview=vm.get('webview'), native_log=vm.get('native_log'))
    encoded = base64.b64encode(json.dumps(config).encode()).decode()
    remote = base64.b64encode(REMOTE.replace('__CONFIG__', encoded).encode('utf-16-le')).decode()
    command = ['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
               '-o', f'UserKnownHostsFile="{Path(inventory["known_hosts"]).resolve()}"',
               '-o', 'GlobalKnownHostsFile=NUL', '-o', f'HostKeyAlias={vm["ssh_alias"]}',
               '-o', 'ConnectTimeout=5', '-o', 'ClearAllForwardings=yes',
               f'{vm["user"]}@{address}', 'powershell', '-NoProfile', '-NonInteractive', '-EncodedCommand', remote]
    before = time.time()
    try:
        result = run(command, 15)
    except subprocess.TimeoutExpired:
        return {'address': address, 'error': 'ssh_probe_timeout'}
    after = time.time()
    if result.returncode:
        err = result.stderr.lower()
        if 'host identification has changed' in err or 'host key verification failed' in err:
            reason = 'ssh_pin_mismatch_or_missing_alias'
        elif 'permission denied' in err:
            reason = 'ssh_account_refused'
        elif 'timed out during banner exchange' in err:
            reason = 'ssh_banner_timeout'
        else:
            reason = 'ssh_unreachable' if result.returncode == 255 else 'ssh_observation_failed'
        return {'address': address, 'error': reason}
    try:
        value = json.loads(result.stdout)
    except ValueError:
        return {'address': address, 'error': 'ssh_observation_invalid'}
    return dict(value, address=address, sample_before=before, sample_after=after)


def attached_lan_pin(service):
    if 'attached_lan' not in service:
        return None
    spec = service['attached_lan']
    if not isinstance(spec, dict) or set(spec) != {'leaf_spki_sha256'}:
        raise InputError('Attached LAN requires only the independently verified leaf SPKI pin')
    pin = spec['leaf_spki_sha256']
    if not isinstance(pin, str) or not re.fullmatch(r'[0-9a-fA-F]{64}', pin):
        raise InputError('Invalid attached LAN leaf SPKI pin')
    try:
        ipaddress.IPv4Address(https_origin(service['origin']).hostname)
    except ipaddress.AddressValueError:
        raise InputError('Attached LAN requires a literal IPv4 HTTPS identity') from None
    return pin.lower()


def probe_https(service, *, attached_address=None):
    origin = https_origin(service['origin'])
    pem = Path(service['ca']).read_text(encoding='ascii')
    if pem.count('-----BEGIN CERTIFICATE-----') != 1:
        raise InputError('Expected a single fixture public CA')
    digest = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()
    if digest != service['ca_sha256'].lower():
        return 'public_ca_fingerprint_mismatch', None
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=pem)
    connection = http.client.HTTPSConnection(origin.hostname, origin.port, context=context, timeout=4)
    path, expected = ('/api/health', 200) if service['role'] == 'maintenance' else ('/', 404)
    try:
        if attached_address is not None:
            pin = attached_lan_pin(service)
            if pin is None:
                raise InputError('Attached LAN TCP address requires an explicit service pin')
            address = str(ipaddress.IPv4Address(attached_address))
            with socket.create_connection((address, origin.port), timeout=4) as raw:
                connection.sock = context.wrap_socket(raw, server_hostname=origin.hostname)
            leaf = ssl.DER_cert_to_PEM_cert(connection.sock.getpeercert(binary_form=True))
            if leaf_spki_sha256(leaf) != pin:
                return 'attached_lan_leaf_pin_mismatch', None
            if service['role'] == 'content':
                path, expected = '/api/version', 200
        connection.request('GET', path)
        with connection.getresponse() as response:
            code = response.status
        return (None if code == expected else 'unexpected_http_status'), code
    except ssl.SSLCertVerificationError:
        return 'tls_identity_or_validity_refused', None
    except ssl.SSLError:
        return 'tls_handshake_refused', None
    except (OSError, http.client.HTTPException):
        return 'https_unreachable', None
    finally:
        connection.close()


def evaluate(inventory, snapshots, reference, ticket, probe=probe_https):
    checks = []
    for vm in inventory['vms']:
        name = vm['hostname']
        found = snapshots[name]
        if 'error' in found:
            checks.append(observation(name, 'ssh_identity', False, found['error'], address=found.get('address')))
            continue
        account = f'{name}\\{vm["user"]}'.casefold()
        identity = found.get('hostname', '').casefold() == name.casefold() and found.get('account', '').casefold() == account
        address = found['address']
        checks.append(observation(name, 'ssh_identity', identity, 'vm_identity_mismatch', address=address))
        if not identity:
            continue
        first, last, utc = (found[key] for key in ('sample_before', 'sample_after', 'utc'))
        utc_at_output = found.get('utc_at_output', utc)
        low, high = utc_at_output - last, utc - first
        coherent = utc_at_output >= utc and low <= high
        limit = WINDOWS_CONFIRM_TIME_LIMIT
        if ticket:
            # Whole possible clock interval at check time must fit the current ticket window.
            now = time.time()
            in_window = ticket['issued'] <= now + low and now + high < ticket['expires']
        else:
            in_window = True
        aligned = reference and coherent and low >= -limit and high <= limit and in_window
        reason = ('utc_reference_unverified' if not reference else 'utc_changed_during_probe' if not coherent
                  else 'ticket_window_refused' if not in_window
                  else 'utc_outside_confirm_time_window' if low > limit or high < -limit
                  else 'utc_uncertain_with_request_latency')
        checks.append(observation(name, 'utc', aligned, reason, offset_seconds=[round(low, 3), round(high, 3)]))
        if vm.get('native_log'):
            clock = found.get('native_clock')
            updated = found.get('native_log_time', 0)
            fresh = found.get('boot_time', utc + 1) <= updated and 0 <= utc - updated <= 60
            checks.append(observation(name, 'native_time', fresh and clock in ('admitted', 'active', 'time_confirmed'),
                                      clock if fresh and clock else 'native_time_observation_unavailable'))
        for service in vm.get('services', []):
            role = service['role']
            origin = https_origin(service['origin'])
            attached = attached_lan_pin(service) is not None
            route = dict(tcp_address=address) if attached else {}
            listeners = found.get('listeners')
            listening = listeners is not None and origin.port in listeners
            checks.append(observation(name, f'{role}_listener', listening,
                                      'listener_state_unreadable' if listeners is None else 'service_not_listening',
                                      port=origin.port))
            try:
                stale = not attached and ipaddress.ip_address(origin.hostname) != ipaddress.ip_address(address)
            except ValueError:
                stale = False
            checks.append(observation(name, f'{role}_address', not stale, 'configured_https_address_stale',
                                      configured_host=origin.hostname, **route))
            if listening and not stale:
                why, http = probe(service, attached_address=address) if attached else probe(service)
                checks.append(observation(name, f'{role}_https', why is None, why, http_status=http, **route))
            else:
                checks.append(dict(target=name, check=f'{role}_https', status='NOT RUN',
                                   reason='listener_or_configured_address_unready'))
        if vm.get('webview'):
            webview = vm['webview']
            checks.append(observation(name, 'interactive_console', (found.get('console') or '').casefold() == account,
                                      'assigned_interactive_session_unavailable'))
            task = (found.get('task_user') or '').casefold() in (account, vm['user'].casefold())
            checks.append(observation(name, 'webview_task', task and found.get('task_logon') == 'Interactive',
                                      'webview_task_or_interactive_account_mismatch'))
            owner = (found.get('profile_owner') or '').casefold()
            marker = found.get('profile_marker')
            checks.append(observation(name, 'webview_profile_owner',
                                      owner == account and marker == PROFILE_MARKER,
                                      'webview_profile_unreadable' if not owner or marker is None
                                      else 'webview_profile_marker_mismatch' if marker != PROFILE_MARKER
                                      else 'webview_profile_acl_owner_mismatch'))
            configured = found.get('profile_origin')
            expected = webview['origin']
            port = https_origin(expected).port
            task_origins = [item for item in found.get('task_origins') or [] if https_origin(item).port == port]
            same = (not task_origins or task_origins == [expected]) and (not configured or configured == expected)
            checks.append(observation(name, 'webview_origin', same and bool(task_origins or configured),
                                      'webview_origin_stale' if not same else 'webview_origin_unreadable',
                                      task_origin_present=bool(task_origins), profile_origin_present=bool(configured)))
            try:
                web_host = https_origin(configured or expected).hostname
                stale = ipaddress.ip_address(web_host) != ipaddress.ip_address(address)
            except ValueError:
                stale = False  # A DNS name is checked by strict HTTPS, separately from SSH.
            checks.append(observation(name, 'webview_address', not stale, 'webview_address_stale'))
    return checks


def utc_reference(inventory):
    # Caller supplies the assigned independent phone endpoint. Never reconnect or start an app.
    phone = inventory['utc_reference']
    try:
        command = ['adb', '-s', phone['endpoint'], 'shell']
        device = run([*command, 'getprop ro.serialno; settings get global auto_time'], 5)
        if device.returncode or device.stdout.split() != [phone['serial'], '1']:
            return False
        for _ in range(5):
            first = time.time_ns()
            sample = run([*command, 'date', '+%s.%N'], 5)
            last = time.time_ns()
            timestamp = re.fullmatch(r'([0-9]{1,12})\.([0-9]{1,9})', sample.stdout.strip())
            if sample.returncode or not timestamp or not 0 <= last - first <= 2 * NANOSECONDS:
                return False
            seconds, fraction = timestamp.groups()
            phone_utc = int(seconds) * NANOSECONDS + int(fraction.ljust(9, '0'))
            # The entire possible offset, including ADB latency, must fit in one second.
            if last - NANOSECONDS <= phone_utc <= first + NANOSECONDS:
                return True
        return False
    except (OSError, subprocess.TimeoutExpired):
        return False


def inspect(inventory, ticket_path):
    if not inventory['vms']:
        raise InputError('Select at least one VM')
    pins = Path(inventory['known_hosts']).read_bytes()
    if hashlib.sha256(pins).hexdigest() != inventory['known_hosts_sha256'].lower():
        raise InputError('Assigned SSH pin file hash mismatch')
    guests = run([inventory['vboxmanage'], 'list', 'runningvms'], 6)
    if guests.returncode:
        raise InputError('VirtualBox running VM list unavailable')
    active = {guest.lower() for guest in re.findall(r'\{([0-9a-fA-F-]{36})\}\s*$', guests.stdout, re.MULTILINE)}
    reference = utc_reference(inventory)
    snapshots = {}
    for vm in inventory['vms']:
        if str(uuid.UUID(vm['uuid'])) not in active:
            snapshots[vm['hostname']] = {'error': 'vm_not_running'}
            continue
        ports = [https_origin(item['origin']).port for item in vm.get('services', [])]
        try:
            snapshots[vm['hostname']] = collect_vm(inventory, vm, ports)
        except (OSError, subprocess.TimeoutExpired):
            snapshots[vm['hostname']] = {'error': 'vm_probe_unavailable'}
    ticket = read_json(ticket_path, 4096) if ticket_path else None
    if ticket is not None and (type(ticket.get('issued')) is not int or type(ticket.get('expires')) is not int
                   or not 0 < ticket['expires'] - ticket['issued'] <= NATIVE_TICKET_SECONDS):
        raise InputError('Invalid native ticket window')
    checks = evaluate(inventory, snapshots, reference, ticket)
    if inventory.get('bootstrap'):
        spec = inventory['bootstrap']
        path = Path(spec['path'])
        try:
            data = path.read_bytes()
            if len(data) > 32768 or hashlib.sha256(data).hexdigest() != spec['sha256'].lower():
                checks.append(observation('bootstrap', 'public_identity', False, 'bootstrap_fingerprint_mismatch'))
            else:
                value = json.loads(data.decode('utf-8-sig'))
                validation_time = int(time.time()) if spec.get('fresh_required') else value['issued_at']
                bootstrap(value, validation_time)
                origins = {service['origin'] for vm in inventory['vms'] for service in vm.get('services', [])
                           if service['role'] == 'content'}
                bound = (value['origin'] == spec['origin'] and value['group_id'] == spec['group']
                         and (not origins or value['origin'] in origins))
                reference_ok = reference or not spec.get('fresh_required')
                checks.append(observation('bootstrap', 'public_identity', bound and reference_ok,
                                          'bootstrap_origin_or_group_mismatch' if not bound
                                          else 'utc_reference_unverified'))
        except (ValueError, OSError, TypeError, KeyError) as exc:
            reason = ('bootstrap_outside_validity_window' if str(exc) == 'bootstrap_expired_or_future'
                      else 'bootstrap_unreadable_or_invalid')
            checks.append(observation('bootstrap', 'public_identity', False, reason))
    return dict(scope='read-only Windows lab readiness', utc_reference_matched=reference, checks=checks)


def wait_request(inventory, path, issued_after):
    if not utc_reference(inventory):
        return dict(checks=[observation('pairing', 'request', False, 'utc_reference_unverified')])
    expected = inventory['request']
    if not 0 <= time.time() - issued_after < DEVICE_REQUEST_SECONDS:
        return dict(checks=[observation('pairing', 'request', False, 'request_capture_window_refused')])
    deadline = issued_after + DEVICE_REQUEST_SECONDS
    reason = 'fresh_request_json_unavailable'
    while time.time() < deadline:
        try:
            value = read_json(path, 65536)
            doc = value['request']
            now = time.time()
            if not (type(doc['issued']) is int and type(doc['expires']) is int
                    and issued_after <= doc['issued'] <= now < doc['expires']
                    and 0 < doc['expires'] - doc['issued'] <= DEVICE_REQUEST_SECONDS):
                reason = 'request_time_window_refused'
                time.sleep(0.25)
                continue
            key = base64.b64decode(doc['device_key'], validate=True)
            if verified(value['proof'], key, 'device-request') != doc:
                raise ValueError('invalid proof')
            if (doc['action'] != 'add-device' or doc['device_id'] != hashlib.sha256(key).hexdigest()
                    or doc['origin'] != expected['origin'] or doc['group_id'] != expected['group']
                    or doc['user_id'] != expected['user']):
                reason = 'request_identity_mismatch'
                break
            if time.time() < doc['expires']:
                return dict(checks=[observation('pairing', 'request', True, '',
                                                expires_utc_epoch=doc['expires'])])
            reason = 'request_time_window_refused'
        except (OSError, ValueError, KeyError, TypeError):
            pass  # A file may already exist while the system picker is still writing it.
        time.sleep(0.25)
    return dict(checks=[observation('pairing', 'request', False, reason)])
