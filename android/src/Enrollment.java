package org.screenaxis.client.lab;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Bitmap;
import android.os.Handler;
import android.os.Looper;
import android.text.InputFilter;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.widget.EditText;
import android.widget.ImageView;

import org.json.JSONObject;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Locale;
import java.util.concurrent.ScheduledThreadPoolExecutor;
import java.util.concurrent.TimeUnit;

final class Enrollment {
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ScheduledThreadPoolExecutor worker = new ScheduledThreadPoolExecutor(1);
    private final Activity host;
    private final AlertDialog dialog;
    private final ImageView qr;
    private AlertDialog invitation;
    private final DeviceSettings settings;
    private final ServerCandidate endpoint;
    private final Runnable connected;
    private SiteConnection connection;
    private SiteConnection manager;
    private final boolean management;
    private final boolean switching;
    private ScreenTransfer transfer;
    private String words;
    private JSONObject ticket;
    private volatile boolean closed;

    Enrollment(Activity host, DeviceSettings settings, ServerCandidate endpoint, Runnable connected, boolean management) {
        this(host, settings, endpoint, connected, management, false);
    }

    Enrollment(Activity host, DeviceSettings settings, ServerCandidate endpoint, Runnable connected, boolean management, boolean switching) {
        this.switching = switching;
        this.management = management;
        this.host = host;
        this.settings = settings;
        this.endpoint = endpoint;
        this.connected = connected;
        worker.setExecuteExistingDelayedTasksAfterShutdownPolicy(false);
        qr = new ImageView(host);
        qr.setVisibility(View.GONE);
        qr.setContentDescription("QR");
        qr.setAdjustViewBounds(true);
        qr.setMaxHeight(Math.round(host.getResources().getDisplayMetrics().heightPixels * 0.34f));
        dialog = new AlertDialog.Builder(host)
            .setTitle(management ? R.string.personal : R.string.connect)
            .setMessage(R.string.connecting)
            .setView(qr)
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
        if (invitation != null) invitation.dismiss();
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
                if (transfer != null) {
                    try {
                        transfer.close();
                    } catch (Exception ignored) {}
                }
                worker.shutdown();
            }
        });
    }

    private void open() {
        try {
            JSONObject prior = settings.paired() ? settings.profile() : null;
            if (switching) {
                transfer = new ScreenTransfer(settings, endpoint, prior);
                connection = transfer.target;
                if (connection.serverId.equals(transfer.source.serverId)) {
                    failure(R.string.same_server);
                    return;
                }
                if (closed) return;
                ticket = connection.invoke("begin", new JSONObject().put("platform", "android"));
                transfer.request(ticket);
                ui.post(() -> {
                    if (closed) return;
                    dialog.setTitle(R.string.transfer);
                    dialog.setMessage(host.getString(R.string.transfer_request, transfer.source.name, connection.name, grouped()));
                });
                waitForSource();
                return;
            }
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
            showRequest();
        } catch (Exception error) {
            failure(error);
        }
    }

    private void waitForSource() {
        if (closed) return;
        worker.schedule(() -> {
            if (closed) return;
            try {
                transfer.check();
                showRequest();
            } catch (Exception error) {
                if (error instanceof SiteConnection.Failure && ((SiteConnection.Failure)error).reason.equals("switch_pending")) {
                    waitForSource();
                } else {
                    failure(error);
                }
            }
        }, 3, TimeUnit.SECONDS);
    }

    private void showRequest() throws Exception {
        String code = ticket.getString("code");
        Data.require(code.matches("[A-Z0-9]{3}-[A-Z0-9]{3}"));
        String message = host.getString(R.string.pending_qr, code, grouped());
        int side = Math.max(256, Math.min(640, qr.getMaxHeight()));
        int[] pixels = PairingQr.render(connection.serverId, ticket.getString("request_id"), code, connection.verification, side);
        Bitmap bitmap = Bitmap.createBitmap(pixels, side, side, Bitmap.Config.ARGB_8888);
        ui.post(() -> {
            if (!closed) {
                dialog.setTitle(connection.name);
                dialog.setMessage(message);
                qr.setImageBitmap(bitmap);
                qr.setVisibility(View.VISIBLE);
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setText(R.string.invite);
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
                dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> enterInvitation());
            }
        });
        poll();
    }

    private void enterInvitation() {
        EditText code = new EditText(host);
        code.setHint(R.string.invitation_hint);
        code.setSingleLine(true);
        code.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD | InputType.TYPE_TEXT_FLAG_CAP_CHARACTERS);
        code.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        code.setSaveEnabled(false);
        code.setFilters(new InputFilter[]{new InputFilter.LengthFilter(9)});
        int inset = Math.round(24 * host.getResources().getDisplayMetrics().density);
        invitation = new AlertDialog.Builder(host).setTitle(R.string.invite)
            .setMessage(host.getString(R.string.compare_invite, grouped()))
            .setNegativeButton(android.R.string.cancel, null)
            .setPositiveButton(R.string.confirm, null).create();
        invitation.setView(code, inset, 0, inset, 0);
        invitation.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        invitation.show();
        code.requestFocus();
        AlertDialog form = invitation;
        form.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(button -> {
            String text = code.getText().toString().toUpperCase(Locale.ROOT).replace("-", "").replace(" ", "");
            if (!text.matches("[A-HJ-NP-Z2-9]{6}")) {
                code.setError(host.getString(R.string.bad_invitation));
                return;
            }
            button.setEnabled(false);
            code.setEnabled(false);
            form.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
            form.setCancelable(false);
            form.setMessage(host.getString(R.string.connecting));
            worker.execute(() -> redeem(form, code, text.substring(0, 3) + "-" + text.substring(3)));
        });
    }

    private void redeem(AlertDialog form, EditText code, String value) {
        if (closed || ticket == null) return;
        try {
            JSONObject profile = connection.invoke("invitation", new JSONObject()
                .put("request_id", ticket.getString("request_id")).put("invitation", value));
            ticket = null;
            store(profile);
        } catch (Exception error) {
            if (error instanceof SiteConnection.Failure && ((SiteConnection.Failure) error).reason.equals("invalid_code")) {
                ui.post(() -> {
                    if (closed || !form.isShowing()) return;
                    form.setMessage(host.getString(R.string.compare_invite, grouped()));
                    form.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
                    form.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
                    form.setCancelable(true);
                    code.setEnabled(true);
                    code.setText("");
                    code.requestFocus();
                    code.setError(host.getString(R.string.bad_invitation));
                });
            } else {
                failure(error);
            }
        }
    }

    private void requestManagement(JSONObject prior) throws Exception {
        JSONObject screen = connection.invoke("status", new JSONObject());
        String identity = prior.getString("device_id");
        Data.require(identity.equals(screen.getString("device_id")));
        if (settings.canManage() && !screen.optBoolean("management_allowed")) {
            settings.setManager(null);
            DeviceKey.retireManager(prior.optBoolean("alternate"));
        }
        DeviceKey key = new DeviceKey(true, true, prior.optBoolean("alternate"));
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
        if (ticket.has("code")) {
            Data.require(ticket.getString("verification").equals(connection.verification)
                && ticket.getString("server_id").equals(connection.serverId));
            String code = ticket.getString("code");
            String message = host.getString(R.string.pending_qr, code, grouped()) + "\n" + words;
            int side = Math.max(256, Math.min(640, qr.getMaxHeight()));
            int[] pixels = PairingQr.render(connection.serverId, ticket.getString("request_id"), code, connection.verification, side);
            Bitmap bitmap = Bitmap.createBitmap(pixels, side, side, Bitmap.Config.ARGB_8888);
            ui.post(() -> {
                if (closed) return;
                dialog.setMessage(message);
                qr.setImageBitmap(bitmap);
                qr.setVisibility(View.VISIBLE);
            });
        } else {
            ui.post(() -> {
                if (!closed) dialog.setMessage(host.getString(R.string.compare_words, words));
            });
        }
        poll();
    }

    private String grouped() {
        return connection.verification.replaceAll("(.{4})(?!$)", "$1 ");
    }

    private void poll() {
        if (!closed) worker.schedule(() -> {
            if (closed || ticket == null) return;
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
            if (invitation != null) invitation.dismiss();
            qr.setVisibility(View.GONE);
            dialog.setTitle(connection.name);
            dialog.setMessage(management ? host.getString(R.string.accept_management, words) : host.getString(R.string.approved, grouped()));
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setText(management ? R.string.words_match : R.string.confirm);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(view -> {
                view.setEnabled(false);
                dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
                dialog.setMessage(host.getText(R.string.connecting));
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
            } else if (transfer != null) {
                transfer.check();
                JSONObject latest = connection.invoke("status", new JSONObject());
                Data.require(latest.getString("device_id").equals(profile.getString("device_id")));
                if (closed) return;
                if (!transfer.commit(settings, latest, new KioskExit(host))) {
                    ui.post(() -> android.widget.Toast.makeText(host, R.string.retire_manually, android.widget.Toast.LENGTH_LONG).show());
                }
            } else {
                settings.approve(profile, connection);
            }
            ui.post(() -> {
                if (closed) return;
                close();
                connected.run();
            });
        } catch (Exception error) {
            failure(switching ? R.string.transfer_failed : R.string.failure);
        }
    }

    private void failure(Exception error) {
        if (error instanceof SiteConnection.Failure) {
            SiteConnection.Failure response = (SiteConnection.Failure) error;
            if (switching && response.status != 429) {
                failure(R.string.transfer_failed);
                return;
            }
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
            if (invitation != null) invitation.dismiss();
            qr.setVisibility(View.GONE);
            dialog.setTitle(management ? R.string.personal : R.string.connect);
            dialog.setMessage(host.getText(message));
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
            dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setText(android.R.string.ok);
        });
    }
}
