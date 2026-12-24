using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using Microsoft.Win32.SafeHandles;

internal sealed class Snapshot : IDisposable
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern SafeFileHandle CreateFile(string path, uint access, uint share,
        IntPtr security, uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern uint GetFinalPathNameByHandle(SafeFileHandle file, StringBuilder name, int capacity, int flags);
    [DllImport("kernel32.dll")]
    private static extern bool GetFileInformationByHandle(SafeFileHandle file, out Attributes value);
    [StructLayout(LayoutKind.Sequential)]
    private struct Attributes
    {
        internal uint Flags;
        internal System.Runtime.InteropServices.ComTypes.FILETIME Created, Accessed, Written;
        internal uint Volume, High, Low, Links, IndexHigh, IndexLow;
    }

    internal readonly bool Android;
    internal readonly byte[] Data;
    internal readonly string Digest;

    private static void Require(bool ok)
    {
        if (!ok) throw new InvalidDataException();
    }

    private static void Open(string path, bool directory, Stack<SafeFileHandle> handles)
    {
        const uint OpenLink = 0x200000, DirectoryHandle = 0x2000000, ReadAttributes = 0x80, ReadData = 0x80000000;
        const uint ReparseOrOffline = 0x400 | 0x1000 | 0x40000 | 0x80000 | 0x100000 | 0x400000;
        var handle = CreateFile(path, directory ? ReadAttributes : ReadData, directory ? 3u : 1u,
            IntPtr.Zero, 3, OpenLink | (directory ? DirectoryHandle : 0), IntPtr.Zero);
        handles.Push(handle);
        Require(!handle.IsInvalid);
        Attributes details;
        Require(GetFileInformationByHandle(handle, out details) && (directory || details.Links == 1)
            && (details.Flags & ReparseOrOffline) == 0 && ((details.Flags & 16) != 0) == directory);
        var final = new StringBuilder(1024);
        uint length = GetFinalPathNameByHandle(handle, final, final.Capacity, 0);
        Require(length > 0 && length < final.Capacity
            && String.Equals(final.ToString(), @"\\?\" + path, StringComparison.OrdinalIgnoreCase));
    }

    internal Snapshot(string path, bool android)
    {
        Android = android;
        Require(path.Length > 3 && path[1] == ':' && path[2] == '\\' && path.IndexOf(':', 2) < 0
            && path.IndexOf('/') < 0 && path.IndexOf('\0') < 0);
        var type = new DriveInfo(path.Substring(0, 3)).DriveType;
        Require(type == DriveType.Fixed || type == DriveType.Removable);
        Require(path.EndsWith(android ? ".p12" : ".pfx", StringComparison.OrdinalIgnoreCase));
        var parts = path.Substring(3).Split('\\');
        foreach (var part in parts)
        {
            Require(part.Length != 0 && !part.EndsWith(".") && !part.EndsWith(" "));
            string name = part.Split('.')[0].TrimEnd().ToUpperInvariant();
            Require(name != "CON" && name != "AUX" && name != "PRN" && name != "NUL"
                && !(name.Length == 4 && (name.StartsWith("COM") || name.StartsWith("LPT"))
                    && "0123456789¹²³".IndexOf(name[3]) >= 0));
            Require(!name.StartsWith("ONEDRIVE") && name != "DROPBOX" && name != "ICLOUDDRIVE"
                && name != "GOOGLE DRIVE" && name != "YANDEXDISK");
        }
        var handles = new Stack<SafeFileHandle>();
        try
        {
            string current = path.Substring(0, 3);
            foreach (var part in parts)
            {
                current = Path.Combine(current, part);
                Open(current, current != path, handles);
            }
            using (var stream = new FileStream(handles.Peek(), FileAccess.Read))
            {
                long length = stream.Length;
                Require(length > 0 && length < 4194304);
                Data = new byte[(int)length];
                int offset = 0;
                while (offset < Data.Length)
                {
                    int count = stream.Read(Data, offset, Data.Length - offset);
                    Require(count > 0);
                    offset += count;
                }
                Require(stream.Length == length && Inspection.IsPfx(Data));
                Digest = Inspection.Hash(Data);
            }
        }
        catch
        {
            Dispose();
            throw;
        }
        finally
        {
            while (handles.Count != 0) handles.Pop().Dispose();
        }
    }

    public void Dispose()
    {
        if (Data != null) Array.Clear(Data, 0, Data.Length);
    }
}

internal sealed class Inspection
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Blob { internal int Length; internal IntPtr Bytes; }
    [StructLayout(LayoutKind.Sequential)]
    private struct KeyContext { internal int Size; internal IntPtr Key; internal uint Spec; }

    [DllImport("crypt32.dll")]
    private static extern bool PFXIsPFXBlob(ref Blob data);
    [DllImport("crypt32.dll")]
    private static extern bool PFXVerifyPassword(ref Blob data, IntPtr password, int flags);
    [DllImport("crypt32.dll")]
    private static extern IntPtr PFXImportCertStore(ref Blob data, IntPtr password, int flags);
    [DllImport("crypt32.dll")]
    private static extern IntPtr CertEnumCertificatesInStore(IntPtr store, IntPtr previous);
    [DllImport("crypt32.dll")]
    private static extern bool CertFreeCertificateContext(IntPtr certificate);
    [DllImport("crypt32.dll")]
    private static extern bool CertCloseStore(IntPtr store, int flags);
    [DllImport("crypt32.dll")]
    private static extern bool CertGetCertificateContextProperty(IntPtr certificate, int property,
        out KeyContext context, ref int length);
    [DllImport("crypt32.dll")]
    private static extern bool CryptVerifyCertificateSignatureEx(IntPtr provider, int encoding,
        int subjectType, IntPtr subject, int issuerType, IntPtr issuer, int flags, IntPtr extra);

    private readonly List<string> passed = new List<string>();
    private string status = "ERROR", file = "-", cert = "-", start = "-", end = "-";

    internal static string Hash(byte[] bytes)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    internal static string Utc(DateTime date)
    {
        return date.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);
    }

    internal static bool IsPfx(byte[] bytes)
    {
        var handle = GCHandle.Alloc(bytes, GCHandleType.Pinned);
        try
        {
            var blob = new Blob { Length = bytes.Length, Bytes = handle.AddrOfPinnedObject() };
            return PFXIsPFXBlob(ref blob);
        }
        finally { handle.Free(); }
    }

    private void Check(bool ok, string name, string failure)
    {
        if (!ok)
        {
            status = failure;
            throw new InvalidDataException();
        }
        passed.Add(name);
    }

    private void Verify(Snapshot snapshot, X509Certificate2 certificate)
    {
        string fingerprint = Hash(certificate.RawData);
        if (snapshot.Android) Check(fingerprint == Pins.AndroidCert, "identity", "FOREIGN");
        using (var pub = certificate.GetRSAPublicKey())
        {
            Check(pub != null, "rsa", "FOREIGN");
            var parameters = pub.ExportParameters(false);
            if (!snapshot.Android)
            {
                Check(Hash(parameters.Modulus) == Pins.KeyId, "identity", "FOREIGN");
                Check(Convert.ToBase64String(parameters.Modulus) == Pins.Modulus, "modulus", "PROFILE");
                Check(Convert.ToBase64String(parameters.Exponent) == Pins.Exponent, "exponent", "PROFILE");
            }
            Check(fingerprint == (snapshot.Android ? Pins.AndroidCert : Pins.WindowsCert), "cert", "CERT");
            cert = fingerprint;
            file = snapshot.Digest;
            start = Utc(certificate.NotBefore);
            end = Utc(certificate.NotAfter);
            Check(pub.KeySize == 3072, "bits", "PROFILE");
            if (snapshot.Android)
            {
                Check(certificate.FriendlyName == Pins.Alias, "alias", "ALIAS");
                Check(certificate.Subject == "CN=SCREEN AXIS" && certificate.Issuer == certificate.Subject,
                    "name", "PROFILE");
                Check(certificate.SignatureAlgorithm.Value == "1.2.840.113549.1.1.12", "algorithm", "PROFILE");
                Check(start == Pins.Start && end == Pins.End
                    && (certificate.NotAfter.ToUniversalTime() - certificate.NotBefore.ToUniversalTime()).Days >= 10000,
                    "period", "PROFILE");
                Check(CryptVerifyCertificateSignatureEx(IntPtr.Zero, 1, 2, certificate.Handle,
                    2, certificate.Handle, 0, IntPtr.Zero), "self", "PROFILE");
            }
            status = "ENTRY";
            KeyContext context;
            int length = Marshal.SizeOf(typeof(KeyContext));
            const int KeyContextProperty = 5;
            if (!CertGetCertificateContextProperty(certificate.Handle, KeyContextProperty, out context, ref length)
                || context.Size != length || context.Key == IntPtr.Zero || context.Spec != UInt32.MaxValue)
                throw new InvalidDataException();
            using (var privateKey = certificate.GetRSAPrivateKey())
            {
                var rsa = privateKey as RSACng;
                if (!certificate.HasPrivateKey || rsa == null || !rsa.Key.IsEphemeral) throw new InvalidDataException();
                using (var native = rsa.Key.Handle)
                    Check(native.DangerousGetHandle() == context.Key, "key", "ENTRY");
                var actual = rsa.ExportParameters(false);
                Check(actual.Modulus.SequenceEqual(parameters.Modulus) && actual.Exponent.SequenceEqual(parameters.Exponent)
                    && rsa.KeySize == 3072, "pair", "ENTRY");
            }
            var now = DateTime.UtcNow;
            Check(certificate.NotBefore.ToUniversalTime() <= now && now <= certificate.NotAfter.ToUniversalTime(),
                "dates", "DATE");
            status = "OK";
        }
    }

    internal string Result(Snapshot snapshot, IntPtr password)
    {
        var handle = GCHandle.Alloc(snapshot.Data, GCHandleType.Pinned);
        IntPtr store = IntPtr.Zero, item = IntPtr.Zero;
        try
        {
            var blob = new Blob { Length = snapshot.Data.Length, Bytes = handle.AddrOfPinnedObject() };
            Check(PFXIsPFXBlob(ref blob), "format", "FORMAT");
            Check(PFXVerifyPassword(ref blob, password, 0), "integrity", "PASSWORD");
            const int AlwaysCng = 0x200, UserKeySet = 0x1000, NoPersist = 0x8000;
            store = PFXImportCertStore(ref blob, password, AlwaysCng | UserKeySet | NoPersist);
            Check(store != IntPtr.Zero, "open", "ENTRY");
            item = CertEnumCertificatesInStore(store, IntPtr.Zero);
            if (item == IntPtr.Zero)
            {
                status = "ENTRY";
                throw new InvalidDataException();
            }
            using (var certificate = new X509Certificate2(item))
            {
                item = CertEnumCertificatesInStore(store, item);
                Check(item == IntPtr.Zero, "single", "ENTRY");
                Verify(snapshot, certificate);
            }
        }
        catch { if (status == "OK") status = "ERROR"; }
        finally
        {
            if (item != IntPtr.Zero) CertFreeCertificateContext(item);
            if (store != IntPtr.Zero) CertCloseStore(store, 0);
            handle.Free();
        }
        return String.Join(" ", snapshot.Android ? "A" : "W", status, passed.Count == 0 ? "-" : String.Join(",", passed),
            file, cert, start, end);
    }
}

