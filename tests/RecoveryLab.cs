using System;
using System.IO;
using System.Linq;
using System.Diagnostics;
using System.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;

internal static class Pins
{
    internal const string Mode = "LAB";
    internal static string PolicyHash, HelpHash;
}

internal static class RecoveryLab
{
    private static void Pass(string name)
    {
        Console.WriteLine("OK " + name);
    }

    private static void Reject(string name, Action operation)
    {
        try { operation(); }
        catch (Exception ex)
        {
            if (!(ex is InvalidDataException || ex is CryptographicException || ex is IOException)) throw;
            Pass(name);
            return;
        }
        throw new Exception("accepted-" + name);
    }

    private static void Assert(bool valid, string name)
    {
        if (!valid) throw new Exception(name);
        Pass(name);
    }

    private static string Time(DateTime value)
    {
        return value.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'");
    }

    private static byte[] Fixture(string password, bool android)
    {
        using (var rsa = new RSACng(3072))
        {
            var request = new CertificateRequest("CN=SCREEN AXIS", rsa, HashAlgorithmName.SHA384, RSASignaturePadding.Pkcs1);
            var now = DateTimeOffset.UtcNow.AddMinutes(-3);
            using (var cert = request.CreateSelfSigned(now, now.AddDays(10000)))
            {
                if (android) cert.FriendlyName = Kit.Alias;
                return cert.Export(X509ContentType.Pkcs12, password);
            }
        }
    }

    private static void Prepare(X509Certificate2 android, X509Certificate2 windows)
    {
        using (var pub = windows.GetRSAPublicKey())
        {
            byte[] modulus = pub.ExportParameters(false).Modulus;
            var fields = new [] { "mode=LAB", "android=" + Kit.Android, "alias=" + Kit.Alias,
                "certificate_sha256=" + Kit.Hash(android.RawData), "from=" + Time(android.NotBefore),
                "to=" + Time(android.NotAfter), "bits=3072", "modulus=" + Convert.ToBase64String(modulus),
                "exponent=AQAB", "windows_modulus_sha256=" + Kit.Hash(modulus) };
            File.WriteAllBytes(Kit.Policy, Encoding.ASCII.GetBytes(String.Join("\r\n", fields)));
        }
        File.WriteAllText(Kit.Help, "LAB");
        Pins.PolicyHash = Kit.Hash(Kit.Read(Kit.Policy));
        Pins.HelpHash = Kit.Hash(Kit.Read(Kit.Help));
        Sums();
    }

    private static void Sums()
    {
        string sums = "";
        foreach (var file in new [] { Kit.Program, Kit.Policy, Kit.Help })
            sums += Kit.Hash(Kit.Read(file)) + "  " + file + "\r\n";
        File.WriteAllBytes(Kit.Sums, Encoding.ASCII.GetBytes(sums));
    }

    private static void Owner(string folder, SecureString secret, string android, string windows)
    {
        var path = Path.Combine(folder, Kit.Program);
        using (var probe = Process.Start(new ProcessStartInfo(path, "--check") { UseShellExecute = false, WorkingDirectory = folder }))
            Assert(probe.WaitForExit(12000) && probe.ExitCode == 0, "owner-start-inventory");
        var assembly = Assembly.LoadFile(path);
        var verified = assembly.GetType("Kit").GetMethod("Check", BindingFlags.NonPublic | BindingFlags.Static).Invoke(null, null);
        var constructor = assembly.GetType("Backup").GetConstructors(BindingFlags.Instance | BindingFlags.NonPublic).Single();
        foreach (var name in new [] { android, windows })
        {
            try
            {
                using ((IDisposable)constructor.Invoke(new object[] { verified, name, name == android, secret }))
                    throw new Exception("owner-trust");
            }
            catch (TargetInvocationException error)
            {
                if (error.InnerException.Message != "identity") throw;
                Pass("owner-rejects-" + Path.GetExtension(name));
            }
        }
    }

