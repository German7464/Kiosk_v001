using System;
using System.IO;
using System.Linq;
using System.Globalization;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;

internal sealed class Backup : IDisposable
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Blob { internal int Length; internal IntPtr Bytes; }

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
    private static extern bool CertAddCertificateContextToStore(IntPtr store, IntPtr certificate, int disposition, IntPtr result);
    [DllImport("crypt32.dll")]
    private static extern bool CryptVerifyCertificateSignatureEx(IntPtr provider, int encoding,
        int subjectType, IntPtr subject, int issuerType, IntPtr issuer, int flags, IntPtr extra);

    private readonly byte[] data;
    private readonly SecureString password;
    private readonly string thumbprint;
    private readonly Kit kit;
    internal readonly string Source;
    internal readonly bool Android;
    internal readonly string Fingerprint;
    internal readonly DateTime Expiry;

    private static string Utc(DateTime date)
    {
        return date.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);
    }

    private IntPtr Pfx(bool persist)
    {
        var handle = GCHandle.Alloc(data, GCHandleType.Pinned);
        IntPtr pointer = IntPtr.Zero;
        try
        {
            var blob = new Blob { Length = data.Length, Bytes = handle.AddrOfPinnedObject() };
            pointer = Marshal.SecureStringToGlobalAllocUnicode(password);
            Kit.Require(PFXVerifyPassword(ref blob, pointer, 0), "password");
            const int AlwaysCng = 0x200, NoPersist = 0x8000, UserKeySet = 0x1000;
            var store = PFXImportCertStore(ref blob, pointer, AlwaysCng | UserKeySet | (persist ? 0 : NoPersist));
            Kit.Require(store != IntPtr.Zero, persist ? "install" : "entry");
            return store;
        }
        finally
        {
            if (pointer != IntPtr.Zero) Marshal.ZeroFreeGlobalAllocUnicode(pointer);
            handle.Free();
        }
    }

    private void Compare(X509Certificate2 certificate)
    {
        using (var rsa = certificate.GetRSAPrivateKey() as RSACng)
        using (var pub = certificate.GetRSAPublicKey())
        {
            Kit.Require(certificate.HasPrivateKey && rsa != null && pub != null && rsa.Key.IsEphemeral, "entry");
            var actual = rsa.ExportParameters(false);
            var expected = pub.ExportParameters(false);
            Kit.Require(actual.Modulus.SequenceEqual(expected.Modulus)
                && actual.Exponent.SequenceEqual(expected.Exponent) && rsa.KeySize >= 3072, "entry");
            if (Android)
            {
                Kit.Require(Kit.Hash(certificate.RawData) == kit.Cert && certificate.FriendlyName == Kit.Alias
                    && certificate.Subject == "CN=SCREEN AXIS" && certificate.Issuer == certificate.Subject
                    && certificate.SignatureAlgorithm.Value == "1.2.840.113549.1.1.12"
                    && rsa.KeySize == kit.Bits && Utc(certificate.NotBefore) == kit.Start && Utc(certificate.NotAfter) == kit.End
                    && (certificate.NotAfter.ToUniversalTime() - certificate.NotBefore.ToUniversalTime()).Days >= 10000
                    && CryptVerifyCertificateSignatureEx(IntPtr.Zero, 1, 2, certificate.Handle, 2, certificate.Handle, 0, IntPtr.Zero),
                    "identity");
            }
            else
                Kit.Require(Convert.ToBase64String(actual.Modulus) == kit.Modulus
                    && Convert.ToBase64String(actual.Exponent) == kit.Exponent && Kit.Hash(actual.Modulus) == kit.KeyId, "identity");
            Kit.Require(certificate.NotBefore.ToUniversalTime() <= DateTime.UtcNow
                && certificate.NotAfter.ToUniversalTime() >= DateTime.UtcNow, "date");
        }
    }

    internal Backup(Kit verified, string source, bool android, SecureString secret)
    {
        kit = verified;
        Source = Path.GetFullPath(source);
        Android = android;
        Kit.Require(android ? Path.GetFileName(Source) == Kit.Store :
            String.Equals(Path.GetExtension(Source), ".pfx", StringComparison.OrdinalIgnoreCase), "name");
        Kit.Require(secret.Length > 0, "password");
        data = Kit.Read(Source);
        password = secret.Copy();
        IntPtr store = IntPtr.Zero, item = IntPtr.Zero;
        try
        {
            Kit.Require(X509Certificate2.GetCertContentType(data) == X509ContentType.Pkcs12, "entry");
            store = Pfx(false);
            item = CertEnumCertificatesInStore(store, IntPtr.Zero);
            Kit.Require(item != IntPtr.Zero, "entry");
            using (var certificate = new X509Certificate2(item))
            {
                item = CertEnumCertificatesInStore(store, item);
                Kit.Require(item == IntPtr.Zero, "entry");
                Compare(certificate);
                Fingerprint = Kit.Hash(certificate.RawData);
                thumbprint = certificate.Thumbprint;
                Expiry = certificate.NotAfter.ToUniversalTime();
            }
        }
        catch
        {
            Dispose();
            throw;
        }
        finally
        {
            if (item != IntPtr.Zero) CertFreeCertificateContext(item);
            if (store != IntPtr.Zero) CertCloseStore(store, 0);
        }
    }

    private void ConfirmWindows(X509Certificate2 certificate)
    {
        using (var key = certificate.GetRSAPrivateKey() as RSACng)
        {
            Kit.Require(key != null && !key.Key.IsMachineKey && !key.Key.IsEphemeral
                && Kit.Hash(certificate.RawData) == Fingerprint, "install");
            var value = key.ExportParameters(false);
            Kit.Require(Kit.Hash(value.Modulus) == kit.KeyId
                && Convert.ToBase64String(value.Exponent) == kit.Exponent, "install");
        }
    }

    private void InstallWindows()
    {
        using (var personal = new X509Store(StoreName.My, StoreLocation.CurrentUser))
        {
            personal.Open(OpenFlags.ReadWrite | OpenFlags.OpenExistingOnly);
            Kit.Require(personal.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, false).Count == 0, "exists");
            var store = Pfx(true);
            try
            {
                var item = CertEnumCertificatesInStore(store, IntPtr.Zero);
                Kit.Require(item != IntPtr.Zero, "install");
                try
                {
                    using (var certificate = new X509Certificate2(item))
                    {
                        ConfirmWindows(certificate);
                        const int AddNew = 1;
                        Kit.Require(CertAddCertificateContextToStore(personal.StoreHandle, item, AddNew, IntPtr.Zero), "install");
                    }
                }
                finally { CertFreeCertificateContext(item); }
            }
            finally { CertCloseStore(store, 0); }
        }
        using (var check = new X509Store(StoreName.My, StoreLocation.CurrentUser))
        {
            check.Open(OpenFlags.ReadOnly | OpenFlags.OpenExistingOnly);
            var copies = check.Certificates.Find(X509FindType.FindByThumbprint, thumbprint, false);
            Kit.Require(copies.Count == 1, "install");
            using (var cert = copies[0])
                ConfirmWindows(cert);
        }
    }

    internal void Restore(bool confirmed)
    {
        Kit.Require(confirmed, "cancel");
        Kit.Check();
        Kit.Require(data.SequenceEqual(Kit.Read(Source)), "changed");
        if (Android) AndroidStore.Install(data, AndroidStore.Parent, Directory.Move);
        else InstallWindows();
    }

    public void Dispose()
    {
        password.Dispose();
        Array.Clear(data, 0, data.Length);
    }
}
