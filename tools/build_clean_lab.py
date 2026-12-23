import argparse
import os
import platform
import shutil
import subprocess
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4

from android import build as android
from kiosk.updates.storage import digest, require, write
from tools.build_display_lab import ROOT, LabSigner, build, installer, prepare


def build_artifacts(directory, sdk, revision, issuer, lab_build):
    assets = prepare(directory, revision, issuer=issuer)
    build(directory, assets, "ScreenAxis", ROOT / "screen_axis.py", "--windowed")
    installer(directory)
    return android.build(sdk, assets / "update-trust.json", lab_build=lab_build, output_dir=directory)


def environment():
    dependencies = {}
    for requirement in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        name, expected = requirement.split("==")
        require(version(name) == expected, "wrong_dependency_" + name)
        dependencies[name] = expected
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    return {"base": revision, "python": platform.python_version(), "dependencies": dependencies}


def deliver(directory, destination, evidence, artifacts):
    require(len(artifacts) == 2 and {file.name for file in artifacts} == {"ScreenAxisSetup.exe", "ScreenAxis-lab.apk"},
            "unexpected_delivery")
    require(not destination.exists() and destination.resolve() == destination, "fresh_destination_required")
    destination.parent.mkdir(parents=True, exist_ok=True)
    evidence["artifacts"] = {file.name: digest(file) for file in artifacts}
    output = destination.with_name(".pending-" + uuid4().hex)
    output.mkdir()
    try:
        for file in artifacts:
            target = output / file.name
            shutil.copyfile(file, target)
            require(digest(target) == evidence["artifacts"][file.name], "delivery_changed")
        write(directory / "acceptance.json", evidence)
        output.rename(destination)
    except Exception:
        for file in artifacts:
            (output / file.name).unlink(missing_ok=True)
        output.rmdir()
        raise
    print("Verified laboratory packages", destination, evidence["artifacts"], flush=True)


def main():
    parser = argparse.ArgumentParser(description="Build and check fresh Windows and Android laboratory packages.")
    parser.add_argument("name")
    parser.add_argument("--sdk", type=Path, default=os.environ.get("ANDROID_HOME") or os.environ.get("ANDROID_SDK_ROOT")
                        or Path(os.environ["LOCALAPPDATA"]) / "Android/Sdk")
    parser.add_argument("--lab-build", type=int)
    options = parser.parse_args()
    if os.name != "nt" or not options.name.isalnum() or os.path.isreserved(options.name):
        parser.error("Use an unused alphanumeric lab name on Windows.")
    directory = ROOT / "build" / "axis-clean" / options.name
    destination = ROOT / "dist" / "axis-clean" / options.name
    require(not destination.exists() and directory.resolve() == directory, "fresh_destination_required")
    evidence = environment()
    print("Source base", evidence["base"], flush=True)
    directory.mkdir(parents=True)
    issuer = LabSigner()
    apk = build_artifacts(directory, options.sdk.resolve(), evidence["base"], issuer, options.lab_build)
    from tools.check_clean_lab import check_delivery

    evidence.update(check_delivery(directory, apk, issuer.keys, evidence["base"]))
    deliver(directory, destination, evidence, [directory / "ScreenAxisSetup.exe", apk])


if __name__ == "__main__":
    main()