internal sealed class Secret : IDisposable
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowText(IntPtr control, IntPtr text, int length);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int GetWindowTextLength(IntPtr control);
    internal IntPtr Pointer;
    private int capacity;

    internal bool Ask(string roles, Func<bool> cancelled)
    {
        using (var dialog = new Form { Text = Pins.Mode + "  ·  Шаг 3 из 5  ·  Пароль",
            Font = new Font("Segoe UI", 11), BackColor = Color.White, ClientSize = new Size(540, 232),
            StartPosition = FormStartPosition.CenterScreen, FormBorderStyle = FormBorderStyle.FixedDialog,
            AutoScaleDimensions = new SizeF(96, 96), AutoScaleMode = AutoScaleMode.Dpi,
            MaximizeBox = false, MinimizeBox = false })
        using (var input = new TextBox { UseSystemPasswordChar = true, ShortcutsEnabled = false,
            ImeMode = ImeMode.Disable, MaxLength = 32767, Left = 24, Top = 87, Width = 492,
            AccessibleName = "Пароль резервной копии" })
        using (var timer = new System.Windows.Forms.Timer { Interval = 250 })
        {
            string rolesText = roles == "AW" ? "Android и Windows .14" : roles == "A" ? "Android" : "Windows .14";
            var ok = new Button { Text = roles == "AW" ? "Проверить обе копии" : "Проверить копию",
                Left = 147, Top = 164, Width = 228, Height = 44, Enabled = false,
                BackColor = Color.FromArgb(21, 86, 178), ForeColor = Color.White, FlatStyle = FlatStyle.Flat };
            var cancel = new Button { Text = "Отмена", Left = 384, Top = 164, Width = 132, Height = 44,
                DialogResult = DialogResult.Cancel };
            dialog.Controls.AddRange(new Control[] { input, ok, cancel,
                new Label { Left = 24, Top = 16, AutoSize = true, Font = new Font(dialog.Font, FontStyle.Bold),
                    Text = "Пароль  ·  " + rolesText },
                new Label { Left = 24, Top = 50, AutoSize = true, Text = "Введите вручную. Регистр и пробелы важны." },
                new Label { Left = 24, Top = 120, AutoSize = true, Text = "Пароль не сохраняется. Окно закроется через 5 минут." } });
            dialog.AcceptButton = ok;
            dialog.CancelButton = cancel;
            input.TextChanged += delegate { ok.Enabled = GetWindowTextLength(input.Handle) > 0; };
            var elapsed = Stopwatch.StartNew();
            timer.Tick += delegate
            {
                if (cancelled() || elapsed.Elapsed.TotalMinutes >= 5) dialog.DialogResult = DialogResult.Cancel;
            };
            ok.Click += delegate
            {
                int count = GetWindowTextLength(input.Handle);
                if (count < 1 || count > 32767 || cancelled() || elapsed.Elapsed.TotalMinutes >= 5)
                {
                    dialog.DialogResult = DialogResult.Cancel;
                    return;
                }
                capacity = count + 1;
                Pointer = Marshal.AllocHGlobal(capacity * 2);
                dialog.DialogResult = GetWindowText(input.Handle, Pointer, capacity) == count ?
                    DialogResult.OK : DialogResult.Cancel;
            };
            timer.Start();
            try { return dialog.ShowDialog() == DialogResult.OK; }
            finally { timer.Stop(); input.Clear(); input.ClearUndo(); }
        }
    }

    public void Dispose()
    {
        if (Pointer == IntPtr.Zero) return;
        for (int i = 0; i < capacity; i++) Marshal.WriteInt16(Pointer, i * 2, 0);
        Marshal.FreeHGlobal(Pointer);
        Pointer = IntPtr.Zero;
    }
}

