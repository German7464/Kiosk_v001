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
import android.widget.TextView;

public final class SetupActivity extends Activity {
    private static final int NETWORK_REQUEST = 7;
    private DeviceSettings settings;
    private EditText address;
    private EditText port;
    private Spinner mode;
    private SeekBar volume;
    private TextView result;
    private boolean denied;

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
        findViewById(R.id.access).setOnClickListener(view -> askNetworkAccess());
        denied = state != null && state.getBoolean("denied");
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

    private void save() {
        String host = address.getText().toString().trim();
        ServerCandidate candidate = ServerCandidate.parse(host, port.getText().toString().trim());
        if (candidate == null) {
            boolean valid = ServerCandidate.validHost(host);
            EditText field = valid ? port : address;
            field.requestFocus();
            field.setError(getText(valid ? R.string.bad_port : R.string.bad_address));
            return;
        }
        getSystemService(InputMethodManager.class).hideSoftInputFromWindow(address.getWindowToken(), 0);
        address.setText(candidate.host);
        boolean saved = settings.save(candidate, mode.getSelectedItemPosition(), volume.getProgress());
        result.setText(saved ? R.string.saved : R.string.failure);
        result.post(() -> result.requestRectangleOnScreen(new android.graphics.Rect(0, 0, result.getWidth(), result.getHeight())));
    }

    @Override
    public void onSaveInstanceState(Bundle state) {
        state.putBoolean("denied", denied);
        super.onSaveInstanceState(state);
    }

    @Override
    public void onResume() {
        super.onResume();
        updateNetworkAccess();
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
            startActivity(new Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:" + getPackageName())));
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
        }
    }
}
