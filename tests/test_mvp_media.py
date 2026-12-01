from __future__ import annotations

import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from kiosk.features.events import mvp_media


def _image(format_, size=(32, 24), color=(0, 0, 255), **options):
    source = io.BytesIO()
    image = Image.new("RGBA" if len(color) == 4 else "RGB", size, color)
    image.save(source, format_, **options)
    source.seek(0)
    return source


class ImagePreparationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_jpeg_is_rotated_and_original_metadata_is_removed(self):
        exif = Image.Exif()
        exif[274] = 6
        exif[305] = "private device"
        result = mvp_media.normalize_image(_image("JPEG", exif=exif), self.root)
        with Image.open(result) as image:
            self.assertEqual((image.format, image.size), ("JPEG", (24, 32)))
            self.assertFalse(image.getexif())

    def test_png_alpha_survives_normalization(self):
        source = _image("PNG", color=(0, 0, 255, 17))
        result = mvp_media.normalize_image(source, self.root)
        with Image.open(result) as image:
            self.assertEqual((image.format, image.getpixel((0, 0))), ("PNG", (0, 0, 255, 17)))

    def test_only_real_static_jpg_and_png_are_admitted(self):
        for source in (_image("GIF"), io.BytesIO(b"fake png"), io.BytesIO(b"\xff\xd8\xff")):
            with self.assertRaisesRegex(mvp_media.MediaError, "^image_format$"):
                mvp_media.normalize_image(source, self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_image_bounds_leave_no_partials(self):
        for bounds in ({"max_bytes": 4}, {"max_pixels": 100}):
            with self.assertRaisesRegex(mvp_media.MediaError, "^image_size$"):
                mvp_media.normalize_image(_image("PNG"), self.root, **bounds)
        self.assertEqual(list(self.root.iterdir()), [])


class VideoSafetyTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.mp4"
        self.output = self.root / "prepared.mp4"

    def test_non_mp4_never_invokes_probe_or_overwrites_existing_output(self):
        self.source.write_bytes(b"fake mp4")
        self.output.write_bytes(b"retained")
        with patch.object(mvp_media, "_tool") as tool:
            with self.assertRaisesRegex(mvp_media.MediaError, "^video_format$"):
                mvp_media.prepare_video(self.source, self.output, ffprobe=None, ffmpeg=None)
        tool.assert_not_called()
        self.assertEqual(self.output.read_bytes(), b"retained")
        self.assertEqual(set(self.root.iterdir()), {self.source, self.output})

    def test_second_job_gets_stable_busy_refusal(self):
        with mvp_media._VIDEO_WORKER:
            with self.assertRaisesRegex(mvp_media.MediaError, "^video_busy$"):
                mvp_media.prepare_video(self.source, self.output, ffprobe=None, ffmpeg=None)


class RealVideoPreparationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = os.environ.get("KIOSK_MEDIA_TOOLS")
        if not tools:
            raise unittest.SkipTest("checksum-verified FFmpeg and ffprobe directory not supplied")
        suffix = ".exe" if os.name == "nt" else ""
        cls.ffmpeg = Path(tools) / ("ffmpeg" + suffix)
        cls.ffprobe = Path(tools) / ("ffprobe" + suffix)
        if not cls.ffmpeg.is_file() or not cls.ffprobe.is_file():
            raise AssertionError("configured tools are missing")

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "source.mp4"
        self.output = self.root / "prepared.mp4"

    def ffmpeg_run(self, *args):
        return subprocess.run(
            [str(self.ffmpeg), "-v", "error", "-nostdin", "-n", *map(str, args)],
            check=True, timeout=30, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )

    def generate(self, *, size="320x180", sound=True, duration="1.2", fast_start=True):
        audio = ("-f", "lavfi", "-i", "sine=frequency=440", "-c:a", "aac") if sound else ()
        order = ("-movflags", "+faststart") if fast_start else ()
        self.ffmpeg_run(
            "-f", "lavfi", "-i", f"color=navy:size={size}:rate=24", *audio,
            "-t", duration, "-c:v", "libx264", "-threads", "2", "-pix_fmt", "yuv420p",
            *order, self.source,
        )

    def prepare(self, source=None):
        return mvp_media.prepare_video(source or self.source, self.output,
                                       ffprobe=self.ffprobe, ffmpeg=self.ffmpeg)

    def test_compatible_h264_with_aac_is_byte_for_byte_copy(self):
        self.generate(size="180x320")
        self.assertEqual(self.prepare(), "copy")
        self.assertEqual(self.output.read_bytes(), self.source.read_bytes())
        mvp_media.verify_video(self.output, ffprobe=self.ffprobe)

    def test_tail_metadata_moves_before_media_without_reencoding(self):
        def packet_hashes(path, stream):
            return subprocess.check_output([
                str(self.ffprobe), "-v", "error", "-select_streams", stream,
                "-show_packets", "-show_data_hash", "sha256", "-show_entries",
                "packet=data_hash", "-of", "csv=p=0", str(path),
            ], timeout=15)

        self.generate(size="180x320", fast_start=False)
        self.assertFalse(mvp_media._fast_start(self.source, self.source.stat().st_size))
        mvp_media.verify_video(self.source, ffprobe=self.ffprobe)
        self.assertEqual(self.prepare(), "remux")
        self.assertTrue(mvp_media._fast_start(self.output, self.output.stat().st_size))
        for stream in ("v:0", "a:0"):
            self.assertEqual(packet_hashes(self.source, stream), packet_hashes(self.output, stream))

    def test_remux_discards_an_unneeded_subtitle_without_reencoding_video(self):
        self.generate()
        subtitles = self.root / "subtitles.srt"
        subtitles.write_text("1\n00:00:00,000 --> 00:00:01,000\ncaption\n", encoding="utf-8")
        extra = self.root / "with-subtitle.mp4"
        self.ffmpeg_run("-i", self.source, "-i", subtitles,
                        "-map", "0", "-map", "1:0", "-c", "copy", "-c:s", "mov_text", extra)
        self.assertEqual(self.prepare(extra), "remux")
        result = mvp_media._probe(self.output, self.ffprobe)
        self.assertTrue(result.plain and result.audio)
        self.assertEqual((result.width, result.height), (320, 180))

    def test_rotated_high_resolution_transcode_retains_portrait_sound_and_duration(self):
        self.generate(size="1600x900")
        rotated = self.root / "rotated.mp4"
        self.ffmpeg_run("-display_rotation", "90", "-i", self.source, "-map", "0",
                        "-c", "copy", rotated)
        with self.assertRaisesRegex(mvp_media.MediaError, "^video_output_profile$"):
            mvp_media.verify_video(rotated, ffprobe=self.ffprobe)
        self.assertEqual(self.prepare(rotated), "transcode")
        original = mvp_media._probe(rotated, self.ffprobe)
        result = mvp_media._probe(self.output, self.ffprobe)
        self.assertEqual((result.width, result.height, result.rotation), (720, 1280, 0))
        self.assertAlmostEqual(result.duration, original.duration, delta=0.25)
        self.assertEqual(result.audio["codec_name"], "aac")

    def test_disk_refusal_keeps_existing_output(self):
        self.generate(sound=False)
        self.output.write_bytes(b"retained")
        with patch.object(mvp_media.shutil, "disk_usage", return_value=type("Disk", (), {"free": 0})):
            with self.assertRaisesRegex(mvp_media.MediaError, "^video_disk_space$"):
                self.prepare()
        self.assertEqual(self.output.read_bytes(), b"retained")

    def test_duration_refusal_keeps_existing_output(self):
        self.generate(sound=False)
        self.output.write_bytes(b"retained")
        with patch.object(mvp_media, "MAX_VIDEO_SECONDS", 1):
            with self.assertRaisesRegex(mvp_media.MediaError, "^video_duration$"):
                self.prepare()
        self.assertEqual(self.output.read_bytes(), b"retained")
