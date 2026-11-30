package org.kiosk.harness.update;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.util.AtomicFile;

import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.File;
import java.io.FileNotFoundException;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.channels.FileChannel;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.util.UUID;

/** Self-update adapter for an authenticated release and an app-private cached APK. */
public final class SoftwareUpdateInstaller {
    public enum Phase {
        NONE, PREPARING, READY, COMMIT_REQUESTED, USER_ACTION_REQUIRED, REVIEW_SHOWN,
        INSTALLED_UNVERIFIED, VERIFIED, ABORTED, FAILED, INTERRUPTED, RECOVERY_REQUIRED
    }

    /** Sequence and release ID are the durable admission floor, including after failure. */
    public record Status(String releaseId, long sequence, Phase phase, int installerStatus) {}

    public static final class Refused extends IOException {
        public final String code;

        Refused(String code) {
            super(code);
            this.code = code;
        }
    }

    private record Entry(String id, long sequence, long expires, String nonce, String pkg,
                         long base, long version, String signer, int session, Phase phase, int status) {
        Entry phase(Phase next, int nextStatus) {
            return new Entry(id, sequence, expires, nonce, pkg, base, version, signer,
                    session, next, nextStatus);
        }

        Entry session(int value) {
            return new Entry(id, sequence, expires, nonce, pkg, base, version, signer,
                    value, phase, status);
        }

        Status view() {
            return new Status(id, sequence, phase, status);
        }
    }

    private record Prompt(String nonce, Intent intent) {}

    private static final Object PROCESS_LOCK = new Object();
    private static final long FREE_MARGIN = 32L * 1024 * 1024;
    private static final int UNKNOWN = Integer.MIN_VALUE;
    private static Prompt prompt;
    private final Context app;
    private final PackageManager manager;
    private final PackageInstaller installer;
    private final Path directory;

    public SoftwareUpdateInstaller(Context context) {
        app = context.getApplicationContext();
        manager = app.getPackageManager();
        installer = manager.getPackageInstaller();
        directory = app.getNoBackupFilesDir().toPath().resolve("software-update-v1");
    }

    /** Dedicated download area. Installation never writes to the publication store. */
    public File cacheDirectory() throws IOException {
        return Files.createDirectories(directory.resolve("cache")).toFile();
    }

    /** Call on the software update worker before verifying the next catalog. */
    public Status status() throws Exception {
        return withLock(() -> {
            Entry entry = reconcile(read());
            return entry == null ? new Status("", 0, Phase.NONE, UNKNOWN) : entry.view();
        });
    }

