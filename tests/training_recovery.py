import logging
import os
import secrets
import subprocess
from contextlib import ExitStack
from unittest.mock import patch

from kiosk.core.diagnostic_review import overview
from kiosk.database import get_database
from kiosk.device_transport.management_host import ManagementHost
from kiosk.features.training.course import CHAPTERS
from tools.prepare_observation import inspect_installation
from tools.training_station import ROOT, TrainingStation, sign_in


def snapshot(desk):
    with desk.main.app.app_context():
        db = get_database()
        rows = {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table}")] for table in (
            "events", "users", "settings", "devices", "post_drafts", "device_grants", "post_recipients",
        )}
    return inspect_installation(desk.main.installation), rows


def main():
    logging.getLogger("waitress.queue").setLevel(logging.ERROR)
    name = "Recovery" + secrets.token_hex(5)
    with TrainingStation(name, port=18329, debug=True, automatic=False) as desk:
        desk.management.stop()
        with ExitStack() as cleanup:
            host = ManagementHost(desk.main.manager)
            cleanup.callback(host.stop)
            host.start()
            sign_in(host, desk.staff)
            desk.management = host
            before = snapshot(desk)
            assert not before[0]["posts"] and not before[0]["screens"]
            archive = desk.status()
            browser = desk.open_management()
            command = ["node", "tools/browser_checks/training_recovery.cjs"]
            env = {**os.environ, "KIOSK_BROWSER_WS": browser.endpoint}
            result = subprocess.run(command, cwd=ROOT, timeout=180, env=env)
            logs = overview(desk.main.app.config["INSTANCE_DIR"] / "logs")["logs"]
            rows = [row for row in logs if row["event"] == "training"]
            if result.returncode:
                for row in reversed(rows[:5]):
                    print(row["chapter"], row["step"], row["action"], row["result"], row.get("reason", ""))
                raise SystemExit(result.returncode)
            assert before == snapshot(desk)
            after = desk.status()
            assert archive["version"] == after["version"] and archive["posts"] == after["posts"]
            assert not desk.error
            published = [row for row in rows if row["action"] == "publish" and row["result"] == "saved"]
            assert len(published) == 1
            assert any(row["action"] == "result" and row.get("operation_ref") == published[0]["operation_ref"]
                       and row.get("post") == published[0]["post"] for row in rows)
            assert not any(row["confirmation"] == "receipt" for row in rows)
            assert {"skip_step", "skip_chapter", "recover", "exit", "resume", "cancel"} <= {row["action"] for row in rows}
            print("Work accounts, settings, devices, screens, drafts, content and version unchanged")
            print("Journal confirmed recovery of one original publication without a delivery receipt")
            with patch.dict(CHAPTERS["devices"], version=CHAPTERS["devices"]["version"] + 1):
                subprocess.run([*command, "chapter"], cwd=ROOT, timeout=45, env=env, check=True)


if __name__ == "__main__":
    main()
