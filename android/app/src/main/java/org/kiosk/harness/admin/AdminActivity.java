package org.kiosk.harness.admin;

import org.kiosk.harness.R;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewParent;
import android.view.WindowInsets;
import android.webkit.ClientCertRequest;
import android.webkit.CookieManager;
import android.webkit.HttpAuthHandler;
import android.webkit.PermissionRequest;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebStorage;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.webkit.WebViewDatabase;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;
import org.kiosk.harness.delivery.DeliveryClient;
import org.kiosk.harness.delivery.DeliveryDiagnostics;
import org.kiosk.harness.core.MvpLanguage;
import org.kiosk.harness.delivery.JoinOnboarding;
import org.kiosk.harness.delivery.MaintenanceLanRoute;
import org.kiosk.harness.publishing.DeviceAccessNative;
import org.kiosk.harness.publishing.KeystorePublisherKey;
import org.kiosk.harness.publishing.MaintenancePageReview;
import org.kiosk.harness.publishing.MaintenanceNavigationPolicy;
import org.kiosk.harness.publishing.PageHandoffPolicy;
import org.kiosk.harness.publishing.PublisherKey;
import org.kiosk.harness.publishing.PublisherState;
import org.kiosk.harness.publishing.ReviewAssets;
import org.kiosk.harness.publishing.ReviewNavigation;
import org.kiosk.harness.publishing.ReviewProjection;
import static org.kiosk.harness.delivery.DeliveryJson.*;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

/**
 * Server-rendered administration inside an isolated WebView. The HTML/CSS/JS,
 * form POST, CSRF token and server session are the existing web admin; this
 * activity only supplies the trusted origin, a hardened browser container and
 * explicit sign-out. No admin password or device credential is injected.
 *
 * Runs in the private ":admin" process and calls setDataDirectorySuffix before
 * any other WebView API, so its cookies/storage cannot mix with the packaged
 * offline display WebView in the main process.
 */
public class AdminActivity extends Activity {
    private static final String ENTRY = "/admin/devices/pair";
    private static final String HOME = "/admin";
    private static final String MAINTENANCE_ENTRY = "/?kiosk_app=publication-v1";
    private static final String DEVICE_ACCESS_SCAN = "kiosk://device-access/scan";
    private static final int REQUEST_DEVICE_ACCESS_SCAN = 6091;
    private static final String REVIEW_CSP = "default-src 'none'; script-src 'self'; style-src 'self'; "
        + "img-src 'none'; connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; "
        + "object-src 'none'; base-uri 'none'; form-action 'self'";
    private static final String LOGOUT_JS =
        "(function(){var f=document.querySelector('form[action$=\"/admin/logout\"]');"
            + "if(!f)return false;f.submit();return true;})()";

    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private WebView browser;
    private AdminNavigationPolicy policy;
    private MaintenanceNavigationPolicy maintenancePolicy;
    private String origin = "";
    private DeliveryClient delivery;
    private CaSetup caSetup;
    private TextView address, notice;
    private View errorPanel;
    private TextView errorText;
    private Button signOut;
    private boolean closing, logoutPending, errorShown, initialAuthCheck = true;
    private int logoutSubmits, blocked;
    private long generation;
    private String contentOrigin = "";
    private String maintenanceCa = "";
    private boolean loadingDeviceAccess;
    private boolean joinedProfile;
    private boolean pageReady;
    private long pageEpoch, readyEpoch;
    private long scanEpoch;
    private String scanDocument;
    private FrameLayout contentArea;
    private WebView reviewView;
    private MaintenancePageReview pageReview;
    private ReviewAssets.Bundle reviewAssets;
    private byte[] projectionBytes;
    private boolean reviewActive, reviewBusy;
    private boolean reviewEntryStarted, reviewEntryCommitted;
    private String reviewLocale;
    private MaintenanceWebProxy maintenanceProxy;
    private volatile MaintenanceLanRoute maintenanceRoute;
    private boolean changingMaintenanceRoute;
    private long maintenanceRecoveryAfter;

    protected boolean maintenanceMode() { return false; }

    @Override protected void attachBaseContext(android.content.Context base) {
        super.attachBaseContext(MvpLanguage.localized(base));
    }

