using System;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;

internal static class Pins
{
    internal const string Mode = "LAB", Alias = "screenaxis-android-release";
    internal const string AndroidFile = "", WindowsFile = "";
    internal static string AndroidCert, Start, End, Modulus, Exponent, KeyId, WindowsCert;
}

internal static class BackupReaderLab
{
    private static void Expect(bool condition, string name)
    {
        if (!condition) throw new InvalidDataException(name);
        Console.WriteLine("OK " + name);
    }

    private static void Bytes(string file, byte[] bytes)
    {
        using (var stream = new FileStream(file, FileMode.CreateNew, FileAccess.Write))
            stream.Write(bytes, 0, bytes.Length);
    }

    private static void Fixture(string file, string password, bool android)
    {
        using (var rsa = new RSACng(3072))
        {
            var request = new CertificateRequest("CN=SCREEN AXIS", rsa, HashAlgorithmName.SHA384, RSASignaturePadding.Pkcs1);
            var now = DateTimeOffset.UtcNow.AddMinutes(-3);
            using (var cert = request.CreateSelfSigned(now, now.AddDays(10000)))
            {
                if (android)
                {
                    cert.FriendlyName = Pins.Alias;
                    Pins.AndroidCert = Inspection.Hash(cert.RawData);
                    Pins.Start = Inspection.Utc(cert.NotBefore);
                    Pins.End = Inspection.Utc(cert.NotAfter);
                }
                else
                {
                    var parameters = rsa.ExportParameters(false);
                    Pins.WindowsCert = Inspection.Hash(cert.RawData);
                    Pins.Modulus = Convert.ToBase64String(parameters.Modulus);
                    Pins.Exponent = Convert.ToBase64String(parameters.Exponent);
                    Pins.KeyId = Inspection.Hash(parameters.Modulus);
                }
                Bytes(file, cert.Export(X509ContentType.Pkcs12, password));
                if (android)
                {
                    cert.FriendlyName = "another-alias";
                    Bytes("another.p12", cert.Export(X509ContentType.Pkcs12, password));
                    using (var publicOnly = new X509Certificate2(cert.RawData))
                    {
                        publicOnly.FriendlyName = Pins.Alias;
                        Bytes("missing.p12", publicOnly.Export(X509ContentType.Pkcs12, password));
                    }
                }
            }
        }
    }

    private static string[] Open(Snapshot snapshot, string password)
    {
        var buffer = Marshal.StringToHGlobalUni(password);
        try { return new Inspection().Result(snapshot, buffer).Split(' '); }
        finally { Marshal.ZeroFreeGlobalAllocUnicode(buffer); }
    }

    private static void Refuse(string path)
    {
        try { using (new Snapshot(path, true)) { } }
        catch (InvalidDataException) { return; }
        throw new Exception("accepted-invalid");
    }

    private static void Check()
    {
        string password = "  АбЯ " + Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N") + "  ";
        var phone = Path.GetFullPath("Проба Android.p12");
        var pc = Path.GetFullPath("Проба Windows.pfx");
        Fixture(phone, password, true);
        Fixture(pc, password, false);
        Bytes("empty.p12", new byte[0]);
        Bytes("large.p12", new byte[4194304]);
        Bytes("text.p12", new byte[8]);
        Refuse(Path.GetFullPath("empty.p12"));
        Refuse(Path.GetFullPath("large.p12"));
        Refuse(Path.GetFullPath("text.p12"));
        Refuse(pc);
        Refuse(phone + ":stream.p12");
        Refuse(@"\\nonlocal\share\demo.p12");
        Refuse("relative.p12");
        Refuse(Path.GetFullPath("OneDrive") + @"\demo.p12");
        Expect(true, "file-guards");
        string expected = Inspection.Hash(File.ReadAllBytes(phone));
        byte[] tracked;
        using (var android = new Snapshot(phone, true))
        using (var windows = new Snapshot(pc, false))
        {
            tracked = android.Data;
            var a = Open(android, password);
            var w = Open(windows, password);
            Expect(a.Length == 7 && a[0] == "A" && a[1] == "OK" && a[3] == expected && a[4] == Pins.AndroidCert
                && a[5] == Pins.Start && a[6] == Pins.End && a[2].Split(',').Length == 16, "android-ephemeral");
            Expect(w.Length == 7 && w[0] == "W" && w[1] == "OK" && w[4] == Pins.WindowsCert
                && w[2].Split(',').Length == 13, "windows-ephemeral");
            Expect(Open(android, password.Trim())[1] == "PASSWORD"
                && Open(windows, password.Substring(0, 16))[1] == "PASSWORD", "exact-password");
            using (var wrongAlias = new Snapshot(Path.GetFullPath("another.p12"), true))
                Expect(Open(wrongAlias, password)[1] == "ALIAS", "alias");
            using (var publicOnly = new Snapshot(Path.GetFullPath("missing.p12"), true))
                Expect(Open(publicOnly, password)[1] == "ENTRY", "requires-private-key");
            var pin = Pins.WindowsCert;
            Pins.WindowsCert = Pins.AndroidCert;
            var mismatch = Open(windows, password);
            Expect(mismatch[1] == "CERT" && mismatch[2].Contains("identity")
                && mismatch.Skip(3).All(v => v == "-"), "distinct-key-and-certificate");
            Pins.WindowsCert = pin;
            var foreignFile = Path.GetFullPath("foreign.pfx");
            File.Copy(phone, foreignFile);
            using (var other = new Snapshot(foreignFile, false))
            {
                var foreign = Open(other, password);
                Expect(foreign[1] == "FOREIGN" && foreign.Skip(3).All(v => v == "-"), "foreign-redaction");
            }
            var damaged = File.ReadAllBytes(phone);
            damaged[damaged.Length / 2] ^= 1;
            Bytes("damaged.p12", damaged);
            using (var bad = new Snapshot(Path.GetFullPath("damaged.p12"), true))
                Expect(Open(bad, password)[1] == "PASSWORD" && Open(windows, password)[1] == "OK", "independent-results");
            Expect(expected == Inspection.Hash(File.ReadAllBytes(phone)), "original-unchanged");
            File.Move(phone, "offline.p12");
            File.Copy(pc, phone);
            Expect(Open(android, password)[3] == expected, "snapshot-survives-swap");
        }
        Expect(tracked.All(b => b == 0), "buffer-cleared");
    }

    public static int Main()
    {
        string home = Directory.GetCurrentDirectory();
        string work = Path.Combine(home, "BackupLab-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try
        {
            Directory.SetCurrentDirectory(work);
            Check();
            return 0;
        }
        catch (InvalidDataException error)
        {
            Console.WriteLine("FAILED " + error.Message);
            return 1;
        }
        catch (Exception error)
        {
            Console.WriteLine("FAILED " + error.GetType().Name);
            return 1;
        }
        finally
        {
            Directory.SetCurrentDirectory(home);
            foreach (var file in new [] { "Проба Android.p12", "Проба Windows.pfx", "another.p12", "missing.p12",
                "empty.p12", "large.p12", "text.p12", "foreign.pfx", "damaged.p12", "offline.p12" })
                File.Delete(Path.Combine(work, file));
            Directory.Delete(work);
        }
    }
}
