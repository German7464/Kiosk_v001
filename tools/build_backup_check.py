import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import tkinter
from base64 import b64decode
from datetime import datetime, timezone
from importlib.metadata import distribution
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.updates.storage import digest, load, require
from tools import android_key, build_recovery
from tools.backup_check.local import GUIDE, HELPER, NOTICE, PROGRAM
from tools.build_policy import ANDROID_CERTIFICATE, APPROVED_KEY, ROOT

CODE = ROOT / "tools/backup_check"
ICON = ROOT / "kiosk/static/img/screen-axis.ico"
WINDOWS_CERT = "a2057efa9cc8b56b113cc8d44962921dde9ee7b83bef04bd178da01ef3ab1589"
VERSION = "1.0"
ARCHIVE = "ScreenAxis-BackupCheck.zip"
OUTPUT = ROOT / "dist/backup-check"
WORK = ROOT / "build/backup-check"
INPUTS = [CODE / name for name in ("local.py", "report.py", "wizard.py", "Reader.cs", "start.ru.txt")] + [
    Path(__file__).resolve(), ROOT / "Build_BackupCheck.bat", ICON, ROOT / "tools/build_policy.py",
    ROOT / "tools/build_recovery.py", ROOT / "tools/release-trust.json", ROOT / "tools/android_key.py",
    ROOT / "android/variants.py",
]


def sha(value):
    return hashlib.sha256(value).hexdigest()


def checksum(value):
    require(isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value), "reference")
    return value


def owner_references(android=android_key.PUBLIC, windows=ROOT / "build/windows14-custody"):
    values = build_recovery.public_identity()
    android_hash = windows_hash = None
    marker = android / "created.sha256"
    if marker.exists():
        android_hash = checksum(android_key.checked(marker).read_text(encoding="ascii"))
        receipts = [load(android_key.checked(file)) for file in android.glob("backup-*.json")]
        expected = load(android_key.checked(android / "certificate.json"))
        require({**expected, "matched_original": True, "local_restore": True} in receipts
                and expected["certificate_sha256"] == ANDROID_CERTIFICATE, "android_receipt")
    records = [windows / name for name in ("attempt.json", "written.json", "Result14.txt")]
    if any(p.exists() for p in records):
        first, written, memo = [android_key.checked(p) for p in records]
        original, saved = (json.loads(p.read_text(encoding="utf-8-sig")) for p in (first, written))
        require(original["Fingerprint"].lower() == WINDOWS_CERT and original["Until"] == "2036-12-06 10:14:57Z"
                and saved["Interrupted"] is False and 0 < saved["Bytes"] < 4194304, "windows_receipt")
        windows_hash = checksum(saved["Hash"].lower())
        require(re.findall(r"\b[a-f0-9]{64}\b", memo.read_text(encoding="utf-8-sig").lower())
                == [windows_hash, WINDOWS_CERT, APPROVED_KEY], "windows_receipt")
    return {**values, "windows_cert": WINDOWS_CERT, "android_file": android_hash, "windows_file": windows_hash}


def pins(values, lab):
    a = values["certificate_sha256"]
    w = values["windows_modulus_sha256"]
    cert = values["windows_cert"]
    for field in (a, w, cert):
        checksum(field)
    for field in ("android_file", "windows_file"):
        if values[field] is not None:
            checksum(values[field])
    modulus = b64decode(values["modulus"], validate=True)
    require(sha(modulus) == w and len(modulus) == 384 and modulus[0] >= 128 and values["exponent"] == "AQAB"
            and values["alias"] == android_key.ALIAS and values["android"] == "org.screenaxis.client", "public_rsa")
    if lab:
        require(a != ANDROID_CERTIFICATE and w != APPROVED_KEY and cert != WINDOWS_CERT, "lab")
    else:
        require((a, w, cert) == (ANDROID_CERTIFICATE, APPROVED_KEY, WINDOWS_CERT), "approved")
    def source(name):
        return "LAB" if lab else name

    def file_source(key, name):
        return source(name) if values[key] else "Эталон отсутствует"

    android = source("Публичная запись Android и политика проекта")
    return {
        "A": {"identity": a, "certificate": a, "file": values["android_file"], "project": values["android"],
              "alias": values["alias"], "from": values["from"], "to": values["to"],
              "identity_source": android, "certificate_source": android,
              "file_source": file_source("android_file", "Сумма при создании Android и запись о совпадении копии")},
        "W": {"identity": w, "certificate": cert, "file": values["windows_file"],
              "identity_source": source("SHA-256 модуля RSA, release-trust.json и APPROVED_KEY"),
              "certificate_source": source("Исходный сертификат .14 до экспорта, памятка Result14"),
              "file_source": file_source("windows_file", "Памятка Result14 и запись после экспорта")},
    }


