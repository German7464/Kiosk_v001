import base64
import hashlib
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from kiosk.updates.storage import UpdateError
from tools.clean_inventory import dependency
from tools.qt_delivery import ENGINE, check_dependency, check_layout, notices, verify_x64


class QtDelivery(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows native extension loader")
    def test_discovery_module_loads_from_deep_portable_update(self):
        import ctypes
        import sysconfig
        from importlib.machinery import EXTENSION_SUFFIXES
        from tools.qt_delivery import DISCOVERY_MODULE, DISCOVERY_SHORT, shorten_discovery_module

        with tempfile.TemporaryDirectory() as area:
            depth = 179 - len(area.encode("utf-16-le")) // 2 - 1
            self.assertGreater(depth, 0)
            internal = Path(area) / ("x" * depth) / "_internal"
            original = internal / DISCOVERY_MODULE
            source = Path(sysconfig.get_path("purelib")) / DISCOVERY_MODULE
            data = source.read_bytes()
            original.parent.mkdir(parents=True)
            original.write_bytes(data)
            self.assertEqual(len(str(original).encode("utf-16-le")) // 2, 253)
            shorten_discovery_module(internal)
            compact = internal / DISCOVERY_SHORT
            self.assertFalse(original.exists())
            self.assertIn(compact.suffix, EXTENSION_SUFFIXES)
            self.assertLessEqual(len(str(compact).encode("utf-16-le")) // 2, 250)
            dependency(DISCOVERY_SHORT, compact.read_bytes(), qt=True)
            with self.assertRaisesRegex(UpdateError, "unexpected_native_library"):
                dependency(DISCOVERY_SHORT, data + b"bad", qt=True)
            with self.assertRaises(UpdateError):
                dependency(DISCOVERY_SHORT, data)
            loader = ctypes.WinDLL("kernel32", use_last_error=True)
            loader.LoadLibraryExW.argtypes = ctypes.c_wchar_p, ctypes.c_void_p, ctypes.c_ulong
            loader.LoadLibraryExW.restype = ctypes.c_void_p
            loader.FreeLibrary.argtypes = (ctypes.c_void_p,)
            handle = loader.LoadLibraryExW(str(compact), None, 0x1100)
            self.assertTrue(handle, ctypes.get_last_error())
            self.assertTrue(loader.FreeLibrary(handle))

    def test_vendored_notice_uses_a_short_path_and_keeps_older_builds_verifiable(self):
        from tools.qt_delivery import VENDOR_FILE, VENDOR_NOTICE, place_notices

        with tempfile.TemporaryDirectory() as area:
            root = Path(area)
            source = notices()[VENDOR_NOTICE]
            old = root / VENDOR_FILE
            old.parent.mkdir(parents=True)
            old.write_bytes(source.read_bytes())
            self.assertNotIn(VENDOR_NOTICE, notices(root))
            place_notices(root)
            target = root / "licenses" / VENDOR_NOTICE
            self.assertEqual(target.read_bytes(), source.read_bytes())
            self.assertFalse(old.exists())
            self.assertIn(VENDOR_NOTICE, notices(root))
            self.assertLess(len(str(target)), len(str(old)))
            old.write_bytes(b"changed")
            with self.assertRaisesRegex(UpdateError, "dependency_changed"):
                notices(root)

    def test_only_the_packaged_engine_can_add_a_helper(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        root = Path(area.name)
        folder = root / "licenses"
        folder.mkdir()
        for name, source in notices().items():
            (folder / name).write_bytes(source.read_bytes())
        for name in ENGINE:
            path = root / "PySide6" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        check_layout(root)
        for name in ENGINE:
            path = root / "PySide6" / name
            path.unlink()
            with self.subTest(name=name), self.assertRaisesRegex(UpdateError, "incomplete_qt_runtime"):
                check_layout(root)
            path.write_bytes(b"fixture")
        (root / "unexpected.exe").write_bytes(b"fixture")
        with self.assertRaisesRegex(UpdateError, "unexpected_executable"):
            check_layout(root)

    def test_native_architecture_and_wheel_fingerprint(self):
        image = b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0\x64\x86"
        verify_x64(image)
        for damaged in (b"MZ", image[:-2], image[:-2] + b"\x4c\x01", image[:-2] + b"\x64\xaa"):
            with self.assertRaises(UpdateError):
                verify_x64(damaged)
        path = Path("PySide6/QtWebEngineProcess.exe")
        identity = base64.urlsafe_b64encode(hashlib.sha256(image).digest()).decode().rstrip("=")
        with patch("tools.qt_delivery.wheel_inventory", return_value={path: identity}):
            dependency(path, image, qt=True)
            with self.assertRaises(UpdateError):
                dependency(path, image)
            with self.assertRaisesRegex(UpdateError, "unexpected_qt_dependency"):
                dependency(path, image + b"changed", qt=True)
            with self.assertRaisesRegex(UpdateError, "unexpected_qt_dependency"):
                dependency(path.with_name("another.exe"), image, qt=True)

    def test_engine_paths_cannot_redirect(self):
        path = Path("PySide6/qt.conf")
        check_dependency(path, b"[Paths]\r\nPrefix = .\r\n")
        with self.assertRaisesRegex(UpdateError, "unexpected_qt_configuration"):
            check_dependency(path, b"[Paths]\nPrefix = ../foreign\n")
