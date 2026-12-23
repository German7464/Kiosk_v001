package org.screenaxis.client.lab;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

final class SoftwareUpdate {
    private static final long MIB = 1024 * 1024;
    private static final AtomicBoolean ACTIVE = new AtomicBoolean();
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Context context;
    private final SharedPreferences store;
    private volatile boolean checking;

    SoftwareUpdate(Context context) {
        this.context = context.getApplicationContext();
        store = context.getSharedPreferences("software", Context.MODE_PRIVATE);
    }

    void close() {
        if (!worker.shutdownNow().isEmpty() && checking) ACTIVE.set(false);
    }

    void heartbeat(JSONObject profile, String pages, boolean rendered, boolean advertised) {
        if (!advertised && !store.contains("id")) return;
        if (worker.isShutdown() || !ACTIVE.compareAndSet(false, true)) return;
        checking = true;
        try {
            worker.execute(() -> {
                try {
                    check(profile, pages, rendered, advertised);
                } catch (Exception unavailable) {
                } finally {
                    checking = false;
                    ACTIVE.set(false);
                }
            });
        } catch (java.util.concurrent.RejectedExecutionException error) {
            checking = false;
            ACTIVE.set(false);
        }
    }

    private boolean matches(JSONObject profile) throws Exception {
        return profile.getString("device_id").equals(store.getString("device", ""))
            && profile.getString("server_id").equals(store.getString("site", ""));
    }

    private JSONObject software(SiteConnection connection, String pages, JSONObject report) throws Exception {
        return connection.invoke("software", new JSONObject().put("version", AndroidRelease.version(context))
            .put("pages", pages).put("report", report == null ? JSONObject.NULL : report));
    }

    private JSONObject report(String state, String reason, long received) throws Exception {
        return new JSONObject().put("id", store.getString("id", "")).put("state", state)
            .put("received", received).put("reason", reason);
    }

    private void clear() {
        String id = store.getString("id", "");
        if (id.matches("[0-9a-f]{32}")) new File(context.getNoBackupFilesDir(), id + ".apk").delete();
        store.edit().clear().commit();
    }

    private void check(JSONObject profile, String pages, boolean rendered, boolean advertised) throws Exception {
        if (!matches(profile)) clear();
        boolean installed = "approval".equals(state()) && AndroidRelease.version(context).equals(version());
        if (!advertised && !installed) {
            clear();
            return;
        }
        DeviceSettings settings = new DeviceSettings(context);
        SiteConnection connection = new SiteConnection(settings.pendingServer(), profile);
        String server = profile.getString("server_version");
        if (installed) {
            if (!rendered) return;
            AndroidRelease release = new AndroidRelease(context, new JSONObject(store.getString("offer", "")), pages, server);
            if (!release.installed(context)) {
                fail("launch_mismatch");
                return;
            }
            try {
                JSONObject receipt = software(connection, pages, report("launched", "", release.size));
                if (!receipt.optBoolean("accepted") && receipt.length() > 0) return;
            } catch (SiteConnection.Failure error) {
                if (error.status != 400 && error.status != 409) throw error;
            }
            clear();
            return;
        }
        if (store.contains("error")) {
            JSONObject report = report("error", store.getString("error", "install_failed"), 0);
            try {
                software(connection, pages, report);
            } catch (SiteConnection.Failure error) {
                if (error.status != 400 && error.status != 409) throw error;
            }
            store.edit().remove("error").commit();
        }
        JSONObject offer = software(connection, pages, null);
        if (offer.length() == 0) {
            if ("approval".equals(state())) store.edit().putString("state", "paused").commit();
            return;
        }
        String id = offer.getString("id");
        Data.require(id.matches("[a-f0-9]{32}"));
        if (!id.equals(store.getString("id", ""))) clear();
        Data.require(store.edit().putString("device", profile.getString("device_id")).putString("site", profile.getString("server_id"))
            .putString("id", id).putString("pages", pages).putString("offer", offer.toString()).commit());
        try {
            AndroidRelease release = new AndroidRelease(context, offer, pages, server);
            Data.require(release.build > AndroidRelease.current(context).getLongVersionCode());
            Data.require(store.edit().putString("version", release.version).commit());
            if (!"approval".equals(state()) || release.apk.length() != release.size) {
                download(connection, pages, release);
                if (Thread.currentThread().isInterrupted()) return;
                release.verify(context);
                if (Thread.currentThread().isInterrupted()) return;
                Data.require(store.edit().putString("state", "approval").commit());
            }
            software(connection, pages, report("approval", "", release.size));
        } catch (IOException | InterruptedException unavailable) {
            if ("low_space".equals(unavailable.getMessage())) fail("low_space");
        } catch (Exception error) {
            fail("invalid_package");
        }
        if (store.contains("error")) {
            software(connection, pages, report("error", store.getString("error", "invalid_package"), 0));
            store.edit().remove("error").commit();
        }
    }

