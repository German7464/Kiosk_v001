using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

public sealed class DisplayWindow : Form {
    PreparedView active, pending;
    CoreWebView2Environment environment;
    readonly LocalView initial;
    readonly string profile, session, cacheRoot;
    readonly bool visitorBridge;
    readonly int processId = System.Diagnostics.Process.GetCurrentProcess().Id;
    readonly JavaScriptSerializer visitorJson = new JavaScriptSerializer { MaxJsonLength = 8192, RecursionLimit = 8 };
    const string VisitorRequestFile = "feed-visitor-request.json", VisitorResultFile = "feed-visitor-result.json";
    int visitorSequence, pageVisitorId;
    VisitorCall visitorCall;

    sealed class VisitorCall {
        public PreparedView View;
        public int Id, Sequence;
        public string Action;
        public readonly System.Diagnostics.Stopwatch Clock = System.Diagnostics.Stopwatch.StartNew();
    }
    readonly Panel surface = new Panel { Dock = DockStyle.Fill };
    readonly Timer commands = new Timer { Interval = 500 };
    readonly Timer diagnostics = new Timer { Interval = 1000 };
    bool switching, diagnosticBusy, closing;
    string requestId = "", switchState = "idle", runtimeVersion = "unavailable", prepareDiagnostic = "";
    int accepted, denied, blocked, switchesCompleted, switchesFailed;
    int diagnosticSamples, diagnosticTransitions, diagnosticFailures;
    string diagnosticCounter = "";
    public bool StartupFailed { get; private set; }
    public bool RuntimeReleased { get; private set; }

