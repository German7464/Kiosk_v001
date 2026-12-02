using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

public sealed class ViewFile {
    public string path { get; set; }
    public long size { get; set; }
    public string sha256 { get; set; }
}
public sealed class ViewDescriptor {
    public int schema_version { get; set; }
    public string renderer { get; set; }
    public string revision { get; set; }
    public string mode { get; set; }
    public string package_sha256 { get; set; }
    public int feed_version { get; set; }
    public List<ViewFile> files { get; set; }
}

public sealed class LocalView {
    public const string Origin = "https://kiosk.invalid";
    public readonly Dictionary<string, ViewFile> Files = new Dictionary<string, ViewFile>(StringComparer.Ordinal);
    readonly string root;
    public readonly string Key, PackageIdentity, Mode, Renderer, Kind;
    public readonly bool Feed;

    public static string PlainDirectory(string value) {
        string full = Path.GetFullPath(value);
        for (DirectoryInfo item = new DirectoryInfo(full); item != null; item = item.Parent) {
            if (item.Exists && (item.Attributes & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("unsafe_directory");
        }
        return full;
    }

    public static string Digest(byte[] bytes) {
        using (SHA256 hash = SHA256.Create())
            return BitConverter.ToString(hash.ComputeHash(bytes)).Replace("-", "").ToLowerInvariant();
    }

    string FilePath(string relative) {
        if (String.IsNullOrEmpty(relative) || relative.Contains("\\") || relative.Contains(":"))
            throw new InvalidDataException("unsafe_file");
        string path = root;
        foreach (string part in relative.Split('/')) {
            if (part.Length == 0 || part == "." || part == ".." || part.EndsWith(".") || part.EndsWith(" "))
                throw new InvalidDataException("unsafe_file");
            path = Path.Combine(path, part);
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidDataException("unsafe_file");
        }
        return path;
    }

    public static string Mime(string path) {
        if (path == "index.html") return "text/html; charset=utf-8";
        if (path == "events.js") return "text/javascript; charset=utf-8";
        if (path == "events.css") return "text/css; charset=utf-8";
        if (path == "page_display.js" || path == "page_bootstrap.js") return "text/javascript; charset=utf-8";
        if (path == "page_display.css") return "text/css; charset=utf-8";
        if (!path.StartsWith("static/uploads/", StringComparison.Ordinal)) return null;
        switch (Path.GetExtension(path).ToLowerInvariant()) {
            case ".mp4": return path.StartsWith("static/uploads/mvp/", StringComparison.Ordinal) ? "video/mp4" : null;
            case ".jpg": case ".jpeg": return "image/jpeg";
            case ".png": return "image/png";
            case ".webp": return "image/webp";
            case ".gif": return "image/gif";
            case ".bmp": return "image/bmp";
            case ".ico": return "image/x-icon";
            default: return null;
        }
    }

    public LocalView(string directory) {
        root = PlainDirectory(directory);
        string descriptor = FilePath("view.json");
        if (new FileInfo(descriptor).Length > 2 * 1024 * 1024) throw new InvalidDataException("view_limit");
        var serializer = new JavaScriptSerializer { MaxJsonLength = 2 * 1024 * 1024, RecursionLimit = 32 };
        var view = serializer.Deserialize<ViewDescriptor>(File.ReadAllText(descriptor, Encoding.UTF8));
        if (view == null || view.schema_version != 1 ||
            (view.renderer != "events-v1" && view.renderer != "pages-v1") ||
            (view.mode != "kiosk" && view.mode != "tv") || String.IsNullOrEmpty(view.revision) ||
            view.files == null || view.files.Count < 3 || view.files.Count > 10000)
            throw new InvalidDataException("invalid_view");
        Key = Path.GetFileName(root);
        PackageIdentity = view.package_sha256 ?? "";
        Mode = view.mode;
        Renderer = view.renderer;
        Kind = view.renderer == "pages-v1" ? "pages" : "events";
        long total = 0;
        var portable = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (ViewFile entry in view.files) {
            if (entry == null || entry.path == null || Mime(entry.path) == null || !portable.Add(entry.path) ||
                entry.size < 0 || entry.size > 64 * 1024 * 1024 || entry.sha256 == null ||
                !System.Text.RegularExpressions.Regex.IsMatch(entry.sha256, "\\A[0-9a-f]{64}\\z"))
                throw new InvalidDataException("invalid_inventory");
            total += entry.size;
            if (total > 128 * 1024 * 1024) throw new InvalidDataException("view_limit");
            Files.Add(entry.path, entry);
            Read(entry.path);
        }
        if (Kind == "pages") {
            if (!Files.ContainsKey("index.html") || !Files.ContainsKey("page_display.js") ||
                !Files.ContainsKey("page_display.css") || !Files.ContainsKey("page_bootstrap.js"))
                throw new InvalidDataException("renderer_mismatch");
            string js = Files["page_display.js"].sha256, css = Files["page_display.css"].sha256;
            bool current = js == "@PAGE_RENDERER_JS_SHA256@" && css == "@PAGE_RENDERER_CSS_SHA256@";
            bool previous = js == "3528358ae2bb2f8a85d2c5f58fed6ba8b1c98ea37d842931460657e6f063e20d" &&
                            css == "d3fd8af903cacb3e5e5d33df69663002bfb3a9157f432997e448c8d8266a54cf";
            bool previousFeed = (js == "1229727835b7380de56380bc8f007dabb7c51deccc96382b52903d8fa017e95d" ||
                                 js == "72f3425ef1dba90feb45acc3ec334ab697e60a9422a2824ce37b6edc5c1628bb") &&
                                css == "0ca6ba0516200fe629fefff12036b07955dac11734afcaa3bbcb49ce0a77c763";
            if ((!current && !previous && !previousFeed) ||
                (view.feed_version != 0 && (view.feed_version != 1 || (!current && !previousFeed))))
                throw new InvalidDataException("renderer_mismatch");
            Feed = view.feed_version == 1;
        } else if (!Files.ContainsKey("index.html") || !Files.ContainsKey("events.js") ||
                   !Files.ContainsKey("events.css") ||
                   Files["events.js"].sha256 != "@RENDERER_JS_SHA256@" ||
                   Files["events.css"].sha256 != "@RENDERER_CSS_SHA256@" || view.feed_version != 0)
            throw new InvalidDataException("renderer_mismatch");
    }

    public byte[] Read(string relative) {
        ViewFile entry = Files[relative];
        string filename = FilePath(relative);
        using (FileStream input = File.OpenRead(filename)) {
            if (input.Length != entry.size) throw new InvalidDataException("view_integrity");
            byte[] bytes = new byte[(int)entry.size];
            int offset = 0;
            while (offset < bytes.Length) {
                int count = input.Read(bytes, offset, bytes.Length - offset);
                if (count == 0) throw new InvalidDataException("view_integrity");
                offset += count;
            }
            if (input.ReadByte() != -1 || Digest(bytes) != entry.sha256) throw new InvalidDataException("view_integrity");
            return bytes;
        }
    }

    public FileStream OpenVideo(string relative) {
        ViewFile entry = Files[relative];
        if (Kind != "pages" || Mime(relative) != "video/mp4" || entry.size <= 0 ||
            entry.size > 25 * 1024 * 1024) throw new InvalidDataException("video_refused");
        var input = new FileStream(FilePath(relative), FileMode.Open, FileAccess.Read, FileShare.Read);
        try {
            using (var hash = SHA256.Create()) {
                string digest = BitConverter.ToString(hash.ComputeHash(input)).Replace("-", "").ToLowerInvariant();
                if (input.Length != entry.size || digest != entry.sha256)
                    throw new InvalidDataException("view_integrity");
            }
            input.Position = 0;
            return input;
        } catch {
            input.Dispose();
            throw;
        }
    }

    public string AllowedPath(string address, string method) {
        Uri uri;
        if (method != "GET" || !Uri.TryCreate(address, UriKind.Absolute, out uri) || uri.Scheme != "https" ||
            uri.Host != "kiosk.invalid" || uri.Port != 443 || uri.UserInfo.Length != 0 ||
            uri.Query.Length != 0 || uri.Fragment.Length != 0) return null;
        string path = Uri.UnescapeDataString(uri.AbsolutePath).TrimStart('/');
        return Files.ContainsKey(path) ? path : null;
    }
}

public static class OfflineDisplay {
    [STAThread]
    public static int Main(string[] args) {
        try {
            if (args.Length == 2 && args[0] == "--check-diagnostic-store") {
                NativeDiagnostics.Prepare(args[1]);
                return 0;
            }
            if (args.Length == 5 && args[0] == "--check-storage") {
                RuntimeStorage.Separate(args[1], args[2], args[3], args[4]);
                for (int i = 1; i < args.Length; i++) RuntimeStorage.CheckRoot(args[i]);
                return 0;
            }
            if (args.Length == 2 && args[0] == "--check-view") {
                var view = new LocalView(args[1]);
                if (view.AllowedPath(LocalView.Origin + "/index.html", "GET") != "index.html" ||
                    view.AllowedPath("https://example.com/index.html", "GET") != null ||
                    view.AllowedPath("file:///C:/Windows/win.ini", "GET") != null ||
                    view.AllowedPath(LocalView.Origin + "/view.json", "GET") != null ||
                    view.AllowedPath(LocalView.Origin + "/index.html", "POST") != null ||
                    view.AllowedPath(LocalView.Origin + "/index.html?x=1", "GET") != null ||
                    view.AllowedPath(LocalView.Origin + "/%2e%2e/secrets.txt", "GET") != null)
                    throw new InvalidDataException("policy_failed");
                Console.WriteLine("view_integrity_and_origin_policy_pass");
                return 0;
            }
            // Packaged policy check for the in-app administration profile/origin.
            if (args.Length == 4 && args[0] == "--check-admin-policy") {
                if (AdminWindow.ParseOrigin(args[1]) == null) {
                    Console.WriteLine("admin_policy_refused"); return AdminWindow.ExitPolicy;
                }
                try { AdminWindow.ValidateProfiles(args[2], args[3]); }
                catch (InvalidDataException) { Console.WriteLine("admin_policy_refused"); return AdminWindow.ExitPolicy; }
                Console.WriteLine("admin_policy_pass");
                return 0;
            }
            // In-app administration: existing server-rendered pages in an isolated
            // WebView2 profile. The origin comes only from the connection UI's
            // verified saved anchor; no credential or URL is supplied here.
            if (args.Length >= 2 && args[0] == "--admin") {
                string originValue = null, profileValue = null, displayValue = null;
                string diagnosticStore = null;
                int diagnosticPort = 0;
                string diagnosticHostMap = null;
                int index = 1;
                while (index < args.Length) {
                    if (index + 1 >= args.Length) return AdminWindow.ExitPolicy;
                    string name = args[index], value = args[index + 1];
                    if (name == "--origin" && originValue == null) originValue = value;
                    else if (name == "--profile" && profileValue == null) profileValue = value;
                    else if (name == "--display-profile" && displayValue == null) displayValue = value;
                    else if (name == "--diagnostic-store" && diagnosticStore == null) diagnosticStore = value;
                    else if (name == "--diagnostic-port" && diagnosticPort == 0) {
                        if (!int.TryParse(value, out diagnosticPort) || diagnosticPort < 1024 || diagnosticPort > 65535)
                            return AdminWindow.ExitPolicy;
                    } else if (name == "--diagnostic-host-map" && diagnosticHostMap == null) {
                        string[] pair = value.Split('=');
                        System.Net.IPAddress address;
                        if (pair.Length != 2 || pair[0].Length == 0 || pair[0].Length > 253 ||
                            !System.Text.RegularExpressions.Regex.IsMatch(pair[0], "\\A[A-Za-z0-9.-]+\\z") ||
                            !System.Net.IPAddress.TryParse(pair[1], out address))
                            return AdminWindow.ExitPolicy;
                        diagnosticHostMap = pair[0] + " " + pair[1];
                    } else return AdminWindow.ExitPolicy;
                    index += 2;
                }
                if (diagnosticHostMap != null && diagnosticPort == 0) return AdminWindow.ExitPolicy;
                if (originValue == null || profileValue == null || displayValue == null) return AdminWindow.ExitPolicy;
                var verifiedOrigin = AdminWindow.ParseOrigin(originValue);
                if (verifiedOrigin == null) return AdminWindow.ExitPolicy;
                NativeDiagnostics.Start(diagnosticStore, "admin");
                string adminProfile;
                try { adminProfile = AdminWindow.ValidateProfiles(profileValue, displayValue); }
                catch (InvalidDataException) {
                    NativeDiagnostics.Record("windows_lifecycle", "storage_refused", "warning", "storage");
                    Console.Error.WriteLine("admin_storage_refused"); return AdminWindow.ExitStorage;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                AdminWindow admin;
                try { admin = new AdminWindow(verifiedOrigin, adminProfile, displayValue, diagnosticPort, diagnosticHostMap); }
                catch (InvalidDataException error) {
                    Console.Error.WriteLine(error.Message);
                    return error.Message == "admin_already_open" ? AdminWindow.ExitBusy : AdminWindow.ExitStorage;
                }
                catch (IOException) { Console.Error.WriteLine("admin_already_open"); return AdminWindow.ExitBusy; }
                Application.Run(admin);
                admin.FinishCleanup();
                return admin.StartupFailed ? 1 : 0;
            }
            if (args.Length < 4 || args[0] != "--view" || args[2] != "--profile") return 2;
            bool diagnostics = false, visitorBridge = false;
            string session = "", cacheRoot = "";
            string displayDiagnosticStore = null;
            for (int i = 4; i < args.Length; i++) {
                if (args[i] == "--diagnostics" && !diagnostics) diagnostics = true;
                else if (args[i] == "--feed-bridge" && !visitorBridge) visitorBridge = true;
                else if (args[i] == "--diagnostic-store" && displayDiagnosticStore == null && i + 1 < args.Length)
                    displayDiagnosticStore = args[++i];
                else if (args[i] == "--session" && session.Length == 0 && i + 1 < args.Length) {
                    session = args[++i];
                    if (!System.Text.RegularExpressions.Regex.IsMatch(session, "\\A[0-9a-f]{32}\\z")) return 2;
                } else if (args[i] == "--cache-root" && cacheRoot.Length == 0 && i + 1 < args.Length) {
                    cacheRoot = LocalView.PlainDirectory(args[++i]);
                } else return 2;
            }
            if (cacheRoot.Length != 0) {
                string viewParent = Path.GetDirectoryName(Path.GetFullPath(args[1]));
                if (session.Length == 0 ||
                        (!String.Equals(viewParent, cacheRoot, StringComparison.OrdinalIgnoreCase) &&
                         !String.Equals(viewParent, Path.Combine(cacheRoot, "pages"), StringComparison.OrdinalIgnoreCase)))
                    return 2;
            }
            if (visitorBridge && cacheRoot.Length == 0) return 2;
            NativeDiagnostics.Start(displayDiagnosticStore, "display");
            var content = new LocalView(args[1]);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            string profile = RuntimeStorage.CheckRoot(args[3]);
            RuntimeStorage.Separate(profile, Path.GetFullPath(args[1]));
            if (cacheRoot.Length != 0) {
                RuntimeStorage.Separate(profile, cacheRoot);
                RuntimeStorage.CheckRoot(cacheRoot);
            }
            DisplayProcessJob.OwnProcessTree();
            using (var lease = new FileStream(Path.Combine(profile, "display.lock"), FileMode.OpenOrCreate,
                                              FileAccess.ReadWrite, FileShare.None)) {
                using (var storage = new RuntimeStorage(profile)) {
                    var window = new DisplayWindow(content, profile, diagnostics, session, cacheRoot, storage.BrowserDirectory, visitorBridge);
                    storage.StartWatch(reason => {
                        NativeDiagnostics.Record("windows_lifecycle", "storage_refused", "error", "storage");
                        try {
                            byte[] data = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(
                                new { session_id = session, code = reason }));
                            string temporary = Path.Combine(profile, ".storage-status");
                            if (File.Exists(temporary) && (File.GetAttributes(temporary) & FileAttributes.ReparsePoint) != 0)
                                throw new InvalidDataException();
                            File.WriteAllBytes(temporary, data);
                            string target = Path.Combine(profile, "display-storage.json");
                            if (File.Exists(target)) File.Replace(temporary, target, null); else File.Move(temporary, target);
                        } catch { }
                        // Independent of the UI thread. The private job ends owned descendants.
                        Environment.Exit(3);
                    });
                    Application.Run(window);
                    var releaseWait = System.Diagnostics.Stopwatch.StartNew();
                    while (!window.RuntimeReleased && releaseWait.ElapsedMilliseconds < 5000) {
                        Application.DoEvents(); System.Threading.Thread.Sleep(25);
                    }
                    storage.Dispose();
                    if (window.RuntimeReleased) storage.CleanupAfterBrowserExit();
                    return window.StartupFailed ? 1 : 0;
                }
            }
        } catch (InvalidDataException error) {
            bool storage = error.Message.StartsWith("display_profile_", StringComparison.Ordinal) ||
                error.Message == "display_disk_reserve";
            if (storage) NativeDiagnostics.Record("windows_lifecycle", "storage_refused", "error", "storage");
            else NativeDiagnostics.Record("windows_webview", "startup_failed", "error", "refused");
            Console.Error.WriteLine("offline_display_failed");
            return storage ? 3 : 1;
        } catch {
            NativeDiagnostics.Crash("offline_display.main");
            Console.Error.WriteLine("offline_display_failed");
            return 1;
        } finally {
            NativeDiagnostics.Finish();
        }
    }
}
