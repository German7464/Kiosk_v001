import json
from io import BytesIO

from flask import abort, current_app, send_file
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import RequestEntityTooLarge

from kiosk.core.images import process_system_icon, recrop_system_icon, save_optimized_icon
from kiosk.core.media import icon_media, media_path


def source_for_icon(database, settings):
    public = media_path(settings["site_icon"], current_app.config)
    private = current_app.config["PRIVATE_UPLOAD_DIR"] / "original" / "icons"
    original = next((path for path in sorted(icon_media(database, current_app.config))
                     if path.parent == private and path.is_file()), None)
    if original:
        return original, True
    if public and public.parent == current_app.config["PUBLIC_UPLOAD_DIR"] / "icons" and public.is_file():
        return public, False
    return None, False


def icon_source_response(source):
    if source is None:
        abort(404)
    image = BytesIO()
    try:
        save_optimized_icon(source, image, size=(1800, 1800), upscale=False)
    except (OSError, ValueError):
        abort(404)
    image.seek(0)
    response = send_file(image, mimetype="image/png")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def icon_crop(value):
    if not value:
        return None
    crop = json.loads(value)
    if not isinstance(crop, list) or len(crop) != 4 or any(type(part) is not int for part in crop):
        raise ValueError
    x, y, width, height = crop
    if min(x, y) < 0 or min(width, height) < 10 or x + width > 1000 or y + height > 1000:
        raise ValueError
    return tuple(part / 1000 for part in crop)


def prepare_icon(upload, crop, source, has_original):
    if upload and upload.filename:
        return process_system_icon(upload, crop=crop)
    if crop is None:
        return None
    if source is None:
        raise ValueError
    if has_original:
        return recrop_system_icon(source, crop)
    if source.stat().st_size > current_app.config["MAX_UPLOAD_FILE_BYTES"]:
        raise RequestEntityTooLarge()
    with source.open("rb") as stream:
        return process_system_icon(FileStorage(stream, filename=source.name), crop=crop)
