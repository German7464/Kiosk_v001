import argparse
import json
import math
import os
import re
import secrets
import shutil
import signal
import sys
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
CASES = Path(__file__).resolve().parent
SCENARIOS = {"smoke": "smoke", "story": "demo", "photo": "demo", "tv": "demo",
             "playback": "playback", "tv-cycles": "tv-cycles", "appearance": "appearance", "admin": "admin",
             "feed-repeat": "feed-repeat", "offline": "offline", "public-access": "public-access",
             "recipients": "recipients", "management": "management", "delivery": "delivery"}
LOCAL_OPENER = build_opener(ProxyHandler({}))


def local_json(port, path, timeout=1):
    with LOCAL_OPENER.open(f"http://127.0.0.1:{port}{path}", timeout=timeout) as response:
        return json.load(response)


def chrome_path():
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        directory = os.environ.get(key)
        if directory:
            path = Path(directory) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.is_file():
                return path
    raise FileNotFoundError("Chrome was not found. Use --chrome with its installed path.")


def executable(value):
    resolved = shutil.which(str(value))
    if not resolved:
        raise FileNotFoundError(str(value))
    return Path(resolved).resolve()


def interrupt(*_):
    raise KeyboardInterrupt


class Run:
    def __init__(self, args, job, listening_ports):
        self.args = args
        self.job = job
        self.listening_ports = listening_ports
        self.chrome = executable(args.chrome or chrome_path())
        self.node = executable(args.node)
        self.directory = args.runs_dir.resolve() / f"{args.scenario}-{uuid4().hex}"
        self.directory.mkdir()
        self.profile = self.directory / "chrome"
        self.profile.mkdir()
        self.run_id = self.directory.name
        self.env = {
            **os.environ,
            "KIOSK_BROWSER_RUN_DIR": str(self.directory),
            "KIOSK_BROWSER_RUN_ID": self.run_id,
            "KIOSK_BROWSER_FIXTURE": SCENARIOS[args.scenario],
            "KIOSK_BROWSER_PLAYBACK": next(iter(args.case_arg), "repeat"),
            "KIOSK_EDITOR_TEST_PASSWORD": secrets.token_urlsafe(24),
        }
        self.browser_port = self.server_port = self.server_owner = self.endpoint = None
        self.chromium = self.server = None
        self.browser_ports = set()
        self.server_pids = set()
        self.report = {"run_id": self.run_id, "runner_pid": os.getpid(), "profile": str(self.profile)}
        self.record("starting")

    def record(self, phase, **fields):
        self.report.update(phase=phase, **fields)
        temp = self.directory / "run.tmp"
        temp.write_text(json.dumps(self.report, indent=2), encoding="utf-8")
        temp.replace(self.directory / "run.json")

    def launch(self, name, args, visible=False):
        return self.job.start(args, cwd=ROOT, env=self.env, log=self.directory / f"{name}.log", visible=visible)

    def verify_owner(self, port, process_ids):
        owners = self.listening_ports().get(port, set())
        if not owners:
            return False
        if not owners <= process_ids:
            raise RuntimeError(f"Port {port} is owned by a different process: {sorted(owners)}.")
        return True

    def wait(self, name, condition, timeout):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if (self.directory / "cancel").exists():
                raise KeyboardInterrupt
            result = condition()
            if result is not None:
                return result
            time.sleep(0.08)
        raise TimeoutError(f"{name} timed out after {timeout:g}s.")

    def server_ready(self):
        marker = self.directory / "server.json"
        if not marker.exists():
            if self.server.poll() is not None:
                raise RuntimeError("The test server exited before readiness. See server.log.")
            return None
        data = json.loads(marker.read_text(encoding="utf-8"))
        port = data["port"]
        owner = data["pid"]
        if data["run_id"] != self.run_id or owner not in self.job.pids():
            raise RuntimeError("The server manifest does not belong to this run.")
        if self.verify_owner(port, {owner}) and local_json(port, "/_browser-test/ready") == {"run_id": self.run_id, "pid": owner}:
            self.server_owner = owner
            return port
        return None

    def chrome_ready(self):
        marker = self.profile / "DevToolsActivePort"
        if not marker.exists():
            return None
        lines = marker.read_text(encoding="ascii").splitlines()
        if len(lines) < 2:
            return None
        port, endpoint_path = int(lines[0]), lines[1]
        if not 0 < port <= 65535 or not re.fullmatch(r"/devtools/browser/[0-9a-f-]+", endpoint_path):
            raise RuntimeError("Chrome wrote an invalid DevToolsActivePort file.")
        if not self.verify_owner(port, self.job.pids() - self.server_pids):
            return None
        endpoint = f"ws://127.0.0.1:{port}{endpoint_path}"
        try:
            version = local_json(port, "/json/version")
        except TimeoutError:
            return None
        if version.get("webSocketDebuggerUrl") != endpoint:
            raise RuntimeError("Chrome's websocket identity does not match the unique profile.")
        return port, endpoint

    def exercise(self):
        self.server = self.launch("server", [Path(sys.executable), "-m", "tools.browser_checks.server"])
        self.server_port = self.wait("Test server", self.server_ready, self.args.startup_timeout)
        self.server_pids = self.job.pids()
        origin = f"http://127.0.0.1:{self.server_port}"
        self.env["KIOSK_EDITOR_ORIGIN"] = origin
        self.record("starting_chrome", server_pid=self.server_owner, server_port=self.server_port)
        phases = ("initial", "restore-photo", "restore-story") if self.args.scenario == "feed-repeat" and not self.args.script else ("initial",)
        for index, phase in enumerate(phases):
            if index:
                self.close_for_restart()
            self.exercise_browser(origin, phase)

    def exercise_browser(self, origin, phase):
        arguments = [
            self.chrome, "--remote-debugging-address=127.0.0.1", "--remote-debugging-port=0",
            f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
            "--disable-background-mode", "--do-not-de-elevate", "--noerrdialogs",
            "--enable-logging=stderr", "--window-size=1280,950",
        ]
        if self.args.scenario in {"playback", "tv-cycles", "appearance", "offline", "delivery"} or self.args.autoplay:
            arguments.append("--autoplay-policy=no-user-gesture-required")
        if not self.args.visible:
            arguments.append("--headless=new")
        suffix = "" if phase == "initial" else "-" + phase
        self.chromium = self.launch("chrome" + suffix, [*arguments, "about:blank"], self.args.visible)
        self.browser_port, self.endpoint = self.wait("Owned Chrome", self.chrome_ready, self.args.startup_timeout)
        self.browser_ports.add(self.browser_port)
        self.env["KIOSK_BROWSER_WS"] = self.endpoint
        self.env["KIOSK_EDITOR_CDP"] = str(self.browser_port)
        self.env["KIOSK_BROWSER_PHASE"] = phase
        script = self.args.script or CASES / f"{self.args.scenario}.cjs"
        test = self.launch("test" + suffix, [self.node, script, *self.args.case_arg, *(["mobile"] if self.args.mobile else [])])
        self.record("testing", browser_pid=self.chromium.pid, browser_port=self.browser_port, server_origin=origin,
                    test_pid=test.pid, pids=sorted(self.job.pids()), browser_phase=phase)

        def watch_test():
            pids = sorted(self.job.pids())
            if pids != self.report["pids"]:
                self.record("testing", pids=pids)
            return test.poll()

        status = self.wait("Browser test", watch_test, self.args.timeout)
        if status:
            raise RuntimeError(f"Browser test exited with code {status}. See test{suffix}.log.")

    def close_for_restart(self):
        if not self.verify_owner(self.browser_port, self.job.pids() - self.server_pids):
            raise RuntimeError("The test browser disappeared before the restart check.")
        closer = self.launch("browser-close-" + str(self.browser_port), [self.node, CASES / "cdp.cjs", self.endpoint])
        remaining = self.await_empty(self.args.close_timeout, self.server_pids)
        closer_status = closer.poll()
        still_listening = self.browser_port in self.listening_ports()
        if closer_status != 0 or remaining or still_listening:
            raise RuntimeError(f"Chrome restart cleanup failed: close status {closer_status}, PIDs {sorted(remaining)}, "
                               f"port {self.browser_port} listening: {still_listening}.")
        (self.profile / "DevToolsActivePort").unlink(missing_ok=True)
        self.browser_port = self.endpoint = None

    def cleanup(self):
        pids = self.job.pids()
        ports = {port for port, owners in self.listening_ports().items() if pids & owners}
        ports.update(port for port in (self.browser_port, self.server_port) if port is not None)
        ports.update(self.browser_ports)
        requested = False
        if self.endpoint:
            try:
                if self.verify_owner(self.browser_port, pids - self.server_pids):
                    self.launch("browser-close", [self.node, CASES / "cdp.cjs", self.endpoint])
                    requested = True
            except (OSError, RuntimeError) as error:
                print(f"Graceful browser close unavailable: {error}", file=sys.stderr)
        if requested:
            self.await_empty(self.args.close_timeout, self.server_pids)
        if self.server is not None:
            (self.directory / "stop-server").touch()
        remaining = self.await_empty(self.args.close_timeout)
        forced_pids = sorted(remaining)
        if forced_pids:
            self.job.terminate()
            remaining = self.await_empty(8)
        listening = set(self.listening_ports()) & ports
        return {
            "browser_close_requested": requested,
            "forced": bool(forced_pids),
            "forced_pids": forced_pids,
            "remaining_pids": sorted(remaining),
            "remaining_ports": sorted(listening),
            "ports": sorted(ports),
        }

    def await_empty(self, timeout, excluded=()):
        end = time.monotonic() + timeout
        while True:
            pids = self.job.pids().difference(excluded)
            if not pids or time.monotonic() >= end:
                return pids
            time.sleep(0.08)


