"""Build the frozen Windows host used by both supported deployment sides."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kiosk.maintenance.serve import CADDY_SHA256, verify_caddy
from kiosk.core.update import DATA_SCHEMA_VERSION
from kiosk.features.events import DATA_VERSION, FEATURE_VERSION
from kiosk.version import VERSION
from tools.build_windows_delivery import check_tk_bundle, check_tk_runtime

DATA = ('kiosk/maintenance/templates', 'kiosk/maintenance/static', 'kiosk/templates',
        'kiosk/static', 'kiosk/translations', 'kiosk/publication/renderer_assets')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--caddy', required=True, type=Path)
    parser.add_argument('--onboarding-peer', type=Path,
                        help='Include the validated Windows J-PAKE peer directory')
    args = parser.parse_args()
    verify_caddy(args.caddy)
    output = args.destination.absolute()
    if output.exists():
        raise SystemExit('Build destination already exists.')
    output.mkdir(parents=True)
    scratch = output / 'tmp'
    scratch.mkdir()
    environment = dict(os.environ, TEMP=str(scratch), TMP=str(scratch))
    tk = check_tk_runtime(environment)
    sources = [p for folder in DATA for p in (ROOT / folder).rglob('*') if p.is_file()]
    sources += sorted((ROOT / 'kiosk/maintenance').glob('*.py')) + [Path(__file__)]
    sources += sorted((ROOT / 'kiosk/publication').glob('*.py'))
    sources += sorted((ROOT / 'kiosk/features/events').glob('*.py'))
    sources += [ROOT / 'kiosk/features/admin/routes.py']
    sources += [ROOT / 'kiosk/publication/authority.py'] + sorted((ROOT / 'kiosk/trust').glob('*.py'))
    sources += [ROOT / name for name in ('kiosk/app.py', 'kiosk/diagnostics.py', 'kiosk/discovery.py', 'kiosk/display/cache.py',
                                        'kiosk/display/delivery_authority.py', 'kiosk/display/delivery_capture.py',
                                        'kiosk/delivery/__init__.py', 'kiosk/delivery/state.py',
                                        'kiosk/delivery/profiles.py', 'kiosk/delivery/onboarding.py',
                                        'kiosk/delivery/publication.py', 'kiosk/delivery/routes.py')]
    sources += sorted((ROOT / 'kiosk/core').glob('update*.py')) + [ROOT / 'kiosk/version.py']
    sources += [ROOT / name for name in ('kiosk/launcher/windows.py', 'kiosk/launcher/storage.py',
                                        'kiosk/transport/profile_operations.py', 'kiosk/transport/windows.py',
                                        'tools/build_windows_delivery.py')]
    before = {p.relative_to(ROOT).as_posix(): digest(p) for p in sources}
    entry = output / 'host_entry.py'
    entry.write_text('from kiosk.maintenance.host import main\nraise SystemExit(main())\n',
                     encoding='utf-8')
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir',
               '--name', 'KioskMaintenanceHost', '--paths', str(ROOT),
               '--distpath', str(output / 'dist'), '--workpath', str(output / 'work'),
               '--specpath', str(output)]
    for folder in DATA:
        path = ROOT / folder
        target = folder if path.is_dir() else str(Path(folder).parent)
        command += ['--add-data', str(path) + ';' + target]
    peer_files = {}
    if args.onboarding_peer is not None:
        peer = args.onboarding_peer.absolute()
        manifest_path = peer / 'build.json'
        manifest = json.loads(manifest_path.read_bytes())
        expected = {'KioskOnboardingPeer.exe', 'BouncyCastle.Cryptography.dll', 'BouncyCastle-LICENSE.md'}
        if (set(manifest['files']) != expected
                or manifest['source_sha256'] != digest(ROOT / 'kiosk/display/windows/OnboardingPeer.cs')
                or manifest['sdk_sha256'] != '623936fb1fd171579c706390390711282898cf2c759a5167852e5ab82208f8cb'):
            raise SystemExit('Onboarding helper manifest does not match the reviewed source and dependency.')
        peer_files = dict(manifest['files'], **{'build.json': digest(manifest_path)})
        if any(digest(peer / name) != checksum for name, checksum in peer_files.items()):
            raise SystemExit('Onboarding helper files do not match their manifest.')
    command.append(str(entry))
    with (output / 'build.log').open('wb') as log:
        result = subprocess.run(command, cwd=ROOT, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                timeout=900)
    result.check_returncode()
    bundle = output / 'dist' / 'KioskMaintenanceHost'
    check_tk_bundle(bundle)
    (bundle / 'Setup-Kiosk.cmd').write_text(
        '@echo off\nstart "" "%~dp0KioskMaintenanceHost.exe" site-setup\n', encoding='ascii')
    (bundle / 'caddy').mkdir()
    shutil.copy2(args.caddy, bundle / 'caddy' / 'caddy.exe')
    verify_caddy(bundle / 'caddy' / 'caddy.exe')
    if peer_files:
        installed = bundle / '_internal' / 'onboarding'
        installed.mkdir()
        for name, checksum in peer_files.items():
            path = installed / name
            shutil.copy2(peer / name, path)
            if digest(path) != checksum:
                raise SystemExit('Onboarding helper changed during packaging.')
    package = dict(product='kiosk-maintenance-host', version=VERSION, core_api=1,
                   data_schema=DATA_SCHEMA_VERSION,
                   modules={'events': {'version': FEATURE_VERSION, 'data_version': DATA_VERSION}})
    (bundle / 'package.json').write_text(json.dumps(package, indent=2), encoding='utf-8')
    after = {p.relative_to(ROOT).as_posix(): digest(p) for p in sources}
    if after != before:
        raise SystemExit('Source changed during build; reject mixed evidence.')
    files = {p.relative_to(bundle).as_posix(): digest(p)
             for p in sorted(bundle.rglob('*')) if p.is_file()}
    identity = {'version': VERSION, 'sources': before, 'files': files, 'python': sys.version, 'tk_runtime': tk,
                'caddy_sha256': CADDY_SHA256}
    (output / 'identities.json').write_text(json.dumps(identity, indent=2), encoding='utf-8')
    exe = 'KioskMaintenanceHost.exe'
    print(json.dumps({'result': 'built', 'files': len(files),
                      'host_sha256': files[exe], 'caddy_sha256': CADDY_SHA256}))


if __name__ == '__main__':
    main()
