package org.kiosk.harness.update;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.AtomicFile;

import org.json.JSONObject;
import org.kiosk.harness.binding.ResumableCapture;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.DeliveryClient;
import org.kiosk.harness.delivery.DeliveryJson;

import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Base64;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.locks.ReentrantLock;

import static org.kiosk.harness.update.SoftwareUpdateInstaller.Phase;

/** Device-approved software rollout. Publication transport, cache and receipts stay independent. */
public final class SoftwareUpdateClient {
    private static final String API = "/api/updates/device/";
    private static final String CONFIG = "software-update.json";
    // Only StoredHarnessActivity in the app process owns this coordinator.
    // Two instances share this lock and the one in-memory launch approval.
    private static final ReentrantLock CONTROL = new ReentrantLock();
    private static Approval authorized;
    private static final String PROCESS = UUID.randomUUID().toString();
    private static final int CORE_API = 1;
    private static final int DATA_SCHEMA = 1;
    private static final long FREE_MARGIN = 32L * 1024 * 1024;
    private static final OutputStream DISCARD = new OutputStream() {
        @Override public void write(int ignored) {}
        @Override public void write(byte[] ignored, int offset, int length) {}
    };
    private static final Set<String> OFFERED = Set.of("queued", "downloading", "ready");

    public enum Action { NONE, INSTALL, CONSENT }
    public record View(String text, String version, Action action) {}
    public record Approval(String releaseId, long now, long deadline) {}
    private record Offer(String operation, SoftwareRelease release, String state) {}
    private record Attempt(String operation, String release, String marker, String process, String report) {
        Attempt report(String value) { return new Attempt(operation, release, marker, process, value); }
    }

    private final Context app;
    private final DeliveryClient.SoftwareAccess access;
    private final SoftwareUpdateInstaller installer;
    private final byte[] developer;
    private final AtomicFile journal;
    private Offer ready;
    private volatile View current = new View("Checking software update policy…", "", Action.NONE);

    private SoftwareUpdateClient(Context context, DeliveryClient.SoftwareAccess access,
                                 byte[] developer) throws Exception {
        this.app = context.getApplicationContext();
        this.access = access;
        this.developer = developer;
        installer = new SoftwareUpdateInstaller(app);
        journal = new AtomicFile(new File(installer.cacheDirectory(), "rollout"));
    }

    /** The signed APK supplies the optional public, independently provisioned configuration. */
    public static SoftwareUpdateClient load(Context context, DeliveryClient delivery) throws Exception {
        byte[] raw;
        try (InputStream source = context.getAssets().open(CONFIG)) {
            raw = LocalView.readBounded(source, 16384);
        } catch (FileNotFoundException disabled) {
            return null;
        }
        var config = DeliveryJson.object(DeliveryJson.parse(raw, 16384));
        DeliveryJson.keys(config, "schema", "origin", "group", "ca", "tls_spki_sha256", "release_spki");
        require(DeliveryJson.integer(config.get("schema")) == 1, "software_config_invalid");
        String group = DeliveryJson.string(config.get("group"));
        require(!group.isEmpty() && group.length() <= 128, "software_config_invalid");
        byte[] developer = decode(config.get("release_spki"), 4096);
        var access = delivery.softwareAccess(group, DeliveryJson.string(config.get("origin")),
                DeliveryJson.string(config.get("ca")), hash(config.get("tls_spki_sha256")));
        return new SoftwareUpdateClient(context, access, developer);
    }

    public View view() { return current; }

    /** A periodic, background check. An absent offer never changes the rendered publication. */
    public void check(String renderedMarker) throws Exception {
        managed(() -> {
            checkOffer(renderedMarker);
            return null;
        });
    }

