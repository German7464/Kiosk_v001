import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from waitress import create_server, wasyncore

from kiosk.app import create_app
from kiosk.config import Config
from kiosk.launcher import browser
from kiosk.launcher.windows import browser_profile_pid, browser_window

from .__main__ import ROOT
from .windows import Job, listening_ports


def run_probe(directory):
    instance = directory / "instance"
    static = directory / "kiosk" / "static"
    app = create_app({
        "BASE_DIR": directory, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
        "STATIC_FOLDER": static, "PRIVATE_UPLOAD_DIR": instance / "uploads", "PUBLIC_UPLOAD_DIR": static / "uploads",
    })
    channels = {}
    server = create_server(app, map=channels, host="127.0.0.1", port=0, asyncore_loop_timeout=0.1)
    port = int(server.effective_port)
    stop = threading.Event()

    def serve():
        try:
            while not stop.is_set():
                wasyncore.loop(timeout=0.1, count=1, map=channels)
        finally:
            server.task_dispatcher.shutdown(timeout=1)
            wasyncore.close_all(channels, ignore_all=True)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    display = browser.KioskBrowser()
    url = f"http://127.0.0.1:{port}/kiosk"
    profile = instance / "browser" / f"chrome-{port}"
    calls = []

    def record_launch(executable, arguments):
        calls.append(tuple(arguments))
        return start_browser(executable, arguments)

    start_browser = browser.start_browser_process
    result = {"port": port, "profile": str(profile), "fullscreen": False, "closed": False}
    try:
        try:
            with patch.object(Config, "INSTANCE_DIR", instance), patch.object(browser, "start_browser_process", record_launch):
                display.open("chrome", url)
            actual_profile, pid = display.sessions[("chrome", url)]
            assert actual_profile == profile and profile.is_dir()
            assert calls and "--kiosk" in calls[0] and f"--user-data-dir={profile}" in calls[0]
            assert browser_window(pid)
            assert browser_profile_pid(profile) == pid
            result.update(pid=pid, fullscreen=True)
        finally:
            if browser_profile_pid(profile):
                assert browser.close_chrome_display(profile), "Kiosk window did not close normally"
                deadline = time.monotonic() + 20
                while browser_profile_pid(profile) and time.monotonic() < deadline:
                    time.sleep(0.1)
                remaining = browser_profile_pid(profile)
                result.update(closed=not remaining, remaining_pid=remaining,
                              fullscreen_window_remaining=bool(remaining and browser_window(remaining)))
    finally:
        stop.set()
        thread.join(2)
    (directory / "launcher-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result), flush=True)


def main():
    parser = argparse.ArgumentParser(description="Check the production launcher profile and fullscreen window in isolation.")
    parser.add_argument("--probe", type=Path)
    args = parser.parse_args()
    if args.probe:
        run_probe(args.probe)
        return
    directory = ROOT / "build" / "browser-checks" / f"launcher-{uuid4().hex}"
    directory.mkdir(parents=True)
    with Job() as job:
        process = job.start([sys.executable, "-m", "tools.browser_checks.launcher", "--probe", directory],
                            cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, log=directory / "launcher.log")
        deadline = time.monotonic() + 65
        while process.poll() is None and time.monotonic() < deadline:
            time.sleep(0.1)
        log = (directory / "launcher.log").read_text(encoding="utf-8", errors="replace")
        assert process.poll() == 0, log
        result = json.loads((directory / "launcher-result.json").read_text(encoding="utf-8"))
        forced = sorted(job.pids())
        if forced:
            job.terminate()
            deadline = time.monotonic() + 5
            while job.pids() and time.monotonic() < deadline:
                time.sleep(0.1)
        assert not job.pids(), f"Launcher probe did not exit: {directory}"
        assert result["port"] not in listening_ports()
        assert not browser_profile_pid(Path(result["profile"]))
        result.update(forced_probe_processes=forced, remaining_pids=[], remaining_ports=[])
        (directory / "launcher-result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(log, end="", flush=True)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
