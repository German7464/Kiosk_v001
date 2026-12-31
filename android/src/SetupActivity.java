package org.screenaxis.client.lab;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.text.Editable;
import android.text.TextWatcher;
import android.view.View;
import android.view.WindowInsets;
import android.view.inputmethod.InputMethodManager;
import android.widget.AdapterView;
import android.widget.Button;
import android.widget.EditText;
import android.widget.SeekBar;
import android.widget.Spinner;
import android.widget.Switch;
import android.widget.TextView;

public final class SetupActivity extends Activity {
    private static final int NETWORK_REQUEST = 7;
    private static final int NOTIFICATION_REQUEST = 8;
    private DeviceSettings settings;
    private EditText address;
    private EditText port;
    private Spinner mode;
    private SeekBar volume;
    private TextView result;
    private boolean denied;
    private boolean notificationsDenied;
    private Discovery discovery;
    private Enrollment enrollment;
    private SoftwareUpdate software;
    private boolean installing;
    private boolean awaitingInstallAccess;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setDecorFitsSystemWindows(false);
        setContentView(R.layout.setup);
        View viewport = findViewById(R.id.viewport);
        viewport.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets safe = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            int margin = Math.max(0, (view.getWidth() - safe.left - safe.right - Math.round(560 * getResources().getDisplayMetrics().density)) / 2);
            view.setPadding(safe.left + margin, safe.top, safe.right + margin, safe.bottom);
            return insets;
        });
        viewport.addOnLayoutChangeListener((view, l, t, r, b, oldL, oldT, oldR, oldB) -> {
            if (r - l != oldR - oldL) view.requestApplyInsets();
        });
        settings = new DeviceSettings(this);
        software = new SoftwareUpdate(this);
        findViewById(R.id.software).setOnClickListener(view -> install());
        address = findViewById(R.id.address);
        port = findViewById(R.id.port);
        mode = findViewById(R.id.mode);
        volume = findViewById(R.id.volume);
        result = findViewById(R.id.result);
        ServerCandidate candidate = settings.pendingServer();
        address.setText(candidate == null ? "" : candidate.host);
        port.setText(Integer.toString(settings.port()));
        mode.setSelection(settings.mode());
        volume.setProgress(settings.volume());
        updateLevel();
        observeEdits();
        findViewById(R.id.save).setOnClickListener(view -> save());
        findViewById(R.id.discover).setOnClickListener(view -> search());
        findViewById(R.id.connect).setOnClickListener(view -> connect());
        findViewById(R.id.transfer).setOnClickListener(view -> transfer());
        findViewById(R.id.play).setOnClickListener(view -> play());
        findViewById(R.id.manage).setOnClickListener(view -> manage());
        findViewById(R.id.access).setOnClickListener(view -> askNetworkAccess());
        denied = state != null && state.getBoolean("denied");
        awaitingInstallAccess = state != null && state.getBoolean("awaitingInstallAccess");
        notificationsDenied = state != null && state.getBoolean("notificationsDenied");
        findViewById(R.id.remind).setOnClickListener(view -> toggleReminder(((Switch) view).isChecked()));
        findViewById(R.id.notification_settings).setOnClickListener(view -> openAppSettings());
        if (state == null && settings.paired() && !settings.revoked()) play();
    }

    private void showSoftware() {
        Button action = findViewById(R.id.software);
        String label = software.label(settings);
        action.setVisibility(label == null || settings.revoked() ? View.GONE : View.VISIBLE);
        action.setEnabled(!installing && software.canInstall());
        action.setText(installing ? getString(R.string.update_check) : label);
    }

    private void install() {
        if (installing || !software.canInstall() || !network()) return;
        if (!getPackageManager().canRequestPackageInstalls()) {
            new android.app.AlertDialog.Builder(this).setTitle(R.string.update_access)
                .setMessage(R.string.update_explain).setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(R.string.app_settings, (dialog, button) -> {
                    try {
                        awaitingInstallAccess = true;
                        startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getPackageName())));
                    } catch (RuntimeException error) {
                        awaitingInstallAccess = false;
                        software.permissionDenied();
                        installResult(false);
                    }
                }).show();
            return;
        }
        installing = true;
        showSoftware();
        software.install(settings, () -> runOnUiThread(() -> installResult(false)));
    }

    void installResult(boolean cancelled) {
        if (isDestroyed() || isFinishing()) return;
        installing = false;
        showSoftware();
        android.widget.Toast.makeText(this, cancelled ? R.string.update_cancelled : R.string.update_retry, android.widget.Toast.LENGTH_LONG).show();
    }

    private void updateLevel() {
        TextView level = findViewById(R.id.level);
        level.setText(getString(R.string.level, volume.getProgress()));
    }

    private void observeEdits() {
        TextWatcher textChanges = new TextWatcher() {
            public void beforeTextChanged(CharSequence value, int start, int count, int after) {}
            public void onTextChanged(CharSequence value, int start, int before, int count) {}
            public void afterTextChanged(Editable value) { result.setText(""); }
        };
        address.addTextChangedListener(textChanges);
        port.addTextChangedListener(textChanges);
        mode.setOnItemSelectedListener(new AdapterView.OnItemSelectedListener() {
            public void onNothingSelected(AdapterView<?> parent) {}
            public void onItemSelected(AdapterView<?> parent, View view, int position, long id) { result.setText(""); }
        });
        volume.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onStartTrackingTouch(SeekBar bar) {}
            public void onStopTrackingTouch(SeekBar bar) {}
            public void onProgressChanged(SeekBar bar, int value, boolean user) {
                updateLevel();
                if (user) result.setText("");
            }
        });
    }

    private ServerCandidate input() {
        String host = address.getText().toString().trim();
        ServerCandidate candidate = ServerCandidate.parse(host, port.getText().toString().trim());
        if (candidate == null) {
            boolean valid = ServerCandidate.validHost(host);
            EditText field = valid ? port : address;
            field.requestFocus();
            field.setError(getText(valid ? R.string.bad_port : R.string.bad_address));
            return null;
        }
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(address.getWindowToken(), 0);
        address.setText(candidate.host);
        return candidate;
    }

    private void save() {
        ServerCandidate candidate = input();
        if (candidate == null) return;
        boolean saved = settings.save(candidate, mode.getSelectedItemPosition(), volume.getProgress());
        result.setText(saved ? R.string.saved : R.string.failure);
        result.post(() -> result.requestRectangleOnScreen(new android.graphics.Rect(0, 0, result.getWidth(), result.getHeight())));
    }

    private boolean network() {
        if (Build.VERSION.SDK_INT < 37 || checkSelfPermission(Manifest.permission.ACCESS_LOCAL_NETWORK) == PackageManager.PERMISSION_GRANTED) return true;
        askNetworkAccess();
        return false;
    }

    private void search() {
        if (!network()) return;
        discovery = new Discovery(this, candidate -> {
            address.setText(candidate.host);
            port.setText(Integer.toString(candidate.port));
            findViewById(R.id.connect).requestFocus();
        }, this::search);
        discovery.start();
    }

    private void connect() {
        ServerCandidate candidate = input();
        if (candidate == null || !network()) return;
        boolean request = mode.getSelectedItemPosition() == 2 && !settings.paired();
        enrollment = new Enrollment(this, settings, candidate, request ? this::manage : this::play, false);
        enrollment.start();
    }

    private void transfer() {
        ServerCandidate candidate = input();
        if (candidate == null || !settings.paired() || settings.revoked() || !network()) return;
        enrollment = new Enrollment(this, settings, candidate, this::play, false, true);
        enrollment.start();
    }

    private void manage() {
        if (!settings.paired() || settings.revoked() || !network()) return;
        if (settings.mode() == 2) {
            startActivity(new Intent(this, ManagementActivity.class));
            return;
        }
        enrollment = new Enrollment(this, settings, settings.pendingServer(),
            () -> startActivity(new Intent(this, ManagementActivity.class)), true);
        enrollment.start();
    }

    private void play() {
        if (settings.mode() == 2) {
            manage();
            return;
        }
        ManagementSession.forget();
        startActivity(new Intent(this, DisplayActivity.class));
    }

    private void paired() {
        ((TextView) findViewById(R.id.state)).setText(settings.mode() == 2 ? R.string.linked_workstation : R.string.paired);
        findViewById(R.id.play).setVisibility(settings.mode() == 2 ? View.GONE : View.VISIBLE);
        Button manage = findViewById(R.id.manage);
        manage.setText(settings.canManage() ? R.string.personal : R.string.request_management);
        manage.setVisibility(View.VISIBLE);
        findViewById(R.id.save).setVisibility(View.GONE);
        findViewById(R.id.transfer).setVisibility(settings.mode() == 2 ? View.GONE : View.VISIBLE);
        mode.setSelection(settings.mode());
        mode.setEnabled(false);
        volume.setProgress(settings.volume());
        volume.setEnabled(false);
        ((Button) findViewById(R.id.connect)).setText(R.string.reconnect);
    }

    @Override
    protected void onDestroy() {
        if (discovery != null) discovery.close();
        if (enrollment != null) enrollment.close();
        software.close();
        super.onDestroy();
    }

    @Override
    protected void onPause() {
        InstallResult.detach(this);
        super.onPause();
    }

    @Override
    public void onSaveInstanceState(Bundle state) {
        state.putBoolean("denied", denied);
        state.putBoolean("awaitingInstallAccess", awaitingInstallAccess);
        state.putBoolean("notificationsDenied", notificationsDenied);
        super.onSaveInstanceState(state);
    }

    @Override
    public void onResume() {
        super.onResume();
        InstallResult.attach(this);
        installing = false;
        if (awaitingInstallAccess && !getPackageManager().canRequestPackageInstalls()) software.permissionDenied();
        awaitingInstallAccess = false;
        showSoftware();
        updateNetworkAccess();
        updateReminder();
        RestartReminder.dismiss(this);
        if (settings.paired()) paired();
        if (settings.revoked()) {
            ((TextView) findViewById(R.id.state)).setText(R.string.revoked);
            findViewById(R.id.connect).setEnabled(false);
            findViewById(R.id.play).setVisibility(View.GONE);
            findViewById(R.id.manage).setVisibility(View.GONE);
            findViewById(R.id.transfer).setVisibility(View.GONE);
            findViewById(R.id.save).setVisibility(View.GONE);
        }
    }

    private void updateReminder() {
        Switch remind = findViewById(R.id.remind);
        TextView manual = findViewById(R.id.manual);
        boolean available = RestartReminder.supported(this);
        boolean enabled = RestartReminder.enabled(this);
        boolean allowed = RestartReminder.allowed(this);
        boolean blocked = available && !allowed && (notificationsDenied || enabled);
        remind.setVisibility(available ? View.VISIBLE : View.GONE);
        remind.setChecked(enabled && allowed);
        if (allowed) notificationsDenied = false;
        manual.setText(blocked ? R.string.blocked : enabled && allowed ? R.string.reminder_on : R.string.manual);
        findViewById(R.id.notification_settings).setVisibility(blocked ? View.VISIBLE : View.GONE);
    }

    private void toggleReminder(boolean enable) {
        if (enable && Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            ((Switch) findViewById(R.id.remind)).setChecked(false);
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, NOTIFICATION_REQUEST);
            return;
        }
        notificationsDenied = enable && !RestartReminder.allowed(this);
        RestartReminder.setEnabled(this, enable && !notificationsDenied);
        updateReminder();
    }

    private void openAppSettings() {
        startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
    }

    private void updateNetworkAccess() {
        if (Build.VERSION.SDK_INT < 37) return;
        boolean granted = checkSelfPermission(Manifest.permission.ACCESS_LOCAL_NETWORK) == PackageManager.PERMISSION_GRANTED;
        if (granted) denied = false;
        TextView description = findViewById(R.id.access_description);
        description.setVisibility(View.VISIBLE);
        description.setText(granted ? R.string.permission_ok : denied ? R.string.permission_off : R.string.permission_reason);
        Button action = findViewById(R.id.access);
        action.setText(denied ? R.string.app_settings : R.string.network);
        action.setVisibility(granted ? View.GONE : View.VISIBLE);
    }

    private void askNetworkAccess() {
        if (Build.VERSION.SDK_INT < 37) return;
        if (denied) {
            openAppSettings();
        } else {
            requestPermissions(new String[]{Manifest.permission.ACCESS_LOCAL_NETWORK}, NETWORK_REQUEST);
        }
    }

    @Override
    public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code == NETWORK_REQUEST) {
            denied = results.length == 0 || results[0] != PackageManager.PERMISSION_GRANTED;
            updateNetworkAccess();
        } else if (code == NOTIFICATION_REQUEST) {
            notificationsDenied = results.length == 0 || results[0] != PackageManager.PERMISSION_GRANTED || !RestartReminder.allowed(this);
            RestartReminder.setEnabled(this, !notificationsDenied);
            updateReminder();
        }
    }
}
