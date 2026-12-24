import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

YES, NO, UNKNOWN, CANCEL = "Пройдено", "Не пройдено", "Не проверено", "Отменено"
ROLES = {"A": "Android", "W": "Windows .14"}
LABELS = {
    "read": "Чтение выбранного файла в память",
    "format": "Формат PKCS#12",
    "integrity": "Проверка целостности и открытие с введёнными данными",
    "open": "Временное открытие без установки",
    "single": "Ровно один сертификат",
    "rsa": "Алгоритм RSA",
    "bits": "Размер RSA 3072 бит",
    "key": "Доступен временный закрытый ключ CNG",
    "pair": "Открытые параметры ключа и сертификата совпали",
    "identity": "Публичный идентификатор проекта",
    "cert": "SHA-256 сертификата",
    "dates": "Сертификат действует на дату проверки",
    "alias": "Имя записи Android",
    "name": "Имя и издатель CN=SCREEN AXIS",
    "algorithm": "Алгоритм сертификата SHA384withRSA",
    "period": "Даты Android по эталону и срок от 10 000 дней",
    "self": "Самоподпись Android",
    "modulus": "Модуль RSA Windows .14",
    "exponent": "Экспонента Windows .14",
    "checksum": "SHA-256 файла по ранее сохранённой сумме",
}
COMMON = "format integrity open single rsa bits key pair identity cert dates".split()
EXTRA = {"A": "alias name algorithm period self".split(), "W": ["modulus", "exponent"]}
ISSUES = {
    "OK": ("", "Ключ доступен в памяти. Все эталоны совпали."),
    "MISSING": ("", "Копия не выбрана. Укажите её отдельно."),
    "CANCELLED": ("", "Проверка отменена. Для продолжения начните новую попытку."),
    "INVALID": ("read", "Выберите локальный файл PKCS#12 размером от 1 байта до 4 МиБ, не включая 4 МиБ."),
    "FORMAT": ("format", "Проверьте формат и целостность исходного файла."),
    "PASSWORD": ("integrity", "Проверьте раскладку, ввод и целостность файла. Возможна порча копии."),
    "ENTRY": ("key", "Нужна одна запись с доступным временным ключом. Проверьте копию и поддержку Windows."),
    "FOREIGN": ("identity", "Чужая идентичность. Укажите копию для выбранной платформы."),
    "CERT": ("cert", "Ключ совпал, сертификат отличается от оригинала. Сверьте источник."),
    "ALIAS": ("alias", "Имя записи отличается. Выберите исходный файл Android."),
    "PROFILE": ("", "Параметры сертификата или ключа отличаются. Проверьте исходную копию."),
    "DATE": ("dates", "Проверьте часы компьютера и срок действия сертификата."),
    "ERROR": ("", "Проверка прервана. Сверьте архив с карточкой и повторите на поддерживаемой Windows."),
    "CHECKSUM": ("checksum", "SHA-256 файла отличается от эталона. Сохраните обе версии и проверьте происхождение."),
    "LIMITED": ("", "Сумма вычислена, сравнение не проведено. Сохраните отчёт для последующей сверки."),
}
LIMITS = ("Проверяется только открытие в памяти. Постоянное восстановление и возможность подписания "
          "не испытывались. Результат не закрывает №21 и №22. Условия проверки указаны владельцем.")
UTC = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def columns(role):
    return ["read", *COMMON, *EXTRA[role], "checksum"]


def parse(line, role, pins):
    parts = line.split()
    if len(parts) != 7 or parts[0] != role or parts[1] not in {
        "OK", "PASSWORD", "ENTRY", "FOREIGN", "CERT", "DATE", "ALIAS", "PROFILE", "FORMAT", "ERROR"
    }:
        raise ValueError
    _, code, flags, checksum, cert, start, end = parts
    passed = set() if flags == "-" else set(flags.split(","))
    allowed = set(COMMON + EXTRA[role])
    if not passed <= allowed or (code == "OK" and passed != allowed):
        raise ValueError
    if code in ("FOREIGN", "CERT") or "cert" not in passed:
        if code == "OK":
            raise ValueError
        return code, passed - {"cert"}, None
    if (cert != pins[role]["certificate"] or "identity" not in passed or
            not re.fullmatch("[0-9a-f]{64}", checksum) or
            not all(re.fullmatch(UTC, date) for date in (start, end))):
        raise ValueError
    if code == "OK" and role == "A" and (start, end) != (pins["A"]["from"], pins["A"]["to"]):
        raise ValueError
    return code, passed, (checksum, cert, start, end)


