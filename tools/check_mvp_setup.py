"""Install the exact candidate into a new local fixture and verify strict HTTPS."""

import argparse
from contextlib import closing
import ctypes
from ctypes import wintypes
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import time
import winreg

from kiosk.maintenance import site_setup as site


APP_ID = r'Software\Microsoft\Windows\CurrentVersion\Uninstall\{888758C5-FEAE-4554-8B60-D54B25CBADBD}_is1'


def sha(path):
    with path.open('rb') as binary:
        return hashlib.file_digest(binary, 'sha256').hexdigest()


def isolated_ports():
    with socket.socket() as first, socket.socket() as second:
        for item in (first, second):
            item.bind(('127.0.0.1', 0))
        return tuple(str(item.getsockname()[1]) for item in (first, second))


def request(name, port, context, path, *, value=None, headers=None):
    with closing(http.client.HTTPSConnection(name, int(port), context=context, timeout=4)) as connection:
        # Keep the original HTTPS name for verification and change only routing.
        connection._create_connection = lambda _, timeout, source_address: socket.create_connection(
            ('127.0.0.1', int(port)), timeout, source_address)
        connection.request('GET' if value is None else 'POST', path,
                           None if value is None else json.dumps(value), headers or {})
        with connection.getresponse() as response:
            return response.status, response.headers, response.read()


