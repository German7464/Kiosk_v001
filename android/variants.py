import re
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

from tools import build_policy


ROOT = Path(__file__).resolve().parent
PLATFORM = "platforms/android-37.0/android.jar"
TOOLS = "build-tools/36.0.0"
PACKAGES = {"lab": "org.screenaxis.client.lab", "release": "org.screenaxis.client", "trial": "org.screenaxis.client.trial",
            "training": "org.screenaxis.client.training"}
LABELS = {"lab": "SCREEN AXIS LAB", "release": "SCREEN AXIS", "trial": "SCREEN AXIS TEST",
          "training": "SCREEN AXIS TRAINING"}
OUTPUTS = {"lab": "ScreenAxis-lab.apk", "release": "ScreenAxis-unsigned.apk", "trial": "ScreenAxis-trial.apk",
           "training": "ScreenAxis-training.apk"}
COMPONENTS = {"SetupActivity", "ManagementActivity", "DisplayActivity", "InstallResult", "RestartReminder"}
ANDROID = "{http://schemas.android.com/apk/res/android}"


def version_name(mode, version_code):
    if mode not in PACKAGES or type(version_code) is not int or not 1 <= version_code <= 999999:
        raise ValueError("Invalid Android mode or versionCode (1..999999)")
    suffix = "" if mode == "release" else "-" + mode
    return f"1.0.0-light.{version_code}{suffix}"


def manifest(work, mode, version_code, legacy=False):
    source = ElementTree.parse(ROOT / "AndroidManifest.xml")
    root = source.getroot()
    if root.get("package") != PACKAGES["lab"] or legacy and mode != "lab":
        raise ValueError("Unexpected Android manifest identity")
    code = int(root.attrib[ANDROID + "versionCode"]) if legacy and version_code is None else version_code
    name = version_name(mode, code)
    root.set("package", PACKAGES[mode])
    root.set(ANDROID + "versionCode", str(code))
    if not legacy:
        root.set(ANDROID + "versionName", name)
    target = work / "AndroidManifest.xml"
    ElementTree.register_namespace("android", ANDROID[1:-1])
    source.write(target, encoding="utf-8")
    return target, code, root.attrib[ANDROID + "versionName"]


def sources(work, folder, mode):
    original = "package " + PACKAGES["lab"] + ";"
    generated = work / ("generated-" + folder)
    generated.mkdir()
    paths = []
    tracked = output("git", "-C", ROOT, "ls-files", "--", folder + "/*.java").splitlines()
    for relative in tracked:
        source = ROOT / relative
        if source.resolve() != source or source.parent != ROOT / folder:
            raise ValueError("Unexpected Android source path")
        text = source.read_text(encoding="utf-8")
        if not text.startswith(original) or PACKAGES["lab"] in text[len(original):]:
            raise ValueError("Unexpected Android source namespace")
        if mode == "lab":
            paths.append(source)
        else:
            target = generated / source.name
            target.write_text("package " + PACKAGES[mode] + ";" + text[len(original):], encoding="utf-8")
            paths.append(target)
    if not paths:
        raise ValueError("Android sources missing")
    return paths


def output(*args, cwd=None):
    return subprocess.run(list(map(str, args)), capture_output=True, check=True, timeout=60,
                          encoding="utf-8", errors="replace", cwd=cwd).stdout


def preflight(sdk, mode):
    if mode not in PACKAGES:
        raise ValueError("Unknown Android mode")
    commands = ["java", "javac", "jar", "git"]
    if mode != "release":
        commands.append("keytool")
    for command in commands:
        if not shutil.which(command):
            raise RuntimeError(f"Missing {command}. Install JDK 17+ and Git and check PATH.")
    tools = sdk / TOOLS
    for path in (sdk / PLATFORM, tools / "aapt2.exe", tools / "zipalign.exe", tools / "lib/d8.jar",
                 tools / "lib/apksigner.jar"):
        if not path.is_file():
            raise RuntimeError(f"Missing {path.name}. Install Android SDK Platform 37.0 and Build Tools 36.0.0.")
    java = output("java", "--version").splitlines()[0].split()[1]
    javac = output("javac", "-version").strip().split()[1]
    if min(int(v.partition(".")[0]) for v in (java, javac)) < 17:
        raise RuntimeError("Install JDK 17+ and check PATH.")
    return {"java": java, "javac": javac, "android_sdk": "37.0", "android_build_tools": tools.name}