    private static int Entries()
    {
        using (var store = new X509Store(StoreName.My, StoreLocation.CurrentUser))
        {
            store.Open(OpenFlags.ReadOnly | OpenFlags.OpenExistingOnly);
            return store.Certificates.Count;
        }
    }

    private static void Exercise(string owner, string work, bool guest)
    {
        var phone = Path.Combine(work, Kit.Store);
        var windows = Path.Combine(work, "test.pfx");
        string password = guest ? Guid.NewGuid().ToString("N") : Console.ReadLine();
        if (guest)
            using (var stream = new BinaryWriter(new FileStream(phone, FileMode.CreateNew))) stream.Write(Fixture(password, true));
        using (var stream = new BinaryWriter(new FileStream(windows, FileMode.CreateNew))) stream.Write(Fixture(password, false));
        var phoneData = Kit.Read(phone);
        var pcData = Kit.Read(windows);
        using (var a = new X509Certificate2(phoneData, password, X509KeyStorageFlags.EphemeralKeySet))
        using (var w = new X509Certificate2(pcData, password, X509KeyStorageFlags.EphemeralKeySet))
            Prepare(a, w);
        var verified = Kit.Check();
        using (var secret = new SecureString())
        {
            foreach (char c in password) secret.AppendChar(c);
            int initial = guest ? Entries() : 0;
            Owner(owner, secret, phone, windows);
            if (!guest)
            {
                var other = Path.Combine(work, "alias", Kit.Store);
                Reject("wrong-keytool-alias", () => new Backup(verified, other, true, secret).Dispose());
            }
            using (var bad = new SecureString())
            {
                bad.AppendChar('x');
                Reject("bad-password-android", () => new Backup(verified, phone, true, bad).Dispose());
                Reject("bad-password-windows", () => new Backup(verified, windows, false, bad).Dispose());
            }
            var scratch = Path.Combine(work, "negative");
            Directory.CreateDirectory(scratch);
            foreach (var source in new [] { phone, windows })
            {
                bool mobile = source == phone;
                var file = Path.Combine(scratch, Path.GetFileName(source));
                File.WriteAllBytes(file, Fixture(password, mobile));
                Reject("foreign-" + Path.GetExtension(file), () => new Backup(verified, file, mobile, secret).Dispose());
                var damaged = Kit.Read(source);
                damaged[damaged.Length / 2] ^= 1;
                File.WriteAllBytes(file, damaged);
                Reject("damaged-" + Path.GetExtension(file), () => new Backup(verified, file, mobile, secret).Dispose());
                File.Delete(file);
            }
            var policy = Kit.Read(Kit.Policy);
            File.AppendAllText(Kit.Policy, "tampered");
            Sums();
            Reject("policy-even-with-new-sums", () => Kit.Check());
            File.WriteAllBytes(Kit.Policy, policy);
            Sums();
            File.Move(Kit.Help, Path.Combine(work, "guide"));
            Reject("missing-file", () => Kit.Check());
            File.Move(Path.Combine(work, "guide"), Kit.Help);
            using (var android = new Backup(Kit.Check(), phone, true, secret))
            using (var win = new Backup(Kit.Check(), windows, false, secret))
            {
                Pass("both-ephemeral-entries");
                Reject("cancel-android", () => android.Restore(false));
                Reject("cancel-windows", () => win.Restore(false));
                var mutable = Path.Combine(scratch, Kit.Store);
                File.Copy(phone, mutable);
                using (var pending = new Backup(verified, mutable, true, secret))
                {
                    File.WriteAllBytes(mutable, pcData);
                    Reject("substitution-after-inspection", () => pending.Restore(true));
                }
                File.Delete(mutable);
                string broken = Path.Combine(scratch, "interrupted");
                Directory.CreateDirectory(broken);
                Reject("interruption", () => AndroidStore.Install(phoneData, broken, delegate(string stage, string target)
                {
                    if (Directory.GetFiles(stage).Length != 3) throw new Exception("incomplete-stage");
                    throw new IOException("interrupted");
                }));
                Assert(Directory.GetFileSystemEntries(broken).Length == 0, "cleaned-interruption");
                var leftover = Directory.CreateDirectory(Path.Combine(broken, "ScreenAxisRestore-" + Guid.NewGuid().ToString("N")));
                Reject("abandoned-stage", () => AndroidStore.Install(phoneData, broken, Directory.Move));
                Assert(leftover.Exists, "kept-abandoned-stage");
                var parent = guest ? AndroidStore.Parent : work;
                string dest = Path.Combine(parent, "ScreenAxisSigning");
                Assert(!Directory.Exists(dest), "verify-left-no-store");
                string partial = Path.Combine(scratch, "ScreenAxisSigning");
                Directory.CreateDirectory(partial);
                File.WriteAllText(Path.Combine(partial, "creation.id"), "interrupted");
                Reject("interrupted-occupied", () => AndroidStore.Install(phoneData, scratch, Directory.Move));
                Assert(Directory.GetFiles(partial).Length == 1, "preserved-partial");
                if (guest) android.Restore(true);
                else AndroidStore.Install(phoneData, parent, Directory.Move);
                Assert(Kit.Read(Path.Combine(dest, Kit.Store)).SequenceEqual(phoneData)
                    && File.ReadAllText(Path.Combine(dest, "created.sha256")) == Kit.Hash(phoneData)
                    && Regex.IsMatch(File.ReadAllText(Path.Combine(dest, "creation.id")), "^[0-9a-f]{32}$"),
                    "android-restored");
                Reject("existing-android", () => AndroidStore.Install(phoneData, parent, Directory.Move));
                Assert(Directory.GetDirectories(parent, "ScreenAxisRestore-*").Length == 0, "no-stage");
                if (guest)
                {
                    Assert(Entries() == initial, "verify-no-windows-installation");
                    win.Restore(true);
                    Assert(Entries() == initial + 1, "one-windows-entry");
                    Pass("windows-installed-current-user-readback");
                    Reject("existing-windows", () => win.Restore(true));
                }
            }
        }
        Assert(Kit.Read(phone).SequenceEqual(phoneData) && Kit.Read(windows).SequenceEqual(pcData), "unchanged-both");
    }