def open_window(command):
    process = subprocess.Popen([str(item) for item in command], creationflags=subprocess.CREATE_NO_WINDOW)
    api = ctypes.windll.user32
    handles = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    api.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    api.IsWindowVisible.argtypes = [wintypes.HWND]
    api.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    api.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

    @callback
    def collect(handle, _):
        process_id = wintypes.DWORD()
        api.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
        if process_id.value == process.pid and api.IsWindowVisible(handle) and api.GetWindowTextLengthW(handle):
            handles.append(handle)
        return True

    try:
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline and process.poll() is None:
            api.EnumWindows(collect, 0)
            if handles:
                api.PostMessageW(handles[0], 0x0010, 0, 0)  # WM_CLOSE, exact fixture process.
                if process.wait(timeout=20) == 0:
                    return
                break
            time.sleep(.25)
        raise RuntimeError('No usable window opened for the installed entry point.')
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installer', required=True, type=Path)
    parser.add_argument('--manifest', required=True, type=Path)
    parser.add_argument('--results', required=True, type=Path)
    parser.add_argument('--account-publishing', action='store_true')
    args = parser.parse_args()
    # Do not let a test replace the user's installation of the same product.
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APP_ID):
            raise SystemExit('A retained installation already uses this installer identity.')
    except FileNotFoundError:
        pass
    manifest = json.loads(args.manifest.read_bytes())
    if sha(args.installer) != manifest['files_sha256']['KioskSetup.exe']:
        raise SystemExit('Installer hash differs from the manifest.')
    folder = args.results.absolute()
    folder.mkdir(parents=True, exist_ok=False)
    candidates = [str(address) for address, network in site.attached_interfaces() if network.prefixlen < 31]
    if not candidates:
        raise SystemExit('A connected private IPv4 interface is required.')
    address = candidates[0]
    programs = folder / 'programs'
    state = folder / 'site'
    report = dict(release=manifest['release'], source_commit=manifest['source_commit'],
                  installer_sha256=manifest['files_sha256']['KioskSetup.exe'],
                  scope='Windows installed host, isolated site, real TLS over local routing', checks={})
    checks = report['checks']
    process = None
    exe = programs / 'Kiosk.exe'
    uninstaller = programs / 'unins000.exe'
    try:
        subprocess.run([str(args.installer.absolute()), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
                        '/NOICONS', f'/DIR={programs}', f'/LOG={folder / "install.log"}'],
                       check=True, timeout=180)
        for path, digest in manifest['installed_files_sha256'].items():
            if sha(programs / path) != digest:
                raise RuntimeError('Installed file differs from its manifest.')
        checks['installed_files'] = len(manifest['installed_files_sha256'])
        open_window([exe])
        open_window([exe, 'site-setup', '--root', state])
        client = programs / 'client'
        open_window([client / 'KioskConnect.exe', '--simple', '--root', folder / 'client-state',
                     '--shell', client / 'shell' / 'KioskOfflineDisplay.exe'])
        checks['installed_windows_opened'] = ['Kiosk', 'server setup', 'Connect simple']
        content, maintenance = isolated_ports()
        params = ['--root', str(state)]
        password = secrets.token_urlsafe(24)

        def prepare(group, password):
            subprocess.run([str(exe), 'site-prepare', *params, '--group', group, '--site-ip', address,
                            '--content-port', content, '--maintenance-port', maintenance,
                            *(['--account-publishing'] if args.account_publishing else [])],
                           env=dict(os.environ, KIOSK_MAINT_ADMIN_PASSWORD=password),
                           capture_output=True, check=True, timeout=100)

        prepare('isolated-smoke', password)
        paths = ('install.json', 'public/root-ca.cer', 'public/publisher-public.json',
                 'public/bootstrap.json', 'content/config/content.json', 'maintenance/config/maintenance.json')
        identity = {path: sha(state / path) for path in paths}
        prepare('other-group', secrets.token_urlsafe(24))
        if identity != {path: sha(state / path) for path in paths}:
            raise RuntimeError('Repeat setup changed the installation identity.')
        checks['repeat_preserved_identity'] = True

        context = ssl.create_default_context(cafile=str(state / 'public/root-ca.pem'))
        caddy = programs / 'caddy' / 'caddy.exe'

        def start():
            return subprocess.Popen([str(exe), 'site-run', *params, '--log', str(folder / 'host.log')],
                                    creationflags=subprocess.CREATE_NO_WINDOW)

        def wait_healthy(process):
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline and process.poll() is None:
                if site.health(state, caddy):
                    return
                time.sleep(.5)
            raise RuntimeError('The installed fixture did not become ready.')

        process = start()
        wait_healthy(process)
        checks['both_https_ready'] = True
        for hostname, trust, name, rejection in (
            (address, ssl.create_default_context(), 'untrusted_ca_refused', ssl.SSLCertVerificationError),
            ('127.0.0.1', context, 'wrong_name_refused', ssl.SSLError),
        ):
            try:
                request(hostname, maintenance, trust, '/api/health')
            except rejection:
                checks[name] = True
            else:
                raise RuntimeError(name + ' check failed.')

        status, response_headers, raw = request(address, maintenance, context, '/api/state')
        csrf = json.loads(raw)['csrf']
        cookies = '; '.join(item.split(';', 1)[0] for item in response_headers.get_all('Set-Cookie', []))
        headers = {'Content-Type': 'application/json', 'Origin': f'https://{address}:{maintenance}',
                   'X-CSRF-Token': csrf, 'Cookie': cookies}
        if status != 200 or json.loads(raw)['authenticated']:
            raise RuntimeError('Expected anonymous initial state.')
        if json.loads(raw).get('account_feed_enabled', False) != args.account_publishing:
            raise RuntimeError('Installed site reported a different account publishing mode.')
        if args.account_publishing:
            checks['account_publishing_opt_in'] = True
        for credentials, expected in ((secrets.token_urlsafe(24), 401), (password, 200)):
            status, _, raw = request(address, maintenance, context, '/api/login',
                                     value={'user': 'admin', 'password': credentials}, headers=headers)
            if status != expected or (expected == 200 and not json.loads(raw)['authenticated']):
                raise RuntimeError(f'The installed login check returned HTTP {status}, expected {expected}.')
        checks['login_and_wrong_password'] = True
        status, _, markup = request(address, maintenance, context, '/?kiosk_app=publication-v1')
        if status != 200 or b'id="device-access-code"' not in markup or b'id="feed-draft"' not in markup:
            raise RuntimeError('Candidate Maintenance entry points were not served.')
        checks['maintenance_and_editor_present'] = True
        duplicate = start()
        if duplicate.wait(timeout=20) == 0 or not site.health(state, caddy):
            raise RuntimeError('A second process did not respect the site lease.')
        checks['duplicate_start_refused'] = True
        process.terminate()
        process.wait(timeout=20)
        deadline = time.monotonic() + 8
        while site.health(state, caddy):
            if time.monotonic() >= deadline:
                raise RuntimeError('An HTTPS edge remained after the site process stopped.')
            time.sleep(.25)
        process = start()
        wait_healthy(process)
        if identity != {path: sha(state / path) for path in paths}:
            raise RuntimeError('Site restart changed the installation identity.')
        checks['forced_stop_and_restart_preserved_identity'] = True
        report['result'] = 'PASS'
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError) as error:
        report.update(result='FAIL', error_type=type(error).__name__)
        raise
    finally:
        if process and process.poll() is None:
            if site.request_stop(state):
                process.wait(timeout=45)
            else:
                process.terminate()
                process.wait(timeout=15)
        if uninstaller.is_file():
            removed = subprocess.run([str(uninstaller), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
                                      f'/LOG={folder / "uninstall.log"}'], timeout=90)
            checks['fixture_uninstalled'] = removed.returncode == 0
        (folder / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(folder / 'results.json')


if __name__ == '__main__':
    main()
