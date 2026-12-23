from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import secrets
import shutil
import sys

from kiosk.updates.storage import SHA, canonical, digest, require, valid_id
from tools import build_checkpoint as checkpoint
from tools.build_policy import ANDROID_CERTIFICATE, TEST_CERTIFICATES
from tools.build_steps import OUTER, Steps


WAITING = 2


def required_inputs(report):
    plan = report.get("parts", {})
    names = set()
    if not plan or {"server", "windows"} & plan.keys():
        names.update({"baseline.zip", "baseline.manifest.json", "windows-inputs.zip"})
    if not plan or "android" in plan:
        names.add("ScreenAxis-unsigned.apk")
    if "pages" in plan:
        names.update({"pages.zip", "pages.manifest.json"})
    if plan and set(plan) != {"pages"}:
        names.add("update-plan.UNSIGNED.json")
    return names


def review(record):
    print("Комплект", record["id"], "·", record["mode"].upper(), "·", record["base"])
    if record["source_dirty"]:
        print("Есть локальные правки. Для выпуска требуется чистый коммит.")
    print("Ключ обновлений", record["update_key_id"])
    if "apk" in record:
        print("APK", record["apk"]["package"], "·", record["versions"]["android_version_code"],
              "· SHA-256 сертификата", record.get("expected_certificate") or "не закреплён")
    for name, version in record["versions"]["components"].items():
        if "parts" in record:
            if name not in record["parts"]:
                continue
            print(name, record["from"][name], "→", version, "· зависимости", record["parts"][name]["requires"])
        else:
            print(name, version)
    for name, metadata in record["artifacts"].items():
        print(name, metadata["size"], "· SHA-256", metadata["sha256"])
    print("SHA-256 заявки", hashlib.sha256(canonical(record)).hexdigest())


def authorization(record, batch):
    review(record)
    if batch or not sys.stdin.isatty() or not sys.stdout.isatty():
        return False
    nonce = secrets.token_hex(4)
    print("Подтверждается только сверка состава. Подписание RELEASE отключено.")
    return input(f"Для подтверждения этой проверки введите {nonce} или Enter для пропуска — ").strip() == nonce


def readiness(record, batch):
    confirmed = authorization(record, batch)
    print("Состав сверен локально." if confirmed else "Нет локального подтверждения состава.")
    if "apk" in record and not ANDROID_CERTIFICATE:
        print("Не закреплён открытый отпечаток Android. Завершите первичную настройку отдельно.")
    if "baseline.zip" in record["artifacts"]:
        print("Windows ждёт подписи встроенного Web и проверки готового установщика или архива.")
    if "apk" in record:
        print("Нужны отдельная подпись APK и проверка его сертификата, размера и SHA-256.")
    if "parts" in record:
        if set(record["parts"]) == {"pages"}:
            print("Web ждёт отдельной подписи pages.manifest.json.")
        else:
            print("После внутренних подписей нужны пересчёт хешей и отдельное подтверждение внешнего манифеста.")
    print("Ожидание подписей. RELEASE заблокирован. Потребуется отдельное разрешение владельца.")
    return WAITING


def validate(work, prepared):
    require(set(prepared["artifacts"]) == required_inputs(prepared), "changed_request")
    require(prepared["phase"] == "prepared" and prepared["verification"] == "passed", "changed_request")
    if prepared["mode"] == "release":
        require(prepared["result"] == "unsigned_preparation_only"
                and prepared.get("expected_certificate") == (ANDROID_CERTIFICATE if "apk" in prepared else None)
                and (ANDROID_CERTIFICATE is None or valid_id(ANDROID_CERTIFICATE, SHA))
                and ANDROID_CERTIFICATE not in TEST_CERTIFICATES, "wrong_release_trust")
    else:
        require(prepared["mode"] == "lab" and prepared["result"] == "lab_prepared", "invalid_mode")
    for name, info in prepared["artifacts"].items():
        require(checkpoint.evidence(work / name) == info, "changed_request")


def approve_test_outer(steps, stage):
    steps.lab()
    _, raw = steps.reviewed(stage)
    fingerprint = hashlib.sha256(raw).hexdigest()
    require(fingerprint == steps.report["artifacts"][OUTER]["sha256"], "changed_manifest")
    print("Внешний манифест проверен. Разрешена только подпись LAB · SHA-256", fingerprint, flush=True)
    return fingerprint


def complete(work, sdk, prepared, base, destination, *, until_outer=False):
    validate(work, prepared)
    require(prepared["mode"] == "lab", "production_signing_disabled")
    ready = checkpoint.anchor(work, "ready")
    inner = checkpoint.anchor(work, "inner")
    if ready.exists():
        stage, record = checkpoint.recall(work, "ready")
        require(record["request"] == hashlib.sha256(canonical(prepared)).hexdigest(), "changed_request")
        Steps(work, sdk, deepcopy(prepared), base).verify()
        Steps(work, sdk, record, base).verify_final(stage)
    else:
        require(not destination.exists(), "unexpected_delivery")
        record = deepcopy(prepared)
        record["request"] = hashlib.sha256(canonical(prepared)).hexdigest()
        steps = Steps(work, sdk, record, base)
        if not inner.exists():
            stage = checkpoint.fresh(work)
            if steps.inner(stage):
                record.update(phase="inner", result="waiting_lab_outer")
                checkpoint.describe(stage, record, [stage / OUTER])
                checkpoint.freeze(work, "inner", stage)
        else:
            steps.verify()
        if steps.plan:
            previous, snapshot = checkpoint.recall(work, "inner")
            require(snapshot["request"] == record["request"], "changed_request")
            record = snapshot
            steps = Steps(work, sdk, record, base)
            if until_outer:
                steps.reviewed(previous)
                print("Подготовлен внешний манифест LAB", previous / OUTER)
                print("Для завершения укажите ID и исходный комплект в Build_Finish.bat.")
                return WAITING
            stage = checkpoint.fresh(work)
            for path in previous.iterdir():
                if path.name not in (checkpoint.SUMS, checkpoint.REPORT):
                    if path.is_dir():
                        shutil.copytree(path, stage / path.name)
                    else:
                        shutil.copyfile(path, stage / path.name)
            authorization_hash = approve_test_outer(steps, stage)
            require(digest(stage / OUTER) == authorization_hash, "changed_manifest")
            steps.outer(stage)
        require(checkpoint.inputs(work)[1] == prepared, "changed_request")
        record.update(phase="ready", result="lab_verified", verification="passed",
                      finished=datetime.now(timezone.utc).isoformat())
        checkpoint.describe(stage, record, steps.artifacts)
        checkpoint.freeze(work, "ready", stage)
        stage, record = checkpoint.recall(work, "ready")
    checkpoint.deliver(work, stage, record, destination)
    print("Проверено. Только LAB.")
    return 0
