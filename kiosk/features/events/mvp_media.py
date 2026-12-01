"""Prepare immutable, locally uploaded JPG/PNG and MP4 for the Events feed."""

from __future__ import annotations

import json
import math
import shutil
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from threading import Lock
from uuid import uuid4

from PIL import Image, ImageOps

from kiosk.config import Config
from kiosk.core.images import IMAGE_SIZES

MAX_VIDEO_INPUT = 200 * 1024 * 1024
MAX_VIDEO_OUTPUT = 25 * 1024 * 1024
MAX_VIDEO_SECONDS = 300
MAX_VIDEO_PIXELS = 4096 * 4096
_IMAGE_FORMATS = {"JPEG": ".jpg", "PNG": ".png"}
_MP4_BRANDS = {"isom", "mp41", "mp42", "avc1", "hvc1", "hev1", "dash", "M4V ",
               "M4VH", "MSNV", "f4v ", "cmfc", "cmfs", *(f"iso{i}" for i in range(2, 10))}
_H264_PROFILES = {"Baseline", "Constrained Baseline", "Main", "High", "Constrained High"}
_VIDEO_WORKER = Lock()
_MOV_INPUT = (
    "-protocol_whitelist", "file", "-max_streams", "8",
    "-probesize", str(8 * 1024 * 1024), "-analyzeduration", "5000000",
    "-enable_drefs", "0", "-use_absolute_path", "0", "-f", "mov",
)