internal static class Reader
{
    private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
    private static readonly BlockingCollection<string> Commands = new BlockingCollection<string>(1);
    private static volatile bool cancelled;

    private static void Receive()
    {
        try
        {
            using (var input = new StreamReader(Console.OpenStandardInput(), Utf8, false))
            {
                string line;
                while ((line = input.ReadLine()) != null && line != "CANCEL" && line.Length < 4096)
                    Commands.Add(line);
            }
        }
        catch { }
        finally
        {
            cancelled = true;
            Commands.CompleteAdding();
        }
    }

    private static void Drop(Dictionary<char, Snapshot> copies, char role)
    {
        if (!copies.ContainsKey(role)) return;
        copies[role].Dispose();
        copies.Remove(role);
    }

    private static void Run(StreamWriter output)
    {
        var copies = new Dictionary<char, Snapshot>();
        try
        {
            output.WriteLine("READY");
            string line;
            while (Commands.TryTake(out line, 300000))
            {
                if (line == "DROP A" || line == "DROP W")
                {
                    Drop(copies, line[5]);
                    output.WriteLine(line[5] + " DROPPED");
                }
                else if (line.StartsWith("A ", StringComparison.Ordinal) || line.StartsWith("W ", StringComparison.Ordinal))
                {
                    char role = line[0];
                    Drop(copies, role);
                    try
                    {
                        var path = Utf8.GetString(Convert.FromBase64String(line.Substring(2)));
                        copies[role] = new Snapshot(path, role == 'A');
                        string reference = role == 'A' ? Pins.AndroidFile : Pins.WindowsFile;
                        string match = reference.Length == 0 ? "UNKNOWN" : copies[role].Digest == reference ? "MATCH" : "OTHER";
                        output.WriteLine(role + " LOADED " + copies[role].Data.Length.ToString(CultureInfo.InvariantCulture)
                            + " " + match);
                    }
                    catch { output.WriteLine(role + " INVALID"); }
                }
                else if (line == "CHECK A" || line == "CHECK W" || line == "CHECK AW")
                {
                    string roles = line.Substring(6);
                    if (cancelled || !roles.All(copies.ContainsKey)) break;
                    using (var secret = new Secret())
                    {
                        Application.EnableVisualStyles();
                        Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
                        if (!secret.Ask(roles, () => cancelled) || cancelled) break;
                        output.WriteLine("CHECKING");
                        foreach (var role in roles)
                        {
                            if (cancelled) break;
                            output.WriteLine(new Inspection().Result(copies[role], secret.Pointer));
                            Drop(copies, role);
                        }
                    }
                    output.WriteLine(cancelled ? "CANCELLED" : "DONE");
                    return;
                }
                else break;
            }
            output.WriteLine("CANCELLED");
        }
        finally
        {
            foreach (var copy in copies.Values) copy.Dispose();
        }
    }

    [STAThread]
    public static int Main(string[] args)
    {
        try
        {
            if (args.Length != 0 || !Console.IsInputRedirected || !Console.IsOutputRedirected) return 1;
            new Thread(Receive) { IsBackground = true }.Start();
            using (var output = new StreamWriter(Console.OpenStandardOutput(), Utf8) { AutoFlush = true, NewLine = "\n" })
                Run(output);
            return 0;
        }
        catch { return 1; }
    }
}
