package org.kiosk.harness.admin;

import org.kiosk.harness.R;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.ImageFormat;
import android.hardware.Camera;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.ReaderException;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.util.concurrent.atomic.AtomicInteger;
import org.kiosk.harness.publishing.DeviceAccessNative;
import org.kiosk.harness.core.MvpLanguage;

/** QR-only native preview. No browser camera, external scanner or network lookup. */
@SuppressWarnings("deprecation") // Camera preview keeps the scanner independent of AndroidX and services.
public final class DeviceAccessScannerActivity extends Activity implements SurfaceHolder.Callback {
    public static final String SCAN_RESULT = "org.kiosk.harness.deviceAccessScan";
    private static final int CAMERA_PERMISSION = 6103;
    private static final int MAX_PIXELS = 1280 * 720;
    private final AtomicInteger generation = new AtomicInteger();
    private final QRCodeReader reader = new QRCodeReader();
    private HandlerThread captureThread;
    private Handler capture;
    private SurfaceHolder surface;
    private TextView status;
    private Camera camera;
    private boolean foreground;

    @Override protected void attachBaseContext(android.content.Context base) {
        super.attachBaseContext(MvpLanguage.localized(base));
    }

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        setResult(RESULT_CANCELED);
        if (!getPackageManager().hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            finish();
            return;
        }
        captureThread = new HandlerThread("Kiosk QR camera");
        captureThread.start();
        capture = new Handler(captureThread.getLooper());
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        status = new TextView(this);
        status.setText(getString(R.string.mvp_point_camera));
        root.addView(status);
        SurfaceView preview = new SurfaceView(this);
        preview.getHolder().addCallback(this);
        root.addView(preview, new LinearLayout.LayoutParams(-1, 0, 1));
        Button cancel = new Button(this);
        cancel.setText(getString(R.string.mvp_manual_entry));
        cancel.setOnClickListener(v -> finish());
        root.addView(cancel);
        setContentView(root);
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.CAMERA}, CAMERA_PERMISSION);
        }
    }

    @Override protected void onResume() {
        super.onResume();
        foreground = true;
        startCapture();
    }

    @Override protected void onPause() {
        foreground = false;
        stopCapture();
        super.onPause();
    }

    @Override protected void onDestroy() {
        stopCapture();
        if (captureThread != null) captureThread.quitSafely();
        super.onDestroy();
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode != CAMERA_PERMISSION) return;
        if (results.length == 1 && results[0] == PackageManager.PERMISSION_GRANTED) startCapture();
        else finish();
    }

    @Override public void surfaceCreated(SurfaceHolder holder) {
        surface = holder;
        startCapture();
    }

    @Override public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}

    @Override public void surfaceDestroyed(SurfaceHolder holder) {
        surface = null;
        stopCapture();
    }

    private void startCapture() {
        if (!foreground || capture == null || surface == null || !surface.getSurface().isValid()
                || checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return;
        final SurfaceHolder preview = surface;
        final int request = generation.incrementAndGet();
        final int rotation = getWindowManager().getDefaultDisplay().getRotation();
        capture.post(() -> open(request, preview, rotation));
    }

    private void stopCapture() {
        generation.incrementAndGet();
        if (capture != null) capture.post(this::release);
    }

    private void open(int request, SurfaceHolder preview, int rotation) {
        if (generation.get() != request) return;
        release();
        try {
            int count = Camera.getNumberOfCameras();
            if (count < 1) throw new IllegalStateException("camera_not_available");
            Camera.CameraInfo info = new Camera.CameraInfo();
            int chosen = 0;
            for (int id = 0; id < count; id++) {
                Camera.getCameraInfo(id, info);
                if (info.facing == Camera.CameraInfo.CAMERA_FACING_BACK) {
                    chosen = id;
                    break;
                }
            }
            Camera.getCameraInfo(chosen, info);
            camera = Camera.open(chosen);
            Camera.Parameters parameters = camera.getParameters();
            var size = parameters.getSupportedPreviewSizes().stream()
                .filter(s -> s.width > 0 && s.height > 0 && (long) s.width * s.height <= MAX_PIXELS)
                .max(java.util.Comparator.comparingInt(s -> s.width * s.height))
                .orElseThrow(() -> new IllegalStateException("camera_preview_unavailable"));
            if (!parameters.getSupportedPreviewFormats().contains(ImageFormat.NV21)) {
                throw new IllegalStateException("camera_preview_format");
            }
            parameters.setPreviewSize(size.width, size.height);
            parameters.setPreviewFormat(ImageFormat.NV21);
            var focus = parameters.getSupportedFocusModes();
            if (focus != null && focus.contains(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE)) {
                parameters.setFocusMode(Camera.Parameters.FOCUS_MODE_CONTINUOUS_PICTURE);
            }
            camera.setParameters(parameters);
            camera.setDisplayOrientation(previewOrientation(info, rotation));
            camera.setPreviewDisplay(preview);
            camera.startPreview();
            frame(request, size.width, size.height);
        } catch (Exception unavailable) {
            release();
            runOnUiThread(() -> {
                if (generation.get() == request) status.setText("Camera unavailable. Use manual entry.");
            });
        }
    }

    private static int previewOrientation(Camera.CameraInfo info, int rotation) {
        int angle = switch (rotation) {
            case Surface.ROTATION_90 -> 90;
            case Surface.ROTATION_180 -> 180;
            case Surface.ROTATION_270 -> 270;
            default -> 0;
        };
        if (info.facing == Camera.CameraInfo.CAMERA_FACING_FRONT) return (720 - info.orientation - angle) % 360;
        return (360 + info.orientation - angle) % 360;
    }

    private void frame(int request, int width, int height) {
        if (camera == null || generation.get() != request) return;
        camera.setOneShotPreviewCallback((data, owner) -> {
            if (camera != owner || generation.get() != request) return;
            String decoded = null;
            if (data != null && data.length >= width * height) {
                try {
                    var source = new PlanarYUVLuminanceSource(data, width, height, 0, 0, width, height, false);
                    decoded = reader.decode(new BinaryBitmap(new HybridBinarizer(source))).getText();
                } catch (ReaderException ignored) {
                    // Continue preview until a valid device QR is present or the user exits.
                } finally {
                    reader.reset();
                }
            }
            if (DeviceAccessNative.validScan(decoded)) {
                String scan = decoded;
                release();
                runOnUiThread(() -> {
                    if (generation.get() != request || isFinishing()) return;
                    setResult(RESULT_OK, new Intent().putExtra(SCAN_RESULT, scan));
                    finish();
                });
            } else {
                capture.postDelayed(() -> frame(request, width, height), 125);
            }
        });
    }

    private void release() {
        if (camera == null) return;
        try { camera.setOneShotPreviewCallback(null); } catch (RuntimeException ignored) {}
        try { camera.stopPreview(); } catch (RuntimeException ignored) {}
        try { camera.release(); } catch (RuntimeException ignored) {} finally { camera = null; }
    }
}
