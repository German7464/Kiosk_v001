using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

// In-app administration for the existing Windows connection application.
//
// The accepted native shell hosts the ordinary server-rendered admin HTML/CSS/JS
// in a dedicated WebView2 environment (its own user-data folder). The TV/Kiosk
// display shell is a different executable mode with a different profile, so
// display cookies/storage and administrative cookies/storage never mix.
//
// Trust rules:
//  * only the exact verified HTTPS origin supplied by the connection UI is
//    accepted; document, frame and subresource requests are restricted to it;
//  * direct requests use Chromium's certificate validation. A configured
//    Maintenance broker validates the original HTTPS identity on a LAN route;
//  * certificate errors are observed and cancelled, never allowed;
//  * no password is read, stored, injected or autofilled by native code.
public sealed class AdminWindow : Form {
    public const int ExitPolicy = 2, ExitStorage = 3, ExitBusy = 4;
    const string ProfileOwner = "KioskAdminWebView/v1\n";
    const int StartupTimeoutMs = 15000;

    readonly Uri origin;
    readonly string profile, browserDirectory, displayProfile, statusPath;
    readonly bool maintenance;
    readonly string locale = Environment.GetEnvironmentVariable("KIOSK_INTERFACE_LANGUAGE") == "en" ? "en" : "ru";
    readonly string maintenanceRoot, publisherWorker;
    readonly MaintenanceSettings maintenanceSettings;
    readonly MaintenanceBroker maintenanceBroker;
    readonly bool deviceAccessOnly;
    readonly int diagnosticPort;
    readonly string diagnosticHostMap;
    readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    readonly Panel banner = new Panel { Dock = DockStyle.Top, Height = 52, Visible = false };
    readonly Label bannerText = new Label { Dock = DockStyle.Fill, TextAlign = System.Drawing.ContentAlignment.MiddleLeft, Padding = new Padding(8, 0, 8, 0) };
    readonly Button retryButton = new Button { Text = "Повторить", Dock = DockStyle.Right, Width = 120 };
    readonly Label originLabel = new Label { AutoSize = true, TextAlign = System.Drawing.ContentAlignment.MiddleLeft, Padding = new Padding(8, 9, 8, 0) };
    readonly Button backButton = new Button { Text = "Назад", Width = 92, Enabled = false };
    readonly Button reloadButton = new Button { Text = "Обновить", Width = 104, Enabled = false };
    readonly Button homeButton = new Button { Text = "Главная", Width = 104, Enabled = false };
    CoreWebView2Environment environment;
    CoreWebView2 core;
    FileStream lease;
    bool closing, startupFailed, securityObserver, clearing, browserExited, certificateFailed;
    int blockedNavigation, blockedRequests, blockedFrames, blockedNewWindows, blockedDownloads, deniedPermissions;
    int tlsErrors, retries;
    string state = "starting", lastUriPath = "", lastWebError = "", lastTlsError = "", lastTlsPath = "";
    string tlsProtocol = "", tlsCipher = "", tlsSubject = "", tlsIssuer = "", tlsValidTo = "";
    string failure = "", cleanup = "not_attempted";
    bool logoutPosted, logoutSeen, logoutCleared;
    bool navigationPending, inAppReviewOpen, editorOpening;
    ulong pendingMainNavigationId, committedNavigationId, cancelledHandoffNavigationId;
    string committedTopUri = "";
    string pendingTopPath = "", mainRouteFailure = "";
    int blockedHandoffs;
    long browserProcessId;
    readonly string startedAt = DateTime.UtcNow.ToString("o");
    readonly string cleanupMarker;
    const string ReviewOrigin = "https://review.kiosk.invalid";
    const string ReviewEntry = ReviewOrigin + "/index.html";
    readonly string reviewDirectory;
    WebView2 reviewBrowser;
    CoreWebView2Environment reviewEnvironment;
    CoreWebView2 reviewCore;
    PublisherWorker reviewWorker;
    ReviewProjection reviewProjection;
    ReviewAssets reviewAssets;
    bool reviewActive, reviewCommitted, reviewInitialPending;
    string reviewState = "", reviewCandidate = "", reviewReason = "";
    string publisherOperation = "", publisherPhase = "", publisherError = "";
    Guid? reviewDiagnosticOperation;
    object lastPublisherFailure;
    object lastMediaRequestFailure;
    string mainProcessFailure = "", reviewProcessFailure = "", reviewWebError = "";
    int reviewGeneration, reviewTargetCount;
    ulong reviewNavigationId;

    public bool StartupFailed { get { return startupFailed; } }

    // Exact origin only: absolute https, explicit host, no credentials, path must
    // be "/" (or empty), no query and no fragment. The connection UI passes only
    // the origin that came from the already verified saved anchor.
    public static Uri ParseOrigin(string value) {
        Uri uri;
        if (String.IsNullOrEmpty(value) || !Uri.TryCreate(value, UriKind.Absolute, out uri)) return null;
        if (uri.Scheme != Uri.UriSchemeHttps) return null;
        if (uri.UserInfo.Length != 0 || uri.Query.Length != 0 || uri.Fragment.Length != 0) return null;
        if (uri.AbsolutePath != "/") return null;
        if (String.IsNullOrEmpty(uri.Host) || uri.HostNameType == UriHostNameType.Unknown) return null;
        foreach (char item in uri.Host) if (item > 127) return null;
        return uri;
    }

    public static bool SameOrigin(Uri expected, string value) {
        Uri uri;
        if (!Uri.TryCreate(value, UriKind.Absolute, out uri)) return false;
        if (uri.Scheme != Uri.UriSchemeHttps || uri.UserInfo.Length != 0) return false;
        return String.Equals(uri.Host, expected.Host, StringComparison.OrdinalIgnoreCase) && uri.Port == expected.Port;
    }

    static bool Internal(string value) {
        return value == "about:blank" ||
            value.StartsWith("data:", StringComparison.OrdinalIgnoreCase) ||
            value.StartsWith("blob:", StringComparison.OrdinalIgnoreCase) ||
            value.StartsWith("about:", StringComparison.OrdinalIgnoreCase);
    }

    // The administration root must be a standalone local directory, not inside
    // the display/native roots and not containing them.
    public static string ValidateProfiles(string profileValue, string displayValue) {
        string admin = RuntimeStorage.CheckRoot(profileValue).TrimEnd(Path.DirectorySeparatorChar);
        string display = LocalView.PlainDirectory(displayValue).TrimEnd(Path.DirectorySeparatorChar);
        RuntimeStorage.Separate(admin, display);
        return admin;
    }