    @Override protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        reviewLocale = MvpLanguage.read(this);
        // Required before any other android.webkit call in this process.
        try {
            WebView.setDataDirectorySuffix(maintenanceMode() ? "maintenance" : "admin");
        } catch (IllegalStateException alreadyInitialized) {
            // The private process already selected its directory.
        }
        if (maintenanceMode()) {
            startMaintenance();
            return;
        }
        try {
            delivery = new DeliveryClient(this);
            DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.ADMIN_OPENED, diagnosticsProfile());
            origin = delivery.trustedOrigin();
        } catch (Exception unavailable) {
            origin = "";
        }
        if (origin.isEmpty()) {
            blockedScreen("No trusted server is confirmed for this device.\n\n"
                + "Connect and confirm the server in the main app, then open Administration again.");
            return;
        }
        try {
            policy = new AdminNavigationPolicy(origin);
        } catch (IllegalArgumentException unsafe) {
            blockedScreen(getString(R.string.mvp_unsafe_admin_origin));
            return;
        }
        buildUi();
        caSetup = new CaSetup(this);
        preflight();
    }

    private void startMaintenance() {
        try {
            delivery = new DeliveryClient(this);
            DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.ADMIN_OPENED, diagnosticsProfile());
            contentOrigin = delivery.trustedOrigin();
        } catch (Exception unavailable) {
            contentOrigin = "";
        }
        String maintenance = "";
        String ca = "";
        try {
            PublisherState state = new PublisherState(getFilesDir());
            maintenance = state.maintenanceOrigin();
            ca = state.maintenanceCa();
            var joined = delivery == null ? null : delivery.joinedMaintenance();
            if (joined != null) {
                maintenance = joined.origin();
                ca = joined.ca();
                joinedProfile = true;
            }
        } catch (Exception unavailable) {
            maintenance = "";
            ca = "";
        }
        if (contentOrigin.isEmpty()) {
            blockedScreen("No trusted Content server is confirmed for this device.\n\n"
                + "Connect and confirm the server in the main app, then open Page release again.");
            return;
        }
        if (maintenance.isEmpty() || ca.isEmpty()) {
            blockedScreen("Page release is not ready.\n\n"
                + "Open the trusted publisher and set the exact Maintenance origin and public CA first.");
            return;
        }
        try {
            policy = new AdminNavigationPolicy(maintenance);
        } catch (IllegalArgumentException unsafe) {
            blockedScreen(getString(R.string.mvp_unsafe_maintenance_origin));
            return;
        }
        try {
            maintenancePolicy = new MaintenanceNavigationPolicy(maintenance, contentOrigin);
        } catch (IllegalArgumentException unsafe) {
            blockedScreen(getString(R.string.mvp_unsafe_maintenance_origin));
            return;
        }
        origin = maintenance;
        maintenanceCa = ca;
        maintenanceProxy = new MaintenanceWebProxy(ui);
        if (!maintenanceProxy.claim()) {
            blockedScreen(getString(R.string.mvp_check_maintenance));
            return;
        }
        if(joinedProfile)caSetup=new CaSetup(this);
        try {
            reviewAssets = ReviewAssets.load(getAssets());
        } catch (Exception unavailable) {
            reviewAssets = null;
        }
        buildUi();
        loadWithDeviceAccess();
    }

    private void loadWithDeviceAccess() {
        if (closing || loadingDeviceAccess || changingMaintenanceRoute || reviewActive) return;
        if (delivery == null || !delivery.enrolled()) {
            applyMaintenanceRoute(null, ready -> {
                if (ready) load(MAINTENANCE_ENTRY);
                else showMaintenanceAccessError();
            });
            return;
        }
        loadingDeviceAccess = true;
        final long epoch = pageEpoch;
        final boolean canRoute = joinedProfile && maintenanceProxy.supported();
        worker.execute(() -> {
            MaintenanceAccess access;
            try {
                var direct = new DeviceAccessNative(origin, maintenanceCa);
                if (joinedProfile) direct.verifyPlatformTls();
                access = new MaintenanceAccess(direct, null);
            } catch (Exception unavailable) {
                access = canRoute ? prepareRoutedMaintenance() : null;
            }
            MaintenanceAccess prepared = access;
            ui.post(() -> {
                if (closing || pageEpoch != epoch || prepared == null) {
                    if (prepared != null && prepared.route() != null) prepared.route().close();
                    loadingDeviceAccess = false;
                    if (!closing && pageEpoch == epoch) showMaintenanceAccessError();
                    return;
                }
                applyMaintenanceRoute(prepared.route(), ready -> {
                    if (ready && !closing && pageEpoch == epoch) {
                        issueMaintenanceVoucher(prepared.endpoint(), epoch);
                    } else {
                        loadingDeviceAccess = false;
                        if (!closing && pageEpoch == epoch) showMaintenanceAccessError();
                    }
                });
            });
        });
    }

    private record MaintenanceAccess(DeviceAccessNative endpoint, MaintenanceLanRoute route) {}

    private MaintenanceAccess prepareRoutedMaintenance() {
        MaintenanceLanRoute route = null;
        try {
            route = delivery.openMaintenanceLanRoute(origin, maintenanceCa);
            if (route == null) return null;
            var endpoint = new DeviceAccessNative(origin, maintenanceCa, route);
            endpoint.verifyPlatformTls();
            return new MaintenanceAccess(endpoint, route);
        } catch (Exception unavailable) {
            if (route != null) route.close();
            return null;
        }
    }

    private void issueMaintenanceVoucher(DeviceAccessNative endpoint, long epoch) {
        worker.execute(() -> {
            String next = null;
            try {
                // Select and apply the route before the one-use POST. Never replay it on another route.
                next = DeviceAccessNative.OPEN_PATH + "#voucher=" + delivery.deviceAccessVoucher(endpoint);
            } catch (DeviceAccessNative.LegacyServer oldServer) {
                next = MAINTENANCE_ENTRY;
            } catch (Exception unavailable) { }
            String path = next;
            ui.post(() -> {
                loadingDeviceAccess = false;
                if (closing || pageEpoch != epoch) return;
                if (path == null) showMaintenanceAccessError();
                else {
                    hideError();
                    load(path);
                }
            });
        });
    }

    private void showMaintenanceAccessError() {
        showError(joinedProfile
            ? "Device sign-in unavailable. If Android has not confirmed this site's certificate, use CA setup and then retry. Check access and device time."
            : "Device sign-in refused. Check the trusted server, device time and access in Kiosk.");
    }

    private void applyMaintenanceRoute(MaintenanceLanRoute next, Consumer<Boolean> result) {
        changingMaintenanceRoute = true;
        Runnable timeout = () -> {
            maintenanceProxy.cancel();
            if (next != null) next.close();
            if (maintenanceRoute != null) maintenanceRoute.close();
            maintenanceRoute = null;
            changingMaintenanceRoute = false;
            if (!closing) result.accept(false);
        };
        ui.postDelayed(timeout, 5000);
        try {
            maintenanceProxy.apply(next, origin, contentOrigin, () -> {
                ui.removeCallbacks(timeout);
                if (closing) {
                    if (next != null) next.close();
                    return;
                }
                MaintenanceLanRoute former = maintenanceRoute;
                maintenanceRoute = next;
                if (former != null) former.close();
                changingMaintenanceRoute = false;
                if (next != null) DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.ROUTE_RECOVERED, null);
                result.accept(true);
            });
        } catch (IOException | RuntimeException unavailable) {
            ui.removeCallbacks(timeout);
            timeout.run();
        }
    }

    private boolean recoverMaintenanceGet(WebResourceRequest request, int errorCode) {
        if (!maintenanceMode() || !joinedProfile || reviewActive || loadingDeviceAccess
                || changingMaintenanceRoute || !maintenanceProxy.supported()
                || (errorCode != WebViewClient.ERROR_CONNECT && errorCode != WebViewClient.ERROR_TIMEOUT
                    && errorCode != WebViewClient.ERROR_IO && errorCode != WebViewClient.ERROR_HOST_LOOKUP)) return false;
        Uri url = request.getUrl();
        if (!maintenancePolicy.recoverableGet(request.getMethod(), url.toString())) return false;
        long now = SystemClock.elapsedRealtime();
        if (now < maintenanceRecoveryAfter) return false;
        maintenanceRecoveryAfter = now + 30_000;
        String path = url.getEncodedPath();
        String query = url.getEncodedQuery();
        String safePath = query == null ? path : path + "?" + query;
        long epoch = pageEpoch;
        changingMaintenanceRoute = true;
        pageReady = false;
        worker.execute(() -> {
            var access = prepareRoutedMaintenance();
            MaintenanceLanRoute route = access == null ? null : access.route();
            ui.post(() -> {
                changingMaintenanceRoute = false;
                if (closing || pageEpoch != epoch || reviewActive) {
                    if (route != null) route.close();
                    return;
                }
                if (route == null) {
                    showError(getString(R.string.mvp_server_unavailable));
                    return;
                }
                applyMaintenanceRoute(route, ready -> {
                    if (ready && pageEpoch == epoch && !reviewActive) {
                        hideError();
                        load(safePath);
                    } else if (pageEpoch == epoch) showError(getString(R.string.mvp_server_unavailable));
                });
            });
        });
        return true;
    }

    private void buildUi() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);

        LinearLayout bar = new LinearLayout(this);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        TextView title = new TextView(this);
        title.setText(maintenanceMode() ? getString(R.string.mvp_maintenance) : getString(R.string.mvp_administration));
        title.setTextSize(18);
        bar.addView(title, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        if (maintenanceMode()) {
            Button reload = new Button(this);
            reload.setText(getString(R.string.mvp_reload));
            reload.setOnClickListener(view -> loadWithDeviceAccess());
            bar.addView(reload);
            if(joinedProfile){
                Button certificate=new Button(this);
                certificate.setText(getString(R.string.mvp_ca_setup));
                certificate.setOnClickListener(view->caSetup.beginVerified(maintenanceCa,origin));
                bar.addView(certificate);
            }
        } else {
            Button pageRelease = new Button(this);
            pageRelease.setText(getString(R.string.mvp_page_release));
            pageRelease.setOnClickListener(view -> startActivity(new Intent(this, Maintenance.class)));
            bar.addView(pageRelease);
            Button pairing = new Button(this);
            pairing.setText(getString(R.string.mvp_pairing));
            pairing.setOnClickListener(view -> load(ENTRY));
            bar.addView(pairing);
            Button certificate = new Button(this);
            certificate.setText(getString(R.string.mvp_ca_setup));
            certificate.setOnClickListener(view -> caSetup.begin(delivery.confirmedPublicCa(), origin));
            bar.addView(certificate);
            signOut = new Button(this);
            signOut.setText(getString(R.string.mvp_sign_out));
            bar.addView(signOut);
        }
        Button close = new Button(this);
        close.setText(getString(R.string.mvp_close));
        bar.addView(close);
        root.addView(bar);

        address = new TextView(this);
        address.setTextSize(11);
        address.setText(origin + (maintenanceMode() ? MAINTENANCE_ENTRY : HOME));
        root.addView(address);

        notice = new TextView(this);
        notice.setText(maintenanceMode()
                ? getString(R.string.mvp_check_maintenance)
                : getString(R.string.mvp_check_server));
        root.addView(notice);

        FrameLayout content = new FrameLayout(this);
        contentArea = content;
        browser = new WebView(this);
        configure(browser);
        content.addView(browser, new FrameLayout.LayoutParams(-1, -1));

        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        panel.setBackgroundColor(Color.WHITE);
        errorText = new TextView(this);
        errorText.setGravity(Gravity.CENTER);
        panel.addView(errorText, new LinearLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT));
        Button retry = new Button(this);
        retry.setText(getString(R.string.mvp_retry));
        panel.addView(retry);
        Button exit = new Button(this);
        exit.setText(maintenanceMode() ? getString(R.string.mvp_exit_maintenance) : getString(R.string.mvp_exit_administration));
        panel.addView(exit);
        errorPanel = panel;
        errorPanel.setVisibility(View.GONE);
        content.addView(errorPanel, new FrameLayout.LayoutParams(-1, -1));

        root.addView(content, new LinearLayout.LayoutParams(-1, 0, 1));
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            var bars = insets.getInsets(WindowInsets.Type.systemBars());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        setContentView(root);

        if (signOut != null) signOut.setOnClickListener(view -> confirmLogout());
        close.setOnClickListener(view -> finish());
        retry.setOnClickListener(view -> {
            hideError();
            preflight();
        });
        exit.setOnClickListener(view -> finish());
    }

    @Override protected void onActivityResult(int request, int result, android.content.Intent data) {
        super.onActivityResult(request,result,data);
        if (request == REQUEST_DEVICE_ACCESS_SCAN) {
            long epoch = scanEpoch;
            String document = scanDocument;
            scanDocument = null;
            if (!currentScanDocument(epoch, document)) return;
            if (result == RESULT_OK && data != null
                    && DeviceAccessNative.validScan(data.getStringExtra(DeviceAccessScannerActivity.SCAN_RESULT))) {
                submitDeviceAccessScan(epoch, document, data.getStringExtra(DeviceAccessScannerActivity.SCAN_RESULT));
            } else {
                enterDeviceAccessCode(epoch, document);
            }
            return;
        }
        if(caSetup!=null)caSetup.result(request,result,data);
    }

    private void blockedScreen(String text) {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            var bars = insets.getInsets(WindowInsets.Type.systemBars());
            view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            return insets;
        });
        TextView message = new TextView(this);
        message.setText(text);
        message.setGravity(Gravity.CENTER);
        root.addView(message, new LinearLayout.LayoutParams(-1, ViewGroup.LayoutParams.WRAP_CONTENT));
        Button close = new Button(this);
        close.setText(getString(R.string.mvp_close));
        close.setOnClickListener(view -> finish());
        root.addView(close);
        setContentView(root);
    }

    private void preflight() {
        if (closing) return;
        if (maintenanceMode()) {
            hideError();
            loadWithDeviceAccess();
            return;
        }
        final long current = ++generation;
        notice.setText(getString(R.string.mvp_check_server));
        worker.execute(() -> {
            String failure = null;
            try {
                delivery.checkAdminAvailability();
            } catch (Exception rejected) {
                failure = getString(R.string.mvp_cannot_validate_server);
            }
            final String result = failure;
            ui.post(() -> {
                if (closing || current != generation) return;
                if (result != null) {
                    showError(result);
                    return;
                }
                hideError();
                load(HOME);
            });
        });
    }

    private void load(String path) {
        if (closing || browser == null || reviewActive) return;
        pageReady = false;
        pageEpoch++;
        browser.loadUrl(origin + path);
    }

    private void configure(WebView view) {
        WebView.setWebContentsDebuggingEnabled(false);
        for (String name : new String[]{"android", "searchBoxJavaBridge_", "accessibility", "accessibilityTraversal"}) {
            view.removeJavascriptInterface(name);
        }
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setAllowFileAccessFromFileURLs(false);
        settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setBlockNetworkLoads(false);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setGeolocationEnabled(false);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(true);
        settings.setMediaPlaybackRequiresUserGesture(true);
        settings.setSaveFormData(false);
        // Deprecated no-op on current WebView, kept for older platform fallbacks.
        settings.setSavePassword(false);
        view.setBackgroundColor(Color.WHITE);
        view.setDownloadListener((url, userAgent, disposition, mime, length) -> {
            blocked++;
            flash("Downloads are blocked in administration.");
        });
        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(view, false);

        view.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) {
                request.deny();
            }
            @Override public void onGeolocationPermissionsShowPrompt(String pageOrigin, android.webkit.GeolocationPermissions.Callback callback) {
                callback.invoke(pageOrigin, false, false);
            }
            @Override public boolean onCreateWindow(WebView parent, boolean dialog, boolean gesture, android.os.Message message) {
                blocked++;
                flash("Pop-up windows are blocked in administration.");
                return false;
            }
            @Override public boolean onShowFileChooser(WebView parent, android.webkit.ValueCallback<android.net.Uri[]> callback,
                                                      FileChooserParams params) {
                callback.onReceiveValue(null);
                return true;
            }
        });

        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView parent, WebResourceRequest request) {
                if (maintenanceMode() && request.isForMainFrame()
                        && "kiosk".equals(request.getUrl().getScheme())) {
                    if (DEVICE_ACCESS_SCAN.equals(request.getUrl().toString())) return openDeviceAccessScanner(request);
                    if ("/editor".equals(request.getUrl().getPath())) {
                        return openPageEditor(request);
                    }
                    return openPageRelease(request);
                }
                return blockForeign(request.getUrl().toString(), request.isForMainFrame());
            }
            @Override public boolean shouldOverrideUrlLoading(WebView parent, String url) {
                return blockForeign(url, true);
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView parent, WebResourceRequest request) {
                String url = request.getUrl().toString();
                boolean allowed = maintenanceMode()
                    ? maintenancePolicy != null && maintenancePolicy.resource(url)
                    : policy != null && policy.resource(url);
                if (closing || allowed) return null;
                blocked++;
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Forbidden",
                    Map.of("Cache-Control", "no-store"), new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onPageStarted(WebView parent, String url, android.graphics.Bitmap favicon) {
                if (closing) return;
                pageReady = false;
                pageEpoch++;
                boolean allowed = maintenanceMode()
                    ? maintenancePolicy != null && maintenancePolicy.navigation(url)
                    : policy != null && policy.navigation(url);
                if (!allowed) {
                    parent.stopLoading();
                    flash(getString(R.string.mvp_navigation_refused));
                }
            }
            @Override public void onPageFinished(WebView parent, String url) {
                if (closing || changingMaintenanceRoute) return;
                boolean allowed = maintenanceMode()
                    ? maintenancePolicy != null && maintenancePolicy.navigation(url)
                    : policy != null && policy.navigation(url);
                if (allowed && url.equals(parent.getUrl()) && MvpLanguage.enabled(AdminActivity.this)) {
                    parent.evaluateJavascript("window.dispatchEvent(new CustomEvent('kiosk:mvp-language', {detail:"
                        + org.json.JSONObject.quote(reviewLocale) + "}))", null);
                }
                pageReady = true;
                readyEpoch = pageEpoch;
                if (maintenanceMode()) {
                    address.setText(Uri.parse(url).buildUpon().fragment(null).build().toString());
                    notice.setText(getString(R.string.mvp_connected_maintenance));
                    if (!errorShown) hideError();
                    return;
                }
                if (logoutPending) {
                    if (policy.isLogin(url)) completeLogout();
                    else submitLogout();
                    return;
                }
                if (initialAuthCheck && !errorShown) {
                    if (policy.isLogin(url)) return; // wait for the real server login form
                    initialAuthCheck = false;
                    load(ENTRY);
                    return;
                }
                address.setText(url);
                notice.setText(policy.isLogin(url) ? getString(R.string.mvp_server_signin_required) : getString(R.string.mvp_connected_server));
                if (!errorShown) hideError();
            }
            @Override public void onReceivedError(WebView parent, WebResourceRequest request, WebResourceError error) {
                if (!closing && request.isForMainFrame()) {
                    DeliveryDiagnostics.record(AdminActivity.this, DeliveryDiagnostics.Event.NAVIGATION_FAILED,
                            diagnosticsProfile());
                    if (!recoverMaintenanceGet(request, error.getErrorCode())) {
                        showError(getString(R.string.mvp_server_unavailable));
                    }
                }
            }
            @Override public void onReceivedHttpError(WebView parent, WebResourceRequest request, WebResourceResponse error) {
                if (!closing && request.isForMainFrame()) DeliveryDiagnostics.record(AdminActivity.this,
                        DeliveryDiagnostics.Event.HTTP_FAILED, diagnosticsProfile());
                if (!closing && maintenanceMode() && request.isForMainFrame()
                        && DeviceAccessNative.OPEN_PATH.equals(policy.path(request.getUrl().toString()))) {
                    showError("The trusted Maintenance server did not accept the device sign-in.");
                }
            }
            @Override public void onReceivedSslError(WebView parent, SslErrorHandler handler, SslError error) {
                // The only safe response: never override WebView certificate validation.
                handler.cancel();
                if (!closing) DeliveryDiagnostics.record(AdminActivity.this, DeliveryDiagnostics.Event.TLS_REFUSED,
                        diagnosticsProfile());
                if (!closing) showError("TLS certificate rejected. This trusted view stays disabled; no trust override is permitted.");
            }
            @Override public void onReceivedHttpAuthRequest(WebView parent, HttpAuthHandler handler, String host, String realm) {
                handler.cancel();
                if (!closing) showError("HTTP authentication is not supported for administration.");
            }
            @Override public void onReceivedClientCertRequest(WebView parent, ClientCertRequest request) {
                request.cancel();
            }
            @Override public boolean onRenderProcessGone(WebView parent, RenderProcessGoneDetail detail) {
                recordRendererExit(detail);
                if (!closing) showError("The browser process stopped. Retry or exit; saved display content is unaffected.");
                return true;
            }
        });
    }

    private DeliveryDiagnostics.Reason diagnosticsProfile() {
        return maintenanceMode() ? DeliveryDiagnostics.Reason.MAINTENANCE : DeliveryDiagnostics.Reason.ADMIN;
    }

    private void recordRendererExit(RenderProcessGoneDetail detail) {
        if (!closing) DeliveryDiagnostics.record(this, DeliveryDiagnostics.Event.RENDERER_GONE,
                detail.didCrash() ? DeliveryDiagnostics.Reason.RENDERER_CRASH
                        : DeliveryDiagnostics.Reason.RENDERER_KILLED);
    }

    private boolean blockForeign(String url, boolean mainFrame) {
        if (closing) return true;
        boolean allowed = maintenanceMode()
            ? maintenancePolicy != null && maintenancePolicy.navigation(url)
            : policy != null && policy.navigation(url);
        if (allowed) return false;
        blocked++;
        if (mainFrame) flash(maintenanceMode()
                ? "Navigation outside the trusted Maintenance server was blocked."
                : getString(R.string.mvp_navigation_refused));
        return true;
    }

    private boolean openDeviceAccessScanner(WebResourceRequest request) {
        String document = browser.getUrl();
        long epoch = pageEpoch;
        if (!"GET".equals(request.getMethod()) || !request.hasGesture() || !currentScanDocument(epoch, document)) {
            blocked++;
            return true;
        }
        if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            enterDeviceAccessCode(epoch, document);
            return true;
        }
        scanEpoch = epoch;
        scanDocument = document;
        startActivityForResult(new Intent(this, DeviceAccessScannerActivity.class), REQUEST_DEVICE_ACCESS_SCAN);
        return true;
    }

    private boolean currentScanDocument(long epoch, String document) {
        return maintenanceMode() && !closing && !reviewActive && !errorShown && pageReady
            && epoch == pageEpoch && readyEpoch == pageEpoch && browser != null && document != null
            && document.equals(browser.getUrl()) && maintenancePolicy.deviceAccessScanSource(document);
    }

    private void enterDeviceAccessCode(long epoch, String document) {
        EditText code = new EditText(this);
        code.setSingleLine(true);
        code.setHint("Connection code or sign-in digits");
        code.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
            | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        code.setSaveEnabled(false);
        code.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(14)});
        AlertDialog dialog = new AlertDialog.Builder(this).setTitle(getString(R.string.mvp_enter_device_code)).setView(code)
            .setNegativeButton(getString(R.string.mvp_cancel), null).setPositiveButton("Use code", null).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v -> {
            String entered = code.getText().toString();
            if (!entered.matches("[0-9]{10}") && !JoinOnboarding.validCode(entered)) {
                code.setError("Enter a six-character connection code, ten sign-in digits, or fourteen legacy connection digits.");
                return;
            }
            dialog.dismiss();
            if (entered.matches("[0-9]{10}")) {
                submitDeviceAccessScan(epoch, document, "kiosk-device-access:" + entered);
            } else if (entered.matches("[0-9]{14}")) {
                submitDeviceAccessScan(epoch, document, JoinOnboarding.QR_PREFIX + entered);
            } else {
                submitDeviceAccess(epoch, document, "const form = document.getElementById('device-access-review');"
                    + " if (!form || !form.elements.code) return false;"
                    + " form.elements.code.value = " + org.json.JSONObject.quote(entered) + ";"
                    + " form.requestSubmit();");
            }
        });
    }

    private void submitDeviceAccessScan(long epoch, String document, String payload) {
        if (!DeviceAccessNative.validScan(payload)) return;
        submitDeviceAccess(epoch, document, "if (typeof window.kioskDeviceAccessScan !== 'function') return false;"
            + " window.kioskDeviceAccessScan(" + org.json.JSONObject.quote(payload) + ");");
    }

    private void submitDeviceAccess(long epoch, String document, String action) {
        if (!currentScanDocument(epoch, document)) return;
        String script = "(() => { if (location.href !== " + org.json.JSONObject.quote(document)
            + ") return false; " + action + " return true; })()";
        browser.evaluateJavascript(script, result -> {
            if (!"true".equals(result) && currentScanDocument(epoch, document)) {
                flash("Device code entry is not available on this Maintenance page.");
            }
        });
    }

    private boolean openPageRelease(WebResourceRequest request) {
        if (closing || !pageReady || readyEpoch != pageEpoch) {
            blocked++;
            flash("Page release link ignored during navigation.");
            return true;
        }
        try {
            String current = browser == null ? "" : browser.getUrl();
            PageHandoffPolicy.Accepted accepted = PageHandoffPolicy.accept(current,
                    request.isForMainFrame(), request.hasGesture(), request.getUrl().toString(),
                    contentOrigin, origin, System.currentTimeMillis() / 1000L);
            notice.setText(getString(R.string.mvp_exact_review_opening));
            worker.execute(() -> startLocalReview(accepted.uri()));
        } catch (Exception refusal) {
            blocked++;
            String code = refusal instanceof java.io.IOException ? refusal.getMessage() : null;
            if (code == null || !code.matches("native_page_[a-z_]{1,40}")) {
                code = "native_page_handoff";
            }
            notice.setText("Page release link refused (" + code + ").");
        }
        return true;
    }

    private void startLocalReview(String handoff) {
        try {
            ensureReviewer();
            byte[] projection = pageReview.open(handoff, reviewLocale,
                    System.currentTimeMillis() / 1000L);
            runOnUiThread(() -> showReview(projection));
        } catch (Exception failure) {
            runOnUiThread(() -> notice.setText("Page release unavailable: " + stableCode(failure)
                    + ". Nothing was signed; prior display content remains."));
        }
    }

    private boolean openPageEditor(WebResourceRequest request) {
        if (closing || !pageReady || readyEpoch != pageEpoch) {
            blocked++;
            flash("Page editor link ignored during navigation.");
            return true;
        }
        try {
            String current = browser == null ? "" : browser.getUrl();
            PageHandoffPolicy.Accepted accepted = PageHandoffPolicy.acceptEditor(current,
                    request.isForMainFrame(), request.hasGesture(), request.getUrl().toString(),
                    contentOrigin, origin, System.currentTimeMillis() / 1000L);
            notice.setText(getString(R.string.mvp_trusted_editor_opening));
            worker.execute(() -> startEditorOpen(accepted.uri()));
        } catch (Exception refusal) {
            blocked++;
            notice.setText(getString(R.string.mvp_editor_refused));
        }
        return true;
    }

    private void startEditorOpen(String handoff) {
        try {
            ensureReviewer();
            pageReview.openEditor(handoff, System.currentTimeMillis() / 1000L);
            runOnUiThread(() -> {
                if (closing) return;
                notice.setText(getString(R.string.mvp_editor_admitted));
                load("/pages");
            });
        } catch (Exception failure) {
            runOnUiThread(() -> notice.setText("Page editor unavailable: " + stableCode(failure)
                    + ". Nothing was signed; the existing editor fallback remains."));
        }
    }

    /** Load the installed authority once; the candidate and signing stay in this process. */
    private void ensureReviewer() throws Exception {
        if (pageReview != null) return;
        File file = new File(getFilesDir(), "publisher-authority.json");
        if (!file.isFile()) throw new IOException("publisher_authority_missing");
        PublisherState state = new PublisherState(getFilesDir());
        String maintenance = state.maintenanceOrigin();
        String ca = state.maintenanceCa();
        if (maintenance.isEmpty() || ca.isEmpty()) throw new IOException("maintenance_trust_missing");
        PublisherKey key = KeystorePublisherKey.open();
        Map<String, Object> bundle = json(Files.readAllBytes(file.toPath()), 65536);
        pageReview = MaintenancePageReview.fromInstalled(state, key, bundle,
                contentOrigin, maintenance, ca, file,
                () -> maintenance.equals(origin) && ca.equals(maintenanceCa) ? maintenanceRoute : null);
    }

    private void showReview(byte[] projection) {
        if (closing) return;
        if (reviewAssets == null || projection == null) {
            notice.setText(getString(R.string.mvp_review_assets_missing));
            return;
        }
        projectionBytes = projection;
        if (reviewView == null) reviewView = buildReviewView();
        if (reviewView.getParent() == null && contentArea != null) {
            contentArea.addView(reviewView, new FrameLayout.LayoutParams(-1, -1));
        }
        reviewActive = true;
        reviewEntryStarted = false;
        reviewEntryCommitted = false;
        if (browser != null) browser.setVisibility(View.GONE);
        if (errorPanel != null) errorPanel.setVisibility(View.GONE);
        reviewView.setVisibility(View.VISIBLE);
        address.setText(ReviewNavigation.INDEX);
        notice.setText(getString(R.string.mvp_review_confirm_here));
        reviewView.loadUrl(ReviewNavigation.INDEX);
    }

    private WebView buildReviewView() {
        WebView view = new WebView(this);
        WebView.setWebContentsDebuggingEnabled(false);
        for (String name : new String[]{"android", "searchBoxJavaBridge_", "accessibility",
                "accessibilityTraversal"}) {
            view.removeJavascriptInterface(name);
        }
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(false);
        settings.setDatabaseEnabled(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setAllowFileAccessFromFileURLs(false);
        settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        // The exact-origin interceptor serves every byte; the .invalid origin never resolves.
        settings.setBlockNetworkLoads(false);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setGeolocationEnabled(false);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setSupportMultipleWindows(false);
        settings.setMediaPlaybackRequiresUserGesture(true);
        settings.setSaveFormData(false);
        view.setBackgroundColor(Color.WHITE);
        view.setDownloadListener((url, userAgent, disposition, mime, length) ->
            notice.setText(getString(R.string.mvp_review_download_blocked)));
        view.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) { request.deny(); }
            @Override public boolean onCreateWindow(WebView parent, boolean dialog, boolean gesture,
                    android.os.Message message) { return false; }
            @Override public boolean onShowFileChooser(WebView parent,
                    android.webkit.ValueCallback<android.net.Uri[]> callback,
                    FileChooserParams params) {
                callback.onReceiveValue(null);
                return true;
            }
        });
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView parent,
                    WebResourceRequest request) {
                return parent != reviewView || reviewNavigation(request);
            }
            @Override public boolean shouldOverrideUrlLoading(WebView parent, String url) {
                return true; // legacy ambiguous callback is never an authority
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView parent,
                    WebResourceRequest request) {
                return reviewResource(request);
            }
            @Override public void onPageStarted(WebView parent, String url, Bitmap icon) {
                if (parent != reviewView || !reviewActive) return;
                if (!reviewEntryStarted && ReviewNavigation.sameDocument(url)) {
                    reviewEntryStarted = true;
                    return;
                }
                discardUnexpectedReviewPage(parent);
            }
            @Override public void onPageCommitVisible(WebView parent, String url) {
                if (parent == reviewView && reviewActive && reviewEntryStarted) {
                    reviewEntryCommitted = ReviewNavigation.sameDocument(url);
                }
            }
            @Override public void onReceivedSslError(WebView parent, SslErrorHandler handler,
                    SslError error) {
                handler.cancel();
                if (!closing) DeliveryDiagnostics.record(AdminActivity.this, DeliveryDiagnostics.Event.TLS_REFUSED,
                        diagnosticsProfile());
                notice.setText(getString(R.string.mvp_review_tls_refused));
            }
            @Override public void onReceivedError(WebView parent, WebResourceRequest request, WebResourceError error) {
                if (!closing && request.isForMainFrame()) DeliveryDiagnostics.record(AdminActivity.this,
                        DeliveryDiagnostics.Event.NAVIGATION_FAILED, diagnosticsProfile());
            }
            @Override public void onReceivedHttpAuthRequest(WebView parent, HttpAuthHandler handler,
                    String host, String realm) { handler.cancel(); }
            @Override public void onReceivedClientCertRequest(WebView parent,
                    ClientCertRequest request) { request.cancel(); }
            @Override public boolean onRenderProcessGone(WebView parent,
                    RenderProcessGoneDetail detail) {
                recordRendererExit(detail);
                notice.setText(getString(R.string.mvp_review_stopped));
                return true;
            }
        });
        return view;
    }

    private boolean reviewNavigation(WebResourceRequest request) {
        if (closing || !reviewActive || reviewView == null) return true;
        if (!"GET".equals(request.getMethod()) || request.isRedirect()) {
            if (request.isForMainFrame()) discardUnexpectedReviewPage(reviewView);
            return true;
        }
        String state = reviewBusy ? "submitting" : (pageReview == null ? "idle" : pageReview.phase());
        String document = reviewEntryCommitted ? reviewView.getUrl() : null;
        ReviewNavigation.Action action = ReviewNavigation.classify(document,
                request.isForMainFrame(), request.hasGesture(), request.getUrl().toString(), state);
        switch (action) {
            case RESOURCE:
                if (request.isForMainFrame()) discardUnexpectedReviewPage(reviewView);
                return true;
            case CONFIRM:
                confirmReview();
                return true;
            case CANCEL:
                cancelReview();
                return true;
            case RETRY:
                retryReview();
                return true;
            case RETURN:
                returnToMaintenance(true);
                return true;
            default:
                blocked++;
                notice.setText(getString(R.string.mvp_review_navigation_blocked));
                return true;
        }
    }

    private void discardUnexpectedReviewPage(WebView view) {
        reviewEntryCommitted = false;
        view.stopLoading();
        view.post(() -> {
            if (view == reviewView && reviewActive) returnToMaintenance(true);
        });
    }

    private WebResourceResponse reviewResource(WebResourceRequest request) {
        if (reviewAssets == null || !"GET".equals(request.getMethod())
                || !ReviewNavigation.resource(request.getUrl().toString())
                || request.getUrl().getPath() == null) {
            return reviewForbidden();
        }
        try {
            switch (request.getUrl().getPath()) {
                case "/index.html":
                    return reviewResponse("text/html", reviewAssets.require("index.html"), true);
                case "/review.css":
                    return reviewResponse("text/css", reviewAssets.require("review.css"), false);
                case "/review.js":
                    return reviewResponse("application/javascript",
                            reviewAssets.require("review.js"), false);
                case "/messages.json":
                    return reviewResponse("application/json",
                            reviewAssets.require("messages.json"), false);
                case "/projection.json":
                    return projectionBytes == null ? reviewForbidden()
                            : reviewResponse("application/json", projectionBytes, false);
                default:
                    return reviewForbidden();
            }
        } catch (Exception unavailable) {
            return reviewForbidden();
        }
    }

    private WebResourceResponse reviewResponse(String mime, byte[] body, boolean html) {
        Map<String, String> headers = new LinkedHashMap<>();
        headers.put("Cache-Control", "no-store");
        headers.put("X-Content-Type-Options", "nosniff");
        if (html) headers.put("Content-Security-Policy", REVIEW_CSP);
        return new WebResourceResponse(mime, "utf-8", 200, "OK", headers,
                new ByteArrayInputStream(body));
    }

    private WebResourceResponse reviewForbidden() {
        Map<String, String> headers = new LinkedHashMap<>();
        headers.put("Cache-Control", "no-store");
        headers.put("X-Content-Type-Options", "nosniff");
        return new WebResourceResponse("text/plain", "utf-8", 403, "Forbidden", headers,
                new ByteArrayInputStream(new byte[0]));
    }

    private void confirmReview() {
        if (!reviewActive || reviewBusy || pageReview == null) return;
        reviewBusy = true;
        showSubmitting();
        worker.execute(() -> {
            byte[] result;
            try {
                result = pageReview.confirm(reviewLocale, System.currentTimeMillis() / 1000L);
            } catch (Exception failure) {
                result = failedProjection("approval_refused");
            }
            final byte[] value = result;
            runOnUiThread(() -> {
                projectionBytes = value;
                reviewBusy = false;
            });
        });
    }

    private void cancelReview() {
        if (!reviewActive || reviewBusy || pageReview == null) return;
        reviewBusy = true;
        worker.execute(() -> {
            byte[] result;
            try {
                result = pageReview.cancel(reviewLocale);
            } catch (Exception failure) {
                result = failedProjection("cancelled");
            }
            final byte[] value = result;
            runOnUiThread(() -> {
                projectionBytes = value;
                reviewBusy = false;
            });
        });
    }

    private void retryReview() {
        if (!reviewActive || reviewBusy || pageReview == null) return;
        reviewBusy = true;
        showSubmitting();
        worker.execute(() -> {
            byte[] result;
            try {
                result = pageReview.retry(reviewLocale, System.currentTimeMillis() / 1000L);
            } catch (Exception failure) {
                result = failedProjection("unavailable");
            }
            final byte[] value = result;
            runOnUiThread(() -> {
                projectionBytes = value;
                reviewBusy = false;
            });
        });
    }

    private void showSubmitting() {
        try {
            byte[] value = pageReview.submitting(reviewLocale);
            if (value != null) projectionBytes = value;
        } catch (Exception ignored) {
            // Keep the last verified projection if the local encoder is unavailable.
        }
    }

    private byte[] failedProjection(String reason) {
        try {
            return ReviewProjection.failure(reviewLocale, reason);
        } catch (Exception ignored) {
            return projectionBytes;
        }
    }

    /** Dispose the local view and strip its history; the Maintenance WebView and cookies stay. */
    private void returnToMaintenance(boolean discard) {
        reviewBusy = false;
        if (discard && pageReview != null) pageReview.discard();
        reviewActive = false;
        projectionBytes = null;
        if (reviewView != null) {
            ViewParent parent = reviewView.getParent();
            if (parent instanceof ViewGroup) ((ViewGroup) parent).removeView(reviewView);
            reviewView.stopLoading();
            reviewView.loadUrl("about:blank");
            reviewView.clearHistory();
            reviewView.clearCache(true);
            reviewView.destroy();
            reviewView = null;
        }
        if (browser != null) browser.setVisibility(View.VISIBLE);
        notice.setText(getString(R.string.mvp_back_to_maintenance));
        load(MAINTENANCE_ENTRY);
    }

    private static String stableCode(Exception failure) {
        String message = failure == null ? null : failure.getMessage();
        return message != null && message.matches("[a-z0-9_]{1,64}") ? message : "unavailable";
    }

    private void flash(String text) {
        if (notice != null) notice.setText(text);
    }

    private void confirmLogout() {
        if (logoutPending || closing) return;
        new AlertDialog.Builder(this)
            .setTitle(getString(R.string.mvp_sign_out_title))
            .setMessage("End the server administration session and clear the local WebView cookies and page history?")
            .setNegativeButton(getString(R.string.mvp_cancel), null)
            .setPositiveButton(getString(R.string.mvp_sign_out), (dialog, which) -> beginLogout())
            .show();
    }

    private void beginLogout() {
        if (logoutPending || closing) return;
        if (reviewActive) returnToMaintenance(true);
        logoutPending = true;
        logoutSubmits = 0;
        signOut.setEnabled(false);
        notice.setText(getString(R.string.mvp_sign_out_progress));
        hideError();
        String current = browser == null ? "" : browser.getUrl();
        if (policy.isLogin(current)) {
            completeLogout();
            return;
        }
        String path = policy.path(current);
        if ("/admin".equals(path) || "/admin/".equals(path)) {
            submitLogout();
        } else {
            load(HOME);
        }
    }

    private void submitLogout() {
        if (!logoutPending || closing || browser == null) return;
        logoutSubmits++;
        browser.evaluateJavascript(LOGOUT_JS, value -> {
            if (!logoutPending || closing) return;
            if ("true".equals(value)) return; // the existing page form is posting to /admin/logout
            if (logoutSubmits < 2) {
                load(HOME);
            } else {
                logoutPending = false;
                signOut.setEnabled(true);
                showError("Server sign-out did not complete; the session may still be active. Retry or exit.");
            }
        });
    }

    private void completeLogout() {
        if (closing) return;
        closing = true;
        notice.setText(getString(R.string.mvp_signed_out));
        CookieManager cookies = CookieManager.getInstance();
        cookies.removeAllCookies(value -> ui.post(this::finishSafely));
        cookies.flush();
        try {
            WebStorage.getInstance().deleteAllData();
        } catch (RuntimeException ignored) {
            // Storage is already isolated to this process; cookie removal still applies.
        }
        try {
            WebViewDatabase.getInstance(this).clearFormData();
            WebViewDatabase.getInstance(this).clearHttpAuthUsernamePassword();
        } catch (RuntimeException ignored) {
            // No saved credentials are used by this activity.
        }
        if (browser != null) {
            browser.stopLoading();
            browser.clearHistory();
            browser.clearCache(true);
            browser.loadUrl("about:blank");
        }
        // Cookie deletion is asynchronous; do not leave the authenticated page reachable.
        ui.postDelayed(this::finishSafely, 1500);
    }

    private void finishSafely() {
        if (!isFinishing()) finish();
    }

    private void showError(String text) {
        errorShown = true;
        if (errorText != null) errorText.setText(text + "\n\n" + origin);
        if (errorPanel != null) errorPanel.setVisibility(View.VISIBLE);
        if (signOut != null) signOut.setEnabled(false);
        if (browser != null) browser.stopLoading();
    }

    private void hideError() {
        errorShown = false;
        if (errorPanel != null) errorPanel.setVisibility(View.GONE);
        if (signOut != null) signOut.setEnabled(true);
    }

    @Override protected void onResume() {
        super.onResume();
        if (browser != null) browser.onResume();
    }

    @Override protected void onPause() {
        if (browser != null) browser.onPause();
        super.onPause();
    }

    @Override public void onBackPressed() {
        if (logoutPending || closing) return;
        if (reviewActive) {
            returnToMaintenance(true);
            return;
        }
        if (browser != null && browser.canGoBack()) {
            browser.goBack();
            return;
        }
        super.onBackPressed();
    }

    @Override protected void onDestroy() {
        closing = true;
        worker.shutdownNow();
        if (maintenanceProxy != null) maintenanceProxy.release();
        if (maintenanceRoute != null) maintenanceRoute.close();
        if (reviewView != null) {
            ViewParent parent = reviewView.getParent();
            if (parent instanceof ViewGroup) ((ViewGroup) parent).removeView(reviewView);
            reviewView.stopLoading();
            reviewView.destroy();
            reviewView = null;
        }
        if (browser != null) {
            ViewParent parent = browser.getParent();
            if (parent instanceof ViewGroup) ((ViewGroup) parent).removeView(browser);
            browser.stopLoading();
            browser.destroy();
            browser = null;
        }
        super.onDestroy();
    }

    /** Dedicated Maintenance WebView in its own process, data directory and cookie jar. */
    public static final class Maintenance extends AdminActivity {
        @Override protected boolean maintenanceMode() { return true; }
    }
}
