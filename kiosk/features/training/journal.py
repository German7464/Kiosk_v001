import hashlib
import json
import threading
from contextlib import closing

from flask import current_app

from kiosk.core.diagnostics import DiagnosticJournal, IDENTIFIER, matches


_writer = threading.Lock()


def _reference(*parts):
    data = json.dumps(["training", *parts], separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(data.encode("ascii")).hexdigest()


def record_training(run, chapter, step, version, platform, action, result, source, attempt=1,
                    reason="", operation="", post=0, publication_version=0, *, event_id="", applied=None,
                    selected=None, step_version=None):
    if any(value != "" and not matches(IDENTIFIER, value) for value in (operation, event_id)):
        return False
    fields = {
        "mode": "training", "run": run, "chapter": chapter, "step": step, "chapter_version": version,
        "step_version": version if step_version is None else step_version, "platform": platform,
        "action": action, "result": result, "confirmation": source, "attempt": attempt,
    }
    if operation:
        fields["operation_ref"] = _reference("editor", run, operation)[:16]
    if reason:
        fields["reason"] = reason
    if post:
        fields["post"] = post
    if publication_version:
        fields["publication_version"] = publication_version
    if applied is not None or selected is not None:
        fields.update(applied=applied, selected=selected)
    receipt = ""
    if event_id:
        receipt = _reference("event", run, source, event_id)[:32]
    elif operation or selected is not None:
        receipt = _reference("result", run, source, action, operation, result, post, publication_version,
                             applied, selected, attempt)[:32]
    journal = current_app.extensions.get("diagnostics")
    if journal is not None:
        return journal.record_training(fields, receipt)
    with _writer, closing(DiagnosticJournal(current_app.config["INSTANCE_DIR"] / "logs", "server")) as journal:
        return journal.record_training(fields, receipt)
