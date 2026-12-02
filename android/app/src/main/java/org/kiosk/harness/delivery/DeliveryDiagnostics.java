package org.kiosk.harness.delivery;

import android.app.ActivityManager;
import android.app.Application;
import android.app.ApplicationExitInfo;
import android.content.Context;
import android.os.SystemClock;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import org.json.JSONArray;
import org.json.JSONObject;
import org.kiosk.harness.core.LocalView;

/** Fixed events only. There is no generic text, tag, exception or log attachment API. */
public final class DeliveryDiagnostics {
    public enum Event {
        PROCESS_START("lifecycle", "info"), PREVIOUS_PROCESS_EXIT("lifecycle", "error"),
        UNCAUGHT_EXCEPTION("lifecycle", "critical"), MODE_SELECTED("lifecycle", "info"),
        ADMIN_OPENED("lifecycle", "info"), SYNC_FAILED("delivery", "warning"),
        ROUTE_RECOVERED("delivery", "info"), PACKAGE_ACTIVATED("delivery", "info"),
        NAVIGATION_FAILED("webview", "warning"), HTTP_FAILED("webview", "warning"),
        TLS_REFUSED("webview", "error"), RENDERER_GONE("webview", "error");

        final String component, code, level;
        Event(String component, String level) {
            this.component = "android_" + component;
            this.code = name().toLowerCase(java.util.Locale.ROOT);
            this.level = level;
        }
    }

    public enum Reason {
        DISPLAY, ADMIN, MAINTENANCE, KIOSK, TV, CRASH, NATIVE_CRASH, ANR, LOW_MEMORY,
        NETWORK, RENDERER_CRASH, RENDERER_KILLED;
        final String code = name().toLowerCase(java.util.Locale.ROOT);
    }

