"""Local setup and daily host controls for the portable Windows kit."""

import ctypes
import hashlib
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
import threading
import time
import tkinter as tk
from tkinter import filedialog, ttk
import webbrowser
import winreg

from . import site_setup as site


def _webview2_present():
    key = r'SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, key, access=winreg.KEY_READ | view) as runtime:
                    version, _ = winreg.QueryValueEx(runtime, 'pv')
                    if tuple(map(int, version.split('.'))) > (0, 0, 0, 0):
                        return True
            except (OSError, ValueError, AttributeError):
                continue
    return False


def home(installation):
    """Single Windows entry point for a local server or a display workstation."""
    window = tk.Tk()
    window.title('Kiosk')
    window.minsize(480, 250)
    body = ttk.Frame(window, padding=24)
    body.pack(fill='both', expand=True)
    language = tk.StringVar(value='ru')
    message = tk.StringVar()
    language_picker = ttk.Combobox(body, textvariable=language, values=('ru', 'en'), state='readonly', width=4)
    language_picker.pack(anchor='e')

    def tr(ru, en):
        return en if language.get() == 'en' else ru

    def launch(command, folder):
        try:
            subprocess.Popen(command, cwd=folder, creationflags=subprocess.CREATE_NO_WINDOW)
            message.set('')
        except OSError:
            message.set(tr('Не удалось открыть приложение. Распакуйте весь комплект.', 'Could not open the app. Extract the full package.'))

    caddy = installation / 'caddy' / 'caddy.exe'
    server = ttk.Button(body, command=lambda: launch(site.site_command('site-setup', '--caddy', caddy), installation))
    client_dir = installation / 'client'

    def open_client():
        if _webview2_present():
            launch([str(client_dir / 'KioskConnect.exe'), '--simple', '--shell',
                    str(client_dir / 'shell' / 'KioskOfflineDisplay.exe')], client_dir)
            dependency.pack_forget()
        else:
            message.set(tr('Для окна киоска нужен Microsoft WebView2 Runtime.', 'The kiosk needs Microsoft WebView2 Runtime.'))
            dependency.pack(anchor='w', pady=4)

    client = ttk.Button(body, command=open_client)
    dependency = ttk.Button(body, command=lambda: webbrowser.open('https://developer.microsoft.com/microsoft-edge/webview2/'))
    for item in (server, client):
        item.pack(fill='x', pady=6, ipady=7)
    ttk.Label(body, textvariable=message, wraplength=420).pack(anchor='w', pady=8)

    def translate(*_):
        server.configure(text=tr('Запустить сервер', 'Start server'))
        client.configure(text=tr('Подключить экран / открыть киоск', 'Connect a screen / open kiosk'))
        dependency.configure(text=tr('Открыть страницу Microsoft', 'Open Microsoft download page'))

    language_picker.bind('<<ComboboxSelected>>', translate)
    translate()
    window.mainloop()
    return 0


