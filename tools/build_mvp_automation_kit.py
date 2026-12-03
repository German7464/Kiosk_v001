"""Build the Windows installer and retain the accepted renderer, APK and operator."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from zipfile import ZIP_STORED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
ACCEPTED_KIT_SHA256 = '7fbc0649d2078bc27f79dbf3e24d3b9f4cd93d39abcaf3b70cf069b05a5573a3'
RELEASE = '3.0.19-automation.2'


def digest(path):
    with path.open('rb') as binary:
        return hashlib.file_digest(binary, 'sha256').hexdigest()


def unzip(archive, directory):
    seen = set()
    for member in archive.infolist():
        parts = PurePosixPath(member.filename).parts
        key = member.filename.casefold()
        if (not parts or member.is_dir() or key in seen or '..' in parts or
                member.filename.startswith('/') or ':' in key or '\\' in key):
            raise ValueError('Unsafe or duplicate ZIP member.')
        seen.add(key)
        destination = directory.joinpath(*parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(member) as source, destination.open('xb') as output:
            shutil.copyfileobj(source, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-build', required=True, type=Path)
    parser.add_argument('--client-build', required=True, type=Path)
    parser.add_argument('--accepted-kit', required=True, type=Path)
    parser.add_argument('--iscc', required=True, type=Path)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    release_paths = ['kiosk', 'tools', 'docs/MVP_AUTOMATION_START_RU.md', 'docs/MVP_AUTOMATION_PUBLISHER_RU.md']
    subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', *release_paths], cwd=ROOT, check=True)
    if subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard', '--', *release_paths], cwd=ROOT):
        raise SystemExit('Commit all candidate source and instructions before packaging.')
    if digest(args.accepted_kit) != ACCEPTED_KIT_SHA256:
        raise SystemExit('Accepted kit SHA-256 mismatch.')
    build = json.loads((args.host_build / 'identities.json').read_bytes())
    host = args.host_build / 'dist' / 'KioskMaintenanceHost'
    if ({p.relative_to(host).as_posix() for p in host.rglob('*') if p.is_file()} != set(build['files']) or
            any(digest(ROOT / path) != checksum for path, checksum in build['sources'].items()) or
            any(digest(host / path) != checksum for path, checksum in build['files'].items())):
        raise SystemExit('Host build inventory or source differs.')
    output = args.destination.absolute()
    output.mkdir(parents=True, exist_ok=False)
    parts = output / 'parts'
    windows = output / 'windows-files'
    parts.mkdir()
    shutil.copytree(host, windows, ignore=shutil.ignore_patterns('Setup-Kiosk.cmd'))
    (windows / 'KioskMaintenanceHost.exe').rename(windows / 'Kiosk.exe')
    app_files = ['Kiosk-Android-universal-v15.apk', 'KioskMvpOperator.zip']
    with ZipFile(args.accepted_kit) as accepted:
        original = json.loads(accepted.read('SHA256.json'))
        for name in (*app_files, 'Kiosk-MVP-LAN-client.zip'):
            file = parts / name
            with accepted.open(name) as source, file.open('xb') as target:
                shutil.copyfileobj(source, target)
            if digest(file) != original['files_sha256'][name]:
                raise SystemExit('Accepted artifact digest mismatch.')
    with ZipFile(parts / 'Kiosk-MVP-LAN-client.zip') as archive:
        prior_client = output / 'accepted-client'
        unzip(archive, prior_client)
    client = json.loads((args.client_build / 'identities.json').read_bytes())
    if (client['variant'] != 'KioskConnect' or client['version'] != build['version'] or
            not client['review_ui']['shippable'] or
            any(digest(ROOT / path) != checksum for path, checksum in client['sources'].items())):
        raise SystemExit('Client variant, source or bundled review differs.')
    subprocess.run(['git', 'diff', '--quiet', original['source_commit'], '--', 'tools/update_helper.cs'],
                   cwd=ROOT, check=True)
    for path, checksum in client['files'].items():
        path = path.replace('\\', '/')
        source = args.client_build / path
        if digest(source) != checksum:
            raise SystemExit('Client build digest mismatch.')
        name = path.removeprefix('dist/KioskConnect/')
        if name == 'KioskUpdateHelper.exe':
            source = prior_client / name
        if name in ('shell/KioskOfflineDisplay.exe', 'KioskUpdateHelper.exe'):
            if digest(source) != original['executables_sha256'][name]:
                raise SystemExit('Accepted native shell or update helper digest mismatch.')
        target = windows / 'client' / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            raise SystemExit('Duplicate Windows client member.')
        shutil.copyfile(source, target)

    manuals = ('START-RU.md', 'PUBLISHER-RU.md')
    for kind, filename in zip(('START', 'PUBLISHER'), manuals):
        shutil.copyfile(ROOT / f'docs/MVP_AUTOMATION_{kind}_RU.md', parts / filename)
    with (output / 'installer-build.log').open('wb') as log:
        subprocess.run([str(args.iscc.absolute()), f'--define=KitVersion={RELEASE}',
                        f'--define=KitFiles={windows}', f'--define=KitOutput={parts}',
                        str(ROOT / 'tools/kiosk_mvp_setup.iss')], cwd=ROOT, stdout=log,
                       stderr=subprocess.STDOUT, check=True, timeout=300)
    files = [parts / name for name in ('KioskSetup.exe', *app_files, *manuals)]
    result = {
        'release': RELEASE,
        'host_component_version': build['version'],
        'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
        'accepted_source': original['source_commit'], 'accepted_kit_sha256': ACCEPTED_KIT_SHA256,
        'apk_version_code': original['version_code'], 'apk_signer_sha256': original['apk_signer_sha256'],
        'compiler_sha256': digest(args.iscc), 'files_sha256': {path.name: digest(path) for path in files},
        'installed_files_sha256': {p.relative_to(windows).as_posix(): digest(p)
                                   for p in sorted(windows.rglob('*')) if p.is_file()},
    }
    manifest = parts / 'SHA256.json'
    manifest.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    kit = output / f'Kiosk-MVP-{RELEASE}.zip'
    with ZipFile(kit, 'x', ZIP_STORED) as archive:
        for path in (*files, manifest):
            archive.write(path, path.name)
    with ZipFile(kit) as archive:
        for path in (*files, manifest):
            with archive.open(path.name) as binary:
                if hashlib.file_digest(binary, 'sha256').hexdigest() != digest(path):
                    raise SystemExit('Final archive verification failed.')
    summary = {'kit': kit.name, 'kit_sha256': digest(kit), 'bytes': kit.stat().st_size, **result}
    (output / 'verified.json').write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: summary[key] for key in ('kit', 'kit_sha256', 'bytes', 'source_commit')}))


if __name__ == '__main__':
    main()
