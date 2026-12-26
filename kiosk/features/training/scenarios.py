from flask import abort, current_app, g, jsonify, render_template, url_for

from kiosk.core.appearance import BUILTINS
from kiosk.core.diagnostic_review import clean_filters, filter_rows, read_logs
from kiosk.core.diagnostics import BUILD_VERSION
from kiosk.core.i18n import translate
from kiosk.features.api.pages import system_settings
from kiosk.windows_client.labels import LANGUAGES, label


SCENES = {
    "demo": ("Демонстрация · изменения только в примере", "Demo · changes affect this sample only",
             "Demo · Änderungen nur im Beispiel"),
    "practice": ("Учебный пример", "Practice example", "Übungsbeispiel"),
    "museum": ("Музей", "Museum", "Museum"),
    "library": ("Библиотека", "Library", "Bibliothek"),
    "check": ("Проверьте выделенный пример и попробуйте ещё раз.", "Check the highlighted example and try again.",
              "Prüfen Sie das Beispiel und versuchen Sie es erneut."),
    "compare": ("Есть различие. Сверьте каждую группу слева направо.", "Mismatch. Check each group from left to right.",
                "Abweichung. Vergleichen Sie alle Gruppen von links nach rechts."),
    "manual": ("Повторите адрес с точками и номер порта из примера.", "Enter the sample address with dots and its port.",
               "Übernehmen Sie die Adresse mit Punkten und den Port aus dem Beispiel."),
    "only": ("Оставьте только этот экран", "Keep only this display", "Nur diesen Bildschirm zuweisen"),
    "display": ("На экране", "On the display", "Am Bildschirm"),
    "server": ("На сервере", "On the server", "Am Server"),
    "words": ("река, сосна, мост, луна, сад", "river, pine, bridge, moon, garden", "Fluss, Kiefer, Brücke, Mond, Garten"),
    "otherWords": ("река, сосна, мост, луна, лес", "river, pine, bridge, moon, forest", "Fluss, Kiefer, Brücke, Mond, Wald"),
    "signIn": ("После разрешения войдите под своей учётной записью.", "After approval, sign in with your own account.",
               "Nach Freigabe mit dem eigenen Konto anmelden."),
    "exampleOnly": ("Здесь нет подключённых учебных устройств. Сравните статусы на примере.",
                    "No practice devices are connected here. Compare the sample statuses.",
                    "Keine Übungsgeräte verbunden. Vergleichen Sie die Beispielzustände."),
    "online": ("Сколько на связи?", "How many are online?", "Wie viele sind online?"),
    "changed": ("Статус изменился. Проверьте ещё раз.", "Status changed. Check again.", "Status geändert. Erneut prüfen."),
    "turn": ("Следующий пост", "Next post", "Nächster Beitrag"),
    "pause": ("Пауза", "Pause", "Pause"),
    "play": ("Возобновить", "Resume", "Fortsetzen"),
    "auto": ("Без действий посетителя лента вернётся к автопоказу после отсчёта. ТВ листает посты само.",
             "When the visitor is idle, a countdown returns the feed to autoplay. TV advances on its own.",
             "Bei Inaktivität startet der Feed nach einem Countdown automatisch. Die TV-Ansicht wechselt selbst."),
    "second": ("Каким был второй пост?", "Which post came second?", "Welcher Beitrag kam als Zweites?"),
    "portrait": ("Вертикальный", "Portrait", "Hochformat"),
    "landscape": ("Горизонтальный", "Landscape", "Querformat"),
    "switched": ("Открылся следующий пост.", "The next post is on screen.", "Der nächste Beitrag wird angezeigt."),
    "filtered": ("В ленте одна история с двумя кадрами.", "One story with two frames remains.",
                 "Im Feed ist eine Story mit zwei Bildern übrig."),
    "ready": ("Тема изменилась только в примере.", "The theme changed in the sample only.",
              "Nur das Beispiel zeigt das neue Design."),
    "loading": ("Открываем учебный пример…", "Opening the practice example…", "Übungsbeispiel wird geöffnet…"),
    "return": ("Верните исходный язык", "Restore the original language", "Ausgangssprache wiederherstellen"),
    "staff": ("Вы работаете как сотрудник", "You are signed in as an employee", "Sie sind als Mitarbeiter angemeldet"),
    "admin": ("Вы работаете как администратор", "You are signed in as an administrator", "Sie sind als Administrator angemeldet"),
    "staffLog": ("Журнал доступен администратору. Покажите ему свой номер прохождения.",
                 "Only administrators can view logs. Share your run ID with an administrator.",
                 "Nur die Administration sieht das Protokoll. Teilen Sie ihr Ihre Durchlauf-ID mit."),
    "updates": ("Обновления", "Updates", "Updates"),
    "proposed": ("Предложено обновление", "Update available", "Update verfügbar"),
    "current": ("Установлено", "Installed", "Installiert"),
    "practiceUpdate": ("Пример пакета без установки", "Example package, no installation", "Beispielpaket ohne Installation"),
}

