package org.kiosk.harness.publishing;

import java.io.IOException;
import java.net.Proxy;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.regex.Pattern;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLSocketFactory;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.delivery.DeliveryJson;

/** Uses the independently configured Maintenance origin and CA for a single native operation. */
public final class DeviceAccessNative {
    public static final String OPEN_PATH = "/device-access/open";
    private static final String ISSUE_PATH = "/api/device-access/native";
    private static final int RESPONSE_LIMIT = 1024;
    private static final Pattern CODE = Pattern.compile("kiosk-device-access:[0-9]{10}");
    private static final Pattern HEX = Pattern.compile("[0-9a-f]{64}");
    private final String origin;
    private final SSLSocketFactory sockets;

    public DeviceAccessNative(String origin, String ca) throws IOException {
        NativePageProtocol.origin(origin);
        this.origin = origin;
        this.sockets = MaintenanceTrust.sockets(ca);
    }

    /** QR version one is the ASCII prefix followed by exactly ten decimal digits. */
    public static boolean validScan(String text) {
        return text != null && text.length() == 30 && CODE.matcher(text).matches();
    }

    public static boolean validVoucher(String text) {
        return text != null && text.length() == 64 && HEX.matcher(text).matches();
    }

    public static final class LegacyServer extends IOException {
        private LegacyServer() { super("device_access_not_supported"); }
    }

    static boolean legacyStatus(int status) {
        return status == 404 || status == 405;
    }

    static String parseVoucher(byte[] reply) throws Exception {
        Map<String, Object> value = DeliveryJson.object(DeliveryJson.parse(reply, RESPONSE_LIMIT));
        DeliveryJson.keys(value, "version", "voucher");
        String voucher = DeliveryJson.string(value.get("voucher"));
        if (DeliveryJson.integer(value.get("version")) != 1L || !validVoucher(voucher)) {
            throw new IOException("device_access_response_refused");
        }
        return voucher;
    }

    /** Only the native DeliveryClient calls this with its current enrolled credential. */
    public String issue(String credential) throws Exception {
        if (!validVoucher(credential)) throw new IOException("device_access_credential_refused");
        byte[] body = ("{\"credential\":\"" + credential + "\"}").getBytes(StandardCharsets.US_ASCII);
        var target = URI.create(origin + ISSUE_PATH).toURL();
        HttpsURLConnection connection = (HttpsURLConnection) target.openConnection(Proxy.NO_PROXY);
        try {
            connection.setSSLSocketFactory(sockets);
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(3500);
            connection.setReadTimeout(3500);
            connection.setRequestMethod("POST");
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setRequestProperty("Accept", "application/json");
            connection.setRequestProperty("Accept-Encoding", "identity");
            connection.setDoOutput(true);
            connection.setFixedLengthStreamingMode(body.length);
            try (var output = connection.getOutputStream()) {
                output.write(body);
            }
            int status = connection.getResponseCode();
            if (legacyStatus(status)) throw new LegacyServer();
            if (status != 200) throw new IOException("device_access_unavailable");
            return parseVoucher(LocalView.readBounded(connection.getInputStream(), RESPONSE_LIMIT));
        } finally {
            connection.disconnect();
        }
    }
}
