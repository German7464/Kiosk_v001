import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parent
BUILD = ROOT / "build"
IDENTITY = ROOT / ".lab"
LAYOUTS = ("drawable/action.xml", "drawable/notification_icon.xml", "layout/display.xml", "layout/setup.xml")
VALUES = ("values/strings.xml", "values/styles.xml", "values-de/strings.xml", "values-ru/strings.xml")
ZXING = "core-3.6.0.jar"
ZXING_SHA256 = "79f35eddfe9d72b3a0c84324a712d6fd4c14263e34cff15cb2ab1f3fad6e5392"


def run(*arguments, env=None):
    subprocess.run([str(value) for value in arguments], check=True, timeout=120, env=env)


def sign(tools, unsigned, output):
    IDENTITY.mkdir(exist_ok=True)
    key = IDENTITY / "debug.jks"
    password = IDENTITY / "signing.txt"
    if key.exists() != password.exists():
        raise RuntimeError("Restore the lab signing files as a pair before upgrading the test app.")
    if not key.exists():
        with password.open("x", encoding="ascii") as stream:
            stream.write(secrets.token_hex(24))
        run("keytool", "-genkeypair", "-alias", "lab", "-keystore", key, "-keyalg", "RSA", "-keysize", 3072,
            "-storepass:file", password, "-keypass:file", password, "-validity", "3650", "-dname", "CN=SCREEN AXIS Lab")
    signer = tools / "lib/apksigner.jar"
    run("java", "-jar", signer, "sign", "--ks", key, "--ks-pass", "file:" + str(password),
        "--v4-signing-enabled", "false", "--out", output, unsigned)
    run("java", "-jar", signer, "verify", "--verbose", output)


def page_keys(source):
    keys = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(keys, dict) or not 1 <= len(keys) <= 8:
        raise ValueError("Invalid page trust store")
    for identifier, key in keys.items():
        if set(key) != {"modulus", "exponent"} or key["exponent"] != "AQAB":
            raise ValueError("Invalid page verification key")
        modulus = base64.b64decode(key["modulus"], validate=True)
        if len(modulus) not in (384, 512) or hashlib.sha256(modulus).hexdigest() != identifier:
            raise ValueError("Invalid page verification key")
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
        raise SystemExit(f"Provide verified android/.lab/{ZXING} or run once with --prepare-qr.")
    return jar


def build(sdk, trust=None, prepare_qr=False, lab_build=None, *, output_dir=None):
    qr = qr_dependency(prepare_qr)
    platform = sdk / "platforms/android-37.0/android.jar"
    tools = sdk / "build-tools/36.0.0"
    aapt = tools / "aapt2.exe"
    if not platform.is_file() or not aapt.is_file():
        raise SystemExit("Install Android SDK Platform 37.0 and Build Tools 36.0.0.")
    directory = output_dir or BUILD
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory) as task:
        work = Path(task)
        res = work / "res"
        for resource in (*LAYOUTS, *VALUES):
            source = ROOT / "res" / resource
            if source.resolve() != source:
                raise ValueError("Unexpected resource link")
            (res / resource).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, res / resource)
        icon = ROOT.parent / "kiosk/static/img/screen-axis.png"
        (res / "drawable-nodpi").mkdir()
        shutil.copyfile(icon, res / "drawable-nodpi/axis.png")
        banner = res / "drawable-xhdpi/banner.png"
        banner.parent.mkdir()
        run("java", "-Djava.awt.headless=true", ROOT / "tools/TvBanner.java", icon, banner)
        compiled = work / "compiled.zip"
        archive = work / "resources.apk"
        manifest = ROOT / "AndroidManifest.xml"
        if lab_build is not None:
            if not 1 <= lab_build <= 999999:
                raise ValueError("Invalid Android build number")
            source = manifest.read_text(encoding="utf-8")
            manifest = work / "AndroidManifest.xml"
            source, count = re.subn(r'android:versionCode="[0-9]+"', f'android:versionCode="{lab_build}"', source)
            if count != 1:
                raise ValueError("Missing or duplicate version code")
            manifest.write_text(source, encoding="utf-8")
        run(aapt, "compile", "--dir", res, "-o", compiled)
        run(aapt, "link", "-I", platform, "--manifest", manifest,
            "-o", archive, "--java", work / "java", compiled)
        classes = work / "classes"
        sources = [*sorted((ROOT / "src").glob("*.java")), *sorted((work / "java").rglob("*.java"))]
        run("javac", "--release", "17", "-encoding", "UTF-8", "-classpath", os.pathsep.join(map(str, [platform, qr])), "-d", classes, *sources)
        tests = sorted((ROOT / "tests").glob("*Test.java"))
        run("javac", "--release", "17", "-encoding", "UTF-8", "-classpath", os.pathsep.join(map(str, [classes, qr])), "-d", work / "tests", *tests)
        for test in tests:
            run("java", "-classpath", os.pathsep.join(map(str, [classes, qr, work / "tests"])), "org.screenaxis.client.lab." + test.stem)
        run("jar", "cf", work / "classes.jar", "-C", classes, ".")
        run("java", "-classpath", tools / "lib/d8.jar", "com.android.tools.r8.D8", "--min-api", "30",
            "--lib", platform, "--output", work, work / "classes.jar", qr)
        with ZipFile(archive, "a") as apk:
            apk.write(work / "classes.dex", "classes.dex")
            apk.write(ROOT / "assets/management.js", "assets/management.js")
            apk.write(ROOT / "assets/LICENSE-ZXing.txt", "assets/LICENSE-ZXing.txt")
            if trust:
                apk.writestr("assets/pages.json", page_keys(trust))
        aligned = work / "aligned.apk"
        run(tools / "zipalign.exe", "-f", "4", archive, aligned)
        signed = work / "signed.apk"
        sign(tools, aligned, signed)
        run(tools / "zipalign.exe", "-c", "4", signed)
        target = directory / "ScreenAxis-lab.apk"
        signed.replace(target)
        print(target)
        return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default = os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT") or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk"
    parser.add_argument("--sdk", default=default, type=Path)
    parser.add_argument("--page-trust", type=Path)
    parser.add_argument("--prepare-qr", action="store_true", help="Download and verify the pinned QR library if missing.")
    parser.add_argument("--lab-build", type=int, help="Override versionCode for a signed update trial.")
    options = parser.parse_args()
    build(options.sdk.resolve(), options.page_trust, options.prepare_qr, options.lab_build)