def wizard(initial_root, caddy):
    window = tk.Tk()
    window.title('Kiosk')
    window.minsize(580, 340)
    page = ttk.Frame(window, padding=18)
    page.pack(fill='both', expand=True)
    language = tk.StringVar(value='ru')
    folder = tk.StringVar(value=str(initial_root or Path(os.environ['LOCALAPPDATA']) / 'KioskMvpSite'))
    address = tk.StringVar()
    group = tk.StringVar(value='site-a')
    password = tk.StringVar()
    confirm = tk.StringVar()
    media = tk.StringVar()
    logon = tk.BooleanVar(value=True)
    account_publishing = tk.BooleanVar(value=False)
    status = tk.StringVar()
    texts = []
    controls = []
    advanced = []
    replies = SimpleQueue()
    working = False
    selected = None

    def tr(ru, en):
        return en if language.get() == 'en' else ru

    def widget(kind, row, labels, column=0, **kwargs):
        item = kind(page, **kwargs)
        item.grid(row=row, column=column, sticky='ew', pady=4, padx=(0, 6))
        texts.append((item, labels))
        return item

    def choose(variable):
        path = filedialog.askdirectory(parent=window)
        if path:
            variable.set(path)

    def entry(row, labels, value, **kwargs):
        label = widget(ttk.Label, row, labels)
        item = ttk.Entry(page, textvariable=value, width=52, **kwargs)
        item.grid(row=row, column=1, sticky='ew', pady=4)
        controls.append(item)
        if row in (1, 3, 6):
            advanced.extend((label, item))
        return item

    language_picker = ttk.Combobox(page, textvariable=language, values=('ru', 'en'), state='readonly', width=4)
    language_picker.grid(row=0, column=2, sticky='e')
    widget(ttk.Label, 0, ('Настройка сервера', 'Server setup'))
    entry(1, ('Папка сайта', 'Site folder'), folder)
    browse = widget(ttk.Button, 1, ('Выбрать', 'Browse'), 2, command=lambda: choose(folder))
    controls.append(browse)
    advanced.append(browse)
    widget(ttk.Label, 2, ('Адрес в локальной сети', 'Local network address'))
    adapter = ttk.Combobox(page, textvariable=address, state='readonly')
    adapter.grid(row=2, column=1, sticky='ew')

    def scan():
        try:
            addresses = [str(ip) for ip, network in site.attached_interfaces() if network.prefixlen < 31]
        except (OSError, ValueError, subprocess.SubprocessError):
            addresses = []
        adapter['values'] = addresses
        if address.get() not in addresses:
            address.set(addresses[0] if len(addresses) == 1 else '')

    controls.append(widget(ttk.Button, 2, ('Обновить', 'Scan again'), 2, command=scan))
    entry(3, ('Группа', 'Group'), group)
    entry(4, ('Пароль admin', 'Admin password'), password, show='*')
    entry(5, ('Повтор пароля', 'Repeat password'), confirm, show='*')
    entry(6, ('FFmpeg для MP4', 'FFmpeg for MP4'), media)
    browse = widget(ttk.Button, 6, ('Выбрать', 'Browse'), 2, command=lambda: choose(media))
    controls.append(browse)
    advanced.append(browse)
    startup_option = widget(ttk.Checkbutton, 7, ('Запускать при входе в Windows', 'Start at Windows sign-in'), 1, variable=logon)
    controls.append(startup_option)
    advanced.append(startup_option)
    account_option = widget(ttk.Checkbutton, 13,
                            ('Публикация после входа. Ключи хранит сервер.',
                             'Publish after signing in. The server holds the keys.'),
                            1, variable=account_publishing)
    controls.append(account_option)
    advanced.append(account_option)
    show_settings = tk.BooleanVar()

    def settings():
        for item in advanced:
            (item.grid if show_settings.get() else item.grid_remove)()

    controls.append(widget(ttk.Checkbutton, 10, ('Настройки', 'Settings'), 0,
                           variable=show_settings, command=settings))
    ttk.Label(page, textvariable=status, wraplength=560).grid(row=12, column=0, columnspan=3, sticky='w', pady=10)
    page.columnconfigure(1, weight=1)

    def lock(value):
        nonlocal working
        working = value
        for item in controls:
            item.state(['disabled'] if value else ['!disabled'])
        adapter.configure(state='disabled' if value else 'readonly')

    def start():
        nonlocal selected
        try:
            root = site.safe_local_path(folder.get())
        except (OSError, ValueError):
            status.set(tr('Выберите обычную локальную папку.', 'Choose an ordinary local folder.'))
            return
        if not root.exists() and (password.get() != confirm.get() or not 12 <= len(password.get()) <= 128):
            status.set(tr('Введите одинаковый пароль длиной 12–128 символов.', 'Enter matching passwords of 12–128 characters.'))
            return
        values = dict(address=address.get(), group=group.get().strip(), password=password.get(),
                      media_dir=media.get() or None, caddy=caddy,
                      account_publishing=account_publishing.get())
        startup = logon.get()
        password.set('')
        confirm.set('')
        selected = None
        lock(True)
        status.set(tr('Проверяем установку и запускаем HTTPS…', 'Checking the site and starting HTTPS…'))

        def worker():
            try:
                site.prepare_site(root, start_on_login=startup, **values)
                _, install = site.open_site(root)
                startup_failed = False
                try:
                    site.configure_logon(root, caddy)
                except (OSError, subprocess.SubprocessError):
                    startup_failed = True
                if not site.health(root, caddy):
                    process = subprocess.Popen(site.site_command('site-run', '--root', root, '--caddy', caddy),
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                    deadline = time.monotonic() + 120
                    while time.monotonic() < deadline:
                        if site.health(root, caddy):
                            break
                        if process.poll() is not None:
                            # A parallel start can already own the runtime lease.
                            deadline = min(deadline, time.monotonic() + 8)
                        time.sleep(1)
                    else:
                        raise RuntimeError('site_start_timeout')
                replies.put((root, install, startup_failed, None))
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                reason = str(error)
                replies.put((None, None, False, reason if reason.startswith('site_') and reason.isidentifier() else 'site_setup_failed'))

        threading.Thread(target=worker, daemon=False).start()

    def stop():
        if selected:
            if site.request_stop(selected[0]):
                status.set(tr('Запрошена остановка сервера.', 'Server stop requested.'))
            else:
                status.set(tr('Сервер уже остановлен или запущен другим способом.', 'The server is stopped or managed separately.'))

    def firewall():
        if not selected:
            return
        execute = ctypes.windll.shell32.ShellExecuteW
        execute.argtypes = [ctypes.c_void_p, *([ctypes.c_wchar_p] * 4), ctypes.c_int]
        execute.restype = ctypes.c_void_p
        try:
            command = site.firewall_command(selected[0], caddy)
        except (OSError, RuntimeError, ValueError):
            status.set(tr('Проверьте установку перед настройкой брандмауэра.', 'Check the installation before configuring the firewall.'))
            return
        result = execute(None, 'runas', command[0], subprocess.list2cmdline(command[1:]), None, 0)
        if not result or result <= 32:
            status.set(tr('Windows не подтвердила доступ из локальной сети.', 'Windows did not grant local network access.'))

    def public_files():
        if selected:
            os.startfile(str(selected[0] / 'public'))

    def workspace():
        if selected:
            webbrowser.open(selected[1]['maintenance_origin'])

    controls.append(widget(ttk.Button, 8, ('Настроить и запустить', 'Set up and start'), 1, command=start))
    actions = [widget(ttk.Button, 9, ('Сертификат и файлы подключения', 'Certificate and setup files'), command=public_files),
               widget(ttk.Button, 9, ('Разрешить доступ из сети', 'Allow local network access'), 1, command=firewall),
               widget(ttk.Button, 9, ('Остановить', 'Stop'), 2, command=stop),
               widget(ttk.Button, 11, ('Открыть управление', 'Open Maintenance'), 1, command=workspace)]

    def translate(*_):
        for item, labels in texts:
            item.configure(text=tr(*labels))

    def show_first_install_options(*_):
        try:
            existing = Path(folder.get()).is_dir()
        except OSError:
            existing = True
        if existing:
            startup_option.grid_remove()
            account_option.grid_remove()
        elif show_settings.get():
            startup_option.grid()
            account_option.grid()

    def results():
        nonlocal selected
        try:
            root, install, startup_failed, error = replies.get_nowait()
        except Empty:
            pass
        else:
            lock(False)
            if error:
                actions_text = {
                    'site_address_unavailable': tr('Выберите текущий адрес сервера и повторите.', 'Select a current server address and retry.'),
                    'site_port_occupied': tr('Порты 29543/29553 заняты. Проверьте другой запущенный сайт.', 'Ports 29543/29553 are busy. Check for another running site.'),
                    'site_media_tools_missing': tr('Укажите папку с ffmpeg.exe и ffprobe.exe или оставьте поле пустым.', 'Choose the folder with ffmpeg.exe and ffprobe.exe or clear this field.'),
                    'site_group_invalid': tr('Используйте латинские буквы, цифры, дефис или подчёркивание.', 'Use letters, digits, hyphens or underscores for the group.'),
                    'site_clock_unstable': tr('Синхронизируйте время Windows и повторите настройку.', 'Sync Windows time and try setup again.'),
                }
                status.set(actions_text.get(error, tr('Проверьте папку сайта и журнал logs/site-status.json.', 'Check the site folder and logs/site-status.json.')) + f' ({error})')
            else:
                selected = (root, install)
                ca = root / 'public' / 'root-ca.cer'
                fingerprint = hashlib.sha256(ca.read_bytes()).hexdigest() if ca.is_file() else install['ca_sha256']
                note = tr('HTTPS проверен. SHA-256 публичного CA', 'HTTPS verified. Public CA SHA-256')
                action = tr('Проверьте автозапуск Windows.', 'Check Windows startup.') if startup_failed else ''
                status.set(f'{note}\n{fingerprint}\n{action}')
        for item in actions:
            item.state(['!disabled'] if selected and not working else ['disabled'])
        window.after(100, results)

    language_picker.bind('<<ComboboxSelected>>', translate)
    folder.trace_add('write', show_first_install_options)
    show_settings.trace_add('write', lambda *_: window.after_idle(show_first_install_options))
    window.protocol('WM_DELETE_WINDOW', lambda: None if working else window.destroy())
    translate()
    settings()
    scan()
    results()
    window.mainloop()
    return 0