    /**
     * Verify the exact APK, then write it to an uncommitted system session.
     * retry is an explicit retry of a known terminal failure, never an automatic retry.
     */
    public Status prepare(SoftwareRelease offer, File cachedApk, long trustedUtc, boolean retry)
            throws Exception {
        return withLock(() -> {
            require(offer != null && trustedUtc > 0 && trustedUtc < offer.expires, "update_expired");
            require(app.getPackageName().equals(offer.packageName), "update_wrong_application");
            Entry previous = reconcile(read());
            if (previous != null) {
                require(offer.sequence > previous.sequence
                        || offer.sequence == previous.sequence && offer.id.equals(previous.id),
                        "update_sequence_refused");
                if (offer.id.equals(previous.id) && !(retry && retryable(previous.phase))) {
                    return previous.view();
                }
                require(!inFlight(previous.phase) && previous.phase != Phase.INSTALLED_UNVERIFIED
                        && previous.phase != Phase.RECOVERY_REQUIRED,
                        "update_in_progress");
            }
            requireInstalled(offer.packageName, offer.fromVersionCode, offer.signer);
            Path cache = cacheDirectory().toPath().toRealPath();
            Path supplied = cachedApk.toPath().toAbsolutePath().normalize();
            require(Files.isRegularFile(supplied, LinkOption.NOFOLLOW_LINKS), "update_cache_path");
            Path artifact = supplied.toRealPath();
            require(artifact.getParent().equals(cache), "update_cache_path");
            require(directory.toFile().getUsableSpace() >= 2 * offer.size + FREE_MARGIN,
                    "update_low_space");

            Entry entry = new Entry(offer.id, offer.sequence, offer.expires, UUID.randomUUID().toString(),
                    offer.packageName, offer.fromVersionCode, offer.versionCode, offer.signer,
                    -1, Phase.PREPARING, UNKNOWN);
            write(entry);
            Path candidate = directory.resolve("candidate.apk");
            try {
                // Both the inspected APK and the bytes written to Android are bound to the hash.
                Files.deleteIfExists(candidate);
                try (InputStream input = Files.newInputStream(artifact, LinkOption.NOFOLLOW_LINKS);
                     OutputStream output = Files.newOutputStream(candidate, StandardOpenOption.CREATE_NEW,
                             StandardOpenOption.WRITE)) {
                    copyVerified(input, output, offer.size, offer.sha256);
                }
                PackageInfo info = manager.getPackageArchiveInfo(
                        candidate.toString(), PackageManager.GET_SIGNING_CERTIFICATES);
                require(matches(info, offer.packageName, offer.versionCode, offer.signer)
                        && offer.version.equals(info.versionName), "update_apk_identity_refused");

                PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(
                        PackageInstaller.SessionParams.MODE_FULL_INSTALL);
                params.setAppPackageName(offer.packageName);
                params.setAppLabel(sessionLabel(entry));
                params.setSize(offer.size);
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_REQUIRED);
                }
                entry = entry.session(installer.createSession(params));
                write(entry);
                try (PackageInstaller.Session session = installer.openSession(entry.session);
                     InputStream input = Files.newInputStream(candidate, LinkOption.NOFOLLOW_LINKS);
                     OutputStream output = session.openWrite("base.apk", 0, offer.size)) {
                    copyVerified(input, output, offer.size, offer.sha256);
                    session.fsync(output);
                }
                entry = entry.phase(Phase.READY, UNKNOWN);
                write(entry);
                return entry.view();
            } catch (Exception error) {
                write(abandon(entry, Phase.FAILED));
                throw error;
            } finally {
                Files.deleteIfExists(candidate);
            }
        });
    }

    /**
     * Invoke from a native button on the focused Activity. The first call commits the
     * system session. When USER_ACTION_REQUIRED is reported, another call
     * opens Android's system confirmation dialog. There is no background launch.
     */
    public Status requestInstall(Activity foreground, String releaseId, long trustedUtc)
            throws Exception {
        requireForeground(foreground);
        return withLock(() -> {
            Entry entry = requireEntry(releaseId);
            if (entry.phase != Phase.READY && entry.phase != Phase.COMMIT_REQUESTED
                    && entry.phase != Phase.USER_ACTION_REQUIRED) {
                return entry.view();
            }
            require(trustedUtc > 0 && trustedUtc < entry.expires, "update_expired");
            requireInstalled(entry.pkg, entry.base, entry.signer);
            if (entry.phase == Phase.USER_ACTION_REQUIRED) {
                require(prompt != null && prompt.nonce.equals(entry.nonce), "update_confirmation_lost");
                Intent review = prompt.intent;
                Entry showing = entry.phase(Phase.REVIEW_SHOWN, entry.status);
                write(showing);
                try {
                    foreground.startActivity(review);
                } catch (RuntimeException error) {
                    write(entry);
                    throw error;
                }
                prompt = null;
                return showing.view();
            }

            require(manager.canRequestPackageInstalls(), "update_install_source_permission_required");
            PackageInstaller.SessionInfo info = installer.getSessionInfo(entry.session);
            require(info != null, "update_session_missing");
            if (info.isSealed()) {
                return entry.view();
            }
            Entry committing = entry.phase(Phase.COMMIT_REQUESTED, UNKNOWN);
            write(committing);
            Intent callback = new Intent(app, SoftwareUpdateReceiver.class);
            callback.setAction(action());
            callback.setData(receipt(entry));
            // Android 15+ requires a mutable session result IntentSender. The target,
            // action and per-session URI are fixed to an unexported component.
            int flags = PendingIntent.FLAG_UPDATE_CURRENT;
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                flags |= PendingIntent.FLAG_MUTABLE;
            }
            PendingIntent result = PendingIntent.getBroadcast(app, entry.session, callback, flags);
            try (PackageInstaller.Session session = installer.openSession(entry.session)) {
                session.commit(result.getIntentSender());
            } catch (RuntimeException | IOException failure) {
                // A failed call can be ambiguous. A known unsealed session has
                // not started installation and can safely be abandoned.
                PackageInstaller.SessionInfo remaining = installer.getSessionInfo(entry.session);
                if (remaining != null && !remaining.isSealed()) {
                    write(abandon(committing, Phase.FAILED));
                }
                throw failure;
            }
            return committing.view();
        });
    }

    /** Cancel this operation's system session. The caller retains the verified cache. */
    public Status cancel(Activity foreground, String releaseId) throws Exception {
        requireForeground(foreground);
        return withLock(() -> {
            Entry entry = requireEntry(releaseId);
            if (inFlight(entry.phase)) {
                entry = abandon(entry, Phase.ABORTED);
                if (installed(entry, entry.version)) {
                    entry = entry.phase(Phase.INSTALLED_UNVERIFIED, entry.status);
                }
                write(entry);
            }
            return entry.view();
        });
    }

    /** Read actual installed package identity independently from the install receipt. */
    public boolean installedVersionMatches(String releaseId) throws Exception {
        return withLock(() -> {
            Entry entry = requireEntry(releaseId);
            return installed(entry, entry.version);
        });
    }

    /**
     * Call from the updated runtime only after its own state and presentation checks
     * succeeded. The PackageInstaller receipt alone never advances to VERIFIED.
     */
    public Status confirmRuntimeHealthy(String releaseId) throws Exception {
        return withLock(() -> {
            Entry entry = requireEntry(releaseId);
            require((entry.phase == Phase.INSTALLED_UNVERIFIED || entry.phase == Phase.VERIFIED)
                    && installed(entry, entry.version), "update_runtime_verification_refused");
            if (entry.phase == Phase.VERIFIED) {
                return entry.view();
            }
            Entry complete = entry.phase(Phase.VERIFIED, entry.status);
            write(complete);
            return complete.view();
        });
    }

    void receive(Intent message) throws Exception {
        withLock(() -> {
            Entry entry = read();
            if (entry == null || !action().equals(message.getAction())
                    || !receipt(entry).equals(message.getData())
                    || entry.session != message.getIntExtra(PackageInstaller.EXTRA_SESSION_ID, -1)) {
                return null;
            }
            String reportedPackage = message.getStringExtra(PackageInstaller.EXTRA_PACKAGE_NAME);
            if (reportedPackage != null && !entry.pkg.equals(reportedPackage)) {
                return null;
            }
            int result = message.getIntExtra(PackageInstaller.EXTRA_STATUS, UNKNOWN);
            Phase next = callbackPhase(entry.phase, result);
            if (entry.phase == Phase.INTERRUPTED && result == PackageInstaller.STATUS_SUCCESS
                    && installed(entry, entry.version)) {
                next = Phase.INSTALLED_UNVERIFIED;
            }
            if (next != entry.phase) {
                if (next == Phase.USER_ACTION_REQUIRED) {
                    Intent confirmation = Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                            ? message.getParcelableExtra(Intent.EXTRA_INTENT, Intent.class)
                            : message.getParcelableExtra(Intent.EXTRA_INTENT);
                    if (confirmation != null) {
                        prompt = new Prompt(entry.nonce, confirmation);
                    }
                } else if (prompt != null && prompt.nonce.equals(entry.nonce)) {
                    prompt = null;
                }
                write(entry.phase(next, result));
            }
            return null;
        });
    }

    private Entry reconcile(Entry entry) throws Exception {
        if (entry == null || !inFlight(entry.phase)) {
            return entry;
        }
        Entry result = entry;
        if (entry.phase == Phase.PREPARING) {
            result = abandon(entry, Phase.INTERRUPTED);
            Files.deleteIfExists(directory.resolve("candidate.apk"));
        } else if (installer.getSessionInfo(entry.session) == null) {
            result = entry.phase(installed(entry, entry.version)
                    ? Phase.INSTALLED_UNVERIFIED : Phase.INTERRUPTED, entry.status);
        }
        if (result != entry) {
            write(result);
        }
        return result;
    }

    private Entry abandon(Entry entry, Phase next) {
        try {
            for (PackageInstaller.SessionInfo info : installer.getMySessions()) {
                if (info.getSessionId() == entry.session || entry.session < 0
                        && entry.pkg.equals(info.getAppPackageName())
                        && sessionLabel(entry).equals(String.valueOf(info.getAppLabel()))) {
                    installer.abandonSession(info.getSessionId());
                }
            }
            if (prompt != null && entry.nonce.equals(prompt.nonce)) {
                prompt = null;
            }
            return entry.phase(next, UNKNOWN);
        } catch (RuntimeException error) {
            return entry.phase(Phase.RECOVERY_REQUIRED, UNKNOWN);
        }
    }

    private boolean installed(Entry entry, long version) throws PackageManager.NameNotFoundException {
        return matches(manager.getPackageInfo(entry.pkg, PackageManager.GET_SIGNING_CERTIFICATES),
                entry.pkg, version, entry.signer);
    }

    private void requireInstalled(String pkg, long version, String signer) throws Exception {
        require(matches(manager.getPackageInfo(pkg, PackageManager.GET_SIGNING_CERTIFICATES),
                pkg, version, signer), "update_installed_identity_changed");
    }

    private static boolean matches(PackageInfo info, String pkg, long version, String signer) {
        if (info == null || !pkg.equals(info.packageName) || info.getLongVersionCode() != version
                || info.signingInfo == null || info.signingInfo.hasMultipleSigners()) {
            return false;
        }
        Signature[] certs = info.signingInfo.getApkContentsSigners();
        return certs != null && certs.length == 1
                && signer.equals(org.kiosk.harness.core.LocalView.digest(certs[0].toByteArray()));
    }

    private void requireForeground(Activity foreground) throws Refused {
        require(foreground != null && foreground.getApplicationContext() == app
                && !foreground.isFinishing() && !foreground.isDestroyed()
                && foreground.hasWindowFocus(), "update_foreground_required");
    }

    private String action() {
        return app.getPackageName() + ".SOFTWARE_UPDATE_RESULT";
    }

    private Uri receipt(Entry entry) {
        return new Uri.Builder().scheme("kiosk-update").authority(app.getPackageName())
                .appendPath(entry.nonce).build();
    }

    private static String sessionLabel(Entry entry) {
        return "Kiosk software update " + entry.nonce;
    }

    private Entry requireEntry(String releaseId) throws Exception {
        Entry entry = reconcile(read());
        require(entry != null && entry.id.equals(releaseId), "update_operation_changed");
        return entry;
    }

    private AtomicFile journal() {
        return new AtomicFile(directory.resolve("operation").toFile());
    }

    private Entry read() throws IOException {
        AtomicFile file = journal();
        try (DataInputStream data = new DataInputStream(file.openRead())) {
            require(data.readInt() == 1, "update_journal_version");
            Entry entry = new Entry(data.readUTF(), data.readLong(), data.readLong(), data.readUTF(),
                    data.readUTF(), data.readLong(), data.readLong(), data.readUTF(), data.readInt(),
                    Phase.valueOf(data.readUTF()), data.readInt());
            require(data.read() == -1, "update_journal_invalid");
            return entry;
        } catch (FileNotFoundException error) {
            require(!file.getBaseFile().exists()
                    && !new File(file.getBaseFile() + ".bak").exists(), "update_journal_unavailable");
            return null;
        }
    }

    private void write(Entry entry) throws IOException {
        AtomicFile file = journal();
        FileOutputStream stream = file.startWrite();
        try {
            DataOutputStream data = new DataOutputStream(stream);
            data.writeInt(1);
            data.writeUTF(entry.id);
            data.writeLong(entry.sequence);
            data.writeLong(entry.expires);
            data.writeUTF(entry.nonce);
            data.writeUTF(entry.pkg);
            data.writeLong(entry.base);
            data.writeLong(entry.version);
            data.writeUTF(entry.signer);
            data.writeInt(entry.session);
            data.writeUTF(entry.phase.name());
            data.writeInt(entry.status);
            data.flush();
            file.finishWrite(stream);
        } catch (Exception error) {
            file.failWrite(stream);
            throw error;
        }
    }

    private interface Operation<T> {
        T run() throws Exception;
    }

    private <T> T withLock(Operation<T> operation) throws Exception {
        synchronized (PROCESS_LOCK) {
            Files.createDirectories(directory);
            try (FileChannel channel = FileChannel.open(directory.resolve("owner"),
                    StandardOpenOption.CREATE, StandardOpenOption.WRITE, LinkOption.NOFOLLOW_LINKS);
                 var lock = channel.lock()) {
                return operation.run();
            }
        }
    }

    static boolean inFlight(Phase phase) {
        return switch (phase) {
            case PREPARING, READY, COMMIT_REQUESTED, USER_ACTION_REQUIRED, REVIEW_SHOWN -> true;
            default -> false;
        };
    }

    static boolean retryable(Phase phase) {
        return phase == Phase.FAILED || phase == Phase.ABORTED || phase == Phase.INTERRUPTED;
    }

    static Phase callbackPhase(Phase phase, int status) {
        if (phase != Phase.COMMIT_REQUESTED && phase != Phase.USER_ACTION_REQUIRED
                && phase != Phase.REVIEW_SHOWN || status == UNKNOWN) {
            return phase;
        }
        return switch (status) {
            case PackageInstaller.STATUS_PENDING_USER_ACTION ->
                    phase == Phase.REVIEW_SHOWN ? phase : Phase.USER_ACTION_REQUIRED;
            case PackageInstaller.STATUS_SUCCESS -> Phase.INSTALLED_UNVERIFIED;
            case PackageInstaller.STATUS_FAILURE_ABORTED -> Phase.ABORTED;
            default -> status > 0 ? Phase.FAILED : phase;
        };
    }

    static void copyVerified(InputStream input, OutputStream output, long size, String expected)
            throws IOException {
        MessageDigest hash = sha256();
        long count = 0;
        byte[] buffer = new byte[64 * 1024];
        int read;
        while ((read = input.read(buffer)) != -1) {
            count += read;
            require(count <= size, "update_apk_size_mismatch");
            hash.update(buffer, 0, read);
            output.write(buffer, 0, read);
        }
        require(count == size, "update_apk_size_mismatch");
        require(expected.equals(hex(hash.digest())), "update_apk_digest_mismatch");
    }

    private static MessageDigest sha256() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (java.security.NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }


    private static String hex(byte[] bytes) {
        StringBuilder text = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) {
            text.append(Character.forDigit((value & 0xff) >>> 4, 16));
            text.append(Character.forDigit(value & 0xf, 16));
        }
        return text.toString();
    }

    private static void require(boolean valid, String reason) throws Refused {
        if (!valid) {
            throw new Refused(reason);
        }
    }
}
