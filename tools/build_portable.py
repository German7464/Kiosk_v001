import argparse
import hashlib
import os
import shutil
import tempfile
from contextlib import suppress
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.updates.package import ensure_space
from kiosk.updates.storage import UpdateError, canonical, load, require, safe_node, valid_id
from kiosk.windows_client.installation import portable_preset
from kiosk.windows_client.labels import LANGUAGES
from kiosk.windows_client.runtime_package import RELEASE, TRUST, checked_archive, version
from tools import build_checkpoint as checkpoint
from tools import build_runner
from tools.build_policy import require_trust


ARCHIVE = "ScreenAxisPortable.zip"


def instructions(identifier):
    profile = rf"%LOCALAPPDATA%\ScreenAxis\Portable\{identifier}\ScreenAxisData"
    text = f"""SCREEN AXIS Portable · LAB

Распакуйте весь архив в отдельную папку и запустите ScreenAxis.exe.
Выберите сервер и дождитесь подтверждения администратора. Сохраните first-run.json рядом с программой.
На другом компьютере или под другой учётной записью подключите экран заново.
Копии этого архива в одной учётной записи на одном ПК используют общий профиль.
Чтобы удалить только этот профиль, сохраните нужные данные и закройте все копии программы.
Локальные настройки, подключение и кэш будут потеряны. Профиль редактора может храниться отдельно.
Удалите только папку ScreenAxisData по этому пути
{profile}

Extract the entire archive into its own folder and run ScreenAxis.exe.
Choose a server and wait for administrator approval. Keep first-run.json with the app.
Pair the display again on another PC or Windows account.
Copies of this archive share a profile under the same account on the same PC.
To remove this profile, save any data you need and close all copies of the app.
Local settings, pairing and cache will be lost. The editor profile may be stored separately.
Delete only the ScreenAxisData folder at this path
{profile}

Entpacken Sie das gesamte Archiv in einen eigenen Ordner und starten Sie ScreenAxis.exe.
Wählen Sie einen Server und warten Sie auf die Freigabe. Lassen Sie first-run.json im Programmordner.
Koppeln Sie den Bildschirm auf einem anderen PC oder unter einem anderen Windows-Konto erneut.
Kopien dieses Archivs nutzen auf demselben PC im selben Konto ein gemeinsames Profil.
Um dieses Profil zu löschen, sichern Sie Ihre Daten und schließen Sie alle Kopien der App.
Lokale Einstellungen, Kopplung und Cache gehen verloren. Das Editorprofil kann separat gespeichert sein.
Löschen Sie nur den Ordner ScreenAxisData unter diesem Pfad
{profile}
"""
    return text.replace("\n", "\r\n").encode("utf-8-sig")


def verified_lab(identifier):
    require(valid_id(identifier, checkpoint.ID), "invalid_lab_id")
    directory = build_runner.DIST / "lab" / identifier
    report = load(checkpoint.regular(directory / checkpoint.REPORT))
    require(isinstance(report, dict) and report.get("phase") == "ready" and report.get("verification") == "passed"
            and report.get("windows_setup_and_pairing") == "passed", "verified_lab_required")
    stage, record = build_runner.original("lab", identifier)
    require(report == record and "ScreenAxisSetup.exe" in record["artifacts"], "changed_base")
    return stage, record


def verify_portable(path, expected, additions):
    with ZipFile(path) as archive:
        require(sorted(archive.namelist()) == sorted([*expected, *additions]), "unexpected_delivery")
        for name, metadata in expected.items():
            require(archive.getinfo(name).file_size == metadata["size"], "changed_runtime")
            with archive.open(name) as stream:
                require(hashlib.file_digest(stream, "sha256").hexdigest() == metadata["sha256"], "changed_runtime")
        for name, data in additions.items():
            require(archive.read(name) == data, "unexpected_delivery")


