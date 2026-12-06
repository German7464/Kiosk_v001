from pathlib import Path
from uuid import uuid4

from flask import current_app
from PIL import Image, ImageOps
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge
from werkzeug.utils import secure_filename

from kiosk.core.diagnostics import error_code, error_reason


IMAGE_SIZES = {
    "kiosk": (1400, 900),
    "tv": (1920, 1080),
    "thumb": (420, 260),
}
UPLOAD_IMAGE_FORMATS = ("JPEG", "PNG", "WEBP")


class InvalidImage(BadRequest):
    pass


def discard_images(paths):
    journal = current_app.extensions.get("diagnostics")
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as error:
            if journal is not None:
                journal.record("file_write_failed", error_reason(error), error_code(error), error=error)


def copy_upload(uploaded_file, path):
    total = 0
    with path.open("xb") as output:
        while chunk := uploaded_file.stream.read(64 * 1024):
            total += len(chunk)
            if total > current_app.config["MAX_UPLOAD_FILE_BYTES"]:
                raise RequestEntityTooLarge()
            output.write(chunk)
    return total


def save_uploaded_original(uploaded_file, path):
    copy_upload(uploaded_file, path)
    try:
        with Image.open(path, formats=UPLOAD_IMAGE_FORMATS) as image:
            if image.width * image.height > current_app.config["MAX_IMAGE_PIXELS"]:
                raise RequestEntityTooLarge()
            image.verify()
        with Image.open(path, formats=UPLOAD_IMAGE_FORMATS) as image:
            image.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise RequestEntityTooLarge() from error
    except (OSError, SyntaxError, ValueError) as error:
        raise InvalidImage() from error


def process_image(uploaded_file, category, *, rotation=0, crop=None):
    if uploaded_file is None or not uploaded_file.filename:
        return None
    suffix = Path(secure_filename(uploaded_file.filename)).suffix.lower() or ".image"
    image_id = uuid4().hex
    original_path = current_app.config["PRIVATE_UPLOAD_DIR"] / "original" / category / f"{image_id}{suffix}"
    public_dir = current_app.config["PUBLIC_UPLOAD_DIR"] / category
    outputs = {version: public_dir / version / f"{image_id}.jpg" for version in IMAGE_SIZES} if category == "events" else {"icon": public_dir / f"{image_id}.png"}
    paths = [original_path, *outputs.values()]
    try:
        original_path.parent.mkdir(parents=True, exist_ok=True)
        save_uploaded_original(uploaded_file, original_path)
        for version, output_path in outputs.items():
            output_path.parent.mkdir(parents=True, exist_ok=True)
            if category == "events":
                save_optimized_image(original_path, output_path, IMAGE_SIZES[version], rotation=rotation, crop=crop)
            elif crop:
                save_optimized_icon(original_path, output_path, crop=crop)
            else:
                save_optimized_icon(original_path, output_path)
    except Exception:
        discard_images(paths)
        raise
    if category == "icons":
        return {"icon_original": private_path_value(original_path), "site_icon": public_path_value(outputs["icon"])}
    return {"image_original": private_path_value(original_path), **{f"image_{version}": public_path_value(path) for version, path in outputs.items()}}


def process_event_image(uploaded_file, *, rotation=0, crop=None):
    return process_image(uploaded_file, "events", rotation=rotation, crop=crop)


def process_system_icon(uploaded_file, *, crop=None):
    return process_image(uploaded_file, "icons", crop=crop)


def recrop_system_icon(source_path, crop):
    output = current_app.config["PUBLIC_UPLOAD_DIR"] / "icons" / f"{uuid4().hex}.png"
    try:
        save_optimized_icon(source_path, output, crop=crop)
    except Exception:
        discard_images([output])
        raise
    return {"site_icon": public_path_value(output)}


def crop_image(image, crop):
    if not crop:
        return image
    x, y, width, height = crop
    left, top = int(x * image.width), int(y * image.height)
    right = max(left + 1, round((x + width) * image.width))
    bottom = max(top + 1, round((y + height) * image.height))
    return image.crop((left, top, right, bottom))


def save_optimized_image(source_path, output_path, size, *, rotation=0, crop=None, upscale=True):
    with Image.open(source_path) as image:
        image = ImageOps.exif_transpose(image)
        if rotation:
            image = image.rotate(-rotation, expand=True)
        image = crop_image(image, crop)
        if upscale or image.width > size[0] or image.height > size[1]:
            image = ImageOps.contain(image, size)

        if image.mode != "RGB":
            image = image.convert("RGB")

        image.save(output_path, "JPEG", quality=82, optimize=True, progressive=True)


def save_optimized_icon(source_path, output_path, *, crop=None, size=(256, 256), upscale=True):
    with Image.open(source_path) as image:
        image = ImageOps.exif_transpose(image)
        if image.mode != "RGBA":
            image = image.convert("RGBA")
        image = crop_image(image, crop)
        if upscale or image.width > size[0] or image.height > size[1]:
            image = ImageOps.contain(image, size)
        image.save(output_path, "PNG", optimize=True)


def private_path_value(path):
    return str(path.relative_to(current_app.config["BASE_DIR"])).replace("\\", "/")


def public_path_value(path):
    relative_path = path.relative_to(current_app.config["STATIC_DIR"])
    public_path = str(relative_path).replace("\\", "/")
    return f"/static/{public_path}"
