import secrets

from kiosk.core.diagnostic_training import DESKTOP_STEPS
from kiosk.features.training.appearance import sanitize
from kiosk.updates.storage import UpdateError, load, require, safe_node, write


EVENTS = {
    "start": ("start", "started"), "resume": ("resume", "started"), "pause": ("exit", "interrupted"),
    "done": ("complete", "done"), "demo": ("complete", "demonstrated"), "skip": ("skip_step", "skipped"),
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
        self.appearance = sanitize({})
        self.attempts = {}
        if not path.exists():
            return
        try:
            require(safe_node(path).st_size <= 8192, "invalid_mode")
            data = load(path)
            require(data["version"] == 1, "invalid_mode")
            self.appearance = sanitize(data["appearance"])
            if data["progress"]:
                self.progress = clean(data["progress"])
        except (ValueError, KeyError, TypeError, RecursionError, UpdateError, OSError):
            self.journal.record("settings_read_failed", "invalid")

    def persist(self):
        write(self.path, dict(version=1, progress=self.progress, appearance=self.appearance))

    def record(self, data):
        progress = clean(data["training"])
        target = data.get("target", progress)
        chapter, step = target["chapter"], target["step"]
        require(step in DESKTOP_STEPS.get(chapter, ()), "invalid_mode")
        action, result = EVENTS[data["event"]]
        self.progress = progress
        self.persist()
        key = chapter, step, action
        self.attempts[key] = self.attempts.get(key, 0) + 1
        self.journal.record_training(dict(mode="training", run=self.run, chapter=chapter, step=step,
                                          chapter_version=1, step_version=1, action=action, result=result,
                                          platform="windows", confirmation="ui", attempt=self.attempts[key]), "")
