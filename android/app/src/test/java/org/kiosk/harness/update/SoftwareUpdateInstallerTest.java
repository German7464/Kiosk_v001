package org.kiosk.harness.update;

import android.content.pm.PackageInstaller;
import org.junit.Test;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;
import static org.kiosk.harness.update.SoftwareUpdateInstaller.Phase.*;
import static org.kiosk.harness.update.SoftwareUpdateInstaller.callbackPhase;
import static org.kiosk.harness.update.SoftwareUpdateInstaller.copyVerified;

public class SoftwareUpdateInstallerTest {
    private static final byte[] APK = "abc".getBytes(StandardCharsets.US_ASCII);
    private static final String APK_HASH = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

    @Test public void copiedBytesMatchSignedSizeAndDigest() throws Exception {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        copyVerified(new ByteArrayInputStream(APK), output, APK.length, APK_HASH);
        assertArrayEquals(APK, output.toByteArray());
    }

    @Test public void truncatedAndExtraBytesAreRefused() {
        for (long size : new long[]{2, 4}) {
            var refusal = assertThrows(SoftwareUpdateInstaller.Refused.class, () ->
                    copyVerified(new ByteArrayInputStream(APK), new ByteArrayOutputStream(),
                            size, APK_HASH));
            assertEquals("update_apk_size_mismatch", refusal.code);
        }
    }

    @Test public void wrongDigestIsRefused() {
        var refusal = assertThrows(SoftwareUpdateInstaller.Refused.class, () ->
                copyVerified(new ByteArrayInputStream(new byte[]{1, 2, 3}),
                        new ByteArrayOutputStream(), APK.length, APK_HASH));
        assertEquals("update_apk_digest_mismatch", refusal.code);
    }

    @Test public void packageInstallerReceiptDoesNotVerifyRuntime() {
        assertEquals(INSTALLED_UNVERIFIED, callbackPhase(COMMIT_REQUESTED,
                PackageInstaller.STATUS_SUCCESS));
        assertEquals(INSTALLED_UNVERIFIED, callbackPhase(REVIEW_SHOWN,
                PackageInstaller.STATUS_SUCCESS));
        assertEquals(READY, callbackPhase(READY, PackageInstaller.STATUS_SUCCESS));
    }

    @Test public void userActionAndDeclinedOrFailedSystemInstall() {
        int pending = PackageInstaller.STATUS_PENDING_USER_ACTION;
        assertEquals(USER_ACTION_REQUIRED, callbackPhase(COMMIT_REQUESTED, pending));
        assertEquals(REVIEW_SHOWN, callbackPhase(REVIEW_SHOWN, pending));
        assertEquals(ABORTED, callbackPhase(USER_ACTION_REQUIRED, PackageInstaller.STATUS_FAILURE_ABORTED));
        assertEquals(FAILED, callbackPhase(REVIEW_SHOWN, PackageInstaller.STATUS_FAILURE_STORAGE));
        assertEquals(ABORTED, callbackPhase(ABORTED, PackageInstaller.STATUS_SUCCESS));
    }

    @Test public void transientCallbacksCannotSendOrdinaryStatusesBackward() {
        assertTrue(SoftwareUpdateInstaller.inFlight(REVIEW_SHOWN));
        assertTrue(SoftwareUpdateInstaller.retryable(INTERRUPTED));
        assertFalse(SoftwareUpdateInstaller.retryable(RECOVERY_REQUIRED));
        assertFalse(SoftwareUpdateInstaller.retryable(INSTALLED_UNVERIFIED));
        assertEquals(VERIFIED, callbackPhase(VERIFIED,
                PackageInstaller.STATUS_FAILURE_ABORTED));
        assertEquals(COMMIT_REQUESTED, callbackPhase(COMMIT_REQUESTED, Integer.MIN_VALUE));
    }
}
