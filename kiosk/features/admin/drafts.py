import io
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from flask import abort, current_app, url_for
from werkzeug.datastructures import FileStorage

from kiosk.core.images import IMAGE_SIZES, copy_upload, discard_images, process_event_image, save_optimized_image, save_uploaded_original
from kiosk.core.media import media_change, media_path, media_paths
from kiosk.core.story_audio import InvalidStoryAudio, mp3_profile, process_story_audio
from kiosk.features.admin.editor_receipts import receipt, record
from kiosk.features.admin.story import MAX_STORY_PHOTOS, stored_story, story_media_paths, write_event_story
from kiosk.features.devices import feeds, recipients


FULL_CROP = [0, 0, 1000, 1000]
DEFAULT_FRAME = {"rotation": 0, "crop": FULL_CROP, "duration": 5000, "caption": ""}
SCREEN_BITS = {"kiosk": 1, "tv": 2, "both": 3}
SCREEN_KEYS = {value: key for key, value in SCREEN_BITS.items()}


class DraftError(ValueError):
    def __init__(self, code="invalid", status=400):
        self.code = code
        self.status = status


def draft_row(database, owner, post_id):
    return database.execute("SELECT * FROM post_drafts WHERE owner_id = ? AND post_id = ?", (owner, post_id)).fetchone()


def presentation(database, post_id):
    return database.execute("SELECT * FROM post_presentation WHERE event_id = ?", (post_id,)).fetchone()


def readable_media(value):
    config = current_app.config
    managed = media_path(value, config)
    if managed or not value or not value.startswith("/static/uploads/"):
        return managed
    root = Path(config["PUBLIC_UPLOAD_DIR"]).resolve()
    candidate = (root / value.removeprefix("/static/uploads/")).resolve()
    return candidate if candidate.is_relative_to(root) else None


def source_audio_profile(url):
    path = readable_media(url)
    if path:
        try:
            return mp3_profile(path)
        except (OSError, InvalidStoryAudio):
            pass
    return {"duration": None, "chunks": []}


def original_photo(photo):
    path = readable_media(photo["image_original"])
    return path if path is not None and path.is_file() else None


def stored_frames(photos, settings):
    frames = json.loads(settings["frames"]) if settings else []
    result = []
    for index, photo in enumerate(photos):
        frame = {**DEFAULT_FRAME, **(frames[index] if index < len(frames) else {})}
        if (frame["rotation"] or frame["crop"] != FULL_CROP) and original_photo(photo) is None:
            frame.update(rotation=0, crop=FULL_CROP)
        result.append({**frame, "source": f"saved:{index}"})
    return result


def published_state(database, event, *, read_duration=True):
    photos, audio_url = stored_story(database, event)
    settings = presentation(database, event["id"]) if event is not None else None
    clip = json.loads(settings["audio_clip"]) if settings and settings["audio_clip"] else None
    audio = None
    if audio_url:
        audio = {
            "source": "saved", "offset": 0,
            **(source_audio_profile(audio_url) if read_duration else {"duration": None, "chunks": []}),
            **(clip if clip else {"start": 0, "end": None, "loop": True}),
        }
    return {
        "mode": settings["mode"] if settings else ("story" if len(photos) > 1 or audio else "post"),
        "screens": SCREEN_KEYS[settings["screens"]] if settings else "both",
        "text": event["short_description"] if event is not None else "",
        "sort": event["sort_order"] if event is not None else 0,
        "tags": [row[0] for row in database.execute("SELECT tag_id FROM event_tags WHERE event_id = ?", (event["id"],))]
        if event is not None else [],
        "frames": stored_frames(photos, settings),
        "audio": audio,
    }


def draft_folder(owner, post_id):
    return Path(current_app.config["PRIVATE_UPLOAD_DIR"]) / "post-drafts" / str(owner) / str(post_id)


def asset_names(state):
    return {entry["source"] for entry in [*state["frames"], state["audio"]]
            if entry and not entry["source"].startswith("saved")}


def broken_draft(row, event):
    return row is not None and row["base_version"] != (event["updated_at"] if event is not None else None)


def get_state(database, owner, post_id, event, *, read_duration=True):
    row = draft_row(database, owner, post_id)
    return (json.loads(row["payload"]), row["revision"]) if row else (published_state(database, event, read_duration=read_duration), "")


