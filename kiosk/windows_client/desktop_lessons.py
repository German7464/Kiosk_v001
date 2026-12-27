import secrets

from kiosk.core.diagnostic_training import DESKTOP_STEPS
from kiosk.features.training.appearance import sanitize
from kiosk.updates.storage import HEX, UpdateError, load, require, safe_node, valid_id, write


EVENTS = {
    "start": ("start", "started"), "resume": ("resume", "started"), "pause": ("exit", "interrupted"),
    "done": ("complete", "done"), "demo": ("complete", "demonstrated"), "skip": ("skip_step", "skipped"),
    "section": ("skip_chapter", "skipped"), "all": ("skip_all", "skipped"),
    "back": ("back", "shown"), "contents": ("contents", "shown"),
    "hint": ("hint", "shown"), "settings": ("appearance", "saved"),
}
STEPS = {step for items in DESKTOP_STEPS.values() for step in items}


def clean(value):
    chapter, step = value["chapter"], value["step"]
    require(step in DESKTOP_STEPS.get(chapter, ()), "invalid_mode")
    result = dict(chapter=chapter, step=step, dismissed=value.get("dismissed") is True)
    for field in ("done", "skipped"):
        entries = value.get(field, [])
        require(isinstance(entries, list) and set(entries) <= STEPS and len(set(entries)) == len(entries), "invalid_mode")
        result[field] = entries
    require(not set(result["done"]).intersection(result["skipped"]), "invalid_mode")
    return result


class Lessons:
    def __init__(self, path, journal):
        self.path = path
        self.journal = journal
        self.run = secrets.token_hex(8)
        self.progress = {}
        self.previous = None
        self.appearance = sanitize({})
        self.attempts = {}
        self.last_write = None
        if not path.exists():
            return
        try:
            require(safe_node(path).st_size <= 8192, "invalid_mode")
            data = load(path)
            require(data["version"] in (1, 2), "invalid_mode")
            self.appearance = sanitize(data["appearance"])
            if data["progress"]:
                self.progress = clean(data["progress"])
            if data["version"] == 1 and self.progress:
                self.previous = self.progress
                self.progress = dict(self.previous)
                for field in ("done", "skipped"):
                    self.progress[field] = [item for item in self.previous[field] if item in DESKTOP_STEPS["launcher"]]
            elif data.get("previous"):
                self.previous = clean(data["previous"])
        except (ValueError, KeyError, TypeError, RecursionError, UpdateError, OSError):
            self.journal.record("settings_read_failed", "invalid")

    def persist(self, *, progress=None, appearance=None):
        progress = self.progress if progress is None else progress
        appearance = self.appearance if appearance is None else appearance
        write(self.path, dict(version=2, progress=progress, appearance=appearance, previous=self.previous))
        self.progress = progress
        self.appearance = appearance

    def record(self, data):
        progress = clean(data["training"])
        target = data.get("target", progress)
        chapter, step = target["chapter"], target["step"]
        require(step in DESKTOP_STEPS.get(chapter, ()), "invalid_mode")
        action, result = EVENTS[data["event"]]
        operation = data.get("operation")
        require(operation is None or valid_id(operation, HEX), "invalid_mode")
        request = operation, progress, chapter, step, action, result
        if operation and self.last_write and self.last_write[0] == operation:
            require(self.last_write == request, "invalid_mode")
            return
        self.persist(progress=progress)
        key = chapter, step, action
        self.attempts[key] = self.attempts.get(key, 0) + 1
        self.journal.record_training(dict(mode="training", run=self.run, chapter=chapter, step=step,
                                          chapter_version=2, step_version=2, action=action, result=result,
                                          platform="windows", confirmation="ui", attempt=self.attempts[key]), "")
        self.last_write = request
