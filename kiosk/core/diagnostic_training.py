import re


RUN = re.compile(r"[0-9a-f]{16}")
RETIRED_STEPS = frozenset()
DESKTOP_STEPS = {
    "site": ("role", "site_name", "login", "practice_password", "reveal", "local_display", "display_mode",
             "level", "network", "auto_start", "finish_site", "device_requests"),
    "pairing": ("join_display", "search_site", "find", "verify", "approval"),
    "launcher": ("style", "window"),
    "playback": ("settings_panel", "startup", "play"),
    "support": ("status", "outage", "repair", "publish"),
}
REQUIRED = {
    "event", "time", "version", "component", "mode", "run", "chapter", "step", "chapter_version",
    "step_version", "platform", "action", "result", "confirmation", "attempt",
}
OPTIONAL = {"build", "reason", "operation_ref", "post", "publication_version", "applied", "selected"}
REASONS = {
    "offline", "target", "permission", "invalid", "conflict", "unavailable", "user", "timeout",
    "skipped", "pending", "missing", "rejected",
}
LANGUAGES = {"ru": 0, "en": 1, "de": 2}
FILTER_LABELS = {
    "training": ("Обучение", "Training", "Schulung"),
    "run": ("Прохождение", "Training run", "Durchlauf"),
    "all_runs": ("Все прохождения", "All runs", "Alle Durchläufe"),
    "invalid": ("Проверьте номер прохождения", "Check the run ID", "Durchlauf-ID prüfen"),
}
ACTIONS = {
    "appearance": ("Оформление", "Appearance", "Darstellung"),
    "customize": ("Предпросмотр оформления", "Preview style", "Stilvorschau"),
    "demonstration": ("Показ действия", "Show how", "Aktion zeigen"),
    "start": ("Начало", "Start", "Start"),
    "resume": ("Продолжение", "Resume", "Fortsetzung"),
    "enter": ("Переход", "Step", "Schritt"),
    "hint": ("Подсказка", "Hint", "Hinweis"),
    "skip_step": ("Пропуск шага", "Skip step", "Schritt überspringen"),
    "skip_chapter": ("Пропуск раздела", "Skip chapter", "Kapitel überspringen"),
    "skip_all": ("Пропуск курса", "Skip course", "Kurs überspringen"),
    "attempt": ("Попытка", "Attempt", "Versuch"),
    "complete": ("Результат", "Outcome", "Ergebnis"),
    "cancel": ("Отмена", "Cancel", "Abbruch"),
    "error": ("Ошибка", "Error", "Fehler"),
    "wait": ("Ожидание", "Wait", "Warten"),
    "recover": ("Восстановление", "Recovery", "Wiederherstellung"),
    "exit": ("Выход", "Exit", "Verlassen"),
    "finish": ("Итог", "Summary", "Zusammenfassung"),
    "back": ("Назад", "Back", "Zurück"),
    "contents": ("Содержание", "Contents", "Inhalt"),
    "retry": ("Повтор", "Retry", "Wiederholung"),
    "draft": ("Черновик", "Draft", "Entwurf"),
    "publish": ("Публикация", "Publication", "Veröffentlichung"),
    "result": ("Сверка", "Check", "Prüfung"),
    "delivery": ("Получение экранами", "Delivery", "Zustellung"),
    "preview": ("Предпросмотр", "Preview", "Vorschau"),
    "delete": ("Удаление", "Delete", "Löschen"),
    "toggle": ("Видимость", "Visibility", "Sichtbarkeit"),
    "move": ("Порядок", "Order", "Reihenfolge"),
}
RESULTS = {
    "demonstrated": ("демонстрация просмотрена", "demonstration viewed", "Demonstration angesehen"),
    "started": ("начато", "started", "gestartet"),
    "shown": ("показано", "shown", "angezeigt"),
    "done": ("выполнено", "done", "erledigt"),
    "read": ("ознакомился", "read", "gelesen"),
    "skipped": ("пропущено", "skipped", "übersprungen"),
    "cancelled": ("отменено", "cancelled", "abgebrochen"),
    "pending": ("ожидает подтверждения", "pending", "ausstehend"),
    "interrupted": ("прервано", "interrupted", "unterbrochen"),
    "unavailable": ("недоступно", "unavailable", "nicht verfügbar"),
    "failed": ("не удалось", "failed", "fehlgeschlagen"),
    "saved": ("сохранено", "saved", "gespeichert"),
    "applied": ("получено", "applied", "übernommen"),
    "recovered": ("восстановлено", "recovered", "wiederhergestellt"),
    "ok": ("успешно", "successful", "erfolgreich"),
}
CONFIRMATIONS = {
    "ui": ("интерфейс", "interface", "Oberfläche"),
    "server": ("сервер", "server", "Server"),
    "editor": ("редактор", "editor", "Editor"),
    "receipt": ("квитанция", "receipt", "Bestätigung"),
}


def valid_details(record):
    from kiosk.features.training.course import CHAPTERS

    if not REQUIRED <= record.keys() <= REQUIRED | OPTIONAL:
        return False
    if not (
        ((record["component"] == "server" and (record["step"] in CHAPTERS.get(record["chapter"], {}).get("steps", {})
             or (record["chapter"], record["step"]) in RETIRED_STEPS))
         or (record["component"] == "launcher" and record["platform"] == "windows"
             and record["step"] in DESKTOP_STEPS.get(record["chapter"], ()) and record["confirmation"] == "ui"))
        and record["mode"] == "training" and RUN.fullmatch(record["run"])
        and record["platform"] in {"windows", "android", "browser"}
        and record["action"] in ACTIONS and record["result"] in RESULTS
        and record["confirmation"] in CONFIRMATIONS
        and ("reason" not in record or record["reason"] in REASONS)
        and ("operation_ref" not in record or RUN.fullmatch(record["operation_ref"]))
    ):
        return False
    for key in ("chapter_version", "step_version", "attempt", "post", "publication_version"):
        if key in record and not (type(record[key]) is int and 1 <= record[key] <= 2**53 - 1):
            return False
    if "applied" in record or "selected" in record:
        return (
            record["action"] == "delivery" and record["confirmation"] in {"server", "receipt"}
            and "post" in record and "publication_version" in record
            and type(record["applied"]) is int and type(record["selected"]) is int
            and 0 <= record["applied"] <= record["selected"] <= 4096
        )
    return True


def filter_labels(language):
    return {key: value[LANGUAGES.get(language, 1)] for key, value in FILTER_LABELS.items()}


def training_message(row, language="ru", translate=None):
    index = LANGUAGES.get(language, 1)
    position = f'{row["chapter"]}/{row["step"]}'
    if translate:
        from kiosk.features.training.course import CHAPTERS

        key = "training." + row["chapter"]
        title = translate(key)
        chapter = CHAPTERS.get(row["chapter"])
        if chapter and title != key and row["chapter_version"] == chapter["version"] and row["step"] in chapter["steps"]:
            position = f'{title} · {list(chapter["steps"]).index(row["step"]) + 1}/{len(chapter["steps"])}'
    parts = [
        FILTER_LABELS["training"][index], position,
        ACTIONS[row["action"]][index], RESULTS[row["result"]][index],
    ]
    if "selected" in row:
        parts.append(f'{row["applied"]}/{row["selected"]}')
    parts.append(CONFIRMATIONS[row["confirmation"]][index])
    return " · ".join(parts)
