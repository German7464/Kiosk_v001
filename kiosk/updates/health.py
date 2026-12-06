import http.client
import json
import queue
import secrets
import subprocess
import threading
import time

from kiosk.updates.data import database_path, read_database
from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import CLI, ENTRY, TRIAL_ENV, UpdateError, require, version_order


def response(port, path, token, *, json_body=False, status=200):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", path, headers={"X-Kiosk-Launcher-Probe": token})
        result = connection.getresponse()
        require(result.status == status, "candidate_http_failed")
        if json_body:
            raw = result.read(16 * 1024**2 + 1)
            require(len(raw) <= 16 * 1024**2, "candidate_response_too_large")
            return json.loads(raw)
        if status == 200:
            require(bool(result.read(128)), "candidate_response_empty")
    finally:
        connection.close()


def probe(installation, target, cancelled):
    from kiosk.launcher.service import WORKER_TOKEN, ready

    token = secrets.token_hex(24)
    slot = target["slot"]
    env = installation.environment(slot, **{TRIAL_ENV: "probe", WORKER_TOKEN: token})
    process = launcher_process([str(installation.program(slot) / CLI), "--launcher-worker", "127.0.0.1", "0"],
                               env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    results = queue.Queue()

    def read_report():
        results.put(process.stdout.readline())

    threading.Thread(target=read_report, daemon=True).start()
    try:
        deadline = time.monotonic() + 30
        port = None
        while not port:
            cancelled()
            require(process.poll() is None and time.monotonic() < deadline, "candidate_start_failed")
            try:
                reply = json.loads(results.get(timeout=0.1))
            except queue.Empty:
                continue
            require(isinstance(reply, dict) and reply.get("host") == "127.0.0.1"
                    and type(reply.get("port")) is int and reply["port"] > 0, "candidate_start_failed")
            port = reply["port"]
        while not ready("127.0.0.1", port, token):
            cancelled()
            require(process.poll() is None and time.monotonic() < deadline, "candidate_wrong_process")
            time.sleep(0.1)
        data = installation.data(slot)
        with read_database(database_path(data)) as db:
            version = int(db.execute("SELECT value FROM settings WHERE key='content_version'").fetchone()[0])
            event_ids = {row[0] for row in db.execute("SELECT id FROM events WHERE status='active'")}
            tags = {row[0] for row in db.execute("SELECT id FROM tags")}
            settings = dict(db.execute("SELECT key,value FROM settings WHERE key='site_icon'"))
            presentation = {
                event: (json.loads(frames), json.loads(clip) if clip else None)
                for event, frames, clip in db.execute("SELECT event_id,frames,audio_clip FROM post_presentation WHERE mode='story'")
            }
        show = response(port, "/api/display", token, json_body=True)
        require(show["content_version"] == version and {event["id"] for event in show["events"]} == event_ids
                and {tag["id"] for tag in show["tags"]} == tags and isinstance(show["appearance"]["palette"], dict),
                "candidate_display_mismatch")
        from urllib.parse import quote

        media = {settings.get("site_icon")}
        for event in show["events"]:
            media.update((event.get("image_kiosk"), event.get("image_tv"), event.get("story_audio")))
            slides = event.get("story_slides", [])
            if event["id"] in presentation:
                frames, clip = presentation[event["id"]]
                clocks = [(slide.get("duration_ms"), slide.get("caption")) for slide in slides[:len(frames)]]
                require(clocks == [(frame.get("duration", 5000), frame.get("caption", "")) for frame in frames]
                        and event.get("story_audio_clip") == clip, "candidate_story_mismatch")
            for slide in slides:
                media.update((slide.get("image_kiosk"), slide.get("image_tv")))
        for path in ("/kiosk", "/kiosk/feed", "/tv", "/preview", "/admin/login", "/static/js/story_player.js"):
            cancelled()
            response(port, path, token)
        response(port, "/admin/posts", token, status=302)
        for path in sorted(value for value in media if value and value.startswith("/static/uploads/")):
            cancelled()
            response(port, quote(path, safe="/"), token)
        require(process.poll() is None, "candidate_exited")
    finally:
        process.stdin.close()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=8)
        finally:
            process.stdout.close()


def probe_launcher(installation, target, cancelled):
    if version_order(target["version"]) < (1, 0, 0, 11):
        return
    slot = target["slot"]
    env = installation.environment(slot, **{TRIAL_ENV: "window"})
    try:
        process = launcher_process([str(installation.program(slot) / ENTRY), "--launcher-window-probe"], env=env,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        raise UpdateError("candidate_launcher_failed") from error
    try:
        deadline = time.monotonic() + 15
        while process.poll() is None:
            cancelled()
            require(time.monotonic() < deadline, "candidate_launcher_timeout")
            time.sleep(0.1)
        require(process.returncode == 0, "candidate_launcher_failed")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=8)
