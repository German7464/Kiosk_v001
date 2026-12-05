import argparse
from pathlib import Path

from waitress import serve
from werkzeug.datastructures import FileStorage

from kiosk.app import create_app
from kiosk.core.credentials import admin_password_command, local_admin_status
from kiosk.database import get_database
from kiosk.features.admin.drafts import DEFAULT_FRAME, draft_row, publish_draft, store_draft


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "build" / "story-timeline-demo"
FIXTURES = ROOT / "upload-test-data"


def demo_app():
    instance = DEMO / "instance"
    return create_app({
        "BASE_DIR": DEMO, "INSTANCE_DIR": instance, "DATABASE_PATH": instance / "kiosk.sqlite",
        "STATIC_FOLDER": DEMO / "kiosk/static", "PUBLIC_UPLOAD_DIR": DEMO / "kiosk/static/uploads",
        "PRIVATE_UPLOAD_DIR": instance / "uploads",
    })


def seed(app):
    images = FIXTURES / "images/webp"
    portrait = images / "photo_hopper_1080x1920.webp"
    landscape = images / "photo_flower_1920x1080.webp"
    detail = images / "photo_rgb_320x240.webp"
    music = FIXTURES / "audio/mp3/sintel_180s.mp3"
    long_text = (FIXTURES / "text/utf-8_1024_characters.txt").read_text(encoding="utf-8")
    examples = [
        ("[Тест] Пост с фото", "post", "both", [(landscape, 5000)], None),
        ("[Тест] Сторис без звука", "story", "both", [(portrait, 3000), (detail, 1000), (landscape, 6000)], None),
        ("[Тест] 30 секунд · музыка с 0:05", "story", "both", [(portrait, 15000), (landscape, 15000)],
         {"start": 70000, "end": 95000, "offset": 5000, "loop": False}),
        ("[Тест] Повтор отрывка", "story", "both", [(landscape, 5000), (portrait, 7000)],
         {"start": 8000, "end": 10500, "offset": 1000, "loop": True}),
        ("[Тест] Длинная подпись для ТВ\n\n" + long_text, "story", "tv", [(detail, 3000), (portrait, 4000)],
         {"start": 20000, "end": 27000, "offset": 0, "loop": False}),
    ]
    for path in (portrait, landscape, detail, music):
        if not path.is_file():
            raise FileNotFoundError(path)
    with app.app_context():
        db = get_database()
        owner = db.execute("SELECT id FROM users WHERE username='admin'").fetchone()[0]
        for order, (text, mode, screens, frames, clip) in enumerate(examples, 1):
            exists = db.execute("SELECT id FROM events WHERE title=?", (text[:120],)).fetchone()
            if exists:
                post_id = exists["id"]
            else:
                if draft_row(db, owner, 0):
                    raise ValueError("Finish or discard the new-post draft in the demo before seeding missing examples.")
                state = {"mode": mode, "screens": screens, "sort": order, "text": text, "tags": [], "frames": [], "audio": None}
                revision = ""
                for index, (photo, duration) in enumerate(frames):
                    caption = f"Кадр {index + 1}" if mode == "story" else ""
                    state["frames"].append({**DEFAULT_FRAME, "source": "upload", "duration": duration, "caption": caption})
                    with photo.open("rb") as stream:
                        state, revision = store_draft(db, owner, 0, revision, "", state, FileStorage(stream, photo.name), "photo", None)
                if clip:
                    with music.open("rb") as stream:
                        state, revision = store_draft(db, owner, 0, revision, "", state, FileStorage(stream, music.name), "audio", None)
                    state["audio"].update(clip)
                    state, revision = store_draft(db, owner, 0, revision, "", state, None, None, None)
                post_id = publish_draft(db, owner, 0, revision, None)
            print(f"{text.splitlines()[0]} — /admin/posts/{post_id}/edit", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Seed and optionally serve the isolated story timeline demo.")
    parser.add_argument("--serve", action="store_true")
    parser.add_argument("--port", type=int, default=5081)
    parser.add_argument("--reset-demo-password", action="store_true")
    args = parser.parse_args()
    app = demo_app()
    status, _ = local_admin_status(app)
    if status == "setup" or args.reset_demo_password:
        if admin_password_command(demo_app, setup=status == "setup"):
            return 1
    if status == "setup":
        with app.app_context():
            db = get_database()
            db.execute("UPDATE settings SET value='ru' WHERE key='interface_language'")
            db.commit()
    seed(app)
    if args.serve:
        print(f"http://127.0.0.1:{args.port}/admin/posts", flush=True)
        serve(app, host="127.0.0.1", port=args.port, max_request_body_size=app.config["MAX_CONTENT_LENGTH"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