    private static final String SESSION = UUID.randomUUID().toString();
    private static final AtomicLong SEQUENCE = new AtomicLong();
    private static final String EXIT_MARKER = "KioskDiag1:";
    private static final AtomicBoolean UPLOAD_ACTIVE = new AtomicBoolean();
    private static final ThreadPoolExecutor RECORDS = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(64), new ThreadPoolExecutor.DiscardPolicy());
    private static final java.util.concurrent.Executor UPLOADS = Executors.newSingleThreadExecutor();
    private static long nextUpload;
    private static String startedBinding;
    private static volatile String eventBinding;
    private static volatile String version = "unknown";

    private DeliveryDiagnostics() { }

    public static void initialize(Context context) {
        try {
            long code = context.getPackageManager().getPackageInfo(context.getPackageName(), 0).getLongVersionCode();
            if (code > 0 && code <= 999_999_999) version = Long.toString(code);
        } catch (Exception ignored) { }
        Context app = context.getApplicationContext();
        RECORDS.execute(() -> {
            try {
                String binding = binding(app);
                if (binding != null) {
                    eventBinding = binding;
                    start(app, binding, queue(app), System.currentTimeMillis() / 1000);
                }
            } catch (Exception | LinkageError ignored) { }
        });
    }

    public static void record(Context context, Event event, Reason reason) {
        Context app = context.getApplicationContext();
        String scope = eventBinding;
        long now = System.currentTimeMillis() / 1000;
        if (scope != null) RECORDS.execute(() -> recordNow(app, scope, event, reason, now));
    }

    public static void recordUncaught(Context context) {
        String scope = eventBinding;
        if (scope != null) recordNow(context, scope, Event.UNCAUGHT_EXCEPTION, Reason.CRASH,
                System.currentTimeMillis() / 1000);
    }

    public static Reason process(Context context) {
        String process = Application.getProcessName();
        String name = context.getPackageName();
        if ((name + ":admin").equals(process)) return Reason.ADMIN;
        if ((name + ":maintenance").equals(process)) return Reason.MAINTENANCE;
        return Reason.DISPLAY;
    }

    static String binding(DeliveryProtocol.Bootstrap anchor, JSONObject state) throws Exception {
        if (anchor == null || !state.has("credential")) return null;
        var binding = new JSONArray().put(anchor.origin()).put(anchor.group()).put(anchor.server())
                .put(anchor.keyId()).put(state.getString("device")).put(state.getString("request"));
        return LocalView.digest(binding.toString().getBytes(StandardCharsets.UTF_8));
    }

    static void setEnrollment(DeliveryProtocol.Bootstrap anchor, JSONObject state) {
        try { eventBinding = binding(anchor, state); }
        catch (Exception ignored) { eventBinding = null; }
    }

    private static String binding(Context context) throws Exception {
        File stateFile = new File(context.getNoBackupFilesDir(), "delivery-v1.enc");
        if (!stateFile.isFile() && !new File(stateFile.getPath() + ".bak").isFile()) return null;
        var saved = new PrivateDeliveryState(context).read();
        if (!saved.has("credential")) return null;
        var anchor = DeliveryProtocol.bootstrap(saved.getString("bootstrap").getBytes(StandardCharsets.UTF_8),
                saved.getLong("confirmed_at"));
        return binding(anchor, saved);
    }

    private static DiagnosticQueue queue(Context context) {
        return new DiagnosticQueue(new File(context.getNoBackupFilesDir(), "diagnostics-v1").toPath());
    }

    private static void recordNow(Context context, String expected, Event event, Reason reason, long now) {
        try {
            String binding = binding(context);
            if (!expected.equals(binding)) return;
            var queue = queue(context);
            if (event != Event.UNCAUGHT_EXCEPTION) start(context, binding, queue, now);
            queue.add(binding, project(event, reason, now, SESSION, SEQUENCE.getAndIncrement(), version), 0, now);
        } catch (Exception | LinkageError ignored) { /* Diagnostics do not affect playback or exception handling. */ }
    }

    static JSONObject project(Event event, Reason reason, long now, String session, long sequence,
                              String version) throws Exception {
        var result = new JSONObject().put("id", UUID.randomUUID().toString()).put("occurred_at", Math.max(0, now))
                .put("session_id", session).put("seq", sequence).put("component", event.component)
                .put("code", event.code).put("level", event.level).put("version", version);
        if (reason != null) result.put("reason", reason.code);
        return result;
    }

    private static synchronized void start(Context context, String binding, DiagnosticQueue queue, long now)
            throws Exception {
        if (binding.equals(startedBinding)) return;
        queue.add(binding, project(Event.PROCESS_START, process(context), now, SESSION,
                SEQUENCE.getAndIncrement(), version), 0, now);
        startedBinding = binding;
        try {
            var activity = context.getSystemService(ActivityManager.class);
            if (activity == null) return;
            byte[] prefix = (EXIT_MARKER + binding + ":").getBytes(StandardCharsets.US_ASCII);
            activity.setProcessStateSummary((EXIT_MARKER + binding + ":" + SESSION).getBytes(StandardCharsets.US_ASCII));
            if (process(context) != Reason.DISPLAY) return;
            var exits = new ArrayList<>(activity.getHistoricalProcessExitReasons(null, 0, 16));
            exits.sort(Comparator.comparingLong(ApplicationExitInfo::getTimestamp));
            for (var exit : exits) {
                byte[] summary = exit.getProcessStateSummary();
                Reason reason = exitReason(exit.getReason());
                if (reason == null || summary == null || summary.length != prefix.length + 36
                        || !Arrays.equals(prefix, Arrays.copyOf(summary, prefix.length))) continue;
                String prior = new String(summary, prefix.length, 36, StandardCharsets.US_ASCII);
                if (!uuid(prior)) continue;
                queue.add(binding, project(Event.PREVIOUS_PROCESS_EXIT, reason, exit.getTimestamp() / 1000, prior,
                        Integer.MAX_VALUE, version), exit.getTimestamp(), now);
            }
        } catch (Exception ignored) { /* Exit records are best effort and traces are never read. */ }
    }

    private static Reason exitReason(int reason) {
        return switch (reason) {
            case ApplicationExitInfo.REASON_CRASH -> Reason.CRASH;
            case ApplicationExitInfo.REASON_CRASH_NATIVE -> Reason.NATIVE_CRASH;
            case ApplicationExitInfo.REASON_ANR -> Reason.ANR;
            case ApplicationExitInfo.REASON_LOW_MEMORY -> Reason.LOW_MEMORY;
            default -> null;
        };
    }

    private static boolean uuid(String value) {
        return value.matches("[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}");
    }

    static boolean safeEvent(JSONObject event) {
        var keys = Set.of("id", "occurred_at", "session_id", "seq", "component", "code", "level", "version");
        if (!keys.stream().allMatch(event::has) || event.length() != keys.size() + (event.has("reason") ? 1 : 0)
                || !(event.opt("id") instanceof String id) || !uuid(id)
                || !(event.opt("session_id") instanceof String session) || !uuid(session)
                || !(event.opt("version") instanceof String revision) || !revision.matches("unknown|[0-9]{1,9}")
                || !nonnegative(event.opt("occurred_at"), 253_402_300_799L)
                || !nonnegative(event.opt("seq"), Integer.MAX_VALUE)) return false;
        String reason = event.optString("reason");
        return Arrays.stream(Event.values()).anyMatch(value -> value.code.equals(event.opt("code"))
                && value.component.equals(event.opt("component")) && value.level.equals(event.opt("level")))
                && (!event.has("reason") || Arrays.stream(Reason.values()).anyMatch(value -> value.code.equals(reason)));
    }

    private static boolean nonnegative(Object value, long maximum) {
        if (!(value instanceof Integer || value instanceof Long)) return false;
        long number = ((Number) value).longValue();
        return 0 <= number && number <= maximum;
    }

    static synchronized void scheduleUpload(Context context, String binding, NativeTransport wire,
                                            String bearer, NativeTransport.PeerPin pin) {
        long elapsed = SystemClock.elapsedRealtime();
        if (elapsed < nextUpload || !UPLOAD_ACTIVE.compareAndSet(false, true)) return;
        nextUpload = elapsed + 30_000;
        UPLOADS.execute(() -> {
            try {
                if (!binding.equals(binding(context))) return;
                var queue = queue(context);
                long now = System.currentTimeMillis() / 1000;
                start(context, binding, queue, now);
                var batch = queue.batch(binding, now);
                if (batch.length() == 0 || !binding.equals(binding(context))) return;
                byte[] payload = new JSONObject().put("events", batch).toString().getBytes(StandardCharsets.UTF_8);
                var response = wire.diagnosticCall(bearer, payload, pin);
                if (response.status() == 200) queue.acknowledge(binding, batch,
                        new JSONObject(new String(response.body(), StandardCharsets.UTF_8)), now);
            } catch (Exception | LinkageError ignored) { /* Preserve the queue for the next verified delivery sync. */ }
            finally { UPLOAD_ACTIVE.set(false); }
        });
    }
}
