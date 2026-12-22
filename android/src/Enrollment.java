package org.screenaxis.client.lab;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Handler;
import android.os.Looper;
import android.view.WindowManager;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

final class Enrollment {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    private final Activity host;
    private final AlertDialog dialog;
    private final DeviceSettings settings;
    private final ServerCandidate endpoint;
    private final Runnable connected;
    private SiteConnection connection;
    private SiteConnection manager;
    private final boolean management;
    private String words;
    private JSONObject ticket;
    private volatile boolean closed;

    Enrollment(Activity host, DeviceSettings settings, ServerCandidate endpoint, Runnable connected, boolean management) {
        this.management = management;
        this.host = host;
        this.settings = settings;
        this.endpoint = endpoint;
        this.connected = connected;
        worker.setExecuteExistingDelayedTasksAfterShutdownPolicy(false);
        dialog = new AlertDialog.Builder(host)
            .setTitle(management ? R.string.personal : R.string.connect)
            .setMessage(R.string.connecting)
            .setCancelable(false)
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(management ? R.string.words_match : R.string.confirm, null)
            .setOnDismissListener(view -> close()).create();
        dialog.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    }

    void start() {
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
        worker.execute(this::open);
    }

    void close() {
        if (closed) return;
        closed = true;
        dialog.dismiss();
        ui.removeCallbacksAndMessages(null);
        worker.execute(() -> {
            try {
                if (ticket != null && management) {
                    connection.invoke("cancel-management", new JSONObject().put("request_id", ticket.getString("request_id")));
                } else if (ticket != null) {
                    connection.invoke("cancel", new JSONObject().put("request_id", ticket.getString("request_id"))
                        .put("cancel_token", ticket.getString("cancel_token")));
                }
            } catch (Exception ignored) {
                ui.post(() -> {
                    if (!host.isDestroyed()) android.widget.Toast.makeText(host, R.string.cancel_failed, android.widget.Toast.LENGTH_LONG).show();
                });
            } finally {
                worker.shutdown();
            }
        });
    }

    private void open() {
        try {
            JSONObject prior = settings.paired() ? settings.profile() : null;
            connection = new SiteConnection(endpoint, prior);
            if (closed) return;
            if (management) {
                requestManagement(prior);
                return;
            }
            JSONObject status;
            try {
                status = connection.invoke("status", new JSONObject());
            } catch (SiteConnection.Failure error) {
                if (prior != null || error.status != 403 || !error.reason.equals("request_closed")) throw error;
                status = null;
            }
            if (status != null) {
                if (status.optBoolean("pending")) {
                    failure(R.string.pending);
                } else if (prior == null) {
                    confirm(status);
                } else {
                    Data.require(status.getString("device_id").equals(prior.getString("device_id")));
                    store(status);
                }
                return;
            }
            ticket = connection.invoke("begin", new JSONObject().put("platform", "android"));
            String code = ticket.getString("code");
            Data.require(code.matches("[A-Z0-9]{3}-[A-Z0-9]{3}"));
            String message = host.getString(R.string.compare, code, grouped());
            ui.post(() -> {
                if (!closed) {
                    dialog.setTitle(connection.name);
                    dialog.setMessage(message);
                }
            });
            poll();
        } catch (Exception error) {
            failure(error);
        }
    }

    private void requestManagement(JSONObject prior) throws Exception {
        JSONObject screen = connection.invoke("status", new JSONObject());
        String identity = prior.getString("device_id");
        Data.require(identity.equals(screen.getString("device_id")));
        if (settings.canManage() && !screen.optBoolean("management_allowed")) {
            settings.setManager(null);
            DeviceKey.retireManager();
        }
        DeviceKey key = new DeviceKey(true, true);
        manager = new SiteConnection(endpoint, prior, key);
        if (screen.optBoolean("management_allowed")) {
            JSONObject existing = manager.invoke("status", new JSONObject());
            Data.require(settings.sameManager(existing.getString("device_id")));
            store(existing);
            return;
        }
        String publicKey = Base64.getEncoder().encodeToString(key.publicKey);
        String agreement = "screenaxis-management-v1\n" + connection.serverId + "\n" + identity + "\n" + publicKey;
        String proof = key.sign(agreement.getBytes(StandardCharsets.US_ASCII), new byte[0]);
        ticket = connection.invoke("request-management", new JSONObject().put("public_key", publicKey).put("proof", proof));
        words = ticket.getString("words");
        Data.require(words.matches("[\\p{L}]{1,30}( [\\p{L}]{1,30}){4}"));
        ui.post(() -> {
            if (!closed) dialog.setMessage(host.getString(R.string.compare_words, words));
        });
        poll();
    }

    private String grouped() {
        return connection.verification.replaceAll("(.{4})(?!$)", "$1 ");
    }

    private void poll() {
        if (!closed) worker.schedule(() -> {
            try {
                JSONObject status = (management ? manager : connection).invoke("status", new JSONObject());
                if (status.optBoolean("pending")) {
                    poll();
                } else {
                    ticket = null;
                    confirm(status);
                }
            } catch (Exception error) {
                failure(error);
            }
        }, 3, TimeUnit.SECONDS);
    }

    private void confirm(JSONObject profile) {
        ui.post(() -> {
            if (closed) return;
            dialog.setTitle(connection.name);
            dialog.setMessage(management ? host.getString(R.string.accept_management, words) : host.getString(R.string.approved, grouped()));
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
                view.setEnabled(false);
                worker.execute(() -> store(profile));
            });
        });
    }

    private void store(JSONObject profile) {
        try {
            if (closed) return;
            if (management) {
                Data.require("management".equals(profile.getString("mode"))
                    && profile.getString("server_id").equals(connection.serverId)
                    && profile.getString("parent_device_id").equals(settings.profile().getString("device_id"))
                    && profile.getString("device_id").matches("[a-f0-9]{32}"));
                settings.setManager(profile.getString("device_id"));
            } else {
                settings.approve(profile, connection);
            }
            ui.post(() -> {
                if (closed) return;
                close();
                connected.run();
            });
        } catch (Exception error) {
            failure(R.string.failure);
        }
    }

    private void failure(Exception error) {
        if (error instanceof SiteConnection.Failure) {
            SiteConnection.Failure response = (SiteConnection.Failure) error;
            if (response.status == 429 || response.reason.equals("rate_limited")) {
                failure(R.string.limited);
                return;
            }
            if (response.status == 403 && response.reason.equals("revoked_device")) {
                if (settings.paired() && (!management || manager == null)) settings.revoke();
                failure(management && manager != null ? R.string.denied : R.string.revoked);
                return;
            }
            if (response.reason.equals("request_closed")) {
                failure(R.string.expired);
                return;
            }
        }
        failure(error instanceof SecurityException || error instanceof javax.net.ssl.SSLException
            ? R.string.trust_error : R.string.unreachable);
    }

    private void failure(int message) {
        ui.post(() -> {
            if (closed) return;
            dialog.setTitle(management ? R.string.personal : R.string.connect);
            dialog.setMessage(host.getText(message));
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setText(android.R.string.ok);
        });
    }
}
