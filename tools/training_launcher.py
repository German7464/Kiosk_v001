import argparse
import ctypes
import os
import threading
import time
import tkinter as tk
from queue import Empty, Queue
from tkinter import messagebox, ttk

from kiosk.updates.platform import Busy
from kiosk.updates.storage import UpdateError, require, write
from tools.training_station import PORT, SCREENS, TrainingStation, directory_for


TITLE = "SCREEN AXIS · Учебный стенд"
REASONS = {
    "browser_unavailable": "Установите Chrome или Microsoft Edge.",
    "browser_not_ready": "Браузер не открылся. Закройте только учебные окна и повторите запуск.",
    "player_not_ready": "Учебный экран не подтвердил запуск. Проверьте Chrome или Edge.",
    "display_unavailable": "Экран не отвечает. Сохраните черновик, закройте стенд и запустите снова.",
    "different_lab": "Данные относятся к другому комплекту. Вернитесь к предыдущей сборке.",
    "incomplete_station": "Подготовка была прервана. Сохраните папку стенда для диагностики.",
    "missing_registration": "Отсутствует регистрация экрана. Автоматическая замена запрещена.",
    "screen_offline": "Экран пока отключён. Он подключится после первой квитанции.",
    "lab_sign_in_failed": "Не удалось открыть управление. Проверьте доступ к учебной записи.",
}


def describe(error):
    if isinstance(error, Busy) or getattr(error, "winerror", None) in (10048, 10013):
        return "Стенд уже работает или порт занят. Вернитесь в ранее открытое окно."
    if isinstance(error, (UpdateError, TimeoutError)) and str(error) in REASONS:
        return REASONS[str(error)]
    return "Проверьте доступ к папке стенда и запуск под прежней учётной записью Windows."


def run_check(name, port):
    with TrainingStation(name, port=port, automatic=True, debug=True, standby=True) as desk:
        marker = desk.directory / "ready.json"
        stop, disconnect = (desk.directory / key for key in ("stop", "offline"))
        require(not stop.exists() and not disconnect.exists(), "stale_check")
        previous = None
        deadline = time.monotonic() + 3600
        try:
            admin = desk.open_management()
            while time.monotonic() < deadline and not stop.exists():
                require(not desk.error and admin.job.pids(), "display_unavailable")
                if disconnect.exists() and desk.main.address:
                    desk.main.stop()
                elif not disconnect.exists() and not desk.main.address:
                    desk.main.start(desk.host, desk.port)
                state = desk.status()
                state["screens"] = {key: state["screens"][label] for key, label in SCREENS.items()}
                state.update(pid=os.getpid(), ports={"admin": admin.port, **{
                    role: display.browser.port for role, display in desk.displays.copy().items()
                }}, offline=not desk.main.address)
                if desk.offline:
                    state["ports"]["standby"] = desk.offline.browser.port
                if state != previous:
                    write(marker, state)
                    previous = state
                time.sleep(0.5)
        finally:
            marker.unlink(missing_ok=True)
            stop.unlink(missing_ok=True)