def outcome(role, pins, size=None, code="MISSING", line=None, match=None):
    ref = pins[role]
    passed, detail = set(), None
    if line is not None:
        code, passed, detail = parse(line, role, pins)
    checks = dict.fromkeys(columns(role), CANCEL if code == "CANCELLED" else UNKNOWN)
    if size is not None and 0 < size < 4194304:
        checks["read"] = YES
    elif line is not None:
        raise ValueError
    for name in passed:
        checks[name] = YES
    if code == "OK":
        if not ref["file"]:
            code = "LIMITED"
        elif detail[0] != ref["file"]:
            code = "CHECKSUM"
    if detail and ref["file"]:
        checks["checksum"] = YES if detail[0] == ref["file"] else NO
        if match and (match == "MATCH") != (checks["checksum"] == YES):
            raise ValueError
    elif match in ("MATCH", "OTHER") and ref["file"] and code != "FOREIGN":
        checks["checksum"] = YES if match == "MATCH" else NO
    failed, message = ISSUES[code]
    if code == "ENTRY":
        failed = next((name for name in ("open", "single", "key", "pair") if name not in passed), "")
    if code == "PROFILE":
        order = ["bits", *EXTRA[role]] if role == "A" else [*EXTRA[role], "bits"]
        failed = next((name for name in order if name not in passed), "")
    if failed and checks.get(failed) != YES:
        checks[failed] = NO
    result = {"OK": YES, "MISSING": UNKNOWN, "CANCELLED": CANCEL, "LIMITED": UNKNOWN}.get(code, NO)
    known = match == "MATCH" and bool(ref["file"]) and code != "FOREIGN"
    return {
        "role": ROLES[role], "result": result, "reason": code, "message": message,
        "size": size if detail or known else None, "file_sha256": detail[0] if detail else ref["file"] if known else None,
        "certificate_sha256": detail[1] if detail else None,
        "identifier": ref["identity"] if "identity" in passed and code != "FOREIGN" else None,
        "from": detail[2] if detail else None, "to": detail[3] if detail else None,
        "algorithm": "RSA" if detail and "rsa" in passed else None,
        "bits": 3072 if detail and "bits" in passed else None,
        "alias": ref.get("alias") if detail and "alias" in passed else None,
        "expected": ref, "checks": checks,
    }


def document(build, answers, independent, cancelled=False):
    versions = sys.getwindowsversion()
    results = [answers.get(role) or outcome(role, build["pins"]) for role in ROLES]
    values = {item["result"] for item in results}
    overall = CANCEL if cancelled or CANCEL in values else NO if NO in values else YES if values == {YES} else UNKNOWN
    return {
        "session": uuid4().hex, "time": timestamp(), "version": build["version"],
        "revision": build["commit"], "edition": build["mode"],
        "os": f"{versions.major}.{versions.minor}.{versions.build} x64",
        "owner_confirmed_other_physical_pc": independent, "owner_confirmed_offline": independent,
        "android": results[0], "windows": results[1],
        "overall": overall, "limits": LIMITS,
    }


def readable(data):
    confirm = "подтверждено владельцем" if data["owner_confirmed_offline"] else "не подтверждено, локальная проверка"
    rows = [f"SCREEN AXIS  /  {data['edition']}  ·  {data['version']}",
            "Ревизия  " + data["revision"], "Сеанс  " + data["session"], data["time"],
            "Windows  " + data["os"], "Другой физический ПК  ·  " + confirm, "Автономный режим  ·  " + confirm]
    for key in ("android", "windows"):
        item = data[key]
        rows.extend(["", item["role"] + "  ·  " + item["result"], item["reason"] + "  ·  " + item["message"]])
        ref = item["expected"]
        if "project" in ref:
            rows.extend(["Ожидаемое приложение (не из файла)  " + ref["project"], "Имя записи по эталону  " + ref["alias"],
                         "Ожидаемый срок  " + ref["from"] + " — " + ref["to"]])
        rows.extend(["Источник идентификатора  " + ref["identity_source"], "Ожидается  " + ref["identity"],
                     "Источник SHA-256 сертификата  " + ref["certificate_source"], "Ожидается  " + ref["certificate"],
                     "Источник SHA-256 файла  " + ref["file_source"], "Ожидается  " + (ref["file"] or "нет эталона")])
        for field, label in (("size", "Размер в байтах"), ("file_sha256", "SHA-256 файла"),
                             ("certificate_sha256", "SHA-256 сертификата"), ("identifier", "Идентификатор"),
                             ("alias", "Имя записи"), ("algorithm", "Алгоритм"), ("bits", "Бит"),
                             ("from", "Действует с"), ("to", "Действует до")):
            if item[field] is not None:
                rows.append(f"{label}  {item[field]}")
        rows.extend(f"{LABELS[name]}  ·  {value}" for name, value in item["checks"].items())
    return "\n".join(rows + ["", "Итог  ·  " + data["overall"], data["limits"], ""])


def save(directory, data):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"BackupCheck-{stamp}-{data['session'][:10]}-{uuid4().hex[:6]}"
    outputs = [directory / (base + suffix) for suffix in (".txt", ".json")]
    pending, written = [], []
    try:
        for content in (readable(data), json.dumps(data, ensure_ascii=False, separators=(",", ":"))):
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as stream:
                pending.append(Path(stream.name))
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        for temp, target in zip(pending, outputs):
            temp.rename(target)
            written.append(target)
        return outputs[0]
    except OSError:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    finally:
        for temp in pending:
            temp.unlink(missing_ok=True)
