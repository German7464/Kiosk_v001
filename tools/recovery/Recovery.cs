using System;
using System.IO;
using System.Drawing;
using System.Security;
using System.Windows.Forms;

internal sealed class Recovery : Form
{
    private readonly ComboBox kind = new ComboBox();
    private readonly Button verify = new Button();
    private readonly Button restore = new Button();
    private readonly Label summary = new Label();

    private Recovery(Kit kit)
    {
        Text = Pins.Mode + "  ·  Восстановление";
        Font = new Font("Segoe UI", 10);
        AutoScaleMode = AutoScaleMode.Dpi;
        ClientSize = new Size(640, 380);
        StartPosition = FormStartPosition.CenterScreen;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MaximizeBox = false;
        Controls.Add(new Label { Text = "Проверка резервной копии", Font = new Font(Font, FontStyle.Bold),
            Left = 24, Top = 22, AutoSize = true });
        kind.SetBounds(24, 58, 592, 32);
        kind.DropDownStyle = ComboBoxStyle.DropDownList;
        kind.Items.AddRange(new [] { "Android  ·  " + Kit.Android + "  ·  PKCS12", "Windows  ·  обновления .14  ·  PFX" });
        kind.SelectedIndex = 0;
        Controls.Add(kind);
        summary.SetBounds(24, 105, 592, 136);
        summary.Font = new Font("Consolas", 10);
        kind.SelectedIndexChanged += delegate { Describe(kit); };
        Describe(kit);
        Controls.Add(summary);
        verify.Text = "Проверить копию…";
        verify.SetBounds(24, 250, 592, 45);
        verify.Click += delegate { Run(false); };
        Controls.Add(verify);
        restore.Text = "Восстановить на новом компьютере…";
        restore.SetBounds(24, 310, 592, 42);
        restore.Click += delegate { Run(true); };
        Controls.Add(restore);
        AcceptButton = verify;
    }

    private void Describe(Kit kit)
    {
        summary.Text = "Опись проверена. Сверьте эталон с отдельной карточкой.\r\n\r\n"
            + (kind.SelectedIndex == 0 ? "SHA-256 сертификата Android" : "SHA-256 модуля RSA для обновлений")
            + "\r\n" + (kind.SelectedIndex == 0 ? kit.Cert : kit.KeyId)
            + "\r\n\r\nПроверка ничего не устанавливает. Работайте без сети.";
    }

    private SecureString Password()
    {
        using (var form = new Form { Text = "Пароль копии", Font = Font, ClientSize = new Size(465, 156),
            StartPosition = FormStartPosition.CenterParent, FormBorderStyle = FormBorderStyle.FixedDialog,
            MaximizeBox = false, MinimizeBox = false })
        using (var input = new TextBox { UseSystemPasswordChar = true, ShortcutsEnabled = false,
            ImeMode = ImeMode.Disable, MaxLength = 256, Left = 18, Top = 53, Width = 426 })
        {
            var ok = new Button { Text = "Проверить", Left = 160, Top = 100, Width = 135, Height = 36,
                DialogResult = DialogResult.OK };
            var cancel = new Button { Text = "Отмена", Left = 310, Top = 100, Width = 135, Height = 36,
                DialogResult = DialogResult.Cancel };
            form.Controls.AddRange(new Control[] { input, ok, cancel, new Label { Left = 18, Top = 15,
                AutoSize = true, Text = "Введите пароль локально. Не записывайте экран." } });
            form.AcceptButton = ok;
            form.CancelButton = cancel;
            if (form.ShowDialog(this) != DialogResult.OK) return null;
            var password = new SecureString();
            foreach (char c in input.Text) password.AppendChar(c);
            input.Clear();
            password.MakeReadOnly();
            return password;
        }
    }

    private void Run(bool install)
    {
        bool android = kind.SelectedIndex == 0;
        bool writing = false;
        try
        {
            var kit = Kit.Check();
            using (var file = new OpenFileDialog { Filter = android ? "Android|ScreenAxis-Android.p12" : "Windows|*.pfx",
                Title = "Выберите отдельную зашифрованную копию", RestoreDirectory = true,
                AutoUpgradeEnabled = false, DereferenceLinks = false })
            {
                if (file.ShowDialog(this) != DialogResult.OK) return;
                using (var password = Password())
                {
                    if (password == null) return;
                    UseWaitCursor = true;
                    using (var copy = new Backup(kit, file.FileName, android, password))
                    {
                        UseWaitCursor = false;
                        var result = "Ключ доступен в памяти. Эталон совпал.\n"
                            + (android ? "" : "SHA-256 модуля RSA для обновлений\n" + kit.KeyId + "\n")
                            + "SHA-256 сертификата\n"
                            + copy.Fingerprint + "\nДействует до " + copy.Expiry.ToString("u") + "\nПодписание не проверялось.";
                        if (!install)
                        {
                            MessageBox.Show(this, result + "\nНичего не установлено.", Text);
                            return;
                        }
                        var destination = android ? AndroidStore.Destination : @"CurrentUser\My (Личное, текущий пользователь)";
                        if (MessageBox.Show(this, result + "\n\nИсточник\n" + copy.Source + "\n\nНазначение\n" + destination
                            + "\n\nСохранить ключ на этом компьютере?", "Подтвердите восстановление",
                            MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
                        writing = true;
                        copy.Restore(true);
                        MessageBox.Show(this, "Восстановление выполнено.\n" + destination + "\nИсходная копия сохранена.", Text);
                    }
                }
            }
        }
        catch (Exception e)
        {
            string reason;
            switch (e.Message)
            {
                case "partial": reason = "Обнаружена папка ScreenAxisRestore-*. Проверьте прежнюю попытку. Сохраните все файлы."; break;
                case "exists": reason = "Назначение занято. Не удаляйте существующий ключ. Проверьте другой чистый профиль."; break;
                case "identity": reason = "Ключ или сертификат не соответствует выбранному эталону."; break;
                case "password": reason = "Проверьте пароль, раскладку и целостность копии."; break;
                case "entry": reason = "Нужен один сертификат с доступным закрытым ключом RSA."; break;
                case "date": reason = "Эталон совпал. Проверьте часы компьютера и срок сертификата. Восстановление остановлено."; break;
                case "inventory": reason = "Опись не совпала. Заново проверьте архив по отдельной карточке."; break;
                case "name": reason = "Выберите " + (android ? Kit.Store : "файл .pfx"); break;
                case "acl": case "path": reason = "Нужен локальный путь без ссылок и защищённый профиль на диске NTFS."; break;
                default: reason = "Проверьте комплект, доступ к файлу, пароль, формат копии и свободное место."; break;
            }
            MessageBox.Show(this, reason + "\nИсходная копия сохранена."
                + (writing ? "\nПеред повтором проверьте назначение. Не удаляйте существующие данные." : ""),
                "Операция остановлена", MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
        finally { UseWaitCursor = false; }
    }

    [STAThread]
    public static int Main(string[] args)
    {
        try
        {
            var kit = Kit.Check();
            if (args.Length != 0) return args.Length == 1 && args[0] == "--check" ? 0 : 1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.Run(new Recovery(kit));
            return 0;
        }
        catch
        {
            if (args.Length == 0) MessageBox.Show("Не удалось проверить комплект. Сверьте архив с отдельной карточкой, "
                + "распакуйте в пустую папку на локальном диске и проверьте .NET Framework 4.8.", "SCREEN AXIS");
            return 1;
        }
    }
}
