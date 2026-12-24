import io
import json
import sqlite3
from datetime import date, datetime, timezone
from zipfile import ZIP_DEFLATED, ZipFile

from kiosk.core.branding import PRODUCT_NAME
from kiosk.core.diagnostic_reports import RELATED_LIMIT, ReportStore, report_key
from kiosk.core.diagnostic_training import RUN, training_message
from kiosk.core.diagnostics import (
    BACKUPS, BUILD_ID, BUILD_VERSION, COMPONENTS, EVENTS, IDENTIFIER, MAX_BYTES, REPORT_EVENTS, VIEW_SCREENS,
    matches, open_log, parse_timestamp, safe_record, utc_timestamp, valid_view, view_text,
)


MESSAGES = {
    "training": "Обучение",
    "launcher_started": "Лаунчер запущен",
    "worker_started": "Серверный процесс запущен",
    "server_start_requested": "Запрошен запуск сервера",
    "server_ready": "Сервер подтвердил готовность",
    "server_stop_requested": "Запрошена остановка сервера",
    "server_stopped": "Сервер остановлен",
    "server_exited": "Серверный процесс неожиданно завершился",
    "server_start_failed": "Сервер не запустился",
    "server_stop_failed": "Не удалось завершить сервер",
    "settings_read_failed": "Не удалось прочитать настройки лаунчера",
    "settings_write_failed": "Не удалось сохранить настройки лаунчера",
    "database_failed": "Ошибка работы с базой",
    "file_write_failed": "Ошибка работы с файлом",
    "browser_start_failed": "Не удалось открыть браузер киоска",
    "ui_callback_failed": "Ошибка обработчика лаунчера",
    "pipe_failed": "Ошибка закрытия служебного канала",
    "journal_unavailable": "Диагностическое хранилище недоступно",
    "request_failed": "Ошибка обработки запроса",
    "display_image_failed": "Экран не загрузил изображение",
    "display_audio_failed": "Экран не воспроизвёл аудио",
    "display_update_failed": "Экран не обновил показ при опросе",
    "display_connection_lost": "Три опроса подряд не обновили показ",
    "display_connection_restored": "Экран снова получает данные показа",
}
REASON_TEXT = {
    "port_unavailable": "Операционная система отказала в привязке порта. Порт занят или зарезервирован",
    "readiness_timeout": "Подтверждение готовности не получено вовремя",
    "update_unavailable": "Опрос данных показа не удался. Причина связи или ответа не подтверждена",
    "unexpected": "Причина завершения или исключения не подтверждена",
    "browser_unavailable": "Выбранный браузер недоступен",
    "permission": "Операционная система отказала в доступе",
    "busy": "База данных занята",
    "disk_full": "Для записи недостаточно места",
}
OPERATIONS = {
    "server_start_failed": "Запуск сервера",
    "server_stop_failed": "Остановка сервера",
    "server_exited": "Контроль серверного процесса",
    "settings_read_failed": "Чтение настроек",
    "settings_write_failed": "Запись настроек",
    "database_failed": "Доступ к SQLite",
    "file_write_failed": "Запись или удаление файла",
    "browser_start_failed": "Запуск браузера",
    "ui_callback_failed": "Выполнение действия в лаунчере",
    "pipe_failed": "Закрытие служебного канала",
    "journal_unavailable": "Запись диагностики",
    "request_failed": "Выполнение запроса",
    "display_image_failed": "Загрузка изображения",
    "display_audio_failed": "Воспроизведение аудио",
    "display_update_failed": "Опрос данных показа",
    "display_connection_lost": "Опрос данных показа",
}
FILTERS = ("query", "start", "end", "component", "device", "event", "mode", "run")
PAGE_SIZE = 60


def describe(record):
    row = dict(record)
    row["source"] = row.get("screen") or row.get("view", {}).get("screen") or row["component"]
    row["level"] = "warning" if row["event"] == "display_update_failed" else "error" if row["event"] in REPORT_EVENTS else "info"
    row["message"] = training_message(row) if row["event"] == "training" else MESSAGES[row["event"]]
    if row["event"] == "training" and row["result"] in {"failed", "unavailable", "interrupted"}:
        row["level"] = "warning"
    if row["event"] in OPERATIONS:
        row["action"] = OPERATIONS[row["event"]]
    if "reason" in row:
        row["detail"] = REASON_TEXT.get(row["reason"], row["reason"])
    if "view" in row:
        row["context"] = view_text(row["view"])
    return row


def clean_filters(values):
    filters = {name: str(values.get(name, "")).strip()[:160] for name in FILTERS}
    for key in ("start", "end"):
        try:
            filters[key] = date.fromisoformat(filters[key]).isoformat()
        except ValueError:
            filters[key] = ""
    if filters["component"] not in COMPONENTS + tuple(VIEW_SCREENS):
        filters["component"] = ""
    if not matches(IDENTIFIER, filters["device"]):
        filters["device"] = ""
    if filters["event"] not in EVENTS:
        filters["event"] = ""
    if filters["run"]:
        filters["mode"] = "training"
        if not matches(RUN, filters["run"]):
            filters["run"] = "invalid"
    if filters["mode"] not in {"", "training"}:
        filters["mode"] = "invalid"
    return filters


