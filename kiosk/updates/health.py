import http.client
import json
import queue
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote

from kiosk.updates.data import database_path, inspect_media, read_database, schema_fingerprint
from kiosk.updates.device_schema import DEVICE_SCHEMA, DEVICE_SCHEMA_FINGERPRINT
from kiosk.updates.migrations import validate_schema
from kiosk.updates.platform import launcher_process
from kiosk.updates.storage import CLI, ENTRY, TRIAL_ENV, UpdateError, require, version_order


def response(port, path, token, *, json_body=False, status=200):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", path, headers={"X-Kiosk-Launcher-Probe": token})
        result = connection.getresponse()
        require(result.status in (status if isinstance(status, tuple) else (status,)), "candidate_http_failed")
        if json_body:
            raw = result.read(16 * 1024**2 + 1)
            require(len(raw) <= 16 * 1024**2, "candidate_response_too_large")
            return json.loads(raw)
        if result.status == 200:
            require(bool(result.read(128)), "candidate_response_empty")
    finally:
        connection.close()


@dataclass(frozen=True)
class DisplayContract:
    version: int
    event_ids: set
    tags: set
    icon: str | None
    presentation: dict
    public_tags: dict | None
    public_media: dict | None
    restricted: bool


def public_references(db, event_ids):
    tags = {event: set() for event in event_ids}
    media = {event: set() for event in event_ids}
    for event, tag in db.execute("SELECT event_id,tag_id FROM event_tags"):
        if event in tags:
            tags[event].add(tag)
    for query in ("SELECT id,image_kiosk,image_tv,image_thumb FROM events",
                  "SELECT event_id,image_kiosk,image_tv,image_thumb FROM event_story_slides",
                  "SELECT event_id,audio_path FROM event_story_audio"):
        for event, *paths in db.execute(query):
            if event in media:
                media[event].update(filter(None, paths))
    return tags, media


def inspect_storage(data, schema):
    validate_schema(data, schema)
    with read_database(database_path(data)) as db, db:
        db.execute("BEGIN")
        devices = schema == DEVICE_SCHEMA and schema_fingerprint(db) == DEVICE_SCHEMA_FINGERPRINT
        settings = dict(db.execute("SELECT key,value FROM settings WHERE key IN ('site_icon','content_version','access_mode')"))
        mode = settings.get("access_mode", "legacy") if devices else "legacy"
        require(mode in ("legacy", "targeted", "restricted"), "candidate_access_mismatch")
        scoped = devices and (mode != "legacy" or db.execute("SELECT 1 FROM post_access LIMIT 1").fetchone())
        public_tags = public_media = None
        if scoped:
            event_ids = {row[0] for row in db.execute(
                "SELECT id FROM events JOIN post_access ON event_id=id WHERE status='active' AND shared=1"
            )}
            public_tags, public_media = public_references(db, event_ids)
            tags = {tag for linked in public_tags.values() for tag in linked}
        else:
            event_ids = {row[0] for row in db.execute("SELECT id FROM events WHERE status='active'")}
            tags = {row[0] for row in db.execute("SELECT id FROM tags")}
        presentation = {}
        for event, raw_frames, raw_clip in db.execute(
                "SELECT event_id,frames,audio_clip FROM post_presentation WHERE mode='story'"):
            try:
                frames, clip = json.loads(raw_frames), json.loads(raw_clip) if raw_clip else None
            except (TypeError, ValueError, RecursionError) as error:
                raise UpdateError("candidate_story_mismatch") from error
            if devices:
                require(isinstance(frames, list) and 1 <= len(frames) <= 20
                        and all(isinstance(frame, dict) and type(frame.get("duration", 5000)) is int
                                and 1000 <= frame.get("duration", 5000) <= 60000
                                and isinstance(frame.get("caption", ""), str) for frame in frames)
                        and (clip is None or isinstance(clip, dict)), "candidate_story_mismatch")
            if event in event_ids:
                presentation[event] = frames, clip
    if devices:
        inspect_media(data)
    return DisplayContract(int(settings["content_version"]), event_ids, tags, settings.get("site_icon"),
                           presentation, public_tags, public_media, mode == "restricted")


def inspect_public(port, token, contract, cancelled):
    show = response(port, "/api/display", token, json_body=True)
    require(show["content_version"] == contract.version and len(show["events"]) == len(contract.event_ids)
            and len(show["tags"]) == len(contract.tags)
            and {event["id"] for event in show["events"]} == contract.event_ids
            and {tag["id"] for tag in show["tags"]} == contract.tags
            and isinstance(show["appearance"]["palette"], dict), "candidate_display_mismatch")
    media = {contract.icon}
    for event in show["events"]:
        identifier = event["id"]
        slides = event.get("story_slides", [])
        if identifier in contract.presentation:
            frames, clip = contract.presentation[identifier]
            clocks = [(slide.get("duration_ms"), slide.get("caption")) for slide in slides[:len(frames)]]
            require(clocks == [(frame.get("duration", 5000), frame.get("caption", "")) for frame in frames]
                    and event.get("story_audio_clip") == clip, "candidate_story_mismatch")
        fields = ("image_kiosk", "image_tv")
        if contract.public_media is not None:
            fields += ("image_thumb",)
        paths = {photo.get(field) for photo in (event, *slides) for field in fields}
        paths.add(event.get("story_audio"))
        paths.discard(None)
        paths.discard("")
        if contract.public_media is not None:
            require(paths == contract.public_media[identifier]
                    and all(not photo.get("image_original") for photo in (event, *slides))
                    and {tag["id"] for tag in event["tags"]} == contract.public_tags[identifier],
                    "candidate_access_mismatch")
        media.update(paths)
    for path in ("/kiosk", "/kiosk/feed", "/tv", "/static/js/story_player.js"):
        cancelled()
        response(port, path, token)
    for path, legacy in (("/preview", 200), ("/admin/login", 200), ("/admin/posts", 302)):
        cancelled()
        response(port, path, token, status=(403, 404) if contract.restricted else legacy)
    for path in sorted(value for value in media if value and value.startswith("/static/uploads/")):
        cancelled()
        response(port, quote(path, safe="/"), token)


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
        contract = inspect_storage(installation.data(slot), target["schema"])
        inspect_public(port, token, contract, cancelled)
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
