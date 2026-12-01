package org.kiosk.harness.delivery;

import java.io.IOException;
import java.net.CookieHandler;
import java.net.Proxy;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.security.cert.CertificateException;
import java.security.cert.X509Certificate;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.function.BooleanSupplier;
import java.util.function.Consumer;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;
import org.kiosk.harness.core.LocalView;
import org.kiosk.harness.discovery.DiscoveryProtocol;
import org.kiosk.harness.publishing.DeviceAccessNative;
import org.kiosk.harness.publishing.PublisherAuthority;
import static org.kiosk.harness.delivery.DeliveryProtocol.*;

/** Target-only first trust. Only the authenticated profile can open ordinary delivery TLS. */
public final class JoinOnboarding {
    public static final String QR_PREFIX = "kiosk-device-join:";
    static final String FINISH = "/api/v2/onboarding/finish";
    private static final int MAX_RESPONSE = 96 * 1024;
    private static final long MAX_LIFETIME = 600;

    private JoinOnboarding() {}

    public static boolean validCode(String value) {
        return value != null && value.length() == 14 && value.matches("[0-9]{14}");
    }

    public static boolean validScan(String value) {
        return value != null && value.startsWith(QR_PREFIX) && validCode(value.substring(QR_PREFIX.length()));
    }

    /** Display-only, short-lived code delivered after a confirmed start response. */
    public static final class PendingCode {
        public final String digits, qr;
        public final long expires;

        private PendingCode(char[] code, long expires) {
            digits = new String(code);
            qr = QR_PREFIX + digits;
            this.expires = expires;
        }
    }

    public static final class Profile {
        final String id, device, bootstrapText, rootSpki, rootSha, finishTicket, loginTicket;
        final long expires;
        public final String group, contentOrigin, maintenanceOrigin, maintenanceCa, account;
        public final List<String> modes;

        private Profile(String id, String device, long expires, String group, String contentOrigin,
                        String bootstrapText, String maintenanceOrigin, String maintenanceCa, String rootSpki,
                        String rootSha, String finishTicket, List<String> modes, String account, String loginTicket) {
            this.id=id; this.device=device; this.expires=expires; this.group=group; this.contentOrigin=contentOrigin;
            this.bootstrapText=bootstrapText; this.maintenanceOrigin=maintenanceOrigin; this.maintenanceCa=maintenanceCa;
            this.rootSpki=rootSpki; this.rootSha=rootSha; this.finishTicket=finishTicket; this.modes=modes;
            this.account=account; this.loginTicket=loginTicket;
        }

        public boolean allows(String action) {
            return modes.contains(action) || ("login".equals(action) && loginTicket != null);
        }
    }

    public static Profile connect(String selectedOrigin, String label, BooleanSupplier cancelled,
                                  Consumer<PendingCode> display) throws Exception {
        char[] code = generateCode();
        char[] password = null;
        try {
            String origin = DiscoveryProtocol.origin(selectedOrigin);
            need(label.matches("[A-Za-z0-9 ._-]{1,48}") && !label.trim().isEmpty());
            String id = nonce(), device = nonce(), locator = new String(code, 0, 6);
            String context = LocalView.digest((id + "\n" + device + "\n" + locator + "\n" + label)
                .getBytes(StandardCharsets.US_ASCII));
            password = Arrays.copyOfRange(code, 6, 14);
            JoinPake peer = new JoinPake("target", "approver", context, password);
            Arrays.fill(password, '\0');
            Endpoint endpoint = new Endpoint(origin);
            stopped(cancelled);
            Map<String,Object> started = endpoint.post(Route.START, Map.of(
                "id",id,"device_id",device,"label",label,"locator",locator,"round1",peer.begin()));
            long now = now();
            long expires = announceStarted(started,code,now,cancelled,display);
            Arrays.fill(code,'\0');
            long deadline = System.nanoTime() + (expires - now) * 1_000_000_000L;
            while (true) {
                timely(expires, deadline, cancelled);
                Map<String,Object> response = endpoint.post(Route.POLL, Map.of("id",id));
                version(response);
                if ("pending".equals(str(response,"state"))) {
                    DeliveryJson.keys(response,"version","state");
                    Thread.sleep(3000);
                    continue;
                }
                DeliveryJson.keys(response,"version","state","attempt","round1","round2");
                need("exchange".equals(str(response,"state")));
                String attempt = fixedId(str(response,"attempt"));
                timely(expires, deadline, cancelled);
                JoinPake.Round23 outgoing = peer.exchange(str(response,"round1"),str(response,"round2"));
                timely(expires, deadline, cancelled);
                Map<String,Object> answer = endpoint.post(Route.EXCHANGE,
                    Map.of("id",id,"attempt",attempt,"round2",outgoing.round2(),"round3",outgoing.round3()));
                DeliveryJson.keys(answer,"version","round3","nonce","bundle");
                version(answer);
                byte[] plaintext = peer.open(str(answer,"round3"),b64(str(answer,"nonce"),12),
                    b64(str(answer,"bundle"),JoinPake.BUNDLE_LIMIT));
                Profile profile;
                try {
                    timely(expires, deadline, cancelled);
                    profile = profile(plaintext,id,device,origin,now(),expires);
                } finally {
                    Arrays.fill(plaintext,(byte)0);
                }
                // This new connection validates the authenticated bootstrap CA and exact HTTPS
                // hostname. Neither the provisional transport nor its pin becomes stored trust.
                Bootstrap bootstrap = bootstrap(profile.bootstrapText.getBytes(StandardCharsets.UTF_8),now());
                NativeTransport.Response verified = new NativeTransport(bootstrap).call(
                    "/api/version",null,null,8192,NativeTransport.PeerPin.leaf(endpoint.leaf));
                need(verified.status() == 200);
                timely(profile.expires, deadline, cancelled);
                return profile;
            }
        } finally {
            Arrays.fill(code,'\0');
            if (password != null) Arrays.fill(password,'\0');
        }
    }