def positive(value):
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("A positive timeout is required.")
    return value


def main():
    if os.name != "nt":
        raise SystemExit("The managed Chrome runner requires Windows 10 or later.")
    from .windows import Job, listening_ports

    parser = argparse.ArgumentParser(description="Run an isolated Kiosk browser check with an owned Windows process tree.")
    parser.add_argument("--scenario", choices=SCENARIOS, default="story")
    parser.add_argument("--mobile", action="store_true")
    parser.add_argument("--visible", action="store_true")
    parser.add_argument("--autoplay", action="store_true")
    parser.add_argument("--chrome", type=Path)
    parser.add_argument("--node", default="node.exe")
    parser.add_argument("--script", type=Path)
    parser.add_argument("--case-arg", action="append", default=[])
    parser.add_argument("--startup-timeout", type=positive, default=40)
    parser.add_argument("--timeout", type=positive, default=150)
    parser.add_argument("--close-timeout", type=positive, default=5)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "build" / "browser-checks")
    args = parser.parse_args()
    args.runs_dir.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGBREAK, interrupt)
    try:
        with Job() as job:
            run = Run(args, job, listening_ports)
            print(f"Run directory: {run.directory}", flush=True)
            outcome, message, status = "failed", "Browser test did not complete.", 1
            try:
                run.exercise()
            except KeyboardInterrupt:
                outcome, message, status = "cancelled", "Browser run cancelled.", 130
            except TimeoutError as error:
                outcome, message, status = "timed_out", str(error), 124
            except (OSError, ValueError, RuntimeError) as error:
                outcome, message, status = "failed", str(error), 1
            else:
                outcome, message, status = "passed", "", 0
            finally:
                cleanup = run.cleanup()
                if cleanup["remaining_pids"] or cleanup["remaining_ports"]:
                    outcome, message, status = "cleanup_failed", "The run left processes or listeners.", 1
                elif status == 0 and cleanup["forced"]:
                    outcome, message, status = "cleanup_failed", "A passing check required forced cleanup.", 1
                run.record("finished", outcome=outcome, message=message, **cleanup)
                print(json.dumps({"outcome": outcome, "message": message, **cleanup}), flush=True)
            return status
    except (OSError, RuntimeError) as error:
        print(f"Could not run a managed Windows browser test: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
