import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from kiosk.config import Config
from kiosk.core.branding import BRAND_ICON, PRODUCT_NAME


PHASES = {
    "preflight": "Проверка пакета и установки",
    "verify_payload": "Проверка файлов программы",
    "prepare_admin": "Предупреждаем админку и завершаем принятые сохранения",
    "stop_server": "Завершение текущих запросов и остановка сервера",
    "recovery_point": "Создание и проверка локальной точки восстановления",
    "external_copy": "Копирование точки восстановления на выбранный диск",
    "migrate": "Перенос и проверка данных",
    "validate": "Проверка новой версии на изолированном сервере",
    "activate": "Активация проверенной установки",
    "complete": "Обновление завершено",
    "import-legacy": "Перенос из прежней установки",
    "restore-copy": "Восстановление из внешней копии",
}
REASONS = {
    "invalid_credentials": f"Проверьте логин и пароль администратора {PRODUCT_NAME}.",
    "ambiguous_administrator": f"В этой базе не удалось однозначно определить администратора {PRODUCT_NAME}.",
    "damaged_package": "Файл пакета повреждён. Получите его заново.",
    "invalid_signature": "Подпись пакета не подтверждена.",
    "invalid_bundle_parts": "Состав обновления не распознан. Получите совместимый пакет.",
    "missing_bundle_dependency": "Не хватает совместимого компонента. Выберите полный пакет обновления.",
    "invalid_bundle_dependencies": "Компоненты нельзя установить в указанном порядке. Получите исправленный пакет.",
    "incompatible_display_pages": "Этим страницам нужна другая версия проигрывателя. Получите совместимый пакет.",
    "pages_required_by_client": "Предыдущие страницы несовместимы с обновлённым приложением. Установите новый совместимый пакет.",
    "page_selection_changed": "Выбранный файл или установка изменились. Проверьте и выберите пакет заново.",
    "invalid_page_selection": "Запись версии страниц повреждена. Проверьте папку store/pages.",
    "no_previous_pages": "Предыдущих страниц нет. Проверьте выбранное обновление.",
    "payload_identity_mismatch": "Версия компонента не совпадает с заявленной. Получите исправленный пакет.",
    "missing_or_large_signature_metadata": "Не удалось прочитать подпись или описание. Выберите подписанный пакет.",
    "untrusted_signing_key": "Установка не доверяет ключу этого выпуска.",
    "payload_hash_mismatch": "Содержимое пакета изменилось. Получите исходный подписанный файл.",
    "unsupported_source_release": "Выпуск не поддерживает установленную версию и схему данных.",
    "downgrade_or_same_version": "Выберите пакет с более новой версией.",
    "unknown_schema": "Формат данных не опознан. Нужен пакет с проверенным переходом.",
    "unknown_legacy_schema": "Формат базы исходной установки не опознан.",
    "source_schema_mismatch": "Версия схемы в базе не совпадает с версией установки.",
    "insufficient_disk_space": "Освободите место на диске и повторите проверку.",
    "windows_path_limit": "Windows не может обработать один из путей установки. Для обновления используйте установку в более короткой папке.",
    "external_path_limit": "Путь внешней копии слишком длинный. Выберите более короткий путь или продолжите с локальной копией.",
    "external_path_unavailable": "Папка внешней копии недоступна. Выберите другое место или продолжите с локальной копией.",
    "update_file_busy": "Один из файлов занят. Закройте использующую его программу и повторите проверку.",
    "FileNotFoundError": "Один из обязательных файлов отсутствует. Проверьте целостность установки.",
    "accepted_write_timeout": "Начатое сохранение ещё выполняется. Сервер продолжает работу. Дождитесь окончания и повторите обновление.",
    "editor_backup_failed": "Открытый редактор не смог сохранить копию в браузере. Проверьте вкладку и повторите обновление.",
    "editor_backup_timeout": "Открытый редактор не подтвердил сохранение копии. Проверьте вкладку и повторите обновление.",
    "maintenance_timeout": "Сервер не подтвердил подготовку к обновлению. Сервер не остановлен.",
    "chrome_profile_cannot_be_closed": "Не удалось закрыть управляемый Chrome. Проверьте окно браузера и повторите обновление.",
    "another_update_running": "В этой установке уже идёт обновление.",
    "migration_failed": "Перенос данных не пройден. Перед повтором выгрузите отчёт.",
    "missing_referenced_media": "В исходных данных отсутствует связанное медиа. Проверьте копию по отчёту.",
    "candidate_http_failed": "Новая версия не прошла проверку экрана или медиа.",
    "candidate_start_failed": "Новая версия не запустилась в изолированном режиме.",
    "candidate_launcher_failed": "Окно новой версии не прошло проверку. Старая установка сохранена.",
    "candidate_launcher_timeout": "Окно новой версии не подтвердило готовность. Старая установка сохранена.",
    "update_progress_unavailable": "Окно обновления недоступно. Повторите с локальной копией или выгрузите отчёт.",
    "interrupted": "Предыдущая операция прервалась. Лаунчер выбрал последнюю подтверждённую установку.",
    "cancelled_by_operator": "Операция отменена.",
    "PermissionError": "Проверьте доступ к папке установки и закройте программы, занявшие файлы.",
    "OSError": "Проверьте свободное место, доступ к папкам, файлам и сетевому порту.",
}


