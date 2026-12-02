"""Build isolated x64 WinForms/WebView2 candidate from an explicitly supplied SDK."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import zipfile

SDK_VERSION = '1.0.4314.35'
SDK_SHA256 = '90778deb1b77e36292828b4b5833c9255c27533f40e0ddd55891ae718944edc4'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kiosk.display import page_view
from kiosk.version import VERSION


EVENT_RENDERER_PINS = {'events.js': '@RENDERER_JS_SHA256@', 'events.css': '@RENDERER_CSS_SHA256@'}
DIAGNOSTIC_PACKAGES = {
    'serilog.2.12.0.nupkg': ('243fae77e085a0b19d6066ac4d6293c71e4f623d96e6906fda53326c12bb1d53',
                            'lib/net45/Serilog.dll'),
    'serilog.sinks.file.5.0.0.nupkg': ('18acbd87039d96ed96d11c3c2e23f2130bacfac0ed48e4e5f1ae65f6eab3f924',
                                      'lib/net45/Serilog.Sinks.File.dll'),
}
DIAGNOSTIC_LICENSES = {
    'Serilog-LICENSE.txt': '73ba74dfaa520b49a401b5d21459a8523a146f3b7518a833eea5efa85130bf68',
    'Serilog.Sinks.File-LICENSE.txt': 'b40930bbcf80744c86c46a12bc9da056641d722716c378f5659b9e555ef833e1',
}
DIAGNOSTIC_SHELL_FILES = tuple(Path(member).name for _, member in DIAGNOSTIC_PACKAGES.values()) + tuple(DIAGNOSTIC_LICENSES)
DIAGNOSTIC_PIN = {name: digest for name, (digest, _) in DIAGNOSTIC_PACKAGES.items()} | DIAGNOSTIC_LICENSES
DEFAULT_DIAGNOSTIC_DEPENDENCIES = ROOT / 'logs/diagnostics-windows/dependencies'


def native_source_hashes(root):
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((root / 'kiosk/display/windows').glob('*.cs'))}


def event_renderer_hashes(root):
    directory = root / 'kiosk/publication/renderer_assets'
    return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in EVENT_RENDERER_PINS}


def diagnostic_payloads(directory):
    directory = Path(directory)
    verified = {}
    for name, digest in DIAGNOSTIC_PIN.items():
        path = directory / name
        if not path.is_file():
            raise ValueError('Missing pinned diagnostic dependency: ' + name)
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != digest:
            raise ValueError('Diagnostic dependency checksum mismatch: ' + name)
        verified[name] = payload
    result = {name: verified[name] for name in DIAGNOSTIC_LICENSES}
    for name, (_, member) in DIAGNOSTIC_PACKAGES.items():
        with zipfile.ZipFile(io.BytesIO(verified[name])) as package:
            result[Path(member).name] = package.read(member)
    return result


def build(sdk_archive, destination, diagnostic_dependencies=DEFAULT_DIAGNOSTIC_DEPENDENCIES):
    sdk_archive, destination = Path(sdk_archive), Path(destination).absolute()
    sdk_payload = sdk_archive.read_bytes()
    if hashlib.sha256(sdk_payload).hexdigest() != SDK_SHA256:
        raise ValueError('SDK checksum mismatch')
    diagnostic_files = diagnostic_payloads(diagnostic_dependencies)
    if re.fullmatch(r'[0-9]{1,5}(?:\.[0-9]{1,5}){2,3}', VERSION) is None:
        raise ValueError('Invalid native product assembly version')
    pin = page_view.renderer_pin()
    events = event_renderer_hashes(ROOT)
    sources = native_source_hashes(ROOT)
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if not compiler.is_file():
        raise RuntimeError('Windows .NET Framework compiler required')
    destination.mkdir(parents=True, exist_ok=False)
    names = ('lib/net462/Microsoft.Web.WebView2.Core.dll',
             'lib/net462/Microsoft.Web.WebView2.WinForms.dll',
             'runtimes/win-x64/native/WebView2Loader.dll')
    with zipfile.ZipFile(io.BytesIO(sdk_payload)) as archive:
        for name in names:
            (destination / Path(name).name).write_bytes(archive.read(name))
        for name in ('LICENSE.txt', 'NOTICE.txt'):
            (destination / ('WebView2-' + name)).write_bytes(archive.read(name))
    source = (ROOT / 'kiosk/display/windows/OfflineDisplay.cs').read_text(encoding='utf-8')
    for name, placeholder in EVENT_RENDERER_PINS.items():
        source = source.replace(placeholder, events[name])
    for digest, placeholder in [(pin['js_sha256'], '@PAGE_RENDERER_JS_SHA256@'),
                                (pin['css_sha256'], '@PAGE_RENDERER_CSS_SHA256@')]:
        source = source.replace(placeholder, digest)
    temporary = destination / 'OfflineDisplay.cs'
    temporary.write_text(source, encoding='utf-8')
    version_source = destination / 'ProductVersion.cs'
    version_source.write_text('using System.Reflection;\n[assembly: AssemblyVersion("' + VERSION + '")]\n',
                              encoding='ascii')
    for name, payload in diagnostic_files.items():
        (destination / name).write_bytes(payload)
    command = [str(compiler), '/nologo', '/target:exe', '/platform:x64', '/codepage:65001',
               '/out:' + str(destination / 'KioskOfflineDisplay.exe'),
               '/r:System.Windows.Forms.dll', '/r:System.Drawing.dll', '/r:System.Web.Extensions.dll', '/r:System.Net.Http.dll',
               '/r:' + str(destination / 'Microsoft.Web.WebView2.Core.dll'),
               '/r:' + str(destination / 'Microsoft.Web.WebView2.WinForms.dll'),
               '/r:' + str(destination / 'Serilog.dll'), '/r:' + str(destination / 'Serilog.Sinks.File.dll'),
               str(temporary), str(version_source),
               str(ROOT / 'kiosk/display/windows/PreparedView.cs'),
               str(ROOT / 'kiosk/display/windows/DisplayWindow.cs'),
               str(ROOT / 'kiosk/display/windows/AdminWindow.cs'),
               str(ROOT / 'kiosk/display/windows/NativeDiagnostics.cs'),
               str(ROOT / 'kiosk/display/windows/RuntimeStorage.cs')]
    compiler_temp = tempfile.mkdtemp(prefix='.csc-', dir=destination.parent)
    try:
        environment = dict(os.environ, TEMP=compiler_temp, TMP=compiler_temp)
        subprocess.run(command, check=True, timeout=60, env=environment)
    finally:
        import shutil
        shutil.rmtree(compiler_temp, ignore_errors=True)
    temporary.unlink()
    version_source.unlink()
    if native_source_hashes(ROOT) != sources or event_renderer_hashes(ROOT) != events or page_view.renderer_pin() != pin:
        raise RuntimeError('Native build input changed; reject mixed build evidence')
    files = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in destination.iterdir() if path.is_file()}
    (destination / 'build.json').write_text(json.dumps({'sdk_version': SDK_VERSION, 'sdk_sha256': SDK_SHA256,
                                                      'diagnostics': DIAGNOSTIC_PIN, 'product_version': VERSION,
                                                      'page_renderer': pin,
                                                      'event_renderer': events, 'sources': sources,
                                                      'files': files}, indent=2), encoding='utf-8')
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-archive', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--diagnostic-dependencies', type=Path, default=DEFAULT_DIAGNOSTIC_DEPENDENCIES)
    args = parser.parse_args()
    print(build(args.sdk_archive, args.destination, args.diagnostic_dependencies))
