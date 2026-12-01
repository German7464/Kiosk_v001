package org.kiosk.harness.publishing;

import java.nio.charset.StandardCharsets;
import org.junit.Test;
import static org.junit.Assert.*;

public class DeviceAccessNativeTest {
    private static final String MAINTENANCE = "https://maintenance.example:8443";
    private static final String CONTENT = "https://content.example:8444";
    private static final String VOUCHER = "ab".repeat(32);
    private static final String QR = "kiosk-device-access:0123456789";

    @Test public void acceptsOnlyExactOfflineCode() {
        assertTrue(DeviceAccessNative.validScan(QR));
        for (String invalid : new String[]{null, "0123456789", QR + "0", " " + QR, QR + "\n",
                "kiosk-device-access:٠١٢٣٤٥٦٧٨٩", "https://example.test/" + QR}) {
            assertFalse(DeviceAccessNative.validScan(invalid));
        }
    }

    @Test public void scannerPreservesBothConnectionVersionsAndFullShortRequestIdentity() {
        String pending = "KIOSK JOIN 2\n" + "09".repeat(16) + "\n07K7XM";
        assertTrue(DeviceAccessNative.validScan(pending));
        assertTrue(DeviceAccessNative.validScan("kiosk-device-join:01234567890123"));
        assertFalse(DeviceAccessNative.validScan("07K7XM"));
        assertFalse(DeviceAccessNative.validScan(pending.replace("09".repeat(16) + "\n", "")));
        assertFalse(DeviceAccessNative.validScan("https://example.test/" + pending));
    }

    @Test public void acceptsOnlyVersionedFixedVoucherResponse() throws Exception {
        assertEquals(VOUCHER, DeviceAccessNative.parseVoucher(bytes("{\"version\":1,\"voucher\":\"" + VOUCHER + "\"}")));
        for (String invalid : new String[]{
                "{\"version\":2,\"voucher\":\"" + VOUCHER + "\"}",
                "{\"version\":1,\"voucher\":\"short\"}",
                "{\"version\":1,\"voucher\":\"" + VOUCHER + "\",\"credential\":\"extra\"}",
                "{\"version\":1,\"version\":1,\"voucher\":\"" + VOUCHER + "\"}",
                "{\"version\":1,\"voucher\":\"" + VOUCHER.toUpperCase(java.util.Locale.ROOT) + "\"}"}) {
            assertThrows(Exception.class, () -> DeviceAccessNative.parseVoucher(bytes(invalid)));
        }
    }

    @Test public void onlyLegacyEndpointStatusesPermitWebFallback() {
        assertTrue(DeviceAccessNative.legacyStatus(404));
        assertTrue(DeviceAccessNative.legacyStatus(405));
        for (int status : new int[]{200, 302, 401, 403, 429, 500}) {
            assertFalse(DeviceAccessNative.legacyStatus(status));
        }
    }

    @Test public void permitsOnlyTheExactVoucherNavigationAndTrustedScanSource() {
        var policy = new MaintenanceNavigationPolicy(MAINTENANCE, CONTENT);
        String path = "/device-access/open";
        assertTrue(policy.navigation(MAINTENANCE + path));
        assertTrue(policy.navigation(MAINTENANCE + path + "#voucher=" + VOUCHER));
        assertTrue(policy.resource(MAINTENANCE + path + "#voucher=" + VOUCHER));
        assertFalse(policy.navigation(CONTENT + path + "#voucher=" + VOUCHER));
        for (String suffix : new String[]{"?voucher=" + VOUCHER, "#voucher=" + VOUCHER + "&x=1",
                "#voucher=short", "#other=" + VOUCHER, "/#voucher=" + VOUCHER}) {
            assertFalse(policy.navigation(MAINTENANCE + path + suffix));
        }
        assertTrue(policy.deviceAccessScanSource(MAINTENANCE + "/?kiosk_app=publication-v1"));
        assertFalse(policy.deviceAccessScanSource(MAINTENANCE + "/"));
        assertFalse(policy.deviceAccessScanSource(MAINTENANCE + path + "#voucher=" + VOUCHER));
        assertFalse(policy.deviceAccessScanSource(CONTENT + "/?kiosk_app=publication-v1"));
    }

    private static byte[] bytes(String value) {
        return value.getBytes(StandardCharsets.UTF_8);
    }
}
