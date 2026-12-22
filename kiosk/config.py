import os
import sys
from pathlib import Path

from kiosk.updates.migrations import program_fixture
from kiosk.updates.storage import ROOT_ENV, SLOT_ENV, Installation
from kiosk.updates.storage import load


def resource_directory():
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)

    return Path(__file__).resolve().parent.parent


def runtime_directory():
    if getattr(sys, "frozen", False) and ROOT_ENV in os.environ:
        return Installation(os.environ[ROOT_ENV]).data(os.environ.get(SLOT_ENV))
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent

    return Path(__file__).resolve().parent.parent


class Config:
    INSTALL_DIR = Path(os.environ[ROOT_ENV]).resolve() if getattr(sys, "frozen", False) and ROOT_ENV in os.environ else None
    BASE_DIR = runtime_directory()
    RESOURCE_DIR = resource_directory()
    DATA_SCHEMA = load(RESOURCE_DIR / "update-release.json")["schema"] if INSTALL_DIR else None
    DEVICE_STORAGE = bool(INSTALL_DIR and DATA_SCHEMA == 2 and not program_fixture(RESOURCE_DIR.parent, DATA_SCHEMA))
    RESOURCE_STATIC_DIR = RESOURCE_DIR / "kiosk" / "static"
    STATIC_DIR = BASE_DIR / "kiosk" / "static"
    INSTANCE_DIR = BASE_DIR / "instance"
    DATABASE_PATH = INSTANCE_DIR / "kiosk.sqlite"
    PRIVATE_UPLOAD_DIR = INSTANCE_DIR / "uploads"
    PUBLIC_UPLOAD_DIR = STATIC_DIR / "uploads"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    MAX_CONTENT_LENGTH = 20 * 1024 * 1024
    MAX_UPLOAD_FILE_BYTES = 16 * 1024 * 1024
    MAX_IMAGE_PIXELS = 25_000_000
    MAX_FORM_MEMORY_SIZE = 256 * 1024
    MAX_FORM_PARTS = 100
    SECRET_KEY = None
    SERVER_HOST = "127.0.0.1"
    SERVER_PORT = 5000
    DEBUG = False
