package org.screenaxis.client.lab;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.widget.ProgressBar;
import android.widget.FrameLayout;
import android.widget.Toast;

import org.json.JSONObject;

import java.io.InputStream;
import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class ManagementActivity extends Activity {
    private static final int PICK_MEDIA = 15;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private WebView editor;
    private ManagementSession session;
    private ValueCallback<Uri[]> chooser;
    private boolean leaving;
    private Uri picture;
    private String device;
    private FrameLayout content;

    @Override
    public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setDecorFitsSystemWindows(false);
        content = new FrameLayout(this);
        content.setOnApplyWindowInsetsListener((view, insets) -> {
            Insets safe = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
            view.setPadding(safe.left, safe.top, safe.right, safe.bottom);
            return WindowInsets.CONSUMED;
        });
        int size = Math.round(48 * getResources().getDisplayMetrics().density);
        content.addView(new ProgressBar(this), new FrameLayout.LayoutParams(size, size, android.view.Gravity.CENTER));
        setContentView(content);
        worker.execute(this::connect);
    }

    private void connect() {
        try {
            DeviceSettings settings = new DeviceSettings(this);
            Data.require(settings.canManage());
            JSONObject profile = settings.profile();
            SiteConnection connection = new SiteConnection(settings.pendingServer(), profile, settings.mode() == 2 ? null : new DeviceKey(false, true, profile.optBoolean("alternate")));
            JSONObject current = connection.invoke("status", new JSONObject());
            Data.require(settings.sameManager(current.getString("device_id")) && "management".equals(current.getString("mode"))
                && connection.serverId.equals(current.getString("server_id"))
                && (settings.mode() == 2 ? current.getString("device_id").equals(profile.getString("device_id"))
                    : current.getString("parent_device_id").equals(profile.getString("device_id"))));
            device = current.getString("device_id");
            try (InputStream stream = getAssets().open("management.js")) {
                byte[] script = Data.read(stream, 65536);
                runOnUiThread(() -> open(connection, script));
            }
        } catch (Exception error) {
            fail(R.string.login_failed);
        }
    }

    private void fail(int message) {
        runOnUiThread(() -> {
            if (isFinishing() || isDestroyed()) return;
            Toast.makeText(this, message, Toast.LENGTH_LONG).show();
            finish();
        });
    }

    private void open(SiteConnection connection, byte[] script) {
        if (isFinishing() || isDestroyed()) return;
        session = new ManagementSession(connection, device, script, this::fail);
        editor = new WebView(this);
        editor.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        WebSettings web = editor.getSettings();
        web.setAllowFileAccess(false);
        web.setAllowContentAccess(false);
        web.setBlockNetworkLoads(true);
        web.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        web.setDomStorageEnabled(true);
        web.setJavaScriptEnabled(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(editor, false);
        editor.setWebViewClient(session);
        editor.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (chooser != null || view != editor) return false;
                clearPicture();
                Intent open = new Intent(Intent.ACTION_OPEN_DOCUMENT);
                open.addCategory(Intent.CATEGORY_OPENABLE);
                open.setType("*/*");
                open.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/jpeg", "image/png", "image/webp", "audio/mpeg"});
                open.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                chooser = callback;
                try {
                    if (params.isCaptureEnabled()) {
                        clearPicture();
                        android.content.ContentValues meta = new android.content.ContentValues();
                        meta.put(android.provider.MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
                        meta.put(android.provider.MediaStore.Images.Media.IS_PENDING, 1);
                        picture = getContentResolver().insert(android.provider.MediaStore.Images.Media.EXTERNAL_CONTENT_URI, meta);
                        if (picture == null) throw new IllegalStateException();
                        open = new Intent(android.provider.MediaStore.ACTION_IMAGE_CAPTURE);
                        open.putExtra(android.provider.MediaStore.EXTRA_OUTPUT, picture);
                        open.setClipData(android.content.ClipData.newRawUri("QR", picture));
                        open.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                    }
                    startActivityForResult(open, PICK_MEDIA);
                } catch (RuntimeException error) {
                    chooser.onReceiveValue(null);
                    chooser = null;
                }
                return true;
            }
        });
        content.removeAllViews();
        content.addView(editor);
        editor.loadUrl(session.entry());
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_MEDIA || chooser == null) return;
        ArrayList<Uri> files = new ArrayList<>();
        if (resultCode == RESULT_OK && picture != null) {
            files.add(picture);
        } else if (resultCode == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                for (int i = 0; i < Math.min(20, data.getClipData().getItemCount()); i++) {
                    files.add(data.getClipData().getItemAt(i).getUri());
                }
            } else if (data.getData() != null) {
                files.add(data.getData());
            }
        }
        files.removeIf(uri -> uri == null || !"content".equals(uri.getScheme()));
        chooser.onReceiveValue(files.isEmpty() ? null : files.toArray(new Uri[0]));
        chooser = null;
    }

    @Override
    public void onBackPressed() {
        if (leaving) return;
        leaving = true;
        if (editor == null) {
            confirmLeave();
            return;
        }
        editor.evaluateJavascript("Boolean(window.TrainingSettings && window.TrainingSettings.cancel())", handled -> {
            if ("true".equals(handled)) leaving = false;
            else if (!isFinishing() && !isDestroyed()) confirmLeave();
        });
    }

    private void confirmLeave() {
        new AlertDialog.Builder(this).setMessage(R.string.leave)
            .setPositiveButton(android.R.string.ok, (dialog, button) -> finish())
            .setNegativeButton(android.R.string.cancel, null)
            .setOnDismissListener(dialog -> leaving = false).show();
    }

    private void clearPicture() {
        if (picture != null) {
            try {
                getContentResolver().delete(picture, null, null);
            } catch (RuntimeException ignored) {
            }
            picture = null;
        }
    }

    @Override
    protected void onDestroy() {
        clearPicture();
        worker.shutdownNow();
        if (chooser != null) chooser.onReceiveValue(null);
        if (session != null) session.close();
        if (editor != null) {
            content.removeView(editor);
            editor.destroy();
        }
        super.onDestroy();
    }
}
