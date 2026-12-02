using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using Serilog;
using Serilog.Core;

// The same-user rolling store contains only the upload contract. Never give it
// exception objects, input text, URLs, credentials or application identities.
internal static class NativeDiagnostics {
    const int FileLimit = 32 * 1024;
    const int FileCount = 4;
    static readonly object Gate = new object();
    static readonly string Session = Guid.NewGuid().ToString("N");
    static readonly DateTime Epoch = new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc);
    static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 1536 };
    static readonly Dictionary<string, string[]> Codes = new Dictionary<string, string[]> {
        { "windows_lifecycle", new[] { "started", "stopped", "storage_refused" } },
        { "windows_webview", new[] { "startup_failed", "navigation_failed", "process_failed", "tls_refused" } },
        { "windows_publisher", new[] { "worker_failed", "review_failed", "approval_failed",
            "review_requested", "review_ready", "approval_requested", "approval_confirmed" } },
        { "windows_crash", new[] { "managed_exception" } }
    };
    static readonly string[] Reasons = { "startup", "shutdown", "storage", "connection", "tls",
        "transport", "protocol", "timeout", "eof", "io", "refused", "unknown" };
    static readonly string[] Levels = { "info", "warning", "error", "critical" };
    static readonly string[] Frames = { "offline_display.main", "offline_display.unhandled" };
    static Logger logger;
    static int sequence;

    public static string Prepare(string directory) {
        string full = LocalView.PlainDirectory(directory);
        string parent = Path.GetDirectoryName(full);
        if (parent == null || Path.GetFileName(parent) != "diagnostics-v1" ||
            !Regex.IsMatch(Path.GetFileName(full), "\\A[0-9a-f]{64}\\z"))
            throw new InvalidDataException("diagnostic_store_refused");
        RuntimeStorage.CheckRoot(parent, privateRead: true);
        RuntimeStorage.CheckRoot(full, privateRead: true);
        int count = 0;
        foreach (string entry in Directory.EnumerateFileSystemEntries(full)) {
            if (++count > 32 || (File.GetAttributes(entry) & (FileAttributes.Directory | FileAttributes.ReparsePoint)) != 0)
                throw new InvalidDataException("diagnostic_store_refused");
        }
        return full;
    }

    public static void Start(string directory, string role) {
        if (String.IsNullOrEmpty(directory) || (role != "admin" && role != "display")) return;
        try {
            string path = Path.Combine(Prepare(directory), "native-" + role + "-.jsonl");
            logger = new LoggerConfiguration().WriteTo.File(path, outputTemplate: "{Diagnostic:l}{NewLine}",
                rollingInterval: RollingInterval.Day, fileSizeLimitBytes: FileLimit, rollOnFileSizeLimit: true,
                retainedFileCountLimit: FileCount, shared: true, encoding: new UTF8Encoding(false)).CreateLogger();
            AppDomain.CurrentDomain.UnhandledException += Unhandled;
            Record("windows_lifecycle", "started", reason: "startup");
        } catch { }
    }

    static void Unhandled(object sender, UnhandledExceptionEventArgs args) {
        Crash("offline_display.unhandled");
    }

    public static void Crash(string frame) {
        Record("windows_crash", "managed_exception", "critical", "unknown", frame: frame);
    }

    public static void Finish() {
        Record("windows_lifecycle", "stopped", reason: "shutdown");
        AppDomain.CurrentDomain.UnhandledException -= Unhandled;
        lock (Gate) {
            try { if (logger != null) logger.Dispose(); }
            catch { }
            finally { logger = null; }
        }
    }

    public static string PublisherReason(string label) {
        switch (label) {
            case "publisher_worker_timeout": return "timeout";
            case "publisher_worker_eof": return "eof";
            case "publisher_worker_protocol": return "protocol";
            case "publisher_worker_io": return "io";
            case "publisher_worker_start_failed": return "startup";
            case "publisher_worker_closed":
            case "network_unavailable":
            case "server_temporarily_unavailable": return "transport";
            default: return "refused";
        }
    }

    public static void Record(string component, string code, string level = "info", string reason = null,
                              Guid? operation = null, string frame = null) {
        lock (Gate) {
            if (logger == null) return;
            string[] allowed;
            if (!Codes.TryGetValue(component, out allowed) || Array.IndexOf(allowed, code) < 0 ||
                Array.IndexOf(Levels, level) < 0 || reason != null && Array.IndexOf(Reasons, reason) < 0 ||
                frame != null && Array.IndexOf(Frames, frame) < 0 || sequence == Int32.MaxValue)
                return;
            try {
                var version = typeof(NativeDiagnostics).Assembly.GetName().Version;
                var value = new Dictionary<string, object> {
                    { "id", Guid.NewGuid().ToString("N") }, { "session_id", Session }, { "seq", sequence++ },
                    { "occurred_at", (long)(DateTime.UtcNow - Epoch).TotalSeconds },
                    { "component", component }, { "code", code }, { "level", level },
                    { "version", version == null || version.Major == 0 ? "unknown" : version.ToString() },
                };
                if (reason != null) value.Add("reason", reason);
                if (operation.HasValue) value.Add("operation_id", operation.Value.ToString("N"));
                if (frame != null) value.Add("frames", new[] { frame });
                logger.Information("{Diagnostic}", Json.Serialize(value));
            } catch { }
        }
    }
}
