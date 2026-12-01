"""Build the narrow J-PAKE console peer from explicitly supplied, pinned BC bytes."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


VERSION = '2.6.2'
SDK_SHA256 = '623936fb1fd171579c706390390711282898cf2c759a5167852e5ab82208f8cb'
ROOT = Path(__file__).resolve().parents[1]
PEER = 'KioskOnboardingPeer.exe'
DEPENDENCY = 'BouncyCastle.Cryptography.dll'
LICENSE = 'BouncyCastle-LICENSE.md'
SOURCE = ROOT / 'kiosk/display/windows/OnboardingPeer.cs'
FIXED_FILES = {
    DEPENDENCY: 'd9a58c84baa55a12684cd2381bca03c8f2a9cbae21a6bf1e9ebd65f495629721',
    LICENSE: 'afc1653b666b64a2386b7b9b914406904f45c20b9571765d8c1121b513313179',
}


def verified_inputs(archive):
    payload = Path(archive).read_bytes()
    if hashlib.sha256(payload).hexdigest() != SDK_SHA256:
        raise ValueError('Bouncy Castle archive checksum mismatch')
    with zipfile.ZipFile(io.BytesIO(payload)) as package:
        return {DEPENDENCY: package.read('lib/net461/' + DEPENDENCY),
                LICENSE: package.read('LICENSE.md')}


def read_candidate(directory):
    directory = Path(directory)
    manifest = (directory / 'build.json').read_bytes()
    declared = json.loads(manifest)
    if (declared.get('sdk_version') != VERSION or declared.get('sdk_sha256') != SDK_SHA256
            or declared.get('source_sha256') != hashlib.sha256(SOURCE.read_bytes()).hexdigest()):
        raise RuntimeError('Onboarding candidate inputs changed')
    files = declared.get('files')
    if not isinstance(files, dict) or set(files) != {PEER, DEPENDENCY, LICENSE}:
        raise RuntimeError('Onboarding candidate inventory mismatch')
    found = {name: (directory / name).read_bytes() for name in files}
    if any(hashlib.sha256(raw).hexdigest() != files[name] for name, raw in found.items()) or any(
            files[name] != digest for name, digest in FIXED_FILES.items()):
        raise RuntimeError('Onboarding candidate file identity mismatch')
    return {'build.json': manifest, **found}


def build(sdk_archive, destination):
    destination = Path(destination).absolute()
    dependency = verified_inputs(sdk_archive)
    compiler = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if not compiler.is_file():
        raise RuntimeError('Windows .NET Framework compiler required')
    source = SOURCE.read_bytes()
    destination.mkdir(parents=True, exist_ok=False)
    for name, payload in dependency.items():
        (destination / name).write_bytes(payload)
    with tempfile.TemporaryDirectory(prefix='.onboarding-csc-', dir=destination.parent) as temp:
        environment = dict(os.environ, TEMP=temp, TMP=temp)
        subprocess.run([str(compiler), '/nologo', '/target:exe', '/platform:x64', '/codepage:65001',
                        '/optimize+', '/out:' + str(destination / PEER), '/r:' + str(destination / DEPENDENCY),
                        str(SOURCE)], env=environment, timeout=60, check=True)
    if SOURCE.read_bytes() != source or verified_inputs(sdk_archive) != dependency:
        raise RuntimeError('Onboarding inputs changed during compilation')
    files = {name: hashlib.sha256((destination / name).read_bytes()).hexdigest()
             for name in (PEER, DEPENDENCY, LICENSE)}
    (destination / 'build.json').write_text(json.dumps({
        'sdk_version': VERSION, 'sdk_sha256': SDK_SHA256,
        'source_sha256': hashlib.sha256(source).hexdigest(),
        'compiler_sha256': hashlib.sha256(compiler.read_bytes()).hexdigest(), 'files': files,
    }, indent=2) + '\n', encoding='utf-8')
    return destination


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk-archive', type=Path, required=True)
    parser.add_argument('--destination', type=Path, required=True)
    args = parser.parse_args()
    print(build(args.sdk_archive, args.destination))
