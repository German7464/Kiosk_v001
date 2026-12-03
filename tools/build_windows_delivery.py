"""Build an isolated portable Windows client; no installation or trust changes."""
import argparse
import hashlib
from importlib.metadata import version as distribution_version
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kiosk.version import VERSION
from kiosk.display import page_view
from tools.build_offline_display import (
    DIAGNOSTIC_PIN, DIAGNOSTIC_SHELL_FILES, SDK_SHA256, SDK_VERSION, event_renderer_hashes, native_source_hashes,
)
from tools.build_onboarding_peer import read_candidate as read_onboarding_candidate


REVIEW_ORIGIN = 'https://review.kiosk.invalid'
REVIEW_RUNTIME = ('index.html', 'review.css', 'review.js', 'messages.json')
REVIEW_SCHEMA = 'projection-v1.schema.json'
REVIEW_MANIFEST = 'review-assets.json'
TK_PROBE = r'''
import json
import sys
import tkinter

tcl = tkinter.Tcl()
patchlevel = tcl.eval('info patchlevel')
root = tkinter.Tk()
root.withdraw()
root.update_idletasks()
root.destroy()
print(json.dumps({
    'tcl': tkinter.TclVersion,
    'tk': tkinter.TkVersion,
    'patchlevel': patchlevel,
    'executable': sys.executable,
}))
'''
TK_BUNDLE = ('_tkinter.pyd', 'tcl86t.dll', 'tk86t.dll', '_tcl_data/init.tcl', '_tk_data/tk.tcl')
SHELL_FILES = ('KioskOfflineDisplay.exe', 'Microsoft.Web.WebView2.Core.dll', 'Microsoft.Web.WebView2.WinForms.dll',
               'WebView2Loader.dll', 'WebView2-LICENSE.txt', 'WebView2-NOTICE.txt', *DIAGNOSTIC_SHELL_FILES)


def check_tk_runtime(environment):
    """Refuse a Tk-less build instead of silently dropping the connection UI."""
    try:
        result = subprocess.run([sys.executable, '-c', TK_PROBE], cwd=Path(environment['TEMP']),
                                capture_output=True, text=True, timeout=30, env=environment)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError('Tk startup probe could not run: ' + str(error)) from None
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        raise RuntimeError('Tk startup probe failed: ' + (detail[-1] if detail else 'no output'))
    try:
        runtime = json.loads(result.stdout)
    except ValueError:
        raise RuntimeError('Tk startup probe returned invalid JSON') from None
    if (str(runtime.get('tcl')), str(runtime.get('tk')), runtime.get('patchlevel')) != ('8.6', '8.6', '8.6.15'):
        raise RuntimeError('Tk runtime must be Tcl/Tk 8.6.15, got ' + repr(runtime))
    return runtime


def check_tk_bundle(client):
    """Require the PyInstaller output to contain Tcl/Tk, not just Python bindings."""
    internal = Path(client) / '_internal'
    missing = [name for name in TK_BUNDLE if not (internal / name).is_file()]
    if missing:
        raise RuntimeError('Tk bundle is incomplete: ' + ', '.join(missing))