    private void checkOffer(String renderedMarker) throws Exception {
        var local = installer.status();
        Attempt attempt = readAttempt();
        if (attempt != null) {
            reconcile(attempt, local, renderedMarker);
            return;
        }
        Offer offer = fetch(local);
        if (offer == null) {
            ready = null;
            current = new View("No software update available in the current window.", "", Action.NONE);
            return;
        }
        if ("queued".equals(offer.state)) report(offer.operation, "downloading", null, null);
        current = new View("Verifying the software package…", offer.release.version, Action.NONE);
        try {
            if (local.phase() != Phase.READY || !local.releaseId().equals(offer.release.id)) {
                File apk = download(offer);
                // The old attempt, if any, was reported terminal before polling a
                // new offer. Staging again still cannot launch an installation.
                var staged = installer.prepare(offer.release, apk, access.now(), true);
                require(staged.phase() == Phase.READY, "update_native_stage_unavailable");
            }
        } catch (SoftwareUpdateInstaller.Refused refusal) {
            report(offer.operation, "failed", null, refusal.code);
            throw refusal;
        } catch (IntegrityError refusal) {
            report(offer.operation, "failed", null, refusal.getMessage());
            throw refusal;
        }
        if (!"ready".equals(offer.state)) report(offer.operation, "ready", null, null);
        ready = offer;
        current = new View("Verified software update. Android will request system approval.",
                offer.release.version, Action.INSTALL);
    }

    public boolean installationSourceAllowed() {
        return app.getPackageManager().canRequestPackageInstalls();
    }

    public void showInstallationSourceSettings(Activity foreground) {
        Intent settings = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:" + app.getPackageName()));
        foreground.startActivity(settings);
    }

    /** Call on the update worker only after the user chose to install this exact release. */
    public Approval authorize(String version, String renderedMarker) throws Exception {
        return managed(() -> authorizeOffer(version, renderedMarker));
    }

    private Approval authorizeOffer(String version, String renderedMarker) throws Exception {
        require(renderedMarker != null && !renderedMarker.isEmpty(), "update_retained_display_unverified");
        require(installationSourceAllowed(), "update_install_source_permission_required");
        require(ready != null && ready.release.version.equals(version) && readAttempt() == null,
                "update_offer_changed");
        var local = installer.status();
        Offer offer = fetch(local);
        require(offer != null && offer.operation.equals(ready.operation)
                && offer.release.id.equals(ready.release.id) && "ready".equals(offer.state)
                && local.phase() == Phase.READY && local.releaseId().equals(offer.release.id),
                "update_offer_changed");
        var attempt = new Attempt(offer.operation, offer.release.id, renderedMarker, PROCESS, "none");
        writeAttempt(attempt);
        require(report(offer.operation, "installing", null, null), "update_new_authorization_required");
        writeAttempt(attempt.report("installing"));
        var result = new Approval(offer.release.id, access.now(), SystemClock.elapsedRealtime() + 15000);
        authorized = result;
        return result;
    }

    /** The platform review is reachable only after the matching operation entered installing. */
    public Approval approveSystemReview() throws Exception {
        return managed(this::authorizeSystemReview);
    }

    private Approval authorizeSystemReview() throws Exception {
        Attempt attempt = readAttempt();
        var status = installer.status();
        require(attempt != null && status.phase() == Phase.USER_ACTION_REQUIRED
                && status.releaseId().equals(attempt.release), "update_confirmation_unavailable");
        Approval result = new Approval(attempt.release, access.now(), SystemClock.elapsedRealtime() + 15000);
        authorized = result;
        return result;
    }

    /** Only the focused Activity handles the locally requested Android confirmation. */
    public void launch(Activity foreground, Approval approval) throws Exception {
        managed(() -> {
            require(authorized != null && authorized == approval
                    && SystemClock.elapsedRealtime() < approval.deadline, "update_authorization_lost");
            authorized = null;
            installer.requestInstall(foreground, approval.releaseId, approval.now);
            return null;
        });
    }

    public void cancelSystemReview(Activity foreground) throws Exception {
        managed(() -> {
            Attempt attempt = readAttempt();
            require(attempt != null, "update_confirmation_unavailable");
            authorized = null;
            installer.cancel(foreground, attempt.release);
            return null;
        });
    }