class StationWindow:
    def __init__(self, root):
        self.root = root
        self.root.title(TITLE)
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.stop)
        self.responses = Queue()
        self.commands = Queue()
        self.closing = threading.Event()
        self.desk = None
        self.pending = False
        self.phone_ready = False
        frame = ttk.Frame(root, padding=22)
        frame.pack()
        ttk.Label(frame, text="Обучение", font=("Segoe UI", 18, "bold")).pack(anchor="w")
        self.status = ttk.Label(frame, text="Готовим два экрана и проверяем связь…", width=62, wraplength=430)
        self.status.pack(anchor="w", pady=10)
        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.pack(fill="x")
        self.progress.start()
        self.buttons = ttk.Frame(frame)
        self.open = ttk.Button(self.buttons, text="Открыть управление", command=lambda: self.request("admin"))
        self.open.pack(fill="x", ipady=6)
        ttk.Separator(self.buttons).pack(fill="x", pady=12)
        self.screens = {}
        row = ttk.Frame(self.buttons)
        row.pack(fill="x")
        for key, name in SCREENS.items():
            action = ttk.Button(row, text=name, command=lambda role=key: self.request(role))
            action.pack(side="left", fill="x", expand=True, ipady=4)
            self.screens[key] = action
        self.info = ttk.Label(self.buttons, wraplength=430, justify="left")
        self.info.pack(anchor="w", pady=10)
        self.phone = ttk.Button(self.buttons, text="Подключить Samsung по USB", command=self.connect_phone)
        self.phone.pack(fill="x", ipady=4)
        self.login = ttk.Button(self.buttons, text="Показать данные для входа на телефоне", command=self.reveal)
        self.login.pack(fill="x", ipady=4)
        self.finish = ttk.Button(frame, text="Завершить работу стенда", command=self.stop)
        self.finish.pack(side="bottom", fill="x", pady=(16, 0), ipady=4)
        self.thread = threading.Thread(target=self.worker, daemon=False)
        self.thread.start()
        self.root.after(100, self.poll)

    def worker(self):
        try:
            with TrainingStation("Owner", automatic=True, standby=True) as desk:
                self.responses.put(("ready", desk))
                phone = None
                try:
                    while not self.closing.is_set():
                        try:
                            role = self.commands.get(timeout=0.4)
                        except Empty:
                            continue
                        try:
                            if role == "phone":
                                from tools.training_phone import TrainingPhone

                                phone = phone or TrainingPhone(desk)
                                try:
                                    self.responses.put(("connected", phone.connect()))
                                except RuntimeError as error:
                                    self.responses.put(("failed", str(error)))
                            else:
                                desk.open_browser(role)
                                self.responses.put(("opened", None))
                        except Exception as error:
                            self.responses.put(("failed", describe(error)))
                finally:
                    if phone:
                        phone.close()
        except Exception as error:
            self.responses.put(("failed", describe(error)))

    def poll(self):
        if self.closing.is_set():
            if not self.thread.is_alive():
                self.root.destroy()
                return
        else:
            try:
                event, value = self.responses.get_nowait()
                self.pending = False
                if event == "ready":
                    self.desk = value
                    self.progress.stop()
                    self.progress.pack_forget()
                    self.buttons.pack(fill="x")
                    self.status.configure(text="В управлении нажмите «Обучение». Оставьте это окно открытым.")
                    self.request("admin")
                elif event in ("failed", "connected"):
                    if event == "connected":
                        self.phone_ready = True
                    self.progress.stop()
                    self.status.configure(text=value)
            except Empty:
                pass
            if self.desk:
                for role, button in self.screens.items():
                    enabled = (role in self.desk.displays or role == "gallery" and self.desk.offline is not None) and not self.pending
                    button.state(["!disabled" if enabled else "disabled"])
                self.open.state(["disabled" if self.pending else "!disabled"])
                self.phone.state(["disabled" if self.pending else "!disabled"])
                self.login.state(["!disabled" if self.phone_ready and not self.pending else "disabled"])
                if self.desk.error:
                    self.info.configure(text=REASONS[self.desk.error])
                elif "gallery" in self.desk.displays:
                    self.info.configure(text="Все экраны подключены. Нажмите имя экрана для просмотра.")
                else:
                    self.info.configure(text="«Галерея» показывает сохранённую афишу без связи и подключится после первой квитанции. "
                                             "«Архив» показывает отдельный материал.")
        self.root.after(200, self.poll)

    def request(self, role):
        if not self.pending:
            self.pending = True
            self.commands.put(role)

    def connect_phone(self):
        if messagebox.askokcancel(
            TITLE, "Подключите разблокированный Samsung по USB и не переключайте приложения до входа. "
            "Стенд установит отдельное приложение .training и подтвердит управление после сверки кода и слов.",
            parent=self.root,
        ):
            self.phone_ready = False
            self.status.configure(text="Подключаем телефон. Оставьте Samsung разблокированным…")
            self.request("phone")

    def reveal(self):
        if not self.phone_ready or self.pending:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Только для учебного стенда")
        dialog.transient(self.root)
        dialog.grab_set()
        frame = ttk.Frame(dialog, padding=20)
        frame.pack()
        ttk.Label(frame, text="Учебная запись · окно закроется через 45 секунд").pack()
        for field in ("username", "password"):
            ttk.Label(frame, text=self.desk.account[field], font=("Consolas", 14)).pack(pady=5)
        ttk.Button(frame, text="Скрыть", command=dialog.destroy).pack(fill="x")
        dialog.after(45000, dialog.destroy)

    def stop(self):
        if self.closing.is_set():
            return
        if self.desk and not messagebox.askokcancel(
            TITLE, "Закроются только учебные окна. Перед выходом сохраните черновик. Завершить?",
            parent=self.root,
        ):
            return
        self.closing.set()
        self.finish.state(["disabled"])
        self.buttons.pack_forget()
        self.status.configure(text="Останавливаем учебные экраны и сервер…")
        self.progress.pack(fill="x")
        self.progress.start()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check")
    parser.add_argument("--port", type=int, default=PORT)
    options = parser.parse_args()
    if options.check:
        run_check(options.check, options.port)
        return
    root = tk.Tk()
    root.withdraw()
    if ctypes.windll.shell32.IsUserAnAdmin():
        messagebox.showerror(TITLE, "Запустите стенд под обычным пользователем Windows, без повышения прав.",
                             parent=root)
        root.destroy()
        return
    if (directory_for("Owner") / "prepared.dpapi").exists() and not messagebox.askokcancel(
        TITLE, "Продолжить обучение с сохранёнными публикациями и экранами?", parent=root,
    ):
        root.destroy()
        return
    root.deiconify()
    StationWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
