import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

from kiosk.updates.package import ensure_space
from kiosk.updates.storage import UpdateError, digest, load, require, safe_node, write
from tools.build_policy import ROOT, require_trust


WORK = ROOT / "build/runs"
DIST = ROOT / "dist"
GROUPS = {"lab": "lab", "release": "release-candidate", "update": "updates"}
MENU = ("pages", "server", "windows", "android")
ERRORS = {
    "insufficient_disk_space": "Освободите место на диске проекта и повторите сборку.",
    "wrong_release_trust": "Сверьте утверждённый открытый ключ .14 в tools/release-trust.json.",
    "release_key_in_lab": "В LAB обнаружен производственный ключ. Проверьте происхождение комплекта.",
    "invalid_bundle_parts": "Выберите один или несколько разных компонентов из списка.",
    "invalid_release_version": "Проверьте версии компонентов в tools/build_versions.py.",
    "wrong_lab_identity": "Используйте исходную учётную запись Windows и комплект Build_Lab.",
    "wrong_lab_certificate": "Сертификат APK не совпадает с исходной лабораторной установкой.",
    "missing_release_base": "Подготовьте исходный комплект через Build_Release.bat и укажите его ID через --base.",
    "incompatible_display_pages": "Страницы не подходят к исходной версии. Включите сервер в обновление.",
    "changed_base": "Состав исходной сборки изменился. Укажите проверенный комплект через --base.",
    "wrong_lab_version": "Версия исходной сборки не подходит. Проверьте раздел версий руководства.",
    "invalid_trust_store": "Проверьте размер и состав файла открытых ключей.",
    "invalid_trust_key": "Открытый ключ повреждён. Сверьте его с проверенным исходником.",
    "wrong_windows_trust": "Программа Windows содержит другой открытый ключ.",
    "wrong_android_trust": "APK содержит другой открытый ключ.",
    "missing_lab_base": "Сначала запустите Build_Lab.bat на этом компьютере или укажите его ID через --base.",
    "no_desktop": "Запустите сборку на рабочем столе Windows с установленным Tcl/Tk.",
    "source_changed": "Исходники изменились во время сборки. Запустите её снова после завершения правок.",
    "missing_git": "Установите Git for Windows и проверьте PATH.",
    "android_tools": "Проверьте JDK 17+, SDK 37.0, Build Tools 36.0.0 и библиотеку ZXing по руководству.",
    "interrupted": "Сборка остановлена. Повторный запуск создаст новый каталог.",
    "invalid_mode": "Для обновления укажите --mode lab или --mode release и --parts.",
    "PermissionError": "Нет доступа. Закройте заблокированные файлы и проверьте права на папки сборки.",
    "CalledProcessError": "Внешний инструмент остановился с ошибкой. Проверьте его сообщение выше.",
    "TimeoutExpired": "Превышено время ожидания. Проверьте доступность инструментов и нагрузку компьютера.",
    "missing_release_trust": "Отсутствует tools/release-trust.json. Сверьте исходники с утверждённым коммитом.",
}


def pinned_dependencies():
    dependencies = {}
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        require(re.fullmatch(r"[a-zA-Z0-9._+-]+==[a-zA-Z0-9._+-]+", line), "invalid_dependency_pin")
        name, expected = line.split("==")
        try:
            actual = version(name)
        except PackageNotFoundError:
            actual = None
        require(actual == expected, "dependency_" + line)
        dependencies[name] = actual
    return dependencies


def environment():
    require(sys.platform == "win32" and sys.maxsize > 2**32 and sys.prefix != sys.base_prefix
            and platform.python_version() == "3.14.5", "python_3.14.5_x64_venv")
    return {"python": platform.python_version(), "dependencies": pinned_dependencies()}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30, stderr=subprocess.PIPE)


