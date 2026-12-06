# Стенд для проверки Kiosk_LightVersionV1

## Pilot acceptance on owner devices

The owner runs these checks on the closed trusted Wi-Fi with the release identified in the [pilot operator guide](PILOT_OPERATOR.md).

- Xiaomi and Fully Kiosk. Record model, OS, WebView and Fully version. Set the actual launcher LAN URL ending in `/tv` as Start URL. Run three story cycles with audible MP3, recover an unchanged photo after a temporary failure, reconnect to Wi-Fi, restart the device and verify volume and fullscreen controls.
- Samsung. Sign in at `/admin/login` over the same Wi-Fi. Test portrait, landscape, the on-screen keyboard, JPG and MP3 upload, protected preview and draft recovery after a tab reconnect.
- Windows and network. Check that the selected IP in the launcher matches the Wi-Fi interface and only approved devices reach the configured port. Verify public display access, the credential prompt for administration, link changes after DHCP renewal and Windows sign-in autostart if enabled.

Physical device and separate-device LAN acceptance are pending owner verification. Chrome touch emulation is recorded separately.

Ноутбук — рабочая машина Codex. С него запускаются проверки, SSH и `adb` из установленного Android SDK. PC4 и PC5 — постоянные тестовые ВМ. Для прогона можно запустить сервер на PC4, а Chrome открыть на PC5. Также можно запустить сервер на ноутбуке и проверить браузеры на PC5 и Samsung. На Samsung отладка по USB уже включена, для показа используется Chrome.

## Managed local Chrome

On Windows 10 or later, from the checkout with the project Python environment and Node 22 or later, run:

```powershell
python -m tools.browser_checks --scenario story
```