    public static int Main(string[] args)
    {
        try
        {
            bool guest = args.Length == 1 && Environment.MachineName.ToUpperInvariant() == "PC4"
                && Regex.IsMatch(Environment.UserName, "^AxRec[0-9a-f]{12}$", RegexOptions.IgnoreCase);
            bool local = args.Length == 2 && args[1] == "java-fixture" && Console.IsInputRedirected;
            if (!guest && !local) return 4;
            if (Path.GetFileName(Assembly.GetExecutingAssembly().Location) != Kit.Program)
            {
                var lab = Path.Combine(Kit.Root, "LAB");
                Kit.Require(!Directory.Exists(lab), "exists");
                Directory.CreateDirectory(lab);
                var target = Path.Combine(lab, Kit.Program);
                File.Copy(Assembly.GetExecutingAssembly().Location, target);
                using (var run = Process.Start(new ProcessStartInfo(target, "\"" + Path.GetFullPath(args[0]) + "\"" +
                    (local ? " java-fixture" : "")) { WorkingDirectory = lab, UseShellExecute = false, RedirectStandardInput = local }))
                {
                    if (local) { run.StandardInput.WriteLine(Console.ReadLine()); run.StandardInput.Close(); }
                    if (!run.WaitForExit(90000)) return 3;
                    return run.ExitCode;
                }
            }
            Directory.SetCurrentDirectory(Kit.Root);
            Exercise(args[0], Directory.GetParent(Kit.Root).FullName, guest);
            return 0;
        }
        catch (Exception error)
        {
            var category = Regex.IsMatch(error.Message, "^[a-zA-Z0-9-]+$") ? error.Message : "system";
            Console.WriteLine("FAILED " + error.GetType().Name + " " + category + " " + error.HResult + " " + error.TargetSite.Name);
            return 1;
        }
    }
}