    private void reconcile(Attempt attempt, SoftwareUpdateInstaller.Status local, String marker) throws Exception {
        require(attempt.release.equals(local.releaseId()), "update_operation_changed");
        switch (local.phase()) {
            case READY -> {
                if (authorized != null && SystemClock.elapsedRealtime() < authorized.deadline) return;
                // The server response or process was lost before local commit. Never
                // recreate install authority from an idempotent installing response.
                fail(attempt, "update_authorization_lost");
            }
            case COMMIT_REQUESTED ->
                    current = new View("Android is preparing system confirmation.", "", Action.NONE);
            case USER_ACTION_REQUIRED, REVIEW_SHOWN -> {
                if (!"pending_user".equals(attempt.report)) {
                    report(attempt.operation, "pending_user", null, null);
                    writeAttempt(attempt.report("pending_user"));
                }
                current = new View("Android system confirmation is required.", "",
                        local.phase() == Phase.USER_ACTION_REQUIRED ? Action.CONSENT : Action.NONE);
            }
            case INSTALLED_UNVERIFIED, VERIFIED -> {
                require(installer.installedVersionMatches(attempt.release), "update_installed_identity_changed");
                if (!"installed".equals(attempt.report)) {
                    report(attempt.operation, "installed", null, null);
                    writeAttempt(attempt.report("installed"));
                }
                if (PROCESS.equals(attempt.process) || !attempt.marker.equals(marker)) {
                    current = new View("Software installed. Waiting for the retained display to render.", "",
                            Action.NONE);
                    return;
                }
                JSONObject proof = new JSONObject().put("installed", identity())
                        .put("runtime_healthy", true).put("data_preserved", true);
                installer.confirmRuntimeHealthy(attempt.release);
                report(attempt.operation, "healthy", proof, null);
                journal.delete();
                ready = null;
                current = new View("Update verified after restart with the retained display.", "", Action.NONE);
            }
            case ABORTED -> fail(attempt, "update_android_install_aborted");
            case FAILED -> fail(attempt, "update_android_install_failed");
            case INTERRUPTED -> fail(attempt, "update_android_install_interrupted");
            case RECOVERY_REQUIRED -> fail(attempt, "update_android_recovery_required");
            default -> throw new IOException("update_operation_changed");
        }
    }

    private void fail(Attempt attempt, String reason) throws Exception {
        report(attempt.operation, "failed", null, reason);
        journal.delete();
        ready = null;
        current = new View("Software update stopped: " + reason, "", Action.NONE);
    }

    private Offer fetch(SoftwareUpdateInstaller.Status local) throws Exception {
        Map<String, Object> response = post(API + "offer", identity());
        Object candidate = response.get("offer");
        if (candidate == null) {
            DeliveryJson.keys(response, "version", "offer");
            return null;
        }
        DeliveryJson.keys(response, "version", "offer", "catalog", "signature");
        var offer = DeliveryJson.object(candidate);
        DeliveryJson.keys(offer, "operation_id", "release_id", "sequence", "target", "metadata", "state");
        String operation = hash(offer.get("operation_id"));
        String releaseId = hash(offer.get("release_id"));
        String state = DeliveryJson.string(offer.get("state"));
        JSONObject installed = identity();
        byte[] catalog = decode(response.get("catalog"), 32768);
        SoftwareRelease release = SoftwareRelease.verify(catalog, decode(response.get("signature"), 384),
                developer, new SoftwareRelease.Installed(installed.getString("application_id"),
                        installed.getLong("version_code"), installed.getString("apk_signer"),
                        Build.VERSION.SDK_INT, CORE_API, DATA_SCHEMA),
                access.now(), local.sequence(), local.releaseId());
        var signed = DeliveryJson.object(DeliveryJson.parse(catalog, 32768));
        var target = DeliveryJson.object(signed.get("targets")).get("android");
        require("android".equals(offer.get("target")) && OFFERED.contains(state)
                && releaseId.equals(release.id) && DeliveryJson.integer(offer.get("sequence")) == release.sequence
                && target.equals(offer.get("metadata")), "update_offer_mismatch");
        return new Offer(operation, release, state);
    }