def package(stage, record, directory, language):
    program = stage / "ScreenAxis"
    expected = checkpoint.inventory(program)
    require(len(expected) == record["windows_files"]
            and expected["ScreenAxis.exe"]["sha256"] == record["application"], "changed_runtime")
    keys = require_trust(program / TRUST, "lab")
    require(set(keys) == {record["update_key_id"]}, "wrong_windows_trust")
    release = load(program / RELEASE)
    versions = record["versions"]["components"]
    require(version(release) == versions["windows"] and release["version"] == versions["server"]
            and release["build"] == record["base"], "wrong_release")
    source = checkpoint.regular(stage / "setup-assets/runtime.zip")
    checksum = checkpoint.regular(source.with_suffix(".sha256")).read_text(encoding="ascii")
    part = {"size": source.stat().st_size, "sha256": checksum, "version": versions["windows"]}
    ensure_space(directory, part["size"] + 64 * 1024**2)
    target = directory / ARCHIVE
    shutil.copyfile(source, target)
    with checked_archive(target, program, part, keys) as (archive, entries, _):
        require(set(archive.namelist()) == set(expected)
                and all(item.file_size == expected[item.filename]["size"] for item in entries), "changed_runtime")
    preset = portable_preset(language)
    additions = {"first-run.json": canonical(preset) + b"\n", "START.txt": instructions(preset["portable_id"])}
    with ZipFile(target, "a", ZIP_DEFLATED) as archive:
        for name, data in additions.items():
            archive.writestr(name, data)
    verify_portable(target, expected, additions)
    report = {
        "id": record["id"], "mode": "lab", "task": "portable", "base": record["base"],
        "version": versions["windows"], "application": record["application"], "windows_files": len(expected),
        "setup_sha256": record["artifacts"]["ScreenAxisSetup.exe"]["sha256"], "runtime_sha256": checksum,
        "update_key_id": record["update_key_id"], "language": language, "portable_id": preset["portable_id"],
        "verification": "archive_contents_verified", "result": "lab_portable",
    }
    checkpoint.describe(directory, report, [target])
    checkpoint.verify(directory, report, exact=True)
    return report


def same_node(path, original):
    try:
        current = safe_node(path)
        return (os.path.samestat(original, current) and current.st_nlink == original.st_nlink
                and path.resolve() == path)
    except (OSError, UpdateError):
        return False


def publish(source, report, destination):
    parent = destination.parent
    require(parent.resolve() == parent and not os.path.lexists(destination), "fresh_destination_required")
    ensure_space(parent, report["artifacts"][ARCHIVE]["size"] + 64 * 1024**2)
    pending = checkpoint.fresh(parent)
    identity = safe_node(pending)
    created = {}
    try:
        for name in (ARCHIVE, checkpoint.SUMS, checkpoint.REPORT):
            require(same_node(pending, identity), "changed_request")
            path = pending / name
            with checkpoint.regular(source / name).open("rb") as incoming, path.open("xb") as target:
                created[path] = os.fstat(target.fileno())
                shutil.copyfileobj(incoming, target)
        require(same_node(pending, identity), "changed_request")
        checkpoint.verify(pending, report, exact=True)
        require(same_node(pending, identity) and all(same_node(path, info) for path, info in created.items()),
                "changed_request")
        require(not os.path.lexists(destination), "fresh_destination_required")
        pending.rename(destination)
    except BaseException:
        if same_node(pending, identity):
            for path, info in created.items():
                if same_node(path, info):
                    with suppress(OSError):
                        path.unlink()
            with suppress(OSError):
                pending.rmdir()
        raise


def build(identifier, language="ru"):
    require(language in LANGUAGES, "invalid_language")
    require(valid_id(identifier, checkpoint.ID), "invalid_lab_id")
    destination = build_runner.DIST / "portable" / identifier
    require(destination.parent.resolve() == destination.parent and not os.path.lexists(destination),
            "fresh_destination_required")
    stage, record = verified_lab(identifier)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        source = Path(work)
        report = package(stage, record, source, language)
        publish(source, report, destination)
    return destination / ARCHIVE


def main(argv=None):
    parser = argparse.ArgumentParser(description="Собрать SCREEN AXIS Portable из проверенной LAB-сборки.")
    parser.add_argument("identifier", metavar="LAB_ID", help="Имя папки в dist/lab на компьютере сборки")
    parser.add_argument("--language", choices=LANGUAGES, default="ru", help="Язык первого запуска (по умолчанию ru)")
    args = parser.parse_args(argv)
    try:
        print("Проверка LAB и упаковка SCREEN AXIS Portable…", flush=True)
        path = build(args.identifier, args.language)
    except (Exception, KeyboardInterrupt) as error:
        code = str(error) if isinstance(error, UpdateError) else type(error).__name__
        if code == "fresh_destination_required":
            print("Папка результата уже существует или недоступна. Используйте новую LAB-сборку.")
        else:
            print("Архив не выпущен. Проверьте комплект LAB, исходную папку build/runs и место на диске.", f"({code})")
        return 130 if isinstance(error, KeyboardInterrupt) else 1
    print("Результат", path)
    print("Состав и контрольная сумма — report.json и SHA256SUMS.txt.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
