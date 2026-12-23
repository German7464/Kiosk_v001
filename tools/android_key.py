import argparse
import ctypes
import os
import re
import subprocess
import sys
from contextlib import contextmanager, nullcontext
from pathlib import Path
from uuid import uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from kiosk.updates.platform import private_directory
from kiosk.updates.storage import SHA, UpdateError, canonical, digest, load, require, safe_node, valid_id
from tools.build_policy import ANDROID_CERTIFICATE, ROOT, TEST_CERTIFICATES


ALIAS = "screenaxis-android-release"
STORE = "ScreenAxis-Android.p12"
CHECK = ROOT / "tools/AndroidKeyCheck.java"
PUBLIC = ROOT / "build/android-key-public"
JDK = {"keytool.exe": "039607d814daac9088a4da5ecb80fb02f5ac5ec83cb3ce5d075d1b8bb8c89360",
       "java.exe": "397eca543a6761376f2704190aa08f1fde2f784c05e1b2b2bbec64c4dbcc4f41"}


def known_folder(number):
    buf = ctypes.create_unicode_buffer(32768)
    require(ctypes.windll.shell32.SHGetFolderPathW(None, number, None, 0, buf) == 0, "folder")
    return checked(Path(buf.value))


def checked(path):
    require(path.is_absolute() and path.resolve(strict=True) == path, "path")
    for node in [*reversed(path.parents), path]:
        safe_node(node)
    if path.is_file():
        require(path.stat().st_nlink == 1, "path")
    return path


def location():
    parent = known_folder(28)
    require(ctypes.windll.kernel32.GetDriveTypeW(parent.anchor) == 3, "folder")
    for blocked in [ROOT, *[Path(value).resolve() for name, value in os.environ.items()
                           if value and (name in {"TEMP", "TMP"} or name.upper().startswith("ONEDRIVE"))]]:
        require(not parent.is_relative_to(blocked), "folder")
    return parent / "ScreenAxisSigning"


def private_acl(path):
    from kiosk.updates.platform import advapi, bind, local_free, wt

    pointer = ctypes.POINTER(wt.LPVOID)
    descriptor = wt.LPVOID()
    result = wt.LPVOID()
    read = bind(advapi, "GetNamedSecurityInfoW", wt.DWORD, wt.LPCWSTR, wt.DWORD, wt.DWORD,
                pointer, pointer, pointer, pointer, pointer)
    convert = bind(advapi, "ConvertSecurityDescriptorToStringSecurityDescriptorW", wt.BOOL,
                   wt.LPVOID, wt.DWORD, wt.DWORD, pointer, wt.LPVOID)
    try:
        acl = wt.LPVOID()
        require(read(str(checked(path)), 1, 4, None, None, ctypes.byref(acl), None, ctypes.byref(descriptor)) == 0
                and convert(descriptor, 1, 4, ctypes.byref(result), None), "acl")
        return ctypes.wstring_at(result)
    finally:
        if result:
            local_free(result)
        if descriptor:
            local_free(descriptor)


def secure(path):
    expected = "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)" if path.is_dir() else "D:(A;ID;FA;;;OW)(A;ID;FA;;;SY)"
    require(private_acl(path) == expected, "acl")
    return path


def jdk():
    folder = known_folder(38) / "Android/Android Studio/jbr/bin"
    for name, expected in JDK.items():
        require(digest(checked(folder / name)) == expected, "jdk")
    checked(CHECK)
    return folder


def save(path, data):
    with path.open("xb") as target:
        target.write(data)
        target.flush()
        os.fsync(target.fileno())


def inspect(folder, path, alias, action="verify"):
    receipt = path.parent / (uuid4().hex + ".public")
    if action == "setup":
        require(not os.path.lexists(path), "exists")
    else:
        secure(path)
    subprocess.run([folder / "java.exe", "-XX:-CreateCoredumpOnCrash", CHECK, path, alias, receipt, action],
                   cwd=folder, check=True)
    value = secure(receipt).read_text(encoding="ascii")
    receipt.unlink()
    return value


