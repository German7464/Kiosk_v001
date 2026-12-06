import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from kiosk.config import Config
from kiosk.server import browser_candidates


BROWSERS = {"chrome": "Google Chrome", "edge": "Microsoft Edge"}
STARTUP_PAGES = {"/kiosk": "Главный экран", "/kiosk/feed": "Лента", "/tv": "ТВ"}


def available_browsers():
    paths = {}
    for candidate in browser_candidates():
        path = Path(candidate)
        name = {"chrome.exe": "chrome", "msedge.exe": "edge"}.get(path.name.lower())
        if name and name not in paths and path.is_file():
            paths[name] = path.resolve()
    return paths


@dataclass(frozen=True)
class Settings:
    host: str = "0.0.0.0"
    port: int = Config.SERVER_PORT
    auto_kiosk: bool = True
    delay: int = 10
    browser: str = ""
    startup_page: str = "/kiosk"

    def __post_init__(self):
        if not isinstance(self.host, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", self.host):
            raise ValueError("Введите IPv4-адрес или имя этого компьютера.")
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("Порт должен быть числом от 1 до 65535.")
        if type(self.auto_kiosk) is not bool:
            raise ValueError("Проверьте настройку автоматического открытия.")
        if type(self.delay) is not int or not 0 <= self.delay <= 3600:
            raise ValueError("Задержка должна быть от 0 до 3600 секунд.")
        if self.browser not in ("", *BROWSERS):
            raise ValueError("Выберите браузер из списка.")
        if self.startup_page not in tuple(STARTUP_PAGES):
            raise ValueError("Выберите страницу автозапуска из списка.")


class SettingsFile:
    def __init__(self, path):
        self.path = path

    def defaults(self):
        installed = available_browsers()
        return Settings(browser=next((name for name in BROWSERS if name in installed), ""))

    def load(self):
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return self.defaults()
        return Settings(**json.loads(raw))

    def save(self, settings):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".launcher-", delete=False, mode="w", encoding="utf-8"
            ) as stream:
                temporary = stream.name
                json.dump(asdict(settings), stream, ensure_ascii=False, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