def matches_filter(row, filters):
    day = row["time"][:10]
    query = filters["query"].casefold()
    return (
        (not filters["start"] or day >= filters["start"])
        and (not filters["end"] or day <= filters["end"])
        and (not filters["component"] or filters["component"] in (row["component"], row["source"]))
        and (not filters["device"] or filters["device"] == row.get("device"))
        and (not filters["event"] or filters["event"] == row["event"])
        and (not filters["mode"] or filters["mode"] == row.get("mode"))
        and (not filters["run"] or filters["run"] == row.get("run"))
        and (not query or query in json.dumps(row, ensure_ascii=False).casefold())
    )


def log_signature(path):
    try:
        item = path.stat()
        return item.st_dev, item.st_ino, item.st_size
    except FileNotFoundError:
        return None


def read_logs(directory):
    paths = [directory / (f"{component}.log" + (f".{index}" if index else ""))
             for component in COMPONENTS for index in range(BACKUPS, -1, -1)]
    for _ in range(3):
        records, issues = [], []
        changed = False
        initial = {}
        for path in paths:
            try:
                initial[path] = log_signature(path)
            except OSError:
                issues.append(f"{path.name}: unavailable")
        for path in paths:
            try:
                before = initial.get(path)
                if before is None:
                    continue
                with open_log(path) as stream:
                    data = stream.read(min(before[2], MAX_BYTES))
                if before[2] > MAX_BYTES:
                    issues.append(f"{path.name}: size limit reached")
                lines = data.split(b"\n")
                if lines[-1]:
                    issues.append(f"{path.name}: incomplete last record")
                rejected = 0
                for line in lines[:-1]:
                    safe = safe_record(line)
                    if safe:
                        records.append(describe(json.loads(safe)))
                    else:
                        rejected += 1
                if rejected:
                    issues.append(f"{path.name}: records omitted ({rejected})")
            except FileNotFoundError:
                changed = True
            except OSError:
                issues.append(f"{path.name}: unavailable")
        for path, before in initial.items():
            try:
                after = log_signature(path)
                if before is None or after is None:
                    changed |= before != after
                else:
                    changed |= before[:2] != after[:2] or after[2] < before[2]
            except OSError:
                issues.append(f"{path.name}: unavailable")
        if not changed:
            return sorted(reversed(records), key=lambda row: row["time"], reverse=True), issues
    issues.append("logs: rotation overlapped all snapshot attempts")
    unique = {json.dumps(record, sort_keys=True): record for record in records}
    return sorted(unique.values(), key=lambda row: row["time"], reverse=True), issues


def date_range(rows):
    dates = [row["time"] for row in rows]
    return {"start": min(dates), "end": max(dates)} if dates else None


def read_reports(directory, now):
    issues = []
    try:
        cases, display_rows = ReportStore(directory).read(now)
    except (OSError, sqlite3.Error):
        return {}, [], ["reports and displays: unavailable"]
    groups, devices = {}, []
    for raw, related, recovered in cases:
        safe = safe_record(raw)
        if not safe:
            issues.append("reports: invalid records omitted")
            continue
        record = describe(json.loads(safe))
        if record["event"] not in REPORT_EVENTS:
            issues.append("reports: invalid records omitted")
            continue
        preceding = []
        try:
            entries = json.loads(related) if len(related) <= 8192 else []
            if isinstance(entries, list):
                for event in entries[:RELATED_LIMIT]:
                    safe_event = safe_record(json.dumps(event))
                    if safe_event and event["event"] != "training":
                        preceding.append(describe(json.loads(safe_event)))
        except (ValueError, RecursionError, TypeError):
            issues.append("reports: related records omitted")
        identifier = report_key(record)
        group = groups.setdefault(identifier, {"id": identifier, "cases": []})
        group["cases"].append({
            "record": record, "related": preceding,
            "recovered": recovered if parse_timestamp(recovered) and recovered >= record["time"] else None,
        })
    for device, screen, seen, raw_view in display_rows:
        received = parse_timestamp(seen)
        if not matches(IDENTIFIER, device) or screen not in VIEW_SCREENS or received is None:
            issues.append("displays: invalid records omitted")
            continue
        age = (now - received).total_seconds()
        display = {"device": device, "screen": screen, "seen": seen, "stale": not 0 <= age < 120}
        try:
            view = json.loads(raw_view) if raw_view and len(raw_view) <= 512 else None
            if valid_view(view) and screen == view["screen"]:
                display.update(view=view, context=view_text(view))
        except (ValueError, RecursionError, TypeError):
            issues.append("displays: invalid view omitted")
        devices.append(display)
    groups = {key: report_group(key, group["cases"]) for key, group in groups.items()}
    return groups, devices, sorted(set(issues))


