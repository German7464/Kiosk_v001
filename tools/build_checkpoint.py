import hashlib
import os
import re
import shutil
from uuid import uuid4

from kiosk.device_transport.identity import protect
from kiosk.updates.platform import private_directory
from kiosk.updates.storage import canonical, decode, digest, files, load, require, safe_node, write


ID = re.compile(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{8}")
PHASES = {"prepared", "inner", "ready"}
SUMS = "SHA256SUMS.txt"
REPORT = "report.json"


def regular(path):
    require(path.resolve() == path and safe_node(path).st_nlink == 1 and path.is_file(), "changed_request")
    return path


def evidence(path):
    return {"size": regular(path).stat().st_size, "sha256": digest(path)}


def inventory(directory):
    require(directory.resolve() == directory and directory.is_dir(), "changed_request")
    return {p.relative_to(directory).as_posix(): evidence(p) for p in files(directory)}


def sums(artifacts):
    return "".join(f"{artifacts[name]['sha256']}  {name}\n" for name in sorted(artifacts)).encode("ascii")


def describe(directory, report, artifacts):
    require(artifacts and not (directory / REPORT).exists() and not (directory / SUMS).exists(), "unexpected_delivery")
    report["artifacts"] = {}
    for path in artifacts:
        require(path.parent == directory and path.name not in report["artifacts"], "unexpected_delivery")
        report["artifacts"][path.name] = evidence(path)
    with (directory / SUMS).open("xb") as target:
        target.write(sums(report["artifacts"]))
    write(directory / REPORT, report)


def verify(directory, record, *, exact=False):
    require(regular(directory / REPORT).read_bytes() == canonical(record) + b"\n", "changed_request")
    require(regular(directory / SUMS).read_bytes() == sums(record["artifacts"]), "changed_request")
    for name, metadata in record["artifacts"].items():
        require((directory / name).parent == directory and evidence(directory / name) == metadata, "changed_request")
    if exact:
        require({p.name for p in directory.iterdir()} == set(record["artifacts"]) | {REPORT, SUMS}, "unexpected_delivery")


def anchor(work, phase):
    require(ID.fullmatch(work.name) and work.resolve() == work and phase in PHASES, "changed_request")
    path = work.parent.parent / "requests" / f"{work.name}.{phase}.dpapi"
    require(path.resolve() == path, "changed_request")
    return path


def purpose(work, phase):
    return f"build-request-v1/{work.name}/{phase}"


def fingerprint(folder):
    return hashlib.sha256(canonical(inventory(folder))).hexdigest()


def freeze(work, phase, stage):
    receipt = anchor(work, phase)
    if not receipt.parent.exists():
        try:
            private_directory(receipt.parent)
        except FileExistsError:
            pass
    require(not receipt.exists() and stage.parent == work, "changed_request")
    state = {"stage": stage.name, "inventory": fingerprint(stage)}
    pending = receipt.with_name(uuid4().hex)
    with pending.open("xb") as target:
        target.write(protect(canonical(state), purpose(work, phase)))
        target.flush()
        os.fsync(target.fileno())
    pending.rename(receipt)


def recall(work, phase):
    receipt = regular(anchor(work, phase))
    require(receipt.stat().st_size < 4096, "changed_request")
    state = decode(protect(receipt.read_bytes(), purpose(work, phase), unlock=True))
    stage = work / state["stage"]
    require(stage.parent == work and stage.resolve() == stage
            and fingerprint(stage) == state["inventory"], "changed_request")
    report = load(regular(stage / REPORT))
    require(report["id"] == work.name and report["phase"] == phase, "changed_request")
    verify(stage, report, exact=phase == "prepared")
    return stage, report


def fresh(work):
    stage = work / ("s" + uuid4().hex[:8])
    stage.mkdir()
    return stage


def prepare(work, report, artifacts):
    pending = fresh(work)
    detached = []
    for path in artifacts:
        require(path.parent == work, "unexpected_delivery")
        target = pending / path.name
        shutil.copyfile(regular(path), target)
        require(evidence(target) == evidence(path), "changed_request")
        detached.append(target)
    describe(pending, report, detached)
    write(work / REPORT, report)
    freeze(work, "prepared", pending)


def inputs(work):
    stage, record = recall(work, "prepared")
    for name, metadata in record["artifacts"].items():
        require(evidence(work / name) == metadata, "changed_request")
    require(evidence(work / "update-trust.json") == record["trust_file"], "changed_request")
    return stage, record


def deliver(work, stage, report, destination):
    require(destination.resolve() == destination, "unexpected_delivery")
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        pending = fresh(work)
        for name in (*report["artifacts"], REPORT, SUMS):
            shutil.copyfile(regular(stage / name), pending / name)
        verify(pending, report, exact=True)
        pending.rename(destination)
    verify(destination, report, exact=True)
    if load(regular(work / REPORT)) != report:
        write(work / REPORT, report)
    print("Результат", destination)
    for name in report["artifacts"]:
        print("  ", name)
    print("Состав и ограничения — report.json. Контрольные суммы — SHA256SUMS.txt.")
