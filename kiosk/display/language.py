"""Local Windows client language preference and control window strings."""
import os
from pathlib import Path
import tkinter as tk

from kiosk.publication.exporter import PackageError, _plain_path
from kiosk.publication.store import _atomic_write, _directory


_SETTING = 'interface-language'


def load_language(root):
    try:
        path = _plain_path(Path(root).absolute(), _SETTING)
        with path.open('rb') as stream:
            return 'en' if stream.read(3) == b'en' else 'ru'
    except (OSError, TypeError, PackageError):
        return 'ru'


def save_language(root, language):
    if language not in ('ru', 'en'):
        return False
    try:
        root = _directory(root)
        path = root / _SETTING
        if os.path.lexists(path):
            _plain_path(root, _SETTING)
        _atomic_write(path, language.encode('ascii'))
        return True
    except (OSError, PackageError):
        return False


_ENGLISH = {
    'Kiosk — подключение Windows': 'Kiosk — Windows setup',
    'Экран Kiosk': 'Kiosk screen',
    'Рабочая область': 'Workspace',
    'Открыть экран': 'Open display',
    'Подключить экран': 'Connect display',
    'Продолжить подключение': 'Continue setup',
    'Найти сервер': 'Find server',
    'Дополнительные настройки': 'Advanced settings',
    'Код подключения': 'Connection code',
    'Проверяем сохранённое подключение.': 'Checking your saved connection.',
    'Подключите экран к серверу в локальной сети.': 'Connect this display to your local server.',
    'Адрес найден. Нажмите «Подключить экран».': 'Address found. Select Connect display.',
    'Адрес выбран из непроверенной подсказки. Сверьте независимые публичные данные.': 'Address filled from discovery. Verify the public setup data separately.',
    'Заполнен только адрес. Подключение не начато; нужны независимые данные доверия.': 'Address filled. Independent trust information is required to connect.',
    'Поиск до 3 секунд. Можно остановить; ручной адрес доступен после поиска.': 'Searching for up to 3 seconds. You can stop and enter the address manually.',
    'Подключение к серверу Events': 'Connect to the Kiosk server',
    'Найти сервер в LAN': 'Find server on the local network',
    'Выбрать адрес': 'Use selected address',
    'Результаты не проверены: выбор заполняет только адрес.': 'Selecting a result fills in the address. Trust is checked separately.',
    'Подключить по QR или коду': 'Connect by QR or code',
    'HTTPS-адрес сервера с портом': 'Server HTTPS address and port',
    'Публичный bootstrap из уже доверенного канала: файл или вставка': 'Public setup data from a trusted source: open a file or paste the data',
    'Или путь к полученному публичному файлу bootstrap': 'Or enter the path to the public setup file',
    'Открыть публичный файл': 'Open public file',
    'Проверить данные': 'Check setup data',
    'SHA256 из независимого доверенного источника': 'SHA-256 from an independent trusted source',
    'Сверены адрес, группа, сервер, ключ и независимый SHA256': 'I checked the address, group, server, key and independent SHA-256',
    'Независимо проверенное время UTC (например 2026-11-06T00:00:00Z)': 'Independently verified UTC time (for example 2026-11-06T00:00:00Z)',
    'Время проверено независимо; разрешаю явное подтверждение': 'I checked the time independently and confirm it',
    'Подключить / продолжить': 'Connect / continue',
    'Подтвердить время': 'Confirm time',
    'Восстановить сопряжение': 'Restore pairing',
    'Начать новую настройку': 'Start setup again',
    'Администрирование': 'Administration',
    'Публикация страниц': 'Publishing',
    'Код сопряжения (действует не более 10 минут)': 'Pairing code (valid for up to 10 minutes)',
    'QR для сопряжения со смартфона (тот же код, генерируется локально)': 'Pairing QR for the phone (the same code, generated locally)',
    'QR появится после запроса сопряжения.': 'The QR appears after you request pairing.',
    'Войти': 'Sign in',
    'Запустить с синхронизацией': 'Start and sync',
    'Открыть сохранённое без сети': 'Open saved content offline',
    'Остановить / назад': 'Stop / back',
    'Поиск LAN — только подсказка. Доверие и сопряжение проверяются отдельно.': 'Local network discovery suggests addresses. The app verifies trust and pairing separately.',
    'Обновление из файла': 'Update from file',
    'Введите адрес и публичные данные от доверенного администратора.': 'Enter the server address and public setup data from a trusted administrator.',
    'Публичные данные ещё не проверены.': 'Public setup data has not been checked.',
    'Не удалось сохранить язык. Проверьте доступ к папке приложения.': 'Could not save your language. Check access to the application folder.',
    'Состояние загружено. Для первого подключения введите адрес и публичные данные.': 'Setup loaded. Enter an address and public setup data to connect.',
    'Сохранённое подключение загружено. Для принятого содержимого сеть не нужна.': 'Saved connection loaded. You can open verified content offline.',
    'Ожидается решение администратора. Сверьте устройство и введите код в админке.': 'Waiting for an administrator. Verify the device and enter the code in Administration.',
    'Сервер ограничил частоту запросов. Повтор после паузы, без перезапуска сервера; сохранённые данные не изменены.': 'The server is limiting requests. Wait and try again. Saved data is intact.',
    'Подключение одобрено. Запустите Events с синхронизацией.': 'Connection approved. Start and sync.',
    'Операция остановлена. Сохранённые данные не удалены.': 'Operation stopped. Saved data is intact.',
    'Администратор отказал. Данные сохранены; автоматического нового запроса нет.': 'The administrator declined the request. Your data is saved.',
    'Срок доступа истёк. Принятое содержимое сохранено; восстановите сопряжение с одобрением администратора.': 'Access expired. Saved content is available. Restore pairing with administrator approval.',
    'Доступ отозван или заменён сервером. Принятое содержимое остаётся доступно; восстановите сопряжение.': 'The server revoked or replaced the access. Saved content is available. Restore pairing.',
    'Срок доверия группы на сервере истёк. Администратор должен продлить доверие; принятое содержимое сохранено.': 'Group trust expired. Ask the administrator to renew it. Saved content is available.',
    'Сверьте время UTC с независимым источником и нажмите «Подтвердить время».': 'Check UTC time against an independent source and select Confirm time.',
    'Время явно подтверждено. Регистрация сохранена.': 'Time confirmed. Registration is saved.',
    'Сервер недоступен. Принятые Events можно открыть без сети.': 'Server unavailable. Open saved content offline.',
    'Сервер отказал в операции. Сохранённые данные не удалены.': 'The server refused the operation. Saved data is intact.',
    'Операция не выполнена: проверьте данные доверия и состояние доступа.': 'Operation failed. Check trust and access settings.',
    'Окно показа не запустилось. Повторите запуск. Данные сохранены.': 'The display could not start. Try opening it again. Your data is saved.',
    'Принятого содержимого пока нет. Нужна публикация и связь с сервером.': 'No verified content yet. Connect and wait for a release.',
    'Получение и проверка публикации. Готовность ещё не подтверждена.': 'Receiving and verifying the release.',
    'Открываем окно показа…': 'Opening the display…',
    'Events открыты: нативное окно подтвердило готовность.': 'The display is ready.',
    'Events открыты; синхронизация и отправка подтверждений работают.': 'Display is open. Sync and delivery confirmations are active.',
    'Нативный показ остановлен. Принятое содержимое сохранено.': 'Display stopped. Verified content remains available.',
    'Сканируйте QR смартфоном администратора или введите показанный код.': 'Scan the QR with the administrator phone or enter the code shown here.',
    'Компонент подключения по коду недоступен. Можно открыть доверенный файл вручную.': 'Code pairing is unavailable. Open a trusted setup file.',
    'Сервер не прошёл проверку имени и TLS. Проверьте адрес и повторите.': 'Server name or TLS verification failed. Check the address and retry.',
    'Код или подтверждение не совпали. Начните новое подключение.': 'The code or confirmation did not match. Start pairing again.',
    'Подключение не подтверждено. Проверьте выбранный сервер.': 'Connection not confirmed. Check the selected server.',
    'Срок подключения истёк. Начните новое подключение.': 'The pairing request expired. Start a new connection.',
    'Все 100 номеров подключения заняты. Повторите после истечения одной из заявок.': 'All 100 connection slots are in use. Try again after a request expires.',
    'Подключение отменено.': 'Connection cancelled.',
    'Ответ не получен. Нажмите «Подключить / продолжить», чтобы проверить тот же запрос.': 'No response yet. Select Connect / continue to check the same request.',
    'Подключение подтверждено.': 'Connection confirmed.',
    'Срок запроса истёк, доступ не подтверждён. Можно проверить и начать новую настройку.': 'The request expired before approval. Check it or start setup again.',
    'Готовим одноразовый код подключения.': 'Preparing a one-time pairing code.',
    'Сохраняем подтверждённое подключение.': 'Saving the confirmed connection.',
    'Смартфон подтвердил доверие. Выберите доступное действие.': 'The phone confirmed trust. Choose an available action.',
    'Проверяем доступ с устройства.': 'Checking access from this device.',
    'Выберите строку или введите адрес вручную.': 'Select a result or enter the address manually.',
    'Выберите сервер в локальной сети или укажите точный HTTPS-адрес с портом.': 'Select a local server or enter its exact HTTPS address and port.',
    'Выберите сервер и отдельно проверьте доверие.': 'Select a server and verify its identity separately.',
    'Ответов нет. Это не доказывает отсутствие сервера; введите адрес вручную.': 'No servers answered. Enter the address manually.',
    'Поиск остановлен. Можно ввести адрес вручную.': 'Search stopped. You can enter the address manually.',
    'Поиск недоступен. Введите HTTPS-адрес вручную; данные сохранены.': 'Search unavailable. Enter the HTTPS address manually.',
    'Открыто обслуживание страниц с отдельным профилем. Проверка и публикация выполняются только локально.': 'Publishing opened in a separate profile. Final review and signing happen on this device.',
    'Открыто встроенное администрирование с отдельным профилем. Пароль вводится только в серверной форме.': 'Administration opened in a separate profile. Enter the password in the sign-in form.',
}


def windows_text(language, value):
    return _ENGLISH.get(value, value) if language == 'en' else value


class LocalizedText:
    def __init__(self, translate, value):
        self.translate = translate
        self.variable = tk.StringVar(value=translate(value))
        self.original = value

    def set(self, value):
        self.original = value
        self.retranslate()

    def retranslate(self):
        self.variable.set(self.translate(self.original))

    def get(self):
        return self.variable.get()
