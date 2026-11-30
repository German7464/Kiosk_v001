package org.kiosk.harness.update;

import org.junit.Test;
import org.kiosk.harness.binding.ResumableCapture;

import java.io.ByteArrayInputStream;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertThrows;

public final class SoftwareUpdateClientTest {
    private static final String HASH = "a".repeat(64);

    private static ResumableCapture.Reply response(int status, long length, String etag,
                                                    String range, String encoding) {
        return new ResumableCapture.Reply(status, length, etag, range, encoding, null,
                new ByteArrayInputStream(new byte[0]));
    }

    @Test public void resumeOnlyTheMatchingTail() throws Exception {
        assertEquals(40, SoftwareUpdateClient.transferStart(
                response(206, 60, '"' + HASH + '"', "bytes 40-99/100", null), 100, HASH, 40));
    }

    @Test public void whenRangeIsIgnoredRestartInsteadOfAppending() throws Exception {
        assertEquals(0, SoftwareUpdateClient.transferStart(
                response(200, 100, '"' + HASH + '"', null, "identity"), 100, HASH, 40));
    }

    @Test public void rangeRequiresOffsetTotalAndLengthAgreement() {
        for (var reply : new ResumableCapture.Reply[]{
                response(206, 61, '"' + HASH + '"', "bytes 40-99/100", null),
                response(206, 60, '"' + HASH + '"', "bytes 40-99/1000", null),
                response(206, 60, '"' + HASH + '"', "bytes 39-98/100", null),
                response(200, 100, '"' + HASH + '"', "bytes 0-99/100", null),
                response(206, 100, '"' + HASH + '"', "bytes 0-99/100", null),
        }) {
            assertThrows(SoftwareUpdateClient.IntegrityError.class, () ->
                    SoftwareUpdateClient.transferStart(reply, 100, HASH, 40));
        }
    }

    @Test public void refusesWeakWrongOrMissingValidatorsAndEncodedBodies() {
        for (var reply : new ResumableCapture.Reply[]{
                response(206, 60, "W/\"" + HASH + '"', "bytes 40-99/100", null),
                response(206, 60, '"' + "f".repeat(64) + '"', "bytes 40-99/100", null),
                response(206, 60, null, "bytes 40-99/100", null),
                response(206, 60, '"' + HASH + '"', "bytes 40-99/100", "gzip"),
        }) {
            assertThrows(SoftwareUpdateClient.IntegrityError.class, () ->
                    SoftwareUpdateClient.transferStart(reply, 100, HASH, 40));
        }
    }
}