    static char[] generateCode() {
        SecureRandom random = new SecureRandom();
        char[] code = new char[14];
        for (int i = 0; i < code.length; i++) code[i] = (char) ('0' + random.nextInt(10));
        return code;
    }

    static long announceStarted(Map<String,Object> started, char[] code, long now,
                                BooleanSupplier cancelled, Consumer<PendingCode> display) throws Exception {
        DeliveryJson.keys(started,"version","state","expires","interval");
        version(started);
        long expires = num(started,"expires");
        need("pending".equals(str(started,"state")) && num(started,"interval") == 3
            && expires > now && expires - now <= MAX_LIFETIME);
        stopped(cancelled);
        display.accept(new PendingCode(code,expires));
        return expires;
    }

    static Profile profile(byte[] plaintext, String id, String device, String origin,
                           long now, long requestExpires) throws Exception {
        Map<String,Object> value = json(plaintext, JoinPake.BUNDLE_LIMIT);
        DeliveryJson.keys(value,"version","id","device_id","group","expires","bootstrap","maintenance_origin",
            "maintenance_ca","publisher_root","ticket","modes","login");
        version(value);
        need(id.equals(str(value,"id")) && device.equals(str(value,"device_id")));
        String group = id(str(value,"group"));
        long expiry = num(value,"expires");
        need(expiry > now && expiry <= requestExpires);
        String bootstrapText = canonical(obj(value,"bootstrap"));
        Bootstrap bootstrap = bootstrap(bootstrapText.getBytes(StandardCharsets.UTF_8),now);
        need(group.equals(bootstrap.group()) && origin.equals(bootstrap.origin()));
        new DeviceAccessNative(origin,bootstrap.ca());
        String maintenanceOrigin = DiscoveryProtocol.origin(str(value,"maintenance_origin"));
        String maintenanceCa = str(value,"maintenance_ca");
        // Applies the existing single-CA/current-validity gate before any persistence.
        new DeviceAccessNative(maintenanceOrigin,maintenanceCa);
        var root = obj(value,"publisher_root");
        need(group.equals(str(root,"group_id")) && origin.equals(str(root,"origin")));
        String rootSpki = str(root,"root_spki"), rootSha = hash(str(root,"root_sha256"));
        need(rootSpki.length() <= 1024 && rootSha.equals(PublisherAuthority.keyId(PublisherAuthority.publicKey(rootSpki))));
        String finishTicket = hash(str(value,"ticket"));
        List<Object> offered = DeliveryJson.array(value.get("modes"));
        need(offered.size() <= 2 && offered.stream().distinct().count() == offered.size()
            && offered.stream().allMatch(item -> "tv".equals(item) || "kiosk".equals(item)));
        List<String> modes = new java.util.ArrayList<>();
        for (Object mode : offered) modes.add((String)mode);
        String loginTicket = null, account = "";
        if (value.get("login") != null) {
            var login = obj(value,"login");
            DeliveryJson.keys(login,"name","ticket");
            loginTicket = hash(str(login,"ticket"));
            account = str(login,"name");
            need(!account.trim().isEmpty() && account.length() <= 120 && account.codePoints().noneMatch(Character::isISOControl));
        }
        need(!modes.isEmpty() || loginTicket != null);
        return new Profile(id,device,expiry,group,origin,bootstrapText,maintenanceOrigin,
            maintenanceCa,rootSpki,rootSha,finishTicket,List.copyOf(modes),account,loginTicket);
    }