UI_KEYS = {
    "yes": "screens.online", "no": "screens.offline", "settings": "admin.system_settings",
    "language": "admin.interface_language", "classic": "appearance.classic", "dark": "appearance.dark",
    "diagnostics": "diagnostics.title", "found": "diagnostics.found", "save": "common.save",
    "enableSound": "story.enable_sound",
    "enter": "tv.fullscreen_enter", "leave": "tv.fullscreen_exit",
    "assigned": "screens.assigned", "volume": "kiosk.volume", "version": "common.version",
}


def translations(lang):
    index = tuple(LANGUAGES).index(lang)
    strings = {key: values[index] for key, values in SCENES.items()}
    strings.update({key: translate(value, lang) for key, value in UI_KEYS.items()})
    for key in ("search", "host", "port", "connect", "approve", "ask_access", "publish_access"):
        strings[key] = label(lang, key)
    strings.update(languages=LANGUAGES, titles={code: translate("admin.create_event", code) for code in LANGUAGES},
                   palettes={key: BUILTINS[key] for key in ("classic", "dark")}, versionName=BUILD_VERSION)
    return {"training.scene." + key: value for key, value in strings.items()}


def log_summary(row):
    if g.staff:
        abort(403)
    logs, _ = read_logs(current_app.config["INSTANCE_DIR"] / "logs")
    matches = filter_rows({"logs": logs}, "logs", clean_filters({"run": row["id"]}))
    response = jsonify(run=row["id"], count=len(matches))
    response.headers["Cache-Control"] = "private, no-store"
    return response


def practice_snapshot(row, tv):
    def asset(name):
        return url_for("admin.training_view", ticket=row["ticket"], resource=name)

    language = system_settings()["interface_language"]
    news, events = [{"id": number, "name": translate("training." + key, language)}
                    for number, key in enumerate(("news", "events"), 1)]
    landscape = {"id": 1, "tags": [news], "image_kiosk": asset("sample-landscape"), "image_tv": asset("sample-landscape")}
    portrait = {"id": 2, "tags": [news], "image_kiosk": asset("sample-portrait"), "image_tv": asset("sample-portrait")}
    story = {"id": 3, "tags": [events], "story_audio": asset("sample-audio"),
             "story_slides": [{"image_kiosk": asset(name), "duration_ms": 4000} for name in ("sample", "sample-poster")]}
    return {"content_version": 1, "events": [landscape, portrait] if tv else [landscape, portrait, story],
            "tags": [news] if tv else [news, events], "local_volume": 0}


def serve(row, resource):
    if resource == "scenario-log":
        return log_summary(row)
    if resource not in ("scenario-kiosk", "scenario-tv"):
        abort(404)
    tv = resource == "scenario-tv"
    return render_template(
        "training_scene_preview.html", player_template="tv.html" if tv else "kiosk_events.html",
        preview_snapshot=practice_snapshot(row, tv), settings={"site_title": "SCREEN AXIS", "tv_slide_duration": 3},
        has_active_events=True, build_version=BUILD_VERSION, public_display=True, appearance_sample=True, g={},
    ), 200, {"Cache-Control": "private, no-store", "X-Frame-Options": "SAMEORIGIN"}
