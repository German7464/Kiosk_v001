package org.screenaxis.client.lab;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Build;
import android.os.Bundle;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;

import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.TimeUnit;

public final class DisplayActivity extends Activity {
    private final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    private final ExecutorService codes = Executors.newSingleThreadExecutor();
    private KioskExit exit;
    private KioskExit recovery;
    private SoftwareUpdate software;
    private AlertDialog prompt;
    private CheckBox revealPassword;
    private DeviceSettings settings;
    private DisplayStore store;
    private SavedDisplay selected;
    private SiteConnection connection;
    private volatile JSONObject profile;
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
        exit = new KioskExit(this);
        recovery = new KioskExit(this,"display_recovery");
        software = new SoftwareUpdate(this);
        findViewById(R.id.exit).setOnClickListener(view -> requestExit());
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::requestExit);
        }
        worker.execute(this::start);
    }

    @Override
    public void onBackPressed() {
        requestExit();
    }

    private void requestExit() {
        if (closed || isFinishing() || prompt != null) return;
        if (profile == null) return;
        String device = profile.optString("device_id");
        String number = recovery.number(device);
        if (number == null && (settings.mode() != 0 || !exit.required())) {
            finish();
            return;
        }
        EditText code = new EditText(this);
        code.setHint(R.string.exit_hint);
        code.setSingleLine(true);
        code.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_VARIATION_PASSWORD);
        code.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        code.setFilters(new InputFilter[]{new InputFilter.LengthFilter(19)});
        code.setSaveEnabled(false);
        int inset = Math.round(24 * getResources().getDisplayMetrics().density);
        AlertDialog form = new AlertDialog.Builder(this).setTitle(R.string.exit_title).setMessage(R.string.exit_intro)
            .setNegativeButton(android.R.string.cancel, null).setPositiveButton(R.string.to_setup, null)
            .setOnDismissListener(dialog -> {
                prompt = null;
                revealPassword = null;
            }).create();
        prompt = form;
        android.widget.LinearLayout fields = new android.widget.LinearLayout(this);
        fields.setOrientation(android.widget.LinearLayout.VERTICAL);
        EditText login = new EditText(this);
        EditText password = new EditText(this);
        if (number != null) {
            form.setTitle(R.string.exit_display);
            form.setMessage(getString(R.string.exit_recovery, number));
            login.setHint(R.string.exit_login);
            password.setHint(R.string.exit_password);
            login.setSingleLine(true);
            password.setSingleLine(true);
            password.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
            password.setSaveEnabled(false);
            password.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
            fields.addView(login);
            fields.addView(password);
            revealPassword = new CheckBox(this);
            revealPassword.setText(R.string.show_password);
            revealPassword.setSaveEnabled(false);
            revealPassword.setOnCheckedChangeListener((control, checked) -> {
                int cursor = password.getSelectionEnd();
                password.setTransformationMethod(checked ? null : android.text.method.PasswordTransformationMethod.getInstance());
                if (cursor >= 0) password.setSelection(cursor);
            });
            fields.addView(revealPassword);
        }
        fields.addView(code);
        form.setView(fields, inset, 0, inset, 0);
        form.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        form.show();
        (number == null ? code : login).requestFocus();
        form.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(button -> {
            String candidate = code.getText().toString().replace(" ", "");
            String username = login.getText().toString().trim();
            String secret = password.getText().toString();
            if (revealPassword != null) revealPassword.setChecked(false);
            password.setText("");
            code.setText("");
            code.setEnabled(false);
            button.setEnabled(false);
            form.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
            form.setCancelable(false);
            form.setMessage(getText(R.string.exit_check));
            codes.execute(() -> {
                int result = checkExit(username, secret, device, number, candidate);
                runOnUiThread(() -> {
                    if (closed || !form.isShowing()) return;
                    if (result == 0) {
                        form.dismiss();
                        finish();
                    } else {
                        form.setMessage(getString(result) + (number == null ? "" : "\n" + getString(R.string.exit_recovery, number)));
                        form.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
                        form.setCancelable(true);
                        code.setEnabled(true);
                        button.setEnabled(true);
                        code.requestFocus();
                    }
                });
            });
        });
    }

    private int checkExit(String username, String password, String device, String number, String candidate) {
        if (number != null && (!username.isEmpty() || !password.isEmpty())) {
            try {
                SiteConnection server = new SiteConnection(settings.pendingServer(),settings.profile());
                JSONObject reply = server.invoke("display-exit",new JSONObject().put("username",username).put("password",password));
                String result = reply.getString("result");
                return result.equals("accepted") ? 0 : result.equals("wait") ? R.string.exit_wait : R.string.exit_denied;
            } catch (Exception error) {
                return R.string.exit_denied;
            }
        }
        int result = exit.required() ? exit.attempt(candidate.toCharArray()) : R.string.exit_renew;
        if (number != null && result != 0 && result != R.string.exit_wait) {
            return recovery.recover(device,candidate);
        }
        return result;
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
            if (settings.mode() == 0) request.put("exit_code", exit.receipt());
            JSONObject response = connection.invoke("heartbeat", request);
            if (closed) return;
            Data.require(response.getString("device_id").equals(profile.getString("device_id"))
                && response.getString("server_id").equals(profile.getString("server_id")));
            if (connection.assigned != null) {
                JSONObject assigned = connection.assigned;
                Data.require(assigned.getString("device_id").equals(profile.getString("device_id")));
                if (connection.recoveryKey != null) recovery.register(assigned.getString("device_id"),connection.recoveryKey);
                if ("kiosk".equals(assigned.getString("mode"))) {
                    if (connection.exitGrant != null) exit.receive(connection.exitGrant);
                } else if ("tv".equals(assigned.getString("mode"))) {
                    exit.reset();
                }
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
            if (selected != null) {
                software.heartbeat(profile, selected.pagesVersion,
                    request.getJSONObject("report").optLong("applied", -1) == selected.generation, connection.software);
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
                    exit.reset();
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
        if (revealPassword != null) revealPassword.setChecked(false);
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
        if (prompt != null) prompt.dismiss();
        codes.shutdownNow();
        if (software != null) software.close();
        worker.shutdownNow();
        dispose();
        super.onDestroy();
    }
}
