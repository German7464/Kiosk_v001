import argparse
import subprocess
from types import SimpleNamespace

from kiosk.updates.storage import digest, require
from tools import build_display_lab as lab
from tools import training_phone
from tools.build_policy import require_trust


def main():
    parser = argparse.ArgumentParser(description="Build a private offline Windows and Android training station")
    parser.add_argument("--pilot", action="store_true")
    options = parser.parse_args()
    base = lab.ROOT / "build/axis-training/bundle"
    assets = base / "resources"
    output = base / ("pilot-v2" if options.pilot else "station-v2")
    name = "ScreenAxisTraining"
    program = output / name
    require(not program.exists(), "preserve_existing_station")
    output.mkdir(parents=True, exist_ok=True)
    if not assets.exists():
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=lab.ROOT, text=True).strip()
        lab.prepare(base, revision)
    keys = require_trust(assets / "update-trust.json", "lab")
    if not (training_phone.MOBILE / training_phone.APK).exists():
        training_phone.build()
    apk, checksum = training_phone.checked_apk(SimpleNamespace(resources=assets, keys=keys))
    lab.build(output, assets, name, lab.ROOT / "tools/training_launcher.py", "--windowed", training_phone=apk)
    internal = program / "_internal"
    resources = set(lab.web_resources())
    require(all(any(item.name == value for item in resources) for value in
                ("driver.js", "driver.css", "driver-1.14.0.LICENSE", "training.js", "training.html", "training_settings.js",
                 "training_help.js", "training_editor.js", "training_scenarios.js", "three_notes.mp3")),
            "missing_training_resources")
    for item in resources:
        require(digest(lab.ROOT / item) == digest(internal / item), "wrong_training_resource")
    require(digest(internal / "display-lab" / apk.name) == checksum, "wrong_training_apk")
    print("Verified", len(resources), "web resources and the private training APK")


if __name__ == "__main__":
    main()