class MediaError(ValueError):
    """Stable public refusal without tool diagnostics or server paths."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _copy_bounded(input_stream, output, limit, code):
    total = 0
    while chunk := input_stream.read(64 * 1024):
        total += len(chunk)
        if total > limit:
            raise MediaError(code)
        output.write(chunk)
    return total


def normalize_image(input_stream, destination_dir, *, max_bytes=Config.MAX_UPLOAD_FILE_BYTES,
                    max_pixels=Config.MAX_IMAGE_PIXELS) -> Path:
    """Save one real JPEG or PNG and return its generated path in destination_dir."""
    destination_dir = Path(destination_dir)
    try:
        with tempfile.TemporaryDirectory(prefix=".image-", dir=destination_dir) as directory:
            original = Path(directory) / "upload"
            with original.open("xb") as output:
                _copy_bounded(input_stream, output, max_bytes, "image_size")
            with Image.open(original, formats=list(_IMAGE_FORMATS)) as image:
                file_format = image.format
                if image.width * image.height > max_pixels:
                    raise MediaError("image_size")
                if getattr(image, "is_animated", False):
                    raise MediaError("image_format")
                image.verify()
            with Image.open(original, formats=[file_format]) as image:
                # The same EXIF and resize policy used for legacy Event image variants.
                normalized = ImageOps.exif_transpose(image)
                normalized.thumbnail(IMAGE_SIZES["tv"], Image.Resampling.LANCZOS)
                normalized = normalized.convert("RGB" if file_format == "JPEG" else "RGBA")
                normalized.info.clear()
                result = destination_dir / (uuid4().hex + _IMAGE_FORMATS[file_format])
                prepared = Path(directory) / result.name
                options = {"quality": 82, "progressive": True} if file_format == "JPEG" else {}
                normalized.save(prepared, file_format, optimize=True, **options)
                if prepared.stat().st_size > max_bytes:
                    raise MediaError("image_size")
                prepared.replace(result)
                return result
    except MediaError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise MediaError("image_size") from None
    except (OSError, ValueError, SyntaxError):
        raise MediaError("image_format") from None


@dataclass(frozen=True)
class _Video:
    duration: float
    width: int
    height: int
    ratio: Fraction
    rotation: int
    video: dict
    audio: dict | None
    streams: int

    @property
    def bounds(self):
        return (1280, 720) if self.ratio >= 1 else (720, 1280)

    @property
    def video_compatible(self):
        return (
            self.width <= self.bounds[0] and self.height <= self.bounds[1]
            and self.rotation == 0 and self.ratio == Fraction(self.width, self.height)
            and self.video.get("codec_name") == "h264"
            and self.video.get("pix_fmt") == "yuv420p"
            and self.video.get("profile") in _H264_PROFILES
            and 0 < self.video.get("level", 0) <= 41
        )

    @property
    def audio_compatible(self):
        return self.audio is None or (
            self.audio.get("codec_name") == "aac" and self.audio.get("profile") == "LC"
            and self.audio.get("channels") in (1, 2)
        )

    @property
    def encode_bounds(self):
        width, height = self.bounds
        native_height = (Fraction(self.height, 1) / self.ratio
                         if self.rotation in (90, 270) else self.height)
        native_width = native_height * self.ratio
        return max(2, min(width, int(native_width))), max(2, min(height, int(native_height)))

    @property
    def plain(self):
        return self.streams == 1 + (self.audio is not None)


def _local_path(path):
    path = Path(path).absolute()
    if path.drive.startswith("\\\\"):
        raise MediaError("media_local_path")
    # Staged inputs and outputs use a private job directory. Keep a second
    # local-only check after resolving Windows junctions.
    resolved = path.resolve()
    if resolved.drive.startswith("\\\\"):
        raise MediaError("media_local_path")
    return resolved


def _input(path, limit, code):
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise MediaError("media_local_path")
    if not 0 < info.st_size <= limit:
        raise MediaError(code)
    return info


def _mp4_header(path, size):
    # The mov demuxer also accepts QuickTime and 3GP. Require an actual ISO MP4
    # file type before probing, and refuse any external data references below.
    with path.open("rb") as media:
        header = media.read(16)
    if len(header) < 16 or header[4:8] != b"ftyp":
        raise MediaError("video_format")
    box_size = int.from_bytes(header[:4], "big")
    if not 16 <= box_size <= min(size, 4096):
        raise MediaError("video_format")
    if header[8:12].decode("ascii", "replace") not in _MP4_BRANDS:
        raise MediaError("video_format")


def _fast_start(path, size):
    """Check that MP4 metadata precedes media data without reading box bodies."""
    offset = 0
    movie_header = False
    with path.open("rb") as media:
        for _ in range(512):
            if size - offset < 8:
                break
            media.seek(offset)
            header = media.read(8)
            length = int.from_bytes(header[:4], "big")
            header_size = 8
            if length == 1:
                length = int.from_bytes(media.read(8), "big")
                header_size = 16
            elif length == 0:
                length = size - offset
            if not header_size <= length <= size - offset:
                break
            if header[4:] == b"mdat":
                return movie_header
            movie_header = movie_header or header[4:] == b"moov"
            offset += length
    return False


def _tool(path, args, *, timeout, code, probe=False):
    if not path or not Path(path).is_absolute():
        raise MediaError("media_tools_unavailable")
    executable = _local_path(path)
    if not executable.is_file():
        raise MediaError("media_tools_unavailable")
    try:
        return subprocess.run(
            [str(executable), *args], check=True, timeout=timeout, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if probe else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
    except subprocess.TimeoutExpired:
        raise MediaError("video_timeout") from None
    except subprocess.CalledProcessError:
        raise MediaError(code) from None
    except OSError:
        raise MediaError("media_tools_unavailable") from None


def _probe(path, ffprobe):
    output = _tool(ffprobe, (
        "-v", "error", "-max_alloc", str(64 * 1024 * 1024), *_MOV_INPUT,
        "-show_entries", "format=duration:stream=index,codec_type,codec_name,width,height,"
        "pix_fmt,profile,level,sample_aspect_ratio,channels,duration:stream_disposition=attached_pic:"
        "stream_side_data=rotation:stream_tags=rotate",
        "-of", "json", str(path),
    ), timeout=20, code="video_format", probe=True)
    try:
        data = json.loads(output)
        streams = data["streams"]
        video, = [item for item in streams if item["codec_type"] == "video"
                  and not item.get("disposition", {}).get("attached_pic", 0)]
        audio = [item for item in streams if item["codec_type"] == "audio"]
        if len(audio) > 1:
            raise MediaError("video_streams")
        width, height = video["width"], video["height"]
        if not (1 < width <= 4096 and 1 < height <= 4096 and width * height <= MAX_VIDEO_PIXELS):
            raise MediaError("video_dimensions")
        duration = float(data["format"]["duration"])
        track_times = [float(track["duration"]) for track in (video, *audio)
                       if track.get("duration") not in (None, "N/A")]
        if not all(math.isfinite(seconds) and 0 < seconds <= MAX_VIDEO_SECONDS
                   for seconds in (duration, *track_times)):
            raise MediaError("video_duration")
        sar = video.get("sample_aspect_ratio", "1:1")
        sar = Fraction(sar.replace(":", "/")) if sar not in ("N/A", "0:1") else Fraction(1)
        if not Fraction(1, 16) <= sar <= 16:
            raise MediaError("video_dimensions")
        sides = [side["rotation"] for side in video.get("side_data_list", []) if "rotation" in side]
        rotation = float(sides[0] if sides else video.get("tags", {}).get("rotate", 0)) % 360
        if rotation not in (0, 90, 180, 270):
            raise MediaError("video_rotation")
        ratio = Fraction(width, height) * sar
        if rotation in (90, 270):
            ratio = 1 / ratio
        return _Video(duration, width, height, ratio, int(rotation), video,
                      audio[0] if audio else None, len(streams))
    except MediaError:
        raise
    except (ValueError, KeyError, TypeError, ZeroDivisionError, OverflowError):
        raise MediaError("video_format") from None


def verify_video(path, *, ffprobe) -> None:
    """Independently verify size, MP4 container, duration and the display profile."""
    try:
        _prepared(_local_path(path), ffprobe)
    except OSError:
        raise MediaError("media_io") from None


def _prepared(path, ffprobe):
    info = _input(path, MAX_VIDEO_OUTPUT, "video_output_size")
    _mp4_header(path, info.st_size)
    result = _probe(path, ffprobe)
    if not (result.video_compatible and result.audio_compatible and result.plain):
        raise MediaError("video_output_profile")
    return result


def _inspect_output(path, source, ffprobe):
    result = _prepared(path, ffprobe)
    if not _fast_start(path, path.stat().st_size):
        raise MediaError("video_output_profile")
    if ((result.audio is None) != (source.audio is None)
            or abs(result.duration - source.duration) > 0.25
            or abs(float(result.ratio / source.ratio) - 1) > 0.02):
        raise MediaError("video_output_changed")
    return result


def _ffmpeg_source(path):
    return (
        "-v", "error", "-xerror", "-nostdin", "-n", "-max_alloc", str(256 * 1024 * 1024),
        *_MOV_INPUT, "-threads", "2", "-max_pixels", str(MAX_VIDEO_PIXELS),
        "-err_detect", "explode", "-i", str(path),
    )


def _maps(video):
    result = ["-map", f"0:{video.video['index']}"]
    if video.audio:
        result.extend(("-map", f"0:{video.audio['index']}"))
    return result


def _encode(path, output, source, ffmpeg, *, copy_video):
    audio = ("-c:a", "copy") if source.audio_compatible else ("-c:a", "aac", "-ac", "2", "-b:a", "96k")
    if copy_video:
        video = ("-c:v", "copy")
    else:
        width, height = source.encode_bounds
        bitrate = min(4_000_000, int(MAX_VIDEO_OUTPUT * 8 * 0.90 / source.duration)
                      - (160_000 if source.audio else 0))
        video = (
            "-vf", f"scale={width}:{height}:force_original_aspect_ratio=decrease:"
            "force_divisible_by=2:reset_sar=1",
            "-filter_threads", "1", "-threads", "2", "-fpsmax", "60",
            "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "main",
            "-level:v", "4.1", "-pix_fmt", "yuv420p", "-b:v", str(bitrate),
            "-maxrate", str(bitrate), "-bufsize", str(2 * bitrate),
        )
        if source.audio:
            audio = ("-c:a", "aac", "-ac", "2", "-b:a", "96k")
    _tool(ffmpeg, (
        *_ffmpeg_source(path), *_maps(source), "-map_metadata", "-1", "-map_chapters", "-1",
        *video, *audio, "-fs", str(MAX_VIDEO_OUTPUT), "-movflags", "+faststart",
        "-f", "mp4", str(output),
    ), timeout=240, code="video_preparation_failed")


def prepare_video(input_path, output_path, *, ffprobe, ffmpeg) -> str:
    """Prepare a staged local MP4, verify decoding, then atomically commit the result.

    Call from the background upload worker. Do not pass client-supplied paths or
    tool commands. A refusal leaves any committed output untouched.
    """
    if not _VIDEO_WORKER.acquire(blocking=False):
        raise MediaError("video_busy")
    try:
        source_path = _local_path(input_path)
        output_path = _local_path(output_path)
        if source_path == output_path:
            raise MediaError("media_local_path")
        initial = _input(source_path, MAX_VIDEO_INPUT, "video_input_size")
        _mp4_header(source_path, initial.st_size)
        source = _probe(source_path, ffprobe)
        if shutil.disk_usage(output_path.parent).free < MAX_VIDEO_OUTPUT * 2:
            raise MediaError("video_disk_space")
        with tempfile.TemporaryDirectory(prefix=".video-", dir=output_path.parent) as directory:
            temp = Path(directory) / "prepared.mp4"
            result = None
            if (source.plain and source.video_compatible and source.audio_compatible
                    and initial.st_size <= MAX_VIDEO_OUTPUT and _fast_start(source_path, initial.st_size)):
                with source_path.open("rb") as input_stream, temp.open("xb") as output:
                    _copy_bounded(input_stream, output, MAX_VIDEO_OUTPUT, "video_output_size")
                mode = "copy"
            elif source.video_compatible:
                _encode(source_path, temp, source, ffmpeg, copy_video=True)
                mode = "remux" if source.audio_compatible else "transcode"
                try:
                    result = _inspect_output(temp, source, ffprobe)
                except MediaError as error:
                    if error.code not in ("video_output_size", "video_output_changed"):
                        raise
                    temp.unlink()
                    _encode(source_path, temp, source, ffmpeg, copy_video=False)
                    mode = "transcode"
            else:
                _encode(source_path, temp, source, ffmpeg, copy_video=False)
                mode = "transcode"
            result = result or _inspect_output(temp, source, ffprobe)
            _tool(ffmpeg, (
                *_ffmpeg_source(temp), *_maps(result), "-f", "null", "-",
            ), timeout=120, code="video_decode_failed")
            final = source_path.stat()
            if (final.st_size, final.st_mtime_ns, final.st_ino) != (
                    initial.st_size, initial.st_mtime_ns, initial.st_ino):
                raise MediaError("media_input_changed")
            temp.replace(output_path)
            return mode
    except OSError:
        raise MediaError("media_io") from None
    finally:
        _VIDEO_WORKER.release()