    private JSONObject identity() throws Exception {
        PackageInfo info = app.getPackageManager().getPackageInfo(app.getPackageName(),
                PackageManager.GET_SIGNING_CERTIFICATES);
        require(info.signingInfo != null && !info.signingInfo.hasMultipleSigners(),
                "update_installed_identity_invalid");
        var signers = info.signingInfo.getApkContentsSigners();
        require(signers != null && signers.length == 1 && info.versionName != null,
                "update_installed_identity_invalid");
        return new JSONObject().put("target", "android").put("version", info.versionName)
                .put("core_api", CORE_API).put("data_schema", DATA_SCHEMA)
                .put("application_id", info.packageName).put("version_code", info.getLongVersionCode())
                .put("apk_signer", LocalView.digest(signers[0].toByteArray())).put("sdk", Build.VERSION.SDK_INT);
    }

    private boolean report(String operation, String state, JSONObject proof, String reason) throws Exception {
        var response = post(API + "report/" + operation, new JSONObject().put("state", state)
                .put("proof", proof == null ? JSONObject.NULL : proof)
                .put("reason", reason == null ? JSONObject.NULL : reason));
        DeliveryJson.keys(response, "version", "result");
        var result = DeliveryJson.object(response.get("result"));
        DeliveryJson.keys(result, "state", "transitioned");
        require(state.equals(result.get("state")) && result.get("transitioned") instanceof Boolean,
                "update_report_invalid");
        return Boolean.TRUE.equals(result.get("transitioned"));
    }

    private Map<String, Object> post(String route, JSONObject payload) throws Exception {
        var response = access.post(route, payload.toString().getBytes(StandardCharsets.UTF_8));
        require(response.status() == 200, "update_server_refused");
        var data = DeliveryJson.object(DeliveryJson.parse(response.body(), 128 * 1024));
        require(DeliveryJson.integer(data.get("version")) == 1, "update_response_invalid");
        return data;
    }

    private File download(Offer offer) throws Exception {
        var release = offer.release;
        Path cache = installer.cacheDirectory().toPath();
        Path complete = cache.resolve(release.id + ".apk");
        Path partial = cache.resolve(release.id + ".partial");
        if (Files.exists(complete, LinkOption.NOFOLLOW_LINKS)) {
            verify(complete, release);
            return complete.toFile();
        }
        removeOld(cache, complete, partial);
        long offset = 0;
        if (Files.exists(partial, LinkOption.NOFOLLOW_LINKS)) {
            require(Files.isRegularFile(partial, LinkOption.NOFOLLOW_LINKS), "update_cache_path");
            offset = Files.size(partial);
        }
        require(offset <= release.size, "update_apk_size_mismatch");
        if (cache.toFile().getUsableSpace() < 3 * release.size - offset + FREE_MARGIN) {
            throw new IntegrityError("update_low_space");
        }
        if (offset < release.size) {
            try (var reply = access.apk(offer.operation, release.size, release.sha256, offset)) {
                if (reply.status() != 200 && reply.status() != 206) throw new IOException("update_transfer_unavailable");
                long start = transferStart(reply, release.size, release.sha256, offset);
                try (FileOutputStream out = new FileOutputStream(partial.toFile(), start > 0)) {
                    byte[] block = new byte[64 * 1024];
                    long received = start;
                    for (int count; (count = reply.body().read(block)) != -1;) {
                        if (count <= 0 || received + count > release.size) {
                            throw new IntegrityError("update_transfer_size_mismatch");
                        }
                        out.write(block, 0, count);
                        received += count;
                    }
                    out.getFD().sync();
                    require(received == release.size, "update_transfer_interrupted");
                }
            }
        }
        try {
            verify(partial, release);
        } catch (IntegrityError refusal) {
            Files.deleteIfExists(partial);
            throw refusal;
        }
        Files.move(partial, complete, StandardCopyOption.ATOMIC_MOVE);
        return complete.toFile();
    }