def lab_certificate(identity):
    key = identity / "debug.jks"
    password = identity / "signing.txt"
    if any(path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1 for path in (key, password)):
        raise ValueError("Invalid lab identity")
    description = output("keytool", "-J-Duser.language=en", "-list", "-v", "-alias", "lab", "-keystore", key,
                         "-storepass:file", password)
    fingerprint = re.search(r"SHA256: ([0-9A-F:]{95})", description)
    if not fingerprint or "Entry type: PrivateKeyEntry" not in description or "Owner: CN=SCREEN AXIS Lab\n" not in description:
        raise ValueError("Expected the SCREEN AXIS lab signing identity")
    return test_fingerprint(fingerprint[1].replace(":", "").lower())


def test_fingerprint(value):
    if not re.fullmatch(r"[a-f0-9]{64}", value) or value == build_policy.ANDROID_CERTIFICATE:
        raise ValueError("Unexpected test APK certificate")
    return value


def verify_signature(tools, apk, fingerprint):
    details = output("java", "-jar", tools / "lib/apksigner.jar", "verify", "--verbose", "--print-certs", apk)
    signers = re.findall(r"^Signer #[0-9]+ certificate SHA-256 digest: ([a-f0-9]{64})$", details, re.MULTILINE)
    if signers != [fingerprint]:
        raise ValueError("Unexpected APK signing certificate")


def check_manifest(badging, tree, dex, package, code, name, label):
    expected = [f"package: name='{package}' versionCode='{code}' versionName='{name}'",
                "minSdkVersion:'30'", "targetSdkVersion:'37'", f"application-label:'{label}'",
                f"launchable-activity: name='{package}.SetupActivity'",
                f"leanback-launchable-activity: name='{package}.SetupActivity'",
                "uses-feature-not-required: name='android.hardware.touchscreen'",
                "uses-feature-not-required: name='android.software.leanback'"]
    if not all(token in badging for token in expected):
        raise ValueError("Unexpected Android package, version, SDK or launcher")
    for component in COMPONENTS:
        descriptor = "L" + package.replace(".", "/") + "/" + component + ";"
        if f'=".{component}"' not in tree or descriptor.encode("ascii") not in dex:
            raise ValueError("Missing Android component " + component)
    for other in (PACKAGES["lab"], PACKAGES["trial"], PACKAGES["training"]):
        if other != package and other.replace(".", "/").encode("ascii") in dex:
            raise ValueError("Unexpected test namespace in DEX")


def inspect_apk(sdk, apk, mode, version_code, *, legacy_name=None, unsigned=False, expected_certificate=None):
    name = version_name(mode, version_code)
    package = PACKAGES[mode]
    label = LABELS[mode]
    if legacy_name is not None:
        if mode != "lab":
            raise ValueError("Legacy version is lab only")
        name, label = legacy_name, "SCREEN AXIS"
    tools = sdk / TOOLS
    aapt = tools / "aapt2.exe"
    output(tools / "zipalign.exe", "-c", "4", apk.name, cwd=apk.parent)
    with ZipFile(apk) as archive:
        check_manifest(output(aapt, "dump", "badging", apk.name, cwd=apk.parent),
                       output(aapt, "dump", "xmltree", apk.name, "--file", "AndroidManifest.xml", cwd=apk.parent),
                       archive.read("classes.dex"), package, version_code, name, label)
        if mode == "release" or unsigned:
            if expected_certificate is not None:
                raise ValueError("An unsigned APK cannot prove a certificate")
            if any(path.upper().startswith("META-INF/") for path in archive.namelist()) or b"APK Sig Block 42" in apk.read_bytes():
                raise ValueError("Preparation requires an unsigned APK")
            fingerprint = None
        else:
            fingerprint = expected_certificate if expected_certificate is not None else lab_certificate(lab_identity(mode))
            verify_signature(tools, apk, test_fingerprint(fingerprint))
    return {"package": package, "version_name": name, "version_code": version_code, "min_sdk": 30, "target_sdk": 37,
            "signature": "unsigned" if fingerprint is None else "verified", "certificate_sha256": fingerprint}


def lab_identity(mode):
    if mode in ("trial", "training"):
        return ROOT / "build" / ("." + mode)
    if mode != "lab":
        raise ValueError("Signing is only available to lab builds")
    return ROOT / ".lab"
