import re


STANDARD = {
    "version": 1, "preset": "standard", "dim": True, "opacity": 55, "outline": True,
    "color": "#38bdf8", "width": 3, "padding": 5, "pulse": False, "text": "normal",
    "arrow": True, "motion": True, "delay": 24,
}
PRESETS = {
    "standard": STANDARD,
    "contrast": dict(STANDARD, preset="contrast", opacity=78, color="#ffcc33", width=5, text="larger"),
    "minimal": dict(STANDARD, preset="minimal", opacity=12, color="#2563eb", width=2, padding=3,
                    motion=False, arrow=False),
}
LIMITS = {"opacity": (0, 90), "width": (1, 8), "padding": (1, 14), "delay": (5, 120)}


def valid(data):
    if not isinstance(data, dict) or data.keys() != STANDARD.keys():
        return False
    if not all(type(data[key]) is type(value) for key, value in STANDARD.items()):
        return False
    if data["preset"] != "custom":
        return data == PRESETS.get(data["preset"])
    return (
        data["version"] == STANDARD["version"] and data["text"] in ("normal", "larger", "large")
        and bool(re.fullmatch(r"#[a-f0-9]{6}", data["color"]))
        and all(low <= data[key] <= high for key, (low, high) in LIMITS.items())
    )


def sanitize(data):
    return dict(data if valid(data) else STANDARD)


LABELS = {
    "title": ("Настройки обучения", "Training settings", "Schulungseinstellungen"),
    "preview": ("Предпросмотр", "Preview", "Vorschau"),
    "example": ("Создать", "Create", "Erstellen"),
    "sampleHint": ("Нажмите «Создать»", "Select Create", "„Erstellen“ wählen"),
    "preset": ("Оформление", "Style", "Darstellung"),
    "standard": ("Стандартный", "Standard", "Standard"),
    "contrast": ("Контрастный", "High contrast", "Hoher Kontrast"),
    "minimal": ("Минимальный", "Minimal", "Minimal"),
    "custom": ("Пользовательский", "Custom", "Benutzerdefiniert"),
    "dim": ("Затемнение", "Dimming", "Abdunklung"),
    "opacity": ("Интенсивность", "Intensity", "Stärke"),
    "outline": ("Рамка", "Outline", "Rahmen"),
    "color": ("Цвет рамки", "Outline color", "Rahmenfarbe"),
    "otherColor": ("Другой цвет", "Custom color", "Eigene Farbe"),
    "blue": ("Голубой", "Sky blue", "Hellblau"),
    "gold": ("Жёлтый", "Yellow", "Gelb"),
    "green": ("Зелёный", "Green", "Grün"),
    "violet": ("Фиолетовый", "Violet", "Violett"),
    "rose": ("Розовый", "Pink", "Rosa"),
    "width": ("Толщина", "Thickness", "Breite"),
    "padding": ("Отступ", "Spacing", "Abstand"),
    "pulse": ("Мягкая пульсация", "Gentle pulse", "Sanftes Pulsieren"),
    "text": ("Текст подсказок", "Hint text", "Hinweistext"),
    "normal": ("Обычный", "Normal", "Normal"),
    "larger": ("Увеличенный", "Larger", "Vergrößert"),
    "large": ("Крупный", "Large", "Groß"),
    "arrow": ("Стрелка к цели", "Point to the target", "Pfeil zum Ziel"),
    "motion": ("Плавные переходы", "Smooth transitions", "Weiche Übergänge"),
    "advanced": ("Дополнительно", "More options", "Weitere Optionen"),
    "delay": ("Помощь при паузе через", "Help after a pause of", "Hilfe nach einer Pause von"),
    "sec": ("с", "s", "s"),
    "px": ("пкс", "px", "px"),
    "defaults": ("По умолчанию", "Defaults", "Standardwerte"),
    "save": ("Сохранить", "Save", "Speichern"),
    "cancel": ("Отмена", "Cancel", "Abbrechen"),
    "failure": ("Не удалось сохранить. Проверьте связь и повторите.", "Could not save. Check the connection and try again.",
                "Speichern fehlgeschlagen. Verbindung prüfen und erneut versuchen."),
    "marker": ("Метка останется у цели, чтобы её было видно.", "A marker will still identify the target.",
               "Eine Markierung zeigt weiterhin das Ziel."),
    "demo": ("Показать как", "Show me how", "Vormachen"),
    "again": ("Показать ещё раз", "Show again", "Erneut zeigen"),
    "help": ("Обратите внимание на выделенную область.", "Look for the highlighted area.", "Achten Sie auf die Markierung."),
    "click": ("Нажмите один раз в рамке и дождитесь результата.", "Press once inside the outline and wait for the result.",
              "Einmal in den Rahmen tippen und das Ergebnis abwarten."),
    "crop": ("Раздвиньте пальцы или измените масштаб, затем переместите фото.",
             "Pinch or use the zoom control, then move the photo.",
             "Mit zwei Fingern oder dem Regler zoomen und das Bild verschieben."),
    "slide": ("Сдвиньте ползунок или нажмите клавишу со стрелкой.", "Drag the slider or use an arrow key.",
              "Den Regler ziehen oder eine Pfeiltaste drücken."),
    "type": ("Нажмите на поле и введите текст с клавиатуры.", "Select the field and type your text.",
             "Das Feld wählen und Text eingeben."),
    "number": ("Выделите текущее число и замените его новым.", "Select the number and enter a new one.",
               "Die Zahl auswählen und durch eine neue ersetzen."),
    "sequence": ("Нажмите стрелку у кадра. Проверьте, поменялись ли фотографии местами.",
                 "Use the arrow by the frame. Check that the photos switched places.",
                 "Den Pfeil am Bild wählen und die neue Reihenfolge prüfen."),
    "drag": ("Перетащите ползунок до другого кадра. Можно нажимать стрелки на клавиатуре.",
             "Drag the handle to another frame or press the arrow keys.",
             "Den Regler bis zum nächsten Bild ziehen oder die Pfeiltasten drücken."),
    "compare": ("Сравните варианты с заданием и выберите подходящий.", "Compare the options with the task and choose a match.",
                "Die Möglichkeiten mit der Aufgabe vergleichen und eine passende wählen."),
    "customize": ("Откройте «Ещё», затем «Настройки обучения». Попробуйте выбрать другой стиль.",
                  "Open More, then Training settings. Try a different style.",
                  "Mehr und dann Schulungseinstellungen öffnen. Einen anderen Stil ausprobieren."),
    "targets": ("Отметьте оба экрана. Проверьте, что напротив каждого появилась галочка.",
                "Select both screens. Check that both boxes are ticked.",
                "Beide Bildschirme wählen. Prüfen, ob beide Häkchen gesetzt sind."),
    "pick": ("Выберите файл. Если его нет под рукой, возьмите учебный пример.",
             "Choose a file or use the practice sample if you have none.",
             "Eine Datei oder das bereitgestellte Beispiel wählen."),
}


def translations(lang):
    index = {"ru": 0, "en": 1, "de": 2}.get(lang, 1)
    return {key: values[index] for key, values in LABELS.items()}
