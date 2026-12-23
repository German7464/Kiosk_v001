import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from pathlib import Path
from uuid import uuid4

from werkzeug.datastructures import FileStorage

from kiosk.app import create_app
from kiosk.core.credentials import save_admin_password
from kiosk.database import get_database
from kiosk.features.admin.drafts import DEFAULT_FRAME, store_draft
from kiosk.launcher.service import WORKER_TOKEN, ready
from kiosk.updates.backup import recovery_point
from kiosk.updates.bootstrap import seed as seed_release
from kiosk.updates.data import compare_data, database_path, inspect_media, read_database
from kiosk.updates.health import inspect_public, inspect_storage
from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import CLI, ENTRY, TRUST_ENV, Installation, digest, files, load, require
from tests.browser_client import browser_client
from tools.browser_checks.public_access import prepare_restricted_site
from tools.seed_story_timeline import FIXTURES, seed


ROOT = Path(__file__).resolve().parents[1]


def new_installation(starter, destination):
    require(starter.is_relative_to(ROOT / "build") and set(item.name for item in starter.iterdir()) == {
        ENTRY, CLI, "update-trust.json", "seed",
    }, "new_test_starter_required")
    require(load(starter / "seed/_internal/update-release.json")["schema"] == 2, "device_schema_required")
    for path in files(starter):
        require(path.stat().st_nlink == 1, "linked_file")
    shutil.copytree(starter, destination)
    return Installation(destination)


def fixtures(site, directory):
    site.initialize()
    release = seed_release(site)
    data = site.data(release["slot"])
    static = data / "kiosk/static"
    instance = data / "instance"
    app = create_app({
        "TESTING": True, "BASE_DIR": data, "INSTANCE_DIR": instance, "DATABASE_PATH": database_path(data),
        "STATIC_FOLDER": static, "PRIVATE_UPLOAD_DIR": instance / "uploads", "PUBLIC_UPLOAD_DIR": static / "uploads",
        "DEVICE_STORAGE": True, "DATA_SCHEMA": 2,
    })
    password = secrets.token_urlsafe(27)
    save_admin_password(app, password, setup=True)
    seed(app)
    browser = browser_client(app)
    login = browser.post("/admin/login", data={"username": "admin", "password": password})
    assert login.status_code == 302 and browser.get("/admin/posts").status_code == 200
    cookie = browser.get_cookie(app.config["SESSION_COOKIE_NAME"])
    with app.app_context():
        prepare_restricted_site(directory)
        db = get_database()
        draft = {"mode": "post", "screens": "both", "sort": 0, "text": "Draft only", "tags": [],
                 "frames": [{**DEFAULT_FRAME, "source": "upload"}], "audio": None}
        with (FIXTURES / "images/webp/photo_rgb_320x240.webp").open("rb") as stream:
            draft, _ = store_draft(db, 1, 0, "draft", "", draft, FileStorage(stream, "cover.webp"), "photo", None)
        with db:
            db.execute("UPDATE settings SET value='invalid' WHERE key='access_mode'")
        invalid = recovery_point(site, release, uuid4().hex, lambda: None)
        with db:
            db.execute("UPDATE settings SET value='restricted' WHERE key='access_mode'")
    valid = recovery_point(site, release, uuid4().hex, lambda: None)
    return invalid, valid, cookie.key + "=" + cookie.value, draft["frames"][0]["source"]


def check_routes(port, data, cookie, draft):
    totals = Counter()

    def request(path, status=200, *, method="GET", headers=None, old=False):
        with closing(HTTPConnection("127.0.0.1", port, timeout=8)) as http:
            headers = dict(headers or {})
            if old:
                headers["Cookie"] = cookie
            http.request(method, path, headers=headers)
            with http.getresponse() as result:
                if result.status != status:
                    raise AssertionError((method, path, result.status, status))
                totals[status] += 1
                return result.read()

    for path in ("/kiosk", "/kiosk/feed", "/tv"):
        page = request(path)
        assert b"data-public-display" in page and b'type="password"' not in page
    assert json.loads(request("/api/version"))["content_version"] >= 1
    for screen, identifiers in (("", [1, 5]), ("tv", [1, 5]), ("kiosk", [1])):
        query = "screen=" + screen + "&" if screen else ""
        display = json.loads(request("/api/display?" + query + "include=settings&device=" + "a" * 32))
        for field in ("events", "tags"):
            assert sorted(row["id"] for row in display[field]) == identifiers
    for field in ("events", "tags"):
        assert sorted(row["id"] for row in json.loads(request("/api/" + field))[field]) == [1, 5]
    request("/api/display?screen=management", 400)
    for event in range(1, 6):
        request(f"/api/events/{event}", 200 if event in (1, 5) else 404)
    for old in (False, True):
        for path in ("/admin", "/admin/posts", "/admin/login", "/admin/screens", "/admin/diagnostics",
                     "/admin/diagnostics/download/all", "/admin/posts/3/preview/tv?published=1", "/admin/posts/3/edit",
                     "/admin/posts/0/preview/kiosk", f"/admin/posts/0/draft/media/{draft}/source",
                     "/instance/uploads/post-drafts/1/0/" + draft, "/admin/kiosk/auth-status", "/preview",
                     "/api/display/diagnostics", "/admin/update/status", "/v1/manage", "/v1/heartbeat",
                     "/update-trust.json", "/Kiosk_v001.exe"):
            request(path, 404, old=old)
        for path in ("/admin/login", "/admin/kiosk/login", "/admin/fullscreen/validate", "/admin/screens",
                     "/admin/posts/3/toggle", "/api/display/diagnostics"):
            request(path, 404, method="POST", old=old)
    with read_database(database_path(data)) as database:
        for sql in ("SELECT id,image_original,image_kiosk,image_tv,image_thumb FROM events",
                    "SELECT event_id,image_original,image_kiosk,image_tv,image_thumb FROM event_story_slides",
                    "SELECT event_id,audio_path FROM event_story_audio"):
            for event, *paths in database.execute(sql):
                for value in filter(None, paths):
                    path = "/" + value.lstrip("/")
                    shared = event in (1, 5) and path.startswith("/static/uploads/")
                    request(path, 200 if shared else 404)
                    request(path, 200 if shared else 404, method="HEAD", old=True)
                    request(path, 206 if shared else 404, headers={"Range": "bytes=0-2"})
                    if path.startswith("/static/uploads/"):
                        request(path.replace("/static/uploads/", f"/admin/posts/{event}/published-media/"), 404, old=True)
    return dict(totals)