def source():
    require(shutil.which("git"), "missing_git")
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    require(re.fullmatch("[0-9a-f]{40}", revision), "wrong_revision")
    paths = ["kiosk", "tools", "android", "screen_axis.py", "Build_*.bat", "requirements.txt", ":(exclude)*.md"]
    updates = git("status", "--porcelain", "-z", "--untracked-files=all", "--", *paths)
    fingerprint = hashlib.sha256()
    for raw in sorted(git("ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *paths).split(b"\0")):
        if raw:
            path = ROOT / raw.decode("utf-8")
            require(path.resolve() == path and path.is_file(), "invalid_source")
            fingerprint.update(raw + b"\0" + digest(path).encode("ascii"))
    return {"base": revision, "source_dirty": bool(updates), "source_sha256": fingerprint.hexdigest()}


def fresh_id():
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8]


def original(mode, identifier):
    location = DIST / GROUPS[mode]
    missing = f"missing_{mode}_base"
    if identifier is None:
        candidates = sorted(location.glob("*"), reverse=True)
        identifier = next((path.name for path in candidates if (path / "report.json").is_file()), "")
    require(re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{8}", identifier), missing)
    base = WORK / identifier
    path = location / identifier
    require(base.resolve() == base and path.resolve() == path and (path / "report.json").is_file()
            and (base / "report.json").is_file(), missing)
    record = load(path / "report.json")
    status = "lab_verified" if mode == "lab" else "unsigned_preparation_only"
    require(record == load(base / "report.json") and record["id"] == identifier and record["mode"] == mode
            and record["result"] == status and record["task"] == mode, missing)
    require(record["update_key_id"] in require_trust(base / "update-trust.json", mode), "changed_base")
    names = ("ScreenAxisSetup.exe", "ScreenAxis-lab.apk") if mode == "lab" else ("baseline.zip", "baseline.manifest.json")
    for name in names:
        require(record["artifacts"][name]["sha256"] == digest(path / name), "changed_base")
    return base, record


def publish(work, destination, report, artifacts):
    require(not destination.exists() and destination.resolve() == destination, "fresh_destination_required")
    destination.parent.mkdir(parents=True, exist_ok=True)
    pending = work / "output"
    pending.mkdir()
    checksums = []
    for path in artifacts:
        require(path.resolve() == path and path.parent == work and safe_node(path).st_nlink == 1, "unexpected_delivery")
        if report["mode"] == "release":
            require(path.name in {"ScreenAxis-unsigned.apk", "windows-inputs.zip", "baseline.zip", "baseline.manifest.json",
                                  "pages.zip", "pages.manifest.json", "update-plan.UNSIGNED.json"}, "unexpected_delivery")
        target = pending / path.name
        require(not target.exists(), "unexpected_delivery")
        sha = digest(path)
        shutil.copyfile(path, target)
        require(sha == digest(target), "delivery_changed")
        report["artifacts"][path.name] = {"size": target.stat().st_size, "sha256": sha}
        checksums.append(f"{sha}  {path.name}\n")
    require(checksums, "missing_component")
    (pending / "SHA256SUMS.txt").write_text("".join(checksums), encoding="ascii", newline="\n")
    (pending / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write(work / "report.json", report)
    pending.rename(destination)


def select(args):
    if args.task != "update":
        require(not (args.base or args.parts or args.mode), "invalid_mode")
        return args.task, None
    if not args.batch:
        if not args.mode:
            print("1. LAB с тестовой подписью\n2. RELEASE PREPARE без подписи")
            args.mode = {"1": "lab", "2": "release"}.get(input("Режим [1/2] — ").strip())
        if not args.parts:
            print("1. Web\n2. Сервер\n3. Windows\n4. Android\n5. Все\n6. Свой состав")
            choice = input("Компоненты [1–6] — ").strip()
            if choice == "6":
                choice = input("Номера через запятую, например 1,3 — ").strip()
            args.parts = choice
    require(args.mode in ("release", "lab") and args.parts, "invalid_mode")
    if args.parts in ("5", "all"):
        return args.mode, MENU
    mapping = {str(i): name for i, name in enumerate(MENU, 1)}
    mapping["web"] = "pages"
    return args.mode, [mapping.get(value.strip(), value.strip()) for value in args.parts.split(",")]


def run(work, report, args, selected):
    from android import build as android
    from kiosk.launcher.settings import available_browsers
    from tools.build_components import Components
    from tools.build_versions import START, describe, update_plan

    mode = report["mode"]
    print("Проверка инструментов, зависимостей, версий и места на диске…", flush=True)
    revision = source()
    report.update(revision)
    report["tools"] = environment()
    report["tools"]["git"] = git("--version").decode("ascii").strip()
    report["host"] = platform.platform()
    report["external"] = {"windows": "Chrome or Edge for browser roles", "found": sorted(available_browsers()),
                          "android": "Android 11+ with functioning system WebView and media codecs"}
    versions = START
    base = None
    if selected:
        versions, plan, order = update_plan(selected)
        report.update({"from": START, "parts": plan, "order": list(order)})
        check_pages = "pages" in plan and "server" not in plan
        require(not args.base or mode == "lab" or check_pages, "invalid_mode")
        if mode == "lab" or check_pages:
            previous, old = original(mode, args.base)
            require(old["versions"] == describe(mode, START), "wrong_lab_version")
            report[mode + "_base"] = previous.name
            if mode == "lab":
                base = previous
                report["base_certificate"] = old["apk"]["certificate_sha256"]
            print("Исходный комплект", mode.upper(), previous.name)
    report["versions"] = describe(mode, versions)
    if revision["source_dirty"]:
        print("Есть локальные правки исходников. Перед выпуском повторите сборку из проверенного коммита.")
    print("Версии", ", ".join(f"{key} {value}" for key, value in versions.items()), flush=True)
    windows = not selected or set(selected) & {"server", "windows"}
    ensure_space(work, (1024 if windows else 180 if "android" in selected else 48) * 1024**2)
    if windows:
        import tkinter

        try:
            tkinter.Tcl().eval("info patchlevel")
        except tkinter.TclError:
            raise UpdateError("no_desktop") from None
    sdk = None
    if not selected or "android" in selected:
        sdk = Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
                   or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk").resolve()
        try:
            report["tools"].update(android.preflight(sdk, mode))
        except (SystemExit, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
            if isinstance(error, (SystemExit, RuntimeError)):
                print(str(error))
            raise UpdateError("android_tools") from None
    write(work / "report.json", report)
    components = Components(work, sdk, report, base)
    if selected:
        if check_pages:
            from tools.build_components import original_pages

            baseline = original_pages(previous, old, mode, components.keys)
        else:
            baseline = None
        components.update(plan, baseline=baseline)
    else:
        components.application()
    require(source() == revision, "source_changed")
    report["finished"] = datetime.now(timezone.utc).isoformat()
    report["result"] = "unsigned_preparation_only" if mode == "release" else "lab_verified"
    report["verification"] = "passed"
    destination = DIST / GROUPS[args.task] / work.name
    publish(work, destination, report, components.artifacts)
    print("Проверено. Только LAB." if mode == "lab" else "Подготовлено БЕЗ ПОДПИСИ. Установка и распространение запрещены.")
    print("Результат", destination)
    for name in report["artifacts"]:
        print("  ", name)
    print("Состав и ограничения — report.json. Контрольные суммы — SHA256SUMS.txt.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Сборка SCREEN AXIS")
    parser.add_argument("task", choices=(*GROUPS, "probe"))
    parser.add_argument("--mode", choices=("lab", "release"))
    parser.add_argument("--parts")
    parser.add_argument("--base")
    parser.add_argument("--batch", action="store_true")
    args = parser.parse_args(argv)
    work = None
    report = {}
    try:
        if args.task == "probe":
            environment()
            return 0
        mode, selected = select(args)
        work = WORK / fresh_id()
        require(work.resolve() == work, "fresh_destination_required")
        work.mkdir(parents=True)
        print(f"SCREEN AXIS · {mode.upper()} · {work.name}", flush=True)
        report = {"task": args.task, "id": work.name, "mode": mode, "started": datetime.now(timezone.utc).isoformat(),
                  "result": "in_progress", "artifacts": {}, "pending": [],
                  "signing": "production signing disabled" if mode == "release" else "laboratory only",
                  "authenticode": "not applied"}
        write(work / "report.json", report)
        run(work, report, args, selected)
        return 0
    except (Exception, KeyboardInterrupt, SystemExit) as error:
        code = str(error) if isinstance(error, UpdateError) else type(error).__name__
        if isinstance(error, KeyboardInterrupt):
            code = "interrupted"
        if isinstance(error, FileNotFoundError) and Path(error.filename or "").name == "release-trust.json":
            code = "missing_release_trust"
        if args.task == "probe" and code.startswith("dependency_"):
            print("Отсутствует нужная версия", code.removeprefix("dependency_"), "— установите зависимости из requirements.txt.")
            return 10
        reason = ERRORS.get(code, "Проверьте зависимости и исходные файлы по docs/BUILD_AND_RELEASE.md.")
        print("Сборка не завершена.", reason, f"({code})", flush=True)
        if report:
            report.update(result="failed", verification="failed", error=code, finished=datetime.now(timezone.utc).isoformat())
            try:
                write(work / "report.json", report)
                print("Отчёт", work / "report.json")
            except OSError:
                print("Не удалось записать отчёт. Проверьте место и права доступа.")
        return 130 if code == "interrupted" else 1


if __name__ == "__main__":
    sys.exit(main())
