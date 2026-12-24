import ctypes
from ctypes.wintypes import RECT
import os
import queue
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from backup_metadata import BUILD
from tools.backup_check import local, report

INK = "#162e44"
MUTED = "#415971"
ACCENT = "#1458b0"
OK = "#096456"
BAD = "#a33721"
BG = "#eef3f8"
WHITE = "#ffffff"


class Wizard:
    def __init__(self, root):
        self.root = root
        self.root.protocol("WM_DELETE_WINDOW", self.exit)
        self.root.report_callback_exception = self.unexpected
        area = RECT(0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0)
        usable = area.bottom - area.top - 65
        self.scale = min(1.5, max(1, root.winfo_fpixels("1i") / 96), usable / 597,
                         (area.right - area.left) / 850)
        self.width = self.px(790)
        height = self.px(597)
        root.geometry(f"{self.width}x{height}+{(area.right+area.left-self.width)//2}"
                      f"+{area.top+(usable-height)//2}")
        root.minsize(self.width, height)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        for name, bg, fg, hover in (("TButton", WHITE, INK, "#dce9f7"),
                                     ("Primary.TButton", ACCENT, WHITE, "#0a438c")):
            style.configure(name, font=self.font(14, True), foreground=fg, background=bg,
                            borderwidth=1, bordercolor="#c5d3e2", padding=(self.px(12), self.px(8)))
            style.map(name, background=[("disabled", "#dce5ee"), ("active", hover)],
                      foreground=[("disabled", "#617388")])
        style.configure("TCheckbutton", font=self.font(15), foreground=INK, background=WHITE)
        style.map("TCheckbutton", background=[("active", WHITE)])
        style.configure("TEntry", padding=self.px(6))
        style.configure("TCombobox", padding=self.px(5))
        self.directory = local.location()
        self.independent = tk.BooleanVar()
        self.answers = {}
        self.reader = None
        self.events = queue.Queue()
        self.busy = False
        self.worker = None
        self.finishing = False
        self.token = 0
        self.saved = None
        self.data = None
        self.step = 0
        self.sizes, self.paths, self.matches = {}, {}, {}
        self.root.bind("<Escape>", lambda event: self.exit())
        self.root.bind("<Return>", self.enter)
        self.root.bind("<Control-KeyPress>", self.shortcut)
        self.root.after(70, self.poll)
        self.welcome()

    def px(self, n):
        return round(n * self.scale)

    def font(self, size, bold=False):
        return ("Segoe UI", -self.px(size), "bold" if bold else "normal")

    def frame(self, parent, bg=WHITE, **args):
        return tk.Frame(parent, bg=bg, **args)

    def label(self, parent, text, size=15, color=INK, bold=False, wrap=700):
        return tk.Label(parent, text=text, font=self.font(size, bold), fg=color, bg=parent["bg"],
                        anchor="w", justify="left", wraplength=self.px(wrap), padx=0, pady=0)

    def button(self, parent, text, action, primary=False):
        return ttk.Button(parent, text=text, command=action, style="Primary.TButton" if primary else "TButton")

    def title(self):
        suffix = " …" if self.step == 2 and (self.busy or not self.sizes) else ""
        self.root.title(f"SCREEN AXIS  ·  Проверка копий  ·  {self.step}/5{suffix}")

    def start(self, step, title, caption):
        for widget in self.root.winfo_children():
            widget.destroy()
        self.step = step
        self.title()
        header = self.frame(self.root, INK, height=self.px(53))
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = "SCREEN AXIS    /    " + ("ЛАБОРАТОРИЯ" if BUILD["mode"] == "LAB" else "Резервные копии")
        self.label(header, brand, 16, WHITE, True).pack(side="left", padx=self.px(25))
        self.label(header, f"Шаг {step} из 5", 15, WHITE, True).pack(side="right", padx=self.px(25))
        track = self.frame(self.root, "#d4e0ed", height=self.px(4))
        track.pack(fill="x")
        self.frame(track, "#2285e3").place(relwidth=step/5, relheight=1)
        self.foot = self.frame(self.root, BG)
        self.foot.pack(side="bottom", fill="x", padx=self.px(24), pady=self.px(16))
        self.body = self.frame(self.root, BG)
        self.body.pack(fill="both", expand=True, padx=self.px(24))
        self.label(self.body, title, 25, INK, True).pack(fill="x", pady=(self.px(13), self.px(4)))
        self.label(self.body, caption, 15, MUTED, wrap=735).pack(fill="x", pady=(0, self.px(10)))
        self.primary = None

    def card(self):
        box = self.frame(self.body, padx=self.px(15), pady=self.px(11))
        box.pack(fill="x", pady=(0, self.px(8)))
        return box

    def action(self, text, fn):
        self.primary = self.button(self.foot, text, fn, True)
        self.primary.pack(side="right")

    def enter(self, event):
        if self.step == 2 and event.widget == self.path:
            self.typed()
        elif isinstance(event.widget, ttk.Button):
            event.widget.invoke()
        elif self.primary is not None:
            self.primary.invoke()
        return "break"

    def shortcut(self, event):
        if self.busy:
            return
        if self.step == 5 and event.keycode == 82 and self.retryable():
            self.choose()
            return "break"
        if self.step == 2:
            role = {65: "A", 87: "W", 77: "W"}.get(event.keycode)
            if role in self.active and event.widget != self.path:
                self.pick(role)
            elif event.keycode == 79:
                self.folder()
            elif event.keycode == 76:
                self.path.focus_set()
                self.path.select_range(0, "end")
            else:
                return
            return "break"

    def welcome(self):
        self.start(1, "Проверка без установки ключей",
                   "Мастер откроет копии Android и Windows .14 только в памяти. Сначала сверьте архив с отдельной карточкой владельца.")
        box = self.card()
        try:
            local.preflight(BUILD)
        except Exception:
            self.label(box, "Не удалось подтвердить комплект или среду", 18, BAD, True).pack(fill="x")
            self.label(box, "Проверьте Windows 10/11 x64 и .NET Framework 4.8+. Распакуйте весь проверенный архив "
                       "в пустую локальную папку без синхронизации. Не меняйте имена файлов.").pack(fill="x")
            self.action("Закрыть", self.exit)
            return
        self.label(box, "Комплект, Windows x64 и .NET проверены", 17, OK, True).pack(fill="x")
        now = datetime.now().astimezone().strftime("%d.%m.%Y   %H:%M   UTC%z")
        self.label(box, "Проверьте часы компьютера     " + now, 16).pack(fill="x", pady=self.px(7))
        self.destination = self.label(box, "", 14, MUTED)
        self.destination.pack(fill="x")
        self.button(box, "Выбрать папку отчётов…", self.change_directory).pack(anchor="w", pady=(self.px(6), 0))
        box = self.card()
        self.label(box, "Отключите сеть, удалённый доступ и запись экрана.").pack(fill="x")
        switch = ttk.Checkbutton(box, text="Это другой доверенный физический ПК без сети",
                                 variable=self.independent)
        switch.pack(anchor="w", pady=self.px(9))
        self.label(box, "На исходном ПК или при репетиции оставьте флажок пустым.", 14, MUTED).pack(fill="x")
        self.action("Дата верна  ·  Продолжить", self.choose)
        self.button(self.foot, "Отмена", self.exit).pack(side="left")
        self.writable()
        switch.focus_set()

    def writable(self):
        try:
            local.probe(self.directory)
        except (OSError, ValueError):
            self.destination.configure(text="Нет доступа к записи. Выберите другую локальную папку.", fg=BAD)
            self.primary.state(["disabled"])
            return False
        place = "рядом с программой" if self.directory == local.location() else short(self.directory)
        self.destination.configure(text="Отчёты TXT и JSON  ·  " + place, fg=MUTED)
        self.primary.state(["!disabled"])
        return True

    def change_directory(self):
        directory = filedialog.askdirectory(parent=self.root, mustexist=True, title="Локальная папка для отчётов")
        if directory:
            self.directory = Path(directory)
            if self.step == 1:
                self.writable()
            else:
                self.store()

    def retryable(self):
        return [r for r in report.ROLES if self.answers.get(r, {}).get("reason") not in ("OK", "LIMITED")]

    def choose(self):
        if self.step == 1 and not self.writable():
            return
        if self.step == 5 and not self.saved:
            messagebox.showwarning("Отчёт не сохранён", "Сначала сохраните результаты в доступную папку.")
            return
        self.active = self.retryable()
        self.reader = local.Reader(BUILD)
        self.sizes, self.paths, self.choices, self.boxes, self.matches = {}, {}, {}, {}, {}
        self.start(2, "Выберите папку или носитель",
                   "Поиск работает только внутри выбранной папки. Для разных носителей добавляйте копии по очереди. Можно проверить один файл.")
        row = self.frame(self.body, BG)
        row.pack(fill="x", pady=(0, self.px(9)))
        self.button(row, "Выбрать папку…", self.folder).pack(side="left")
        self.path = ttk.Entry(row, font=self.font(14))
        self.path.pack(side="left", fill="x", expand=True, padx=self.px(9))
        self.button(row, "Найти", self.typed).pack(side="right")
        for role, name in report.ROLES.items():
            box = self.card()
            if role not in self.active:
                self.label(box, name + "  ·  Результат сохранён, повторять не нужно", 16, OK, True).pack(fill="x")
                continue
            heading = self.label(box, f"{name}   /   {local.NAMES[role]}", 15, INK, True)
            heading.pack(fill="x", pady=(0, self.px(6)))
            self.button(box, "Файл…", lambda r=role: self.pick(r)).pack(side="right")
            self.button(box, "Убрать", lambda r=role: self.clear(r)).pack(side="right", padx=self.px(6))
            choice = ttk.Combobox(box, state="readonly", font=self.font(14))
            choice.pack(side="left", fill="x", expand=True)
            choice.bind("<<ComboboxSelected>>", lambda event, r=role: self.select(r))
            choice.set("Не выбрано")
            self.boxes[role] = (heading, choice)
        self.status = self.label(self.body, "Выберите папку, укажите путь или добавьте файл вручную.", 14, MUTED)
        self.status.pack(fill="x")
        self.action("Подтвердить выбор", self.check)
        self.primary.state(["disabled"])
        self.button(self.foot, "Отмена", self.exit).pack(side="left")
        self.path.focus_set()

    def typed(self):
        if self.busy:
            return
        path = Path(self.path.get().strip('"'))
        role = {".pfx": "W", ".p12": "A"}.get(path.suffix.lower())
        if role and role in self.active:
            self.load({role: path})
        elif not role:
            self.scan(path)
        else:
            self.status.configure(text="Эта копия уже проверена.", fg=MUTED)

    def folder(self):
        if not self.busy:
            value = filedialog.askdirectory(parent=self.root, mustexist=True, title="Где искать две копии?")
            if value:
                self.scan(Path(value))

    def pick(self, role):
        if self.busy:
            return
        value = filedialog.askopenfilename(parent=self.root, title=local.NAMES[role],
                                          filetypes=[(report.ROLES[role], "*" + Path(local.NAMES[role]).suffix)])
        if value:
            self.load({role: Path(value)})

    def async_run(self, fn, timeout=60):
        self.busy = True
        self.title()
        self.token += 1
        self.deadline = time.monotonic() + timeout
        token = self.token

        def send(name, data=None):
            self.events.put((token, name, data))

        def run():
            try:
                fn(send)
            except InterruptedError:
                send("cancel")
            except Exception:
                send("fail")

        self.worker = threading.Thread(target=run, daemon=True)
        self.worker.start()

    def poll(self):
        try:
            while not self.events.empty():
                token, name, value = self.events.get_nowait()
                if token == self.token:
                    self.receive(name, value)
            if self.busy and time.monotonic() > self.deadline:
                self.finish("ERROR")
            if self.step == 2 and not self.busy and self.reader.process and self.reader.process.poll() is not None:
                self.finish("CANCELLED")
        finally:
            self.root.after(70, self.poll)

    def scan(self, path):
        self.status.configure(text="Ищем файлы в выбранной папке…", fg=MUTED)
        self.primary.state(["disabled"])
        reader = self.reader
        def search(send):
            try:
                send("found", local.sources(path, self.active, reader.stopped))
            except (OSError, ValueError):
                send("invalid")
        self.async_run(search)

    def slots(self, role):
        self.answers.pop(role, None)
        self.paths.pop(role, None)
        self.sizes.pop(role, None)
        self.matches.pop(role, None)

    def clear(self, role):
        if self.busy:
            return
        self.slots(role)
        self.choices.pop(role, None)
        self.boxes[role][1].configure(values=[])
        self.boxes[role][1].set("Не выбрано")
        if self.reader.process:
            self.reader.drop(role)
        self.ready("Файл убран. Можно выбрать другой.")

    def select(self, role):
        if not self.busy and role in self.choices:
            index = self.boxes[role][1].current()
            if index >= 0:
                self.load({role: self.choices[role][index]})

    def ready(self, note):
        self.busy = False
        self.title()
        for role, (label, box) in self.boxes.items():
            state = f"{self.sizes[role]:,} байт в памяти" if role in self.sizes else local.NAMES[role]
            label.configure(text=report.ROLES[role] + "   /   " + state, fg=OK if role in self.sizes else INK)
            box.configure(state="readonly")
            if role in self.paths:
                box.set(str(self.paths[role]))
        self.primary.state(["!disabled" if self.sizes else "disabled"])
        self.primary.configure(text="Подтвердить обе копии" if len(self.sizes) == 2 else "Подтвердить одну копию")
        self.path.delete(0, "end")
        if self.sizes:
            self.primary.focus_set()
            note += " Файлы закрыты. Носитель с копией можно сменить через Windows."
        self.status.configure(text=note, fg=MUTED)

    def load(self, selected, note=""):
        self.status.configure(text="Читаем зашифрованные файлы в память…", fg=MUTED)
        self.primary.state(["disabled"])
        for role, path in selected.items():
            self.slots(role)
            if path not in self.choices.get(role, []):
                self.choices[role] = [path]
                self.boxes[role][1].configure(values=[str(path)])
            self.boxes[role][1].set(str(path))
        for _, box in self.boxes.values():
            box.configure(state="disabled")
        reader = self.reader
        def read(send):
            for role, path in selected.items():
                try:
                    send("loaded", (role, path, reader.load(role, path)))
                except (ValueError, OSError):
                    send("bad", role)
            send("ready", note)
        self.async_run(read)

    def check(self):
        if self.busy or not self.sizes:
            return
        try:
            local.probe(self.directory)
        except (OSError, ValueError):
            directory = filedialog.askdirectory(parent=self.root, mustexist=True, title="Выберите папку для отчёта")
            if directory:
                self.directory = Path(directory)
            self.status.configure(text="Повторно подтвердите выбор после смены папки отчётов.", fg=BAD)
            return
        roles = "".join(r for r in report.ROLES if r in self.sizes)
        self.start(3, "Один ввод для выбранных копий", "Введите пароль в открывшемся защищённом поле. "
                   "Окно ввода закроется через пять минут. Программа не запоминает пароль.")
        self.label(self.card(), "  +  ".join(report.ROLES[r] for r in roles), 17, INK, True).pack(fill="x")
        self.button(self.foot, "Отмена", self.exit).pack(side="left")
        reader = self.reader
        def run(send):
            reader.check(roles, send)
            send("done")
        self.async_run(run, 315)

    def receive(self, name, value):
        if name == "found":
            found, skipped = value
            note = "Часть папок недоступна. " if skipped else ""
            selected = {}
            for role, paths in found.items():
                if len(paths) == 1:
                    selected[role] = paths[0]
                elif paths:
                    self.clear_selection(role, paths)
                    note += f"{report.ROLES[role]} — выберите из списка. "
                elif role not in self.sizes:
                    note += f"{report.ROLES[role]} не найден. Добавьте вручную. "
            if selected:
                self.load(selected, note)
            else:
                self.ready(note)
        elif name == "invalid":
            self.ready("Нужна доступная локальная папка без ссылок и облачной синхронизации.")
        elif name == "loaded":
            role, self_path, (size, match) = value
            self.paths[role] = self_path
            self.sizes[role] = size
            self.matches[role] = match
        elif name == "bad":
            self.answers[value] = report.outcome(value, BUILD["pins"], code="INVALID")
            self.boxes[value][1].set("Недоступен или неверный формат")
        elif name == "ready":
            invalid = [report.ROLES[r] for r in self.active if self.answers.get(r, {}).get("reason") == "INVALID"]
            note = ", ".join(invalid) + " — выберите файл PKCS#12 меньше 4 МиБ. " if invalid else ""
            self.ready(note + value + "Сверьте выбор перед вводом.")
        elif name == "checking":
            self.deadline = time.monotonic() + 90
            self.start(4, "Проверяем копии в памяти", "Сравниваем сертификаты, открытые параметры ключей и суммы файлов.")
            self.cards = {}
            for r in report.ROLES:
                state = "Проверяем…" if r in self.sizes else self.answers.get(r, {}).get("result", report.UNKNOWN)
                self.cards[r] = self.label(self.card(), report.ROLES[r] + "  ·  " + state, 17, INK, True)
                self.cards[r].pack(fill="x")
            bar = ttk.Progressbar(self.body, mode="indeterminate")
            bar.pack(fill="x")
            bar.start()
            self.button(self.foot, "Отмена", self.exit).pack(side="left")
        elif name == "result":
            role, line = value
            try:
                answer = report.outcome(role, BUILD["pins"], self.sizes[role], line=line, match=self.matches[role])
            except ValueError:
                self.finish("ERROR")
                return
            self.answers[role] = answer
            self.cards[role].configure(text=report.ROLES[role] + "  ·  " + answer["result"])
        else:
            self.finish({"cancel": "CANCELLED", "fail": "ERROR", "done": ""}[name])

    def clear_selection(self, role, paths):
        self.slots(role)
        if self.reader.process:
            self.reader.drop(role)
        self.choices[role] = sorted(paths)
        box = self.boxes[role][1]
        box.configure(values=[str(p) for p in self.choices[role]])
        box.set(f"Выберите файл · найдено {len(paths)}")

    def finish(self, code):
        if self.finishing:
            return
        self.finishing = True
        self.busy = True
        self.token += 1
        self.start(4, "Закрываем файлы", "Дождитесь итога перед извлечением носителя.")
        self.deadline = float("inf")
        self.reader.close()
        self.finish_wait(code)

    def finish_wait(self, code):
        if self.worker and self.worker.is_alive():
            self.root.after(70, self.finish_wait, code)
            return
        self.finishing = self.busy = False
        for role in self.active:
            if role not in self.answers and (role in self.sizes or code):
                self.answers[role] = report.outcome(role, BUILD["pins"], self.sizes.get(role), code or "ERROR",
                                                    match=self.matches.get(role))
        self.data = report.document(BUILD, self.answers, self.independent.get(), code == "CANCELLED")
        self.saved = None
        self.store()

    def store(self):
        try:
            self.saved = report.save(local.local(self.directory), self.data)
        except (ValueError, OSError):
            if self.saved:
                self.directory = self.saved.parent
                messagebox.showwarning("Не удалось сохранить ещё раз", "Прежний отчёт доступен в исходной папке.")
                return
        self.start(5, "Итог  ·  " + self.data["overall"],
                   "Файлы закрыты. Носитель с копиями можно извлечь через Windows. "
                   "Восстановление и подписание не проверялись.")
        for name in ("android", "windows"):
            item = self.data[name]
            color = {report.YES: OK, report.NO: BAD}.get(item["result"], MUTED)
            box = self.card()
            self.label(box, item["role"] + "  ·  " + item["result"], 17, color, True).pack(fill="x")
            self.label(box, item["message"], 14).pack(fill="x", pady=(self.px(3), 0))
        box = self.card()
        if self.saved:
            self.label(box, "TXT и JSON сохранены  ·  " + short(self.saved.parent), 14, OK, True).pack(fill="x")
            self.label(box, self.saved.name, 14).pack(fill="x")
            for title, path in (("Открыть отчёт", self.saved), ("Открыть папку", self.saved.parent)):
                self.button(box, title, lambda p=path: self.open(p)).pack(side="left", padx=(0, 6), pady=(6, 0))
        else:
            self.label(box, "Нет доступа к записи. Выберите другую папку.", 15, BAD, True).pack(fill="x")
        self.button(box, "Сохранить в…", self.change_directory).pack(side="left", pady=(6, 0))
        self.action("Завершить", self.exit)
        if self.retryable():
            self.button(self.foot, "Выбрать снова  ·  " + " и ".join(report.ROLES[r] for r in self.retryable()),
                        self.choose).pack(side="left")
        self.primary.focus_set()

    def open(self, path):
        try:
            local.local(path, path != self.saved)
            os.startfile(path)
        except (OSError, ValueError):
            messagebox.showwarning("SCREEN AXIS", "Откройте сохранённый TXT в Блокноте.")

    def unexpected(self, *_):
        if self.reader:
            self.reader.close()
        messagebox.showerror("SCREEN AXIS", "Проверка прервана. Сверьте комплект и повторите запуск.")
        self.root.destroy()

    def exit(self):
        if self.step in (2, 3, 4):
            self.finish("CANCELLED")
            return
        if self.step == 5 and not self.saved and not messagebox.askyesno("Отчёт не сохранён", "Закрыть без сохранения?"):
            return
        self.root.destroy()


def short(path):
    value = str(path)
    return value if len(value) < 52 else value[:3] + "…" + value[-48:]


class Window(tk.Tk):
    def readprofile(self, baseName, className):
        return


if __name__ == "__main__":
    try:
        ctypes.windll.user32.SetProcessDPIAware()
        window = Window()
        Wizard(window)
        window.mainloop()
    except Exception:
        ctypes.windll.user32.MessageBoxW(None, "Не удалось запустить мастер. Проверьте комплект и Windows x64.",
                                        "SCREEN AXIS", 16)
        sys.exit(1)