    public static bool Hex(string value, int length) {
        return value != null && Regex.IsMatch(value, "\\A[0-9a-f]{" + length + "}\\z");
    }
    void Status() {
        if (closing) return;
        string temporary = Path.Combine(profile, ".status-" + Guid.NewGuid().ToString("N"));
        try {
            var report = new { runtime_version = runtimeVersion, accepted_requests = accepted,
                denied_requests = denied, blocked_navigation = blocked, host_objects = false,
                web_messages = active != null && active.VisitorEnabled, permissions = "deny", session_id = session,
                process_id = processId, feed_version = active != null && active.View.Feed ? 1 : 0,
                browser_process_id = active == null || active.Browser.CoreWebView2 == null ? 0 : active.Browser.CoreWebView2.BrowserProcessId,
                navigation_success = active != null && !StartupFailed, renderer_ready = active != null && !StartupFailed,
                  startup_failed = StartupFailed, prepare_diagnostic = prepareDiagnostic,
                  view_key = active == null ? "" : active.View.Key,
                package_sha256 = active == null ? "" : active.View.PackageIdentity,
                mode = active == null ? initial.Mode : active.View.Mode, switch_request_id = requestId, switch_state = switchState,
                switches_completed = switchesCompleted, switches_failed = switchesFailed,
                diagnostic_samples = diagnosticSamples, diagnostic_transitions = diagnosticTransitions,
                diagnostic_failures = diagnosticFailures, diagnostic_counter = diagnosticCounter };
            byte[] bytes = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(report));
            using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                output.Write(bytes, 0, bytes.Length); output.Flush(true);
            }
            string target = Path.Combine(profile, "display-status.json");
            if (File.Exists(target)) File.Replace(temporary, target, null); else File.Move(temporary, target);
        } catch { }
        finally { try { if (File.Exists(temporary)) File.Delete(temporary); } catch { } }
    }
    void Fatal() {
        if (closing || StartupFailed) return;
        NativeDiagnostics.Record("windows_webview", "startup_failed", "error",
            prepareDiagnostic == "prepare_timeout" ? "timeout" : "startup");
        StartupFailed = true; Status();
        if (session.Length != 0) Close();
        else {
            if (active != null) { active.Dispose(); active = null; }
            surface.Controls.Clear();
            surface.Controls.Add(new Label { Text = "Offline display unavailable. Check the local view and WebView2 Runtime.", Dock = DockStyle.Fill });
        }
    }
    async Task<bool> Prepare(LocalView view, string feedState = "null") {
        var candidate = new PreparedView(view);
        pending = candidate;
        candidate.Browser.Dock = DockStyle.Fill;
        surface.Controls.Add(candidate.Browser);
        if (active != null) active.Browser.BringToFront();
        candidate.Failed += item => { if (item == active) Fatal(); };
        candidate.VisitorRequested += SubmitVisitor;
        bool ready = await candidate.Initialize(environment,
            allowed => { if (allowed) accepted++; else denied++; Status(); },
            () => { blocked++; Status(); }, visitorBridge, feedState, active != null || !Foreground);
        if (!ready || closing) {
            prepareDiagnostic = candidate.StartupDiagnostic ?? "document_not_ready";
            candidate.Dispose(); if (pending == candidate) pending = null; return false;
        }
        prepareDiagnostic = "";
        var old = active;
        candidate.Browser.BringToFront();
        active = candidate; pending = null; pageVisitorId = 0;
        candidate.SetForeground(Foreground);
        if (old != null) old.Dispose();
        return true;
    }
    async void PollCommand(object sender, EventArgs args) {
        if (switching || closing || active == null) return;
        try {
            string path = Path.Combine(profile, "display-command.json");
            if (!File.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return;
            byte[] payload;
            using (var input = File.OpenRead(path)) {
                if (input.Length > 4096) return;
                payload = new byte[(int)input.Length];
                int offset = 0;
                while (offset < payload.Length) {
                    int count = input.Read(payload, offset, payload.Length - offset);
                    if (count == 0) return;
                    offset += count;
                }
                if (input.ReadByte() != -1) return;
            }
            var serializer = new JavaScriptSerializer { MaxJsonLength = 4096, RecursionLimit = 8 };
            var command = serializer.Deserialize<Dictionary<string, string>>(Encoding.UTF8.GetString(payload));
            if (command == null || command.Count != 5 || !command.ContainsKey("session_id") ||
                !command.ContainsKey("request_id") || !command.ContainsKey("view") ||
                !command.ContainsKey("package_sha256") || !command.ContainsKey("mode") ||
                command["session_id"] != session || !Hex(command["request_id"], 32) ||
                (command["request_id"] == requestId && switchState != "waiting") || !Hex(command["view"], 64) ||
                !Hex(command["package_sha256"], 64) || (command["mode"] != "tv" && command["mode"] != "kiosk")) return;
            switching = true; requestId = command["request_id"];
            bool ready = false, frozen = false;
            var old = active;
            try {
                if (old.View.Key == command["view"] && old.View.PackageIdentity == command["package_sha256"]
                        && old.View.Mode == command["mode"]) ready = true;
                else {
                    string state = visitorCall == null ? await old.FreezeForSwitch(Foreground) : null;
                    if (state == null) {
                        switchState = "waiting"; Status(); return;
                    }
                    frozen = true;
                    switchState = "preparing"; Status();
                    string flat = Path.Combine(cacheRoot, command["view"]);
                    string pages = Path.Combine(cacheRoot, "pages", command["view"]);
                    bool flatExists = Directory.Exists(flat), pagesExists = Directory.Exists(pages);
                    if (flatExists == pagesExists) throw new InvalidDataException("switch_location_ambiguous");
                    var view = new LocalView(flatExists ? flat : pages);
                    if (view.PackageIdentity != command["package_sha256"] || view.Mode != command["mode"])
                        throw new InvalidDataException("switch_identity_mismatch");
                    ready = await Prepare(view, state);
                }
            } catch {
                ready = false;
                if (pending != null) { pending.Dispose(); pending = null; }
            }
            if (closing) return;
            if (!ready && frozen && old == active) old.SetForeground(Foreground);
            switchState = ready ? "ready" : "failed";
            if (ready) switchesCompleted++; else switchesFailed++;
            Status();
        } catch { }
        finally { switching = false; }
    }
    bool Foreground { get { return Visible && WindowState != FormWindowState.Minimized; } }

    static bool Exact(Dictionary<string, object> fields, params string[] names) {
        if (fields == null || fields.Count != names.Length) return false;
        foreach (string name in names) if (!fields.ContainsKey(name)) return false;
        return true;
    }

    void ClearVisitorFile(string name) {
        try {
            string path = Path.Combine(profile, name);
            if (File.Exists(path) && (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0) File.Delete(path);
        } catch { }
    }

    void SubmitVisitor(PreparedView sender, string message) {
        if (closing || sender != active || !sender.VisitorEnabled || message.Length > 8192) return;
        try {
            var call = visitorJson.Deserialize<Dictionary<string, object>>(message);
            if (!Exact(call, "type", "id", "action", "payload") || call["type"] as string != "kiosk-feed-v1" ||
                !(call["id"] is int) || (int)call["id"] != pageVisitorId + 1) return;
            int id = (int)call["id"];
            pageVisitorId = id;
            string action = call["action"] as string;
            var data = call["payload"] as Dictionary<string, object>;
            bool valid = action == "react"
                ? Exact(data, "session", "request_id", "post_id", "liked") && data["liked"] is bool &&
                    Regex.IsMatch(data["post_id"] as string ?? "", @"\A[1-9][0-9]{0,18}\z")
                : action == "feedback" && Exact(data, "session", "request_id", "text") &&
                    data["text"] is string && ((string)data["text"]).Trim().Length > 0 && ((string)data["text"]).Length <= 1000;
            if (!valid || !Hex(data["session"] as string, 32) || !Hex(data["request_id"] as string, 32) ||
                    visitorCall != null || switching || !Foreground) {
                sender.ReplyVisitor(id, null);
                return;
            }
            int sequence = ++visitorSequence;
            string temporary = Path.Combine(profile, ".feed-visitor-" + Guid.NewGuid().ToString("N"));
            try {
                var bundle = new { session_id = session, process_id = processId, sequence = sequence,
                    view = sender.View.Key, package = sender.View.PackageIdentity, action = action, payload = data,
                    created_ms = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() };
                byte[] bytes = Encoding.UTF8.GetBytes(visitorJson.Serialize(bundle));
                if (bytes.Length > 8192) throw new InvalidDataException("visitor_limit");
                using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                    output.Write(bytes, 0, bytes.Length);
                    output.Flush();
                }
                string target = Path.Combine(profile, VisitorRequestFile);
                if (File.Exists(target) && (File.GetAttributes(target) & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidDataException("visitor_storage");
                if (File.Exists(target)) File.Replace(temporary, target, null); else File.Move(temporary, target);
                visitorCall = new VisitorCall { View = sender, Id = id, Sequence = sequence, Action = action };
            } catch {
                sender.ReplyVisitor(id, null);
            } finally { try { File.Delete(temporary); } catch { } }
        } catch { }
    }

    void PollVisitor() {
        var call = visitorCall;
        if (closing || call == null) return;
        if (call.Clock.ElapsedMilliseconds >= 40000 || call.View != active) {
            visitorCall = null;
            ClearVisitorFile(VisitorRequestFile);
            call.View.ReplyVisitor(call.Id, null);
            return;
        }
        try {
            string path = Path.Combine(profile, VisitorResultFile);
            if (!File.Exists(path) || (File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) return;
            byte[] data;
            using (var input = File.OpenRead(path)) {
                if (input.Length > 512) return;
                data = new byte[(int)input.Length];
                int offset = 0, count;
                while (offset < data.Length && (count = input.Read(data, offset, data.Length - offset)) > 0) offset += count;
                if (offset != data.Length || input.ReadByte() != -1) return;
            }
            var result = visitorJson.Deserialize<Dictionary<string, object>>(Encoding.UTF8.GetString(data));
            if (!Exact(result, "session_id", "process_id", "sequence", "result") ||
                result["session_id"] as string != session || !(result["process_id"] is int) ||
                (int)result["process_id"] != processId || !(result["sequence"] is int) ||
                (int)result["sequence"] != call.Sequence) return;
            visitorCall = null;
            ClearVisitorFile(VisitorResultFile);
            var value = result["result"] as Dictionary<string, object>;
            bool confirmed = call.Action == "react" ? Exact(value, "liked") && value["liked"] is bool
                : Exact(value, "accepted") && value["accepted"] is bool && (bool)value["accepted"];
            call.View.ReplyVisitor(call.Id, confirmed ? value : null);
        } catch { }
    }

    void ToggleFullscreen() {
        bool fullscreen = FormBorderStyle != FormBorderStyle.None;
        FormBorderStyle = fullscreen ? FormBorderStyle.None : FormBorderStyle.Sizable;
        WindowState = fullscreen ? FormWindowState.Maximized : FormWindowState.Normal;
    }
    public DisplayWindow(LocalView view, string profile, bool diagnostic, string session, string cacheRoot)
        : this(view, profile, diagnostic, session, cacheRoot, profile, false) { }
    public DisplayWindow(LocalView view, string profile, bool diagnostic, string session, string cacheRoot, string browserDirectory, bool visitorBridge = false) {
        initial = view; this.profile = profile; this.session = session; this.cacheRoot = cacheRoot;
        this.visitorBridge = visitorBridge;
        if (visitorBridge) { ClearVisitorFile(VisitorRequestFile); ClearVisitorFile(VisitorResultFile); }
        Text = "Kiosk Offline Display"; Width = 1280; Height = 800;
        Controls.Add(surface);
        var button = new Button { Text = "Full screen / Window", Dock = DockStyle.Top, Height = 32 };
        button.Click += (s, e) => ToggleFullscreen(); Controls.Add(button);
        Shown += async (s, e) => {
            Status();
            try {
                var options = new CoreWebView2EnvironmentOptions(); options.ExclusiveUserDataFolderAccess = true;
                environment = await CoreWebView2Environment.CreateAsync(null, browserDirectory, options);
                if (!String.Equals(Path.GetFullPath(environment.UserDataFolder), Path.GetFullPath(browserDirectory), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("unexpected_runtime_directory");
                environment.BrowserProcessExited += (sender, args) => { RuntimeReleased = true; };
                if (closing) return;
                runtimeVersion = environment.BrowserVersionString;
                if (!await Prepare(initial)) { if (!closing) Fatal(); return; }
                Status(); if (cacheRoot.Length != 0) commands.Start(); if (diagnostic) diagnostics.Start();
            } catch { if (!closing) Fatal(); }
        };
        commands.Tick += (s, e) => PollVisitor();
        commands.Tick += PollCommand;
        bool foreground = true;
        EventHandler visibility = (s, e) => {
            bool now = Foreground;
            if (now == foreground) return;
            foreground = now;
            if (!switching && active != null) active.SetForeground(now);
        };
        VisibleChanged += visibility;
        Resize += visibility;
        diagnostics.Tick += async (s, e) => {
            if (closing || diagnosticBusy || active == null || diagnosticSamples >= 120) return;
            diagnosticBusy = true;
            try {
                string result = await active.Browser.CoreWebView2.ExecuteScriptAsync(
                    "(() => { const n = document.getElementById('counter'); if (n && /^\\d{1,5} \\/ \\d{1,5}$/.test(n.textContent)) return n.textContent; const b = document.body; return b && b.getAttribute('data-kiosk-ready') === '1' && b.getAttribute('data-kiosk-failed') !== '1' ? 'pages-ready' : ''; })()");
                string counter = new JavaScriptSerializer().Deserialize<string>(result);
                if (counter != null && Regex.IsMatch(counter, "\\A[0-9]{1,5} / [0-9]{1,5}\\z")) {
                    if (diagnosticCounter.Length != 0 && diagnosticCounter != counter) diagnosticTransitions++;
                    diagnosticCounter = counter;
                } else if (counter != "pages-ready") diagnosticFailures++;
            } catch { diagnosticFailures++; }
            finally { diagnosticSamples++; diagnosticBusy = false; Status(); }
            if (diagnosticSamples >= 120) diagnostics.Stop();
        };
        KeyPreview = true;
        KeyDown += (s, e) => { if (e.KeyCode == Keys.F11) { ToggleFullscreen(); e.Handled = true; } };
        FormClosed += (s, e) => {
            closing = true; commands.Dispose(); diagnostics.Dispose();
            if (visitorBridge) { ClearVisitorFile(VisitorRequestFile); ClearVisitorFile(VisitorResultFile); }
            if (pending != null) pending.Dispose(); if (active != null) active.Dispose();
        };
    }
}
