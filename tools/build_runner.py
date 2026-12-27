import argparse
import hashlib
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
from kiosk.updates.platform import file_lock
from kiosk.updates.storage import UpdateError, canonical, digest, load, require, write
from tools import build_checkpoint as checkpoint
from tools.build_policy import ANDROID_CERTIFICATE, ROOT, require_trust


SOURCE_PATHS = ["kiosk", "tools", "android", "screen_axis.py", "Build_*.bat", "requirements.txt", ":(exclude)*.md"]
WORK = ROOT / "build/runs"
DIST = ROOT / "dist"
GROUPS = {"lab": "lab", "release": "release-candidate", "update": "updates"}
MENU = ("pages", "server", "windows", "android")
ERRORS = {
    "wrong_id": "Укажите точный ID подготовленного комплекта и для обновления — ID исходной установки.",
    "changed_request": "Материалы не совпадают с защищённой заявкой. Проверьте комплект и подготовьте новую сборку.",
    "changed_manifest": "Изменился манифест. Сверьте исходную сборку и её состав.",
    "changed_apk": "Изменился APK. Требуется новая проверка.",
    "unexpected_delivery": "В папке обнаружены посторонние файлы. Сохраните её отдельно и проверьте состав.",
    "production_signing_disabled": "Подписание RELEASE отключено. Разрешена только проверка материалов.",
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
    paths = SOURCE_PATHS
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


def newest(mode, variant):
    for path in sorted((DIST / GROUPS[mode]).glob("*"), reverse=True):
        report = path / "report.json"
        if checkpoint.ID.fullmatch(path.name) and report.is_file() and report.resolve() == report:
            record = load(checkpoint.regular(report))
            if record.get("android_variant", mode) == variant and record.get("mode") == mode:
                return path.name
    return None


def original(mode, identifier):
    location = DIST / GROUPS[mode]
    missing = f"missing_{mode}_base"
    if identifier is None:
        identifier = newest(mode, mode) or ""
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
    if "phase" in record or checkpoint.anchor(base, "prepared").exists():
        stage, prepared = checkpoint.inputs(base)
        if mode == "lab":
            stage, ready = checkpoint.recall(base, "ready")
            require(ready == record and ready["request"] == hashlib.sha256(canonical(prepared)).hexdigest(),
                    "changed_base")
        else:
            require(prepared == record, "changed_base")
        checkpoint.verify(path, record, exact=True)
        return stage, record
    names = {"ScreenAxisSetup.exe", "ScreenAxis-lab.apk"} if mode == "lab" else {
        "baseline.zip", "baseline.manifest.json", "windows-inputs.zip", "ScreenAxis-unsigned.apk"}
    require(names == set(record["artifacts"]), "changed_base")
    checksums = set()
    for name in names:
        metadata = checkpoint.evidence(path / name)
        require(record["artifacts"][name] == metadata == checkpoint.evidence(base / name), "changed_base")
        checksums.add(f"{metadata['sha256']}  {name}")
    require(set(checkpoint.regular(path / checkpoint.SUMS).read_text(encoding="ascii").splitlines()) == checksums,
            "changed_base")
    if mode == "lab":
        from tools.clean_inventory import check_windows

        check_windows(base, require_trust(base / "update-trust.json", mode), record["base"], legacy=True)
    else:
        from tools.build_steps import Steps

        Steps(base, sdk_path(), record).verify()
    return base, record


def sdk_path():
    return Path(os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
                or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk").resolve()


def finish(args):
    from tools import build_finish
    from tools.build_steps import Steps
    from tools.build_versions import START, describe

    require(not args.prepare_only and not args.parts and not args.trial, "invalid_mode")
    identifier = args.finish
    if not identifier and not args.batch:
        print("Проверить и завершить сборку")
        identifier = input("Точный ID комплекта — ").strip()
    require(identifier and checkpoint.ID.fullmatch(identifier), "wrong_id")
    work = WORK / identifier
    require(work.resolve() == work and work.is_dir(), "wrong_id")
    with file_lock(work / "completion.lock"):
        stage, record = checkpoint.inputs(work)
        mode = record["mode"]
        task = record["task"]
        require(args.task in (task, "finish") and (not args.mode or args.mode == mode), "invalid_mode")
        build_finish.validate(work, record)
        destination = DIST / GROUPS[task] / identifier
        require(record["base"] == git("rev-parse", record["base"] + "^{commit}").decode().strip(), "source_changed")
        current = source()
        require(current["source_sha256"] == record["source_sha256"]
                and current["source_dirty"] == record["source_dirty"]
                and (current["base"] == record["base"] or not record["source_dirty"]
                     and not git("diff", "--name-only", record["base"], "HEAD", "--", *SOURCE_PATHS)), "source_changed")
        for key, value in environment().items():
            require(record["tools"][key] == value, "source_changed")
        if "apk" in record:
            from android import build as android

            for key, value in android.preflight(sdk_path(), mode).items():
                require(record["tools"][key] == value, "android_tools")
        base = None
        if task == "update":
            if not args.batch and not args.base:
                args.base = input("Точный ID исходной установки — ").strip()
            require(args.base and checkpoint.ID.fullmatch(args.base), "wrong_id")
            require(record.get(mode + "_base") == args.base, "changed_base")
            base, old = original(mode, args.base)
            require(old["versions"] == describe(record.get("android_variant", mode), START)
                    and old["update_key_id"] == record["update_key_id"], "changed_base")
            require(record.get("predecessor") == request_hash(old), "changed_base")
            print("Проверена база", args.base, old["versions"]["components"])
        else:
            require(not args.base, "invalid_mode")
        index = checkpoint.regular(work / "report.json")
        if checkpoint.anchor(work, "ready").exists():
            require(mode == "lab" and load(index) in (record, checkpoint.recall(work, "ready")[1]), "changed_request")
        else:
            require(index.read_bytes() == canonical(record) + b"\n", "changed_request")
        if mode == "release":
            require(not args.until_outer, "invalid_mode")
            Steps(work, sdk_path(), record, base).verify()
            checkpoint.deliver(work, stage, record, destination)
            return build_finish.readiness(record, args.batch)
        ensure_space(work, (4096 if not record.get("parts") or {"server", "windows"} & record["parts"].keys()
                            else 512) * 1024**2)
        return build_finish.complete(work, sdk_path(), record, base, destination, until_outer=args.until_outer)


def request_hash(record):
    return hashlib.sha256(canonical(record)).hexdigest()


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
    from tools.build_components import Components
    from tools.build_versions import START, describe, update_plan

    mode = report["mode"]
    print("Проверка инструментов, зависимостей, версий и места на диске…", flush=True)
    revision = source()
    report.update(revision)
    report["tools"] = environment()
    report["tools"]["git"] = git("--version").decode("ascii").strip()
    report["host"] = platform.platform()
    report["external"] = {"windows": "Bundled Qt WebEngine, no external browser",
                          "android": "Android 11+ with functioning system WebView and media codecs"}
    versions = START
    require(not args.trial or mode == "lab", "invalid_mode")
    variant = "trial" if args.trial else mode
    report["android_variant"] = variant
    base = previous = None
    if selected:
        versions, plan, order = update_plan(selected)
        report.update({"from": START, "parts": plan, "order": list(order)})
        check_pages = "pages" in plan and "server" not in plan
        chosen = args.base if args.base is not None else newest(mode, variant)
        if mode == "lab" or check_pages or chosen:
            previous, old = original(mode, chosen if not args.trial else chosen or "")
            require(old["versions"] == describe(variant, START), "wrong_lab_version")
            identifier = old.get("id", previous.name)
            report[mode + "_base"] = identifier
            report["predecessor"] = request_hash(old)
            if mode == "lab":
                base = WORK / identifier
                report["base_certificate"] = old["apk"]["certificate_sha256"]
            print("Исходный комплект", mode.upper(), identifier)
        else:
            report["pending"].append("Prepare again with the exact source installation before readiness review.")
    report["versions"] = describe(variant, versions)
    if revision["source_dirty"]:
        print("Есть локальные правки исходников. Перед выпуском повторите сборку из проверенного коммита.")
    print("Версии", ", ".join(f"{key} {value}" for key, value in versions.items()), flush=True)
    windows = not selected or set(selected) & {"server", "windows"}
    ensure_space(work, (5120 if windows else 180 if "android" in selected else 48) * 1024**2)
    if windows:
        import tkinter
        from tools.qt_delivery import versions

        report["tools"]["engine"] = versions()

        try:
            tkinter.Tcl().eval("info patchlevel")
        except tkinter.TclError:
            raise UpdateError("no_desktop") from None
    sdk = None
    if not selected or "android" in selected:
        sdk = sdk_path()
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
    from tools import build_finish

    report.update(finished=datetime.now(timezone.utc).isoformat(), phase="prepared", verification="passed",
                  trust_file=checkpoint.evidence(work / "update-trust.json"),
                  result="unsigned_preparation_only" if mode == "release" else "lab_prepared")
    if mode == "release" and "apk" in report:
        report["expected_certificate"] = ANDROID_CERTIFICATE
    require({p.name for p in components.artifacts} == build_finish.required_inputs(report), "unexpected_delivery")
    checkpoint.prepare(work, report, components.artifacts)
    stage, prepared = checkpoint.inputs(work)
    build_finish.validate(work, prepared)
    destination = DIST / GROUPS[args.task] / work.name
    if mode == "release":
        checkpoint.deliver(work, stage, prepared, destination)
        print("Подготовлено БЕЗ ПОДПИСИ. Установка и распространение запрещены.")
        if selected and previous is None:
            print("Черновик без базы. Запустите Build_Release.bat и повторите подготовку с --base и ID установки.")
        else:
            print("Проверить и завершить сборку — Build_Finish.bat и ID", work.name)
        return 0
    if args.prepare_only:
        print("Входы LAB проверены. Для завершения — Build_Finish.bat и ID", work.name)
        return 0
    with file_lock(work / "completion.lock"):
        return build_finish.complete(work, sdk, prepared, previous, destination, until_outer=args.until_outer)


class BuildArguments(argparse.ArgumentParser):
    def error(self, message):
        self.exit(1, f"Проверьте параметры команды в docs/BUILD_AND_RELEASE.md. {message}\n")


def main(argv=None):
    parser = BuildArguments(description="Сборка SCREEN AXIS", allow_abbrev=False)
    parser.add_argument("task", choices=(*GROUPS, "probe", "finish"))
    parser.add_argument("--finish", metavar="ID")
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--until-outer", action="store_true")
    parser.add_argument("--trial", action="store_true")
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
        if args.task == "finish" or args.finish is not None:
            return finish(args)
        mode, selected = select(args)
        require(not args.until_outer or mode == "lab" and selected and not args.prepare_only, "invalid_mode")
        work = WORK / fresh_id()
        require(work.resolve() == work, "fresh_destination_required")
        work.mkdir(parents=True)
        print(f"SCREEN AXIS · {mode.upper()} · {work.name}", flush=True)
        report = {"task": args.task, "id": work.name, "mode": mode, "started": datetime.now(timezone.utc).isoformat(),
                  "result": "in_progress", "artifacts": {}, "pending": [],
                  "signing": "production signing disabled" if mode == "release" else "laboratory only",
                  "authenticode": "not applied"}
        write(work / "report.json", report)
        return run(work, report, args, selected)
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
        if report and not checkpoint.anchor(work, "prepared").exists():
            report.update(result="failed", verification="failed", error=code, finished=datetime.now(timezone.utc).isoformat())
            try:
                write(work / "report.json", report)
                print("Отчёт", work / "report.json")
            except OSError:
                print("Не удалось записать отчёт. Проверьте место и права доступа.")
        elif report:
            print("Исходный комплект сохранён. Для продолжения — Build_Finish.bat и ID", work.name)
        return 130 if code == "interrupted" else 1


if __name__ == "__main__":
    sys.exit(main())