def compile_reader(base, values, mode):
    constants = dict(Mode=mode, AndroidCert=values["certificate_sha256"], Alias=values["alias"],
                     Start=values["from"], End=values["to"], Modulus=values["modulus"], Exponent=values["exponent"],
                     KeyId=values["windows_modulus_sha256"], WindowsCert=values["windows_cert"],
                     AndroidFile=values["android_file"] or "", WindowsFile=values["windows_file"] or "")
    definitions = base / "Pins.cs"
    definitions.write_text("internal static class Pins {\n" + "".join(
        f"internal const string {key} = {json.dumps(value)};\n" for key, value in constants.items()) + "}\n",
        encoding="ascii")
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    reader = base / HELPER
    subprocess.run([compiler, "/nologo", "/codepage:65001", "/optimize+", "/platform:x64",
                    "/target:winexe", "/main:Reader", "/out:" + str(reader), CODE / "Reader.cs", definitions],
                   cwd=base, check=True, timeout=60)
    test = subprocess.run([reader], input=b"DROP A\nCANCEL\n", capture_output=True, timeout=15)
    require(test.returncode == 0 and test.stdout.splitlines()[0] == b"READY" and
            test.stdout.splitlines()[-1] == b"CANCELLED" and not test.stderr, "reader")
    return reader


def licenses():
    base = Path(sys.base_prefix)
    paths = [base / "LICENSE.txt", base / "tcl/tk8.6/license.terms"]
    package = distribution("pyinstaller")
    paths.extend(Path(package.locate_file(f)) for f in package.files if f.name == "COPYING.txt")
    require(len(paths) >= 3, "licenses")
    return "\n\n".join(f"{name}\n{p.read_text(encoding='utf-8')}" for name, p in zip(
        ("Python " + sys.version.split()[0], "Tcl/Tk", "PyInstaller " + package.version), paths))


def inspect(program, metadata):
    from PyInstaller.archive.readers import CArchiveReader
    from tools.clean_inventory import check_content, dependency

    check_content(program.read_bytes(), application=False)
    archive = CArchiveReader(str(program))
    required = {HELPER, "_tkinter.pyd", "_tcl_data/init.tcl", "_tk_data/tk.tcl"}
    modules = {"tools.backup_check.local", "tools.backup_check.report", "backup_metadata"}
    for name, entry in archive.toc.items():
        data = archive.extract(name)
        required.discard(Path(name).as_posix())
        if entry[-1] == "z":
            library = archive.open_embedded_archive(name)
            for module in library.toc:
                require(module.partition(".")[0] in sys.stdlib_module_names or module in
                        {"tools", "tools.backup_check", "tools.backup_check.local",
                         "tools.backup_check.report", "backup_metadata"}, "unexpected_module")
                modules.discard(module)
                check_content(library.extract(module, raw=True) or b"", application=False)
        elif entry[-1] in ("m", "s"):
            check_content(data, application=name == "wizard")
        elif name == HELPER:
            require(sha(data) == metadata["reader"], "reader")
            check_content(data)
        else:
            dependency(Path(name), data)
    require(not required and not modules, "missing_runtime")


def revision():
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=10).decode().strip()


def fingerprint():
    return sha("".join(digest(android_key.checked(p)) for p in INPUTS).encode())