def validate(line, alias, expected):
    identity, entry, algo, size, start, end, fingerprint = line.split()
    require((identity, entry, algo) == (alias, "PrivateKeyEntry", "RSA") and int(size) >= 3072
            and valid_id(fingerprint, SHA) and fingerprint not in TEST_CERTIFICATES
            and (expected is None or fingerprint == expected), "certificate")
    return {"alias": alias, "entry": entry, "algorithm": algo, "bits": int(size), "from": start, "to": end,
            "certificate_sha256": fingerprint}


def initialize(root, folder, alias, pinned, create, *, resume=False):
    path = root / STORE
    marker = root / "created.sha256"
    ticket = root / "creation.id"
    if create:
        require(pinned is None and not os.path.lexists(root), "exists")
        private_directory(root)
        secure(root)
        save(ticket, uuid4().hex.encode("ascii"))
    secure(root)
    identifier = secure(ticket).read_text(encoding="ascii")
    require(re.fullmatch("[a-f0-9]{32}", identifier), "ticket")
    pending = root / (identifier + ".p12")
    data = None
    if create or resume:
        require(pinned is None and set(root.iterdir()) == {ticket}, "exists")
        print("Используйте поля в отдельном окне SCREEN AXIS. Ввод отображается точками.", flush=True)
        data = validate(inspect(folder, pending, alias, "setup"), alias, pinned)
    if os.path.lexists(pending):
        require(not os.path.lexists(path), "conflict")
        checksum = digest(secure(pending))
        if not os.path.lexists(marker):
            if data is None:
                result = validate(inspect(folder, pending, alias), alias, pinned)
                print("Только проверка прерванного создания. SHA-256", result["certificate_sha256"])
                require(pinned is not None, "unconfirmed")
            save(marker, checksum.encode("ascii"))
        require(secure(marker).read_text(encoding="ascii") == checksum == digest(secure(pending)), "changed")
        pending.rename(path)
    recorded = secure(marker).read_text(encoding="ascii")
    require(valid_id(recorded, SHA) and digest(secure(path)) == recorded, "changed")
    if data is None:
        data = validate(inspect(folder, path, alias), alias, pinned)
    require(digest(secure(path)) == recorded, "changed")
    return data


@contextmanager
def deny_access(path):
    from kiosk.updates.platform import close_handle, create_file

    handle = create_file(str(checked(path)), 0x80000000, 0, None, 3, 0x00200000, None)
    require(handle != ctypes.c_void_p(-1).value, "locked")
    try:
        yield
    finally:
        close_handle(handle)


def backup(original, media, *, recorded=None):
    checked(media)
    source = checked(original)
    expected = digest(source)
    require(recorded is None or expected == recorded, "changed")
    directory = media / ("SCREEN-AXIS-" + uuid4().hex[:12])
    directory.mkdir()
    target = checked(directory) / STORE
    save(target, source.read_bytes())
    require(digest(checked(target)) == expected == digest(checked(source)), "copy")
    return target, expected


def restore(parent, source, expected, folder, public):
    restored = parent / ("restore-" + uuid4().hex)
    private_directory(restored)
    identity = secure(restored).stat()
    path = restored / STORE
    created = False
    try:
        require(digest(checked(source)) == expected, "copy")
        with path.open("xb") as target:
            created = True
            target.write(source.read_bytes())
        require(digest(secure(path)) == expected, "copy")
        result = validate(inspect(folder, path, public["alias"]), public["alias"], public["certificate_sha256"])
        require(result == public and digest(checked(source)) == expected, "certificate")
    finally:
        require(os.path.samestat(identity, secure(restored).stat()), "path")
        if created:
            secure(path).unlink()
        restored.rmdir()