    static void PrepareProfile(string root) {
        string marker = Path.Combine(root, "owner");
        if ((Directory.Exists(marker) || File.Exists(marker)) &&
            (File.GetAttributes(marker) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException("admin_profile_unowned");
        if (File.Exists(marker)) {
            if (new FileInfo(marker).Length != ProfileOwner.Length || File.ReadAllText(marker, Encoding.ASCII) != ProfileOwner)
                throw new InvalidDataException("admin_profile_unowned");
            return;
        }
        if (Directory.GetFileSystemEntries(root).Length != 0)
            throw new InvalidDataException("admin_profile_unowned");
        File.WriteAllText(marker, ProfileOwner, Encoding.ASCII);
    }

    public AdminWindow(Uri verifiedOrigin, string profileRoot, string displayRoot, int diagnosticPortValue, string diagnosticHostMapValue) {
        origin = verifiedOrigin; profile = profileRoot; displayProfile = displayRoot;
        maintenance = String.Equals(Path.GetFileName(profileRoot.TrimEnd(Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar)), "maintenance-webview", StringComparison.OrdinalIgnoreCase);
        maintenanceBroker = MaintenanceBroker.FromEnvironment(maintenance);
        deviceAccessOnly = maintenance && Environment.GetEnvironmentVariable("KIOSK_DEVICE_ACCESS_ONLY") == "1"
            && Environment.GetEnvironmentVariable("KIOSK_DEVICE_ACCESS_STDIN") == "1";
        Environment.SetEnvironmentVariable("KIOSK_DEVICE_ACCESS_ONLY", null);
        if (maintenance) {
            maintenanceRoot = Path.GetDirectoryName(profileRoot.TrimEnd(Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar));
            if (!deviceAccessOnly) {
                maintenanceSettings = MaintenanceSettings.Load(maintenanceRoot);
                if (!SameOrigin(maintenanceSettings.Origin, origin.GetComponents(
                        UriComponents.SchemeAndServer, UriFormat.UriEscaped)))
                    throw new InvalidDataException("maintenance_origin_refused");
                publisherWorker = MaintenanceWorker.Find(AppDomain.CurrentDomain.BaseDirectory);
            }
        }
        diagnosticPort = diagnosticPortValue; diagnosticHostMap = diagnosticHostMapValue ?? "";
        statusPath = Path.Combine(profile, "admin-status.json");
        browserDirectory = Path.Combine(profile, "browser");
        cleanupMarker = Path.Combine(profile, "cleanup-required");
        reviewDirectory = Path.Combine(profile, "review-browser");
        PrepareProfile(profile);
        // One window per administration profile; the OS releases the lease on exit.
        lease = new FileStream(Path.Combine(profile, "admin.lock"), FileMode.OpenOrCreate,
                               FileAccess.ReadWrite, FileShare.None);
        // A previous close could not delete the browser data while runtime files
        // were still mapped. No browser is running now, so finish that cleanup
        // before a new environment (and a new login) can start.
        if (File.Exists(cleanupMarker)) {
            try {
                if (Directory.Exists(browserDirectory)) Directory.Delete(browserDirectory, true);
                if (Directory.Exists(reviewDirectory)) Directory.Delete(reviewDirectory, true);
                File.Delete(cleanupMarker);
                cleanup = "profile_data_deleted_on_start";
            } catch { cleanup = "profile_data_cleanup_pending"; }
        }
        Text = maintenance ? Localized("Kiosk — publishing", "Kiosk — публикация") :
            Localized("Kiosk — administration", "Kiosk — администрирование");
        retryButton.Text = Localized("Retry", "Повторить");
        backButton.Text = Localized("Back", "Назад");
        reloadButton.Text = Localized("Reload", "Обновить");
        homeButton.Text = Localized("Home", "Главная");
        Width = 1180; Height = 820;
        MinimumSize = new System.Drawing.Size(760, 520);
        StartPosition = FormStartPosition.CenterScreen;
        Controls.Add(browser);
        banner.Controls.Add(bannerText);
        banner.Controls.Add(retryButton);
        Controls.Add(banner);
        var bar = new FlowLayoutPanel { Dock = DockStyle.Top, Height = 42, WrapContents = false, FlowDirection = FlowDirection.LeftToRight };
        bar.Controls.Add(backButton); bar.Controls.Add(reloadButton); bar.Controls.Add(homeButton); bar.Controls.Add(originLabel);
        Controls.Add(bar);
        originLabel.Text = origin.GetComponents(UriComponents.SchemeAndServer, UriFormat.UriEscaped);
        backButton.Click += (s, e) => { if (core != null && core.CanGoBack) core.GoBack(); };
        reloadButton.Click += (s, e) => { if (core != null) core.Reload(); };
        homeButton.Click += (s, e) => {
            if (core == null) return;
            core.Navigate(maintenance ? origin.AbsoluteUri + "?kiosk_app=publication-v1"
                                      : origin.AbsoluteUri + "admin");
        };
        retryButton.Click += (s, e) => { retries++; Retry(); };
        Shown += async (s, e) => { await Start(); };
        FormClosing += (s, e) => {
            closing = true;
            if (maintenanceBroker != null) maintenanceBroker.Dispose();
            // If the process exits before the profile can be removed, the next
            // launch must delete it before creating a new environment.
            try { File.WriteAllText(cleanupMarker, "pending"); } catch { }
        };
        FormClosed += (s, e) => {
            try { if (reviewBrowser != null) reviewBrowser.Dispose(); } catch { }
            try { if (reviewWorker != null) reviewWorker.Dispose(); } catch { }
            try { if (core != null) core.CookieManager.DeleteAllCookies(); } catch { }
            try { if (browser != null) browser.Dispose(); } catch { }
            try { if (lease != null) lease.Dispose(); } catch { }
            lease = null;
            state = "closed"; Status();
        };
    }

    static string PathOnly(string value) {
        Uri uri;
        if (!Uri.TryCreate(value, UriKind.Absolute, out uri)) return "";
        return uri.AbsolutePath;
    }

    string Localized(string en, string ru) { return locale == "en" ? en : ru; }

    void Report(string stateValue) {
        string temporary = Path.Combine(profile, ".admin-status-" + Guid.NewGuid().ToString("N"));
        bool canGoBack = false;
        try { canGoBack = core != null && core.CanGoBack; } catch { }
        try {
            var report = new {
                schema = "kiosk-windows-admin-webview-v1", state = stateValue,
                origin = origin.GetComponents(UriComponents.SchemeAndServer, UriFormat.UriEscaped),
                runtime_version = environment == null ? "" : environment.BrowserVersionString,
                profile = profile, browser_directory = browserDirectory, display_profile = displayProfile,
                isolated_profile = true, autofill_disabled = true, password_autosave = false,
                host_objects = false, web_messages = false, devtools = false,
                diagnostic_port = diagnosticPort, diagnostic_host_map = diagnosticHostMap,
                blocked_navigation = blockedNavigation, blocked_requests = blockedRequests,
                blocked_frames = blockedFrames, blocked_new_windows = blockedNewWindows,
                blocked_handoffs = blockedHandoffs,
                blocked_downloads = blockedDownloads, denied_permissions = deniedPermissions,
                tls_errors = tlsErrors, last_tls_error = lastTlsError, last_tls_path = lastTlsPath,
                certificate_failed = certificateFailed,
                last_web_error = lastWebError, last_uri_path = lastUriPath, retry_count = retries,
                logout_posted = logoutSeen, logout_cleared = logoutCleared,
                can_go_back = canGoBack,
                security_observer = securityObserver, tls_protocol = tlsProtocol, tls_cipher = tlsCipher,
                tls_subject = tlsSubject, tls_issuer = tlsIssuer, tls_valid_to = tlsValidTo,
                process_id = Process.GetCurrentProcess().Id, browser_process_id = browserProcessId,
                started_at = startedAt, closed_at = closing ? DateTime.UtcNow.ToString("o") : "",
                cleanup = cleanup, failure = failure, review_state = reviewState,
                review_operation_id = reviewDiagnosticOperation.HasValue ? reviewDiagnosticOperation.Value.ToString("N") : null,
                publisher_operation = publisherOperation, publisher_phase = publisherPhase, publisher_error = publisherError,
                last_publisher_failure = lastPublisherFailure,
                last_media_request_failure = lastMediaRequestFailure,
                main_process_failure = mainProcessFailure, review_process_failure = reviewProcessFailure,
                review_web_error = reviewWebError
            };
            byte[] bytes = Encoding.UTF8.GetBytes(new JavaScriptSerializer().Serialize(report));
            using (var output = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None)) {
                output.Write(bytes, 0, bytes.Length); output.Flush(true);
            }
            if (File.Exists(statusPath)) File.Replace(temporary, statusPath, null); else File.Move(temporary, statusPath);
        } catch { }
        finally { try { if (File.Exists(temporary)) File.Delete(temporary); } catch { } }
    }

    void Status() { Report(state); }

    void PublisherStatus(string operation, string phase, string error = "") {
        publisherOperation = operation; publisherPhase = phase; publisherError = error;
        if (error.Length != 0) {
            Guid? diagnosticOperation = operation == "open-editor" ? null : reviewDiagnosticOperation;
            lastPublisherFailure = new { operation = operation, phase = phase, error = error,
                operation_id = diagnosticOperation.HasValue ? diagnosticOperation.Value.ToString("N") : null,
                utc = DateTime.UtcNow.ToString("o") };
            string code = operation == "publish" || operation == "retry" ? "approval_failed" :
                operation == "review" && phase != "launch" && phase != "handshake" ? "review_failed" : "worker_failed";
            NativeDiagnostics.Record("windows_publisher", code, "warning", NativeDiagnostics.PublisherReason(error),
                diagnosticOperation);
        }
        Status();
    }

    void ShowBanner(string message, bool retry) {
        bannerText.Text = message;
        retryButton.Visible = retry;
        banner.Visible = true;
    }

    static string RetryTarget(Uri origin, bool maintenance, string path, bool failed) {
        if (maintenance && (!failed || path.Length == 0 || path == "/" || path == "/device-access/open"))
            return origin.AbsoluteUri + "?kiosk_app=publication-v1";
        return failed && path.Length != 0 ? origin.AbsoluteUri.TrimEnd('/') + path
                                         : origin.AbsoluteUri + "admin/devices/pair";
    }

    void Retry() {
        string target = RetryTarget(origin, maintenance, lastUriPath, lastWebError.Length != 0);
        banner.Visible = false; lastWebError = ""; state = "retrying"; Status();
        if (core != null) core.Navigate(target);
    }

    static string FailureMessage(object code, bool tls) {
        if (tls) return "TLS-сертификат сервера отклонён. Проверьте установку доверенного CA и имя сервера; обход проверки не выполняется.";
        if (code == null) return "Страница не загрузилась. Проверьте сеть и повторите.";
        var name = code.ToString();
        if (name == "ConnectionRefused" || name == "ConnectionAborted" || name == "ConnectionReset" ||
            name == "Timeout" || name == "HostNameNotResolved" || name == "CannotConnect" ||
            name == "ServerUnreachable" || name == "NetworkConnectionLost")
            return "Сервер недоступен. Проверьте сеть и адрес, затем нажмите «Повторить».";
        if (name.StartsWith("Certificate", StringComparison.Ordinal))
            return "TLS-сертификат сервера отклонён. Проверьте установку доверенного CA и имя сервера; обход проверки не выполняется.";
        return "Страница не загрузилась (" + name + "). Проверьте адрес и повторите.";
    }

    async Task Start() {
        var work = StartCore();
        var finished = await Task.WhenAny(work, Task.Delay(StartupTimeoutMs));
        if (finished != work) { failure = "startup_timeout"; Fatal(); return; }
        if (!await work) { Fatal(); return; }
    }

    void Fatal() {
        if (closing || startupFailed) return;
        NativeDiagnostics.Record("windows_webview", "startup_failed", "error",
            failure == "startup_timeout" ? "timeout" : "startup");
        startupFailed = true;
        state = "startup_failed";
        if (failure.Length == 0) failure = "webview_startup_failed";
        ShowBanner("Не удалось открыть встроенное администрирование. Проверьте WebView2 Runtime и повторите.", false);
        Status();
    }

    async Task<string> ReadDeviceAccessVoucher() {
        // Only the native Maintenance launcher signals a pipe. Drop the signal
        // before making the browser environment and never copy the pipe into it.
        bool requested = Environment.GetEnvironmentVariable("KIOSK_DEVICE_ACCESS_STDIN") == "1";
        Environment.SetEnvironmentVariable("KIOSK_DEVICE_ACCESS_STDIN", null);
        if (!requested || !maintenance) return "";
        var work = Task.Run(() => {
            try {
                using (var input = Console.OpenStandardInput()) {
                    byte[] data = new byte[65];
                    int size = 0, count;
                    while (size < data.Length && (count = input.Read(data, size, data.Length - size)) > 0) size += count;
                    if (size != 65 || data[64] != (byte)'\n' || input.ReadByte() != -1) return "";
                    string voucher = Encoding.ASCII.GetString(data, 0, 64);
                    return System.Text.RegularExpressions.Regex.IsMatch(voucher, @"\A[0-9a-f]{64}\z") ? voucher : "";
                }
            } catch { return ""; }
        });
        return await Task.WhenAny(work, Task.Delay(1000)) == work ? await work : "";
    }

    async Task<bool> StartCore() {
        try {
            string voucher = await ReadDeviceAccessVoucher();
            if (deviceAccessOnly && voucher.Length == 0) throw new InvalidDataException("device_access_voucher_required");
            var options = new CoreWebView2EnvironmentOptions();
            options.ExclusiveUserDataFolderAccess = true;
            // Diagnostic launch only (never passed by the control window): a
            // loopback DevTools endpoint used by the acceptance harness. The
            // page still cannot reach it and no certificate rule changes.
            if (diagnosticPort != 0) {
                string arguments = "--remote-debugging-port=" + diagnosticPort;
                // Test-only, explicitly supplied resolver mapping; used to prove
                // that the real WebView rejects a name the certificate lacks.
                if (diagnosticHostMap.Length != 0)
                    arguments += " --host-resolver-rules=\"MAP " + diagnosticHostMap + "\"";
                options.AdditionalBrowserArguments = arguments;
            }
            environment = await CoreWebView2Environment.CreateAsync(null, browserDirectory, options);
            if (!String.Equals(Path.GetFullPath(environment.UserDataFolder), Path.GetFullPath(browserDirectory),
                               StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("unexpected_runtime_directory");
            environment.BrowserProcessExited += (s, e) => { browserExited = true; Status(); };
            await browser.EnsureCoreWebView2Async(environment);
            if (closing) return false;
            core = browser.CoreWebView2;
            browserProcessId = core.BrowserProcessId;

            // No native bridge, no script dialogs, no devtools, no downloads/popups.
            core.Settings.AreHostObjectsAllowed = false;
            core.Settings.IsWebMessageEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultScriptDialogsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;   // never save admin credentials
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.Settings.IsBuiltInErrorPageEnabled = true;

            core.NavigationStarting += (s, e) => {
                lastUriPath = PathOnly(e.Uri);
                if (maintenance && IsKioskScheme(e.Uri)) {
                    // The unknown scheme is always cancelled inside this process. A
                    // strict, current-page, user-initiated link may only open the
                    // native reviewer; it never signs from this navigation event.
                    cancelledHandoffNavigationId = e.NavigationId;
                    e.Cancel = true; blockedNavigation++;
                    if (e.IsUserInitiated && !e.IsRedirected) {
                        if (MaintenanceHandoff.IsEditor(e.Uri)) TryBeginMaintenanceEditor(e.Uri);
                        else TryBeginMaintenanceReview(e.Uri);
                    }
                    else { blockedHandoffs++; state = "automatic_handoff_refused"; Status(); }
                    return;
                }
                if (!Internal(e.Uri) && !SameOrigin(origin, e.Uri)) {
                    e.Cancel = true; blockedNavigation++;
                    state = "foreign_navigation_refused"; Status();
                    return;
                }
                if (maintenance && !Internal(e.Uri)) {
                    navigationPending = true; pendingMainNavigationId = e.NavigationId;
                    committedNavigationId = 0; committedTopUri = "";
                    pendingTopPath = new Uri(e.Uri).PathAndQuery; mainRouteFailure = "";
                }
            };
            core.FrameNavigationStarting += (s, e) => {
                if (!Internal(e.Uri) && !SameOrigin(origin, e.Uri)) { e.Cancel = true; blockedFrames++; Status(); }
            };
            core.NavigationCompleted += (s, e) => {
                if (cancelledHandoffNavigationId != 0 && e.NavigationId == cancelledHandoffNavigationId) {
                    cancelledHandoffNavigationId = 0;
                    if (!e.IsSuccess && e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
                }
                string routeError = "";
                if (maintenance && e.NavigationId == pendingMainNavigationId) {
                    routeError = mainRouteFailure;
                    navigationPending = false; pendingMainNavigationId = 0;
                    if (routeError.Length == 0 && e.IsSuccess && SameOrigin(origin, core.Source) && ExactMaintenancePage(core.Source)) {
                        committedNavigationId = e.NavigationId; committedTopUri = core.Source;
                    } else {
                        committedNavigationId = 0; committedTopUri = "";
                    }
                }
                if (routeError.Length != 0) {
                    certificateFailed = routeError == "tls";
                    state = certificateFailed ? "certificate_refused" : "navigation_failed";
                    lastWebError = certificateFailed ? "CertificateRouteRefused"
                        : routeError == "capacity" ? "ResponseTooLarge" : "CannotConnect";
                    NativeDiagnostics.Record("windows_webview", certificateFailed ? "tls_refused" : "navigation_failed",
                        "warning", certificateFailed ? "tls" : "connection");
                    ShowBanner(FailureMessage(lastWebError, certificateFailed), true);
                    reloadButton.Enabled = true; homeButton.Enabled = true;
                } else if (e.IsSuccess) {
                    state = "ready"; lastWebError = ""; banner.Visible = false; certificateFailed = false;
                    backButton.Enabled = core.CanGoBack; reloadButton.Enabled = true; homeButton.Enabled = true;
                } else {
                    lastWebError = e.WebErrorStatus.ToString();
                    state = "navigation_failed";
                    NativeDiagnostics.Record("windows_webview", "navigation_failed", "warning",
                        certificateFailed ? "tls" : "connection");
                    ShowBanner(FailureMessage(e.WebErrorStatus,
                        certificateFailed || lastWebError.StartsWith("Certificate")), true);
                    reloadButton.Enabled = true; homeButton.Enabled = true;
                }
                Status();
                if (logoutPosted && !clearing) { logoutPosted = false; ClearAfterLogout(); }
            };
            core.LaunchingExternalUriScheme += (s, e) => {
                e.Cancel = true;
                if (maintenance && IsKioskScheme(e.Uri) && e.IsUserInitiated &&
                    SameOrigin(origin, e.InitiatingOrigin)) {
                    if (MaintenanceHandoff.IsEditor(e.Uri)) TryBeginMaintenanceEditor(e.Uri);
                    else TryBeginMaintenanceReview(e.Uri);
                }
                else { blockedHandoffs++; Status(); }
            };
            core.NewWindowRequested += (s, e) => { e.Handled = true; blockedNewWindows++; Status(); };
            core.DownloadStarting += (s, e) => { e.Cancel = true; blockedDownloads++; Status(); };
            core.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; deniedPermissions++; Status(); };
            core.ServerCertificateErrorDetected += (s, e) => {
                NativeDiagnostics.Record("windows_webview", "tls_refused", "warning", "tls");
                tlsErrors++; lastTlsError = e.ErrorStatus.ToString(); lastTlsPath = PathOnly(e.RequestUri);
                var certificate = e.ServerCertificate;
                if (certificate != null) {
                    tlsSubject = certificate.Subject ?? ""; tlsIssuer = certificate.Issuer ?? "";
                    tlsValidTo = certificate.ValidTo.ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ");
                }
                // The real WebView connection must fail closed; never allow here.
                e.Action = CoreWebView2ServerCertificateErrorAction.Cancel;
                certificateFailed = true;
                state = "certificate_refused";
                ShowBanner(FailureMessage(e.ErrorStatus.ToString(), true), false);
                Status();
            };
            if (maintenanceBroker != null)
                core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All,
                    CoreWebView2WebResourceRequestSourceKinds.All);
            else core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += async (s, e) => {
                try {
                    Uri uri;
                    string address = e.Request.Uri;
                    if (!Uri.TryCreate(address, UriKind.Absolute, out uri)) { Deny(e); return; }
                    if (Internal(address)) return;
                    if (!SameOrigin(origin, address)) { Deny(e); return; }
                    if (String.Equals(e.Request.Method, "POST", StringComparison.OrdinalIgnoreCase) &&
                        uri.AbsolutePath == "/admin/logout") { logoutPosted = true; logoutSeen = true; }
                    if (maintenanceBroker != null) await RouteMaintenanceResource(e, uri);
                } catch { if (!closing) Deny(e); }
            };
            core.ProcessFailed += (s, e) => {
                if (!closing) NativeDiagnostics.Record("windows_webview", "process_failed", "error", "unknown");
                mainProcessFailure = e.ProcessFailedKind.ToString();
                state = "renderer_failed"; failure = "renderer_failed";
                ShowBanner("Встроенный просмотр остановился. Закройте и откройте администрирование снова.", false);
                Status();
            };
            var json = new JavaScriptSerializer();
            string webOrigin = json.Serialize(origin.GetLeftPart(UriPartial.Authority));
            await core.AddScriptToExecuteOnDocumentCreatedAsync(
                "if (window === window.top && location.origin === " + webOrigin + ") " +
                "Object.defineProperty(window, '__kioskInterfaceLanguage', {value:'" + locale + "'});");
            await ObserveSecurity();
            state = "navigating"; Status();
            core.Navigate(voucher.Length != 0 ? origin.AbsoluteUri + "device-access/open#voucher=" + voucher
                    : maintenance ? origin.AbsoluteUri + "?kiosk_app=publication-v1"
                                  : origin.AbsoluteUri + "admin/devices/pair");
            return true;
        } catch (InvalidDataException) { failure = "profile_or_runtime_refused"; return false; }
        catch { failure = "webview_startup_failed"; return false; }
    }

    void Deny(CoreWebView2WebResourceRequestedEventArgs e) {
        blockedRequests++;
        e.Response = environment.CreateWebResourceResponse(new MemoryStream(new byte[0]), 403, "Forbidden",
            "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n");
        Status();
    }

    async Task RouteMaintenanceResource(CoreWebView2WebResourceRequestedEventArgs e, Uri uri) {
        ulong navigation = navigationPending && e.ResourceContext == CoreWebView2WebResourceContext.Document &&
            uri.PathAndQuery == pendingTopPath ? pendingMainNavigationId : 0;
        var deferral = e.GetDeferral();
        try {
            // Leave a closed response in place even if handing off to the
            // broker, or applying its response to a disappearing view, fails.
            e.Response = environment.CreateWebResourceResponse(null, 502, "Unavailable", MaintenanceBroker.NoStore);
            MaintenanceBroker.Reply reply;
            Exception forwardFailure = null;
            try { reply = await maintenanceBroker.Forward(uri.PathAndQuery, e.Request); }
            catch (Exception error) { forwardFailure = error; reply = MaintenanceBroker.Reply.Unavailable("connection"); }
            try {
                if (closing) return;
                if (reply.Status >= 400) RecordMediaRequestFailure(uri.AbsolutePath, e.Request.Method, reply, forwardFailure);
                e.Response = environment.CreateWebResourceResponse(reply.Body, reply.Status, reply.Reason, reply.Headers);
                // WebView2 owns the response stream after the event. It can read
                // it asynchronously, so release managed ownership without closing it.
                reply.Body = null;
                if (navigation != 0 && navigation == pendingMainNavigationId && uri.PathAndQuery == pendingTopPath)
                    mainRouteFailure = reply.Error;
            } finally { if (reply.Body != null) reply.Body.Dispose(); }
        } finally {
            try { deferral.Complete(); } catch { }
        }
    }

    void RecordMediaRequestFailure(string path, string method, MaintenanceBroker.Reply reply, Exception error) {
        const string prefix = "/api/feed/uploads";
        if (path != prefix && !path.StartsWith(prefix + "/", StringComparison.Ordinal)) return;
        string phase = path == prefix ? "setup" : path.EndsWith("/finish", StringComparison.Ordinal) ? "finish" :
            method == "POST" ? "chunk" : "poll";
        lastMediaRequestFailure = new { phase = phase, status = reply.Status, reason = reply.Error,
            exception = error == null ? null : error.GetType().Name, hresult = error == null ? (int?)null : error.HResult,
            utc = DateTime.UtcNow.ToString("o") };
        Status();
    }

    // Evidence/diagnostics only: read the certificate facts Chromium actually used
    // for the main document. This does not alter validation or trust.
    async Task ObserveSecurity() {
        try {
            var receiver = core.GetDevToolsProtocolEventReceiver("Network.responseReceived");
            receiver.DevToolsProtocolEventReceived += (s, e) => {
                try {
                    var serializer = new JavaScriptSerializer { MaxJsonLength = 262144, RecursionLimit = 32 };
                    var message = serializer.Deserialize<Dictionary<string, object>>(e.ParameterObjectAsJson);
                    if (message == null) return;
                    // The receiver delivers the event parameters object; tolerate a
                    // full {"params":{...}} envelope as well.
                    var parameters = message;
                    if (message.ContainsKey("params") && message["params"] is Dictionary<string, object>)
                        parameters = (Dictionary<string, object>)message["params"];
                    if (!"Document".Equals(parameters.ContainsKey("type") ? parameters["type"] as string : null)) return;
                    var response = parameters.ContainsKey("response") ? parameters["response"] as Dictionary<string, object> : null;
                    if (response == null || !response.ContainsKey("securityDetails")) return;
                    var details = response["securityDetails"] as Dictionary<string, object>;
                    if (details == null) return;
                    tlsProtocol = Field(details, "protocol"); tlsCipher = Field(details, "cipher");
                    tlsSubject = Field(details, "subjectName"); tlsIssuer = Field(details, "issuer");
                    tlsValidTo = Stamp(details.ContainsKey("validTo") ? details["validTo"] : null);
                    Status();
                } catch { }
            };
            await core.CallDevToolsProtocolMethodAsync("Network.enable", "{}");
            securityObserver = true;
        } catch { securityObserver = false; }
    }

    static string Field(Dictionary<string, object> value, string key) {
        object item;
        return value.TryGetValue(key, out item) && item != null ? Convert.ToString(item) : "";
    }

    static string Stamp(object value) {
        try {
            if (value == null) return "";
            double seconds = Convert.ToDouble(value);
            return DateTimeOffset.FromUnixTimeSeconds((long)seconds).UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ssZ");
        } catch { return ""; }
    }

    static bool IsKioskScheme(string value) {
        return !String.IsNullOrEmpty(value) && value.StartsWith("kiosk:", StringComparison.OrdinalIgnoreCase);
    }

    // Bare "/" may render, but it is not a signing entry. Only the exact marker
    // establishes the current handoff context that may open the native reviewer.
    bool ExactMaintenancePage(string value) {
        return ExactMaintenanceEntry(origin, value);
    }

    static bool ExactMaintenanceEntry(Uri expected, string value) {
        Uri uri;
        if (!Uri.TryCreate(value, UriKind.Absolute, out uri) || !SameOrigin(expected, value)) return false;
        if (uri.AbsolutePath != "/" || uri.Fragment.Length != 0) return false;
        return uri.Query == "?kiosk_app=publication-v1";
    }

    void TryBeginMaintenanceReview(string value) {
        if (deviceAccessOnly) { blockedHandoffs++; state = "publisher_grant_required"; Status(); return; }
        if (!maintenance || inAppReviewOpen || editorOpening) return;
        MaintenanceHandoff handoff;
        if (!MaintenanceHandoff.TryParse(value, maintenanceSettings.Origin, out handoff)) {
            blockedHandoffs++; state = "handoff_refused"; Status(); return;
        }
        // IsUserInitiated is the WebView2 signal available here. It is used only
        // to reject automatic navigation; it never authorizes signing. If a page
        // can synthesize the signal, the worst result is opening this reviewer,
        // which still requires an independent, unchecked-by-default local click.
        if (core == null || navigationPending || committedNavigationId == 0 || committedTopUri.Length == 0 ||
            !ExactMaintenancePage(committedTopUri) || !ExactMaintenancePage(core.Source)) {
            blockedHandoffs++; state = "stale_handoff_refused"; Status(); return;
        }
        reviewDiagnosticOperation = Guid.NewGuid();
        NativeDiagnostics.Record("windows_publisher", "review_requested", operation: reviewDiagnosticOperation);
        if (String.IsNullOrEmpty(publisherWorker)) {
            state = "publisher_worker_missing";
            ShowBanner("Не найден встроенный локальный публикатор. Публикация не начата.", false);
            PublisherStatus("review", "launch", "publisher_worker_missing"); return;
        }
        inAppReviewOpen = true;
        BeginLocalReview(value);
    }

    void TryBeginMaintenanceEditor(string value) {
        if (deviceAccessOnly) { blockedHandoffs++; state = "publisher_grant_required"; Status(); return; }
        if (!maintenance || inAppReviewOpen || editorOpening) return;
        MaintenanceHandoff handoff;
        if (!MaintenanceHandoff.TryParseEditor(value, maintenanceSettings.Origin, out handoff)) {
            blockedHandoffs++; state = "editor_handoff_refused"; Status(); return;
        }
        // The editor is admitted only from the exact marked Maintenance root.
        // The server still revalidates the existing bearer ticket session; the
        // WebView cookie jar is never used by the native worker.
        if (core == null || navigationPending || committedNavigationId == 0 || committedTopUri.Length == 0 ||
            !ExactMaintenancePage(committedTopUri) || !ExactMaintenancePage(core.Source)) {
            blockedHandoffs++; state = "stale_editor_handoff_refused"; Status(); return;
        }
        if (String.IsNullOrEmpty(publisherWorker)) {
            state = "publisher_worker_missing";
            ShowBanner("Не найден встроенный локальный публикатор. Редактор не открыт.", false);
            PublisherStatus("open-editor", "launch", "publisher_worker_missing"); return;
        }
        editorOpening = true;
        state = "editor_opening"; PublisherStatus("open-editor", "starting");
        string executable = publisherWorker, root = maintenanceRoot;
        Task.Run(() => {
            PublisherWorker client = null;
            try {
                client = new PublisherWorker(executable, root);
                if (!client.Ready) {
                    string error = client.Error, phase = client.Phase;
                    Post(() => EditorUnavailable(error, phase));
                    return;
                }
                var response = client.Request("open-editor",
                    new KeyValuePair<string, object>("link", value));
                Post(() => ApplyEditorResponse(response));
            } catch {
                Post(() => EditorUnavailable("publisher_worker_refused", "exchange"));
            } finally {
                if (client != null) { try { client.Dispose(); } catch { } }
            }
        });
    }

    void ApplyEditorResponse(Dictionary<string, object> response) {
        if (closing || !maintenance) return;
        editorOpening = false;
        object value;
        bool ok = response != null && response.TryGetValue("ok", out value) && value is bool && (bool)value;
        if (!ok || !response.TryGetValue("result", out value) ||
            !String.Equals(value as string, "editor_opened", StringComparison.Ordinal)) {
            EditorUnavailable(ok ? "publisher_editor_response_invalid" : ErrorCode(response), ResponsePhase(response));
            return;
        }
        if (core == null || navigationPending || committedNavigationId == 0 || committedTopUri.Length == 0 ||
            !ExactMaintenancePage(committedTopUri) || !ExactMaintenancePage(core.Source)) {
            blockedHandoffs++; state = "stale_editor_handoff_refused"; Status(); return;
        }
        state = "editor_pages"; PublisherStatus("open-editor", "completed");
        core.Navigate(origin.AbsoluteUri + "pages");
    }

    void EditorUnavailable(string error, string phase) {
        if (closing) return;
        editorOpening = false;
        state = error == "publisher_editor_link_expired" ? "editor_expired" : "editor_refused";
        ShowBanner("Не удалось открыть встроенный редактор. Проверьте локальный доступ и повторите.", false);
        PublisherStatus("open-editor", phase, error);
    }

    // ---------------------------------------------------------------------
    // Local final-review page. It renders in a second WebView2 control inside
    // the main content area, from an app-owned https origin whose bytes are all
    // served by this process. Remote Maintenance/JS never receives a signer,
    // ticket, cookie or generic channel; the private worker pipe stays native.
    // ---------------------------------------------------------------------

    void BeginLocalReview(string link) {
        reviewProcessFailure = ""; reviewWebError = "";
        state = "review_loading"; PublisherStatus("review", "starting");
        string executable = publisherWorker, root = maintenanceRoot;
        Guid? diagnosticOperation = reviewDiagnosticOperation;
        Task.Run(() => {
            PublisherWorker client = null;
            try {
                client = new PublisherWorker(executable, root, diagnosticOperation);
                if (!client.Ready) {
                    string error = client.Error, phase = client.Phase;
                    try { client.Dispose(); } catch { }
                    Post(() => ReviewUnavailable(ReasonFor(error), phase, error));
                    return;
                }
                var response = client.Request("review",
                    new KeyValuePair<string, object>("link", link));
                Post(() => ApplyReviewResponse(client, response), client.Dispose);
            } catch {
                if (client != null) { try { client.Dispose(); } catch { } }
                Post(() => ReviewUnavailable("unavailable", "exchange", "publisher_worker_refused"));
            }
        });
    }

    void ApplyReviewResponse(PublisherWorker client, Dictionary<string, object> response) {
        if (closing || !reviewActive && !inAppReviewOpen) { try { client.Dispose(); } catch { } return; }
        ReviewProjection projection = null;
        object raw;
        bool ok = response != null && response.TryGetValue("ok", out raw) && raw is bool && (bool)raw;
        if (!ok || !HasResult(response, "reviewed") || !response.TryGetValue("projection", out raw) ||
            !ReviewProjection.TryParse(raw as Dictionary<string, object>, out projection)) {
            string error = ok ? "publisher_projection_refused" : ErrorCode(response);
            try { client.Dispose(); } catch { }
            ReviewUnavailable(ReasonFor(error), ok ? "review_projection" : ResponsePhase(response), error);
            return;
        }
        if (projection.Expires <= DateTimeOffset.UtcNow.ToUnixTimeSeconds()) {
            try { client.Dispose(); } catch { }
            ReviewUnavailable("expired", "review_projection", "publisher_review_expired");
            return;
        }
        ReviewAssets assets;
        if (!ReviewAssets.TryLoad(publisherWorker, out assets)) {
            try { client.Dispose(); } catch { }
            ReviewUnavailable("unavailable", "review_assets", "publisher_review_assets_refused");
            return;
        }
        reviewWorker = client;
        reviewProjection = projection;
        reviewAssets = assets;
        reviewCandidate = projection.PlanId;
        reviewGeneration = 0; reviewTargetCount = projection.TargetCount;
        reviewState = "review"; reviewReason = "";
        PublisherStatus("review", "completed");
        ShowLocalReview();
    }

    void ReviewUnavailable(string reason, string phase, string error) {
        ReviewAssets assets;
        if (!ReviewAssets.TryLoad(publisherWorker, out assets)) {
            inAppReviewOpen = false;
            state = "review_unavailable";
            ShowBanner("Встроенная проверка публикации недоступна. Публикация не начата.", false);
            PublisherStatus("review", phase, error); return;
        }
        reviewWorker = null; reviewProjection = null; reviewAssets = assets;
        reviewCandidate = ""; reviewGeneration = 0; reviewTargetCount = 0;
        reviewReason = reason;
        reviewState = reason == "expired" ? "expired" : (reason == "cancelled" ? "cancelled" : "refused");
        PublisherStatus("review", phase, error);
        ShowLocalReview();
    }

    void ShowLocalReview() {
        if (closing) { FinishLocalReview(); return; }
        reviewActive = true; reviewCommitted = false;
        reviewInitialPending = false;
        if (reviewBrowser == null) {
            reviewBrowser = new WebView2 { Dock = DockStyle.Fill, Visible = false };
            Controls.Add(reviewBrowser);
        }
        WireReviewBrowser();
    }

    async void WireReviewBrowser() {
        var view = reviewBrowser;
        try {
            if (reviewEnvironment == null) {
                var options = new CoreWebView2EnvironmentOptions();
                options.ExclusiveUserDataFolderAccess = true;
                reviewEnvironment = await CoreWebView2Environment.CreateAsync(null, reviewDirectory, options);
                if (!String.Equals(Path.GetFullPath(reviewEnvironment.UserDataFolder),
                                   Path.GetFullPath(reviewDirectory), StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("unexpected_review_directory");
            }
            if (!reviewActive || closing || !Object.ReferenceEquals(reviewBrowser, view)) return;
            await view.EnsureCoreWebView2Async(reviewEnvironment);
            if (!reviewActive || closing || !Object.ReferenceEquals(reviewBrowser, view)) return;
            reviewCore = view.CoreWebView2;
            ConfigureReviewCore();
            reviewInitialPending = true;
            reviewCommitted = false; reviewNavigationId = 0;
            if (browser != null) browser.Visible = false;
            reviewBrowser.Visible = true; reviewBrowser.BringToFront();
            state = "review_navigating"; Status();
            reviewCore.Navigate(ReviewEntry);
        } catch {
            if (reviewActive && !closing && Object.ReferenceEquals(reviewBrowser, view)) {
                NativeDiagnostics.Record("windows_webview", "startup_failed", "error", "startup", reviewDiagnosticOperation);
                reviewWebError = "initialization_failed";
                CloseFailedReviewBrowser();
            }
        }
    }

    void ConfigureReviewCore() {
        var settings = reviewCore.Settings;
        settings.AreHostObjectsAllowed = false;
        settings.IsWebMessageEnabled = false;
        settings.AreDevToolsEnabled = false;
        settings.AreDefaultScriptDialogsEnabled = false;
        settings.AreDefaultContextMenusEnabled = false;
        settings.AreBrowserAcceleratorKeysEnabled = false;
        settings.IsPasswordAutosaveEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsStatusBarEnabled = false;
        settings.IsZoomControlEnabled = false;
        settings.IsBuiltInErrorPageEnabled = false;

        reviewCore.NavigationStarting += (s, e) => ReviewNavigationStarting(e);
        reviewCore.FrameNavigationStarting += (s, e) => {
            if (!Internal(e.Uri)) { e.Cancel = true; blockedFrames++; }
        };
        reviewCore.NavigationCompleted += (s, e) => {
            if (!reviewActive || !Object.ReferenceEquals(reviewCore, s)) return;
            if (e.IsSuccess && SameReviewEntry(reviewCore.Source)) {
                if (!reviewCommitted && reviewState == "review")
                    NativeDiagnostics.Record("windows_publisher", "review_ready", operation: reviewDiagnosticOperation);
                reviewCommitted = true; reviewNavigationId = 0;
                state = "review_ready";
            } else if (e.NavigationId == reviewNavigationId) {
                reviewCommitted = false;
                if (!e.IsSuccess) {
                    NativeDiagnostics.Record("windows_webview", "navigation_failed", "warning", "refused", reviewDiagnosticOperation);
                    reviewWebError = e.WebErrorStatus.ToString();
                }
            }
            Status();
        };
        reviewCore.LaunchingExternalUriScheme += (s, e) => { e.Cancel = true; blockedNewWindows++; };
        reviewCore.NewWindowRequested += (s, e) => { e.Handled = true; blockedNewWindows++; };
        reviewCore.DownloadStarting += (s, e) => { e.Cancel = true; blockedDownloads++; };
        reviewCore.PermissionRequested += (s, e) => { e.State = CoreWebView2PermissionState.Deny; deniedPermissions++; };
        reviewCore.ServerCertificateErrorDetected += (s, e) => {
            NativeDiagnostics.Record("windows_webview", "tls_refused", "warning", "tls", reviewDiagnosticOperation);
            e.Action = CoreWebView2ServerCertificateErrorAction.Cancel;
            tlsErrors++; certificateFailed = true;
            string error = e.ErrorStatus.ToString();
            Post(() => {
                if (!reviewActive || !Object.ReferenceEquals(reviewCore, s)) return;
                reviewWebError = error;
                CloseFailedReviewBrowser();
            });
        };
        reviewCore.ProcessFailed += (s, e) => {
            string kind = e.ProcessFailedKind.ToString();
            Post(() => {
                if (!reviewActive || !Object.ReferenceEquals(reviewCore, s)) return;
                NativeDiagnostics.Record("windows_webview", "process_failed", "error", "unknown", reviewDiagnosticOperation);
                reviewProcessFailure = kind;
                CloseFailedReviewBrowser();
            });
        };
        reviewCore.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
        reviewCore.WebResourceRequested += (s, e) => ReviewResourceRequested(e);
    }

    void ReviewNavigationStarting(CoreWebView2NavigationStartingEventArgs e) {
        if (!reviewActive) { e.Cancel = true; return; }
        Uri uri;
        if (!Uri.TryCreate(e.Uri, UriKind.Absolute, out uri)) { e.Cancel = true; return; }
        if (uri.Scheme == "about" && uri.AbsoluteUri == "about:blank") return;
        if (!ReviewOriginMatches(uri) || !CleanReviewQuery(uri)) {
            e.Cancel = true; blockedNavigation++; return;
        }
        string path = uri.AbsolutePath;
        if (path == "/index.html") {
            // The first review navigation is host-initiated. Some WebView2
            // versions report it as user-initiated, so the one-shot pending
            // flag (not IsUserInitiated) authorizes exactly this entry load.
            if (!e.IsRedirected && reviewInitialPending) {
                reviewInitialPending = false;
                reviewCommitted = false; reviewNavigationId = e.NavigationId;
                return;
            }
            // A real user reload/back to the entry page discards any active candidate.
            if (e.IsUserInitiated && !e.IsRedirected && reviewCommitted) {
                if (reviewState == "review") DiscardLocalCandidate();
                reviewCommitted = false; reviewNavigationId = e.NavigationId;
                return;
            }
            e.Cancel = true; blockedNavigation++; return;
        }
        if (ReviewControl(path)) {
            // Cancel before any resource access; the action is a native decision.
            e.Cancel = true;
            if (!e.IsUserInitiated || e.IsRedirected) { blockedHandoffs++; return; }
            if (!reviewCommitted || reviewCore == null || !SameReviewEntry(reviewCore.Source)) {
                blockedHandoffs++; return;
            }
            HandleReviewAction(path);
            return;
        }
        e.Cancel = true; blockedNavigation++;
    }

    void HandleReviewAction(string path) {
        if (path == "/confirm") {
            if (reviewState != "review" || reviewProjection == null || reviewCandidate.Length == 0) return;
            if (reviewProjection.Expires <= DateTimeOffset.UtcNow.ToUnixTimeSeconds()) {
                reviewState = "expired"; reviewReason = "expired";
                PublisherStatus("publish", "request", "publisher_review_expired");
                return;
            }
            reviewState = "submitting";
            StartApproval("publish");
            return;
        }
        if (path == "/cancel") {
            if (reviewState != "review") return;
            DiscardLocalCandidate();
            reviewState = "cancelled"; reviewReason = "cancelled";
            Status();
            return;
        }
        if (path == "/retry") {
            if (reviewState != "pending_retry" || reviewCandidate.Length == 0) return;
            reviewState = "submitting";
            StartApproval("retry");
            return;
        }
        if (path == "/return" && reviewState != "submitting") Post(FinishLocalReview);
    }

    void DiscardLocalCandidate() {
        reviewCandidate = "";
        var worker = reviewWorker; reviewWorker = null;
        if (worker != null) worker.Dispose();
    }

    void StartApproval(string operation) {
        var worker = reviewWorker; string candidate = reviewCandidate;
        int targets = reviewProjection == null ? 0 : reviewProjection.TargetCount;
        if (worker == null || candidate.Length == 0) {
            reviewState = "refused"; reviewReason = "unavailable";
            PublisherStatus(operation, "request", "publisher_review_required"); return;
        }
        PublisherStatus(operation, "submitting");
        NativeDiagnostics.Record("windows_publisher", "approval_requested", operation: reviewDiagnosticOperation);
        Task.Run(() => {
            Dictionary<string, object> response;
            try {
                response = worker.Request(operation,
                    new KeyValuePair<string, object>("candidate", candidate));
            } catch { Post(() => ApplyApproval(worker, operation, null, targets)); return; }
            Post(() => ApplyApproval(worker, operation, response, targets));
        });
    }

    void ApplyApproval(PublisherWorker candidateWorker, string operation, Dictionary<string, object> response, int expectedTargets) {
        if (closing || !reviewActive || candidateWorker != reviewWorker || reviewState != "submitting") return;
        string error = ErrorCode(response), phase = ResponsePhase(response);
        if (response == null || PublisherWorker.IsTransportFailure(response) || error == "publisher_approval_not_acknowledged") {
            ApprovalUnconfirmed(operation, phase, error);
            return;
        }
        object value;
        bool ok = response != null && response.TryGetValue("ok", out value) && value is bool && (bool)value;
        if (ok) {
            int generation, targetCount;
            if (!HasResult(response, "approved") ||
                !response.TryGetValue("generation", out value) || !TryInt(value, out generation) || generation < 0 ||
                !response.TryGetValue("target_count", out value) || !TryInt(value, out targetCount) ||
                targetCount < 1 || (expectedTargets != 0 && targetCount != expectedTargets)) {
                ApprovalUnconfirmed(operation, "approval_response", "publisher_approval_response_invalid");
                return;
            } else {
                reviewState = "approved"; reviewReason = "";
                reviewGeneration = generation; reviewTargetCount = targetCount;
                PublisherStatus(operation, "completed");
                NativeDiagnostics.Record("windows_publisher", "approval_confirmed", operation: reviewDiagnosticOperation);
            }
        } else if (response != null && response.TryGetValue("retryable", out value) &&
                   value is bool && (bool)value) {
            // Keep exactly the signed approval and the same candidate; never re-sign.
            reviewState = "pending_retry"; reviewReason = "";
            PublisherStatus(operation, phase, error);
        } else {
            reviewState = "refused"; reviewReason = ReasonFor(error);
            PublisherStatus(operation, phase, error);
            DiscardLocalCandidate();
        }
        if (reviewState == "approved" || reviewState == "refused") {
            var worker = reviewWorker; reviewWorker = null;
            if (worker != null) { try { worker.Dispose(); } catch { } }
        }
    }

    void ApprovalUnconfirmed(string operation, string phase, string error) {
        FinishLocalReview();
        state = "approval_unconfirmed";
        ShowBanner(locale == "en" ? "Publishing status is unknown. Check delivery before trying again."
            : "Статус публикации неизвестен. Проверьте доставку перед повтором.", false);
        PublisherStatus(operation, phase, error);
    }

    void CloseFailedReviewBrowser() {
        if (reviewState == "submitting" || reviewState == "pending_retry") {
            ApprovalUnconfirmed(publisherOperation, "review_webview", "review_webview_interrupted_approval");
            return;
        }
        FinishLocalReview();
        state = "review_browser_failed";
        ShowBanner(locale == "en" ? "The review window could not open. Open the release review again."
            : "Не удалось открыть окно проверки. Откройте проверку выпуска ещё раз.", false);
        Status();
    }

    void FinishLocalReview() {
        bool hadReview = reviewActive || inAppReviewOpen;
        reviewActive = false; inAppReviewOpen = false;
        reviewCommitted = false; reviewInitialPending = false;
        reviewProjection = null; reviewAssets = null; reviewCandidate = "";
        reviewState = ""; reviewReason = ""; reviewGeneration = 0; reviewTargetCount = 0;
        reviewNavigationId = 0;
        var worker = reviewWorker; reviewWorker = null;
        if (worker != null) { try { worker.Dispose(); } catch { } }
        var coreLocal = reviewCore; reviewCore = null;
        if (coreLocal != null) {
            try { coreLocal.CookieManager.DeleteAllCookies(); } catch { }
            try { coreLocal.CallDevToolsProtocolMethodAsync("Page.resetNavigationHistory", "{}"); } catch { }
        }
        var view = reviewBrowser; reviewBrowser = null;
        if (view != null) { try { view.Dispose(); } catch { } }
        if (browser != null) { browser.Visible = true; browser.BringToFront(); }
        // Keep the isolated review profile until process cleanup: the WebView2
        // environment is still alive and deleting its data folder in place would
        // break the next review. Cookies and navigation history were cleared above;
        // the profile directory is removed on close/next launch.
        if (hadReview) { state = "review_closed"; Status(); }
    }

    void ReviewResourceRequested(CoreWebView2WebResourceRequestedEventArgs e) {
        try {
            string address = e.Request.Uri;
            if (Internal(address)) return;
            Uri uri;
            if (!Uri.TryCreate(address, UriKind.Absolute, out uri) ||
                !ReviewOriginMatches(uri) || !CleanReviewQuery(uri) ||
                !String.Equals(e.Request.Method, "GET", StringComparison.OrdinalIgnoreCase)) {
                DenyReview(e); return;
            }
            string path = uri.AbsolutePath;
            byte[] payload; string type;
            if (path == "/index.html") { payload = reviewAssets == null ? null : reviewAssets.Index; type = "text/html; charset=utf-8"; }
            else if (path == "/review.css") { payload = reviewAssets == null ? null : reviewAssets.Css; type = "text/css; charset=utf-8"; }
            else if (path == "/review.js") { payload = reviewAssets == null ? null : reviewAssets.Js; type = "text/javascript; charset=utf-8"; }
            else if (path == "/messages.json") { payload = reviewAssets == null ? null : reviewAssets.Messages; type = "application/json; charset=utf-8"; }
            else if (path == "/projection.json") { payload = ProjectionBytes(); type = "application/json; charset=utf-8"; }
            else { DenyReview(e); return; }
            if (payload == null) { DenyReview(e); return; }
            e.Response = reviewEnvironment.CreateWebResourceResponse(new MemoryStream(payload), 200, "OK",
                "Content-Type: " + type + "\r\n" +
                "Cache-Control: no-store\r\n" +
                "X-Content-Type-Options: nosniff\r\n" +
                "Referrer-Policy: no-referrer\r\n" +
                "Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'none'; connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'\r\n");
        } catch { DenyReview(e); }
    }

    void DenyReview(CoreWebView2WebResourceRequestedEventArgs e) {
        blockedRequests++;
        try {
            e.Response = reviewEnvironment.CreateWebResourceResponse(new MemoryStream(new byte[0]), 403, "Forbidden",
                "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n");
        } catch { }
    }

    byte[] ProjectionBytes() {
        bool terminal = reviewState == "refused" || reviewState == "expired" || reviewState == "cancelled";
        Dictionary<string, object> body;
        if (reviewProjection == null || terminal) {
            body = new Dictionary<string, object>();
            body["version"] = 1; body["state"] = reviewState;
            body["plan"] = null; body["targets"] = new object[0]; body["included"] = new object[0];
            body["excluded"] = new object[0]; body["package_files"] = new object[0];
            body["counts"] = new Dictionary<string, object> {
                { "targets", 0 }, { "included", 0 }, { "excluded", 0 },
                { "package_files", 0 }, { "settings_version", 0 } };
        } else {
            body = new Dictionary<string, object>(reviewProjection.Body);
            body["state"] = reviewState;
        }
        body["locale"] = locale;
        body["result"] = ResultBody();
        var serializer = new JavaScriptSerializer { MaxJsonLength = 3 * 1024 * 1024, RecursionLimit = 32 };
        return Encoding.UTF8.GetBytes(serializer.Serialize(body));
    }

    Dictionary<string, object> ResultBody() {
        if (reviewState == "approved")
            return new Dictionary<string, object> {
                { "state", "approved" }, { "generation", reviewGeneration },
                { "target_count", reviewTargetCount } };
        if (reviewState == "refused" || reviewState == "expired" || reviewState == "cancelled")
            return new Dictionary<string, object> {
                { "state", "refused" }, { "reason", reviewReason.Length == 0 ? "unavailable" : reviewReason } };
        return null;
    }

    string ErrorCode(Dictionary<string, object> response) {
        return PublisherWorker.DiagnosticLabel(response, "error", "publisher_worker_refused");
    }

    static string ResponsePhase(Dictionary<string, object> response) {
        return PublisherWorker.DiagnosticLabel(response, "phase", "response");
    }

    static bool HasResult(Dictionary<string, object> response, string expected) {
        object item;
        return response.TryGetValue("result", out item) && String.Equals(item as string, expected, StringComparison.Ordinal);
    }

    static string ReasonFor(string error) {
        switch (error) {
            case "publisher_page_link_expired":
            case "native_ticket_expired":
                return "expired";
            case "publisher_page_link_refused":
            case "publisher_content_origin_refused":
            case "publisher_maintenance_origin_refused":
            case "publisher_review_summary_refused":
            case "publisher_review_scope_refused":
            case "publisher_review_target_set":
                return "changed_plan";
            case "native_ticket_bound":
            case "native_session_required":
            case "native_credential_required":
            case "session_required":
            case "publisher_native_ticket_refused":
                return "changed_session";
            case "permission_required":
            case "publisher_approval_scope":
            case "publisher_scope_refused":
            case "publisher_review_renderer_mismatch":
                return "changed_authority";
            case "publisher_review_inventory_substitution":
            case "publisher_review_snapshot_substitution":
            case "publisher_review_content_substitution":
            case "publisher_review_revision_substitution":
                return "changed_package";
            case "publisher_page_review_changed":
                return "changed_plan";
            case "publisher_approval_refused":
            case "publisher_approval_not_acknowledged":
                return "approval_refused";
            default:
                return "unavailable";
        }
    }

    static bool ReviewOriginMatches(Uri uri) {
        return uri.Scheme == Uri.UriSchemeHttps && uri.UserInfo.Length == 0 &&
               uri.Fragment.Length == 0 && uri.Port == 443 &&
               String.Equals(uri.Host, "review.kiosk.invalid", StringComparison.OrdinalIgnoreCase);
    }

    static bool CleanReviewQuery(Uri uri) {
        return uri.Query.Length == 0 && uri.OriginalString.IndexOf('?') < 0;
    }

    static bool SameReviewEntry(string value) {
        Uri uri;
        if (!Uri.TryCreate(value, UriKind.Absolute, out uri) || !ReviewOriginMatches(uri)) return false;
        return uri.AbsolutePath == "/index.html" && CleanReviewQuery(uri);
    }

    static bool ReviewControl(string path) {
        return path == "/confirm" || path == "/cancel" || path == "/return" || path == "/retry";
    }

    void Post(Action action, Action abandoned = null) {
        if (closing) { if (abandoned != null) abandoned(); return; }
        try {
            BeginInvoke((Action)(() => {
                if (closing) { if (abandoned != null) abandoned(); return; }
                try { action(); } catch { if (abandoned != null) abandoned(); }
            }));
        } catch { if (abandoned != null) abandoned(); }
    }

    static bool TryInt(object value, out int result) {
        result = 0;
        if (value is int) { result = (int)value; return true; }
        return false;
    }

    async void ClearAfterLogout() {
        clearing = true; state = "clearing_local_session"; Status();
        try {
            // Server logout already ran through the ordinary CSRF-protected form.
            // Local cleanup: cookies, storage, cache, history, autofill/password.
            if (core != null) {
                await core.Profile.ClearBrowsingDataAsync(CoreWebView2BrowsingDataKinds.AllProfile);
                core.CookieManager.DeleteAllCookies();
                await core.CallDevToolsProtocolMethodAsync("Page.resetNavigationHistory", "{}");
            }
            logoutCleared = true;
        } catch { logoutCleared = false; }
        clearing = false;
        state = "logged_out";
        if (!closing) {
            ShowBanner(maintenance ? "Вы вышли. Локальные cookie, хранилище и история обслуживания очищены."
                                   : "Вы вышли. Локальные cookie, хранилище и история администрирования очищены.", false);
            core.Navigate(maintenance ? origin.AbsoluteUri + "?kiosk_app=publication-v1"
                                      : origin.AbsoluteUri + "admin/login");
        }
        Status();
    }

    // Called after Application.Run when the window is closed. Deletes this task's
    // isolated WebView profile data so a new launch cannot restore a session.
    public bool FinishCleanup() {
        var released = Stopwatch.StartNew();
        while (!browserExited && released.ElapsedMilliseconds < 4000) {
            Application.DoEvents(); Thread.Sleep(50);
        }
        var wait = Stopwatch.StartNew();
        while (wait.ElapsedMilliseconds < 4000) {
            try {
                if (Directory.Exists(browserDirectory)) Directory.Delete(browserDirectory, true);
                if (Directory.Exists(reviewDirectory)) Directory.Delete(reviewDirectory, true);
                try { File.Delete(cleanupMarker); } catch { }
                cleanup = "profile_data_deleted"; Status();
                return true;
            } catch {
                Application.DoEvents(); Thread.Sleep(200);
            }
        }
        // Runtime files may stay mapped briefly; cookies were already deleted and
        // the persisted marker deletes the whole profile before the next launch.
        cleanup = "profile_data_delete_pending_next_launch"; Status();
        return false;
    }
}

sealed class MaintenanceBroker : IDisposable {
    const string PortVariable = "KIOSK_MAINTENANCE_BROKER_PORT";
    const string KeyVariable = "KIOSK_MAINTENANCE_BROKER_KEY";
    const string KeyHeader = "X-Kiosk-Broker-Key";
    const string ErrorHeader = "X-Kiosk-Broker-Error";
    const int MaxBodyBytes = 32 * 1024 * 1024, MaxHeadersChars = 64 * 1024;
    public const string NoStore = "Cache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n";
    static readonly HashSet<string> Excluded = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
        "Host", "Connection", "Keep-Alive", "Proxy-Authenticate", "Proxy-Authorization", "Proxy-Connection",
        "TE", "Trailer", "Transfer-Encoding", "Upgrade", "Expect", "Forwarded"
    };
    static readonly HashSet<string> Methods = new HashSet<string>(StringComparer.Ordinal) {
        "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"
    };
    static readonly Regex KeyPattern = new Regex(@"\A[0-9a-f]{64}\z");
    readonly string loopback, key;
    readonly HttpClient client;
    readonly CancellationTokenSource ending = new CancellationTokenSource();
    readonly SemaphoreSlim capacity = new SemaphoreSlim(8, 8);

    MaintenanceBroker(int port, string keyValue) {
        loopback = "http://127.0.0.1:" + port.ToString(CultureInfo.InvariantCulture);
        key = keyValue;
        client = new HttpClient(new HttpClientHandler {
            UseProxy = false, UseCookies = false, AllowAutoRedirect = false
        });
        client.Timeout = Timeout.InfiniteTimeSpan;
    }

    public static MaintenanceBroker FromEnvironment(bool enabled) {
        string port = Environment.GetEnvironmentVariable(PortVariable);
        string key = Environment.GetEnvironmentVariable(KeyVariable);
        Environment.SetEnvironmentVariable(PortVariable, null);
        Environment.SetEnvironmentVariable(KeyVariable, null);
        if (!enabled || (port == null && key == null)) return null;
        int number;
        if (!Int32.TryParse(port, NumberStyles.None, CultureInfo.InvariantCulture, out number) ||
            number < 1 || number > 65535 || key == null || !KeyPattern.IsMatch(key))
            throw new InvalidDataException("maintenance_broker_config_refused");
        return new MaintenanceBroker(number, key);
    }

    public sealed class Reply {
        public readonly int Status;
        public readonly string Reason, Headers, Error;
        public Stream Body;

        public Reply(int status, string reason, string headers, Stream body, string error) {
            Status = status; Reason = reason; Headers = headers; Body = body; Error = error;
        }

        public static Reply Unavailable(string error) {
            return new Reply(502, "Unavailable", NoStore, null, error);
        }
    }

    public async Task<Reply> Forward(string path, CoreWebView2WebResourceRequest incoming) {
        string method = incoming.Method;
        if (!Methods.Contains(method) || path.Length < 1 || path[0] != '/' || path.StartsWith("//", StringComparison.Ordinal))
            return new Reply(403, "Forbidden", NoStore, null, "connection");
        // The deadline also bounds stalled bodies and requests queued for a slot.
        using (var deadline = CancellationTokenSource.CreateLinkedTokenSource(ending.Token)) {
            deadline.CancelAfter(TimeSpan.FromSeconds(15));
            var token = deadline.Token;
            await capacity.WaitAsync(token);
            try {
                using (var outbound = new HttpRequestMessage(new HttpMethod(method), new Uri(loopback + path))) {
                    var fields = new List<KeyValuePair<string, string>>();
                    var excluded = new HashSet<string>(Excluded, StringComparer.OrdinalIgnoreCase);
                    int headerChars = 0;
                    foreach (var header in incoming.Headers) {
                        headerChars += header.Key.Length + header.Value.Length + 4;
                        if (headerChars > MaxHeadersChars)
                            return new Reply(431, "Request Headers Too Large", NoStore, null, "capacity");
                        fields.Add(header);
                        if (NameIs(header.Key, "Connection")) AddConnectionFields(excluded, header.Value);
                    }
                    using (var source = incoming.Content) {
                        if (source != null) {
                            var body = await ReadBounded(source, null, token);
                            if (body == null) return new Reply(413, "Content Too Large", NoStore, null, "capacity");
                            outbound.Content = new StreamContent(body);
                        } else if (method == "POST" || method == "PUT" || method == "PATCH") {
                            outbound.Content = new ByteArrayContent(new byte[0]);
                        }
                    }
                    foreach (var header in fields) {
                        if (!ForwardHeader(header.Key, header.Value, excluded) || NameIs(header.Key, "Content-Length")) continue;
                        if (!outbound.Headers.TryAddWithoutValidation(header.Key, header.Value) && outbound.Content != null)
                            outbound.Content.Headers.TryAddWithoutValidation(header.Key, header.Value);
                    }
                    outbound.Headers.Add(KeyHeader, key);
                    outbound.Headers.ExpectContinue = false;
                    outbound.Headers.ConnectionClose = true;
                    using (var response = await client.SendAsync(outbound, HttpCompletionOption.ResponseHeadersRead, token)) {
                        return await Receive(method, response, token);
                    }
                }
            } finally { capacity.Release(); }
        }
    }

    static async Task<Reply> Receive(string method, HttpResponseMessage response, CancellationToken token) {
        int status = (int)response.StatusCode;
        var excluded = new HashSet<string>(Excluded, StringComparer.OrdinalIgnoreCase);
        foreach (var value in response.Headers.Connection) AddConnectionFields(excluded, value);
        var headers = new StringBuilder();
        AppendHeaders(headers, response.Headers, excluded);
        if (response.Content != null) AppendHeaders(headers, response.Content.Headers, excluded);
        if (headers.Length > MaxHeadersChars) return Reply.Unavailable("capacity");
        string error = "";
        IEnumerable<string> values;
        if (status >= 400 && response.Headers.TryGetValues(ErrorHeader, out values)) {
            foreach (var value in values) if (value == "tls" || value == "connection" || value == "capacity") error = value;
        }
        Stream body = null;
        if (response.Content != null && method != "HEAD" && status != 204 && status != 304) {
            using (var source = await response.Content.ReadAsStreamAsync()) {
                // .NET Framework's HTTP response stream may already be reading
                // when the token is cancelled. Closing it also ends that read.
                using (token.Register(() => { try { source.Dispose(); } catch { } }))
                    body = await ReadBounded(source, response.Content.Headers.ContentLength, token);
                if (body == null) return Reply.Unavailable("capacity");
            }
        }
        return new Reply(status, response.ReasonPhrase ?? "", headers.ToString(), body, error);
    }

    static async Task<MemoryStream> ReadBounded(Stream source, long? length, CancellationToken token) {
        if (length > MaxBodyBytes) return null;
        var body = new MemoryStream();
        try {
            var block = new byte[65536];
            for (int count; (count = await source.ReadAsync(block, 0, block.Length, token)) != 0;) {
                if (body.Length + count > MaxBodyBytes) { body.Dispose(); return null; }
                body.Write(block, 0, count);
            }
            if (length.HasValue && body.Length != length.Value) throw new InvalidDataException("maintenance_broker_response_length");
            body.Position = 0;
            return body;
        } catch { body.Dispose(); throw; }
    }

    static void AddConnectionFields(HashSet<string> excluded, string value) {
        foreach (string field in value.Split(',')) excluded.Add(field.Trim());
    }

    static bool NameIs(string actual, string expected) {
        return String.Equals(actual, expected, StringComparison.OrdinalIgnoreCase);
    }

    static bool ForwardHeader(string name, string value, HashSet<string> excluded) {
        return !excluded.Contains(name) && !name.StartsWith("X-Kiosk-Broker-", StringComparison.OrdinalIgnoreCase) &&
            !name.StartsWith("X-Forwarded-", StringComparison.OrdinalIgnoreCase) &&
            value.IndexOf('\r') < 0 && value.IndexOf('\n') < 0 && value.IndexOf('\0') < 0;
    }

    static void AppendHeaders(StringBuilder destination, HttpHeaders headers, HashSet<string> excluded) {
        foreach (var header in headers) foreach (var value in header.Value) {
            if (ForwardHeader(header.Key, value, excluded)) destination.Append(header.Key).Append(": ").Append(value).Append("\r\n");
        }
    }

    public void Dispose() {
        ending.Cancel();
        client.Dispose();
    }
}

sealed class MaintenanceSettings {
    public readonly Uri Origin;
    public readonly string PublisherRoot, MaintenanceCa;

    MaintenanceSettings(Uri origin, string publisherRoot, string maintenanceCa) {
        Origin = origin; PublisherRoot = publisherRoot; MaintenanceCa = maintenanceCa;
    }

    public static MaintenanceSettings Load(string rootValue) {
        string root = Path.GetFullPath(rootValue).TrimEnd(Path.DirectorySeparatorChar,
            Path.AltDirectorySeparatorChar);
        string configuration = Path.Combine(root, "maintenance.json");
        if (!File.Exists(configuration) || NoLinks(configuration) == false)
            throw new InvalidDataException("maintenance_config_required");
        if (new FileInfo(configuration).Length <= 0 || new FileInfo(configuration).Length > 16384)
            throw new InvalidDataException("maintenance_config_refused");
        Dictionary<string, object> value;
        try {
            var serializer = new JavaScriptSerializer { MaxJsonLength = 16384, RecursionLimit = 8 };
            value = serializer.Deserialize<Dictionary<string, object>>(
                File.ReadAllText(configuration, Encoding.UTF8));
        } catch { throw new InvalidDataException("maintenance_config_refused"); }
        if (value == null || value.Count != 4 || !value.ContainsKey("schema_version") ||
            !value.ContainsKey("maintenance_origin") || !value.ContainsKey("maintenance_ca") ||
            !value.ContainsKey("publisher_root") || !(value["schema_version"] is int) ||
            (int)value["schema_version"] != 1)
            throw new InvalidDataException("maintenance_config_refused");
        string originValue = value["maintenance_origin"] as string;
        Uri origin = AdminWindow.ParseOrigin(originValue);
        if (origin == null) throw new InvalidDataException("maintenance_config_refused");
        string ca = SafePath(root, value["maintenance_ca"] as string);
        string publisher = SafePath(root, value["publisher_root"] as string);
        if (!File.Exists(ca) || !NoLinks(ca)) throw new InvalidDataException("maintenance_ca_required");
        if (new FileInfo(ca).Length <= 0 || new FileInfo(ca).Length > 65536)
            throw new InvalidDataException("maintenance_config_refused");
        if (Directory.Exists(publisher) && !NoLinks(publisher))
            throw new InvalidDataException("maintenance_config_refused");
        return new MaintenanceSettings(origin, publisher, ca);
    }

    static bool NoLinks(string path) {
        return (File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0;
    }

    static string SafePath(string root, string relative) {
        if (String.IsNullOrEmpty(relative) || relative.Length > 128 || Path.IsPathRooted(relative) ||
            relative.IndexOf(':') >= 0) throw new InvalidDataException("maintenance_config_refused");
        foreach (string part in relative.Split(new char[] { '\\', '/' }, StringSplitOptions.None))
            if (part.Length == 0 || part == "." || part == "..")
                throw new InvalidDataException("maintenance_config_refused");
        string full = Path.GetFullPath(Path.Combine(root, relative));
        string prefix = root + Path.DirectorySeparatorChar;
        if (!full.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("maintenance_config_refused");
        return full;
    }
}

static class MaintenanceWorker {
    public static string Find(string directory) {
        string[] candidates = new string[] {
            Path.Combine(directory, "..", "KioskConnect.exe"),
            Path.Combine(directory, "..", "dist", "KioskConnect", "KioskConnect.exe"),
            Path.Combine(directory, "KioskConnect.exe"),
            Path.Combine(directory, "..", "KioskConnect", "KioskConnect.exe"),
        };
        foreach (string candidate in candidates) {
            try {
                string full = Path.GetFullPath(candidate);
                if (File.Exists(full) && (File.GetAttributes(full) & FileAttributes.ReparsePoint) == 0)
                    return full;
            } catch { }
        }
        return "";
    }
}

sealed class MaintenanceHandoff {
    public readonly string Value;
    MaintenanceHandoff(string value) { Value = value; }

    public static bool IsEditor(string value) {
        return !String.IsNullOrEmpty(value) &&
               value.StartsWith("kiosk://roaming/editor#", StringComparison.Ordinal);
    }

    public static bool TryParse(string value, Uri maintenanceOrigin, out MaintenanceHandoff parsed) {
        return TryParse(value, "kiosk://roaming/page", maintenanceOrigin, out parsed);
    }

    public static bool TryParseEditor(string value, Uri maintenanceOrigin, out MaintenanceHandoff parsed) {
        return TryParse(value, "kiosk://roaming/editor", maintenanceOrigin, out parsed);
    }

    static bool TryParse(string value, string route, Uri maintenanceOrigin, out MaintenanceHandoff parsed) {
        parsed = null;
        if (String.IsNullOrEmpty(value) || value.Length > 1024 ||
            !value.StartsWith(route + "#", StringComparison.Ordinal))
            return false;
        int marker = value.IndexOf('#');
        if (marker != route.Length || value.IndexOf('?') >= 0) return false;
        string[] pieces = value.Substring(marker + 1).Split('&');
        if (pieces.Length != 5) return false;
        var fields = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach (string piece in pieces) {
            int equals = piece.IndexOf('=');
            if (equals <= 0 || equals != piece.LastIndexOf('=') || equals + 1 >= piece.Length) return false;
            string key = piece.Substring(0, equals), decoded;
            if (!TryDecode(piece.Substring(equals + 1), out decoded) || fields.ContainsKey(key)) return false;
            fields[key] = decoded;
        }
        if (fields.Count != 5 || !fields.ContainsKey("version") || !fields.ContainsKey("token") ||
            !fields.ContainsKey("expires") || !fields.ContainsKey("content_origin") ||
            !fields.ContainsKey("maintenance_origin")) return false;
        if (fields["version"] != "1" || !System.Text.RegularExpressions.Regex.IsMatch(fields["token"], "\\A[0-9a-f]{64}\\z") ||
            !System.Text.RegularExpressions.Regex.IsMatch(fields["expires"], "\\A[0-9]{1,12}\\z"))
            return false;
        long expires;
        if (!Int64.TryParse(fields["expires"], out expires) ||
            expires <= DateTimeOffset.UtcNow.ToUnixTimeSeconds()) return false;
        Uri content = AdminWindow.ParseOrigin(fields["content_origin"]);
        Uri maintenance = AdminWindow.ParseOrigin(fields["maintenance_origin"]);
        string expectedMaintenance = maintenanceOrigin.GetComponents(UriComponents.SchemeAndServer, UriFormat.UriEscaped);
        if (content == null || maintenance == null ||
            !AdminWindow.SameOrigin(maintenanceOrigin, fields["maintenance_origin"]) ||
            maintenance.GetComponents(UriComponents.SchemeAndServer, UriFormat.UriEscaped) != expectedMaintenance)
            return false;
        parsed = new MaintenanceHandoff(value);
        return true;
    }

    static bool TryDecode(string value, out string decoded) {
        decoded = null;
        var bytes = new List<byte>();
        for (int index = 0; index < value.Length; index++) {
            char item = value[index];
            if (item == '+') return false;
            if (item == '%') {
                if (index + 2 >= value.Length) return false;
                int high = Hex(value[index + 1]), low = Hex(value[index + 2]);
                if (high < 0 || low < 0) return false;
                bytes.Add((byte)((high << 4) | low)); index += 2;
            } else if (item <= 127 && item >= 32) bytes.Add((byte)item);
            else return false;
        }
        try { decoded = new UTF8Encoding(false, true).GetString(bytes.ToArray()); return true; }
        catch { return false; }
    }

    static int Hex(char value) {
        if (value >= '0' && value <= '9') return value - '0';
        if (value >= 'a' && value <= 'f') return value - 'a' + 10;
        if (value >= 'A' && value <= 'F') return value - 'A' + 10;
        return -1;
    }
}

sealed class PublisherWorker : IDisposable {
    const int ReadyTimeoutMs = 30000;
    const int ReviewTimeoutMs = 300000;
    const int OtherTimeoutMs = 60000;
    const int CloseTimeoutMs = 500;
    const int MaxFrameLength = 2 * 1024 * 1024 + 65536;
    readonly Process process;
    readonly StreamWriter input;
    readonly StreamReader output;
    readonly object exchange = new object();
    readonly int operationTimeoutMs;
    readonly JavaScriptSerializer serializer = new JavaScriptSerializer { MaxJsonLength = 4 * 1024 * 1024, RecursionLimit = 32 };
    public readonly bool Ready;
    public readonly string Error, Phase;
    public readonly Dictionary<string, object> Status;
    int disposed;

    public PublisherWorker(string executable, string root) : this(executable, root, ReadyTimeoutMs, 0) { }

    internal PublisherWorker(string executable, string root, int startupTimeoutMs, int operationTimeoutMs)
        : this(executable, root, startupTimeoutMs, operationTimeoutMs, null) { }

    internal PublisherWorker(string executable, string root, Guid? diagnosticOperation)
        : this(executable, root, ReadyTimeoutMs, 0, diagnosticOperation) { }

    PublisherWorker(string executable, string root, int startupTimeoutMs, int operationTimeoutMs, Guid? diagnosticOperation) {
        this.operationTimeoutMs = operationTimeoutMs;
        Process started = null;
        StreamWriter writer = null;
        StreamReader reader = null;
        bool ready = false;
        string error = "", phase = "";
        Dictionary<string, object> status = null;
        try {
            var start = new ProcessStartInfo {
                FileName = executable,
                Arguments = "--inapp-publisher --root \"" + root.TrimEnd(Path.DirectorySeparatorChar,
                    Path.AltDirectorySeparatorChar).Replace("\"", "") + "\"",
                WorkingDirectory = Path.GetDirectoryName(executable),
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardInput = true,
                RedirectStandardOutput = true,
                RedirectStandardError = false,
            };
            start.EnvironmentVariables.Remove("KIOSK_DIAGNOSTIC_OPERATION");
            if (diagnosticOperation.HasValue)
                start.EnvironmentVariables["KIOSK_DIAGNOSTIC_OPERATION"] = diagnosticOperation.Value.ToString("N");
            started = new Process { StartInfo = start };
            if (!started.Start()) throw new InvalidOperationException();
            writer = new StreamWriter(started.StandardInput.BaseStream, new UTF8Encoding(false)) { AutoFlush = true };
            reader = new StreamReader(started.StandardOutput.BaseStream, new UTF8Encoding(false, true));
            var greeting = AwaitFrame(ReadFrame(reader, "ready", "handshake"), startupTimeoutMs, "handshake");
            ready = Bool(greeting, "ok");
            if (ready) {
                object value;
                status = greeting.TryGetValue("status", out value) ? value as Dictionary<string, object> : null;
                if (status == null) {
                    ready = false;
                    greeting = TransportFailure("publisher_worker_protocol", "handshake");
                }
            }
            if (!ready) {
                error = DiagnosticLabel(greeting, "error", "publisher_worker_refused");
                phase = DiagnosticLabel(greeting, "phase", "handshake");
            }
        } catch {
            ready = false; error = "publisher_worker_start_failed"; phase = "launch";
        }
        process = started; input = writer; output = reader;
        Ready = ready; Error = error; Phase = phase; Status = status;
        if (!ready) Stop(false);
    }

    public Dictionary<string, object> Request(string operation, params KeyValuePair<string, object>[] values) {
        lock (exchange) {
            if (!Ready || Volatile.Read(ref disposed) != 0)
                return TransportFailure(Error.Length == 0 ? "publisher_worker_closed" : Error, Phase);
            var request = new Dictionary<string, object> { { "op", operation } };
            if (values != null) foreach (var value in values) request[value.Key] = value.Value;
            int timeout = operationTimeoutMs > 0 ? operationTimeoutMs :
                operation == "review" ? ReviewTimeoutMs : OtherTimeoutMs;
            var response = AwaitFrame(SendFrame(request), timeout, "exchange");
            if (IsTransportFailure(response)) Stop(false);
            return response;
        }
    }

    async Task<Dictionary<string, object>> SendFrame(Dictionary<string, object> request) {
        try { await input.WriteLineAsync(serializer.Serialize(request)).ConfigureAwait(false); }
        catch { return TransportFailure("publisher_worker_io", "write"); }
        return await ReadFrame(output, "result", "response").ConfigureAwait(false);
    }

    async Task<Dictionary<string, object>> ReadFrame(StreamReader source, string type, string phase) {
        var buffer = new char[4096];
        var frame = new StringBuilder();
        try {
            while (true) {
                int count = await source.ReadAsync(buffer, 0, buffer.Length).ConfigureAwait(false);
                if (count == 0)
                    return TransportFailure(frame.Length == 0 ? "publisher_worker_eof" : "publisher_worker_protocol", phase);
                int newline = Array.IndexOf(buffer, '\n', 0, count);
                int length = newline < 0 ? count : newline;
                if (frame.Length + length > MaxFrameLength || (newline >= 0 && newline != count - 1))
                    return TransportFailure("publisher_worker_protocol", phase);
                frame.Append(buffer, 0, length);
                if (newline >= 0) break;
            }
        } catch (DecoderFallbackException) { return TransportFailure("publisher_worker_protocol", phase); }
        catch { return TransportFailure("publisher_worker_io", phase); }
        try {
            var message = serializer.Deserialize<Dictionary<string, object>>(frame.ToString());
            object value;
            if (message != null && !message.ContainsKey("transport_error") &&
                message.TryGetValue("type", out value) && String.Equals(value as string, type, StringComparison.Ordinal) &&
                message.TryGetValue("ok", out value) && value is bool) return message;
        } catch { }
        return TransportFailure("publisher_worker_protocol", phase);
    }

    static Dictionary<string, object> AwaitFrame(Task<Dictionary<string, object>> pending, int timeout, string phase) {
        if (!pending.Wait(timeout)) return TransportFailure("publisher_worker_timeout", phase);
        return pending.Result;
    }

    static Dictionary<string, object> TransportFailure(string error, string phase) {
        return new Dictionary<string, object> { { "ok", false }, { "error", error }, { "phase", phase }, { "transport_error", true } };
    }

    public static bool IsTransportFailure(Dictionary<string, object> response) {
        return Bool(response, "transport_error");
    }

    static bool Bool(Dictionary<string, object> value, string key) {
        object item;
        return value != null && value.TryGetValue(key, out item) && item is bool && (bool)item;
    }

    public static string DiagnosticLabel(Dictionary<string, object> value, string key, string fallback) {
        object item;
        string text = value != null && value.TryGetValue(key, out item) ? item as string : null;
        return text != null && System.Text.RegularExpressions.Regex.IsMatch(text, "\\A[a-z][a-z0-9_]{0,63}\\z")
            ? text : fallback;
    }

    void Stop(bool graceful) {
        if (Interlocked.Exchange(ref disposed, 1) != 0) return;
        if (graceful && Monitor.TryEnter(exchange)) {
            try {
                if (process != null && !process.HasExited && input.WriteLineAsync("{\"op\":\"quit\"}").Wait(CloseTimeoutMs))
                    process.WaitForExit(CloseTimeoutMs);
            } catch { }
            finally { Monitor.Exit(exchange); }
        }
        try { if (process != null && !process.HasExited) process.Kill(); } catch { }
        try { if (input != null) input.Dispose(); } catch { }
        try { if (output != null) output.Dispose(); } catch { }
        try { if (process != null) process.Dispose(); } catch { }
    }

    public void Dispose() { Stop(true); }
}

// Legacy native review dialog retained only for source stability. The routine
// Maintenance path never constructs it: final review renders in the main
// KioskConnect content area through the local review WebView above.
sealed class LegacyUnusedReviewForm : Form {
    readonly string executable, root, link;
    readonly Label status = new Label { Dock = DockStyle.Top, Height = 58, Padding = new Padding(10, 8, 10, 4),
                                       TextAlign = System.Drawing.ContentAlignment.MiddleLeft };
    readonly TextBox facts = new TextBox { Dock = DockStyle.Fill, Multiline = true, ReadOnly = true,
                                          ScrollBars = ScrollBars.Both, WordWrap = false,
                                          Font = new System.Drawing.Font("Consolas", 9) };
    readonly CheckBox consent = new CheckBox { Text = "Я независимо сверил точный план, авторов, решения и цели",
                                               AutoSize = true, Enabled = false };
    readonly Button publish = new Button { Text = "Опубликовать эту страницу", Width = 205, Enabled = false };
    readonly Button retry = new Button { Text = "Повторить отправку", Width = 170, Enabled = false, Visible = false };
    readonly Button close = new Button { Text = "Закрыть", Width = 100, DialogResult = DialogResult.Cancel };
    PublisherWorker worker;
    Dictionary<string, object> review;
    string candidate = "";
    bool busy, closingForm;

    public bool Published { get; private set; }

    public LegacyUnusedReviewForm(string executableValue, string rootValue, string linkValue) {
        executable = executableValue; root = rootValue; link = linkValue;
        Text = "Kiosk — проверка публикации страницы";
        Width = 980; Height = 780; MinimumSize = new System.Drawing.Size(760, 560);
        StartPosition = FormStartPosition.CenterParent;
        ShowInTaskbar = false;
        var footer = new Panel { Dock = DockStyle.Bottom, Height = 108, Padding = new Padding(10) };
        var actions = new FlowLayoutPanel { Dock = DockStyle.Bottom, Height = 44, FlowDirection = FlowDirection.LeftToRight,
                                           WrapContents = false };
        actions.Controls.Add(publish); actions.Controls.Add(retry); actions.Controls.Add(close);
        footer.Controls.Add(actions); footer.Controls.Add(consent);
        consent.Dock = DockStyle.Top;
        Controls.Add(facts); Controls.Add(footer); Controls.Add(status);
        consent.CheckedChanged += (s, e) => UpdatePublish();
        publish.Click += (s, e) => BeginPublish("publish");
        retry.Click += (s, e) => BeginPublish("retry");
        CancelButton = close;
        Shown += (s, e) => StartWorker();
        FormClosing += (s, e) => { closingForm = true; var current = worker; worker = null; if (current != null) current.Dispose(); };
    }

    void StartWorker() {
        SetBusy(true, "Запуск локальной проверки. Данные страницы не передаются в WebView.");
        Task.Run(() => {
            var client = new PublisherWorker(executable, root);
            Post(() => {
                if (closingForm) { client.Dispose(); return; }
                worker = client;
                if (!client.Ready) {
                    SetBusy(false, StatusFor(client.Error));
                    return;
                }
                StartReview();
            });
        });
    }

    void StartReview() {
        var client = worker;
        if (client == null) return;
        SetBusy(true, "Проверка подписи, плана, целей и точных байтов пакетов выполняется локально.");
        Task.Run(() => {
            var response = client.Request("review", new KeyValuePair<string, object>("link", link));
            Post(() => ApplyReview(response));
        });
    }

    void ApplyReview(Dictionary<string, object> response) {
        if (closingForm) return;
        if (response == null || !Bool(response, "ok")) {
            review = null; candidate = ""; SetBusy(false, StatusFor(Error(response)));
            return;
        }
        try {
            var value = Map(response, "summary");
            facts.Text = FormatSummary(value);
            candidate = Exact(value, "candidate");
            review = value;
            consent.Enabled = true; consent.Checked = false;
            SetBusy(false, "Проверка завершена. Сверьте все данные и подтвердите публикацию вручную.");
        } catch {
            review = null; candidate = ""; SetBusy(false, "Локальная сводка плана отклонена. Публикация не подписана.");
        }
    }

    void BeginPublish(string operation) {
        if (busy || review == null || candidate.Length == 0 || !consent.Checked || worker == null) return;
        var client = worker; string identity = candidate;
        SetBusy(true, operation == "retry" ? "Повторная отправка уже подписанного точного плана."
                                           : "Подписание точного проверенного плана и отправка на сервер.");
        Task.Run(() => {
            var response = client.Request(operation,
                new KeyValuePair<string, object>("candidate", identity));
            Post(() => ApplyPublish(response));
        });
    }

    void ApplyPublish(Dictionary<string, object> response) {
        if (closingForm) return;
        if (response != null && Bool(response, "ok")) {
            Published = true;
            consent.Checked = false; consent.Enabled = false;
            review = null; candidate = "";
            var generation = "";
            try {
                var distribution = Map(response, "distribution");
                object item;
                if (distribution.TryGetValue("generation", out item) && item is int)
                    generation = " Поколение " + Convert.ToString(item) + ".";
            } catch { }
            SetBusy(false, "Публикация принята сервером." + generation);
            publish.Enabled = false; retry.Enabled = false; retry.Visible = false;
            close.Text = "Закрыть";
            return;
        }
        bool retryable = response != null && Bool(response, "retryable");
        string message = StatusFor(Error(response));
        if (retryable) {
            SetBusy(false, message + " Подписанный план сохранён; можно повторить ту же отправку.");
            retry.Visible = true; retry.Enabled = true; publish.Enabled = false;
        } else {
            review = null; candidate = ""; consent.Checked = false; consent.Enabled = false;
            SetBusy(false, message);
            publish.Enabled = false; retry.Enabled = false; retry.Visible = false;
        }
    }

    void SetBusy(bool value, string message) {
        busy = value;
        status.Text = message;
        consent.Enabled = !value && review != null;
        if (value) { publish.Enabled = false; retry.Enabled = false; }
        else UpdatePublish();
    }

    void UpdatePublish() {
        publish.Enabled = !busy && review != null && consent.Checked && candidate.Length != 0;
        if (review == null) retry.Enabled = false;
    }

    void Post(Action action) {
        if (closingForm || IsDisposed) return;
        try { BeginInvoke((Action)(() => { if (!closingForm && !IsDisposed) action(); })); } catch { }
    }

    static bool Bool(Dictionary<string, object> value, string key) {
        object item;
        return value != null && value.TryGetValue(key, out item) && item is bool && (bool)item;
    }

    static string Error(Dictionary<string, object> response) {
        object item;
        string value = response != null && response.TryGetValue("error", out item) ? item as string : null;
        return value != null && System.Text.RegularExpressions.Regex.IsMatch(value, "\\A[a-z][a-z0-9_]{0,63}\\z")
            ? value : "publisher_worker_refused";
    }

    static Dictionary<string, object> Map(Dictionary<string, object> value, string key) {
        object item;
        var result = value != null && value.TryGetValue(key, out item) ? item as Dictionary<string, object> : null;
        if (result == null) throw new InvalidDataException();
        return result;
    }

    static object[] Items(Dictionary<string, object> value, string key) {
        object item;
        var result = value != null && value.TryGetValue(key, out item) ? item as object[] : null;
        if (result == null) throw new InvalidDataException();
        return result;
    }

    static string FactText(Dictionary<string, object> value, string key, int maximum) {
        object item;
        string result = value != null && value.TryGetValue(key, out item) ? item as string : null;
        if (result == null || result.Length == 0 || result.Length > maximum) throw new InvalidDataException();
        foreach (char ch in result) if (ch < 32 || ch == 127) throw new InvalidDataException();
        return result;
    }

    static int Integer(Dictionary<string, object> value, string key) {
        object item;
        if (value == null || !value.TryGetValue(key, out item) || !(item is int) || (int)item < 0)
            throw new InvalidDataException();
        return (int)item;
    }

    static string Exact(Dictionary<string, object> value, string key) {
        string result = FactText(value, key, 64);
        if (!System.Text.RegularExpressions.Regex.IsMatch(result, "\\A[0-9a-f]{64}\\z"))
            throw new InvalidDataException();
        return result;
    }

    static string FormatSummary(Dictionary<string, object> value) {
        string plan = Exact(value, "plan"), candidate = Exact(value, "candidate");
        string revision = Exact(value, "revision");
        int policy = Integer(value, "policy_version");
        int issued = Integer(value, "issued"), expires = Integer(value, "expires");
        var lines = new List<string>();
        lines.Add("ЛОКАЛЬНАЯ НЕЗАВИСИМАЯ ПРОВЕРКА — WEBVIEW НЕ МОЖЕТ ПОДПИСАТЬ");
        lines.Add("План:             " + plan);
        lines.Add("Кандидат:         " + candidate);
        lines.Add("Ревизия:          " + revision);
        lines.Add("Пользователь:     " + FactText(value, "user", 128));
        lines.Add("Устройство:       " + FactText(value, "device", 128));
        lines.Add("Группа:           " + FactText(value, "group", 128));
        lines.Add("Content origin:   " + FactText(value, "content_origin", 255));
        lines.Add("Maintenance:      " + FactText(value, "maintenance_origin", 255));
        lines.Add("Политика:         " + Convert.ToString(policy));
        lines.Add("Действует до:     " + DateTimeOffset.FromUnixTimeSeconds(expires).UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ssZ"));
        lines.Add("Выпущен:          " + DateTimeOffset.FromUnixTimeSeconds(issued).UtcDateTime.ToString("yyyy-MM-ddTHH:mm:ssZ"));
        lines.Add("");
        lines.Add("ОБЪЕКТЫ (включено):");
        object[] included = Items(value, "included");
        if (included.Length == 0) lines.Add("  — нет");
        if (included.Length > 10000) throw new InvalidDataException();
        foreach (object item in included) {
            var entry = item as Dictionary<string, object>;
            if (entry == null) throw new InvalidDataException();
            lines.Add("  IN  " + FactText(entry, "id", 128) + "  v" + Convert.ToString(Integer(entry, "version")) +
                      "  автор " + FactText(entry, "author", 128));
        }
        lines.Add("");
        lines.Add("ОБЪЕКТЫ (исключено):");
        object[] excluded = Items(value, "excluded");
        if (excluded.Length == 0) lines.Add("  — нет");
        if (excluded.Length > 10000) throw new InvalidDataException();
        foreach (object item in excluded) {
            var entry = item as Dictionary<string, object>;
            if (entry == null) throw new InvalidDataException();
            lines.Add("  OUT " + FactText(entry, "id", 128) + "  v" + Convert.ToString(Integer(entry, "version")) +
                      "  автор " + FactText(entry, "author", 128) + "  причина " + FactText(entry, "reason", 64));
        }
        lines.Add("");
        lines.Add("ЦЕЛИ И ТОЧНЫЕ ИДЕНТИЧНОСТИ:");
        object[] targets = Items(value, "targets");
        if (targets.Length <= 0 || targets.Length > 100) throw new InvalidDataException();
        foreach (object item in targets) {
            var target = item as Dictionary<string, object>;
            if (target == null) throw new InvalidDataException();
            lines.Add("  Устройство:      " + FactText(target, "device", 128));
            lines.Add("  Профиль:         " + FactText(target, "profile", 128) + " rev " +
                      Convert.ToString(Integer(target, "profile_version")) + " mode " + FactText(target, "mode", 32));
            lines.Add("  Проекция:        " + FactText(target, "projection", 64));
            lines.Add("  Назначение:      " + FactText(target, "destination", 64));
            lines.Add("  Renderer:        " + Exact(target, "renderer"));
            lines.Add("  Configuration:   " + Exact(target, "configuration_sha256"));
            lines.Add("  Metadata:        " + Exact(target, "metadata_sha256"));
            lines.Add("  Content:         " + Exact(target, "content_sha256"));
            lines.Add("  Target revision: " + Exact(target, "revision_sha256"));
            lines.Add("");
        }
        lines.Add("Подпись будет создана только после вашей отметки и явной кнопки публикации.");
        return String.Join("\r\n", lines.ToArray());
    }

    static string StatusFor(string error) {
        switch (error) {
            case "maintenance_config_required": return "Нет независимо установленного maintenance.json. Публикация не начата.";
            case "maintenance_config_refused": return "Локальная конфигурация обслуживания отклонена.";
            case "maintenance_ca_required": return "Нет независимо установленного CA обслуживания.";
            case "maintenance_grant_required": return "Нет publisher-grant для этого профиля Windows.";
            case "maintenance_grant_refused": return "Локальный publisher-grant недоступен или отозван.";
            case "publisher_worker_missing": return "Не найден встроенный KioskConnect для локальной проверки.";
            case "publisher_worker_exited": return "Локальный проверяющий процесс завершился.";
            case "publisher_page_link_expired": return "Ссылка публикации истекла. Запросите новую в обслуживании.";
            case "publisher_page_link_refused": return "Ссылка публикации не прошла строгую локальную проверку.";
            case "publisher_content_origin_refused": return "Content origin не совпадает с локальным publisher-grant.";
            case "publisher_maintenance_origin_refused": return "Maintenance origin не совпадает с локальной конфигурацией.";
            case "publisher_review_summary_refused": return "Точный план не прошёл независимую локальную проверку.";
            case "publisher_review_scope_refused": return "План относится к другому пользователю, группе или устройству.";
            case "publisher_review_target_set": return "Набор целей плана не совпадает с проверенными целями.";
            case "publisher_pending_approval_unresolved": return "Есть сохранённое ожидающее подтверждение; сначала повторите его.";
            case "publisher_native_ticket_refused": return "Билет обслуживания отклонён.";
            case "native_ticket_bound": return "Билет уже связан с другим устройством.";
            case "native_session_required":
            case "native_credential_required":
            case "session_required": return "Сессия обслуживания истекла или не является доверенной.";
            case "permission_required": return "Нет текущего права публикации в группе.";
            case "native_ticket_expired": return "Срок билета обслуживания истёк.";
            case "network_unavailable": return "Сеть недоступна. Публикация не подтверждена.";
            case "server_temporarily_unavailable": return "Сервер временно недоступен.";
            case "publisher_page_review_changed": return "План изменился после проверки. Нужна новая ссылка.";
            case "publisher_approval_refused": return "Сервер отказал в публикации точного плана.";
            default: return "Проверка или публикация не выполнены. Публикация не подписана.";
        }
    }
}

// Bounded, independently parsed copy of the worker's frozen projection. Only
// allowlisted fields survive; unknown keys, wrong types, stale/extra rows and
// non-canonical hashes are refused before anything is served to the local page.
sealed class ReviewProjection {
    public readonly Dictionary<string, object> Body;
    public readonly string PlanId;
    public readonly long Expires;
    public readonly int TargetCount;

    ReviewProjection(Dictionary<string, object> body, string planId, long expires, int targetCount) {
        Body = body; PlanId = planId; Expires = expires; TargetCount = targetCount;
    }

    public static bool TryParse(Dictionary<string, object> value, out ReviewProjection projection) {
        projection = null;
        try {
            if (value == null) return false;
            ExactKeys(value, "version state locale plan targets included excluded package_files counts result");
            if (Int(value["version"], 0, 1) != 1) return false;
            if (Text(value["state"], 32) != "review") return false;
            string locale = Text(value["locale"], 2);
            if (locale != "en" && locale != "ru") return false;
            var plan = Map(value["plan"]);
            ExactKeys(plan, "id confirmation user_id device_id policy_version expires revision_sha256 dependencies_sha256 renderer parents");
            string planId = Hash(plan["id"]);
            if (!System.Text.RegularExpressions.Regex.IsMatch(Text(plan["confirmation"], 8), "\\A[A-Z0-9]{8}\\z"))
                return false;
            Text(plan["user_id"], 128);
            Hash(plan["device_id"]);
            Int(plan["policy_version"], 1, 1000000);
            long expires = Long(plan["expires"], 0, 99999999999L);
            Hash(plan["revision_sha256"]); Hash(plan["dependencies_sha256"]);
            var renderer = Map(plan["renderer"]);
            ExactKeys(renderer, "build_id js_sha256 css_sha256");
            Text(renderer["build_id"], 128); Hash(renderer["js_sha256"]); Hash(renderer["css_sha256"]);
            var parents = Array(plan["parents"], 32);
            for (int index = 0; index < parents.Length; index++) Hash(parents[index]);
            var targets = Array(value["targets"], 100);
            if (targets.Length < 1) return false;
            var identities = new HashSet<string>(StringComparer.Ordinal);
            for (int index = 0; index < targets.Length; index++) {
                var target = Map(targets[index]);
                ExactKeys(target, "device_id projection destination profile_id profile_version mode configuration_sha256 page_target start_page page_count block_count dataset_count event_count revision_sha256 content_sha256 metadata_sha256 package_id raw_manifest_sha256 file_count");
                string device = Identifier(target["device_id"]);
                if (!identities.Add(device)) return false;
                Text(target["projection"], 64); Text(target["destination"], 256);
                NullableIdentifier(target["profile_id"]);
                Int(target["profile_version"], 0, 1000000);
                NullableText(target["mode"], 64);
                NullableHash(target["configuration_sha256"]);
                Identifier(target["page_target"]);
                NullableText(target["start_page"], 128);
                Int(target["page_count"], 0, 100000);
                Int(target["block_count"], 0, 100000);
                Int(target["dataset_count"], 0, 100000);
                Int(target["event_count"], 0, 1000000);
                Hash(target["revision_sha256"]); Hash(target["content_sha256"]); Hash(target["metadata_sha256"]);
                Hash(target["package_id"]); Hash(target["raw_manifest_sha256"]);
                Int(target["file_count"], 0, 51200);
            }
            var included = Array(value["included"], 2048);
            for (int index = 0; index < included.Length; index++) Object(included[index], false);
            var excluded = Array(value["excluded"], 2048);
            for (int index = 0; index < excluded.Length; index++) Object(excluded[index], true);
            var files = Array(value["package_files"], 512);
            for (int index = 0; index < files.Length; index++) {
                var file = Map(files[index]);
                ExactKeys(file, "device_id path size sha256");
                Identifier(file["device_id"]); SafePath(file["path"], 256);
                Int(file["size"], 0, 536870912); Hash(file["sha256"]);
            }
            var counts = Map(value["counts"]);
            ExactKeys(counts, "targets included excluded package_files settings_version");
            if (Int(counts["targets"], 1, 100) != targets.Length) return false;
            if (Int(counts["included"], 0, 2048) != included.Length) return false;
            if (Int(counts["excluded"], 0, 2048) != excluded.Length) return false;
            if (Int(counts["package_files"], 0, 512) != files.Length) return false;
            Int(counts["settings_version"], 0, 1000000);
            if (value["result"] != null) return false;
            projection = new ReviewProjection(value, planId, expires, targets.Length);
            return true;
        } catch { return false; }
    }

    static void Object(object value, bool excluded) {
        var item = Map(value);
        ExactKeys(item, excluded ? "kind id version author reason" : "kind id version author");
        string kind = Text(item["kind"], 16);
        if (kind != "event" && kind != "dataset" && kind != "block" && kind != "layout" &&
            kind != "page" && kind != "profile" && kind != "assignment")
            throw new InvalidDataException("review_kind");
        Text(item["id"], 128); Int(item["version"], 0, 1000000); Text(item["author"], 256);
        if (excluded) {
            string reason = Text(item["reason"], 32);
            if (reason != "unready" && reason != "unselected" && reason != "invalid" && reason != "dependency")
                throw new InvalidDataException("review_reason");
        }
    }

    static void ExactKeys(Dictionary<string, object> value, string names) {
        string[] keys = names.Split(' ');
        if (value.Count != keys.Length) throw new InvalidDataException("review_keys");
        for (int index = 0; index < keys.Length; index++)
            if (!value.ContainsKey(keys[index])) throw new InvalidDataException("review_keys");
    }
    static Dictionary<string, object> Map(object value) {
        var map = value as Dictionary<string, object>;
        if (map == null) throw new InvalidDataException("review_map");
        return map;
    }
    static object[] Array(object value, int maximum) {
        var items = value as object[];
        if (items == null && value != null && !(value is string)) {
            var enumerable = value as System.Collections.IEnumerable;
            if (enumerable != null) {
                var collected = new List<object>();
                foreach (object item in enumerable) collected.Add(item);
                items = collected.ToArray();
            }
        }
        if (items == null || items.Length > maximum) throw new InvalidDataException("review_array");
        return items;
    }
    static string Text(object value, int maximum) {
        string text = value as string;
        if (text == null || text.Length < 1 || text.Length > maximum) throw new InvalidDataException("review_text");
        for (int index = 0; index < text.Length; index++)
            if (text[index] < 32 || text[index] == 127) throw new InvalidDataException("review_text");
        return text;
    }
    static string Identifier(object value) {
        string text = Text(value, 128);
        if (!System.Text.RegularExpressions.Regex.IsMatch(text, "\\A[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\\z"))
            throw new InvalidDataException("review_identifier");
        return text;
    }
    static string Hash(object value) {
        string text = value as string;
        if (text == null || !System.Text.RegularExpressions.Regex.IsMatch(text, "\\A[0-9a-f]{64}\\z"))
            throw new InvalidDataException("review_hash");
        return text;
    }
    static void NullableText(object value, int maximum) { if (value != null) Text(value, maximum); }
    static void NullableHash(object value) { if (value != null) Hash(value); }
    static void NullableIdentifier(object value) { if (value != null) Identifier(value); }
    static int Int(object value, int minimum, int maximum) {
        if (!(value is int)) throw new InvalidDataException("review_int");
        int number = (int)value;
        if (number < minimum || number > maximum) throw new InvalidDataException("review_int");
        return number;
    }
    static long Long(object value, long minimum, long maximum) {
        long number;
        if (value is int) number = (int)value;
        else if (value is long) number = (long)value;
        else throw new InvalidDataException("review_long");
        if (number < minimum || number > maximum) throw new InvalidDataException("review_long");
        return number;
    }
    static void SafePath(object value, int maximum) {
        string text = Text(value, maximum);
        if (text.StartsWith("/", StringComparison.Ordinal) || text.IndexOf('\\') >= 0)
            throw new InvalidDataException("review_path");
        string[] parts = text.Split('/');
        for (int index = 0; index < parts.Length; index++)
            if (parts[index] == "..") throw new InvalidDataException("review_path");
    }
}

// Exact bundled runtime assets, read only from the installed package directory.
// Optional review-assets.json is verified when present; links and excess bytes
// are refused so a substituted local page cannot reach the native candidate.
sealed class ReviewAssets {
    public readonly byte[] Index, Css, Js, Messages;

    ReviewAssets(byte[] index, byte[] css, byte[] js, byte[] messages) {
        Index = index; Css = css; Js = js; Messages = messages;
    }

    public static bool TryLoad(string workerExecutable, out ReviewAssets assets) {
        assets = null;
        try {
            if (String.IsNullOrEmpty(workerExecutable)) return false;
            string package = Path.GetDirectoryName(Path.GetFullPath(workerExecutable));
            string baseDirectory = AppDomain.CurrentDomain.BaseDirectory;
            string[] candidates = new string[] {
                Path.Combine(package, "_internal", "review_ui"),
                Path.Combine(baseDirectory, "_internal", "review_ui"),
                Path.Combine(package, "review_ui"),
                Path.Combine(baseDirectory, "review_ui"),
                Path.Combine(baseDirectory, "..", "dist", "KioskConnect", "review_ui"),
                Path.Combine(package, "..", "review_ui"),
            };
            for (int index = 0; index < candidates.Length; index++) {
                string directory;
                try { directory = Path.GetFullPath(candidates[index]); } catch { continue; }
                if (!Directory.Exists(directory) || IsLink(directory)) continue;
                if (TryRead(directory, out assets)) return true;
            }
            return false;
        } catch { return false; }
    }

    static bool TryRead(string directory, out ReviewAssets assets) {
        assets = null;
        Dictionary<string, string> digests;
        if (!Manifest(directory, out digests)) return false;
        byte[] index = Read(directory, "index.html", 8 * 1024 * 1024, digests);
        byte[] css = Read(directory, "review.css", 4 * 1024 * 1024, digests);
        byte[] js = Read(directory, "review.js", 8 * 1024 * 1024, digests);
        byte[] messages = Read(directory, "messages.json", 1024 * 1024, digests);
        if (index == null || css == null || js == null || messages == null) return false;
        assets = new ReviewAssets(index, css, js, messages);
        return true;
    }

    static bool Manifest(string directory, out Dictionary<string, string> digests) {
        digests = null;
        string path = Path.Combine(directory, "review-assets.json");
        if (!System.IO.File.Exists(path)) return true;
        if (IsLink(path) || new FileInfo(path).Length <= 0 || new FileInfo(path).Length > 65536) return false;
        Dictionary<string, object> value;
        try {
            value = new JavaScriptSerializer { MaxJsonLength = 65536, RecursionLimit = 8 }
                .Deserialize<Dictionary<string, object>>(System.IO.File.ReadAllText(path, Encoding.UTF8));
        } catch { return false; }
        if (value == null || value.Count != 5 || !value.ContainsKey("version") || !value.ContainsKey("origin") ||
            !value.ContainsKey("runtime") || !value.ContainsKey("schema") || !value.ContainsKey("files")) return false;
        if (!(value["version"] is int) || (int)value["version"] != 1) return false;
        if (!String.Equals(value["origin"] as string, "https://review.kiosk.invalid", StringComparison.Ordinal)) return false;
        var runtime = value["runtime"] as object[];
        if (runtime == null && value["runtime"] != null && !(value["runtime"] is string)) {
            var enumerable = value["runtime"] as System.Collections.IEnumerable;
            if (enumerable != null) {
                var collected = new List<object>();
                foreach (object item in enumerable) collected.Add(item);
                runtime = collected.ToArray();
            }
        }
        string[] names = new string[] { "index.html", "review.css", "review.js", "messages.json" };
        if (runtime == null || runtime.Length != names.Length) return false;
        for (int index = 0; index < names.Length; index++)
            if (!String.Equals(runtime[index] as string, names[index], StringComparison.Ordinal)) return false;
        if (!String.Equals(value["schema"] as string, "projection-v1.schema.json", StringComparison.Ordinal)) return false;
        var files = value["files"] as Dictionary<string, object>;
        if (files == null || files.Count != 5) return false;
        digests = new Dictionary<string, string>(StringComparer.Ordinal);
        string[] listed = new string[] { "index.html", "review.css", "review.js", "messages.json", "projection-v1.schema.json" };
        for (int index = 0; index < listed.Length; index++) {
            object item;
            if (!files.TryGetValue(listed[index], out item)) return false;
            var entry = item as Dictionary<string, object>;
            if (entry == null || entry.Count != 2 || !entry.ContainsKey("size") || !entry.ContainsKey("sha256")) return false;
            object size, hash;
            if (!entry.TryGetValue("size", out size) || !(size is int) || !entry.TryGetValue("sha256", out hash)) return false;
            string text = hash as string;
            if (text == null || !System.Text.RegularExpressions.Regex.IsMatch(text, "\\A[0-9a-f]{64}\\z")) return false;
            digests[listed[index]] = text;
        }
        return true;
    }

    static byte[] Read(string directory, string name, int maximum, Dictionary<string, string> digests) {
        string path = Path.Combine(directory, name);
        if (!System.IO.File.Exists(path) || IsLink(path)) return null;
        var info = new FileInfo(path);
        if (info.Length <= 0 || info.Length > maximum) return null;
        byte[] payload = System.IO.File.ReadAllBytes(path);
        string expected;
        if (digests != null && digests.TryGetValue(name, out expected)) {
            string actual;
            using (var sha = System.Security.Cryptography.SHA256.Create()) {
                byte[] hash = sha.ComputeHash(payload);
                var builder = new StringBuilder(hash.Length * 2);
                for (int index = 0; index < hash.Length; index++) builder.Append(hash[index].ToString("x2"));
                actual = builder.ToString();
            }
            if (!String.Equals(actual, expected, StringComparison.Ordinal)) return null;
        }
        return payload;
    }

    static bool IsLink(string path) {
        return (System.IO.File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0;
    }
}