    private void download(SiteConnection connection, String pages, AndroidRelease release) throws Exception {
        File apk = release.apk;
        if (apk.length() > release.size) Data.require(apk.delete());
        long position = apk.length();
        if (context.getNoBackupFilesDir().getUsableSpace() < 3 * release.size - position + 64 * MIB) {
            throw new IOException("low_space");
        }
        software(connection, pages, report("downloading", "", position));
        store.edit().putString("state", "downloading").putInt("percent", (int)(position * 100 / release.size)).apply();
        try (FileOutputStream stream = new FileOutputStream(apk, true)) {
            while (position < release.size) {
                if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                int length = (int)Math.min(MIB / 2, release.size - position);
                byte[] chunk = connection.softwareChunk(release.id, position, length);
                if (Thread.currentThread().isInterrupted()) throw new InterruptedException();
                try {
                    stream.write(chunk);
                    stream.getFD().sync();
                } catch (IOException storage) {
                    throw new IOException("low_space", storage);
                }
                position += length;
                store.edit().putInt("percent", (int)(position * 100 / release.size)).apply();
                if (position < release.size) software(connection, pages, report("downloading", "", position));
            }
        }
    }

    private void fail(String reason) {
        String id = store.getString("id", "");
        if (id.matches("[0-9a-f]{32}")) new File(context.getNoBackupFilesDir(), id + ".apk").delete();
        store.edit().putString("state", "error").putString("reason", reason).putString("error", reason).commit();
    }

    private String state() {
        return store.getString("state", "");
    }

    String version() {
        return store.getString("version", "");
    }

    boolean canInstall() {
        return state().equals("approval") && !version().equals(running());
    }

    private String running() {
        try {
            return AndroidRelease.version(context);
        } catch (Exception error) {
            return "";
        }
    }

    String label(DeviceSettings settings) {
        try {
            if (!settings.paired() || !matches(settings.profile())) return null;
            if (state().equals("downloading")) return context.getString(R.string.update_loading, store.getInt("percent", 0));
            if (state().equals("paused")) return context.getString(R.string.update_paused);
            if (state().equals("error")) {
                String reason = store.getString("reason", "");
                return context.getString("low_space".equals(reason) ? R.string.update_space
                    : "permission_denied".equals(reason) ? R.string.update_denied : R.string.update_error);
            }
            if (canInstall()) return context.getString(R.string.update_install, version());
        } catch (Exception ignored) {}
        return null;
    }

    void permissionDenied() {
        if (canInstall()) store.edit().putString("state", "error").putString("reason", "permission_denied")
            .putString("error", "permission_denied").commit();
    }

    void install(DeviceSettings settings, Runnable failed) {
        worker.execute(() -> {
            try {
                JSONObject profile = settings.profile();
                Data.require(matches(profile) && canInstall());
                SiteConnection connection = new SiteConnection(settings.pendingServer(), profile);
                String pages = store.getString("pages", "");
                JSONObject offer = software(connection, pages, null);
                if (!offer.optString("id").equals(store.getString("id", ""))) {
                    store.edit().putString("state", "paused").commit();
                    throw new IOException();
                }
                AndroidRelease release = new AndroidRelease(context, offer, pages, profile.getString("server_version"));
                release.verify(context);
                if (!Thread.currentThread().isInterrupted() && matches(settings.profile())) {
                    InstallResult.submit(context, release);
                    return;
                }
            } catch (IOException unavailable) {
            } catch (Exception error) {
                fail("install_failed");
            }
            failed.run();
        });
    }
}
