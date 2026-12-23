using System;
using System.IO;
using System.Text;
using System.Security.AccessControl;
using System.Runtime.InteropServices;
using System.Collections.Generic;

internal static class AndroidStore
{
    internal static readonly string Parent = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    internal static readonly string Destination = Path.Combine(Parent, "ScreenAxisSigning");
    private const string Private = "D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)";
    private const string Inherited = "D:(A;ID;FA;;;OW)(A;ID;FA;;;SY)";

    [StructLayout(LayoutKind.Sequential)]
    private struct Attributes { public int Length; public IntPtr Descriptor; public int Inherit; }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern bool CreateDirectory(string path, ref Attributes security);

    private static void Secure(string path, bool directory)
    {
        Kit.Local(path);
        var access = AccessControlSections.Access;
        var acl = directory ? Directory.GetAccessControl(path, access).GetSecurityDescriptorSddlForm(access)
            : File.GetAccessControl(path, access).GetSecurityDescriptorSddlForm(access);
        Kit.Require(acl == (directory ? Private : Inherited), "acl");
    }

    private static void Create(string path)
    {
        var security = new DirectorySecurity();
        security.SetSecurityDescriptorSddlForm(Private);
        var pinned = GCHandle.Alloc(security.GetSecurityDescriptorBinaryForm(), GCHandleType.Pinned);
        try
        {
            var attr = new Attributes { Length = Marshal.SizeOf(typeof(Attributes)), Descriptor = pinned.AddrOfPinnedObject() };
            Kit.Require(CreateDirectory(path, ref attr), "acl");
        }
        finally { pinned.Free(); }
    }

    private static void Save(string path, byte[] bytes, List<string> own)
    {
        using (var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
        {
            own.Add(path);
            output.Write(bytes, 0, bytes.Length);
            output.Flush(true);
        }
        Secure(path, false);
        Kit.Require(Kit.Hash(Kit.Read(path)) == Kit.Hash(bytes), "changed");
    }

    internal static void Install(byte[] encrypted, string parent, Action<string, string> publish)
    {
        string destination = Path.Combine(parent, "ScreenAxisSigning");
        Kit.Local(parent);
        Kit.Require(new DriveInfo(Path.GetPathRoot(parent)).DriveType == DriveType.Fixed, "path");
        foreach (var name in new [] { "TEMP", "TMP", "OneDrive", "OneDriveCommercial", "OneDriveConsumer" })
        {
            var value = Environment.GetEnvironmentVariable(name);
            if (!String.IsNullOrEmpty(value))
                Kit.Require(!(parent + "\\").StartsWith(Path.GetFullPath(value).TrimEnd('\\') + "\\",
                    StringComparison.OrdinalIgnoreCase), "path");
        }
        Kit.Require(!Directory.Exists(destination) && !File.Exists(destination), "exists");
        Kit.Require(Directory.GetFileSystemEntries(parent, "ScreenAxisRestore-*").Length == 0, "partial");
        var id = Guid.NewGuid().ToString("N");
        string stage = Path.Combine(parent, "ScreenAxisRestore-" + id);
        var own = new List<string>();
        Create(stage);
        try
        {
            Secure(stage, true);
            Save(Path.Combine(stage, "creation.id"), Encoding.ASCII.GetBytes(id), own);
            Save(Path.Combine(stage, "created.sha256"), Encoding.ASCII.GetBytes(Kit.Hash(encrypted)), own);
            Save(Path.Combine(stage, Kit.Store), encrypted, own);
            Secure(stage, true);
            publish(stage, destination);
        }
        catch
        {
            Secure(stage, true);
            foreach (var path in own)
            {
                Secure(path, false);
                File.Delete(path);
            }
            Directory.Delete(stage, false);
            throw;
        }
    }
}
