"""Portable Tk control window for the existing native Windows Events client."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import admin as admin_ui
from . import inapp_publisher as publisher_ui
from .connect import Connection, confirmed_time, public_input
from .device_access import native_voucher
from .onboarding import join_qr_text
from .qr_pairing import pairing_url, qr_image
from .language import LocalizedText, load_language, save_language, windows_text


MESSAGES = {
    'saved': 'Состояние загружено. Для первого подключения введите адрес и публичные данные.',
    'pending': 'Ожидается решение администратора. Сверьте устройство и введите код в админке.',
    'rate_limited': 'Сервер ограничил частоту запросов. Повтор после паузы, без перезапуска сервера; сохранённые данные не изменены.',
    'approved': 'Подключение одобрено. Запустите Events с синхронизацией.',
    'cancelled': 'Операция остановлена. Сохранённые данные не удалены.',
    'denied': 'Администратор отказал. Данные сохранены; автоматического нового запроса нет.',
    'expired': 'Срок доступа истёк. Принятое содержимое сохранено; восстановите сопряжение с одобрением администратора.',
    'access_refused': 'Доступ отозван или заменён сервером. Принятое содержимое остаётся доступно; восстановите сопряжение.',
    'authority_expired': 'Срок доверия группы на сервере истёк. Администратор должен продлить доверие; принятое содержимое сохранено.',
    'time_required': 'Сверьте время UTC с независимым источником и нажмите «Подтвердить время».',
    'time_confirmed': 'Время явно подтверждено. Регистрация сохранена.',
    'network_unavailable': 'Сервер недоступен. Принятые Events можно открыть без сети.',
    'server_refused': 'Сервер отказал в операции. Сохранённые данные не удалены.',
    'operation_refused': 'Операция не выполнена: проверьте данные доверия и состояние доступа.',
    'display_unavailable': 'Окно показа не запустилось. Повторите запуск. Данные сохранены.',
    'no_content': 'Принятого содержимого пока нет. Нужна публикация и связь с сервером.',
    'synchronizing': 'Получение и проверка публикации. Готовность ещё не подтверждена.',
    'opening_display': 'Открываем окно показа…',
    'ready': 'Events открыты: нативное окно подтвердило готовность.',
    'connected': 'Events открыты; синхронизация и отправка подтверждений работают.',
    'display_closed': 'Нативный показ остановлен. Принятое содержимое сохранено.',
    'onboarding_wait': 'Сканируйте QR смартфоном администратора или введите показанный код.',
    'onboarding_peer_unavailable': 'Компонент подключения по коду недоступен. Можно открыть доверенный файл вручную.',
    'onboarding_tls_refused': 'Сервер не прошёл проверку имени и TLS. Проверьте адрес и повторите.',
    'onboarding_code_refused': 'Код или подтверждение не совпали. Начните новое подключение.',
    'onboarding_refused': 'Подключение не подтверждено. Проверьте выбранный сервер.',
    'onboarding_expired': 'Срок подключения истёк. Начните новое подключение.',
    'onboarding_slots_full': 'Все 100 номеров подключения заняты. Повторите после истечения одной из заявок.',
    'onboarding_cancelled': 'Подключение отменено.',
    'onboarding_status_pending': 'Ответ не получен. Нажмите «Подключить / продолжить», чтобы проверить тот же запрос.',
    'onboarding_joined': 'Подключение подтверждено.',
    'onboarding_restart_required': 'Срок запроса истёк, доступ не подтверждён. Можно проверить и начать новую настройку.',
}


class Window:
    locale = 'ru'
    simple = False

    def __init__(self, root, connection, *, events=None, simple=False):
        self.root, self.connection, self.events = root, connection, events
        self.simple = simple
        self.initial_search = simple
        self.inspected = False
        self.clock_required = False
        self.closing, self.saved, self.raw = False, False, None
        self.facts = {}
        self.file_payload = None
        self.maintenance_lookup = False
        self.maintenance_events = queue.Queue()
        self.join_actions = set()
        self.join_expires = 0
        self.after_join = None
        self.restart_join = False
        self.hints = []
        self.admin_session = None
        self.maintenance_session = None
        self.next_diagnostics = 0.0
        self.updating = False
        self.language_widgets = []
        self.locale = load_language(connection.root)
        os.environ['KIOSK_INTERFACE_LANGUAGE'] = self.locale
        root.title(self._text('Kiosk — подключение Windows'))
        width, height = (720, 680) if simple else (900, 850)
        root.geometry(f'{width}x{min(height, root.winfo_screenheight() - 100)}')
        root.minsize(*(600, 450) if simple else (780, 550))
        wrap = width - 75
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.address = tk.StringVar()
        self.digest = tk.StringVar()
        self.file_name = tk.StringVar()
        self.confirmed = tk.BooleanVar()
        self.clock_checked = tk.BooleanVar()
        self.clock = tk.StringVar(value=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        self.mode = tk.StringVar(value='tv')
        self.status = LocalizedText(self._text, 'Проверяем сохранённое подключение.' if simple else
                                    'Введите адрес и публичные данные от доверенного администратора.')
        self.code = tk.StringVar(value='—')
        self.details = LocalizedText(self._text, 'Публичные данные ещё не проверены.')
        canvas = tk.Canvas(root, highlightthickness=0)
        scrollbar = ttk.Scrollbar(root, orient='vertical', command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        box = ttk.Frame(canvas, padding=16)
        content = canvas.create_window((0, 0), window=box, anchor='nw')
        box.bind('<Configure>', lambda event: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda event: canvas.itemconfigure(content, width=event.width))
        root.bind('<MouseWheel>', lambda event: canvas.yview_scroll(-int(event.delta / 120), 'units'))
        language_bar = ttk.Frame(box)
        language_bar.pack(fill='x', pady=(0, 6))
        self._widget(ttk.Button, language_bar, text='Русский', command=lambda: self._set_language('ru')).pack(side='left')
        self._widget(ttk.Button, language_bar, text='English', command=lambda: self._set_language('en')).pack(side='left', padx=6)
        title = 'Экран Kiosk' if simple else 'Подключение к серверу Events'
        self._widget(ttk.Label, box, text=title, font=('Segoe UI', 16)).pack(anchor='w')
        display_slot = ttk.Frame(box)
        self.status_label = self._widget(ttk.Label, box, textvariable=self.status.variable, wraplength=wrap,
                                         justify='left', font=('Segoe UI', 10))
        if simple:
            self.status_label.pack(anchor='w', pady=7)
            display_slot.pack(fill='x')
        self.display_panel = ttk.Frame(display_slot)
        connection_slot = ttk.Frame(box)
        connection_slot.pack(fill='x')
        self.connection_panel = ttk.Frame(connection_slot)
        self.connection_panel.pack(fill='x')
        row = ttk.Frame(self.connection_panel); row.pack(fill='x', pady=5)
        self.search_button = self._widget(ttk.Button, row, text='Найти сервер' if simple else 'Найти сервер в LAN', command=self.search)
        self.select_button = self._widget(ttk.Button, row, text='Выбрать адрес', command=self.select)
        if not simple:
            self.search_button.pack(side='left')
            self.select_button.pack(side='left', padx=8)
            self._widget(ttk.Label, self.connection_panel,
                         text='Результаты не проверены: выбор заполняет только адрес.', wraplength=wrap).pack(anchor='w')
        self.join_button = self._widget(ttk.Button, row, text='Подключить экран' if simple else 'Подключить по QR или коду', command=self.onboard)
        self.has_onboarding = self.connection.onboarding_peer.is_file()
        if self.has_onboarding:
            self.join_button.pack(side='left', padx=0 if simple else 8)
        if simple:
            self.search_button.pack(side='left', padx=8)
        self.results_slot = ttk.Frame(self.connection_panel)
        self.results_slot.pack(fill='x')
        self.results = tk.Listbox(self.results_slot, height=3, exportselection=False)
        if not simple:
            self.results.pack(fill='x')
        self._widget(ttk.Label, self.connection_panel, text='HTTPS-адрес сервера с портом').pack(anchor='w', pady=(10, 0))
        self.address_entry = ttk.Entry(self.connection_panel, textvariable=self.address)
        self.address_entry.pack(fill='x')
        self.advanced = tk.BooleanVar(value=not simple or not self.has_onboarding)
        if simple:
            self._widget(ttk.Checkbutton, box, text='Дополнительные настройки', variable=self.advanced,
                         command=self._render_simple).pack(anchor='w', pady=(8, 0))
        self.advanced_slot = ttk.Frame(box)
        self.advanced_slot.pack(fill='x')
        self.advanced_panel = ttk.Frame(self.advanced_slot)
        if not simple:
            self.advanced_panel.pack(fill='x')
        self._widget(ttk.Label, self.advanced_panel, text='Публичный bootstrap из уже доверенного канала: файл или вставка').pack(anchor='w', pady=(8, 0))
        self.public = tk.Text(self.advanced_panel, height=3, wrap='word')
        self.public.pack(fill='x')
        self._widget(ttk.Label, self.advanced_panel, text='Или путь к полученному публичному файлу bootstrap').pack(anchor='w')
        self.file_entry = ttk.Entry(self.advanced_panel, textvariable=self.file_name)
        self.file_entry.pack(fill='x')
        row = ttk.Frame(self.advanced_panel); row.pack(fill='x', pady=5)
        self.load_button = self._widget(ttk.Button, row, text='Открыть публичный файл', command=self.load)
        self.load_button.pack(side='left')
        self.review_button = self._widget(ttk.Button, row, text='Проверить данные', command=self.review)
        self.review_button.pack(side='left', padx=8)
        self._widget(ttk.Label, self.advanced_panel, textvariable=self.details.variable, wraplength=wrap, justify='left').pack(anchor='w', pady=5)
        self._widget(ttk.Label, self.advanced_panel, text='SHA256 из независимого доверенного источника').pack(anchor='w')
        self.digest_entry = ttk.Entry(self.advanced_panel, textvariable=self.digest); self.digest_entry.pack(fill='x')
        self.confirm_box = self._widget(ttk.Checkbutton, self.advanced_panel, text='Сверены адрес, группа, сервер, ключ и независимый SHA256', variable=self.confirmed)
        self.confirm_box.pack(anchor='w')
        clock_slot = ttk.Frame(box); clock_slot.pack(fill='x')
        self.clock_panel = ttk.Frame(clock_slot)
        if not simple:
            self.clock_panel.pack(fill='x')
        self._widget(ttk.Label, self.clock_panel, text='Независимо проверенное время UTC (например 2026-11-06T00:00:00Z)').pack(anchor='w', pady=(6, 0))
        self.clock_entry = ttk.Entry(self.clock_panel, textvariable=self.clock); self.clock_entry.pack(fill='x')
        self.clock_box = self._widget(ttk.Checkbutton, self.clock_panel, text='Время проверено независимо; разрешаю явное подтверждение', variable=self.clock_checked)
        self.clock_box.pack(anchor='w')
        row = ttk.Frame(box); row.pack(fill='x', pady=6)
        self.enroll_button = self._widget(ttk.Button, self.advanced_panel if simple else row,
                                          text='Подключить / продолжить', command=self.enroll)
        if simple:
            self.enroll_button.pack(anchor='w', pady=4)
        else:
            self.enroll_button.pack(side='left')
        self.time_button = self._widget(ttk.Button, self.clock_panel if simple else row, text='Подтвердить время', command=self.time)
        if simple:
            self.time_button.pack(anchor='w', pady=4)
        else:
            self.time_button.pack(side='left', padx=6)
        self.recover_button = self._widget(ttk.Button, row, text='Восстановить сопряжение', command=self.recover,
                                        state='disabled')
        self.resume_button = self._widget(ttk.Button, row, text='Продолжить подключение', command=self.enroll)
        self.admin_button = self._widget(ttk.Button, self.advanced_panel if simple else row,
                                         text='Администрирование', command=self.admin)
        self.maintenance_button = self._widget(ttk.Button, self.display_panel if simple else row,
                                               text='Рабочая область' if simple else 'Публикация страниц', command=self.maintenance)
        if simple:
            self.admin_button.pack(anchor='w')
        else:
            self.recover_button.pack(side='left', padx=6)
            self.admin_button.pack(side='left')
            self.maintenance_button.pack(side='left', padx=(8, 0))
        pairing_slot = ttk.Frame(box); pairing_slot.pack(fill='x')
        self.pairing_panel = ttk.Frame(pairing_slot)
        if not simple:
            self.pairing_panel.pack(fill='x')
        self.pairing_offer = ttk.Frame(self.pairing_panel)
        self.pairing_offer.pack(fill='x')
        self._widget(ttk.Label, self.pairing_offer, text='Код подключения' if simple else
                     'Код сопряжения (действует не более 10 минут)').pack(anchor='w')
        self._widget(ttk.Label, self.pairing_offer, textvariable=self.code, font=('Consolas', 22, 'bold')).pack(anchor='w')
        if not simple:
            self._widget(ttk.Label, self.pairing_offer, text='QR для сопряжения со смартфона (тот же код, генерируется локально)').pack(anchor='w')
        self.qr_label = ttk.Label(self.pairing_offer, anchor='w')
        self.clear_qr()
        self.qr_label.pack(anchor='w')
        choices = ttk.Frame(self.pairing_panel)
        if self.has_onboarding and not simple:
            choices.pack(fill='x', pady=4)
        self.join_choices = choices
        self.join_buttons = {}
        for choice, caption in (('login', 'Войти'), ('kiosk', 'KIOSK'), ('tv', 'TV')):
            button = self._widget(ttk.Button, choices, text=caption,
                                command=lambda value=choice: self.finish_onboarding(value), state='disabled')
            self.join_buttons[choice] = button
            button.pack(side='left', padx=(0, 6))
        row = ttk.Frame(self.display_panel if simple else box); row.pack(fill='x', pady=8)
        self.mode_box = ttk.Combobox(row, textvariable=self.mode, values=('tv', 'kiosk'), width=9, state='readonly')
        self.mode_box.pack(side='left')
        self.run_button = self._widget(ttk.Button, row, text='Открыть экран' if simple else 'Запустить с синхронизацией', command=lambda: self.run(True))
        self.run_button.pack(side='left', padx=7)
        self.offline_button = self._widget(ttk.Button, row, text='Открыть сохранённое без сети', command=lambda: self.run(False))
        if simple:
            self.maintenance_button.pack(anchor='w', pady=(0, 5))
        else:
            self.offline_button.pack(side='left')
        self.cancel_button = self._widget(ttk.Button, box if simple else row, text='Остановить / назад', command=self.cancel)
        if simple:
            self.cancel_button.pack(anchor='w', pady=4)
        else:
            self.cancel_button.pack(side='left', padx=7)
            self.status_label.pack(anchor='w', pady=7)
            self._widget(ttk.Label, box, text='Поиск LAN — только подсказка. Доверие и сопряжение проверяются отдельно.', wraplength=wrap).pack(anchor='w')
        self.update_button = self._widget(ttk.Button, self.advanced_panel if simple else box, text='Обновление из файла', command=self.update_from_file)
        self.update_button.pack(anchor='w', pady=(6, 0))
        self.editables = [self.address_entry, self.public, self.file_entry, self.load_button, self.review_button,
                          self.digest_entry, self.confirm_box, self.clock_entry, self.clock_box,
                          self.enroll_button, self.time_button, self.recover_button, self.run_button,
                          self.offline_button,
                          self.search_button, self.select_button, self.results, self.update_button]
        self._refresh_language()
        if simple:
            self._render_simple(busy=True)
        connection.start('inspect')
        root.after(100, self.tick)

    def _widget(self, factory, parent, **options):
        label = options.get('text')
        widget = factory(parent, **options)
        if label:
            self.language_widgets.append((widget, label))
        return widget

    def _text(self, value):
        return windows_text(self.locale, value)

    def _refresh_language(self):
        self.root.title(self._text('Kiosk — подключение Windows'))
        for widget, label in self.language_widgets:
            widget.configure(text=self._text(label))
        self.status.retranslate()
        self.details.retranslate()
        if self.qr_photo is None:
            self.clear_qr()

    def _render_simple(self, *, busy=None):
        """Keep connection, playback and recovery accessible without showing every control."""
        if busy is None:
            busy = self.connection.busy or self.updating

        def display(widget, visible, **options):
            packed = widget.winfo_manager() == 'pack'
            if visible and not packed:
                widget.pack(**options)
            elif packed and not visible:
                widget.pack_forget()

        advanced = self.advanced.get()
        approved = self.facts.get('approved')
        cached = bool(self.facts.get('content'))
        display(self.display_panel, self.saved and (approved or cached), fill='x')
        display(self.connection_panel, not self.saved or advanced, fill='x')
        choose = bool(self.hints and (len(self.hints) > 1 or self.address.get() != self.hints[0]['origin']))
        display(self.results, choose, fill='x')
        display(self.select_button, choose, side='left')
        display(self.advanced_panel, advanced, fill='x')
        display(self.clock_panel, advanced or self.clock_required, fill='x')
        display(self.pairing_panel, self.code.get() != '—' or bool(self.join_actions), fill='x')
        display(self.pairing_offer, self.code.get() != '—', fill='x')
        display(self.join_choices, bool(self.join_actions), fill='x', pady=4)
        display(self.recover_button, self.restart_join or self.facts.get('recovery') in ('expired', 'revoked_or_replaced'),
                side='left', padx=6)
        display(self.resume_button, self.saved and not approved and not self.restart_join, side='left')
        self.resume_button.configure(state='disabled' if busy else 'normal')
        display(self.offline_button, cached, side='left')
        display(self.cancel_button, busy or bool(self.join_actions), anchor='w', pady=4)
        self.maintenance_button.configure(state='normal' if self.saved else 'disabled')

    def _set_language(self, language):
        if self.locale == language:
            return
        if not save_language(self.connection.root, language):
            self.status.set('Не удалось сохранить язык. Проверьте доступ к папке приложения.')
            return
        self.locale = language
        os.environ['KIOSK_INTERFACE_LANGUAGE'] = language
        self._refresh_language()

    def search(self):
        if self.saved or self.connection.busy:
            return
        self.hints = []
        self.results.delete(0, 'end')
        if self.connection.start('discover'):
            self.status.set('Поиск до 3 секунд. Можно остановить; ручной адрес доступен после поиска.')

    def select(self):
        if self.saved or self.connection.busy:
            return
        selected = self.results.curselection()
        if not selected or selected[0] >= len(self.hints):
            self.status.set('Выберите строку или введите адрес вручную.')
            return
        self._fill_address(self.hints[selected[0]]['origin'])

    def _fill_address(self, address):
        self.address.set(address)
        self.confirmed.set(False)
        self.raw = None
        self.details.set('Адрес выбран из непроверенной подсказки. Сверьте независимые публичные данные.')
        if self.simple and self.has_onboarding:
            self.status.set('Адрес найден. Нажмите «Подключить экран».')
        else:
            self.status.set('Заполнен только адрес. Подключение не начато; нужны независимые данные доверия.')

    def onboard(self):
        if self.saved or self.connection.busy:
            return
        from .delivery_authority import origin
        address = self.address.get().strip()
        try:
            origin(address)
        except ValueError:
            self.status.set('Выберите сервер в локальной сети или укажите точный HTTPS-адрес с портом.')
            return
        label = re.sub(r'[^A-Za-z0-9 ._-]', '-', platform.node())[:48].strip() or 'Windows'
        self.join_actions.clear()
        if self.connection.start('onboard', address=address, label=label):
            self.status.set('Готовим одноразовый код подключения.')

    def finish_onboarding(self, choice):
        if choice not in self.join_actions or self.join_expires <= time.time():
            return
        if self.connection.start('onboard_finish', choice=choice):
            self.join_actions.clear()
            self.status.set('Сохраняем подтверждённое подключение.')

    def _public_bytes(self):
        displayed = self.public.get('1.0', 'end-1c')
        if self.file_payload is not None and displayed == self.file_payload[1]:
            return self.file_payload[0]
        return displayed.encode('utf-8')

    def load(self):
        name = self.file_name.get().strip() or filedialog.askopenfilename(
            parent=self.root, title='Выберите публичный bootstrap',
            filetypes=(('JSON', '*.json'), ('Все файлы', '*.*')))
        if not name:
            return
        try:
            with open(name, 'rb') as stream:
                raw = stream.read(16385)
            if not 1 <= len(raw) <= 16384:
                raise ValueError()
            decoded = raw.decode('utf-8')
            self.file_name.set(name)
            self.public.delete('1.0', 'end')
            self.public.insert('1.0', decoded)
            self.file_payload = raw, self.public.get('1.0', 'end-1c')
            self.review()
        except (OSError, ValueError):
            self.file_payload = self.raw = None
            self.confirmed.set(False)
            self.status.set('Не удалось прочитать публичный файл (предел 16 КиБ).')

    def review(self):
        try:
            raw = self._public_bytes()
            value = public_input(raw, self.address.get().strip())
            self.raw = raw
            self.confirmed.set(False)
            expiry = datetime.fromtimestamp(value['expires_at'], timezone.utc).isoformat()
            self.details.set(f"Адрес: {value['origin']}\nГруппа: {value['group_id']}\nСервер: {value['server_id']}\nКлюч: {value['group_key_id']}\nBootstrap действует до {expiry}")
            self.status.set('Сверьте эти данные и SHA256 через независимый доверенный канал.')
            return True
        except Exception:
            self.raw = None
            self.confirmed.set(False)
            self.status.set('Проверьте точный HTTPS-адрес, формат и срок bootstrap. Адрес должен совпадать.')
            return False

    def enroll(self):
        try:
            if self.saved:
                self.connection.start('enroll')
                return
            raw = self._public_bytes()
            public_input(raw, self.address.get().strip(), confirmation=self.digest.get().strip(), confirmed=self.confirmed.get())
            utc = confirmed_time(self.clock.get(), self.clock_checked.get())
            self.connection.start('enroll', raw=raw, address=self.address.get().strip(),
                                  digest=self.digest.get().strip(), confirmed=self.confirmed.get(), utc=utc)
        except Exception:
            self.status.set('Подключение не начато: нужны совпадающий адрес, действующий bootstrap, независимый SHA256 и подтверждённое UTC-время.')

    def time(self):
        try:
            self.connection.start('time', utc=confirmed_time(self.clock.get(), self.clock_checked.get()))
        except Exception:
            self.status.set(MESSAGES['time_required'])

    def recover(self):
        if not self.saved or self.connection.busy:
            return
        if self.restart_join:
            if messagebox.askyesno('Новая настройка',
                                   'Проверить и закрыть истёкший запрос, чтобы начать новую настройку?',
                                   parent=self.root):
                self.connection.start('onboard_discard')
            return
        self.connection.start('recover')
        self.status.set('Запрошено повторное одобрение того же устройства. Принятое содержимое сохранено.')

    def admin(self):
        # Only the origin from the already verified saved anchor is accepted. The
        # native window renders the ordinary server admin pages in an isolated
        # WebView2 profile; this UI never sees or supplies the admin password.
        origin = self.facts.get('origin') if self.saved else ''
        if not origin:
            self.status.set(admin_ui.MESSAGES['admin_origin_required'])
            return
        if self.admin_session is None:
            self.admin_session = admin_ui.AdminSession(self.connection.shell, self.connection.root)
        try:
            self.admin_session.open(origin)
        except admin_ui.AdminError as error:
            self.status.set(admin_ui.MESSAGES.get(str(error), admin_ui.MESSAGES['admin_unavailable']))
            return
        self.status.set('Открыто встроенное администрирование с отдельным профилем. Пароль вводится только в серверной форме.')

    def maintenance(self, *, login_ticket=None):
        if self.maintenance_session is None:
            self.maintenance_session = publisher_ui.MaintenanceSession(
                self.connection.shell, self.connection.root)
        if not (self.connection.root / 'private' / 'native.dpapi').is_file():
            self._open_maintenance(None)
            return
        if self.maintenance_lookup or self.maintenance_session.running:
            self.status.set(publisher_ui.MESSAGES['maintenance_already_open'])
            return
        self.maintenance_lookup = True
        self.status.set('Проверяем доступ с устройства.')
        threading.Thread(target=self._lookup_maintenance_access, args=(login_ticket,), daemon=True).start()

    def _lookup_maintenance_access(self, login_ticket=None):
        # The short-lived voucher travels only through this private queue and
        # the native subprocess pipe. The diagnostics queue never sees it.
        try:
            self.maintenance_events.put((None, native_voucher(self.connection.root, login_ticket=login_ticket)))
        except publisher_ui.MaintenanceError as error:
            self.maintenance_events.put((str(error), None))
        except (OSError, ValueError):
            self.maintenance_events.put(('device_access_unavailable', None))

    def _finish_maintenance_access(self):
        try:
            error, access = self.maintenance_events.get_nowait()
        except queue.Empty:
            return
        self.maintenance_lookup = False
        if self.closing:
            return
        if error == 'time_required':
            self.connection.emit(error, operation='maintenance')
        elif error:
            self.status.set(publisher_ui.MESSAGES.get(error, publisher_ui.MESSAGES['maintenance_unavailable']))
        else:
            self._open_maintenance(access)

    def _open_maintenance(self, access):
        options = {}
        try:
            from .delivery_authority import PrivateState
            from .windows_diagnostics import open_queue

            private = self.connection.root / 'private'
            diagnostics = open_queue(private, PrivateState(private).data, self.connection.shell)
            if diagnostics is not None:
                options['diagnostic_store'] = diagnostics.directory
        except (OSError, ValueError):
            pass
        try:
            if access is None:
                self.maintenance_session.open(**options)
            else:
                self.maintenance_session.open(device_access=access, **options)
        except publisher_ui.MaintenanceError as error:
            self.status.set(publisher_ui.MESSAGES.get(str(error), publisher_ui.MESSAGES['maintenance_unavailable']))
            return
        self.status.set('Открыто обслуживание страниц с отдельным профилем. Проверка и публикация выполняются только локально.')

    def show_qr(self, origin, code):
        # Locally renders the coordinator pairing contract for the trusted saved origin.
        try:
            from PIL import ImageTk
            if not origin or not code or len(code) != 8:
                self.clear_qr()
                return
            photo = ImageTk.PhotoImage(qr_image(pairing_url(origin, code)), master=self.root)
            self.qr_label.configure(image=photo, text='')
            self.qr_photo = photo  # Keep a reference so Tk does not garbage-collect it.
        except Exception:
            self.clear_qr()

    def show_join_qr(self, code, request_id):
        try:
            from PIL import ImageTk
            self.qr_photo = ImageTk.PhotoImage(qr_image(join_qr_text(code, request_id)), master=self.root)
            self.qr_label.configure(image=self.qr_photo, text='')
        except Exception:
            self.clear_qr()

    def clear_qr(self):
        self.qr_photo = None
        self.qr_label.configure(image='', text=self._text('QR появится после запроса сопряжения.'))

    def run(self, online):
        self.connection.start('display', mode=self.mode.get(), online=online)

    def cancel(self):
        self.join_actions.clear()
        self.after_join = None
        self.connection.cancel()
        self.status.set('Остановка текущей операции; ожидание завершения ограниченного запроса…')

    def update_from_file(self):
        from . import updater

        if self.updating or self.connection.busy:
            return
        if self.admin_session is not None and self.admin_session.poll() is None:
            messagebox.showinfo('Обновление', 'Закройте окно администрирования перед обновлением.', parent=self.root)
            return
        package = filedialog.askdirectory(parent=self.root, title='Выберите папку подписанного пакета обновления')
        if not package:
            return
        try:
            manifest = updater.verify(package)
        except Exception as error:
            messagebox.showerror('Kiosk', 'Пакет отклонён: ' + str(error), parent=self.root)
            return
        if not messagebox.askyesno('Обновление',
                                   f'Установить обновление до версии {manifest["version"]}? Приложение закроется. После завершения обновления откройте KioskConnect снова; сохранённые данные и подключение останутся.',
                                   parent=self.root):
            return
        self.update_button.configure(state='disabled')
        self.updating = True
        self.status.set('Установка обновления… не закрывайте приложение.')

        def work():
            try:
                result = updater.upgrade(package, relaunch=True)
                self.root.after(0, lambda: self.update_staged(result))
            except Exception as error:
                self.root.after(0, lambda error=error: self.update_failed(error))

        threading.Thread(target=work, daemon=True).start()

    def update_failed(self, error):
        self.updating = False
        messagebox.showerror('Kiosk', 'Обновление не установлено: ' + str(error), parent=self.root)
        self.update_button.configure(state='normal')

    def update_staged(self, result):
        # Activation is handed to the detached helper, which waits for this window
        # to exit before swapping. Honest completion: the window closes (releasing
        # its files) and the helper relaunches the new client; we do not claim
        # "installed" here because the swap has not completed yet.
        self.status.set('Обновление до версии ' + result['to_version'] + ' подготовлено. Приложение закроется; данные и подключение сохранятся. Запустите его снова после завершения обновления.')
        self.root.after(1000, self.root.destroy)

    def close(self):
        if self.updating:
            self.status.set('Обновление подготавливается. Дождитесь передачи на активацию; окно закроется автоматически.')
            return
        self.closing = True
        self.cancel()

    def tick(self):
        self._finish_maintenance_access()
        try:
            while True:
                value = self.connection.events.get_nowait()
                if self.events:
                    with self.events.open('a', encoding='utf-8') as out:
                        # Active pairing codes never enter persistent diagnostics.
                        recorded = {key: item for key, item in value.items()
                                    if key not in ('code', 'join_request_id', 'login_name')}
                        out.write(json.dumps(recorded, ensure_ascii=False) + '\n')
                state = value['state']
                if state == 'discovered':
                    self.hints = value['hints']
                    self.results.configure(state='normal')
                    self.results.delete(0, 'end')
                    for hint in self.hints:
                        self.results.insert('end', f"{hint['label']} | {hint['origin']}")
                    self.status.set('Выберите сервер и отдельно проверьте доверие.' if self.hints else
                                    'Ответов нет. Это не доказывает отсутствие сервера; введите адрес вручную.')
                    if self.simple and not self.saved and len(self.hints) == 1 and not self.address.get().strip():
                        self.results.selection_set(0)
                        self._fill_address(self.hints[0]['origin'])
                elif state == 'discovery_cancelled':
                    self.hints = []
                    self.results.configure(state='normal')
                    self.results.delete(0, 'end')
                    self.status.set('Поиск остановлен. Можно ввести адрес вручную.')
                elif state == 'discovery_failed':
                    self.status.set('Поиск недоступен. Введите HTTPS-адрес вручную; данные сохранены.')
                if state == 'onboarding_restart_required':
                    self.restart_join = True
                if 'saved' in value:
                    self.facts = value
                    if not value.get('onboarding_pending'):
                        self.restart_join = False
                    self.saved = value['saved']
                    if self.saved:
                        self.hints = []
                        self.results.configure(state='normal')
                        self.results.delete(0, 'end')
                        self.mode.set(value['mode'])
                        self.address.set(value['origin'])
                        self.details.set(f"Группа: {value['group']}\nСервер: {value['server']}\nУстройство: {value['device']}\nЗапрос: {value['request']}\nNonce: {value['nonce']}\nПрофиль: {value['profile']}\nСохранённые Events: {'есть' if value['content'] else 'пока нет'}; доступ: {'отозван' if value['revoked'] else 'одобрен' if value['approved'] else 'ожидает одобрения'}"
                                          + (f"\nСостояние доступа: {value['recovery']} ({value['recovery_code']})" if value.get('recovery') else ''))
                        self.recover_button.configure(
                            state='normal' if value.get('recovery') in ('expired', 'revoked_or_replaced') else 'disabled')
                if self.simple:
                    if state == 'saved':
                        self.inspected = True
                    if state == 'time_required' and not self.clock_required:
                        self.clock_required = True
                        self.clock_checked.set(False)
                    elif state == 'time_confirmed':
                        self.clock_required = False
                if state == 'onboarding_wait':
                    code = value['code']
                    self.code.set(code[:3] + '-' + code[3:] if self.simple and len(code) == 6 else code[:2] + ' ' + code[2:])
                    self.show_join_qr(code, value['join_request_id'])
                elif state == 'onboarding_ready':
                    self.code.set('—')
                    self.clear_qr()
                    self.join_actions = set(value['modes'])
                    self.join_expires = value['expires']
                    name = value['login_name']
                    if name:
                        self.join_actions.add('login')
                    self.details.set(f"Группа: {value['group']}" + (f"\nВход: {name}" if name else ''))
                    self.status.set('Смартфон подтвердил доверие. Выберите доступное действие.')
                elif state == 'pending':
                    self.code.set(value['code'])
                    self.show_qr(value.get('origin', ''), value.get('code', ''))
                elif state in ('approved', 'denied', 'expired', 'access_refused', 'authority_expired',
                               'cancelled', 'idle'):
                    self.code.set('—')
                    self.clear_qr()
                if state == 'onboarding_joined':
                    self.after_join = value['action']
                if state in MESSAGES:
                    text = MESSAGES[state]
                    if state == 'saved' and value.get('saved'):
                        text = 'Сохранённое подключение загружено. Для принятого содержимого сеть не нужна.'
                    elif state == 'saved' and self.simple and self.has_onboarding:
                        text = 'Подключите экран к серверу в локальной сети.'
                    if value.get('wait'):
                        text += f" Повтор через {value['wait']} с."
                    if value.get('http'):
                        text += f" HTTP {value['http']}."
                    if value.get('retained'):
                        text += ' Уже открытое содержимое сохранено.'
                    self.status.set(text)
        except queue.Empty:
            pass
        busy = self.connection.busy or self.updating
        if self.simple and self.initial_search and self.inspected and not busy and not self.closing:
            self.initial_search = False
            if not self.saved and not self.address.get().strip():
                self.search()
                busy = self.connection.busy
        if self.admin_session is not None:
            code = self.admin_session.poll()
            if code is not None:
                self.status.set(admin_ui.exit_message(code, self.admin_session.last_status()))
        if self.maintenance_session is not None:
            code = self.maintenance_session.poll()
            if code is not None:
                self.status.set(publisher_ui.exit_message(code, self.maintenance_session.last_status()))
            if ((self.maintenance_session.running or code is not None) and not busy and not self.closing
                    and time.monotonic() >= self.next_diagnostics):
                self.next_diagnostics = time.monotonic() + 30
                self.connection.start('diagnostics')
        for widget in self.editables:
            widget.configure(state='disabled' if busy else 'normal')
        self.mode_box.configure(state='disabled' if busy else 'readonly')
        self.time_button.configure(state='normal' if self.saved and not busy else 'disabled')
        if self.join_actions and self.join_expires <= time.time():
            self.join_actions.clear()
            self.status.set(MESSAGES['onboarding_expired'])
        self.join_button.configure(state='disabled' if busy or self.saved else 'normal')
        for action, button in self.join_buttons.items():
            button.configure(state='normal' if not busy and action in self.join_actions else 'disabled')
        if self.after_join and not busy and not self.closing:
            action, self.after_join = self.after_join, None
            if action == 'login':
                ticket = self.connection.take_onboarding_login()
                if ticket:
                    self.maintenance(login_ticket=ticket)
                else:
                    self.status.set('Разовое подтверждение входа истекло. Откройте обслуживание для обычного входа.')
            else:
                self.mode.set(action)
                self.run(True)
        self.recover_button.configure(text=self._text('Начать новую настройку' if self.restart_join else 'Восстановить сопряжение'),
                                      state='normal' if not busy and (self.restart_join or self.facts.get('recovery')
                                            in ('expired', 'revoked_or_replaced')) else 'disabled')
        self.cancel_button.configure(state='normal' if busy or self.join_actions else 'disabled')
        if self.saved:
            for widget in (self.address_entry, self.public, self.file_entry, self.load_button, self.review_button,
                           self.digest_entry, self.confirm_box, self.search_button, self.select_button, self.results):
                widget.configure(state='disabled')
        if self.simple:
            self._render_simple(busy=busy)
        if self.closing and not busy:
            self.root.destroy()
            return
        self.root.after(100, self.tick)


def main():
    if '--inapp-publisher' in sys.argv[1:]:
        from .inapp_publisher import main as publisher_main
        return publisher_main(sys.argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KioskConnect')
    parser.add_argument('--simple', action='store_true', help='Show the screen connection and workspace first')
    parser.add_argument('--shell', type=Path)
    parser.add_argument('--audit', type=Path)
    parser.add_argument('--events', type=Path, help='Fixed public UI states only; never native private state')
    parser.add_argument('--upgrade', type=Path, help='Stage a signed update, exit, then reopen the client manually after activation')
    parser.add_argument('--upgrade-status', action='store_true', help='Report the handed-off update outcome to a file')
    parser.add_argument('--prepare-software-update', action='store_true', help='Download and verify the current approved LAN software update')
    parser.add_argument('--apply-software-update', action='store_true', help='Apply an approved LAN software update and exit for activation')
    args = parser.parse_args()
    if sum(bool(action) for action in (args.upgrade, args.upgrade_status,
                                      args.prepare_software_update, args.apply_software_update)) > 1:
        parser.error('Choose one update action.')

    def write_command_report(report):
        try:
            from pathlib import Path as _P

            (_P(os.environ.get("LOCALAPPDATA", _P.home())) / "KioskConnect" / "upgrade-command.json").write_text(
                json.dumps(report), encoding="utf-8")
        except Exception:
            pass

    if args.upgrade:
        from . import updater

        import traceback

        report = {}
        try:
            report = updater.upgrade(args.upgrade)
        except Exception:
            report = {"error": traceback.format_exc()}
        write_command_report(report)
        print(json.dumps(report))
        return 1 if report.get('error') else 0
    if args.upgrade_status:
        from . import updater

        report = updater.upgrade_status()
        write_command_report(report)
        print(json.dumps(report))
        return 1 if report.get('state') in ('failed', 'recovery-required', 'rolled_back') else 0
    executable = Path(sys.executable if getattr(sys, 'frozen', False) else __file__).resolve()
    shell = args.shell or executable.parents[2] / 'shell' / 'KioskOfflineDisplay.exe'
    if args.prepare_software_update or args.apply_software_update:
        from .delivery_client import Client
        from .software_update import prepare

        try:
            if not getattr(sys, 'frozen', False) and args.apply_software_update:
                raise ValueError('Use the installed KioskConnect executable for activation.')
            with Client(args.root, shell).ownership() as client:
                report = prepare(client, install=args.apply_software_update)
        except Exception as error:
            report = {'state': 'refused', 'error': str(error)}
        write_command_report(report)
        print(json.dumps(report))
        return 1 if report.get('error') else 0

    def audit(value):
        if args.audit:
            with args.audit.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(value) + '\n')

    root = tk.Tk()
    Window(root, Connection(args.root, shell, audit=audit), events=args.events, simple=args.simple)
    root.mainloop()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