def describe(report):
    phase = PHASES.get(report.get("phase"), "Обновление")
    state = report.get("state")
    version = report.get("active", "")
    if state == "installed":
        text = f"{phase}. Активна версия {version}."
    elif state in ("cancelled", "restored", "failed"):
        cause = report.get("reason", "")
        text = f"{phase}. {REASONS.get(cause, 'Действие прервано. Проверьте отчёт обновления.')}"
        if version:
            text += f" Активна версия {version}."
        if cause:
            text += f" Код {cause}."
    else:
        text = phase + "…"
    if report.get("external_copy") == "verified":
        text += f" Внешняя копия проверена. Папка {report.get('external_folder', '')}."
    if report.get("external_copy") == "skipped_after_error":
        text += " Продолжено с проверенной локальной копией."
    if report.get("progress_ui") == "report_only":
        text += " Ход операции доступен в локальном отчёте обновления."
    return text


class Progress:
    def __init__(self, cancel_path):
        self.cancel_path = cancel_path
        self.root = tk.Tk()
        try:
            self.build()
        except tk.TclError:
            self.root.destroy()
            raise

    def build(self):
        self.root.title(f"{PRODUCT_NAME} · Установка обновления")
        self.icon = tk.PhotoImage(file=str(Config.RESOURCE_STATIC_DIR / BRAND_ICON))
        self.root.iconphoto(True, self.icon)
        self.root.minsize(510, 210)
        self.root.protocol("WM_DELETE_WINDOW", self.cancel)
        panel = ttk.Frame(self.root, padding=22)
        panel.pack(fill="both", expand=True)
        self.title = tk.StringVar(value="Подготовка обновления…")
        ttk.Label(panel, textvariable=self.title, wraplength=480).pack(anchor="w", pady=(0, 15))
        self.progress = ttk.Progressbar(panel, mode="indeterminate")
        self.progress.pack(fill="x", pady=(0, 18))
        self.progress.start(14)
        self.cancel_button = ttk.Button(panel, text="Отменить обновление", command=self.cancel)
        self.cancel_button.pack(anchor="e")
        self.root.focus_force()

    def cancel(self):
        if not self.cancel_button.instate(["disabled"]):
            self.cancel_path.touch(exist_ok=True)
            self.cancel_button.state(["disabled"])
            self.title.set("Отменяем в безопасной точке…")

    def update(self, report):
        self.title.set(describe(report))
        if report["phase"] in ("activate", "complete"):
            self.cancel_button.state(["disabled"])
        self.pump()

    def pump(self):
        self.root.update()

    def close(self):
        self.root.destroy()

    def copy_failed(self, previous, code):
        dialog = tk.Toplevel(self.root)
        dialog.title("Внешняя копия")
        dialog.transient(self.root)
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill="both", expand=True)
        message = ("Не удалось завершить внешнее копирование. Локальная точка восстановления уже проверена. "
                   f"Код {code}.")
        ttk.Label(frame, text=message, wraplength=500).pack(anchor="w", pady=(0, 16))
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        choice = []

        def accept(path):
            choice.append(path)
            dialog.destroy()

        def choose():
            path = filedialog.askdirectory(parent=dialog, mustexist=True)
            if path:
                accept(Path(path))

        def cancel():
            self.cancel()
            accept(None)

        ttk.Button(actions, text="Повторить", command=lambda: accept(previous)).pack(side="left")
        ttk.Button(actions, text="Другой диск…", command=choose).pack(side="left", padx=6)
        ttk.Button(actions, text="Продолжить с локальной копией", command=lambda: accept(None)).pack(side="left")
        ttk.Button(frame, text="Отменить обновление", command=cancel).pack(anchor="e", pady=(10, 0))
        dialog.protocol("WM_DELETE_WINDOW", cancel)
        dialog.grab_set()
        self.root.wait_window(dialog)
        return choice[0]
