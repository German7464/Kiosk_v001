import tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile
from tkinter import filedialog, ttk

from kiosk.core.appearance import FONTS
from kiosk.core.diagnostic_review import (
    FILTERS, MESSAGES, PAGE_SIZE, clean_filters, event_text, export_zip, filter_rows, overview, report_text,
)


class DiagnosticPanel(ttk.Frame):
    def __init__(self, parent, app):
        super().__init__(parent, padding=(12, 8))
        self.app = app
        self.data = None
        self.rows = []
        self.page = 0
        self.busy = False
        self.section = tk.StringVar(value="logs")
        self.status = tk.StringVar()
        self.range = tk.StringVar()
        self.position = tk.StringVar()
        self.filters = {name: tk.StringVar() for name in FILTERS}
        self.applied = clean_filters({})
        self.text_views = set()

        header = ttk.Frame(self)
        header.pack(fill="x")
        for caption, key in (("Журналы", "logs"), ("Отчёты об ошибках", "reports")):
            ttk.Radiobutton(header, text=caption, variable=self.section, value=key,
                            command=self.apply_filters).pack(side="left", padx=(0, 12))
        ttk.Button(header, text="Собрать всё", command=lambda: self.export("all"),
                   style="Primary.TButton").pack(side="right")
        ttk.Button(header, text="Скопировать краткую сводку", command=self.copy_summary).pack(side="right", padx=(0, 8))

        ttk.Label(self, textvariable=self.range, style="Muted.TLabel", wraplength=585).pack(anchor="w", pady=5)
        filters = ttk.Frame(self)
        filters.pack(fill="x")
        definitions = (
            ("Поиск", "query", None), ("С даты UTC", "start", None), ("По дату UTC", "end", None),
            ("ID экрана", "device", ()), ("Компонент", "component", ("", "launcher", "server", "kiosk", "tv")),
            ("Тип события", "event", ("", *MESSAGES)),
        )
        for index, (caption, name, values) in enumerate(definitions):
            row, column = divmod(index, 3)
            filters.columnconfigure(column, weight=2 if column == 0 else 1)
            ttk.Label(filters, text=caption).grid(row=row * 2, column=column, sticky="w")
            if values is None:
                field = ttk.Entry(filters, textvariable=self.filters[name], width=15)
            else:
                field = ttk.Combobox(filters, textvariable=self.filters[name], values=values, width=15)
                if name == "device":
                    self.device_filter = field
                else:
                    field.state(["readonly"])
            field.grid(row=row * 2 + 1, column=column, sticky="ew", padx=(0, 6), pady=(2, 5))
            field.bind("<Return>", lambda _: self.apply_filters())

        controls = ttk.Frame(self)
        controls.pack(fill="x", pady=(1, 5))
        ttk.Button(controls, text="Применить", command=self.apply_filters).pack(side="left")
        ttk.Button(controls, text="Сбросить", command=self.reset_filters).pack(side="left", padx=5)
        ttk.Button(controls, text="Экраны", command=self.show_devices).pack(side="left")
        ttk.Button(controls, text="Обновить", command=self.refresh).pack(side="right")

        listing = ttk.Frame(self)
        listing.pack(fill="both", expand=True)
        self.table = ttk.Treeview(listing, columns=("time", "source", "level", "message"), show="headings", selectmode="browse", height=5)
        for name, title, width in (
            ("time", "Время UTC", 141), ("source", "Источник", 73), ("level", "Уровень", 68), ("message", "Сообщение", 260),
        ):
            self.table.heading(name, text=title, anchor="w")
            self.table.column(name, width=width, minwidth=52, stretch=name == "message")
        self.table.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.table.yview)
        scroll.pack(side="right", fill="y")
        self.table.configure(yscrollcommand=scroll.set)
        self.table.bind("<Double-1>", self.open_selected)
        self.table.bind("<Return>", self.open_selected)
        self.table.bind("<<TreeviewSelect>>", lambda _: self.update_actions())

        actions = ttk.Frame(self)
        actions.pack(fill="x", pady=(7, 0))
        self.details_button = ttk.Button(actions, text="Открыть", command=self.open_selected)
        self.details_button.pack(side="left")
        self.all_button = ttk.Button(actions, command=lambda: self.export(self.section.get()))
        self.all_button.pack(side="left", padx=5)
        ttk.Button(actions, text="По текущему фильтру", command=lambda: self.export(self.section.get(), self.applied)).pack(side="left")
        self.next_button = ttk.Button(actions, text="›", width=2, command=lambda: self.move_page(1))
        self.next_button.pack(side="right")
        ttk.Label(actions, textvariable=self.position, style="Muted.TLabel").pack(side="right", padx=5)
        self.previous_button = ttk.Button(actions, text="‹", width=2, command=lambda: self.move_page(-1))
        self.previous_button.pack(side="right")
        ttk.Label(self, textvariable=self.status, wraplength=585, style="Muted.TLabel").pack(fill="x", pady=(5, 0))
        self.update_actions()

    def copy_summary(self):
        self.app.copy_diagnostics()
        self.status.set("Краткая сводка скопирована.")

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.status.set("Чтение локальных данных…")

        def loaded(data):
            self.busy = False
            self.data = data
            self.device_filter["values"] = ("", *(item["device"] for item in data["devices"]))
            span = data["log_range"]
            self.range.set("Сохранённые журналы · " + (
                f'{span["start"][:19]} — {span["end"][:19]} UTC' if span else "записей нет"
            ))
            self.apply_filters()

        def failed(_error):
            self.busy = False
            self.status.set("Не удалось прочитать диагностику. Повторите обновление.")

        self.app.background(lambda: overview(self.app.journal.directory), loaded, failed)

    def apply_filters(self):
        self.applied = clean_filters({key: value.get() for key, value in self.filters.items()})
        if self.data is None:
            self.refresh()
            return
        section = self.section.get()
        self.rows = filter_rows(self.data, section, self.applied)
        self.page = 0
        self.move_page(0)
        warning = "Часть данных недоступна · " + "; ".join(self.data["issues"]) if self.data["issues"] else ""
        self.status.set(f"Найдено: {len(self.rows)}" + (f" · {warning}" if warning else ""))

    def reset_filters(self):
        for field in self.filters.values():
            field.set("")
        self.apply_filters()

    def move_page(self, direction):
        self.page += direction
        reports = self.section.get() == "reports"
        self.table.heading("level", text="Случаев" if reports else "Уровень")
        self.table.delete(*self.table.get_children())
        start = self.page * PAGE_SIZE
        for index, entry in enumerate(self.rows[start:start + PAGE_SIZE], start):
            row = entry["latest"] if reports else entry
            message = row["message"] + (" · восстановлено" if reports and entry["recovered"] else "")
            self.table.insert("", "end", iid=str(index), values=(
                row["time"][:19].replace("T", " "), row["source"], entry["count"] if reports else row["level"], message,
            ))
        self.update_actions()

    def update_actions(self):
        total = max(1, (len(self.rows) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.position.set(f"{self.page + 1} / {total}")
        self.previous_button.state(["!disabled" if self.page else "disabled"])
        self.next_button.state(["!disabled" if self.page + 1 < total else "disabled"])
        self.details_button.state(["!disabled" if self.table.selection() else "disabled"])
        self.all_button["text"] = "Все отчёты" if self.section.get() == "reports" else "Все журналы"

    def open_selected(self, _event=None):
        selected = self.table.selection()
        if selected:
            row = self.rows[int(selected[0])]
            if self.section.get() == "reports":
                self.open_text("Отчёт об ошибке", report_text(row), row["id"])
            else:
                self.open_text("Сведения о записи", event_text(row))

    def show_devices(self):
        if self.data is None:
            self.refresh()
            return
        lines = [
            f'{item["screen"]} · {item["device"]}\nПоследнее сообщение UTC: {item["seen"]}\n'
            + ("Давно нет сообщений. " if item["stale"] else "")
            + item.get("context", "Текущий пост неизвестен")
            for item in self.data["devices"]
        ]
        note = "Сведения сообщают сами экраны. Работоспособность проверяется на устройстве."
        self.open_text("Экраны", f"{note}\n\n" + ("\n\n".join(lines) or "Экраны ещё не отправили сведения."))

    def open_text(self, title, content, report_id=None):
        popup = tk.Toplevel(self)
        popup.title(title)
        popup.geometry("675x440")
        popup.transient(self.winfo_toplevel())
        frame = ttk.Frame(popup, padding=12)
        frame.pack(fill="both", expand=True)
        buttons = ttk.Frame(frame)
        buttons.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(buttons, text="Копировать", command=lambda: self.app.copy(content)).pack(side="left")
        if report_id:
            ttk.Button(buttons, text="Скачать отчёт", command=lambda: self.export("report", report_id=report_id)).pack(side="left", padx=6)
        ttk.Button(buttons, text="Закрыть", command=popup.destroy).pack(side="right")
        text = tk.Text(frame, wrap="word", padx=9, pady=9)
        self.text_views.add(text)
        text.bind("<Destroy>", lambda _: self.text_views.discard(text))
        self.refresh_appearance()
        text.insert("1.0", content)
        text.configure(state="disabled")
        text.pack(side="left", fill="both", expand=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        scroll.pack(side="right", fill="y")
        text.configure(yscrollcommand=scroll.set)
        popup.bind("<Escape>", lambda _: popup.destroy())
        text.focus_set()

    def refresh_appearance(self):
        palette = self.app.palette
        for text in self.text_views:
            text.configure(font=(FONTS[palette["font"]], 10), background=palette["panel"],
                           foreground=palette["text"], selectbackground=palette["button"],
                           selectforeground=palette["on_button"], highlightcolor=palette["focus"],
                           highlightbackground=palette["border"])

    def export(self, section, filters=None, report_id=None):
        path = filedialog.asksaveasfilename(
            parent=self, title="Сохранить диагностику", defaultextension=".zip",
            filetypes=(("Архив ZIP", "*.zip"),), initialfile=f"kiosk-diagnostics-{section}.zip",
        )
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() != ".zip":
            self.status.set("Выберите имя файла с расширением .zip.")
            return
        self.status.set("Сбор диагностических данных…")

        def write():
            data = overview(self.app.journal.directory)
            if report_id and not any(report["id"] == report_id for report in data["reports"]):
                raise OSError("Report unavailable")
            temporary = None
            try:
                with export_zip(data, section, filters, report_id) as archive, NamedTemporaryFile(
                    prefix=".kiosk-diagnostics-", suffix=".tmp", dir=path.parent, delete=False,
                ) as target:
                    temporary = Path(target.name)
                    while chunk := archive.read(65536):
                        target.write(chunk)
                temporary.replace(path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return bool(data["issues"])

        def saved(partial):
            self.status.set("Архив сохранён. Некоторые данные недоступны, перечень в README.txt."
                            if partial else "Архив диагностики сохранён.")

        self.app.background(write, saved, lambda _: self.status.set("Выгрузка не сохранена. Проверьте папку, отчёт и свободное место."))