def collect_review_ui(source):
    """Require and hash one exact bundled review asset set; no silent substitution."""
    source = Path(source)
    expected = REVIEW_RUNTIME + (REVIEW_SCHEMA, REVIEW_MANIFEST)
    if not source.is_dir():
        raise RuntimeError('Review UI assets missing: ' + str(source))
    present = {item.name for item in source.iterdir() if item.is_file()}
    if present != set(expected):
        raise RuntimeError('Review UI asset set is not exact')
    for name in expected:
        item = source / name
        if (getattr(item.stat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise RuntimeError('Review UI asset is a link: ' + name)
    try:
        manifest = json.loads((source / REVIEW_MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise RuntimeError('Review UI manifest is not valid JSON') from None
    if (not isinstance(manifest, dict)
            or set(manifest) != {'version', 'origin', 'runtime', 'schema', 'files'}
            or manifest['version'] != 1 or manifest['origin'] != REVIEW_ORIGIN
            or list(manifest['runtime']) != list(REVIEW_RUNTIME)
            or manifest['schema'] != REVIEW_SCHEMA or not isinstance(manifest['files'], dict)):
        raise RuntimeError('Review UI manifest is not the frozen shape')
    if set(manifest['files']) != set(REVIEW_RUNTIME + (REVIEW_SCHEMA,)):
        raise RuntimeError('Review UI manifest file set mismatch')
    files = {}
    for name in expected:
        payload = (source / name).read_bytes()
        if name != REVIEW_MANIFEST:
            entry = manifest['files'][name]
            if (not isinstance(entry, dict) or set(entry) != {'size', 'sha256'}
                    or entry['size'] != len(payload)
                    or entry['sha256'] != hashlib.sha256(payload).hexdigest()):
                raise RuntimeError('Review UI hash mismatch: ' + name)
        files[name] = payload
    return ({name: files[name] for name in REVIEW_RUNTIME},
            {'origin': REVIEW_ORIGIN,
             'runtime': {name: hashlib.sha256(files[name]).hexdigest() for name in REVIEW_RUNTIME},
             'schema_sha256': hashlib.sha256(files[REVIEW_SCHEMA]).hexdigest(),
             'manifest_sha256': hashlib.sha256(files[REVIEW_MANIFEST]).hexdigest()})


def read_shell_candidate(directory, expected_sources, pin, events):
    """Validate the native build and return the exact bytes that will be copied."""
    manifest = (directory / 'build.json').read_bytes()
    expected = json.loads(manifest.decode('utf-8'))
    if not isinstance(expected, dict) or not isinstance(expected.get('sources'), dict):
        raise RuntimeError('Native shell manifest missing its source inventory')
    declared_sources = {Path(name).as_posix(): digest for name, digest in expected['sources'].items()}
    if len(declared_sources) != len(expected['sources']) or declared_sources != expected_sources:
        raise RuntimeError('Native source changed; a fresh native build is required')
    if (expected.get('sdk_version'), expected.get('sdk_sha256')) != (SDK_VERSION, SDK_SHA256):
        raise RuntimeError('Native shell SDK identity mismatch')
    if expected.get('diagnostics') != DIAGNOSTIC_PIN or expected.get('product_version') != VERSION:
        raise RuntimeError('Native shell diagnostic dependency or product version mismatch')
    if expected.get('page_renderer') != pin:
        raise RuntimeError('Native shell page renderer identity mismatch')
    if expected.get('event_renderer') != events:
        raise RuntimeError('Native shell Events renderer identity missing or stale; a fresh native build is required')
    files = expected.get('files')
    if not isinstance(files, dict) or set(files) != set(SHELL_FILES):
        raise RuntimeError('Native shell manifest file set mismatch')
    payloads = {'build.json': manifest}
    for filename in SHELL_FILES:
        payload = (directory / filename).read_bytes()
        if hashlib.sha256(payload).hexdigest() != files[filename]:
            raise RuntimeError('Native shell identity mismatch: ' + filename)
        payloads[filename] = payload
    return expected, payloads


def main():
    started = time.monotonic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', required=True, type=Path)
    parser.add_argument('--shell-candidate', required=True, type=Path)
    parser.add_argument('--connect-ui', action='store_true', help='Build additive Tk connection window')
    parser.add_argument('--onboarding-peer', type=Path, help='Validated J-PAKE peer candidate for Connect')
    parser.add_argument('--review-ui', type=Path, help='Explicit review asset source; defaults to the owner source')
    parser.add_argument('--review-fixture', action='store_true',
                        help='Mark the supplied review assets as a local, non-shippable fixture')
    args = parser.parse_args()
    if args.onboarding_peer is not None and not args.connect_ui:
        parser.error('--onboarding-peer requires --connect-ui')
    root = Path(__file__).resolve().parents[1]
    output = args.destination.absolute()
    name = 'KioskConnect' if args.connect_ui else 'KioskDelivery'
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    try:
        if not compiler.is_file():
            raise RuntimeError('Windows .NET Framework compiler required for the update helper.')
        pin = page_view.renderer_pin()
        native_before = native_source_hashes(root)
        expected, shell_files = read_shell_candidate(args.shell_candidate, native_before, pin,
                                                     event_renderer_hashes(root))
        onboarding = read_onboarding_candidate(args.onboarding_peer) if args.onboarding_peer else None
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, json.dumps({'result': 'failed', 'status': 'FAIL', 'mode': 'build',
                                  'variant': name, 'check': 'native_preflight', 'reason': str(error),
                                  'packaging': 'NOT RUN', 'elapsed_seconds': round(time.monotonic() - started, 3)})
                    + '\n')
    output.mkdir(parents=True, exist_ok=False)
    review_source = (args.review_ui or (root/'kiosk/maintenance/review_ui')).absolute()
    _, review_identity = collect_review_ui(review_source)
    review_before = review_identity.copy()
    review_identity.update(source=str(review_source), fixture=bool(args.review_fixture),
                           shippable=not args.review_fixture)
    build_temp = tempfile.mkdtemp(prefix='.build-temp-', dir=output)
    environment = dict(os.environ, TEMP=build_temp, TMP=build_temp)
    tk_runtime = check_tk_runtime(environment) if args.connect_ui else None
    sources = [*sorted((root/'kiosk/display').glob('delivery_*.py')), root/'kiosk/display/native_crypto.py',
               root/'kiosk/discovery.py',
               root/'kiosk/display/coordinator.py', root/'kiosk/display/cache.py',
               root/'kiosk/display/page_view.py', root/'kiosk/display/session.py', root/'kiosk/version.py',
               root/'tools/build_offline_display.py', root/'tools/update_helper.cs', Path(__file__)]
    sources += [root/'kiosk/publication/authority.py', root/'kiosk/publication/page_release.py',
                root/'kiosk/publication/publisher.py', root/'kiosk/publication/publish_ui.py',
                root/'kiosk/publication/store.py', root/'kiosk/publication/exporter.py',
                root/'kiosk/publication/compatibility.py', root/'kiosk/delivery/protocol.py',
                root/'kiosk/trust/crypto.py', root/'kiosk/features/events/__init__.py',
                root/'kiosk/features/events/mapping.py', root/'kiosk/features/events/payload.py']
    sources += sorted((root/'kiosk/core').glob('update*.py'))
    sources += [root/'kiosk/display/software_update.py', root/'kiosk/display/updater.py',
                root/'kiosk/launcher/storage.py']
    assets = [root/'kiosk/static/js/page_display.js', root/'kiosk/static/css/page_display.css']
    assets += sorted(p for directory in ('kiosk/publication/renderer_assets', 'kiosk/translations')
                     for p in (root / directory).rglob('*') if p.is_file())
    assets.append(root/'kiosk/publication/renderer.py')
    if args.connect_ui:
        sources += [root/'kiosk/display/connect.py', root/'kiosk/display/connect_ui.py',
                    root/'kiosk/display/language.py',
                    root/'kiosk/display/inapp_publisher.py', root/'kiosk/display/device_access.py',
                    root/'kiosk/display/lan_maintenance.py', root/'kiosk/display/maintenance_broker.py',
                    root/'kiosk/display/windows_diagnostics.py', root/'kiosk/diagnostics.py',
                    root/'kiosk/display/onboarding.py', root/'tools/build_onboarding_peer.py',
                    root/'kiosk/display/admin.py',
                    root/'kiosk/display/qr_pairing.py',
                    root/'kiosk/display/qrcodegen.py', root/'kiosk/display/qrcodegen.LICENSE.txt']
    before = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sources + assets}
    source = output / 'client_entry.py'
    module = 'connect_ui' if args.connect_ui else 'delivery_client'
    source.write_text(f'from kiosk.display.{module} import main\nraise SystemExit(main())\n', encoding='utf-8')
    command = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--name', name,
               '--paths', str(root), '--distpath', str(output/'dist'), '--workpath', str(output/'work'),
               '--specpath', str(output)]
    if args.connect_ui:
        command.append('--windowed')
        # Pillow's Tk bridge is imported lazily in the pairing window; keep it bundled.
        command += ['--hidden-import', 'PIL.ImageTk']
    for relative in ['kiosk/publication/renderer.py', 'kiosk/publication/renderer_assets', 'kiosk/translations',
                     'kiosk/static/js/page_display.js', 'kiosk/static/css/page_display.css']:
        path = root / relative
        if not path.exists():
            raise RuntimeError('Required renderer input missing: ' + relative)
        command += ['--add-data', str(path) + ';' + (relative if path.is_dir() else str(Path(relative).parent))]
    if args.connect_ui:
        # Package the vendored MIT notice beside the QR module it covers.
        command += ['--add-data', str(root/'kiosk/display/qrcodegen.LICENSE.txt') + ';kiosk/display']
    for asset in REVIEW_RUNTIME:
        command += ['--add-data', str(review_source/asset) + ';review_ui']
    command.append(str(source))
    with (output/'build.log').open('wb') as log:
        result = subprocess.run(command, cwd=root, stdout=log, stderr=subprocess.STDOUT,
                                timeout=300, env=environment)
    result.check_returncode()
    if args.connect_ui:
        check_tk_bundle(output/'dist'/name)
    candidate = output/'shell'
    candidate.mkdir()
    for filename, payload in shell_files.items():
        (candidate/filename).write_bytes(payload)
    if onboarding:
        directory = candidate / 'onboarding'
        directory.mkdir()
        for filename, payload in onboarding.items():
            (directory / filename).write_bytes(payload)
        if read_onboarding_candidate(directory) != onboarding:
            raise RuntimeError('Copied onboarding candidate identity mismatch')
    # Compile the self-contained update helper for the client's self-update.
    subprocess.run([str(compiler), '/nologo', '/target:exe', '/platform:x64',
                    '/out:' + str(output/'KioskUpdateHelper.exe'), str(root/'tools/update_helper.cs')],
                   check=True, timeout=60, env=environment)
    after = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sources + assets}
    if after != before:
        raise RuntimeError('Source changed during build; reject mixed build evidence')
    if native_source_hashes(root) != native_before:
        raise RuntimeError('Native source changed during build; reject mixed build evidence')
    if collect_review_ui(review_source)[1] != review_before:
        raise RuntimeError('Review UI assets changed during build; reject mixed evidence')
    shutil.rmtree(build_temp, ignore_errors=True)
    version_file = output/'version.json'
    version_file.write_text(json.dumps({'schema_version': 1, 'version': VERSION}, indent=2), encoding='utf-8')
    artifacts = [p for folder in (output/'dist', candidate) for p in sorted(folder.rglob('*')) if p.is_file()]
    artifacts += [output/'KioskUpdateHelper.exe', version_file]
    files = {path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
             for path in artifacts}
    for filename, payload in shell_files.items():
        if files.get('shell/' + filename) != hashlib.sha256(payload).hexdigest():
            raise RuntimeError('Copied native shell identity mismatch: ' + filename)
    inventory = {'sources': before, 'page_renderer': pin, 'review_ui': review_identity,
                 'tk_runtime': tk_runtime, 'files': files,
                 'python': sys.version, 'version': VERSION, 'variant': name,
                 'pyinstaller': distribution_version('PyInstaller'),
                 'compiler_sha256': hashlib.sha256(compiler.read_bytes()).hexdigest(),
                 'native_build_reused': expected,
                 'onboarding': json.loads(onboarding['build.json']) if onboarding else None}
    identities = output/'identities.json'
    identities.write_text(json.dumps(inventory, indent=2), encoding='utf-8')
    print(json.dumps({'result': 'built', 'status': 'PASS', 'mode': 'build', 'variant': name,
                      'files': len(inventory['files']), 'identities': str(identities),
                      'build_log': str(output/'build.log'), 'elapsed_seconds': round(time.monotonic() - started, 3),
                      'client_sha256': inventory['files'][f'dist/{name}/{name}.exe']}))


if __name__ == '__main__':
    main()