def whole_number(value, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise DraftError()
    return value


def normalized_frame(frame, allowed_sources):
    if not isinstance(frame, dict) or not isinstance(frame.get("source"), str) or frame["source"] not in allowed_sources:
        raise DraftError()
    crop = frame.get("crop")
    if not isinstance(crop, list) or len(crop) != 4:
        raise DraftError()
    x, y, width, height = (whole_number(value, 0, 1000) for value in crop)
    if width < 10 or height < 10 or x + width > 1000 or y + height > 1000:
        raise DraftError()
    rotation = frame.get("rotation")
    caption = frame.get("caption")
    if type(rotation) is not int or rotation not in (0, 90, 180, 270) or not isinstance(caption, str) or len(caption) > 240:
        raise DraftError()
    return {"source": frame["source"], "rotation": rotation, "crop": crop,
            "duration": whole_number(frame.get("duration"), 1000, 60000), "caption": caption.strip()}


def normalized_audio(audio, allowed_sources, story_duration):
    if audio is None:
        return None
    if not isinstance(audio, dict) or not isinstance(audio.get("source"), str) or audio["source"] not in allowed_sources:
        raise DraftError("audio_range")
    profile = allowed_sources[audio["source"]]
    duration = profile["duration"]
    start, end, loop = (audio.get(key) for key in ("start", "end", "loop"))
    offset = audio.get("offset", 0)
    if type(loop) is not bool or type(start) is not int or type(offset) is not int or not 0 <= offset <= 1200000:
        raise DraftError("audio_range")
    fit = audio.get("fit", False)
    if type(fit) is not bool or (fit and (offset or not duration or not 0 <= start < duration)):
        raise DraftError("audio_range")
    if fit:
        end = min(duration, start + max(1, story_duration))
    if end is None:
        if audio["source"] != "saved" or start != 0 or not loop:
            raise DraftError("audio_range")
    elif type(end) is not int or not duration or not 0 <= start < end <= duration:
        raise DraftError("audio_range")
    return {"source": audio["source"], **profile, "start": start, "end": end, "loop": loop, "offset": offset,
            **({"fit": True} if fit else {})}


def normalized_state(data, photo_sources, audio_sources):
    if not isinstance(data, dict):
        raise DraftError()
    mode, screens, text, tags, frames = (data.get(key) for key in ("mode", "screens", "text", "tags", "frames"))
    if mode not in ("post", "story") or screens not in ("kiosk", "tv", "both") or not isinstance(text, str) or len(text) > 20000:
        raise DraftError()
    if not isinstance(tags, list) or len(tags) > 1000 or not isinstance(frames, list) or len(frames) > MAX_STORY_PHOTOS:
        raise DraftError()
    frames = [normalized_frame(frame, photo_sources) for frame in frames]
    if len({frame["source"] for frame in frames}) != len(frames):
        raise DraftError()
    audio = normalized_audio(data.get("audio"), audio_sources, sum(frame["duration"] for frame in frames))
    if mode == "post" and (len(frames) > 1 or audio or any(frame["caption"] or frame["duration"] != 5000 for frame in frames)):
        raise DraftError()
    return {"mode": mode, "screens": screens, "text": text.strip(), "sort": whole_number(data.get("sort"), -2147483648, 2147483647),
            "tags": sorted({whole_number(tag, 1, 2**53 - 1) for tag in tags}), "frames": frames, "audio": audio}


def store_draft(database, owner, post_id, revision, base_version, data, upload, upload_target, read_event, operation="",
                *, actor=None):
    created = []
    try:
        with database:
            database.execute("BEGIN IMMEDIATE")
            if receipt(database, owner, operation):
                raise DraftError("conflict", 409)
            event = read_event(post_id) if post_id else None
            row = draft_row(database, owner, post_id)
            version = event["updated_at"] if event is not None else None
            if broken_draft(row, event) or base_version != (version or "") or revision != (row["revision"] if row else ""):
                raise DraftError("conflict", 409)
            previous = json.loads(row["payload"]) if row else published_state(database, event)
            photos = {frame["source"] for frame in previous["frames"]}
            track = previous["audio"]
            audio = {track["source"]: {"duration": track["duration"], "chunks": track.get("chunks", [])}} if track else {}
            folder = draft_folder(owner, post_id)
            if upload:
                if not isinstance(data, dict):
                    raise DraftError()
                name = uuid4().hex
                path = folder / name
                folder.mkdir(parents=True, exist_ok=True)
                created.append(path)
                if upload_target == "audio":
                    if Path(upload.filename).suffix.lower() != ".mp3":
                        raise DraftError("invalid_audio")
                    copy_upload(upload, path)
                    try:
                        profile = mp3_profile(path)
                    except InvalidStoryAudio as error:
                        raise DraftError("invalid_audio") from error
                    audio[name] = profile
                    requested = data.get("audio")
                    align = isinstance(requested, dict) and requested.get("source") == "upload" and requested.get("fit") is True
                    data["audio"] = {"source": name, "start": 0, "end": profile["duration"],
                                     "loop": track["loop"] if align and track else False,
                                     "offset": track.get("offset", 0) if track and not align else 0,
                                     **({"fit": True} if align else {})}
                elif isinstance(data.get("frames"), list) and len(data["frames"]) <= MAX_STORY_PHOTOS:
                    references = [frame for frame in data["frames"]
                                  if isinstance(frame, dict) and frame.get("source") == "upload"]
                    if len(references) != 1:
                        raise DraftError()
                    save_uploaded_original(upload, path)
                    photos.add(name)
                    references[0]["source"] = name
                else:
                    raise DraftError()
            state = normalized_state(data, photos, audio)
            if actor:
                actor.check(database)
                if feeds.enabled(database):
                    state["recipients"] = feeds.validate(database, actor, post_id, data.get("recipients"))
                    state["screens"] = "both"
                    if actor.role == "staff":
                        state["sort"] = event["sort_order"] if event else 0
                else:
                    state["recipients"] = recipients.validated_selection(data.get("recipients"))
            new_revision = uuid4().hex
            database.execute(
                """
                INSERT INTO post_drafts (owner_id, post_id, revision, base_version, payload) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(owner_id, post_id) DO UPDATE SET revision = excluded.revision, payload = excluded.payload
                """,
                (owner, post_id, new_revision, version, json.dumps(state)),
            )
            record(database, operation, owner, "draft", post_id, post_id, new_revision, version or "")
        discard_images(folder / name for name in asset_names(previous) - asset_names(state))
        return state, new_revision
    except BaseException:
        discard_images(created)
        raise


def source_photo(frame, photos, folder):
    source = frame["source"]
    if not source.startswith("saved:"):
        return folder / source
    photo = photos[int(source.split(":")[1])]
    for key in ("image_original", "image_tv", "image_kiosk", "image_thumb"):
        path = readable_media(photo[key])
        if path is not None and path.is_file():
            return path
    return None


def same_transform(frame, other):
    return frame["rotation"] == other["rotation"] and frame["crop"] == other["crop"]


def render_draft_photo(frame, photos, folder, variant, published_frames):
    if variant != "source" and frame["source"].startswith("saved:"):
        index = int(frame["source"].split(":")[1])
        if same_transform(frame, published_frames[index]):
            saved = readable_media(photos[index][f"image_{variant}"])
            if saved is not None and saved.is_file():
                return saved
    path = source_photo(frame, photos, folder)
    if path is None or not path.is_file():
        abort(404)
    image = io.BytesIO()
    if variant == "source":
        save_optimized_image(path, image, (1920, 1920), upscale=False)
    else:
        save_optimized_image(path, image, IMAGE_SIZES[variant],
                             rotation=frame["rotation"], crop=[value / 1000 for value in frame["crop"]])
    image.seek(0)
    return image


def draft_media_url(post_id, source, variant, revision):
    return url_for("admin.post_draft_media", post_id=post_id, source=source, variant=variant, rev=revision)


def editor_state(state, post_id, revision, event=None):
    base_version = event["updated_at"] if event is not None else ""

    def editor_url(source, variant):
        return url_for("admin.post_draft_media", post_id=post_id, source=source, variant=variant, base=base_version)

    return {
        **state,
        "revision": revision,
        "baseVersion": base_version,
        "frames": [
            {**frame, "url": editor_url(frame["source"], "source"),
             "photo": editor_url(frame["source"], "editor"), "thumb": editor_url(frame["source"], "editor-thumb")}
            for frame in state["frames"]
        ],
        "audio": {"offset": 0, **state["audio"], "url": editor_url(state["audio"]["source"], "editor-audio")}
        if state["audio"] else None,
    }


def playback_clip(audio):
    if not audio or (audio["end"] is None and not audio.get("offset")):
        return None
    clip = {key: audio[key] for key in ("start", "end", "loop")}
    if audio.get("offset"):
        clip["offset"] = audio["offset"]
    if audio.get("fit"):
        clip["fit"] = True
    return clip


def draft_display(state, post_id, revision):
    images = [
        {**{f"image_{variant}": draft_media_url(post_id, frame["source"], variant, revision) for variant in IMAGE_SIZES},
         "duration_ms": frame["duration"], "caption": frame["caption"]}
        for frame in state["frames"]
    ]
    audio = state["audio"]
    return {
        "id": post_id, "short_description": state["text"], "tags": [],
        **(images[0] if images else {}),
        "story_slides": images if state["mode"] == "story" else [],
        "story_audio": draft_media_url(post_id, audio["source"], "audio", revision) if audio else None,
        "story_audio_clip": playback_clip(audio),
    }


def frame_settings(frame):
    return {key: frame[key] for key in DEFAULT_FRAME}


def publish_draft(database, owner, post_id, revision, read_event, operation="", *, actor=None):
    folder = draft_folder(owner, post_id)
    new_paths = set()
    try:
        with media_change(database) as retired:
            if receipt(database, owner, operation):
                raise DraftError("conflict", 409)
            event = read_event(post_id) if post_id else None
            row = draft_row(database, owner, post_id)
            if not row or revision != row["revision"] or broken_draft(row, event):
                raise DraftError("conflict", 409)
            state = json.loads(row["payload"])
            if actor:
                recipients.authorize_send(database, actor, post_id, state.get("recipients"), state["screens"])
            if not state["frames"] and (state["mode"] == "story" or not state["text"]):
                raise DraftError("photo_required")
            if state["audio"] and state["audio"].get("offset", 0) >= sum(frame["duration"] for frame in state["frames"]):
                raise DraftError("audio_outside")
            previous = published_state(database, event, read_duration=False)
            grouped = actor and feeds.enabled(database)
            if grouped:
                state["screens"] = "both"
                if post_id:
                    from kiosk.features.admin.conflicts import preserve

                    preserve(database, event, owner)
                    if actor.role == "staff":
                        feeds.pin_browser(database, post_id)
                    else:
                        feeds.release_browser(database, post_id, retired)
                if actor.role == "staff" or feeds.workspace(database):
                    state["sort"] = event["sort_order"] if event else 0
                same = all(state[k] == previous[k] for k in ("text","frames","mode")) and sorted(previous["tags"]) == state["tags"]
                same = same and all((state["audio"] or {}).get(k) == (previous["audio"] or {}).get(k)
                                    for k in ("source","start","end","loop","offset"))
                edition = feeds.value(database, f"edition.{post_id}") if same else None
            photos, audio = stored_story(database, event)
            planned = []
            for frame in state["frames"]:
                reference = frame["source"]
                existing = int(reference.split(":")[1]) if reference.startswith("saved:") else None
                if existing is not None and same_transform(frame, previous["frames"][existing]):
                    planned.append(photos[existing])
                    continue
                path = source_photo(frame, photos, folder)
                if path is None or not path.is_file():
                    raise DraftError("missing_media")
                with path.open("rb") as source:
                    photo = process_event_image(FileStorage(stream=source, filename=path.name),
                                                rotation=frame["rotation"], crop=[value / 1000 for value in frame["crop"]])
                new_paths.update(media_paths(photo.values(), current_app.config))
                planned.append(photo)

            old_audio = audio
            clip = None
            if state["audio"]:
                track = state["audio"]
                if track["source"] != "saved":
                    with (folder / track["source"]).open("rb") as source:
                        audio = process_story_audio(FileStorage(stream=source, filename="story.mp3"))
                    new_paths.update(media_paths([audio], current_app.config))
                elif not (path := readable_media(audio)) or not path.is_file():
                    raise DraftError("missing_media")
                settings = playback_clip(track)
                if settings:
                    clip = json.dumps(settings)
            else:
                audio = None

            now = datetime.now(timezone.utc).isoformat()
            if event is None:
                post_id = database.execute(
                    "INSERT INTO events (title, short_description, sort_order, status, created_at, updated_at) VALUES (?, ?, ?, 'active', ?, ?)",
                    (state["text"][:120] or "Post", state["text"], state["sort"], now, now),
                ).lastrowid
            else:
                database.execute(
                    "UPDATE events SET short_description = ?, sort_order = ?, status = 'active', updated_at = ? WHERE id = ?",
                    (state["text"], state["sort"], now, post_id),
                )
            write_event_story(database, post_id, planned, audio)
            if grouped:
                target = state["recipients"]
                if feeds.detached(database, post_id):
                    feeds.put(database, f"detached.{post_id}", 0)
                feeds.write_placement(database, post_id, owner, target["group"], public=target["shared"], edition=edition)
            elif actor:
                recipients.assign(database, actor, post_id, state["recipients"])
            database.execute(
                """
                INSERT INTO post_presentation (event_id, screens, mode, frames, audio_clip) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET screens=excluded.screens, mode=excluded.mode,
                    frames=excluded.frames, audio_clip=excluded.audio_clip
                """,
                (post_id, SCREEN_BITS[state["screens"]], state["mode"],
                 json.dumps([frame_settings(frame) for frame in state["frames"]]), clip),
            )
            database.execute("DELETE FROM event_tags WHERE event_id = ?", (post_id,))
            database.executemany("INSERT INTO event_tags SELECT ?, id FROM tags WHERE id = ?", ((post_id, tag) for tag in state["tags"]))
            database.execute("DELETE FROM post_drafts WHERE owner_id = ? AND post_id = ?", (owner, row["post_id"]))
            record(database, operation, owner, "publish", row["post_id"], post_id, revision, now)
            retired.update(story_media_paths(photos, old_audio) - story_media_paths(planned, audio))
    except BaseException:
        discard_images(new_paths)
        raise
    discard_images(folder / name for name in asset_names(state))
    return post_id