def report_group(identifier, cases):
    return {
        "id": identifier, "cases": cases, "latest": cases[0]["record"], "first": cases[-1]["record"]["time"],
        "last": cases[0]["record"]["time"], "count": len(cases), "recovered": cases[0]["recovered"],
    }


def overview(directory, now=None):
    logs, log_issues = read_logs(directory)
    groups, devices, report_issues = read_reports(directory, now or datetime.now(timezone.utc))
    return {
        "logs": logs, "reports": list(groups.values()), "devices": devices,
        "log_range": date_range(logs), "issues": log_issues + report_issues,
    }


def filter_rows(data, section, filters):
    if section == "logs":
        return [row for row in data["logs"] if matches_filter(row, filters)]
    groups = []
    for report in data["reports"]:
        cases = [case for case in report["cases"] if matches_filter(case["record"], filters)]
        if cases:
            groups.append(report_group(report["id"], cases))
    return sorted(groups, key=lambda report: report["last"], reverse=True)


def event_text(row):
    text = [f'{row["time"]} · {row["source"]} · {row["level"]} · {row["message"]} [{row["event"]}]']
    keys = ("version", "build", "device", "mode", "run", "platform", "chapter", "chapter_version", "step",
            "step_version", "action", "attempt", "result", "confirmation", "operation", "operation_ref", "post",
            "publication_version", "applied", "selected", "code", "detail", "kind", "location", "context", "count")
    text.extend(f"{key}: {row[key]}" for key in keys if key in row)
    return "\n".join(text)


def report_text(report):
    lines = [
        f'Отчёт {report["id"]}',
        f'Первое срабатывание {report["first"]} · последнее {report["last"]} · случаев {report["count"]}',
        f'Последнее восстановление: {report["recovered"] or "не подтверждено"}',
    ]
    for case in report["cases"]:
        lines += ["", event_text(case["record"])]
        if case["recovered"]:
            lines.append("Восстановление: " + case["recovered"])
        if case["related"]:
            lines += ["Перед сбоем", *(event_text(event) for event in case["related"])]
    return "\n".join(lines)


def export_zip(data, selection, filters=None, report_id=None):
    sections = ("logs", "reports") if selection == "all" else ("reports",) if selection == "report" else (selection,)
    logs = filter_rows(data, "logs", filters) if filters else data["logs"]
    reports = filter_rows(data, "reports", filters) if filters else data["reports"]
    if report_id is not None:
        reports = [report for report in reports if report["id"] == report_id]
    summary = {
        "version": BUILD_VERSION, "build": BUILD_ID, "exported_at": utc_timestamp(), "selection": selection,
        "filters": {key: value for key, value in (filters or {}).items() if key != "query" and value},
        "search_applied": bool(filters and filters["query"]),
        "available_log_range": data["log_range"], "issues": data["issues"],
    }
    if "logs" in sections:
        summary["logs"] = {"count": len(logs), "range": date_range(logs), "sources": sorted({row["source"] for row in logs})}
    if "reports" in sections:
        cases = [case["record"] for report in reports for case in report["cases"]]
        summary["reports"] = {"count": len(reports), "range": date_range(cases), "sources": sorted({row["source"] for row in cases})}
    output = io.BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        def write_json(name, value):
            archive.writestr(name, json.dumps(value, ensure_ascii=False, indent=2))

        write_json("summary.json", summary)
        notes = [
            f"{PRODUCT_NAME} · {BUILD_VERSION}", f"Сборка: {BUILD_ID or 'не указана'}",
            f"Выгрузка: {summary['exported_at']} (UTC)",
        ]
        for section in sections:
            item = summary[section]
            coverage = item["range"]
            period = f"{coverage['start']} — {coverage['end']}" if coverage else "нет записей"
            notes.append(f"{section}: {item['count']} · {period} · {', '.join(item['sources'])}")
        if data["issues"]:
            notes += ["Часть данных недоступна", *data["issues"]]
        notes.append("Отчёты сгруппированы по источнику, экрану и признакам ошибки. Время на экране берётся из его часов.")
        archive.writestr("README.txt", "\n".join(notes))
        if "logs" in sections:
            with archive.open("logs.jsonl", "w") as structured:
                for row in reversed(logs):
                    structured.write((json.dumps(row, ensure_ascii=False) + "\n").encode())
            with archive.open("logs.txt", "w") as readable:
                for row in reversed(logs):
                    readable.write((event_text(row) + "\n\n").encode())
        if "reports" in sections:
            write_json("reports.json", reports)
            archive.writestr("reports.txt", "\n\n".join(map(report_text, reports)))
        if selection == "all":
            write_json("displays.json", data["devices"])
    output.seek(0)
    return output
