using System;
using System.IO;
using System.Collections.Generic;
using System.Web.Script.Serialization;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

// One isolated WebView resource map per candidate; never mix active and staged files.
public sealed class PreparedView : IDisposable {
    public readonly WebView2 Browser = new WebView2();
    public readonly LocalView View;
    readonly TaskCompletionSource<bool> ready = new TaskCompletionSource<bool>();
    public event Action<PreparedView> Failed;
    public event Action<PreparedView, string> VisitorRequested;
    static readonly string IndexUrl = LocalView.Origin + "/index.html";
    bool navigated;
    public bool VisitorEnabled { get; private set; }
    public string StartupDiagnostic { get; private set; }
    bool disposed;
    public PreparedView(LocalView view) { View = view; }
    public async Task<bool> Initialize(CoreWebView2Environment environment, Action<bool> resource, Action blocked,
            bool visitor, string feedState, bool suspend) {
        var work = InitializeCore(environment, resource, blocked, visitor, feedState, suspend);
        var result = await Task.WhenAny(work, Task.Delay(15000));
        if (result != work) StartupDiagnostic = "prepare_timeout";
        return result == work && await work;
    }
    async Task<bool> InitializeCore(CoreWebView2Environment environment, Action<bool> resource, Action blocked,
            bool visitor, string feedState, bool suspend) {
        string phase = "environment";
        try {
            await Browser.EnsureCoreWebView2Async(environment);
            if (disposed) return false;
            var core = Browser.CoreWebView2;
            phase = "settings";
            core.Settings.AreHostObjectsAllowed = false;
            VisitorEnabled = View.Feed && View.Mode == "kiosk" && visitor;
            core.Settings.IsWebMessageEnabled = VisitorEnabled;
            core.Settings.AreDefaultScriptDialogsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.NavigationStarting += (s, e) => {
                e.Cancel = View.AllowedPath(e.Uri, "GET") != "index.html" || View.Feed && navigated;
                if (!e.Cancel) navigated = true;
                if (e.Cancel) blocked();
            };
            core.NavigationCompleted += async (s, e) => {
                try {
                    string probe = View.Kind == "pages"
                        ? "(() => { const b = document.body; return !!b && b.getAttribute('data-kiosk-ready') === '1' && b.getAttribute('data-kiosk-failed') !== '1'; })()"
                        : "(() => { const n = document.getElementById('counter'); return !!n && /^\\d{1,5} \\/ \\d{1,5}$/.test(n.textContent); })()";
                    bool valid = e.IsSuccess && await core.ExecuteScriptAsync(probe) == "true";
                    if (!valid && !disposed)
                        NativeDiagnostics.Record("windows_webview", "navigation_failed", "warning", "refused");
                    ready.TrySetResult(valid && !disposed);
                } catch {
                    if (!disposed) NativeDiagnostics.Record("windows_webview", "navigation_failed", "warning", "unknown");
                    ready.TrySetResult(false);
                }
            };
            core.ProcessFailed += (s, e) => {
                if (!disposed) NativeDiagnostics.Record("windows_webview", "process_failed", "error", "unknown");
                ready.TrySetResult(false);
                if (!disposed && Failed != null) Failed(this);
            };
            core.FrameNavigationStarting += (s, e) => e.Cancel = true;
            core.NewWindowRequested += (s, e) => e.Handled = true;
            core.DownloadStarting += (s, e) => e.Cancel = true;
            core.PermissionRequested += (s, e) => e.State = CoreWebView2PermissionState.Deny;
            phase = "resource_filter";
            core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += (s, e) => {
                string path = View.AllowedPath(e.Request.Uri, e.Request.Method);
                try {
                    if (path == null) throw new InvalidDataException("request_denied");
                    string mime = LocalView.Mime(path);
                    string headers = "Content-Type: " + mime + "\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n" +
                        "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; media-src 'self'; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'\r\n";
                    if (mime == "video/mp4") {
                        string range = e.Request.Headers.Contains("Range") ? e.Request.Headers.GetHeader("Range") : null;
                        e.Response = VideoResponse(environment, path, headers, range);
                    } else {
                        e.Response = environment.CreateWebResourceResponse(new MemoryStream(View.Read(path)), 200, "OK", headers);
                    }
                    resource(true);
                } catch {
                    e.Response = environment.CreateWebResourceResponse(new MemoryStream(new byte[0]), 403, "Forbidden", "Cache-Control: no-store\r\n");
                    resource(false);
                }
            };
            if (View.Feed) {
                phase = "feed_bootstrap";
                string script = "Object.defineProperties(window, {" +
                    "__kioskFeedHost: {value:" + (VisitorEnabled ? "true" : "false") + "}," +
                    "__kioskFeedState: {value:" + feedState + "}," +
                    "__kioskInterfaceLanguage: {value:'" +
                    (Environment.GetEnvironmentVariable("KIOSK_INTERFACE_LANGUAGE") == "en" ? "en" : "ru") + "'}," +
                    "__kioskFeedSuspended: {value:" + (suspend ? "true" : "false") + "}});";
                await core.AddScriptToExecuteOnDocumentCreatedAsync(script);
                if (VisitorEnabled) core.WebMessageReceived += (sender, message) => {
                    var requested = VisitorRequested;
                    if (!disposed && requested != null && message.Source == IndexUrl && core.Source == IndexUrl)
                        requested(this, message.WebMessageAsJson);
                };
            }
            phase = "navigation";
            core.Navigate(IndexUrl);
            return await ready.Task && !disposed;
        } catch (Exception failure) {
            StartupDiagnostic = phase + "_" + failure.HResult.ToString("X8");
            return false;
        }
    }