    static long transferStart(ResumableCapture.Reply reply, long size, String digest, long offset)
            throws IntegrityError {
        boolean identity = (reply.encoding() == null || "identity".equals(reply.encoding()))
                && ('"' + digest + '"').equals(reply.etag());
        if (identity && reply.status() == 200 && reply.length() == size && reply.range() == null) return 0;
        if (identity && reply.status() == 206 && offset > 0 && offset < size
                && reply.length() == size - offset
                && ("bytes " + offset + "-" + (size - 1) + "/" + size).equals(reply.range())) return offset;
        throw new IntegrityError("update_transfer_identity_refused");
    }

    private static void removeOld(Path cache, Path complete, Path partial) throws IOException {
        try (var entries = Files.newDirectoryStream(cache)) {
            for (Path entry : entries) {
                if (!entry.equals(complete) && !entry.equals(partial)
                        && entry.getFileName().toString().matches("[a-f0-9]{64}\\.(apk|partial)")
                        && Files.isRegularFile(entry, LinkOption.NOFOLLOW_LINKS)) {
                    Files.delete(entry);
                }
            }
        }
    }

    private static void verify(Path apk, SoftwareRelease release) throws IOException {
        require(Files.isRegularFile(apk, LinkOption.NOFOLLOW_LINKS), "update_cache_path");
        try (InputStream stream = Files.newInputStream(apk, LinkOption.NOFOLLOW_LINKS)) {
            SoftwareUpdateInstaller.copyVerified(stream, DISCARD, release.size,
                    release.sha256);
        } catch (SoftwareUpdateInstaller.Refused refusal) {
            throw new IntegrityError(refusal.code);
        }
    }

    private Attempt readAttempt() throws Exception {
        try (var stream = journal.openRead()) {
            var json = new JSONObject(new String(LocalView.readBounded(stream, 8192), StandardCharsets.UTF_8));
            return new Attempt(hash(json.getString("operation")), hash(json.getString("release")),
                    json.getString("marker"), json.getString("process"), json.getString("report"));
        } catch (FileNotFoundException absent) {
            require(!journal.getBaseFile().exists()
                    && !new File(journal.getBaseFile() + ".bak").exists(), "update_rollout_journal_unavailable");
            return null;
        }
    }

    private void writeAttempt(Attempt attempt) throws Exception {
        byte[] record = new JSONObject().put("operation", attempt.operation).put("release", attempt.release)
                .put("marker", attempt.marker).put("process", attempt.process)
                .put("report", attempt.report).toString().getBytes(StandardCharsets.UTF_8);
        FileOutputStream output = journal.startWrite();
        try {
            output.write(record);
            journal.finishWrite(output);
        } catch (IOException failure) {
            journal.failWrite(output);
            throw failure;
        }
    }

    private static byte[] decode(Object value, int limit) throws Exception {
        String encoded = DeliveryJson.string(value);
        require(encoded.length() <= ((limit + 2) / 3) * 4, "update_response_limit");
        byte[] result = Base64.getDecoder().decode(encoded);
        require(result.length > 0 && result.length <= limit, "update_response_limit");
        return result;
    }

    private static String hash(Object value) throws Exception {
        String text = DeliveryJson.string(value);
        require(text.matches("[a-f0-9]{64}"), "update_identifier_invalid");
        return text;
    }

    static final class IntegrityError extends IOException {
        private IntegrityError(String reason) { super(reason); }
    }

    private interface Operation<T> { T run() throws Exception; }

    private static <T> T managed(Operation<T> operation) throws Exception {
        require(CONTROL.tryLock(), "update_busy");
        try {
            return operation.run();
        } finally {
            CONTROL.unlock();
        }
    }

    private static void require(boolean valid, String reason) throws IOException {
        if (!valid) throw new IOException(reason);
    }
}