def select_media(letter):
    drives = [Path(f"{drive}:\\") for drive in (letter or "ABCDEFGHIJKLMNOPQRSTUVWXYZ")]
    drives = [path for path in drives if ctypes.windll.kernel32.GetDriveTypeW(str(path)) == 2 and path.is_dir()]
    require(drives, "media")
    print("Съёмные диски", " ".join(path.drive for path in drives))
    choice = letter or input("Введите букву выбранного съёмного диска или Enter для отмены — ").strip().upper()
    selected = [path for path in drives if choice == path.drive[0]]
    require(len(selected) == 1 and ctypes.windll.kernel32.GetDriveTypeW(str(selected[0])) == 2, "cancel")
    return checked(selected[0])


def public_record(public):
    PUBLIC.mkdir(parents=True, exist_ok=True)
    record = checked(PUBLIC) / "certificate.json"
    if os.path.lexists(record):
        require(load(checked(record)) == public, "certificate")
    else:
        save(record, canonical(public))
    print("Сертификат проверен.", public["entry"], public["algorithm"], public["bits"], public["to"])
    print("SHA-256", public["certificate_sha256"])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["setup", "backup", "verify"])
    parser.add_argument("--drive", choices=list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
    args = parser.parse_args()
    action = args.action
    require(os.name == "nt" and all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)), "console")
    for name in ("_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "CLASSPATH"):
        os.environ.pop(name, None)
    folder = jdk()
    root = location()
    exists = os.path.lexists(root)
    if action == "setup":
        if not exists:
            require(not os.path.lexists(PUBLIC / "certificate.json") and ANDROID_CERTIFICATE is None, "exists")
        resume = exists and set(secure(root).iterdir()) == {root / "creation.id"}
        if resume:
            require(not os.path.lexists(PUBLIC / "certificate.json") and ANDROID_CERTIFICATE is None, "exists")
            print("Продолжается незавершённый ввод. Генерация ещё не начиналась.")
        elif exists:
            print("Повторный запуск. Только проверка ранее созданного ключа.")
        public_record(initialize(root, folder, ALIAS, ANDROID_CERTIFICATE, not exists, resume=resume))
        print("Ключ сохранён. Для отдельного резерва запустите Android_Key.bat backup.")
        return
    public = load(checked(PUBLIC / "certificate.json"))
    require(public["alias"] == ALIAS and ANDROID_CERTIFICATE is not None
            and public["certificate_sha256"] == ANDROID_CERTIFICATE, "pin")
    media = select_media(args.drive)
    original = root / STORE
    if action == "backup":
        recorded = secure(secure(root) / "created.sha256").read_text(encoding="ascii")
        source, checksum = backup(secure(original), media, recorded=recorded)
        print("Сравнение SHA-256 успешно. Копия", source)
    else:
        name = input("Введите имя каталога SCREEN-AXIS-… на носителе — ").strip()
        require(re.fullmatch("SCREEN-AXIS-[a-f0-9]{12}", name), "cancel")
        source = checked(media / name / STORE)
        checksum = digest(source)
    with deny_access(original) if os.path.lexists(original) else nullcontext():
        restore(root.parent, source, checksum, folder, public)
    save(PUBLIC / (action + "-" + uuid4().hex + ".json"),
         canonical({"local_restore": True, "matched_original": action == "backup", **public}))
    print("Восстановление проверено. Временная копия удалена. Можно безопасно извлечь носитель через Windows.")


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        code = str(error) if isinstance(error, UpdateError) else type(error).__name__
        messages = {"media": "Подключите съёмный диск и повторите команду.", "cancel": "Операция отменена.",
                    "unconfirmed": "Создание прервано. Не удаляйте хранилище. Проверьте происхождение по руководству.",
                    "pin": "Сначала закрепите проверенный отпечаток в политике проекта.",
                    "jdk": "Требуется проверенный JDK. Сверьте Android Studio с инструкцией.",
                    "console": "Нужна отдельная интерактивная консоль Windows."}
        print(messages.get(code, "Не удалось завершить проверку. Сохраните имеющиеся файлы и проверьте пароль и пути."),
              f"({code})")
        sys.exit(1)
