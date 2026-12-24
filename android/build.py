import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from android import variants
from android.variants import inspect_apk, version_name
from tools.build_policy import require_trust


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
IDENTITY = ROOT / ".lab"
LAYOUTS = ("drawable/action.xml", "drawable/notification_icon.xml", "layout/display.xml", "layout/setup.xml")
VALUES = ("values/strings.xml", "values/styles.xml", "values-de/strings.xml", "values-ru/strings.xml")
ZXING = "core-3.6.0.jar"
ZXING_SHA256 = "79f35eddfe9d72b3a0c84324a712d6fd4c14263e34cff15cb2ab1f3fad6e5392"


def run(*arguments, cwd=None):
    subprocess.run([str(value) for value in arguments], check=True, timeout=120, cwd=cwd)


def test_certificate(mode, *, create):
    identity = variants.lab_identity(mode)
    if identity.resolve() != identity:
        raise ValueError("Unexpected signing directory link")
    key = identity / "debug.jks"
    password = identity / "signing.txt"
    if key.resolve() != key or password.resolve() != password or key.exists() != password.exists():
        raise RuntimeError("Restore the lab signing files as a pair before upgrading the test app.")
    if create and not key.exists():
        identity.mkdir(parents=True, exist_ok=True)
        with password.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_hex(24))
        run("keytool", "-genkeypair", "-alias", "lab", "-keystore", key, "-keyalg", "RSA", "-keysize", 3072,
            "-storepass:file", password, "-keypass:file", password, "-validity", "3650", "-dname", "CN=SCREEN AXIS Lab")
    return variants.lab_certificate(identity)


def sign(tools, unsigned, output, mode, *, expected_certificate=None):
    identity = variants.lab_identity(mode)
    badging = variants.output(tools / "aapt2.exe", "dump", "badging", unsigned.name, cwd=unsigned.parent)
    if not badging.startswith(f"package: name='{variants.PACKAGES[mode]}' "):
        raise ValueError("Only a matching test APK may use a lab signer")
    if output.resolve() != output or output.exists() or unsigned.resolve() != unsigned:
        raise ValueError("Use a fresh output file for test signing")
    fingerprint = test_certificate(mode, create=expected_certificate is None)
    if expected_certificate is not None and fingerprint != expected_certificate:
        raise ValueError("Unexpected test APK signing certificate")
    key = identity / "debug.jks"
    password = identity / "signing.txt"
    signer = tools / "lib/apksigner.jar"
    run("java", "-jar", signer, "sign", "--ks", key, "--ks-key-alias", "lab", "--ks-pass", "file:" + str(password),
        "--v4-signing-enabled", "false", "--out", output, unsigned)


def page_keys(source, mode="lab"):
    keys = require_trust(source, "lab" if mode in ("trial", "training") else mode)
    return json.dumps(keys, sort_keys=True).encode("ascii")


def qr_dependency(download):
    jar = IDENTITY / ZXING
    if not jar.exists() and download:
        import urllib.request

        with urllib.request.urlopen(f"https://repo.maven.apache.org/maven2/com/google/zxing/core/3.6.0/{ZXING}", timeout=30) as reply:
            data = reply.read(1024 * 1024)
        if hashlib.sha256(data).hexdigest() != ZXING_SHA256:
            raise ValueError("Unexpected ZXing Core checksum")
        IDENTITY.mkdir(exist_ok=True)
        with jar.open("xb") as target:
            target.write(data)
    if not jar.is_file() or hashlib.sha256(jar.read_bytes()).hexdigest() != ZXING_SHA256:
        raise RuntimeError(f"Provide verified android/.lab/{ZXING} or run once with --qr-only.")
    return jar


def preflight(sdk, mode):
    versions = variants.preflight(sdk, mode)
    versions["zxing"] = qr_dependency(False).name
    return versions