    private static void timely(long expires, long monotonicDeadline, BooleanSupplier cancelled) throws IOException {
        stopped(cancelled);
        if (now() >= expires || System.nanoTime() - monotonicDeadline >= 0) refuse("onboarding_expired");
    }

    private static void stopped(BooleanSupplier cancelled) throws IOException {
        if (cancelled.getAsBoolean() || Thread.currentThread().isInterrupted()) refuse("onboarding_cancelled");
    }

    private static long now() { return System.currentTimeMillis() / 1000L; }
    private static String fixedId(String value) throws IOException { need(value.matches("[0-9a-f]{32}")); return value; }
    private static String nonce() {
        byte[] bytes = new byte[16];
        new SecureRandom().nextBytes(bytes);
        StringBuilder text = new StringBuilder(32);
        for (byte value : bytes) text.append(Character.forDigit((value & 255) >>> 4,16))
            .append(Character.forDigit(value & 15,16));
        return text.toString();
    }

    private enum Route { START, POLL, EXCHANGE }

    /** Provisional TLS for three PAKE frames only. Platform hostname checks still apply. */
    private static final class Endpoint {
        private final String origin;
        private final javax.net.ssl.SSLSocketFactory sockets;
        private String leaf;

        Endpoint(String origin) throws Exception {
            this.origin = origin;
            SSLContext tls = SSLContext.getInstance("TLS");
            tls.init(null,new TrustManager[]{new X509TrustManager(){
                @Override public X509Certificate[] getAcceptedIssuers(){return new X509Certificate[0];}
                @Override public void checkClientTrusted(X509Certificate[] chain,String type) throws CertificateException {
                    throw new CertificateException("onboarding_client_certificate");
                }
                @Override public void checkServerTrusted(X509Certificate[] chain,String type) throws CertificateException {
                    if(chain==null||chain.length<1||chain.length>8)throw new CertificateException("onboarding_peer_refused");
                    chain[0].checkValidity();
                    String actual=LocalView.digest(chain[0].getPublicKey().getEncoded());
                    if(leaf!=null&&!leaf.equals(actual))throw new CertificateException("onboarding_peer_changed");
                }
            }},null);
            sockets=tls.getSocketFactory();
        }

        Map<String,Object> post(Route route, Map<String,Object> value) throws Exception {
            need(CookieHandler.getDefault()==null);
            String suffix = switch(route) {case START -> "start"; case POLL -> "poll"; case EXCHANGE -> "exchange";};
            byte[] body = canonical(value).getBytes(StandardCharsets.US_ASCII);
            need(body.length <= 16_384);
            var endpoint=URI.create(origin+"/api/v2/onboarding/"+suffix).toURL();
            var connection=(HttpsURLConnection)endpoint.openConnection(Proxy.NO_PROXY);
            try {
                connection.setSSLSocketFactory(sockets);
                connection.setInstanceFollowRedirects(false);
                connection.setAllowUserInteraction(false);
                connection.setUseCaches(false);
                connection.setConnectTimeout(5000);
                connection.setReadTimeout(6500);
                connection.setRequestMethod("POST");
                connection.setRequestProperty("Content-Type","application/json");
                connection.setRequestProperty("Accept-Encoding","identity");
                connection.setRequestProperty("Cache-Control","no-store");
                connection.setDoOutput(true);
                connection.setFixedLengthStreamingMode(body.length);
                try(var output=connection.getOutputStream()){output.write(body);}
                int status=connection.getResponseCode();
                if(status!=200 && !(route!=Route.EXCHANGE && status==202))refuse("onboarding_pake_refused");
                String actual=LocalView.digest(connection.getServerCertificates()[0].getPublicKey().getEncoded());
                if(leaf==null)leaf=actual;
                else if(!leaf.equals(actual))refuse("onboarding_peer_changed");
                return json(LocalView.readBounded(connection.getInputStream(),MAX_RESPONSE),MAX_RESPONSE);
            } finally { connection.disconnect(); }
        }
    }
}