def build(trial=None):
    lab = trial is not None
    values = trial if lab else owner_references()
    public = pins(values, lab)
    version, current = revision(), fingerprint()
    changes = subprocess.check_output(["git", "--no-optional-locks", "status", "--porcelain",
                                       "--untracked-files=all", "--", *INPUTS], cwd=ROOT, timeout=20)
    mode = "LAB" if lab else "SCREEN AXIS"
    name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
    root = WORK / "lab" if lab else OUTPUT
    for directory in (root, WORK):
        directory.mkdir(parents=True, exist_ok=True)
        android_key.checked(directory)
    target = root / name
    tkinter.Tcl().eval("info patchlevel")
    with tempfile.TemporaryDirectory(dir=WORK) as tmp:
        base = Path(tmp)
        stage = root / (".pending-" + name)
        kit = stage / "BackupCheck"
        kit.mkdir(parents=True)
        reader = compile_reader(base, values, mode)
        (kit / NOTICE).write_text(licenses(), encoding="utf-8")
        guide = (CODE / "start.ru.txt").read_text(encoding="utf-8")
        (kit / GUIDE).write_text(("LAB\n" if lab else "") + guide, encoding="utf-8-sig")
        meta = {"pins": public, "reader": digest(reader), "guide": digest(kit / GUIDE), "notice": digest(kit / NOTICE),
                "version": VERSION + (" PREVIEW" if changes else ""), "commit": version, "mode": mode}
        (base / "backup_metadata.py").write_text("BUILD = " + repr(meta), encoding="utf-8")
        print("Собираем мастер и проверяем состав…", flush=True)
        subprocess.run([sys.executable, "-E", "-s", "-B", "-m", "PyInstaller", "--log-level", "ERROR", "--onefile",
                        "--windowed", "--disable-windowed-traceback", "--noupx", "--name", Path(PROGRAM).stem,
                        "--distpath", kit, "--specpath", base, "--workpath", base / "work", "--paths", ROOT,
                        "--paths", base, "--add-data", f"{reader}:.", "--icon", ICON, CODE / "wizard.py"],
                       cwd=base, timeout=240, check=True)
        inspect(kit / PROGRAM, meta)
        files = [PROGRAM, GUIDE, NOTICE]
        (kit / "SHA256SUMS.txt").write_bytes("".join(f"{digest(kit / f)}  {f}\r\n" for f in files).encode("ascii"))
        files.append("SHA256SUMS.txt")
        require(set(p.name for p in kit.iterdir()) == set(files), "inventory")
        archive = stage / ARCHIVE
        with ZipFile(archive, "x", ZIP_DEFLATED) as package:
            for file in files:
                package.write(kit / file, "BackupCheck/" + file)
        with ZipFile(archive) as package:
            require(package.namelist() == ["BackupCheck/" + file for file in files] and all(
                package.read("BackupCheck/" + file) == (kit / file).read_bytes() for file in files), "archive")
        checksum_value = digest(archive)
        card = (f"{mode}  /  Проверка резервных копий  {meta['version']}\nРевизия  {version}\n"
                f"Состав исходников  {current}\nSHA-256  {ARCHIVE}\n{checksum_value}\n\n"
                f"В PowerShell в папке с архивом выполните до распаковки\n"
                f"(Get-FileHash .\\{ARCHIVE} -Algorithm SHA256).Hash\n\n"
                "Сравните все 64 символа без учёта регистра. При расхождении ничего не запускайте.\n"
                "Храните эту карточку отдельно от архива и резервов. Контрольная сумма не является подписью.\n"
                "Для ScreenAxis-Recovery.zip действует другая карточка.\n")
        (stage / "Owner-Card.txt").write_text(card, encoding="utf-8-sig")
        require(revision() == version and fingerprint() == current and (lab or values == owner_references()), "changed")
        stage.rename(target)
    return target / ARCHIVE, checksum_value


if __name__ == "__main__":
    try:
        result, checksum_value = build()
        print(result, "\nSHA-256", checksum_value, "\nХраните Owner-Card.txt отдельно от архива.")
    except (Exception, KeyboardInterrupt) as error:
        print("Сборка остановлена. Проверьте публичные записи, Git, Python с Tcl/Tk, PyInstaller и .NET Framework 4.8.",
              type(error).__name__, getattr(error, "code", ""))
        sys.exit(1)
