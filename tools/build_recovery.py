import hashlib
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from android.variants import PACKAGES
from kiosk.updates.storage import digest, load, require
from tools import android_key
from tools.build_policy import ANDROID_CERTIFICATE, APPROVED_KEY, RELEASE_TRUST, ROOT, TEST_CERTIFICATES, require_trust


CODE = ROOT / "tools/recovery"
FILES = ("ScreenAxisRecovery.exe", "Identity.txt", "START.txt", "SHA256SUMS.txt")
SOURCES = ("Kit.cs", "AndroidStore.cs", "Backup.cs", "Recovery.cs")
ARCHIVE = "ScreenAxis-Recovery.zip"
CARD = "Owner-Card.txt"
OUTPUT = ROOT / "dist/recovery-kit"
RECEIPT = android_key.PUBLIC / "certificate.json"
INPUTS = [CODE / name for name in (*SOURCES, "start.ru.txt")] + [
    Path(__file__).resolve(), ROOT / "tools/build_policy.py", RELEASE_TRUST,
    ROOT / "tools/android_key.py", ROOT / "android/variants.py", ROOT / "Build_Recovery.bat",
]


def public_identity(receipt=RECEIPT, trust=RELEASE_TRUST):
    values = load(android_key.checked(receipt))
    expected = {"alias": android_key.ALIAS, "algorithm": "RSA", "entry": "PrivateKeyEntry", "bits": 3072,
                "certificate_sha256": ANDROID_CERTIFICATE, "from": "2026-12-23T22:11:12Z", "to": "2054-05-10T22:11:12Z"}
    require(ANDROID_CERTIFICATE and ANDROID_CERTIFICATE not in TEST_CERTIFICATES and values == expected
            and PACKAGES["release"] == "org.screenaxis.client", "certificate")
    key = require_trust(trust, "release")[APPROVED_KEY]
    return {"android": PACKAGES["release"], **expected, "windows_modulus_sha256": APPROVED_KEY, **key}


def compile_exe(output, pins, extra=(), main="Recovery"):
    compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    require(compiler.is_file(), "compiler")
    kind = "winexe" if main == "Recovery" else "exe"
    result = subprocess.run([compiler, "/nologo", "/codepage:65001", "/optimize+", "/platform:x64",
                             "/target:" + kind, "/main:" + main, "/out:" + str(output), pins,
                             *(CODE / name for name in SOURCES), *extra], cwd=output.parent,
                            capture_output=True, timeout=60)
    if result.returncode:
        print(result.stdout.decode("oem", "replace")[:2000])
        raise RuntimeError("compiler")


def inventory(directory):
    require(set(p.name for p in directory.iterdir()) == set(FILES), "inventory")
    for name in FILES:
        android_key.checked(directory / name)
    subprocess.run([directory / FILES[0], "--check"], cwd=directory, check=True, timeout=15)


def card(checksum, identity, commit):
    return rf"""SCREEN AXIS  |  Карточка владельца  |  Хранить отдельно
Версия комплекта 1, исходная ревизия {commit}
Android  {identity['android']}  ·  {identity['alias']}
SHA-256 сертификата Android до {identity['to']}
{identity['certificate_sha256']}
Windows .14  ·  SHA-256 модуля RSA для обновлений
{identity['windows_modulus_sha256']}

SHA-256 файла {ARCHIVE}
{checksum}

В папке с архивом откройте PowerShell и до распаковки выполните
(Get-FileHash .\{ARCHIVE} -Algorithm SHA256).Hash

Сравните все 64 символа с этой отдельной карточкой без учёта регистра. При несовпадении ничего не запускайте. Распакуйте проверенный архив в пустую локальную папку на доверенной Windows 10/11 x64 с .NET Framework 4.8 без сети. Прочитайте START.txt и запустите ScreenAxisRecovery.exe. Сверьте эталоны до выбора копии. Опись и хеши не являются цифровой подписью.

Сохраните эту карточку заранее на бумаге или другом независимом носителе. Храните зашифрованные резервы, инструмент и доступ к паролям раздельно. Карточка не заменяет резерв.
"""


def build():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15).decode().strip()

    identity = public_identity()
    commit = git("rev-parse", "HEAD")
    paths = [p.relative_to(ROOT).as_posix() for p in INPUTS]
    modified = bool(git("status", "--porcelain", "--untracked-files=all", "--", *paths))
    fingerprint = hashlib.sha256("".join(digest(android_key.checked(p)) for p in INPUTS).encode()).hexdigest()
    version = {"mode": "SCREEN AXIS", "kit": 1, "source": commit, "modified_inputs": modified,
               "inputs_sha256": fingerprint, "system": "Windows 10/11 x64, .NET Framework 4.8", **identity}
    name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]
    OUTPUT.mkdir(exist_ok=True, parents=True)
    target = android_key.checked(OUTPUT) / name
    work = ROOT / "build/recovery-kit"
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=android_key.checked(work)) as tmp:
        base = Path(tmp)
        stage = base / "result"
        kit = stage / "Recovery"
        kit.mkdir(parents=True)
        policy = kit / FILES[1]
        policy.write_bytes("".join(f"{key}={value}\r\n" for key, value in version.items()).encode("ascii"))
        guide = kit / FILES[2]
        guide.write_text((CODE / "start.ru.txt").read_text(encoding="utf-8"), encoding="utf-8-sig", newline="\r\n")
        pins = base / "Pins.cs"
        pins.write_text('internal static class Pins { internal const string Mode = "SCREEN AXIS", '
                        f'PolicyHash = "{digest(policy)}", HelpHash = "{digest(guide)}"; }}', encoding="ascii")
        compile_exe(kit / FILES[0], pins)
        (kit / FILES[3]).write_bytes("".join(f"{digest(kit / f)}  {f}\r\n" for f in FILES[:3]).encode("ascii"))
        inventory(kit)
        archive = stage / ARCHIVE
        with ZipFile(archive, "x", ZIP_DEFLATED) as package:
            for file in FILES:
                package.write(kit / file, "Recovery/" + file)
        with ZipFile(archive) as package:
            require(package.namelist() == ["Recovery/" + f for f in FILES]
                    and all(package.read("Recovery/" + f) == (kit / f).read_bytes() for f in FILES), "archive")
        checksum = digest(archive)
        (stage / CARD).write_text(card(checksum, identity, commit), encoding="utf-8-sig", newline="\r\n")
        require(git("rev-parse", "HEAD") == commit and public_identity() == identity
                and hashlib.sha256("".join(digest(p) for p in INPUTS).encode()).hexdigest() == fingerprint, "changed")
        stage.rename(target)
    return target, checksum, modified


if __name__ == "__main__":
    try:
        folder, sha, changed = build()
        print("Проверены опись и архив.", folder, "\nSHA-256", sha)
        if changed:
            print("Входные файлы изменены относительно Git. Это предварительная сборка.")
        print("Сохраните Owner-Card.txt отдельно от архива и резервов.")
    except (Exception, KeyboardInterrupt) as error:
        print("Сборка остановлена. Сверьте публичную запись Android, доверие .14, Git и .NET Framework 4.8.",
              type(error).__name__)
        sys.exit(1)