def worker(site, cookie, draft):
    current = site.active()
    slot = current["slot"]
    token = secrets.token_hex(24)
    trust = (site.root / "update-trust.json").read_text("ascii")
    env = site.environment(slot, **{TRUST_ENV: trust, WORKER_TOKEN: token})
    process = launcher_process([str(site.program(slot) / CLI), "--launcher-worker", "127.0.0.1", "0"],
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    reader = ThreadPoolExecutor(1)
    try:
        port = json.loads(reader.submit(process.stdout.readline).result(timeout=40))["port"]
        deadline = time.monotonic() + 15
        while not ready("127.0.0.1", port, token):
            require(time.monotonic() < deadline and process.poll() is None, "candidate_start_failed")
            time.sleep(.1)
        data = site.data(slot)
        contract = inspect_storage(data, current["schema"])
        assert contract.restricted and contract.event_ids == {1, 5} and contract.tags == {1, 5}
        inspect_public(port, token, contract, lambda: None)
        return check_routes(port, data, cookie, draft)
    finally:
        process.stdin.close()
        process.wait(timeout=15)
        process.stdout.close()
        reader.shutdown()


def exercise(starter, directory):
    source = new_installation(starter, directory / "source")
    target = new_installation(starter, directory / "restored")
    invalid, valid, cookie, draft = fixtures(source, directory)
    entry = target.root / CLI
    for point in (invalid, valid):
        action = subprocess.run([entry, "--restore-copy", point], capture_output=True, timeout=180)
        if point == invalid:
            assert action.returncode != 0 and b"candidate_access_mismatch" in action.stderr
            initial = target.active()
            assert not database_path(target.data(initial["slot"])).exists()
            print("Unknown mode rejected before activation", flush=True)
        else:
            assert action.returncode == 0, action.returncode
    installed = target.active()
    assert installed["slot"] != initial["slot"] and load(target.history)["phase"] == "restore-copy"
    data = target.data(installed["slot"])
    compare_data(valid / "data", data)
    inspect_media(data)
    totals = worker(target, cookie, draft)
    compare_data(valid / "data", data)
    print(json.dumps({"build": installed["build"], "schema": installed["schema"], "version": installed["version"],
                      "entry": digest(entry), "worker": digest(target.program(installed["slot"]) / CLI),
                      "trust": digest(target.root / "update-trust.json"), "responses": totals}), flush=True)


def run(starter):
    from tools.browser_checks.windows import Job, listening_ports

    directory = ROOT / "build" / ("restricted-" + uuid4().hex[:12])
    directory.mkdir()
    print(directory, flush=True)
    with Job() as job:
        child = job.start([sys.executable, "-B", "-m", "tools.check_packaged_access", str(starter), "--run", directory.name],
                          cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, log=directory / "test.log")
        ports = set()
        deadline = time.monotonic() + 440
        while child.poll() is None and time.monotonic() < deadline:
            pids = job.pids()
            ports.update(port for port, owners in listening_ports().items() if pids & owners)
            time.sleep(.2)
        deadline = time.monotonic() + 5
        while job.pids() and time.monotonic() < deadline:
            time.sleep(.1)
        remaining = sorted(job.pids())
        listeners = sorted(ports.intersection(listening_ports()))
        outcome = {"status": child.poll(), "remaining_pids": remaining, "remaining_ports": listeners}
        (directory / "run.json").write_text(json.dumps(outcome), encoding="utf-8")
        print(outcome)
        return int(child.poll() != 0 or bool(remaining or listeners))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Exercise the packaged restore probe on private test records.")
    parser.add_argument("starter", type=Path)
    parser.add_argument("--run", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not args.run:
        raise SystemExit(run(args.starter.resolve()))
    location = ROOT / "build" / args.run
    require(location.resolve().parent == ROOT / "build" and location.name.startswith("restricted-")
            and set(path.name for path in location.iterdir()) == {"test.log"}, "isolated_lab_required")
    exercise(args.starter.resolve(), location)
