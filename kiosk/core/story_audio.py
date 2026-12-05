from pathlib import Path
from uuid import uuid4

from flask import current_app

from kiosk.core.images import copy_upload, discard_images, public_path_value


MPEG_1_BITRATES = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)
MPEG_2_BITRATES = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
SAMPLE_RATES = {0: (11025, 12000, 8000), 2: (22050, 24000, 16000), 3: (44100, 48000, 32000)}


class InvalidStoryAudio(ValueError):
    pass


def read_frame_header(source):
    header = source.read(4)
    if len(header) != 4 or header[0] != 255 or header[1] & 0xE0 != 0xE0:
        raise InvalidStoryAudio
    version = (header[1] >> 3) & 3
    layer = (header[1] >> 1) & 3
    sample_index = (header[2] >> 2) & 3
    if version not in SAMPLE_RATES or layer != 1 or sample_index == 3:
        raise InvalidStoryAudio
    bitrates = MPEG_1_BITRATES if version == 3 else MPEG_2_BITRATES
    bitrate = bitrates[header[2] >> 4]
    if not bitrate:
        raise InvalidStoryAudio
    sample_rate = SAMPLE_RATES[version][sample_index]
    frame_size = (144000 if version == 3 else 72000) * bitrate // sample_rate + ((header[2] >> 1) & 1)
    return (version, sample_rate), frame_size


def validate_mp3(path: Path, size):
    with path.open("rb") as source:
        start = mp3_start(source)
        source.seek(start)
        first, length = read_frame_header(source)
        source.seek(start + length)
        second, second_length = read_frame_header(source)
        if first != second or start + length + second_length > size:
            raise InvalidStoryAudio


def mp3_start(source):
    tag = source.read(10)
    if not tag.startswith(b"ID3"):
        return 0
    if len(tag) != 10 or tag[3] not in (2, 3, 4) or any(byte & 0x80 for byte in tag[6:10]):
        raise InvalidStoryAudio
    size = sum(byte << shift for byte, shift in zip(tag[6:10], (21, 14, 7, 0)))
    return 10 + size + (10 if tag[3] == 4 and tag[5] & 0x10 else 0)


def mp3_profile(path):
    size = path.stat().st_size
    validate_mp3(path, size)
    duration = 0
    chunks = []
    with path.open("rb") as source:
        position = mp3_start(source)
        start = position
        start_time = 0
        while position + 4 <= size:
            source.seek(position)
            try:
                (version, rate), length = read_frame_header(source)
            except InvalidStoryAudio:
                break
            if position + length > size:
                break
            duration += (1152 if version == 3 else 576) / rate
            position += length
            if duration - start_time >= 60:
                chunks.append([start, position, int(start_time * 1000)])
                start = position
                start_time = duration
        if position > start:
            chunks.append([start, position, int(start_time * 1000)])
    return {"duration": int(duration * 1000), "chunks": chunks}


def process_story_audio(upload):
    if not upload or not upload.filename:
        return None
    if Path(upload.filename).suffix.lower() != ".mp3":
        raise InvalidStoryAudio
    directory = current_app.config["PUBLIC_UPLOAD_DIR"] / "events" / "audio"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{uuid4().hex}.mp3"
    try:
        size = copy_upload(upload, path)
        validate_mp3(path, size)
    except BaseException:
        discard_images([path])
        raise
    return public_path_value(path)
