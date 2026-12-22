package org.screenaxis.client.lab;

import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.TimeUnit;

public final class DisplayActivity extends Activity {
    private final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    private DeviceSettings settings;
    private DisplayStore store;
    private SavedDisplay selected;
    private SiteConnection connection;
    private JSONObject profile;
    private FrameLayout frame;
    private WebView player;
    private volatile boolean closed;
    private boolean visible;
    private int retry = 5;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        settings = new DeviceSettings(this);
        if (!settings.paired() || settings.revoked()) {
            finish();
            return;
        }
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setDecorFitsSystemWindows(false);
        setContentView(R.layout.display);
        frame = findViewById(R.id.screen);
        findViewById(R.id.exit).setOnClickListener(view -> finish());
        worker.execute(this::start);
    }

    private void start() {
        try {
            profile = settings.profile();
            store = new DisplayStore(this, profile);
            SavedDisplay cached = store.current();
            if (cached != null) display(cached);
        } catch (Exception ignored) {
            if (store == null) {
                status(R.string.unverified);
                return;
            }
        }
        schedule(selected == null ? 0 : ThreadLocalRandom.current().nextInt(1, 6));
    }

    private void schedule(int seconds) {
        if (!closed) worker.schedule(this::tick, seconds, TimeUnit.SECONDS);
    }

    private void tick() {
        if (closed) return;
        runOnUiThread(() -> {
            if (closed) return;
            if (visible && player != null) {
                player.evaluateJavascript("window.screenAxisDisplayReport ? JSON.parse(window.screenAxisDisplayReport) : null",
                    value -> {
                        if (!closed) worker.execute(() -> synchronize(value));
                    });
            } else {
                worker.execute(() -> synchronize(null));
            }
        });
    }

    private JSONObject report(String value) throws Exception {
        JSONObject receipt = null;
        if (value != null && value.startsWith("{") && value.length() < 1024) receipt = new JSONObject(value);
        boolean applied = selected != null && selected.matches(receipt);
        return new JSONObject().put("applied", applied ? selected.generation : JSONObject.NULL)
            .put("post", applied ? receipt.get("post") : JSONObject.NULL)
            .put("received", 0).put("total", 0).put("free", getFilesDir().getUsableSpace())
            .put("error", JSONObject.NULL);
    }

    private void synchronize(String value) {
        if (closed) return;
        try {
            if (connection == null) connection = new SiteConnection(settings.pendingServer(), profile);
            JSONObject request = new JSONObject().put("generation", selected == null ? JSONObject.NULL : selected.generation)
                .put("report", report(value));
            JSONObject response = connection.invoke("heartbeat", request);
            if (closed) return;
            Data.require(response.getString("device_id").equals(profile.getString("device_id"))
                && response.getString("server_id").equals(profile.getString("server_id")));
            if (connection.assigned != null) {
                JSONObject assigned = connection.assigned;
                Data.require(assigned.getString("device_id").equals(profile.getString("device_id")));
                boolean changed = !profile.getString("mode").equals(assigned.getString("mode"))
                    || !profile.getString("language").equals(assigned.getString("language"))
                    || profile.getInt("volume") != assigned.getInt("volume");
                if (changed || !profile.getString("server_version").equals(assigned.getString("server_version"))
                        || !profile.getString("name").equals(assigned.getString("name"))
                        || profile.optBoolean("management_allowed") != assigned.optBoolean("management_allowed")) {
                    settings.approve(assigned, connection);
                    profile = assigned;
                    store = new DisplayStore(this, profile);
                }
                if (changed) {
                    withdraw();
                    if (response.optBoolean("unchanged")) {
                        schedule(0);
                        return;
                    }
                }
            }
            if (response.optBoolean("unchanged")) {
                Data.require(selected != null && response.getLong("generation") == selected.generation);
            } else {
                SavedDisplay latest = store.update(response, connection, this::withdraw, this::progress);
                display(latest);
            }
            retry = 5;
            schedule(30);
        } catch (Exception error) {
            connection = null;
            int delay = retry;
            retry = Math.min(120, retry * 2);
            int message = error instanceof SecurityException ? R.string.unverified : R.string.failed_download;
            if ("low_space".equals(error.getMessage())) message = R.string.space;
            if (error instanceof javax.net.ssl.SSLException) message = R.string.trust_error;
            if (error instanceof SiteConnection.Failure) {
                SiteConnection.Failure failure = (SiteConnection.Failure) error;
                if (failure.status == 403 && failure.reason.equals("revoked_device")) {
                    withdraw();
                    store.revoke();
                    settings.revoke();
                    runOnUiThread(this::finish);
                    return;
                }
                if (failure.status == 429) delay = Math.max(delay, failure.retry);
            }
            if (selected == null) status(message);
            schedule(delay + ThreadLocalRandom.current().nextInt(3));
        }
    }

    private void status(int message) {
        runOnUiThread(() -> {
            if (closed) return;
            findViewById(R.id.busy).setVisibility(View.GONE);
            ((TextView) findViewById(R.id.message)).setText(message);
        });
    }

    private void progress(long done, long total) {
        if (selected != null || total <= 0) return;
        runOnUiThread(() -> {
            if (closed) return;
            findViewById(R.id.busy).setVisibility(View.VISIBLE);
            ((TextView) findViewById(R.id.message)).setText(getString(R.string.receiving, done * 100 / total));
        });
    }

    private void withdraw() {
        selected = null;
        runOnUiThread(() -> {
            if (closed) return;
            dispose();
            findViewById(R.id.display_status).setVisibility(View.VISIBLE);
            ((TextView) findViewById(R.id.message)).setText(R.string.waiting);
        });
    }

    private void display(SavedDisplay display) {
        selected = display;
        runOnUiThread(() -> {
            if (closed) return;
            if (player == null) {
                player = new WebView(this);
                WebSettings web = player.getSettings();
                web.setAllowFileAccess(false);
                web.setAllowContentAccess(false);
                web.setBlockNetworkLoads(true);
                web.setCacheMode(WebSettings.LOAD_NO_CACHE);
                web.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
                web.setMediaPlaybackRequiresUserGesture(false);
                web.setDomStorageEnabled(true);
                web.setJavaScriptEnabled(true);
                CookieManager.getInstance().setAcceptThirdPartyCookies(player, false);
                player.setWebViewClient(display);
                frame.addView(player);
                player.loadUrl(display.entry());
                player.requestFocus();
            } else {
                player.setWebViewClient(display);
            }
            findViewById(R.id.display_status).setVisibility(View.GONE);
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        visible = true;
        WindowInsetsController controller = getWindow().getInsetsController();
        if (controller != null) {
            controller.hide(WindowInsets.Type.systemBars());
            controller.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        }
        if (player != null) player.onResume();
    }

    @Override
    protected void onPause() {
        visible = false;
        if (player != null) player.onPause();
        super.onPause();
    }

    private void dispose() {
        if (player != null) {
            frame.removeView(player);
            player.destroy();
            player = null;
        }
    }

    @Override
    protected void onDestroy() {
        closed = true;
        worker.shutdownNow();
        dispose();
        super.onDestroy();
    }
}