def build(sdk, trust=None, prepare_qr=False, lab_build=None, *, output_dir=None, mode="lab", version_code=None,
          prepare_only=False):
    legacy = mode == "lab" and version_code is None
    if prepare_only and legacy:
        raise ValueError("Unsigned preparation requires a versioned Android build")
    if not legacy:
        version_name(mode, version_code)
        if lab_build is not None or not trust or not output_dir or prepare_qr:
            raise ValueError("Specify separate output, versionCode and verified trust for an offline Android build")
    pages = page_keys(trust, mode) if trust else None
    variants.preflight(sdk, mode)
    qr = qr_dependency(prepare_qr)
    platform = sdk / variants.PLATFORM
    tools = sdk / variants.TOOLS
    aapt = tools / "aapt2.exe"
    directory = (output_dir or BUILD).absolute()
    target = directory / variants.OUTPUTS["release" if prepare_only else mode]
    if directory.resolve() != directory or not legacy and target.exists():
        raise ValueError("Use a fresh output directory for this Android build")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as task:
        work = Path(task)
        res = work / "res"
        for resource in (*LAYOUTS, *VALUES):
            source = ROOT / "res" / resource
            if source.resolve() != source:
                raise ValueError("Unexpected resource link")
            (res / resource).parent.mkdir(parents=True, exist_ok=True)
            if not legacy and resource.endswith("strings.xml"):
                text = source.read_text(encoding="utf-8")
                (res / resource).write_text(text.replace('name="app_name">SCREEN AXIS<',
                                                          f'name="app_name">{variants.LABELS[mode]}<'), encoding="utf-8")
            else:
                shutil.copyfile(source, res / resource)
        icon = ROOT.parent / "kiosk/static/img/screen-axis.png"
        (res / "drawable-nodpi").mkdir()
        shutil.copyfile(icon, res / "drawable-nodpi/axis.png")
        banner = res / "drawable-xhdpi/banner.png"
        banner.parent.mkdir()
        run("java", "-Djava.awt.headless=true", ROOT / "tools/TvBanner.java", icon, banner,
            "SCREEN AXIS" if legacy else variants.LABELS[mode])
        compiled = work / "compiled.zip"
        archive = work / "resources.apk"
        manifest, code, name = variants.manifest(work, mode, lab_build if legacy else version_code, legacy)
        android_jar = platform
        if not str(platform).isascii():
            android_jar = "android.jar"
            shutil.copyfile(platform, work / android_jar)
        run(aapt, "compile", "--dir", res.name, "-o", compiled.name, cwd=work)
        run(aapt, "link", "-I", android_jar, "--manifest", manifest.name,
            "-o", archive.name, "--java", "java", compiled.name, cwd=work)
        classes = work / "classes"
        sources = [*variants.sources(work, "src", mode), *sorted((work / "java").rglob("*.java"))]
        run("javac", "--release", "17", "-encoding", "UTF-8", "-classpath", os.pathsep.join(map(str, [platform, qr])), "-d", classes, *sources)
        tests = variants.sources(work, "tests", mode)
        run("javac", "--release", "17", "-encoding", "UTF-8", "-classpath", os.pathsep.join(map(str, [classes, qr])), "-d", work / "tests", *tests)
        for test in tests:
            run("java", "-classpath", os.pathsep.join(map(str, [classes, qr, work / "tests"])), variants.PACKAGES[mode] + "." + test.stem)
        run("jar", "cf", work / "classes.jar", "-C", classes, ".")
        run("java", "-classpath", tools / "lib/d8.jar", "com.android.tools.r8.D8", "--min-api", "30",
            "--lib", platform, "--output", work, work / "classes.jar", qr)
        with ZipFile(archive, "a") as apk:
            apk.write(work / "classes.dex", "classes.dex")
            apk.write(ROOT / "assets/management.js", "assets/management.js")
            apk.write(ROOT / "assets/LICENSE-ZXing.txt", "assets/LICENSE-ZXing.txt")
            if pages:
                apk.writestr("assets/pages.json", pages)
        aligned = work / "aligned.apk"
        run(tools / "zipalign.exe", "-f", "4", archive.name, aligned.name, cwd=work)
        candidate = aligned
        if mode in ("lab", "trial", "training") and not prepare_only:
            candidate = work / "signed.apk"
            sign(tools, aligned, candidate, mode)
        inspect_apk(sdk, candidate, mode, code, legacy_name=name if legacy else None, unsigned=prepare_only)
        if legacy:
            candidate.replace(target)
        else:
            candidate.rename(target)
        print(target)
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"
    parser.add_argument("--sdk", default=default, type=Path)
    parser.add_argument("--page-trust", type=Path)
    parser.add_argument("--prepare-qr", action="store_true", help="Download and verify the pinned QR library if missing.")
    parser.add_argument("--qr-only", action="store_true", help="Prepare only the verified QR library and exit.")
    parser.add_argument("--lab-build", type=int, help="Override versionCode for a signed update trial.")
    options = parser.parse_args()
    if options.qr_only:
        print(qr_dependency(True).name)
    else:
        build(options.sdk.resolve(), options.page_trust, options.prepare_qr, options.lab_build)
