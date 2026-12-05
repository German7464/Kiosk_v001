import json
from contextlib import contextmanager

from flask import current_app, request

from kiosk.core.images import discard_images, process_event_image
from kiosk.core.media import IMAGE_KEYS, media_paths
from kiosk.core.story_audio import InvalidStoryAudio, process_story_audio
from kiosk.database import read_story_media


MAX_STORY_PHOTOS = 20


class InvalidStory(ValueError):
    pass


def photo_reference(photo):
    return photo["image_thumb"] or photo["image_kiosk"] or photo["image_tv"] or photo["image_original"]


def stored_story(database, event):
    if event is None:
        return [], None
    event_id = event["id"]
    slides, audio = read_story_media(database, event_id)
    cover = [event] if photo_reference(event) else []
    return cover + slides.get(event_id, []), audio.get(event_id)


def parse_story_order():
    raw_order = request.form.get("story_order")
    if raw_order is None:
        return None
    try:
        order = json.loads(raw_order)
    except (ValueError, RecursionError) as error:
        raise InvalidStory("story.invalid_order") from error
    if not isinstance(order, list) or not all(isinstance(item, str) and item for item in order):
        raise InvalidStory("story.invalid_order")
    if len(order) > MAX_STORY_PHOTOS:
        raise InvalidStory("story.too_many_photos")
    if len(set(order)) != len(order):
        raise InvalidStory("story.invalid_order")
    return order


@contextmanager
def prepare_story_uploads():
    paths = []
    order = parse_story_order()
    uploaded = {}
    try:
        if order is None:
            cover = process_event_image(request.files.get("event_image"))
            if cover:
                paths.extend(cover.values())
                uploaded["cover"] = cover
        else:
            for index, reference in enumerate(order):
                if reference != f"new:{index}":
                    continue
                photo = process_event_image(request.files.get(f"story_photo_{index}"))
                if not photo:
                    raise InvalidStory("story.invalid_order")
                paths.extend(photo.values())
                uploaded[reference] = photo

        try:
            audio = process_story_audio(request.files.get("story_audio"))
        except InvalidStoryAudio as error:
            raise InvalidStory("story.invalid_audio") from error
        if audio:
            paths.append(audio)
        yield order, uploaded, audio
    except BaseException:
        discard_images(media_paths(paths, current_app.config))
        raise


def save_event_story(database, event_id, previous, prepared, retired):
    order, uploaded, uploaded_audio = prepared
    old_photos, old_audio = stored_story(database, previous)
    if order is None:
        photos = [uploaded["cover"], *old_photos[1:]] if uploaded else old_photos
    else:
        if previous is not None and request.form.get("story_version") != previous["updated_at"]:
            raise InvalidStory("story.stale")
        known_photos = {photo_reference(photo): photo for photo in old_photos}
        known_photos.update(uploaded)
        try:
            photos = [known_photos[reference] for reference in order]
        except KeyError as error:
            raise InvalidStory("story.invalid_order") from error
    audio = uploaded_audio or (None if request.form.get("story_remove_audio") else old_audio)
    if audio and not photos:
        raise InvalidStory("story.audio_requires_photo")
    if audio == old_audio and [photo_reference(photo) for photo in photos] == [photo_reference(photo) for photo in old_photos]:
        return

    kept = {photo_reference(photo) for photo in photos}
    retired_photos = [photo for photo in old_photos if photo_reference(photo) not in kept]
    retired.update(story_media_paths(retired_photos, old_audio if audio != old_audio else None))
    write_event_story(database, event_id, photos, audio)
    presentation = database.execute("SELECT * FROM post_presentation WHERE event_id = ?", (event_id,)).fetchone()
    if presentation:
        settings = json.loads(presentation["frames"])
        frame_metadata = {photo_reference(photo): frame for photo, frame in zip(old_photos, settings)}
        mode = "story" if photos and (len(photos) > 1 or audio or presentation["mode"] == "story") else "post"
        database.execute(
            "UPDATE post_presentation SET mode = ?, frames = ?, audio_clip = ? WHERE event_id = ?",
            (mode, json.dumps([frame_metadata.get(photo_reference(photo), {}) for photo in photos]),
             presentation["audio_clip"] if audio == old_audio else None, event_id),
        )


def write_event_story(database, event_id, photos, audio):
    cover = tuple(photos[0][key] for key in IMAGE_KEYS) if photos else (None,) * len(IMAGE_KEYS)
    database.execute(
        "UPDATE events SET image_original = ?, image_kiosk = ?, image_tv = ?, image_thumb = ? WHERE id = ?",
        (*cover, event_id),
    )
    database.execute("DELETE FROM event_story_slides WHERE event_id = ?", (event_id,))
    database.executemany(
        """
        INSERT INTO event_story_slides (event_id, position, image_original, image_kiosk, image_tv, image_thumb)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        ((event_id, position, *(photo[key] for key in IMAGE_KEYS)) for position, photo in enumerate(photos[1:], 1)),
    )
    if audio:
        database.execute(
            """
            INSERT INTO event_story_audio (event_id, audio_path) VALUES (?, ?)
            ON CONFLICT(event_id) DO UPDATE SET audio_path = excluded.audio_path
            """,
            (event_id, audio),
        )
    else:
        database.execute("DELETE FROM event_story_audio WHERE event_id = ?", (event_id,))


def retire_event_story(database, event, retired):
    photos, audio = stored_story(database, event)
    retired.update(story_media_paths(photos, audio))


def story_media_paths(photos, audio):
    return media_paths(
        [audio, *(photo[key] for photo in photos for key in IMAGE_KEYS)],
        current_app.config,
    )
