# Kiosk MVP. Допуск первого издателя

Эту операцию выполняет владелец сайта вместе с издателем. Она нужна один раз для нового ключа. Издатель сохраняет закрытый ключ в своём профиле Windows. Владелец хранит корень подписи и его пароль в защищённом офлайн-хранилище. Между компьютерами передаются только публичные запрос и допуск.

1. Распакуйте `KioskMvpOperator.zip` на обоих компьютерах. На ПК издателя откройте PowerShell в папке утилиты. Используйте исходные HTTPS-адреса сайта, свою группу и имя издателя. Путь состояния для запуска из меню Kiosk по умолчанию совпадает с `$state` ниже.

   ```powershell
   $state = Join-Path $env:LOCALAPPDATA 'KioskConnect'
   $content = 'https://192.168.10.24:29543'
   $maintenance = 'https://192.168.10.24:29553'
   $group = 'site-a'
   $user = 'admin'
   $ca = Join-Path $state 'maintenance-ca.pem'
   if (!(Test-Path -LiteralPath $ca)) { Copy-Item 'C:\KioskExchange\root-ca.pem' $ca }
   $publisher = @('--root', "$state\publisher", '--origin', $content, '--ca', $ca)
   .\KioskMvpOperator.exe publisher @publisher --command create-key --result C:\KioskExchange\key.json
   .\KioskMvpOperator.exe publisher @publisher --command request-device --user $user --group $group `
      --output C:\KioskExchange\request.json --result C:\KioskExchange\request-result.json
   ```

2. На офлайн-станции сверяйте ID устройства, пользователя, роль и группу. Запрос действует 90 секунд. Владелец вводит пароль своего хранилища и подтверждение `AUTHORIZE`. Для сотрудника укажите его имя и роль `user`. Указанный корень содержит материалы `admin-only\authority` созданного сайта.

   ```powershell
   .\KioskMvpOperator.exe authority authorize --authority-root C:\KioskAuthority\site-a `
      --user admin --role administrator --request C:\KioskExchange\request.json `
      --output C:\KioskExchange\grant.json
   ```

3. Верните издателю `grant.json`. Издатель независимо сверяет SHA-256 корня подписи из `publisher-public.json`, затем импортирует допуск в том же Windows-профиле. SHA-256 корня подписи отличается от SHA-256 сертификата HTTPS. Если профиль обслуживания уже есть, он должен относиться к тому же сайту.

   ```powershell
   $pin = Read-Host 'Сверенный SHA-256 корня подписи'
   .\KioskMvpOperator.exe publisher @publisher --command import-bundle --bundle C:\KioskExchange\grant.json `
      --fingerprint $pin --result C:\KioskExchange\import-result.json
   if ($LASTEXITCODE -ne 0) { throw 'Допуск отклонён' }
   $profile = Join-Path $state 'maintenance.json'
   if (!(Test-Path -LiteralPath $profile)) {
      $value = @{
         schema_version = 1
         maintenance_origin = $maintenance
         maintenance_ca = 'maintenance-ca.pem'
         publisher_root = 'publisher'
      }
      [IO.File]::WriteAllText($profile, ($value | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
   }
   ```

После импорта откройте ленту из приложения Windows. Издатель подтверждает точный состав каждого выпуска во встроенном окне. При истёкшем запросе выпустите новый запрос для того же ключа. Существующие регистрации и разрешённые ключи сохраняются.