    public async Task<string> FreezeForSwitch(bool foreground) {
        if (!View.Feed) return "null";
        const string script = @"(() => {
            const feed = window.kioskPage;
            const surface = document.getElementById('kiosk-page');
            if (!feed || !surface || !feed.canReplace()) return null;
            const state = feed.snapshot();
            surface.inert = true;
            feed.suspend();
            return state;
        })()";
        var work = Browser.CoreWebView2.ExecuteScriptAsync(script);
        if (await Task.WhenAny(work, Task.Delay(1500)) != work) {
            // Ordered after the attempted freeze so a late script cannot mute the old view.
            SetForeground(foreground);
            return null;
        }
        try {
            var json = new JavaScriptSerializer { MaxJsonLength = 256, RecursionLimit = 5 };
            var snapshot = json.Deserialize<Dictionary<string, object>>(await work);
            if (snapshot == null) return null;
            if (snapshot.Count != 3 || !snapshot.ContainsKey("postId") || !snapshot.ContainsKey("pinned") ||
                !snapshot.ContainsKey("frame") || !(snapshot["pinned"] is bool) || !(snapshot["frame"] is int) ||
                (int)snapshot["frame"] < 0 || (int)snapshot["frame"] > 2 ||
                (snapshot["postId"] != null && !System.Text.RegularExpressions.Regex.IsMatch(
                    snapshot["postId"] as string ?? "", @"\A[1-9][0-9]{0,18}\z")))
                throw new InvalidDataException("invalid_feed_snapshot");
            return json.Serialize(snapshot);
        } catch {
            SetForeground(foreground);
            throw;
        }
    }

    public async void SetForeground(bool visible) {
        if (!View.Feed || disposed || Browser.CoreWebView2 == null) return;
        try {
            string flag = visible ? "true" : "false";
            await Browser.CoreWebView2.ExecuteScriptAsync("(() => { const show = " + flag +
                "; const f = window.kioskPage, s = document.getElementById('kiosk-page');" +
                " if (f && s) { s.inert = !show; if (show) f.resume(); else f.suspend(); } })()");
        } catch { }
    }

    public void ReplyVisitor(int id, Dictionary<string, object> result) {
        if (disposed || !VisitorEnabled || Browser.CoreWebView2 == null || Browser.CoreWebView2.Source != IndexUrl) return;
        try {
            Browser.CoreWebView2.PostWebMessageAsJson(new JavaScriptSerializer().Serialize(
                new { type = "kiosk-feed-result", id = id, result = result }));
        } catch { }
    }

    CoreWebView2WebResourceResponse VideoResponse(CoreWebView2Environment environment, string path, string headers, string range) {
        var input = View.OpenVideo(path);
        long length = input.Length, start = 0, end = length - 1;
        try {
            if (range == null)
                return environment.CreateWebResourceResponse(input, 200, "OK",
                    headers + "Accept-Ranges: bytes\r\nContent-Length: " + length + "\r\n");
            var pair = System.Text.RegularExpressions.Regex.Match(range, @"\Abytes=([0-9]{0,18})-([0-9]{0,18})\z");
            long bound;
            bool valid = pair.Success && (pair.Groups[1].Length > 0
                ? long.TryParse(pair.Groups[1].Value, out start) && start < length
                    && (pair.Groups[2].Length == 0 || (long.TryParse(pair.Groups[2].Value, out bound)
                        && bound >= start && (end = Math.Min(end, bound)) >= start))
                : long.TryParse(pair.Groups[2].Value, out bound) && bound > 0
                    && (start = Math.Max(0, length - bound)) < length);
            if (!valid) {
                input.Dispose();
                return environment.CreateWebResourceResponse(new MemoryStream(), 416, "Range Not Satisfiable",
                    headers + "Content-Range: bytes */" + length + "\r\n");
            }
            var segment = new VideoSegment(input, start, end - start + 1);
            return environment.CreateWebResourceResponse(segment, 206, "Partial Content",
                headers + "Accept-Ranges: bytes\r\nContent-Range: bytes " + start + "-" + end + "/" + length
                + "\r\nContent-Length: " + segment.Length + "\r\n");
        } catch {
            input.Dispose();
            throw;
        }
    }

    sealed class VideoSegment : Stream {
        readonly FileStream input;
        readonly long start, length;
        public VideoSegment(FileStream input, long start, long length) {
            this.input = input;
            this.start = start;
            this.length = length;
            this.input.Position = start;
        }
        public override bool CanRead { get { return true; } }
        public override bool CanSeek { get { return true; } }
        public override bool CanWrite { get { return false; } }
        public override long Length { get { return length; } }
        public override long Position { get { return input.Position - start; } set { Seek(value, SeekOrigin.Begin); } }
        public override int Read(byte[] buffer, int offset, int count) {
            return input.Read(buffer, offset, (int)Math.Min(count, Math.Max(0, length - Position)));
        }
        public override long Seek(long offset, SeekOrigin origin) {
            long position = checked(offset + (origin == SeekOrigin.Current ? Position : origin == SeekOrigin.End ? length : 0));
            if (position < 0 || position > length) throw new IOException("invalid_video_range");
            input.Position = checked(start + position);
            return position;
        }
        public override void Flush() { }
        public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        public override void SetLength(long value) { throw new NotSupportedException(); }
        protected override void Dispose(bool disposing) {
            if (disposing) input.Dispose();
            base.Dispose(disposing);
        }
    }
    public void Dispose() {
        if (disposed) return;
        disposed = true;
        ready.TrySetResult(false);
        Browser.Dispose();
    }
}
