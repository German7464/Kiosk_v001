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
import org.kiosk.harness.delivery.JoinOnboarding;
import org.kiosk.harness.delivery.MaintenanceLanRoute;

/** Uses the independently configured Maintenance origin and CA for a single native operation. */
public final class DeviceAccessNative {
    public static final String OPEN_PATH = "/device-access/open";
    private static final String ISSUE_PATH = "/api/device-access/native";
    private static final int RESPONSE_LIMIT = 1024;
    private static final Pattern CODE = Pattern.compile("kiosk-device-access:[0-9]{10}");
    private static final Pattern HEX = Pattern.compile("[0-9a-f]{64}");
    private final String origin;
    private final SSLSocketFactory sockets;
    private final Proxy proxy;

    public DeviceAccessNative(String origin, String ca) throws IOException {
        this(origin, ca, null);
    }

    public DeviceAccessNative(String origin, String ca, MaintenanceLanRoute route) throws IOException {
        NativePageProtocol.origin(origin);
        this.origin = origin;
        this.sockets = route == null ? MaintenanceTrust.sockets(ca) : route.sockets(origin);
        this.proxy = route == null ? Proxy.NO_PROXY : route.proxy(origin);
    }

    /** QR version one is the ASCII prefix followed by exactly ten decimal digits. */
    public static boolean validScan(String text) {
        return (text != null && text.length() == 30 && CODE.matcher(text).matches())
            || JoinOnboarding.validScan(text);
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
        return issue(credential,null);
    }

    /**
     * Before consuming a one-use login ticket, check the normal Android app
     * trust used by WebView. No private material enters this request.
     */
    public void verifyPlatformTls() throws Exception {
        if (java.net.CookieHandler.getDefault()!=null) throw new IOException("device_access_platform_tls");
        var target = URI.create(origin+"/api/health").toURL();
        var connection=(HttpsURLConnection)target.openConnection(proxy);
        try {
            connection.setInstanceFollowRedirects(false);
            connection.setAllowUserInteraction(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(3500);
            connection.setReadTimeout(3500);
            connection.setRequestMethod("HEAD");
            connection.getResponseCode();
            if(connection.getServerCertificates().length==0)throw new IOException("device_access_platform_tls");
        } finally { connection.disconnect(); }
    }

    public String issue(String credential, String loginTicket) throws Exception {
        if (!validVoucher(credential)) throw new IOException("device_access_credential_refused");
        if (loginTicket != null && !validVoucher(loginTicket)) throw new IOException("device_access_ticket_refused");
        byte[] body = ("{\"credential\":\"" + credential + "\""
            + (loginTicket == null ? "" : ",\"login_ticket\":\"" + loginTicket + "\"") + "}").getBytes(StandardCharsets.US_ASCII);
        var target = URI.create(origin + ISSUE_PATH).toURL();
        HttpsURLConnection connection = (HttpsURLConnection) target.openConnection(proxy);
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
            java.util.Arrays.fill(body,(byte)0);
        }
    }
}
