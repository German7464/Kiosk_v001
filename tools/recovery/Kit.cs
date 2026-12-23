using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;

internal sealed class Kit
{
    internal const string Program = "ScreenAxisRecovery.exe";
    internal const string Policy = "Identity.txt";
    internal const string Help = "START.txt";
    internal const string Sums = "SHA256SUMS.txt";
    internal const string Alias = "screenaxis-android-release";
    internal const string Store = "ScreenAxis-Android.p12";
    internal const string Android = "org.screenaxis.client";
    internal static readonly string Root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
    internal readonly string Cert, Start, End, Modulus, Exponent, KeyId;
    internal readonly int Bits;

    internal static string Hash(byte[] bytes)
    {
        using (var sha = SHA256.Create())
            return BitConverter.ToString(sha.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    internal static void Require(bool ok, string error)
    {
        if (!ok) throw new InvalidDataException(error);
    }

    internal static void Local(string file)
    {
        string path = Path.GetFullPath(file);
        Require(path.Length > 2 && path[1] == ':' && path.IndexOf(':', 2) < 0, "path");
        var type = new DriveInfo(path.Substring(0, 3)).DriveType;
        Require(type == DriveType.Fixed || type == DriveType.Removable, "path");
        while (path != null)
        {
            Require((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0, "path");
            path = Path.GetDirectoryName(path);
        }
    }

    internal static byte[] Read(string file)
    {
        Local(file);
        using (var input = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.Read))
        {
            Require(input.Length > 0 && input.Length < 4194304, "size");
            using (var reader = new BinaryReader(input))
            {
                var data = reader.ReadBytes((int)input.Length);
                Require(input.Length == data.Length, "size");
                return data;
            }
        }
    }

    internal static Kit Check()
    {
        string[] names = { Program, Policy, Help };
        Require(Directory.GetFileSystemEntries(Root).Length == 4, "inventory");
        var listing = new StringBuilder();
        byte[] policy = null;
        foreach (var name in names)
        {
            var bytes = Read(Path.Combine(Root, name));
            string hash = Hash(bytes);
            if (name == Policy)
            {
                Require(hash == Pins.PolicyHash, "inventory");
                policy = bytes;
            }
            if (name == Help) Require(hash == Pins.HelpHash, "inventory");
            listing.Append(hash + "  " + name + "\r\n");
        }
        Require(Read(Path.Combine(Root, Sums)).SequenceEqual(Encoding.ASCII.GetBytes(listing.ToString())), "inventory");
        return new Kit(policy);
    }

    private Kit(byte[] policy)
    {
        var fields = Encoding.ASCII.GetString(policy).Split(new string[] { "\r\n" },
            StringSplitOptions.RemoveEmptyEntries).Select(line => line.Split(new char[] { '=' }, 2))
            .ToDictionary(pair => pair[0], pair => pair[1]);
        Require(fields["mode"] == Pins.Mode && fields["android"] == Android && fields["alias"] == Alias, "inventory");
        Cert = fields["certificate_sha256"];
        Start = fields["from"];
        End = fields["to"];
        Bits = int.Parse(fields["bits"]);
        Modulus = fields["modulus"];
        Exponent = fields["exponent"];
        KeyId = fields["windows_modulus_sha256"];
        Require(Hash(Convert.FromBase64String(Modulus)) == KeyId && Bits >= 3072 && Exponent == "AQAB", "inventory");
    }
}