The command starts its own loopback Waitress server and Chrome profile. The run directory under `build/browser-checks` holds the isolated SQLite data, logs, screenshots and `run.json`. The runner reads the server identity from the run directory and Chrome's endpoint from that run's `DevToolsActivePort`, then verifies the current TCP owners and the browser WebSocket before connecting. It asks Chrome to close before stopping the test server and verifies that the job and its listeners are gone. Use Ctrl+C to cancel. A separate terminal can create an empty `cancel` file in the exact run directory printed at startup to request the same cleanup. [Commands and lifecycle checks](TESTING.md#managed-windows-browser-checks)

Use the tracked command for local automated checks. The local story, photo and TV QA launchers delegate to it when present. Earlier packaged or exploratory scripts kept in `build/chrome-lifecycle/legacy-qa-sources` are reference snapshots. The launcher and physical-device procedures below apply to separate interactive checks.

## Перед прогоном

1. Убедитесь, что исходники для теста относятся к `C:/Users/-/Kiosk_LightVersionV1`. Для записи используйте отдельную тестовую копию с собственной SQLite-базой, изображениями и тестовой учётной записью. [Изолированные данные](TESTING.md#isolated-data)
2. Сверьте в локальном инвентаре UUID и имя гостя PC4 и PC5, их SSH-алиасы, пользователя и проверенные публичные ключи хостов. Для Samsung используйте серийный номер из `adb devices -l`, сверенный с назначенным устройством. IP определяйте перед прогоном. Действующие настройки, пароли и закрытые ключи храните в локальной конфигурации.
3. Проверьте текущее состояние нужной ВМ, маршрут, доступность интерактивной сессии и наличие свободного тестового порта. Повторите это после смены Wi-Fi, возобновления ВМ или перезагрузки. Если одна ВМ недоступна, зафиксируйте, какая проверка заблокирована, и выполните независимые проверки с ноутбука.

## Найти текущий адрес PC4 и PC5

На хосте VirtualBox, где зарегистрированы выбранные ВМ, получите их имена и UUID. На Windows с обычным расположением VirtualBox команды такие.

```powershell
$vbox = Join-Path $env:ProgramFiles 'Oracle\VirtualBox\VBoxManage.exe'
& $vbox list vms
& $vbox list runningvms
$vmId = Read-Host 'UUID нужной ВМ без фигурных скобок'
& $vbox guestproperty enumerate $vmId '/VirtualBox/GuestInfo/Net/*/V4/IP'
```

Сверьте UUID с локальным инвентарём. Адрес из Guest Additions помогает найти ВМ. При нескольких адаптерах или пустом результате откройте консоль выбранной ВМ и проверьте `hostname` и `ipconfig`. Выберите адрес адаптера, доступного с ноутбука. Если ВМ подключена через NAT с уже настроенным пробросом, используйте адрес хоста и назначенный внешний порт. [VBoxManage и Guest Properties](https://docs.oracle.com/en/virtualization/virtualbox/7.2/user/vboxmanage.html#vboxmanage-guestproperty)

## Подключение по SSH

Используйте имеющиеся постоянные алиасы. Если их требуется настроить впервые, добавьте отдельные правила в `%USERPROFILE%\.ssh\config` перед более общими правилами. Подставьте текущие адреса и назначенные имена пользователей. В примере `192.0.2.*` обозначает адреса-заглушки.

```sshconfig
Host kiosk-pc4
    HostName 192.0.2.24
    User USER_ON_PC4
    HostKeyAlias kiosk-pc4
    StrictHostKeyChecking yes
    CheckHostIP no
    ConnectTimeout 5

Host kiosk-pc5
    HostName 192.0.2.25
    User USER_ON_PC5
    HostKeyAlias kiosk-pc5
    StrictHostKeyChecking yes
    CheckHostIP no
    ConnectTimeout 5
```

`HostKeyAlias` связывает сохранённый ключ с машиной, а `HostName` задаёт адрес соединения. При смене IP обновите только `HostName`. Для одного подключения можно передать текущий адрес через `-o HostName=...`. При пробросе порта используйте настроенный `Port`. [Параметры OpenSSH](https://man.openbsd.org/ssh_config)

При первичной настройке получите публичный ключ SSH через доверенную консоль нужной ВМ. Для Windows OpenSSH с ключом Ed25519 используйте `ssh-keygen -lf "$env:ProgramData\ssh\ssh_host_ed25519_key.pub"`. Сверьте отпечаток с владельцем стенда или проверенной записью. В локальном `known_hosts` свяжите подтверждённый ключ с `HostKeyAlias`. Строка имеет вид `kiosk-pc4 ssh-ed25519 PUBLIC_KEY_BASE64`. Если на ВМ используется другой тип ключа, укажите её подтверждённый ключ и его тип. [Ключи хоста Windows OpenSSH](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh-server-configuration)

```powershell
ssh -G kiosk-pc4 | Select-String '^(hostname|port|hostkeyalias|stricthostkeychecking) '
ssh -G kiosk-pc5 | Select-String '^(hostname|port|hostkeyalias|stricthostkeychecking) '
ssh kiosk-pc4 hostname
ssh kiosk-pc5 hostname
```

Сравните полученное имя гостя с ожидаемым. При тайм-ауте подставьте адрес и порт из `ssh -G` в `Test-NetConnection -ComputerName $vmIp -Port $sshPort`, затем проверьте состояние ВМ и SSH через её консоль. При несовпадении ключа остановитесь и проверьте UUID и отпечаток на консоли до любых изменений `known_hosts`.

## Запуск тестового сервера

В тестовой копии подготовьте среду по [README](../README.md#environment). Если нужна административная запись, создайте её в этой копии командой `serve.py --setup-admin`. Пример использует свободный порт `5010`. Для просмотра с ноутбука и через USB запустите сервер на ноутбуке.

```powershell
.\.venv\Scripts\python.exe serve.py --host 127.0.0.1 --port 5010 --no-client
```

Во втором окне проверьте `Invoke-RestMethod 'http://127.0.0.1:5010/api/version'`. Для проверки с PC5 или Samsung по Wi-Fi вместо loopback запустите сервер на IPv4 интерфейса стенда. Для этой проверки используйте назначенную тестовую сеть и данные. Проверьте, что порт разрешён для нужных устройств. Вход в админку и правку карточек выполняйте в браузере на машине сервера.

```powershell
Get-NetIPConfiguration
$serverIp = Read-Host 'IPv4 тестового интерфейса сервера'
.\.venv\Scripts\python.exe serve.py --host $serverIp --port 5010 --no-client
```

На PC5 задайте `$serverIp = Read-Host 'IPv4 сервера'` и выполните `Invoke-RestMethod "http://${serverIp}:5010/api/version"`. При привязке к одному LAN-адресу проверяйте готовность через этот адрес. Встроенный стартовый опрос ищет сервер по loopback. [Запуск сервера](../kiosk/server.py)

## Samsung по Wi-Fi

1. Подключите телефон к сети стенда.
2. В Chrome откройте `http://SERVER_IPV4:5010/api/version`, подставив текущий адрес сервера. После ответа откройте `/kiosk`, `/kiosk/feed` и `/tv` на том же адресе.
3. Если версия на телефоне недоступна, перепроверьте адрес и порт с PC5 или ноутбука. Затем проверьте маршрут с телефона, ограничение связи между устройствами в сети и правила брандмауэра. Используйте USB для отдельной проверки отображения, если Wi-Fi недоступен.

## Samsung по USB через ADB

Подключите телефон кабелем к ноутбуку. Запустите тестовый сервер на ноутбуке на `127.0.0.1:5010`. SDK Platform-Tools уже установлены. Если `adb` отсутствует в PATH конкретной оболочки, используйте `adb.exe` из каталога `platform-tools` установленного Android SDK.

```powershell
adb devices -l
$samsungSerial = Read-Host 'Серийный номер назначенного Samsung из adb devices -l'
adb -s $samsungSerial get-state
adb -s $samsungSerial shell getprop ro.product.model
```

Убедитесь, что состояние — `device`, а модель и серийный номер соответствуют выбранному телефону. Если показано `unauthorized`, разблокируйте Samsung и подтвердите запрос от этого ноутбука. После проверки добавьте проброс. При занятом порте `15000` выберите свободный телефонный порт и используйте его в команде и адресе Chrome. [Android Debug Bridge](https://developer.android.com/tools/adb) · [Команда reverse](https://android.googlesource.com/platform/packages/modules/adb/+/refs/heads/main/docs/user/adb.1.md)

```powershell
adb -s $samsungSerial reverse --list
adb -s $samsungSerial reverse --no-rebind tcp:15000 tcp:5010
```

После успешного проброса на Samsung откройте `http://127.0.0.1:15000/api/version`, затем `/kiosk` или `/tv` на том же адресе. Порт `15000` относится к телефону, а `5010` — к ноутбуку.

По завершении удалите только проброс, который создали для текущей проверки, и проверьте список.

```powershell
adb -s $samsungSerial reverse --remove tcp:15000
adb -s $samsungSerial reverse --list
```

## Проверка в браузере

На PC5 откройте Chrome в видимой сессии ВМ. На Samsung проверьте Chrome отдельно для каждого нужного маршрута. Возьмите синтетические JPG или PNG и выполните [браузерный сценарий](TESTING.md#browser-walkthrough). Проверьте добавление карточки, тег, показ изображения, переход ТВ к следующей карточке и исключение скрытого события. Для проверки автообновления откройте страницу до правки и дождитесь появления изменения без ручной перезагрузки.

Запишите версию исходников или сборки, машину сервера, браузер и размер экрана, маршрут подключения, действие и фактический результат. Сохраните локально снимок окна с тестовыми данными, когда требуется подтвердить внешний вид. Отмечайте HTTP-ответ и видимое отображение отдельно. Тайм-аут подключения оставляет сценарий непроверенным.

После прогона остановите свой тестовый сервер, удалите созданный USB-проброс и закройте тестовую сессию браузера. Сохраните локальные результаты проверки.
